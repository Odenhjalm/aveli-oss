"""Local Home measurement support; never imports configuration or reads env files.

Use inside the canonical pytest process, after fixture seed/setup. Acquisition,
SQL execution, health checks and driver commands are deliberately different
units. In particular, sharing one connection does not turn many queries into
one query. Driver commands are not claimed to be measured network round trips.
"""
from __future__ import annotations

from collections import Counter
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from functools import wraps
import hashlib
import re
from time import perf_counter
from typing import Any, Iterator
from urllib.parse import urlsplit

import psycopg
from psycopg._connection_base import BaseConnection


def require_loopback_database(database_url: str) -> None:
    """Refuse hosted/multi-host DSNs before installing any instrumentation."""
    parsed = urlsplit(str(database_url))
    if (
        parsed.scheme not in {"postgres", "postgresql"}
        or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
        or parsed.query
        or not parsed.path.strip("/")
    ):
        raise ValueError("Home measurement requires an explicit loopback database")


class HomePerfCapture:
    """Task-local attribution with process-scoped hooks restored on every exit.

    One capture per process at a time. Await every child task inside the capture
    context: children inherit their parent's phase context, not a shared stack.
    SQL text/parameters, exception messages and identities never enter a report.
    """

    def __init__(self) -> None:
        self.records: list[dict[str, Any]] = []
        self.spans: list[dict[str, Any]] = []
        self._phase: ContextVar[tuple[str, ...]] = ContextVar(
            f"home_perf_phase_{id(self)}", default=("home",)
        )
        self._active: ContextVar[bool] = ContextVar(
            f"home_perf_active_{id(self)}", default=False
        )
        self._started = 0.0
        self.elapsed_ms = 0.0
        self.pool_stats_before: dict[str, int] = {}
        self.pool_stats_after: dict[str, int] = {}
        self._held = 0
        self.max_connections_held = 0

    def _record(self, kind: str, started: float, **fields: Any) -> None:
        self.records.append(
            {
                "kind": kind,
                "phase": "/".join(self._phase.get()),
                "start_ms": round((started - self._started) * 1000, 3),
                "duration_ms": round((perf_counter() - started) * 1000, 3),
                **fields,
            }
        )

    @contextmanager
    def phase(self, name: str) -> Iterator[None]:
        token = self._phase.set((*self._phase.get(), name))
        started = perf_counter()
        outcome = "success"
        try:
            yield
        except BaseException as exc:
            outcome = type(exc).__name__
            raise
        finally:
            self.spans.append(
                {
                    "phase": "/".join(self._phase.get()),
                    "start_ms": round((started - self._started) * 1000, 3),
                    "duration_ms": round((perf_counter() - started) * 1000, 3),
                    "outcome": outcome,
                }
            )
            self._phase.reset(token)

    def wrap_phase(self, monkeypatch: Any, owner: Any, name: str, phase: str) -> None:
        original = getattr(owner, name)

        @wraps(original)
        async def wrapped(*args: Any, **kwargs: Any):
            with self.phase(phase):
                return await original(*args, **kwargs)

        monkeypatch.setattr(owner, name, wrapped)

    @staticmethod
    def _query_metadata(query: Any, cursor: Any) -> dict[str, str]:
        if isinstance(query, bytes):
            text = query.decode("utf-8", errors="replace")
        elif isinstance(query, str):
            text = query
        else:
            text = query.as_string(cursor.connection)
        normalized = " ".join(text.split())
        token = re.match(r"[A-Za-z]+", normalized)
        return {
            "kind": "sql" if normalized else "health_check",
            "operation": token.group(0).upper() if token else "EMPTY",
            "fingerprint": hashlib.sha256(normalized.encode()).hexdigest()[:16],
        }

    @contextmanager
    def install(self, monkeypatch: Any, pool: Any, *, database_url: str):
        require_loopback_database(database_url)
        if self._active.get():
            raise RuntimeError("Home capture cannot be nested")
        original_execute = psycopg.AsyncCursor.execute
        original_executemany = psycopg.AsyncCursor.executemany
        original_command = BaseConnection._exec_command
        original_connection = pool.connection
        original_getconn = pool.getconn
        original_putconn = pool.putconn
        held_connections: set[int] = set()

        async def execute(cursor: Any, query: Any, *args: Any, **kwargs: Any):
            if not self._active.get():
                return await original_execute(cursor, query, *args, **kwargs)
            started = perf_counter()
            outcome = "success"
            try:
                return await original_execute(cursor, query, *args, **kwargs)
            except BaseException as exc:
                outcome = type(exc).__name__
                raise
            finally:
                metadata = self._query_metadata(query, cursor)
                kind = metadata.pop("kind")
                self._record(kind, started, executions=1, outcome=outcome, **metadata)

        async def executemany(cursor: Any, query: Any, params_seq: Any, *args: Any, **kwargs: Any):
            if not self._active.get():
                return await original_executemany(cursor, query, params_seq, *args, **kwargs)
            consumed = 0

            def counted_parameters():
                nonlocal consumed
                for params in params_seq:
                    consumed += 1
                    yield params

            started = perf_counter()
            outcome = "success"
            try:
                return await original_executemany(cursor, query, counted_parameters(), *args, **kwargs)
            except BaseException as exc:
                outcome = type(exc).__name__
                raise
            finally:
                metadata = self._query_metadata(query, cursor)
                kind = metadata.pop("kind")
                # On an error this is submitted/consumed rows, not rows claimed
                # successful. Outcome makes that distinction explicit.
                self._record(kind, started, executions=consumed, outcome=outcome, **metadata)

        def command(connection: Any, query: Any, *args: Any, **kwargs: Any):
            if not self._active.get():
                return (yield from original_command(connection, query, *args, **kwargs))
            started = perf_counter()
            outcome = "success"
            try:
                return (yield from original_command(connection, query, *args, **kwargs))
            except BaseException as exc:
                outcome = type(exc).__name__
                raise
            finally:
                text = query.decode(errors="replace") if isinstance(query, bytes) else str(query)
                operation = text.strip().split(maxsplit=1)[0].upper() if text.strip() else "EMPTY"
                self._record("driver_command", started, operation=operation, outcome=outcome)

        @asynccontextmanager
        async def connection(*args: Any, **kwargs: Any):
            if not self._active.get():
                async with original_connection(*args, **kwargs) as conn:
                    yield conn
                return
            started = perf_counter()
            async with original_connection(*args, **kwargs) as conn:
                self._record("pool_context", started, outcome="success")
                yield conn

        async def getconn(*args: Any, **kwargs: Any):
            if not self._active.get():
                return await original_getconn(*args, **kwargs)
            started = perf_counter()
            outcome = "success"
            try:
                conn = await original_getconn(*args, **kwargs)
                held_connections.add(id(conn))
                self._held += 1
                self.max_connections_held = max(self.max_connections_held, self._held)
                return conn
            except BaseException as exc:
                outcome = type(exc).__name__
                raise
            finally:
                self._record("pool_acquisition", started, outcome=outcome)

        async def putconn(conn: Any, *args: Any, **kwargs: Any):
            if not self._active.get() or id(conn) not in held_connections:
                return await original_putconn(conn, *args, **kwargs)
            started = perf_counter()
            outcome = "success"
            try:
                return await original_putconn(conn, *args, **kwargs)
            except BaseException as exc:
                outcome = type(exc).__name__
                raise
            finally:
                if id(conn) in held_connections:
                    held_connections.remove(id(conn))
                    self._held -= 1
                self._record("pool_release", started, outcome=outcome)

        with monkeypatch.context() as hooks:
            hooks.setattr(psycopg.AsyncCursor, "execute", execute)
            hooks.setattr(psycopg.AsyncCursor, "executemany", executemany)
            hooks.setattr(BaseConnection, "_exec_command", command)
            hooks.setattr(pool, "connection", connection)
            hooks.setattr(pool, "getconn", getconn)
            hooks.setattr(pool, "putconn", putconn)
            self.pool_stats_before = dict(pool.get_stats())
            self._started = perf_counter()
            token = self._active.set(True)
            try:
                yield self
            finally:
                self.elapsed_ms = (perf_counter() - self._started) * 1000
                self.pool_stats_after = dict(pool.get_stats())
                self._active.reset(token)

    def report(self) -> dict[str, Any]:
        counts = Counter()
        by_phase: dict[str, Counter] = {}
        commands = Counter()
        for record in self.records:
            kind = record["kind"]
            units = record.get("executions", 1)
            counts[kind] += units
            by_phase.setdefault(record["phase"], Counter())[kind] += units
            if record["outcome"] != "success":
                counts["failed_operations"] += 1
            if kind == "driver_command":
                commands[record["operation"]] += 1
        cumulative_keys = {"requests_num", "requests_queued", "requests_wait_ms", "requests_errors"}
        return {
            "elapsed_ms": round(self.elapsed_ms, 3),
            "counts": dict(counts),
            "driver_commands": dict(commands),
            "by_phase": {phase: dict(count) for phase, count in sorted(by_phase.items())},
            "max_connections_held": self.max_connections_held,
            "pool_cumulative_delta": {
                key: self.pool_stats_after.get(key, 0) - self.pool_stats_before.get(key, 0)
                for key in sorted(cumulative_keys)
            },
            "pool_waiters_after": self.pool_stats_after.get("requests_waiting", 0),
            "spans": self.spans,
            "operations": self.records,
        }


