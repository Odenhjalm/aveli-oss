from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.schemas.communication_projection import CommunicationProjectionCreateRequest
from app.services import communication_projection_service


pytestmark = pytest.mark.anyio("asyncio")

PROJECTION_ID = "07070707-0707-0707-0707-070707070707"
RETRY_ID = "04040404-0404-0404-0404-040404040404"
RECOVERY_ID = "05050505-0505-0505-0505-050505050505"
RECOVERY_ACTION_ID = "06060606-0606-0606-0606-060606060606"
HISTORY_ID = "02020202-0202-0202-0202-020202020202"
EVIDENCE_ID = "01010101-0101-0101-0101-010101010101"
DELIVERY_ID = "10101010-1010-1010-1010-101010101010"
DELIVERY_REQUEST_ID = "12121212-1212-1212-1212-121212121212"
RECIPIENT_ID = "13131313-1313-1313-1313-131313131313"
SUBJECT_ID = "14141414-1414-1414-1414-141414141414"
INTENT_ID = "22222222-2222-2222-2222-222222222222"
CAMPAIGN_ID = "33333333-3333-3333-3333-333333333333"
ACTOR_ID = "ffffffff-ffff-ffff-ffff-ffffffffffff"


class _FakeConn:
    async def commit(self) -> None:
        return None

    async def rollback(self) -> None:
        return None


def _now() -> datetime:
    return datetime(2026, 7, 5, 12, 0, tzinfo=timezone.utc)


def _projection_context(
    *,
    retry: bool = True,
    recovery: bool = True,
    intent_id: str = INTENT_ID,
) -> dict[str, object]:
    return {
        "communication_history_id": HISTORY_ID,
        "communication_intent_id": intent_id,
        "communication_campaign_id": CAMPAIGN_ID,
        "communication_delivery_id": DELIVERY_ID,
        "communication_delivery_request_id": DELIVERY_REQUEST_ID,
        "communication_delivery_evidence_id": EVIDENCE_ID,
        "communication_recipient_id": RECIPIENT_ID,
        "subject_id": SUBJECT_ID,
        "channel_ref": "push",
        "history_event_state": "not_delivered",
        "history_event_reason": "not_delivered",
        "correlation_ref": "delivery-correlation-1",
        "evidence_state": "not_delivered",
        "evidence_reason": "not_delivered",
        "communication_retry_id": RETRY_ID if retry else None,
        "retry_lifecycle_state": "scheduled" if retry else None,
        "communication_recovery_id": RECOVERY_ID if recovery else None,
        "communication_recovery_action_id": RECOVERY_ACTION_ID if recovery else None,
        "recovery_lifecycle_state": "planned" if recovery else None,
        "recovery_action_state": "planned" if recovery else None,
    }


def _payload(**overrides: object) -> CommunicationProjectionCreateRequest:
    values = {
        "request_id": "projection-request",
        "communication_intent_id": INTENT_ID,
        "communication_history_id": HISTORY_ID,
        "surface_ref": "home",
        "projection_context_ref": "home.primary",
        "projection_reason": "communication.projection",
        "projection_metadata": {"surface_slot": "primary"},
        "projected_by_subject_id": ACTOR_ID,
    } | overrides
    return CommunicationProjectionCreateRequest(**values)


def _projection_row(kwargs: dict[str, object]) -> dict[str, object]:
    return {
        "communication_projection_id": PROJECTION_ID,
        "communication_intent_id": kwargs["communication_intent_id"],
        "communication_campaign_id": kwargs.get("communication_campaign_id"),
        "communication_delivery_id": kwargs["communication_delivery_id"],
        "communication_delivery_request_id": kwargs[
            "communication_delivery_request_id"
        ],
        "communication_delivery_evidence_id": kwargs[
            "communication_delivery_evidence_id"
        ],
        "communication_history_id": kwargs["communication_history_id"],
        "communication_retry_id": kwargs.get("communication_retry_id"),
        "communication_recovery_id": kwargs.get("communication_recovery_id"),
        "communication_recovery_action_id": kwargs.get(
            "communication_recovery_action_id"
        ),
        "communication_recipient_id": kwargs["communication_recipient_id"],
        "subject_id": kwargs["subject_id"],
        "channel_ref": kwargs["channel_ref"],
        "surface_ref": kwargs["surface_ref"],
        "projection_context_ref": kwargs["projection_context_ref"],
        "projection_sequence": 1,
        "intent_projection_sequence": 1,
        "surface_projection_sequence": 1,
        "projection_lifecycle_state": kwargs["projection_lifecycle_state"],
        "visibility_state": kwargs["visibility_state"],
        "presentation_state": kwargs["presentation_state"],
        "projection_reason": kwargs["projection_reason"],
        "source_history_event_state": kwargs["source_history_event_state"],
        "source_evidence_state": kwargs["source_evidence_state"],
        "retry_lifecycle_state": kwargs.get("retry_lifecycle_state"),
        "recovery_lifecycle_state": kwargs.get("recovery_lifecycle_state"),
        "recovery_action_state": kwargs.get("recovery_action_state"),
        "correlation_ref": kwargs.get("correlation_ref"),
        "projection_metadata": kwargs["projection_metadata"],
        "request_id": kwargs["request_id"],
        "request_fingerprint": kwargs["request_fingerprint"],
        "projected_by_subject_id": kwargs.get("projected_by_subject_id"),
        "projected_at": _now(),
        "created_at": _now(),
    }


