from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..db import pool


ClassroomRow = dict[str, Any]
ClassroomScheduleRow = dict[str, Any]
ClassroomSessionRow = dict[str, Any]
ClassroomSessionEventRow = dict[str, Any]
ClassroomParticipantRow = dict[str, Any]
ClassroomTeacherBoardRow = dict[str, Any]
ClassroomNextGatheringScheduleRow = dict[str, Any]
ClassroomSessionEvidenceRow = dict[str, Any]
HomeClassroomCandidateRow = dict[str, Any]
BookingCalendarScheduleRow = dict[str, Any]


async def create_classroom(
    *,
    course_group_id: str,
    course_id: str | None,
    lesson_id: str | None,
    owner_subject_id: str,
    created_by_subject_id: str,
    lifecycle_status: str,
    conn: Any,
) -> ClassroomRow:
    query = """
        insert into app.classrooms (
            course_group_id,
            course_id,
            lesson_id,
            owner_subject_id,
            created_by_subject_id,
            lifecycle_status
        )
        values (
            %s::uuid,
            %s::uuid,
            %s::uuid,
            %s::uuid,
            %s::uuid,
            %s
        )
        returning
            id::text as id,
            course_group_id::text as course_group_id,
            course_id::text as course_id,
            lesson_id::text as lesson_id,
            lifecycle_status::text as lifecycle_status
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                course_group_id,
                course_id,
                lesson_id,
                owner_subject_id,
                created_by_subject_id,
                lifecycle_status,
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - insert returning invariant
        raise RuntimeError("classroom create did not return a row")
    return dict(row)


async def create_active_teacher_participant(
    *,
    classroom_id: str,
    subject_id: str,
    created_by_subject_id: str,
    updated_by_subject_id: str,
    conn: Any,
) -> ClassroomParticipantRow:
    query = """
        insert into app.classroom_participants (
            classroom_id,
            subject_id,
            participant_role,
            participant_status,
            created_by_subject_id,
            updated_by_subject_id
        )
        values (
            %s::uuid,
            %s::uuid,
            'teacher',
            'active',
            %s::uuid,
            %s::uuid
        )
        on conflict (classroom_id, subject_id) do nothing
        returning
            id::text as id,
            classroom_id::text as classroom_id,
            subject_id::text as subject_id,
            participant_role::text as participant_role,
            participant_status::text as participant_status
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                classroom_id,
                subject_id,
                created_by_subject_id,
                updated_by_subject_id,
            ),
        )
        row = await cur.fetchone()
    if row is not None:
        return dict(row)

    participant = await get_participant_by_classroom_subject(
        classroom_id=classroom_id,
        subject_id=subject_id,
        conn=conn,
    )
    if (
        participant is None
        or participant.get("participant_role") != "teacher"
        or participant.get("participant_status") != "active"
    ):
        raise RuntimeError("active teacher participant seed conflict")
    return participant


async def get_participant_by_classroom_subject(
    *,
    classroom_id: str,
    subject_id: str,
    conn: Any | None = None,
) -> ClassroomParticipantRow | None:
    query = """
        select
            cp.id::text as id,
            cp.classroom_id::text as classroom_id,
            cp.subject_id::text as subject_id,
            cp.participant_role::text as participant_role,
            cp.participant_status::text as participant_status
        from app.classroom_participants as cp
        where cp.classroom_id = %s::uuid
          and cp.subject_id = %s::uuid
        limit 1
    """
    if conn is not None:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (classroom_id, subject_id))
            row = await cur.fetchone()
        return dict(row) if row else None

    async with pool.connection() as pool_conn:  # type: ignore[attr-defined]
        async with pool_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (classroom_id, subject_id))
            row = await cur.fetchone()
    return dict(row) if row else None


