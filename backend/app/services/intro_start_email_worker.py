
from __future__ import annotations

import asyncio
import logging
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any

from psycopg.rows import dict_row

from ..config import settings
from ..db import pool
from . import notification_service
from .intro_email_common import (
    ELIGIBLE_USERS_SQL,
    INTRO_LETTER_EXPIRED_EVENT,
    INTRO_LETTER_POSTPONED_EVENT,
    HeldLetters,
    claim_intro_letter_turn,
    eligible_users_params,
    experiment_arm,
    intro_letter_turn_params,
    intro_letter_turn_sql,
    within_send_window,
)

logger = logging.getLogger(__name__)

NOTIFICATION_TYPE = "intro_start_email"

DAY_1, DAY_4, CATCH_UP = "day_1", "day_4", "catch_up"

# The decided time rules, read by the scheduler's SQL (bound as parameters)
# and by the composition alike.
DAY_1_AFTER = timedelta(hours=24)
DAY_4_AFTER = timedelta(hours=96)
FLOW_ENDS_AFTER = timedelta(days=7)

# The catch-up round closes this long after its first row. At 60 rows an hour
# in the daytime it needs about three hours; the rest is room for a worker
# that was down or a brake that was pulled and released.
CATCH_UP_ROUND_CLOSES_AFTER = timedelta(days=7)

EXPERIMENT_SALT = "intro_start_email:v1:"
# The catch-up round's order: a hash with a salt of its own, so the round's
# order and the control group are independent.
CATCH_UP_ORDER_SALT = "intro_start_email:order:"

DEFAULT_POLL_INTERVAL_SECONDS = 300
DEFAULT_BATCH_SIZE = 50
DEFAULT_CATCH_UP_BATCH_SIZE = 5

# The membership's source -> the letter's wording family.
_VARIANT_BY_SOURCE: dict[str, str] = {
    "free": "nyfiken",
    "purchase": "medlem",
    "invitation": "inbjuden",
    "teacher_manual_grant": "inbjuden",
    "coupon": "inbjuden",
    "referral": "inbjuden",
}

_worker_task: asyncio.Task[None] | None = None

# What this scheduler remembers between its cycles, for the log only.
_held = HeldLetters()

# F. She has opened an intro lesson: a first opening, a manual completion or a
# continue-learning pointer in any intro course, read through the lesson's own
# course. Automatic completions are not openings: they were written for
# learners who never opened. `{USER}` is the account's id expression; the
# scheduler and the composition read this one definition.
STARTED_INTRO_SQL = """
exists (
  select 1
    from app.lesson_first_opens as f
    join app.lessons as l on l.id = f.lesson_id
    join app.courses as c on c.id = l.course_id
   where f.user_id = {USER} and c.required_enrollment_source = 'intro'
  union all
  select 1
    from app.lesson_completions as lc
    join app.lessons as l on l.id = lc.lesson_id
    join app.courses as c on c.id = l.course_id
   where lc.user_id = {USER} and lc.completion_source = 'manual'
     and c.required_enrollment_source = 'intro'
  union all
  select 1
    from app.learner_continue_learning_state as st
    join app.lessons as l on l.id = st.lesson_id
    join app.courses as c on c.id = l.course_id
   where st.user_id = {USER} and c.required_enrollment_source = 'intro')
"""

NAMEABLE_COURSE_SQL = """
ce.source = 'intro'
and c.required_enrollment_source = 'intro'
and c.visibility = 'public'
and c.content_ready
and c.slug is not null
and not exists (select 1
                  from app.intro_enrollment_end_state(ce.user_id, ce.course_id) as es
                 where es.ended_at is not null)
"""

# The start letter's audience, one row per account. Parameters: those of
# `intro_email_common.eligible_users_params`.
INTRO_START_ELIGIBLE_SQL = (
    """
select eu.user_id, eu.membership_source, eu.membership_started_at
  from ({ELIGIBLE_USERS_SQL}) as eu
 where not {STARTED_INTRO}
   and exists (select 1
                 from app.course_enrollments as ce
                 join app.courses as c on c.id = ce.course_id
                where ce.user_id = eu.user_id
                  and {NAMEABLE_COURSE})
"""
    .replace("{ELIGIBLE_USERS_SQL}", ELIGIBLE_USERS_SQL)
    .replace("{STARTED_INTRO}", STARTED_INTRO_SQL.replace("{USER}", "eu.user_id"))
    .replace("{NAMEABLE_COURSE}", NAMEABLE_COURSE_SQL)
)

