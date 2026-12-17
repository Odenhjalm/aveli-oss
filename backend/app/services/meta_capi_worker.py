
from __future__ import annotations

import asyncio
import logging

from ..config import settings
from ..repositories import marketing_attribution
from . import meta_capi_service

logger = logging.getLogger(__name__)

_worker_task: asyncio.Task[None] | None = None
_verification_mode = False
_BATCH_SIZE = 50


async def _verification_idle_loop() -> None:
    while True:
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            break


async def run_once() -> dict[str, int]:
    # Retention is independent of whether events may currently leave for Meta.
    try:
        await marketing_attribution.purge_expired()
    except Exception:
        # A5 rollout/DB failure must not stop existing Purchase delivery.
        logger.warning("marketing_attribution_retention_failed")
    outcomes: dict[str, int] = {}
    if meta_capi_service.enabled():
        outcomes = await meta_capi_service.retry_pending_purchases(limit=_BATCH_SIZE)
    # Minimisation does not depend on it either: keys stored while sending was
    # on are nulled once they pass Meta's window, even while it is off.
    purged = await meta_capi_service.purge_stale_signals(limit=_BATCH_SIZE * 4)
    if purged:
        outcomes["purged"] = purged
    if outcomes:
        logger.info("meta_capi_worker_pass outcomes=%s", outcomes)
    return outcomes


async def _poll_loop() -> None:
    while True:
        try:
            await run_once()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - the loop must survive one bad pass
            logger.warning("meta_capi_worker_pass_failed error_type=%s", type(exc).__name__)
        try:
            await asyncio.sleep(max(15, int(settings.meta_capi_worker_interval_seconds)))
        except asyncio.CancelledError:
            break


async def start_worker(*, verification_mode: bool = False) -> None:
    global _worker_task, _verification_mode
    if _worker_task is not None:
        return
    _verification_mode = verification_mode
    if verification_mode:
        _worker_task = asyncio.create_task(_verification_idle_loop())
        return
    _worker_task = asyncio.create_task(_poll_loop())


async def stop_worker() -> None:
    global _worker_task
    task = _worker_task
    if task is None:
        return
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    _worker_task = None
