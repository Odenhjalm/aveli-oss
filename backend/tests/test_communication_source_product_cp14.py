from __future__ import annotations

import inspect
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.schemas.communication_source_product import (
    CommunicationSourceProductRecipient,
    CommunicationSourceProductRequest,
)
from app.services import communication_source_product_service


pytestmark = pytest.mark.anyio("asyncio")

ACTOR_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
LEARNER_ONE_ID = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
LEARNER_TWO_ID = "cccccccc-cccc-cccc-cccc-cccccccccccc"
INTENT_ID = "11111111-1111-1111-1111-111111111111"
RESOLUTION_ID = "22222222-2222-2222-2222-222222222222"
ROUTING_ID = "33333333-3333-3333-3333-333333333333"
DELIVERY_ID = "44444444-4444-4444-4444-444444444444"
DELIVERY_REQUEST_ONE_ID = "55555555-5555-5555-5555-555555555555"
DELIVERY_REQUEST_TWO_ID = "66666666-6666-6666-6666-666666666666"
EVIDENCE_ONE_ID = "77777777-7777-7777-7777-777777777777"
EVIDENCE_TWO_ID = "88888888-8888-8888-8888-888888888888"
HISTORY_ONE_ID = "99999999-9999-9999-9999-999999999999"
HISTORY_TWO_ID = "10101010-1010-1010-1010-101010101010"
PROJECTION_ONE_ID = "12121212-1212-1212-1212-121212121212"
PROJECTION_TWO_ID = "13131313-1313-1313-1313-131313131313"
RECIPIENT_ONE_ID = "14141414-1414-1414-1414-141414141414"
RECIPIENT_TWO_ID = "15151515-1515-1515-1515-151515151515"


class _FakeConn:
    pass


def _request(**overrides: object) -> CommunicationSourceProductRequest:
    values = {
        "request_id": "classroom-source-1",
        "source_product_type": "teacher_classroom_notification",
        "source_product_id": "33333333-3333-3333-3333-333333333333",
        "source_reference": {
            "classroom_id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
            "classroom_notification_intent_id": (
                "33333333-3333-3333-3333-333333333333"
            ),
            "intent_type": "manual_message",
        },
        "intent_category": "teacher_message",
        "intent_purpose": "Meddelande från klassrummet",
        "priority_ref": "normal",
        "policy_ref": "delivery_policy_ref.durable_availability",
        "template_family_ref": "notification_header",
        "recipients": (
            CommunicationSourceProductRecipient(
                subject_id=LEARNER_ONE_ID,
                recipient_role="learner",
                resolution_reason="classroom_notification_audience",
                source_authority="teacher_classroom_notification_intent",
                source_snapshot={"classroom_id": "classroom-1"},
            ),
            CommunicationSourceProductRecipient(
                subject_id=LEARNER_TWO_ID,
                recipient_role="learner",
                resolution_reason="classroom_notification_audience",
                source_authority="teacher_classroom_notification_intent",
                source_snapshot={"classroom_id": "classroom-1"},
            ),
        ),
        "channel_policy_ref": "product_surface_policy",
        "routing_strategy": "surface_first",
        "allowed_channels": ("in_app",),
        "preferred_channels": ("in_app",),
        "projection_surface_ref": "in_app",
        "projection_context_ref": "teacher_classroom.classroom-1",
        "projection_reason": "teacher_classroom.notification",
        "source_product_metadata": {
            "source_product_boundary": True,
            "legacy_notification_compatibility": True,
        },
        "actor_subject_id": ACTOR_ID,
    } | overrides
    return CommunicationSourceProductRequest(**values)


def test_source_product_request_rejects_downstream_authority_leakage() -> None:
    for forbidden in (
        "transport_send",
        "provider_truth",
        "frontend_state",
        "recovery_truth",
        "communication_intent_truth",
    ):
        with pytest.raises(ValidationError):
            _request(source_product_metadata={forbidden: True})


def test_source_product_request_requires_projection_surface_as_allowed_channel() -> None:
    with pytest.raises(ValidationError):
        _request(allowed_channels=("email",), projection_surface_ref="in_app")