# D. The flow: day 1 from 24 up to 96 hours after the anchor, day 4 from 96
# hours up to seven days. The dedup check names the occasion due now, so the
# selection moves on once a row exists. Whoever has had a catch-up row is
# never taken, whatever her anchor says now. Each row carries her turn
# (`held_by`), and held rows come last so they never crowd out the others.
_FLOW_CANDIDATES_SQL = """
with eligible as ({INTRO_START_ELIGIBLE_SQL})
select e.user_id::text as user_id, e.membership_source, e.membership_started_at,
       turn.held_by, turn.held_by_notification_id
  from eligible as e
 cross join lateral ({TURN}) as turn
 where e.membership_started_at <= %(now)s::timestamptz - %(day_1_after)s::interval
   and e.membership_started_at >  %(now)s::timestamptz - %(flow_ends_after)s::interval
   and not exists (select 1 from app.notifications as n
                    where n.dedup_key = 'intro_start_email:'
                          || case when e.membership_started_at
                                       <= %(now)s::timestamptz - %(day_4_after)s::interval
                                  then 'day_4' else 'day_1' end
                          || ':' || e.user_id::text)
   and not exists (select 1 from app.notifications as n
                    where n.dedup_key = 'intro_start_email:catch_up:' || e.user_id::text)
 order by (turn.held_by is not null), e.membership_started_at asc, e.user_id asc
 limit %(limit)s
""".replace("{INTRO_START_ELIGIBLE_SQL}", INTRO_START_ELIGIBLE_SQL).replace(
    "{TURN}", intro_letter_turn_sql("e.user_id")
)

# E. The catch-up round. Its boundary is the creation of its first row, of any
# arm, and it ends by itself: whoever passes seven days later never joins, it
# closes seven days after its first row, and whoever has had any intro start
# letter — day 1, day 4 or a control row — is never taken.
_CATCH_UP_CANDIDATES_SQL = """
with eligible as ({INTRO_START_ELIGIBLE_SQL}),
catch_up_round as (
  select coalesce(min(n.created_at), %(now)s::timestamptz) as started_at
    from app.notifications as n
   where n.type = 'intro_start_email'
     and n.payload_json ->> 'occasion' = 'catch_up'
)
select e.user_id::text as user_id, e.membership_source, e.membership_started_at,
       turn.held_by, turn.held_by_notification_id
  from eligible as e
 cross join catch_up_round as r
 cross join lateral ({TURN}) as turn
 where e.membership_started_at <= r.started_at - %(flow_ends_after)s::interval
   and %(now)s::timestamptz < r.started_at + %(round_closes_after)s::interval
   and not exists (select 1 from app.notifications as n
                    where n.user_id = e.user_id and n.type = 'intro_start_email')
 order by (turn.held_by is not null),
          substr(encode(sha256(convert_to(%(order_salt)s::text || e.user_id::text, 'UTF8')),
                        'hex'), 1, 8),
          e.user_id
 limit %(limit)s
""".replace("{INTRO_START_ELIGIBLE_SQL}", INTRO_START_ELIGIBLE_SQL).replace(
    "{TURN}", intro_letter_turn_sql("e.user_id")
)

# The flow's letters that went stale without being created: `day_1` whose 96
# hours, or `day_4` whose seven days, ran out in (`%(expired_from)s`,
# `%(expired_to)s`] while she was still in the letter's audience and had no
# row for the occasion (nor a catch-up row). For the expiry log only.
_EXPIRED_FLOW_SQL = """
with eligible as ({INTRO_START_ELIGIBLE_SQL})
select e.user_id::text as user_id, occ.occasion
  from eligible as e
 cross join lateral (
   values ('day_1', e.membership_started_at + %(day_4_after)s::interval),
          ('day_4', e.membership_started_at + %(flow_ends_after)s::interval)
 ) as occ (occasion, closes_at)
 where occ.closes_at >  %(expired_from)s::timestamptz
   and occ.closes_at <= %(expired_to)s::timestamptz
   and not exists (select 1 from app.notifications as n
                    where n.dedup_key = 'intro_start_email:' || occ.occasion
                                        || ':' || e.user_id::text)
   and not exists (select 1 from app.notifications as n
                    where n.dedup_key = 'intro_start_email:catch_up:' || e.user_id::text)
 order by e.user_id, occ.occasion
""".replace("{INTRO_START_ELIGIBLE_SQL}", INTRO_START_ELIGIBLE_SQL)


