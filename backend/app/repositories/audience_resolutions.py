from __future__ import annotations

from typing import Any, Sequence

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..db import pool


ResolutionRow = dict[str, Any]
ResolutionClassroomRow = dict[str, Any]
ResolutionLearnerRow = dict[str, Any]
ResolutionEventRow = dict[str, Any]
AudienceContextRow = dict[str, Any]


_RESOLUTION_RETURNING = """
    id::text as resolution_id,
    gathering_id::text as gathering_id,
    audience_definition_id::text as audience_definition_id,
    resolution_status,
    audience_type,
    criteria_fingerprint,
    input_fingerprint,
    request_id,
    request_fingerprint,
    eligible_classroom_count,
    eligible_learner_count,
    failure_code,
    failure_detail,
    resolution_metadata,
    resolved_by_subject_id::text as resolved_by_subject_id,
    resolved_at,
    stale_at,
    created_at,
    updated_at
"""


_CLASSROOM_RETURNING = """
    id::text as eligibility_id,
    resolution_id::text as resolution_id,
    gathering_id::text as gathering_id,
    audience_definition_id::text as audience_definition_id,
    classroom_id::text as classroom_id,
    eligibility_state,
    reason_code,
    source_authority,
    source_snapshot,
    created_at
"""


_LEARNER_RETURNING = """
    id::text as eligibility_id,
    resolution_id::text as resolution_id,
    gathering_id::text as gathering_id,
    audience_definition_id::text as audience_definition_id,
    learner_subject_id::text as learner_subject_id,
    eligibility_state,
    reason_code,
    source_authority,
    source_snapshot,
    created_at
"""


# The learner predicate, written once.
#
# `list_learners_for_classrooms` is what the CG.3 resolver runs, and
# `list_learner_provenance_for_classrooms` is what the teacher's audience
# preview reads. They must select the same people or the preview would confirm
# an audience the resolution does not produce, so the `from`/`where` body lives
# here and both interpolate it rather than restating it.
_CLASSROOM_LEARNER_SCOPE = """
      from app.classrooms as classroom
      join app.courses as course
        on course.course_group_id = classroom.course_group_id
       and course.teacher_id = classroom.owner_subject_id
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
     where classroom.id = any(%s::uuid[])
       and classroom.owner_subject_id = %s::uuid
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
"""


_EVENT_RETURNING = """
    id::text as event_id,
    resolution_id::text as resolution_id,
    gathering_id::text as gathering_id,
    audience_definition_id::text as audience_definition_id,
    event_sequence,
    resolution_event_sequence,
    event_type,
    previous_resolution_status,
    next_resolution_status,
    actor_subject_id::text as actor_subject_id,
    request_id,
    request_fingerprint,
    input_fingerprint,
    event_metadata,
    occurred_at,
    created_at
"""


async def get_audience_context_for_update(
    *,
    gathering_id: str,
    conn: Any,
) -> AudienceContextRow | None:
    query = """
        select
            gathering.id::text as gathering_id,
            gathering.teacher_subject_id::text as teacher_subject_id,
            gathering.lifecycle_status as gathering_lifecycle_status,
            gathering.visibility_status as gathering_visibility_status,
            audience.id::text as audience_definition_id,
            audience.audience_type,
            audience.criteria,
            audience.criteria_fingerprint,
            audience.definition_status
          from app.gatherings as gathering
          join app.gathering_audience_definitions as audience
            on audience.gathering_id = gathering.id
           and audience.definition_status = 'active'
         where gathering.id = %s::uuid
         for update of gathering, audience
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (gathering_id,))
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_audience_context(
    *,
    gathering_id: str,
) -> AudienceContextRow | None:
    query = """
        select
            gathering.id::text as gathering_id,
            gathering.teacher_subject_id::text as teacher_subject_id,
            gathering.lifecycle_status as gathering_lifecycle_status,
            gathering.visibility_status as gathering_visibility_status,
            audience.id::text as audience_definition_id,
            audience.audience_type,
            audience.criteria,
            audience.criteria_fingerprint,
            audience.definition_status
          from app.gatherings as gathering
          join app.gathering_audience_definitions as audience
            on audience.gathering_id = gathering.id
           and audience.definition_status = 'active'
         where gathering.id = %s::uuid
         limit 1
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (gathering_id,))
            row = await cur.fetchone()
    return dict(row) if row else None


