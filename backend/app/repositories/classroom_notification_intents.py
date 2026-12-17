from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..db import pool


ClassroomNotificationIntentRow = dict[str, Any]
ClassroomNotificationIntentEventRow = dict[str, Any]


_INTENT_RETURNING = """
    id::text as intent_id,
    classroom_id::text as classroom_id,
    teacher_subject_id::text as teacher_subject_id,
    intent_type,
    intent_status,
    title,
    message,
    source_entity_type,
    source_entity_id::text as source_entity_id,
    request_id,
    request_fingerprint,
    dedup_key,
    audience_count,
    notification_count,
    delivery_count,
    preference_evaluation_status,
    rate_limit_key,
    rate_limit_status,
    reason_code,
    audit_metadata,
    queued_at,
    delivered_at,
    cancelled_at,
    unavailable_at,
    created_at,
    updated_at
"""


async def list_intents_for_classroom(
    *,
    classroom_id: str,
) -> list[ClassroomNotificationIntentRow]:
    query = f"""
        select {_INTENT_RETURNING}
          from app.classroom_notification_intents
         where classroom_id = %s::uuid
         order by created_at desc, id desc
         limit 25
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (classroom_id,))
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def get_intent_by_request_id(
    *,
    classroom_id: str,
    teacher_subject_id: str,
    request_id: str,
    conn: Any,
) -> ClassroomNotificationIntentRow | None:
    query = f"""
        select {_INTENT_RETURNING}
          from app.classroom_notification_intents
         where classroom_id = %s::uuid
           and teacher_subject_id = %s::uuid
           and request_id = %s
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (classroom_id, teacher_subject_id, request_id))
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_intent_for_update(
    *,
    classroom_id: str,
    intent_id: str,
    conn: Any,
) -> ClassroomNotificationIntentRow | None:
    query = f"""
        select {_INTENT_RETURNING}
          from app.classroom_notification_intents
         where classroom_id = %s::uuid
           and id = %s::uuid
         for update
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (classroom_id, intent_id))
        row = await cur.fetchone()
    return dict(row) if row else None


async def create_intent(
    *,
    classroom_id: str,
    teacher_subject_id: str,
    intent_type: str,
    intent_status: str,
    title: str,
    message: str | None,
    source_entity_type: str | None,
    source_entity_id: str | None,
    request_id: str,
    request_fingerprint: str,
    dedup_key: str,
    audience_count: int,
    notification_count: int,
    delivery_count: int,
    preference_evaluation_status: str,
    rate_limit_key: str,
    rate_limit_status: str,
    reason_code: str | None,
    audit_metadata: dict[str, Any] | None,
    conn: Any,
) -> ClassroomNotificationIntentRow:
    query = f"""
        insert into app.classroom_notification_intents (
            classroom_id,
            teacher_subject_id,
            intent_type,
            intent_status,
            title,
            message,
            source_entity_type,
            source_entity_id,
            request_id,
            request_fingerprint,
            dedup_key,
            audience_count,
            notification_count,
            delivery_count,
            preference_evaluation_status,
            rate_limit_key,
            rate_limit_status,
            reason_code,
            audit_metadata,
            queued_at,
            unavailable_at
        )
        values (
            %s::uuid,
            %s::uuid,
            %s,
            %s,
            %s,
            %s,
            %s,
            %s::uuid,
            %s,
            %s,
            %s,
            %s,
            %s,
            %s,
            %s,
            %s,
            %s,
            %s,
            %s::jsonb,
            case when %s = 'queued' then clock_timestamp() else null end,
            case when %s = 'unavailable' then clock_timestamp() else null end
        )
        returning {_INTENT_RETURNING}
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                classroom_id,
                teacher_subject_id,
                intent_type,
                intent_status,
                title,
                message,
                source_entity_type,
                source_entity_id,
                request_id,
                request_fingerprint,
                dedup_key,
                audience_count,
                notification_count,
                delivery_count,
                preference_evaluation_status,
                rate_limit_key,
                rate_limit_status,
                reason_code,
                Jsonb(audit_metadata or {}),
                intent_status,
                intent_status,
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - insert invariant
        raise RuntimeError("classroom notification intent insert returned no row")
    return dict(row)


