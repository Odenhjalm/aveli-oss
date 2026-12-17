from __future__ import annotations

# ruff: noqa: E402

print("BASELINE_V2_CUTOVER_CHECKPOINT=module_exec_start", flush=True)

import hashlib
import json
import math
import os
import queue
import re
import threading
import time
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path
from typing import Any, TypeVar, cast

from psycopg import sql

from backend.bootstrap import baseline_v2
from backend.bootstrap.load_env import load_env

ROOT_DIR = Path(__file__).resolve().parents[2]
RELEASE_COMMAND_VALUE = "python -m backend.bootstrap.baseline_v2_cutover"
CUTOVER_STATE_HASH_ALGORITHM = (
    "backend.bootstrap.baseline_v2_cutover.app_schema_state_fingerprint_v1"
)
CUTOVER_CONNECT_TIMEOUT_SECONDS = 10
CUTOVER_READONLY_STATEMENT_TIMEOUT_MS = 15_000
CUTOVER_READONLY_LOCK_TIMEOUT_MS = 15_000
CUTOVER_STATEMENT_TIMEOUT_MS = 240_000
CUTOVER_LOCK_TIMEOUT_MS = 120_000
B184_LOCK_TIMEOUT_MS = 5_000
CUTOVER_IDLE_TRANSACTION_TIMEOUT_MS = 300_000
CUTOVER_DB_PHASE_TIMEOUT_SECONDS = 360
CUTOVER_RUNTIME_VERIFY_TIMEOUT_SECONDS = 90
CUTOVER_TOTAL_TIMEOUT_SECONDS = 540
CUTOVER_RUNTIME_VERIFY_STATEMENT_TIMEOUT_MS = CUTOVER_READONLY_STATEMENT_TIMEOUT_MS
CUTOVER_RUNTIME_VERIFY_LOCK_TIMEOUT_MS = CUTOVER_READONLY_LOCK_TIMEOUT_MS
CUTOVER_RUNTIME_VERIFY_IDLE_TRANSACTION_TIMEOUT_MS = 120_000
POSTGRES_TIMEOUT_SQLSTATES = {"57014", "55P03", "25P03"}
CUTOVER_PRESTATE_TIMEOUT_GUC_MS = {
    "statement_timeout": CUTOVER_READONLY_STATEMENT_TIMEOUT_MS,
    "lock_timeout": CUTOVER_READONLY_LOCK_TIMEOUT_MS,
}
CUTOVER_TIMEOUT_GUC_MS = {
    "statement_timeout": CUTOVER_STATEMENT_TIMEOUT_MS,
    "lock_timeout": CUTOVER_LOCK_TIMEOUT_MS,
    "idle_in_transaction_session_timeout": CUTOVER_IDLE_TRANSACTION_TIMEOUT_MS,
}
CUTOVER_RUNTIME_VERIFY_TIMEOUT_GUC_MS = {
    "statement_timeout": CUTOVER_RUNTIME_VERIFY_STATEMENT_TIMEOUT_MS,
    "lock_timeout": CUTOVER_RUNTIME_VERIFY_LOCK_TIMEOUT_MS,
    "idle_in_transaction_session_timeout": (
        CUTOVER_RUNTIME_VERIFY_IDLE_TRANSACTION_TIMEOUT_MS
    ),
}
ALLOWED_EXISTING_TABLE_ROW_COUNT_INCREASES_BY_SLOT = {
    # Slot 87 is an idempotent data repair: it may only add missing identity
    # access rows for lessons already unlocked by the ordinal authority.
    "V2_0087_enrollment_lesson_access_catchup_reconciliation.sql": {
        "app.enrollment_lesson_access",
    },
}

# The slot that introduces app.baseline_v2_cutover_runs. Below it the
# relation's absence is lawful and the narration write is skipped; at or
# above it, absence is a refusal, never a skip. Must equal the slot number
# at which the lock records the relation's introduction.
NARRATION_INTRODUCTION_SLOT = 156

# Relations the controller itself grows on every release. The row-count
# guard admits their growth structurally — never via per-slot enrollment,
# and never by the write point evading the measurement.
RELATIONS_GROWING_ON_EVERY_RELEASE = frozenset({"app.baseline_v2_cutover_runs"})

_TIMEOUT_VALUE_RE = re.compile(r"^(?P<value>\d+)(?P<unit>ms|s|min|h|d)?$", re.IGNORECASE)
_TIMEOUT_UNIT_TO_MS = {
    None: 1,
    "ms": 1,
    "s": 1_000,
    "min": 60_000,
    "h": 3_600_000,
    "d": 86_400_000,
}
_PROGRESS_LOCK = threading.Lock()
_LAST_PROGRESS_CHECKPOINT = "not_started"

_T = TypeVar("_T")


def _emit_stdout_checkpoint(name: str) -> None:
    print(f"BASELINE_V2_CUTOVER_CHECKPOINT={name}", flush=True)


_emit_stdout_checkpoint("module_import_complete")


class BaselineV2CutoverError(RuntimeError):
    """Raised when the bounded production cutover cannot proceed safely."""


class BaselineV2RehearsalPostCommitError(BaselineV2CutoverError):
    """The local transaction committed, but its independent check refused."""


class BaselineV2CutoverTimeout(BaselineV2CutoverError):
    """Raised when a cutover operation exceeds its bounded wall-clock time."""

    def __init__(
        self,
        operation: str,
        timeout_seconds: float,
        *,
        timeout_kind: str = "wall_clock",
        sqlstate: str | None = None,
        db_message: str | None = None,
        progress_checkpoint: str | None = None,
    ) -> None:
        self.operation = operation
        self.timeout_seconds = timeout_seconds
        self.timeout_kind = timeout_kind
        self.sqlstate = sqlstate
        self.db_message = db_message
        self.progress_checkpoint = progress_checkpoint
        detail = f"{operation} timed out after {timeout_seconds:g}s ({timeout_kind})"
        if sqlstate:
            detail += f" sqlstate={sqlstate}"
        if progress_checkpoint:
            detail += f" last_progress={progress_checkpoint}"
        super().__init__(detail)


def _set_progress_checkpoint(value: str) -> None:
    with _PROGRESS_LOCK:
        global _LAST_PROGRESS_CHECKPOINT
        _LAST_PROGRESS_CHECKPOINT = value


def _last_progress_checkpoint() -> str:
    with _PROGRESS_LOCK:
        return _LAST_PROGRESS_CHECKPOINT


def _record_progress_checkpoint(value: str) -> None:
    _set_progress_checkpoint(value)
    _emit_stdout_checkpoint(value)


def _parse_timeout_setting_ms(raw_value: str) -> int | None:
    raw = str(raw_value).strip().lower()
    match = _TIMEOUT_VALUE_RE.fullmatch(raw)
    if not match:
        return None
    magnitude = int(match.group("value"))
    unit = match.group("unit")
    return magnitude * _TIMEOUT_UNIT_TO_MS[unit]


def _read_timeout_gucs(conn) -> dict[str, str]:
    rows = baseline_v2._fetchall(
        conn,
        """
        select
            current_setting('statement_timeout'),
            current_setting('lock_timeout'),
            current_setting('idle_in_transaction_session_timeout')
        """,
    )
    if not rows:
        raise BaselineV2CutoverError("failed to read effective timeout GUCs")
    row = rows[0]
    return {
        "statement_timeout": str(row[0]),
        "lock_timeout": str(row[1]),
        "idle_in_transaction_session_timeout": str(row[2]),
    }


def _effective_timeout_gucs_ms(
    values: dict[str, str],
    expected_gucs: dict[str, int] | None = None,
) -> dict[str, int | None]:
    expected_gucs = expected_gucs or CUTOVER_TIMEOUT_GUC_MS
    return {
        key: _parse_timeout_setting_ms(values[key])
        for key in expected_gucs
    }


def _timeouts_match_expected(
    values: dict[str, str],
    expected_gucs: dict[str, int] | None = None,
) -> tuple[bool, dict[str, int | None]]:
    expected_gucs = expected_gucs or CUTOVER_TIMEOUT_GUC_MS
    effective_ms = _effective_timeout_gucs_ms(values, expected_gucs)
    return (
        all(effective_ms[key] == expected for key, expected in expected_gucs.items()),
        effective_ms,
    )


