#!/usr/bin/env python3
"""Check the intro enrollment origin invariant. Use an isolated test database."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ENV = REPO_ROOT / ".env"

sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.services import intro_enrollment_origin_invariant as invariant  # noqa: E402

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
    for name, sql in (
        ("S and D (ID, missing lesson records, near activation)", invariant.SD_SQL),
        ("I1 (accounts, md5)", invariant.I1_SQL),
        ("T (rows, accounts) - informational only", invariant.T_SQL),
        ("G (function, md5 of prosrc)", invariant.G_SQL),
    ):
        print(f"-- {name}")
        print(f"{sql.strip()};\n")
    print("-- Accepted historical enrollment IDs, compared as a set:")
    for enrollment_id in sorted(invariant.ACCEPTED_HISTORICAL_ENROLLMENT_IDS):
        print(f"--   {enrollment_id}")
    print("-- Expected md5 of prosrc:")
    for name, value in sorted(invariant.EXPECTED_FUNCTION_SOURCE_MD5.items()):
        print(f"--   {name} {value}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check introductory enrollment origins. Read only.",
    )
    parser.add_argument("--dsn", help="Database URL. Defaults to SUPABASE_DB_URL or its value in .env.")
    parser.add_argument("--json", action="store_true", help="Print a JSON report.")
    parser.add_argument(
        "--sql", action="store_true", help="Print the SQL queries and exit."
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

    failed = [check for check in report["checks"] if not check["ok"]]
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        for check in report["checks"]:
            mark = "ok  " if check["ok"] else "FAIL"
            detail = f"{check['count']}"
            if check.get("md5"):
                detail += f", md5 {check['md5']}"
            if check.get("changed_functions"):
                detail += f", changed: {', '.join(check['changed_functions'])}"
            print(f"{mark}  {check['id']}: {check['question']}")
            print(f"      {detail} (expected: {check['expected']})")
        print(
            f"      accepted historical enrollments: {report['accepted_historical_seen']} of "
            f"{report['accepted_historical_total']} remaining"
        )
        print(
            f"report  T: {report['coverage_gap_rows']} missing teacher rows for "
            f"{report['coverage_gap_accounts']} members"
        )
        print()
        if failed:
            print(
                f"{CHECK_NAME}: FAIL - {len(failed)} of {len(report['checks'])} "
                f"checks failed. {report['unexpected_rows']} unexpected "
                f"rows, md5 {report['unexpected_md5'] or '-'}",
                file=sys.stderr,
            )
        else:
            print(f"{CHECK_NAME}: OK - {len(report['checks'])} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
