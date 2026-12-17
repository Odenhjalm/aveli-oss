from __future__ import annotations

import asyncio
import logging
from typing import Any

from ..config import settings
from ..db import pool
from ..repositories import course_achievements as repository
from . import course_achievement_service as service

logger = logging.getLogger(__name__)
_worker_task: asyncio.Task[None] | None = None
_last_run: dict[str, int] | None = None


async def run_once(*, batch_size: int | None = None, page_size: int | None = None,
                   lease_seconds: int | None = None) -> int:
    """Claims only active protocol work; failures remain visible and retryable."""
    global _last_run
    size = min(100, max(1, int(batch_size or settings.course_achievement_worker_batch_size)))
    page = min(100, max(1, int(page_size or settings.course_achievement_worker_page_size)))
    lease = max(10, min(3600, int(lease_seconds or settings.course_achievement_worker_lease_seconds)))
    async with pool.connection() as conn:
        work = await repository.claim_work(conn=conn, limit=size, lease_seconds=lease)
        await conn.commit()
    completed = failures = 0
    for item in work:
        try:
            await service.process_work(work=item, page_size=page, lease_seconds=lease)
            completed += 1
        except asyncio.CancelledError:
            # Lease expiration permits safe recovery; cancellation is not success.
            raise
        except Exception as exc:
            failures += 1
            logger.error("course_achievement_work_failed", extra={
                "error_class": type(exc).__name__, "sqlstate": getattr(exc, "sqlstate", None),
            })
            try:
                async with pool.connection() as conn:
                    await repository.finish_work(
                        conn=conn,
                        work_id=str(item["id"]),
                        token=str(item["lease_token"]),
                        error_code="materialization_failed",
                    )
                    await conn.commit()
            except repository.LeaseLostError:
                pass
    _last_run = {"claimed": len(work), "completed": completed, "failures": failures}
    return completed


def get_worker_runtime() -> dict[str, Any]:
    return {"worker_running": _worker_task is not None and not _worker_task.done(),
            "configured_enabled": settings.course_achievement_worker_enabled,
            "last_run": dict(_last_run) if _last_run is not None else None}


async def _poll_loop(*, interval: int, batch_size: int) -> None:
    while True:
        try:
            await run_once(batch_size=batch_size)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.error("course_achievement_cycle_failed", extra={
                "error_class": type(exc).__name__, "sqlstate": getattr(exc, "sqlstate", None)})
        await asyncio.sleep(interval)


async def start_worker(*, enabled: bool | None = None, poll_interval_seconds: int | None = None,
                       batch_size: int | None = None) -> None:
    global _worker_task
    if not (settings.course_achievement_worker_enabled if enabled is None else enabled):
        logger.info("course_achievement_worker_disabled")
        return
    if _worker_task is not None and not _worker_task.done():
        return
    _worker_task = asyncio.create_task(_poll_loop(
        interval=max(1, int(poll_interval_seconds or settings.course_achievement_worker_interval_seconds)),
        batch_size=max(1, int(batch_size or settings.course_achievement_worker_batch_size))))


async def stop_worker() -> None:
    global _worker_task
    task, _worker_task = _worker_task, None
    if task is None or task.done():
        return
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
