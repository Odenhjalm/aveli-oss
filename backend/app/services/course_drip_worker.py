from __future__ import annotations

import asyncio
import logging
import os
import time
from datetime import datetime, timezone
from typing import Any

from ..config import settings
from ..db import pool
from ..observability import log_buffer
from . import (
    intro_completion_special_offer_eligibility_service,
    intro_enrollment_basis_invariant,
    intro_enrollment_origin_invariant,
    intro_transition_milestone_service,
    membership_billing_invariant,
    notification_service,
    recording_lifecycle_invariant,
)

logger = logging.getLogger(__name__)

_worker_task: asyncio.Task[None] | None = None
_verification_mode = False
_worker_run_started_at: float | None = None
_last_intro_transition_reconciliation: dict[str, Any] | None = None
_last_unlock_debt: dict[str, Any] | None = None

_CANDIDATE_BATCH_SIZE = 500

# Loop-until-drained needs a ceiling, or a filter bug becomes an infinite loop
# in production. At 500/batch this covers 10 000 enrollments per sweep; hitting
# it means either genuine scale or a cursor that stopped advancing, and both are
# worth waking someone up for.
_MAX_CANDIDATE_BATCHES = 20

# Selects drip-mode enrollments that still have at least one lesson without an
# access row.
#
# Deliberately NO date arithmetic here. The due-at expression already exists in
# three places, and this predicate is the gate deciding whether the writer runs
# at all: were it to drift from the writer's own formula, the result would be
# the same silent starvation, only harder to see. "Has any ungranted lesson" is
# a strict superset of "has overdue work" and needs none of that maths. The cost
# is that the writer is also called for enrollments whose next lesson is still
# in the future, where its due_now CTE grants nothing — a wasted call, never a
# wrong write.
#
# Note this predicate does NOT drain within a single sweep: an enrollment with
# future lessons keeps matching after it has been advanced. That is exactly why
# the loop pages forward on a keyset cursor instead of re-running the same
# query until it comes back empty.
_DRIP_CANDIDATE_QUERY = """
    select ce.id,
           ce.user_id,
           ce.course_id,
           ce.granted_at
    from app.course_enrollments as ce
    where app.resolve_course_drip_mode(ce.course_id) in (
        'legacy_uniform_drip',
        'custom_lesson_offsets'
    )
      and ({cursor_predicate})
      and exists (
          select 1
          from app.lessons as l
          left join app.enrollment_lesson_access as ela
            on ela.user_id = ce.user_id
           and ela.course_id = ce.course_id
           and ela.lesson_id = l.id
          where l.course_id = ce.course_id
            and l.retired = false
            and ela.lesson_id is null
      )
    order by ce.granted_at asc, ce.id asc
    limit {limit}
"""

# Same keyset walk for debt the ordinary scheduled-drip sweep did not pay.
# The exact M-014 prospective set is checked by SQL, including for alarming.
_RECONCILIATION_CANDIDATE_QUERY = """
    select ce.id, ce.user_id, ce.course_id, ce.granted_at
    from app.course_enrollments ce
    where ({cursor_predicate}) and exists (
        select 1 from app.lessons l
        where l.course_id=ce.course_id and l.retired=false
          and app.living_course_access_repair_eligible(ce.id,l.id)
          and not exists (
              select 1 from app.enrollment_lesson_access a
              where a.user_id=ce.user_id and a.course_id=ce.course_id
                and a.lesson_id=l.id
          )
    )
    order by ce.granted_at, ce.id limit {limit}
"""

# What get_metrics and the run summary report when the invariant could not be
# evaluated. None is deliberately not 0: "not measured" and "measured, clean"
# must not look alike to whoever reads the health surface.
_UNLOCK_DEBT_UNAVAILABLE: dict[str, Any] = {
    "unlock_debt_enrollments": None,
    "unlock_debt_lessons": None,
    "unlock_debt_enrollment_ids": [],
    "unlock_debt_unexpected_enrollments": None,
    "unlock_debt_unexpected_lessons": None,
    "unlock_debt_unexpected_md5": None,
    "unlock_debt_accepted_historical_seen": None,
}

ACCEPTED_HISTORICAL_UNLOCK_DEBT_ENROLLMENT_IDS: frozenset[str] = frozenset(
    {
        "00000000-0000-4000-8000-000000000101",
        "00000000-0000-4000-8000-000000000102",
        "00000000-0000-4000-8000-000000000103",
    }
)

