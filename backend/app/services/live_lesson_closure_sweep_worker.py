
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import logging

from ..config import settings
from ..repositories import live_lesson_closure_sweep as sweep_repo
from . import live_lesson_closure_act_service as act_service
from . import live_lesson_closure_bound as bound


logger = logging.getLogger(__name__)


# A measured implementation parameter, never a governance constant
# (`LCE.0` §10 condition 9). Sixty seconds is proposed because the tightest
# bound it must honour is the amendment's ten minutes: sweeping every minute
# bounds the overshoot at one minute, or 10% of the shortest interval and under
# 2% of the ceiling, which is well inside "ten minutes" as a stated promise.
#
# Nothing in this repository constrains the choice — the per-worker intervals
# are already independent (`5`, `10`, `300`, `5`) and none is shared. In
# particular this is *not* D-GRACE's 300: binding to that would have made the
# ten-minute bound honourable only to ±5 minutes.
DEFAULT_POLL_INTERVAL_SECONDS = 60
DEFAULT_BATCH_SIZE = 25

_worker_task: asyncio.Task[None] | None = None


async def run_once(*, batch_size: int | None = None) -> int:
    """Sweep one bounded batch. Returns the number of lessons resolved.

    Fail-closed per lesson: one that cannot be resolved is logged and skipped,
    and remains selectable for the next sweep.
    """
    limit = max(1, int(batch_size or settings.live_lesson_closure_sweep_batch_size))

    due = await sweep_repo.list_due_closures(
        # The worker keeps time; the read does not. `as_of` is passed in so the
        # selection has no clock of its own and a test can place a lesson
        # inside or outside its bound without sleeping.
        as_of=datetime.now(timezone.utc),
        patience_bound=bound.CLOSURE_PATIENCE_BOUND,
        ceiling=bound.CLOSURE_CEILING,
        limit=limit,
    )
    if not due:
        return 0

    resolved = 0
    for row in due:
        gathering_id = str(row["gathering_id"])
        try:
            outcome = await act_service.run_closure_sequence(
                gathering_id=gathering_id,
                # No save set: the teacher is absent by construction here, so
                # `LLCA` §3.5's default is the only outcome available. Passing
                # one would be this worker deciding what a teacher wanted.
                kept_message_ids=(),
            )
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception(
                "live_lesson_closure_sweep_failed",
                extra={
                    "live_lesson_closure_sweep": {
                        "event_type": "sweep_item_failed",
                        "gathering_id": gathering_id,
                        "conversation_id": str(row["conversation_id"]),
                        # It stays selectable: the selection requires
                        # `contents_cleared_at is null`, and a failed act set
                        # nothing.
                        "retried_on_next_sweep": True,
                    }
                },
            )
            continue

        if outcome.ran:
            resolved += 1
        logger.info(
            "live_lesson_closure_sweep_item",
            extra={
                "live_lesson_closure_sweep": {
                    "event_type": "sweep_item",
                    "result": "resolved" if outcome.ran else "did_not_run",
                    "gathering_id": gathering_id,
                    "conversation_id": str(row["conversation_id"]),
                    "did_not_run_reason": outcome.did_not_run_reason,
                    "bound_basis": (
                        "ceiling" if row.get("offer_opened_at") else "patience"
                    ),
                    "authority_source": bound.BOUND_AUTHORITY_ID,
                }
            },
        )

    return resolved


async def _poll_loop(*, poll_interval_seconds: int, batch_size: int) -> None:
    while True:
        try:
            await run_once(batch_size=batch_size)
        except asyncio.CancelledError:
            raise
        except Exception:
            # A failed sweep never stops the loop: the next cycle retries, and
            # every lesson it did not reach is still selectable.
            logger.exception("live_lesson_closure_sweep_cycle_failed")
        await asyncio.sleep(poll_interval_seconds)


async def start_worker(
    *,
    enabled: bool | None = None,
    poll_interval_seconds: int | None = None,
    batch_size: int | None = None,
) -> None:
    """Start the sweep, if it is enabled.

    `enabled` defaults to the config flag, which **defaults off** — see that
    field on why, and on the ordering constraint it exists to protect: Baseline
    slot `0136` is deployed first, and this is enabled after.
    """
    global _worker_task
    is_enabled = (
        settings.live_lesson_closure_sweep_enabled if enabled is None else enabled
    )
    if not is_enabled:
        logger.info(
            "live_lesson_closure_sweep_disabled",
            extra={
                "live_lesson_closure_sweep": {
                    "event_type": "sweep_not_started",
                    "result": "disabled",
                    "closure_objective_unmet": True,
                }
            },
        )
        return
    if _worker_task is not None and not _worker_task.done():
        return
    interval = int(
        poll_interval_seconds
        or settings.live_lesson_closure_sweep_interval_seconds
    )
    size = int(batch_size or settings.live_lesson_closure_sweep_batch_size)
    _worker_task = asyncio.create_task(
        _poll_loop(poll_interval_seconds=interval, batch_size=size)
    )
    logger.info(
        "live_lesson_closure_sweep_started",
        extra={
            "live_lesson_closure_sweep": {
                "event_type": "sweep_started",
                "poll_interval_seconds": interval,
                "batch_size": size,
                "authority_source": bound.BOUND_AUTHORITY_ID,
            }
        },
    )


async def stop_worker() -> None:
    global _worker_task
    task = _worker_task
    _worker_task = None
    if task is None or task.done():
        return
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    except Exception:
        logger.exception("live_lesson_closure_sweep_stop_failed")
