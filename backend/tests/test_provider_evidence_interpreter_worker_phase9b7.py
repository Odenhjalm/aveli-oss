from __future__ import annotations

import inspect

import pytest

from app.services import logs_observability
from app.services import provider_evidence_interpreter_worker as worker
from app.services.classroom_provider_evidence_interpreter_service import (
    ProviderEvidenceInterpreterDecision,
)


pytestmark = pytest.mark.anyio("asyncio")


@pytest.fixture(autouse=True)
async def _reset_worker(monkeypatch):
    await worker.stop_worker()
    monkeypatch.delenv("RUN_PROVIDER_EVIDENCE_INTERPRETER_WORKER", raising=False)
    monkeypatch.setattr(
        worker.settings,
        "provider_evidence_interpreter_worker_enabled",
        False,
        raising=False,
    )
    monkeypatch.setattr(
        worker.settings,
        "provider_evidence_interpreter_interval_seconds",
        1,
        raising=False,
    )
    monkeypatch.setattr(
        worker.settings,
        "provider_evidence_interpreter_batch_size",
        3,
        raising=False,
    )
    monkeypatch.setattr(worker.settings, "livekit_api_key", None, raising=False)
    monkeypatch.setattr(worker.settings, "livekit_api_secret", None, raising=False)
    monkeypatch.setattr(worker.settings, "livekit_ws_url", None, raising=False)
    yield
    await worker.stop_worker()


def _valid_provider_config(monkeypatch) -> None:
    monkeypatch.setattr(worker.settings, "livekit_api_key", "api-key", raising=False)
    monkeypatch.setattr(
        worker.settings,
        "livekit_api_secret",
        "api-secret",
        raising=False,
    )
    monkeypatch.setattr(
        worker.settings,
        "livekit_ws_url",
        "wss://livekit.example.test",
        raising=False,
    )


async def test_worker_disabled_by_default() -> None:
    await worker.start_worker()

    metrics = worker.get_metrics()

    assert metrics["posture"] == "disabled"
    assert metrics["worker_running"] is False
    assert metrics["final_state"] is False
    assert metrics["product_truth_mutation"] is False
    assert metrics["consumer_activation"] is False


async def test_worker_starts_only_with_explicit_flag(monkeypatch) -> None:
    _valid_provider_config(monkeypatch)
    monkeypatch.setenv("RUN_PROVIDER_EVIDENCE_INTERPRETER_WORKER", "true")

    await worker.start_worker(verification_mode=True)

    metrics = worker.get_metrics()
    assert metrics["posture"] == "running"
    assert metrics["worker_running"] is True
    assert metrics["enabled_by_env"] is True
    assert metrics["write_suppressed"] is True


async def test_missing_provider_config_prevents_unsafe_runtime(monkeypatch) -> None:
    monkeypatch.setenv("RUN_PROVIDER_EVIDENCE_INTERPRETER_WORKER", "true")

    await worker.start_worker()

    metrics = worker.get_metrics()
    assert metrics["posture"] == "failing"
    assert metrics["worker_running"] is False
    assert metrics["provider_config_valid"] is False
    assert metrics["provider_config_missing"] == (
        "LIVEKIT_API_KEY",
        "LIVEKIT_API_SECRET",
        "LIVEKIT_WS_URL",
    )
    assert metrics["product_truth_mutation"] is False
    assert metrics["consumer_activation"] is False