async def list_participants_by_classrooms_subject(
    *,
    classroom_ids: Sequence[str],
    subject_id: str,
) -> dict[str, ClassroomParticipantRow]:
    """The subject's existing participant row for each requested classroom."""
    keys = list(dict.fromkeys(str(value).strip() for value in classroom_ids if str(value).strip()))
    if not keys:
        return {}
    query = """
        select
            cp.id::text as id,
            cp.classroom_id::text as classroom_id,
            cp.subject_id::text as subject_id,
            cp.participant_role::text as participant_role,
            cp.participant_status::text as participant_status
        from app.classroom_participants as cp
        where cp.classroom_id = any(%s::uuid[])
          and cp.subject_id = %s::uuid
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (keys, subject_id))
            rows = await cur.fetchall()
    return {str(row["classroom_id"]): dict(row) for row in rows}


async def list_participants_for_classroom(
    *,
    classroom_id: str,
    conn: Any | None = None,
) -> list[ClassroomParticipantRow]:
    query = """
        select
            cp.id::text as id,
            cp.classroom_id::text as classroom_id,
            cp.subject_id::text as subject_id,
            cp.participant_role::text as participant_role,
            cp.participant_status::text as participant_status
        from app.classroom_participants as cp
        where cp.classroom_id = %s::uuid
        order by
            case cp.participant_role
                when 'teacher' then 0
                when 'learner' then 1
                else 2
            end,
            cp.created_at asc,
            cp.id asc
    """
    if conn is not None:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (classroom_id,))
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    async with pool.connection() as pool_conn:  # type: ignore[attr-defined]
        async with pool_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (classroom_id,))
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def create_schedule(
    *,
    schedule_id: str | None = None,
    classroom_id: str,
    title: str | None = None,
    description: str | None = None,
    scheduled_start_at: Any,
    scheduled_end_at: Any,
    schedule_status: str,
    conn: Any,
) -> ClassroomScheduleRow:
    query = """
        insert into app.classroom_schedules (
            id,
            classroom_id,
            title,
            description,
            scheduled_start_at,
            scheduled_end_at,
            schedule_status
        )
        values (
            coalesce(%s::uuid, gen_random_uuid()),
            %s::uuid,
            %s,
            %s,
            %s::timestamptz,
            %s::timestamptz,
            %s
        )
        returning
            id::text as id,
            classroom_id::text as classroom_id,
            title,
            description,
            scheduled_start_at,
            scheduled_end_at,
            schedule_status::text as schedule_status
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                schedule_id,
                classroom_id,
                title,
                description,
                scheduled_start_at,
                scheduled_end_at,
                schedule_status,
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - insert returning invariant
        raise RuntimeError("classroom schedule create did not return a row")
    return dict(row)


async def get_schedule_by_id_for_update(
    *,
    classroom_id: str,
    schedule_id: str,
    conn: Any,
) -> ClassroomScheduleRow | None:
    query = """
        select
            schedule_row.id::text as id,
            schedule_row.classroom_id::text as classroom_id,
            schedule_row.title,
            schedule_row.description,
            schedule_row.scheduled_start_at,
            schedule_row.scheduled_end_at,
            schedule_row.schedule_status::text as schedule_status,
            classroom_row.course_group_id::text as course_group_id,
            classroom_row.course_id::text as course_id,
            classroom_row.lesson_id::text as lesson_id,
            classroom_row.lifecycle_status::text as classroom_lifecycle_status
        from app.classroom_schedules as schedule_row
        join app.classrooms as classroom_row
          on classroom_row.id = schedule_row.classroom_id
        where schedule_row.classroom_id = %s::uuid
          and schedule_row.id = %s::uuid
        for update of schedule_row
        limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (classroom_id, schedule_id))
        row = await cur.fetchone()
    return dict(row) if row else None


async def update_schedule(
    *,
    classroom_id: str,
    schedule_id: str,
    title: str | None,
    description: str | None,
    scheduled_start_at: Any,
    scheduled_end_at: Any,
    conn: Any,
) -> ClassroomScheduleRow | None:
    query = """
        update app.classroom_schedules
           set title = %s,
               description = %s,
               scheduled_start_at = %s::timestamptz,
               scheduled_end_at = %s::timestamptz
         where classroom_id = %s::uuid
           and id = %s::uuid
         returning
            id::text as id,
            classroom_id::text as classroom_id,
            title,
            description,
            scheduled_start_at,
            scheduled_end_at,
            schedule_status::text as schedule_status
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                title,
                description,
                scheduled_start_at,
                scheduled_end_at,
                classroom_id,
                schedule_id,
            ),
        )
        row = await cur.fetchone()
    return dict(row) if row else None


