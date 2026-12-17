
from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
import hashlib
from typing import Any

CHECK_NAME = "recording_lifecycle_invariant"
LOG_EVENT_VIOLATION = "RECORDING_LIFECYCLE_INVARIANT_VIOLATION"

WATCHED_DAYS = 30
OVERDUE_HOURS = 6
# Allow a lesson to remain live for up to six hours before intervening.
ACTIVE_OVERDUE_HOURS = 12
# Use this default publication limit when no override is configured.
MINIMUM_SECONDS = 600

_ALARMING = frozenset({"stopped", "overdue"})
_READ_ONLY = "set transaction read only"

LESSONS_SQL = """
with task as (
    select recording_id, delivery_state as state, next_attempt_at, updated_at
      from app.gathering_recording_artifact_handoffs
    union all
    select recording_id, obligation_state, next_attempt_at, updated_at
      from app.gathering_recording_artifact_work_obligations
    union all
    select recording_id, request_state, next_attempt_at, updated_at
      from app.gathering_recording_artifact_media_promotion_requests
    union all
    select recording_id,
           case when claim_token is null then intake_result else 'claimed' end,
           next_attempt_at,
           updated_at
      from app.gathering_recording_media_intakes
    union all
    select intake.recording_id, attempt.attempt_state, attempt.next_attempt_at,
           attempt.updated_at
      from app.gathering_recording_media_processing_attempts as attempt
      join app.gathering_recording_media_intakes as intake
        on intake.media_asset_id = attempt.media_asset_id
    union all
    select intake.recording_id, final_check.work_state, final_check.next_attempt_at,
           final_check.updated_at
      from app.gathering_recording_media_postprocessing_obligations as final_check
      join app.gathering_recording_media_intakes as intake
        on intake.media_asset_id = final_check.media_asset_id
),
pace as (
    select recording_id,
           bool_or(
             state in ('claimed', 'processing')
             or (state in ('pending', 'retry_wait')
                 and coalesce(next_attempt_at, now()) <= now())
           ) as busy,
           max(updated_at) as moved_at
      from task
     group by recording_id
),
lesson as (
    select recording.id as recording_id,
           recording.lifecycle_state as recording_state,
           recording.active_at is not null or exists (
             select 1
               from app.gathering_recording_attempts as attempt
              where attempt.id = recording.current_attempt_id
                and attempt.provider_egress_reference is not null
                and not exists (
                  select 1
                    from app.recording_provider_evidence_queue as evidence
                   where evidence.attempt_id = attempt.id
                     and evidence.terminal_outcome_class in ('success', 'failure'))
           ) as started,
           coalesce(
               recording.completed_at,
               recording.finalizing_at,
               recording.stop_requested_at,
               recording.failed_at,
               recording.reconciliation_required_at,
               recording.active_at,
               recording.created_at
           ) as recorded_at,
           greatest(
               recording.updated_at, replay.updated_at, pace.moved_at
           ) as moved_at,
           coalesce(pace.busy, false) as busy,
           exists (
             select 1
               from app.recording_provider_evidence_queue as evidence
               left join app.recording_provider_output_evidence as output
                 on output.evidence_id = evidence.id
              where evidence.recording_id = recording.id
                and (evidence.normalized_status = 'egress_complete'
                     or output.size_hint_bytes > 0)
           ) as has_file,
           (
             select string_agg(
                      evidence.normalized_status || ' ' || evidence.id,
                      ', ' order by evidence.created_at)
               from app.recording_provider_evidence_queue as evidence
              where evidence.queue_status in (
                  'dead_lettered', 'reconciliation_required')
                and (evidence.recording_id = recording.id
                     -- An early notification can identify the recording only by the provider ID.
                     or (evidence.recording_id is null
                         and evidence.provider_egress_reference in (
                           select attempt.provider_egress_reference
                             from app.gathering_recording_attempts as attempt
                            where attempt.recording_id = recording.id)))
           ) as reports,
           handoff.id as handoff_id,
           handoff.delivery_state as handoff_state,
           artifact.id as artifact_id,
           artifact.lifecycle_state as artifact_state,
           intake.id as intake_id,
           intake.intake_result,
           media.id as media_id,
           media.state::text as media_state,
           registration.accepted_source_duration_ms as duration_ms,
           replay.id as replay_id,
           replay.entity_state as replay_state,
           replay.published_at
      from app.gathering_recordings as recording
      left join pace
        on pace.recording_id = recording.id
      left join app.gathering_recording_artifact_handoffs as handoff
        on handoff.recording_id = recording.id
      left join app.gathering_recording_artifacts as artifact
        on artifact.recording_id = recording.id
      left join app.gathering_recording_media_intakes as intake
        on intake.artifact_id = artifact.id
      left join app.media_assets as media
        on media.id = intake.media_asset_id
      left join app.gathering_recording_media_source_registrations as registration
        on registration.media_asset_id = media.id
      left join app.gathering_replays as replay
        on replay.recording_id = recording.id
),
waiting as (
    select *,
           case
             when replay_state is not null then 'publication'
             when media_state = 'ready' then 'replay'
             when media_state = 'validating' then 'final_check'
             when media_state is not null then 'processing'
             when artifact_state = 'promotion_ready' then 'intake'
             when artifact_state is not null then 'original'
             when recording_state = 'completed' then 'handoff'
             else 'recording'
           end as stage,
           case
             when recording_state in ('failed', 'cancelled')
               or handoff_state = 'receiver_rejected'
               or artifact_state in (
                 'retained_only', 'validation_rejected', 'review_rejected',
                 'moderation_rejected')
               or intake_result = 'rejected'
             then 'rejected'
             when recording_state = 'reconciliation_required'
               or (handoff_state = 'reconciliation_required'
                   and artifact_state is null)
               or artifact_state = 'reconciliation_required'
               or intake_result = 'reconciliation_required'
               or media_state in ('failed', 'reconciliation_required')
               or replay_state = 'reconciliation_required'
             then 'stopped'
             when moved_at < now() - interval '1 hour' * case
               when recording_state = 'active' then %(active_overdue_hours)s
               else %(overdue_hours)s
             end
             then 'overdue'
             else 'in_progress'
           end as standing
      from lesson
     where (recording_state = 'completed' or started or has_file)
       and coalesce(artifact_state, '') <> 'deleted'
       and coalesce(media_state, '') <> 'deleted'
       and coalesce(replay_state, '') not in (
         'published', 'archived', 'removed', 'deleted')
       and not (
         coalesce(replay_state, '') = 'hidden'
         and (
           published_at is not null
           or not %(publishes_by_itself)s
           or coalesce(duration_ms < %(minimum_duration_ms)s, false)
         )
       )
)
select recording_id::text as recording_id,
       stage,
       standing,
       busy and standing in ('overdue', 'in_progress') as working,
       floor(extract(epoch from now() - recorded_at) / 3600)::integer as hours,
       case stage
         when 'recording' then reports
         when 'handoff' then handoff_id::text
         when 'original' then artifact_id::text
         when 'intake' then intake_id::text
         when 'publication' then replay_id::text
         else media_id::text
       end as subject_id
  from waiting
 union all
-- A missing start response can leave a completed provider recording without a local match.
select null, 'recording', 'rejected', false,
       floor(extract(epoch from now() - created_at) / 3600)::integer,
       normalized_status || ' ' || id
  from app.recording_provider_evidence_queue
 where recording_id is null
   and normalized_status = 'egress_complete'
   and queue_status = 'dead_lettered'
   and not exists (
     select 1
       from app.gathering_recording_attempts as attempt
      where attempt.provider_egress_reference =
            recording_provider_evidence_queue.provider_egress_reference)
 order by hours desc, recording_id
"""


