from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

import pytest

from app.schemas.communication_delivery_evidence import (
    CommunicationDeliveryEvidenceRecordRequest,
)
from app.services import communication_delivery_evidence_service


pytestmark = pytest.mark.anyio("asyncio")

EVIDENCE_ID = "01010101-0101-0101-0101-010101010101"
HANDOFF_ID = "03030303-0303-0303-0303-030303030303"
DELIVERY_ID = "10101010-1010-1010-1010-101010101010"
DELIVERY_REQUEST_ID = "12121212-1212-1212-1212-121212121212"
INTENT_ID = "22222222-2222-2222-2222-222222222222"
ACTOR_ID = "ffffffff-ffff-ffff-ffff-ffffffffffff"


class _FakeConn:
    async def commit(self) -> None:
        return None

    async def rollback(self) -> None:
        return None


def _now() -> datetime:
    return datetime(2026, 7, 4, 12, 0, tzinfo=timezone.utc)


def _delivery_row() -> dict[str, object]:
    now = _now()
    return {
        "communication_delivery_id": DELIVERY_ID,
        "communication_intent_id": INTENT_ID,
        "communication_campaign_id": None,
        "recipient_resolution_id": str(uuid4()),
        "channel_routing_id": str(uuid4()),
        "communication_schedule_id": None,
        "delivery_status": "ready_for_provider",
        "delivery_strategy": "route_decision_orchestration",
        "selected_request_count": 1,
        "deferred_request_count": 0,
        "blocked_request_count": 0,
        "request_id": "delivery-request",
        "request_fingerprint": "a" * 64,
        "orchestration_metadata": {"authority_phase": "CP.8"},
        "failure_code": None,
        "failure_detail": None,
        "orchestrated_by_subject_id": ACTOR_ID,
        "orchestrated_at": now,
        "ready_at": now,
        "deferred_at": None,
        "blocked_at": None,
        "cancelled_at": None,
        "failed_at": None,
        "completed_at": None,
        "superseded_at": None,
        "created_at": now,
        "updated_at": now,
    }


def _delivery_request_row() -> dict[str, object]:
    now = _now()
    return {
        "communication_delivery_request_id": DELIVERY_REQUEST_ID,
        "communication_delivery_id": DELIVERY_ID,
        "communication_intent_id": INTENT_ID,
        "channel_routing_id": str(uuid4()),
        "communication_route_decision_id": str(uuid4()),
        "communication_recipient_id": str(uuid4()),
        "subject_id": str(uuid4()),
        "communication_preference_id": None,
        "communication_schedule_id": None,
        "channel_ref": "push",
        "delivery_request_state": "ready_for_provider",
        "orchestration_reason": "route_selected",
        "orchestration_rank": 1,
        "priority_rank": 2,
        "delivery_orchestration_context": {"authority_phase": "CP.8"},
        "created_at": now,
        "updated_at": now,
    }


def _handoff_row(*, handoff_state: str = "prepared") -> dict[str, object]:
    now = _now()
    return {
        "communication_provider_adapter_handoff_id": HANDOFF_ID,
        "communication_provider_adapter_id": str(uuid4()),
        "provider_adapter_ref": "push.adapter",
        "communication_delivery_id": DELIVERY_ID,
        "communication_delivery_request_id": DELIVERY_REQUEST_ID,
        "communication_intent_id": INTENT_ID,
        "channel_ref": "push",
        "handoff_state": handoff_state,
        "handoff_reason": f"handoff_{handoff_state}",
        "transport_instruction_ref": "adapter:push.adapter:req",
        "adapter_policy_ref": "default_provider_adapter_policy",
        "adapter_context": {"authority_phase": "CP.9", "transport_send": False},
        "request_id": "handoff-request",
        "request_fingerprint": "b" * 64,
        "prepared_by_subject_id": ACTOR_ID,
        "prepared_at": now,
        "created_at": now,
        "updated_at": now,
    }


