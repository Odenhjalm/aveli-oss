
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Iterable

CHECK_NAME = "intro-letter-frequency"

# Prioritize the offer email when several introductory messages are due at once.
INTRO_LETTER_TYPES: tuple[str, ...] = (
    "intro_offer_email",
    "intro_lesson_email",
    "intro_start_email",
)
# Defer lower-priority messages during introductory email delivery and the cooldown period.
YIELDING_LETTER_TYPES: tuple[str, ...] = ("intro_lesson_email", "intro_start_email")
OFFER_LETTER_TYPE = "intro_offer_email"

INTRO_LETTER_GAP = timedelta(hours=20)
DESIGN_LIMIT_PER_7_DAYS = 9

CATCH_UP_OCCASION = "catch_up"
CATCH_UP_WEEK_LABEL = "intro_lesson_email:catch_up"

LETTER_GATHER_WINDOW = timedelta(hours=24)
# Treat closely spaced unlocks as one drip run.
SAME_DRIP_RUN = timedelta(minutes=10)

# Match the grant sources in intro_email_common.DRIP_GRANT_SOURCES.
DRIP_GRANT_SOURCES: tuple[str, ...] = (
    "custom_drip_identity_grant",
    "legacy_uniform_drip_identity_grant",
)

# Include pending, sent and control-group deliveries in the reach check.
_REACHED_STATUS_SQL = """(reached.status in ('pending', 'sent')
                or (reached.status = 'suppressed'
                    and reached.error_text = 'control_group'))"""

# Check the message or its parent in a grouped delivery.
LETTER_REACHED_SQL = """
exists (select 1
          from app.notification_deliveries as reached
         where reached.notification_id
               = coalesce(({N}.payload_json ->> 'grouped_into')::uuid, {N}.id)
           and reached.channel = 'email'
           and {REACHED_STATUS})
""".replace("{REACHED_STATUS}", _REACHED_STATUS_SQL)

# Use the current time for pending deliveries and null for messages that never reached the recipient.
LETTER_REACHED_AT_SQL = """
(select case when reached.status = 'pending' then {NOW}
             else greatest({N}.created_at,
                           coalesce(reached.last_attempt_at, {N}.created_at)) end
   from app.notification_deliveries as reached
  where reached.notification_id
        = coalesce(({N}.payload_json ->> 'grouped_into')::uuid, {N}.id)
    and reached.channel = 'email'
    and {REACHED_STATUS}
  limit 1)
""".replace("{REACHED_STATUS}", _REACHED_STATUS_SQL)


def letter_reached_sql(alias: str) -> str:
    """Build the delivery predicate for the notification alias."""
    return LETTER_REACHED_SQL.replace("{N}", alias)


def letter_reached_at_sql(alias: str, *, now_sql: str) -> str:
    """Build the delivery time expression, using now_sql for messages in transit."""
    return LETTER_REACHED_AT_SQL.replace("{N}", alias).replace("{NOW}", now_sql)


_REACHED_AT_N = letter_reached_at_sql("n", now_sql="now()")

F1_SQL = """
with letters as (
  select n.user_id, {REACHED_AT_N} as reached_at
    from app.notifications as n
   where n.type = any(%(types)s::text[])
     and n.payload_json ->> 'grouped_into' is null
     and n.created_at >= %(since)s::timestamptz
),
windows as (
  select l.user_id,
         count(*) over (partition by l.user_id
                        order by l.reached_at
                        range between current row
                                  and interval '6 days 23:59:59.999999' following)
           as in_window
    from letters as l
   where l.reached_at is not null
),
per_learner as (
  select w.user_id, max(w.in_window) as most
    from windows as w
   group by w.user_id
)
select count(*)::int as learners,
       coalesce(max(most), 0)::int as max_in_7_days,
       coalesce(percentile_disc(0.9) within group (order by most), 0)::int as p90_in_7_days,
       (count(*) filter (where most > %(design_limit)s))::int as over_limit
  from per_learner
""".replace("{REACHED_AT_N}", _REACHED_AT_N)

F2_SQL = """
with letters as (
  select n.id, n.user_id, n.type, n.created_at, {REACHED_AT_N} as reached_at
    from app.notifications as n
   where n.type = any(%(intro_letter_types)s::text[])
     and n.payload_json ->> 'grouped_into' is null
     and n.created_at >= %(since)s::timestamptz - %(lookback)s::interval
)
select count(*)::int as violations,
       count(distinct b.user_id)::int as learners
  from letters as b
 where b.type = any(%(yielding_types)s::text[])
   and b.created_at >= %(since)s::timestamptz
   and exists (select 1
                 from letters as a
                where a.user_id = b.user_id
                  and a.id <> b.id
                  and (a.created_at < b.created_at
                       or (a.created_at = b.created_at and a.id < b.id))
                  and a.reached_at > b.created_at - %(gap)s::interval)
""".replace("{REACHED_AT_N}", _REACHED_AT_N)

