from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence

from ..repositories import courses as courses_repo

POLICY_VERSION = "lesson_progression_navigation.v1"

# A premium course is bought or granted whole, not earned lesson by lesson.
# Its lessons all carry an app.enrollment_lesson_access row from the moment the
# enrollment is written, so the only thing that was still closing them one at a
# time was the completion-order rule below. That rule belongs to the intro
# product, where the course is dripped and walked in order; on a purchased
# course it made the learner look at a course she owns with one lesson open.
#
# `required_enrollment_source = 'purchase'` is the canonical premium marker
# (course_access_contract.md §6B), carried on the entry-enrollment row by
# courses_repo.list_course_entry_enrollments. When the field is absent the rule
# stays on: an unknown course is treated as the ordered kind, never the open one.
_PURCHASE_ENROLLMENT_SOURCE = "purchase"


@dataclass(frozen=True)
class LessonProgressionNavigationState:
    policy_version: str
    state: str
    reason_code: str | None
    course_id: str | None
    current_unlock_position: int
    max_required_lesson_position: int
    required_lesson_count: int
    completed_required_lesson_count: int
    missing_required_count: int
    earliest_incomplete_lesson: dict[str, Any] | None
    recovery_lesson: dict[str, Any] | None
    progression_safe_target_ids: frozenset[str]
    target_lesson_id: str | None = None
    target_progression_safe: bool | None = None


def _empty_state(
    *,
    reason_code: str,
    course_id: str | None = None,
    target_lesson_id: str | None = None,
) -> LessonProgressionNavigationState:
    return LessonProgressionNavigationState(
        policy_version=POLICY_VERSION,
        state="unavailable",
        reason_code=reason_code,
        course_id=course_id,
        current_unlock_position=0,
        max_required_lesson_position=0,
        required_lesson_count=0,
        completed_required_lesson_count=0,
        missing_required_count=0,
        earliest_incomplete_lesson=None,
        recovery_lesson=None,
        progression_safe_target_ids=frozenset(),
        target_lesson_id=target_lesson_id,
        target_progression_safe=False if target_lesson_id is not None else None,
    )


def _text(value: Any) -> str:
    return str(value or "").strip()