LOG_EVENT_UNLOCK_DEBT = "COURSE_DRIP_WORKER_UNLOCK_DEBT"

# The heartbeat's identity in app.worker_heartbeats. One row, updated in place.
WORKER_HEARTBEAT_NAME = "course_drip"

_HEARTBEAT_UPSERT = """
    insert into app.worker_heartbeats (
        worker_name,
        last_run_started_at,
        last_run_completed_at,
        run_duration_ms,
        advanced_enrollments,
        unlock_debt_enrollments,
        unlock_debt_lessons,
        repaired_lesson_access_rows,
        updated_at
    )
    values (%s, %s, %s, %s, %s, %s, %s, %s, now())
    on conflict (worker_name) do update
       set last_run_started_at = excluded.last_run_started_at,
           last_run_completed_at = excluded.last_run_completed_at,
           run_duration_ms = excluded.run_duration_ms,
           advanced_enrollments = excluded.advanced_enrollments,
           unlock_debt_enrollments = excluded.unlock_debt_enrollments,
           unlock_debt_lessons = excluded.unlock_debt_lessons,
           repaired_lesson_access_rows = excluded.repaired_lesson_access_rows,
           updated_at = now()
"""

_HEARTBEAT_READ = """
    select last_run_started_at,
           last_run_completed_at,
           run_duration_ms,
           advanced_enrollments,
           unlock_debt_enrollments,
           unlock_debt_lessons,
           last_error_at,
           extract(epoch from (now() - last_run_completed_at)),
           repaired_lesson_access_rows
    from app.worker_heartbeats
    where worker_name = %s
"""

_UNLOCK_DEBT_QUERY = """
    select d.enrollment_id::text, d.overdue_missing,
           (select count(*) from app.lessons l
            where l.course_id=ce.course_id and l.retired=false
              and app.living_course_access_repair_eligible(ce.id,l.id)
              and app.enrollment_lesson_owed_at(ce.id,l.id)<=%s
              and not exists (
                  select 1 from app.enrollment_lesson_access a
                  where a.user_id=ce.user_id and a.course_id=ce.course_id
                    and a.lesson_id=l.id
              )) as unexpected_missing
    from app.drip_unlock_debt(%s) d
    join app.course_enrollments ce on ce.id=d.enrollment_id
    order by d.oldest_due_at asc, d.enrollment_id asc
"""


def _env_worker_enabled() -> bool:
    return os.environ.get("RUN_COURSE_DRIP_WORKER", "").strip().lower() in {
        "1",
        "true",
        "yes",
        "y",
        "on",
    }


def _enablement_state() -> dict[str, bool]:
    enabled_by_mcp_mode = settings.mcp_workers_enabled
    enabled_by_env = _env_worker_enabled()
    return {
        "enabled_by_mcp_mode": enabled_by_mcp_mode,
        "enabled_by_env": enabled_by_env,
        "enabled_by_config": enabled_by_mcp_mode,
        "final_state": enabled_by_mcp_mode or enabled_by_env,
    }


def _int_candidate_value(candidate: dict[str, Any], key: str) -> int:
    value = candidate.get(key)
    if value is None:
        return 0
    return int(value)


def _candidate_has_completed_prior_required_lessons(candidate: dict[str, Any]) -> bool:
    required_lesson_count = _int_candidate_value(candidate, "required_lesson_count")
    prior_required_lesson_count = _int_candidate_value(
        candidate,
        "prior_required_lesson_count",
    )
    completed_prior_required_lesson_count = _int_candidate_value(
        candidate,
        "completed_prior_required_lesson_count",
    )
    return (
        required_lesson_count > 0
        and completed_prior_required_lesson_count >= prior_required_lesson_count
    )


async def _verification_idle_loop() -> None:
    while True:
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            break


async def start_worker(*, verification_mode: bool = False) -> None:
    global _worker_task, _verification_mode, _worker_run_started_at
    enablement = _enablement_state()
    if not enablement["final_state"]:
        logger.info("Course drip worker disabled", extra=enablement)
        return
    if _worker_task is not None:
        return
    _verification_mode = verification_mode
    _worker_run_started_at = time.time()
    if verification_mode:
        _worker_task = asyncio.create_task(_verification_idle_loop())
        logger.info(
            "Course drip worker started in no-write verification mode",
            extra={**enablement, "verification_mode": True, "write_suppressed": True},
        )
        return
    _worker_task = asyncio.create_task(_poll_loop())
    logger.info("Course drip worker started", extra=enablement)


