from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
from typing import Any, Literal

from anyio import CancelScope
from psycopg import errors
from psycopg.pq import TransactionStatus
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..db import pool


_PAYMENT_EVENT_LOCK_PERSON = b"aveli-payev"
PaymentEventClaimStatus = Literal["claimed", "completed", "processing"]


@dataclass(slots=True)
class PaymentEventClaim:
    event_id: str
    status: PaymentEventClaimStatus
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
                await _release_payment_event_lock(conn, lock_key)
        finally:
            if conn_context is not None:
                await conn_context.__aexit__(None, None, None)


def _payment_event_lock_key(event_id: str) -> int:
    digest = hashlib.blake2b(
        event_id.encode("utf-8"),
        digest_size=8,
        person=_PAYMENT_EVENT_LOCK_PERSON,
    ).digest()
    return int.from_bytes(digest, byteorder="big", signed=True)


async def _release_payment_event_lock(conn: Any, lock_key: int) -> None:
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
            await _release_payment_event_lock(conn, lock_key)
    finally:
        await conn_context.__aexit__(None, None, None)


async def claim_payment_event(event_id: str) -> PaymentEventClaim:
    event_id = event_id.strip()
    if not event_id:
        raise ValueError("payment event id must not be blank")

    conn_context = pool.connection()  # type: ignore[attr-defined]
    conn = await conn_context.__aenter__()
    lock_key = _payment_event_lock_key(event_id)
    lock_acquired = False

    try:
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute("SELECT pg_try_advisory_lock(%s::bigint)", (lock_key,))
            lock_row = await cur.fetchone()
            lock_acquired = bool(lock_row and lock_row[0])
            if not lock_acquired:
                await conn.commit()
                await conn_context.__aexit__(None, None, None)
                return PaymentEventClaim(event_id=event_id, status="processing")

            await cur.execute(
                """
                SELECT metadata ->> 'status'
                  FROM app.payment_events
                 WHERE event_id = %s
                """,
                (event_id,),
            )
            existing = await cur.fetchone()
        await conn.commit()
    except errors.UndefinedTable:
        await conn.rollback()
        await _release_claim_connection(
            conn_context=conn_context,
            conn=conn,
            lock_key=lock_key,
            lock_acquired=lock_acquired,
        )
        raise
    except Exception:
        await conn.rollback()
        await _release_claim_connection(
            conn_context=conn_context,
            conn=conn,
            lock_key=lock_key,
            lock_acquired=lock_acquired,
        )
        raise

    if existing is not None:
        existing_status = existing[0]
        status: PaymentEventClaimStatus = (
            "completed" if existing_status == "completed" else "processing"
        )
        claim = PaymentEventClaim(
            event_id=event_id,
            status=status,
            _conn_context=conn_context,
            _conn=conn,
            _lock_key=lock_key,
        )
        await claim.release()
        return PaymentEventClaim(event_id=event_id, status=status)

    return PaymentEventClaim(
        event_id=event_id,
        status="claimed",
        _conn_context=conn_context,
        _conn=conn,
        _lock_key=lock_key,
    )


async def complete_payment_event(
    claim: PaymentEventClaim,
    payload: dict[str, Any],
    *,
    commit: bool = True,
) -> None:
    """Complete the event, optionally inside the caller's atomic transaction."""
    if not claim.claimed or claim._conn is None:
        raise RuntimeError("payment event completion requires an active claim")

    try:
        async with claim._conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                INSERT INTO app.payment_events (
                    event_id,
                    payload,
                    metadata
                )
                VALUES (%s, %s, %s)
                ON CONFLICT (event_id) DO NOTHING
                RETURNING event_id
                """,
                (claim.event_id, Jsonb(payload), Jsonb({"status": "completed"})),
            )
            row = await cur.fetchone()
        if row is None:
            if commit:
                await claim._conn.rollback()
            raise RuntimeError("payment event was completed outside the active claim")
        if commit:
            await claim._conn.commit()
    except errors.UndefinedTable:
        if commit:
            await claim._conn.rollback()
        raise
    except Exception:
        if commit:
            await claim._conn.rollback()
        raise


async def insert_billing_log(
    *,
    user_id: str | None,
    step: str,
    info: dict[str, Any] | None = None,
    conn: Any | None = None,
) -> None:
    async def _execute(active_conn: Any) -> None:
        async with active_conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                INSERT INTO app.billing_logs (user_id, step, info, created_at)
                VALUES (%s, %s, %s, now())
                """,
                (user_id, step, Jsonb(info or {})),
            )

    if conn is not None:
        await _execute(conn)
        return

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            await _execute(conn)
        except errors.UndefinedTable:
            await conn.rollback()
            raise
        await conn.commit()


