from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
import inspect
from pathlib import Path
from typing import Any

import pytest

from app.config import Settings
from app.services import logs_observability
from app.services import provider_room_reconciliation_service as reconciliation_service
from app.services import provider_room_reconciliation_worker as worker


pytestmark = pytest.mark.anyio("asyncio")


def _summary(
    *,
    processed: int = 1,
    outcomes: dict[str, int] | None = None,
) -> reconciliation_service.ProviderRoomReconciliationSummary:
    return reconciliation_service.ProviderRoomReconciliationSummary(
        provider_name="livekit",
        discovered_count=processed,
        processed_count=processed,
        skipped_count=0,
        outcome_counts=outcomes or {"succeeded": processed},
        candidate_counts={"active_live_transport": processed},
    )


def _operational_summary(
    *,
    oldest_candidate_at: datetime | None = None,
) -> reconciliation_service.ProviderRoomReconciliationOperationalSummary:
    return reconciliation_service.ProviderRoomReconciliationOperationalSummary(
        provider_name="livekit",
        active_count=0,
        ending_count=0,
        ended_count=0,
        failed_count=0,
        oldest_candidate_at=oldest_candidate_at,
        last_safe_failure_class=None,
    )


@pytest.fixture(autouse=True)
async def _reset_worker(monkeypatch):
    await worker.stop_worker()
    monkeypatch.delenv("RUN_PROVIDER_ROOM_RECONCILIATION_WORKER", raising=False)
    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.setenv("MCP_MODE", "local")
    for key in ("FLY_APP_NAME", "K_SERVICE", "AWS_EXECUTION_ENV", "DYNO"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(worker.settings, "mcp_mode", "local", raising=False)
    monkeypatch.setattr(
        worker.settings,
        "provider_room_reconciliation_worker_enabled",
        False,
        raising=False,
    )
    monkeypatch.setattr(
        worker.settings,
        "provider_room_reconciliation_interval_seconds",
        3600.0,
        raising=False,
    )
    monkeypatch.setattr(
        worker.settings,
        "provider_room_reconciliation_batch_size",
        3,
        raising=False,
    )
    monkeypatch.setattr(
        worker.settings,
        "provider_room_reconciliation_max_attempts",
        5,
        raising=False,
    )
    monkeypatch.setattr(
        worker.settings,
        "provider_room_reconciliation_retry_base_seconds",
        2,
        raising=False,
    )
    monkeypatch.setattr(
        worker.settings,
        "provider_room_reconciliation_retry_max_seconds",
        8,
        raising=False,
    )
    monkeypatch.setattr(
        worker.settings,
        "provider_room_reconciliation_shutdown_grace_seconds",
        1.0,
        raising=False,
    )
    for name, value in {
        "_worker_task": None,
        "_stop_event": None,
        "_active_configuration": None,
        "_shutdown_requested": False,
        "_in_flight": 0,
        "_consecutive_failures": 0,
        "_overlap_prevented": 0,
        "_total_processed": 0,
        "_total_retried": 0,
        "_total_succeeded": 0,
        "_total_failed": 0,
        "_last_batch_processed": 0,
        "_last_batch_retried": 0,
        "_last_batch_succeeded": 0,
        "_last_batch_failed": 0,
        "_last_completion": None,
        "_last_oldest_eligible_age_seconds": None,
        "_last_failure": None,
        "_run_lock": asyncio.Lock(),
    }.items():
        monkeypatch.setattr(worker, name, value)

    async def fake_operational_summary():
        return _operational_summary()

    monkeypatch.setattr(
        worker.reconciliation_service,
        "read_provider_room_reconciliation_operational_summary",
        fake_operational_summary,
    )
    yield
    await worker.stop_worker()


def _enable(monkeypatch) -> None:
    monkeypatch.setattr(
        worker.settings,
        "provider_room_reconciliation_worker_enabled",
        True,
        raising=False,
    )


async def test_disabled_by_default_starts_no_task_or_reconciliation(
    monkeypatch,
) -> None:
    calls = 0

    async def fake_reconcile(**_: Any):
        nonlocal calls
        calls += 1
        return _summary()

    monkeypatch.setattr(
        worker.reconciliation_service,
        "reconcile_provider_room_mappings",
        fake_reconcile,
    )

    await worker.start_worker()

    metrics = worker.get_metrics()
    assert calls == 0
    assert metrics["posture"] == "disabled"
    assert metrics["disabled"] is True
    assert metrics["worker_running"] is False
    assert metrics["startup_wired"] is False


async def test_startup_runs_exactly_one_immediate_bounded_pass(monkeypatch) -> None:
    _enable(monkeypatch)
    calls: list[tuple[int, int]] = []
    started = asyncio.Event()

    async def fake_reconcile(*, limit: int, policy):
        calls.append((limit, policy.batch_size))
        started.set()
        return _summary()

    monkeypatch.setattr(
        worker.reconciliation_service,
        "reconcile_provider_room_mappings",
        fake_reconcile,
    )

    await worker.start_worker()
    await asyncio.wait_for(started.wait(), timeout=1)
    await worker.stop_worker()

    assert calls == [(3, 3)]


async def test_periodic_loop_runs_finite_batches_without_a_second_loop(
    monkeypatch,
) -> None:
    _enable(monkeypatch)
    monkeypatch.setattr(
        worker.settings,
        "provider_room_reconciliation_interval_seconds",
        0.01,
        raising=False,
    )
    calls = 0
    third_pass = asyncio.Event()

    async def fake_reconcile(**_: Any):
        nonlocal calls
        calls += 1
        if calls == 3:
            third_pass.set()
        return _summary()

    monkeypatch.setattr(
        worker.reconciliation_service,
        "reconcile_provider_room_mappings",
        fake_reconcile,
    )

    await worker.start_worker()
    first_task = worker._worker_task
    await worker.start_worker()
    assert worker._worker_task is first_task
    await asyncio.wait_for(third_pass.wait(), timeout=1)
    await worker.stop_worker()

    assert calls == 3


async def test_run_once_enforces_configured_batch_and_policy(monkeypatch) -> None:
    captured: dict[str, Any] = {}

    async def fake_reconcile(*, limit: int, policy):
        captured["limit"] = limit
        captured["policy"] = policy
        return _summary(processed=2, outcomes={"succeeded": 2})

    monkeypatch.setattr(
        worker.reconciliation_service,
        "reconcile_provider_room_mappings",
        fake_reconcile,
    )

    result = await worker.run_once()

    assert result.status == "completed"
    assert result.processed == 2
    assert captured["limit"] == 3
    assert captured["policy"].batch_size == 3
    assert captured["policy"].max_attempts == 5
    assert captured["policy"].retry_delay(3) == timedelta(seconds=8)
    with pytest.raises(
        ValueError,
        match="provider_room_reconciliation_worker_limit_invalid",
    ):
        await worker.run_once(limit=4)


async def test_overlap_is_prevented_without_calling_service_twice(monkeypatch) -> None:
    entered = asyncio.Event()
    release = asyncio.Event()
    calls = 0

    async def fake_reconcile(**_: Any):
        nonlocal calls
        calls += 1
        entered.set()
        await release.wait()
        return _summary()

    monkeypatch.setattr(
        worker.reconciliation_service,
        "reconcile_provider_room_mappings",
        fake_reconcile,
    )

    first = asyncio.create_task(worker.run_once())
    await asyncio.wait_for(entered.wait(), timeout=1)
    duplicate = await worker.run_once()
    release.set()
    completed = await asyncio.wait_for(first, timeout=1)

    assert duplicate.status == "overlap_prevented"
    assert completed.status == "completed"
    assert calls == 1
    assert worker.get_metrics()["overlap_prevented"] == 1


async def test_shutdown_stops_acceptance_and_finishes_in_flight_work(
    monkeypatch,
) -> None:
    _enable(monkeypatch)
    entered = asyncio.Event()
    release = asyncio.Event()

    async def fake_reconcile(**_: Any):
        entered.set()
        await release.wait()
        return _summary()

    monkeypatch.setattr(
        worker.reconciliation_service,
        "reconcile_provider_room_mappings",
        fake_reconcile,
    )

    await worker.start_worker()
    await asyncio.wait_for(entered.wait(), timeout=1)
    stop = asyncio.create_task(worker.stop_worker())
    await asyncio.sleep(0)
    assert stop.done() is False
    assert (await worker.run_once()).status == "not_accepting"
    release.set()
    await asyncio.wait_for(stop, timeout=1)

    metrics = worker.get_metrics()
    assert metrics["worker_running"] is False
    assert metrics["in_flight"] == 0
    assert metrics["posture"] == "stopped"


async def test_restart_runs_a_new_startup_pass(monkeypatch) -> None:
    _enable(monkeypatch)
    calls = 0
    completed = asyncio.Event()

    async def fake_reconcile(**_: Any):
        nonlocal calls
        calls += 1
        completed.set()
        return _summary()

    monkeypatch.setattr(
        worker.reconciliation_service,
        "reconcile_provider_room_mappings",
        fake_reconcile,
    )

    await worker.start_worker()
    await asyncio.wait_for(completed.wait(), timeout=1)
    await worker.stop_worker()
    completed.clear()
    await worker.start_worker()
    await asyncio.wait_for(completed.wait(), timeout=1)
    await worker.stop_worker()

    assert calls == 2


async def test_worker_failure_retry_uses_bounded_backoff_then_recovers(
    monkeypatch,
) -> None:
    _enable(monkeypatch)
    monkeypatch.setattr(
        worker.settings,
        "provider_room_reconciliation_interval_seconds",
        77.0,
        raising=False,
    )
    monkeypatch.setattr(
        worker.settings,
        "provider_room_reconciliation_retry_max_seconds",
        3,
        raising=False,
    )
    attempts = 0
    delays: list[float] = []

    async def fake_reconcile(**_: Any):
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise TimeoutError("provider-secret-must-not-escape")
        return _summary()

    async def fake_wait(stop_event: asyncio.Event, delay_seconds: float) -> bool:
        delays.append(delay_seconds)
        if len(delays) == 3:
            stop_event.set()
            return True
        return False

    monkeypatch.setattr(
        worker.reconciliation_service,
        "reconcile_provider_room_mappings",
        fake_reconcile,
    )
    monkeypatch.setattr(worker, "_wait_for_stop", fake_wait)

    await worker.start_worker()
    assert worker._worker_task is not None
    await asyncio.wait_for(worker._worker_task, timeout=1)

    assert attempts == 3
    assert delays == [2.0, 3.0, 77.0]
    metrics = worker.get_metrics()
    assert metrics["retried"] == 2
    assert metrics["last_error"] is None
    assert "provider-secret-must-not-escape" not in str(metrics)


async def test_metrics_are_aggregate_only_and_track_oldest_eligible_age(
    monkeypatch,
) -> None:
    now = datetime.now(UTC)

    async def fake_reconcile(**_: Any):
        return _summary(
            processed=4,
            outcomes={
                "succeeded": 1,
                "completed": 1,
                "retry_scheduled": 1,
                "failed_closed": 1,
            },
        )

    async def fake_operational_summary():
        return _operational_summary(oldest_candidate_at=now - timedelta(seconds=120))

    monkeypatch.setattr(
        worker.reconciliation_service,
        "reconcile_provider_room_mappings",
        fake_reconcile,
    )
    monkeypatch.setattr(
        worker.reconciliation_service,
        "read_provider_room_reconciliation_operational_summary",
        fake_operational_summary,
    )

    result = await worker.run_once()
    metrics = worker.get_metrics()

    assert result.processed == 4
    assert result.retried == 1
    assert result.succeeded == 2
    assert result.failed == 1
    assert result.oldest_eligible_age_seconds is not None
    assert result.oldest_eligible_age_seconds >= 120
    assert metrics["processed"] == 4
    assert metrics["retried"] == 1
    assert metrics["succeeded"] == 2
    assert metrics["failed"] == 1
    assert metrics["last_completion"] is not None
    assert metrics["canonical_lifecycle_mutation"] is False
    serialized = str(metrics).lower()
    for forbidden in ("room_name\":", "provider_room_id", "token_expires_at"):
        assert forbidden not in serialized


async def test_logs_worker_health_exposes_only_safe_worker_aggregates(
    monkeypatch,
) -> None:
    async def fake_transcode_metrics():
        return {
            "worker_running": False,
            "final_state": False,
            "queue_summary": {},
        }

    def fake_simple_metrics():
        return {
            "worker_running": False,
            "final_state": False,
            "last_error": None,
        }

    def fake_webhook_metrics():
        return {
            "worker_running": False,
            "queue_size": 0,
            "pending_jobs": 0,
            "failed_jobs": 0,
            "last_failure": None,
        }

    def fake_provider_interpreter_metrics():
        return {
            "posture": "disabled",
            "worker_running": False,
            "final_state": False,
            "provider_config_missing": (),
        }

    safe_metrics = {
        "posture": "degraded",
        "running": True,
        "disabled": False,
        "degraded": True,
        "stopped": False,
        "worker_running": True,
        "final_state": True,
        "batch_size": 3,
        "interval_seconds": 30.0,
        "processed": 8,
        "retried": 2,
        "succeeded": 5,
        "failed": 1,
        "oldest_eligible_age_seconds": 45.0,
        "in_flight": 1,
        "last_completion": "2026-07-18T10:00:00+00:00",
        "last_error": {"reason_code": "worker_batch_failed"},
    }
    monkeypatch.setattr(
        logs_observability.media_transcode_worker,
        "get_metrics",
        fake_transcode_metrics,
    )
    monkeypatch.setattr(
        logs_observability.course_drip_worker,
        "get_metrics",
        fake_simple_metrics,
    )
    monkeypatch.setattr(
        logs_observability.livekit_events,
        "get_metrics",
        fake_webhook_metrics,
    )
    monkeypatch.setattr(
        logs_observability.membership_expiry_warnings,
        "get_metrics",
        fake_simple_metrics,
    )
    monkeypatch.setattr(
        logs_observability.notifications_dispatcher_worker,
        "get_metrics",
        fake_simple_metrics,
    )
    monkeypatch.setattr(
        logs_observability.provider_evidence_interpreter_worker,
        "get_metrics",
        fake_provider_interpreter_metrics,
    )
    monkeypatch.setattr(
        logs_observability.provider_room_reconciliation_worker,
        "get_metrics",
        lambda: safe_metrics,
    )
    monkeypatch.setattr(
        logs_observability.safe_removal_worker,
        "get_metrics",
        fake_simple_metrics,
    )

    result = await logs_observability.get_worker_health()
    health = result["worker_health"]["provider_room_reconciliation"]

    assert health == {
        "status": "degraded",
        "running": True,
        "disabled": False,
        "degraded": True,
        "stopped": False,
        "worker_running": True,
        "final_state": True,
        "batch_size": 3,
        "interval_seconds": 30.0,
        "processed": 8,
        "retried": 2,
        "succeeded": 5,
        "failed": 1,
        "oldest_eligible_age_seconds": 45.0,
        "in_flight": 1,
        "last_completion": "2026-07-18T10:00:00+00:00",
        "last_error": {"reason_code": "worker_batch_failed"},
        "canonical_lifecycle_mutation": False,
        "startup_wired": False,
    }


async def test_configuration_is_default_disabled_and_production_fails_closed(
    monkeypatch,
) -> None:
    assert (
        Settings.model_fields[
            "provider_room_reconciliation_worker_enabled"
        ].default
        is False
    )
    _enable(monkeypatch)
    monkeypatch.setenv("APP_ENV", "production")

    await worker.start_worker()

    metrics = worker.get_metrics()
    assert metrics["worker_running"] is False
    assert metrics["degraded"] is True
    assert metrics["last_error"] == {
        "reason_code": "provider_room_reconciliation_worker_configuration_invalid",
        "error_type": "ProviderRoomReconciliationWorkerConfigError",
        "provider_identifier_exposed": False,
        "room_name_exposed": False,
        "token_exposed": False,
        "credential_exposed": False,
        "canonical_lifecycle_mutation": False,
    }


async def test_worker_is_isolated_and_has_no_startup_wiring() -> None:
    source = inspect.getsource(worker)
    normalized = source.lower()
    assert "reconcile_provider_room_mappings" in source
    for forbidden_worker in (
        "provider_evidence_interpreter_worker",
        "livekit_events",
        "gathering_recording_worker",
        "notifications_dispatcher_worker",
        "replay_worker",
    ):
        assert forbidden_worker not in normalized

    for path in (
        Path("backend/app/main.py"),
        Path("backend/app/services/mvp_worker.py"),
        Path("backend/bootstrap/run_worker.py"),
    ):
        assert "provider_room_reconciliation_worker" not in path.read_text(
            encoding="utf-8"
        )
