from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..db import pool


CommunicationScheduleRow = dict[str, Any]
CommunicationScheduleEventRow = dict[str, Any]


_SCHEDULE_RETURNING = """
    id::text as communication_schedule_id,
    communication_intent_id::text as communication_intent_id,
    communication_campaign_id::text as communication_campaign_id,
    recipient_resolution_id::text as recipient_resolution_id,
    schedule_kind,
    schedule_status,
    due_at,
    not_before_at,
    not_after_at,
    durable_available_until_at,
    expires_at,
    recurrence,
    reminder_policy,
    cadence_ref,
    timing_refs,
    request_id,
    request_fingerprint,
    schedule_metadata,
    created_by_subject_id::text as created_by_subject_id,
    updated_by_subject_id::text as updated_by_subject_id,
    paused_at,
    due_marked_at,
    rescheduled_at,
    cancelled_at,
    expired_at,
    completed_at,
    created_at,
    updated_at
"""


_EVENT_RETURNING = """
    id::text as event_id,
    communication_schedule_id::text as communication_schedule_id,
    communication_intent_id::text as communication_intent_id,
    communication_campaign_id::text as communication_campaign_id,
    event_sequence,
    schedule_event_sequence,
    event_type,
    previous_schedule_status,
    next_schedule_status,
    actor_subject_id::text as actor_subject_id,
    reason_code,
    request_id,
    request_fingerprint,
    audit_metadata,
    occurred_at,
    created_at
"""


async def get_schedule_by_intent_for_update(
    *,
    communication_intent_id: str,
    conn: Any,
) -> CommunicationScheduleRow | None:
    query = f"""
        select {_SCHEDULE_RETURNING}
          from app.communication_schedules
         where communication_intent_id = %s::uuid
         for update
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (communication_intent_id,))
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_schedule_by_id_for_update(
    *,
    communication_schedule_id: str,
    conn: Any,
) -> CommunicationScheduleRow | None:
    query = f"""
        select {_SCHEDULE_RETURNING}
          from app.communication_schedules
         where id = %s::uuid
         for update
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (communication_schedule_id,))
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_schedule_by_id(
    *,
    communication_schedule_id: str,
) -> CommunicationScheduleRow | None:
    query = f"""
        select {_SCHEDULE_RETURNING}
          from app.communication_schedules
         where id = %s::uuid
         limit 1
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (communication_schedule_id,))
            row = await cur.fetchone()
    return dict(row) if row else None


async def upsert_schedule(
    *,
    communication_intent_id: str,
    communication_campaign_id: str | None,
    recipient_resolution_id: str | None,
    schedule_kind: str,
    schedule_status: str,
    due_at: Any,
    not_before_at: Any,
    not_after_at: Any,
    durable_available_until_at: Any,
    expires_at: Any,
    recurrence: dict[str, Any],
    reminder_policy: dict[str, Any],
    cadence_ref: dict[str, Any],
    timing_refs: dict[str, Any],
    request_id: str,
    request_fingerprint: str,
    schedule_metadata: dict[str, Any],
    created_or_updated_by_subject_id: str | None,
    conn: Any,
) -> CommunicationScheduleRow:
    query = f"""
        insert into app.communication_schedules (
            communication_intent_id,
            communication_campaign_id,
            recipient_resolution_id,
            schedule_kind,
            schedule_status,
            due_at,
            not_before_at,
            not_after_at,
            durable_available_until_at,
            expires_at,
            recurrence,
            reminder_policy,
            cadence_ref,
            timing_refs,
            request_id,
            request_fingerprint,
            schedule_metadata,
            created_by_subject_id,
            updated_by_subject_id,
            due_marked_at,
            rescheduled_at
        )
        values (
            %s::uuid,
            %s::uuid,
            %s::uuid,
            %s,
            %s,
            %s::timestamptz,
            %s::timestamptz,
            %s::timestamptz,
            %s::timestamptz,
            %s::timestamptz,
            %s::jsonb,
            %s::jsonb,
            %s::jsonb,
            %s::jsonb,
            %s,
            %s,
            %s::jsonb,
            %s::uuid,
            %s::uuid,
            case when %s = 'due' then clock_timestamp() else null end,
            case when %s = 'rescheduled' then clock_timestamp() else null end
        )
        on conflict (communication_intent_id)
        do update set
            communication_campaign_id = excluded.communication_campaign_id,
            recipient_resolution_id = excluded.recipient_resolution_id,
            schedule_kind = excluded.schedule_kind,
            schedule_status = excluded.schedule_status,
            due_at = excluded.due_at,
            not_before_at = excluded.not_before_at,
            not_after_at = excluded.not_after_at,
            durable_available_until_at = excluded.durable_available_until_at,
            expires_at = excluded.expires_at,
            recurrence = excluded.recurrence,
            reminder_policy = excluded.reminder_policy,
            cadence_ref = excluded.cadence_ref,
            timing_refs = excluded.timing_refs,
            request_id = excluded.request_id,
            request_fingerprint = excluded.request_fingerprint,
            schedule_metadata = excluded.schedule_metadata,
            updated_by_subject_id = excluded.updated_by_subject_id,
            due_marked_at = case
                when excluded.schedule_status = 'due' then clock_timestamp()
                else app.communication_schedules.due_marked_at
            end,
            rescheduled_at = case
                when app.communication_schedules.request_fingerprint <> excluded.request_fingerprint
                    then clock_timestamp()
                else app.communication_schedules.rescheduled_at
            end,
            cancelled_at = null,
            expired_at = null,
            completed_at = null,
            updated_at = clock_timestamp()
        returning {_SCHEDULE_RETURNING}
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                communication_intent_id,
                communication_campaign_id,
                recipient_resolution_id,
                schedule_kind,
                schedule_status,
                due_at,
                not_before_at,
                not_after_at,
                durable_available_until_at,
                expires_at,
                Jsonb(recurrence),
                Jsonb(reminder_policy),
                Jsonb(cadence_ref),
                Jsonb(timing_refs),
                request_id,
                request_fingerprint,
                Jsonb(schedule_metadata),
                created_or_updated_by_subject_id,
                created_or_updated_by_subject_id,
                schedule_status,
                schedule_status,
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - upsert invariant
        raise RuntimeError("communication schedule upsert returned no row")
    return dict(row)