def _apply_session_timeout_fallback(
    conn,
    expected_gucs: dict[str, int] | None = None,
) -> None:
    expected_gucs = expected_gucs or CUTOVER_TIMEOUT_GUC_MS
    for key, value in expected_gucs.items():
        conn.execute(f"set session {key} = '{value}ms'")


def _apply_transaction_timeout_guards(conn, expected_gucs=None) -> None:
    for key, value in (expected_gucs or CUTOVER_TIMEOUT_GUC_MS).items():
        conn.execute(f"set local {key} = '{value}ms'")


def _enforce_effective_session_timeouts(
    conn,
    *,
    expected_gucs: dict[str, int] | None = None,
    proof_scope: str = "session",
) -> dict[str, Any]:
    expected_gucs = expected_gucs or CUTOVER_TIMEOUT_GUC_MS
    _set_progress_checkpoint("db_cutover.session_guc_probe_start")
    startup_values = _read_timeout_gucs(conn)
    startup_effective, startup_effective_ms = _timeouts_match_expected(
        startup_values,
        expected_gucs,
    )
    if startup_effective:
        _set_progress_checkpoint("db_cutover.session_guc_probe_startup_effective")
        return {
            "scope": proof_scope,
            "startup_options_effective": True,
            "session_fallback_applied": False,
            "expected_ms": dict(expected_gucs),
            "before": startup_values,
            "before_ms": startup_effective_ms,
            "after": startup_values,
            "after_ms": startup_effective_ms,
        }

    _set_progress_checkpoint("db_cutover.session_guc_probe_fallback_apply")
    _apply_session_timeout_fallback(conn, expected_gucs)
    fallback_values = _read_timeout_gucs(conn)
    fallback_effective, fallback_effective_ms = _timeouts_match_expected(
        fallback_values,
        expected_gucs,
    )
    if not fallback_effective:
        raise BaselineV2CutoverError(
            "effective cutover timeout GUCs are not enforced after session fallback: "
            f"expected={expected_gucs}, observed={fallback_values}, "
            f"observed_ms={fallback_effective_ms}"
        )
    _set_progress_checkpoint("db_cutover.session_guc_probe_fallback_effective")
    return {
        "scope": proof_scope,
        "startup_options_effective": False,
        "session_fallback_applied": True,
        "expected_ms": dict(expected_gucs),
        "before": startup_values,
        "before_ms": startup_effective_ms,
        "after": fallback_values,
        "after_ms": fallback_effective_ms,
    }


def _enforce_effective_transaction_timeouts(conn, *, expected_gucs=None) -> dict[str, Any]:
    expected_gucs = expected_gucs or CUTOVER_TIMEOUT_GUC_MS
    _set_progress_checkpoint("db_cutover.transaction_guc_enforce_start")
    _apply_transaction_timeout_guards(conn, expected_gucs)
    values = _read_timeout_gucs(conn)
    effective, effective_ms = _timeouts_match_expected(values, expected_gucs)
    if not effective:
        raise BaselineV2CutoverError(
            "effective transaction-scoped cutover timeout GUCs are not enforced: "
            f"expected={expected_gucs}, observed={values}, observed_ms={effective_ms}"
        )
    _set_progress_checkpoint("db_cutover.transaction_guc_enforce_verified")
    return {
        "scope": "transaction",
        "after": values,
        "after_ms": effective_ms,
    }


def _enforce_effective_prestate_timeouts(conn) -> dict[str, Any]:
    return _enforce_effective_session_timeouts(
        conn,
        expected_gucs=CUTOVER_PRESTATE_TIMEOUT_GUC_MS,
        proof_scope="prestate_autocommit",
    )


def _postgres_timeout_options(
    timeout_gucs: dict[str, int] | None = None,
) -> str:
    timeout_gucs = timeout_gucs or CUTOVER_TIMEOUT_GUC_MS
    return " ".join(
        [
            f"-c {key}={value}"
            for key, value in timeout_gucs.items()
        ]
    )


def _database_exception_is_timeout(exc: BaseException) -> bool:
    sqlstate = getattr(exc, "sqlstate", None)
    if sqlstate in POSTGRES_TIMEOUT_SQLSTATES:
        return True
    message = str(exc).lower()
    return "timeout" in message or "timed out" in message


def _run_with_timeout(
    operation: str,
    timeout_seconds: float,
    callback: Callable[[], _T],
) -> _T:
    if timeout_seconds <= 0:
        raise BaselineV2CutoverError(
            f"{operation} timeout must be positive, got {timeout_seconds!r}"
        )

    results: queue.Queue[tuple[str, object]] = queue.Queue(maxsize=1)

    def _target() -> None:
        try:
            results.put(("result", callback()))
        except BaseException as exc:
            results.put(("error", exc))

    thread = threading.Thread(
        target=_target,
        name=f"baseline-v2-cutover-{operation}",
        daemon=True,
    )
    thread.start()
    thread.join(timeout_seconds)
    if thread.is_alive():
        raise BaselineV2CutoverTimeout(
            operation,
            timeout_seconds,
            timeout_kind="wall_clock",
            progress_checkpoint=_last_progress_checkpoint(),
        )

    try:
        result_type, payload = results.get_nowait()
    except queue.Empty as exc:
        raise BaselineV2CutoverError(f"{operation} ended without returning a result") from exc

    if result_type == "error":
        if isinstance(payload, BaselineV2CutoverTimeout):
            raise payload
        if isinstance(payload, BaselineV2CutoverError):
            raise payload
        if isinstance(payload, BaseException):
            if _database_exception_is_timeout(payload):
                raise BaselineV2CutoverTimeout(
                    operation,
                    timeout_seconds,
                    timeout_kind="database",
                    sqlstate=str(getattr(payload, "sqlstate", "")).strip() or None,
                    db_message=str(payload) or None,
                    progress_checkpoint=_last_progress_checkpoint(),
                ) from payload
            raise payload
        raise BaselineV2CutoverError(f"{operation} failed without an exception payload")

    return cast(_T, payload)


def _connect_with_cutover_timeouts(url: str):
    _emit_stdout_checkpoint("db_connect_attempt")
    return baseline_v2.psycopg.connect(
        url,
        connect_timeout=CUTOVER_CONNECT_TIMEOUT_SECONDS,
        options=_postgres_timeout_options(),
    )


def _connect_with_prestate_fingerprint_timeouts(url: str):
    _emit_stdout_checkpoint("db_prestate_connect_attempt")
    return baseline_v2.psycopg.connect(
        url,
        connect_timeout=CUTOVER_CONNECT_TIMEOUT_SECONDS,
        options=_postgres_timeout_options(CUTOVER_PRESTATE_TIMEOUT_GUC_MS),
        autocommit=True,
    )


def _emit_runtime_verify_progress(
    checkpoint: str,
    elapsed_seconds: float | None = None,
) -> None:
    _record_progress_checkpoint(checkpoint)
    if elapsed_seconds is not None:
        print(
            f"BASELINE_V2_CUTOVER_RUNTIME_VERIFY_STEP={checkpoint}",
            flush=True,
        )
        print(
            "BASELINE_V2_CUTOVER_RUNTIME_VERIFY_ELAPSED_SECONDS="
            f"{elapsed_seconds:.6f}",
            flush=True,
        )


def _verify_runtime_with_cutover_timeouts(url: str) -> dict[str, object]:
    _emit_stdout_checkpoint("runtime_verification_enter")
    _record_progress_checkpoint("runtime_verify.enter")
    started_at = time.monotonic()
    try:
        status = baseline_v2.verify_v2_runtime(
            database_url=url,
            connect_timeout=CUTOVER_CONNECT_TIMEOUT_SECONDS,
            connect_options=_postgres_timeout_options(
                CUTOVER_RUNTIME_VERIFY_TIMEOUT_GUC_MS
            ),
            progress=_emit_runtime_verify_progress,
        )
    except BaseException:
        print(
            "BASELINE_V2_CUTOVER_RUNTIME_VERIFY_LAST_STEP="
            f"{_last_progress_checkpoint()}",
            flush=True,
        )
        raise
    _emit_runtime_verify_progress(
        "runtime_verify.exit",
        time.monotonic() - started_at,
    )
    return status


