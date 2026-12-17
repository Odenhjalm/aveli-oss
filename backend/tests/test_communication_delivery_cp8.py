from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

import pytest

from app.schemas.communication_delivery import CommunicationDeliveryOrchestrationRequest
from app.services import communication_delivery_service


pytestmark = pytest.mark.anyio("asyncio")

DELIVERY_ID = "10101010-1010-1010-1010-101010101010"
ROUTING_ID = "11111111-1111-1111-1111-111111111111"
INTENT_ID = "22222222-2222-2222-2222-222222222222"
CAMPAIGN_ID = "33333333-3333-3333-3333-333333333333"
RESOLUTION_ID = "44444444-4444-4444-4444-444444444444"
SCHEDULE_ID = "55555555-5555-5555-5555-555555555555"
PREFERENCE_ID = "66666666-6666-6666-6666-666666666666"
USER_A = "77777777-7777-7777-7777-777777777777"
USER_B = "88888888-8888-8888-8888-888888888888"
RECIPIENT_A = "99999999-9999-9999-9999-999999999999"
RECIPIENT_B = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
ACTOR_ID = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"


class _FakeConn:
    async def commit(self) -> None:
        return None

    async def rollback(self) -> None:
        return None


def _now() -> datetime:
    return datetime(2026, 7, 4, 12, 0, tzinfo=timezone.utc)


def _intent_row() -> dict[str, object]:
    return {
        "communication_intent_id": INTENT_ID,
        "priority_ref": "high",
        "policy_ref": "delivery_policy_ref.channel_delivery",
        "lifecycle_status": "created",
    }


def _campaign_row() -> dict[str, object]:
    return {
        "communication_campaign_id": CAMPAIGN_ID,
        "lifecycle_status": "active",
    }


def _resolution_row(*, resolution_status: str = "current") -> dict[str, object]:
    now = _now()
    return {
        "recipient_resolution_id": RESOLUTION_ID,
        "communication_intent_id": INTENT_ID,
        "communication_campaign_id": CAMPAIGN_ID,
        "source_kind": "explicit_users",
        "source_refs": {},
        "source_fingerprint": "a" * 64,
        "resolution_status": resolution_status,
        "recipient_count": 2,
        "excluded_recipient_count": 0,
        "request_id": "resolve-request",
        "request_fingerprint": "b" * 64,
        "resolution_metadata": {"authority_phase": "CP.5"},
        "failure_code": None,
        "failure_detail": None,
        "resolved_by_subject_id": ACTOR_ID,
        "resolved_at": now,
        "stale_at": None,
        "failed_at": None,
        "superseded_at": None,
        "created_at": now,
        "updated_at": now,
    }


def _schedule_row() -> dict[str, object]:
    now = _now()
    return {
        "communication_schedule_id": SCHEDULE_ID,
        "communication_intent_id": INTENT_ID,
        "communication_campaign_id": CAMPAIGN_ID,
        "recipient_resolution_id": RESOLUTION_ID,
        "schedule_kind": "immediate",
        "schedule_status": "due",
        "due_at": now,
        "request_id": "schedule-request",
        "request_fingerprint": "c" * 64,
        "schedule_metadata": {"authority_phase": "CP.6"},
        "created_at": now,
        "updated_at": now,
    }


def _routing_row(*, routing_status: str = "current") -> dict[str, object]:
    now = _now()
    return {
        "channel_routing_id": ROUTING_ID,
        "communication_intent_id": INTENT_ID,
        "communication_campaign_id": CAMPAIGN_ID,
        "recipient_resolution_id": RESOLUTION_ID,
        "communication_schedule_id": SCHEDULE_ID,
        "routing_status": routing_status,
        "channel_policy_ref": "legacy_notification_policy",
        "routing_strategy": "preference_aware",
        "allowed_channel_count": 2,
        "blocked_channel_count": 1,
        "selected_decision_count": 1,
        "request_id": "route-request",
        "request_fingerprint": "d" * 64,
        "routing_metadata": {"authority_phase": "CP.7"},
        "failure_code": None,
        "failure_detail": None,
        "routed_by_subject_id": ACTOR_ID,
        "routed_at": now,
        "stale_at": None,
        "failed_at": None,
        "superseded_at": None,
        "created_at": now,
        "updated_at": now,
    }


