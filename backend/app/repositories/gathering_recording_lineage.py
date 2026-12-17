from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row

from ..db import pool


GatheringRecordingLineageRow = dict[str, Any]


_ARTIFACT_CHAIN_LATERAL = """
    left join lateral (
        select
            null::text as artifact_status,
            null::text as promotion_status,
            null::text as review_status,
            null::text as moderation_status,
            null::text as retention_status,
            null::text as media_state
    ) as artifact_chain on true
"""


_ARTIFACT_COUNT_LATERAL = """
    left join lateral (
        select count(*)::integer as recording_artifact_chain_count
          from app.gathering_recording_artifacts as artifact
         where artifact.gathering_id = lineage.gathering_id::uuid
    ) as artifact_counts on true
"""


_LINEAGE_SELECT = """
    lineage.recording_lineage_id,
    lineage.gathering_id,
    lineage.classroom_id,
    lineage.source_classroom_id,
    lineage.resolution_id,
    lineage.classroom_eligibility_id,
    lineage.learner_eligibility_id,
    lineage.recording_id,
    lineage.recording_status,
    lineage.recording_reason_code,
    artifact_chain.artifact_status,
    artifact_chain.promotion_status,
    artifact_chain.review_status,
    artifact_chain.moderation_status,
    artifact_chain.retention_status,
    artifact_chain.media_state,
    coalesce(artifact_counts.recording_artifact_chain_count, 0)
        as recording_artifact_chain_count
"""


async def list_learner_recording_lineage_rows(
    *,
    classroom_id: str,
    learner_subject_id: str,
    gathering_id: str,
    limit: int = 25,
) -> list[GatheringRecordingLineageRow]:
    query = f"""
        with eligible as (
            select
                gathering.id::text as recording_lineage_id,
                gathering.id::text as gathering_id,
                classroom_eligibility.classroom_id::text as classroom_id,
                schedule_row.classroom_id::text as scheduled_source_classroom_id,
                resolution.id::text as resolution_id,
                classroom_eligibility.id::text as classroom_eligibility_id,
                learner_eligibility.id::text as learner_eligibility_id,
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
             where learner_eligibility.learner_subject_id = %s::uuid
               and learner_eligibility.eligibility_state = 'eligible'
               and gathering.id = %s::uuid
               and gathering.visibility_status = 'visible'
               and gathering.lifecycle_status in ('scheduled', 'cancelled')
        ),
        lineage as (
            select
                eligible.recording_lineage_id,
                eligible.gathering_id,
                eligible.classroom_id,
                eligible.scheduled_source_classroom_id as source_classroom_id,
                eligible.resolution_id,
                eligible.classroom_eligibility_id,
                eligible.learner_eligibility_id,
                recording.id::text as recording_id,
                recording.lifecycle_state as recording_status,
                recording.reason_code as recording_reason_code
              from eligible
              left join app.gathering_recordings as recording
                on recording.gathering_id = eligible.gathering_id::uuid
             where eligible.candidate_rank = 1
        )
        select {_LINEAGE_SELECT}
          from lineage
          {_ARTIFACT_CHAIN_LATERAL}
          {_ARTIFACT_COUNT_LATERAL}
         order by
            lineage.gathering_id asc,
            lineage.recording_id asc nulls last
         limit %s
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (classroom_id, learner_subject_id, gathering_id, int(limit)),
            )
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def list_teacher_recording_lineage_rows(
    *,
    classroom_id: str,
    gathering_id: str,
    limit: int = 25,
) -> list[GatheringRecordingLineageRow]:
    query = f"""
        with lineage as (
            select
                gathering.id::text as recording_lineage_id,
                gathering.id::text as gathering_id,
                schedule_row.classroom_id::text as classroom_id,
                schedule_row.classroom_id::text as source_classroom_id,
                null::text as resolution_id,
                null::text as classroom_eligibility_id,
                null::text as learner_eligibility_id,
                recording.id::text as recording_id,
                recording.lifecycle_state as recording_status,
                recording.reason_code as recording_reason_code
              from app.gatherings as gathering
              join app.classroom_schedules as schedule_row
                on schedule_row.id = gathering.id
               and schedule_row.classroom_id = %s::uuid
               and schedule_row.schedule_status in ('draft', 'scheduled', 'cancelled')
              left join app.gathering_recordings as recording
                on recording.gathering_id = gathering.id
             where gathering.id = %s::uuid
               and gathering.visibility_status = 'visible'
               and gathering.lifecycle_status in ('scheduled', 'cancelled')
        )
        select {_LINEAGE_SELECT}
          from lineage
          {_ARTIFACT_CHAIN_LATERAL}
          {_ARTIFACT_COUNT_LATERAL}
         order by
            lineage.gathering_id asc,
            lineage.recording_id asc nulls last
         limit %s
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (classroom_id, gathering_id, int(limit)))
            rows = await cur.fetchall()
    return [dict(row) for row in rows]
