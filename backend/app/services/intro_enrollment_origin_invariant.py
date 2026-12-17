
from __future__ import annotations

import hashlib
from typing import Any, Iterable

CHECK_NAME = "intro-enrollment-origin-invariant"
LOG_EVENT_VIOLATION = "INTRO_ORIGIN_INVARIANT_VIOLATION"

ACCEPTED_HISTORICAL_ENROLLMENT_IDS: frozenset[str] = frozenset(
    {
        "ed88db8c-8656-5013-8c8c-9a4604b86558",
        "8ad1f62c-821c-5f5d-95db-4577ecc76cc7",
        "8b8379e9-fbcf-5a44-b0ae-b49bfd604749",
        "9ab8d7a1-a01c-59a0-8cd1-3aa88388f11b",
        "55cbdb20-425f-5b04-9f4a-ddb3629d4ff4",
        "4efd1240-90dd-5d0e-9692-03db8c204295",
    }
)

EXPECTED_FUNCTION_SOURCE_MD5: dict[str, str] = {
    # Match the enrollment origin and active lessons defined in baseline slot 0180.
    "canonical_create_course_enrollment": "297b4fecea7b7c8d528a2f54cafd4274",
    # V2_0149_intro_final_unlock_timeout_day_start.sql
    "intro_enrollment_end_state": "62a75e3a8f5d1177950e39ced7de3829",
    # V2_0005_lessons_content_and_access.sql
    "enforce_course_enrollments_canonical_contract": (
        "ba488fe9967e40f29cc877e9b4425678"
    ),
}

_TEACHER_IMPORT_NEAR_ROW = """
    exists (
      select 1
        from app.teacher_student_import_recipients as r
        join app.teacher_student_import_batches as ib
          on ib.batch_id = r.batch_id
       where r.applied_user_id = e.user_id
         and ib.intro_course_id = e.course_id
         and r.applied_at between e.granted_at - interval '10 minutes'
                              and e.granted_at + interval '10 minutes'
    )
"""

# Return the ID and both classifications for each match.
SD_SQL = f"""
with explicit_intro as (
  select ce.id, ce.user_id, ce.course_id, ce.granted_at
    from app.course_enrollments as ce
   where ce.source = 'intro'::app.course_enrollment_source
     and ce.enrollment_origin = 'explicit'::app.course_enrollment_origin
),
classified as (
  select e.id,
         not exists (
           select 1
             from app.intro_enrollment_lesson_basis as b
            where b.intro_enrollment_id = e.id
         ) as without_basis,
         (
           exists (
             select 1
               from app.membership_tier_elections as t
              where t.user_id = e.user_id
                and t.elected_at between e.granted_at - interval '5 seconds'
                                     and e.granted_at + interval '1 second'
           )
           or exists (
             select 1
               from app.memberships as m
              where m.user_id = e.user_id
                and (
                  m.effective_at between e.granted_at - interval '5 seconds'
                                     and e.granted_at + interval '1 second'
                  or m.created_at between e.granted_at - interval '5 seconds'
                                      and e.granted_at + interval '1 second'
                )
           )
         ) as near_activation,
         {_TEACHER_IMPORT_NEAR_ROW} as teacher_import
    from explicit_intro as e
)
select id::text, without_basis, near_activation
  from classified
 where (without_basis or near_activation)
   and not teacher_import
 order by id
"""

I1_SQL = """
with ongoing as (
  select ce.user_id
    from app.course_enrollments as ce
    join app.courses as c
      on c.id = ce.course_id
   where c.required_enrollment_source = 'intro'::app.course_enrollment_source
     and ce.source = c.required_enrollment_source
     and ce.enrollment_origin = 'explicit'::app.course_enrollment_origin
     and not exists (
       select 1
         from app.teacher_student_import_recipients as r
         join app.teacher_student_import_batches as ib
           on ib.batch_id = r.batch_id
        where r.applied_user_id = ce.user_id
          and ib.intro_course_id = ce.course_id
     )
     and (
       select s.ended_at
         from app.intro_enrollment_end_state(ce.user_id, ce.course_id) as s
     ) is null
),
accounts as (
  select user_id
    from ongoing
   group by user_id
  having count(*) >= 2
)
select count(*)::int,
       coalesce(md5(string_agg(user_id::text, ',' order by user_id)), '')
  from accounts
"""