_WEEK_SQL = (
    "to_char(date_trunc('week', n.created_at at time zone 'Europe/Stockholm'), "
    "'IYYY-\"W\"IW')"
)

F3_SQL = """
select {WEEK} as week,
       n.type || case when n.type = 'intro_lesson_email'
                       and n.payload_json ->> 'occasion' = %(catch_up)s
                      then ':' || %(catch_up)s else '' end as type,
       (count(*) filter (where d.status = 'sent'))::int as sent,
       (count(*) filter (where d.status = 'suppressed'
                           and d.error_text = 'control_group'))::int as control,
       (count(*) filter (where d.status = 'pending'))::int as pending,
       (count(distinct n.user_id) filter (where d.status = 'sent'))::int as learners
  from app.notifications as n
  left join app.notification_deliveries as d
    on d.notification_id = n.id and d.channel = 'email'
 where n.type = any(%(intro_letter_types)s::text[])
   and n.payload_json ->> 'grouped_into' is null
   and n.created_at >= %(since)s::timestamptz
 group by 1, 2
 order by 1, 2
""".replace("{WEEK}", _WEEK_SQL)

F3_MOST_SQL = """
select per.week,
       count(*)::int as learners,
       max(per.letters)::int as most_per_learner
  from (select {WEEK} as week, n.user_id, count(*) as letters
          from app.notifications as n
          join app.notification_deliveries as d
            on d.notification_id = n.id and d.channel = 'email' and d.status = 'sent'
         where n.type = any(%(intro_letter_types)s::text[])
           and n.payload_json ->> 'grouped_into' is null
           and n.created_at >= %(since)s::timestamptz
         group by 1, 2) as per
 group by per.week
 order by per.week
""".replace("{WEEK}", _WEEK_SQL)

F4_SQL = """
select (count(*) filter (where n.payload_json ? 'group'))::int as grouped_letters,
       coalesce(sum(jsonb_array_length(n.payload_json -> 'group'))
                  filter (where n.payload_json ? 'group'), 0)::int as covered_items,
       (count(*) filter (where n.payload_json ? 'grouped_into'))::int as member_rows,
       (count(*) filter (where n.payload_json ? 'grouped_into'
                           and d.status = 'suppressed'
                           and d.error_text like 'grouped\\_into\\_letter:%%'))::int
           as members_suppressed,
       (count(*) filter (where n.payload_json ? 'grouped_into'
                           and d.status = 'sent'))::int as members_sent
  from app.notifications as n
  left join app.notification_deliveries as d
    on d.notification_id = n.id and d.channel = 'email'
 where n.type = 'intro_lesson_email'
   and n.created_at >= %(since)s::timestamptz
"""

F5_SQL = """
with unlocks as (
  select ce.id as enrollment_id, ela.user_id, ela.lesson_id
    from app.enrollment_lesson_access as ela
    join app.course_enrollments as ce
      on ce.user_id = ela.user_id and ce.course_id = ela.course_id
     and ce.source = 'intro'
    join app.courses as c
      on c.id = ela.course_id
     and c.required_enrollment_source = 'intro'
     and c.visibility = 'public'
   where ela.grant_source = any(%(drip_sources)s::text[])
     and ela.granted_at >= %(since)s::timestamptz
     and ela.granted_at <= now() - interval '48 hours'
     and (exists (select 1 from app.lesson_first_opens as f
                   where f.user_id = ela.user_id and f.course_id = ela.course_id
                     and f.first_opened_at < ela.granted_at)
          or exists (select 1 from app.lesson_completions as lc
                      where lc.user_id = ela.user_id and lc.course_id = ela.course_id
                        and lc.completion_source = 'manual'
                        and lc.completed_at < ela.granted_at))
     and not exists (select 1 from app.lesson_first_opens as f
                      where f.user_id = ela.user_id and f.course_id = ela.course_id
                        and f.first_opened_at >= ela.granted_at
                        and f.first_opened_at < ela.granted_at + interval '48 hours')
)
select count(*)::int as unlocks,
       (count(*) filter (where not {LETTER_ABOUT_U}))::int as without_letter,
       (count(distinct u.user_id) filter (where not {LETTER_ABOUT_U}))::int
           as learners_without_letter
  from unlocks as u
""".replace(
    "{LETTER_ABOUT_U}",
    # Include both unlock and return messages for this unlock.
    """(exists (select 1 from app.notifications as n
                  where n.dedup_key = 'intro_lesson_email:' || u.enrollment_id::text || ':'
                                      || u.lesson_id::text || ':unlocked')
        or exists (select 1 from app.notifications as n
                    where n.user_id = u.user_id and n.type = 'intro_lesson_email'
                      and n.payload_json ->> 'occasion' = %(catch_up)s
                      and n.payload_json ->> 'enrollment_id' = u.enrollment_id::text
                      and n.payload_json ->> 'lesson_id' = u.lesson_id::text))""",
)