def _decision_row(**kwargs) -> dict[str, object]:  # noqa: ANN003
    now = _now()
    return {
        "communication_route_decision_id": kwargs.get(
            "communication_route_decision_id",
            str(uuid4()),
        ),
        "channel_routing_id": ROUTING_ID,
        "communication_intent_id": INTENT_ID,
        "communication_recipient_id": kwargs["communication_recipient_id"],
        "subject_id": kwargs["subject_id"],
        "communication_preference_id": kwargs.get("communication_preference_id"),
        "communication_schedule_id": kwargs.get("communication_schedule_id", SCHEDULE_ID),
        "channel_ref": kwargs["channel_ref"],
        "decision_state": kwargs["decision_state"],
        "eligibility_state": kwargs["eligibility_state"],
        "preference_state": kwargs["preference_state"],
        "decision_reason": kwargs["decision_reason"],
        "fallback_rank": kwargs["fallback_rank"],
        "priority_rank": kwargs["priority_rank"],
        "eligible_for_delivery": kwargs["eligible_for_delivery"],
        "routing_evidence": {"authority_phase": "CP.7"},
        "created_at": now,
        "updated_at": now,
    }


def _delivery_row(**kwargs) -> dict[str, object]:  # noqa: ANN003
    now = _now()
    status = kwargs["delivery_status"]
    return {
        "communication_delivery_id": DELIVERY_ID,
        "communication_intent_id": kwargs["communication_intent_id"],
        "communication_campaign_id": kwargs.get("communication_campaign_id"),
        "recipient_resolution_id": kwargs["recipient_resolution_id"],
        "channel_routing_id": kwargs["channel_routing_id"],
        "communication_schedule_id": kwargs.get("communication_schedule_id"),
        "delivery_status": status,
        "delivery_strategy": kwargs["delivery_strategy"],
        "selected_request_count": kwargs["selected_request_count"],
        "deferred_request_count": kwargs["deferred_request_count"],
        "blocked_request_count": kwargs["blocked_request_count"],
        "request_id": kwargs["request_id"],
        "request_fingerprint": kwargs["request_fingerprint"],
        "orchestration_metadata": kwargs["orchestration_metadata"],
        "failure_code": kwargs.get("failure_code"),
        "failure_detail": kwargs.get("failure_detail"),
        "orchestrated_by_subject_id": kwargs.get("orchestrated_by_subject_id"),
        "orchestrated_at": now,
        "ready_at": now if status == "ready_for_provider" else None,
        "deferred_at": now if status == "deferred" else None,
        "blocked_at": now if status == "blocked" else None,
        "cancelled_at": None,
        "failed_at": None,
        "completed_at": None,
        "superseded_at": None,
        "created_at": now,
        "updated_at": now,
    }


def _delivery_request_row(request: dict[str, object], index: int = 1) -> dict[str, object]:
    now = _now()
    return {
        "communication_delivery_request_id": str(uuid4()),
        "communication_delivery_id": DELIVERY_ID,
        "communication_intent_id": INTENT_ID,
        "channel_routing_id": ROUTING_ID,
        "communication_route_decision_id": request["communication_route_decision_id"],
        "communication_recipient_id": request["communication_recipient_id"],
        "subject_id": request["subject_id"],
        "communication_preference_id": request.get("communication_preference_id"),
        "communication_schedule_id": request.get("communication_schedule_id"),
        "channel_ref": request["channel_ref"],
        "delivery_request_state": request["delivery_request_state"],
        "orchestration_reason": request["orchestration_reason"],
        "orchestration_rank": request.get("orchestration_rank", index),
        "priority_rank": request["priority_rank"],
        "delivery_orchestration_context": request["delivery_orchestration_context"],
        "created_at": now,
        "updated_at": now,
    }


def _route_decisions() -> list[dict[str, object]]:
    return [
        _decision_row(
            communication_recipient_id=RECIPIENT_A,
            subject_id=USER_A,
            communication_preference_id=PREFERENCE_ID,
            channel_ref="push",
            decision_state="selected",
            eligibility_state="eligible",
            preference_state="preferred",
            decision_reason="preferred_channel_selected",
            fallback_rank=1,
            priority_rank=2,
            eligible_for_delivery=True,
        ),
        _decision_row(
            communication_recipient_id=RECIPIENT_A,
            subject_id=USER_A,
            channel_ref="in_app",
            decision_state="delayed",
            eligibility_state="delayed",
            preference_state="neutral",
            decision_reason="schedule_scheduled",
            fallback_rank=2,
            priority_rank=2,
            eligible_for_delivery=False,
        ),
        _decision_row(
            communication_recipient_id=RECIPIENT_B,
            subject_id=USER_B,
            channel_ref="email",
            decision_state="suppressed",
            eligibility_state="suppressed",
            preference_state="disabled",
            decision_reason="preference_disabled",
            fallback_rank=1,
            priority_rank=2,
            eligible_for_delivery=False,
        ),
    ]


