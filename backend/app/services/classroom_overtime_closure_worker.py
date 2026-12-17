
from __future__ import annotations

import asyncio
import logging
from typing import Any, Mapping

from ..config import settings
from ..repositories import classrooms as classrooms_repo
from . import studio_classroom_service


logger = logging.getLogger(__name__)

DEFAULT_POLL_INTERVAL_SECONDS = 300
DEFAULT_BATCH_SIZE = 25

GRACE_BOUND = studio_classroom_service.GRACE_BOUND
ABSOLUTE_CAP_BOUND = studio_classroom_service.ABSOLUTE_CAP_BOUND

_worker_task: asyncio.Task[None] | None = None


def _closure_bound(row: Mapping[str, Any]) -> str:
    return studio_classroom_service.closure_bound_for_row(row)


async def run_once(*, batch_size: int | None = None) -> int:
    """Close every overtime session in one bounded batch.

    Returns the number of sessions closed. Fail-closed per session: a session
    that cannot be closed is logged and skipped so one stuck session can never
    block the others, and it is never forced through a non-canonical path.
    """
    limit = max(1, int(batch_size or settings.classroom_overtime_closure_batch_size))
    rows = await classrooms_repo.list_overtime_live_sessions(
        grace_minutes=settings.classroom_overtime_closure_grace_minutes,
        absolute_cap_hours=settings.classroom_overtime_closure_absolute_cap_hours,
        limit=limit,
    )
    if not rows:
        return 0

    closed = 0
    for row in rows:
        session_id = str(row["session_id"])
        classroom_id = str(row["classroom_id"])
        gathering_id = str(row["schedule_id"])
        bound = _closure_bound(row)
        try:
            await studio_classroom_service.close_live_session_for_overtime(
                classroom_id=classroom_id,
                gathering_id=gathering_id,
                session_id=session_id,
                bound=bound,
            )
        except Exception:
            # Never bypass the canonical path to force a stuck session; record it
            # and continue. The next sweep retries it.
            logger.exception(
                "classroom_overtime_closure_failed",
                extra={
                    "classroom_overtime_closure": {
                        "event_type": "closure_failed",
                        "classroom_id": classroom_id,
                        "gathering_id": gathering_id,
                        "session_id": session_id,
                        "closure_bound": bound,
                        "actor_class": (
                            studio_classroom_service.AUTOMATIC_OVERTIME_CLOSURE_ACTOR_CLASS
                        ),
                        "reason_code": (
                            studio_classroom_service.AUTOMATIC_OVERTIME_CLOSURE_REASON_CODE
                        ),
                    }
                },
            )
            continue

        closed += 1
        logger.info(
            "classroom_overtime_closure_completed",
            extra={
                "classroom_overtime_closure": {
                    "event_type": "closure_completed",
                    "classroom_id": classroom_id,
                    "gathering_id": gathering_id,
                    "session_id": session_id,
                    "closure_bound": bound,
                    "actor_class": (
                        studio_classroom_service.AUTOMATIC_OVERTIME_CLOSURE_ACTOR_CLASS
                    ),
                    "reason_code": (
                        studio_classroom_service.AUTOMATIC_OVERTIME_CLOSURE_REASON_CODE
                    ),
                }
            },
        )
    return closed


async def _poll_loop(*, poll_interval_seconds: int, batch_size: int) -> None:
    while True:
        try:
            await run_once(batch_size=batch_size)
        except asyncio.CancelledError:
            raise
        except Exception:
            # A sweep-level failure (for example the selection query) must not
            # kill the loop; the next tick retries.
            logger.exception(
                "classroom_overtime_closure_sweep_failed",
                extra={
                    "classroom_overtime_closure": {
                        "event_type": "sweep_failed",
                    }
                },
            )
        await asyncio.sleep(poll_interval_seconds)


async def start_worker(
    *,
    enabled: bool = True,
    poll_interval_seconds: int = DEFAULT_POLL_INTERVAL_SECONDS,
    batch_size: int = DEFAULT_BATCH_SIZE,
) -> None:
    global _worker_task
    if not enabled:
        # An operator disabled the sweep. Say so plainly: with the sweep off there
        # is no automatic closure guarantee and a crashed lesson stays open until
        # a teacher or operator ends it.
        logger.warning(
            "classroom_overtime_closure_worker_disabled",
            extra={
                "classroom_overtime_closure": {
                    "event_type": "startup",
                    "result": "disabled",
                    "closure_guarantee": False,
                }
            },
        )
        return
    if _worker_task is not None and _worker_task.done():
        _worker_task = None
    if _worker_task is not None:
        return
    _worker_task = asyncio.create_task(
        _poll_loop(
            poll_interval_seconds=max(1, int(poll_interval_seconds)),
            batch_size=max(1, int(batch_size)),
        )
    )
    logger.info(
        "classroom_overtime_closure_worker_started",
        extra={
            "classroom_overtime_closure": {
                "event_type": "startup",
                "result": "started",
                "poll_interval_seconds": poll_interval_seconds,
                "batch_size": batch_size,
                "grace_minutes": settings.classroom_overtime_closure_grace_minutes,
                "absolute_cap_hours": (
                    settings.classroom_overtime_closure_absolute_cap_hours
                ),
            }
        },
    )


async def stop_worker() -> None:
    global _worker_task
    if _worker_task is None:
        return
    _worker_task.cancel()
    try:
        await _worker_task
    except asyncio.CancelledError:
        pass
    _worker_task = None
    logger.info(
        "classroom_overtime_closure_worker_stopped",
        extra={
            "classroom_overtime_closure": {
                "event_type": "shutdown",
                "result": "stopped",
            }
        },
    )