def _install_projection_fakes(
    monkeypatch,
    *,
    payload: CommunicationProjectionCreateRequest,
    context: dict[str, object] | None = None,
    existing_event: dict[str, object] | None = None,
    existing_projection: dict[str, object] | None = None,
) -> dict[str, object]:
    captured: dict[str, object] = {"projection_insert": None, "event_insert": None}
    context_row = context or _projection_context()

    async def fake_get_context(**kwargs):  # noqa: ANN001
        captured["context_lookup"] = kwargs
        return context_row

    async def fake_get_event(**kwargs):  # noqa: ANN001
        captured["event_lookup"] = kwargs
        return existing_event

    async def fake_get_duplicate(**kwargs):  # noqa: ANN001
        captured["duplicate_lookup"] = kwargs
        return existing_projection

    async def fake_insert_projection(**kwargs):  # noqa: ANN001
        kwargs.pop("conn")
        captured["projection_insert"] = kwargs
        return _projection_row(kwargs)

    async def fake_append_event(**kwargs):  # noqa: ANN001
        kwargs.pop("conn")
        captured["event_insert"] = kwargs
        return {"event_id": str(uuid4()), **kwargs}

    async def fake_get_projection_by_id(**kwargs):  # noqa: ANN001
        kwargs.pop("conn")
        captured["idempotent_projection_lookup"] = kwargs
        return _projection_row(
            {
                "communication_intent_id": payload.communication_intent_id,
                "communication_campaign_id": CAMPAIGN_ID,
                "communication_delivery_id": DELIVERY_ID,
                "communication_delivery_request_id": DELIVERY_REQUEST_ID,
                "communication_delivery_evidence_id": EVIDENCE_ID,
                "communication_history_id": HISTORY_ID,
                "communication_retry_id": RETRY_ID,
                "communication_recovery_id": RECOVERY_ID,
                "communication_recovery_action_id": RECOVERY_ACTION_ID,
                "communication_recipient_id": RECIPIENT_ID,
                "subject_id": SUBJECT_ID,
                "channel_ref": "push",
                "surface_ref": payload.surface_ref,
                "projection_context_ref": payload.projection_context_ref,
                "projection_lifecycle_state": payload.projection_lifecycle_state,
                "visibility_state": payload.visibility_state,
                "presentation_state": payload.presentation_state,
                "projection_reason": payload.projection_reason,
                "source_history_event_state": "not_delivered",
                "source_evidence_state": "not_delivered",
                "retry_lifecycle_state": "scheduled",
                "recovery_lifecycle_state": "planned",
                "recovery_action_state": "planned",
                "correlation_ref": "delivery-correlation-1",
                "projection_metadata": {"authority_phase": "CP.13"},
                "request_id": payload.request_id,
                "request_fingerprint": (
                    communication_projection_service._request_fingerprint(  # noqa: SLF001
                        payload
                    )
                ),
                "projected_by_subject_id": payload.projected_by_subject_id,
            }
        )

    monkeypatch.setattr(
        communication_projection_service.projection_repo,
        "get_projection_context",
        fake_get_context,
    )
    monkeypatch.setattr(
        communication_projection_service.projection_repo,
        "get_projection_event_by_request_id",
        fake_get_event,
    )
    monkeypatch.setattr(
        communication_projection_service.projection_repo,
        "get_projection_by_history_surface_context",
        fake_get_duplicate,
    )
    monkeypatch.setattr(
        communication_projection_service.projection_repo,
        "insert_projection",
        fake_insert_projection,
    )
    monkeypatch.setattr(
        communication_projection_service.projection_repo,
        "append_projection_event",
        fake_append_event,
    )
    monkeypatch.setattr(
        communication_projection_service.projection_repo,
        "get_projection_by_id",
        fake_get_projection_by_id,
    )
    return captured