async def test_worker_processes_provider_evidence_queue_only(monkeypatch) -> None:
    _valid_provider_config(monkeypatch)
    decisions = [
        ProviderEvidenceInterpreterDecision(
            status="succeeded",
            reason_code="provider_interpreter_ready_for_consumer_gate",
            queue_id="queue-1",
            classification="provider_event_understood",
            runtime_evidence_id="runtime-1",
            handoff_evidence_ids=("handoff-1",),
        ),
        ProviderEvidenceInterpreterDecision(
            status="idle",
            reason_code="provider_interpreter_no_queued_evidence",
        ),
    ]
    calls: list[str] = []

    async def fake_process_next_provider_evidence():
        calls.append("process_next_provider_evidence")
        return decisions.pop(0)

    monkeypatch.setattr(
        worker.interpreter_service,
        "process_next_provider_evidence",
        fake_process_next_provider_evidence,
    )

    processed = await worker.run_once(limit=3)

    metrics = worker.get_metrics()
    assert processed == 1
    assert calls == [
        "process_next_provider_evidence",
        "process_next_provider_evidence",
    ]
    assert metrics["last_processed_count"] == 1
    assert metrics["product_truth_mutation"] is False
    assert metrics["consumer_activation"] is False


async def test_worker_health_reports_provider_interpreter_posture(monkeypatch) -> None:
    async def fake_transcode_metrics():
        return {
            "worker_running": False,
            "enabled_by_mcp_mode": False,
            "enabled_by_env": False,
            "enabled_by_config": False,
            "final_state": False,
            "poll_interval_seconds": 10,
            "batch_size": 3,
            "max_attempts": 5,
            "queue_summary": {},
            "last_error": None,
            "verification_mode": False,
            "write_suppressed": False,
        }

    def fake_webhook_metrics():
        return {
            "worker_running": False,
            "queue_size": 0,
            "pending_jobs": 0,
            "failed_jobs": 0,
            "last_failure": None,
            "verification_mode": False,
            "write_suppressed": False,
        }

    def fake_simple_worker_metrics():
        return {
            "worker_running": False,
            "poll_interval_seconds": 60,
            "last_error": None,
            "verification_mode": False,
            "write_suppressed": False,
        }

    def fake_provider_metrics():
        return {
            "posture": "failing",
            "worker_running": False,
            "enabled_by_env": True,
            "enabled_by_config": False,
            "final_state": True,
            "provider_config_valid": False,
            "provider_config_missing": ("LIVEKIT_API_SECRET",),
            "poll_interval_seconds": 1,
            "batch_size": 3,
            "last_error": {"reason_code": "provider_config_missing"},
            "last_processed_count": 0,
            "last_run_completed_at": None,
            "verification_mode": False,
            "write_suppressed": False,
        }

    monkeypatch.setattr(
        logs_observability.media_transcode_worker,
        "get_metrics",
        fake_transcode_metrics,
    )
    monkeypatch.setattr(
        logs_observability.livekit_events,
        "get_metrics",
        fake_webhook_metrics,
    )
    monkeypatch.setattr(
        logs_observability.membership_expiry_warnings,
        "get_metrics",
        fake_simple_worker_metrics,
    )
    monkeypatch.setattr(
        logs_observability.notifications_dispatcher_worker,
        "get_metrics",
        fake_simple_worker_metrics,
    )
    monkeypatch.setattr(
        logs_observability.provider_evidence_interpreter_worker,
        "get_metrics",
        fake_provider_metrics,
    )
    monkeypatch.setattr(
        logs_observability.safe_removal_worker,
        "get_metrics",
        fake_simple_worker_metrics,
    )

    result = await logs_observability.get_worker_health()

    provider_health = result["worker_health"]["provider_evidence_interpreter"]
    assert provider_health["status"] == "failing"
    assert provider_health["worker_running"] is False
    assert provider_health["final_state"] is True
    assert provider_health["provider_config_missing"] == ["LIVEKIT_API_SECRET"]
    assert provider_health["last_error"] == {"reason_code": "provider_config_missing"}


async def test_worker_source_does_not_activate_downstream_consumers() -> None:
    source = inspect.getsource(worker).lower()

    assert "process_next_provider_evidence" in source
    assert "replay" not in source
    assert "attendance" not in source
    assert "presence" not in source
    assert "notification" not in source
    assert "conversation" not in source
    assert "live_projection" not in source