def due_occasion(*, now: datetime, membership_started_at: datetime) -> str | None:
    """The flow occasion due at `now`, or None. The windows are disjoint:
    [start + 24 h, start + 96 h) is day 1, [start + 96 h, start + 7 d) day 4."""
    age = now - membership_started_at
    if DAY_1_AFTER <= age < DAY_4_AFTER:
        return DAY_1
    if DAY_4_AFTER <= age < FLOW_ENDS_AFTER:
        return DAY_4
    return None


def _log_postponed(
    *,
    user_id: str,
    occasion: str,
    reason: str,
    held_by_notification_id: str | None,
    now: datetime,
) -> bool:
    """Hold the letter, and log it when the hold is news. Ids and the reason
    only; the next cycle decides again, under the flow's own windows. True
    when it was logged."""
    if not _held.hold(
        [dedup_key(occasion=occasion, user_id=user_id)], reason=reason, now=now
    ):
        return False
    logger.info(
        INTRO_LETTER_POSTPONED_EVENT,
        extra={
            "intro_start_email": {
                "event_type": "letter_postponed",
                "user_id": user_id,
                "occasion": occasion,
                "reason": reason,
                "held_by_notification_id": held_by_notification_id,
            }
        },
    )
    return True


def _log_expired(*, user_id: str, occasion: str) -> None:
    """A held letter that went stale: logged once, with the reason it was
    last held for (None when this process never held it)."""
    key = dedup_key(occasion=occasion, user_id=user_id)
    logger.info(
        INTRO_LETTER_EXPIRED_EVENT,
        extra={
            "intro_start_email": {
                "event_type": "letter_expired",
                "user_id": user_id,
                "occasion": occasion,
                "last_reason": _held.last_reason(key),
            }
        },
    )
    _held.release([key])


def variant_for_source(source: str) -> str:
    """The wording family for a membership source. An unknown source raises:
    a new source gets no letter until it is given a family here."""
    try:
        return _VARIANT_BY_SOURCE[str(source or "").strip()]
    except KeyError as exc:
        raise ValueError(f"no intro start email variant for source: {source}") from exc


def dedup_key(*, occasion: str, user_id: str) -> str:
    return f"intro_start_email:{occasion}:{user_id}"


def _query_params(*, now: datetime, limit: int) -> dict[str, Any]:
    return eligible_users_params(now) | intro_letter_turn_params(now) | {
        "limit": limit,
        "day_1_after": DAY_1_AFTER,
        "day_4_after": DAY_4_AFTER,
        "flow_ends_after": FLOW_ENDS_AFTER,
        "round_closes_after": CATCH_UP_ROUND_CLOSES_AFTER,
        "order_salt": CATCH_UP_ORDER_SALT,
    }


async def _list_flow_candidates(
    cur: Any,
    *,
    now: datetime,
    limit: int,
) -> list[dict[str, Any]]:
    await cur.execute(_FLOW_CANDIDATES_SQL, _query_params(now=now, limit=limit))
    return [dict(row) for row in await cur.fetchall()]


async def _list_catch_up_candidates(
    cur: Any,
    *,
    now: datetime,
    limit: int,
) -> list[dict[str, Any]]:
    await cur.execute(_CATCH_UP_CANDIDATES_SQL, _query_params(now=now, limit=limit))
    return [dict(row) for row in await cur.fetchall()]


