
import asyncio
import logging

from ..db import pool
from . import connect_consumer, connect_dormancy_service, connect_readiness_worker

logger = logging.getLogger(__name__)
SWEEP_SECONDS = 30
DORMANCY_EVERY_SWEEPS = 10
_task = None
_wake = None
_stop = None
_sweeps = 0


def wakeup():
    if _wake is not None:
        _wake.set()


async def run_once(*, dormancy=True):
    global _sweeps
    counts = {}
    counts["consumer"] = await connect_consumer.run_once()
    counts["readiness"] = await connect_readiness_worker.run_once()
    _sweeps += 1
    if dormancy and _sweeps % DORMANCY_EVERY_SWEEPS == 1:
        counts["dormancy"] = await connect_dormancy_service.run_once(pool)
    for group, values in counts.items():
        for code in sorted(c for c in values if c.startswith("retry") or c.startswith("escalated") or c == "unreadable"):
            if values[code]:
                logger.warning("DPP P04 %s %s count=%d", group, code, values[code])
    return counts


async def _loop(verification_mode):
    while not _stop.is_set():
        _wake.clear()
        if not verification_mode:
            try:
                from . import session_stripe_receipts
                try:
                    await asyncio.to_thread(session_stripe_receipts.drain)
                except Exception as exc:
                    logger.warning("DPP sessions sweep deferred: %s", type(exc).__name__)
                try:
                    from . import session_settlement
                    await asyncio.to_thread(session_settlement.drain)
                except Exception as exc:
                    logger.warning("P05 settlement archive deferred: %s", type(exc).__name__)
                try:
                    from . import booking_money_service
                    await booking_money_service.sweep(pool)
                except Exception as exc:
                    logger.warning("DPP booking money sweep deferred: %s", type(exc).__name__)
                await run_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("DPP P04 sweep_retry_pending class=%s", type(exc).__name__)
        try:
            await asyncio.wait_for(_wake.wait(), timeout=SWEEP_SECONDS)
        except TimeoutError:
            pass


async def start_worker(*, verification_mode=False):
    global _task, _wake, _stop
    if _task is not None and not _task.done():
        return
    _wake = asyncio.Event()
    _stop = asyncio.Event()
    _task = asyncio.create_task(_loop(verification_mode), name="dpp-connect-worker")


async def stop_worker():
    global _task, _wake, _stop
    if _task is None:
        return
    _stop.set()
    _wake.set()
    _task.cancel()
    try:
        await _task
    except asyncio.CancelledError:
        pass
    _task = None
    _wake = None
    _stop = None
