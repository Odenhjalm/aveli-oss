from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row

from ..db import pool


EligibleClassroomProjectionHeaderRow = dict[str, Any]
EligibleClassroomProjectionRow = dict[str, Any]


async def get_projection_header(
    *,
    gathering_id: str,
) -> EligibleClassroomProjectionHeaderRow | None:
    query = """
        select
            gathering.id::text as gathering_id,
            gathering.teacher_subject_id::text as teacher_subject_id,
            gathering.lifecycle_status as gathering_lifecycle_status,
            gathering.visibility_status as gathering_visibility_status,
            audience.id::text as audience_definition_id,
            audience.audience_type,
            audience.criteria_fingerprint,
            audience.definition_status,
            resolution.id::text as resolution_id,
            resolution.resolution_status,
            resolution.request_id,
            resolution.request_fingerprint,
            resolution.eligible_classroom_count,
            -- Counted from the learner rows, which are the authority; the
            -- stored `resolution.eligible_learner_count` is not read back.
            (
                select count(*)
                  from app.gathering_audience_resolution_learners as learner
                 where learner.resolution_id = resolution.id
                   and learner.eligibility_state = 'eligible'
            ) as eligible_learner_count,
            resolution.failure_code,
            resolution.failure_detail,
            resolution.resolved_at,
            resolution.stale_at,
            resolution.updated_at as resolution_updated_at
          from app.gatherings as gathering
          left join app.gathering_audience_definitions as audience
            on audience.gathering_id = gathering.id
           and audience.definition_status = 'active'
          left join app.gathering_audience_resolutions as resolution
            on resolution.audience_definition_id = audience.id
         where gathering.id = %s::uuid
         limit 1
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (gathering_id,))
            row = await cur.fetchone()
    return dict(row) if row else None


async def list_eligible_classrooms(
    *,
    resolution_id: str,
) -> list[EligibleClassroomProjectionRow]:
    query = """
        select distinct on (eligible.classroom_id)
            eligible.id::text as eligibility_id,
            eligible.resolution_id::text as resolution_id,
            eligible.gathering_id::text as gathering_id,
            eligible.audience_definition_id::text as audience_definition_id,
            eligible.classroom_id::text as classroom_id,
            classroom.course_group_id::text as course_group_id,
            classroom.lifecycle_status::text as classroom_lifecycle_status,
            eligible.eligibility_state,
            eligible.reason_code,
            eligible.source_authority,
            eligible.source_snapshot,
            eligible.created_at as eligible_since
          from app.gathering_audience_resolution_classrooms as eligible
          join app.classrooms as classroom
            on classroom.id = eligible.classroom_id
         where eligible.resolution_id = %s::uuid
           and eligible.eligibility_state = 'eligible'
         order by eligible.classroom_id asc, eligible.created_at asc, eligible.id asc
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (resolution_id,))
            rows = await cur.fetchall()
    return [dict(row) for row in rows]
