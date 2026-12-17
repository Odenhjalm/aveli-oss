from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..db import pool


RecipientResolutionRow = dict[str, Any]
CommunicationRecipientRow = dict[str, Any]
RecipientResolutionEventRow = dict[str, Any]
RecipientCandidateRow = dict[str, Any]


_RESOLUTION_RETURNING = """
    id::text as recipient_resolution_id,
    communication_intent_id::text as communication_intent_id,
    communication_campaign_id::text as communication_campaign_id,
    source_kind,
    source_refs,
    source_fingerprint,
    resolution_status,
    recipient_count,
    excluded_recipient_count,
    request_id,
    request_fingerprint,
    resolution_metadata,
    failure_code,
    failure_detail,
    resolved_by_subject_id::text as resolved_by_subject_id,
    resolved_at,
    stale_at,
    failed_at,
    superseded_at,
    created_at,
    updated_at
"""


_RECIPIENT_RETURNING = """
    id::text as communication_recipient_id,
    recipient_resolution_id::text as recipient_resolution_id,
    communication_intent_id::text as communication_intent_id,
    subject_id::text as subject_id,
    recipient_role,
    recipient_state,
    resolution_reason,
    exclusion_reason,
    source_authority,
    evidence_refs,
    source_snapshot,
    created_at,
    updated_at
"""


_EVENT_RETURNING = """
    id::text as event_id,
    recipient_resolution_id::text as recipient_resolution_id,
    communication_intent_id::text as communication_intent_id,
    communication_campaign_id::text as communication_campaign_id,
    event_sequence,
    resolution_event_sequence,
    event_type,
    previous_resolution_status,
    next_resolution_status,
    actor_subject_id::text as actor_subject_id,
    request_id,
    request_fingerprint,
    source_fingerprint,
    audit_metadata,
    occurred_at,
    created_at
"""


async def get_resolution_by_intent_for_update(
    *,
    communication_intent_id: str,
    conn: Any,
) -> RecipientResolutionRow | None:
    query = f"""
        select {_RESOLUTION_RETURNING}
          from app.communication_recipient_resolutions
         where communication_intent_id = %s::uuid
         for update
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (communication_intent_id,))
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_resolution_by_intent(
    *,
    communication_intent_id: str,
) -> RecipientResolutionRow | None:
    query = f"""
        select {_RESOLUTION_RETURNING}
          from app.communication_recipient_resolutions
         where communication_intent_id = %s::uuid
         limit 1
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (communication_intent_id,))
            row = await cur.fetchone()
    return dict(row) if row else None


async def upsert_resolution(
    *,
    communication_intent_id: str,
    communication_campaign_id: str | None,
    source_kind: str,
    source_refs: dict[str, Any],
    source_fingerprint: str,
    resolution_status: str,
    recipient_count: int,
    excluded_recipient_count: int,
    request_id: str,
    request_fingerprint: str,
    resolution_metadata: dict[str, Any],
    failure_code: str | None,
    failure_detail: str | None,
    resolved_by_subject_id: str | None,
    conn: Any,
) -> RecipientResolutionRow:
    query = f"""
        insert into app.communication_recipient_resolutions (
            communication_intent_id,
            communication_campaign_id,
            source_kind,
            source_refs,
            source_fingerprint,
            resolution_status,
            recipient_count,
            excluded_recipient_count,
            request_id,
            request_fingerprint,
            resolution_metadata,
            failure_code,
            failure_detail,
            resolved_by_subject_id,
            resolved_at,
            stale_at,
            failed_at,
            superseded_at
        )
        values (
            %s::uuid,
            %s::uuid,
            %s,
            %s::jsonb,
            %s,
            %s,
            %s,
            %s,
            %s,
            %s,
            %s::jsonb,
            %s,
            %s,
            %s::uuid,
            clock_timestamp(),
            null,
            case when %s = 'failed' then clock_timestamp() else null end,
            null
        )
        on conflict (communication_intent_id)
        do update set
            communication_campaign_id = excluded.communication_campaign_id,
            source_kind = excluded.source_kind,
            source_refs = excluded.source_refs,
            source_fingerprint = excluded.source_fingerprint,
            resolution_status = excluded.resolution_status,
            recipient_count = excluded.recipient_count,
            excluded_recipient_count = excluded.excluded_recipient_count,
            request_id = excluded.request_id,
            request_fingerprint = excluded.request_fingerprint,
            resolution_metadata = excluded.resolution_metadata,
            failure_code = excluded.failure_code,
            failure_detail = excluded.failure_detail,
            resolved_by_subject_id = excluded.resolved_by_subject_id,
            resolved_at = clock_timestamp(),
            stale_at = null,
            failed_at = case
                when excluded.resolution_status = 'failed' then clock_timestamp()
                else null
            end,
            superseded_at = null,
            updated_at = clock_timestamp()
        returning {_RESOLUTION_RETURNING}
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                communication_intent_id,
                communication_campaign_id,
                source_kind,
                Jsonb(source_refs),
                source_fingerprint,
                resolution_status,
                recipient_count,
                excluded_recipient_count,
                request_id,
                request_fingerprint,
                Jsonb(resolution_metadata),
                failure_code,
                failure_detail,
                resolved_by_subject_id,
                resolution_status,
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - upsert invariant
        raise RuntimeError("recipient resolution upsert returned no row")
    return dict(row)


async def replace_recipients(
    *,
    recipient_resolution_id: str,
    communication_intent_id: str,
    recipients: tuple[dict[str, Any], ...],
    conn: Any,
) -> list[CommunicationRecipientRow]:
    delete_query = """
        delete from app.communication_recipients
         where recipient_resolution_id = %s::uuid
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(delete_query, (recipient_resolution_id,))

    inserted: list[CommunicationRecipientRow] = []
    insert_query = f"""
        insert into app.communication_recipients (
            recipient_resolution_id,
            communication_intent_id,
            subject_id,
            recipient_role,
            recipient_state,
            resolution_reason,
            exclusion_reason,
            source_authority,
            evidence_refs,
            source_snapshot
        )
        values (
            %s::uuid,
            %s::uuid,
            %s::uuid,
            %s,
            %s,
            %s,
            %s,
            %s,
            %s::jsonb,
            %s::jsonb
        )
        returning {_RECIPIENT_RETURNING}
    """
    for recipient in recipients:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                insert_query,
                (
                    recipient_resolution_id,
                    communication_intent_id,
                    recipient["subject_id"],
                    recipient["recipient_role"],
                    recipient["recipient_state"],
                    recipient["resolution_reason"],
                    recipient.get("exclusion_reason"),
                    recipient["source_authority"],
                    Jsonb(recipient.get("evidence_refs") or {}),
                    Jsonb(recipient.get("source_snapshot") or {}),
                ),
            )
            row = await cur.fetchone()
        if row is None:  # pragma: no cover - insert invariant
            raise RuntimeError("communication recipient insert returned no row")
        inserted.append(dict(row))
    return inserted


