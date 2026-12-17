#!/usr/bin/env python3
"""Check the intro enrollment basis invariant. Use an isolated test database."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ENV = REPO_ROOT / ".env"

sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.services import intro_enrollment_basis_invariant as invariant  # noqa: E402

CHECK_NAME = invariant.CHECK_NAME


def resolve_dsn(explicit: str | None) -> str:
    if explicit:
        return explicit
    if os.environ.get("SUPABASE_DB_URL"):
        return os.environ["SUPABASE_DB_URL"]
    try:
        for line in DEFAULT_ENV.read_text(encoding="utf-8").splitlines():
            if line.startswith("SUPABASE_DB_URL="):
                value = line.split("=", 1)[1].strip()
                if value:
                    return value
    except OSError:
        pass
    print(
        f"{CHECK_NAME}: FAIL - missing DSN. Set SUPABASE_DB_URL or use --dsn",
        file=sys.stderr,
    )
    raise SystemExit(2)


def print_sql() -> None:
    print("-- B (course, title, enrollment, no lessons, retired lesson)")
    print(f"{invariant.MISSING_SQL.strip()};\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check introductory enrollments for missing lesson records. Read only.",
    )
    parser.add_argument("--dsn", help="Database URL. Defaults to SUPABASE_DB_URL or its value in .env.")
    parser.add_argument("--json", action="store_true", help="Print a JSON report.")
    parser.add_argument(
        "--sql", action="store_true", help="Print the SQL query and exit."
    )
    args = parser.parse_args(argv)

    if args.sql:
        print_sql()
        return 0

    dsn = resolve_dsn(args.dsn)
    try:
        import psycopg

        with psycopg.connect(dsn, connect_timeout=10) as conn:
            report = invariant.evaluate_sync(conn)
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001 - only report the exception class and SQLSTATE
        print(
            f"{CHECK_NAME}: FAIL - could not read the database: "
            f"{type(exc).__name__} {getattr(exc, 'sqlstate', '') or ''}".rstrip(),
            file=sys.stderr,
        )
        return 2

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        mark = "ok  " if report["ok"] else "FAIL"
        print(f"{mark}  B: {report['question']}")
        print(
            f"      {report['missing_rows']}"
            + (f", md5 {report['missing_md5']}" if report["missing_md5"] else "")
            + f" (expected: {report['expected']})"
        )
        for course in report["per_course"]:
            print(
                f"      {course['course_id'][:8]}  {course['course_title'][:40]:40}  "
                f"{course['rows']:5} missing lesson records, {course['capture_refusable']} "
                "cannot be captured"
            )
        print()
        if report["ok"]:
            print(f"{CHECK_NAME}: OK - all introductory enrollments have lesson records")
        else:
            print(
                f"{CHECK_NAME}: FAIL - {report['missing_rows']} introductory enrollments missing "
                f"lesson records across {len(report['per_course'])} courses, md5 "
                f"{report['missing_md5']}. {report['capture_refusable_rows']} "
                "cannot be captured",
                file=sys.stderr,
            )
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