def _normalize_counts(value: dict[str, object]) -> dict[str, int]:
    return {str(key): int(item) for key, item in value.items()}


def _lock_cutover_section(lock: dict[str, Any]) -> dict[str, Any]:
    payload = lock.get("release_cutover_verification")
    if not isinstance(payload, dict):
        raise BaselineV2CutoverError("lock release_cutover_verification is missing")
    if payload.get("schema_scope") != "app_owned_schema_only":
        raise BaselineV2CutoverError(
            "lock release_cutover_verification.schema_scope must be app_owned_schema_only"
        )
    if payload.get("state_hash_algorithm") != CUTOVER_STATE_HASH_ALGORITHM:
        raise BaselineV2CutoverError(
            "lock release_cutover_verification.state_hash_algorithm is invalid"
        )
    return payload


def _lock_slot_entries(lock: dict[str, Any]) -> list[dict[str, Any]]:
    _lock_cutover_section(lock)
    slots = list(baseline_v2._lock_slots(lock))
    verification = dict(lock["schema_verification"])
    expected_runtime_counts = _normalize_counts(dict(verification["expected_counts"]))

    seen_states: dict[tuple[str, tuple[tuple[str, int], ...]], int] = {}
    entries: list[dict[str, Any]] = []
    for raw_entry in slots:
        slot_number = int(raw_entry["slot"])
        post_state_hash = raw_entry.get("post_state_hash")
        post_counts = raw_entry.get("post_counts")
        if not isinstance(post_state_hash, str) or len(post_state_hash) != 64:
            raise BaselineV2CutoverError(
                f"lock slot {slot_number} is missing post_state_hash"
            )
        if not isinstance(post_counts, dict):
            raise BaselineV2CutoverError(
                f"lock slot {slot_number} is missing post_counts"
            )

        entry = {
            "slot": slot_number,
            "filename": str(raw_entry["filename"]),
            "path": str(raw_entry["path"]),
            "sha256": str(raw_entry["sha256"]),
            "post_state_hash": post_state_hash,
            "post_counts": _normalize_counts(post_counts),
        }
        state_key = (
            entry["post_state_hash"],
            tuple(sorted(entry["post_counts"].items())),
        )
        previous_slot = seen_states.get(state_key)
        if previous_slot is not None:
            raise BaselineV2CutoverError(
                "lock slot post-state metadata must be unique for deterministic promotion; "
                f"slots {previous_slot} and {slot_number} currently collide"
            )
        seen_states[state_key] = slot_number
        entries.append(entry)

    final_entry = entries[-1]
    if final_entry["post_counts"] != expected_runtime_counts:
        raise BaselineV2CutoverError(
            "final lock slot post_counts do not match schema_verification.expected_counts"
        )

    return entries


def _runtime_target_state(lock: dict[str, Any]) -> dict[str, Any]:
    verification = dict(lock["schema_verification"])
    return {
        "schema_hash": str(verification["expected_schema_hash"]),
        "counts": _normalize_counts(dict(verification["expected_counts"])),
    }


def _state_fingerprint_step(step_name: str, operation: Callable[[], _T]) -> _T:
    started_at = time.monotonic()
    _record_progress_checkpoint(f"state_fingerprint.{step_name}.start")
    try:
        result = operation()
    except BaseException:
        _record_progress_checkpoint(f"state_fingerprint.{step_name}.fail")
        _emit_state_fingerprint_step_timing(
            step_name,
            time.monotonic() - started_at,
            "fail",
        )
        raise
    _record_progress_checkpoint(f"state_fingerprint.{step_name}.complete")
    _emit_state_fingerprint_step_timing(
        step_name,
        time.monotonic() - started_at,
        "complete",
    )
    return result


def _emit_state_fingerprint_step_timing(
    step_name: str,
    elapsed_seconds: float,
    outcome: str,
) -> None:
    print(
        f"BASELINE_V2_CUTOVER_STATE_FINGERPRINT_STEP={step_name}",
        flush=True,
    )
    print(
        f"BASELINE_V2_CUTOVER_STATE_FINGERPRINT_OUTCOME={outcome}",
        flush=True,
    )
    print(
        "BASELINE_V2_CUTOVER_STATE_FINGERPRINT_ELAPSED_SECONDS="
        f"{elapsed_seconds:.6f}",
        flush=True,
    )


def _safe_view_checkpoint_name(view_name: object) -> str:
    safe_name = re.sub(r"[^a-z0-9_]+", "_", str(view_name).lower()).strip("_")
    return safe_name or "unnamed_view"


def _view_fingerprint_rows(conn) -> list[tuple]:
    view_identities = _state_fingerprint_step(
        "views.list",
        lambda: baseline_v2._fetchall(
            conn,
            """
            select n.nspname as schemaname,
                   c.relname as viewname,
                   c.oid
              from pg_class c
              join pg_namespace n on n.oid = c.relnamespace
             where n.nspname = 'app'
               and c.relkind = 'v'
             order by 1, 2
            """,
        ),
    )

    rows: list[tuple] = []
    for schemaname, viewname, view_oid in view_identities:
        safe_view_name = _safe_view_checkpoint_name(viewname)
        _record_progress_checkpoint(
            f"state_fingerprint.views.view.{safe_view_name}.start"
        )
        try:
            definition_rows = baseline_v2._fetchall(
                conn,
                "select pg_get_viewdef(%s::oid)",
                (view_oid,),
            )
            if not definition_rows:
                raise BaselineV2CutoverError(
                    "view definition lookup returned no rows for "
                    f"{safe_view_name}"
                )
        except BaseException:
            _record_progress_checkpoint(
                f"state_fingerprint.views.view.{safe_view_name}.fail"
            )
            raise
        rows.append((schemaname, viewname, definition_rows[0][0]))
        _record_progress_checkpoint(
            f"state_fingerprint.views.view.{safe_view_name}.complete"
        )
    return rows