def _evidence_row(kwargs: dict[str, object]) -> dict[str, object]:
    now = _now()
    return {
        "communication_delivery_evidence_id": EVIDENCE_ID,
        "communication_delivery_id": kwargs["communication_delivery_id"],
        "communication_delivery_request_id": kwargs[
            "communication_delivery_request_id"
        ],
        "communication_intent_id": kwargs["communication_intent_id"],
        "communication_provider_adapter_handoff_id": kwargs.get(
            "communication_provider_adapter_handoff_id"
        ),
        "provider_adapter_ref": kwargs.get("provider_adapter_ref"),
        "channel_ref": kwargs["channel_ref"],
        "evidence_state": kwargs["evidence_state"],
        "evidence_lifecycle_state": "accepted",
        "evidence_source_kind": kwargs["evidence_source_kind"],
        "evidence_source_ref": kwargs["evidence_source_ref"],
        "evidence_signal_kind": kwargs["evidence_signal_kind"],
        "evidence_reason": kwargs["evidence_reason"],
        "provider_message_ref": kwargs.get("provider_message_ref"),
        "correlation_ref": kwargs.get("correlation_ref"),
        "provider_event_at": kwargs.get("provider_event_at"),
        "evidence_observed_at": kwargs.get("evidence_observed_at") or now,
        "evidence_metadata": kwargs["evidence_metadata"],
        "request_id": kwargs["request_id"],
        "request_fingerprint": kwargs["request_fingerprint"],
        "recorded_by_subject_id": kwargs.get("recorded_by_subject_id"),
        "recorded_at": now,
        "created_at": now,
    }


def _provider_accepted_payload() -> CommunicationDeliveryEvidenceRecordRequest:
    return CommunicationDeliveryEvidenceRecordRequest(
        request_id="evidence-request",
        communication_intent_id=INTENT_ID,
        communication_delivery_id=DELIVERY_ID,
        communication_delivery_request_id=DELIVERY_REQUEST_ID,
        communication_provider_adapter_handoff_id=HANDOFF_ID,
        evidence_source_kind="provider_signal",
        evidence_source_ref="provider-message-1",
        evidence_signal_kind="provider_accepted",
        evidence_state="provider_accepted",
        evidence_reason="provider_accepted",
        provider_adapter_ref="push.adapter",
        provider_message_ref="provider-message-1",
        correlation_ref="delivery-correlation-1",
        provider_event_at=_now(),
        evidence_metadata={"provider_response": {"status": "accepted"}},
        recorded_by_subject_id=ACTOR_ID,
    )