async def update_schedule_status(
    *,
    communication_schedule_id: str,
    next_schedule_status: str,
    updated_by_subject_id: str | None,
    conn: Any,
) -> CommunicationScheduleRow | None:
    query = f"""
        update app.communication_schedules
           set schedule_status = %s,
               updated_by_subject_id = %s::uuid,
               updated_at = clock_timestamp(),
               due_marked_at = case
                   when %s = 'due' then coalesce(due_marked_at, clock_timestamp())
                   else due_marked_at
               end,
               paused_at = case
                   when %s = 'paused' then coalesce(paused_at, clock_timestamp())
                   else paused_at
               end,
               rescheduled_at = case
                   when %s = 'rescheduled' then coalesce(rescheduled_at, clock_timestamp())
                   else rescheduled_at
               end,
               cancelled_at = case
                   when %s = 'cancelled' then coalesce(cancelled_at, clock_timestamp())
                   else cancelled_at
               end,
               expired_at = case
                   when %s = 'expired' then coalesce(expired_at, clock_timestamp())
                   else expired_at
               end,
               completed_at = case
                   when %s = 'completed' then coalesce(completed_at, clock_timestamp())
                   else completed_at
               end
         where id = %s::uuid
         returning {_SCHEDULE_RETURNING}
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                next_schedule_status,
                updated_by_subject_id,
                next_schedule_status,
                next_schedule_status,
                next_schedule_status,
                next_schedule_status,
                next_schedule_status,
                next_schedule_status,
                communication_schedule_id,
            ),
        )
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_schedule_event_by_request_id(
    *,
    communication_schedule_id: str,
    request_id: str,
    conn: Any,
) -> CommunicationScheduleEventRow | None:
    query = f"""
        select {_EVENT_RETURNING}
          from app.communication_schedule_events
         where communication_schedule_id = %s::uuid
           and request_id = %s
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (communication_schedule_id, request_id))
        row = await cur.fetchone()
    return dict(row) if row else None


async def append_schedule_event(
    *,
    communication_schedule_id: str,
    communication_intent_id: str,
    communication_campaign_id: str | None,
    event_type: str,
    previous_schedule_status: str | None,
    next_schedule_status: str,
    actor_subject_id: str | None,
    reason_code: str | None,
    request_id: str | None,
    request_fingerprint: str | None,
    audit_metadata: dict[str, Any] | None,
    conn: Any,
) -> CommunicationScheduleEventRow:
    query = f"""
        insert into app.communication_schedule_events (
            communication_schedule_id,
            communication_intent_id,
            communication_campaign_id,
            schedule_event_sequence,
            event_type,
            previous_schedule_status,
            next_schedule_status,
            actor_subject_id,
            reason_code,
            request_id,
            request_fingerprint,
            audit_metadata
        )
        values (
            %s::uuid,
            %s::uuid,
            %s::uuid,
            (
                select coalesce(max(existing.schedule_event_sequence), 0) + 1
                  from app.communication_schedule_events as existing
                 where existing.communication_schedule_id = %s::uuid
            ),
            %s,
            %s,
            %s,
            %s::uuid,
            %s,
            %s,
            %s,
            %s::jsonb
        )
        returning {_EVENT_RETURNING}
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                communication_schedule_id,
                communication_intent_id,
                communication_campaign_id,
                communication_schedule_id,
                event_type,
                previous_schedule_status,
                next_schedule_status,
                actor_subject_id,
                reason_code,
                request_id,
                request_fingerprint,
                Jsonb(audit_metadata or {}),
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - insert invariant
        raise RuntimeError("communication schedule event insert returned no row")
    return dict(row)