async def _install_common_fakes(monkeypatch, captured, *, route_decisions=None):
    async def fake_get_intent_by_id_for_update(**kwargs):  # noqa: ANN001
        captured["intent_lookup"] = kwargs
        return _intent_row()

    async def fake_get_campaign_by_id_for_update(**kwargs):  # noqa: ANN001
        captured["campaign_lookup"] = kwargs
        return _campaign_row()

    async def fake_get_routing_by_intent_for_update(**kwargs):  # noqa: ANN001
        captured["routing_lookup"] = kwargs
        return _routing_row()

    async def fake_get_resolution_by_intent_for_update(**kwargs):  # noqa: ANN001
        captured["resolution_lookup"] = kwargs
        return _resolution_row()

    async def fake_get_schedule_by_id_for_update(**kwargs):  # noqa: ANN001
        captured["schedule_lookup"] = kwargs
        return _schedule_row()

    async def fake_get_delivery_by_intent_for_update(**kwargs):  # noqa: ANN001
        captured["delivery_lookup"] = kwargs
        return None

    async def fake_get_event_by_request_id(**kwargs):  # noqa: ANN001
        captured["event_lookup"] = kwargs
        return None

    async def fake_list_route_decisions_for_routing(**kwargs):  # noqa: ANN001
        captured["route_decision_lookup"] = kwargs
        return route_decisions if route_decisions is not None else _route_decisions()

    async def fake_upsert_delivery(**kwargs):  # noqa: ANN001
        captured["upsert"] = kwargs
        return _delivery_row(**kwargs)

    async def fake_replace_delivery_requests(**kwargs):  # noqa: ANN001
        captured["replace"] = kwargs
        return [
            _delivery_request_row(request, index=index)
            for index, request in enumerate(kwargs["requests"], start=1)
        ]

    async def fake_append_delivery_event(**kwargs):  # noqa: ANN001
        captured.setdefault("events", []).append(kwargs)
        return {"event_id": str(uuid4()), **kwargs}

    monkeypatch.setattr(
        communication_delivery_service.intent_repo,
        "get_intent_by_id_for_update",
        fake_get_intent_by_id_for_update,
    )
    monkeypatch.setattr(
        communication_delivery_service.campaign_repo,
        "get_campaign_by_id_for_update",
        fake_get_campaign_by_id_for_update,
    )
    monkeypatch.setattr(
        communication_delivery_service.routing_repo,
        "get_routing_by_intent_for_update",
        fake_get_routing_by_intent_for_update,
    )
    monkeypatch.setattr(
        communication_delivery_service.recipient_repo,
        "get_resolution_by_intent_for_update",
        fake_get_resolution_by_intent_for_update,
    )
    monkeypatch.setattr(
        communication_delivery_service.scheduling_repo,
        "get_schedule_by_id_for_update",
        fake_get_schedule_by_id_for_update,
    )
    monkeypatch.setattr(
        communication_delivery_service.delivery_repo,
        "get_delivery_by_intent_for_update",
        fake_get_delivery_by_intent_for_update,
    )
    monkeypatch.setattr(
        communication_delivery_service.delivery_repo,
        "get_event_by_request_id",
        fake_get_event_by_request_id,
    )
    monkeypatch.setattr(
        communication_delivery_service.routing_repo,
        "list_route_decisions_for_routing",
        fake_list_route_decisions_for_routing,
    )
    monkeypatch.setattr(
        communication_delivery_service.delivery_repo,
        "upsert_delivery",
        fake_upsert_delivery,
    )
    monkeypatch.setattr(
        communication_delivery_service.delivery_repo,
        "replace_delivery_requests",
        fake_replace_delivery_requests,
    )
    monkeypatch.setattr(
        communication_delivery_service.delivery_repo,
        "append_delivery_event",
        fake_append_delivery_event,
    )


def test_delivery_dto_rejects_provider_transport_and_evidence_payload() -> None:
    with pytest.raises(ValueError, match="downstream provider truth"):
        CommunicationDeliveryOrchestrationRequest(
            request_id="delivery-request",
            communication_intent_id=INTENT_ID,
            orchestration_metadata={"provider": {"name": "fcm"}},
        )
    with pytest.raises(ValueError, match="downstream delivery_evidence truth"):
        CommunicationDeliveryOrchestrationRequest(
            request_id="delivery-request",
            communication_intent_id=INTENT_ID,
            orchestration_metadata={"delivery_evidence": {"delivered": True}},
        )