def _install_common_fakes(
    monkeypatch,
    *,
    payload: CommunicationDeliveryEvidenceRecordRequest,
    handoff_state: str = "prepared",
    existing_event: dict[str, object] | None = None,
    existing_evidence: dict[str, object] | None = None,
) -> dict[str, object]:
    captured: dict[str, object] = {
        "evidence_insert": None,
        "event_insert": None,
    }

    async def fake_get_delivery_by_intent_for_update(**kwargs):  # noqa: ANN001
        captured["delivery_lookup"] = kwargs
        return _delivery_row()

    async def fake_get_delivery_request_for_update(**kwargs):  # noqa: ANN001
        captured["delivery_request_lookup"] = kwargs
        return _delivery_request_row()

    async def fake_get_handoff_for_update(**kwargs):  # noqa: ANN001
        captured["handoff_lookup"] = kwargs
        return _handoff_row(handoff_state=handoff_state)

    async def fake_get_event_by_request_id(**kwargs):  # noqa: ANN001
        captured["event_lookup"] = kwargs
        return existing_event

    async def fake_get_existing_evidence(**kwargs):  # noqa: ANN001
        captured["existing_evidence_lookup"] = kwargs
        return existing_evidence

    async def fake_insert_evidence(**kwargs):  # noqa: ANN001
        kwargs.pop("conn")
        captured["evidence_insert"] = kwargs
        return _evidence_row(kwargs)

    async def fake_append_event(**kwargs):  # noqa: ANN001
        kwargs.pop("conn")
        captured["event_insert"] = kwargs
        return {"event_id": str(uuid4()), **kwargs}

    async def fake_get_evidence_by_id(**kwargs):  # noqa: ANN001
        kwargs.pop("conn")
        captured["idempotent_evidence_lookup"] = kwargs
        return _evidence_row(
            {
                "communication_delivery_id": DELIVERY_ID,
                "communication_delivery_request_id": DELIVERY_REQUEST_ID,
                "communication_intent_id": INTENT_ID,
                "communication_provider_adapter_handoff_id": (
                    payload.communication_provider_adapter_handoff_id
                ),
                "provider_adapter_ref": payload.provider_adapter_ref,
                "channel_ref": "push",
                "evidence_state": payload.evidence_state,
                "evidence_source_kind": payload.evidence_source_kind,
                "evidence_source_ref": payload.evidence_source_ref,
                "evidence_signal_kind": payload.evidence_signal_kind,
                "evidence_reason": payload.evidence_reason,
                "provider_message_ref": payload.provider_message_ref,
                "correlation_ref": payload.correlation_ref,
                "provider_event_at": payload.provider_event_at,
                "evidence_observed_at": payload.evidence_observed_at or _now(),
                "evidence_metadata": {"authority_phase": "CP.10"},
                "request_id": payload.request_id,
                "request_fingerprint": (
                    communication_delivery_evidence_service._request_fingerprint(  # noqa: SLF001
                        payload
                    )
                ),
                "recorded_by_subject_id": payload.recorded_by_subject_id,
            }
        )

    monkeypatch.setattr(
        communication_delivery_evidence_service.delivery_repo,
        "get_delivery_by_intent_for_update",
        fake_get_delivery_by_intent_for_update,
    )
    monkeypatch.setattr(
        communication_delivery_evidence_service.evidence_repo,
        "get_delivery_request_for_update",
        fake_get_delivery_request_for_update,
    )
    monkeypatch.setattr(
        communication_delivery_evidence_service.evidence_repo,
        "get_provider_adapter_handoff_for_update",
        fake_get_handoff_for_update,
    )
    monkeypatch.setattr(
        communication_delivery_evidence_service.evidence_repo,
        "get_evidence_event_by_request_id",
        fake_get_event_by_request_id,
    )
    monkeypatch.setattr(
        communication_delivery_evidence_service.evidence_repo,
        "get_evidence_by_source_identity",
        fake_get_existing_evidence,
    )
    monkeypatch.setattr(
        communication_delivery_evidence_service.evidence_repo,
        "insert_delivery_evidence",
        fake_insert_evidence,
    )
    monkeypatch.setattr(
        communication_delivery_evidence_service.evidence_repo,
        "append_delivery_evidence_event",
        fake_append_event,
    )
    monkeypatch.setattr(
        communication_delivery_evidence_service.evidence_repo,
        "get_evidence_by_id",
        fake_get_evidence_by_id,
    )
    return captured


def test_evidence_dto_records_provider_acceptance_without_delivery_claim() -> None:
    payload = _provider_accepted_payload()

    assert payload.evidence_state == "provider_accepted"
    assert payload.evidence_metadata["provider_response"]["status"] == "accepted"

    with pytest.raises(ValueError, match="recovery truth"):
        CommunicationDeliveryEvidenceRecordRequest(
            request_id="evidence-request",
            communication_intent_id=INTENT_ID,
            communication_delivery_request_id=DELIVERY_REQUEST_ID,
            evidence_source_kind="channel_signal",
            evidence_source_ref="delivery-1",
            evidence_signal_kind="delivered",
            evidence_state="delivered",
            evidence_reason="channel_delivered",
            evidence_metadata={"recovery": {"action": "retry"}},
        )


def test_evidence_dto_rejects_interpreted_or_mismatched_facts() -> None:
    with pytest.raises(ValueError):
        CommunicationDeliveryEvidenceRecordRequest(
            request_id="evidence-request",
            communication_intent_id=INTENT_ID,
            communication_delivery_request_id=DELIVERY_REQUEST_ID,
            evidence_source_kind="provider_signal",
            evidence_source_ref="provider-failure-1",
            evidence_signal_kind="provider_rejected",
            evidence_state="delivered",
            evidence_reason="provider_rejected",
        )

    with pytest.raises(ValueError, match="provider_signal_evidence"):
        CommunicationDeliveryEvidenceRecordRequest(
            request_id="evidence-request",
            communication_intent_id=INTENT_ID,
            communication_delivery_request_id=DELIVERY_REQUEST_ID,
            evidence_source_kind="provider_signal",
            evidence_source_ref="provider-failure-1",
            evidence_signal_kind="provider_handoff_blocked",
            evidence_state="provider_handoff_blocked",
            evidence_reason="handoff_blocked",
        )