async def stop_worker() -> None:
    global _worker_task, _verification_mode, _worker_run_started_at
    if _worker_task is None:
        return
    _worker_task.cancel()
    try:
        await _worker_task
    except asyncio.CancelledError:
        pass
    _worker_task = None
    _verification_mode = False
    _worker_run_started_at = None
    logger.info("Course drip worker stopped")


async def _advance_drip_candidate(
    cur: Any,
    conn: Any,
    *,
    enrollment_id: Any,
    user_id: Any,
    course_id: Any,
    current_time: datetime,
) -> bool:
    """Grant every due lesson for one enrollment. True when anything was granted."""
    # Notification FK reservation precedes the course/enrollment grant locks,
    # matching canonical enrollment's subject -> course order. Keep grant and
    # notification in one transaction so a crash cannot permanently lose it.
    await cur.execute(
        "select user_id from app.auth_subjects where user_id=%s for key share",
        (user_id,),
    )
    await cur.fetchall()
    await cur.execute(
        """
        select
            enrollment_id::text,
            user_id::text,
            course_id::text,
            lesson_id::text,
            lesson_title,
            previous_current_unlock_position,
            current_unlock_position
        from app.canonical_worker_grant_due_enrollment_lesson_access(%s, %s)
        order by due_at asc, lesson_position asc, lesson_id asc
        """,
        (enrollment_id, current_time),
    )
    grant_rows = await cur.fetchall()
    if not grant_rows:
        return False

    for grant_row in grant_rows:
        try:
            await intro_transition_milestone_service.evaluate_after_lesson_access_grant_safely(
                intro_enrollment_id=str(grant_row[0]),
                lesson_id=str(grant_row[3]),
                trigger_source="drip_worker_lesson_access_grant",
                conn=conn,
            )
        except Exception:  # pragma: no cover - defensive isolation belt
            logger.exception(
                "Intro transition milestone dry-run hook failed "
                "after lesson access grant",
                extra={
                    "enrollment_id": str(grant_row[0]),
                    "course_id": str(grant_row[2]),
                    "lesson_id": str(grant_row[3]),
                },
            )

    representative_grant = grant_rows[-1]
    lesson_id = str(representative_grant[3])
    lesson_title = (
        str(representative_grant[4]) if representative_grant[4] is not None else None
    )
    previous_unlock_position = int(representative_grant[5] or 0)
    current_unlock_position = int(representative_grant[6] or 0)
    await notification_service.create_notification(
        str(user_id),
        "lesson_drip",
        {
            "course_id": str(course_id),
            "lesson_id": lesson_id,
            "title": lesson_title,
            "enrollment_id": str(enrollment_id),
            "previous_unlock_position": previous_unlock_position,
            "current_unlock_position": current_unlock_position,
            "evaluated_at": current_time.isoformat(),
        },
        f"lesson_drip:{enrollment_id}:{lesson_id}",
        conn=conn,
    )
    return True


async def _sweep_candidates(
    cur: Any,
    *,
    sweep: str,
    template: str,
    granted_at_index: int,
    handle_batch: Any,
) -> dict[str, Any]:
    """Page through a candidate population on a (granted_at, id) keyset cursor.

    Returns per-sweep counters. The cursor — not the WHERE clause — is what
    makes starvation impossible: every batch strictly advances past the last
    row seen, so the sweep walks the whole population and terminates whether or
    not the predicate happens to shrink as work is done.
    """
    after: tuple[Any, Any] | None = None
    batches = 0
    candidates_seen = 0
    exhausted = False

    while batches < _MAX_CANDIDATE_BATCHES:
        cursor_predicate = (
            "(ce.granted_at, ce.id) > (%s::timestamptz, %s::uuid)"
            if after is not None
            else "true"
        )
        await cur.execute(
            template.format(
                cursor_predicate=cursor_predicate,
                limit=_CANDIDATE_BATCH_SIZE,
            ),
            () if after is None else after,
        )
        candidates = await cur.fetchall()
        batches += 1
        if not candidates:
            exhausted = True
            break

        candidates_seen += len(candidates)
        last = candidates[-1]
        after = (last[granted_at_index], last[0])

        await handle_batch(candidates)

        if len(candidates) < _CANDIDATE_BATCH_SIZE:
            exhausted = True
            break

    if not exhausted:
        logger.warning(
            "COURSE_DRIP_WORKER_CANDIDATE_BATCH_CAP_REACHED",
            extra={
                "sweep": sweep,
                "batches": batches,
                "batch_size": _CANDIDATE_BATCH_SIZE,
                "candidates_seen": candidates_seen,
            },
        )

    return {
        "sweep": sweep,
        "batches": batches,
        "candidates_seen": candidates_seen,
        "cap_reached": not exhausted,
    }


