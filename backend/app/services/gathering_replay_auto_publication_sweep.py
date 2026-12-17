
from __future__ import annotations

import asyncio
from collections.abc import Mapping
from contextlib import asynccontextmanager
import logging
from typing import Any, AsyncIterator

from ..config import settings
from ..repositories.gathering_replay_publication_persistence import (
    PostgresGatheringReplayPublicationRepository,
)
from . import gathering_replay_publication_service as publication_service

logger = logging.getLogger(__name__)


RECORDING_MEDIA_PURPOSE = "classroom_recording_artifact"
READY_MEDIA_STATE = "ready"


_AUTO_PUBLISH_CANDIDATE_SQL = """
    select replay.gathering_id::text as gathering_id,
           replay.id::text as replay_id,
           registration.accepted_source_duration_ms as accepted_source_duration_ms
      from app.gathering_replays replay
      join app.media_assets media
        on media.id = replay.media_id
      -- `unique (media_asset_id)` on the registrations relation, so this join
      -- adds no row and drops none for a Replay whose Media was registered.
      join app.gathering_recording_media_source_registrations registration
        on registration.media_asset_id = replay.media_id
     where replay.entity_state = 'hidden'
       -- The teacher's hide is never undone. `published_at` is stamped once by
       -- the substrate guard and never cleared, so a null here means this
       -- identity has never been published by anyone.
       and replay.published_at is null
       and media.state::text = %(ready_state)s
       and media.purpose::text = %(recording_purpose)s
       -- REPRIS2 GUARD LINE — delete this one line to strike the guard.
       and registration.accepted_source_duration_ms >= %(minimum_duration_ms)s
     order by replay.created_at, replay.id
     limit %(batch_size)s
"""


@asynccontextmanager
async def _read_scope(repository: Any, conn: Any | None) -> AsyncIterator[Any]:
    if conn is not None:
        yield conn
        return
    async with repository.transaction() as owned_conn:
        yield owned_conn


def _gate_on() -> bool:

    return bool(settings.gathering_replay_creation_trigger_enabled) and bool(
        settings.gathering_replay_auto_publication_enabled
    )


def minimum_auto_publish_duration_ms() -> int:
    return int(settings.minimum_auto_publish_seconds) * 1000


async def publish_once(
    *,
    repository: Any | None = None,
    conn: Any | None = None,
    batch_size: int | None = None,
) -> int:
    """One bounded beat. Returns the number of Replays published.

    Gate off: returns 0 without querying or publishing anything. Fail-closed
    per Gathering — one refusal never blocks the batch, and the Replay it
    could not publish stays ``hidden`` and selectable for the next beat.
    """

    if not _gate_on():
        return 0

    repo = repository or PostgresGatheringReplayPublicationRepository()
    limit = max(
        1, int(batch_size or settings.gathering_replay_creation_trigger_batch_size)
    )
    params = {
        "ready_state": READY_MEDIA_STATE,
        "recording_purpose": RECORDING_MEDIA_PURPOSE,
        "minimum_duration_ms": minimum_auto_publish_duration_ms(),
        "batch_size": limit,
    }

    async with _read_scope(repo, conn) as read_conn:
        cursor = await read_conn.execute(_AUTO_PUBLISH_CANDIDATE_SQL, params)
        rows = await cursor.fetchall()

    published = 0
    for row in rows:
        if isinstance(row, Mapping):
            gathering_id = row["gathering_id"]
            replay_id = row["replay_id"]
            duration_ms = row["accepted_source_duration_ms"]
        else:
            gathering_id, replay_id, duration_ms = row[0], row[1], row[2]
        try:
            await publication_service.publish_replay(
                gathering_id=str(gathering_id),
                repository=repo,
                conn=conn,
            )
        except publication_service.GatheringReplayPublicationError as refusal:
            # The gate's own law speaking. The Replay is untouched and still
            # `hidden`; the next beat selects it again, which is the retry the
            # time-dependent fifth condition needs.
            logger.info(
                "gathering_replay_auto_publication_refused",
                extra={
                    "gathering_replay_auto_publication": {
                        "event_type": "publication_refused",
                        "gathering_id": str(gathering_id),
                        "replay_id": str(replay_id),
                        "reason_code": str(refusal),
                        "retried_on_next_cycle": True,
                    }
                },
            )
            continue
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception(
                "gathering_replay_auto_publication_failed",
                extra={
                    "gathering_replay_auto_publication": {
                        "event_type": "publication_failed",
                        "gathering_id": str(gathering_id),
                        "replay_id": str(replay_id),
                        "retried_on_next_cycle": True,
                    }
                },
            )
            continue
        published += 1
        logger.info(
            "gathering_replay_auto_published",
            extra={
                "gathering_replay_auto_publication": {
                    "event_type": "publication_accepted",
                    "gathering_id": str(gathering_id),
                    "replay_id": str(replay_id),
                    "accepted_source_duration_ms": int(duration_ms),
                    "teacher_action_required": False,
                }
            },
        )
    return published


_worker_task: asyncio.Task[None] | None = None


async def _poll_loop(*, poll_interval_seconds: int, batch_size: int) -> None:
    while True:
        try:
            await publish_once(batch_size=batch_size)
        except asyncio.CancelledError:
            raise
        except Exception:
            # A failed beat never stops the task: every Replay it did not
            # reach is still `hidden` and still selectable.
            logger.exception("gathering_replay_auto_publication_cycle_failed")
        await asyncio.sleep(poll_interval_seconds)


async def start_worker(
    *,
    enabled: bool | None = None,
    poll_interval_seconds: int | None = None,
    batch_size: int | None = None,
) -> None:
    """Mount the beat as its own task in the running worker process."""

    global _worker_task
    gate_on = _gate_on() if enabled is None else bool(enabled)
    if not gate_on:
        logger.info(
            "gathering_replay_auto_publication_disabled",
            extra={
                "gathering_replay_auto_publication": {
                    "event_type": "auto_publication_not_started",
                    "result": "disabled",
                    "teacher_must_publish_by_hand": True,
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
        _poll_loop(poll_interval_seconds=interval, batch_size=size),
        name="gathering-replay-auto-publication",
    )
    logger.info(
        "gathering_replay_auto_publication_started",
        extra={
            "gathering_replay_auto_publication": {
                "event_type": "auto_publication_started",
                "poll_interval_seconds": interval,
                "batch_size": size,
                "minimum_auto_publish_seconds": int(
                    settings.minimum_auto_publish_seconds
                ),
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
        logger.exception("gathering_replay_auto_publication_stop_failed")


__all__ = [
    "minimum_auto_publish_duration_ms",
    "publish_once",
    "start_worker",
    "stop_worker",
]
