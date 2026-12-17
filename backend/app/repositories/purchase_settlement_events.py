from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from typing import Any, Literal, Mapping

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..db import get_conn, pool
from ..schemas.purchase_event import CanonicalPurchaseEvent


_SETTLEMENT_EVENT_LOCK_PERSON = b"aveli-setev"
PurchaseSettlementEventClaimStatus = Literal["claimed", "completed", "processing"]

TERMINAL_REPLAY_STATUSES = frozenset(
    {
        "settled",
        "replayed",
        "revoked",
        "expired",
        "ignored_observational",
    }
)


class PurchaseSettlementEventCollisionError(RuntimeError):
    """Raised when a provider-scoped settlement event id collides."""


@dataclass(slots=True)
class PurchaseSettlementEventClaim:
    identity: "PurchaseSettlementEventIdentity"
    status: PurchaseSettlementEventClaimStatus
    record: "PurchaseSettlementEventRecord | None" = None
    _conn_context: Any | None = None
    _conn: Any | None = None
    _lock_key: int | None = None
    _released: bool = False

    @property
    def claimed(self) -> bool:
        return self.status == "claimed"

    @property
    def completed(self) -> bool:
        return self.status == "completed"

    @property
    def processing(self) -> bool:
        return self.status == "processing"

    async def release(self) -> None:
        if self._released:
            return
        self._released = True

        conn = self._conn
        conn_context = self._conn_context
        lock_key = self._lock_key
        self._conn = None
        self._conn_context = None
        self._lock_key = None

        try:
            if conn is not None and lock_key is not None:
                await _release_settlement_event_lock(conn, lock_key)
        finally:
            if conn_context is not None:
                await conn_context.__aexit__(None, None, None)


@dataclass(frozen=True)
class PurchaseSettlementEventIdentity:
    idempotency_key: str
    provider: str
    provider_environment: str
    provider_event_id: str
    fingerprint_hash: str
    canonical_event: dict[str, Any]


@dataclass(frozen=True)
class PurchaseSettlementEventRecord:
    id: str
    idempotency_key: str
    provider: str
    provider_environment: str
    provider_event_id: str
    fingerprint_hash: str
    status: str
    canonical_event: dict[str, Any]
    settlement_result: dict[str, Any] | None
    order_id: str | None
    payment_id: str | None
    provider_transaction_id: str | None = None
    provider_original_transaction_id: str | None = None
    product_key: str | None = None
    user_id: str | None = None
    platform: str | None = None
    event_type: str | None = None
    raw_payload_reference: str | None = None
    provider_mapping_id: str | None = None
    last_error: str | None = None
    attempt_count: int = 0

    @property
    def replayable(self) -> bool:
        return self.status in TERMINAL_REPLAY_STATUSES


_SETTLEMENT_EVENT_SELECT = """
    SELECT id,
           idempotency_key,
           provider,
           provider_environment,
           provider_event_id,
           provider_transaction_id,
           provider_original_transaction_id,
           product_key,
           user_id,
           platform,
           event_type,
           event_timestamp,
           raw_payload_reference,
           fingerprint_hash,
           canonical_event,
           settlement_result,
           status,
           order_id,
           payment_id,
           provider_mapping_id,
           last_error,
           attempt_count,
           completed_at,
           created_at,
           updated_at
      FROM app.purchase_settlement_events
"""


def _settlement_event_lock_key(idempotency_key: str) -> int:
    digest = hashlib.blake2b(
        idempotency_key.encode("utf-8"),
        digest_size=8,
        person=_SETTLEMENT_EVENT_LOCK_PERSON,
    ).digest()
    return int.from_bytes(digest, byteorder="big", signed=True)


async def _release_settlement_event_lock(conn: Any, lock_key: int) -> None:
    try:
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute("SELECT pg_advisory_unlock(%s::bigint)", (lock_key,))
            await cur.fetchone()
        await conn.commit()
    except Exception:
        await conn.rollback()
        raise


async def _release_claim_connection(
    *,
    conn_context: Any,
    conn: Any,
    lock_key: int,
    lock_acquired: bool,
) -> None:
    try:
        if lock_acquired:
            await _release_settlement_event_lock(conn, lock_key)
    finally:
        await conn_context.__aexit__(None, None, None)


def _normalize_environment(provider_environment: str) -> str:
    normalized = str(provider_environment or "").strip().lower()
    if normalized not in {"test", "live", "sandbox", "production"}:
        raise ValueError("provider_environment is required")
    return normalized


def _canonical_event_payload(event: CanonicalPurchaseEvent) -> dict[str, Any]:
    return event.model_dump(mode="json")


