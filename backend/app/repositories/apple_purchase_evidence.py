from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..db import get_conn, pool
from ..services.apple_jws_verifier import (
    APPLE_JWS_TRUST_SOURCE_XCODE_STOREKIT_TEST,
    AppleVerifiedTransactionJWS,
    xcode_storekit_testing_transaction_id,
)


class ApplePurchaseEvidenceCollisionError(RuntimeError):
    """Raised when an Apple transaction id replays with different evidence."""


@dataclass(frozen=True)
class AppleVerifiedTransactionRecord:
    id: str
    provider_environment: str
    transaction_id: str
    original_transaction_id: str | None
    product_id: str
    bundle_id: str
    signed_transaction_jws_hash: str
    decoded_transaction: dict[str, Any]
    verification_source: str
    verification_status: str


@dataclass(frozen=True)
class AppleVerifiedTransactionStoreResult:
    record: AppleVerifiedTransactionRecord
    replayed: bool


_VERIFIED_TRANSACTION_SELECT = """
    SELECT id,
           provider_environment,
           transaction_id,
           original_transaction_id,
           product_id,
           bundle_id,
           signed_transaction_jws_hash,
           decoded_transaction,
           verification_source,
           verification_status
      FROM app.apple_verified_transactions
"""


def _record_from_row(row: Mapping[str, Any]) -> AppleVerifiedTransactionRecord:
    return AppleVerifiedTransactionRecord(
        id=str(row["id"]),
        provider_environment=str(row["provider_environment"]),
        transaction_id=str(row["transaction_id"]),
        original_transaction_id=(
            str(row["original_transaction_id"])
            if row.get("original_transaction_id")
            else None
        ),
        product_id=str(row["product_id"]),
        bundle_id=str(row["bundle_id"]),
        signed_transaction_jws_hash=str(row["signed_transaction_jws_hash"]),
        decoded_transaction=dict(row.get("decoded_transaction") or {}),
        verification_source=str(row["verification_source"]),
        verification_status=str(row["verification_status"]),
    )


def _is_xcode_storekit_testing_payload(payload: Mapping[str, Any]) -> bool:
    return str(payload.get("environment") or "").strip().lower() == "xcode"


def _is_xcode_storekit_testing_resigned_replay(
    record: AppleVerifiedTransactionRecord,
    verified: AppleVerifiedTransactionJWS,
) -> bool:
    if verified.trust_source != APPLE_JWS_TRUST_SOURCE_XCODE_STOREKIT_TEST:
        return False
    if not _is_xcode_storekit_testing_payload(record.decoded_transaction):
        return False
    if not _is_xcode_storekit_testing_payload(verified.decoded_transaction):
        return False
    return (
        xcode_storekit_testing_transaction_id(record.decoded_transaction)
        == verified.transaction_id
        == xcode_storekit_testing_transaction_id(verified.decoded_transaction)
    )


async def get_verified_transaction(
    *,
    provider_environment: str,
    transaction_id: str,
    conn: Any | None = None,
) -> AppleVerifiedTransactionRecord | None:
    query = f"""
        {_VERIFIED_TRANSACTION_SELECT}
         WHERE provider_environment = %s
           AND transaction_id = %s
         LIMIT 1
    """
    params = (provider_environment, transaction_id)
    if conn is not None:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            row = await cur.fetchone()
    else:
        async with get_conn() as cur:
            await cur.execute(query, params)
            row = await cur.fetchone()
    return _record_from_row(row) if row else None


async def store_verified_transaction(
    verified: AppleVerifiedTransactionJWS,
    *,
    product_key: str | None = None,
    provider_mapping_id: str | None = None,
    user_id: str | None = None,
    verification_source: str = "storekit2_signed_transaction_jws",
    conn: Any | None = None,
) -> AppleVerifiedTransactionStoreResult:
    async def _store(active_conn: Any) -> AppleVerifiedTransactionStoreResult:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                INSERT INTO app.apple_verified_transactions (
                  provider_environment,
                  transaction_id,
                  original_transaction_id,
                  web_order_line_item_id,
                  product_id,
                  product_key,
                  provider_mapping_id,
                  user_id,
                  app_account_token,
                  bundle_id,
                  transaction_type,
                  ownership_type,
                  purchase_date,
                  original_purchase_date,
                  expires_at,
                  revocation_date,
                  revocation_reason,
                  signed_transaction_jws_hash,
                  decoded_transaction,
                  verification_source,
                  verification_status
                )
                VALUES (
                  %s, %s, %s, %s, %s, %s, %s::uuid, %s::uuid, %s, %s,
                  %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'verified'
                )
                ON CONFLICT (provider_environment, transaction_id) DO NOTHING
                RETURNING id,
                          provider_environment,
                          transaction_id,
                          original_transaction_id,
                          product_id,
                          bundle_id,
                          signed_transaction_jws_hash,
                          decoded_transaction,
                          verification_source,
                          verification_status
                """,
                (
                    verified.provider_environment,
                    verified.transaction_id,
                    verified.original_transaction_id,
                    verified.web_order_line_item_id,
                    verified.product_id,
                    product_key,
                    provider_mapping_id,
                    user_id,
                    verified.app_account_token,
                    verified.bundle_id,
                    verified.transaction_type,
                    verified.ownership_type,
                    verified.purchase_date,
                    verified.original_purchase_date,
                    verified.expires_at,
                    verified.revocation_date,
                    verified.revocation_reason,
                    verified.signed_transaction_jws_hash,
                    Jsonb(verified.decoded_transaction),
                    verification_source,
                ),
            )
            row = await cur.fetchone()
            if row is not None:
                return AppleVerifiedTransactionStoreResult(
                    record=_record_from_row(row),
                    replayed=False,
                )

            await cur.execute(
                f"""
                {_VERIFIED_TRANSACTION_SELECT}
                 WHERE provider_environment = %s
                   AND transaction_id = %s
                 LIMIT 1
                """,
                (verified.provider_environment, verified.transaction_id),
            )
            existing = await cur.fetchone()
            if existing is None:
                raise ApplePurchaseEvidenceCollisionError(
                    "apple_verified_transaction_missing_after_conflict"
                )
            record = _record_from_row(existing)
            if (
                record.signed_transaction_jws_hash
                != verified.signed_transaction_jws_hash
            ):
                if _is_xcode_storekit_testing_resigned_replay(record, verified):
                    return AppleVerifiedTransactionStoreResult(
                        record=record,
                        replayed=True,
                    )
                raise ApplePurchaseEvidenceCollisionError(
                    "apple_verified_transaction_fingerprint_mismatch"
                )
            return AppleVerifiedTransactionStoreResult(record=record, replayed=True)

    if conn is not None:
        return await _store(conn)

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        try:
            result = await _store(active_conn)
            await active_conn.commit()
            return result
        except Exception:
            await active_conn.rollback()
            raise


__all__ = [
    "ApplePurchaseEvidenceCollisionError",
    "AppleVerifiedTransactionRecord",
    "AppleVerifiedTransactionStoreResult",
    "get_verified_transaction",
    "store_verified_transaction",
]