async def _write_heartbeat(
    cur: Any,
    *,
    run_started_at: datetime,
    run_completed_at: datetime,
    advanced_enrollments: int,
    unlock_debt: dict[str, Any] | None,
    repaired_lesson_access_rows: int = 0,
) -> None:
    """Record that this worker completed a run, where another process can read it."""
    debt = unlock_debt or _UNLOCK_DEBT_UNAVAILABLE
    duration_ms = int(
        max(0.0, (run_completed_at - run_started_at).total_seconds()) * 1000
    )
    await cur.execute(
        _HEARTBEAT_UPSERT,
        (
            WORKER_HEARTBEAT_NAME,
            run_started_at,
            run_completed_at,
            duration_ms,
            advanced_enrollments,
            debt["unlock_debt_enrollments"],
            debt["unlock_debt_lessons"],
            repaired_lesson_access_rows,
        ),
    )


async def read_heartbeat(*, conn: Any | None = None) -> dict[str, Any] | None:
    """The drip worker's liveness, read from the database rather than from memory.

    Returns None when the worker has never completed a run. Callers must treat
    that as "unknown", not as "healthy" and not as "broken" — a freshly deployed
    worker has no heartbeat until its first pass finishes.
    """

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor() as cur:
            await cur.execute(_HEARTBEAT_READ, (WORKER_HEARTBEAT_NAME,))
            row = await cur.fetchone()
        if row is None:
            return None
        return {
            "last_run_started_at": row[0],
            "last_run_completed_at": row[1],
            "run_duration_ms": row[2],
            "advanced_enrollments": row[3],
            "unlock_debt_enrollments": row[4],
            "unlock_debt_lessons": row[5],
            "last_error_at": row[6],
            "age_seconds": float(row[7]) if row[7] is not None else None,
            "repaired_lesson_access_rows": row[8],
        }

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:
        return await _execute(active_conn)


def heartbeat_stale_after_seconds() -> int:
    """Two poll intervals. Derived, never hard-coded.

    A worker that has not completed a run in two full intervals has missed one
    outright — that is not lag, it is absence. The threshold follows
    settings.course_drip_worker_interval_seconds so that changing the interval
    cannot silently leave the alarm calibrated for the old one.
    """
    return 2 * int(settings.course_drip_worker_interval_seconds)


async def _read_unlock_debt(cur: Any, *, evaluated_at: datetime) -> dict[str, Any]:
    """Evaluate the drip unlock invariant. Must be 0 after a completed sweep.

    Every missing lesson is classified against the same exact prospective set
    the writer uses. An accepted enrollment can also contain unexpected new
    debt; enrollment identity alone cannot suppress that alarm.
    """
    await cur.execute(_UNLOCK_DEBT_QUERY, (evaluated_at, evaluated_at))
    rows = await cur.fetchall()
    unexpected = [row for row in rows if int(row[2]) > 0]
    return {
        "unlock_debt_enrollments": len(rows),
        "unlock_debt_lessons": sum(int(row[1] or 0) for row in rows),
        "unlock_debt_enrollment_ids": [str(row[0]) for row in rows[:10]],
        "unlock_debt_unexpected_enrollments": len(unexpected),
        "unlock_debt_unexpected_lessons": sum(int(row[2]) for row in unexpected),
        "unlock_debt_unexpected_md5": intro_enrollment_origin_invariant.md5_of_ids(
            str(row[0]) for row in unexpected
        ),
        "unlock_debt_accepted_historical_seen": sum(
            int(row[1]) > int(row[2]) for row in rows
        ),
    }


