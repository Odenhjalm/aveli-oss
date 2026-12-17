
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, time, timedelta, timezone
from typing import Any

from psycopg.rows import dict_row

from ..config import settings
from ..db import pool
from ..repositories.gathering_lifecycle_derivation import has_begun_sql
from . import notification_service, swedish_time

logger = logging.getLogger(__name__)

LESSON_DAY_SEND_WALL_TIME = time(12, 0)

NOTIFICATION_TYPE = "live_lesson_email"

LESSON_DAY_OCCASION = "lesson_day"
AT_CREATION_OCCASION = "at_creation"

# A measured implementation parameter, never a governance constant. Sixty
# seconds bounds the overshoot on every decided moment — "12:00", the creation
# itself, and "immediately" — to one minute, which keeps "immediately" honest.
# It is also the tick `_lesson_day_is_reachable` measures a window against: a
# window shorter than one wake-up is not a window, and that is precisely when
# the safety net answers instead. The per-worker intervals in this repository
# are already independent (5, 10, 60, 300); this follows the closure sweep's
# reasoning at the same figure.
DEFAULT_POLL_INTERVAL_SECONDS = 60
DEFAULT_BATCH_SIZE = 50

_worker_task: asyncio.Task[None] | None = None


def _occasion_send_at(
    occasion: str,
    *,
    created_at: datetime,
    scheduled_start_at: datetime,
) -> datetime:
    if occasion == AT_CREATION_OCCASION:
        return created_at
    if occasion == LESSON_DAY_OCCASION:
        # 12:00 Swedish on the lesson's own day. When that moment is already
        # spent the occasion is simply due at once — `send_at <= now` says so
        # without a second rule, and `_lesson_day_is_reachable` is what decides
        # whether "at once" still leaves room to arrive.
        return swedish_time.swedish_wall_clock_on_same_day(
            scheduled_start_at,
            LESSON_DAY_SEND_WALL_TIME,
        )
    raise ValueError(f"unknown live lesson email occasion '{occasion}'")


def _is_same_swedish_day(first: datetime, second: datetime) -> bool:
    """`samma_dag` — one Swedish calendar day, read on the wall clock.

    Not a UTC comparison: a Gathering created 00:30 and a lesson at 12:30 on
    the morning the clocks go back are one Swedish day and two UTC dates.
    """
    return (
        swedish_time.to_swedish(first).date()
        == swedish_time.to_swedish(second).date()
    )


def _starts_before_midday(scheduled_start_at: datetime) -> bool:
    """Compare against noon in Swedish local time."""
    return swedish_time.to_swedish(scheduled_start_at).time() < (
        LESSON_DAY_SEND_WALL_TIME
    )


def _lesson_day_is_reachable(
    *,
    created_at: datetime,
    scheduled_start_at: datetime,
) -> bool:
    """Could the lesson-day occasion ever fire for this Gathering?

    Fixed at creation and knowable then: the worker fires at the first wake-up
    where ``send_at <= now``, which is ``max(send_at, created_at)``, and it only
    wakes every ``DEFAULT_POLL_INTERVAL_SECONDS`` — so a window shorter than one
    tick is not a window.
    """
    send_at = _occasion_send_at(
        LESSON_DAY_OCCASION,
        created_at=created_at,
        scheduled_start_at=scheduled_start_at,
    )
    firing_at = max(send_at, created_at)
    return (
        firing_at + timedelta(seconds=DEFAULT_POLL_INTERVAL_SECONDS)
        <= scheduled_start_at
    )


def reachable_occasions(
    *,
    created_at: datetime,
    scheduled_start_at: datetime,
) -> tuple[str, ...]:
    if not _is_same_swedish_day(created_at, scheduled_start_at):
        occasions: tuple[str, ...] = (AT_CREATION_OCCASION,)
        if _lesson_day_is_reachable(
            created_at=created_at,
            scheduled_start_at=scheduled_start_at,
        ):
            occasions += (LESSON_DAY_OCCASION,)
    elif _starts_before_midday(scheduled_start_at):
        occasions = (AT_CREATION_OCCASION,)
    elif _lesson_day_is_reachable(
        created_at=created_at,
        scheduled_start_at=scheduled_start_at,
    ):
        occasions = (LESSON_DAY_OCCASION,)
    else:
        occasions = ()

    return occasions or (AT_CREATION_OCCASION,)


def due_occasions(
    *,
    now: datetime,
    created_at: datetime,
    scheduled_start_at: datetime,
    scheduled_end_at: datetime,
) -> tuple[str, ...]:
    due: list[str] = []
    for occasion in reachable_occasions(
        created_at=created_at,
        scheduled_start_at=scheduled_start_at,
    ):
        send_at = _occasion_send_at(
            occasion,
            created_at=created_at,
            scheduled_start_at=scheduled_start_at,
        )
        if occasion == AT_CREATION_OCCASION:
            if send_at <= now < scheduled_end_at:
                due.append(occasion)
            continue
        if send_at <= now < scheduled_start_at:
            due.append(occasion)
    return tuple(due)


_GATHERING_HAS_BEGUN = has_begun_sql("g")


