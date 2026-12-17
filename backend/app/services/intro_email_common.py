
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from typing import Any, Iterable, Sequence
from uuid import UUID

from psycopg.rows import dict_row

from ..config import settings
from ..utils.membership_status import membership_access_sql
from . import swedish_time
from .intro_letter_frequency import (
    INTRO_LETTER_GAP,
    INTRO_LETTER_TYPES,
    LETTER_GATHER_WINDOW,
    letter_reached_at_sql,
    letter_reached_sql,
)
from .intro_offer_email_worker import OFFER_LETTER_DUE_SQL, offer_letter_due_params
from .notification_contracts import (
    INTRO_EMAIL_EXPERIMENT_ARMS,
    email_consent_letter_types,
)
from .notification_service import (
    email_consent_refusal,
    email_letters_began_at,
    read_preference_rows,
)

# Only these two grant sources are an unlock the lesson letter speaks about.
# A repair row (`read_path_repair_grant`) must never produce a "new lesson"
# letter, and a future source gives no letter until it is added here.
DRIP_GRANT_SOURCES: tuple[str, ...] = (
    "custom_drip_identity_grant",
    "legacy_uniform_drip_identity_grant",
)

# Swedish wall-clock time: letters are created from 08.00 up to, not
# including, 20.00.
SEND_WINDOW: tuple[time, time] = (time(8, 0), time(20, 0))

EXPERIMENT_ARMS: tuple[str, ...] = INTRO_EMAIL_EXPERIMENT_ARMS
ARM_SEND, ARM_CONTROL = EXPERIMENT_ARMS
MAX_CONTROL_PERCENT = 50

# Test, probe and staff accounts, matched on the lower-cased address. The same
# pattern is used by Python (`re.search`) and by SQL (`!~`).
INTERNAL_ADDRESS_PATTERN = r"aveli|test|probe|e2e|smoke|@example\.|@(test|konto)\.app$"

# The row whose `email_enabled` is the learner's answer for both letters.
CONSENT_OWNER_ROW = "lesson_drip"

_DEFAULT_FRONTEND_BASE_URL = "http://localhost:3000"

# The audience of both letters, one row per learner. `app.memberships` holds
# one row per account (unique `user_id`). `membership_started_at` is read by
# the start letter only. Parameters: `%(now)s`, `%(internal_pattern)s` and
# `%(letter_types)s` — see `eligible_users_params`. `letters.began_at` is
# when the first intro letter was created, `infinity` while none has been
# (`notification_service.email_letters_began_at`).
ELIGIBLE_USERS_SQL = """
select s.user_id,
       m.source::text as membership_source,
       case when m.source::text = 'free' then m.effective_at else m.created_at end
           as membership_started_at
  from app.auth_subjects as s
  join app.memberships as m on m.user_id = s.user_id
  join auth.users as au on au.id = s.user_id and coalesce(au.email, '') <> ''
 cross join (select coalesce(min(n.created_at), 'infinity'::timestamptz) as began_at
               from app.notifications as n
              where n.type = any(%(letter_types)s::text[])) as letters
 where s.role = 'learner'
   and s.deletion_state = 'active'
   and """ + membership_access_sql("m", now_sql="%(now)s::timestamptz") + """
   and lower(coalesce(s.email, '')) !~ %(internal_pattern)s
   and lower(au.email) !~ %(internal_pattern)s
   and not exists (select 1 from app.notification_preferences as p
                    where p.user_id = s.user_id and p.type = 'lesson_drip'
                      and p.email_enabled = false)
   and (
         exists (select 1 from app.notification_preferences as p
                  where p.user_id = s.user_id and p.type = 'lesson_drip'
                    and p.updated_at >= letters.began_at)
      or not (
           exists (select 1 from app.notification_preferences as p
                    where p.user_id = s.user_id and p.email_enabled = false
                      and p.updated_at < letters.began_at)
        or exists (select 1 from app.notification_preferences as p
                    where p.user_id = s.user_id and p.type = 'lesson_drip'
                      and p.in_app_enabled = false and p.push_enabled = false
                      and p.updated_at < letters.began_at)))
"""

