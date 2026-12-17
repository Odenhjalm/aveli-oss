from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from .. import schemas
from ..repositories import home_gathering_projection as projection_repo
from . import eligible_classroom_projection_service


logger = logging.getLogger(__name__)


class HomeGatheringProjectionError(RuntimeError):
    pass


class HomeGatheringProjectionConflictError(HomeGatheringProjectionError):
    pass


def _nonblank(value: Any) -> str | None:
    text = str(value or "").strip()
    return text or None


def _as_classroom_ids(value: Any) -> list[str]:
    if not isinstance(value, list | tuple):
        return []
    return [str(item) for item in value if str(item or "").strip()]


def _projection_item(row: Mapping[str, Any]) -> schemas.HomeGatheringProjectionItem:
    eligible_classroom_ids = _as_classroom_ids(row.get("eligible_classroom_ids"))
    return schemas.HomeGatheringProjectionItem(
        gathering_id=row["gathering_id"],
        teacher_subject_id=row["teacher_subject_id"],
        teacher_display_name=_nonblank(row.get("teacher_display_name")),
        audience_definition_id=row["audience_definition_id"],
        resolution_id=row["resolution_id"],
        title=str(row["title"]),
        description=row.get("description"),
        starts_at=row["scheduled_start_at"],
        ends_at=row["scheduled_end_at"],
        lifecycle_status=row["lifecycle_status"],
        visibility_status=row["visibility_status"],
        audience_type=row["audience_type"],
        eligible_classroom_count=len(eligible_classroom_ids),
        eligible_learner_count=int(row.get("eligible_learner_count") or 0),
        eligible_classroom_ids=eligible_classroom_ids,
        learner_eligibility_id=row["learner_eligibility_id"],
        learner_reason_code=row["learner_reason_code"],
        learner_source_authority=row["learner_source_authority"],
        learner_source_snapshot=dict(row.get("learner_source_snapshot") or {}),
        eligible_since=row["eligible_since"],
        resolved_at=row["resolved_at"],
    )


async def _with_eligible_classroom_projection(
    row: Mapping[str, Any],
) -> Mapping[str, Any]:
    projection_response = await eligible_classroom_projection_service.read_projection(
        str(row["gathering_id"]),
        teacher_id=str(row["teacher_subject_id"]),
    )
    projection = projection_response.eligible_classroom_projection
    enriched = dict(row)
    enriched["eligible_classroom_ids"] = [
        str(item.classroom_id) for item in projection.eligible_classrooms
    ]
    enriched["eligible_classroom_count"] = projection.eligible_classroom_count
    enriched["eligible_learner_count"] = (
        projection.resolution_eligible_learner_count
    )
    return enriched


def _validate_one_projection_per_gathering(
    items: Sequence[schemas.HomeGatheringProjectionItem],
) -> None:
    gathering_ids = [str(item.gathering_id) for item in items]
    if len(gathering_ids) != len(set(gathering_ids)):
        raise HomeGatheringProjectionConflictError(
            "home_gathering_projection_duplicate_gathering"
        )


def _emit_projection_event(
    *,
    subject_id: str,
    candidate_count: int,
    emitted_count: int,
) -> None:
    logger.info(
        "cross_classroom_home_gathering_projection_read",
        extra={
            "cross_classroom_home_gathering_projection": {
                "event_type": "home_gathering_projection_read",
                "result": "accepted",
                "subject_id": subject_id,
                "candidate_count": candidate_count,
                "emitted_count": emitted_count,
                "authority_phase": "CG.5",
                "home_projection_only": True,
                "audience_resolution_mutation": False,
                "eligible_classroom_projection_consumer": True,
                "classroom_identity_authority": False,
                "gathering_authority": False,
                "replay_authority": False,
                "recording_authority": False,
                "notification_authority": False,
                "provider_authority": False,
                "frontend_authority": False,
            }
        },
    )


async def list_home_gathering_projection(
    *,
    subject_id: str,
    generated_at: datetime,
    window_start_at: datetime,
    window_end_at: datetime,
    limit: int,
) -> list[schemas.HomeGatheringProjectionItem]:
    del generated_at
    rows = await projection_repo.list_home_gathering_projection_rows(
        subject_id=subject_id,
        window_start_at=window_start_at,
        window_end_at=window_end_at,
        limit=limit,
    )
    enriched_rows = [
        await _with_eligible_classroom_projection(row)
        for row in rows
    ]
    items = [_projection_item(row) for row in enriched_rows]
    _validate_one_projection_per_gathering(items)
    _emit_projection_event(
        subject_id=subject_id,
        candidate_count=len(rows),
        emitted_count=len(items),
    )
    return items
