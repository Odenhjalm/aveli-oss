from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
import logging
from typing import Any

from .. import schemas
from ..repositories import (
    learner_classroom_gathering_projection as projection_repo,
)


logger = logging.getLogger(__name__)


class LearnerClassroomGatheringProjectionError(RuntimeError):
    pass


class LearnerClassroomGatheringProjectionConflictError(
    LearnerClassroomGatheringProjectionError
):
    pass


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _as_aware_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _empty_projection() -> schemas.ClassroomNextGatheringProjection:
    return schemas.ClassroomNextGatheringProjection(
        state="empty",
        visibility="visible",
        reason_code="next_gathering_empty",
    )


def _source_item(
    row: Mapping[str, Any],
) -> schemas.LearnerClassroomGatheringProjectionItem:
    return schemas.LearnerClassroomGatheringProjectionItem(
        gathering_id=row["gathering_id"],
        classroom_id=row["classroom_id"],
        title=str(row["title"]),
        description=row.get("description"),
        starts_at=row["scheduled_start_at"],
        ends_at=row["scheduled_end_at"],
        lifecycle_status=row["lifecycle_status"],
        visibility_status=row["visibility_status"],
        has_begun=bool(row.get("has_begun", False)),
        is_live_now=bool(row.get("is_live_now", False)),
        resolution_id=row["resolution_id"],
        classroom_eligibility_id=row["classroom_eligibility_id"],
        learner_eligibility_id=row["learner_eligibility_id"],
        resolved_at=row["resolved_at"],
    )


def _validate_no_duplicate_gatherings(
    items: Sequence[schemas.LearnerClassroomGatheringProjectionItem],
) -> None:
    gathering_ids = [str(item.gathering_id) for item in items]
    if len(gathering_ids) != len(set(gathering_ids)):
        raise LearnerClassroomGatheringProjectionConflictError(
            "learner_classroom_gathering_projection_duplicate_gathering"
        )


def _projection_from_item(
    *,
    item: schemas.LearnerClassroomGatheringProjectionItem,
    now: datetime,
) -> schemas.ClassroomNextGatheringProjection:
    starts_at = _as_aware_utc(item.starts_at)
    ends_at = _as_aware_utc(item.ends_at)
    lifecycle_status = item.lifecycle_status.strip().lower()

    if lifecycle_status == "cancelled":
        return schemas.ClassroomNextGatheringProjection(
            state="cancelled",
            visibility="visible",
            reason_code="next_gathering_cancelled",
            gathering_id=item.gathering_id,
            title=item.title,
            description=item.description,
            starts_at=starts_at,
            ends_at=ends_at,
        )

    if lifecycle_status != "scheduled" or item.visibility_status != "visible":
        return schemas.ClassroomNextGatheringProjection(
            state="unavailable",
            visibility="visible",
            reason_code="next_gathering_unavailable",
            gathering_id=item.gathering_id,
            title=item.title,
            description=item.description,
            starts_at=starts_at,
            ends_at=ends_at,
        )

    if item.is_live_now and starts_at <= now < ends_at:
        return schemas.ClassroomNextGatheringProjection(
            state="unavailable",
            visibility="visible",
            reason_code="next_gathering_live_transition_deferred",
            gathering_id=item.gathering_id,
            title=item.title,
            description=item.description,
            starts_at=starts_at,
            ends_at=ends_at,
        )

    if item.has_begun:
        return schemas.ClassroomNextGatheringProjection(
            state="held",
            visibility="visible",
            reason_code="next_gathering_held",
            gathering_id=item.gathering_id,
            title=item.title,
            description=item.description,
            starts_at=starts_at,
            ends_at=ends_at,
        )

    return schemas.ClassroomNextGatheringProjection(
        state="scheduled",
        visibility="visible",
        reason_code="next_gathering_scheduled",
        gathering_id=item.gathering_id,
        title=item.title,
        description=item.description,
        starts_at=starts_at,
        ends_at=ends_at,
        countdown_seconds=max(0, int((starts_at - now).total_seconds())),
    )


def _emit_projection_event(
    *,
    event_type: str,
    result: str,
    classroom_id: str,
    learner_subject_id: str,
    gathering_id: str | None,
    reason_code: str | None,
    row_count: int,
) -> None:
    logger.info(
        "cross_classroom_learner_classroom_gathering_projection_%s",
        event_type,
        extra={
            "cross_classroom_learner_classroom_gathering_projection": {
                "event_type": event_type,
                "result": result,
                "classroom_id": classroom_id,
                "learner_subject_id": learner_subject_id,
                "gathering_id": gathering_id,
                "reason_code": reason_code,
                "row_count": row_count,
                "authority_phase": "CG.8",
                "learner_classroom_projection_only": True,
                "eligible_classroom_projection_consumer": True,
                "audience_resolution_mutation": False,
                "gathering_authority": False,
                "audience_definition_authority": False,
                "classroom_identity_authority": False,
                "home_projection": False,
                "celestial_timeline": False,
                "replay_authority": False,
                "recording_authority": False,
                "notification_authority": False,
                "provider_authority": False,
                "frontend_authority": False,
            }
        },
    )


async def read_projection_for_entry_view(
    classroom_id: str,
    *,
    learner_subject_id: str,
    now: datetime | None = None,
) -> schemas.ClassroomNextGatheringProjection:
    evaluated_at = _as_aware_utc(now or _utc_now())
    rows = await projection_repo.list_next_learner_classroom_gathering_rows(
        classroom_id=classroom_id,
        learner_subject_id=learner_subject_id,
        as_of=evaluated_at,
    )
    items = [_source_item(row) for row in rows]
    _validate_no_duplicate_gatherings(items)

    if not items:
        projection = _empty_projection()
        _emit_projection_event(
            event_type="projection_completed",
            result=projection.state,
            classroom_id=classroom_id,
            learner_subject_id=learner_subject_id,
            gathering_id=None,
            reason_code=projection.reason_code,
            row_count=0,
        )
        return projection

    projection = _projection_from_item(item=items[0], now=evaluated_at)
    _emit_projection_event(
        event_type="projection_completed",
        result=projection.state,
        classroom_id=classroom_id,
        learner_subject_id=learner_subject_id,
        gathering_id=str(projection.gathering_id) if projection.gathering_id else None,
        reason_code=projection.reason_code,
        row_count=len(items),
    )
    return projection
