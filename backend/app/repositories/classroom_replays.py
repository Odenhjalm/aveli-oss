from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Mapping

from psycopg.rows import dict_row

from ..db import pool


RecordingArtifactRow = dict[str, Any]
ReplayRow = dict[str, Any]
ReplayAuditEventRow = dict[str, Any]

LEGACY_REPLAY_RELATIONS = frozenset(
    {
        "app.classroom_recording_artifacts",
        "app.classroom_replays",
        "app.classroom_replay_audit_events",
    }
)
LEGACY_REPLAY_PRODUCT_READS_ALLOWED = False
LEGACY_REPLAY_WRITES_ALLOWED = False


class HistoricalInspectionScope(StrEnum):
    CG11_ENTRY = "cg11_entry_historical_inspection"


class LegacyReplayEvidenceDisposition(StrEnum):
    DETERMINISTIC_NOT_MIGRATED = "deterministic_not_migrated"
    AMBIGUOUS_QUARANTINED = "ambiguous_quarantined"


class LegacyReplayInspectionScopeRequired(PermissionError):
    pass


class LegacyReplayProductReadDisabled(PermissionError):
    pass


class LegacyReplayWriteDisabled(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class LegacyReplayEvidenceClassification:
    disposition: LegacyReplayEvidenceDisposition
    reason_code: str
    canonical: bool = False
    migration_allowed: bool = False
    canonical_replay_id: None = None


def _normalized(value: Any) -> str:
    return str(value or "").strip()


def _require_historical_inspection(
    inspection_scope: HistoricalInspectionScope | str | None,
) -> None:
    if inspection_scope != HistoricalInspectionScope.CG11_ENTRY:
        raise LegacyReplayInspectionScopeRequired(
            "legacy_replay_historical_inspection_scope_required"
        )


def classify_historical_legacy_replay_evidence(
    *,
    artifact_row: Mapping[str, Any],
    replay_row: Mapping[str, Any] | None = None,
) -> LegacyReplayEvidenceClassification:
    """Classify legacy coherence without creating or inferring canonical lineage."""

    artifact_id = _normalized(
        artifact_row.get("recording_artifact_id") or artifact_row.get("id")
    )
    artifact_classroom_id = _normalized(artifact_row.get("classroom_id"))
    artifact_handoff_id = _normalized(
        artifact_row.get("source_provider_handoff_evidence_id")
    )
    artifact_activity_key = _normalized(artifact_row.get("live_activity_key"))
    coherent = all(
        (
            artifact_id,
            artifact_classroom_id,
            artifact_handoff_id,
            artifact_activity_key,
        )
    )

    if replay_row is not None:
        replay_id = _normalized(replay_row.get("replay_id") or replay_row.get("id"))
        coherent = coherent and bool(replay_id)
        coherent = coherent and (
            _normalized(replay_row.get("classroom_id")) == artifact_classroom_id
        )
        coherent = coherent and (
            _normalized(replay_row.get("recording_artifact_id")) == artifact_id
        )

    if coherent:
        return LegacyReplayEvidenceClassification(
            disposition=LegacyReplayEvidenceDisposition.DETERMINISTIC_NOT_MIGRATED,
            reason_code="legacy_replay_deterministic_not_migrated",
        )
    return LegacyReplayEvidenceClassification(
        disposition=LegacyReplayEvidenceDisposition.AMBIGUOUS_QUARANTINED,
        reason_code="legacy_replay_ambiguous_quarantined",
    )


async def list_replays_for_classroom(
    *,
    classroom_id: str,
    inspection_scope: HistoricalInspectionScope | str | None = None,
) -> list[ReplayRow]:
    _require_historical_inspection(inspection_scope)
    query = """
        select
            replay.id::text as replay_id,
            replay.classroom_id::text as classroom_id,
            replay.recording_artifact_id::text as recording_artifact_id,
            replay.replay_status,
            replay.visibility,
            replay.title,
            replay.description,
            replay.display_order,
            replay.published_by_subject_id::text as published_by_subject_id,
            replay.published_at,
            replay.hidden_at,
            replay.archived_at,
            replay.removed_at,
            artifact.artifact_status,
            artifact.promotion_status,
            artifact.review_status,
            artifact.moderation_status,
            artifact.retention_status,
            artifact.media_asset_id::text as media_asset_id,
            media.media_type::text as media_type,
            media.purpose::text as media_purpose,
            media.state::text as media_state,
            media.playback_object_path,
            media.playback_format
        from app.classroom_replays as replay
        join app.classroom_recording_artifacts as artifact
          on artifact.id = replay.recording_artifact_id
         and artifact.classroom_id = replay.classroom_id
        left join app.media_assets as media
          on media.id = artifact.media_asset_id
        where replay.classroom_id = %s::uuid
        order by
            case replay.replay_status
                when 'published' then 0
                when 'pending' then 1
                when 'hidden' then 2
                when 'archived' then 3
                when 'removed' then 4
                else 5
            end,
            replay.display_order asc,
            replay.published_at desc nulls last,
            replay.id asc
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (classroom_id,))
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def list_teacher_replay_publication_items(
    *,
    classroom_id: str,
    inspection_scope: HistoricalInspectionScope | str | None = None,
) -> list[ReplayRow]:
    _require_historical_inspection(inspection_scope)
    query = """
        select
            replay.id::text as replay_id,
            artifact.id::text as recording_artifact_id,
            artifact.classroom_id::text as classroom_id,
            replay.replay_status,
            replay.visibility,
            replay.title,
            replay.description,
            replay.display_order,
            replay.published_at,
            replay.hidden_at,
            replay.archived_at,
            replay.removed_at,
            artifact.artifact_status,
            artifact.promotion_status,
            artifact.review_status,
            artifact.moderation_status,
            artifact.retention_status,
            artifact.media_asset_id::text as media_asset_id,
            media.media_type::text as media_type,
            media.purpose::text as media_purpose,
            media.state::text as media_state,
            media.playback_object_path,
            media.playback_format
        from app.classroom_recording_artifacts as artifact
        left join app.classroom_replays as replay
          on replay.recording_artifact_id = artifact.id
         and replay.classroom_id = artifact.classroom_id
        left join app.media_assets as media
          on media.id = artifact.media_asset_id
        where artifact.classroom_id = %s::uuid
        order by
            case
                when replay.replay_status = 'published' then 0
                when replay.replay_status is null then 1
                when replay.replay_status = 'pending' then 2
                when replay.replay_status = 'hidden' then 3
                when replay.replay_status = 'archived' then 4
                when replay.replay_status = 'removed' then 5
                else 6
            end,
            replay.display_order asc nulls last,
            replay.published_at desc nulls last,
            artifact.updated_at desc,
            artifact.id asc
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (classroom_id,))
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def get_recording_artifact_for_publication(
    *,
    classroom_id: str,
    recording_artifact_id: str,
    inspection_scope: HistoricalInspectionScope | str | None = None,
) -> RecordingArtifactRow | None:
    _require_historical_inspection(inspection_scope)
    query = """
        select
            artifact.id::text as recording_artifact_id,
            artifact.classroom_id::text as classroom_id,
            artifact.live_activity_key,
            artifact.source_provider_handoff_evidence_id::text
              as source_provider_handoff_evidence_id,
            artifact.artifact_status,
            artifact.promotion_status,
            artifact.review_status,
            artifact.moderation_status,
            artifact.retention_status,
            artifact.media_asset_id::text as media_asset_id,
            artifact.reason_code,
            media.media_type::text as media_type,
            media.purpose::text as media_purpose,
            media.state::text as media_state,
            media.playback_object_path,
            media.playback_format
        from app.classroom_recording_artifacts as artifact
        left join app.media_assets as media
          on media.id = artifact.media_asset_id
        where artifact.classroom_id = %s::uuid
          and artifact.id = %s::uuid
        limit 1
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (classroom_id, recording_artifact_id))
            row = await cur.fetchone()
    return dict(row) if row else None


async def get_replay_for_teacher_update(
    *,
    classroom_id: str,
    replay_id: str,
    conn: Any,
) -> ReplayRow | None:
    _ = (classroom_id, replay_id, conn)
    raise LegacyReplayWriteDisabled("legacy_replay_write_boundary_disabled")


async def get_published_replay_for_playback(
    *,
    classroom_id: str,
    replay_id: str,
) -> ReplayRow | None:
    _ = (classroom_id, replay_id)
    raise LegacyReplayProductReadDisabled(
        "legacy_replay_product_read_boundary_disabled"
    )


async def update_replay_publication_state(
    *,
    classroom_id: str,
    replay_id: str,
    replay_status: str,
    conn: Any,
) -> ReplayRow:
    _ = (classroom_id, replay_id, replay_status, conn)
    raise LegacyReplayWriteDisabled("legacy_replay_write_boundary_disabled")


async def upsert_published_replay(
    *,
    classroom_id: str,
    recording_artifact_id: str,
    title: str,
    description: str | None,
    display_order: int,
    published_by_subject_id: str,
    conn: Any,
) -> ReplayRow:
    _ = (
        classroom_id,
        recording_artifact_id,
        title,
        description,
        display_order,
        published_by_subject_id,
        conn,
    )
    raise LegacyReplayWriteDisabled("legacy_replay_write_boundary_disabled")


async def append_replay_audit_event(
    *,
    classroom_id: str,
    event_type: str,
    replay_id: str | None = None,
    recording_artifact_id: str | None = None,
    actor_subject_id: str | None = None,
    reason_code: str | None = None,
    audit_metadata: dict[str, Any] | None = None,
    conn: Any,
) -> ReplayAuditEventRow:
    _ = (
        classroom_id,
        event_type,
        replay_id,
        recording_artifact_id,
        actor_subject_id,
        reason_code,
        audit_metadata,
        conn,
    )
    raise LegacyReplayWriteDisabled("legacy_replay_write_boundary_disabled")