async def get_latest_cancel_subscription_intent(
    user_id: str,
    *,
    provider_subscription_id: str | None,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    normalized_subscription_id = str(provider_subscription_id or "").strip()
    if not normalized_subscription_id:
        return None

    query = """
        SELECT id::text,
               user_id::text,
               step,
               info,
               created_at
          FROM app.billing_logs
         WHERE user_id = %s
           AND step = 'cancel_subscription_intent_submitted'
           AND info ->> 'subscription_id' = %s
         ORDER BY created_at DESC, id DESC
         LIMIT 1
    """
    params = (user_id, normalized_subscription_id)

    if conn is not None:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            row = await cur.fetchone()
        return dict(row) if row else None

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(query, params)
            row = await cur.fetchone()
        return dict(row) if row else None


async def list_invitation_membership_retirement_billing_logs(
    *,
    user_id: str,
    membership_id: str,
    limit: int = 50,
    conn: Any | None = None,
) -> list[dict[str, Any]]:
    normalized_limit = max(1, min(int(limit), 100))
    query = """
        SELECT id::text,
               user_id::text,
               step,
               info,
               created_at
          FROM app.billing_logs
         WHERE user_id = %s
           AND step = 'operator_invitation_membership_retired'
           AND info ->> 'membership_id' = %s
         ORDER BY created_at DESC, id DESC
         LIMIT %s
    """
    params = (user_id, membership_id, normalized_limit)

    if conn is not None:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(query, params)
            rows = await cur.fetchall()
        return [dict(row) for row in rows]


def membership_subject_lock_key(user_id: str) -> int:
    """Keep the established user identity shared by grants and ordinary checkout."""
    return int.from_bytes(
        hashlib.blake2b(user_id.encode("utf-8"), digest_size=8, person=b"aveli-memgrant").digest(),
        byteorder="big",
        signed=True,
    )


async def lock_membership_subject(user_id: str, *, conn: Any) -> None:
    """Acquire existing transaction/member locks without owning the transaction."""
    async with conn.cursor() as cur:
        await cur.execute(
            "SELECT pg_advisory_xact_lock(%s::bigint)",
            (membership_subject_lock_key(user_id),),
        )
        await cur.fetchone()
        # Shared commerce lock order: auth subject -> membership/relation ->
        # order -> credit sequence. Keep the existing advisory key for callers
        # that coordinate before the member's first membership row exists.
        await cur.execute(
            "SELECT user_id FROM app.auth_subjects WHERE user_id = %s FOR NO KEY UPDATE",
            (user_id,),
        )
        await cur.fetchone()
        await cur.execute(
            "SELECT membership_id FROM app.memberships WHERE user_id = %s FOR UPDATE",
            (user_id,),
        )
        await cur.fetchone()


async def _discard_membership_subject_connection(conn: Any) -> None:
    try:
        await conn.close()
    finally:
        # An uncertain session lock must never survive a failed close or a
        # future pool configuration that makes close() return the connection.
        if not conn.closed:
            conn.pgconn.finish()


async def _release_membership_subject_session(
    conn: Any,
    conn_context: Any,
    lock_key: int,
    acquired: bool,
) -> None:
    try:
        if not acquired:
            # Cancellation during the lock query can leave acquisition unknown.
            await _discard_membership_subject_connection(conn)
            return
        try:
            await conn.rollback()
            async with conn.cursor() as cur:
                await cur.execute("SELECT pg_advisory_unlock(%s::bigint)", (lock_key,))
                row = await cur.fetchone()
                if row != (True,):
                    raise RuntimeError("Membership subject session lock was not released")
            await conn.commit()
        except BaseException:
            await _discard_membership_subject_connection(conn)
            raise
    finally:
        # Keep pool return in the same protected cleanup task as unlock/close.
        await conn_context.__aexit__(None, None, None)


async def _finish_membership_subject_session(
    conn: Any,
    conn_context: Any,
    lock_key: int,
    acquired: bool,
) -> None:
    cancelled = False
    with CancelScope(shield=True):
        cleanup = asyncio.create_task(_release_membership_subject_session(conn, conn_context, lock_key, acquired))
        while not cleanup.done():
            try:
                await asyncio.shield(cleanup)
            except asyncio.CancelledError:
                # Direct Task.cancel bypasses AnyIO's shield. Finish cleanup
                # before propagating it; never leave a pool operation running.
                cancelled = True
        cleanup.result()
    if cancelled:
        raise asyncio.CancelledError


@asynccontextmanager
async def membership_subject_session(user_id: str) -> AsyncIterator[Any]:
    """Coordinate before SERIALIZABLE begins, retaining the lock across retries."""
    lock_key = membership_subject_lock_key(user_id)
    conn_context = pool.connection()
    conn = await conn_context.__aenter__()
    acquired = False
    try:
        if conn.info.transaction_status != TransactionStatus.IDLE:
            raise RuntimeError("Membership subject session requires an idle connection")
        async with conn.cursor() as cur:
            await cur.execute("SELECT pg_advisory_lock(%s::bigint)", (lock_key,))
            await cur.fetchone()
        acquired = True
        await conn.commit()
        yield conn
    finally:
        await _finish_membership_subject_session(conn, conn_context, lock_key, acquired)


@asynccontextmanager
async def membership_grant_transaction(user_id: str) -> AsyncIterator[Any]:
    """Serialize gifts per user, even before a membership row exists."""
    async with pool.connection() as conn:
        try:
            await lock_membership_subject(user_id, conn=conn)
            yield conn
            await conn.commit()
        except BaseException:
            await conn.rollback()
            raise


async def has_membership_grant(
    *,
    user_id: str,
    source: str,
    identity: dict[str, str],
    conn: Any,
) -> bool:
    """Recognize earlier deliveries despite subsequent gifts or changes to log headings."""
    if not identity:
        raise ValueError("membership grant identity must not be empty")
    async with conn.cursor() as cur:
        if set(identity) == {"effective_at", "expires_at"}:
            # Compare instants because older records may represent the same period with a different UTC offset.
            await cur.execute(
                """
                SELECT info ->> 'effective_at', info ->> 'expires_at'
                  FROM app.billing_logs
                 WHERE user_id = %s AND info @> %s::jsonb
                   AND info ? 'membership_id'
                   AND info ? 'effective_at' AND info ? 'expires_at'
                """,
                (user_id, Jsonb({"source": source})),
            )
            expected = tuple(_grant_period_instant(identity[key]) for key in ("effective_at", "expires_at"))
            return any(tuple(_grant_period_instant(value) for value in row) == expected for row in await cur.fetchall())
        await cur.execute(
            """
            SELECT 1
              FROM app.billing_logs
             WHERE user_id = %s
               AND info @> %s::jsonb
               AND info ? 'membership_id'
             LIMIT 1
            """,
            (user_id, Jsonb({"source": source, **identity})),
        )
        return await cur.fetchone() is not None


def _grant_period_instant(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return (parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)


__all__ = [
    "PaymentEventClaim",
    "membership_subject_lock_key",
    "lock_membership_subject",
    "membership_subject_session",
    "membership_grant_transaction",
    "has_membership_grant",
    "claim_payment_event",
    "complete_payment_event",
    "get_latest_cancel_subscription_intent",
    "insert_billing_log",
    "list_invitation_membership_retirement_billing_logs",
    "get_checkout_subject_identity",
    "get_checkout_acquisition_context",
    "list_payment_event_evidence",
]


async def get_checkout_subject_identity(user_id: str, *, conn: Any) -> dict[str, Any] | None:
    """Read the current canonical subject in the caller's checkout snapshot."""
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """SELECT s.user_id, s.email, s.role, s.onboarding_state, s.deletion_state,
                      u.id IS NOT NULL AS auth_user_present, u.email AS auth_user_email
                 FROM app.auth_subjects s LEFT JOIN auth.users u ON u.id = s.user_id
                WHERE s.user_id = %s""",
            (user_id,),
        )
        row = await cur.fetchone()
    return dict(row) if row is not None else None


async def read_special_offer_buyer_facts(user_id: str, *, conn: Any) -> dict[str, Any]:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            "SELECT id FROM auth.users WHERE id = %s FOR KEY SHARE", (user_id,),
        )
        await cur.fetchone()
        await cur.execute(
            """SELECT s.*, u.id AS auth_user_id, u.email AS auth_user_email
                 FROM app.auth_subjects s LEFT JOIN auth.users u ON u.id = s.user_id
                WHERE s.user_id = %s FOR UPDATE OF s""", (user_id,),
        )
        identity = await cur.fetchone()
        await cur.execute("SELECT * FROM app.memberships WHERE user_id = %s", (user_id,))
        membership = await cur.fetchone()
        await cur.execute(
            "SELECT * FROM app.membership_tier_elections WHERE user_id = %s FOR SHARE", (user_id,),
        )
        election = await cur.fetchone()
        # Include contradictory ownership candidates, not just successful joins.
        customer = (membership or {}).get("provider_customer_id")
        subscription = (membership or {}).get("provider_subscription_id")
        await lock_special_offer_acquisition_attempts(user_id, conn=conn)
        await cur.execute(
            """SELECT o.*
                 FROM app.orders o
                WHERE o.user_id = %s
                   OR (%s::text IS NOT NULL AND o.stripe_customer_id = %s)
                   OR (%s::text IS NOT NULL AND o.stripe_subscription_id = %s)
                ORDER BY o.id FOR UPDATE""",
            (user_id, customer, customer, subscription, subscription),
        )
        orders = await cur.fetchall()
        await cur.execute(
            "SELECT * FROM app.payments WHERE order_id = ANY(%s::uuid[]) ORDER BY id FOR UPDATE",
            ([row["id"] for row in orders],),
        )
        payments = await cur.fetchall()
        for order in orders:
            order["payments"] = [dict(payment) for payment in payments if payment["order_id"] == order["id"]]
        await cur.execute(
            """SELECT user_id, customer_id FROM app.stripe_customers
                WHERE user_id = %s OR (%s::text IS NOT NULL AND customer_id = %s)
                ORDER BY user_id FOR UPDATE""",
            (user_id, customer, customer),
        )
        customers = await cur.fetchall()
    return {
        "identity": dict(identity) if identity else None,
        "membership": dict(membership) if membership else None,
        "election": dict(election) if election else None,
        "orders": [dict(row) for row in orders],
        "customers": [dict(row) for row in customers],
    }