def _state_fingerprint(conn) -> str:
    payload = {
        "enums": _state_fingerprint_step(
            "enums",
            lambda: baseline_v2._fetchall(
                conn,
                """
                select t.typname, array_agg(e.enumlabel order by e.enumsortorder)::text[]
                  from pg_type t
                  join pg_namespace n on n.oid = t.typnamespace
                  join pg_enum e on e.enumtypid = t.oid
                 where n.nspname = 'app'
                 group by t.typname
                 order by t.typname
                """,
            ),
        ),
        "relations": _state_fingerprint_step(
            "relations",
            lambda: baseline_v2._fetchall(
                conn,
                """
                select n.nspname, c.relname, c.relkind
                  from pg_class c
                  join pg_namespace n on n.oid = c.relnamespace
                 where n.nspname = 'app'
                   and c.relkind in ('r', 'v', 'S')
                 order by 1, 2, 3
                """,
            ),
        ),
        "columns": _state_fingerprint_step(
            "columns",
            lambda: baseline_v2._fetchall(
                conn,
                """
                select table_schema, table_name, column_name, ordinal_position,
                       is_nullable, data_type, udt_schema, udt_name, column_default
                  from information_schema.columns
                 where table_schema = 'app'
                 order by table_schema, table_name, ordinal_position
                """,
            ),
        ),
        "constraints": _state_fingerprint_step(
            "constraints",
            lambda: baseline_v2._fetchall(
                conn,
                """
                select n.nspname, cls.relname, con.conname, con.contype,
                       pg_get_constraintdef(con.oid, true), con.convalidated,
                       coalesce(obj_description(con.oid, 'pg_constraint'), '')
                  from pg_constraint con
                  join pg_namespace n on n.oid = con.connamespace
                  left join pg_class cls on cls.oid = con.conrelid
                 where n.nspname = 'app'
                 order by 1, 2, 3
                """,
            ),
        ),
        "triggers": _state_fingerprint_step(
            "triggers",
            lambda: baseline_v2._fetchall(
                conn,
                """
                select n.nspname, cls.relname, tg.tgname, pg_get_triggerdef(tg.oid, true)
                  from pg_trigger tg
                  join pg_class cls on cls.oid = tg.tgrelid
                  join pg_namespace n on n.oid = cls.relnamespace
                 where n.nspname = 'app'
                   and not tg.tgisinternal
                 order by 1, 2, 3
                """,
            ),
        ),
        "functions": _state_fingerprint_step(
            "functions",
            lambda: baseline_v2._fetchall(
                conn,
                """
                select n.nspname, p.proname, pg_get_function_identity_arguments(p.oid),
                       pg_get_function_result(p.oid), pg_get_functiondef(p.oid),
                       coalesce(obj_description(p.oid, 'pg_proc'), '')
                  from pg_proc p
                  join pg_namespace n on n.oid = p.pronamespace
                 where n.nspname = 'app'
                 order by 1, 2, 3
                """,
            ),
        ),
        "views": _state_fingerprint_step(
            "views",
            lambda: _view_fingerprint_rows(conn),
        ),
        "indexes": _state_fingerprint_step(
            "indexes",
            lambda: baseline_v2._fetchall(
                conn,
                """
                select schemaname, tablename, indexname, indexdef
                  from pg_indexes
                 where schemaname = 'app'
                 order by 1, 2, 3
                """,
            ),
        ),
        "relation_comments": _state_fingerprint_step(
            "relation_comments",
            lambda: baseline_v2._fetchall(
                conn,
                """
                select n.nspname, c.relname, c.relkind, coalesce(obj_description(c.oid, 'pg_class'), '')
                  from pg_class c
                  join pg_namespace n on n.oid = c.relnamespace
                 where n.nspname = 'app'
                   and c.relkind in ('r', 'v', 'S')
                 order by 1, 2, 3
                """,
            ),
        ),
        "column_comments": _state_fingerprint_step(
            "column_comments",
            lambda: baseline_v2._fetchall(
                conn,
                """
                select n.nspname, c.relname, a.attname, a.attnum,
                       coalesce(col_description(c.oid, a.attnum), '')
                  from pg_class c
                  join pg_namespace n on n.oid = c.relnamespace
                  join pg_attribute a on a.attrelid = c.oid
                 where n.nspname = 'app'
                   and c.relkind in ('r', 'v', 'S')
                   and a.attnum > 0
                   and not a.attisdropped
                 order by 1, 2, 4
                """,
            ),
        ),
    }
    return _state_fingerprint_step(
        "state_hash",
        lambda: hashlib.sha256(
            json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
        ).hexdigest(),
    )


def _read_schema_state(conn) -> dict[str, Any]:
    return {
        "state_hash": _state_fingerprint(conn),
        "counts": baseline_v2._schema_counts(conn),
    }


def _read_pre_cutover_state_from_connection(conn) -> dict[str, Any]:
    prestate_timeout_proof = _enforce_effective_prestate_timeouts(conn)
    schema_read_started = time.monotonic()
    _record_progress_checkpoint("db_prestate_read_schema_state_start")
    pre_state = _read_schema_state(conn)
    _record_progress_checkpoint("db_prestate_read_schema_state_complete")
    print(
        f"DB_PRESTATE_SCHEMA_READ_SECONDS={time.monotonic() - schema_read_started:.3f}",
        flush=True,
    )
    return {
        "pre_state": pre_state,
        "prestate_timeout_proof": prestate_timeout_proof,
    }


def _read_pre_cutover_state(url: str) -> dict[str, Any]:
    connect_started = time.monotonic()
    _record_progress_checkpoint("db_prestate_connect_start")
    with _connect_with_prestate_fingerprint_timeouts(url) as conn, _controller_session_lock(conn):
        _record_progress_checkpoint("db_prestate_connect_ok")
        print(
            f"DB_PRESTATE_CONNECT_SECONDS={time.monotonic() - connect_started:.3f}",
            flush=True,
        )
        return _read_pre_cutover_state_from_connection(conn)


def _state_equals(left: dict[str, Any], right: dict[str, Any]) -> bool:
    return str(left["state_hash"]) == str(right["state_hash"]) and _normalize_counts(
        dict(left["counts"])
    ) == _normalize_counts(dict(right["counts"]))


def _determine_current_slot(
    slot_entries: list[dict[str, Any]],
    observed_state: dict[str, Any],
    *,
    database_label: str = "production DB",
) -> tuple[int, dict[str, Any]]:
    matches = [
        (index, entry)
        for index, entry in enumerate(slot_entries)
        if _state_equals(
            observed_state,
            {
                "state_hash": entry["post_state_hash"],
                "counts": entry["post_counts"],
            },
        )
    ]
    if not matches:
        raise BaselineV2CutoverError(
            f"{database_label} does not match any accepted lock slot state; "
            f"observed {observed_state}"
        )
    if len(matches) != 1:
        matching_slots = [entry["slot"] for _, entry in matches]
        raise BaselineV2CutoverError(
            "production DB matches multiple lock slots; promotion is ambiguous: "
            f"{matching_slots}"
        )
    return matches[0]