async def run_once(
    *,
    now: datetime | None = None,
    batch_size: int | None = None,
    catch_up_enabled: bool | None = None,
    catch_up_batch_size: int | None = None,
) -> int:
    """Evaluate one bounded batch of the flow and, if enabled, one of the
    catch-up round. Returns the number of notifications created. A letter
    whose learner's turn is held is logged and not created.

    Outside the send window nothing is read and nothing is created. Fail-closed
    per row: one that cannot be scheduled is logged and skipped, and remains
    selectable for the next cycle.
    """
    current_time = now or datetime.now(timezone.utc)
    activation_time = settings.intro_start_email_not_before
    if activation_time is not None and current_time < activation_time:
        logger.info(
            "INTRO_START_EMAIL_WORKER_RUN_SUMMARY",
            extra={
                "created_flow": 0,
                "created_catch_up": 0,
                "waiting_for_activation": True,
                "activation_time": activation_time.isoformat(),
            },
        )
        return 0
    round_enabled = (
        settings.intro_start_email_catch_up_enabled
        if catch_up_enabled is None
        else catch_up_enabled
    )
    if not within_send_window(current_time):
        logger.info(
            "INTRO_START_EMAIL_WORKER_RUN_SUMMARY",
            extra={
                "created_flow": 0,
                "created_catch_up": 0,
                "catch_up_enabled": round_enabled,
                "outside_send_window": True,
            },
        )
        return 0
    limit = max(1, int(batch_size or settings.intro_start_email_worker_batch_size))
    round_limit = max(
        1,
        int(catch_up_batch_size or settings.intro_start_email_catch_up_batch_size),
    )
    expiry_window = _held.expiry_window(
        current_time,
        first_lookback=timedelta(
            seconds=int(settings.intro_start_email_worker_interval_seconds)
        ),
    )
    created = {DAY_1: 0, DAY_4: 0, CATCH_UP: 0}
    postponed: Counter[str] = Counter()
    newly_postponed: Counter[str] = Counter()
    expired_letters = 0

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            flow_rows = await _list_flow_candidates(cur, now=current_time, limit=limit)
            round_rows = (
                await _list_catch_up_candidates(cur, now=current_time, limit=round_limit)
                if round_enabled
                else []
            )
            expired_rows: list[dict[str, Any]] = []
            if expiry_window is not None:
                await cur.execute(
                    _EXPIRED_FLOW_SQL,
                    _query_params(now=current_time, limit=limit)
                    | {
                        "expired_from": expiry_window[0],
                        "expired_to": expiry_window[1],
                    },
                )
                expired_rows = [dict(row) for row in await cur.fetchall()]

        for row in expired_rows:
            _log_expired(user_id=str(row["user_id"]), occasion=str(row["occasion"]))
            expired_letters += 1

        candidates: list[tuple[str, dict[str, Any]]] = []
        for row in flow_rows:
            occasion = due_occasion(
                now=current_time,
                membership_started_at=row["membership_started_at"],
            )
            if occasion is not None:
                candidates.append((occasion, row))
        candidates.extend((CATCH_UP, row) for row in round_rows)

        for occasion, row in candidates:
            user_id = str(row["user_id"])
            if row.get("held_by") is not None:
                postponed[str(row["held_by"])] += 1
                if _log_postponed(
                    user_id=user_id,
                    occasion=occasion,
                    reason=str(row["held_by"]),
                    held_by_notification_id=row.get("held_by_notification_id"),
                    now=current_time,
                ):
                    newly_postponed[str(row["held_by"])] += 1
                continue
            try:
                variant = variant_for_source(str(row["membership_source"]))
                arm = experiment_arm(
                    user_id=user_id,
                    salt=EXPERIMENT_SALT,
                    control_percent=settings.intro_start_email_control_percent,
                )
                result = None
                async with conn.transaction():
                    held_by, held_by_notification_id = await claim_intro_letter_turn(
                        conn,
                        user_id=user_id,
                        now=current_time,
                    )
                    if held_by is None:
                        result = await notification_service.create_notification(
                            user_id,
                            NOTIFICATION_TYPE,
                            {"occasion": occasion, "variant": variant, "arm": arm},
                            dedup_key(occasion=occasion, user_id=user_id),
                            conn=conn,
                        )
                if held_by is not None:
                    postponed[held_by] += 1
                    if _log_postponed(
                        user_id=user_id,
                        occasion=occasion,
                        reason=held_by,
                        held_by_notification_id=held_by_notification_id,
                        now=current_time,
                    ):
                        newly_postponed[held_by] += 1
                    continue
                _held.release([dedup_key(occasion=occasion, user_id=user_id)])
                if result is not None and result.created:
                    created[occasion] += 1
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception(
                    "intro_start_email_schedule_failed",
                    extra={
                        "intro_start_email": {
                            "event_type": "schedule_item_failed",
                            "user_id": user_id,
                            "occasion": occasion,
                            "retried_on_next_cycle": True,
                        }
                    },
                )
                continue

        await conn.commit()

    created_flow = created[DAY_1] + created[DAY_4]
    logger.info(
        "INTRO_START_EMAIL_WORKER_RUN_SUMMARY",
        extra={
            "created_flow": created_flow,
            "created_catch_up": created[CATCH_UP],
            "catch_up_enabled": round_enabled,
            "expired_letters": expired_letters,
            **{f"postponed_{reason}": count for reason, count in sorted(postponed.items())},
            **{
                f"newly_postponed_{reason}": count
                for reason, count in sorted(newly_postponed.items())
            },
        },
    )
    return created_flow + created[CATCH_UP]