INTRO_LETTER_GAP_REASON = "intro_letter_gap"
OFFER_LETTER_DUE_REASON = "intro_offer_letter_due"
# Another cycle holds her turn at this very moment; the next cycle tries again.
INTRO_LETTER_TURN_TAKEN_REASON = "intro_letter_turn_taken"
# The delivery reason of a row covered by a grouped lesson letter:
# `grouped_into_letter:<the letter's notification id>`.
GROUPED_INTO_REASON_PREFIX = "grouped_into_letter:"

# The intro letter, of any of the three types, that holds the learner `{USER}`:
# one on its way to her, or the newest that reached her within the gap —
# measured from when it reached her (`LETTER_REACHED_AT_SQL`, "now" while it
# is on its way). A row in a grouped letter counts through its letter.
# `{EXCLUDE}` is empty in the turn; at a catch-up letter's send moment it
# leaves out the letter itself (`recent_intro_letter_sql`).
_RECENT_INTRO_LETTER_SQL = """
select recent.id
  from (select r.id, {REACHED_AT} as reached_at
          from app.notifications as r
         where r.user_id = {USER}
           and r.type = any(%(intro_letter_types)s::text[]){EXCLUDE}) as recent
 where recent.reached_at > %(now)s::timestamptz - %(intro_letter_gap)s::interval
 order by recent.reached_at desc, recent.id desc
 limit 1
""".replace("{REACHED_AT}", letter_reached_at_sql("r", now_sql="%(now)s::timestamptz"))

# The turn: one row for the learner `{USER}` — `held_by` is null when a lesson
# or start letter may be created now, otherwise the reason it waits, and
# `held_by_notification_id` names the letter that holds it (none while an
# offer letter is due and not yet created). The offer letter comes first. Used
# as `cross join lateral (...)` in the schedulers' selections and on its own in
# `claim_intro_letter_turn`, so both read one definition. `{USER}` is read
# once, into `turn_learner`, so no alias inside the fragments (the offer
# letter's `e` and `c`) can shadow the caller's. Parameters: those of
# `intro_letter_turn_params`.
INTRO_LETTER_TURN_SQL = (
    """
select case when turn.offer_due then '{OFFER_LETTER_DUE_REASON}'
            when recent.id is not null then '{INTRO_LETTER_GAP_REASON}'
       end as held_by,
       case when turn.offer_due then null else recent.id::text end
           as held_by_notification_id
  from (select {USER} as user_id) as turn_learner
 cross join lateral (select {OFFER_DUE} as offer_due) as turn
  left join lateral ({RECENT}) as recent on true
"""
    .replace("{OFFER_LETTER_DUE_REASON}", OFFER_LETTER_DUE_REASON)
    .replace("{INTRO_LETTER_GAP_REASON}", INTRO_LETTER_GAP_REASON)
    .replace("{OFFER_DUE}", OFFER_LETTER_DUE_SQL.replace("{USER}", "turn_learner.user_id"))
    .replace(
        "{RECENT}",
        _RECENT_INTRO_LETTER_SQL.replace("{USER}", "turn_learner.user_id").replace(
            "{EXCLUDE}", ""
        ),
    )
)

# The per-learner turn lock's namespace (`pg_try_advisory_xact_lock(int, int)`,
# the account's `hashtext` as the second key). Any fixed number; it only has
# to differ from other advisory locks taken with two keys.
_TURN_LOCK_SPACE = 28_092_026
_TAKE_TURN_LOCK_SQL = (
    "select pg_try_advisory_xact_lock(%(lock_space)s::int, hashtext(%(user_id)s::text))"
    " as locked"
)


