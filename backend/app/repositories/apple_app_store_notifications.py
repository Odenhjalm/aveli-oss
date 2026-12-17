from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..db import get_conn, pool
from ..services.app_store_server_notifications import (
    VerifiedAppStoreServerNotification,
)


class AppleAppStoreNotificationCollisionError(RuntimeError):
    """Raised when a notification UUID replays with different evidence."""


@dataclass(frozen=True)
class AppleAppStoreNotificationRecord:
    id: str
    provider_environment: str
    notification_uuid: str
    notification_type: str
    subtype: str | None
    transaction_id: str | None
    original_transaction_id: str | None
    product_id: str | None
    signed_payload_hash: str
    processing_status: str
    decoded_payload: dict[str, Any]


@dataclass(frozen=True)
class AppleAppStoreNotificationStoreResult:
    record: AppleAppStoreNotificationRecord
    replayed: bool


_NOTIFICATION_SELECT = """
    SELECT id,
           provider_environment,
           notification_uuid,
           notification_type,
           subtype,
           transaction_id,
           original_transaction_id,
           product_id,
           signed_payload_hash,
           processing_status,
           decoded_payload
      FROM app.apple_app_store_notifications
"""


def _record_from_row(row: Mapping[str, Any]) -> AppleAppStoreNotificationRecord:
    return AppleAppStoreNotificationRecord(
        id=str(row["id"]),
        provider_environment=str(row["provider_environment"]),
        notification_uuid=str(row["notification_uuid"]),
        notification_type=str(row["notification_type"]),
        subtype=str(row["subtype"]) if row.get("subtype") else None,
        transaction_id=str(row["transaction_id"]) if row.get("transaction_id") else None,
        original_transaction_id=(
            str(row["original_transaction_id"])
            if row.get("original_transaction_id")
            else None
        ),
        product_id=str(row["product_id"]) if row.get("product_id") else None,
        signed_payload_hash=str(row["signed_payload_hash"]),
        processing_status=str(row["processing_status"]),
        decoded_payload=dict(row.get("decoded_payload") or {}),
    )


async def get_notification(
    *,
    provider_environment: str,
    notification_uuid: str,
    conn: Any | None = None,
) -> AppleAppStoreNotificationRecord | None:
    query = """
        {_NOTIFICATION_SELECT}
         WHERE provider_environment = %s
           AND notification_uuid = %s
         LIMIT 1
    """
    params = (provider_environment, notification_uuid)
    if conn is not None:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            row = await cur.fetchone()
    else:
        async with get_conn() as cur:
            await cur.execute(query, params)
            row = await cur.fetchone()
    return _record_from_row(row) if row else None