def _branch_lineage_entries(
    lock: dict[str, Any],
    slot_entries: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    cutover = _lock_cutover_section(lock)
    raw_lineages = cutover.get("alternate_predecessor_lineages") or []
    if not isinstance(raw_lineages, list):
        raise BaselineV2CutoverError("alternate_predecessor_lineages must be a list")

    entries_by_slot = {int(entry["slot"]): entry for entry in slot_entries}
    lineages: list[dict[str, Any]] = []
    names: set[str] = set()

    for raw_lineage in raw_lineages:
        if not isinstance(raw_lineage, dict):
            raise BaselineV2CutoverError("alternate lineage entries must be objects")

        name = str(raw_lineage.get("name") or "").strip()
        if not name:
            raise BaselineV2CutoverError("alternate lineage entry is missing name")
        if name in names:
            raise BaselineV2CutoverError(f"duplicate alternate lineage name: {name}")
        names.add(name)

        predecessor_slot = int(raw_lineage.get("predecessor_slot") or 0)
        predecessor_entry = entries_by_slot.get(predecessor_slot)
        if predecessor_entry is None:
            raise BaselineV2CutoverError(
                f"alternate lineage {name} references unknown predecessor slot "
                f"{predecessor_slot}"
            )

        cutover_state_hash = raw_lineage.get("cutover_state_hash")
        counts = raw_lineage.get("counts")
        if not isinstance(cutover_state_hash, str) or len(cutover_state_hash) != 64:
            raise BaselineV2CutoverError(
                f"alternate lineage {name} is missing cutover_state_hash"
            )
        if not isinstance(counts, dict):
            raise BaselineV2CutoverError(f"alternate lineage {name} is missing counts")

        branch_entries = [dict(entry) for entry in slot_entries]
        predecessor_index = predecessor_slot - 1
        branch_entries[predecessor_index] = {
            **predecessor_entry,
            "post_state_hash": cutover_state_hash,
            "post_counts": _normalize_counts(dict(counts)),
            "alternate_predecessor": True,
            "lineage_name": name,
        }

        seen_post_slots: set[int] = set()
        post_states = raw_lineage.get("post_states") or []
        if not isinstance(post_states, list) or not post_states:
            raise BaselineV2CutoverError(
                f"alternate lineage {name} must define post_states"
            )

        for post_state in post_states:
            if not isinstance(post_state, dict):
                raise BaselineV2CutoverError(
                    f"alternate lineage {name} post_state must be an object"
                )
            slot = int(post_state.get("slot") or 0)
            if slot <= predecessor_slot or slot not in entries_by_slot:
                raise BaselineV2CutoverError(
                    f"alternate lineage {name} has invalid post_state slot {slot}"
                )
            if slot in seen_post_slots:
                raise BaselineV2CutoverError(
                    f"alternate lineage {name} repeats post_state slot {slot}"
                )
            seen_post_slots.add(slot)

            post_state_hash = post_state.get("post_state_hash")
            post_counts = post_state.get("post_counts")
            if not isinstance(post_state_hash, str) or len(post_state_hash) != 64:
                raise BaselineV2CutoverError(
                    f"alternate lineage {name} slot {slot} is missing post_state_hash"
                )
            if not isinstance(post_counts, dict):
                raise BaselineV2CutoverError(
                    f"alternate lineage {name} slot {slot} is missing post_counts"
                )

            clean_entry = entries_by_slot[slot]
            branch_entries[slot - 1] = {
                **clean_entry,
                "post_state_hash": post_state_hash,
                "post_counts": _normalize_counts(dict(post_counts)),
                "lineage_name": name,
            }

        final_clean = slot_entries[-1]
        final_branch = branch_entries[-1]
        if (
            final_branch["post_state_hash"] != final_clean["post_state_hash"]
            or final_branch["post_counts"] != final_clean["post_counts"]
        ):
            raise BaselineV2CutoverError(
                f"alternate lineage {name} does not converge to final slot "
                f"{final_clean['slot']}"
            )

        lineages.append(
            {
                "name": name,
                "predecessor_slot": predecessor_slot,
                "entries": branch_entries,
            }
        )

    return lineages


def _determine_current_lineage(
    slot_entries: list[dict[str, Any]],
    observed_state: dict[str, Any],
    *,
    database_label: str = "production DB",
    alternate_lineages: list[dict[str, Any]] | None = None,
) -> tuple[int, dict[str, Any], list[dict[str, Any]], str]:
    try:
        current_index, current_entry = _determine_current_slot(
            slot_entries,
            observed_state,
            database_label=database_label,
        )
        return current_index, current_entry, slot_entries, "clean"
    except BaselineV2CutoverError as clean_error:
        matches: list[tuple[int, dict[str, Any], list[dict[str, Any]], str]] = []
        for lineage in alternate_lineages or []:
            name = str(lineage.get("name") or "").strip()
            entries = lineage.get("entries")
            if not name or not isinstance(entries, list):
                raise BaselineV2CutoverError("alternate lineage is malformed") from clean_error
            for index, entry in enumerate(entries):
                if _state_equals(
                    observed_state,
                    {
                        "state_hash": entry["post_state_hash"],
                        "counts": entry["post_counts"],
                    },
                ):
                    matches.append((index, entry, entries, name))

        if not matches:
            raise clean_error
        if len(matches) != 1:
            matching = [
                {"lineage": name, "slot": entry["slot"]}
                for _, entry, _, name in matches
            ]
            raise BaselineV2CutoverError(
                "production DB matches multiple accepted lineage states; "
                f"promotion is ambiguous: {matching}"
            )
        return matches[0]


def _build_cutover_plan(
    slot_entries: list[dict[str, Any]],
    observed_state: dict[str, Any],
    *,
    database_label: str = "production DB",
    alternate_lineages: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    current_index, current_entry, active_entries, lineage_name = _determine_current_lineage(
        slot_entries,
        observed_state,
        database_label=database_label,
        alternate_lineages=alternate_lineages,
    )
    lineage_name = str(current_entry.get("lineage_name") or lineage_name)
    final_entry = active_entries[-1]

    if current_index == len(active_entries) - 1:
        return {
            "action": "noop",
            "current_slot": current_entry,
            "target_slot": current_entry,
            "artifact_slot": final_entry,
            "applied_slot": None,
            "lineage_name": lineage_name,
        }

    next_entry = active_entries[current_index + 1]
    if next_entry["slot"] != final_entry["slot"]:
        raise BaselineV2CutoverError(
            "release artifact carries more than one unapplied slot; "
            f"{database_label} is at slot {current_entry['slot']}, "
            f"exact next slot is {next_entry['slot']}, "
            f"artifact final slot is {final_entry['slot']}"
        )

    return {
        "action": "apply",
        "current_slot": current_entry,
        "target_slot": next_entry,
        "artifact_slot": final_entry,
        "applied_slot": next_entry,
        "lineage_name": lineage_name,
    }


def _build_stepwise_cutover_windows(
    slot_entries: list[dict[str, Any]],
    observed_state: dict[str, Any],
    *,
    database_label: str = "production DB",
    alternate_lineages: list[dict[str, Any]] | None = None,
) -> list[list[dict[str, Any]]]:
    current_index, _, active_entries, _ = _determine_current_lineage(
        slot_entries,
        observed_state,
        database_label=database_label,
        alternate_lineages=alternate_lineages,
    )
    if current_index == len(active_entries) - 1:
        return [active_entries]
    return [
        active_entries[: target_index + 1]
        for target_index in range(current_index + 1, len(active_entries))
    ]


B184_CONTROLLER_LOCK = 175184


@contextmanager
def _controller_session_lock(conn, *, shared=False):
    """Hold across a fresh snapshot and commit; explicitly clear pooled locks."""
    _enforce_effective_prestate_timeouts(conn)
    query = "select pg_try_advisory_lock_shared(%s)" if shared else "select pg_advisory_lock(%s)"
    acquired = conn.execute(query, (B184_CONTROLLER_LOCK,))
    if shared and not acquired.fetchone()[0]:
        raise BaselineV2CutoverError("competing promotion is active")
    try:
        yield
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        # This final SQL is outside any failed mutation transaction. Closing
        # the client is not used as evidence that a session pooler reset it.
        conn.execute("select pg_advisory_unlock_shared(%s)" if shared else "select pg_advisory_unlock(%s)", (B184_CONTROLLER_LOCK,))
        conn.commit()




def _assert_release_machine() -> None:
    _emit_stdout_checkpoint("release_guard_start")
    if str(os.environ.get("RELEASE_COMMAND") or "").strip() != "1":
        raise BaselineV2CutoverError(
            "Baseline V2 cutover is release-command-only; RELEASE_COMMAND=1 is required"
        )
    _emit_stdout_checkpoint("release_guard_ok")


def _runtime_state_equals(left: dict[str, Any], right: dict[str, Any]) -> bool:
    return str(left["schema_hash"]) == str(right["schema_hash"]) and _normalize_counts(
        dict(left["counts"])
    ) == _normalize_counts(dict(right["counts"]))


def _list_existing_app_tables(conn) -> list[str]:
    rows = baseline_v2._fetchall(
        conn,
        """
        select n.nspname, c.relname
          from pg_class c
          join pg_namespace n on n.oid = c.relnamespace
         where n.nspname = 'app'
           and c.relkind = 'r'
         order by 1
        """,
    )
    return [f"{row[0]}.{row[1]}" for row in rows]


def _qualified_table_count(conn, relation: str) -> int:
    if "." not in relation:
        raise BaselineV2CutoverError(f"expected schema-qualified relation, got {relation!r}")
    schema_name, relation_name = relation.split(".", 1)
    with conn.cursor() as cur:
        cur.execute(
            sql.SQL("select count(*) from {}.{}").format(
                sql.Identifier(schema_name),
                sql.Identifier(relation_name),
            )
        )
        row = cur.fetchone()
    return int(row[0]) if row else 0


def _table_counts(conn, relations: list[str]) -> dict[str, int]:
    return {relation: _qualified_table_count(conn, relation) for relation in relations}


def _dropped_existing_table_counts(
    before: dict[str, int],
    post_tables: list[str],
) -> dict[str, int]:
    post_table_set = set(post_tables)
    return {
        relation: count
        for relation, count in before.items()
        if relation not in post_table_set
    }


def _changed_existing_tables(before: dict[str, int], after: dict[str, int]) -> dict[str, dict[str, int]]:
    return {
        relation: {"before": before[relation], "after": after[relation]}
        for relation in before
        if before[relation] != after[relation]
    }


# The columns the narration insert writes. The relation additionally carries
# a database-generated identity (`id`) and timestamp (`recorded_at`), which
# the controller never supplies. It carries no runtime verdict and no
# FINAL_STATE: those are produced after the db phase and outside its
# transaction.
_NARRATION_INSERT_COLUMNS = (
    "promotion_action",
    "current_slot",
    "artifact_slot",
    "target_slot",
    "target_last_slot",
    "applied_slots",
    "pre_state_hash",
    "pre_counts",
    "post_state_hash",
    "post_counts",
    "existing_table_row_counts_unchanged",
    "changed_existing_tables",
    "allowed_existing_table_row_count_changes",
    "dropped_existing_tables",
    "new_tables",
    "new_table_counts",
)


def _insert_cutover_narration(conn, values, *, return_row=False):
    """The single SQL insertion point for ordinary and bounded B narration."""
    statement = (
        "insert into app.baseline_v2_cutover_runs ("
        + ", ".join(_NARRATION_INSERT_COLUMNS)
        + ") values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
    )
    if return_row:
        statement += " returning to_jsonb(baseline_v2_cutover_runs)"
    cursor = conn.execute(statement, values)
    if return_row:
        return cursor.fetchone()[0]
    return None


def _write_cutover_narration(
    conn,
    *,
    plan: dict[str, Any],
    applied_slots: list[dict[str, Any]],
    pre_state: dict[str, Any],
    post_state: dict[str, Any],
    changed_existing_tables: dict[str, Any],
    allowed_existing_table_row_count_changes: dict[str, Any],
    dropped_existing_tables: dict[str, Any],
    new_tables: list[str],
    new_table_counts: dict[str, int],
) -> None:
    # One insert per run. Any failure propagates and fells the run —
    # narration is fatal, never best-effort.
    _insert_cutover_narration(
        conn,
        (
            str(plan["action"]),
            int(plan["current_slot"]["slot"]),
            int(plan["artifact_slot"]["slot"]),
            int(plan["target_slot"]["slot"]),
            str(plan["target_slot"]["filename"]),
            json.dumps([slot["filename"] for slot in applied_slots]),
            str(pre_state["state_hash"]),
            json.dumps(_normalize_counts(dict(pre_state["counts"])), sort_keys=True),
            str(post_state["state_hash"]),
            json.dumps(_normalize_counts(dict(post_state["counts"])), sort_keys=True),
            not changed_existing_tables,
            json.dumps(changed_existing_tables, sort_keys=True),
            json.dumps(allowed_existing_table_row_count_changes, sort_keys=True),
            json.dumps(dropped_existing_tables, sort_keys=True),
            json.dumps(new_tables),
            json.dumps(new_table_counts, sort_keys=True),
        ),
    )


def _partition_allowed_existing_table_row_count_changes(
    slot_entry: dict[str, Any] | None,
    changes: dict[str, dict[str, int]],
) -> tuple[dict[str, dict[str, int]], dict[str, dict[str, int]]]:
    if slot_entry is None:
        return {}, changes

    allowed_relations = ALLOWED_EXISTING_TABLE_ROW_COUNT_INCREASES_BY_SLOT.get(
        str(slot_entry["filename"]),
        set(),
    )
    allowed: dict[str, dict[str, int]] = {}
    unexpected: dict[str, dict[str, int]] = {}
    for relation, counts in changes.items():
        if (
            (
                relation in allowed_relations
                or relation in RELATIONS_GROWING_ON_EVERY_RELEASE
            )
            and int(counts["after"]) >= int(counts["before"])
        ):
            allowed[relation] = counts
        else:
            unexpected[relation] = counts
    return allowed, unexpected


def _apply_cutover_slot(conn, slot_entry: dict[str, Any]) -> dict[str, Any]:
    _set_progress_checkpoint(
        f"db_cutover.slot_apply_file_verify_start:{slot_entry['filename']}"
    )
    path = ROOT_DIR / slot_entry["path"]
    if not path.is_file():
        raise BaselineV2CutoverError(f"cutover slot file is missing: {slot_entry['path']}")
    if baseline_v2._sha256_lf(path) != slot_entry["sha256"]:
        raise BaselineV2CutoverError(f"cutover slot file hash mismatch: {slot_entry['path']}")

    _set_progress_checkpoint(
        f"db_cutover.slot_apply_execute_start:{slot_entry['filename']}"
    )
    conn.execute(baseline_v2._slot_sql_in_managed_transaction(path))
    _set_progress_checkpoint(
        f"db_cutover.slot_apply_execute_done:{slot_entry['filename']}"
    )
    observed = _read_schema_state(conn)
    expected = {
        "state_hash": slot_entry["post_state_hash"],
        "counts": slot_entry["post_counts"],
    }
    if not _state_equals(observed, expected):
        raise BaselineV2CutoverError(
            "cutover slot verification failed for "
            f"{slot_entry['filename']}: expected {expected}, got {observed}"
        )
    _set_progress_checkpoint(
        f"db_cutover.slot_apply_verified:{slot_entry['filename']}"
    )
    return observed


def _run_db_cutover_phase(
    url: str,
    slot_entries: list[dict[str, Any]],
    *,
    database_label: str = "production DB",
    alternate_lineages: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    connect_started = time.monotonic()
    _record_progress_checkpoint("db_prestate_connect_start")
    _set_progress_checkpoint("db_cutover.connect_start")
    with _connect_with_prestate_fingerprint_timeouts(url) as conn, _controller_session_lock(conn):
        _record_progress_checkpoint("db_prestate_connect_ok")
        _emit_stdout_checkpoint("db_connect_ok")
        print(
            f"DB_PRESTATE_CONNECT_SECONDS={time.monotonic() - connect_started:.3f}",
            flush=True,
        )
        _set_progress_checkpoint("db_cutover.connect_ready")
        prestate = _read_pre_cutover_state_from_connection(conn)
        pre_state = prestate["pre_state"]
        _set_progress_checkpoint("db_cutover.build_plan")
        plan = _build_cutover_plan(
            slot_entries,
            pre_state,
            database_label=database_label,
            alternate_lineages=alternate_lineages,
        )
        _set_progress_checkpoint("db_cutover.prepare_mutation_connection")
        conn.autocommit = False
        session_timeout_proof = _enforce_effective_session_timeouts(conn)
        _set_progress_checkpoint("db_cutover.list_existing_tables")
        existing_tables = _list_existing_app_tables(conn)
        _set_progress_checkpoint("db_cutover.count_existing_tables")
        pre_table_counts = _table_counts(conn, existing_tables)

        if plan["action"] == "noop":
            post_state = pre_state
            changed_existing_tables: dict[str, dict[str, int]] = {}
            allowed_existing_table_row_count_changes: dict[str, dict[str, int]] = {}
            dropped_existing_tables: dict[str, int] = {}
            new_tables: list[str] = []
            new_table_counts: dict[str, int] = {}
            transaction_timeout_proof: dict[str, Any] | None = None
            if int(plan["current_slot"]["slot"]) >= NARRATION_INTRODUCTION_SLOT:
                _write_cutover_narration(
                    conn,
                    plan=plan,
                    applied_slots=[],
                    pre_state=pre_state,
                    post_state=post_state,
                    changed_existing_tables={},
                    allowed_existing_table_row_count_changes={},
                    dropped_existing_tables={},
                    new_tables=[],
                    new_table_counts={},
                )
                # autocommit is off since the mutation-connection switch: the
                # implicit transaction must commit here, or the row silently
                # vanishes when the connection closes.
                conn.commit()
        else:
            _set_progress_checkpoint("db_cutover.transaction_begin")
            with conn.transaction():
                transaction_timeout_proof = _enforce_effective_transaction_timeouts(conn)
                post_state = _apply_cutover_slot(conn, plan["applied_slot"])
                _set_progress_checkpoint("db_cutover.list_post_tables")
                post_tables = _list_existing_app_tables(conn)
                surviving_existing_tables = [
                    relation for relation in existing_tables if relation in post_tables
                ]
                dropped_existing_tables = _dropped_existing_table_counts(
                    pre_table_counts,
                    post_tables,
                )
                dropped_existing_tables_with_rows = {
                    relation: count
                    for relation, count in dropped_existing_tables.items()
                    if count != 0
                }
                if dropped_existing_tables_with_rows:
                    raise BaselineV2CutoverError(
                        "existing app tables with rows were dropped during cutover: "
                        f"{json.dumps(dropped_existing_tables_with_rows, sort_keys=True)}"
                    )
                observed_existing_table_changes = _changed_existing_tables(
                    {
                        relation: pre_table_counts[relation]
                        for relation in surviving_existing_tables
                    },
                    _table_counts(conn, surviving_existing_tables),
                )
                (
                    allowed_existing_table_row_count_changes,
                    changed_existing_tables,
                ) = _partition_allowed_existing_table_row_count_changes(
                    plan["applied_slot"],
                    observed_existing_table_changes,
                )
                if changed_existing_tables:
                    raise BaselineV2CutoverError(
                        "existing app table row counts changed during cutover: "
                        f"{json.dumps(changed_existing_tables, sort_keys=True)}"
                    )
                new_tables = [relation for relation in post_tables if relation not in existing_tables]
                new_table_counts = _table_counts(conn, new_tables)
                if int(plan["applied_slot"]["slot"]) >= NARRATION_INTRODUCTION_SLOT:
                    _write_cutover_narration(
                        conn,
                        plan=plan,
                        applied_slots=[plan["applied_slot"]],
                        pre_state=pre_state,
                        post_state=post_state,
                        changed_existing_tables=changed_existing_tables,
                        allowed_existing_table_row_count_changes=(
                            allowed_existing_table_row_count_changes
                        ),
                        dropped_existing_tables=dropped_existing_tables,
                        new_tables=new_tables,
                        new_table_counts=new_table_counts,
                    )
            _set_progress_checkpoint("db_cutover.transaction_commit_complete")
            _emit_stdout_checkpoint("transaction_commit_complete")

    return {
        "plan": plan,
        "applied_slots": (
            [plan["applied_slot"]] if plan["applied_slot"] is not None else []
        ),
        "pre_state": pre_state,
        "post_state": post_state,
        "existing_tables": existing_tables,
        "changed_existing_tables": changed_existing_tables,
        "allowed_existing_table_row_count_changes": (
            allowed_existing_table_row_count_changes
        ),
        "dropped_existing_tables": dropped_existing_tables,
        "new_tables": new_tables,
        "new_table_counts": new_table_counts,
        "prestate_timeout_proof": prestate["prestate_timeout_proof"],
        "session_timeout_proof": session_timeout_proof,
        "transaction_timeout_proof": transaction_timeout_proof,
    }


def _merge_db_cutover_phases(
    phases: list[dict[str, Any]],
    *,
    artifact_slot: dict[str, Any],
) -> dict[str, Any]:
    if not phases:
        raise BaselineV2CutoverError("stepwise cutover produced no phases")

    first_phase = phases[0]
    last_phase = phases[-1]
    applied_slots: list[dict[str, Any]] = []
    changed_existing_tables: dict[str, dict[str, int]] = {}
    allowed_existing_table_row_count_changes: dict[str, dict[str, int]] = {}
    dropped_existing_tables: dict[str, int] = {}
    new_tables: list[str] = []
    new_table_counts: dict[str, int] = {}

    for phase in phases:
        applied_slots.extend(phase["applied_slots"])
        changed_existing_tables.update(phase["changed_existing_tables"])
        allowed_existing_table_row_count_changes.update(
            phase.get("allowed_existing_table_row_count_changes", {})
        )
        dropped_existing_tables.update(phase.get("dropped_existing_tables", {}))
        for relation in phase["new_tables"]:
            if relation not in new_tables:
                new_tables.append(relation)
        new_table_counts.update(phase["new_table_counts"])

    return {
        "plan": {
            "action": "apply" if applied_slots else "noop",
            "current_slot": first_phase["plan"]["current_slot"],
            "target_slot": last_phase["plan"]["target_slot"],
            "artifact_slot": artifact_slot,
            "applied_slot": applied_slots[-1] if applied_slots else None,
            "lineage_name": first_phase["plan"].get("lineage_name", "clean"),
        },
        "applied_slots": applied_slots,
        "pre_state": first_phase["pre_state"],
        "post_state": last_phase["post_state"],
        "existing_tables": first_phase["existing_tables"],
        "changed_existing_tables": changed_existing_tables,
        "allowed_existing_table_row_count_changes": (
            allowed_existing_table_row_count_changes
        ),
        "dropped_existing_tables": dropped_existing_tables,
        "new_tables": new_tables,
        "new_table_counts": new_table_counts,
        "prestate_timeout_proof": first_phase.get("prestate_timeout_proof"),
        "session_timeout_proof": first_phase.get("session_timeout_proof"),
        "transaction_timeout_proof": last_phase.get("transaction_timeout_proof"),
    }


def _run_stepwise_db_cutover_phase(
    url: str,
    slot_entries: list[dict[str, Any]],
    *,
    database_label: str = "production DB",
    alternate_lineages: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    prestate = _read_pre_cutover_state(url)
    pre_state = prestate["pre_state"]

    window_build_started = time.monotonic()
    _record_progress_checkpoint("db_prestate_build_windows_start")
    windows = _build_stepwise_cutover_windows(
        slot_entries,
        pre_state,
        database_label=database_label,
        alternate_lineages=alternate_lineages,
    )
    _record_progress_checkpoint("db_prestate_build_windows_complete")
    print(
        f"DB_PRESTATE_WINDOW_BUILD_SECONDS={time.monotonic() - window_build_started:.3f}",
        flush=True,
    )
    phases = [
        _run_db_cutover_phase(
            url,
            window,
            database_label=database_label,
        )
        for window in windows
    ]
    return _merge_db_cutover_phases(phases, artifact_slot=slot_entries[-1])


def run_cutover(database_url: str | None = None) -> dict[str, Any]:
    _emit_stdout_checkpoint("run_cutover_entry")
    _set_progress_checkpoint("release_cutover.start")
    _assert_release_machine()
    _emit_stdout_checkpoint("env_load_start")
    load_env()
    _emit_stdout_checkpoint("env_load_ok")

    if str(os.environ.get("APP_ENV") or "").strip().lower() != "production":
        raise BaselineV2CutoverError(
            "Baseline V2 cutover is production-only; APP_ENV=production is required"
        )
    _emit_stdout_checkpoint("app_env_check_ok")

    lock = baseline_v2.verify_v2_lock()
    slot_entries = _lock_slot_entries(lock)
    alternate_lineages = _branch_lineage_entries(lock, slot_entries)
    runtime_target_state = _runtime_target_state(lock)
    _emit_stdout_checkpoint("db_url_lookup_start")
    url = baseline_v2._database_url(database_url)
    _emit_stdout_checkpoint("db_url_lookup_ok")
    _emit_stdout_checkpoint("db_url_validate_start")
    baseline_v2.validate_runtime_database_url(url)
    _emit_stdout_checkpoint("db_url_validate_ok")

    def _run_db_phase() -> dict[str, Any]:
        _emit_stdout_checkpoint("db_cutover_phase_enter")
        return _run_db_cutover_phase(
            url,
            slot_entries,
            database_label="production DB",
            alternate_lineages=alternate_lineages,
        )

    _emit_stdout_checkpoint("db_cutover_phase_start")
    db_phase = _run_with_timeout(
        "db_cutover_phase",
        CUTOVER_DB_PHASE_TIMEOUT_SECONDS,
        _run_db_phase,
    )
    plan = db_phase["plan"]
    pre_state = db_phase["pre_state"]
    post_state = db_phase["post_state"]
    existing_tables = db_phase["existing_tables"]
    changed_existing_tables = db_phase["changed_existing_tables"]
    allowed_existing_table_row_count_changes = db_phase.get(
        "allowed_existing_table_row_count_changes",
        {},
    )
    dropped_existing_tables = db_phase.get("dropped_existing_tables", {})
    new_tables = db_phase["new_tables"]
    new_table_counts = db_phase["new_table_counts"]
    applied_slots = db_phase["applied_slots"]
    session_timeout_proof = db_phase["session_timeout_proof"]
    transaction_timeout_proof = db_phase["transaction_timeout_proof"]

    _set_progress_checkpoint("release_cutover.runtime_verify_start")
    _emit_stdout_checkpoint("runtime_verification_start")
    runtime_status = _run_with_timeout(
        "runtime_verification",
        CUTOVER_RUNTIME_VERIFY_TIMEOUT_SECONDS,
        lambda: _verify_runtime_with_cutover_timeouts(url),
    )
    _emit_stdout_checkpoint("runtime_verification_complete")
    final_runtime_state = {
        "schema_hash": str(runtime_status["schema_hash"]),
        "counts": _normalize_counts(dict(runtime_status["counts"])),
    }
    if not _runtime_state_equals(final_runtime_state, runtime_target_state):
        raise BaselineV2CutoverError(
            "post-cutover runtime verification did not converge to the lock target: "
            f"expected {runtime_target_state}, got {final_runtime_state}"
        )
    _set_progress_checkpoint("release_cutover.runtime_verify_success")

    return {
        "action": plan["action"],
        "current_slot": int(plan["current_slot"]["slot"]),
        "artifact_slot": int(plan["artifact_slot"]["slot"]),
        "target_slot": int(plan["target_slot"]["slot"]),
        "target_last_slot": str(plan["target_slot"]["filename"]),
        "lineage_name": str(plan.get("lineage_name", "clean")),
        "applied_slots": [slot["filename"] for slot in applied_slots],
        "pre_state": {
            "state_hash": str(pre_state["state_hash"]),
            "counts": _normalize_counts(dict(pre_state["counts"])),
        },
        "post_state": {
            "state_hash": str(post_state["state_hash"]),
            "counts": _normalize_counts(dict(post_state["counts"])),
        },
        "existing_tables": existing_tables,
        "existing_table_row_counts_unchanged": not changed_existing_tables,
        "changed_existing_tables": changed_existing_tables,
        "allowed_existing_table_row_count_changes": (
            allowed_existing_table_row_count_changes
        ),
        "dropped_existing_tables": dropped_existing_tables,
        "new_tables": new_tables,
        "new_table_counts": new_table_counts,
        "runtime_profile": str(runtime_status["profile"]),
        "runtime_state": str(runtime_status["state"]),
        "post_runtime": final_runtime_state,
        "session_timeout_proof": session_timeout_proof,
        "transaction_timeout_proof": transaction_timeout_proof,
        "runtime_timeout_proof": runtime_status.get("timeout_guc_proof"),
    }


def run_local_cutover(database_url: str | None = None) -> dict[str, Any]:
    lock = baseline_v2.verify_v2_lock()
    slot_entries = _lock_slot_entries(lock)
    url = baseline_v2._database_url(database_url)
    baseline_v2._require_local_database(url)

    db_phase = _run_with_timeout(
        "local_db_cutover_phase",
        CUTOVER_DB_PHASE_TIMEOUT_SECONDS,
        lambda: _run_stepwise_db_cutover_phase(
            url,
            slot_entries,
            database_label="local DB",
        ),
    )
    plan = db_phase["plan"]
    return {
        "action": plan["action"],
        "current_slot": int(plan["current_slot"]["slot"]),
        "artifact_slot": int(plan["artifact_slot"]["slot"]),
        "target_slot": int(plan["target_slot"]["slot"]),
        "target_last_slot": str(plan["target_slot"]["filename"]),
        "applied_slots": [slot["filename"] for slot in db_phase["applied_slots"]],
        "pre_state": db_phase["pre_state"],
        "post_state": db_phase["post_state"],
        "existing_tables": db_phase["existing_tables"],
        "existing_table_row_counts_unchanged": not db_phase["changed_existing_tables"],
        "changed_existing_tables": db_phase["changed_existing_tables"],
        "allowed_existing_table_row_count_changes": db_phase.get(
            "allowed_existing_table_row_count_changes",
            {},
        ),
        "dropped_existing_tables": db_phase.get("dropped_existing_tables", {}),
        "new_tables": db_phase["new_tables"],
        "new_table_counts": db_phase["new_table_counts"],
    }


def main() -> int:
    _emit_stdout_checkpoint("main_entry")
    if os.environ.get("DIPL_B184_MODE"):
        raise BaselineV2CutoverError("Private release mode is unsupported")
    try:
        _emit_stdout_checkpoint("release_command_wrapper_start")
        result = _run_with_timeout(
            "release_command",
            CUTOVER_TOTAL_TIMEOUT_SECONDS,
            run_cutover,
        )
    except BaselineV2CutoverTimeout as exc:
        print("BASELINE_V2_CUTOVER_STATUS=FAIL", flush=True)
        print("FAILURE=timeout", flush=True)
        print(f"TIMEOUT_OPERATION={exc.operation}", flush=True)
        print(f"TIMEOUT_SECONDS={exc.timeout_seconds:g}", flush=True)
        print(f"TIMEOUT_KIND={exc.timeout_kind}", flush=True)
        if exc.sqlstate:
            print(f"TIMEOUT_SQLSTATE={exc.sqlstate}", flush=True)
        if exc.db_message:
            print(f"TIMEOUT_DB_MESSAGE={exc.db_message}", flush=True)
        print(
            "LAST_PROGRESS_CHECKPOINT="
            + str(exc.progress_checkpoint or _last_progress_checkpoint()),
            flush=True,
        )
        _emit_stdout_checkpoint("final_state_stop_before_exit")
        print("FINAL_STATE=STOP", flush=True)
        return 1
    except Exception as exc:
        print("BASELINE_V2_CUTOVER_STATUS=FAIL", flush=True)
        print(f"FAILURE={exc}", flush=True)
        print(f"LAST_PROGRESS_CHECKPOINT={_last_progress_checkpoint()}", flush=True)
        _emit_stdout_checkpoint("final_state_stop_before_exit")
        print("FINAL_STATE=STOP", flush=True)
        return 1

    print("BASELINE_V2_CUTOVER_STATUS=PASS", flush=True)
    print(f"PROMOTION_ACTION={result['action']}", flush=True)
    print(f"CURRENT_SLOT={result['current_slot']}", flush=True)
    print(f"ARTIFACT_SLOT={result['artifact_slot']}", flush=True)
    print(f"TARGET_SLOT={result['target_slot']}", flush=True)
    print(f"TARGET_LAST_SLOT={result['target_last_slot']}", flush=True)
    print(f"APPLIED_SLOTS={json.dumps(result['applied_slots'])}", flush=True)
    print(f"PRE_STATE_HASH={result['pre_state']['state_hash']}", flush=True)
    print(f"PRE_COUNTS={json.dumps(result['pre_state']['counts'], sort_keys=True)}", flush=True)
    print(f"POST_STATE_HASH={result['post_state']['state_hash']}", flush=True)
    print(f"POST_COUNTS={json.dumps(result['post_state']['counts'], sort_keys=True)}", flush=True)
    print(
        "EXISTING_TABLE_ROW_COUNTS_UNCHANGED="
        + ("1" if result["existing_table_row_counts_unchanged"] else "0"),
        flush=True,
    )
    print(f"CHANGED_EXISTING_TABLES={json.dumps(result['changed_existing_tables'], sort_keys=True)}", flush=True)
    print(
        "ALLOWED_EXISTING_TABLE_ROW_COUNT_CHANGES="
        f"{json.dumps(result.get('allowed_existing_table_row_count_changes', {}), sort_keys=True)}",
        flush=True,
    )
    print(
        "DROPPED_EXISTING_TABLES="
        f"{json.dumps(result.get('dropped_existing_tables', {}), sort_keys=True)}",
        flush=True,
    )
    print(f"NEW_TABLES={json.dumps(result['new_tables'])}", flush=True)
    print(f"NEW_TABLE_COUNTS={json.dumps(result['new_table_counts'], sort_keys=True)}", flush=True)
    print(f"POST_RUNTIME_SCHEMA_HASH={result['post_runtime']['schema_hash']}", flush=True)
    print(f"POST_RUNTIME_COUNTS={json.dumps(result['post_runtime']['counts'], sort_keys=True)}", flush=True)
    print(f"RUNTIME_PROFILE={result['runtime_profile']}", flush=True)
    print(f"RUNTIME_STATE={result['runtime_state']}", flush=True)
    _emit_stdout_checkpoint("final_state_go_before_exit")
    print("FINAL_STATE=GO", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
