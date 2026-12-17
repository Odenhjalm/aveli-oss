
from __future__ import annotations

import asyncio
import logging
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Sequence

from psycopg.rows import dict_row

from ..config import settings
from ..db import pool
from . import notification_service
from .intro_email_common import (
    ARM_SEND,
    DRIP_GRANT_SOURCES,
    ELIGIBLE_USERS_SQL,
    INTRO_LETTER_EXPIRED_EVENT,
    INTRO_LETTER_GAP,
    INTRO_LETTER_GAP_REASON,
    INTRO_LETTER_POSTPONED_EVENT,
    LETTER_GATHER_WINDOW,
    HeldLetters,
    claim_intro_letter_turn,
    eligible_users_params,
    experiment_arm,
    intro_letter_turn_params,
    intro_letter_turn_sql,
    letter_reached_sql,
    recent_intro_letter_sql,
    within_send_window,
)
from .notification_contracts import INTRO_LESSON_EMAIL_GROUP_MAX_ITEMS

logger = logging.getLogger(__name__)

NOTIFICATION_TYPE = "intro_lesson_email"

UNLOCKED_OCCASION, REMINDER_OCCASION = "unlocked", "reminder"
CATCH_UP_OCCASION = "catch_up"

# The decided time rules, read by the scheduler and the composition alike.
UNLOCKED_FRESHNESS = timedelta(hours=48)
REMINDER_AFTER = timedelta(days=3)
REMINDER_LATEST = timedelta(days=5)
# The shared gap between intro letters, of any of the three types.
LEARNER_GAP = INTRO_LETTER_GAP
CATCH_UP_ROUND_CLOSES_AFTER = timedelta(days=7)
GATHER_WINDOW = LETTER_GATHER_WINDOW
GATHERING_REASON = "intro_letter_gathering"
# The most courses one letter covers (the payload contract's bound). A new
# member has about three.
MAX_GROUP_ITEMS = INTRO_LESSON_EMAIL_GROUP_MAX_ITEMS

EXPERIMENT_SALT = "intro_lesson_email:v1:"

DEFAULT_POLL_INTERVAL_SECONDS = 300
DEFAULT_BATCH_SIZE = 50
DEFAULT_CATCH_UP_BATCH_SIZE = 5

_worker_task: asyncio.Task[None] | None = None

# What this scheduler remembers between its cycles, for the log only.
_held = HeldLetters()


def drip_grant_grace() -> timedelta:
    """How long after its due moment a lesson not yet granted is still awaited:
    two drip-worker intervals, the drip worker's own staleness bound
    (`course_drip_worker.heartbeat_stale_after_seconds`). A lesson overdue
    for longer is drip debt, and nothing waits for it."""
    return timedelta(seconds=2 * int(settings.course_drip_worker_interval_seconds))


def _fill(sql: str, **values: str) -> str:
    for name, value in values.items():
        sql = sql.replace("{" + name + "}", value)
    return sql


# She had started the course `{COURSE}` before `{BEFORE}`: a first opening or a
# manual completion.
_STARTED_BEFORE_SQL = """
(exists (select 1 from app.lesson_first_opens as f
          where f.user_id = {USER} and f.course_id = {COURSE}
            and f.first_opened_at < {BEFORE})
 or exists (select 1 from app.lesson_completions as lc
             where lc.user_id = {USER} and lc.course_id = {COURSE}
               and lc.completion_source = 'manual' and lc.completed_at < {BEFORE}))
"""

_COURSE_ENDED_SQL = """
exists (select 1 from app.intro_enrollment_end_state({USER}, {COURSE}) as es
         where es.ended_at is not null)
"""

_SILENCED_SQL = """
exists (
  select 1
    from (select max(n.created_at) as last_letter_at
            from app.notifications as n
           where n.user_id = {USER} and n.type = 'intro_lesson_email'
             and n.payload_json ->> 'enrollment_id' = {ENROLLMENT}::text
             and n.payload_json ->> 'occasion' in ('unlocked', 'catch_up')
             and {REACHED_N}) as prev
   where prev.last_letter_at is not null
     and not exists (select 1 from app.lesson_first_opens as f
                      where f.user_id = {USER} and f.course_id = {COURSE}
                        and f.first_opened_at > prev.last_letter_at)
     and not exists (select 1 from app.learner_continue_learning_state as st
                      where st.user_id = {USER} and st.course_id = {COURSE}
                        and st.last_opened_at > prev.last_letter_at))
""".replace("{REACHED_N}", letter_reached_sql("n"))

# The learners of a candidate set, each with her turn: `held_by` is null when
# her letter may be created now. The batch limit counts learners, never rows,
# so a letter is never split, and held learners come last so they never crowd
# out the others. `first_at` is the earliest `{ORDER_AT}` of her candidates:
# the moment the gathering window is counted from.
_PICK_LEARNERS_SQL = """
learners as (
  select cand.user_id,
         min(cand.{ORDER_AT}) as first_at
    from candidates as cand
   group by cand.user_id
),
turns as (
  select l.user_id, l.first_at, t.held_by, t.held_by_notification_id
    from learners as l
   cross join lateral ({TURN}) as t
),
picked as (
  select tu.user_id, tu.first_at, tu.held_by, tu.held_by_notification_id
    from turns as tu
   order by (tu.held_by is not null), tu.first_at, tu.user_id
   limit %(limit)s
)
select cand.enrollment_id::text as enrollment_id, cand.user_id::text as user_id,
       cand.event_lesson_id::text as event_lesson_id,
       p.first_at, p.held_by, p.held_by_notification_id
  from candidates as cand
  join picked as p on p.user_id = cand.user_id
 order by (p.held_by is not null), p.first_at, p.user_id,
          cand.enrolled_at, cand.course_created_at, cand.course_id
""".replace("{TURN}", intro_letter_turn_sql("l.user_id"))

