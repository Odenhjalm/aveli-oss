from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from ..config import settings
from ..observability import log_buffer
from ..repositories import courses as courses_repo

logger = logging.getLogger(__name__)

_worker_task: asyncio.Task[None] | None = None
_verification_mode = False
_worker_run_started_at: float | None = None


async def _verification_idle_loop() -> None:
    while True:
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            break


async def start_worker(*, verification_mode: bool = False) -> None:
    global _worker_task, _verification_mode, _worker_run_started_at
    if _worker_task is not None:
        return
    _verification_mode = verification_mode
    _worker_run_started_at = time.time()
    if verification_mode:
        _worker_task = asyncio.create_task(_verification_idle_loop())
        logger.info("Safe removal worker started in no-write verification mode")
        return
    _worker_task = asyncio.create_task(_poll_loop())
    logger.info("Safe removal worker started")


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
    logger.info("Safe removal worker stopped")


async def run_once(*, limit: int = 50) -> int:
    candidates = await courses_repo.list_retired_course_content_removal_candidates(
        limit=limit
    )
    deleted_count = 0
    blocked_count = 0

    for candidate in candidates:
        target_type = str(candidate.get("target_type") or "")
        try:
            if target_type == "lesson":
                deleted = await courses_repo.hard_delete_retired_lesson(
                    str(candidate["lesson_id"]),
                    actor_user_id=None,
                )
            elif target_type == "exercise":
                deleted = await courses_repo.hard_delete_retired_exercise(
                    str(candidate["exercise_id"]),
                    actor_user_id=None,
                )
            else:
                continue
        except courses_repo.SafeRemovalBlockedError:
            blocked_count += 1
            continue

        if deleted:
            deleted_count += 1

    logger.info(
        "SAFE_REMOVAL_WORKER_RUN_SUMMARY",
        extra={
            "candidates": len(candidates),
            "deleted": deleted_count,
            "blocked": blocked_count,
        },
    )
    return deleted_count


async def _poll_loop() -> None:
    while True:
        try:
            await run_once()
        except asyncio.CancelledError:
            break
        except Exception as exc:  # pragma: no cover - defensive worker logging
            logger.exception("Safe removal worker error: %s", exc)
        await asyncio.sleep(settings.safe_removal_worker_interval_seconds)


def get_metrics() -> dict[str, Any]:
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
        "poll_interval_seconds": settings.safe_removal_worker_interval_seconds,
        "last_error": last_error,
        "verification_mode": _verification_mode,
        "write_suppressed": _verification_mode,
    }


__all__ = ["get_metrics", "run_once", "start_worker", "stop_worker"]
