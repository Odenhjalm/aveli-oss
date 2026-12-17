"""A sequential Home phase shares one checkout without sharing its authority."""
from __future__ import annotations

import asyncio
from contextvars import copy_context
from uuid import uuid4

import psycopg
from psycopg_pool import PoolTimeout
import pytest

from app import db
from app.config import settings
from tests.home_perf_capture import HomePerfCapture
from tests.test_home_read_scope import (
    _assert_ordinary_write_rolls_back,
    _autocommit_on_checkout,
    _database_url,
    _isolated_pool,
    _observe_returns,
    _replay_context_values,
)


pytestmark = pytest.mark.anyio("asyncio")


@pytest.fixture
async def small_pool(monkeypatch):
    monkeypatch.setattr(settings, "enable_test_session_headers", False)
    async with _isolated_pool() as pool:
        yield pool


async def test_empty_phase_does_not_acquire_a_connection(small_pool, monkeypatch):
    capture = HomePerfCapture()
    with capture.install(monkeypatch, small_pool, database_url=_database_url()):
        with small_pool.home_read_scope():
            async with small_pool.home_read_phase():
                pass
    assert capture.report()["counts"] == {}
    assert capture.report()["pool_cumulative_delta"]["requests_num"] == 0


async def test_multiple_queries_and_nested_phases_share_one_real_checkout(
    small_pool, monkeypatch
):
    capture = HomePerfCapture()
    returned = _observe_returns(monkeypatch, small_pool)
    with capture.install(monkeypatch, small_pool, database_url=_database_url()):
        with small_pool.home_read_scope():
            async with small_pool.home_read_phase():
                async with small_pool.connection() as first:
                    await first.execute("SELECT 1")
                    # Nested contexts would deadlock a size-one pool if they
                    # attempted physical acquisition rather than a phase loan.
                    async with small_pool.home_read_phase():
                        async with small_pool.connection(timeout=0.1) as second:
                            assert second is first
                            await second.execute("SELECT 2")
                            await second.commit()
                assert returned == []
                async with small_pool.connection() as third:
                    assert third is first
                    assert third.autocommit is True
                    await third.execute("SELECT 3")
                assert returned == []
            assert returned == [(first, False, False)]
    report = capture.report()
    assert report["counts"]["pool_context"] == 3
    assert report["counts"]["pool_acquisition"] == 1
    assert report["counts"]["pool_release"] == 1
    assert report["counts"]["health_check"] == 1
    assert report["counts"]["sql"] == 3
    assert report["driver_commands"].get("BEGIN", 0) == 0
    assert report["driver_commands"].get("COMMIT", 0) == 0
    assert report["max_connections_held"] == 1
    await _assert_ordinary_write_rolls_back(small_pool)


async def test_phase_sql_error_releases_checkout_and_preserves_ordinary_rollback(
    small_pool, monkeypatch
):
    returned = _observe_returns(monkeypatch, small_pool)
    with pytest.raises(psycopg.errors.DivisionByZero):
        with small_pool.home_read_scope():
            async with small_pool.home_read_phase():
                async with small_pool.connection() as conn:
                    await conn.execute("SELECT 1 / 0")
    assert returned == [(conn, False, False)]
    await _assert_ordinary_write_rolls_back(small_pool)


async def test_caught_statement_error_does_not_poison_later_phase_reads(small_pool):
    with small_pool.home_read_scope():
        async with small_pool.home_read_phase():
            with pytest.raises(psycopg.errors.DivisionByZero):
                async with small_pool.connection() as first:
                    await first.execute("SELECT 1 / 0")
            async with small_pool.connection() as second:
                assert second is first
                assert await (await second.execute("SELECT 2")).fetchone() == (2,)
    await _assert_ordinary_write_rolls_back(small_pool)


