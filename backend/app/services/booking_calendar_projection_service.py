from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Mapping

from .. import schemas
from ..repositories import classrooms as classrooms_repo


class BookingCalendarProjectionWindowError(ValueError):
    pass


ADJACENT_BOOKING_THRESHOLD_MINUTES = 5
ADJACENT_BOOKING_THRESHOLD = timedelta(minutes=ADJACENT_BOOKING_THRESHOLD_MINUTES)
OVERLAP_DETECTION_THRESHOLD = timedelta(0)

_ADVISORY_PRIORITY: dict[schemas.BookingCalendarAdvisoryLevel, int] = {
    "normal": 0,
    "global_teacher_awareness": 1,
    "adjacent": 2,
    "overlapping": 3,
}
_ADVISORY_REASON_CODES: dict[schemas.BookingCalendarAdvisoryLevel, str] = {
    "normal": "booking_calendar.advisory.normal",
    "global_teacher_awareness": (
        "booking_calendar.advisory.global_teacher_awareness"
    ),
    "adjacent": "booking_calendar.advisory.adjacent",
    "overlapping": "booking_calendar.advisory.overlapping",
}
_ADVISORY_RECOMMENDATION_CODES: dict[
    schemas.BookingCalendarAdvisoryLevel,
    str | None,
] = {
    "normal": None,
    "global_teacher_awareness": None,
    "adjacent": "booking_calendar.recommendation.consider_transition_time",
    "overlapping": "booking_calendar.recommendation.simultaneous_live_classrooms",
}


def _duration_minutes(row: Mapping[str, object]) -> int:
    starts_at = row["scheduled_start_at"]
    ends_at = row["scheduled_end_at"]
    duration = ends_at - starts_at  # type: ignore[operator]
    return max(1, int(duration.total_seconds() // 60))


def _ownership(
    row: Mapping[str, object],
    *,
    teacher_id: str,
) -> schemas.BookingCalendarOwnership:
    if str(row["teacher_id"]) == str(teacher_id):
        return "current_teacher"
    return "other_teacher"


def _visibility_level(
    ownership: schemas.BookingCalendarOwnership,
) -> schemas.BookingCalendarVisibilityLevel:
    if ownership == "current_teacher":
        return "current_teacher_full"
    return "other_teacher_planning"


def _booking_block(
    row: Mapping[str, object],
    *,
    teacher_id: str,
) -> schemas.BookingCalendarBlock:
    ownership = _ownership(row, teacher_id=teacher_id)
    return schemas.BookingCalendarBlock(
        booking_id=row["booking_id"],
        classroom_id=row["classroom_id"],
        teacher_id=row["teacher_id"],
        ownership=ownership,
        scheduled_start_at=row["scheduled_start_at"],
        scheduled_end_at=row["scheduled_end_at"],
        duration_minutes=_duration_minutes(row),
        booking_status=row["booking_status"],
        visibility_level=_visibility_level(ownership),
        advisory=schemas.BookingCalendarAdvisoryMetadata(),
    )


def _booking_sort_key(
    block: schemas.BookingCalendarBlock,
) -> tuple[datetime, datetime, str]:
    return (
        block.scheduled_start_at,
        block.scheduled_end_at,
        str(block.booking_id),
    )


def _edge_distance(
    left: schemas.BookingCalendarBlock,
    right: schemas.BookingCalendarBlock,
) -> timedelta:
    return min(
        abs(left.scheduled_end_at - right.scheduled_start_at),
        abs(right.scheduled_end_at - left.scheduled_start_at),
    )


def _overlap_duration(
    left: schemas.BookingCalendarBlock,
    right: schemas.BookingCalendarBlock,
) -> timedelta:
    return min(left.scheduled_end_at, right.scheduled_end_at) - max(
        left.scheduled_start_at,
        right.scheduled_start_at,
    )


def _booking_relationship(
    left: schemas.BookingCalendarBlock,
    right: schemas.BookingCalendarBlock,
) -> schemas.BookingCalendarAdvisoryLevel | None:
    if _edge_distance(left, right) <= ADJACENT_BOOKING_THRESHOLD:
        return "adjacent"
    if _overlap_duration(left, right) > OVERLAP_DETECTION_THRESHOLD:
        return "overlapping"
    return None


def _base_advisory_level(
    block: schemas.BookingCalendarBlock,
) -> schemas.BookingCalendarAdvisoryLevel:
    if block.ownership == "other_teacher":
        return "global_teacher_awareness"
    return "normal"


def _advisory_metadata(
    *,
    awareness_level: schemas.BookingCalendarAdvisoryLevel,
    related_booking_ids: set[object],
) -> schemas.BookingCalendarAdvisoryMetadata:
    return schemas.BookingCalendarAdvisoryMetadata(
        awareness_level=awareness_level,
        reason_code=_ADVISORY_REASON_CODES[awareness_level],
        recommendation_code=_ADVISORY_RECOMMENDATION_CODES[awareness_level],
        related_booking_ids=sorted(
            related_booking_ids,
            key=lambda booking_id: str(booking_id),
        ),
    )


def _analyze_booking_awareness(
    blocks: Sequence[schemas.BookingCalendarBlock],
) -> list[schemas.BookingCalendarBlock]:
    if not blocks:
        return []

    selected_levels: dict[object, schemas.BookingCalendarAdvisoryLevel] = {
        block.booking_id: _base_advisory_level(block)
        for block in blocks
    }
    related_by_level: dict[
        object,
        dict[schemas.BookingCalendarAdvisoryLevel, set[object]],
    ] = {
        block.booking_id: {
            "adjacent": set(),
            "overlapping": set(),
        }
        for block in blocks
    }

    sorted_blocks = sorted(blocks, key=_booking_sort_key)
    for left_index, left in enumerate(sorted_blocks):
        for right in sorted_blocks[left_index + 1 :]:
            relationship = _booking_relationship(left, right)
            if relationship is None:
                continue

            for current, related in ((left, right), (right, left)):
                current_level = selected_levels[current.booking_id]
                if (
                    _ADVISORY_PRIORITY[relationship]
                    > _ADVISORY_PRIORITY[current_level]
                ):
                    selected_levels[current.booking_id] = relationship
                related_by_level[current.booking_id][relationship].add(
                    related.booking_id
                )

    return [
        block.model_copy(
            update={
                "advisory": _advisory_metadata(
                    awareness_level=selected_levels[block.booking_id],
                    related_booking_ids=related_by_level[block.booking_id].get(
                        selected_levels[block.booking_id],
                        set(),
                    ),
                )
            }
        )
        for block in blocks
    ]


async def read_booking_calendar_projection(
    *,
    teacher_id: str,
    view_mode: schemas.BookingCalendarViewMode,
    range_start_at: datetime,
    range_end_at: datetime,
) -> schemas.BookingCalendarProjection:
    if range_start_at >= range_end_at:
        raise BookingCalendarProjectionWindowError(
            "range_start_at must be before range_end_at"
        )

    rows = await classrooms_repo.list_booking_calendar_schedule_rows(
        range_start_at=range_start_at,
        range_end_at=range_end_at,
    )
    return schemas.BookingCalendarProjection(
        view_mode=view_mode,
        range_start_at=range_start_at,
        range_end_at=range_end_at,
        bookings=_analyze_booking_awareness(
            [_booking_block(row, teacher_id=teacher_id) for row in rows]
        ),
    )