def settlement_event_idempotency_key(
    event: CanonicalPurchaseEvent,
    *,
    provider_environment: str,
) -> str:
    environment = _normalize_environment(provider_environment)
    return f"{event.provider.value}:{environment}:{event.provider_event_id}"


def settlement_event_fingerprint(
    event: CanonicalPurchaseEvent,
    *,
    provider_environment: str,
) -> dict[str, Any]:
    payload = _canonical_event_payload(event)
    return {
        "provider_environment": _normalize_environment(provider_environment),
        "event": payload,
    }


def settlement_event_fingerprint_hash(
    event: CanonicalPurchaseEvent,
    *,
    provider_environment: str,
) -> str:
    fingerprint = settlement_event_fingerprint(
        event,
        provider_environment=provider_environment,
    )
    raw = json.dumps(fingerprint, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def settlement_event_identity(
    event: CanonicalPurchaseEvent,
    *,
    provider_environment: str,
) -> PurchaseSettlementEventIdentity:
    environment = _normalize_environment(provider_environment)
    return PurchaseSettlementEventIdentity(
        idempotency_key=settlement_event_idempotency_key(
            event,
            provider_environment=environment,
        ),
        provider=event.provider.value,
        provider_environment=environment,
        provider_event_id=event.provider_event_id,
        fingerprint_hash=settlement_event_fingerprint_hash(
            event,
            provider_environment=environment,
        ),
        canonical_event=_canonical_event_payload(event),
    )


def _record_from_row(
    row: Mapping[str, Any] | None,
) -> PurchaseSettlementEventRecord | None:
    if row is None:
        return None
    result = row.get("settlement_result")
    return PurchaseSettlementEventRecord(
        id=str(row["id"]),
        idempotency_key=str(row["idempotency_key"]),
        provider=str(row["provider"]),
        provider_environment=str(row["provider_environment"]),
        provider_event_id=str(row["provider_event_id"]),
        fingerprint_hash=str(row["fingerprint_hash"]),
        status=str(row["status"]),
        canonical_event=dict(row.get("canonical_event") or {}),
        settlement_result=dict(result) if isinstance(result, Mapping) else None,
        order_id=str(row["order_id"]) if row.get("order_id") is not None else None,
        payment_id=str(row["payment_id"]) if row.get("payment_id") is not None else None,
        provider_transaction_id=str(row["provider_transaction_id"])
        if row.get("provider_transaction_id") is not None
        else None,
        provider_original_transaction_id=str(row["provider_original_transaction_id"])
        if row.get("provider_original_transaction_id") is not None
        else None,
        product_key=str(row["product_key"]) if row.get("product_key") is not None else None,
        user_id=str(row["user_id"]) if row.get("user_id") is not None else None,
        platform=str(row["platform"]) if row.get("platform") is not None else None,
        event_type=str(row["event_type"]) if row.get("event_type") is not None else None,
        raw_payload_reference=str(row["raw_payload_reference"])
        if row.get("raw_payload_reference") is not None
        else None,
        provider_mapping_id=str(row["provider_mapping_id"])
        if row.get("provider_mapping_id") is not None
        else None,
        last_error=str(row["last_error"]) if row.get("last_error") is not None else None,
        attempt_count=int(row.get("attempt_count") or 0),
    )


def assert_record_matches_identity(
    record: PurchaseSettlementEventRecord,
    identity: PurchaseSettlementEventIdentity,
) -> None:
    if record.fingerprint_hash != identity.fingerprint_hash:
        raise PurchaseSettlementEventCollisionError(
            "purchase_settlement_event_fingerprint_collision"
        )


def failed_record_can_be_reclaimed(
    record: PurchaseSettlementEventRecord,
    identity: PurchaseSettlementEventIdentity,
) -> bool:
    return (
        record.status == "failed"
        and record.provider == "apple_iap"
        and record.provider == identity.provider
        and record.provider_environment == identity.provider_environment
        and record.provider_event_id == identity.provider_event_id
        and record.idempotency_key == identity.idempotency_key
        and record.order_id is None
        and record.payment_id is None
    )


def replay_result_for_record(
    record: PurchaseSettlementEventRecord,
    identity: PurchaseSettlementEventIdentity,
) -> dict[str, Any] | None:
    assert_record_matches_identity(record, identity)
    if not record.replayable:
        return None
    return dict(record.settlement_result or {})


async def claim_settlement_event(
    identity: PurchaseSettlementEventIdentity,
) -> PurchaseSettlementEventClaim:
    normalized_key = str(identity.idempotency_key or "").strip()
    if not normalized_key:
        raise ValueError("idempotency_key is required")

    conn_context = pool.connection()  # type: ignore[attr-defined]
    conn = await conn_context.__aenter__()
    lock_key = _settlement_event_lock_key(normalized_key)
    lock_acquired = False

    try:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                "SELECT pg_try_advisory_lock(%s::bigint) AS lock_acquired",
                (lock_key,),
            )
            lock_row = await cur.fetchone()
            lock_acquired = bool(lock_row and lock_row["lock_acquired"])
            if not lock_acquired:
                await conn.commit()
                await conn_context.__aexit__(None, None, None)
                return PurchaseSettlementEventClaim(
                    identity=identity,
                    status="processing",
                )

            await cur.execute(
                f"""
                {_SETTLEMENT_EVENT_SELECT}
                 WHERE idempotency_key = %s
                 LIMIT 1
                """,
                (normalized_key,),
            )
            row = await cur.fetchone()
        await conn.commit()
    except Exception:
        await conn.rollback()
        await _release_claim_connection(
            conn_context=conn_context,
            conn=conn,
            lock_key=lock_key,
            lock_acquired=lock_acquired,
        )
        raise

    record = _record_from_row(row)
    if record is not None:
        try:
            assert_record_matches_identity(record, identity)
        except PurchaseSettlementEventCollisionError:
            if not failed_record_can_be_reclaimed(record, identity):
                raise
        if record.replayable:
            claim = PurchaseSettlementEventClaim(
                identity=identity,
                status="completed",
                record=record,
                _conn_context=conn_context,
                _conn=conn,
                _lock_key=lock_key,
            )
            await claim.release()
            return PurchaseSettlementEventClaim(
                identity=identity,
                status="completed",
                record=record,
            )

    return PurchaseSettlementEventClaim(
        identity=identity,
        status="claimed",
        record=record,
        _conn_context=conn_context,
        _conn=conn,
        _lock_key=lock_key,
    )