@pytest.mark.parametrize("repeat_during_restore", [False, True])
async def test_cancelled_phase_releases_or_discards_before_next_request(
    small_pool, monkeypatch, repeat_during_restore
):
    entered = asyncio.Event()
    restoring = asyncio.Event()
    release_restore = asyncio.Event()
    target = None
    original = psycopg.AsyncConnection.set_autocommit
    returned = _observe_returns(monkeypatch, small_pool)

    async def set_autocommit(conn, value):
        if repeat_during_restore and conn is target and value is False:
            restoring.set()
            await release_restore.wait()
        return await original(conn, value)

    monkeypatch.setattr(psycopg.AsyncConnection, "set_autocommit", set_autocommit)

    async def request():
        nonlocal target
        with small_pool.home_read_scope():
            async with small_pool.home_read_phase():
                async with small_pool.connection() as conn:
                    target = conn
                    await conn.execute("SELECT 1")
                entered.set()
                await asyncio.Event().wait()

    task = asyncio.create_task(request())
    try:
        await asyncio.wait_for(entered.wait(), timeout=2)
        task.cancel()
        if repeat_during_restore:
            await asyncio.wait_for(restoring.wait(), timeout=2)
            task.cancel()
        release_restore.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, timeout=2)
    finally:
        release_restore.set()
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    assert len(returned) == 1
    assert all(closed or not auto for _, closed, auto in returned)
    await _assert_ordinary_write_rolls_back(small_pool)


@pytest.mark.parametrize("body_error", [False, True])
async def test_phase_restore_failure_discards_and_preserves_original_error(
    small_pool, monkeypatch, body_error
):
    class RestoreFailure(RuntimeError):
        pass

    target = None
    armed = False
    original = psycopg.AsyncConnection.set_autocommit
    returned = _observe_returns(monkeypatch, small_pool)

    async def set_autocommit(conn, value):
        nonlocal armed
        if conn is target and armed and value is False:
            armed = False
            raise RestoreFailure("injected phase restoration failure")
        return await original(conn, value)

    monkeypatch.setattr(psycopg.AsyncConnection, "set_autocommit", set_autocommit)
    expected = psycopg.errors.DivisionByZero if body_error else RestoreFailure
    with pytest.raises(expected):
        with small_pool.home_read_scope():
            async with small_pool.home_read_phase():
                async with small_pool.connection() as conn:
                    target = conn
                    before_pid = conn.info.backend_pid
                    armed = True
                    await conn.execute("SELECT 1 / 0" if body_error else "SELECT 1")
    assert returned == [(target, True, True)]
    async with small_pool.connection() as replacement:
        assert replacement.info.backend_pid != before_pid
    await _assert_ordinary_write_rolls_back(small_pool)


async def test_phase_requires_live_scope_from_same_pool(small_pool, monkeypatch):
    capture = HomePerfCapture()
    with capture.install(monkeypatch, small_pool, database_url=_database_url()):
        with pytest.raises(RuntimeError, match="owning Home scope"):
            async with small_pool.home_read_phase():
                pytest.fail("phase entered without its Home scope")
        async with _isolated_pool() as other:
            with other.home_read_scope():
                with pytest.raises(RuntimeError, match="owning Home scope"):
                    async with small_pool.home_read_phase():
                        pytest.fail("phase entered with another pool's scope")
        with small_pool.home_read_scope():
            expired = copy_context()
        with _replay_context_values(expired):
            with pytest.raises(RuntimeError, match="owning Home scope"):
                async with small_pool.home_read_phase():
                    pytest.fail("phase entered with an expired Home scope")
    assert capture.report()["counts"].get("pool_acquisition", 0) == 0


async def test_another_pool_never_borrows_the_phase_connection(small_pool):
    async with _isolated_pool() as other:
        with small_pool.home_read_scope():
            async with small_pool.home_read_phase():
                async with small_pool.connection() as held:
                    async with other.connection() as unrelated:
                        assert unrelated is not held
                        assert unrelated.autocommit is False
                        await unrelated.execute("SELECT 1")


