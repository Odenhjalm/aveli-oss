"""Read-only receipt admission runs before any serving backplane or worker."""

from contextlib import asynccontextmanager
from unittest.mock import AsyncMock

import pytest

from app.services import practice_report_retention as retention


class ReadOnlyConnection:
    def __init__(self, events, count=0, failure=None):
        self.events = events
        self.count = count
        self.failure = failure

    def cursor(self, **_kwargs):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return False

    async def execute(self, statement, _params=()):
        # This connection refuses every mutation, including in verification
        # mode. It is the real repository query, not a mocked readiness result.
        assert statement.lstrip().lower().startswith("select ")
        self.events.append("receipt_check")
        if self.failure:
            raise self.failure

    async def fetchone(self):
        return {"pending_count": self.count}


class ReadOnlyPool:
    closed = True

    def __init__(self, events, count):
        self.events = events
        self.conn = ReadOnlyConnection(events, count)

    async def open(self, **_kwargs):
        self.events.append("pool_open")
        self.closed = False

    @asynccontextmanager
    async def connection(self):
        yield self.conn

    async def close(self):
        self.events.append("pool_close")
        self.closed = True


@pytest.mark.anyio
async def test_unknown_receipt_state_does_not_expose_database_diagnostics():
    conn = ReadOnlyConnection([], failure=RuntimeError("PRIVATE_SQL_CARRIER"))
    with pytest.raises(RuntimeError) as error:
        await retention.require_practice_terms_erasure_ready(conn)
    assert str(error.value) == "practice_terms_receipt_erasure_state_unknown"
    assert error.value.__suppress_context__


@pytest.mark.anyio
@pytest.mark.parametrize("pending", [0, 1, None])
async def test_bootstrap_receipt_gate_precedes_workers_even_in_no_write_mode(monkeypatch, pending):
    from app import main

    events = []
    pool = ReadOnlyPool(events, pending)
    monkeypatch.setattr(main, "pool", pool)
    monkeypatch.setattr(main, "READY", False)
    monkeypatch.setattr(main, "BOOTSTRAP_DETAILS", {})
    monkeypatch.setattr(main, "_STARTED_WORKERS", [])
    monkeypatch.setattr(main, "_declared_execution_capabilities", lambda: set())
    monkeypatch.setattr(main, "ensure_runtime_execution_ready", lambda: None)
    monkeypatch.setattr(main, "validate_special_offer_composition_assets", lambda: None)
    monkeypatch.setattr(main, "_database_pool_log_fields", lambda: {})
    monkeypatch.setattr(main, "_run_startup_baseline_runtime_verification", AsyncMock(return_value={
        "mode": "synthetic", "profile": "local_dev", "state": "verified",
        "schema_hash": "synthetic",
    }))
    monkeypatch.setattr(main.settings, "runtime_verify_no_write", True)

    async def backplane():
        events.append("backplane")

    monkeypatch.setattr(main.live_conversation_backplane, "start_backplane", backplane)
    for module, name in (
        (main.practice_response_worker, "response"),
        (main.practice_report_purge_worker, "purge"),
        (main.pro_activation_consumer, "pro"),
        (main.connect_worker, "connect"),
    ):
        async def start_worker(*, verification_mode, label=name):
            assert verification_mode is True
            events.append(label)
        monkeypatch.setattr(module, "start_worker", start_worker)

    async def local_workers():
        events.append("local_workers")
        return []

    monkeypatch.setattr(main, "_start_local_background_workers", local_workers)
    if pending == 0:
        await main.run_bootstrap_checks()
        assert main.READY is True
        assert events == [
            "pool_open", "receipt_check", "backplane", "response", "purge",
            "pro", "connect", "local_workers",
        ]
    else:
        expected = (
            "practice_terms_receipt_erasure_pending"
            if pending == 1 else "practice_terms_receipt_erasure_state_unknown"
        )
        with pytest.raises(RuntimeError, match=expected):
            await main.run_bootstrap_checks()
        assert main.READY is False
        assert events == ["pool_open", "receipt_check"]


@pytest.mark.anyio
@pytest.mark.parametrize("verification_mode", [False, True])
@pytest.mark.parametrize(
    "pending,query_fails,expected",
    [
        (0, False, "synthetic_worker_started"),
        (1, False, "practice_terms_receipt_erasure_pending"),
        (None, False, "practice_terms_receipt_erasure_state_unknown"),
        (0, True, "practice_terms_receipt_erasure_state_unknown"),
    ],
)
async def test_production_worker_checks_receipts_before_jobs_and_always_closes_pool(
    monkeypatch, verification_mode, pending, query_fails, expected,
):
    from app import db
    from app.services import mvp_worker

    events = []
    stops = []
    pool = ReadOnlyPool(events, pending)
    if query_fails:
        pool.conn.failure = RuntimeError("PRIVATE_SQL_CARRIER")
    monkeypatch.setattr(db, "pool", pool)
    monkeypatch.setattr(mvp_worker.settings, "runtime_verify_no_write", verification_mode)
    worker_modules = {
        name: module for name, module in vars(mvp_worker).items()
        if getattr(module, "__name__", "").startswith("app.services.")
        and callable(getattr(module, "start_worker", None))
        and callable(getattr(module, "stop_worker", None))
    }
    assert "notifications_dispatcher_worker" in worker_modules
    assert "media_transcode_worker" in worker_modules
    for name, module in worker_modules.items():
        async def start_worker(*_args, label=name, **_kwargs):
            events.append("worker:" + label)
            # Reaching the first worker proves successful admission. Stop here
            # so this test never creates the real process's infinite pollers.
            raise RuntimeError("synthetic_worker_started")

        async def stop_worker(label=name):
            stops.append(label)

        monkeypatch.setattr(module, "start_worker", start_worker)
        monkeypatch.setattr(module, "stop_worker", stop_worker)

    with pytest.raises(RuntimeError, match=expected) as error:
        await mvp_worker._run_worker_forever()
    expected_events = ["pool_open", "receipt_check"]
    if pending == 0 and not query_fails:
        expected_events.append("worker:media_transcode_worker")
    expected_events.append("pool_close")
    assert events == expected_events
    assert pool.closed is True
    assert "notifications_dispatcher_worker" in stops
    assert "media_transcode_worker" in stops
    assert "PRIVATE_SQL_CARRIER" not in str(error.value)
