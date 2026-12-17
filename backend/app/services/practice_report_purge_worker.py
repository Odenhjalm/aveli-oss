"""M11 automatic retention, with restart-safe work discovery and safe receipts.

Existing committed report/cutoff/order rows are the durable retry source, not an
in-memory queue. A worker crash rolls back one target; deterministic operations
make later retries harmless. Wakeups accelerate the <=1h recovery sweep.
"""

import asyncio
import logging
from collections import Counter

from ..db import pool
from ..repositories import practice_report_retention as repo
from .practice_report_retention import purge_report, purge_note

logger = logging.getLogger(__name__)
# Due-only discovery makes the sweep a recovery path; wakeups carry urgency.
# The policy bound is one hour; 15 minutes keeps <=24 h purge with margin.
SWEEP_SECONDS = 900
_task = None
_wake = None
_stop = None


def wakeup():
    if _wake is not None:
        _wake.set()


async def run_once(*, batch_size=100):
    if not 1 <= batch_size <= 500:
        raise ValueError("invalid_worker_bounds")
    counts = Counter()
    try:
        # Keyset batches bound memory and target transaction time. One failing
        # target cannot starve later targets; the durable cutoff remains work.
        for discover, process in ((repo.reports, purge_report), (repo.notes, purge_note)):
            after = None
            while True:
                async with pool.connection() as conn:
                    candidates = await discover(conn, limit=batch_size, after=after)
                if not candidates:
                    break
                for candidate in candidates:
                    try:
                        async with pool.connection() as conn:
                            async with conn.transaction():
                                result = await asyncio.wait_for(
                                    process(conn, candidate["id"]), timeout=20
                                )
                        counts[result.status] += 1
                        counts["purge_overdue_completed"] += int(result.overdue)
                        counts["suppression_incidents"] += result.suppression_incidents
                    except asyncio.CancelledError:
                        raise
                    except Exception as exc:
                        # Exception class only: never SQL, bodies, variants or ids.
                        counts["retry_pending"] += 1
                        counts["retry_class:" + type(exc).__name__] += 1
                after = candidates[-1]["id"]
                if len(candidates) < batch_size:
                    break
        try:
            async with pool.connection() as conn:
                async with conn.transaction():
                    counts["access_evidence_removed"] = await repo.close_terminal_cases(conn)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            counts["retry_pending"] += 1
            counts["retry_class:" + type(exc).__name__] += 1
    finally:
        # A failed purge has no successful result receipt. Measure actual
        # remaining bodies independently, including after discovery failure.
        try:
            async with pool.connection() as conn:
                overdue = await repo.overdue_bodies(conn)
            counts["purge_overdue_open"] = overdue["overdue_open"]
            counts["purge_overdue_reports"] = overdue["overdue_reports"]
            counts["purge_overdue_notes"] = overdue["overdue_notes"]
            counts["purge_oldest_overdue_seconds"] = overdue["oldest_overdue_seconds"]
            counts["purge_overdue"] = (
                counts["purge_overdue_completed"] + counts["purge_overdue_open"]
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            # Unknown is a fault, never an asserted zero-overdue observation.
            counts["overdue_observation_failed"] += 1
            counts["retry_class:" + type(exc).__name__] += 1
        # Closed event codes and scalar counts only; no email transport.
        for code in (
            "retry_pending", "blocked_policy", "purge_overdue",
            "purge_overdue_open", "suppression_incidents", "overdue_observation_failed",
        ):
            if counts[code]:
                logger.warning("DPP M11 %s count=%d", code, counts[code])
        if counts["purge_oldest_overdue_seconds"]:
            logger.warning(
                "DPP M11 purge_oldest_overdue_seconds value=%d",
                counts["purge_oldest_overdue_seconds"],
            )
        for code in sorted(c for c in counts if c.startswith("retry_class:")):
            logger.warning("DPP M11 %s count=%d", code, counts[code])
    return dict(counts)


async def _loop(verification_mode):
    while not _stop.is_set():
        _wake.clear()
        if not verification_mode:
            try:
                await run_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("DPP M11 discovery_retry_pending class=%s", type(exc).__name__)
        try:
            await asyncio.wait_for(_wake.wait(),timeout=SWEEP_SECONDS)
        except TimeoutError:
            pass


async def start_worker(*, verification_mode=False):
    global _task,_wake,_stop
    if _task is not None and not _task.done():
        return
    _wake=asyncio.Event()
    _stop=asyncio.Event()
    _task=asyncio.create_task(_loop(verification_mode),name="dpp-practice-purge-worker")


async def stop_worker():
    global _task,_wake,_stop
    if _task is None:
        return
    _stop.set()
    _wake.set()
    _task.cancel()
    try:
        await _task
    except asyncio.CancelledError:
        pass
    _task=None
    _wake=None
    _stop=None