async def read_decision_clock(*, conn: Any) -> datetime:
    async with conn.cursor() as cur:
        await cur.execute("SELECT clock_timestamp()")
        (moment,) = await cur.fetchone()
    return moment.astimezone(timezone.utc)


async def lock_special_offer_acquisition_attempts(user_id: str, *, conn: Any) -> None:
    """Preserve subject -> attempts -> orders lock ordering during reservation."""
    async with conn.cursor() as cur:
        await cur.execute(
            "SELECT id FROM app.checkout_attempts WHERE user_id = %s ORDER BY id FOR UPDATE",
            (user_id,),
        )
        await cur.fetchall()


async def get_checkout_acquisition_context(
    intent_id: str, *, conn: Any,
) -> dict[str, Any] | None:
    """Read current intent evidence without rebinding it or creating authority."""
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """SELECT id, user_id, status, expires_at, checkout_attempt_id, order_id,
                      offer_id, campaign_id, package_id, referrer_user_id,
                      originating_path, destination_path, created_at, updated_at
                 FROM app.acquisition_intents WHERE id = %s""",
            (intent_id,),
        )
        row = await cur.fetchone()
    return dict(row) if row is not None else None


async def list_payment_event_evidence(
    *, event_ids: list[str], checkout_ids: list[str], order_ids: list[str],
    subscription_ids: list[str], payment_intent_ids: list[str], conn: Any,
    attempt_ids: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Return retained raw candidates, never a verified/terminal authority flag.

    Include conflicting event types and malformed candidates selected by known
    references. JSON identifiers remain text: an invalid carried UUID must not
    abort the read or hide another matching reference.
    """
    object_ids = checkout_ids + subscription_ids + payment_intent_ids
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """SELECT event_id, source, event_type, payload, metadata, created_at
                 FROM app.payment_events
                WHERE source = 'stripe' AND (
                    event_id = ANY(%s::text[])
                    OR payload#>>'{data,object,id}' = ANY(%s::text[])
                    OR payload#>>'{data,object,metadata,order_id}' = ANY(%s::text[])
                    OR payload#>>'{data,object,metadata,checkout_attempt_id}' = ANY(%s::text[])
                    OR payload#>>'{data,object,subscription}' = ANY(%s::text[])
                    OR payload#>>'{data,object,subscription,id}' = ANY(%s::text[])
                    OR payload#>>'{data,object,parent,subscription_details,subscription}' = ANY(%s::text[])
                    OR payload#>>'{data,object,parent,subscription_details,subscription,id}' = ANY(%s::text[])
                    OR payload#>>'{data,object,payment_intent}' = ANY(%s::text[])
                    OR payload#>>'{data,object,payment_intent,id}' = ANY(%s::text[])
                    OR payload#>>'{data,object,payment,payment_intent}' = ANY(%s::text[])
                ) ORDER BY event_id""",
            (event_ids, object_ids, order_ids, attempt_ids or [], subscription_ids, subscription_ids,
             subscription_ids, subscription_ids, payment_intent_ids,
             payment_intent_ids, payment_intent_ids),
        )
        return [dict(row) for row in await cur.fetchall()]


async def read_special_offer_conflict_sources(
    user_id: str, *, membership, conn: Any
) -> dict[str, Any]:
    """Read exact local source references in the existing caller-owned snapshot.

    These are block-time facts, not closure decisions. In particular an attempt
    row or a billing log is never converted into terminal evidence here.
    """
    member = membership or {}
    member_id = str(member["membership_id"]) if member.get("membership_id") else None
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """SELECT id, order_id, product_key, runtime_channel, provider,
                      stripe_customer_id, stripe_checkout_id, provider_created_at,
                      state, metadata->>'stripe_mode' AS provider_environment
                 FROM app.checkout_attempts WHERE user_id=%s ORDER BY id""",
            (user_id,),
        )
        attempts = []
        for row in await cur.fetchall():
            attempts.append(
                {
                    "attempt_id": str(row["id"]),
                    "order_id": str(row["order_id"]) if row["order_id"] else None,
                    "product_key": row["product_key"],
                    "runtime_channel": row["runtime_channel"],
                    "provider": row["provider"],
                    "customer_id": row["stripe_customer_id"],
                    "session_id": row["stripe_checkout_id"],
                    "state": row["state"],
                    "provider_environment": row["provider_environment"],
                    "provider_created_at": row["provider_created_at"].isoformat()
                    if row["provider_created_at"]
                    else None,
                    "terminal_evidence": None,
                }
            )
        grants = []
        if member_id and member.get("source") in {"coupon", "referral"}:
            await cur.execute(
                """SELECT id, step, created_at, info->>'source' AS source,
                          info->>'membership_id' AS membership_id,
                          info->>'referral_id' AS referral_id,
                          info->>'effective_at' AS effective_at,
                          info->>'granted_expires_at' AS granted_expires_at,
                          info->>'previous_expires_at' AS previous_expires_at,
                          (SELECT r.redeemed_by_user_id::text FROM app.referral_codes r
                            WHERE r.id::text=info->>'referral_id'
                              AND r.redeemed_by_user_id=app.billing_logs.user_id) AS redeemed_by_user_id
                     FROM app.billing_logs WHERE user_id=%s
                       AND info->>'membership_id'=%s AND info->>'source'=%s
                     ORDER BY id""",
                (user_id, member_id, member.get("source")),
            )
            for row in await cur.fetchall():
                grants.append(
                    {
                        "source_entity_type": "billing_grant_observation",
                        "source_entity_id": str(row["id"]),
                        **{
                            k: v.isoformat() if hasattr(v, "isoformat") else v
                            for k, v in row.items()
                            if k != "id"
                        },
                    }
                )
        if member_id and member.get("source") in {"invitation", "teacher_manual_grant"}:
            await cur.execute(
                """SELECT recipient_id, invitation_id, applied_user_id, applied_at,
                          applied_result#>>'{membership,membership_id}' AS membership_id,
                          applied_result#>>'{membership,source}' AS source,
                          applied_result#>>'{membership,result}' AS result,
                          applied_result#>>'{membership,expires_at}' AS expires_at
                     FROM app.teacher_student_import_recipients
                    WHERE applied_user_id=%s AND applied_result#>>'{membership,membership_id}'=%s
                    ORDER BY recipient_id""",
                (user_id, member_id),
            )
            for row in await cur.fetchall():
                grants.append(
                    {
                        "source_entity_type": "teacher_student_import_recipient",
                        "source_entity_id": str(row["recipient_id"]),
                        **{
                            k: v.isoformat()
                            if hasattr(v, "isoformat")
                            else str(v)
                            if v is not None
                            else None
                            for k, v in row.items()
                            if k != "recipient_id"
                        },
                    }
                )
            await cur.execute(
                """SELECT request_id, evidence_id, membership_id, created_at,
                          result->>'source' AS result_source
                     FROM app.teacher_membership_recovery_audit
                    WHERE user_id=%s AND membership_id=%s ORDER BY request_id""",
                (user_id, member_id),
            )
            for row in await cur.fetchall():
                grants.append(
                    {
                        "source_entity_type": "teacher_membership_recovery_audit",
                        "source_entity_id": str(row["request_id"]),
                        **{
                            k: v.isoformat()
                            if hasattr(v, "isoformat")
                            else str(v)
                            if v is not None
                            else None
                            for k, v in row.items()
                            if k != "request_id"
                        },
                    }
                )
    return {"attempts": attempts, "grants": grants}


async def read_special_offer_original_sources(user_id: str, *, provenance, conn: Any):
    """Resolve frozen references, including when the current member was replaced."""
    grant_sets = {}
    for conflict in provenance["conflicts"]:
        facts = conflict["facts"]
        if conflict["conflict_class"].startswith("S"):
            member = {"membership_id": facts.get("membership_id"), "source": facts.get("source")}
            key = (member["membership_id"], member["source"])
            if key not in grant_sets:
                grant_sets[key] = await read_special_offer_conflict_sources(
                    user_id, membership=member, conn=conn,
                )
    customer_ids = sorted({c["facts"].get("provider_customer_id")
                           for c in provenance["conflicts"]
                           if c["facts"].get("provider_customer_id")})
    subscription_ids = sorted({c["facts"].get("provider_subscription_id")
                               for c in provenance["conflicts"]
                               if c["facts"].get("provider_subscription_id")})
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            "SELECT * FROM app.checkout_attempts WHERE user_id=%s ORDER BY id FOR UPDATE",
            (user_id,),
        )
        attempts = [dict(row) for row in await cur.fetchall()]
        await cur.execute(
            """SELECT o.* FROM app.orders o
                WHERE o.user_id=%s OR o.stripe_customer_id=ANY(%s::text[])
                   OR o.provider_customer_id=ANY(%s::text[])
                   OR o.stripe_subscription_id=ANY(%s::text[])
                   OR o.provider_subscription_id=ANY(%s::text[])
                ORDER BY o.id FOR UPDATE""",
            (user_id, customer_ids, customer_ids, subscription_ids, subscription_ids),
        )
        commercial = [dict(row) for row in await cur.fetchall()]
        await cur.execute(
            "SELECT * FROM app.payments WHERE order_id=ANY(%s::uuid[]) ORDER BY id FOR UPDATE",
            ([o["id"] for o in commercial],),
        )
        paid = [dict(row) for row in await cur.fetchall()]
        for order in commercial:
            order["payments"] = [p for p in paid if p["order_id"] == order["id"]]
        await cur.execute(
            """SELECT user_id, customer_id FROM app.stripe_customers
                WHERE user_id=%s OR customer_id=ANY(%s::text[]) ORDER BY user_id FOR UPDATE""",
            (user_id, customer_ids),
        )
        customers = [dict(row) for row in await cur.fetchall()]
    return {"grants": grant_sets, "attempts": attempts,
            "orders": commercial, "customers": customers}
