from __future__ import annotations

from collections.abc import Mapping, Sequence
import hashlib
import logging
from typing import Any

from .. import schemas
from ..repositories import gathering_recording_lineage as lineage_repo


logger = logging.getLogger(__name__)


_RECORDING_REASON_BY_STATUS: dict[str, str] = {
    "available": "classroom.recording.available",
    "unavailable": "classroom.recording.unavailable",
    "starting": "classroom.recording.starting",
    "recording": "classroom.recording.active",
    "stopping": "classroom.recording.stopping",
    "finalizing": "classroom.recording.finalizing",
    "completed": "classroom.recording.completed",
    "failed": "classroom.recording.failed",
    "cancelled": "classroom.recording.cancelled",
    "support_required": "classroom.recording.support_required",
}

_SURFACE_STATUS_BY_LIFECYCLE = {
    "start_requested": "starting",
    "active": "recording",
    "stop_requested": "stopping",
    "finalizing": "finalizing",
    "reconciliation_required": "support_required",
    "completed": "completed",
    "failed": "failed",
    "cancelled": "cancelled",
}


class GatheringRecordingLineageProjectionError(RuntimeError):
    pass


class GatheringRecordingLineageProjectionConflictError(
    GatheringRecordingLineageProjectionError
):
    pass


def _normalize_text(value: Any) -> str:
    return str(value or "").strip().lower()


def _recording_projection(status: str) -> schemas.ClassroomRecordingProjection:
    normalized = _normalize_text(status)
    if normalized not in _RECORDING_REASON_BY_STATUS:
        normalized = "unavailable"
    return schemas.ClassroomRecordingProjection(
        state=normalized,  # type: ignore[arg-type]
        visibility="visible",
        reason_code=_RECORDING_REASON_BY_STATUS[normalized],
    )


def _source_item(
    row: Mapping[str, Any],
) -> schemas.GatheringRecordingLineageProjectionItem:
    return schemas.GatheringRecordingLineageProjectionItem(
        recording_lineage_id=row["recording_lineage_id"],
        gathering_id=row["gathering_id"],
        classroom_id=row["classroom_id"],
        source_classroom_id=row.get("source_classroom_id"),
        resolution_id=row.get("resolution_id"),
        classroom_eligibility_id=row.get("classroom_eligibility_id"),
        learner_eligibility_id=row.get("learner_eligibility_id"),
        recording_id=row.get("recording_id"),
        recording_status=row.get("recording_status"),
        recording_reason_code=row.get("recording_reason_code"),
        artifact_status=row.get("artifact_status"),
        promotion_status=row.get("promotion_status"),
        review_status=row.get("review_status"),
        moderation_status=row.get("moderation_status"),
        retention_status=row.get("retention_status"),
        media_state=row.get("media_state"),
        recording_artifact_chain_count=int(
            row.get("recording_artifact_chain_count") or 0
        ),
    )


def _nonblank_unique(values: Sequence[str | None]) -> set[str]:
    return {value for value in values if value}


def _validate_single_lineage(
    items: Sequence[schemas.GatheringRecordingLineageProjectionItem],
) -> None:
    lineage_ids = [str(item.recording_lineage_id) for item in items]
    if len(_nonblank_unique(lineage_ids)) > 1:
        raise GatheringRecordingLineageProjectionConflictError(
            "gathering_recording_lineage_identity_ambiguous"
        )

    recording_ids = [
        str(item.recording_id) if item.recording_id else None
        for item in items
    ]
    if len(_nonblank_unique(recording_ids)) > 1:
        raise GatheringRecordingLineageProjectionConflictError(
            "gathering_recording_lineage_duplicate_recording"
        )


def _projection_from_item(
    item: schemas.GatheringRecordingLineageProjectionItem,
) -> schemas.ClassroomRecordingProjection:
    if item.recording_id is None:
        return _recording_projection("unavailable")
    lifecycle = _normalize_text(item.recording_status)
    return _recording_projection(
        _SURFACE_STATUS_BY_LIFECYCLE.get(lifecycle, "support_required")
    )


def _correlation_hash(value: str | None) -> str | None:
    if not value:
        return None
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _emit_projection_event(
    *,
    event_type: str,
    result: str,
    classroom_id: str,
    subject_id: str,
    access_role: str | None,
    gathering_id: str | None,
    recording_status: str,
    reason_code: str,
    row_count: int,
    artifact_chain_count: int,
) -> None:
    logger.info(
        "cross_classroom_gathering_recording_lineage_%s",
        event_type,
        extra={
            "cross_classroom_gathering_recording_lineage": {
                "event_type": event_type,
                "result": result,
                "classroom_id_hash": _correlation_hash(classroom_id),
                "subject_id_logged": False,
                "access_role": access_role,
                "gathering_id_hash": _correlation_hash(gathering_id),
                "recording_status": recording_status,
                "reason_code": reason_code,
                "row_count": row_count,
                "recording_artifact_chain_present": artifact_chain_count > 0,
                "recording_artifact_chain_count": artifact_chain_count,
                "authority_phase": "CG.10",
                "recording_lineage_authority": True,
                "recording_artifact_authority": True,
                "eligible_classroom_projection_consumer": True,
                "projection_only": True,
                "audience_resolution_mutation": False,
                "gathering_mutation": False,
                "classroom_identity_authority": False,
                "replay_publication": False,
                "replay_authority": False,
                "notification_authority": False,
                "provider_authority": False,
                "provider_identifier_logged": False,
                "recording_artifact_identifier_logged": False,
                "frontend_authority": False,
            }
        },
    )


async def read_projection_for_entry_view(
    *,
    classroom_id: str,
    subject_id: str,
    access_role: str | None,
    live_state: schemas.ClassroomLiveProjection,
) -> schemas.ClassroomRecordingProjection:
    gathering_id = str(live_state.gathering_id or "").strip()
    normalized_role = _normalize_text(access_role)
    if not gathering_id:
        projection = _recording_projection("unavailable")
        _emit_projection_event(
            event_type="projection_completed",
            result="unavailable",
            classroom_id=classroom_id,
            subject_id=subject_id,
            access_role=access_role,
            gathering_id=None,
            recording_status=projection.state,
            reason_code=projection.reason_code,
            row_count=0,
            artifact_chain_count=0,
        )
        return projection

    if normalized_role == "learner":
        rows = await lineage_repo.list_learner_recording_lineage_rows(
            classroom_id=classroom_id,
            learner_subject_id=subject_id,
            gathering_id=gathering_id,
        )
    else:
        rows = await lineage_repo.list_teacher_recording_lineage_rows(
            classroom_id=classroom_id,
            gathering_id=gathering_id,
        )

    items = [_source_item(row) for row in rows]
    _validate_single_lineage(items)

    if not items:
        projection = _recording_projection("unavailable")
        _emit_projection_event(
            event_type="projection_completed",
            result="unavailable",
            classroom_id=classroom_id,
            subject_id=subject_id,
            access_role=access_role,
            gathering_id=gathering_id,
            recording_status=projection.state,
            reason_code=projection.reason_code,
            row_count=0,
            artifact_chain_count=0,
        )
        return projection

    item = items[0]
    projection = _projection_from_item(item)
    _emit_projection_event(
        event_type="projection_completed",
        result=projection.state,
        classroom_id=classroom_id,
        subject_id=subject_id,
        access_role=access_role,
        gathering_id=str(item.gathering_id),
        recording_status=projection.state,
        reason_code=projection.reason_code,
        row_count=len(items),
        artifact_chain_count=item.recording_artifact_chain_count,
    )
    return projection
