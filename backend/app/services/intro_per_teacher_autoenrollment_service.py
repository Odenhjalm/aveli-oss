
from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

from .. import db
from ..repositories import courses as courses_repo
from ..repositories import course_achievements


logger = logging.getLogger(__name__)

OUTCOME_CREATED = "created"
OUTCOME_SKIPPED_EXISTING_TEACHER = "skipped_existing_teacher"
OUTCOME_SKIPPED_NO_MEMBERSHIP = "skipped_no_membership"
OUTCOME_SKIPPED_NO_QUALIFIED_TEACHER = "skipped_no_qualified_teacher"
OUTCOME_REFUSED_BY_GATE = "refused_by_gate"


async def _has_active_membership(user_id: str, conn: Any) -> bool:
    async with conn.cursor() as cur:
        await cur.execute(
            "select app.has_active_membership(%s::uuid)", (user_id,)
        )
        row = await cur.fetchone()
    return bool(row and row[0])


async def _enroll(user_id: str, pick: dict[str, Any], conn: Any) -> dict[str, Any]:
    """One teacher, one course, through the canonical door."""
    enrollment = await courses_repo.create_course_enrollment(
        user_id=user_id,
        course_id=str(pick["course_id"]),
        source="intro",
        enrollment_origin="reach_only",
        conn=conn,
    )
    # The lesson-basis capture is NOT repeated here: the canonical repository
    # writer already runs it for every intro enrollment it creates. The
    # milestone evaluation is the learner path's second after-write and is the
    # one this path still owes.
    from . import intro_transition_milestone_service

    await intro_transition_milestone_service.evaluate_after_initial_enrollment_safely(
        intro_enrollment_id=str(enrollment["id"]),
        trigger_source="intro_per_teacher_autoenrollment_initial_access",
        conn=conn,
    )
    return enrollment


async def ensure_intro_enrollment_per_teacher(
    *,
    user_id: str | UUID,
    trigger_source: str,
    conn: Any | None = None,
) -> dict[str, Any]:
    """Write the member into one intro course per qualified teacher she lacks.

    Returns a receipt: what was created, what was skipped and why. Never raises
    on a per-teacher refusal — a gate refusal for one teacher must not undo the
    enrollments that succeeded for the others, and must never propagate into the
    caller's membership settlement. The receipt carries the refusals instead.
    """
    normalized_user_id = str(UUID(str(user_id).strip()))

    async def _execute(active_conn: Any) -> dict[str, Any]:
        results: list[dict[str, Any]] = []
        if not await _has_active_membership(normalized_user_id, active_conn):
            return {
                "user_id": normalized_user_id,
                "trigger_source": trigger_source,
                "outcome": OUTCOME_SKIPPED_NO_MEMBERSHIP,
                "created_count": 0,
                "results": results,
            }

        picks = await courses_repo.list_qualified_intro_teacher_picks(
            conn=active_conn
        )
        if not picks:
            return {
                "user_id": normalized_user_id,
                "trigger_source": trigger_source,
                "outcome": OUTCOME_SKIPPED_NO_QUALIFIED_TEACHER,
                "created_count": 0,
                "results": results,
            }

        held = set(
            await courses_repo.list_learner_intro_teacher_ids(
                user_id=normalized_user_id, conn=active_conn
            )
        )
        await course_achievements.prepare_mutation(
            conn=active_conn, subject_ids=[normalized_user_id],
            course_ids=[str(pick["course_id"]) for pick in picks
                        if str(pick["teacher_id"]) not in held],
        )
        created_count = 0
        for pick in picks:
            teacher_id = str(pick["teacher_id"])
            if teacher_id in held:
                results.append(
                    {
                        "teacher_id": teacher_id,
                        "course_id": str(pick["course_id"]),
                        "outcome": OUTCOME_SKIPPED_EXISTING_TEACHER,
                    }
                )
                continue
            try:
                async with active_conn.transaction():
                    enrollment = await _enroll(
                        normalized_user_id, pick, active_conn
                    )
            except Exception as exc:  # noqa: BLE001 — the receipt carries it
                logger.warning(
                    "intro per-teacher auto-enrollment refused",
                    extra={
                        "user_id": normalized_user_id,
                        "teacher_id": teacher_id,
                        "course_id": str(pick["course_id"]),
                        "trigger_source": trigger_source,
                        "error": str(exc),
                    },
                )
                results.append(
                    {
                        "teacher_id": teacher_id,
                        "course_id": str(pick["course_id"]),
                        "outcome": OUTCOME_REFUSED_BY_GATE,
                        "error": str(exc),
                    }
                )
                continue
            created_count += 1
            results.append(
                {
                    "teacher_id": teacher_id,
                    "course_id": str(pick["course_id"]),
                    "enrollment_id": str(enrollment["id"]),
                    "outcome": OUTCOME_CREATED,
                }
            )

        return {
            "user_id": normalized_user_id,
            "trigger_source": trigger_source,
            "outcome": OUTCOME_CREATED if created_count else OUTCOME_SKIPPED_EXISTING_TEACHER,
            "created_count": created_count,
            "results": results,
        }

    if conn is not None:
        return await _execute(conn)

    async with db.pool.connection() as active_conn:  # type: ignore[attr-defined]
        try:
            receipt = await _execute(active_conn)
            await active_conn.commit()
            return receipt
        except Exception:
            await active_conn.rollback()
            raise


async def ensure_intro_enrollment_per_teacher_safely(
    *,
    user_id: str | UUID,
    trigger_source: str,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    try:
        return await ensure_intro_enrollment_per_teacher(
            user_id=user_id,
            trigger_source=trigger_source,
            conn=conn,
        )
    except Exception:  # noqa: BLE001
        logger.exception(
            "intro per-teacher auto-enrollment failed",
            extra={"user_id": str(user_id), "trigger_source": trigger_source},
        )
        return None


__all__ = [
    "ensure_intro_enrollment_per_teacher",
    "ensure_intro_enrollment_per_teacher_safely",
]