def _log_unlock_debt(unlock_debt: dict[str, Any], *, advanced_enrollments: int) -> None:
    """Report unexpected outstanding work after a sweep as an error."""
    enrollments = unlock_debt.get("unlock_debt_enrollments")
    if enrollments is None or enrollments <= 0:
        return
    unexpected = unlock_debt.get("unlock_debt_unexpected_enrollments")
    if unexpected is not None and unexpected > 0:
        logger.error(
            LOG_EVENT_UNLOCK_DEBT,
            extra={
                "unlock_debt_enrollments": enrollments,
                "unlock_debt_lessons": unlock_debt.get("unlock_debt_lessons"),
                "unlock_debt_unexpected_enrollments": unexpected,
                "unlock_debt_unexpected_lessons": unlock_debt.get(
                    "unlock_debt_unexpected_lessons"
                ),
                "unlock_debt_unexpected_md5": unlock_debt.get(
                    "unlock_debt_unexpected_md5"
                ),
                "unlock_debt_accepted_historical_seen": unlock_debt.get(
                    "unlock_debt_accepted_historical_seen"
                ),
                "advanced_enrollments": advanced_enrollments,
            },
        )
        return
    logger.warning(
        LOG_EVENT_UNLOCK_DEBT,
        extra={
            "unlock_debt_enrollments": enrollments,
            "unlock_debt_lessons": unlock_debt.get("unlock_debt_lessons"),
            "unlock_debt_enrollment_ids": unlock_debt.get("unlock_debt_enrollment_ids"),
            "unlock_debt_accepted_historical_seen": unlock_debt.get(
                "unlock_debt_accepted_historical_seen"
            ),
            "advanced_enrollments": advanced_enrollments,
        },
    )


