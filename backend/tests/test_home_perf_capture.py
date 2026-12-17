"""Exercise the measurement instrument against actual loopback psycopg."""
from __future__ import annotations

import asyncio
import json

import psycopg
import pytest

from app import db
from app.config import settings
from tests.home_perf_capture import HomePerfCapture, require_loopback_database


pytestmark = pytest.mark.anyio("asyncio")


def _database_url() -> str:
    return settings.database_url.unicode_string()


@pytest.mark.parametrize("dsn", [
    "postgresql://someone:secret@db.example.test/main",
    "postgresql://postgres@localhost/local?host=db.example.test",
    "postgresql://postgres@localhost/",
])
def test_measurement_refuses_nonlocal_or_overridden_targets(dsn):
    with pytest.raises(ValueError, match="explicit loopback"):
        require_loopback_database(dsn)


async def test_sql_count_remains_distinct_from_checkout_and_redacts_values(monkeypatch):
    monkeypatch.setattr(settings, "enable_test_session_headers", False)
    capture = HomePerfCapture()
    with capture.install(monkeypatch, db.pool, database_url=_database_url()):
        with capture.phase("two_queries"):
            async with db.pool.connection() as conn:
                await conn.execute("SELECT %s::text", ("private-test-value",))
                await conn.execute("SELECT 2")
    report = capture.report()
    assert report["counts"]["pool_acquisition"] == 1
    assert report["counts"]["sql"] == 2
    assert report["driver_commands"]["BEGIN"] == 1
    assert report["driver_commands"]["COMMIT"] == 1
    assert report["by_phase"]["home/two_queries"]["sql"] == 2
    assert "private-test-value" not in json.dumps(report)
    assert "SELECT 2" not in json.dumps(report)


async def test_concurrent_tasks_keep_their_own_phase(monkeypatch):
    monkeypatch.setattr(settings, "enable_test_session_headers", False)
    capture = HomePerfCapture()
    both_started = asyncio.Event()
    arrived = 0

    async def query(phase: str):
        nonlocal arrived
        with capture.phase(phase):
            arrived += 1
            if arrived == 2:
                both_started.set()
            await both_started.wait()
            async with db.pool.connection() as conn:
                await conn.execute("SELECT 1")

    with capture.install(monkeypatch, db.pool, database_url=_database_url()):
        await asyncio.gather(query("first"), query("second"))
    report = capture.report()
    assert report["by_phase"]["home/first"]["sql"] == 1
    assert report["by_phase"]["home/second"]["sql"] == 1
    assert "home/first/second" not in report["by_phase"]


async def test_failed_sql_and_cancellation_restore_hooks_and_connections(monkeypatch):
    monkeypatch.setattr(settings, "enable_test_session_headers", False)
    original_execute = psycopg.AsyncCursor.execute
    original_connection = db.pool.connection
    capture = HomePerfCapture()
    with pytest.raises(psycopg.errors.DivisionByZero):
        with capture.install(monkeypatch, db.pool, database_url=_database_url()):
            with capture.phase("failure"):
                async with db.pool.connection() as conn:
                    await conn.execute("SELECT 1 / 0")
    assert psycopg.AsyncCursor.execute is original_execute
    assert db.pool.connection == original_connection
    assert capture.report()["counts"]["failed_operations"] == 1
    assert capture.report()["driver_commands"]["ROLLBACK"] == 1

    cancelled = HomePerfCapture()
    with pytest.raises(asyncio.CancelledError):
        with cancelled.install(monkeypatch, db.pool, database_url=_database_url()):
            with cancelled.phase("cancelled"):
                async with db.pool.connection() as conn:
                    await conn.execute("SELECT 1")
                    raise asyncio.CancelledError()
    assert psycopg.AsyncCursor.execute is original_execute
    assert db.pool.connection == original_connection
    assert cancelled.report()["spans"][0]["outcome"] == "CancelledError"
    async with db.pool.connection() as conn:
        assert (await (await conn.execute("SELECT 1")).fetchone())[0] == 1


async def test_executemany_counts_submitted_executions_not_one_call(monkeypatch):
    monkeypatch.setattr(settings, "enable_test_session_headers", False)
    capture = HomePerfCapture()
    with capture.install(monkeypatch, db.pool, database_url=_database_url()):
        async with db.pool.connection() as conn:
            async with conn.cursor() as cur:
                await cur.executemany("SELECT %s::int", [(1,), (2,), (3,)])
    assert capture.report()["counts"]["pool_acquisition"] == 1
    assert capture.report()["counts"]["sql"] == 3
