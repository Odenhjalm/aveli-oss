"""Home autocommit stays inside its owning pool, task and scope lifetime.

Each lifecycle test uses a real, disposable size-one pool against the test
runner's explicit loopback database. No process-global pool is resized or
closed. Temporary write probes exercise ordinary rollback after Home cleanup.
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, contextmanager, nullcontext
from contextvars import copy_context
from time import monotonic
from uuid import uuid4

import psycopg
from psycopg.pq import TransactionStatus
from psycopg_pool import PoolTimeout
import pytest

from app import db
from app.config import settings
from tests.home_perf_capture import HomePerfCapture, require_loopback_database


pytestmark = pytest.mark.anyio("asyncio")


def _database_url() -> str:
    value = settings.database_url.unicode_string()
    require_loopback_database(value)
    return value


@asynccontextmanager
async def _isolated_pool(*, autocommit=False, statement_timeout_ms=1000):
    pool = db.ContextAwareAsyncConnectionPool(
        conninfo=_database_url(),
        kwargs={
            "autocommit": autocommit,
            "prepare_threshold": None,
            "options": f"-c statement_timeout={statement_timeout_ms}",
        },
        min_size=1,
        max_size=1,
        timeout=2,
        check=db.ContextAwareAsyncConnectionPool.check_connection,
        open=False,
    )
    await pool.open(wait=True)
    try:
        yield pool
    finally:
        await pool.close()


@pytest.fixture
async def small_pool(monkeypatch):
    # conftest enables a set_config + COMMIT on every checkout. Exact driver
    # counts below exclude that test-only work; its enabled path has its own test.
    monkeypatch.setattr(settings, "enable_test_session_headers", False)
    async with _isolated_pool() as pool:
        yield pool


async def _assert_ordinary_write_rolls_back(pool):
    async with pool.connection() as conn:
        assert conn.autocommit is False
        assert conn.info.transaction_status == TransactionStatus.IDLE
        await conn.execute(
            "CREATE TEMP TABLE IF NOT EXISTS home_scope_write_probe (value integer)"
        )
        await conn.execute("TRUNCATE home_scope_write_probe")
    with pytest.raises(ValueError, match="rollback probe"):
        async with pool.connection() as conn:
            await conn.execute("INSERT INTO home_scope_write_probe VALUES (1)")
            assert conn.info.transaction_status == TransactionStatus.INTRANS
            raise ValueError("rollback probe")
    async with pool.connection() as conn:
        row = await (await conn.execute(
            "SELECT count(*) FROM home_scope_write_probe"
        )).fetchone()
        assert row == (0,)


async def _autocommit_on_checkout(pool):
    async with pool.connection() as conn:
        await conn.execute("SELECT 1")
        return conn.autocommit


def _observe_returns(monkeypatch, pool):
    returned = []
    original = pool.putconn

    async def putconn(conn):
        returned.append((conn, conn.closed, conn.autocommit))
        await original(conn)

    monkeypatch.setattr(pool, "putconn", putconn)
    return returned


@contextmanager
def _replay_context_values(captured):
    tokens = [(var, var.set(value)) for var, value in captured.items()]
    try:
        yield
    finally:
        for var, token in reversed(tokens):
            var.reset(token)


async def test_home_read_scope_removes_transactions_and_restores_before_return(
    small_pool, monkeypatch
):
    returned = _observe_returns(monkeypatch, small_pool)
    capture = HomePerfCapture()
    with capture.install(monkeypatch, small_pool, database_url=_database_url()):
        with small_pool.home_read_scope():
            async with small_pool.connection() as conn:
                assert conn.autocommit is True
                await conn.execute("SELECT 1")
                await conn.execute("SELECT 2")
                # Several existing read repositories explicitly commit after
                # their SELECT. That must remain harmless under this scope.
                await conn.commit()
                assert conn.info.transaction_status == TransactionStatus.IDLE
    report = capture.report()
    assert report["counts"]["pool_acquisition"] == 1
    assert report["counts"]["sql"] == 2
    assert report["driver_commands"].get("BEGIN", 0) == 0
    assert report["driver_commands"].get("COMMIT", 0) == 0
    assert returned == [(conn, False, False)]
    await _assert_ordinary_write_rolls_back(small_pool)


async def test_home_sql_error_preserves_error_and_ordinary_rollback(small_pool):
    with pytest.raises(psycopg.errors.DivisionByZero):
        with small_pool.home_read_scope():
            async with small_pool.connection() as conn:
                await conn.execute("SELECT 1 / 0")
    await _assert_ordinary_write_rolls_back(small_pool)


async def test_unexpected_explicit_transaction_is_discarded_without_commit(
    small_pool, monkeypatch
):
    async with small_pool.connection() as conn:
        await conn.execute("CREATE TEMP TABLE home_unexpected_write (value integer)")
    returned = _observe_returns(monkeypatch, small_pool)
    capture = HomePerfCapture()
    with capture.install(monkeypatch, small_pool, database_url=_database_url()):
        with pytest.raises(psycopg.ProgrammingError, match="autocommit"):
            with small_pool.home_read_scope():
                async with small_pool.connection() as conn:
                    before_pid = conn.info.backend_pid
                    await conn.execute("BEGIN")
                    await conn.execute("INSERT INTO home_unexpected_write VALUES (1)")
                    assert conn.info.transaction_status == TransactionStatus.INTRANS
    # The outer psycopg connection context must never commit an accidental
    # transaction from an audited Home reader while returning it to the pool.
    assert capture.report()["driver_commands"].get("COMMIT", 0) == 0
    assert returned == [(conn, True, True)]
    async with small_pool.connection() as replacement:
        assert replacement.info.backend_pid != before_pid
        assert replacement.autocommit is False
    await _assert_ordinary_write_rolls_back(small_pool)


async def test_home_statement_timeout_cleans_up_before_ordinary_write(monkeypatch):
    monkeypatch.setattr(settings, "enable_test_session_headers", False)
    async with _isolated_pool(statement_timeout_ms=100) as pool:
        with pytest.raises(psycopg.errors.QueryCanceled):
            with pool.home_read_scope():
                async with pool.connection() as conn:
                    await conn.execute("SELECT pg_sleep(1)")
        await _assert_ordinary_write_rolls_back(pool)


async def test_home_checkout_timeout_does_not_change_existing_holder(small_pool):
    async with small_pool.connection() as holder:
        with pytest.raises(PoolTimeout):
            with small_pool.home_read_scope():
                async with small_pool.connection(timeout=0.03):
                    pytest.fail("a size-one pool cannot supply a second connection")
        assert holder.autocommit is False
        await holder.execute("SELECT 1")
        assert holder.info.transaction_status == TransactionStatus.INTRANS
    await _assert_ordinary_write_rolls_back(small_pool)


@pytest.mark.parametrize("while_query_running", [False, True])
async def test_home_cancellation_returns_a_clean_connection(
    small_pool, monkeypatch, while_query_running
):
    entered = asyncio.Event()
    held = []
    returned = _observe_returns(monkeypatch, small_pool)

    async def request():
        with small_pool.home_read_scope():
            async with small_pool.connection() as conn:
                held.append(conn)
                entered.set()
                if while_query_running:
                    await conn.execute("SELECT pg_sleep(10)")
                else:
                    await asyncio.Event().wait()

    task = asyncio.create_task(request())
    try:
        await asyncio.wait_for(entered.wait(), timeout=2)
        if while_query_running:
            # Observe the exact backend rather than assuming a sleep in this
            # test means the database command has reached PostgreSQL.
            async with await psycopg.AsyncConnection.connect(
                _database_url(), autocommit=True
            ) as observer:
                deadline = monotonic() + 2
                while True:
                    row = await (await observer.execute(
                        "SELECT wait_event FROM pg_stat_activity WHERE pid = %s",
                        (held[0].info.backend_pid,),
                    )).fetchone()
                    if row == ("PgSleep",):
                        break
                    assert monotonic() < deadline, "query did not enter PgSleep"
                    assert not task.done(), "query completed before cancellation"
                    await asyncio.sleep(0.005)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, timeout=2)
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    assert returned and all(closed or not auto for _, closed, auto in returned)
    await _assert_ordinary_write_rolls_back(small_pool)


@pytest.mark.parametrize("body_error", [False, True])
async def test_home_restore_failure_discards_before_pool_return(
    small_pool, monkeypatch, body_error
):
    class RestoreFailure(RuntimeError):
        pass

    returned = _observe_returns(monkeypatch, small_pool)
    original = psycopg.AsyncConnection.set_autocommit
    target = None
    armed = False
    failed = False

    async def set_autocommit(conn, value):
        nonlocal armed, failed
        if conn is target and armed and value is False:
            armed = False
            failed = True
            raise RestoreFailure("injected Home restoration failure")
        return await original(conn, value)

    monkeypatch.setattr(psycopg.AsyncConnection, "set_autocommit", set_autocommit)
    expected = psycopg.errors.DivisionByZero if body_error else RestoreFailure
    with pytest.raises(expected):
        with small_pool.home_read_scope():
            async with small_pool.connection() as conn:
                target = conn
                before_pid = conn.info.backend_pid
                armed = True
                await conn.execute("SELECT 1 / 0" if body_error else "SELECT 1")
    assert failed
    assert returned == [(target, True, True)]
    async with small_pool.connection() as replacement:
        assert replacement.info.backend_pid != before_pid
        assert replacement.autocommit is False
    await _assert_ordinary_write_rolls_back(small_pool)


async def test_repeat_cancellation_during_restore_never_returns_live_autocommit(
    small_pool, monkeypatch
):
    entered = asyncio.Event()
    restoring = asyncio.Event()
    release_restore = asyncio.Event()
    original = psycopg.AsyncConnection.set_autocommit
    returned = _observe_returns(monkeypatch, small_pool)
    target = None

    async def set_autocommit(conn, value):
        if conn is target and value is False:
            restoring.set()
            await release_restore.wait()
        return await original(conn, value)

    monkeypatch.setattr(psycopg.AsyncConnection, "set_autocommit", set_autocommit)

    async def request():
        nonlocal target
        with small_pool.home_read_scope():
            async with small_pool.connection() as conn:
                target = conn
                entered.set()
                await asyncio.Event().wait()

    task = asyncio.create_task(request())
    try:
        await asyncio.wait_for(entered.wait(), timeout=2)
        task.cancel()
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
    assert returned and all(closed or not auto for _, closed, auto in returned)
    await _assert_ordinary_write_rolls_back(small_pool)


async def test_home_scope_restores_an_originally_autocommit_pool(monkeypatch):
    monkeypatch.setattr(settings, "enable_test_session_headers", False)
    async with _isolated_pool(autocommit=True) as pool:
        with pool.home_read_scope():
            assert await _autocommit_on_checkout(pool) is True
        assert await _autocommit_on_checkout(pool) is True


async def test_same_task_nested_scope_preserves_outer_scope(small_pool):
    with small_pool.home_read_scope():
        assert await _autocommit_on_checkout(small_pool) is True
        with small_pool.home_read_scope():
            assert await _autocommit_on_checkout(small_pool) is True
        assert await _autocommit_on_checkout(small_pool) is True
    assert await _autocommit_on_checkout(small_pool) is False


async def test_home_scope_does_not_change_another_pool(small_pool):
    async with _isolated_pool() as other:
        with small_pool.home_read_scope():
            assert await _autocommit_on_checkout(other) is False
            assert await _autocommit_on_checkout(small_pool) is True


async def test_inherited_child_context_does_not_activate_home_scope(small_pool):
    async def child():
        assert await _autocommit_on_checkout(small_pool) is False
        with small_pool.home_read_scope():
            assert await _autocommit_on_checkout(small_pool) is True
        assert await _autocommit_on_checkout(small_pool) is False

    with small_pool.home_read_scope():
        # No held parent checkout: the child's ordinary checkout can complete
        # even though this pool deliberately contains only one connection.
        task = asyncio.create_task(child())
        await asyncio.wait_for(task, timeout=2)
        assert await _autocommit_on_checkout(small_pool) is True
    assert await _autocommit_on_checkout(small_pool) is False


async def test_expired_context_cannot_reactivate_scope_in_its_original_task(small_pool):
    with small_pool.home_read_scope():
        captured = copy_context()
        assert await _autocommit_on_checkout(small_pool) is True
    with _replay_context_values(captured):
        assert await _autocommit_on_checkout(small_pool) is False
        with small_pool.home_read_scope():
            assert await _autocommit_on_checkout(small_pool) is True
        assert await _autocommit_on_checkout(small_pool) is False


async def test_test_session_setup_finishes_before_home_autocommit(
    small_pool, monkeypatch
):
    monkeypatch.setattr(settings, "enable_test_session_headers", True)
    original = db._apply_test_session_setting
    applied = []
    session_id = str(uuid4())

    async def apply(conn):
        assert conn.autocommit is False
        await original(conn)
        assert conn.autocommit is False
        assert conn.info.transaction_status == TransactionStatus.IDLE
        applied.append(conn)

    monkeypatch.setattr(db, "_apply_test_session_setting", apply)
    with db.use_test_session(session_id):
        with small_pool.home_read_scope():
            async with small_pool.connection() as conn:
                assert conn.autocommit is True
                row = await (await conn.execute(
                    "SELECT current_setting('app.test_session_id')"
                )).fetchone()
                assert row == (session_id,)
    assert applied == [conn]
    assert conn.autocommit is False


async def test_concurrent_scopes_keep_test_sessions_and_ordinary_requests_separate(
    small_pool, monkeypatch
):
    monkeypatch.setattr(settings, "enable_test_session_headers", True)
    first_entered = asyncio.Event()
    release_first = asyncio.Event()
    session_ids = [str(uuid4()) for _ in range(3)]
    returned = _observe_returns(monkeypatch, small_pool)

    async def request(index, home):
        with db.use_test_session(session_ids[index]):
            scope = small_pool.home_read_scope() if home else nullcontext()
            with scope:
                async with small_pool.connection() as conn:
                    if index == 0:
                        first_entered.set()
                        await release_first.wait()
                    row = await (await conn.execute(
                        "SELECT current_setting('app.test_session_id')"
                    )).fetchone()
                    assert row == (session_ids[index],)
                    assert conn.autocommit is home

    first = asyncio.create_task(request(0, True))
    tasks = [first]
    try:
        await asyncio.wait_for(first_entered.wait(), timeout=2)
        tasks.extend([
            asyncio.create_task(request(1, True)),
            asyncio.create_task(request(2, False)),
        ])
        release_first.set()
        await asyncio.wait_for(asyncio.gather(*tasks), timeout=3)
    finally:
        release_first.set()
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    assert len(returned) == 3
    assert all(not closed and not auto for _, closed, auto in returned)
    await _assert_ordinary_write_rolls_back(small_pool)
