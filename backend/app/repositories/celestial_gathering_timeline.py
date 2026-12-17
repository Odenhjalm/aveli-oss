from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from .. import schemas


def _timeline_state(
    item: schemas.HomeGatheringProjectionItem,
    *,
    generated_at: datetime,
) -> str:
    if generated_at >= item.ends_at:
        return "past"
    if generated_at >= item.starts_at:
        return "current"
    return "upcoming"


def list_celestial_gathering_timeline_items(
    home_projection_items: Sequence[schemas.HomeGatheringProjectionItem],
    *,
    generated_at: datetime,
) -> list[schemas.CelestialGatheringTimelineItem]:
    timeline_items = [
        schemas.CelestialGatheringTimelineItem(
            gathering_id=item.gathering_id,
            event_id=f"celestial_gathering:{item.gathering_id}",
            source_authority="backend_gathering_authority",
            teacher_display_name=item.teacher_display_name,
            title=item.title,
            description=item.description,
            occurs_at=item.starts_at,
            ends_at=item.ends_at,
            state=_timeline_state(item, generated_at=generated_at),
            audience_definition_id=item.audience_definition_id,
            resolution_id=item.resolution_id,
            audience_type=item.audience_type,
            eligible_classroom_count=item.eligible_classroom_count,
            eligible_learner_count=item.eligible_learner_count,
            eligible_classroom_ids=item.eligible_classroom_ids,
            learner_eligibility_id=item.learner_eligibility_id,
            learner_reason_code=item.learner_reason_code,
            learner_source_authority=item.learner_source_authority,
        )
        for item in home_projection_items
    ]
    return sorted(
        timeline_items,
        key=lambda item: (
            item.occurs_at,
            item.ends_at,
            str(item.gathering_id),
        ),
    )