async def list_recipients_for_resolution(
    *,
    recipient_resolution_id: str,
    conn: Any | None = None,
) -> list[CommunicationRecipientRow]:
    query = f"""
        select {_RECIPIENT_RETURNING}
          from app.communication_recipients
         where recipient_resolution_id = %s::uuid
         order by subject_id::text asc, recipient_role asc
    """

    async def _execute(active_conn: Any) -> list[CommunicationRecipientRow]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (recipient_resolution_id,))
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        return await _execute(active_conn)


async def get_event_by_request_id(
    *,
    communication_intent_id: str,
    request_id: str,
    conn: Any,
) -> RecipientResolutionEventRow | None:
    query = f"""
        select {_EVENT_RETURNING}
          from app.communication_recipient_resolution_events
         where communication_intent_id = %s::uuid
           and request_id = %s
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (communication_intent_id, request_id))
        row = await cur.fetchone()
    return dict(row) if row else None


async def append_resolution_event(
    *,
    recipient_resolution_id: str | None,
    communication_intent_id: str,
    communication_campaign_id: str | None,
    event_type: str,
    previous_resolution_status: str | None,
    next_resolution_status: str,
    actor_subject_id: str | None,
    request_id: str | None,
    request_fingerprint: str | None,
    source_fingerprint: str | None,
    audit_metadata: dict[str, Any] | None,
    conn: Any,
) -> RecipientResolutionEventRow:
    query = f"""
        insert into app.communication_recipient_resolution_events (
            recipient_resolution_id,
            communication_intent_id,
            communication_campaign_id,
            resolution_event_sequence,
            event_type,
            previous_resolution_status,
            next_resolution_status,
            actor_subject_id,
            request_id,
            request_fingerprint,
            source_fingerprint,
            audit_metadata
        )
        values (
            %s::uuid,
            %s::uuid,
            %s::uuid,
            (
                select coalesce(max(existing.resolution_event_sequence), 0) + 1
                  from app.communication_recipient_resolution_events as existing
                 where existing.communication_intent_id = %s::uuid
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
                recipient_resolution_id,
                communication_intent_id,
                communication_campaign_id,
                communication_intent_id,
                event_type,
                previous_resolution_status,
                next_resolution_status,
                actor_subject_id,
                request_id,
                request_fingerprint,
                source_fingerprint,
                Jsonb(audit_metadata or {}),
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - insert invariant
        raise RuntimeError("recipient resolution event insert returned no row")
    return dict(row)


async def list_explicit_user_recipients(
    *,
    subject_ids: tuple[str, ...],
    conn: Any,
) -> list[RecipientCandidateRow]:
    query = """
        select subject.user_id::text as subject_id,
               'user_identity_authority'::text as source_authority
          from app.auth_subjects as subject
         where subject.user_id = any(%s::uuid[])
         order by subject.user_id::text asc
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (list(subject_ids),))
        rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def list_teacher_selected_user_recipients(
    *,
    teacher_subject_id: str,
    subject_ids: tuple[str, ...],
    conn: Any,
) -> list[RecipientCandidateRow]:
    query = """
        select distinct subject.user_id::text as subject_id,
               'teacher_selection_authority'::text as source_authority
          from app.auth_subjects as subject
         where subject.user_id = any(%s::uuid[])
         order by subject.user_id::text asc
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (list(subject_ids),))
        rows = await cur.fetchall()
    return [
        {
            **dict(row),
            "source_snapshot": {"teacher_subject_id": teacher_subject_id},
        }
        for row in rows
    ]


async def list_gathering_audience_recipients(
    *,
    gathering_id: str,
    conn: Any,
) -> list[RecipientCandidateRow]:
    query = """
        select distinct learner.learner_subject_id::text as subject_id,
               learner.reason_code as resolution_reason,
               'gathering_audience_resolution_authority'::text as source_authority,
               jsonb_build_object(
                 'gathering_id', learner.gathering_id::text,
                 'audience_definition_id', learner.audience_definition_id::text,
                 'audience_resolution_id', learner.resolution_id::text
               ) as source_snapshot
          from app.gathering_audience_resolution_learners as learner
          join app.gathering_audience_resolutions as resolution
            on resolution.id = learner.resolution_id
           and resolution.resolution_status = 'current'
         where learner.gathering_id = %s::uuid
           and learner.eligibility_state = 'eligible'
         order by learner.learner_subject_id::text asc
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (gathering_id,))
        rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def list_audience_resolution_recipients(
    *,
    audience_resolution_id: str,
    conn: Any,
) -> list[RecipientCandidateRow]:
    query = """
        select distinct learner.learner_subject_id::text as subject_id,
               learner.reason_code as resolution_reason,
               'gathering_audience_resolution_authority'::text as source_authority,
               jsonb_build_object(
                 'gathering_id', learner.gathering_id::text,
                 'audience_definition_id', learner.audience_definition_id::text,
                 'audience_resolution_id', learner.resolution_id::text
               ) as source_snapshot
          from app.gathering_audience_resolution_learners as learner
          join app.gathering_audience_resolutions as resolution
            on resolution.id = learner.resolution_id
           and resolution.resolution_status = 'current'
         where learner.resolution_id = %s::uuid
           and learner.eligibility_state = 'eligible'
         order by learner.learner_subject_id::text asc
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (audience_resolution_id,))
        rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def list_membership_cohort_recipients(
    *,
    membership_statuses: tuple[str, ...],
    conn: Any,
) -> list[RecipientCandidateRow]:
    query = """
        select distinct membership.user_id::text as subject_id,
               'membership_cohort'::text as resolution_reason,
               'membership_authority'::text as source_authority,
               jsonb_build_object('membership_status', membership.status) as source_snapshot
          from app.memberships as membership
         where membership.status = any(%s::text[])
         order by membership.user_id::text asc
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (list(membership_statuses),))
        rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def list_course_enrollment_recipients(
    *,
    course_ids: tuple[str, ...],
    conn: Any,
) -> list[RecipientCandidateRow]:
    query = """
        select distinct enrollment.user_id::text as subject_id,
               'course_enrollment'::text as resolution_reason,
               'enrollment_authority'::text as source_authority,
               jsonb_build_object('course_id', enrollment.course_id::text) as source_snapshot
          from app.course_enrollments as enrollment
         where enrollment.course_id = any(%s::uuid[])
         order by enrollment.user_id::text asc
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (list(course_ids),))
        rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def list_course_family_recipients(
    *,
    course_family_ids: tuple[str, ...],
    conn: Any,
) -> list[RecipientCandidateRow]:
    query = """
        select distinct enrollment.user_id::text as subject_id,
               'course_family_enrollment'::text as resolution_reason,
               'course_family_authority'::text as source_authority,
               jsonb_build_object('course_family_id', course.course_group_id::text)
                 as source_snapshot
          from app.courses as course
          join app.course_enrollments as enrollment
            on enrollment.course_id = course.id
         where course.course_group_id = any(%s::uuid[])
         order by enrollment.user_id::text asc
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (list(course_family_ids),))
        rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def list_classroom_recipients(
    *,
    classroom_ids: tuple[str, ...],
    conn: Any,
) -> list[RecipientCandidateRow]:
    query = """
        select distinct enrollment.user_id::text as subject_id,
               'classroom_enrollment'::text as resolution_reason,
               'classroom_authority'::text as source_authority,
               jsonb_build_object('classroom_id', classroom.id::text) as source_snapshot
          from app.classrooms as classroom
          join app.courses as course
            on course.course_group_id = classroom.course_group_id
          join app.course_enrollments as enrollment
            on enrollment.course_id = course.id
         where classroom.id = any(%s::uuid[])
           and classroom.lifecycle_status = 'active'
         order by enrollment.user_id::text asc
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (list(classroom_ids),))
        rows = await cur.fetchall()
    return [dict(row) for row in rows]