# A. Due `unlocked` letters, one row per course. The unlock lies in
# (`%(unlocked_from)s`, `%(unlocked_to)s`]: the last 48 hours for the
# selection, and the stretch that just went stale for the expiry log. The
# intervals are the constants above, bound as parameters, so the SQL and the
# composition read one definition.
_UNLOCKED_CANDIDATES_CTE = _fill(
    """
with newest as (
  select ce.id as enrollment_id, ce.user_id, ce.course_id,
         ce.granted_at as enrolled_at, c.created_at as course_created_at,
         g.lesson_id as event_lesson_id, g.granted_at as unlocked_at
    from app.course_enrollments as ce
    join app.courses as c
      on c.id = ce.course_id
     and c.required_enrollment_source = 'intro'
     and c.visibility = 'public'
    cross join lateral (
      select ela.lesson_id, ela.granted_at
        from app.enrollment_lesson_access as ela
        join app.lessons as l on l.id = ela.lesson_id and l.retired = false
       where ela.user_id = ce.user_id and ela.course_id = ce.course_id
         and ela.grant_source = any(%(drip_sources)s::text[])
       order by ela.granted_at desc, l.position desc
       limit 1
    ) as g
   where ce.source = 'intro'
     and g.granted_at >  %(unlocked_from)s::timestamptz
     and g.granted_at <= %(unlocked_to)s::timestamptz
),
candidates as (
select nw.*
  from newest as nw
  join ({ELIGIBLE_USERS_SQL}) as eu on eu.user_id = nw.user_id
 where not {ENDED}
   -- she had started the course before the unlock
   and {STARTED}
   -- and has not been in the course since
   and not exists (select 1 from app.lesson_first_opens as f
                    where f.user_id = nw.user_id and f.course_id = nw.course_id
                      and f.first_opened_at >= nw.unlocked_at)
   and not exists (select 1 from app.learner_continue_learning_state as st
                    where st.user_id = nw.user_id and st.course_id = nw.course_id
                      and st.last_opened_at >= nw.unlocked_at)
   -- dedup: a grouped letter's rows carry the same keys, one per course
   and not exists (select 1 from app.notifications as n
                    where n.dedup_key = 'intro_lesson_email:' || nw.enrollment_id::text
                                        || ':' || nw.event_lesson_id::text || ':unlocked')
   -- silence after an unanswered letter
   and not {SILENCED}
)""",
    ELIGIBLE_USERS_SQL=ELIGIBLE_USERS_SQL,
    ENDED=_fill(_COURSE_ENDED_SQL, USER="nw.user_id", COURSE="nw.course_id"),
    STARTED=_fill(
        _STARTED_BEFORE_SQL, USER="nw.user_id", COURSE="nw.course_id", BEFORE="nw.unlocked_at"
    ),
    SILENCED=_fill(
        _SILENCED_SQL, USER="nw.user_id", COURSE="nw.course_id", ENROLLMENT="nw.enrollment_id"
    ),
)

_UNLOCKED_CANDIDATES_SQL = (
    _UNLOCKED_CANDIDATES_CTE
    + ",\n"
    + _fill(_PICK_LEARNERS_SQL, ORDER_AT="unlocked_at")
)

_EXPIRED_UNLOCKED_SQL = (
    _UNLOCKED_CANDIDATES_CTE
    + """
select cand.enrollment_id::text as enrollment_id, cand.user_id::text as user_id,
       cand.event_lesson_id::text as event_lesson_id
  from candidates as cand
 order by cand.user_id, cand.enrolled_at, cand.course_id
"""
)

# The gathering for `unlocked`: the earliest moment another intro course of
# the learner `%(user_id)s`, not among `%(enrollment_ids)s`, will unlock a
# lesson she would get a letter about — started, not silenced, not ended, its
# next lesson due by the drip's own schedule (`app.enrollment_lesson_due_at`)
# and not yet granted — within `%(gather_window)s` of `%(first_at)s`, and not
# overdue by more than the drip worker's grace. Null when there is none.
_UNLOCK_AHEAD_SQL = _fill(
    """
select min(nxt.due_at) as due_at
  from app.course_enrollments as ce
  join app.courses as c
    on c.id = ce.course_id
   and c.required_enrollment_source = 'intro'
   and c.visibility = 'public'
 cross join lateral (
   select min(due.due_at) as due_at
     from app.lessons as l
    cross join lateral (
      select app.enrollment_lesson_due_at(ce.id, l.id) as due_at
    ) as due
    where l.course_id = ce.course_id
      and l.retired = false
      and not exists (select 1 from app.enrollment_lesson_access as ela
                       where ela.user_id = ce.user_id and ela.lesson_id = l.id)
      and due.due_at >  %(now)s::timestamptz - %(drip_grace)s::interval
      and due.due_at <= %(first_at)s::timestamptz + %(gather_window)s::interval
 ) as nxt
 where ce.user_id = %(user_id)s::uuid
   and ce.source = 'intro'
   and not (ce.id = any(%(enrollment_ids)s::uuid[]))
   and nxt.due_at is not null
   and not {ENDED}
   and {STARTED}
   and not {SILENCED}
""",
    ENDED=_fill(_COURSE_ENDED_SQL, USER="ce.user_id", COURSE="ce.course_id"),
    STARTED=_fill(
        _STARTED_BEFORE_SQL,
        USER="ce.user_id",
        COURSE="ce.course_id",
        BEFORE="%(now)s::timestamptz",
    ),
    SILENCED=_fill(_SILENCED_SQL, USER="ce.user_id", COURSE="ce.course_id", ENROLLMENT="ce.id"),
)

