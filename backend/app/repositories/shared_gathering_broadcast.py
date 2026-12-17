from __future__ import annotations

from datetime import datetime
from typing import Any

from psycopg.rows import dict_row

from ..db import pool


SharedGatheringBroadcastRow = dict[str, Any]


_SESSION_LATERAL = """
    left join lateral (
        select
            selected_session.id,
            selected_session.classroom_id,
            selected_session.lifecycle_status,
            selected_session.started_at,
            selected_session.ended_at,
            selected_session.cancelled_at,
            selected_session.updated_at
        from app.classroom_sessions as selected_session
        where selected_session.schedule_id = gathering.id
        order by
            case selected_session.lifecycle_status
                when 'live' then 0
                when 'scheduled' then 1
                when 'draft' then 2
                when 'ended' then 3
                when 'cancelled' then 4
                else 5
            end,
            selected_session.updated_at desc,
            selected_session.id desc
        limit 1
    ) as session_row on true
"""


_BROADCAST_ORDER = """
    case
        when session_lifecycle_status = 'live' then 0
        when session_lifecycle_status is distinct from 'ended'
         and scheduled_start_at <= %s::timestamptz
         and scheduled_end_at > %s::timestamptz then 1
        when scheduled_start_at > %s::timestamptz then 2
        else 3
    end,
    case
        when scheduled_start_at > %s::timestamptz
        then scheduled_start_at
    end asc nulls last,
    scheduled_start_at desc,
    scheduled_end_at desc,
    gathering_id asc
"""


async def get_teacher_shared_broadcast_basis(
    *,
    classroom_id: str,
    as_of: datetime,
) -> SharedGatheringBroadcastRow | None:
    query = f"""
        with candidates as (
            select
                gathering.id::text as broadcast_id,
                gathering.id::text as gathering_id,
                schedule_row.classroom_id::text as classroom_id,
                schedule_row.classroom_id::text as source_classroom_id,
                gathering.scheduled_start_at,
                gathering.scheduled_end_at,
                gathering.lifecycle_status::text as gathering_lifecycle_status,
                gathering.visibility_status::text as gathering_visibility_status,
                schedule_row.schedule_status::text as schedule_status,
                session_row.lifecycle_status::text as session_lifecycle_status,
                null::text as resolution_id,
                null::text as classroom_eligibility_id,
                null::text as learner_eligibility_id,
                null::timestamptz as resolved_at
              from app.classroom_schedules as schedule_row
              join app.gatherings as gathering
                on gathering.id = schedule_row.id
              {_SESSION_LATERAL}
             where schedule_row.classroom_id = %s::uuid
               and schedule_row.schedule_status in ('draft', 'scheduled', 'cancelled')
               and gathering.visibility_status = 'visible'
               and gathering.lifecycle_status in ('scheduled', 'cancelled')
        )
        select *
          from candidates
         order by {_BROADCAST_ORDER}
         limit 1
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (
                    classroom_id,
                    as_of,
                    as_of,
                    as_of,
                    as_of,
                ),
            )
            row = await cur.fetchone()
    return dict(row) if row else None


async def list_learner_shared_broadcast_basis(
    *,
    classroom_id: str,
    learner_subject_id: str,
    as_of: datetime,
    limit: int = 10,
) -> list[SharedGatheringBroadcastRow]:
    query = f"""
        with candidates as (
            select
                gathering.id::text as broadcast_id,
                gathering.id::text as gathering_id,
                classroom_eligibility.classroom_id::text as classroom_id,
                coalesce(
                    session_row.classroom_id::text,
                    schedule_row.classroom_id::text
                ) as source_classroom_id,
                gathering.scheduled_start_at,
                gathering.scheduled_end_at,
                gathering.lifecycle_status::text as gathering_lifecycle_status,
                gathering.visibility_status::text as gathering_visibility_status,
                schedule_row.schedule_status::text as schedule_status,
                session_row.lifecycle_status::text as session_lifecycle_status,
                resolution.id::text as resolution_id,
                classroom_eligibility.id::text as classroom_eligibility_id,
                learner_eligibility.id::text as learner_eligibility_id,
                resolution.resolved_at,
                row_number() over (
                    partition by gathering.id
                    order by
                        resolution.resolved_at desc,
                        classroom_eligibility.created_at asc,
                        learner_eligibility.created_at asc,
                        classroom_eligibility.id asc,
                        learner_eligibility.id asc
                ) as candidate_rank
              from app.gathering_audience_resolution_learners
                as learner_eligibility
              join app.gathering_audience_resolutions as resolution
                on resolution.id = learner_eligibility.resolution_id
               and resolution.resolution_status = 'current'
              join app.gathering_audience_resolution_classrooms
                as classroom_eligibility
                on classroom_eligibility.resolution_id = resolution.id
               and classroom_eligibility.gathering_id =
                   learner_eligibility.gathering_id
               and classroom_eligibility.audience_definition_id =
                   learner_eligibility.audience_definition_id
               and classroom_eligibility.classroom_id = %s::uuid
               and classroom_eligibility.eligibility_state = 'eligible'
              join app.gatherings as gathering
                on gathering.id = resolution.gathering_id
               and gathering.id = learner_eligibility.gathering_id
              join app.gathering_audience_definitions as audience
                on audience.id = resolution.audience_definition_id
               and audience.id = learner_eligibility.audience_definition_id
               and audience.definition_status = 'active'
              left join app.classroom_schedules as schedule_row
                on schedule_row.id = gathering.id
               and schedule_row.schedule_status in ('draft', 'scheduled', 'cancelled')
              {_SESSION_LATERAL}
             where learner_eligibility.learner_subject_id = %s::uuid
               and learner_eligibility.eligibility_state = 'eligible'
               and gathering.visibility_status = 'visible'
               and gathering.lifecycle_status in ('scheduled', 'cancelled')
        )
        select
            broadcast_id,
            gathering_id,
            classroom_id,
            source_classroom_id,
            scheduled_start_at,
            scheduled_end_at,
            gathering_lifecycle_status,
            gathering_visibility_status,
            schedule_status,
            session_lifecycle_status,
            resolution_id,
            classroom_eligibility_id,
            learner_eligibility_id,
            resolved_at
          from candidates
         where candidate_rank = 1
         order by {_BROADCAST_ORDER}
         limit %s
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (
                    classroom_id,
                    learner_subject_id,
                    as_of,
                    as_of,
                    as_of,
                    as_of,
                    int(limit),
                ),
            )
            rows = await cur.fetchall()
    return [dict(row) for row in rows]
