from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from .. import schemas
from ..repositories import courses as courses_repo
from . import intro_course_progression_service

SOURCE_AUTHORITY = "intro_selection_state"
POLICY_VERSION = "intro_exploration_recommendation.v2"
KIND = "intro_explore_recommendation"
EVENT_ID = "intro_explore_recommendation"
SOURCE_ID = "intro_selection_state:explore"
ACTION_TYPE = "open_intro_selection"
ACTION_LABEL = "Välj nästa introduktionskurs"
ACTION_LABEL_TEXT_ID = "home.intro_explore_recommendation.cta.open_intro_selection"
ACTION_ROUTE = "/course-intro-redirect"
TITLE = "Du har gjort klart din introduktionskurs — välj nästa"
DESCRIPTION = "I katalogen ser du alla som är öppna för dig."


@dataclass(frozen=True)
class IntroExploreRecommendationProjection:
    event: schemas.HomeEntryCelestialEvent | None
    suppress_intro_selection_available: bool


def _text(value: Any) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized or None


def _int_value(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _completed_intro_course_ids(progress_rows: list[dict[str, Any]]) -> set[str]:
    completed: set[str] = set()
    for row in progress_rows:
        course_id = _text(row.get("course_id"))
        if course_id is None:
            continue
        lesson_count = _int_value(row.get("lesson_count"))
        completed_lesson_count = _int_value(row.get("completed_lesson_count"))
        if (
            lesson_count > 0
            and completed_lesson_count >= lesson_count
            and not bool(row.get("has_incomplete_drip"))
        ):
            completed.add(course_id)
    return completed


def _stable_course_key(course: dict[str, Any]) -> tuple[str, str]:
    return ((_text(course.get("slug")) or "").lower(), _text(course.get("id")) or "")


def _candidate_courses(
    *,
    eligible_courses: Any,
    enrolled_intro_course_ids: set[str],
    completed_intro_course_ids: set[str],
) -> list[dict[str, Any]]:
    if not isinstance(eligible_courses, list):
        return []

    candidates: list[dict[str, Any]] = []
    for item in eligible_courses:
        if not isinstance(item, dict):
            continue
        course_id = _text(item.get("id"))
        slug = _text(item.get("slug"))
        title = _text(item.get("title"))
        if course_id is None or slug is None or title is None:
            continue
        if (
            course_id in enrolled_intro_course_ids
            or course_id in completed_intro_course_ids
        ):
            continue
        candidates.append(dict(item))
    return sorted(candidates, key=_stable_course_key)


async def read_intro_explore_recommendation(
    *,
    user_id: str,
    generated_at: datetime,
    intro_facts: intro_course_progression_service.HomeIntroSelectionFacts | None = None,
) -> IntroExploreRecommendationProjection:
    selection_state = (
        await intro_facts.selection_state(user_id=user_id)
        if intro_facts is not None
        else await intro_course_progression_service.read_intro_selection_state(
            user_id=user_id,
        )
    )
    if bool(selection_state.get("selection_locked")):
        return IntroExploreRecommendationProjection(
            event=None,
            suppress_intro_selection_available=False,
        )

    eligible_courses = selection_state.get("eligible_courses")
    eligible_course_count = (
        len(eligible_courses) if isinstance(eligible_courses, list) else 0
    )
    if eligible_course_count <= 0:
        return IntroExploreRecommendationProjection(
            event=None,
            suppress_intro_selection_available=False,
        )

    progress_rows = (
        await intro_facts.progress_rows(user_id=user_id)
        if intro_facts is not None
        else await courses_repo.list_intro_selection_progress_rows(user_id=user_id)
    )
    completed_intro_course_ids = _completed_intro_course_ids(progress_rows)
    if not completed_intro_course_ids:
        return IntroExploreRecommendationProjection(
            event=None,
            suppress_intro_selection_available=False,
        )

    enrolled_intro_course_ids = {
        course_id
        for row in progress_rows
        if (course_id := _text(row.get("course_id"))) is not None
    }
    candidates = _candidate_courses(
        eligible_courses=eligible_courses,
        enrolled_intro_course_ids=enrolled_intro_course_ids,
        completed_intro_course_ids=completed_intro_course_ids,
    )
    if not candidates:
        return IntroExploreRecommendationProjection(
            event=None,
            suppress_intro_selection_available=True,
        )

    # `candidates` decides whether there is anything left for her to choose.
    # It is deliberately not read past its length: the moment this function
    # reaches for candidates[0] again, the surface is choosing again.
    return IntroExploreRecommendationProjection(
        suppress_intro_selection_available=True,
        event=schemas.HomeEntryCelestialEvent(
            event_id=EVENT_ID,
            category="lesson_release",
            kind=KIND,
            source_authority=SOURCE_AUTHORITY,
            source_id=SOURCE_ID,
            title=TITLE,
            description=DESCRIPTION,
            occurs_at=generated_at,
            state="current",
            is_next=False,
            style=schemas.HomeEntryCelestialEventStyle(
                token="constellation.purple",
                semantic_color="purple",
            ),
            countdown=schemas.HomeEntryCelestialCountdown(mode="none"),
            action=schemas.HomeEntryCelestialAction(
                type=ACTION_TYPE,
                enabled=True,
                label_text_id=ACTION_LABEL_TEXT_ID,
                label=ACTION_LABEL,
                target={"route": ACTION_ROUTE},
            ),
            payload={
                "path": "explore",
                "policy_version": POLICY_VERSION,
                "eligible_course_count": eligible_course_count,
                "selectable_course_count": len(candidates),
            },
        ),
    )


__all__ = [
    "ACTION_LABEL_TEXT_ID",
    "ACTION_ROUTE",
    "ACTION_TYPE",
    "KIND",
    "POLICY_VERSION",
    "SOURCE_AUTHORITY",
    "IntroExploreRecommendationProjection",
    "read_intro_explore_recommendation",
]