T_SQL = """
with picks as (
  select distinct on (c.teacher_id)
         c.teacher_id,
         c.id as course_id
    from app.courses as c
   where c.visibility = 'public'::app.course_visibility
     and c.content_ready is true
     and c.required_enrollment_source = 'intro'::app.course_enrollment_source
     and exists (
       select 1
         from app.lessons as l
        where l.course_id = c.id
          and l.retired = false
     )
   order by c.teacher_id, c.created_at asc, c.id asc
),
gaps as (
  select s.user_id, p.teacher_id
    from app.auth_subjects as s
   cross join picks as p
   where app.has_active_membership(s.user_id)
     and not exists (
       select 1
         from app.course_enrollments as ce
         join app.courses as c2
           on c2.id = ce.course_id
        where ce.user_id = s.user_id
          and c2.teacher_id = p.teacher_id
          and c2.required_enrollment_source =
              'intro'::app.course_enrollment_source
          and ce.source = c2.required_enrollment_source
     )
)
select count(*)::int, count(distinct user_id)::int
  from gaps
"""

_WATCHED_FUNCTIONS = ", ".join(
    f"'{name}'" for name in sorted(EXPECTED_FUNCTION_SOURCE_MD5)
)

# Include all function overloads so an additional signature is detectable.
G_SQL = f"""
select p.proname::text, md5(p.prosrc)
  from pg_catalog.pg_proc as p
  join pg_catalog.pg_namespace as n
    on n.oid = p.pronamespace
 where n.nspname = 'app'
   and p.proname in ({_WATCHED_FUNCTIONS})
 order by 1, 2
"""

_READ_ONLY = "set transaction read only"


def md5_of_ids(ids: Iterable[str]) -> str:
    """Compute the MD5 digest of the comma-separated, sorted lowercase IDs."""
    ordered = sorted(str(value) for value in ids)
    if not ordered:
        return ""
    return hashlib.md5(",".join(ordered).encode("utf-8")).hexdigest()


def build_report(
    *,
    sd_rows: Iterable[tuple[Any, ...]],
    i1_row: tuple[Any, ...],
    t_row: tuple[Any, ...],
    g_rows: Iterable[tuple[Any, ...]],
) -> dict[str, Any]:
    """Summarize the query results using counts and MD5 digests only."""
    s_ids: set[str] = set()
    d_ids: set[str] = set()
    for enrollment_id, without_basis, near_activation in sd_rows:
        if without_basis:
            s_ids.add(str(enrollment_id))
        if near_activation:
            d_ids.add(str(enrollment_id))
    found = s_ids | d_ids
    accepted_seen = found & ACCEPTED_HISTORICAL_ENROLLMENT_IDS
    unexpected = found - ACCEPTED_HISTORICAL_ENROLLMENT_IDS
    s_unexpected = s_ids - ACCEPTED_HISTORICAL_ENROLLMENT_IDS
    d_unexpected = d_ids - ACCEPTED_HISTORICAL_ENROLLMENT_IDS

    i1_accounts = int(i1_row[0] or 0)
    i1_md5 = str(i1_row[1] or "")

    t_rows = int(t_row[0] or 0)
    t_accounts = int(t_row[1] or 0)

    actual_md5: dict[str, list[str]] = {}
    for proname, source_md5 in g_rows:
        actual_md5.setdefault(str(proname), []).append(str(source_md5))
    g_changed = sorted(
        name
        for name, expected in EXPECTED_FUNCTION_SOURCE_MD5.items()
        if actual_md5.get(name) != [expected]
    )

    checks = [
        {
            "id": "S",
            "question": "explicit-introrader utan lektionsunderlag, inte import "
            "(utöver den godkända historiken)",
            "ok": not s_unexpected,
            "count": len(s_unexpected),
            "md5": md5_of_ids(s_unexpected),
            "expected": "0",
        },
        {
            "id": "D",
            "question": "explicit-introrader, inte import, skrivna högst 5 s "
            "efter medlemskap eller nivåval",
            "ok": not d_unexpected,
            "count": len(d_unexpected),
            "md5": md5_of_ids(d_unexpected),
            "expected": "0",
        },
        {
            "id": "I1",
            "question": "konton med minst två pågående explicit-introrader, "
            "importer oräknade",
            "ok": i1_accounts == 0,
            "count": i1_accounts,
            "md5": i1_md5,
            "expected": "0",
        },
        {
            "id": "G",
            "question": "grinden, slutderivationen och tabellens trigger i "
            "databasen är repots",
            "ok": not g_changed,
            "count": len(g_changed),
            "changed_functions": g_changed,
            "actual_md5": {name: actual_md5.get(name, []) for name in sorted(EXPECTED_FUNCTION_SOURCE_MD5)},
            "expected": "0 avvikande funktioner",
        },
    ]
    return {
        "check": CHECK_NAME,
        "ok": all(check["ok"] for check in checks),
        "checks": checks,
        "unexpected_rows": len(unexpected),
        "unexpected_md5": md5_of_ids(unexpected),
        "accepted_historical_seen": len(accepted_seen),
        "accepted_historical_total": len(ACCEPTED_HISTORICAL_ENROLLMENT_IDS),
        # Coverage gaps are informational.
        "coverage_gap_rows": t_rows,
        "coverage_gap_accounts": t_accounts,
    }