async def update_schedule_status(
    *,
    classroom_id: str,
    schedule_id: str,
    schedule_status: str,
    conn: Any,
) -> ClassroomScheduleRow | None:
    query = """
        update app.classroom_schedules
           set schedule_status = %s
         where classroom_id = %s::uuid
           and id = %s::uuid
         returning
            id::text as id,
            classroom_id::text as classroom_id,
            title,
            description,
            scheduled_start_at,
            scheduled_end_at,
            schedule_status::text as schedule_status
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (schedule_status, classroom_id, schedule_id))
        row = await cur.fetchone()
    return dict(row) if row else None


async def create_session(
    *,
    classroom_id: str,
    schedule_id: str,
    lifecycle_status: str,
    conn: Any,
) -> ClassroomSessionRow:
    query = """
        insert into app.classroom_sessions (
            classroom_id,
            schedule_id,
            lifecycle_status
        )
        values (
            %s::uuid,
            %s::uuid,
            %s
        )
        returning
            id::text as id,
            classroom_id::text as classroom_id,
            schedule_id::text as schedule_id,
            lifecycle_status::text as lifecycle_status,
            started_at,
            ended_at,
            cancelled_at
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                classroom_id,
                schedule_id,
                lifecycle_status,
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - insert returning invariant
        raise RuntimeError("classroom session create did not return a row")
    return dict(row)