# B. Reminders: a SENT `unlocked` letter — the row's own, or the grouped
# letter's that covered it — while she has not been in the course since the
# unlock, no newer lesson has unlocked and the course has not ended.
# `{ELIGIBLE_JOIN}` and `{SENT_WINDOW}` make it the selection (sent three to
# five days ago), the expiry log (the letters whose five days just ran out) or
# the gathering (a letter whose reminder comes due within the window).
_REMINDER_ROWS_SQL = _fill(
    """
select ce.id as enrollment_id, ce.user_id, ce.course_id,
       ce.granted_at as enrolled_at, c.created_at as course_created_at,
       (n.payload_json ->> 'lesson_id')::uuid as event_lesson_id,
       d.last_attempt_at as sent_at
  from app.notifications as n
  join app.notification_deliveries as d
    on d.notification_id = coalesce((n.payload_json ->> 'grouped_into')::uuid, n.id)
   and d.channel = 'email' and d.status = 'sent'
  join app.course_enrollments as ce
    on ce.id = (n.payload_json ->> 'enrollment_id')::uuid and ce.user_id = n.user_id
  join app.courses as c on c.id = ce.course_id
  {ELIGIBLE_JOIN}
  join app.enrollment_lesson_access as ev
    on ev.user_id = n.user_id and ev.lesson_id = (n.payload_json ->> 'lesson_id')::uuid
 where n.type = 'intro_lesson_email'
   and n.payload_json ->> 'occasion' = 'unlocked'
   and d.last_attempt_at >  %(sent_after)s::timestamptz
   and d.last_attempt_at <= %(sent_before)s::timestamptz
   {SENT_WINDOW}
   and not {ENDED}
   and not exists (select 1 from app.enrollment_lesson_access as x
                     join app.lessons as l on l.id = x.lesson_id and l.retired = false
                    where x.user_id = ce.user_id and x.course_id = ce.course_id
                      and x.grant_source = any(%(drip_sources)s::text[])
                      and x.granted_at > ev.granted_at)
   -- not in the course since the unlock: a course the letter left out because
   -- she had already been in it is never reminded about
   and not exists (select 1 from app.lesson_first_opens as f
                    where f.user_id = ce.user_id and f.course_id = ce.course_id
                      and f.first_opened_at >= ev.granted_at)
   and not exists (select 1 from app.learner_continue_learning_state as st
                    where st.user_id = ce.user_id and st.course_id = ce.course_id
                      and st.last_opened_at >= ev.granted_at)
   and not exists (select 1 from app.notifications as r
                    where r.dedup_key = 'intro_lesson_email:' || ce.id::text || ':'
                                        || (n.payload_json ->> 'lesson_id') || ':reminder')
""",
    ENDED=_fill(_COURSE_ENDED_SQL, USER="ce.user_id", COURSE="ce.course_id"),
)

_REMINDER_ELIGIBLE_ROWS_SQL = _fill(
    _REMINDER_ROWS_SQL,
    ELIGIBLE_JOIN=f"join ({ELIGIBLE_USERS_SQL}) as eu on eu.user_id = n.user_id",
    SENT_WINDOW="",
)

_REMINDER_CANDIDATES_SQL = (
    "with candidates as (\n"
    + _REMINDER_ELIGIBLE_ROWS_SQL
    + "),\n"
    + _fill(_PICK_LEARNERS_SQL, ORDER_AT="sent_at")
)

_EXPIRED_REMINDERS_SQL = (
    "with candidates as (\n"
    + _REMINDER_ELIGIBLE_ROWS_SQL
    + """)
select cand.enrollment_id::text as enrollment_id, cand.user_id::text as user_id,
       cand.event_lesson_id::text as event_lesson_id
  from candidates as cand
 order by cand.user_id, cand.enrolled_at, cand.course_id
"""
)

# The gathering for `reminder`: the earliest sent letter about another course
# of the learner `%(user_id)s`, not among `%(enrollment_ids)s`, whose reminder
# is not yet due and comes due within `%(gather_window)s` of her first due
# reminder. Null when there is none.
_REMINDER_AHEAD_SQL = (
    "select min(rows.sent_at) as sent_at from (\n"
    + _fill(
        _REMINDER_ROWS_SQL,
        ELIGIBLE_JOIN="",
        SENT_WINDOW=(
            "and n.user_id = %(user_id)s::uuid\n"
            "   and not (ce.id = any(%(enrollment_ids)s::uuid[]))"
        ),
    )
    + ") as rows"
)


# Recovery resumes the first incomplete accessible required lesson, which
# can be the already opened lesson 1. Merely opening it does not make the
# next lesson progression-safe. The composer confirms this target through
# lesson_progression_navigation_service, the app's canonical navigation.
RECOVERY_WAITING_LESSON_SQL = """
select l.id::text as lesson_id
  from app.lessons as l
  join app.course_enrollments as ce
    on ce.course_id = l.course_id and ce.user_id = %(user_id)s::uuid
  join app.enrollment_lesson_access as a
    on a.user_id = ce.user_id and a.course_id = l.course_id and a.lesson_id = l.id
 where l.course_id = %(course_id)s::uuid and l.retired = false
   and l.created_at <= ce.granted_at
   and not exists (select 1 from app.lesson_completions as lc
                    where lc.user_id = ce.user_id and lc.course_id = l.course_id
                      and lc.lesson_id = l.id and lc.completed_at is not null)
 order by l.position, l.id
 limit 1
"""