def log_fields(report: dict[str, Any]) -> dict[str, Any]:
    """Log counts and digests without record identifiers."""
    fields: dict[str, Any] = {
        "intro_origin_unexpected_rows": report["unexpected_rows"],
        "intro_origin_unexpected_md5": report["unexpected_md5"],
        "intro_origin_accepted_historical_seen": report["accepted_historical_seen"],
        "intro_origin_coverage_gap_rows": report["coverage_gap_rows"],
        "intro_origin_coverage_gap_accounts": report["coverage_gap_accounts"],
        "intro_origin_failed_checks": [
            check["id"] for check in report["checks"] if not check["ok"]
        ],
    }
    for check in report["checks"]:
        key = check["id"].lower()
        fields[f"intro_origin_{key}_count"] = check["count"]
        if "md5" in check:
            fields[f"intro_origin_{key}_md5"] = check["md5"]
    return fields


async def evaluate_async(conn: Any) -> dict[str, Any]:
    """Read with async psycopg in a transaction that always rolls back."""
    try:
        async with conn.cursor() as cur:
            await cur.execute(_READ_ONLY)
            await cur.execute(SD_SQL)
            sd_rows = await cur.fetchall()
            await cur.execute(I1_SQL)
            i1_row = await cur.fetchone()
            await cur.execute(T_SQL)
            t_row = await cur.fetchone()
            await cur.execute(G_SQL)
            g_rows = await cur.fetchall()
    finally:
        await conn.rollback()
    return build_report(sd_rows=sd_rows, i1_row=i1_row, t_row=t_row, g_rows=g_rows)


def evaluate_sync(conn: Any) -> dict[str, Any]:
    """Run the same queries synchronously for the script."""
    try:
        with conn.cursor() as cur:
            cur.execute(_READ_ONLY)
            cur.execute(SD_SQL)
            sd_rows = cur.fetchall()
            cur.execute(I1_SQL)
            i1_row = cur.fetchone()
            cur.execute(T_SQL)
            t_row = cur.fetchone()
            cur.execute(G_SQL)
            g_rows = cur.fetchall()
    finally:
        conn.rollback()
    return build_report(sd_rows=sd_rows, i1_row=i1_row, t_row=t_row, g_rows=g_rows)


async def evaluate_with_pool(pool: Any) -> dict[str, Any]:
    """Acquire a dedicated connection from the worker pool."""
    async with pool.connection() as conn:
        return await evaluate_async(conn)


__all__ = [
    "ACCEPTED_HISTORICAL_ENROLLMENT_IDS",
    "CHECK_NAME",
    "EXPECTED_FUNCTION_SOURCE_MD5",
    "LOG_EVENT_VIOLATION",
    "build_report",
    "evaluate_async",
    "evaluate_sync",
    "evaluate_with_pool",
    "log_fields",
    "md5_of_ids",
]