async def append_session_lifecycle_event(
    *,
    session_id: str,
    classroom_id: str,
    event_type: str,
    previous_lifecycle_status: str | None,
    next_lifecycle_status: str,
    actor_subject_id: str | None,
    reason_code: str | None = None,
    request_id: str | None = None,
    metadata: Mapping[str, Any] | None = None,
    conn: Any,
) -> ClassroomSessionEventRow:
    query = """
        insert into app.classroom_session_events (
            session_id,
            classroom_id,
            session_event_sequence,
            event_type,
            previous_lifecycle_status,
            next_lifecycle_status,
            actor_subject_id,
            reason_code,
            request_id,
            metadata
        )
        values (
            %s::uuid,
            %s::uuid,
            (
                select coalesce(max(existing.session_event_sequence), 0) + 1
                from app.classroom_session_events as existing
                where existing.session_id = %s::uuid
            ),
            %s,
            %s,
            %s,
            %s::uuid,
            %s,
            %s,
            coalesce(%s::jsonb, '{}'::jsonb)
        )
        returning
            id::text as id,
            session_id::text as session_id,
            classroom_id::text as classroom_id,
            event_type::text as event_type,
            previous_lifecycle_status::text as previous_lifecycle_status,
            next_lifecycle_status::text as next_lifecycle_status,
            session_event_sequence,
            occurred_at
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                session_id,
                classroom_id,
                session_id,
                event_type,
                previous_lifecycle_status,
                next_lifecycle_status,
                actor_subject_id,
                reason_code,
                request_id,
                Jsonb(dict(metadata)) if metadata else None,
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - insert returning invariant
        raise RuntimeError("classroom session event append did not return a row")
    return dict(row)


async def list_overtime_live_sessions(
    *,
    grace_minutes: int,
    absolute_cap_hours: int,
    limit: int,
    classroom_id: str | None = None,
    exclude_schedule_id: str | None = None,
    conn: Any | None = None,
) -> list[ClassroomSessionRow]:
    scope_clauses = ""
    scope_params: tuple[Any, ...] = ()
    if classroom_id is not None:
        scope_clauses += "\n          and session_row.classroom_id = %s::uuid"
        scope_params += (classroom_id,)
    if exclude_schedule_id is not None:
        scope_clauses += "\n          and session_row.schedule_id <> %s::uuid"
        scope_params += (exclude_schedule_id,)

    query = f"""
        select
            session_row.id::text as session_id,
            session_row.classroom_id::text as classroom_id,
            session_row.schedule_id::text as schedule_id,
            session_row.started_at,
            schedule_row.scheduled_end_at,
            (now() >= schedule_row.scheduled_end_at
                + make_interval(mins => %s)) as grace_bound_passed,
            (session_row.started_at is not null
                and now() >= session_row.started_at
                    + make_interval(hours => %s)) as absolute_cap_passed
        from app.classroom_sessions as session_row
        join app.classroom_schedules as schedule_row
          on schedule_row.id = session_row.schedule_id
         and schedule_row.classroom_id = session_row.classroom_id
        where session_row.lifecycle_status = 'live'
          and (
                now() >= schedule_row.scheduled_end_at
                    + make_interval(mins => %s)
             or (
                    session_row.started_at is not null
                and now() >= session_row.started_at
                        + make_interval(hours => %s)
                )
          ){scope_clauses}
        order by schedule_row.scheduled_end_at asc
        limit %s
    """
    params = (
        grace_minutes,
        absolute_cap_hours,
        grace_minutes,
        absolute_cap_hours,
        *scope_params,
        limit,
    )

    async def _execute(active_conn: Any) -> list[ClassroomSessionRow]:
        async with active_conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(query, params)
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    if conn is not None:
        return await _execute(conn)
    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        return await _execute(active_conn)


async def get_session_by_id(
    session_id: str,
) -> ClassroomSessionRow | None:
    query = """
        select
            session_row.id::text as id,
            session_row.classroom_id::text as classroom_id,
            session_row.schedule_id::text as schedule_id,
            session_row.lifecycle_status::text as lifecycle_status,
            session_row.started_at,
            session_row.ended_at,
            session_row.cancelled_at,
            classroom_row.course_group_id::text as course_group_id,
            classroom_row.course_id::text as course_id,
            classroom_row.lifecycle_status::text as classroom_lifecycle_status
        from app.classroom_sessions as session_row
        join app.classrooms as classroom_row
          on classroom_row.id = session_row.classroom_id
        where session_row.id = %s::uuid
        limit 1
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (session_id,))
            row = await cur.fetchone()
    return dict(row) if row else None


async def get_session_by_id_for_update(
    session_id: str,
    *,
    conn: Any,
) -> ClassroomSessionRow | None:
    query = """
        select
            session_row.id::text as id,
            session_row.classroom_id::text as classroom_id,
            session_row.schedule_id::text as schedule_id,
            session_row.lifecycle_status::text as lifecycle_status,
            session_row.started_at,
            session_row.ended_at,
            session_row.cancelled_at,
            classroom_row.course_group_id::text as course_group_id,
            classroom_row.course_id::text as course_id,
            classroom_row.lifecycle_status::text as classroom_lifecycle_status
        from app.classroom_sessions as session_row
        join app.classrooms as classroom_row
          on classroom_row.id = session_row.classroom_id
        where session_row.id = %s::uuid
        for update of session_row
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (session_id,))
        row = await cur.fetchone()
    return dict(row) if row else None


async def update_session_lifecycle_state(
    *,
    session_id: str,
    lifecycle_status: str,
    conn: Any,
) -> ClassroomSessionRow:
    query = """
        update app.classroom_sessions
           set lifecycle_status = %s,
               started_at = case
                   when %s = 'live' then clock_timestamp()
                   else started_at
               end,
               ended_at = case
                   when %s = 'ended' then clock_timestamp()
                   else ended_at
               end,
               cancelled_at = case
                   when %s = 'cancelled' then clock_timestamp()
                   else cancelled_at
               end
         where id = %s::uuid
         returning
            id::text as id,
            classroom_id::text as classroom_id,
            schedule_id::text as schedule_id,
            lifecycle_status::text as lifecycle_status,
            started_at,
            ended_at,
            cancelled_at
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                lifecycle_status,
                lifecycle_status,
                lifecycle_status,
                lifecycle_status,
                session_id,
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - locked row invariant
        raise RuntimeError("classroom session lifecycle update did not return a row")
    return dict(row)