_CATCH_UP_AUDIENCE_CTE = """
with catch_up_round as (
  select coalesce(min(n.created_at), %(now)s::timestamptz) as started_at
    from app.notifications as n
   where n.type = 'intro_lesson_email'
     and n.payload_json ->> 'occasion' = 'catch_up'
),
newest as (
  select ce.id as enrollment_id, ce.user_id, ce.course_id, ce.granted_at,
         g.lesson_id as event_lesson_id, g.granted_at as unlocked_at
    from app.course_enrollments as ce
    join app.courses as c on c.id = ce.course_id
     and c.required_enrollment_source = 'intro' and c.visibility = 'public'
     and c.content_ready
    cross join lateral (
      select ela.lesson_id, ela.granted_at
        from app.enrollment_lesson_access as ela
        join app.lessons as l on l.id = ela.lesson_id and l.retired = false
       where ela.user_id = ce.user_id and ela.course_id = ce.course_id
         and ela.grant_source = any(%(drip_sources)s::text[])
       order by ela.granted_at desc, l.position desc
       limit 1
    ) as g
   where ce.source = 'intro'
),
candidates as (
  select distinct on (nw.user_id)
         nw.enrollment_id, nw.user_id, nw.course_id, nw.event_lesson_id, nw.unlocked_at
    from newest as nw
    join ({ELIGIBLE_USERS_SQL}) as eu on eu.user_id = nw.user_id
    cross join catch_up_round as r
    cross join lateral ({RECOVERY_WAITING_LESSON_SQL}) as waiting
   where nw.unlocked_at < r.started_at - %(unlocked_freshness)s::interval
     and nw.granted_at <= r.started_at
     and %(now)s::timestamptz < r.started_at + %(round_closes_after)s::interval
     and (%(user_id)s::uuid is null or nw.user_id = %(user_id)s::uuid)
     and not exists (select 1 from app.intro_enrollment_end_state(nw.user_id, nw.course_id) as es
                      where es.ended_at is not null)
     and (exists (select 1 from app.lesson_first_opens as f
                   where f.user_id = nw.user_id and f.course_id = nw.course_id
                     and f.first_opened_at < nw.unlocked_at)
          or exists (select 1 from app.lesson_completions as lc
                      where lc.user_id = nw.user_id and lc.course_id = nw.course_id
                        and lc.completion_source = 'manual' and lc.completed_at < nw.unlocked_at))
     and not exists (select 1 from app.lesson_first_opens as f
                      where f.user_id = nw.user_id and f.course_id = nw.course_id
                        and f.first_opened_at >= nw.unlocked_at)
     and not exists (select 1 from app.learner_continue_learning_state as st
                      where st.user_id = nw.user_id and st.course_id = nw.course_id
                        and st.last_opened_at >= nw.unlocked_at)
     and not exists (select 1 from app.lesson_completions as lc
                      where lc.user_id = nw.user_id and lc.course_id = nw.course_id
                        and lc.completion_source = 'manual' and lc.completed_at >= nw.unlocked_at)
     and not exists (select 1 from app.notifications as n
                      where n.user_id = nw.user_id and n.type = 'intro_lesson_email'
                        and n.payload_json ->> 'occasion' = 'catch_up'
                        and (%(notification_id)s::uuid is null or n.id <> %(notification_id)s::uuid))
     and not exists (
           select 1 from app.notifications as n
            where n.user_id = nw.user_id and n.type = 'intro_lesson_email'
              and n.payload_json ->> 'enrollment_id' = nw.enrollment_id::text
              and (%(notification_id)s::uuid is null or n.id <> %(notification_id)s::uuid)
              and {REACHED_N}
              and not exists (select 1 from app.lesson_first_opens as f
                               where f.user_id = nw.user_id and f.course_id = nw.course_id
                                 and f.first_opened_at > n.created_at)
              and not exists (select 1 from app.learner_continue_learning_state as st
                               where st.user_id = nw.user_id and st.course_id = nw.course_id
                                 and st.last_opened_at > n.created_at))
   order by nw.user_id, nw.unlocked_at desc, nw.enrollment_id
)""".replace("{ELIGIBLE_USERS_SQL}", ELIGIBLE_USERS_SQL).replace(
    "{RECOVERY_WAITING_LESSON_SQL}",
    RECOVERY_WAITING_LESSON_SQL.replace("%(user_id)s::uuid", "nw.user_id").replace(
        "%(course_id)s::uuid", "nw.course_id"
    ),
).replace("{REACHED_N}", letter_reached_sql("n"))

_CATCH_UP_LESSON_GAP_SQL = """
select n.id
  from app.notifications as n
 where n.user_id = {USER} and n.type = 'intro_lesson_email'
   and n.created_at > %(now)s::timestamptz - %(learner_gap)s::interval
   and (%(notification_id)s::uuid is null or n.id <> %(notification_id)s::uuid)
 order by n.created_at desc, n.id desc
 limit 1
"""

# The selection: the audience with her turn. Held learners come last, so they
# never crowd out the others in the round's small batch.
_CATCH_UP_CANDIDATES_SQL = (
    _CATCH_UP_AUDIENCE_CTE
    + """
select cand.enrollment_id::text as enrollment_id, cand.user_id::text as user_id,
       cand.course_id::text as course_id,
       cand.event_lesson_id::text as event_lesson_id,
       cand.unlocked_at, cand.unlocked_at as first_at,
       case when turn.held_by is not null then turn.held_by
            when lesson_gap.id is not null then '{GAP_REASON}' end as held_by,
       case when turn.held_by is not null then turn.held_by_notification_id
            else lesson_gap.id::text end as held_by_notification_id
  from candidates as cand
 cross join lateral ({TURN}) as turn
  left join lateral ({LESSON_GAP}) as lesson_gap on true
 order by (turn.held_by is not null or lesson_gap.id is not null),
          cand.unlocked_at, cand.user_id
 limit %(limit)s
""".replace("{GAP_REASON}", INTRO_LETTER_GAP_REASON)
    .replace("{TURN}", intro_letter_turn_sql("cand.user_id"))
    .replace("{LESSON_GAP}", _CATCH_UP_LESSON_GAP_SQL.replace("{USER}", "cand.user_id"))
)

