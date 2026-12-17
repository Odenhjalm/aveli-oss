from __future__ import annotations

import logging
from typing import Any, Mapping, Sequence

from .. import schemas
from ..repositories import eligible_classroom_projection as projection_repo


logger = logging.getLogger(__name__)


class EligibleClassroomProjectionError(RuntimeError):
    pass


class EligibleClassroomProjectionNotFoundError(EligibleClassroomProjectionError):
    pass


class EligibleClassroomProjectionForbiddenError(EligibleClassroomProjectionError):
    pass


class EligibleClassroomProjectionConflictError(EligibleClassroomProjectionError):
    pass


def _projection_status(row: Mapping[str, Any]) -> str:
    if row.get("audience_definition_id") is None:
        return "unavailable"
    resolution_status = row.get("resolution_status")
    if resolution_status is None:
        return "unresolved"
    if resolution_status == "current":
        return "ready"
    if resolution_status in {"blocked", "stale", "unavailable"}:
        return str(resolution_status)
    return "unavailable"


def _projection_failure_code(row: Mapping[str, Any]) -> str | None:
    if row.get("audience_definition_id") is None:
        return "audience_definition_missing"
    if row.get("resolution_id") is None:
        return "audience_resolution_missing"
    value = row.get("failure_code")
    return str(value) if value else None


def _classroom_item(
    row: Mapping[str, Any],
) -> schemas.EligibleClassroomProjectionItem:
    return schemas.EligibleClassroomProjectionItem(
        eligibility_id=row["eligibility_id"],
        resolution_id=row["resolution_id"],
        gathering_id=row["gathering_id"],
        audience_definition_id=row["audience_definition_id"],
        classroom_id=row["classroom_id"],
        course_group_id=row["course_group_id"],
        classroom_lifecycle_status=row["classroom_lifecycle_status"],
        eligibility_state=row["eligibility_state"],
        reason_code=row["reason_code"],
        source_authority=row["source_authority"],
        source_snapshot=dict(row.get("source_snapshot") or {}),
        eligible_since=row["eligible_since"],
    )


def _validate_no_duplicate_classrooms(
    items: Sequence[schemas.EligibleClassroomProjectionItem],
) -> None:
    classroom_ids = [str(item.classroom_id) for item in items]
    if len(classroom_ids) != len(set(classroom_ids)):
        raise EligibleClassroomProjectionConflictError(
            "eligible_classroom_projection_duplicate"
        )


def _summary(
    *,
    header: Mapping[str, Any],
    items: Sequence[schemas.EligibleClassroomProjectionItem],
) -> schemas.EligibleClassroomProjectionSummary:
    status = _projection_status(header)
    resolution_count = int(header.get("eligible_classroom_count") or 0)
    if status == "ready" and resolution_count != len(items):
        raise EligibleClassroomProjectionConflictError(
            "eligible_classroom_projection_count_mismatch"
        )
    return schemas.EligibleClassroomProjectionSummary(
        gathering_id=header["gathering_id"],
        audience_definition_id=header.get("audience_definition_id"),
        resolution_id=header.get("resolution_id"),
        projection_status=status,
        resolution_status=header.get("resolution_status"),
        audience_type=header.get("audience_type"),
        eligible_classroom_count=len(items),
        resolution_eligible_classroom_count=resolution_count,
        resolution_eligible_learner_count=int(
            header.get("eligible_learner_count") or 0
        ),
        failure_code=_projection_failure_code(header),
        failure_detail=header.get("failure_detail"),
        resolved_at=header.get("resolved_at"),
        stale_at=header.get("stale_at"),
        eligible_classrooms=list(items),
    )


def _emit_projection_event(
    *,
    gathering_id: str,
    teacher_id: str,
    projection_status: str,
    eligible_classroom_count: int,
    reason_code: str | None,
) -> None:
    logger.info(
        "cross_classroom_eligible_classroom_projection_read",
        extra={
            "cross_classroom_eligible_classroom_projection": {
                "event_type": "eligible_classroom_projection_read",
                "result": "accepted",
                "gathering_id": gathering_id,
                "teacher_id": teacher_id,
                "projection_status": projection_status,
                "eligible_classroom_count": eligible_classroom_count,
                "reason_code": reason_code,
                "authority_phase": "CG.4",
                "read_composition_only": True,
                "audience_resolution_mutation": False,
                "gathering_authority": False,
                "audience_definition_authority": False,
                "classroom_identity_authority": False,
                "learner_identity_authority": False,
                "home_projection": False,
                "celestial_timeline": False,
                "replay_authority": False,
                "recording_authority": False,
                "notification_authority": False,
                "provider_authority": False,
                "live_broadcast_authority": False,
                "frontend_authority": False,
            }
        },
    )


async def read_projection(
    gathering_id: str,
    *,
    teacher_id: str,
) -> schemas.StudioEligibleClassroomProjectionResponse:
    header = await projection_repo.get_projection_header(gathering_id=gathering_id)
    if header is None:
        raise EligibleClassroomProjectionNotFoundError("gathering_not_found")
    if str(header["teacher_subject_id"]) != teacher_id:
        raise EligibleClassroomProjectionForbiddenError("teacher_gathering_forbidden")

    items: list[schemas.EligibleClassroomProjectionItem] = []
    if header.get("resolution_status") == "current":
        resolution_id = str(header["resolution_id"])
        rows = await projection_repo.list_eligible_classrooms(
            resolution_id=resolution_id,
        )
        items = [_classroom_item(row) for row in rows]
        _validate_no_duplicate_classrooms(items)

    projection = _summary(header=header, items=items)
    _emit_projection_event(
        gathering_id=gathering_id,
        teacher_id=teacher_id,
        projection_status=projection.projection_status,
        eligible_classroom_count=projection.eligible_classroom_count,
        reason_code=projection.failure_code,
    )
    return schemas.StudioEligibleClassroomProjectionResponse(
        eligible_classroom_projection=projection,
    )
