#!/usr/bin/env python3
"""Check the intro letter frequency. Use an isolated test database."""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, time, timedelta, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ENV = REPO_ROOT / ".env"
DEFAULT_DAYS = 35

sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.services import intro_letter_frequency as frequency  # noqa: E402

CHECK_NAME = frequency.CHECK_NAME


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


def resolve_since(*, since: str | None, days: int, now: datetime) -> datetime:
    if since:
        parsed = datetime.combine(
            datetime.strptime(since, "%Y-%m-%d").date(), time(0, 0), tzinfo=timezone.utc
        )
        return parsed
    return now - timedelta(days=days)


# Report catch-up messages separately in the weekly counts.
_TYPE_LABELS = {
    "intro_offer_email": "offer",
    "intro_lesson_email": "lesson",
    frequency.CATCH_UP_WEEK_LABEL: "lesson catch_up",
    "intro_start_email": "start",
}


def _print_report(report: dict) -> None:
    for check in report["checks"]:
        mark = "ok  " if check["ok"] else "FAIL"
        print(f"{mark}  {check['id']}: {check['question']}")
        detail = f"{check['count']} (expected: {check['expected']})"
        if check["id"] == "F1":
            detail += (
                f"; {check['learners']} learners, p90 {check['p90']}, "
                f"{check['over_limit']} above the limit"
            )
        elif check["id"] in ("F2", "F6"):
            detail += f"; {check['learners']} learners"
        print(f"      {detail}")
    all_letters = report["all_intro_letters_in_7_days"]
    print(
        "report  all three message types within seven days: "
        f"maximum {all_letters['max']}, p90 {all_letters['p90']}, "
        f"{all_letters['learners']} learners"
    )
    grouped = report["grouped"]
    print(
        f"report  F4: {grouped['letters']} combined emails covered {grouped['covered_items']} "
        f"courses. {grouped['members_suppressed']} of {grouped['member_rows']} rows "
        "were completed as part of a combined email"
    )
    separate = report["separate_letters_within_gather_window"]
    print(
        f"report  F6: {separate['pairs']} pairs of separate emails for lessons unlocked "
        f"within 24 hours of one another ({separate['learners']} learners), including "
        f"{separate['catch_up_pairs']} with a catch-up email"
    )
    close = report["letters_within_20_hours"]
    print(
        f"report  F7: {close['letters']} introductory emails reached a learner less than 20 hours "
        f"after a previous message ({close['learners']} learners), including {close['offer_letters']} "
        f"offer emails ({close['offer_learners']} learners) and "
        f"{close['catch_up_letters']} catch-up emails ({close['catch_up_learners']} "
        "learners, expected 0)"
    )
    unlocks = report["unlocks_without_letter"]
    print(
        f"report  F5: {unlocks['without_letter']} of {unlocks['unlocks']} lesson unlocks in "
        f"started courses had no associated email ({unlocks['learners']} learners, upper bound)"
    )
    for week in report["weeks"]:
        types = ", ".join(
            f"{_TYPE_LABELS.get(name, name)} {values['sent']}"
            + (f" (+{values['control']} control)" if values["control"] else "")
            + (f" (+{values['pending']} pending)" if values["pending"] else "")
            for name, values in sorted(week["types"].items())
        )
        print(
            f"week {week['week']}: {types or '-'}; "
            f"{week.get('learners_sent_to', 0)} learners, "
            f"maximum per learner {week.get('most_per_learner', 0)}"
        )


def _utf8_stdout() -> None:

    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
        except (AttributeError, ValueError):
            pass


def main(argv: list[str] | None = None) -> int:
    _utf8_stdout()
    parser = argparse.ArgumentParser(
        description="Count introductory emails per learner. Read only.",
    )
    parser.add_argument("--dsn", help="Database URL. Defaults to SUPABASE_DB_URL or its value in .env.")
    parser.add_argument("--json", action="store_true", help="Print a JSON report.")
    parser.add_argument("--sql", action="store_true", help="Print the SQL queries and exit.")
    parser.add_argument(
        "--days",
        type=int,
        default=DEFAULT_DAYS,
        help=f"Days to look back (default {DEFAULT_DAYS})",
    )
    parser.add_argument("--since", help="Start date, inclusive, in UTC (YYYY-MM-DD). Overrides --days.")
    args = parser.parse_args(argv)

    if args.sql:
        print(frequency.print_sql(days=max(1, args.days)))
        return 0

    since = resolve_since(
        since=args.since, days=max(1, args.days), now=datetime.now(timezone.utc)
    )
    dsn = resolve_dsn(args.dsn)
    try:
        import psycopg

        with psycopg.connect(dsn, connect_timeout=10) as conn:
            report = frequency.evaluate_sync(conn, since=since)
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
        _print_report(report)
        print()
        if failed:
            print(
                f"{CHECK_NAME}: FAIL - {len(failed)} of {len(report['checks'])} "
                "checks failed",
                file=sys.stderr,
            )
        else:
            print(f"{CHECK_NAME}: OK - {len(report['checks'])} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