def test_projection_dto_accepts_supported_product_surface_boundaries() -> None:
    for surface_ref in (
        "home",
        "celestial_timeline",
        "teacher_classroom",
        "learner_classroom",
        "push",
        "email",
        "in_app",
        "marketplace",
        "bookings_sittningar",
        "community",
    ):
        payload = _payload(surface_ref=surface_ref)

        assert payload.surface_ref == surface_ref


def test_projection_dto_rejects_authority_leaking_metadata() -> None:
    forbidden_keys = (
        "communication_intent_truth",
        "provider_truth",
        "retry_truth",
        "frontend_state",
        "source_product_truth",
        "transport_send",
    )

    for forbidden_key in forbidden_keys:
        with pytest.raises(ValidationError):
            _payload(projection_metadata={forbidden_key: True})


async def test_create_projection_composes_without_authority_leakage(
    monkeypatch,
) -> None:
    payload = _payload()
    captured = _install_projection_fakes(monkeypatch, payload=payload)

    response = await communication_projection_service.create_communication_projection_in_transaction(
        payload,
        conn=_FakeConn(),
    )

    assert response.projection.communication_projection_id == PROJECTION_ID
    assert response.projection.surface_ref == "home"
    assert response.projection.communication_retry_id == RETRY_ID
    assert response.projection.communication_recovery_id == RECOVERY_ID
    projection_insert = captured["projection_insert"]
    assert isinstance(projection_insert, dict)
    assert projection_insert["communication_history_id"] == HISTORY_ID
    assert projection_insert["communication_delivery_evidence_id"] == EVIDENCE_ID
    assert projection_insert["communication_recovery_action_id"] == RECOVERY_ACTION_ID
    assert projection_insert["projection_metadata"]["authority_phase"] == "CP.13"
    assert projection_insert["projection_metadata"]["projection_composition"] is True
    assert projection_insert["projection_metadata"]["history_truth"] is False
    assert projection_insert["projection_metadata"]["retry_truth"] is False
    assert projection_insert["projection_metadata"]["recovery_truth"] is False
    assert projection_insert["projection_metadata"]["provider_truth"] is False
    assert projection_insert["projection_metadata"]["frontend_authority"] is False

    event_insert = captured["event_insert"]
    assert isinstance(event_insert, dict)
    assert event_insert["event_type"] == "projection_created"
    assert event_insert["audit_metadata"]["communication_projection_authority"] is True
    assert event_insert["audit_metadata"]["history_mutation"] is False
    assert event_insert["audit_metadata"]["source_product_truth"] is False


async def test_projection_duplicate_surface_context_fails_closed(monkeypatch) -> None:
    payload = _payload()
    existing = _projection_row(
        {
            "communication_intent_id": INTENT_ID,
            "communication_campaign_id": CAMPAIGN_ID,
            "communication_delivery_id": DELIVERY_ID,
            "communication_delivery_request_id": DELIVERY_REQUEST_ID,
            "communication_delivery_evidence_id": EVIDENCE_ID,
            "communication_history_id": HISTORY_ID,
            "communication_recipient_id": RECIPIENT_ID,
            "subject_id": SUBJECT_ID,
            "channel_ref": "push",
            "surface_ref": "home",
            "projection_context_ref": "home.primary",
            "projection_lifecycle_state": "fresh",
            "visibility_state": "visible",
            "presentation_state": "informational",
            "projection_reason": "communication.projection",
            "source_history_event_state": "not_delivered",
            "source_evidence_state": "not_delivered",
            "correlation_ref": "delivery-correlation-1",
            "projection_metadata": {"authority_phase": "CP.13"},
            "request_id": payload.request_id,
            "request_fingerprint": "0" * 64,
            "projected_by_subject_id": ACTOR_ID,
        }
    )
    captured = _install_projection_fakes(
        monkeypatch,
        payload=payload,
        existing_projection=existing,
    )

    with pytest.raises(
        communication_projection_service.CommunicationProjectionConflictError
    ):
        await communication_projection_service.create_communication_projection_in_transaction(
            payload,
            conn=_FakeConn(),
        )

    assert captured["projection_insert"] is None
    assert captured["event_insert"] is None