F6_SQL = """
with covered as (
  select n.user_id,
         coalesce((n.payload_json ->> 'grouped_into')::uuid, n.id) as letter_id,
         case when n.payload_json ->> 'occasion' = 'reminder' then 'reminder'
              else 'lesson_waiting' end as occasion,
         n.payload_json ->> 'occasion' = %(catch_up)s as is_catch_up,
         unlock.granted_at as unlocked_at
    from app.notifications as n
   cross join lateral (
     select min(ela.granted_at) as granted_at
       from app.enrollment_lesson_access as ela
      where ela.user_id = n.user_id
        and ela.lesson_id = (n.payload_json ->> 'lesson_id')::uuid
   ) as unlock
   where n.type = 'intro_lesson_email'
     and n.created_at >= %(since)s::timestamptz
     and unlock.granted_at is not null
     and {REACHED_N}
),
pairs as (
  select a.user_id,
         abs(extract(epoch from (b.unlocked_at - a.unlocked_at))) as seconds_apart,
         (a.is_catch_up or b.is_catch_up) as with_catch_up
    from covered as a
    join covered as b
      on b.user_id = a.user_id
     and b.occasion = a.occasion
     and b.letter_id > a.letter_id
     and b.unlocked_at >= a.unlocked_at - %(gather_window)s::interval
     and b.unlocked_at <= a.unlocked_at + %(gather_window)s::interval
)
select (count(*) filter (where seconds_apart
                           <= extract(epoch from %(same_drip_run)s::interval)))::int
           as same_run_pairs,
       (count(distinct user_id) filter (where seconds_apart
                           <= extract(epoch from %(same_drip_run)s::interval)))::int
           as same_run_learners,
       count(*)::int as within_window_pairs,
       count(distinct user_id)::int as within_window_learners,
       (count(*) filter (where with_catch_up))::int as catch_up_pairs
  from pairs
""".replace("{REACHED_N}", letter_reached_sql("n"))

F7_SQL = """
with letters as (
  select n.id, n.user_id, n.type, {REACHED_AT_N} as reached_at,
         n.type = 'intro_lesson_email'
           and n.payload_json ->> 'occasion' = %(catch_up)s as is_catch_up
    from app.notifications as n
   where n.type = any(%(intro_letter_types)s::text[])
     and n.payload_json ->> 'grouped_into' is null
     and n.created_at >= %(since)s::timestamptz - %(lookback)s::interval
),
close_after as (
  select b.user_id, b.type, b.is_catch_up
    from letters as b
   where b.reached_at >= %(since)s::timestamptz
     and exists (select 1
                   from letters as a
                  where a.user_id = b.user_id
                    and a.id <> b.id
                    and a.reached_at is not null
                    and a.reached_at > b.reached_at - %(gap)s::interval
                    and (a.reached_at < b.reached_at
                         or (a.reached_at = b.reached_at and a.id < b.id)))
)
select count(*)::int as letters,
       count(distinct user_id)::int as learners,
       (count(*) filter (where type = %(offer_type)s))::int as offer_letters,
       (count(distinct user_id) filter (where type = %(offer_type)s))::int as offer_learners,
       (count(*) filter (where is_catch_up))::int as catch_up_letters,
       (count(distinct user_id) filter (where is_catch_up))::int as catch_up_learners
  from close_after
""".replace("{REACHED_AT_N}", _REACHED_AT_N)

_READ_ONLY = "set transaction read only"

_LOOKBACK = timedelta(days=35)


def query_params(*, since: datetime) -> dict[str, Any]:
    return {
        "since": since,
        "gap": INTRO_LETTER_GAP,
        "lookback": _LOOKBACK,
        "intro_letter_types": list(INTRO_LETTER_TYPES),
        "yielding_types": list(YIELDING_LETTER_TYPES),
        "offer_type": OFFER_LETTER_TYPE,
        "design_limit": DESIGN_LIMIT_PER_7_DAYS,
        "drip_sources": list(DRIP_GRANT_SOURCES),
        "gather_window": LETTER_GATHER_WINDOW,
        "same_drip_run": SAME_DRIP_RUN,
        "catch_up": CATCH_UP_OCCASION,
    }


