
from __future__ import annotations

import hashlib
from typing import Any, Iterable

CHECK_NAME = "intro-enrollment-basis-invariant"
LOG_EVENT_VIOLATION = "INTRO_BASIS_INVARIANT_VIOLATION"

# List one row per missing evidence record with the corresponding rejection reason.
MISSING_SQL = """
select ce.course_id::text as course_id,
       c.title as course_title,
       ce.id::text as enrollment_id,
       not exists (
         select 1
           from app.lessons as l
          where l.course_id = ce.course_id
            and l.created_at <= ce.granted_at
            and l.retired = false
       ) as no_required_lessons,
       exists (
         select 1
           from app.lessons as l
          where l.course_id = ce.course_id
            and l.created_at <= ce.granted_at
            and l.retired = true
       ) as retired_shape_conflict
  from app.course_enrollments as ce
  join app.courses as c
    on c.id = ce.course_id
 where c.required_enrollment_source = 'intro'::app.course_enrollment_source
   and ce.source = c.required_enrollment_source
   and not exists (
     select 1
       from app.intro_enrollment_lesson_basis as b
      where b.intro_enrollment_id = ce.id
   )
 order by ce.course_id, ce.id
"""

_READ_ONLY = "set transaction read only"


def md5_of_ids(ids: Iterable[str]) -> str:
    """Compute the MD5 digest of the comma-separated, sorted lowercase IDs."""
    ordered = sorted(str(value) for value in ids)
    if not ordered:
        return ""
    return hashlib.md5(",".join(ordered).encode("utf-8")).hexdigest()


def build_report(*, missing_rows: Iterable[tuple[Any, ...]]) -> dict[str, Any]:
    """Summarize counts and digests with course IDs and titles."""
    per_course: dict[str, dict[str, Any]] = {}
    ids: list[str] = []
    refusable_ids: list[str] = []
    for course_id, course_title, enrollment_id, no_lessons, retired in missing_rows:
        key = str(course_id)
        entry = per_course.setdefault(
            key,
            {
                "course_id": key,
                "course_title": str(course_title or ""),
                "rows": 0,
                "capture_refusable": 0,
                "ids": [],
            },
        )
        entry["rows"] += 1
        entry["ids"].append(str(enrollment_id))
        ids.append(str(enrollment_id))
        if bool(no_lessons) or bool(retired):
            entry["capture_refusable"] += 1
            refusable_ids.append(str(enrollment_id))
    courses = []
    for entry in sorted(
        per_course.values(), key=lambda item: (-item["rows"], item["course_id"])
    ):
        courses.append(
            {
                "course_id": entry["course_id"],
                "course_title": entry["course_title"],
                "rows": entry["rows"],
                "capture_refusable": entry["capture_refusable"],
                "md5": md5_of_ids(entry["ids"]),
            }
        )
    return {
        "check": CHECK_NAME,
        "ok": not ids,
        "question": "introrader utan lektionsunderlag, alla dörrar och ursprung",
        "expected": "0",
        "missing_rows": len(ids),
        "missing_md5": md5_of_ids(ids),
        "capture_refusable_rows": len(refusable_ids),
        "capture_refusable_md5": md5_of_ids(refusable_ids),
        "per_course": courses,
    }


def log_fields(report: dict[str, Any]) -> dict[str, Any]:
    """Log counts, a digest and course IDs without learner identifiers."""
    return {
        "intro_basis_missing_rows": report["missing_rows"],
        "intro_basis_missing_md5": report["missing_md5"],
        "intro_basis_capture_refusable_rows": report["capture_refusable_rows"],
        "intro_basis_missing_per_course": {
            course["course_id"]: course["rows"] for course in report["per_course"]
        },
    }


async def evaluate_async(conn: Any) -> dict[str, Any]:
    """Read with async psycopg in a transaction that always rolls back."""
    try:
        async with conn.cursor() as cur:
            await cur.execute(_READ_ONLY)
            await cur.execute(MISSING_SQL)
            missing_rows = await cur.fetchall()
    finally:
        await conn.rollback()
    return build_report(missing_rows=missing_rows)


def evaluate_sync(conn: Any) -> dict[str, Any]:
    """Run the same query synchronously for the script."""
    try:
        with conn.cursor() as cur:
            cur.execute(_READ_ONLY)
            cur.execute(MISSING_SQL)
            missing_rows = cur.fetchall()
    finally:
        conn.rollback()
    return build_report(missing_rows=missing_rows)


async def evaluate_with_pool(pool: Any) -> dict[str, Any]:
    """Acquire a dedicated connection from the worker pool."""
    async with pool.connection() as conn:
        return await evaluate_async(conn)


__all__ = [
    "CHECK_NAME",
    "LOG_EVENT_VIOLATION",
    "MISSING_SQL",
    "build_report",
    "evaluate_async",
    "evaluate_sync",
    "evaluate_with_pool",
    "log_fields",
    "md5_of_ids",
]
