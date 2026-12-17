from __future__ import annotations

from typing import Any
from uuid import UUID

from ..repositories import learner_continue_learning_state, lesson_first_opens


def _uuid_text(value: str | UUID, label: str) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise ValueError(f"{label} is required")
    try:
        return str(UUID(normalized))
    except ValueError as exc:
        raise ValueError(f"{label} must be a UUID") from exc


async def record_successful_lesson_view_open(
    *,
    user_id: str | UUID,
    course_id: str | UUID,
    lesson_id: str | UUID,
    conn: Any | None = None,
) -> dict[str, Any]:
    await lesson_first_opens.record_first_open(
        user_id=_uuid_text(user_id, "user_id"),
        course_id=_uuid_text(course_id, "course_id"),
        lesson_id=_uuid_text(lesson_id, "lesson_id"),
        conn=conn,
    )
    return await learner_continue_learning_state.upsert_learner_continue_learning_state(
        user_id=_uuid_text(user_id, "user_id"),
        course_id=_uuid_text(course_id, "course_id"),
        lesson_id=_uuid_text(lesson_id, "lesson_id"),
        conn=conn,
    )


async def read_current_continue_learning_pointer(
    *,
    user_id: str | UUID,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    return await learner_continue_learning_state.get_learner_continue_learning_state(
        user_id=_uuid_text(user_id, "user_id"),
        conn=conn,
    )


__all__ = [
    "read_current_continue_learning_pointer",
    "record_successful_lesson_view_open",
]