# The send moment: the audience again, and neither gap — the activation's, nor
# an intro letter of any type on its way or sent in the last 20 hours — other
# than the letter itself.
_CATCH_UP_ELIGIBLE_SQL = (
    _CATCH_UP_AUDIENCE_CTE
    + """
select cand.enrollment_id::text as enrollment_id,
       cand.event_lesson_id::text as event_lesson_id
  from candidates as cand
 where not exists ({LESSON_GAP})
   and not exists ({RECENT})
 limit 1
""".replace("{LESSON_GAP}", _CATCH_UP_LESSON_GAP_SQL.replace("{USER}", "cand.user_id"))
    .replace(
        "{RECENT}",
        recent_intro_letter_sql("cand.user_id", excluding_param="notification_id"),
    )
)

# The expiry log: everyone still in the audience at the moment the round
# closes, without a catch-up of her own.
_EXPIRED_CATCH_UP_SQL = (
    _CATCH_UP_AUDIENCE_CTE
    + """
select cand.enrollment_id::text as enrollment_id, cand.user_id::text as user_id,
       cand.event_lesson_id::text as event_lesson_id
  from candidates as cand
 order by cand.user_id
"""
)

_CATCH_UP_ROUND_STARTED_SQL = """
select min(n.created_at) as started_at
  from app.notifications as n
 where n.type = 'intro_lesson_email'
   and n.payload_json ->> 'occasion' = 'catch_up'
"""


@dataclass(frozen=True)
class _Letter:

    occasion: str
    user_id: str
    items: tuple[tuple[str, str], ...]  # (enrollment_id, event lesson_id)
    first_at: datetime
    held_by: str | None
    held_by_notification_id: str | None


class _GroupAlreadyWritten(Exception):
    """A row of the letter exists already: another cycle wrote it first. The
    whole letter is rolled back and the next cycle decides again."""


def dedup_key(*, enrollment_id: str, lesson_id: str, occasion: str) -> str:
    return f"intro_lesson_email:{enrollment_id}:{lesson_id}:{occasion}"


def catch_up_dedup_key(*, user_id: str) -> str:
    return f"intro_lesson_email:catch_up:{user_id}"


def _letter_key(*, occasion: str, user_id: str, enrollment_id: str, lesson_id: str) -> str:
    """The dedup key of one course's row: a catch-up has one per learner."""
    if occasion == CATCH_UP_OCCASION:
        return catch_up_dedup_key(user_id=user_id)
    return dedup_key(enrollment_id=enrollment_id, lesson_id=lesson_id, occasion=occasion)


def _query_params(*, now: datetime, limit: int) -> dict[str, Any]:
    return (
        eligible_users_params(now)
        | intro_letter_turn_params(now)
        | {
            "limit": limit,
            "drip_sources": list(DRIP_GRANT_SOURCES),
            "unlocked_from": now - UNLOCKED_FRESHNESS,
            "unlocked_to": now,
            "sent_after": now - REMINDER_LATEST,
            "sent_before": now - REMINDER_AFTER,
        }
    )


def _catch_up_params(
    *,
    now: datetime,
    limit: int,
    user_id: str | None = None,
    notification_id: str | None = None,
) -> dict[str, Any]:
    return (
        eligible_users_params(now)
        | intro_letter_turn_params(now)
        | {
            "limit": limit,
            "drip_sources": list(DRIP_GRANT_SOURCES),
            "unlocked_freshness": UNLOCKED_FRESHNESS,
            "learner_gap": LEARNER_GAP,
            "round_closes_after": CATCH_UP_ROUND_CLOSES_AFTER,
            "user_id": user_id,
            "notification_id": notification_id,
        }
    )


async def _list_unlocked_candidates(
    cur: Any,
    *,
    now: datetime,
    limit: int,
) -> list[dict[str, Any]]:
    await cur.execute(_UNLOCKED_CANDIDATES_SQL, _query_params(now=now, limit=limit))
    return [dict(row) for row in await cur.fetchall()]


async def _list_reminder_candidates(
    cur: Any,
    *,
    now: datetime,
    limit: int,
) -> list[dict[str, Any]]:
    await cur.execute(_REMINDER_CANDIDATES_SQL, _query_params(now=now, limit=limit))
    return [dict(row) for row in await cur.fetchall()]


async def _list_catch_up_candidates(
    cur: Any,
    *,
    now: datetime,
    limit: int,
) -> list[dict[str, Any]]:
    await cur.execute(_CATCH_UP_CANDIDATES_SQL, _catch_up_params(now=now, limit=limit))
    return [dict(row) for row in await cur.fetchall()]


async def catch_up_is_eligible(
    cur: Any,
    *,
    now: datetime,
    user_id: str,
    enrollment_id: str,
    lesson_id: str,
    notification_id: str,
) -> bool:
    """The scheduler's recovery audience, checked again for this queued
    letter, and both gaps: no other lesson notification of hers created in
    the last 20 hours, and no other intro letter of any type on its way or
    sent in the last 20 hours. The letter itself never counts."""
    await cur.execute(
        _CATCH_UP_ELIGIBLE_SQL,
        _catch_up_params(
            now=now,
            limit=1,
            user_id=user_id,
            notification_id=notification_id,
        ),
    )
    row = await cur.fetchone()
    return bool(
        row
        and str(row["enrollment_id"]) == enrollment_id
        and str(row["event_lesson_id"]) == lesson_id
    )


