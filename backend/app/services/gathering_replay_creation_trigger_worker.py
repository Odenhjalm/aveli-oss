
from __future__ import annotations

import asyncio
import logging

from ..config import settings
from ..repositories import gathering_replay_creation_candidates as candidates_repo
from ..repositories.gathering_replay_persistence import (
    PostgresBackendGatheringReplayRepository,
)
from . import gathering_replay_service as creation_service


logger = logging.getLogger(__name__)


DEFAULT_POLL_INTERVAL_SECONDS = 60
DEFAULT_BATCH_SIZE = 25

_worker_task: asyncio.Task[None] | None = None


def _request_id(*, gathering_id: str, media_id: str) -> str:
    """One stable request identity per (Gathering, Media) pair.

    Deterministic on purpose: exact redelivery of the same semantic creation
    request must converge on one evaluation envelope, and a fresh identifier per
    cycle would open a new envelope every minute for the same question.
    """

    return f"cg11-3-trigger:{gathering_id}:{media_id}"


async def run_once(*, batch_size: int | None = None) -> int:

    limit = max(
        1, int(batch_size or settings.gathering_replay_creation_trigger_batch_size)
    )

    due = await candidates_repo.list_creation_candidates(limit=limit)
    if not due:
        return 0

    repository = PostgresBackendGatheringReplayRepository()
    accepted = 0
    for row in due:
        gathering_id = str(row["gathering_id"])
        media_id = str(row["media_id"])
        try:
            result = await creation_service.request_replay_creation(
                gathering_id=gathering_id,
                request_id=_request_id(
                    gathering_id=gathering_id, media_id=media_id
                ),
                repository=repository,
            )
        except creation_service.GatheringReplayError as exc:
            # A refusal is the gate doing its job, not a failure of this worker.
            # It is recorded durably as a rejection envelope by the act itself,
            # so nothing is logged here beyond the fact that it happened.
            logger.info(
                "gathering_replay_creation_trigger_refused",
                extra={
                    "gathering_replay_creation_trigger": {
                        "event_type": "creation_refused",
                        "gathering_id": gathering_id,
                        "media_id": media_id,
                        "reason_code": str(exc),
                        "retried_on_next_cycle": True,
                    }
                },
            )
            continue
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception(
                "gathering_replay_creation_trigger_failed",
                extra={
                    "gathering_replay_creation_trigger": {
                        "event_type": "creation_failed",
                        "gathering_id": gathering_id,
                        "media_id": media_id,
                        "retried_on_next_cycle": True,
                    }
                },
            )
            continue

        accepted += 1
        logger.info(
            "gathering_replay_creation_trigger_item",
            extra={
                "gathering_replay_creation_trigger": {
                    "event_type": "creation_accepted",
                    "gathering_id": gathering_id,
                    "media_id": media_id,
                    "disposition": result.disposition,
                    "entity_state": result.entity_state,
                    "authority_version": result.authority_version,
                }
            },
        )

    return accepted


async def _poll_loop(*, poll_interval_seconds: int, batch_size: int) -> None:
    while True:
        try:
            await run_once(batch_size=batch_size)
        except asyncio.CancelledError:
            raise
        except Exception:
            # A failed cycle never stops the loop: the next one retries, and
            # every Gathering it did not reach is still selectable.
            logger.exception("gathering_replay_creation_trigger_cycle_failed")
        await asyncio.sleep(poll_interval_seconds)


async def start_worker(
    *,
    enabled: bool | None = None,
    poll_interval_seconds: int | None = None,
    batch_size: int | None = None,
) -> None:

    global _worker_task
    is_enabled = (
        settings.gathering_replay_creation_trigger_enabled
        if enabled is None
        else enabled
    )
    if not is_enabled:
        logger.info(
            "gathering_replay_creation_trigger_disabled",
            extra={
                "gathering_replay_creation_trigger": {
                    "event_type": "trigger_not_started",
                    "result": "disabled",
                    "creation_objective_unmet": True,
                }
            },
        )
        return
    if _worker_task is not None and not _worker_task.done():
        return
    interval = int(
        poll_interval_seconds
        or settings.gathering_replay_creation_trigger_interval_seconds
    )
    size = int(batch_size or settings.gathering_replay_creation_trigger_batch_size)
    _worker_task = asyncio.create_task(
        _poll_loop(poll_interval_seconds=interval, batch_size=size)
    )
    logger.info(
        "gathering_replay_creation_trigger_started",
        extra={
            "gathering_replay_creation_trigger": {
                "event_type": "trigger_started",
                "poll_interval_seconds": interval,
                "batch_size": size,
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
        logger.exception("gathering_replay_creation_trigger_stop_failed")