async def get_settlement_event_by_idempotency_key(
    idempotency_key: str,
    *,
    conn: Any | None = None,
) -> PurchaseSettlementEventRecord | None:
    normalized_key = str(idempotency_key or "").strip()
    if not normalized_key:
        raise ValueError("idempotency_key is required")

    query = f"""
        {_SETTLEMENT_EVENT_SELECT}
         WHERE idempotency_key = %s
         LIMIT 1
    """
    params = (normalized_key,)

    if conn is not None:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            return _record_from_row(await cur.fetchone())

    async with get_conn() as cur:
        await cur.execute(query, params)
        return _record_from_row(await cur.fetchone())


async def create_received_settlement_event(
    event: CanonicalPurchaseEvent,
    *,
    provider_environment: str,
    provider_mapping_id: str | None = None,
    conn: Any | None = None,
) -> PurchaseSettlementEventRecord:
    identity = settlement_event_identity(
        event,
        provider_environment=provider_environment,
    )
    payload = identity.canonical_event
    query = f"""
        INSERT INTO app.purchase_settlement_events (
            idempotency_key,
            provider,
            provider_environment,
            provider_event_id,
            provider_transaction_id,
            provider_original_transaction_id,
            product_key,
            user_id,
            platform,
            event_type,
            event_timestamp,
            raw_payload_reference,
            fingerprint_hash,
            canonical_event,
            status,
            provider_mapping_id,
            created_at,
            updated_at
        )
        VALUES (
            %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
            'received', %s, now(), now()
        )
        RETURNING {_SETTLEMENT_EVENT_SELECT.partition('SELECT ')[2].partition(' FROM')[0]}
    """
    params = (
        identity.idempotency_key,
        identity.provider,
        identity.provider_environment,
        identity.provider_event_id,
        event.provider_transaction_id,
        event.provider_original_transaction_id,
        event.product_key,
        str(event.user_id),
        event.platform.value,
        event.event_type.value,
        event.event_timestamp,
        event.raw_payload_reference,
        identity.fingerprint_hash,
        Jsonb(payload),
        provider_mapping_id,
    )

    async def _execute(active_conn: Any) -> PurchaseSettlementEventRecord:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            row = await cur.fetchone()
        record = _record_from_row(row)
        if record is None:
            raise RuntimeError("purchase settlement event insert returned no row")
        return record

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        record = await _execute(active_conn)
        await active_conn.commit()
        return record