async def _list_expired_catch_up(
    cur: Any,
    *,
    window: tuple[datetime, datetime],
) -> list[tuple[str, dict[str, Any]]]:
    """Whoever was still in the catch-up audience, without a letter, when the
    round closed in ``window``: the selection's own audience at the last
    moment the round was open."""
    await cur.execute(_CATCH_UP_ROUND_STARTED_SQL)
    row = await cur.fetchone()
    started_at = row["started_at"] if row else None
    if started_at is None:
        return []
    closes_at = started_at + CATCH_UP_ROUND_CLOSES_AFTER
    start, end = window
    if not start < closes_at <= end:
        return []
    last_open = closes_at - timedelta(microseconds=1)
    await cur.execute(_EXPIRED_CATCH_UP_SQL, _catch_up_params(now=last_open, limit=0))
    return [(CATCH_UP_OCCASION, dict(item)) for item in await cur.fetchall()]


async def _list_expired(
    cur: Any,
    *,
    window: tuple[datetime, datetime],
) -> list[tuple[str, dict[str, Any]]]:
    """The letters that went stale in ``window`` without being created:
    everything the selection would take, had it still been fresh — the
    selection's own SQL shifted to the moment each one ran out."""
    start, end = window
    params = eligible_users_params(end) | {
        "drip_sources": list(DRIP_GRANT_SOURCES),
        "unlocked_from": start - UNLOCKED_FRESHNESS,
        "unlocked_to": end - UNLOCKED_FRESHNESS,
        "sent_after": start - REMINDER_LATEST,
        "sent_before": end - REMINDER_LATEST,
    }
    expired: list[tuple[str, dict[str, Any]]] = []
    for occasion, sql in (
        (UNLOCKED_OCCASION, _EXPIRED_UNLOCKED_SQL),
        (REMINDER_OCCASION, _EXPIRED_REMINDERS_SQL),
    ):
        await cur.execute(sql, params)
        expired.extend((occasion, dict(row)) for row in await cur.fetchall())
    return expired


def _letters(occasion: str, rows: Sequence[dict[str, Any]]) -> list[_Letter]:
    """The rows (one per course, in the selection's order) as one letter per
    learner. A course appears at most once per letter."""
    items: dict[str, list[tuple[str, str]]] = {}
    firsts: dict[str, tuple[datetime, str | None, str | None]] = {}
    for row in rows:
        user_id = str(row["user_id"])
        item = (str(row["enrollment_id"]), str(row["event_lesson_id"]))
        entries = items.setdefault(user_id, [])
        if all(existing[0] != item[0] for existing in entries):
            entries.append(item)
        firsts.setdefault(
            user_id,
            (row["first_at"], row.get("held_by"), row.get("held_by_notification_id")),
        )
    return [
        _Letter(
            occasion=occasion,
            user_id=user_id,
            items=tuple(entries[:MAX_GROUP_ITEMS]),
            first_at=firsts[user_id][0],
            held_by=firsts[user_id][1],
            held_by_notification_id=firsts[user_id][2],
        )
        for user_id, entries in items.items()
    ]


async def _gathers(conn: Any, *, letter: _Letter, now: datetime) -> bool:
    """True while the letter waits for another course of hers to be due for
    the same occasion within `GATHER_WINDOW` of its first course's moment.

    Read in a savepoint of its own: a drip schedule the database refuses
    (`app.resolve_course_drip_mode` raises on a broken custom schedule) is
    logged and never holds the letter, and never fails the cycle.
    """
    if letter.occasion == CATCH_UP_OCCASION:
        # One recovery letter per learner, about one course: nothing to
        # gather.
        return False
    params: dict[str, Any] = {
        "now": now,
        "user_id": letter.user_id,
        "enrollment_ids": [enrollment_id for enrollment_id, _ in letter.items],
        "gather_window": GATHER_WINDOW,
        "drip_sources": list(DRIP_GRANT_SOURCES),
    }
    if letter.occasion == UNLOCKED_OCCASION:
        sql = _UNLOCK_AHEAD_SQL
        params |= {
            "first_at": letter.first_at,
            "drip_grace": drip_grant_grace(),
        }
    else:
        sql = _REMINDER_AHEAD_SQL
        params |= {
            "sent_after": now - REMINDER_AFTER,
            "sent_before": letter.first_at + GATHER_WINDOW,
        }
    try:
        async with conn.transaction():
            async with conn.cursor(row_factory=dict_row) as cur:
                await cur.execute(sql, params)
                row = await cur.fetchone()
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception(
            "intro_lesson_email_gathering_unreadable",
            extra={
                "intro_lesson_email": {
                    "event_type": "gathering_unreadable",
                    "occasion": letter.occasion,
                    "items": _item_ids(letter),
                    "letter_not_held": True,
                }
            },
        )
        return False
    if not row:
        return False
    return next(iter(row.values())) is not None