def build_report(
    *,
    since: datetime,
    f1_limited: tuple[Any, ...],
    f1_all: tuple[Any, ...],
    f2: tuple[Any, ...],
    f3_rows: Iterable[tuple[Any, ...]],
    f3_most_rows: Iterable[tuple[Any, ...]],
    f4: tuple[Any, ...],
    f5: tuple[Any, ...],
    f6: tuple[Any, ...],
    f7: tuple[Any, ...],
) -> dict[str, Any]:
    """Summarize the query results using counts only."""
    learners, most, p90, over_limit = (int(value or 0) for value in f1_limited)
    all_learners, all_most, all_p90, _ = (int(value or 0) for value in f1_all)
    violations, violating_learners = (int(value or 0) for value in f2)
    grouped, covered, members, members_suppressed, members_sent = (
        int(value or 0) for value in f4
    )
    unlocks, without_letter, learners_without_letter = (int(value or 0) for value in f5)
    same_run_pairs, same_run_learners, window_pairs, window_learners, catch_up_pairs = (
        int(value or 0) for value in f6
    )
    (
        close_letters,
        close_learners,
        close_offers,
        close_offer_learners,
        close_catch_ups,
        close_catch_up_learners,
    ) = (int(value or 0) for value in f7)
    weeks: dict[str, dict[str, Any]] = {}
    for week, letter_type, sent, control, pending, week_learners in f3_rows:
        entry = weeks.setdefault(str(week), {"week": str(week), "types": {}})
        entry["types"][str(letter_type)] = {
            "sent": int(sent or 0),
            "control": int(control or 0),
            "pending": int(pending or 0),
            "learners": int(week_learners or 0),
        }
    for week, week_learners, most_per_learner in f3_most_rows:
        entry = weeks.setdefault(str(week), {"week": str(week), "types": {}})
        entry["learners_sent_to"] = int(week_learners or 0)
        entry["most_per_learner"] = int(most_per_learner or 0)

    checks = [
        {
            "id": "F1",
            "question": "flest lektions- och startbrev till en elev inom rullande "
            "sju dygn",
            "ok": over_limit == 0,
            "count": most,
            "expected": f"<= {DESIGN_LIMIT_PER_7_DAYS}",
            "learners": learners,
            "p90": p90,
            "over_limit": over_limit,
        },
        {
            "id": "F2",
            "question": "lektions- och startbrev skapade medan ett annat introbrev "
            "var på väg eller mindre än 20 timmar efter att det nådde henne",
            "ok": violations == 0,
            "count": violations,
            "expected": "0",
            "learners": violating_learners,
        },
        {
            "id": "F4",
            "question": "rader i ett samlat brev som skickades själva",
            "ok": members_sent == 0,
            "count": members_sent,
            "expected": "0",
        },
        {
            "id": "F6",
            "question": "olika lektionsbrev om upplåsningar i samma droppkörning",
            "ok": same_run_pairs == 0,
            "count": same_run_pairs,
            "expected": "0",
            "learners": same_run_learners,
        },
    ]
    return {
        "check": CHECK_NAME,
        "since": since.isoformat(),
        "design_limit_per_7_days": DESIGN_LIMIT_PER_7_DAYS,
        "ok": all(check["ok"] for check in checks),
        "checks": checks,
        # Report for information only.
        "all_intro_letters_in_7_days": {
            "learners": all_learners,
            "max": all_most,
            "p90": all_p90,
        },
        "grouped": {
            "letters": grouped,
            "covered_items": covered,
            "member_rows": members,
            "members_suppressed": members_suppressed,
        },
        "unlocks_without_letter": {
            "unlocks": unlocks,
            "without_letter": without_letter,
            "learners": learners_without_letter,
        },
        "separate_letters_within_gather_window": {
            "pairs": window_pairs,
            "learners": window_learners,
            "catch_up_pairs": catch_up_pairs,
        },
        "letters_within_20_hours": {
            "letters": close_letters,
            "learners": close_learners,
            "offer_letters": close_offers,
            "offer_learners": close_offer_learners,
            "catch_up_letters": close_catch_ups,
            "catch_up_learners": close_catch_up_learners,
        },
        "weeks": [weeks[key] for key in sorted(weeks)],
    }


