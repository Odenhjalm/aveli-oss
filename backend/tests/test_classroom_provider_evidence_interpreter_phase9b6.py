from __future__ import annotations

import inspect
from typing import Any

import pytest

from app.services import classroom_provider_evidence_interpreter_service as service


pytestmark = pytest.mark.anyio("asyncio")


QUEUE_ID = "11111111-1111-1111-1111-111111111111"
WEBHOOK_EVIDENCE_ID = "22222222-2222-2222-2222-222222222222"
RUNTIME_EVIDENCE_ID = "33333333-3333-3333-3333-333333333333"
FAILURE_EVIDENCE_ID = "44444444-4444-4444-4444-444444444444"
CLEANUP_EVIDENCE_ID = "55555555-5555-5555-5555-555555555555"


class _FakePool:
    def __init__(self) -> None:
        self.conn = _FakeConn()

    def connection(self):
        return _FakeConnectionContext(self.conn)


class _FakeConnectionContext:
    def __init__(self, conn: "_FakeConn") -> None:
        self.conn = conn

    async def __aenter__(self) -> "_FakeConn":
        return self.conn

    async def __aexit__(self, exc_type, exc, tb) -> None:  # noqa: ANN001
        return None


class _FakeConn:
    def __init__(self) -> None:
        self.commits = 0
        self.rollbacks = 0

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        self.rollbacks += 1


def _queue_row(
    *,
    event_type: str | None = "room_started",
    acceptance_status: str = "accepted",
    replay_status: str = "not_replay",
    provider_event_id: str | None = "EV_phase9b6",
    attempts: int = 1,
    max_attempts: int = 5,
    runtime_source: bool = False,
) -> dict[str, Any]:
    return {
        "id": QUEUE_ID,
        "webhook_event_evidence_id": None if runtime_source else WEBHOOK_EVIDENCE_ID,
        "runtime_evidence_id": RUNTIME_EVIDENCE_ID if runtime_source else None,
        "queue_status": "processing",
        "attempts": attempts,
        "max_attempts": max_attempts,
        "webhook_provider_name": "livekit",
        "provider_event_id": provider_event_id,
        "webhook_event_type": event_type,
        "webhook_signature_status": "verified",
        "webhook_acceptance_status": acceptance_status,
        "webhook_replay_status": replay_status,
        "webhook_payload_hash": "a" * 64,
        "webhook_evidence_metadata": {
            "raw_payload_persisted": False,
            "provider_secret_persisted": False,
        },
    }


def _install_interpreter_basis(
    monkeypatch,
    *,
    queue_row: dict[str, Any] | None,
) -> dict[str, Any]:
    captured: dict[str, Any] = {
        "runtime": [],
        "handoff": [],
        "audit": [],
        "succeeded": [],
        "retry": [],
        "dead_letter": [],
        "failed": [],
        "failure": [],
        "cleanup": [],
        "cleaned_up": [],
    }
    fake_pool = _FakePool()
    monkeypatch.setattr(service, "pool", fake_pool)

    async def fake_claim_next_queue_item(**kwargs):
        kwargs.pop("conn")
        captured["claim"] = kwargs
        return queue_row

    async def fake_append_runtime_evidence(**kwargs):
        kwargs.pop("conn")
        captured["runtime"].append(kwargs)
        return {"id": RUNTIME_EVIDENCE_ID, **kwargs}

    async def fake_mark_queue_succeeded(**kwargs):
        kwargs.pop("conn")
        captured["succeeded"].append(kwargs)
        return {"id": kwargs["queue_id"], "queue_status": "succeeded"}

    async def fake_schedule_queue_retry(**kwargs):
        kwargs.pop("conn")
        captured["retry"].append(kwargs)
        return {"id": kwargs["queue_id"], "queue_status": "retry_scheduled"}

    async def fake_mark_queue_failed(**kwargs):
        kwargs.pop("conn")
        captured["failed"].append(kwargs)
        return {"id": kwargs["queue_id"], "queue_status": "failed"}

    async def fake_mark_queue_dead_lettered(**kwargs):
        kwargs.pop("conn")
        captured["dead_letter"].append(kwargs)
        return {"id": kwargs["queue_id"], "queue_status": "dead_lettered"}

    async def fake_mark_queue_cleaned_up(**kwargs):
        kwargs.pop("conn")
        captured["cleaned_up"].append(kwargs)
        return {"id": kwargs["queue_id"], "queue_status": "cleaned_up"}

    async def fake_append_failure_evidence(**kwargs):
        kwargs.pop("conn")
        captured["failure"].append(kwargs)
        return {"id": FAILURE_EVIDENCE_ID, **kwargs}

    async def fake_append_cleanup_evidence(**kwargs):
        kwargs.pop("conn")
        captured["cleanup"].append(kwargs)
        return {"id": CLEANUP_EVIDENCE_ID, **kwargs}

    async def fake_append_downstream_handoff_evidence(**kwargs):
        kwargs.pop("conn")
        captured["handoff"].append(kwargs)
        return {"id": f"handoff-{len(captured['handoff'])}", **kwargs}

    async def fake_append_audit_event(**kwargs):
        kwargs.pop("conn")
        captured["audit"].append(kwargs)
        return {"id": f"audit-{len(captured['audit'])}", **kwargs}

    monkeypatch.setattr(
        service.interpreter_repo,
        "claim_next_queue_item",
        fake_claim_next_queue_item,
    )
    monkeypatch.setattr(
        service.interpreter_repo,
        "append_runtime_evidence",
        fake_append_runtime_evidence,
    )
    monkeypatch.setattr(
        service.interpreter_repo,
        "mark_queue_succeeded",
        fake_mark_queue_succeeded,
    )
    monkeypatch.setattr(
        service.interpreter_repo,
        "schedule_queue_retry",
        fake_schedule_queue_retry,
    )
    monkeypatch.setattr(
        service.interpreter_repo,
        "mark_queue_failed",
        fake_mark_queue_failed,
    )
    monkeypatch.setattr(
        service.interpreter_repo,
        "mark_queue_dead_lettered",
        fake_mark_queue_dead_lettered,
    )
    monkeypatch.setattr(
        service.interpreter_repo,
        "mark_queue_cleaned_up",
        fake_mark_queue_cleaned_up,
    )
    monkeypatch.setattr(
        service.interpreter_repo,
        "append_failure_evidence",
        fake_append_failure_evidence,
    )
    monkeypatch.setattr(
        service.interpreter_repo,
        "append_cleanup_evidence",
        fake_append_cleanup_evidence,
    )
    monkeypatch.setattr(
        service.interpreter_repo,
        "append_downstream_handoff_evidence",
        fake_append_downstream_handoff_evidence,
    )
    monkeypatch.setattr(
        service.interpreter_repo,
        "append_audit_event",
        fake_append_audit_event,
    )
    captured["pool"] = fake_pool
    return captured