async def run_once(*, now: datetime | None = None) -> int:
    global _last_intro_transition_reconciliation, _last_unlock_debt
    current_time = now or datetime.now(timezone.utc)
    # Wall clock, deliberately not `current_time`. Liveness is a question about
    # the process ("did anything run lately?"), so it must be measured on the
    # real clock even when a caller supplies a logical evaluation time. The
    # unlock-debt numbers written alongside it are the opposite: they belong to
    # `current_time`, which is what makes them a statement about a completed run
    # rather than about the wall clock. Both are documented on the columns.
    run_started_at = datetime.now(timezone.utc)
    advanced_enrollments = 0
    repaired_lesson_access_rows = 0

    async with pool.connection() as conn:
        async with conn.cursor() as cur:

            async def advance_drip_batch(candidates: list[Any]) -> None:
                nonlocal advanced_enrollments
                for enrollment_id, user_id, course_id, _granted_at in candidates:
                    if await _advance_drip_candidate(
                        cur,
                        conn,
                        enrollment_id=enrollment_id,
                        user_id=user_id,
                        course_id=course_id,
                        current_time=current_time,
                    ):
                        advanced_enrollments += 1
                    await conn.commit()

            drip_sweep = await _sweep_candidates(
                cur,
                sweep="drip_lesson_access",
                template=_DRIP_CANDIDATE_QUERY,
                granted_at_index=3,
                handle_batch=advance_drip_batch,
            )

            async def repair_batch(candidates: list[Any]) -> None:
                nonlocal repaired_lesson_access_rows, advanced_enrollments
                for enrollment_id, _user_id, _course_id, _granted_at in candidates:
                    await cur.execute(
                        "select lesson_id from "
                        "app.canonical_grant_owed_enrollment_lesson_access(%s,%s,%s)",
                        (enrollment_id, current_time, "reconciliation_grant"),
                    )
                    repaired = await cur.fetchall()
                    repaired_lesson_access_rows += len(repaired)
                    if repaired:
                        advanced_enrollments += 1
                    for (lesson_id,) in repaired:
                        await intro_transition_milestone_service.evaluate_after_lesson_access_grant_safely(
                            intro_enrollment_id=str(enrollment_id),
                            lesson_id=str(lesson_id),
                            trigger_source="drip_worker_lesson_access_grant",
                            conn=conn,
                        )
                    await conn.commit()

            reconciliation_sweep = await _sweep_candidates(
                cur,
                sweep="lesson_access_reconciliation",
                template=_RECONCILIATION_CANDIDATE_QUERY,
                granted_at_index=3,
                handle_batch=repair_batch,
            )


        await conn.commit()

        if repaired_lesson_access_rows:
            logger.warning(
                "COURSE_DRIP_WORKER_ACCESS_REPAIRED",
                extra={"repaired_lesson_access_rows": repaired_lesson_access_rows},
            )

        # After the commit, so the invariant is read against the state this run
        # actually left behind rather than the one it was hoping for.
        #
        # Isolated like the other post-commit hooks below: this read is
        # diagnostic. The grants are already committed, and a measurement that
        # cannot be taken must never be able to fail the run that did the work
        # — an observability regression that takes the worker down would be a
        # worse version of the bug it exists to catch.
        try:
            async with conn.cursor() as cur:
                _last_unlock_debt = await _read_unlock_debt(
                    cur,
                    evaluated_at=current_time,
                )
        except Exception:
            logger.exception(
                "Drip unlock debt evaluation failed after worker commit"
            )
            _last_unlock_debt = _UNLOCK_DEBT_UNAVAILABLE

        # The heartbeat, written under the same isolation and for the same
        # reason. This is the only carrier of worker liveness that survives the
        # worker process: every HTTP surface runs in a different Fly process
        # group and can never see the module globals above.
        try:
            async with conn.cursor() as cur:
                await _write_heartbeat(
                    cur,
                    run_started_at=run_started_at,
                    run_completed_at=datetime.now(timezone.utc),
                    advanced_enrollments=advanced_enrollments,
                    unlock_debt=_last_unlock_debt,
                    repaired_lesson_access_rows=repaired_lesson_access_rows,
                )
            await conn.commit()
        except Exception:
            logger.exception("Drip worker heartbeat write failed after commit")

    try:
        reconciliation_started_at = datetime.now(timezone.utc)
        reconciliation_result = (
            await intro_transition_milestone_service.reconcile_future_flow_once()
        )
        _last_intro_transition_reconciliation = reconciliation_result.as_dict()
        # Persisted under its own belt, inside the belt: the reconciliation has
        # already happened by this point, so a failure to RECORD it must not be
        # reported as a failure to RUN it. Same rule as the heartbeat.
        try:
            await intro_transition_milestone_service.persist_reconciliation_outcome(
                reconciliation_result,
                run_started_at=reconciliation_started_at,
            )
        except Exception:
            logger.exception(
                "Intro transition reconciliation outcome write failed"
            )
    except Exception:  # pragma: no cover - defensive post-commit isolation belt
        logger.exception(
            "Intro transition milestone reconciliation failed after worker commit"
        )

    try:
        await (
            intro_completion_special_offer_eligibility_service
            .reconcile_intro_transition_milestone_special_offer_eligibility()
        )
    except Exception:  # pragma: no cover - defensive post-commit isolation belt
        logger.exception(
            "Intro completion special offer eligibility reconciliation failed"
        )

    intro_origin_invariant: dict[str, Any] | None = None
    try:
        intro_origin_invariant = (
            await intro_enrollment_origin_invariant.evaluate_with_pool(pool)
        )
    except Exception:
        logger.exception("Intro enrollment origin invariant evaluation failed")

    intro_basis_invariant: dict[str, Any] | None = None
    try:
        intro_basis_invariant = (
            await intro_enrollment_basis_invariant.evaluate_with_pool(pool)
        )
    except Exception:
        logger.exception("Intro enrollment basis invariant evaluation failed")

    membership_billing: dict[str, Any] | None = None
    try:
        membership_billing = await membership_billing_invariant.evaluate_with_pool(pool)
    except Exception:
        logger.exception("Membership billing invariant evaluation failed")

    recording_lifecycle: dict[str, Any] | None = None
    try:
        recording_lifecycle = await recording_lifecycle_invariant.evaluate_with_pool(
            pool
        )
    except Exception:
        logger.exception("Recording lifecycle invariant evaluation failed")

    summary = {
        "advanced_enrollments": advanced_enrollments,
        "repaired_lesson_access_rows": repaired_lesson_access_rows,
        "intro_transition_reconciliation": (_last_intro_transition_reconciliation),
        "drip_sweep": drip_sweep,
        "reconciliation_sweep": reconciliation_sweep,
        **_last_unlock_debt,
        # Coverage gaps are informational. None means the check did not run.
        "intro_origin_invariant_ok": (
            intro_origin_invariant["ok"] if intro_origin_invariant else None
        ),
        "intro_origin_coverage_gap_rows": (
            intro_origin_invariant["coverage_gap_rows"]
            if intro_origin_invariant
            else None
        ),
        "intro_origin_coverage_gap_accounts": (
            intro_origin_invariant["coverage_gap_accounts"]
            if intro_origin_invariant
            else None
        ),
        "intro_basis_invariant_ok": (
            intro_basis_invariant["ok"] if intro_basis_invariant else None
        ),
        "intro_basis_missing_rows": (
            intro_basis_invariant["missing_rows"] if intro_basis_invariant else None
        ),
        "membership_billing_invariant_ok": (
            membership_billing["ok"] if membership_billing else None
        ),
        "recording_lifecycle_invariant_ok": (
            recording_lifecycle["ok"] if recording_lifecycle else None
        ),
    }
    logger.info("COURSE_DRIP_WORKER_RUN_SUMMARY", extra=summary)

    _log_unlock_debt(_last_unlock_debt, advanced_enrollments=advanced_enrollments)

    # Report an explicit introduction outside the learner's allowed path as an error.
    if intro_origin_invariant is not None and not intro_origin_invariant["ok"]:
        logger.error(
            intro_enrollment_origin_invariant.LOG_EVENT_VIOLATION,
            extra=intro_enrollment_origin_invariant.log_fields(
                intro_origin_invariant
            ),
        )

    # Missing evidence prevents an introductory offer. Report aggregate counts and digests.
    if intro_basis_invariant is not None and not intro_basis_invariant["ok"]:
        logger.error(
            intro_enrollment_basis_invariant.LOG_EVENT_VIOLATION,
            extra=intro_enrollment_basis_invariant.log_fields(intro_basis_invariant),
        )

    # Report paid accounts without login access or with uncovered billing periods.
    if membership_billing is not None and not membership_billing["ok"]:
        logger.error(
            membership_billing_invariant.LOG_EVENT_VIOLATION,
            extra=membership_billing_invariant.log_fields(membership_billing),
        )

    # Report recordings that require intervention before learners can view them.
    if recording_lifecycle is not None and not recording_lifecycle["ok"]:
        logger.error(
            recording_lifecycle_invariant.LOG_EVENT_VIOLATION,
            extra=recording_lifecycle_invariant.log_fields(recording_lifecycle),
        )

    return advanced_enrollments