async def get_resolution_for_update(
    *,
    audience_definition_id: str,
    conn: Any,
) -> ResolutionRow | None:
    query = f"""
        select {_RESOLUTION_RETURNING}
          from app.gathering_audience_resolutions
         where audience_definition_id = %s::uuid
         for update
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (audience_definition_id,))
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_current_resolution(
    *,
    audience_definition_id: str,
) -> ResolutionRow | None:
    query = f"""
        select {_RESOLUTION_RETURNING}
          from app.gathering_audience_resolutions
         where audience_definition_id = %s::uuid
         limit 1
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (audience_definition_id,))
            row = await cur.fetchone()
    return dict(row) if row else None


async def get_event_by_request_id(
    *,
    audience_definition_id: str,
    request_id: str,
    conn: Any,
) -> ResolutionEventRow | None:
    query = f"""
        select {_EVENT_RETURNING}
          from app.gathering_audience_resolution_events
         where audience_definition_id = %s::uuid
           and request_id = %s
         limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (audience_definition_id, request_id))
        row = await cur.fetchone()
    return dict(row) if row else None


async def upsert_resolution(
    *,
    gathering_id: str,
    audience_definition_id: str,
    resolution_status: str,
    audience_type: str,
    criteria_fingerprint: str,
    input_fingerprint: str,
    request_id: str,
    request_fingerprint: str,
    eligible_classroom_count: int,
    eligible_learner_count: int,
    failure_code: str | None,
    failure_detail: str | None,
    resolution_metadata: dict[str, Any],
    resolved_by_subject_id: str,
    conn: Any,
) -> ResolutionRow:
    query = f"""
        insert into app.gathering_audience_resolutions (
            gathering_id,
            audience_definition_id,
            resolution_status,
            audience_type,
            criteria_fingerprint,
            input_fingerprint,
            request_id,
            request_fingerprint,
            eligible_classroom_count,
            eligible_learner_count,
            failure_code,
            failure_detail,
            resolution_metadata,
            resolved_by_subject_id,
            resolved_at,
            stale_at
        )
        values (
            %s::uuid,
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
            %s::uuid,
            clock_timestamp(),
            null
        )
        on conflict (audience_definition_id)
        do update set
            gathering_id = excluded.gathering_id,
            resolution_status = excluded.resolution_status,
            audience_type = excluded.audience_type,
            criteria_fingerprint = excluded.criteria_fingerprint,
            input_fingerprint = excluded.input_fingerprint,
            request_id = excluded.request_id,
            request_fingerprint = excluded.request_fingerprint,
            eligible_classroom_count = excluded.eligible_classroom_count,
            eligible_learner_count = excluded.eligible_learner_count,
            failure_code = excluded.failure_code,
            failure_detail = excluded.failure_detail,
            resolution_metadata = excluded.resolution_metadata,
            resolved_by_subject_id = excluded.resolved_by_subject_id,
            resolved_at = clock_timestamp(),
            stale_at = null
        returning {_RESOLUTION_RETURNING}
    """
    params = (
        gathering_id,
        audience_definition_id,
        resolution_status,
        audience_type,
        criteria_fingerprint,
        input_fingerprint,
        request_id,
        request_fingerprint,
        int(eligible_classroom_count),
        int(eligible_learner_count),
        failure_code,
        failure_detail,
        Jsonb(resolution_metadata),
        resolved_by_subject_id,
    )
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, params)
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - upsert invariant
        raise RuntimeError("audience resolution upsert returned no row")
    return dict(row)


async def delete_resolution_outputs(
    *,
    resolution_id: str,
    conn: Any,
) -> None:
    async with conn.cursor() as cur:  # type: ignore[attr-defined]
        await cur.execute(
            """
            delete from app.gathering_audience_resolution_classrooms
             where resolution_id = %s::uuid
            """,
            (resolution_id,),
        )
        await cur.execute(
            """
            delete from app.gathering_audience_resolution_learners
             where resolution_id = %s::uuid
            """,
            (resolution_id,),
        )


async def insert_classroom_outputs(
    *,
    resolution_id: str,
    gathering_id: str,
    audience_definition_id: str,
    classrooms: Sequence[dict[str, Any]],
    conn: Any,
) -> None:
    query = """
        insert into app.gathering_audience_resolution_classrooms (
            resolution_id,
            gathering_id,
            audience_definition_id,
            classroom_id,
            eligibility_state,
            reason_code,
            source_authority,
            source_snapshot
        )
        values (
            %s::uuid,
            %s::uuid,
            %s::uuid,
            %s::uuid,
            'eligible',
            %s,
            %s,
            %s::jsonb
        )
        on conflict (resolution_id, classroom_id) do nothing
    """
    async with conn.cursor() as cur:  # type: ignore[attr-defined]
        for classroom in classrooms:
            await cur.execute(
                query,
                (
                    resolution_id,
                    gathering_id,
                    audience_definition_id,
                    classroom["classroom_id"],
                    classroom["reason_code"],
                    classroom["source_authority"],
                    Jsonb(dict(classroom.get("source_snapshot") or {})),
                ),
            )


async def insert_learner_outputs(
    *,
    resolution_id: str,
    gathering_id: str,
    audience_definition_id: str,
    learners: Sequence[dict[str, Any]],
    conn: Any,
) -> None:
    query = """
        insert into app.gathering_audience_resolution_learners (
            resolution_id,
            gathering_id,
            audience_definition_id,
            learner_subject_id,
            eligibility_state,
            reason_code,
            source_authority,
            source_snapshot
        )
        values (
            %s::uuid,
            %s::uuid,
            %s::uuid,
            %s::uuid,
            'eligible',
            %s,
            %s,
            %s::jsonb
        )
        on conflict (resolution_id, learner_subject_id) do nothing
    """
    if not learners:
        return
    async with conn.cursor() as cur:
        await cur.executemany(
            query,
            (
                (
                    resolution_id,
                    gathering_id,
                    audience_definition_id,
                    learner["learner_subject_id"],
                    learner["reason_code"],
                    learner["source_authority"],
                    Jsonb(dict(learner.get("source_snapshot") or {})),
                )
                for learner in learners
            ),
        )


async def append_resolution_event(
    *,
    resolution_id: str | None,
    gathering_id: str,
    audience_definition_id: str,
    event_type: str,
    previous_resolution_status: str | None,
    next_resolution_status: str,
    actor_subject_id: str,
    request_id: str,
    request_fingerprint: str,
    input_fingerprint: str,
    event_metadata: dict[str, Any],
    conn: Any,
) -> ResolutionEventRow:
    query = f"""
        insert into app.gathering_audience_resolution_events (
            resolution_id,
            gathering_id,
            audience_definition_id,
            resolution_event_sequence,
            event_type,
            previous_resolution_status,
            next_resolution_status,
            actor_subject_id,
            request_id,
            request_fingerprint,
            input_fingerprint,
            event_metadata
        )
        values (
            %s::uuid,
            %s::uuid,
            %s::uuid,
            (
                select coalesce(max(existing.resolution_event_sequence), 0) + 1
                  from app.gathering_audience_resolution_events as existing
                 where existing.audience_definition_id = %s::uuid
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
                resolution_id,
                gathering_id,
                audience_definition_id,
                audience_definition_id,
                event_type,
                previous_resolution_status,
                next_resolution_status,
                actor_subject_id,
                request_id,
                request_fingerprint,
                input_fingerprint,
                Jsonb(event_metadata),
            ),
        )
        row = await cur.fetchone()
    if row is None:  # pragma: no cover - insert invariant
        raise RuntimeError("audience resolution event insert returned no row")
    return dict(row)