async def test_queue_lifecycle_interprets_understood_event_and_blocks_consumers(
    monkeypatch,
) -> None:
    captured = _install_interpreter_basis(monkeypatch, queue_row=_queue_row())

    decision = await service.process_next_provider_evidence()

    assert decision.status == "succeeded"
    assert decision.classification == "provider_event_understood"
    assert decision.runtime_evidence_id == RUNTIME_EVIDENCE_ID
    assert captured["runtime"][0]["evidence_kind"] == "timing"
    assert captured["runtime"][0]["evidence_status"] == "accepted"
    assert captured["runtime"][0]["provider_reference_id"] == "EV_phase9b6"
    assert captured["runtime"][0]["evidence_metadata"]["product_truth_mutation"] is False
    assert captured["runtime"][0]["evidence_metadata"]["raw_payload_persisted"] is False
    assert captured["handoff"][0]["consumer_surface"] == "live_projection"
    assert captured["handoff"][0]["handoff_status"] == "blocked_no_consumer_gate"
    assert captured["handoff"][0]["reason_code"] == "provider_consumer_gate_inactive"
    assert captured["succeeded"] == [{"queue_id": QUEUE_ID}]
    audit_types = [event["audit_event_type"] for event in captured["audit"]]
    assert "provider_evidence_persisted" in audit_types
    assert "handoff_evidence_recorded" in audit_types
    assert "queue_state_changed" in audit_types
    assert captured["pool"].conn.commits == 1
    assert captured["pool"].conn.rollbacks == 0


async def test_retry_lifecycle_schedules_retry_before_attempt_limit(
    monkeypatch,
) -> None:
    captured = _install_interpreter_basis(
        monkeypatch,
        queue_row=_queue_row(attempts=2, max_attempts=5),
    )

    def retryable(_queue_row):  # noqa: ANN001
        raise service.ProviderEvidenceInterpreterRetryableError(
            "provider_interpreter_transient_lock"
        )

    monkeypatch.setattr(service, "_profile_for_queue_row", retryable)

    decision = await service.process_next_provider_evidence()

    assert decision.status == "retry_scheduled"
    assert decision.reason_code == "provider_interpreter_transient_lock"
    assert captured["retry"] == [
        {
            "queue_id": QUEUE_ID,
            "last_error_code": "provider_interpreter_transient_lock",
            "retry_delay_seconds": service.RETRY_DELAY_SECONDS,
        }
    ]
    assert captured["runtime"] == []
    assert captured["handoff"] == []
    assert captured["failure"] == []
    assert [event["audit_event_type"] for event in captured["audit"]].count(
        "retry_state_changed"
    ) == 1


