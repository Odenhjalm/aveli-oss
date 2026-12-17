
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from psycopg.rows import dict_row

from ..config import settings
from ..db import pool
from . import notification_service
from .intro_completion_special_offer_eligibility_service import (
    WINDOW_ANCHOR_LEARNER_OPEN,
)

logger = logging.getLogger(__name__)

NOTIFICATION_TYPE = "intro_offer_email"

WINDOW_OPENED_OCCASION = "window_opened"
TWO_DAYS_LEFT_OCCASION = "two_days_left"

# The decided boundary between the two letters: `window_opened` goes out only
# while MORE than this remains of the window; `two_days_left` only inside it.
# One constant, read by the scheduler and the composition alike, so the rule
# cannot drift into two copies.
TWO_DAYS_LEFT_THRESHOLD = timedelta(days=2)

DEFAULT_POLL_INTERVAL_SECONDS = 300
DEFAULT_BATCH_SIZE = 50

_worker_task: asyncio.Task[None] | None = None


def due_occasion(
    *,
    now: datetime,
    eligibility_started_at: datetime,
    eligibility_ends_at: datetime,
) -> str | None:
    if now < eligibility_started_at or now >= eligibility_ends_at:
        return None
    threshold = eligibility_ends_at - TWO_DAYS_LEFT_THRESHOLD
    if now < threshold:
        return WINDOW_OPENED_OCCASION
    return TWO_DAYS_LEFT_OCCASION


def _dedup_key(*, milestone_id: str, occasion: str, learner_id: str) -> str:
    return f"intro_offer_email:{milestone_id}:{occasion}:{learner_id}"


# The rows that can still send something, for the eligibility row `e` and its
# intro course `c`: active (not revoked, consumed or expired — the state column
# and its timestamps carry the tombstone from the backfill act), window open at
# `now`, ownership suppression released. One definition, read by this worker's
# selection and by `OFFER_LETTER_DUE_SQL`, the other intro letters' view of it.
# Parameters: `%(now)s` and `%(window_anchor)s`.
_CANDIDATE_CONDITIONS_SQL = """
e.state = 'active'
and e.revoked_at is null
and e.consumed_at is null


-- Only the entitlement service sets this timestamp.
and e.completion_basis->>'window_anchor' = %(window_anchor)s
and e.eligibility_started_at <= %(now)s::timestamptz
and e.eligibility_ends_at > %(now)s::timestamptz
and not (
    select s.suppressed
      from app.intro_offer_ownership_suppression(
          e.user_id, c.course_group_id
      ) as s
)
"""

# The occasion `due_occasion` names for an open window, in SQL: the two
# due-windows partition the seven days at `ends_at - TWO_DAYS_LEFT_THRESHOLD`.
_DUE_OCCASION_SQL = """
(case when %(now)s::timestamptz
           < e.eligibility_ends_at - %(offer_two_days_left)s::interval
      then 'window_opened' else 'two_days_left' end)
"""

# How long an offer letter that is due but not yet created holds the other
# intro letters back. This worker runs every five minutes, so it has normally
# created its row within one cycle; a row it never creates (a worker that is
# down, a batch it never reaches) must not hold them for the rest of the
# window.
OFFER_DUE_HOLDS_AT_MOST = timedelta(hours=1)

OFFER_LETTER_DUE_SQL = (
    """
(%(offer_worker_enabled)s::boolean
 and exists (
   select 1
     from app.intro_completion_special_offer_eligibilities as e
     join app.courses as c on c.id = e.intro_course_id
    where e.user_id = {USER}
      and nullif(btrim(e.completion_basis ->> 'milestone_id'), '') is not null
      and {CANDIDATE_CONDITIONS}
      and (case when {DUE_OCCASION} = 'window_opened'
                then e.eligibility_started_at
                else e.eligibility_ends_at - %(offer_two_days_left)s::interval end)
          > %(now)s::timestamptz - %(offer_due_holds_at_most)s::interval
      and not exists (
            select 1
              from app.notifications as o
             where o.dedup_key = 'intro_offer_email:'
                                 || btrim(e.completion_basis ->> 'milestone_id')
                                 || ':' || {DUE_OCCASION}
                                 || ':' || e.user_id::text)))
"""
    .replace("{CANDIDATE_CONDITIONS}", _CANDIDATE_CONDITIONS_SQL)
    .replace("{DUE_OCCASION}", _DUE_OCCASION_SQL)
)


def offer_letter_due_params(*, enabled: bool | None = None) -> dict[str, Any]:
    """The parameters `OFFER_LETTER_DUE_SQL` reads besides `%(now)s`.
    `enabled` defaults to this worker's own flag."""
    return {
        "window_anchor": WINDOW_ANCHOR_LEARNER_OPEN,
        "offer_two_days_left": TWO_DAYS_LEFT_THRESHOLD,
        "offer_due_holds_at_most": OFFER_DUE_HOLDS_AT_MOST,
        "offer_worker_enabled": bool(
            settings.intro_offer_email_worker_enabled if enabled is None else enabled
        ),
    }