EXPIRY_LOOKBACK_AT_MOST = timedelta(hours=13)
# A hold that lasts is logged again after this long, so neither a long hold nor
# a restart is ever silent for more than a day.
HELD_LETTER_RELOG_AFTER = timedelta(hours=24)
INTRO_LETTER_POSTPONED_EVENT = "intro_letter_postponed"
INTRO_LETTER_EXPIRED_EVENT = "intro_letter_expired"


@dataclass
class _Hold:
    reason: str
    logged_at: datetime


class HeldLetters:

    def __init__(self) -> None:
        self._holds: dict[str, _Hold] = {}
        self._evaluated_at: datetime | None = None

    def reset(self) -> None:
        self._holds.clear()
        self._evaluated_at = None

    def hold(self, keys: Iterable[str], *, reason: str, now: datetime) -> bool:
        """Remember `keys` as held for `reason`. True when the hold is news
        and is to be logged: a key not held before, held for another reason,
        or last logged a day ago."""
        keys = list(keys)
        news = False
        for key in keys:
            previous = self._holds.get(key)
            if (
                previous is None
                or previous.reason != reason
                or now - previous.logged_at >= HELD_LETTER_RELOG_AFTER
            ):
                news = True
        for key in keys:
            previous = self._holds.get(key)
            logged_at = now if news or previous is None else previous.logged_at
            self._holds[key] = _Hold(reason=reason, logged_at=logged_at)
        return news

    def last_reason(self, key: str) -> str | None:
        hold = self._holds.get(key)
        return hold.reason if hold is not None else None

    def release(self, keys: Iterable[str]) -> None:
        for key in keys:
            self._holds.pop(key, None)

    def expiry_window(
        self, now: datetime, *, first_lookback: timedelta
    ) -> tuple[datetime, datetime] | None:
        previous = self._evaluated_at
        start = previous if previous is not None else now - first_lookback
        start = max(start, now - EXPIRY_LOOKBACK_AT_MOST)
        if previous is None or now > previous:
            self._evaluated_at = now
        for key in [
            key
            for key, hold in self._holds.items()
            if now - hold.logged_at > 2 * HELD_LETTER_RELOG_AFTER
        ]:
            del self._holds[key]
        if start >= now:
            return None
        return start, now


def within_send_window(now: datetime) -> bool:
    """True from 08.00 up to 20.00 Swedish wall-clock time, DST included."""
    wall_time = swedish_time.to_swedish(now).time()
    return SEND_WINDOW[0] <= wall_time < SEND_WINDOW[1]


def experiment_bucket(*, user_id: str, salt: str) -> int:
    """The learner's fixed bucket 0–99 for one letter's salt."""
    digest = hashlib.sha256(f"{salt}{str(UUID(user_id))}".encode("utf-8")).hexdigest()
    return int(digest[:8], 16) % 100


def experiment_arm(*, user_id: str, salt: str, control_percent: int) -> str:
    """`control` for buckets under the percentage, otherwise `send`. The
    percentage is clamped to 0..`MAX_CONTROL_PERCENT`."""
    percent = max(0, min(MAX_CONTROL_PERCENT, int(control_percent)))
    if experiment_bucket(user_id=user_id, salt=salt) < percent:
        return ARM_CONTROL
    return ARM_SEND


def is_internal_address(*emails: str | None) -> bool:
    return any(
        re.search(INTERNAL_ADDRESS_PATTERN, (email or "").lower()) is not None
        for email in emails
    )


def app_url(path: str) -> str:
    """`{base}/#{path}` — the app's hash route, e.g. `/lesson/{id}`."""
    base = (settings.frontend_base_url or _DEFAULT_FRONTEND_BASE_URL).rstrip("/")
    return f"{base}/#{path}"


def eligible_users_params(now: datetime) -> dict[str, Any]:
    return {
        "now": now,
        "internal_pattern": INTERNAL_ADDRESS_PATTERN,
        "letter_types": list(email_consent_letter_types(CONSENT_OWNER_ROW)),
    }


def intro_letter_turn_sql(user_expr: str) -> str:
    """`INTRO_LETTER_TURN_SQL` for the account expression `user_expr`, e.g.
    `e.user_id` in a selection or `%(user_id)s::uuid` on its own."""
    return INTRO_LETTER_TURN_SQL.replace("{USER}", user_expr)