def parameters(
    *, minimum_seconds: int = MINIMUM_SECONDS, publishes_by_itself: bool = True
) -> dict[str, Any]:
    return {
        "overdue_hours": OVERDUE_HOURS,
        "active_overdue_hours": ACTIVE_OVERDUE_HOURS,
        "minimum_duration_ms": int(minimum_seconds) * 1000,
        "publishes_by_itself": bool(publishes_by_itself),
    }


def build_report(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Report counts, processing stages, ages and digests."""

    unfinished = [row for row in rows if row["standing"] in _ALARMING]
    alarming = [row for row in unfinished if int(row["hours"]) <= WATCHED_DAYS * 24]
    standings = Counter(row["standing"] for row in rows)
    alarms = Counter(row["standing"] for row in alarming)
    stages = Counter(f"{row['stage']}:{row['standing']}" for row in alarming)
    identities = ",".join(sorted(str(row["recording_id"]) for row in alarming))
    return {
        "check": CHECK_NAME,
        "ok": not alarming,
        "stopped": alarms["stopped"],
        "overdue": alarms["overdue"],
        "older": len(unfinished) - len(alarming),
        "rejected": standings["rejected"],
        "in_progress": standings["in_progress"],
        "working": sum(bool(row["working"]) for row in rows),
        "stages": dict(sorted(stages.items())),
        "oldest_hours": max((int(row["hours"]) for row in alarming), default=0),
        "md5": hashlib.md5(identities.encode(), usedforsecurity=False).hexdigest()
        if alarming
        else "",
    }


def log_fields(report: Mapping[str, Any]) -> dict[str, Any]:
    """Log counts, stages, ages and digests without identifiers."""

    return {
        f"recording_lifecycle_{key}": value
        for key, value in report.items()
        if key not in {"check", "ok"}
    }


async def read_lessons(
    conn: Any, asked: Mapping[str, Any] | None = None
) -> list[dict[str, Any]]:
    """List lessons missing a replay with the identifier needed for recovery."""

    try:
        async with conn.cursor() as cur:
            await cur.execute(_READ_ONLY)
            await cur.execute(LESSONS_SQL, asked or parameters())
            rows = await cur.fetchall()
    finally:
        await conn.rollback()
    names = ("recording_id", "stage", "standing", "working", "hours", "subject_id")
    return [
        {name: row[name] for name in names}
        if isinstance(row, Mapping)
        else dict(zip(names, row, strict=True))
        for row in rows
    ]


async def evaluate_with_pool(pool: Any) -> dict[str, Any]:
    """Use the worker's own connection pool and settings."""

    from ..config import settings

    asked = parameters(
        minimum_seconds=settings.minimum_auto_publish_seconds,
        publishes_by_itself=settings.gathering_replay_auto_publication_enabled,
    )
    async with pool.connection() as conn:
        return build_report(await read_lessons(conn, asked))


__all__ = [
    "CHECK_NAME",
    "LESSONS_SQL",
    "LOG_EVENT_VIOLATION",
    "build_report",
    "evaluate_with_pool",
    "log_fields",
    "parameters",
    "read_lessons",
]