async def _create_letter(conn: Any, *, letter: _Letter, arm: str) -> int:
    """Create the letter's rows inside the caller's transaction. Returns the
    number of rows created: 0 when a single-course letter existed already.
    A grouped letter is all or nothing (`_GroupAlreadyWritten`)."""
    lead_enrollment_id, lead_lesson_id = letter.items[0]
    if letter.occasion == CATCH_UP_OCCASION and len(letter.items) != 1:
        raise ValueError("a catch-up letter covers exactly one course")
    payload: dict[str, Any] = {
        "enrollment_id": lead_enrollment_id,
        "lesson_id": lead_lesson_id,
        "occasion": letter.occasion,
        "arm": arm,
    }
    grouped = len(letter.items) > 1
    if grouped:
        payload["group"] = [
            {"enrollment_id": enrollment_id, "lesson_id": lesson_id}
            for enrollment_id, lesson_id in letter.items
        ]
    lead = await notification_service.create_notification(
        letter.user_id,
        NOTIFICATION_TYPE,
        payload,
        _letter_key(
            occasion=letter.occasion,
            user_id=letter.user_id,
            enrollment_id=lead_enrollment_id,
            lesson_id=lead_lesson_id,
        ),
        conn=conn,
    )
    if not lead.created:
        if grouped:
            raise _GroupAlreadyWritten
        return 0
    lead_id = str(lead.notification["id"])
    for enrollment_id, lesson_id in letter.items[1:]:
        member = await notification_service.create_notification(
            letter.user_id,
            NOTIFICATION_TYPE,
            {
                "enrollment_id": enrollment_id,
                "lesson_id": lesson_id,
                "occasion": letter.occasion,
                "arm": arm,
                "grouped_into": lead_id,
            },
            dedup_key(
                enrollment_id=enrollment_id,
                lesson_id=lesson_id,
                occasion=letter.occasion,
            ),
            conn=conn,
        )
        if not member.created:
            raise _GroupAlreadyWritten
    return len(letter.items)


def _item_ids(letter: _Letter) -> list[dict[str, str]]:
    return [
        {"enrollment_id": enrollment_id, "lesson_id": lesson_id}
        for enrollment_id, lesson_id in letter.items
    ]


def _item_keys(letter: _Letter) -> list[str]:
    return [
        _letter_key(
            occasion=letter.occasion,
            user_id=letter.user_id,
            enrollment_id=enrollment_id,
            lesson_id=lesson_id,
        )
        for enrollment_id, lesson_id in letter.items
    ]


def _postpone(
    letter: _Letter,
    *,
    reason: str,
    held_by_notification_id: str | None,
    now: datetime,
) -> bool:
    """Hold the letter, and log it when the hold is news. Ids and the reason
    only; the next cycle decides again, under the letter's own freshness
    rules. True when it was logged."""
    if not _held.hold(_item_keys(letter), reason=reason, now=now):
        return False
    logger.info(
        INTRO_LETTER_POSTPONED_EVENT,
        extra={
            "intro_lesson_email": {
                "event_type": "letter_postponed",
                "reason": reason,
                "held_by_notification_id": held_by_notification_id,
                "occasion": letter.occasion,
                "items": _item_ids(letter),
            }
        },
    )
    return True


def _log_expired(occasion: str, row: dict[str, Any]) -> None:
    """A held letter that went stale: logged once, with the reason it was last
    held for (None when this process never held it — a restart, or a batch
    that never reached it)."""
    key = _letter_key(
        occasion=occasion,
        user_id=str(row["user_id"]),
        enrollment_id=str(row["enrollment_id"]),
        lesson_id=str(row["event_lesson_id"]),
    )
    logger.info(
        INTRO_LETTER_EXPIRED_EVENT,
        extra={
            "intro_lesson_email": {
                "event_type": "letter_expired",
                "occasion": occasion,
                "last_reason": _held.last_reason(key),
                "items": [
                    {
                        "enrollment_id": str(row["enrollment_id"]),
                        "lesson_id": str(row["event_lesson_id"]),
                    }
                ],
            }
        },
    )
    _held.release([key])