def recent_intro_letter_sql(user_expr: str, *, excluding_param: str) -> str:
    exclude = (
        f" and r.id <> %({excluding_param})s::uuid"
        f" and coalesce((r.payload_json ->> 'grouped_into')::uuid, r.id)"
        f" <> %({excluding_param})s::uuid"
    )
    return _RECENT_INTRO_LETTER_SQL.replace("{USER}", user_expr).replace(
        "{EXCLUDE}", exclude
    )


def intro_letter_turn_params(now: datetime) -> dict[str, Any]:
    """The parameters `INTRO_LETTER_TURN_SQL` reads, `%(now)s` included."""
    return {
        "now": now,
        "intro_letter_types": list(INTRO_LETTER_TYPES),
        "intro_letter_gap": INTRO_LETTER_GAP,
    } | offer_letter_due_params()


async def claim_intro_letter_turn(
    conn: Any,
    *,
    user_id: str,
    now: datetime,
) -> tuple[str | None, str | None]:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            _TAKE_TURN_LOCK_SQL,
            {"lock_space": _TURN_LOCK_SPACE, "user_id": str(UUID(str(user_id)))},
        )
        lock_row = await cur.fetchone()
        if not lock_row or not lock_row["locked"]:
            return INTRO_LETTER_TURN_TAKEN_REASON, None
        await cur.execute(
            intro_letter_turn_sql("%(user_id)s::uuid"),
            intro_letter_turn_params(now) | {"user_id": str(user_id)},
        )
        row = await cur.fetchone()
    if row is None:
        return None, None
    return row["held_by"], row["held_by_notification_id"]


async def letters_began_at(cur: Any) -> datetime | None:
    """When the first intro letter was created, or None while none has
    been. `cur` is a `dict_row` cursor."""
    return await email_letters_began_at(cur, owner_type=CONSENT_OWNER_ROW)


def consent_refusal(
    rows: Sequence[dict[str, Any]],
    *,
    letters_began_at: datetime | None,
) -> str | None:
    """Why the learner's stored answers refuse the intro letters, or None —
    `notification_service.email_consent_refusal` for the row "Introkurser",
    the one definition the scheduler's SQL mirrors."""
    return email_consent_refusal(
        rows, owner_type=CONSENT_OWNER_ROW, letters_began_at=letters_began_at
    )


__all__ = [
    "ARM_CONTROL",
    "ARM_SEND",
    "CONSENT_OWNER_ROW",
    "DRIP_GRANT_SOURCES",
    "ELIGIBLE_USERS_SQL",
    "EXPERIMENT_ARMS",
    "EXPIRY_LOOKBACK_AT_MOST",
    "GROUPED_INTO_REASON_PREFIX",
    "HELD_LETTER_RELOG_AFTER",
    "HeldLetters",
    "INTERNAL_ADDRESS_PATTERN",
    "INTRO_LETTER_GAP",
    "INTRO_LETTER_EXPIRED_EVENT",
    "INTRO_LETTER_GAP_REASON",
    "INTRO_LETTER_POSTPONED_EVENT",
    "INTRO_LETTER_TURN_SQL",
    "INTRO_LETTER_TURN_TAKEN_REASON",
    "INTRO_LETTER_TYPES",
    "LETTER_GATHER_WINDOW",
    "MAX_CONTROL_PERCENT",
    "OFFER_LETTER_DUE_REASON",
    "SEND_WINDOW",
    "app_url",
    "claim_intro_letter_turn",
    "consent_refusal",
    "eligible_users_params",
    "experiment_arm",
    "experiment_bucket",
    "intro_letter_turn_params",
    "intro_letter_turn_sql",
    "is_internal_address",
    "letter_reached_sql",
    "letters_began_at",
    "read_preference_rows",
    "recent_intro_letter_sql",
    "within_send_window",
]