async def test_projection_request_idempotency_returns_existing(monkeypatch) -> None:
    payload = _payload()
    request_fingerprint = (
        communication_projection_service._request_fingerprint(payload)  # noqa: SLF001
    )
    existing_event = {
        "communication_projection_id": PROJECTION_ID,
        "request_fingerprint": request_fingerprint,
    }
    captured = _install_projection_fakes(
        monkeypatch,
        payload=payload,
        existing_event=existing_event,
    )

    response = await communication_projection_service.create_communication_projection_in_transaction(
        payload,
        conn=_FakeConn(),
    )

    assert response.projection.communication_projection_id == PROJECTION_ID
    assert captured["idempotent_projection_lookup"] == {
        "communication_projection_id": PROJECTION_ID
    }
    assert captured["projection_insert"] is None
    assert captured["event_insert"] is None


async def test_projection_rejects_history_intent_mismatch(monkeypatch) -> None:
    payload = _payload()
    captured = _install_projection_fakes(
        monkeypatch,
        payload=payload,
        context=_projection_context(intent_id=str(uuid4())),
    )

    with pytest.raises(
        communication_projection_service.CommunicationProjectionValidationError
    ):
        await communication_projection_service.create_communication_projection_in_transaction(
            payload,
            conn=_FakeConn(),
        )

    assert captured["projection_insert"] is None
    assert captured["event_insert"] is None


async def test_projection_surface_listing_uses_projection_boundary(monkeypatch) -> None:
    payload = _payload()

    async def fake_list(**kwargs):  # noqa: ANN001
        assert kwargs == {
            "surface_ref": "home",
            "projection_context_ref": "home.primary",
            "limit": 25,
        }
        return [
            _projection_row(
                {
                    "communication_intent_id": payload.communication_intent_id,
                    "communication_campaign_id": CAMPAIGN_ID,
                    "communication_delivery_id": DELIVERY_ID,
                    "communication_delivery_request_id": DELIVERY_REQUEST_ID,
                    "communication_delivery_evidence_id": EVIDENCE_ID,
                    "communication_history_id": HISTORY_ID,
                    "communication_recipient_id": RECIPIENT_ID,
                    "subject_id": SUBJECT_ID,
                    "channel_ref": "push",
                    "surface_ref": "home",
                    "projection_context_ref": "home.primary",
                    "projection_lifecycle_state": "fresh",
                    "visibility_state": "visible",
                    "presentation_state": "informational",
                    "projection_reason": "communication.projection",
                    "source_history_event_state": "not_delivered",
                    "source_evidence_state": "not_delivered",
                    "correlation_ref": "delivery-correlation-1",
                    "projection_metadata": {"authority_phase": "CP.13"},
                    "request_id": payload.request_id,
                    "request_fingerprint": "0" * 64,
                    "projected_by_subject_id": ACTOR_ID,
                }
            )
        ]

    monkeypatch.setattr(
        communication_projection_service.projection_repo,
        "list_projections_for_surface",
        fake_list,
    )

    response = await (
        communication_projection_service.list_communication_projections_for_surface(
            surface_ref="home",
            projection_context_ref="home.primary",
            limit=25,
        )
    )

    assert len(response.projections) == 1
    assert response.projections[0].surface_ref == "home"
    assert response.projections[0].communication_history_id == HISTORY_ID


def test_projection_capability_classification() -> None:
    capabilities = (
        communication_projection_service.read_communication_projection_capabilities()
    )

    assert capabilities.authority_phase == "CP.13"
    assert capabilities.canonical_communication_projection is True
    assert capabilities.projection_composition is True
    assert capabilities.product_surface_consumption_boundary is True
    assert capabilities.communication_intent_truth is False
    assert capabilities.delivery_truth is False
    assert capabilities.history_truth is False
    assert capabilities.retry_truth is False
    assert capabilities.recovery_truth is False
    assert capabilities.provider_truth is False
    assert capabilities.frontend_authority is False


def test_projection_baseline_slot_is_append_only_and_boundary_scoped() -> None:
    slot_sql = (
        "backend/supabase/baseline_v2_slots/"
        "V2_0127_communication_projection_foundation.sql"
    )
    text = open(slot_sql, encoding="utf-8").read()

    assert "create table if not exists app.communication_projections" in text
    assert "create table if not exists app.communication_projection_events" in text
    assert "prevent_communication_projection_mutation" in text
    assert "before update or delete on app.communication_projections" in text
    assert "before update or delete on app.communication_projection_events" in text
    assert "'bookings_sittningar'" in text
    assert "app.services" not in text
    assert "create table if not exists app.services" not in text
    assert "projection does not mutate Intent" not in text