async def _poll_loop() -> None:
    while True:
        try:
            await run_once()
        except asyncio.CancelledError:
            break
        except Exception as exc:  # pragma: no cover - defensive worker logging
            logger.exception("Course drip worker error: %s", exc)
        await asyncio.sleep(settings.course_drip_worker_interval_seconds)


def get_metrics() -> dict[str, Any]:
    enablement = _enablement_state()
    if _worker_run_started_at is None:
        last_error = None
    else:
        last_error = next(
            iter(
                log_buffer.list_events(
                    limit=1,
                    min_level="ERROR",
                    logger_names={__name__},
                    since_epoch_seconds=_worker_run_started_at,
                )
            ),
            None,
        )
    return {
        "worker_running": _worker_task is not None and not _worker_task.done(),
        **enablement,
        "poll_interval_seconds": settings.course_drip_worker_interval_seconds,
        "last_error": last_error,
        "intro_transition_reconciliation": (
            dict(_last_intro_transition_reconciliation)
            if _last_intro_transition_reconciliation is not None
            else None
        ),
        "verification_mode": _verification_mode,
        "write_suppressed": _verification_mode,
        **(
            _last_unlock_debt
            if _last_unlock_debt is not None
            else _UNLOCK_DEBT_UNAVAILABLE
        ),
    }


async def _run_worker_forever() -> None:
    from ..db import pool

    await pool.open(wait=True)
    try:
        await start_worker()
        while True:
            await asyncio.sleep(3600)
    finally:
        await stop_worker()
        await pool.close()


if __name__ == "__main__":
    from ..logging_utils import setup_logging

    setup_logging()
    enablement = _enablement_state()
    if not enablement["final_state"]:
        logger.info("Course drip worker disabled", extra=enablement)
        raise SystemExit(0)
    try:
        asyncio.run(_run_worker_forever())
    except KeyboardInterrupt:
        logger.info("Course drip worker stopped")


__all__ = ["get_metrics", "run_once", "start_worker", "stop_worker"]