async def run_once(
    *,
    now: datetime | None = None,
    batch_size: int | None = None,
    catch_up_enabled: bool | None = None,
    catch_up_batch_size: int | None = None,
) -> int:
    """Evaluate one bounded batch. Returns the number of LETTERS created — a
    grouped letter is one, whatever the number of its rows.

    Outside the send window nothing is read and nothing is created. Fail-closed
    per learner: a letter that cannot be scheduled is logged and skipped, and
    remains selectable for the next cycle.
    """
    current_time = now or datetime.now(timezone.utc)
    round_enabled = (
        settings.intro_lesson_email_catch_up_enabled
        if catch_up_enabled is None
        else catch_up_enabled
    )
    if not within_send_window(current_time):
        logger.info(
            "INTRO_LESSON_EMAIL_WORKER_RUN_SUMMARY",
            extra={"created_notifications": 0, "outside_send_window": True},
        )
        return 0
    limit = max(1, int(batch_size or settings.intro_lesson_email_worker_batch_size))
    round_limit = max(
        1,
        min(
            DEFAULT_CATCH_UP_BATCH_SIZE,
            int(catch_up_batch_size or settings.intro_lesson_email_catch_up_batch_size),
        ),
    )
    expiry_window = _held.expiry_window(
        current_time,
        first_lookback=timedelta(
            seconds=int(settings.intro_lesson_email_worker_interval_seconds)
        ),
    )
    created_letters = 0
    created_rows = 0
    created_catch_up = 0
    grouped_letters = 0
    grouped_items = 0
    expired_letters = 0
    postponed: Counter[str] = Counter()
    newly_postponed: Counter[str] = Counter()
    decided_users: set[str] = set()

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            unlocked_rows = await _list_unlocked_candidates(
                cur,
                now=current_time,
                limit=limit,
            )
            reminder_rows = await _list_reminder_candidates(
                cur,
                now=current_time,
                limit=limit,
            )
            round_rows = (
                await _list_catch_up_candidates(cur, now=current_time, limit=round_limit)
                if round_enabled
                else []
            )
            expired = (
                await _list_expired(cur, window=expiry_window)
                if expiry_window is not None
                else []
            )
            if round_enabled and expiry_window is not None:
                expired += await _list_expired_catch_up(cur, window=expiry_window)

        for occasion, row in expired:
            _log_expired(occasion, row)
            expired_letters += 1

        letters = (
            _letters(UNLOCKED_OCCASION, unlocked_rows)
            + _letters(REMINDER_OCCASION, reminder_rows)
            + _letters(CATCH_UP_OCCASION, round_rows)
        )
        for letter in letters:
            if letter.user_id in decided_users:
                continue
            decided_users.add(letter.user_id)
            held_by = letter.held_by
            held_by_notification_id = letter.held_by_notification_id
            if held_by is None and await _gathers(conn, letter=letter, now=current_time):
                held_by, held_by_notification_id = GATHERING_REASON, None
            if held_by is not None:
                postponed[held_by] += 1
                if _postpone(
                    letter,
                    reason=held_by,
                    held_by_notification_id=held_by_notification_id,
                    now=current_time,
                ):
                    newly_postponed[held_by] += 1
                continue
            try:
                if letter.occasion in (UNLOCKED_OCCASION, CATCH_UP_OCCASION):
                    arm = experiment_arm(
                        user_id=letter.user_id,
                        salt=EXPERIMENT_SALT,
                        control_percent=settings.intro_lesson_email_control_percent,
                    )
                else:
                    # Only a sent letter gets a reminder, so its arm is `send`.
                    arm = ARM_SEND
                rows = 0
                async with conn.transaction():
                    held_by, held_by_notification_id = await claim_intro_letter_turn(
                        conn,
                        user_id=letter.user_id,
                        now=current_time,
                    )
                    if held_by is None:
                        rows = await _create_letter(conn, letter=letter, arm=arm)
                if held_by is not None:
                    postponed[held_by] += 1
                    if _postpone(
                        letter,
                        reason=held_by,
                        held_by_notification_id=held_by_notification_id,
                        now=current_time,
                    ):
                        newly_postponed[held_by] += 1
                    continue
                _held.release(_item_keys(letter))
                if rows:
                    created_letters += 1
                    created_rows += rows
                    if letter.occasion == CATCH_UP_OCCASION:
                        created_catch_up += 1
                    if rows > 1:
                        grouped_letters += 1
                        grouped_items += rows
            except asyncio.CancelledError:
                raise
            except _GroupAlreadyWritten:
                logger.info(
                    "intro_lesson_email_group_already_written",
                    extra={
                        "intro_lesson_email": {
                            "event_type": "group_rolled_back",
                            "occasion": letter.occasion,
                            "items": _item_ids(letter),
                            "retried_on_next_cycle": True,
                        }
                    },
                )
                continue
            except Exception:
                logger.exception(
                    "intro_lesson_email_schedule_failed",
                    extra={
                        "intro_lesson_email": {
                            "event_type": "schedule_item_failed",
                            "occasion": letter.occasion,
                            "items": _item_ids(letter),
                            "retried_on_next_cycle": True,
                        }
                    },
                )
                continue

        await conn.commit()

    logger.info(
        "INTRO_LESSON_EMAIL_WORKER_RUN_SUMMARY",
        extra={
            "created_notifications": created_rows,
            "created_letters": created_letters,
            "created_catch_up": created_catch_up,
            "catch_up_enabled": round_enabled,
            "grouped_letters": grouped_letters,
            "grouped_items": grouped_items,
            "expired_letters": expired_letters,
            # Letters held this cycle, per reason (a level, not a count of
            # letters), and holds that began or changed reason this cycle.
            **{f"postponed_{reason}": count for reason, count in sorted(postponed.items())},
            **{
                f"newly_postponed_{reason}": count
                for reason, count in sorted(newly_postponed.items())
            },
        },
    )
    return created_letters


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
            logger.exception("intro_lesson_email_cycle_failed")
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
        settings.intro_lesson_email_worker_enabled if enabled is None else enabled
    )
    round_enabled = (
        settings.intro_lesson_email_catch_up_enabled
        if catch_up_enabled is None
        else catch_up_enabled
    )
    if not is_enabled:
        logger.info(
            "intro_lesson_email_worker_disabled",
            extra={
                "intro_lesson_email": {
                    "event_type": "worker_not_started",
                    "result": "disabled",
                    # Said out loud at boot: while this is off, learners are
                    # not emailed when their next intro lesson opens.
                    "email_objective_unmet": True,
                }
            },
        )
        return
    if _worker_task is not None and not _worker_task.done():
        return
    interval = int(
        poll_interval_seconds or settings.intro_lesson_email_worker_interval_seconds
    )
    size = int(batch_size or settings.intro_lesson_email_worker_batch_size)
    round_size = max(
        1,
        min(
            DEFAULT_CATCH_UP_BATCH_SIZE,
            int(catch_up_batch_size or settings.intro_lesson_email_catch_up_batch_size),
        ),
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
        "intro_lesson_email_worker_started",
        extra={
            "intro_lesson_email": {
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
        logger.exception("intro_lesson_email_worker_stop_failed")


__all__ = [
    "CATCH_UP_OCCASION",
    "CATCH_UP_ROUND_CLOSES_AFTER",
    "DEFAULT_BATCH_SIZE",
    "DEFAULT_CATCH_UP_BATCH_SIZE",
    "DEFAULT_POLL_INTERVAL_SECONDS",
    "EXPERIMENT_SALT",
    "GATHERING_REASON",
    "GATHER_WINDOW",
    "LEARNER_GAP",
    "MAX_GROUP_ITEMS",
    "NOTIFICATION_TYPE",
    "REMINDER_AFTER",
    "REMINDER_LATEST",
    "REMINDER_OCCASION",
    "RECOVERY_WAITING_LESSON_SQL",
    "UNLOCKED_FRESHNESS",
    "UNLOCKED_OCCASION",
    "catch_up_dedup_key",
    "catch_up_is_eligible",
    "dedup_key",
    "drip_grant_grace",
    "run_once",
    "start_worker",
    "stop_worker",
]
