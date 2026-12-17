#!/usr/bin/env python3
"""Check the recording lifecycle invariant. Use an isolated test database."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ENV = REPO_ROOT / ".env"

sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.services import recording_lifecycle_invariant as invariant  # noqa: E402

CHECK_NAME = invariant.CHECK_NAME
NAMES = {
    "working": "processing or queued",
    "in_progress": "in progress",
    "stopped": "stopped",
    "overdue": "overdue",
    "rejected": "cannot restart",
    "older": f"stopped or overdue for recordings older than {invariant.WATCHED_DAYS} days",
}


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


async def read(dsn: str) -> tuple[str, list[dict]]:
    import psycopg

    async with await psycopg.AsyncConnection.connect(dsn, connect_timeout=10) as conn:
        asked = f"{conn.info.dbname} on {conn.info.host or 'this computer'}"
        return asked, await invariant.read_lessons(conn)


def rendered_sql() -> str:
    values = {
        name: str(value).lower() for name, value in invariant.parameters().items()
    }
    for name, value in values.items():
        values[name] = f"{value} /* {name} */"
    return invariant.LESSONS_SQL.strip() % values


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check for recorded lessons without replay. Read only.",
    )
    parser.add_argument("--dsn", help="Database URL. Defaults to SUPABASE_DB_URL or its value in .env.")
    parser.add_argument("--json", action="store_true", help="Print a JSON report.")
    parser.add_argument(
        "--ids", action="store_true", help="Include identifiers for restarting processing."
    )
    parser.add_argument(
        "--fore-release",
        action="store_true",
        help="Check whether any lesson is currently being processed.",
    )
    parser.add_argument(
        "--sql", action="store_true", help="Print the SQL query and exit."
    )
    args = parser.parse_args(argv)

    if args.sql:
        print(f"{rendered_sql()};")
        return 0

    dsn = resolve_dsn(args.dsn)
    try:
        asked, rows = asyncio.run(read(dsn))
    except Exception as exc:  # noqa: BLE001 - only report the exception class and SQLSTATE
        print(
            f"{CHECK_NAME}: FAIL - could not read the database: "
            f"{type(exc).__name__} {getattr(exc, 'sqlstate', '') or ''}".rstrip(),
            file=sys.stderr,
        )
        return 2

    report = invariant.build_report(rows)
    passed = not report["working"] if args.fore_release else report["ok"]
    if args.json:
        report["database"] = asked
        if args.ids:
            report["lessons"] = rows
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if passed else 1

    print(f"database: {asked}")
    for key, name in NAMES.items():
        print(f"{name}: {report[key]}")
    for row in rows if args.ids else ():
        now = ", currently processing" if row["working"] else ""
        print(
            f"  {row['recording_id'] or 'unknown recording'}  {row['stage']}"
            f"  {NAMES[row['standing']]}{now}"
            f"  {row['hours']} h  {row['subject_id'] or '-'}"
        )
    if args.fore_release:
        answer = "no work will be interrupted" if passed else "wait for lesson processing to finish"
        print(f"before release: {answer}")
    elif passed:
        print(f"{CHECK_NAME}: OK")
    else:
        steps = ", ".join(f"{key} {n}" for key, n in report["stages"].items())
        print(
            f"{CHECK_NAME}: FAIL - {steps}, oldest {report['oldest_hours']} h, "
            f"md5 {report['md5']}",
            file=sys.stderr,
        )
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