async def list_resolution_classrooms(
    *,
    resolution_id: str,
) -> list[ResolutionClassroomRow]:
    query = f"""
        select {_CLASSROOM_RETURNING}
          from app.gathering_audience_resolution_classrooms
         where resolution_id = %s::uuid
         order by classroom_id asc
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (resolution_id,))
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def list_resolution_learners(
    *,
    resolution_id: str,
) -> list[ResolutionLearnerRow]:
    query = f"""
        select {_LEARNER_RETURNING}
          from app.gathering_audience_resolution_learners
         where resolution_id = %s::uuid
         order by learner_subject_id asc
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (resolution_id,))
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def list_active_classrooms_for_ids(
    *,
    classroom_ids: Sequence[str],
    teacher_id: str,
    conn: Any,
) -> list[dict[str, Any]]:
    return await _list_active_classrooms(
        where_clause="classroom.id = any(%s::uuid[])",
        params=[list(classroom_ids)],
        teacher_id=teacher_id,
        reason_code="specific_classroom_selected",
        source_authority="classroom_authority",
        conn=conn,
    )


async def list_active_classrooms_for_course_families(
    *,
    course_family_ids: Sequence[str],
    teacher_id: str,
    reason_code: str,
    conn: Any,
) -> list[dict[str, Any]]:
    return await _list_active_classrooms(
        where_clause="classroom.course_group_id = any(%s::uuid[])",
        params=[list(course_family_ids)],
        teacher_id=teacher_id,
        reason_code=reason_code,
        source_authority="classroom_authority+course_family_authority",
        conn=conn,
    )