async def test_child_cannot_inherit_phase_authority_or_borrow_held_connection(small_pool):
    async def child_without_scope():
        with pytest.raises(RuntimeError, match="owning Home scope"):
            async with small_pool.home_read_phase():
                pytest.fail("child inherited parent's Home authority")
        with pytest.raises(PoolTimeout):
            async with small_pool.connection(timeout=0.03):
                pytest.fail("child borrowed the parent's held connection")

    async def child_with_own_scope():
        with small_pool.home_read_scope():
            async with small_pool.home_read_phase():
                assert await _autocommit_on_checkout(small_pool) is True

    with small_pool.home_read_scope():
        async with small_pool.home_read_phase():
            async with small_pool.connection() as held:
                await held.execute("SELECT 1")
            await asyncio.wait_for(
                asyncio.create_task(child_without_scope()), timeout=2
            )
        # After the parent's phase releases its lease the child can explicitly
        # acquire one for its own authority, without inheriting the old phase.
        await asyncio.wait_for(
            asyncio.create_task(child_with_own_scope()), timeout=2
        )
    await _assert_ordinary_write_rolls_back(small_pool)


async def test_different_scope_epoch_cannot_borrow_outer_phase(small_pool):
    with small_pool.home_read_scope():
        async with small_pool.home_read_phase():
            async with small_pool.connection() as first:
                await first.execute("SELECT 1")
            with small_pool.home_read_scope():
                with pytest.raises(PoolTimeout):
                    async with small_pool.connection(timeout=0.03):
                        pytest.fail("a new scope epoch borrowed the old phase lease")
            async with small_pool.connection() as resumed:
                assert resumed is first
                await resumed.execute("SELECT 2")


async def test_expired_phase_context_cannot_reuse_a_released_lease(
    small_pool, monkeypatch
):
    capture = HomePerfCapture()
    with capture.install(monkeypatch, small_pool, database_url=_database_url()):
        with small_pool.home_read_scope():
            async with small_pool.home_read_phase():
                await _autocommit_on_checkout(small_pool)
                captured_phase = copy_context()
            # Keep the original owning scope live: otherwise its own lifetime
            # guard could mask a missing phase-lifetime guard.
            with _replay_context_values(captured_phase):
                assert await _autocommit_on_checkout(small_pool) is True
                async with small_pool.home_read_phase():
                    assert await _autocommit_on_checkout(small_pool) is True
    report = capture.report()
    assert report["counts"]["pool_acquisition"] == 3
    assert report["counts"]["pool_release"] == 3
    assert report["counts"]["sql"] == 3
    assert report["max_connections_held"] == 1
    await _assert_ordinary_write_rolls_back(small_pool)


@pytest.mark.parametrize("already_borrowed", [False, True])
async def test_test_session_change_is_rejected_before_borrow(
    small_pool, monkeypatch, already_borrowed
):
    monkeypatch.setattr(settings, "enable_test_session_headers", True)
    session_id, other_id = str(uuid4()), str(uuid4())
    acquired = []
    original = small_pool.getconn

    async def getconn(*args, **kwargs):
        conn = await original(*args, **kwargs)
        acquired.append(conn)
        return conn

    monkeypatch.setattr(small_pool, "getconn", getconn)
    with db.use_test_session(session_id):
        with small_pool.home_read_scope():
            async with small_pool.home_read_phase():
                if already_borrowed:
                    async with small_pool.connection() as conn:
                        row = await (await conn.execute(
                            "SELECT current_setting('app.test_session_id')"
                        )).fetchone()
                        assert row == (session_id,)
                with db.use_test_session(other_id):
                    with pytest.raises(RuntimeError, match="change test session"):
                        async with small_pool.connection():
                            pytest.fail("changed session borrowed the phase connection")
                    with pytest.raises(RuntimeError, match="change test session"):
                        async with small_pool.home_read_phase():
                            pytest.fail("nested phase accepted a changed session")
                assert len(acquired) == int(already_borrowed)
    with db.use_test_session(other_id):
        async with small_pool.connection() as conn:
            assert conn.autocommit is False
            row = await (await conn.execute(
                "SELECT current_setting('app.test_session_id')"
            )).fetchone()
            assert row == (other_id,)