async def get_session_lifecycle_event_by_request_id(
    *,
    session_id: str,
    request_id: str,
    conn: Any,
) -> ClassroomSessionEventRow | None:
    query = """
        select
            id::text as id,
            session_id::text as session_id,
            classroom_id::text as classroom_id,
            event_type::text as event_type,
            previous_lifecycle_status::text as previous_lifecycle_status,
            next_lifecycle_status::text as next_lifecycle_status,
            session_event_sequence,
            occurred_at
        from app.classroom_session_events
        where session_id = %s::uuid
          and request_id = %s
        limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (session_id, request_id))
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_classroom_by_id(classroom_id: str) -> ClassroomRow | None:
    query = """
        select
            c.id::text as id,
            c.course_group_id::text as course_group_id,
            c.course_id::text as course_id,
            c.lesson_id::text as lesson_id,
            c.lifecycle_status::text as lifecycle_status
        from app.classrooms as c
        where c.id = %s::uuid
        limit 1
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (classroom_id,))
            row = await cur.fetchone()
    return dict(row) if row else None


async def list_classrooms_by_ids(
    classroom_ids: Sequence[str],
) -> dict[str, ClassroomRow]:
    """Read the same lifecycle and identity facts as get_classroom_by_id."""
    keys = list(dict.fromkeys(str(value).strip() for value in classroom_ids if str(value).strip()))
    if not keys:
        return {}
    query = """
        select
            c.id::text as id,
            c.course_group_id::text as course_group_id,
            c.course_id::text as course_id,
            c.lesson_id::text as lesson_id,
            c.lifecycle_status::text as lifecycle_status
        from app.classrooms as c
        where c.id = any(%s::uuid[])
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (keys,))
            rows = await cur.fetchall()
    return {str(row["id"]): dict(row) for row in rows}


async def list_home_classroom_candidate_rows(
    *,
    subject_id: str,
    limit: int | None = 12,
) -> list[HomeClassroomCandidateRow]:
    normalized_limit = max(0, int(limit)) if limit is not None else None
    if normalized_limit == 0:
        return []
    limit_sql = "limit %s" if normalized_limit is not None else ""
    query = f"""
        with learner_course_families as (
            select
                c.course_group_id,
                max(ce.granted_at) as sort_at
            from app.course_enrollments as ce
            join app.courses as c
              on c.id = ce.course_id
            where ce.user_id = %s::uuid
              and ce.source in (
                  'purchase'::app.course_enrollment_source,
                  'intro'::app.course_enrollment_source,
                  'invitation'::app.course_enrollment_source,
                  'teacher_manual_grant'::app.course_enrollment_source
              )
              and c.visibility = 'public'::app.course_visibility
              and c.content_ready is true
            group by c.course_group_id
        ),
        teacher_course_families as (
            select
                cf.id as course_group_id,
                null::timestamptz as sort_at
            from app.course_families as cf
            where cf.teacher_id = %s::uuid
        ),
        candidate_course_families as (
            select course_group_id, max(sort_at) as sort_at
            from (
                select course_group_id, sort_at from learner_course_families
                union all
                select course_group_id, sort_at from teacher_course_families
            ) as candidates
            group by course_group_id
        )
        select
            classroom.id::text as classroom_id,
            classroom.course_group_id::text as course_group_id,
            cf.name as course_family_title,
            coalesce(candidates.sort_at, classroom.updated_at, classroom.created_at)
                as sort_at
        from candidate_course_families as candidates
        join app.classrooms as classroom
          on classroom.course_group_id = candidates.course_group_id
         and classroom.lifecycle_status = 'active'
        join app.course_families as cf
          on cf.id = classroom.course_group_id
        order by
            coalesce(candidates.sort_at, classroom.updated_at, classroom.created_at)
                desc nulls last,
            cf.name asc,
            classroom.id asc
        {limit_sql}
    """
    params: list[Any] = [subject_id, subject_id]
    if normalized_limit is not None:
        params.append(normalized_limit)
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, tuple(params))
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def get_current_classroom_by_course_group_id(
    course_group_id: str,
    *,
    conn: Any | None = None,
) -> ClassroomRow | None:
    query = """
        select
            c.id::text as id,
            c.course_group_id::text as course_group_id,
            c.course_id::text as course_id,
            c.lesson_id::text as lesson_id,
            c.lifecycle_status::text as lifecycle_status
        from app.classrooms as c
        where c.course_group_id = %s::uuid
          and c.lifecycle_status in ('draft', 'active')
        order by c.updated_at desc, c.id desc
        limit 2
    """
    if conn is not None:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (course_group_id,))
            rows = await cur.fetchall()
        if len(rows) > 1:
            raise RuntimeError("ambiguous current Course Family Classroom mapping")
        return dict(rows[0]) if rows else None

    async with pool.connection() as pool_conn:  # type: ignore[attr-defined]
        async with pool_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (course_group_id,))
            rows = await cur.fetchall()
    if len(rows) > 1:
        raise RuntimeError("ambiguous current Course Family Classroom mapping")
    return dict(rows[0]) if rows else None


async def get_current_teacher_board(
    classroom_id: str,
) -> ClassroomTeacherBoardRow | None:
    query = """
        select
            board.id::text as id,
            board.classroom_id::text as classroom_id,
            board.board_version,
            board.message,
            board.visibility::text as visibility,
            board.publication_status::text as publication_status,
            board.published_by_subject_id::text as published_by_subject_id,
            board.published_at,
            nullif(btrim(profile.display_name), '') as teacher_display_name,
            profile.avatar_media_id::text as teacher_avatar_media_id
        from app.classroom_teacher_board_versions as board
        left join app.profiles as profile
          on profile.user_id = board.published_by_subject_id
        where board.classroom_id = %s::uuid
          and board.publication_status = 'published'
        order by
            board.board_version desc,
            board.published_at desc,
            board.id desc
        limit 1
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (classroom_id,))
            row = await cur.fetchone()
    return dict(row) if row else None