async def _list_candidate_rows(
    cur: Any,
    *,
    now: datetime,
    limit: int,
) -> list[dict[str, Any]]:
    # Only rows that can still send something: active (not revoked, consumed
    # or expired — the state column and its timestamps carry the tombstone
    # from the backfill act), window open at `now`, learner account active,
    # ownership suppression released. Suppression and state are re-checked at
    # the send moment by the composition; filtering here as well keeps the
    # queue free of deliveries that would only fail there.
    await cur.execute(
        """
        select e.id::text as eligibility_id,
               e.user_id::text as user_id,
               e.eligibility_started_at,
               e.eligibility_ends_at,
               e.completion_basis->>'milestone_id' as milestone_id
          from app.intro_completion_special_offer_eligibilities as e
          join app.courses as c
            on c.id = e.intro_course_id
          join app.auth_subjects as a
            on a.user_id = e.user_id
           and coalesce(to_jsonb(a) ->> 'deletion_state', 'active') = 'active'
         where {CANDIDATE_CONDITIONS}
         order by e.eligibility_ends_at asc, e.id asc
         limit %(limit)s
        """.replace("{CANDIDATE_CONDITIONS}", _CANDIDATE_CONDITIONS_SQL),
        {
            "now": now,
            "limit": limit,
            "window_anchor": WINDOW_ANCHOR_LEARNER_OPEN,
        },
    )
    return [dict(row) for row in await cur.fetchall()]


async def run_once(
    *,
    now: datetime | None = None,
    batch_size: int | None = None,
) -> int:
    """Evaluate one bounded batch. Returns the number of notifications created.

    Fail-closed per row: one that cannot be evaluated is logged and skipped,
    and remains selectable for the next cycle.
    """
    current_time = now or datetime.now(timezone.utc)
    limit = max(1, int(batch_size or settings.intro_offer_email_worker_batch_size))
    created = 0

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            rows = await _list_candidate_rows(
                cur,
                now=current_time,
                limit=limit,
            )

        for row in rows:
            eligibility_id = str(row["eligibility_id"])
            try:
                milestone_id = str(row.get("milestone_id") or "").strip()
                if not milestone_id:
                    # A milestone-less row cannot carry the per-milestone
                    # dedup identity; skipping silently would hide it.
                    logger.warning(
                        "intro_offer_email_row_without_milestone",
                        extra={
                            "intro_offer_email": {
                                "event_type": "schedule_item_skipped",
                                "eligibility_id": eligibility_id,
                                "reason": "completion_basis_missing_milestone_id",
                            }
                        },
                    )
                    continue
                occasion = due_occasion(
                    now=current_time,
                    eligibility_started_at=row["eligibility_started_at"],
                    eligibility_ends_at=row["eligibility_ends_at"],
                )
                if occasion is None:
                    continue
                result = await notification_service.create_notification(
                    str(row["user_id"]),
                    NOTIFICATION_TYPE,
                    {
                        "eligibility_id": eligibility_id,
                        "occasion": occasion,
                    },
                    _dedup_key(
                        milestone_id=milestone_id,
                        occasion=occasion,
                        learner_id=str(row["user_id"]),
                    ),
                    conn=conn,
                )
                if result.created:
                    created += 1
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception(
                    "intro_offer_email_schedule_failed",
                    extra={
                        "intro_offer_email": {
                            "event_type": "schedule_item_failed",
                            "eligibility_id": eligibility_id,
                            "retried_on_next_cycle": True,
                        }
                    },
                )
                continue

        await conn.commit()

    logger.info(
        "INTRO_OFFER_EMAIL_WORKER_RUN_SUMMARY",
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
            logger.exception("intro_offer_email_cycle_failed")
        await asyncio.sleep(poll_interval_seconds)


async def start_worker(
    *,
    enabled: bool | None = None,
    poll_interval_seconds: int | None = None,
    batch_size: int | None = None,
) -> None:
    global _worker_task
    is_enabled = (
        settings.intro_offer_email_worker_enabled if enabled is None else enabled
    )
    if not is_enabled:
        logger.info(
            "intro_offer_email_worker_disabled",
            extra={
                "intro_offer_email": {
                    "event_type": "worker_not_started",
                    "result": "disabled",
                    # Said out loud at boot: while this is off, learners are
                    # not emailed about the offer window that concerns them.
                    "email_objective_unmet": True,
                }
            },
        )
        return
    if _worker_task is not None and not _worker_task.done():
        return
    interval = int(
        poll_interval_seconds
        or settings.intro_offer_email_worker_interval_seconds
    )
    size = int(batch_size or settings.intro_offer_email_worker_batch_size)
    _worker_task = asyncio.create_task(
        _poll_loop(poll_interval_seconds=interval, batch_size=size)
    )
    logger.info(
        "intro_offer_email_worker_started",
        extra={
            "intro_offer_email": {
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
        logger.exception("intro_offer_email_worker_stop_failed")


__all__ = [
    "DEFAULT_BATCH_SIZE",
    "DEFAULT_POLL_INTERVAL_SECONDS",
    "NOTIFICATION_TYPE",
    "OFFER_DUE_HOLDS_AT_MOST",
    "OFFER_LETTER_DUE_SQL",
    "TWO_DAYS_LEFT_OCCASION",
    "TWO_DAYS_LEFT_THRESHOLD",
    "WINDOW_OPENED_OCCASION",
    "due_occasion",
    "offer_letter_due_params",
    "run_once",
    "start_worker",
    "stop_worker",
]
