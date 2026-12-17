"""Restart-safe listing retention with bounded work and no delivery side effects."""

import asyncio
from collections import Counter
import logging

from ..db import pool
from . import seller_listing_lifecycle as lifecycle

logger = logging.getLogger(__name__)
SWEEP_SECONDS = 900  # Engineering rediscovery interval, not a new retention rule.
_task = None
_wake = None
_stop = None


def wakeup():
    if _wake is not None:
        _wake.set()


async def run_once(*, batch_size=100):
    if not 1 <= batch_size <= 500:
        raise ValueError("invalid_worker_bounds")
    if not lifecycle.enabled():
        return {"disabled": 1}
    counts = Counter()
    try:
        after = None
        while True:
            async with pool.connection() as conn:
                async with conn.transaction():
                    await conn.execute("set transaction read only")
                    await lifecycle.require_opening_ready(conn)
                    candidates = await lifecycle.discover_subjects(conn, after=after, limit=batch_size)
            if not candidates:
                break
            for candidate in candidates:
                try:
                    async with pool.connection() as conn:
                        async with conn.transaction():
                            await conn.execute("set local statement_timeout='15s'")
                            await lifecycle.require_opening_ready(conn)
                            result = await asyncio.wait_for(
                                lifecycle.purge_subject(conn, candidate["seller_user_id"]), timeout=20,
                            )
                    counts["subjects_processed"] += 1
                    for key in ("removed_choices", "removed_commands", "held"):
                        counts[key] += result[key]
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    counts["retry_pending"] += 1
                    counts["retry_class:" + type(exc).__name__] += 1
            after = candidates[-1]["seller_user_id"]
            if len(candidates) < batch_size:
                break
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        counts["discovery_failed"] += 1
        counts["retry_class:" + type(exc).__name__] += 1
    finally:
        try:
            async with pool.connection() as conn:
                async with conn.transaction():
                    await conn.execute("set transaction read only")
                    await lifecycle.require_opening_ready(conn)
                    status = await lifecycle.retention_status(conn)
            counts.update({key: int(value) for key, value in status.items()})
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            counts["status_unknown"] += 1
            counts["retry_class:" + type(exc).__name__] += 1
        for key in sorted(counts):
            if counts[key] and (key.startswith("retry_class:") or key in {
                "retry_pending", "discovery_failed", "status_unknown", "overdue_choices",
                "hold_reviews_due", "unsynchronized_choices",
            }):
                # Closed classes and scalar counts, never IDs, decisions or SQL.
                logger.warning("DPP listing retention %s count=%d", key, counts[key])
    return dict(counts)


async def _loop():
    while not _stop.is_set():
        _wake.clear()
        if lifecycle.enabled():
            await run_once()
        try:
            await asyncio.wait_for(_wake.wait(), timeout=SWEEP_SECONDS)
        except TimeoutError:
            pass


async def start_worker(*, verification_mode=False):
    global _task, _wake, _stop
    if verification_mode or not lifecycle.enabled():
        return
    if _task is not None and not _task.done():
        return
    _wake, _stop = asyncio.Event(), asyncio.Event()
    _task = asyncio.create_task(_loop(), name="seller-listing-lifecycle-worker")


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
    _task = _wake = _stop = None