async def list_active_intro_classrooms(
    *,
    teacher_id: str,
    conn: Any,
) -> list[dict[str, Any]]:
    return await _list_active_classrooms(
        where_clause="""
            exists (
                select 1
                  from app.courses as intro_course
                 where intro_course.course_group_id = classroom.course_group_id
                   and intro_course.teacher_id = classroom.owner_subject_id
                   and intro_course.required_enrollment_source::text = 'intro'
            )
        """,
        params=[],
        teacher_id=teacher_id,
        reason_code="intro_course_family",
        source_authority="classroom_authority+course_family_authority",
        conn=conn,
    )


async def list_active_progression_classrooms(
    *,
    teacher_id: str,
    group_position: int,
    conn: Any,
) -> list[dict[str, Any]]:
    return await _list_active_classrooms(
        where_clause="""
            exists (
                select 1
                  from app.courses as stage_course
                 where stage_course.course_group_id = classroom.course_group_id
                   and stage_course.teacher_id = classroom.owner_subject_id
                   and stage_course.group_position = %s
            )
        """,
        params=[int(group_position)],
        teacher_id=teacher_id,
        reason_code="progression_stage_match",
        source_authority="classroom_authority+course_progression_authority",
        conn=conn,
    )


async def list_active_classrooms_for_teacher(
    *,
    teacher_id: str,
    reason_code: str,
    conn: Any,
) -> list[dict[str, Any]]:
    return await _list_active_classrooms(
        where_clause="true",
        params=[],
        teacher_id=teacher_id,
        reason_code=reason_code,
        source_authority="classroom_authority",
        conn=conn,
    )


async def list_active_classrooms_for_teacher_learners(
    *,
    learner_ids: Sequence[str],
    teacher_id: str,
    conn: Any,
) -> list[dict[str, Any]]:
    query = """
        select distinct
            classroom.id::text as classroom_id,
            classroom.course_group_id::text as course_group_id,
            'teacher_selected_learner_classroom' as reason_code,
            'classroom_authority+enrollment_authority' as source_authority
          from app.classrooms as classroom
          join app.courses as course
            on course.course_group_id = classroom.course_group_id
           and course.teacher_id = classroom.owner_subject_id
          join app.course_enrollments as ce
            on ce.course_id = course.id
           and ce.user_id = any(%s::uuid[])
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
         where classroom.owner_subject_id = %s::uuid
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
         order by classroom.id::text asc
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (list(learner_ids), teacher_id))
        rows = await cur.fetchall()
    return [
        {
            "classroom_id": row["classroom_id"],
            "reason_code": row["reason_code"],
            "source_authority": row["source_authority"],
            "source_snapshot": {"course_group_id": row["course_group_id"]},
        }
        for row in rows
    ]


async def list_valid_course_family_ids(
    *,
    course_family_ids: Sequence[str],
    teacher_id: str,
    conn: Any,
) -> list[str]:
    query = """
        select distinct c.course_group_id::text as course_family_id
          from app.courses as c
         where c.teacher_id = %s::uuid
           and c.course_group_id = any(%s::uuid[])
         order by c.course_group_id::text asc
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (teacher_id, list(course_family_ids)))
        rows = await cur.fetchall()
    return [str(row["course_family_id"]) for row in rows]


# The invitation link requires an authenticated account. Some imported subject
# rows have no login, and the auth provider also owns bans and soft deletion.
REGISTERED_INVITATION_AUTH_SQL = """
    coalesce(u.confirmed_at, u.email_confirmed_at) is not null
    and to_jsonb(u)->>'deleted_at' is null
    and coalesce((to_jsonb(u)->>'banned_until')::timestamptz <= now(), true)
"""