async def test_delivery_evidence_records_provider_acceptance_without_side_effects(
    monkeypatch,
) -> None:
    payload = _provider_accepted_payload()
    captured = _install_common_fakes(monkeypatch, payload=payload)

    response = (
        await communication_delivery_evidence_service.record_delivery_evidence_in_transaction(
            payload,
            conn=_FakeConn(),
        )
    )

    assert response.evidence.evidence_state == "provider_accepted"
    assert response.evidence.channel_ref == "push"
    evidence_insert = captured["evidence_insert"]
    assert evidence_insert["evidence_metadata"]["delivery_evidence_authority"] is True
    assert evidence_insert["evidence_metadata"]["objective_evidence_only"] is True
    assert evidence_insert["evidence_metadata"]["provider_response_subordinate"] is True
    assert evidence_insert["evidence_metadata"]["failure_classification"] is False
    assert evidence_insert["evidence_metadata"]["history_authority"] is False
    assert evidence_insert["evidence_metadata"]["recovery_authority"] is False
    assert evidence_insert["evidence_metadata"]["transport_send"] is False
    assert captured["event_insert"]["event_type"] == "evidence_recorded"


async def test_provider_not_delivered_is_recorded_without_failure_classification(
    monkeypatch,
) -> None:
    payload = CommunicationDeliveryEvidenceRecordRequest(
        request_id="not-delivered-request",
        communication_intent_id=INTENT_ID,
        communication_delivery_id=DELIVERY_ID,
        communication_delivery_request_id=DELIVERY_REQUEST_ID,
        communication_provider_adapter_handoff_id=HANDOFF_ID,
        evidence_source_kind="provider_signal",
        evidence_source_ref="provider-message-2",
        evidence_signal_kind="not_delivered",
        evidence_state="not_delivered",
        evidence_reason="provider_not_delivered",
        provider_adapter_ref="push.adapter",
        provider_message_ref="provider-message-2",
        evidence_metadata={"provider_response": {"status": "not_delivered"}},
        recorded_by_subject_id=ACTOR_ID,
    )
    captured = _install_common_fakes(monkeypatch, payload=payload)

    response = (
        await communication_delivery_evidence_service.record_delivery_evidence_in_transaction(
            payload,
            conn=_FakeConn(),
        )
    )

    assert response.evidence.evidence_state == "not_delivered"
    assert not hasattr(response, "failure")
    assert captured["evidence_insert"]["evidence_metadata"][
        "failure_classification"
    ] is False
    assert captured["event_insert"]["audit_metadata"]["retry_authority"] is False
    assert captured["event_insert"]["audit_metadata"]["recovery_authority"] is False


async def test_handoff_evidence_must_match_provider_adapter_handoff_state(
    monkeypatch,
) -> None:
    payload = CommunicationDeliveryEvidenceRecordRequest(
        request_id="handoff-request",
        communication_intent_id=INTENT_ID,
        communication_delivery_id=DELIVERY_ID,
        communication_delivery_request_id=DELIVERY_REQUEST_ID,
        communication_provider_adapter_handoff_id=HANDOFF_ID,
        evidence_source_kind="provider_adapter_handoff",
        evidence_source_ref=HANDOFF_ID,
        evidence_signal_kind="provider_handoff_prepared",
        evidence_state="provider_handoff_prepared",
        evidence_reason="handoff_prepared",
        recorded_by_subject_id=ACTOR_ID,
    )
    captured = _install_common_fakes(monkeypatch, payload=payload)

    response = (
        await communication_delivery_evidence_service.record_delivery_evidence_in_transaction(
            payload,
            conn=_FakeConn(),
        )
    )

    assert response.evidence.evidence_state == "provider_handoff_prepared"
    assert captured["evidence_insert"]["provider_adapter_ref"] == "push.adapter"

    mismatched = payload.model_copy(
        update={
            "request_id": "handoff-mismatch",
            "evidence_signal_kind": "provider_handoff_blocked",
            "evidence_state": "provider_handoff_blocked",
            "evidence_reason": "handoff_blocked",
        }
    )
    _install_common_fakes(monkeypatch, payload=mismatched, handoff_state="prepared")

    with pytest.raises(
        communication_delivery_evidence_service.CommunicationDeliveryEvidenceValidationError,
        match="handoff_state_mismatch",
    ):
        await communication_delivery_evidence_service.record_delivery_evidence_in_transaction(
            mismatched,
            conn=_FakeConn(),
        )


