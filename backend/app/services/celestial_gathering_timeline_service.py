from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import datetime
from typing import Any, Literal

from .. import schemas
from ..repositories import celestial_gathering_timeline as timeline_repo
from . import home_gathering_projection_service


logger = logging.getLogger(__name__)

_CELESTIAL_GATHERING_CATEGORY = "live_event"
_CELESTIAL_GATHERING_KIND = "live_session"
_CELESTIAL_GATHERING_SOURCE_AUTHORITY = "backend_gathering_authority"


class CelestialGatheringTimelineError(RuntimeError):
    pass


class CelestialGatheringTimelineConflictError(CelestialGatheringTimelineError):
    pass


def _validate_one_event_per_gathering(
    items: Sequence[schemas.CelestialGatheringTimelineItem],
) -> None:
    gathering_ids = [str(item.gathering_id) for item in items]
    event_ids = [item.event_id for item in items]
    if len(gathering_ids) != len(set(gathering_ids)):
        raise CelestialGatheringTimelineConflictError(
            "celestial_gathering_timeline_duplicate_gathering"
        )
    if len(event_ids) != len(set(event_ids)):
        raise CelestialGatheringTimelineConflictError(
            "celestial_gathering_timeline_duplicate_event"
        )


def _countdown(
    state: str, occurs_at: datetime, ends_at: datetime
) -> schemas.HomeEntryCelestialCountdown:
    if state == "upcoming":
        return schemas.HomeEntryCelestialCountdown(
            mode="until_occurs", target_at=occurs_at
        )
    if state == "current":
        return schemas.HomeEntryCelestialCountdown(mode="until_ends", target_at=ends_at)
    return schemas.HomeEntryCelestialCountdown(mode="none")


def gathering_event(
    *,
    gathering_id: str,
    title: str,
    description: str | None,
    teacher_display_name: str | None,
    occurs_at: datetime,
    ends_at: datetime,
    state: Literal["past", "current", "upcoming"],
    classroom_ids: list[str],
    payload: dict[str, Any],
    action_label: str | None = None,
    classroom_target: dict[str, str] | None = None,
) -> schemas.HomeEntryCelestialEvent:
    join_eligible = state in {"upcoming", "current"}
    target = {
        "gathering_id": gathering_id,
        "source_authority": _CELESTIAL_GATHERING_SOURCE_AUTHORITY,
        "eligible_classroom_ids": classroom_ids,
        "eligible_classroom_count": len(classroom_ids),
        **(classroom_target or {}),
    }
    details = {"gathering_id": gathering_id, **payload}
    if teacher_display_name is not None:
        details["teacher_display_name"] = teacher_display_name
    if join_eligible:
        target["join_presence_id"] = details["join_presence_id"] = (
            f"join_presence:{gathering_id}"
        )
    return schemas.HomeEntryCelestialEvent(
        event_id=f"celestial_gathering:{gathering_id}",
        category=_CELESTIAL_GATHERING_CATEGORY,
        kind=_CELESTIAL_GATHERING_KIND,
        source_authority=_CELESTIAL_GATHERING_SOURCE_AUTHORITY,
        source_id=gathering_id,
        title=title,
        description=description,
        occurs_at=occurs_at,
        ends_at=ends_at,
        state=state,
        is_next=False,
        style=schemas.HomeEntryCelestialEventStyle(
            token="constellation.blue"
            if join_eligible
            else "constellation.turquoise_reserved",
            semantic_color="blue" if join_eligible else "turquoise_reserved",
        ),
        countdown=_countdown(state, occurs_at, ends_at),
        action=schemas.HomeEntryCelestialAction(
            type="open_live_event",
            enabled=classroom_target is not None,
            label=action_label,
            target=target,
        ),
        payload={"cross_classroom_gathering": details},
    )


def event_for_timeline_item(
    item: schemas.CelestialGatheringTimelineItem,
) -> schemas.HomeEntryCelestialEvent:
    classroom_ids = [str(room) for room in item.eligible_classroom_ids]
    return gathering_event(
        gathering_id=str(item.gathering_id),
        title=item.title,
        description=item.description,
        teacher_display_name=item.teacher_display_name,
        occurs_at=item.occurs_at,
        ends_at=item.ends_at,
        state=item.state,
        classroom_ids=classroom_ids,
        payload={
            "audience_definition_id": str(item.audience_definition_id),
            "resolution_id": str(item.resolution_id),
            "audience_type": item.audience_type,
            "eligible_classroom_count": item.eligible_classroom_count,
            "eligible_learner_count": item.eligible_learner_count,
            "eligible_classroom_ids": classroom_ids,
            "learner_eligibility": {
                "eligibility_id": str(item.learner_eligibility_id),
                "reason_code": item.learner_reason_code,
                "source_authority": item.learner_source_authority,
            },
            "home_gathering_projection_consumed": True,
            "celestial_timeline_projection_only": True,
            "classroom_identity_authority": False,
            "replay_authority": False,
            "recording_authority": False,
            "provider_authority": False,
        },
    )


def _emit_timeline_event(
    *,
    subject_id: str,
    candidate_count: int,
    emitted_count: int,
) -> None:
    logger.info(
        "cross_classroom_celestial_gathering_timeline_read",
        extra={
            "cross_classroom_celestial_gathering_timeline": {
                "event_type": "celestial_gathering_timeline_read",
                "result": "accepted",
                "subject_id": subject_id,
                "candidate_count": candidate_count,
                "emitted_count": emitted_count,
                "authority_phase": "CG.6",
                "timeline_projection_only": True,
                "home_gathering_projection_consumer": True,
                "audience_resolution_mutation": False,
                "classroom_identity_authority": False,
                "gathering_authority": False,
                "home_authority": False,
                "replay_authority": False,
                "recording_authority": False,
                "notification_authority": False,
                "provider_authority": False,
                "frontend_authority": False,
            }
        },
    )


async def list_celestial_gathering_timeline_items(
    *,
    subject_id: str,
    generated_at: datetime,
    window_start_at: datetime,
    window_end_at: datetime,
    limit: int,
) -> list[schemas.CelestialGatheringTimelineItem]:
    home_projection_items = (
        await home_gathering_projection_service.list_home_gathering_projection(
            subject_id=subject_id,
            generated_at=generated_at,
            window_start_at=window_start_at,
            window_end_at=window_end_at,
            limit=limit,
        )
    )
    items = timeline_repo.list_celestial_gathering_timeline_items(
        home_projection_items,
        generated_at=generated_at,
    )
    _validate_one_event_per_gathering(items)
    _emit_timeline_event(
        subject_id=subject_id,
        candidate_count=len(home_projection_items),
        emitted_count=len(items),
    )
    return items


async def list_celestial_gathering_events(
    *,
    subject_id: str,
    generated_at: datetime,
    window_start_at: datetime,
    window_end_at: datetime,
    limit: int,
) -> list[schemas.HomeEntryCelestialEvent]:
    items = await list_celestial_gathering_timeline_items(
        subject_id=subject_id,
        generated_at=generated_at,
        window_start_at=window_start_at,
        window_end_at=window_end_at,
        limit=limit,
    )
    return [event_for_timeline_item(item) for item in items]