def instrument_home_phases(capture: HomePerfCapture, monkeypatch: Any, service: Any) -> None:
    """Wrap production reads, including prefetched classroom facts, without
    enabling production logging or serializing an extra response for telemetry.
    """
    for name, phase in (
        ("_continue_learning_projection", "continue_learning"),
        ("_celestial_timeline_projection", "celestial"),
        ("_home_classrooms_projection", "classrooms"),
        ("_home_next_lesson_release_events", "next_lesson_release"),
        ("_intro_selection_available_celestial_event", "intro_selection"),
        ("_intro_completion_special_offer_celestial_events", "special_offers"),
        ("_ongoing_course_payload", "ongoing_payload"),
    ):
        capture.wrap_phase(monkeypatch, service, name, phase)
    for owner, name, phase in (
        (service.courses_repo, "list_home_entry_ongoing_course_rows", "ongoing_rows"),
        (service.lesson_progression_navigation_service, "read_course_navigation_state", "navigation"),
        (service.classroom_projection_service, "build_home_classroom_access_facts", "access_facts"),
        (service.classroom_projection_service, "read_home_classroom_access_summary", "access_summary"),
        (service.intro_exploration_recommendation_service, "read_intro_explore_recommendation", "intro_explore"),
        (service.celestial_gathering_timeline_service, "list_celestial_gathering_events", "gatherings"),
    ):
        capture.wrap_phase(monkeypatch, owner, name, phase)