def _run_all(execute_one, execute_all, *, since: datetime) -> dict[str, Any]:
    params = query_params(since=since)
    f1_limited = execute_one(F1_SQL, params | {"types": list(YIELDING_LETTER_TYPES)})
    f1_all = execute_one(F1_SQL, params | {"types": list(INTRO_LETTER_TYPES)})
    return {
        "f1_limited": f1_limited,
        "f1_all": f1_all,
        "f2": execute_one(F2_SQL, params),
        "f3_rows": execute_all(F3_SQL, params),
        "f3_most_rows": execute_all(F3_MOST_SQL, params),
        "f4": execute_one(F4_SQL, params),
        "f5": execute_one(F5_SQL, params),
        "f6": execute_one(F6_SQL, params),
        "f7": execute_one(F7_SQL, params),
    }


def evaluate_sync(conn: Any, *, since: datetime) -> dict[str, Any]:
    """Run the queries synchronously and always roll back the read transaction."""
    try:
        with conn.cursor() as cur:
            cur.execute(_READ_ONLY)

            def _one(sql: str, params: dict[str, Any]) -> tuple[Any, ...]:
                cur.execute(sql, params)
                return tuple(cur.fetchone())

            def _all(sql: str, params: dict[str, Any]) -> list[tuple[Any, ...]]:
                cur.execute(sql, params)
                return [tuple(row) for row in cur.fetchall()]

            rows = _run_all(_one, _all, since=since)
    finally:
        conn.rollback()
    return build_report(since=since, **rows)


class _Raw(str):
    """Insert this SQL fragment verbatim."""


def _sql_literal(value: Any) -> str:
    """Format a parameter as a literal for SQL editor output."""
    if isinstance(value, _Raw):
        return f"({value})"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, timedelta):
        seconds = int(value.total_seconds())
        if seconds % 86400 == 0:
            return f"interval '{seconds // 86400} days'"
        if seconds % 3600 == 0:
            return f"interval '{seconds // 3600} hours'"
        if seconds % 60 == 0:
            return f"interval '{seconds // 60} minutes'"
        return f"interval '{seconds} seconds'"
    if isinstance(value, datetime):
        return "'" + value.isoformat() + "'"
    if isinstance(value, (list, tuple)):
        return "array[" + ", ".join(_sql_literal(item) for item in value) + "]"
    return "'" + str(value).replace("'", "''") + "'"


def print_sql(*, days: int = 35) -> str:
    """Render the queries with literal parameters for the SQL editor."""
    params = query_params(since=datetime.now()) | {
        "since": _Raw(f"now() - interval '{int(days)} days'")
    }
    literals = {name: _sql_literal(value) for name, value in params.items()}
    parts = []
    for name, sql, extra in (
        ("F1 lektions- och startbrev", F1_SQL, {"types": list(YIELDING_LETTER_TYPES)}),
        ("F1 alla tre typerna, bara rapport", F1_SQL, {"types": list(INTRO_LETTER_TYPES)}),
        ("F2 (violations ska vara 0)", F2_SQL, {}),
        ("F3 per vecka och typ", F3_SQL, {}),
        ("F3 flest per elev och vecka", F3_MOST_SQL, {}),
        ("F4 samlade brev (members_sent ska vara 0)", F4_SQL, {}),
        ("F5 upplåsningar utan brev, bara rapport", F5_SQL, {}),
        ("F6 samma sak (same_run_pairs ska vara 0)", F6_SQL, {}),
        ("F7 brev inom 20 timmar, bara rapport", F7_SQL, {}),
    ):
        values = literals | {key: _sql_literal(value) for key, value in extra.items()}
        # Match psycopg substitution for named parameters and escaped percent signs.
        parts.append(f"-- {name}\n{(sql % values).strip()};\n")
    return "\n".join(parts)


__all__ = [
    "CATCH_UP_OCCASION",
    "CATCH_UP_WEEK_LABEL",
    "CHECK_NAME",
    "DESIGN_LIMIT_PER_7_DAYS",
    "DRIP_GRANT_SOURCES",
    "F1_SQL",
    "F2_SQL",
    "F3_MOST_SQL",
    "F3_SQL",
    "F4_SQL",
    "F5_SQL",
    "F6_SQL",
    "F7_SQL",
    "INTRO_LETTER_GAP",
    "INTRO_LETTER_TYPES",
    "LETTER_GATHER_WINDOW",
    "LETTER_REACHED_AT_SQL",
    "LETTER_REACHED_SQL",
    "OFFER_LETTER_TYPE",
    "SAME_DRIP_RUN",
    "YIELDING_LETTER_TYPES",
    "build_report",
    "evaluate_sync",
    "letter_reached_at_sql",
    "letter_reached_sql",
    "print_sql",
    "query_params",
]
