#!/usr/bin/env python3
"""Local-only DB authority verifier/bootstrapper for Aveli Phase 2."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

import psycopg
from psycopg import sql


ROOT = Path(__file__).resolve().parents[2]
LOCAL_AUTHORITY_VERIFIER = ROOT / "backend/scripts/verify_local_authority.py"
HOST = "127.0.0.1"
PORT = 5432
ADMIN_DB = "postgres"
CANONICAL_ROLE = "postgres"
CANONICAL_PASSWORD = "postgres"
RUNTIME_DB = "aveli_local"
TEST_DB = "aveli_test"
ALLOWED_DATABASES = frozenset({RUNTIME_DB, TEST_DB})
RUNTIME_DATABASE_URL = f"postgresql://postgres:postgres@{HOST}:{PORT}/{RUNTIME_DB}"
TEST_DATABASE_URL = f"postgresql://postgres:postgres@{HOST}:{PORT}/{TEST_DB}"


class LocalDbAuthorityError(RuntimeError):
    """Raised when local DB authority cannot be proven safely."""


@dataclass(frozen=True)
class DatabaseState:
    name: str
    exists: bool
    owner: str | None
    connectable_as_postgres: bool


@dataclass(frozen=True)
class RoleState:
    exists: bool
    can_create_db: bool
    can_create_role: bool


def _run_local_authority_verifier() -> None:
    completed = subprocess.run(
        [sys.executable, str(LOCAL_AUTHORITY_VERIFIER)],
        cwd=ROOT,
        check=False,
        text=True,
        capture_output=True,
    )
    if completed.stdout:
        print(completed.stdout, end="")
    if completed.stderr:
        print(completed.stderr, end="", file=sys.stderr)
    if completed.returncode != 0:
        raise LocalDbAuthorityError("local authority verifier failed")


def _require_postgres_cli() -> None:
    missing = [tool for tool in ("psql", "pg_isready") if shutil.which(tool) is None]
    if missing:
        raise LocalDbAuthorityError(
            "missing PostgreSQL CLI tools: " + ", ".join(missing)
        )
    print(f"POSTGRES_CLI=PASS psql={shutil.which('psql')} pg_isready={shutil.which('pg_isready')}")


def _require_loopback_database_url(database_url: str, *, expected_name: str) -> None:
    parsed = urlparse(database_url)
    if parsed.scheme not in {"postgresql", "postgres"}:
        raise LocalDbAuthorityError(f"DATABASE_URL must be PostgreSQL: {database_url}")
    if (parsed.hostname or "").strip().lower() != HOST:
        raise LocalDbAuthorityError(f"DATABASE_URL must use {HOST}: {database_url}")
    if (parsed.path or "").lstrip("/") != expected_name:
        raise LocalDbAuthorityError(
            f"DATABASE_URL database must be {expected_name}: {database_url}"
        )
    if expected_name not in ALLOWED_DATABASES:
        raise LocalDbAuthorityError(f"database name is not allowlisted: {expected_name}")


def _pg_isready(database: str = ADMIN_DB) -> None:
    completed = subprocess.run(
        [
            "pg_isready",
            "-h",
            HOST,
            "-p",
            str(PORT),
            "-d",
            database,
        ],
        cwd=ROOT,
        check=False,
        text=True,
        capture_output=True,
    )
    output = (completed.stdout or completed.stderr).strip()
    if completed.returncode != 0:
        raise LocalDbAuthorityError(f"local Postgres is not ready: {output}")
    print(f"POSTGRES_READY=PASS target={HOST}:{PORT}/{database}")


def _admin_conninfo() -> str:
    return f"host={HOST} port={PORT} dbname={ADMIN_DB} connect_timeout=5"


def _canonical_conninfo(database: str) -> str:
    if database not in ALLOWED_DATABASES:
        raise LocalDbAuthorityError(f"database name is not allowlisted: {database}")
    return (
        f"postgresql://{CANONICAL_ROLE}:{CANONICAL_PASSWORD}"
        f"@{HOST}:{PORT}/{database}"
    )


def _connect_admin() -> psycopg.Connection:
    try:
        return psycopg.connect(_admin_conninfo(), autocommit=True)
    except Exception as exc:  # pragma: no cover - depends on local cluster auth
        raise LocalDbAuthorityError(
            "cannot connect to local Postgres admin database on loopback"
        ) from exc


def _role_exists(conn: psycopg.Connection) -> bool:
    with conn.cursor() as cur:
        cur.execute("select 1 from pg_roles where rolname = %s", (CANONICAL_ROLE,))
        return cur.fetchone() is not None


def _role_state(conn: psycopg.Connection) -> RoleState:
    with conn.cursor() as cur:
        cur.execute(
            """
            select rolcreatedb, rolcreaterole
            from pg_roles
            where rolname = %s
            """,
            (CANONICAL_ROLE,),
        )
        row = cur.fetchone()
    if row is None:
        return RoleState(exists=False, can_create_db=False, can_create_role=False)
    return RoleState(
        exists=True,
        can_create_db=bool(row[0]),
        can_create_role=bool(row[1]),
    )


def _create_role_if_missing(conn: psycopg.Connection) -> bool:
    if _role_exists(conn):
        return False
    with conn.cursor() as cur:
        cur.execute(
            sql.SQL("create role {} with login createdb createrole password {}").format(
                sql.Identifier(CANONICAL_ROLE),
                sql.Literal(CANONICAL_PASSWORD),
            )
        )
    return True


def _ensure_role_attributes(conn: psycopg.Connection) -> bool:
    state = _role_state(conn)
    if not state.exists:
        return False
    if state.can_create_db and state.can_create_role:
        return False
    with conn.cursor() as cur:
        cur.execute(
            sql.SQL("alter role {} with createdb createrole").format(
                sql.Identifier(CANONICAL_ROLE)
            )
        )
    return True


def _database_owner(conn: psycopg.Connection, database: str) -> str | None:
    if database not in ALLOWED_DATABASES:
        raise LocalDbAuthorityError(f"database name is not allowlisted: {database}")
    with conn.cursor() as cur:
        cur.execute(
            """
            select pg_catalog.pg_get_userbyid(datdba)
            from pg_database
            where datname = %s
            """,
            (database,),
        )
        row = cur.fetchone()
    return str(row[0]) if row else None


def _create_database_if_missing(conn: psycopg.Connection, database: str) -> bool:
    if database not in ALLOWED_DATABASES:
        raise LocalDbAuthorityError(f"database name is not allowlisted: {database}")
    if _database_owner(conn, database) is not None:
        return False
    with conn.cursor() as cur:
        cur.execute(
            sql.SQL("create database {} owner {}").format(
                sql.Identifier(database),
                sql.Identifier(CANONICAL_ROLE),
            )
        )
    return True


def _ensure_database_owner(conn: psycopg.Connection, database: str) -> bool:
    if database not in ALLOWED_DATABASES:
        raise LocalDbAuthorityError(f"database name is not allowlisted: {database}")
    owner = _database_owner(conn, database)
    if owner is None or owner == CANONICAL_ROLE:
        return False
    with conn.cursor() as cur:
        cur.execute(
            sql.SQL("alter database {} owner to {}").format(
                sql.Identifier(database),
                sql.Identifier(CANONICAL_ROLE),
            )
        )
    return True


def _can_connect_as_postgres(database: str) -> bool:
    try:
        with psycopg.connect(_canonical_conninfo(database), connect_timeout=5) as conn:
            with conn.cursor() as cur:
                cur.execute("select 1")
                cur.fetchone()
        return True
    except Exception:
        return False


def _database_state(conn: psycopg.Connection, database: str) -> DatabaseState:
    return DatabaseState(
        name=database,
        exists=_database_owner(conn, database) is not None,
        owner=_database_owner(conn, database),
        connectable_as_postgres=_can_connect_as_postgres(database),
    )


def _print_state(*, role_state: RoleState, states: tuple[DatabaseState, ...]) -> None:
    role_status = "PASS" if role_state.exists else "MISSING"
    createdb_status = "PASS" if role_state.can_create_db else "MISSING"
    createrole_status = "PASS" if role_state.can_create_role else "MISSING"
    print(
        f"ROLE_POSTGRES={role_status} createdb:{createdb_status} "
        f"createrole:{createrole_status}"
    )
    for state in states:
        exists = "PASS" if state.exists else "MISSING"
        connect = "PASS" if state.connectable_as_postgres else "FAIL"
        owner = state.owner or "missing"
        print(
            f"DB_{state.name}=exists:{exists} owner:{owner} "
            f"postgres_connect:{connect}"
        )


def _verify_state(*, require_existing: bool) -> None:
    _run_local_authority_verifier()
    _require_postgres_cli()
    _require_loopback_database_url(RUNTIME_DATABASE_URL, expected_name=RUNTIME_DB)
    _require_loopback_database_url(TEST_DATABASE_URL, expected_name=TEST_DB)
    _pg_isready()
    with _connect_admin() as conn:
        role_state = _role_state(conn)
        states = tuple(_database_state(conn, database) for database in sorted(ALLOWED_DATABASES))
    _print_state(role_state=role_state, states=states)
    if require_existing:
        missing = [state.name for state in states if not state.exists]
        not_connectable = [
            state.name for state in states if state.exists and not state.connectable_as_postgres
        ]
        if not role_state.exists:
            raise LocalDbAuthorityError("canonical local role postgres is missing")
        if not role_state.can_create_db or not role_state.can_create_role:
            raise LocalDbAuthorityError(
                "canonical local role postgres requires CREATEDB and CREATEROLE"
            )
        if missing:
            raise LocalDbAuthorityError("missing allowlisted local DBs: " + ", ".join(missing))
        wrong_owner = [
            state.name for state in states if state.exists and state.owner != CANONICAL_ROLE
        ]
        if wrong_owner:
            raise LocalDbAuthorityError(
                "allowlisted local DBs must be owned by postgres: "
                + ", ".join(wrong_owner)
            )
        if not_connectable:
            raise LocalDbAuthorityError(
                "postgres role cannot connect to: " + ", ".join(not_connectable)
            )
        if RUNTIME_DB == TEST_DB:
            raise LocalDbAuthorityError("runtime and test DB names must differ")


def command_verify(_: argparse.Namespace) -> int:
    _verify_state(require_existing=True)
    print("LOCAL_DB_AUTHORITY=PASS")
    return 0


def command_bootstrap(_: argparse.Namespace) -> int:
    _run_local_authority_verifier()
    _require_postgres_cli()
    _require_loopback_database_url(RUNTIME_DATABASE_URL, expected_name=RUNTIME_DB)
    _require_loopback_database_url(TEST_DATABASE_URL, expected_name=TEST_DB)
    _pg_isready()
    with _connect_admin() as conn:
        role_created = _create_role_if_missing(conn)
        print(f"ROLE_POSTGRES_BOOTSTRAP={'created' if role_created else 'exists'}")
        role_altered = _ensure_role_attributes(conn)
        print(f"ROLE_POSTGRES_ATTRIBUTES={'updated' if role_altered else 'ok'}")
        for database in (RUNTIME_DB, TEST_DB):
            created = _create_database_if_missing(conn, database)
            print(f"DB_{database}_BOOTSTRAP={'created' if created else 'exists'}")
            owner_changed = _ensure_database_owner(conn, database)
            print(f"DB_{database}_OWNER={'updated' if owner_changed else 'ok'}")
    _verify_state(require_existing=True)
    return 0


def command_pytest_verify(_: argparse.Namespace) -> int:
    _verify_state(require_existing=True)
    _require_loopback_database_url(TEST_DATABASE_URL, expected_name=TEST_DB)
    if RUNTIME_DB == TEST_DB:
        raise LocalDbAuthorityError("pytest DB must differ from runtime DB")
    print(f"AVELI_TEST_DATABASE_URL={TEST_DATABASE_URL}")
    print("PYTEST_DB_AUTHORITY=PASS")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Verify/bootstrap local-only Aveli DB authority.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    verify_parser = subparsers.add_parser("verify", help="verify local DB authority")
    verify_parser.set_defaults(func=command_verify)
    bootstrap_parser = subparsers.add_parser(
        "bootstrap",
        help="create missing local postgres role and allowlisted DBs",
    )
    bootstrap_parser.set_defaults(func=command_bootstrap)
    pytest_parser = subparsers.add_parser(
        "pytest-verify",
        help="verify pytest DB authority points at aveli_test",
    )
    pytest_parser.set_defaults(func=command_pytest_verify)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except LocalDbAuthorityError as exc:
        print(f"LOCAL_DB_AUTHORITY=FAIL {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