async def _poll_loop(
    *,
    poll_interval_seconds: int,
    batch_size: int,
    catch_up_enabled: bool,
    catch_up_batch_size: int,
) -> None:
    while True:
        try:
            await run_once(
                batch_size=batch_size,
                catch_up_enabled=catch_up_enabled,
                catch_up_batch_size=catch_up_batch_size,
            )
        except asyncio.CancelledError:
            raise
        except Exception:
            # A failed cycle never stops the loop: the next cycle retries, and
            # dedup keeps a retried occasion from sending twice.
            logger.exception("intro_start_email_cycle_failed")
        await asyncio.sleep(poll_interval_seconds)


async def start_worker(
    *,
    enabled: bool | None = None,
    catch_up_enabled: bool | None = None,
    poll_interval_seconds: int | None = None,
    batch_size: int | None = None,
    catch_up_batch_size: int | None = None,
) -> None:
    global _worker_task
    is_enabled = (
        settings.intro_start_email_worker_enabled if enabled is None else enabled
    )
    round_enabled = (
        settings.intro_start_email_catch_up_enabled
        if catch_up_enabled is None
        else catch_up_enabled
    )
    if not is_enabled:
        logger.info(
            "intro_start_email_worker_disabled",
            extra={
                "intro_start_email": {
                    "event_type": "worker_not_started",
                    "result": "disabled",
                    # Said out loud at boot: while this is off, new members
                    # are not emailed about the intro courses in their account.
                    "email_objective_unmet": True,
                }
            },
        )
        if round_enabled:
            logger.warning(
                "intro_start_email_catch_up_ignored_worker_disabled",
                extra={
                    "intro_start_email": {
                        "event_type": "catch_up_not_started",
                        "result": "ignored_worker_disabled",
                    }
                },
            )
        return
    if _worker_task is not None and not _worker_task.done():
        return
    interval = int(
        poll_interval_seconds or settings.intro_start_email_worker_interval_seconds
    )
    size = int(batch_size or settings.intro_start_email_worker_batch_size)
    round_size = int(
        catch_up_batch_size or settings.intro_start_email_catch_up_batch_size
    )
    _worker_task = asyncio.create_task(
        _poll_loop(
            poll_interval_seconds=interval,
            batch_size=size,
            catch_up_enabled=bool(round_enabled),
            catch_up_batch_size=round_size,
        )
    )
    logger.info(
        "intro_start_email_worker_started",
        extra={
            "intro_start_email": {
                "event_type": "worker_started",
                "poll_interval_seconds": interval,
                "batch_size": size,
                "catch_up_enabled": bool(round_enabled),
                "catch_up_batch_size": round_size,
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
        logger.exception("intro_start_email_worker_stop_failed")


__all__ = [
    "CATCH_UP",
    "CATCH_UP_ORDER_SALT",
    "CATCH_UP_ROUND_CLOSES_AFTER",
    "DAY_1",
    "DAY_1_AFTER",
    "DAY_4",
    "DAY_4_AFTER",
    "DEFAULT_BATCH_SIZE",
    "DEFAULT_CATCH_UP_BATCH_SIZE",
    "DEFAULT_POLL_INTERVAL_SECONDS",
    "EXPERIMENT_SALT",
    "FLOW_ENDS_AFTER",
    "INTRO_START_ELIGIBLE_SQL",
    "NAMEABLE_COURSE_SQL",
    "NOTIFICATION_TYPE",
    "STARTED_INTRO_SQL",
    "dedup_key",
    "due_occasion",
    "run_once",
    "start_worker",
    "stop_worker",
    "variant_for_source",
]
