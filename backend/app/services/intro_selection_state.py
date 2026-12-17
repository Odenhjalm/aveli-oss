from __future__ import annotations

from typing import Any, Sequence
from uuid import UUID

from ..repositories import courses as courses_repo


def _unlocked_intro_selection_lock() -> dict[str, Any]:
    return {
        "selection_locked": False,
        "selection_lock_reason": None,
    }


def _locked_intro_selection_lock(reason: str) -> dict[str, Any]:
    return {
        "selection_locked": True,
        "selection_lock_reason": reason,
    }


def _blocking_rows(progress_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [row for row in progress_rows if bool(row.get("has_incomplete_drip"))]


def _longest_blocking_row(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The row that blocks longest wins.

    A row WITHOUT a projection outranks every dated one: presenting a date
    while an undated enrollment still blocks would announce an upper bound the
    gate does not honor.
    """
    blocking_row: dict[str, Any] | None = None
    for row in rows:
        if blocking_row is None:
            blocking_row = row
            continue
        current = blocking_row.get("selection_blocked_until_latest")
        candidate = row.get("selection_blocked_until_latest")
        if current is None:
            continue
        if candidate is None or candidate > current:
            blocking_row = row
    return blocking_row


def _lock_from_progress_rows(
    progress_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    blocking_row = _longest_blocking_row(_blocking_rows(progress_rows))
    if blocking_row is None:
        return _unlocked_intro_selection_lock()

    lock = _locked_intro_selection_lock("incomplete_drip")
    lock["active_intro_course"] = {
        "course_slug": str(blocking_row.get("course_slug") or "") or None,
        "course_title": str(blocking_row.get("course_title") or "") or None,
        "teacher_id": str(blocking_row.get("teacher_id") or "") or None,
        "selection_available_at": blocking_row.get("selection_blocked_until_latest"),
    }
    return lock


def _lock_from_state_row(row: dict[str, Any]) -> dict[str, Any]:
    """Same consumer, batch form. See _lock_from_progress_rows.

    `blocking_teacher_ids` is the SQL's per-enrollment evidence, still emitted
    for display (which teacher's course she's mid-way through); the verdict
    itself is now global (V2_0168): any entry at all locks selection, for
    every teacher, because the read model already excludes `reach_only` rows
    and the gate keeps at most one `explicit` blocker alive at a time.
    """
    blocking_teacher_ids = {
        str(value) for value in (row.get("blocking_teacher_ids") or []) if value
    }
    if not blocking_teacher_ids:
        return _unlocked_intro_selection_lock()
    return _locked_intro_selection_lock("incomplete_drip")


async def read_intro_selection_lock(
    *,
    user_id: str,
    teacher_id: str | None = None,
    conn: Any | None = None,
    progress_rows: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """`teacher_id` is accepted for call-site compatibility and otherwise
    unused: since V2_0168 the verdict is global (see `_lock_from_progress_rows`)
    — asking about one teacher and asking about nobody now answer the same
    question."""
    if progress_rows is None:
        progress_kwargs: dict[str, Any] = {"user_id": user_id}
        if conn is not None:
            progress_kwargs["conn"] = conn
        progress_rows = await courses_repo.list_intro_selection_progress_rows(
            **progress_kwargs
        )
    return _lock_from_progress_rows(progress_rows)


async def read_intro_selection_locks(
    *,
    user_ids: Sequence[str | UUID],
    teacher_id: str | None = None,
    conn: Any | None = None,
) -> dict[str, dict[str, Any]]:
    """`teacher_id` is accepted for call-site compatibility and otherwise
    unused: since V2_0168 the verdict is global (see `_lock_from_state_row`)."""
    normalized_user_ids = sorted(
        {
            str(UUID(str(user_id).strip()))
            for user_id in user_ids
            if str(user_id).strip()
        }
    )
    states = {
        user_id: _unlocked_intro_selection_lock()
        for user_id in normalized_user_ids
    }
    if not normalized_user_ids:
        return states

    lock_kwargs: dict[str, Any] = {"user_ids": normalized_user_ids}
    if conn is not None:
        lock_kwargs["conn"] = conn
    lock_rows = await courses_repo.list_intro_selection_lock_state_rows(
        **lock_kwargs
    )

    for row in lock_rows:
        learner_id = str(UUID(str(row.get("learner_id"))))
        states[learner_id] = _lock_from_state_row(row)

    return states


__all__ = ["read_intro_selection_lock", "read_intro_selection_locks"]
