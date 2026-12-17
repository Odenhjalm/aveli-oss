from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from ..repositories import courses as courses_repo
from . import courses_service
from . import intro_selection_state


async def read_intro_selection_state(
    *,
    user_id: str,
    conn: Any | None = None,
    progress_rows: list[dict[str, Any]] | None = None,
    catalog_reader: Callable[[], Awaitable[Sequence[dict[str, Any]]]] | None = None,
) -> dict[str, Any]:
    lock_kwargs: dict[str, Any] = {"user_id": user_id, "conn": conn}
    if progress_rows is not None:
        lock_kwargs["progress_rows"] = progress_rows
    lock_state = await intro_selection_state.read_intro_selection_lock(
        **lock_kwargs,
    )
    progress_kwargs: dict[str, Any] = {"user_id": user_id}
    if conn is not None:
        progress_kwargs["conn"] = conn
    if progress_rows is None:
        progress_rows = await courses_repo.list_intro_selection_progress_rows(
            **progress_kwargs
        )
    blocked_teacher_ids = sorted(
        {
            str(row.get("teacher_id") or "")
            for row in progress_rows
            if bool(row.get("has_incomplete_drip"))
            and str(row.get("teacher_id") or "").strip()
        }
    )
    if bool(lock_state["selection_locked"]):
        # V2_0168: any blocking explicit intro enrollment locks selection
        # globally. The canonical lock also names the course and release date.
        result: dict[str, Any] = {
            "selection_locked": True,
            "selection_lock_reason": lock_state["selection_lock_reason"],
            "eligible_courses": [],
            "active_intro_course": lock_state.get("active_intro_course"),
            "blocked_teacher_ids": blocked_teacher_ids,
        }
        return result

    # Every intro course she already holds, in ANY origin. The three
    # reach_only auto-enrollments are hers to open, so offering one of them
    # as a "new" course to choose would hand her a choice she already has.
    # The LOCK above is explicit-only (a reach_only row never locks her);
    # this exclusion deliberately is not.
    held_kwargs: dict[str, Any] = {"user_id": user_id}
    if conn is not None:
        held_kwargs["conn"] = conn
    enrolled_intro_course_ids = set(
        await courses_repo.list_learner_intro_course_ids(**held_kwargs)
    )
    if catalog_reader is None:
        catalog_rows = await courses_service.list_public_courses(
            search=None,
            limit=None,
            group_position=None,
        )
    else:
        catalog_rows = await catalog_reader()
    eligible_courses = [
        dict(row)
        for row in catalog_rows
        if str(row.get("required_enrollment_source") or "").strip() == "intro"
        and str(row.get("id") or "").strip() not in enrolled_intro_course_ids
        and str(row.get("teacher_id") or "").strip() not in blocked_teacher_ids
    ]

    return {
        "selection_locked": False,
        "selection_lock_reason": None,
        "eligible_courses": eligible_courses,
        "blocked_teacher_ids": blocked_teacher_ids,
    }


class HomeIntroSelectionFacts:

    def __init__(self, *, user_id: str) -> None:
        self._user_id = str(user_id).strip()
        self._progress_rows: list[dict[str, Any]] | None = None
        self._selection_state: dict[str, Any] | None = None

    @property
    def user_id(self) -> str:
        return self._user_id

    def _require_subject(self, user_id: str) -> None:
        if str(user_id).strip() != self._user_id:
            raise ValueError("Home intro facts belong to a different subject")

    async def progress_rows(self, *, user_id: str) -> list[dict[str, Any]]:
        self._require_subject(user_id)
        if self._progress_rows is None:
            self._progress_rows = await courses_repo.list_intro_selection_progress_rows(
                user_id=self._user_id,
            )
        return self._progress_rows

    async def selection_state(self, *, user_id: str) -> dict[str, Any]:
        self._require_subject(user_id)
        if self._selection_state is None:
            self._selection_state = await read_intro_selection_state(
                user_id=self._user_id,
                progress_rows=await self.progress_rows(user_id=user_id),
                catalog_reader=courses_repo.list_home_intro_selection_candidates,
            )
        return self._selection_state


__all__ = ["HomeIntroSelectionFacts", "read_intro_selection_state"]