async def test_delivery_engine_consumes_routing_and_creates_requests_without_provider(
    monkeypatch,
) -> None:
    captured: dict[str, object] = {"events": []}
    await _install_common_fakes(monkeypatch, captured)

    payload = CommunicationDeliveryOrchestrationRequest(
        request_id="delivery-request",
        communication_intent_id=INTENT_ID,
        communication_campaign_id=CAMPAIGN_ID,
        recipient_resolution_id=RESOLUTION_ID,
        channel_routing_id=ROUTING_ID,
        communication_schedule_id=SCHEDULE_ID,
        orchestrated_by_subject_id=ACTOR_ID,
    )

    response = (
        await communication_delivery_service.orchestrate_communication_delivery_in_transaction(
            payload,
            conn=_FakeConn(),
        )
    )

    assert response.delivery.communication_delivery_id == DELIVERY_ID
    assert response.delivery.delivery_status == "ready_for_provider"
    assert response.delivery.selected_request_count == 1
    assert response.delivery.deferred_request_count == 1
    assert response.delivery.blocked_request_count == 1
    assert response.delivery.orchestration_metadata["authority_phase"] == "CP.8"
    assert response.delivery.orchestration_metadata["provider_authority"] is False
    assert response.delivery.orchestration_metadata["delivery_evidence_authority"] is False
    assert "delivery_evidence" not in response.delivery.orchestration_metadata
    assert captured["upsert"]["channel_routing_id"] == ROUTING_ID
    assert captured["upsert"]["recipient_resolution_id"] == RESOLUTION_ID
    assert len(response.delivery.requests) == 3
    request_states = {request.channel_ref: request.delivery_request_state for request in response.delivery.requests}
    assert request_states["push"] == "ready_for_provider"
    assert request_states["in_app"] == "deferred"
    assert request_states["email"] == "blocked"
    push_request = next(
        request for request in response.delivery.requests if request.channel_ref == "push"
    )
    assert push_request.delivery_orchestration_context["channel_routing_consumed"] is True
    assert push_request.delivery_orchestration_context["preference_consumed"] is True
    assert push_request.delivery_orchestration_context["scheduling_consumed"] is True
    assert push_request.delivery_orchestration_context["provider_authority"] is False
    assert "provider" not in push_request.delivery_orchestration_context
    assert captured["events"][0]["event_type"] == "delivery_orchestrated"
    assert captured["events"][0]["audit_metadata"]["delivery_evidence_authority"] is False
    assert captured["events"][0]["audit_metadata"]["provider_authority"] is False


async def test_delivery_engine_blocks_when_no_route_decision_is_ready(monkeypatch) -> None:
    captured: dict[str, object] = {"events": []}
    blocked_decisions = [
        _decision_row(
            communication_recipient_id=RECIPIENT_A,
            subject_id=USER_A,
            channel_ref="email",
            decision_state="suppressed",
            eligibility_state="suppressed",
            preference_state="disabled",
            decision_reason="preference_disabled",
            fallback_rank=1,
            priority_rank=3,
            eligible_for_delivery=False,
        )
    ]
    await _install_common_fakes(monkeypatch, captured, route_decisions=blocked_decisions)

    payload = CommunicationDeliveryOrchestrationRequest(
        request_id="blocked-delivery-request",
        communication_intent_id=INTENT_ID,
    )

    response = (
        await communication_delivery_service.orchestrate_communication_delivery_in_transaction(
            payload,
            conn=_FakeConn(),
        )
    )

    assert response.delivery.delivery_status == "blocked"
    assert response.delivery.selected_request_count == 0
    assert response.delivery.deferred_request_count == 0
    assert response.delivery.blocked_request_count == 1
    assert response.delivery.failure_code == "delivery_no_ready_route_decision"
    assert response.delivery.requests[0].delivery_request_state == "blocked"
    assert captured["events"][0]["event_type"] == "delivery_blocked"