async def registered_lesson_invitations(
    *, user_id: str, gathering_id: str | None = None, for_home: bool = False
) -> list[dict[str, Any]]:
    """Read just the live invitation, scoped to its current recipient and host room."""
    home_fields = (
        """
        , g.description, nullif(btrim(teacher.display_name), '') as teacher_display_name,
          exists (select 1 from app.classroom_sessions cs
                   where cs.schedule_id = g.id and cs.lifecycle_status = 'live') as is_live
    """
        if for_home
        else ""
    )
    teacher_join = (
        "left join app.profiles teacher on teacher.user_id = g.teacher_subject_id"
        if for_home
        else ""
    )
    async with pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            f"""
            select g.id::text as gathering_id, g.title, g.scheduled_start_at, g.scheduled_end_at,
                   family.name as course_family_name, c.id::text as classroom_id, c.course_group_id::text as course_group_id
                   {home_fields}
              from app.gathering_audience_resolution_learners l
              join app.gathering_audience_resolutions r
                on r.id = l.resolution_id and r.resolution_status = 'current'
              join app.gathering_audience_definitions d
                on d.id = r.audience_definition_id and d.definition_status = 'active'
               and d.audience_type = 'dynamic_audience'
               and d.criteria->>'dynamic_key' = 'all_registered_accounts'
              join app.gatherings g on g.id = r.gathering_id
              {teacher_join}
              join app.classroom_schedules s on s.id = g.id and s.schedule_status = 'scheduled'
              join app.classrooms c on c.id = s.classroom_id and c.lifecycle_status = 'active'
               and c.owner_subject_id = g.teacher_subject_id
               and d.criteria->'classroom_ids' = jsonb_build_array(c.id::text)
              join app.course_families family on family.id = c.course_group_id
              join app.auth_subjects a on a.user_id = l.learner_subject_id and a.deletion_state = 'active'
              join auth.users u on u.id = a.user_id and {REGISTERED_INVITATION_AUTH_SQL}
             where l.learner_subject_id = %(user_id)s::uuid and l.eligibility_state = 'eligible'
               and g.lifecycle_status = 'scheduled' and g.visibility_status = 'visible'
               and (%(gathering_id)s::uuid is null or g.id = %(gathering_id)s::uuid)
               and (g.scheduled_end_at > now() or exists (
                   select 1 from app.classroom_sessions cs where cs.schedule_id = g.id and cs.lifecycle_status = 'live'
               ))
               and not exists (
                   select 1 from app.classroom_sessions cs where cs.schedule_id = g.id and cs.lifecycle_status in ('ended','cancelled')
               )
               and not exists (
                   select 1 from app.classroom_participants p
                    where p.classroom_id = c.id and p.subject_id = a.user_id
                      and p.participant_status in ('blocked','removed','archived')
               )
             order by g.scheduled_start_at, g.id
            """,
            {"user_id": user_id, "gathering_id": gathering_id},
        )
        return list(await cur.fetchall())


async def list_registered_accounts(
    *, classroom_id: str, teacher_id: str, conn: Any
) -> list[dict[str, Any]]:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            f"""
            select a.user_id::text as learner_subject_id,
                   'registered_account_invitation' as reason_code,
                   'app.auth_subjects' as source_authority
              from app.auth_subjects a
              join auth.users u on u.id = a.user_id and {REGISTERED_INVITATION_AUTH_SQL}
             where a.deletion_state = 'active'
               and a.user_id <> %s::uuid
               and not exists (
                   select 1 from app.classroom_participants p
                    where p.classroom_id = %s::uuid and p.subject_id = a.user_id
                      and p.participant_status in ('blocked','removed','archived')
               )
            """,
            (teacher_id, classroom_id),
        )
        return list(await cur.fetchall())