async def store_notification(
    notification: VerifiedAppStoreServerNotification,
    *,
    product_key: str | None = None,
    provider_mapping_id: str | None = None,
    apple_verified_transaction_id: str | None = None,
    conn: Any | None = None,
) -> AppleAppStoreNotificationStoreResult:
    async def _store(active_conn: Any) -> AppleAppStoreNotificationStoreResult:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                INSERT INTO app.apple_app_store_notifications (
                  provider_environment,
                  notification_uuid,
                  notification_type,
                  subtype,
                  version,
                  signed_date,
                  bundle_id,
                  app_apple_id,
                  bundle_version,
                  transaction_id,
                  original_transaction_id,
                  product_id,
                  product_key,
                  provider_mapping_id,
                  apple_verified_transaction_id,
                  signed_payload_hash,
                  signed_transaction_jws_hash,
                  signed_renewal_info_jws_hash,
                  decoded_payload,
                  processing_status
                )
                VALUES (
                  %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                  %s, %s, %s, %s::uuid, %s::uuid, %s, %s, %s, %s, 'stored'
                )
                ON CONFLICT (provider_environment, notification_uuid) DO NOTHING
                RETURNING id,
                          provider_environment,
                          notification_uuid,
                          notification_type,
                          subtype,
                          transaction_id,
                          original_transaction_id,
                          product_id,
                          signed_payload_hash,
                          processing_status,
                          decoded_payload
                """,
                (
                    notification.provider_environment,
                    notification.notification_uuid,
                    notification.notification_type,
                    notification.subtype,
                    notification.version,
                    notification.signed_date,
                    notification.bundle_id,
                    notification.app_apple_id,
                    notification.bundle_version,
                    notification.transaction_id,
                    notification.original_transaction_id,
                    notification.product_id,
                    product_key,
                    provider_mapping_id,
                    apple_verified_transaction_id,
                    notification.signed_payload_hash,
                    notification.signed_transaction_jws_hash,
                    notification.signed_renewal_info_jws_hash,
                    Jsonb(notification.decoded_payload),
                ),
            )
            row = await cur.fetchone()
            if row is not None:
                return AppleAppStoreNotificationStoreResult(
                    record=_record_from_row(row),
                    replayed=False,
                )

            await cur.execute(
                f"""
                {_NOTIFICATION_SELECT}
                 WHERE provider_environment = %s
                   AND notification_uuid = %s
                 LIMIT 1
                """,
                (notification.provider_environment, notification.notification_uuid),
            )
            existing = await cur.fetchone()
            if existing is None:
                raise AppleAppStoreNotificationCollisionError(
                    "apple_notification_missing_after_conflict"
                )
            record = _record_from_row(existing)
            if record.signed_payload_hash != notification.signed_payload_hash:
                raise AppleAppStoreNotificationCollisionError(
                    "apple_notification_fingerprint_mismatch"
                )
            return AppleAppStoreNotificationStoreResult(record=record, replayed=True)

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


async def mark_notification_processing_status(
    *,
    provider_environment: str,
    notification_uuid: str,
    processing_status: str,
    last_error: str | None = None,
    product_key: str | None = None,
    provider_mapping_id: str | None = None,
    apple_verified_transaction_id: str | None = None,
    conn: Any | None = None,
) -> AppleAppStoreNotificationRecord:
    normalized_status = str(processing_status or "").strip().lower()
    if normalized_status not in {"stored", "replayed", "ignored", "failed"}:
        raise ValueError("unsupported Apple notification processing status")

    query = """
        UPDATE app.apple_app_store_notifications
           SET processing_status = %s,
               last_error = COALESCE(%s, last_error),
               product_key = COALESCE(%s, product_key),
               provider_mapping_id = COALESCE(%s::uuid, provider_mapping_id),
               apple_verified_transaction_id = COALESCE(
                   %s::uuid,
                   apple_verified_transaction_id
               ),
               processed_at = CASE
                   WHEN %s IN ('ignored', 'failed', 'replayed') THEN now()
                   ELSE processed_at
               END,
               updated_at = now()
         WHERE provider_environment = %s
           AND notification_uuid = %s
         RETURNING id,
                   provider_environment,
                   notification_uuid,
                   notification_type,
                   subtype,
                   transaction_id,
                   original_transaction_id,
                   product_id,
                   signed_payload_hash,
                   processing_status,
                   decoded_payload
    """
    params = (
        normalized_status,
        _optional_error(last_error),
        _optional_text(product_key),
        _optional_text(provider_mapping_id),
        _optional_text(apple_verified_transaction_id),
        normalized_status,
        provider_environment,
        notification_uuid,
    )

    async def _execute(active_conn: Any) -> AppleAppStoreNotificationRecord:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            row = await cur.fetchone()
        if row is None:
            raise AppleAppStoreNotificationCollisionError(
                "apple_notification_missing_for_processing_update"
            )
        return _record_from_row(row)

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        try:
            record = await _execute(active_conn)
            await active_conn.commit()
            return record
        except Exception:
            await active_conn.rollback()
            raise


def _optional_text(value: Any) -> str | None:
    normalized = str(value or "").strip()
    return normalized or None


def _optional_error(value: str | None) -> str | None:
    normalized = _optional_text(value)
    if normalized is None:
        return None
    return normalized[:1000]


__all__ = [
    "AppleAppStoreNotificationCollisionError",
    "AppleAppStoreNotificationRecord",
    "AppleAppStoreNotificationStoreResult",
    "get_notification",
    "mark_notification_processing_status",
    "store_notification",
]