async def _list_candidate_gatherings(
    cur: Any,
    *,
    now: datetime,
    limit: int,
) -> list[dict[str, Any]]:
    # Only Gatherings that can still send anything: scheduled, visible, start
    # in the future, not already held, with a current resolution under an active
    # definition — the same gates the audience read applies.
    await cur.execute(
        f"""
        select g.id::text as gathering_id,
               g.created_at,
               g.scheduled_start_at,
               g.scheduled_end_at,
               res.id::text as resolution_id
          from app.gatherings as g
          join app.gathering_audience_resolutions as res
            on res.gathering_id = g.id
           and res.resolution_status = 'current'
          join app.gathering_audience_definitions as audience
            on audience.id = res.audience_definition_id
           and audience.definition_status = 'active'
         where g.lifecycle_status = 'scheduled'
           and g.visibility_status = 'visible'
           -- The lesson's window has not closed. This used to be
           -- `scheduled_start_at > now`, which excluded the very Gatherings the
           -- fallback exists for: a teacher who creates a lesson at 16:42 for a
           -- 16:30 start — two of them in production — was never a candidate at
           -- all, so no rule downstream could have reached her learners. The
           -- fixed occasions still refuse to fire past the start; `due_occasions`
           -- owns that, and it is unchanged.
           and g.scheduled_end_at > %s::timestamptz
           and not {_GATHERING_HAS_BEGUN}
         order by g.scheduled_start_at asc, g.id asc
         limit %s
        """,
        (now, limit),
    )
    return [dict(row) for row in await cur.fetchall()]


async def _list_eligible_learner_ids(cur: Any, *, resolution_id: str) -> list[str]:
    await cur.execute(
        """
        select learner.learner_subject_id::text as learner_subject_id
          from app.gathering_audience_resolution_learners as learner
          join app.auth_subjects as a
            on a.user_id = learner.learner_subject_id
           and coalesce(to_jsonb(a) ->> 'deletion_state', 'active') = 'active'
         where learner.resolution_id = %s::uuid
           and learner.eligibility_state = 'eligible'
         order by learner.created_at asc, learner.id asc
        """,
        (resolution_id,),
    )
    return [str(row["learner_subject_id"]) for row in await cur.fetchall()]


def _dedup_key(*, gathering_id: str, occasion: str, learner_id: str) -> str:
    return f"live_lesson_email:{gathering_id}:{occasion}:{learner_id}"


async def run_once(
    *,
    now: datetime | None = None,
    batch_size: int | None = None,
) -> int:
    """Evaluate one bounded batch. Returns the number of notifications created.

    Fail-closed per Gathering: one that cannot be evaluated is logged and
    skipped, and remains selectable for the next cycle.
    """
    current_time = now or datetime.now(timezone.utc)
    limit = max(1, int(batch_size or settings.live_lesson_email_worker_batch_size))
    created = 0

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            gatherings = await _list_candidate_gatherings(
                cur,
                now=current_time,
                limit=limit,
            )

        for gathering in gatherings:
            gathering_id = str(gathering["gathering_id"])
            try:
                occasions = due_occasions(
                    now=current_time,
                    created_at=gathering["created_at"],
                    scheduled_start_at=gathering["scheduled_start_at"],
                    scheduled_end_at=gathering["scheduled_end_at"],
                )
                if not occasions:
                    continue
                async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                    learner_ids = await _list_eligible_learner_ids(
                        cur,
                        resolution_id=str(gathering["resolution_id"]),
                    )
                for occasion in occasions:
                    for learner_id in learner_ids:
                        result = await notification_service.create_notification(
                            learner_id,
                            NOTIFICATION_TYPE,
                            {
                                "gathering_id": gathering_id,
                                "occasion": occasion,
                            },
                            _dedup_key(
                                gathering_id=gathering_id,
                                occasion=occasion,
                                learner_id=learner_id,
                            ),
                            conn=conn,
                        )
                        if result.created:
                            created += 1
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.error(
                    "live_lesson_email_schedule_failed",
                    extra={
                        "live_lesson_email": {
                            "event_type": "schedule_item_failed",
                            "retried_on_next_cycle": True,
                        }
                    },
                )
                continue

        await conn.commit()

    logger.info(
        "LIVE_LESSON_EMAIL_WORKER_RUN_SUMMARY",
        extra={"created_notifications": created},
    )
    return created


async def _poll_loop(*, poll_interval_seconds: int, batch_size: int) -> None:
    while True:
        try:
            await run_once(batch_size=batch_size)
        except asyncio.CancelledError:
            raise
        except Exception:
            # A failed cycle never stops the loop: the next cycle retries, and
            # dedup keeps a retried occasion from sending twice.
            logger.error("live_lesson_email_cycle_failed")
        await asyncio.sleep(poll_interval_seconds)


async def start_worker(
    *,
    enabled: bool | None = None,
    poll_interval_seconds: int | None = None,
    batch_size: int | None = None,
) -> None:
    global _worker_task
    is_enabled = (
        settings.live_lesson_email_worker_enabled if enabled is None else enabled
    )
    if not is_enabled:
        logger.info(
            "live_lesson_email_worker_disabled",
            extra={
                "live_lesson_email": {
                    "event_type": "worker_not_started",
                    "result": "disabled",
                    # Said out loud at boot: while this is off, learners are
                    # not emailed about the live lessons that concern them.
                    "email_objective_unmet": True,
                }
            },
        )
        return
    if _worker_task is not None and not _worker_task.done():
        return
    interval = int(
        poll_interval_seconds
        or settings.live_lesson_email_worker_interval_seconds
    )
    size = int(batch_size or settings.live_lesson_email_worker_batch_size)
    _worker_task = asyncio.create_task(
        _poll_loop(poll_interval_seconds=interval, batch_size=size)
    )
    logger.info(
        "live_lesson_email_worker_started",
        extra={
            "live_lesson_email": {
                "event_type": "worker_started",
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
        logger.error("live_lesson_email_worker_stop_failed")


__all__ = [
    "AT_CREATION_OCCASION",
    "DEFAULT_BATCH_SIZE",
    "DEFAULT_POLL_INTERVAL_SECONDS",
    "LESSON_DAY_OCCASION",
    "LESSON_DAY_SEND_WALL_TIME",
    "due_occasions",
    "reachable_occasions",
    "run_once",
    "start_worker",
    "stop_worker",
]