async def list_learners_for_classrooms(
    *,
    classroom_ids: Sequence[str],
    teacher_id: str,
    reason_code: str,
    conn: Any,
) -> list[dict[str, Any]]:
    query = f"""
        select distinct
            ce.user_id::text as learner_subject_id,
            'enrollment_authority+classroom_authority' as source_authority
        {_CLASSROOM_LEARNER_SCOPE}
         order by ce.user_id::text asc
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (list(classroom_ids), teacher_id))
        rows = await cur.fetchall()
    return [
        {
            "learner_subject_id": row["learner_subject_id"],
            "reason_code": reason_code,
            "source_authority": row["source_authority"],
            "source_snapshot": {"classroom_scope": list(classroom_ids)},
        }
        for row in rows
    ]


async def list_learner_provenance_for_classrooms(
    *,
    classroom_ids: Sequence[str],
    teacher_id: str,
    conn: Any,
) -> list[dict[str, Any]]:
    if not classroom_ids:
        return []
    query = f"""
        with scope as (
            select
                classroom.id as classroom_id,
                ce.user_id as learner_subject_id,
                bool_or(
                  ce.source = 'purchase'::app.course_enrollment_source
                ) as purchase_sourced
            {_CLASSROOM_LEARNER_SCOPE}
             group by classroom.id, ce.user_id
        )
        select
            scope.classroom_id::text as classroom_id,
            classroom_course.title as classroom_label,
            scope.learner_subject_id::text as learner_subject_id,
            scope.purchase_sourced as purchase_sourced
          from scope
          join app.classrooms as scoped_classroom
            on scoped_classroom.id = scope.classroom_id
          join app.courses as classroom_course
            on classroom_course.id = scoped_classroom.course_id
         order by
            classroom_course.title asc,
            scope.classroom_id::text asc,
            scope.learner_subject_id::text asc
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (list(classroom_ids), teacher_id))
        rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def list_selected_learners_for_teacher(
    *,
    learner_ids: Sequence[str],
    teacher_id: str,
    conn: Any,
) -> list[dict[str, Any]]:
    query = """
        select distinct
            ce.user_id::text as learner_subject_id,
            'teacher_selection+enrollment_authority' as source_authority
          from app.classrooms as classroom
          join app.courses as course
            on course.course_group_id = classroom.course_group_id
           and course.teacher_id = classroom.owner_subject_id
          join app.course_enrollments as ce
            on ce.course_id = course.id
           and ce.user_id = any(%s::uuid[])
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
         where classroom.owner_subject_id = %s::uuid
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
        await cur.execute(query, (list(learner_ids), teacher_id))
        rows = await cur.fetchall()
    return [
        {
            "learner_subject_id": row["learner_subject_id"],
            "reason_code": "teacher_selected_learner",
            "source_authority": row["source_authority"],
            "source_snapshot": {"selection_source": "audience_definition"},
        }
        for row in rows
    ]


async def list_membership_filtered_learners_for_classrooms(
    *,
    classroom_ids: Sequence[str],
    membership_tier_ids: Sequence[str],
    teacher_id: str,
    conn: Any,
) -> list[dict[str, Any]]:
    query = """
        with classroom_learners as (
            select distinct ce.user_id
              from app.classrooms as classroom
              join app.courses as course
                on course.course_group_id = classroom.course_group_id
               and course.teacher_id = classroom.owner_subject_id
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
             where classroom.id = any(%s::uuid[])
               and classroom.owner_subject_id = %s::uuid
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
        )
        select distinct
            member.user_id::text as learner_subject_id,
            'membership_authority+enrollment_authority' as source_authority
          from classroom_learners as learner
          join app.memberships as member
            on member.user_id = learner.user_id
         where member.status = 'active'::app.membership_status
           and (member.expires_at is null or member.expires_at > now())
           and (
               member.source::text = any(%s::text[])
               or member.status::text = any(%s::text[])
           )
         order by member.user_id::text asc
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                list(classroom_ids),
                teacher_id,
                list(membership_tier_ids),
                list(membership_tier_ids),
            ),
        )
        rows = await cur.fetchall()
    return [
        {
            "learner_subject_id": row["learner_subject_id"],
            "reason_code": "membership_tier_match",
            "source_authority": row["source_authority"],
            "source_snapshot": {"membership_tier_ids": list(membership_tier_ids)},
        }
        for row in rows
    ]


async def _list_active_classrooms(
    *,
    where_clause: str,
    params: list[Any],
    teacher_id: str,
    reason_code: str,
    source_authority: str,
    conn: Any,
) -> list[dict[str, Any]]:
    query = f"""
        select distinct
            classroom.id::text as classroom_id,
            classroom.course_group_id::text as course_group_id
          from app.classrooms as classroom
         where classroom.owner_subject_id = %s::uuid
           and classroom.lifecycle_status = 'active'
           and {where_clause}
         order by classroom.id::text asc
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (teacher_id, *params))
        rows = await cur.fetchall()
    return [
        {
            "classroom_id": row["classroom_id"],
            "reason_code": reason_code,
            "source_authority": source_authority,
            "source_snapshot": {"course_group_id": row["course_group_id"]},
        }
        for row in rows
    ]
