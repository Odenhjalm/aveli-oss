from __future__ import annotations

import inspect
import logging
from typing import Any

import pytest

from app.services import gathering_recording_provider_service as provider_service
from app.services import gathering_recording_worker as worker


pytestmark = pytest.mark.anyio("asyncio")


class _FakeConn:
    async def commit(self) -> None:
        return None


class _ConnectionContext:
    async def __aenter__(self) -> _FakeConn:
        return _FakeConn()

    async def __aexit__(self, exc_type, exc, tb) -> None:  # noqa: ANN001
        return None


class _FakePool:
    def connection(self) -> _ConnectionContext:
        return _ConnectionContext()


class _EvidenceRepository:
    async def resolve_recording_evidence_correlation(self, **kwargs):
        kwargs.pop("conn")
        return {
            "provider_room_mapping_id": "mapping-secret",
            "gathering_id": "gathering-safe-backend-correlation",
            "recording_id": "recording-safe-backend-correlation",
            "attempt_id": "attempt-safe-backend-correlation",
            "command_id": "command-safe-backend-correlation",
            "command_output_slot_id": "slot-secret",
            "correlation_status": "correlated",
        }

    async def persist_and_enqueue_normalized_evidence(self, **kwargs):
        kwargs.pop("conn")
        return {
            "inserted": True,
            "receipt": {"id": "receipt-secret"},
            "queue": {"id": "queue-secret"},
        }


async def test_provider_evidence_logs_only_safe_classification(
    caplog: pytest.LogCaptureFixture,
) -> None:
    provider_event_id = "EV_PRIVATE_PROVIDER_IDENTIFIER"
    egress_id = "EG_PRIVATE_PROVIDER_IDENTIFIER"
    room_name = "ROOM_PRIVATE_PROVIDER_IDENTIFIER"
    object_key = "private/storage/path/output.mp4"
    signed_url = "https://storage.example.test/output.mp4?token=PRIVATE_TOKEN"
    raw_payload_marker = "PRIVATE_RAW_PAYLOAD_MARKER"
    payload: dict[str, Any] = {
        "event": "egress_ended",
        "createdAt": 1_779_000_000,
        "privateField": raw_payload_marker,
        "egressInfo": {
            "egressId": egress_id,
            "roomName": room_name,
            "status": "EGRESS_COMPLETE",
            "fileResults": [
                {
                    "filename": object_key,
                    "location": signed_url,
                }
            ],
        },
    }

    with caplog.at_level(logging.INFO, logger=provider_service.__name__):
        await provider_service.persist_verified_livekit_recording_evidence(
            provider_scope_hash="1" * 64,
            provider_event_id=provider_event_id,
            payload_hash="2" * 64,
            event_class="egress_ended",
            payload=payload,
            repository=_EvidenceRepository(),
            connection_pool=_FakePool(),
        )

    rendered = "\n".join(record.getMessage() + str(record.__dict__) for record in caplog.records)
    for forbidden in (
        provider_event_id,
        egress_id,
        room_name,
        object_key,
        signed_url,
        "PRIVATE_TOKEN",
        raw_payload_marker,
        "receipt-secret",
        "queue-secret",
        "mapping-secret",
        "slot-secret",
    ):
        assert forbidden not in rendered
    structured = caplog.records[-1].gathering_recording_provider_evidence
    assert structured["normalized_status"] == "egress_complete"
    assert structured["terminal_outcome_class"] == "success"
    assert structured["provider_identifier_logged"] is False
    assert structured["signed_url_logged"] is False
    assert structured["recording_decision"] is False


class _WorkerRepository:
    def __init__(self) -> None:
        self.claimed = False

    async def claim_next_recording_evidence(self, **kwargs):
        kwargs.pop("conn")
        if self.claimed:
            return None
        self.claimed = True
        return {
            "queue_id": "QUEUE_PRIVATE_IDENTIFIER",
            "normalized_evidence_id": "EVIDENCE_PRIVATE_IDENTIFIER",
            "provider_egress_reference": "EG_PRIVATE_IDENTIFIER",
            "provider_object_reference": "private/object/key.mp4",
            "attempts": 1,
            "max_attempts": 3,
        }

    async def update_evidence_queue_state(self, **kwargs):
        kwargs.pop("conn")
        return kwargs


class _Authority:
    async def handle_normalized_provider_evidence(self, **kwargs):
        kwargs.pop("conn")
        return {"id": "DECISION_PRIVATE_IDENTIFIER", "status": "accepted"}

    async def require_reconciliation_for_evidence(self, **kwargs):
        kwargs.pop("conn")
        return {"id": "RECONCILIATION_PRIVATE_IDENTIFIER"}


async def test_worker_logs_no_queue_evidence_or_provider_identifiers(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.INFO, logger=worker.__name__):
        decision = await worker.process_next_recording_evidence(
            repository=_WorkerRepository(),
            authority=_Authority(),
            connection_pool=_FakePool(),
        )

    assert decision.status == "succeeded"
    rendered = "\n".join(record.getMessage() + str(record.__dict__) for record in caplog.records)
    for forbidden in (
        "QUEUE_PRIVATE_IDENTIFIER",
        "EVIDENCE_PRIVATE_IDENTIFIER",
        "EG_PRIVATE_IDENTIFIER",
        "private/object/key.mp4",
        "DECISION_PRIVATE_IDENTIFIER",
    ):
        assert forbidden not in rendered
    structured = caplog.records[-1].gathering_recording_evidence_worker
    assert structured["queue_identifier_logged"] is False
    assert structured["evidence_identifier_logged"] is False
    assert structured["worker_makes_recording_decision"] is False


async def test_recording_provider_partition_has_no_cross_authority_consumer() -> None:
    provider_source = inspect.getsource(provider_service).lower()
    worker_source = inspect.getsource(worker).lower()

    assert "handle_normalized_provider_evidence" in worker_source
    assert "recording_livekit_egress_evidence_profile_v1" in provider_source
    assert "start_recording" in provider_source
    assert "stop_recording" in provider_source
    for forbidden_call in (
        "create_replay(",
        "publish_replay(",
        "create_artifact(",
        "promote_media(",
        "update_attendance(",
        "update_presence(",
    ):
        assert forbidden_call not in provider_source
        assert forbidden_call not in worker_source


async def test_worker_default_startup_has_no_environment_fallback() -> None:
    source = inspect.getsource(worker).lower()

    assert "os.environ" not in source
    assert "run_recording" not in source
    assert "enabled: bool = false" in source
