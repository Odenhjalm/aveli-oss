"""Durable provider-attempt and campaign serialization persistence."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


_ADVISORY_LOCK_SEED = 749_219_841


async def acquire_campaign_serialization(conn: Any, *, campaign_id: str) -> None:
    """Acquire a session lock that survives the pre-handoff commit."""
    async with conn.cursor() as cur:
        await cur.execute(
            "select pg_advisory_lock(hashtextextended(%s, %s))",
            (campaign_id, _ADVISORY_LOCK_SEED),
        )
    await conn.commit()


async def release_campaign_serialization(conn: Any, *, campaign_id: str) -> None:
    """Release the exact session lock even after a failed transaction."""
    await conn.rollback()
    async with conn.cursor() as cur:
        await cur.execute(
            "select pg_advisory_unlock(hashtextextended(%s, %s))",
            (campaign_id, _ADVISORY_LOCK_SEED),
        )
        row = await cur.fetchone()
    await conn.commit()
    if row is None or row[0] is not True:
        raise RuntimeError("campaign serialization lock was not held")


async def list_pending_explicit_deliveries(
    conn: Any,
    *,
    limit: int,
    max_attempts: int,
) -> list[dict[str, Any]]:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """
            select delivery.id::text as delivery_id,
                   notification.id::text as notification_id,
                   notification.user_id::text as user_id,
                   notification.payload_json ->> 'campaign_id' as campaign_id,
                   notification.payload_json ->> 'occurrence_id' as occurrence_id
              from app.notification_deliveries as delivery
              join app.notifications as notification
                on notification.id = delivery.notification_id
              join app.auth_subjects as subject
                on subject.user_id = notification.user_id
               and coalesce(
                     to_jsonb(subject) ->> 'deletion_state',
                     'active'
                   ) = 'active'
             where delivery.channel = 'email'
               and delivery.status = 'pending'
               and delivery.attempts < %s
               and notification.type = 'teacher_offer_campaign'
               and notification.payload_json ? 'occurrence_id'
             order by delivery.attempts, delivery.id
             limit %s
            """,
            (max_attempts, max(1, int(limit))),
        )
        return [dict(row) for row in await cur.fetchall()]


async def lock_delivery_bundle(
    conn: Any,
    *,
    campaign_id: str,
    occurrence_id: str,
    delivery_id: str,
    user_id: str,
) -> dict[str, Any] | None:
    """Lock campaign → occurrence → delivery → recipient, in that order."""
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """
            select id::text as campaign_id,
                   lifecycle_status as campaign_status,
                   content_source_kind,
                   ends_at
              from app.teacher_offer_campaigns
             where id = %s::uuid
             for update
            """,
            (campaign_id,),
        )
        campaign = await cur.fetchone()
        if campaign is None:
            return None

        await cur.execute(
            """
            select id::text as occurrence_id,
                   lifecycle_status as occurrence_status,
                   due_at,
                   send_until_at
              from app.teacher_offer_campaign_occurrences
             where campaign_id = %s::uuid
               and id = %s::uuid
             for update
            """,
            (campaign_id, occurrence_id),
        )
        occurrence = await cur.fetchone()
        if occurrence is None:
            return None

        await cur.execute(
            """
            select delivery.id::text as delivery_id,
                   delivery.notification_id::text as notification_id,
                   delivery.channel,
                   delivery.status,
                   delivery.attempts,
                   notification.user_id::text as user_id,
                   notification.type as notification_type,
                   notification.payload_json,
                   notification.dedup_key
              from app.notification_deliveries as delivery
              join app.notifications as notification
                on notification.id = delivery.notification_id
             where delivery.id = %s::uuid
               and notification.user_id = %s::uuid
               and notification.payload_json ->> 'campaign_id' = %s
               and notification.payload_json ->> 'occurrence_id' = %s
             for update of delivery
            """,
            (delivery_id, user_id, campaign_id, occurrence_id),
        )
        delivery = await cur.fetchone()
        if delivery is None:
            return None

        await cur.execute(
            """
            select id::text as occurrence_recipient_id,
                   eligibility_outcome,
                   cancelled_at
              from app.teacher_offer_campaign_occurrence_recipients
             where campaign_id = %s::uuid
               and occurrence_id = %s::uuid
               and user_id = %s::uuid
               and notification_id = %s::uuid
             for update
            """,
            (campaign_id, occurrence_id, user_id, delivery["notification_id"]),
        )
        recipient = await cur.fetchone()
        if recipient is None:
            return None

    return {
        **dict(campaign),
        **dict(occurrence),
        **dict(delivery),
        **dict(recipient),
    }


async def read_open_attempt(
    conn: Any,
    *,
    delivery_id: str,
) -> dict[str, Any] | None:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """
            select id::text as attempt_id,
                   attempt_status,
                   provider_idempotency_key
              from app.teacher_offer_campaign_delivery_attempts
             where notification_delivery_id = %s::uuid
               and attempt_status in ('claimed', 'provider_handoff', 'indeterminate')
             order by attempt_number desc
             limit 1
             for update
            """,
            (delivery_id,),
        )
        row = await cur.fetchone()
    return dict(row) if row else None


async def create_provider_handoff(
    conn: Any,
    *,
    campaign_id: str,
    occurrence_id: str,
    occurrence_recipient_id: str,
    delivery_id: str,
    attempt_number: int,
    provider_name: str,
    idempotency_key: str,
    handoff_started_at: datetime,
) -> dict[str, Any]:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """
            insert into app.teacher_offer_campaign_delivery_attempts (
                campaign_id,
                occurrence_id,
                occurrence_recipient_id,
                notification_delivery_id,
                attempt_number,
                provider_name,
                provider_idempotency_key,
                attempt_status,
                metadata
            ) values (
                %s::uuid, %s::uuid, %s::uuid, %s::uuid, %s, %s, %s,
                'claimed', %s::jsonb
            )
            returning id::text as attempt_id
            """,
            (
                campaign_id,
                occurrence_id,
                occurrence_recipient_id,
                delivery_id,
                attempt_number,
                provider_name,
                idempotency_key,
                Jsonb({"executor": "notification_dispatcher"}),
            ),
        )
        row = await cur.fetchone()
        if row is None:
            raise RuntimeError("provider attempt insert returned no row")
        await cur.execute(
            """
            update app.teacher_offer_campaign_delivery_attempts
               set attempt_status = 'provider_handoff',
                   provider_handoff_started_at = %s
             where id = %s::uuid
               and attempt_status = 'claimed'
            """,
            (handoff_started_at, row["attempt_id"]),
        )
        if int(cur.rowcount or 0) != 1:
            raise RuntimeError("provider attempt handoff transition failed")
    return {
        "attempt_id": str(row["attempt_id"]),
        "attempt_number": attempt_number,
        "provider_name": provider_name,
        "idempotency_key": idempotency_key,
    }


async def resolve_provider_attempt(
    conn: Any,
    *,
    attempt_id: str,
    delivery_id: str,
    status: str,
    resolved_at: datetime,
    provider_message_id: str | None = None,
    failure_reason: str | None = None,
) -> None:
    if status not in {"provider_accepted", "failed", "indeterminate"}:
        raise ValueError("unsupported provider-attempt result")
    async with conn.cursor() as cur:
        if status == "provider_accepted":
            await cur.execute(
                """
                update app.teacher_offer_campaign_delivery_attempts
                   set attempt_status = 'provider_accepted',
                       provider_message_id = %s,
                       provider_accepted_at = %s,
                       resolved_at = %s
                 where id = %s::uuid
                   and attempt_status = 'provider_handoff'
                """,
                (provider_message_id, resolved_at, resolved_at, attempt_id),
            )
            delivery_status = "sent"
            error_text = None
        elif status == "failed":
            await cur.execute(
                """
                update app.teacher_offer_campaign_delivery_attempts
                   set attempt_status = 'failed',
                       failed_at = %s,
                       resolved_at = %s,
                       failure_reason = %s
                 where id = %s::uuid
                   and attempt_status = 'provider_handoff'
                """,
                (resolved_at, resolved_at, failure_reason, attempt_id),
            )
            delivery_status = "failed"
            error_text = failure_reason
        else:
            await cur.execute(
                """
                update app.teacher_offer_campaign_delivery_attempts
                   set attempt_status = 'indeterminate',
                       failure_reason = %s
                 where id = %s::uuid
                   and attempt_status = 'provider_handoff'
                """,
                (failure_reason, attempt_id),
            )
            delivery_status = "pending"
            error_text = failure_reason
        if int(cur.rowcount or 0) != 1:
            raise RuntimeError("provider attempt resolution lost its claim")
        await cur.execute(
            """
            update app.notification_deliveries
               set status = %s,
                   attempts = attempts + 1,
                   last_attempt_at = %s,
                   error_text = %s
             where id = %s::uuid
               and status = 'pending'
            """,
            (delivery_status, resolved_at, error_text, delivery_id),
        )
        if int(cur.rowcount or 0) != 1:
            raise RuntimeError("notification delivery resolution lost its claim")


async def finish_preflight_without_provider(
    conn: Any,
    *,
    delivery_id: str,
    status: str,
    error_text: str | None,
    resolved_at: datetime,
) -> bool:
    if status == "deferred":
        return False
    delivery_status = "suppressed" if status == "suppressed" else "failed"
    attempted = status != "suppressed"
    async with conn.cursor() as cur:
        await cur.execute(
            """
            update app.notification_deliveries
               set status = %s,
                   attempts = attempts + %s,
                   last_attempt_at = case when %s then %s else last_attempt_at end,
                   error_text = %s
             where id = %s::uuid
               and status = 'pending'
            """,
            (delivery_status, int(attempted), attempted, resolved_at, error_text, delivery_id),
        )
        return int(cur.rowcount or 0) == 1


async def has_indeterminate_campaign_work(conn: Any, *, campaign_id: str) -> bool:
    async with conn.cursor() as cur:
        await cur.execute(
            """
            select exists (
              select 1
                from app.teacher_offer_campaign_delivery_attempts
               where campaign_id = %s::uuid
                 and attempt_status in ('claimed', 'provider_handoff', 'indeterminate')
            )
            """,
            (campaign_id,),
        )
        row = await cur.fetchone()
    return bool(row and row[0])


async def cancel_actionable_occurrences_and_deliveries(
    conn: Any,
    *,
    campaign_id: str,
    actor_id: str,
    cancelled_at: datetime,
) -> dict[str, int]:
    async with conn.cursor() as cur:
        await cur.execute(
            """
            update app.teacher_offer_campaign_occurrences
               set lifecycle_status = 'cancelled',
                   cancelled_at = %s
             where campaign_id = %s::uuid
               and lifecycle_status in ('planned', 'materialized')
               and draft_removed_at is null
            """,
            (cancelled_at, campaign_id),
        )
        occurrences = int(cur.rowcount or 0)
        await cur.execute(
            """
            update app.notification_deliveries as delivery
               set status = 'suppressed',
                   last_attempt_at = %s,
                   error_text = 'teacher_cancelled_campaign'
              from app.notifications as notification
              join app.teacher_offer_campaign_occurrence_recipients as recipient
                on recipient.notification_id = notification.id
             where delivery.notification_id = notification.id
               and recipient.campaign_id = %s::uuid
               and delivery.status = 'pending'
            """,
            (cancelled_at, campaign_id),
        )
        deliveries = int(cur.rowcount or 0)
        await cur.execute(
            """
            update app.teacher_offer_campaign_occurrence_recipients as recipient
               set cancelled_at = %s,
                   cancellation_reason = 'teacher_cancelled_campaign'
              from app.teacher_offer_campaign_occurrences as occurrence
             where recipient.campaign_id = %s::uuid
               and occurrence.campaign_id = recipient.campaign_id
               and occurrence.id = recipient.occurrence_id
               and occurrence.lifecycle_status = 'cancelled'
               and recipient.cancelled_at is null
            """,
            (cancelled_at, campaign_id),
        )
        recipients = int(cur.rowcount or 0)
        await cur.execute(
            """
            update app.teacher_offer_campaigns
               set lifecycle_status = 'cancelled',
                   cancelled_at = %s,
                   cancelled_by = %s::uuid,
                   cancellation_reason = 'teacher_cancelled_campaign',
                   cancellation_source_status = 'sending'
             where id = %s::uuid
               and lifecycle_status = 'sending'
               and content_source_kind = 'occurrence'
            """,
            (cancelled_at, actor_id, campaign_id),
        )
        if int(cur.rowcount or 0) != 1:
            raise RuntimeError("campaign cancellation transition lost its state")
    return {
        "occurrences_cancelled": occurrences,
        "deliveries_suppressed": deliveries,
        "recipients_cancelled": recipients,
    }


__all__ = [
    "acquire_campaign_serialization",
    "cancel_actionable_occurrences_and_deliveries",
    "create_provider_handoff",
    "finish_preflight_without_provider",
    "has_indeterminate_campaign_work",
    "list_pending_explicit_deliveries",
    "lock_delivery_bundle",
    "read_open_attempt",
    "release_campaign_serialization",
    "resolve_provider_attempt",
]
