from __future__ import annotations

from datetime import datetime
from typing import Any

from psycopg.rows import dict_row

from ..db import pool
from .gathering_lifecycle_derivation import has_begun_sql, is_live_now_sql


LearnerClassroomGatheringProjectionRow = dict[str, Any]


async def list_next_learner_classroom_gathering_rows(
    *,
    classroom_id: str,
    learner_subject_id: str,
    as_of: datetime,
    limit: int = 10,
) -> list[LearnerClassroomGatheringProjectionRow]:
    query = f"""
        with candidates as (
            select
                gathering.id::text as gathering_id,
                gathering.title,
                gathering.description,
                gathering.scheduled_start_at,
                gathering.scheduled_end_at,
                gathering.lifecycle_status,
                gathering.visibility_status,
                {has_begun_sql("gathering")} as has_begun,
                {is_live_now_sql("gathering")} as is_live_now,
                classroom_eligibility.classroom_id::text as classroom_id,
                classroom_eligibility.id::text as classroom_eligibility_id,
                learner_eligibility.id::text as learner_eligibility_id,
                resolution.id::text as resolution_id,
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
             where learner_eligibility.learner_subject_id = %s::uuid
               and learner_eligibility.eligibility_state = 'eligible'
               and gathering.visibility_status = 'visible'
               and gathering.lifecycle_status in ('scheduled', 'cancelled')
               -- A lesson that was held stays on the card after its scheduled


               -- the audience must be able to see from the Classroom that the
               -- lesson took place, and it is where the replay will be reached
               -- from. The time filter still governs everything that was never
               -- held — a window that passed unheld leaves by time, as before.
               and (
                   gathering.scheduled_end_at > %s::timestamptz
                   or {has_begun_sql("gathering")}
               )
        )
        select
            gathering_id,
            title,
            description,
            scheduled_start_at,
            scheduled_end_at,
            lifecycle_status,
            visibility_status,
            has_begun,
            is_live_now,
            classroom_id,
            classroom_eligibility_id,
            learner_eligibility_id,
            resolution_id,
            resolved_at
          from candidates
         where candidate_rank = 1
         -- Precedence: something ahead always beats something behind. Rows that
         -- have not begun sort first, soonest first; held rows follow, most
         -- recent first, so the card shows the latest lesson that happened when
         -- nothing is coming.
         order by
            has_begun asc,
            (case when has_begun then null else scheduled_start_at end)
                asc nulls last,
            (case when has_begun then scheduled_start_at else null end)
                desc nulls last,
            scheduled_end_at asc,
            gathering_id asc
         limit %s
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (classroom_id, learner_subject_id, as_of, int(limit)),
            )
            rows = await cur.fetchall()
    return [dict(row) for row in rows]