async def update_intent_status(
    *,
    intent_id: str,
    classroom_id: str,
    intent_status: str,
    audience_count: int,
    notification_count: int,
    delivery_count: int,
    preference_evaluation_status: str,
    rate_limit_status: str,
    reason_code: str | None,
    audit_metadata: dict[str, Any] | None,
    conn: Any,
) -> ClassroomNotificationIntentRow:
    query = f"""
        update app.classroom_notification_intents
           set intent_status = %s,
               audience_count = %s,
               notification_count = %s,
               delivery_count = %s,
               preference_evaluation_status = %s,
               rate_limit_status = %s,
               reason_code = %s,
               audit_metadata = coalesce(audit_metadata, '{{}}'::jsonb)
                                || %s::jsonb,
               queued_at = case
                   when %s = 'queued' then coalesce(queued_at, clock_timestamp())
                   else queued_at
               end,
               delivered_at = case
                   when %s = 'delivered' then coalesce(delivered_at, clock_timestamp())
                   else delivered_at
               end,
               cancelled_at = case
                   when %s = 'cancelled' then coalesce(cancelled_at, clock_timestamp())
                   else cancelled_at
               end,
               unavailable_at = case
                   when %s = 'unavailable' then coalesce(unavailable_at, clock_timestamp())
                   else unavailable_at
               end
         where id = %s::uuid
           and classroom_id = %s::uuid
         returning {_INTENT_RETURNING}
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                intent_status,
                audience_count,
                notification_count,
                delivery_count,
                preference_evaluation_status,
                rate_limit_status,
                reason_code,
                Jsonb(audit_metadata or {}),
                intent_status,
                intent_status,
                intent_status,
                intent_status,
                intent_id,
                classroom_id,
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - locked row invariant
        raise RuntimeError("classroom notification intent update returned no row")
    return dict(row)


async def append_intent_event(
    *,
    intent_id: str,
    classroom_id: str,
    event_type: str,
    previous_status: str | None,
    next_status: str,
    actor_subject_id: str | None,
    reason_code: str | None,
    request_id: str | None,
    audit_metadata: dict[str, Any] | None,
    conn: Any,
) -> ClassroomNotificationIntentEventRow:
    query = """
        insert into app.classroom_notification_intent_events (
            intent_id,
            classroom_id,
            intent_event_sequence,
            event_type,
            previous_status,
            next_status,
            actor_subject_id,
            reason_code,
            request_id,
            audit_metadata
        )
        values (
            %s::uuid,
            %s::uuid,
            (
                select coalesce(max(existing.intent_event_sequence), 0) + 1
                from app.classroom_notification_intent_events as existing
                where existing.intent_id = %s::uuid
            ),
            %s,
            %s,
            %s,
            %s::uuid,
            %s,
            %s,
            %s::jsonb
        )
        returning
            id::text as id,
            intent_id::text as intent_id,
            classroom_id::text as classroom_id,
            event_sequence,
            intent_event_sequence,
            event_type,
            previous_status,
            next_status,
            actor_subject_id::text as actor_subject_id,
            reason_code,
            request_id,
            audit_metadata,
            occurred_at,
            created_at
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                intent_id,
                classroom_id,
                intent_id,
                event_type,
                previous_status,
                next_status,
                actor_subject_id,
                reason_code,
                request_id,
                Jsonb(audit_metadata or {}),
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - insert invariant
        raise RuntimeError("classroom notification intent event returned no row")
    return dict(row)


async def list_classroom_notification_audience(
    *,
    classroom_id: str,
    conn: Any,
) -> list[str]:
    query = """
        select distinct ce.user_id::text as user_id
          from app.classrooms as classroom
          join app.courses as course
            on course.course_group_id = classroom.course_group_id
          join app.course_enrollments as ce
            on ce.course_id = course.id
           and (
               ce.source = course.required_enrollment_source
               or (
                   course.required_enrollment_source =
                     'purchase'::app.course_enrollment_source
                   and ce.source in (
                     'invitation'::app.course_enrollment_source,
                     'teacher_manual_grant'::app.course_enrollment_source
                   )
               )
           )
          left join app.classroom_participants as participant
            on participant.classroom_id = classroom.id
           and participant.subject_id = ce.user_id
         where classroom.id = %s::uuid
           and classroom.lifecycle_status = 'active'
           and course.visibility = 'public'::app.course_visibility
           and coalesce(course.content_ready, false) is true
           and (
               participant.id is null
               or participant.participant_status not in (
                 'blocked',
                 'removed',
                 'archived'
               )
           )
         order by ce.user_id::text asc
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (classroom_id,))
        rows = await cur.fetchall()
    return [str(row["user_id"]) for row in rows]


async def count_recent_queueable_intents(
    *,
    classroom_id: str,
    teacher_subject_id: str,
    window_seconds: int,
    conn: Any,
) -> int:
    query = """
        select count(*)::integer as intent_count
          from app.classroom_notification_intents
         where classroom_id = %s::uuid
           and teacher_subject_id = %s::uuid
           and intent_status in ('pending', 'queued', 'delivered')
           and created_at >= clock_timestamp() - (%s::integer * interval '1 second')
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (classroom_id, teacher_subject_id, window_seconds))
        row = await cur.fetchone()
    return int(row["intent_count"] if row else 0)


async def suppress_pending_delivery_evidence(
    *,
    intent_id: str,
    conn: Any,
) -> int:
    query = """
        update app.notification_deliveries as delivery
           set status = 'suppressed',
               last_attempt_at = coalesce(last_attempt_at, clock_timestamp())
          from app.notifications as notification
         where delivery.notification_id = notification.id
           and notification.type = 'classroom_teacher_intent'
           and notification.payload_json ->> 'intent_id' = %s
           and delivery.status = 'pending'
    """
    async with conn.cursor() as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (intent_id,))
        return int(cur.rowcount or 0)
