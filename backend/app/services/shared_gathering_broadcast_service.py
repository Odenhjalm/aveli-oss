from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
import logging
from typing import Any

from .. import schemas
from ..repositories import shared_gathering_broadcast as broadcast_repo


logger = logging.getLogger(__name__)


class SharedGatheringBroadcastProjectionError(RuntimeError):
    pass


class SharedGatheringBroadcastProjectionConflictError(
    SharedGatheringBroadcastProjectionError
):
    pass


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _as_aware_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _normalize_text(value: Any) -> str:
    return str(value or "").strip().lower()


def _empty_projection() -> schemas.ClassroomLiveProjection:
    return schemas.ClassroomLiveProjection(
        state="unavailable",
        visibility="visible",
        reason_code="live_unavailable",
    )


def _reason_for_state(
    state: schemas.ClassroomLiveState,
) -> schemas.ClassroomLiveReasonCode:
    return {
        "unavailable": "live_unavailable",
        "scheduled": "live_scheduled",
        "preparing": "live_preparing",
        "opening": "live_opening",
        "live": "live_active",
        "ending": "live_ending",
        "ended": "live_ended",
        "cancelled": "live_cancelled",
    }[state]


def _source_item(
    row: Mapping[str, Any],
) -> schemas.SharedGatheringBroadcastProjectionItem:
    return schemas.SharedGatheringBroadcastProjectionItem(
        broadcast_id=row["broadcast_id"],
        gathering_id=row["gathering_id"],
        classroom_id=row["classroom_id"],
        source_classroom_id=row.get("source_classroom_id"),
        starts_at=row["scheduled_start_at"],
        ends_at=row["scheduled_end_at"],
        gathering_lifecycle_status=row["gathering_lifecycle_status"],
        gathering_visibility_status=row["gathering_visibility_status"],
        schedule_status=row.get("schedule_status"),
        session_lifecycle_status=row.get("session_lifecycle_status"),
        resolution_id=row.get("resolution_id"),
        classroom_eligibility_id=row.get("classroom_eligibility_id"),
        learner_eligibility_id=row.get("learner_eligibility_id"),
        resolved_at=row.get("resolved_at"),
    )


def _validate_no_duplicate_broadcasts(
    items: Sequence[schemas.SharedGatheringBroadcastProjectionItem],
) -> None:
    broadcast_ids = [str(item.broadcast_id) for item in items]
    if len(broadcast_ids) != len(set(broadcast_ids)):
        raise SharedGatheringBroadcastProjectionConflictError(
            "shared_gathering_broadcast_duplicate"
        )


def _state_from_item(
    *,
    item: schemas.SharedGatheringBroadcastProjectionItem,
    now: datetime,
) -> schemas.ClassroomLiveState:
    starts_at = _as_aware_utc(item.starts_at)
    ends_at = _as_aware_utc(item.ends_at)
    gathering_status = item.gathering_lifecycle_status.strip().lower()
    visibility_status = item.gathering_visibility_status.strip().lower()
    schedule_status = _normalize_text(item.schedule_status)
    session_lifecycle = _normalize_text(item.session_lifecycle_status)

    if visibility_status != "visible":
        return "unavailable"
    if (
        gathering_status == "cancelled"
        or schedule_status == "cancelled"
        or session_lifecycle == "cancelled"
    ):
        return "cancelled"
    if session_lifecycle == "ended":
        return "ended" if now < ends_at else "unavailable"
    if session_lifecycle == "live":
        return "ending" if now >= ends_at else "live"
    if session_lifecycle == "draft" or schedule_status == "draft":
        return "preparing"
    if starts_at <= now < ends_at:
        return "opening"
    if now >= ends_at:
        return "ended"
    return "scheduled"