async def append_teacher_board_version(
    *,
    classroom_id: str,
    message: str,
    visibility: str,
    published_by_subject_id: str,
    conn: Any,
) -> ClassroomTeacherBoardRow:
    query = """
        with locked_classroom as (
            select c.id
              from app.classrooms as c
             where c.id = %s::uuid
             for update
        ),
        next_version as (
            select coalesce(max(existing.board_version), 0) + 1 as board_version
              from locked_classroom
              left join app.classroom_teacher_board_versions as existing
                on existing.classroom_id = locked_classroom.id
        )
        insert into app.classroom_teacher_board_versions (
            classroom_id,
            board_version,
            message,
            visibility,
            publication_status,
            published_by_subject_id
        )
        select
            locked_classroom.id,
            next_version.board_version,
            %s,
            %s,
            'published',
            %s::uuid
        from locked_classroom, next_version
        returning
            id::text as id,
            classroom_id::text as classroom_id,
            board_version,
            message,
            visibility::text as visibility,
            publication_status::text as publication_status,
            published_by_subject_id::text as published_by_subject_id,
            published_at
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                classroom_id,
                message,
                visibility,
                published_by_subject_id,
            ),
        )
        row = await cur.fetchone()
    if row is None:
        raise RuntimeError("teacher board publish did not return a row")
    return dict(row)


async def append_teacher_board_removal_version(
    *,
    classroom_id: str,
    published_by_subject_id: str,
    conn: Any,
) -> ClassroomTeacherBoardRow | None:
    query = """
        with locked_classroom as (
            select c.id
              from app.classrooms as c
             where c.id = %s::uuid
             for update
        ),
        current_board as (
            select board.message
              from app.classroom_teacher_board_versions as board
              join locked_classroom
                on locked_classroom.id = board.classroom_id
             where board.publication_status = 'published'
               and board.visibility = 'visible'
             order by
                board.board_version desc,
                board.published_at desc,
                board.id desc
             limit 1
        ),
        next_version as (
            select coalesce(max(existing.board_version), 0) + 1 as board_version
              from locked_classroom
              left join app.classroom_teacher_board_versions as existing
                on existing.classroom_id = locked_classroom.id
        )
        insert into app.classroom_teacher_board_versions (
            classroom_id,
            board_version,
            message,
            visibility,
            publication_status,
            published_by_subject_id
        )
        select
            locked_classroom.id,
            next_version.board_version,
            current_board.message,
            'hidden',
            'published',
            %s::uuid
        from locked_classroom, next_version, current_board
        returning
            id::text as id,
            classroom_id::text as classroom_id,
            board_version,
            message,
            visibility::text as visibility,
            publication_status::text as publication_status,
            published_by_subject_id::text as published_by_subject_id,
            published_at
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (classroom_id, published_by_subject_id))
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_classroom_by_id_for_update(
    classroom_id: str,
    *,
    conn: Any,
) -> ClassroomRow | None:
    query = """
        select
            c.id::text as id,
            c.course_group_id::text as course_group_id,
            c.course_id::text as course_id,
            c.lesson_id::text as lesson_id,
            c.lifecycle_status::text as lifecycle_status
        from app.classrooms as c
        where c.id = %s::uuid
        for update
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (classroom_id,))
        row = await cur.fetchone()
    return dict(row) if row else None


async def list_schedules_for_classroom(
    classroom_id: str,
) -> list[ClassroomScheduleRow]:
    query = """
        select
            cs.id::text as id,
            cs.classroom_id::text as classroom_id,
            cs.title,
            cs.description,
            cs.scheduled_start_at,
            cs.scheduled_end_at,
            cs.schedule_status::text as schedule_status
        from app.classroom_schedules as cs
        where cs.classroom_id = %s::uuid
        order by
            cs.scheduled_start_at asc,
            cs.scheduled_end_at asc,
            cs.id asc
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (classroom_id,))
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def get_next_gathering_schedule(
    *,
    classroom_id: str,
    as_of: Any,
) -> ClassroomNextGatheringScheduleRow | None:
    query = """
        select
            cs.id::text as id,
            cs.classroom_id::text as classroom_id,
            exists (
                select 1 from app.gathering_audience_definitions d
                 where d.gathering_id = cs.id and d.definition_status = 'active'
                   and d.audience_type = 'dynamic_audience'
                   and d.criteria->>'dynamic_key' = 'all_registered_accounts'
            ) as all_registered_accounts,
            cs.title,
            cs.description,
            cs.scheduled_start_at,
            cs.scheduled_end_at,
            cs.schedule_status::text as schedule_status
        from app.classroom_schedules as cs
        where cs.classroom_id = %s::uuid
          and cs.schedule_status in ('scheduled', 'cancelled')
          and cs.scheduled_end_at > %s::timestamptz
        order by
            cs.scheduled_start_at asc,
            cs.scheduled_end_at asc,
            cs.id asc
        limit 1
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (classroom_id, as_of))
            row = await cur.fetchone()
    return dict(row) if row else None


async def list_booking_calendar_schedule_rows(
    *,
    range_start_at: Any,
    range_end_at: Any,
) -> list[BookingCalendarScheduleRow]:
    query = """
        select
            cs.id::text as booking_id,
            cs.classroom_id::text as classroom_id,
            c.owner_subject_id::text as teacher_id,
            cs.scheduled_start_at,
            cs.scheduled_end_at,
            cs.schedule_status::text as booking_status
        from app.classroom_schedules as cs
        join app.classrooms as c
          on c.id = cs.classroom_id
        where cs.schedule_status in ('scheduled', 'cancelled')
          and c.lifecycle_status <> 'archived'
          and cs.scheduled_start_at < %s::timestamptz
          and cs.scheduled_end_at > %s::timestamptz
        order by
            cs.scheduled_start_at asc,
            cs.scheduled_end_at asc,
            cs.id asc
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (range_end_at, range_start_at))
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def list_session_evidence_for_schedule(
    *,
    classroom_id: str,
    schedule_id: str,
    conn: Any | None = None,
) -> list[ClassroomSessionEvidenceRow]:
    query = """
        select
            session_row.id::text as id,
            session_row.classroom_id::text as classroom_id,
            session_row.schedule_id::text as schedule_id,
            session_row.lifecycle_status::text as lifecycle_status,
            session_row.started_at,
            session_row.ended_at,
            session_row.cancelled_at
        from app.classroom_sessions as session_row
        where session_row.classroom_id = %s::uuid
          and session_row.schedule_id = %s::uuid
        order by
            session_row.created_at asc,
            session_row.id asc
    """
    if conn is not None:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (classroom_id, schedule_id))
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    async with pool.connection() as pool_conn:  # type: ignore[attr-defined]
        async with pool_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (classroom_id, schedule_id))
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def list_session_evidence_for_schedule_for_update(
    *,
    classroom_id: str,
    schedule_id: str,
    conn: Any,
) -> list[ClassroomSessionEvidenceRow]:
    query = """
        select
            session_row.id::text as id,
            session_row.classroom_id::text as classroom_id,
            session_row.schedule_id::text as schedule_id,
            session_row.lifecycle_status::text as lifecycle_status,
            session_row.started_at,
            session_row.ended_at,
            session_row.cancelled_at
        from app.classroom_sessions as session_row
        where session_row.classroom_id = %s::uuid
          and session_row.schedule_id = %s::uuid
        order by
            session_row.created_at asc,
            session_row.id asc
        for update of session_row
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (classroom_id, schedule_id))
        rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def cancel_scheduled_sessions_for_schedule(
    *,
    classroom_id: str,
    schedule_id: str,
    conn: Any,
) -> list[ClassroomSessionRow]:
    query = """
        update app.classroom_sessions
           set lifecycle_status = 'cancelled',
               cancelled_at = clock_timestamp()
         where classroom_id = %s::uuid
           and schedule_id = %s::uuid
           and lifecycle_status in ('draft', 'scheduled')
         returning
            id::text as id,
            classroom_id::text as classroom_id,
            schedule_id::text as schedule_id,
            lifecycle_status::text as lifecycle_status,
            started_at,
            ended_at,
            cancelled_at
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (classroom_id, schedule_id))
        rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def list_sessions_for_classroom(
    classroom_id: str,
) -> list[ClassroomSessionRow]:
    query = """
        select
            session_row.id::text as id,
            session_row.classroom_id::text as classroom_id,
            session_row.schedule_id::text as schedule_id,
            schedule_row.title,
            schedule_row.description,
            schedule_row.scheduled_start_at,
            schedule_row.scheduled_end_at,
            session_row.lifecycle_status::text as lifecycle_status,
            session_row.started_at,
            session_row.ended_at,
            session_row.cancelled_at,
            latest_event.session_event_sequence as latest_session_event_sequence
        from app.classroom_sessions as session_row
        join app.classroom_schedules as schedule_row
          on schedule_row.id = session_row.schedule_id
         and schedule_row.classroom_id = session_row.classroom_id
        left join lateral (
            select event_row.session_event_sequence
            from app.classroom_session_events as event_row
            where event_row.session_id = session_row.id
              and event_row.classroom_id = session_row.classroom_id
            order by
                event_row.session_event_sequence desc,
                event_row.event_sequence desc
            limit 1
        ) as latest_event on true
        where session_row.classroom_id = %s::uuid
        order by
            schedule_row.scheduled_start_at asc,
            schedule_row.scheduled_end_at asc,
            session_row.id asc
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (classroom_id,))
            rows = await cur.fetchall()
    return [dict(row) for row in rows]
