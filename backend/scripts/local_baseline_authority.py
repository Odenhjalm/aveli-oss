#!/usr/bin/env python3
"""Local-only Baseline V2 replay/reset authority for Aveli Phase 3."""

from __future__ import annotations

import argparse
import os
import sys
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.bootstrap import baseline_v2  # noqa: E402
from backend.scripts import local_db_authority  # noqa: E402


LOCAL_ENV_OVERRIDES = {
    "APP_ENV": "local",
    "MCP_MODE": "local",
    baseline_v2.BASELINE_MODE_ENV: baseline_v2.DEFAULT_BASELINE_MODE,
    baseline_v2.BASELINE_PROFILE_ENV: baseline_v2.LOCAL_DEV_PROFILE,
    baseline_v2.BASELINE_RESET_CLASS_ENV: baseline_v2.STATELESS_VERIFICATION_RESET_CLASS,
    baseline_v2.ALLOW_HOSTED_BASELINE_REPLAY_ENV: None,
    "AVELI_ALLOW_REMOTE_DB": None,
    "MCP_PRODUCTION_DATABASE_URL": None,
    "MCP_PRODUCTION_SUPABASE_DB_URL": None,
    "SUPABASE_DB_URL": None,
}

PROTECTED_URL_MARKERS = (
    "supabase",
    "pooler",
    "fly.dev",
    "netlify",
    "amazonaws",
    "azure",
    "googleusercontent",
)


class LocalBaselineAuthorityError(RuntimeError):
    """Raised when local Baseline V2 authority cannot be proven safely."""


@dataclass(frozen=True)
class Target:
    name: str
    database_url: str


def _target(database: str) -> Target:
    if database == local_db_authority.RUNTIME_DB:
        return Target(name=database, database_url=local_db_authority.RUNTIME_DATABASE_URL)
    if database == local_db_authority.TEST_DB:
        return Target(name=database, database_url=local_db_authority.TEST_DATABASE_URL)
    raise LocalBaselineAuthorityError(f"database is not allowlisted: {database}")


def _require_local_url(target: Target) -> None:
    parsed = urlparse(target.database_url)
    raw_url = target.database_url.lower()
    if parsed.scheme not in {"postgresql", "postgres"}:
        raise LocalBaselineAuthorityError("target URL must be PostgreSQL")
    if (parsed.hostname or "").strip().lower() != local_db_authority.HOST:
        raise LocalBaselineAuthorityError("target host must be 127.0.0.1")
    if int(parsed.port or local_db_authority.PORT) != local_db_authority.PORT:
        raise LocalBaselineAuthorityError("target port must be 5432")
    if (parsed.path or "").lstrip("/") != target.name:
        raise LocalBaselineAuthorityError("target DB name does not match URL path")
    if target.name not in local_db_authority.ALLOWED_DATABASES:
        raise LocalBaselineAuthorityError(f"database is not allowlisted: {target.name}")
    if any(marker in raw_url for marker in PROTECTED_URL_MARKERS):
        raise LocalBaselineAuthorityError("target URL contains protected remote marker")


def _run_phase_gates(target: Target) -> None:
    local_db_authority._verify_state(require_existing=True)
    local_db_authority._require_loopback_database_url(
        target.database_url,
        expected_name=target.name,
    )
    _require_local_url(target)


@contextmanager
def _local_baseline_env():
    previous = {key: os.environ.get(key) for key in LOCAL_ENV_OVERRIDES}
    try:
        for key, value in LOCAL_ENV_OVERRIDES.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        yield
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def _connect(target: Target) -> psycopg.Connection:
    _require_local_url(target)
    return psycopg.connect(target.database_url, connect_timeout=5)


def _schema_status(target: Target) -> dict[str, object]:
    with _local_baseline_env():
        with _connect(target) as conn:
            empty = baseline_v2._db_is_empty(conn)
            if empty:
                return {
                    "database": target.name,
                    "state": "empty",
                    "counts": {},
                    "schema_hash": None,
                }
            try:
                verification = baseline_v2._verify_v2_schema(conn)
            except Exception as exc:
                return {
                    "database": target.name,
                    "state": "nonempty_unverified",
                    "error": str(exc),
                    "counts": baseline_v2._schema_counts(conn),
                    "schema_hash": baseline_v2._schema_fingerprint(conn),
                }
            return {
                "database": target.name,
                "state": "verified",
                **verification,
            }


def _print_status(prefix: str, status: dict[str, object]) -> None:
    print(f"{prefix}_DB={status['database']}")
    print(f"{prefix}_STATE={status['state']}")
    schema_hash = status.get("schema_hash")
    if schema_hash:
        print(f"{prefix}_SCHEMA_HASH={schema_hash}")
    counts = status.get("counts")
    if counts:
        print(f"{prefix}_COUNTS={counts}")
    error = status.get("error")
    if error:
        print(f"{prefix}_ERROR={error}")


def command_safety_check(args: argparse.Namespace) -> int:
    target = _target(args.database)
    _run_phase_gates(target)
    baseline_v2.verify_v2_lock()
    status = _schema_status(target)
    _print_status("LOCAL_BASELINE_CHECK", status)
    print("LOCAL_BASELINE_AUTHORITY=PASS")
    return 0


def command_replay(args: argparse.Namespace) -> int:
    target = _target(args.database)
    _run_phase_gates(target)
    with _local_baseline_env():
        status = baseline_v2.ensure_v2_baseline(target.database_url)
    _print_status("LOCAL_BASELINE_REPLAY", {"database": target.name, **status})
    print("LOCAL_BASELINE_REPLAY=PASS")
    return 0


def command_reset(args: argparse.Namespace) -> int:
    target = _target(args.database)
    if not args.yes:
        raise LocalBaselineAuthorityError("reset requires --yes and an explicit DB target")
    _run_phase_gates(target)
    with _local_baseline_env():
        with _connect(target) as conn:
            with conn.transaction():
                for schema_name in (
                    *baseline_v2.REPLAY_OWNED_SCHEMAS,
                    *baseline_v2.EXTERNAL_SUBSTRATE_SCHEMAS,
                ):
                    conn.execute(
                        sql.SQL("drop schema if exists {} cascade").format(
                            sql.Identifier(schema_name)
                        )
                    )
        status = baseline_v2.ensure_v2_baseline(target.database_url)
    _print_status("LOCAL_BASELINE_RESET", {"database": target.name, **status})
    print("LOCAL_BASELINE_RESET=PASS")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Verify/replay/reset Baseline V2 for allowlisted local DBs only.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    for command, help_text in (
        ("safety-check", "prove a local Baseline V2 target without mutation"),
        ("replay", "materialize or verify Baseline V2 on an allowlisted local DB"),
        ("reset", "drop local managed schemas and replay Baseline V2"),
    ):
        subparser = subparsers.add_parser(command, help=help_text)
        subparser.add_argument(
            "--database",
            required=True,
            choices=sorted(local_db_authority.ALLOWED_DATABASES),
            help="explicit allowlisted local DB target",
        )
        if command == "reset":
            subparser.add_argument(
                "--yes",
                action="store_true",
                help="required explicit confirmation for local schema reset",
            )
        subparser.set_defaults(
            func={
                "safety-check": command_safety_check,
                "replay": command_replay,
                "reset": command_reset,
            }[command]
        )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (LocalBaselineAuthorityError, baseline_v2.BaselineV2Error) as exc:
        print(f"LOCAL_BASELINE_AUTHORITY=FAIL {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
