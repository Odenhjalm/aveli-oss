
from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

from ..config import settings
from ..repositories.gathering_replay_publication_persistence import (
    PostgresGatheringReplayPublicationRepository,
)
from . import gathering_replay_publication_service as publication_service

logger = logging.getLogger(__name__)

_DETECTOR_SQL = """
    select replay.gathering_id::text as gathering_id,
           media.state::text as media_state
      from app.gathering_replays replay
      join app.media_assets media
        on media.id = replay.media_id
     where replay.entity_state = 'published'
       and media.state::text <> 'ready'
     order by replay.created_at
"""


@asynccontextmanager
async def _read_scope(repository: Any, conn: Any | None) -> AsyncIterator[Any]:
    if conn is not None:
        yield conn
        return
    async with repository.transaction() as owned_conn:
        yield owned_conn


async def sweep_once(
    *,
    repository: Any | None = None,
    conn: Any | None = None,
) -> int:

    if not settings.replay_media_reconciliation_sweep_enabled:
        return 0

    repo = repository or PostgresGatheringReplayPublicationRepository()

    async with _read_scope(repo, conn) as read_conn:
        cursor = await read_conn.execute(_DETECTOR_SQL)
        rows = await cursor.fetchall()

    reconciled = 0
    for row in rows:
        if isinstance(row, Mapping):
            gathering_id, media_state = row["gathering_id"], row["media_state"]
        else:
            gathering_id, media_state = row[0], row[1]
        try:
            await publication_service.require_entity_reconciliation(
                gathering_id=str(gathering_id),
                reason_code=f"replay_media_state_{media_state}",
                repository=repo,
                conn=conn,
            )
        except publication_service.ReplayPublicationRejectedError as exc:
            # A refusal is the exit's own law speaking; the state is still
            # standing and the next beat detects it again.
            logger.info(
                "replay_media_reconciliation_refused",
                extra={
                    "replay_media_reconciliation_sweep": {
                        "event_type": "reconciliation_refused",
                        "gathering_id": str(gathering_id),
                        "media_state": str(media_state),
                        "reason_code": str(exc),
                        "retried_on_next_cycle": True,
                    }
                },
            )
            continue
        reconciled += 1
        logger.info(
            "replay_media_reconciliation_required",
            extra={
                "replay_media_reconciliation_sweep": {
                    "event_type": "reconciliation_required",
                    "gathering_id": str(gathering_id),
                    "media_state": str(media_state),
                }
            },
        )
    return reconciled


_worker_task: asyncio.Task | None = None


async def _poll_loop(*, poll_interval_seconds: int) -> None:
    while True:
        try:
            await sweep_once()
        except asyncio.CancelledError:
            raise
        except Exception:
            # A failed sweep never stops the task: the state it missed is
            # still standing and the next beat detects it again.
            logger.exception("replay_media_reconciliation_sweep_cycle_failed")
        await asyncio.sleep(poll_interval_seconds)


async def start_worker(
    *,
    enabled: bool | None = None,
    poll_interval_seconds: int | None = None,
) -> None:
    """Mount the sweep as its own task in the running worker process.

    Gate off: no task is mounted and the bootstrap behaves as before.
    """

    global _worker_task
    gate_on = (
        settings.replay_media_reconciliation_sweep_enabled
        if enabled is None
        else bool(enabled)
    )
    if not gate_on:
        logger.info("replay_media_reconciliation_sweep_disabled")
        return
    if _worker_task is not None and not _worker_task.done():
        return
    interval = int(
        poll_interval_seconds
        or settings.gathering_replay_creation_trigger_interval_seconds
    )
    _worker_task = asyncio.create_task(
        _poll_loop(poll_interval_seconds=interval),
        name="replay-media-reconciliation-sweep",
    )
    logger.info(
        "replay_media_reconciliation_sweep_started",
        extra={
            "replay_media_reconciliation_sweep": {
                "poll_interval_seconds": interval,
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


__all__ = ["start_worker", "stop_worker", "sweep_once"]
