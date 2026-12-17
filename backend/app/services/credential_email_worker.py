
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any

from psycopg.rows import dict_row

from ..config import settings
from ..db import pool
from ..repositories.notification_email_dispatches import CREDENTIAL_EMAIL_CANDIDATES_SQL
from . import dpp_email_delivery_policy, notification_service

logger = logging.getLogger(__name__)

NOTIFICATION_TYPE = "credential_issued"

DEFAULT_POLL_INTERVAL_SECONDS = 300
DEFAULT_BATCH_SIZE = 50

_worker_task: asyncio.Task[None] | None = None
_last_run: dict[str, Any] | None = None
_running_poll_interval_seconds: int | None = None
_runtime_enabled: bool | None = None


def get_scheduler_runtime() -> dict[str, Any]:
    """Observed local process state; never evidence of delivery or another replica."""
    running = _worker_task is not None and not _worker_task.done()
    return {
        "worker_running": running,
        "enabled": bool(settings.credential_email_worker_enabled) if _runtime_enabled is None else _runtime_enabled,
        "configured_enabled": bool(settings.credential_email_worker_enabled),
        "poll_interval_seconds": (_running_poll_interval_seconds if _runtime_enabled else None)
        or int(settings.credential_email_worker_interval_seconds),
        "last_run": dict(_last_run) if _last_run is not None else None,
    }


def dedup_key(credential_id: str) -> str:
    return f"credential_issued:{credential_id}"


async def _list_candidate_rows(cur: Any, *, limit: int) -> list[dict[str, Any]]:
    await cur.execute(
        CREDENTIAL_EMAIL_CANDIDATES_SQL + " order by issued_at, credential_id limit %(limit)s",
        {"limit": limit},
    )
    return [dict(row) for row in await cur.fetchall()]


async def run_once(*, batch_size: int | None = None) -> int:
    """Schedule each candidate in its own transaction; count only committed intents."""
    global _last_run
    if dpp_email_delivery_policy.delivery_paused(NOTIFICATION_TYPE):
        return 0
    limit = max(1, int(batch_size or settings.credential_email_worker_batch_size))
    created = 0
    failures = 0
    async with pool.connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            rows = await _list_candidate_rows(cur, limit=limit)
        await conn.commit()

    for row in rows:
        try:
            async with pool.connection() as conn:
                # The scoped producer reserves protocol, subject and credential
                # before notification/delivery. Every candidate has a fresh tx.
                result = await notification_service.create_notification(
                    str(row["user_id"]), NOTIFICATION_TYPE,
                    {"credential_id": str(row["credential_id"])},
                    dedup_key(str(row["credential_id"])), conn=conn,
                )
                await conn.commit()
                created += int(result.created)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            failures += 1
            logger.error(
                "credential_email_schedule_failed",
                extra={"credential_email": {
                    "event_type": "schedule_item_failed",
                    "error_class": type(exc).__name__,
                    "sqlstate": getattr(exc, "sqlstate", None),
                    "retried_on_next_cycle": True,
                }},
            )
    _last_run = {
        "created_notifications": created,
        "item_failures": failures,
        "finished_at": datetime.now(timezone.utc).isoformat(),
    }
    logger.info("CREDENTIAL_EMAIL_WORKER_RUN_SUMMARY", extra=dict(_last_run))
    return created


async def _poll_loop(*, poll_interval_seconds: int, batch_size: int) -> None:
    while True:
        try:
            await run_once(batch_size=batch_size)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.error("credential_email_cycle_failed", extra={
                "error_class": type(exc).__name__, "sqlstate": getattr(exc, "sqlstate", None),
            })
        await asyncio.sleep(poll_interval_seconds)


async def start_worker(
    *,
    enabled: bool | None = None,
    poll_interval_seconds: int | None = None,
    batch_size: int | None = None,
) -> None:
    """Start the scheduler, if it is enabled.

    `enabled` defaults to the config flag, which **defaults off**. A disabled start
    is said out loud, with the unmet objective.
    """
    global _worker_task, _running_poll_interval_seconds, _runtime_enabled
    is_enabled = settings.credential_email_worker_enabled if enabled is None else enabled
    if not is_enabled:
        if _worker_task is None or _worker_task.done():
            _runtime_enabled = False
        logger.info(
            "credential_email_worker_disabled",
            extra={
                "credential_email": {
                    "event_type": "worker_not_started",
                    "result": "disabled",
                    "email_objective_unmet": True,
                }
            },
        )
        return
    if _worker_task is not None and not _worker_task.done():
        return
    interval = int(poll_interval_seconds or settings.credential_email_worker_interval_seconds)
    size = int(batch_size or settings.credential_email_worker_batch_size)
    _running_poll_interval_seconds = interval
    _runtime_enabled = True
    _worker_task = asyncio.create_task(
        _poll_loop(poll_interval_seconds=interval, batch_size=size)
    )
    logger.info(
        "credential_email_worker_started",
        extra={
            "credential_email": {
                "event_type": "worker_started",
                "poll_interval_seconds": interval,
                "batch_size": size,
            }
        },
    )


async def stop_worker() -> None:
    global _worker_task, _runtime_enabled
    task = _worker_task
    _worker_task = None
    _runtime_enabled = False
    if task is None or task.done():
        return
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    except Exception as exc:
        logger.error("credential_email_worker_stop_failed", extra={
            "error_class": type(exc).__name__, "sqlstate": getattr(exc, "sqlstate", None),
        })


__all__ = [
    "DEFAULT_BATCH_SIZE",
    "DEFAULT_POLL_INTERVAL_SECONDS",
    "NOTIFICATION_TYPE",
    "dedup_key",
    "get_scheduler_runtime",
    "run_once",
    "start_worker",
    "stop_worker",
]