def _int_value(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _coerce_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.endswith("Z"):
            text = f"{text[:-1]}+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
    else:
        return None

    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _lesson_optional_for_enrollment(
    lesson: Mapping[str, Any],
    enrollment: Mapping[str, Any] | None,
) -> bool:
    if enrollment is None:
        return False
    lesson_created_at = _coerce_datetime(lesson.get("created_at"))
    enrollment_granted_at = _coerce_datetime(enrollment.get("granted_at"))
    if lesson_created_at is None or enrollment_granted_at is None:
        return False
    return lesson_created_at > enrollment_granted_at


def lesson_optional_for_enrollment(
    lesson: Mapping[str, Any],
    enrollment: Mapping[str, Any] | None,
) -> bool:
    return _lesson_optional_for_enrollment(lesson, enrollment)


def _lesson_identity_granted(
    lesson: Mapping[str, Any],
    *,
    is_enrolled: bool,
) -> bool:
    return bool(is_enrolled and lesson.get("identity_access_granted") is True)


def _completion_order_enforced(enrollment: Mapping[str, Any] | None) -> bool:
    if enrollment is None:
        return True
    return _text(enrollment.get("required_enrollment_source")) != (
        _PURCHASE_ENROLLMENT_SOURCE
    )


def _lesson_completed(lesson: Mapping[str, Any]) -> bool:
    return lesson.get("completed_at") is not None


def _lesson_position(lesson: Mapping[str, Any]) -> int:
    return _int_value(lesson.get("position") or lesson.get("lesson_position"))


def _ordered_lessons(
    lessons: Sequence[Mapping[str, Any]],
) -> list[Mapping[str, Any]]:
    return sorted(
        lessons,
        key=lambda lesson: (
            _lesson_position(lesson),
            _text(lesson.get("id") or lesson.get("lesson_id")),
        ),
    )


def _lesson_payload(
    lesson: Mapping[str, Any],
    *,
    course_id: str,
    course_slug: str | None,
    course_title: str | None,
) -> dict[str, Any]:
    lesson_id = _text(lesson.get("id") or lesson.get("lesson_id"))
    return {
        "lesson_id": lesson_id,
        "course_id": _text(lesson.get("course_id")) or course_id,
        "course_slug": course_slug,
        "course_title": course_title,
        "lesson_title": lesson.get("lesson_title"),
        "position": _lesson_position(lesson),
        "lesson_position": _lesson_position(lesson),
    }


def build_navigation_state_from_lessons(
    *,
    course_id: str,
    lessons: Sequence[Mapping[str, Any]],
    enrollment: Mapping[str, Any] | None,
    target_lesson_id: str | None = None,
    course_slug: str | None = None,
    course_title: str | None = None,
) -> LessonProgressionNavigationState:
    normalized_course_id = _text(course_id)
    normalized_target_lesson_id = _text(target_lesson_id) or None
    if not normalized_course_id:
        return _empty_state(
            reason_code="course_id_missing",
            target_lesson_id=normalized_target_lesson_id,
        )

    is_enrolled = enrollment is not None
    current_unlock_position = _int_value(
        enrollment.get("current_unlock_position") if enrollment is not None else 0
    )
    ordered_lessons = _ordered_lessons(lessons)
    required_lessons = [
        lesson
        for lesson in ordered_lessons
        if not _lesson_optional_for_enrollment(lesson, enrollment)
    ]
    required_lesson_count = len(required_lessons)
    completed_required_lesson_count = sum(
        1 for lesson in required_lessons if _lesson_completed(lesson)
    )
    missing_required_count = max(
        0,
        required_lesson_count - completed_required_lesson_count,
    )
    max_required_lesson_position = max(
        (_lesson_position(lesson) for lesson in required_lessons),
        default=0,
    )

    completion_order_enforced = _completion_order_enforced(enrollment)
    progression_safe_target_ids: set[str] = set()
    earliest_incomplete_lesson: dict[str, Any] | None = None
    prior_accessible_incomplete_required_seen = False

    for lesson in ordered_lessons:
        lesson_id = _text(lesson.get("id") or lesson.get("lesson_id"))
        if not lesson_id:
            continue
        identity_granted = _lesson_identity_granted(lesson, is_enrolled=is_enrolled)
        is_required = not _lesson_optional_for_enrollment(lesson, enrollment)

        if not is_required:
            if identity_granted:
                progression_safe_target_ids.add(lesson_id)
            continue

        if _lesson_completed(lesson):
            if identity_granted:
                progression_safe_target_ids.add(lesson_id)
            continue

        if identity_granted and not prior_accessible_incomplete_required_seen:
            progression_safe_target_ids.add(lesson_id)
            earliest_incomplete_lesson = _lesson_payload(
                lesson,
                course_id=normalized_course_id,
                course_slug=course_slug,
                course_title=course_title,
            )
            prior_accessible_incomplete_required_seen = True
            continue

        if identity_granted:
            # Not the recommended lesson — the first incomplete one above
            # keeps that role — but on a premium course an incomplete lesson
            # further down is openable all the same.
            if not completion_order_enforced:
                progression_safe_target_ids.add(lesson_id)
            prior_accessible_incomplete_required_seen = True

    if not is_enrolled:
        state = "unavailable"
        reason_code = "not_enrolled"
    elif required_lesson_count == 0:
        state = "complete"
        reason_code = "no_required_lessons"
    elif missing_required_count == 0:
        state = "complete"
        reason_code = None
    elif earliest_incomplete_lesson is not None:
        state = "in_progress"
        reason_code = None
    else:
        state = "blocked"
        reason_code = "no_unlocked_incomplete_required_lesson"

    target_progression_safe: bool | None = None
    if normalized_target_lesson_id is not None:
        target_progression_safe = (
            normalized_target_lesson_id in progression_safe_target_ids
        )
        if not target_progression_safe:
            reason_code = "completion_order_blocked"
            state = "blocked"

    return LessonProgressionNavigationState(
        policy_version=POLICY_VERSION,
        state=state,
        reason_code=reason_code,
        course_id=normalized_course_id,
        current_unlock_position=current_unlock_position,
        max_required_lesson_position=max_required_lesson_position,
        required_lesson_count=required_lesson_count,
        completed_required_lesson_count=completed_required_lesson_count,
        missing_required_count=missing_required_count,
        earliest_incomplete_lesson=earliest_incomplete_lesson,
        recovery_lesson=earliest_incomplete_lesson,
        progression_safe_target_ids=frozenset(progression_safe_target_ids),
        target_lesson_id=normalized_target_lesson_id,
        target_progression_safe=target_progression_safe,
    )


async def read_course_navigation_state(
    *,
    user_id: str,
    course_id: str,
    target_lesson_id: str | None = None,
    course_slug: str | None = None,
    course_title: str | None = None,
    conn: Any | None = None,
) -> LessonProgressionNavigationState:
    normalized_user_id = _text(user_id)
    normalized_course_id = _text(course_id)
    if not normalized_user_id or not normalized_course_id:
        return _empty_state(
            reason_code="subject_or_course_missing",
            course_id=normalized_course_id or None,
            target_lesson_id=_text(target_lesson_id) or None,
        )

    lesson_kwargs: dict[str, Any] = {"user_id": normalized_user_id}
    enrollment_kwargs: dict[str, Any] = {}
    if conn is not None:
        lesson_kwargs["conn"] = conn
        enrollment_kwargs["conn"] = conn
    lessons = list(
        await courses_repo.list_course_entry_lessons(
            normalized_course_id,
            **lesson_kwargs,
        )
    )
    enrollment = await courses_repo.get_course_entry_enrollment(
        normalized_user_id,
        normalized_course_id,
        **enrollment_kwargs,
    )
    return build_navigation_state_from_lessons(
        course_id=normalized_course_id,
        lessons=lessons,
        enrollment=enrollment,
        target_lesson_id=target_lesson_id,
        course_slug=course_slug,
        course_title=course_title,
    )


async def read_target_navigation_state(
    *,
    user_id: str,
    lesson_id: str,
    conn: Any | None = None,
) -> LessonProgressionNavigationState:
    normalized_lesson_id = _text(lesson_id)
    if not normalized_lesson_id:
        return _empty_state(reason_code="lesson_id_missing")

    lesson_kwargs: dict[str, Any] = {}
    if conn is not None:
        lesson_kwargs["conn"] = conn
    lesson = await courses_repo.get_lesson(normalized_lesson_id, **lesson_kwargs)
    if lesson is None:
        return _empty_state(
            reason_code="target_lesson_not_found",
            target_lesson_id=normalized_lesson_id,
        )

    course_id = _text(lesson.get("course_id"))
    if not course_id:
        return _empty_state(
            reason_code="target_course_missing",
            target_lesson_id=normalized_lesson_id,
        )

    return await read_course_navigation_state(
        user_id=user_id,
        course_id=course_id,
        target_lesson_id=normalized_lesson_id,
        conn=conn,
    )


async def read_intro_selection_recovery_state(
    *,
    user_id: str,
    conn: Any | None = None,
) -> LessonProgressionNavigationState:
    progress_kwargs: dict[str, Any] = {"user_id": user_id}
    if conn is not None:
        progress_kwargs["conn"] = conn
    progress_rows = await courses_repo.list_intro_selection_progress_rows(
        **progress_kwargs
    )

    for row in progress_rows:
        lesson_count = _int_value(row.get("lesson_count"))
        completed_lesson_count = _int_value(row.get("completed_lesson_count"))
        if (
            not bool(row.get("has_incomplete_drip"))
            and lesson_count > 0
            and completed_lesson_count < lesson_count
        ):
            return await read_course_navigation_state(
                user_id=user_id,
                course_id=_text(row.get("course_id")),
                course_slug=_text(row.get("course_slug")) or None,
                course_title=_text(row.get("course_title")) or None,
                conn=conn,
            )

    return _empty_state(reason_code="intro_selection_recovery_not_applicable")


__all__ = [
    "POLICY_VERSION",
    "LessonProgressionNavigationState",
    "build_navigation_state_from_lessons",
    "lesson_optional_for_enrollment",
    "read_course_navigation_state",
    "read_intro_selection_recovery_state",
    "read_target_navigation_state",
]
