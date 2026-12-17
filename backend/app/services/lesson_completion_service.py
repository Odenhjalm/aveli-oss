from __future__ import annotations

import logging
from typing import Any

from ..db import pool
from ..repositories import lesson_completions
from . import (
    courses_service,
    intro_completion_special_offer_eligibility_service,
    learner_course_family_progression_service,
)


logger = logging.getLogger(__name__)


class LessonCompletionServiceInvariantError(RuntimeError):
    def __init__(self, detail: str) -> None:
        super().__init__(detail)


async def complete_lesson(
    *,
    user_id: str,
    lesson_id: str,
    app_entry_validated: bool = False,
) -> dict[str, Any]:
    async with pool.connection() as active_conn:  # type: ignore
        access = await courses_service.read_canonical_lesson_access(
            user_id,
            lesson_id,
            conn=active_conn,
        )
        if access["lesson"] is None:
            return {"status": "lesson_not_found", "completion": None}
        if access["can_access"] is False:
            return {"status": "access_denied", "completion": None}

        course_id = str(access["lesson"].get("course_id") or "").strip()
        if not course_id:
            raise LessonCompletionServiceInvariantError(
                "lesson completion access result is missing course_id"
            )

        existing = await lesson_completions.get_lesson_completion(
            user_id=user_id,
            lesson_id=lesson_id,
            conn=active_conn,
        )
        if existing is not None:
            progression = await _evaluate_course_family_progression(
                user_id=user_id,
                course_id=course_id,
                lesson_id=lesson_id,
                completion=existing,
                completion_status="already_completed",
                app_entry_validated=app_entry_validated,
                conn=active_conn,
            )
            return {
                "status": "already_completed",
                "completion": existing,
                "course_family_progression": progression,
            }

        try:
            created = await lesson_completions.create_lesson_completion(
                user_id=user_id,
                course_id=course_id,
                lesson_id=lesson_id,
                completion_source="manual",
                conn=active_conn,
            )
        except lesson_completions.LessonCompletionAlreadyExistsError:
            existing = await lesson_completions.get_lesson_completion(
                user_id=user_id,
                lesson_id=lesson_id,
                conn=active_conn,
            )
            if existing is None:
                raise LessonCompletionServiceInvariantError(
                    "lesson completion duplicate was raised but no row was readable"
                )
            progression = await _evaluate_course_family_progression(
                user_id=user_id,
                course_id=course_id,
                lesson_id=lesson_id,
                completion=existing,
                completion_status="already_completed",
                app_entry_validated=app_entry_validated,
                conn=active_conn,
            )
            return {
                "status": "already_completed",
                "completion": existing,
                "course_family_progression": progression,
            }
        except (
            lesson_completions.LessonCompletionUnknownUserError,
            lesson_completions.LessonCompletionInvalidLessonCourseError,
            lesson_completions.LessonCompletionInvalidSourceError,
        ) as exc:
            raise LessonCompletionServiceInvariantError(
                "lesson completion repository raised an invariant violation"
            ) from exc

        try:
            await intro_completion_special_offer_eligibility_service.evaluate_after_lesson_completion_safely(
                user_id=user_id,
                course_id=course_id,
                lesson_id=lesson_id,
                completion=created,
                trigger_source="manual_lesson_completion",
                conn=active_conn,
            )
        except Exception:  # pragma: no cover - defensive isolation belt
            logger.exception(
                "Intro-completion Special Offer dry-run hook failed after manual completion",
                extra={
                    "user_id": user_id,
                    "course_id": course_id,
                    "lesson_id": lesson_id,
                },
            )

        from . import intro_transition_milestone_service

        await intro_transition_milestone_service.evaluate_after_final_lesson_opened_safely(
            user_id=user_id,
            course_id=course_id,
            lesson_id=lesson_id,
            trigger_source=(
                intro_transition_milestone_service.FINAL_LESSON_COMPLETED_TRIGGER_SOURCE
            ),
            conn=active_conn,
        )

        progression = await _evaluate_course_family_progression(
            user_id=user_id,
            course_id=course_id,
            lesson_id=lesson_id,
            completion=created,
            completion_status="completed",
            app_entry_validated=app_entry_validated,
            conn=active_conn,
        )

        await active_conn.commit()
        return {
            "status": "completed",
            "completion": created,
            "course_family_progression": progression,
        }


async def _evaluate_course_family_progression(
    *,
    user_id: str,
    course_id: str,
    lesson_id: str,
    completion: dict[str, Any],
    completion_status: str,
    app_entry_validated: bool,
    conn: Any,
) -> dict[str, Any]:
    return await learner_course_family_progression_service.evaluate_after_completion_safely(
        user_id=user_id,
        source_course_id=course_id,
        source_lesson_id=lesson_id,
        completion=completion,
        completion_status=completion_status,
        app_entry_validated=app_entry_validated,
        conn=conn,
    )


__all__ = [
    "LessonCompletionServiceInvariantError",
    "complete_lesson",
]