async def reclaim_failed_settlement_event(
    event: CanonicalPurchaseEvent,
    *,
    provider_environment: str,
    provider_mapping_id: str | None = None,
    conn: Any | None = None,
) -> PurchaseSettlementEventRecord:
    identity = settlement_event_identity(
        event,
        provider_environment=provider_environment,
    )
    payload = identity.canonical_event
    query = f"""
        UPDATE app.purchase_settlement_events
           SET provider_transaction_id = %s,
               provider_original_transaction_id = %s,
               product_key = %s,
               user_id = %s,
               platform = %s,
               event_type = %s,
               event_timestamp = %s,
               raw_payload_reference = %s,
               fingerprint_hash = %s,
               canonical_event = %s,
               status = 'received',
               provider_mapping_id = %s,
               completed_at = NULL,
               updated_at = now()
         WHERE idempotency_key = %s
           AND provider = 'apple_iap'
           AND provider_environment = %s
           AND provider_event_id = %s
           AND status = 'failed'
           AND order_id IS NULL
           AND payment_id IS NULL
         RETURNING {_SETTLEMENT_EVENT_SELECT.partition('SELECT ')[2].partition(' FROM')[0]}
    """
    params = (
        event.provider_transaction_id,
        event.provider_original_transaction_id,
        event.product_key,
        str(event.user_id),
        event.platform.value,
        event.event_type.value,
        event.event_timestamp,
        event.raw_payload_reference,
        identity.fingerprint_hash,
        Jsonb(payload),
        provider_mapping_id,
        identity.idempotency_key,
        identity.provider_environment,
        identity.provider_event_id,
    )

    async def _execute(active_conn: Any) -> PurchaseSettlementEventRecord:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            row = await cur.fetchone()
        record = _record_from_row(row)
        if record is None:
            raise PurchaseSettlementEventCollisionError(
                "purchase_settlement_failed_event_not_reclaimable"
            )
        return record

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        record = await _execute(active_conn)
        await active_conn.commit()
        return record


async def mark_settlement_event_completed(
    idempotency_key: str,
    *,
    settlement_result: dict[str, Any],
    status: str = "settled",
    order_id: str | None = None,
    payment_id: str | None = None,
    conn: Any | None = None,
) -> PurchaseSettlementEventRecord:
    normalized_key = str(idempotency_key or "").strip()
    if not normalized_key:
        raise ValueError("idempotency_key is required")
    if status not in TERMINAL_REPLAY_STATUSES | {"failed", "collision"}:
        raise ValueError("status is not terminal")

    query = f"""
        UPDATE app.purchase_settlement_events
           SET status = %s,
               settlement_result = %s,
               order_id = COALESCE(%s::uuid, order_id),
               payment_id = COALESCE(%s::uuid, payment_id),
               completed_at = COALESCE(completed_at, now()),
               updated_at = now()
         WHERE idempotency_key = %s
         RETURNING {_SETTLEMENT_EVENT_SELECT.partition('SELECT ')[2].partition(' FROM')[0]}
    """
    params = (
        status,
        Jsonb(settlement_result),
        order_id,
        payment_id,
        normalized_key,
    )

    async def _execute(active_conn: Any) -> PurchaseSettlementEventRecord:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            row = await cur.fetchone()
        record = _record_from_row(row)
        if record is None:
            raise RuntimeError("purchase settlement event was not found")
        return record

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        record = await _execute(active_conn)
        await active_conn.commit()
        return record


async def mark_settlement_event_failed(
    idempotency_key: str,
    *,
    last_error: str,
    conn: Any | None = None,
) -> PurchaseSettlementEventRecord:
    normalized_key = str(idempotency_key or "").strip()
    if not normalized_key:
        raise ValueError("idempotency_key is required")

    query = f"""
        UPDATE app.purchase_settlement_events
           SET status = 'failed',
               last_error = %s,
               attempt_count = attempt_count + 1,
               updated_at = now()
         WHERE idempotency_key = %s
         RETURNING {_SETTLEMENT_EVENT_SELECT.partition('SELECT ')[2].partition(' FROM')[0]}
    """
    params = (str(last_error or "").strip()[:1000], normalized_key)

    async def _execute(active_conn: Any) -> PurchaseSettlementEventRecord:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            row = await cur.fetchone()
        record = _record_from_row(row)
        if record is None:
            raise RuntimeError("purchase settlement event was not found")
        return record

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        record = await _execute(active_conn)
        await active_conn.commit()
        return record


__all__ = [
    "PurchaseSettlementEventClaim",
    "PurchaseSettlementEventClaimStatus",
    "PurchaseSettlementEventCollisionError",
    "PurchaseSettlementEventIdentity",
    "PurchaseSettlementEventRecord",
    "TERMINAL_REPLAY_STATUSES",
    "assert_record_matches_identity",
    "claim_settlement_event",
    "create_received_settlement_event",
    "failed_record_can_be_reclaimed",
    "get_settlement_event_by_idempotency_key",
    "mark_settlement_event_completed",
    "mark_settlement_event_failed",
    "reclaim_failed_settlement_event",
    "replay_result_for_record",
    "settlement_event_fingerprint",
    "settlement_event_fingerprint_hash",
    "settlement_event_identity",
    "settlement_event_idempotency_key",
]