async def test_retry_exhaustion_dead_letters_without_product_mutation(
    monkeypatch,
) -> None:
    captured = _install_interpreter_basis(
        monkeypatch,
        queue_row=_queue_row(attempts=5, max_attempts=5),
    )

    def retryable(_queue_row):  # noqa: ANN001
        raise service.ProviderEvidenceInterpreterRetryableError(
            "provider_interpreter_provider_unavailable"
        )

    monkeypatch.setattr(service, "_profile_for_queue_row", retryable)

    decision = await service.process_next_provider_evidence()

    assert decision.status == "dead_lettered"
    assert decision.failure_evidence_id == FAILURE_EVIDENCE_ID
    assert captured["dead_letter"] == [
        {
            "queue_id": QUEUE_ID,
            "last_error_code": "provider_interpreter_retry_exhausted",
        }
    ]
    assert captured["failure"][0]["failure_status"] == "failed_closed"
    assert captured["failure"][0]["evidence_metadata"]["product_truth_mutation"] is False
    assert captured["runtime"] == []
    assert captured["handoff"] == []


@pytest.mark.parametrize(
    ("row", "classification", "reason_code"),
    [
        (
            _queue_row(acceptance_status="duplicate", replay_status="duplicate"),
            "provider_event_duplicate",
            "provider_interpreter_duplicate_evidence",
        ),
        (
            _queue_row(
                acceptance_status="accepted",
                replay_status="stale_after_backend_change",
            ),
            "provider_event_stale",
            "provider_interpreter_stale_evidence",
        ),
        (
            _queue_row(acceptance_status="unsupported", replay_status="unsupported_event"),
            "provider_event_unsupported",
            "provider_interpreter_unsupported_evidence",
        ),
        (
            _queue_row(provider_event_id=None),
            "provider_event_incomplete",
            "provider_interpreter_incomplete_evidence",
        ),
    ],
)
async def test_duplicate_stale_unsupported_and_incomplete_evidence_fail_safely(
    monkeypatch,
    row,
    classification,
    reason_code,
) -> None:
    captured = _install_interpreter_basis(monkeypatch, queue_row=row)

    decision = await service.process_next_provider_evidence()

    assert decision.classification == classification
    assert decision.reason_code == reason_code
    assert captured["runtime"][0]["evidence_kind"] == "error"
    assert captured["runtime"][0]["evidence_metadata"]["classification"] == classification
    assert captured["runtime"][0]["evidence_metadata"]["product_truth_mutation"] is False
    assert captured["handoff"] == []
    if classification == "provider_event_duplicate":
        assert decision.status == "succeeded"
        assert captured["succeeded"] == [{"queue_id": QUEUE_ID}]
        assert captured["dead_letter"] == []
    else:
        assert decision.status == "dead_lettered"
        assert captured["failure"][0]["failure_code"] == reason_code
        assert captured["dead_letter"][0]["last_error_code"] == reason_code


async def test_cleanup_lifecycle_records_cleanup_without_product_deletion(
    monkeypatch,
) -> None:
    captured = _install_interpreter_basis(monkeypatch, queue_row=None)

    decision = await service.cleanup_provider_evidence_queue(queue_id=QUEUE_ID)

    assert decision.status == "cleaned_up"
    assert decision.cleanup_evidence_id == CLEANUP_EVIDENCE_ID
    assert captured["cleanup"][0]["queue_id"] == QUEUE_ID
    assert captured["cleanup"][0]["cleanup_status"] == "cleaned_up"
    assert captured["cleanup"][0]["evidence_metadata"]["product_truth_mutation"] is False
    assert captured["cleaned_up"] == [{"queue_id": QUEUE_ID}]
    assert captured["audit"][0]["audit_event_type"] == "cleanup_state_changed"


async def test_idle_when_no_queued_evidence(monkeypatch) -> None:
    captured = _install_interpreter_basis(monkeypatch, queue_row=None)

    decision = await service.process_next_provider_evidence()

    assert decision.status == "idle"
    assert decision.reason_code == "provider_interpreter_no_queued_evidence"
    assert captured["runtime"] == []
    assert captured["handoff"] == []
    assert captured["pool"].conn.commits == 1


def test_interpreter_does_not_import_downstream_product_mutators() -> None:
    source = inspect.getsource(service)

    forbidden_imports = (
        "classroom_live_projection_service",
        "classroom_replay",
        "classroom_conversations",
        "notifications",
        "attendance",
        "presence",
    )
    for forbidden in forbidden_imports:
        assert f"import {forbidden}" not in source
        assert f"from ..{forbidden}" not in source

    assert "product_truth_mutation" in source
    assert "consumer_activation" in source