async def test_source_product_bridge_composes_canonical_communication_chain(
    monkeypatch,
) -> None:
    conn = _FakeConn()
    calls: list[tuple[str, object]] = []
    payload = _request()

    async def fake_intent(request, *, conn: object):  # noqa: ANN001
        calls.append(("intent", request))
        return SimpleNamespace(
            communication_intent=SimpleNamespace(
                communication_intent_id=INTENT_ID,
            )
        )

    async def fake_recipients(request, *, conn: object):  # noqa: ANN001
        calls.append(("recipients", request))
        assert request.communication_intent_id == INTENT_ID
        assert request.source_kind == "explicit_users"
        assert len(request.explicit_recipients) == 2
        return SimpleNamespace(
            recipient_resolution=SimpleNamespace(
                recipient_resolution_id=RESOLUTION_ID,
                recipient_count=2,
            )
        )

    async def fake_routing(request, *, conn: object):  # noqa: ANN001
        calls.append(("routing", request))
        assert request.communication_intent_id == INTENT_ID
        assert request.recipient_resolution_id == RESOLUTION_ID
        assert request.channel_policy_ref == "product_surface_policy"
        assert request.allowed_channels == ("in_app",)
        return SimpleNamespace(routing=SimpleNamespace(channel_routing_id=ROUTING_ID))

    async def fake_delivery(request, *, conn: object):  # noqa: ANN001
        calls.append(("delivery", request))
        assert request.communication_intent_id == INTENT_ID
        assert request.recipient_resolution_id == RESOLUTION_ID
        assert request.channel_routing_id == ROUTING_ID
        assert request.orchestration_metadata["transport_invoked"] is False
        return SimpleNamespace(
            delivery=SimpleNamespace(
                communication_delivery_id=DELIVERY_ID,
                requests=(
                    SimpleNamespace(
                        communication_delivery_request_id=DELIVERY_REQUEST_ONE_ID
                    ),
                    SimpleNamespace(
                        communication_delivery_request_id=DELIVERY_REQUEST_TWO_ID
                    ),
                ),
            )
        )

    evidence_ids = iter((EVIDENCE_ONE_ID, EVIDENCE_TWO_ID))
    history_ids = iter((HISTORY_ONE_ID, HISTORY_TWO_ID))
    projection_ids = iter((PROJECTION_ONE_ID, PROJECTION_TWO_ID))
    recipient_ids = iter((RECIPIENT_ONE_ID, RECIPIENT_TWO_ID))
    subject_ids = iter((LEARNER_ONE_ID, LEARNER_TWO_ID))

    async def fake_evidence(request, *, conn: object):  # noqa: ANN001
        calls.append(("evidence", request))
        assert request.communication_intent_id == INTENT_ID
        assert request.evidence_source_kind == "delivery_request"
        assert request.evidence_state == "delivery_requested"
        return SimpleNamespace(
            evidence=SimpleNamespace(
                communication_delivery_evidence_id=next(evidence_ids),
            )
        )

    async def fake_history(request, *, conn: object):  # noqa: ANN001
        calls.append(("history", request))
        assert request.communication_intent_id == INTENT_ID
        return SimpleNamespace(
            history=SimpleNamespace(communication_history_id=next(history_ids))
        )

    async def fake_projection(request, *, conn: object):  # noqa: ANN001
        calls.append(("projection", request))
        assert request.communication_intent_id == INTENT_ID
        assert request.surface_ref == "in_app"
        projection_id = next(projection_ids)
        return SimpleNamespace(
            projection=SimpleNamespace(
                communication_projection_id=projection_id,
                communication_history_id=request.communication_history_id,
                communication_delivery_evidence_id=EVIDENCE_ONE_ID
                if projection_id == PROJECTION_ONE_ID
                else EVIDENCE_TWO_ID,
                communication_delivery_request_id=DELIVERY_REQUEST_ONE_ID
                if projection_id == PROJECTION_ONE_ID
                else DELIVERY_REQUEST_TWO_ID,
                communication_recipient_id=next(recipient_ids),
                subject_id=next(subject_ids),
                channel_ref="in_app",
                surface_ref="in_app",
                projection_context_ref=request.projection_context_ref,
            )
        )

    monkeypatch.setattr(
        communication_source_product_service.communication_intent_service,
        "create_communication_intent_in_transaction",
        fake_intent,
    )
    monkeypatch.setattr(
        communication_source_product_service.recipient_resolution_service,
        "resolve_recipients_in_transaction",
        fake_recipients,
    )
    monkeypatch.setattr(
        communication_source_product_service.communication_routing_service,
        "route_communication_channels_in_transaction",
        fake_routing,
    )
    monkeypatch.setattr(
        communication_source_product_service.communication_delivery_service,
        "orchestrate_communication_delivery_in_transaction",
        fake_delivery,
    )
    monkeypatch.setattr(
        communication_source_product_service.communication_delivery_evidence_service,
        "record_delivery_evidence_in_transaction",
        fake_evidence,
    )
    monkeypatch.setattr(
        communication_source_product_service.communication_history_service,
        "record_communication_history_in_transaction",
        fake_history,
    )
    monkeypatch.setattr(
        communication_source_product_service.communication_projection_service,
        "create_communication_projection_in_transaction",
        fake_projection,
    )

    response = (
        await communication_source_product_service.create_source_product_communication_in_transaction(
            payload,
            conn=conn,
        )
    )

    assert [name for name, _ in calls] == [
        "intent",
        "recipients",
        "routing",
        "delivery",
        "evidence",
        "history",
        "projection",
        "evidence",
        "history",
        "projection",
    ]
    assert response.communication.communication_intent_id == INTENT_ID
    assert response.communication.recipient_count == 2
    assert response.communication.delivery_request_count == 2
    assert response.communication.evidence_count == 2
    assert response.communication.history_count == 2
    assert response.communication.projection_count == 2
    assert response.communication.communication_projection_ids == (
        PROJECTION_ONE_ID,
        PROJECTION_TWO_ID,
    )


def test_source_product_capabilities_are_cp14_projection_only() -> None:
    capabilities = (
        communication_source_product_service.read_source_product_communication_capabilities()
    )

    assert capabilities.authority_phase == "CP.14"
    assert capabilities.source_products_retain_source_truth is True
    assert capabilities.canonical_communication_chain is True
    assert capabilities.product_surface_projection_only is True
    assert capabilities.transport_send is False
    assert capabilities.provider_truth is False
    assert capabilities.frontend_authority is False
    assert capabilities.marketplace is False
    assert capabilities.sittningar is False


def test_source_product_bridge_does_not_import_retry_recovery_or_provider_runtime() -> None:
    source = inspect.getsource(communication_source_product_service)

    assert "provider_adapter_service" not in source
    assert "notification_service" not in source
    assert "retry_service" not in source
    assert "recovery_service" not in source
    assert "send_notification" not in source
