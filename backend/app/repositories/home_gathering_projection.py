from __future__ import annotations

from datetime import datetime
from typing import Any

from psycopg.rows import dict_row

from ..db import pool
from .gathering_lifecycle_derivation import has_begun_sql, is_live_now_sql


HomeGatheringProjectionRow = dict[str, Any]


async def list_home_gathering_projection_rows(
    *,
    subject_id: str,
    window_start_at: datetime,
    window_end_at: datetime,
    limit: int,
) -> list[HomeGatheringProjectionRow]:
    query = f"""
        with candidates as (
            select
                gathering.id::text as gathering_id,
                gathering.teacher_subject_id::text as teacher_subject_id,
                nullif(btrim(teacher_profile.display_name), '')
                    as teacher_display_name,
                gathering.title,
                gathering.description,
                gathering.scheduled_start_at,
                gathering.scheduled_end_at,
                gathering.lifecycle_status,
                gathering.visibility_status,
                audience.id::text as audience_definition_id,
                audience.audience_type,
                resolution.id::text as resolution_id,
                resolution.eligible_classroom_count,
                -- Counted from the learner rows, which are the authority. A
                -- separate alias: `learner` below is THIS subject's own row,
                -- not the audience.
                (
                    select count(*)
                      from app.gathering_audience_resolution_learners
                           as audience_learner
                     where audience_learner.resolution_id = resolution.id
                       and audience_learner.eligibility_state = 'eligible'
                ) as eligible_learner_count,
                resolution.resolved_at,
                learner.id::text as learner_eligibility_id,
                learner.reason_code as learner_reason_code,
                learner.source_authority as learner_source_authority,
                learner.source_snapshot as learner_source_snapshot,
                learner.created_at as eligible_since,
                row_number() over (
                    partition by gathering.id
                    order by
                        gathering.scheduled_start_at asc,
                        resolution.resolved_at desc,
                        learner.created_at asc,
                        learner.id asc
                ) as candidate_rank
              from app.gathering_audience_resolution_learners as learner
              join app.gathering_audience_resolutions as resolution
                on resolution.id = learner.resolution_id
               and resolution.resolution_status = 'current'
              join app.gatherings as gathering
                on gathering.id = resolution.gathering_id
              join app.gathering_audience_definitions as audience
                on audience.id = resolution.audience_definition_id
               and audience.definition_status = 'active'
              -- The teacher's name is what Home's blue orb card says booked the
              -- Gathering. Left join: a missing profile row must not remove the
              -- lesson from her Home.
              left join app.profiles as teacher_profile
                on teacher_profile.user_id = gathering.teacher_subject_id
             where learner.learner_subject_id = %s::uuid
               and learner.eligibility_state = 'eligible'
               and gathering.lifecycle_status = 'scheduled'
               and gathering.visibility_status = 'visible'
               and gathering.scheduled_end_at > %s::timestamptz
               and gathering.scheduled_start_at < %s::timestamptz
               -- Home points forward. A lesson belongs here while it is still
               -- ahead of the learner, and while it is happening — and not for

               -- Gathering row never turns terminal, so without this the lesson
               -- kept being advertised as upcoming until its scheduled end.
               --
               -- The second clause is load bearing and is why this predicate
               -- is not simply `not has_begun`. The learner's way into a
               -- running lesson is this very row: the celestial timeline calls
               -- it `current`, which is what makes the orb joinable and binds
               -- `open_live_event` to her Classroom. Filtering on begun-ness
               -- alone would have removed the lesson from Home the instant the
               -- teacher went live and taken that path with it.
               and (
                   not {has_begun_sql("gathering")}
                   or {is_live_now_sql("gathering")}
               )
        )
        select
            gathering_id,
            teacher_subject_id,
            teacher_display_name,
            title,
            description,
            scheduled_start_at,
            scheduled_end_at,
            lifecycle_status,
            visibility_status,
            audience_definition_id,
            audience_type,
            resolution_id,
            eligible_classroom_count,
            eligible_learner_count,
            resolved_at,
            learner_eligibility_id,
            learner_reason_code,
            learner_source_authority,
            learner_source_snapshot,
            eligible_since
          from candidates
         where candidate_rank = 1
         order by
            scheduled_start_at asc,
            scheduled_end_at asc,
            gathering_id asc
         limit %s
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (subject_id, window_start_at, window_end_at, int(limit)),
            )
            rows = await cur.fetchall()
    return [dict(row) for row in rows]