def _projection_from_item(
    *,
    item: schemas.SharedGatheringBroadcastProjectionItem,
    now: datetime,
) -> schemas.ClassroomLiveProjection:
    state = _state_from_item(item=item, now=now)
    if state == "unavailable":
        return _empty_projection()
    return schemas.ClassroomLiveProjection(
        state=state,
        visibility="visible",
        reason_code=_reason_for_state(state),
        gathering_id=item.gathering_id,
        starts_at=_as_aware_utc(item.starts_at),
        ends_at=_as_aware_utc(item.ends_at),
    )


def _emit_projection_event(
    *,
    event_type: str,
    result: str,
    classroom_id: str,
    subject_id: str | None,
    gathering_id: str | None,
    broadcast_id: str | None,
    state: str,
    reason_code: str | None,
    row_count: int,
    consumer: str,
) -> None:
    logger.info(
        "cross_classroom_shared_gathering_broadcast_%s",
        event_type,
        extra={
            "cross_classroom_shared_gathering_broadcast": {
                "event_type": event_type,
                "result": result,
                "classroom_id": classroom_id,
                "subject_id": subject_id,
                "gathering_id": gathering_id,
                "broadcast_id": broadcast_id,
                "state": state,
                "reason_code": reason_code,
                "row_count": row_count,
                "consumer": consumer,
                "authority_phase": "CG.9",
                "broadcast_identity_authority": True,
                "projection_only": True,
                "eligible_classroom_projection_consumer": True,
                "audience_resolution_mutation": False,
                "gathering_mutation": False,
                "classroom_identity_authority": False,
                "replay_authority": False,
                "recording_authority": False,
                "notification_authority": False,
                "provider_authority": False,
                "frontend_authority": False,
            }
        },
    )


async def read_teacher_projection_for_classroom(
    classroom_id: str,
    *,
    now: datetime | None = None,
) -> schemas.ClassroomLiveProjection | None:
    evaluated_at = _as_aware_utc(now or _utc_now())
    row = await broadcast_repo.get_teacher_shared_broadcast_basis(
        classroom_id=classroom_id,
        as_of=evaluated_at,
    )
    if row is None:
        return None

    item = _source_item(row)
    projection = _projection_from_item(item=item, now=evaluated_at)
    _emit_projection_event(
        event_type="projection_completed",
        result=projection.state,
        classroom_id=classroom_id,
        subject_id=None,
        gathering_id=str(projection.gathering_id) if projection.gathering_id else None,
        broadcast_id=str(item.broadcast_id),
        state=projection.state,
        reason_code=projection.reason_code,
        row_count=1,
        consumer="teacher_classroom",
    )
    return projection


async def read_learner_projection_for_classroom(
    classroom_id: str,
    *,
    learner_subject_id: str,
    now: datetime | None = None,
) -> schemas.ClassroomLiveProjection:
    evaluated_at = _as_aware_utc(now or _utc_now())
    rows = await broadcast_repo.list_learner_shared_broadcast_basis(
        classroom_id=classroom_id,
        learner_subject_id=learner_subject_id,
        as_of=evaluated_at,
    )
    items = [_source_item(row) for row in rows]
    _validate_no_duplicate_broadcasts(items)

    if not items:
        projection = _empty_projection()
        _emit_projection_event(
            event_type="projection_completed",
            result=projection.state,
            classroom_id=classroom_id,
            subject_id=learner_subject_id,
            gathering_id=None,
            broadcast_id=None,
            state=projection.state,
            reason_code=projection.reason_code,
            row_count=0,
            consumer="learner_classroom",
        )
        return projection

    projection = _projection_from_item(item=items[0], now=evaluated_at)
    _emit_projection_event(
        event_type="projection_completed",
        result=projection.state,
        classroom_id=classroom_id,
        subject_id=learner_subject_id,
        gathering_id=str(projection.gathering_id) if projection.gathering_id else None,
        broadcast_id=str(items[0].broadcast_id),
        state=projection.state,
        reason_code=projection.reason_code,
        row_count=len(items),
        consumer="learner_classroom",
    )
    return projection