async def test_delivery_engine_is_idempotent_for_same_request(monkeypatch) -> None:
    captured: dict[str, object] = {"replace_called": False}
    payload = CommunicationDeliveryOrchestrationRequest(
        request_id="delivery-request",
        communication_intent_id=INTENT_ID,
    )
    fingerprint = communication_delivery_service._request_fingerprint(payload)  # noqa: SLF001
    existing = _delivery_row(
        communication_intent_id=INTENT_ID,
        communication_campaign_id=CAMPAIGN_ID,
        recipient_resolution_id=RESOLUTION_ID,
        channel_routing_id=ROUTING_ID,
        communication_schedule_id=SCHEDULE_ID,
        delivery_status="ready_for_provider",
        delivery_strategy="route_decision_orchestration",
        selected_request_count=1,
        deferred_request_count=0,
        blocked_request_count=0,
        request_id="delivery-request",
        request_fingerprint=fingerprint,
        orchestration_metadata={"authority_phase": "CP.8"},
        failure_code=None,
        failure_detail=None,
        orchestrated_by_subject_id=None,
    )

    async def fake_get_intent_by_id_for_update(**kwargs):  # noqa: ANN001
        return _intent_row()

    async def fake_get_routing_by_intent_for_update(**kwargs):  # noqa: ANN001
        return _routing_row()

    async def fake_get_campaign_by_id_for_update(**kwargs):  # noqa: ANN001
        return _campaign_row()

    async def fake_get_resolution_by_intent_for_update(**kwargs):  # noqa: ANN001
        return _resolution_row()

    async def fake_get_schedule_by_id_for_update(**kwargs):  # noqa: ANN001
        return _schedule_row()

    async def fake_get_delivery_by_intent_for_update(**kwargs):  # noqa: ANN001
        return existing

    async def fake_get_event_by_request_id(**kwargs):  # noqa: ANN001
        return {
            "event_id": str(uuid4()),
            "request_fingerprint": fingerprint,
        }

    async def fake_list_delivery_requests_for_delivery(**kwargs):  # noqa: ANN001
        return [
            _delivery_request_row(
                {
                    "communication_route_decision_id": str(uuid4()),
                    "communication_recipient_id": RECIPIENT_A,
                    "subject_id": USER_A,
                    "communication_preference_id": None,
                    "communication_schedule_id": SCHEDULE_ID,
                    "channel_ref": "push",
                    "delivery_request_state": "ready_for_provider",
                    "orchestration_reason": "route_selected",
                    "orchestration_rank": 1,
                    "priority_rank": 2,
                    "delivery_orchestration_context": {"authority_phase": "CP.8"},
                }
            )
        ]

    async def fake_replace_delivery_requests(**kwargs):  # noqa: ANN001
        captured["replace_called"] = True
        return []

    monkeypatch.setattr(
        communication_delivery_service.intent_repo,
        "get_intent_by_id_for_update",
        fake_get_intent_by_id_for_update,
    )
    monkeypatch.setattr(
        communication_delivery_service.routing_repo,
        "get_routing_by_intent_for_update",
        fake_get_routing_by_intent_for_update,
    )
    monkeypatch.setattr(
        communication_delivery_service.campaign_repo,
        "get_campaign_by_id_for_update",
        fake_get_campaign_by_id_for_update,
    )
    monkeypatch.setattr(
        communication_delivery_service.recipient_repo,
        "get_resolution_by_intent_for_update",
        fake_get_resolution_by_intent_for_update,
    )
    monkeypatch.setattr(
        communication_delivery_service.scheduling_repo,
        "get_schedule_by_id_for_update",
        fake_get_schedule_by_id_for_update,
    )
    monkeypatch.setattr(
        communication_delivery_service.delivery_repo,
        "get_delivery_by_intent_for_update",
        fake_get_delivery_by_intent_for_update,
    )
    monkeypatch.setattr(
        communication_delivery_service.delivery_repo,
        "get_event_by_request_id",
        fake_get_event_by_request_id,
    )
    monkeypatch.setattr(
        communication_delivery_service.delivery_repo,
        "list_delivery_requests_for_delivery",
        fake_list_delivery_requests_for_delivery,
    )
    monkeypatch.setattr(
        communication_delivery_service.delivery_repo,
        "replace_delivery_requests",
        fake_replace_delivery_requests,
    )

    response = (
        await communication_delivery_service.orchestrate_communication_delivery_in_transaction(
            payload,
            conn=_FakeConn(),
        )
    )

    assert response.delivery.communication_delivery_id == DELIVERY_ID
    assert response.delivery.requests[0].channel_ref == "push"
    assert captured["replace_called"] is False


def test_delivery_capability_classification() -> None:
    capabilities = communication_delivery_service.read_communication_delivery_capabilities()

    assert capabilities.authority_phase == "CP.8"
    assert capabilities.canonical_communication_delivery_engine is True
    assert capabilities.delivery_orchestration_output is True
    assert capabilities.delivery_evidence is False
    assert capabilities.history is False
    assert capabilities.recovery is False
    assert capabilities.provider_authority is False
    assert capabilities.transport_authority is False
    assert capabilities.frontend_authority is False