async def test_evidence_request_is_idempotent(monkeypatch) -> None:
    payload = _provider_accepted_payload()
    fingerprint = communication_delivery_evidence_service._request_fingerprint(payload)  # noqa: SLF001
    existing_event = {
        "communication_delivery_evidence_id": EVIDENCE_ID,
        "request_fingerprint": fingerprint,
    }
    captured = _install_common_fakes(
        monkeypatch,
        payload=payload,
        existing_event=existing_event,
    )

    response = (
        await communication_delivery_evidence_service.record_delivery_evidence_in_transaction(
            payload,
            conn=_FakeConn(),
        )
    )

    assert response.evidence.communication_delivery_evidence_id == EVIDENCE_ID
    assert captured["evidence_insert"] is None
    assert captured["event_insert"] is None


async def test_duplicate_evidence_source_is_rejected(monkeypatch) -> None:
    payload = _provider_accepted_payload()
    existing_evidence = _evidence_row(
        {
            "communication_delivery_id": DELIVERY_ID,
            "communication_delivery_request_id": DELIVERY_REQUEST_ID,
            "communication_intent_id": INTENT_ID,
            "communication_provider_adapter_handoff_id": HANDOFF_ID,
            "provider_adapter_ref": "push.adapter",
            "channel_ref": "push",
            "evidence_state": "provider_accepted",
            "evidence_source_kind": "provider_signal",
            "evidence_source_ref": "provider-message-1",
            "evidence_signal_kind": "provider_accepted",
            "evidence_reason": "provider_accepted",
            "provider_message_ref": "provider-message-1",
            "correlation_ref": "delivery-correlation-1",
            "provider_event_at": _now(),
            "evidence_observed_at": _now(),
            "evidence_metadata": {"authority_phase": "CP.10"},
            "request_id": "other-request",
            "request_fingerprint": "c" * 64,
            "recorded_by_subject_id": ACTOR_ID,
        }
    )
    _install_common_fakes(
        monkeypatch,
        payload=payload,
        existing_evidence=existing_evidence,
    )

    with pytest.raises(
        communication_delivery_evidence_service.CommunicationDeliveryEvidenceConflictError,
        match="duplicate_source",
    ):
        await communication_delivery_evidence_service.record_delivery_evidence_in_transaction(
            payload,
            conn=_FakeConn(),
        )


def test_delivery_evidence_capability_classification() -> None:
    capabilities = (
        communication_delivery_evidence_service.read_communication_delivery_evidence_capabilities()
    )

    assert capabilities.authority_phase == "CP.10"
    assert capabilities.canonical_delivery_evidence_engine is True
    assert capabilities.delivery_evidence_authority is True
    assert capabilities.delivery_failure_authority is False
    assert capabilities.failure_classification is False
    assert capabilities.provider_accepted_fact is True
    assert capabilities.provider_rejected_fact is True
    assert capabilities.delivered_fact is True
    assert capabilities.not_delivered_fact is True
    assert capabilities.expired_fact is True
    assert capabilities.provider_response_metadata is True
    assert capabilities.interpretation is False
    assert capabilities.history is False
    assert capabilities.retry is False
    assert capabilities.recovery is False
    assert capabilities.projection is False
    assert capabilities.frontend_authority is False
