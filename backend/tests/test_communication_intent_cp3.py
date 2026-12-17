from __future__ import annotations

from datetime import datetime, timezone
import inspect
from pathlib import Path
from uuid import uuid4

import pytest

from app.schemas.communication_intents import (
    CommunicationIntentCreateRequest,
    CommunicationIntentLifecycleTransitionRequest,
)
from app.services import communication_intent_service


pytestmark = pytest.mark.anyio("asyncio")

INTENT_ID = "11111111-1111-1111-1111-111111111111"
SOURCE_ID = "22222222-2222-2222-2222-222222222222"
ACTOR_ID = "33333333-3333-3333-3333-333333333333"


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


def _now() -> datetime:
    return datetime(2026, 7, 3, 12, 0, tzinfo=timezone.utc)


def _payload(*, request_id: str = "intent-create-request") -> (
    CommunicationIntentCreateRequest
):
    return CommunicationIntentCreateRequest(
        request_id=request_id,
        source_product_type="gathering",
        source_product_id=SOURCE_ID,
        source_reference={
            "gathering_id": SOURCE_ID,
            "teacher_intent": "announce_upcoming_gathering",
        },
        intent_category="gathering_event",
        intent_purpose="Tell learners that a shared Gathering is scheduled.",
        priority_ref="normal",
        policy_ref="delivery_policy_ref.durable_availability",
        template_family_ref="surface_summary",
        created_by_subject_id=ACTOR_ID,
    )


def _intent_row(
    *,
    request_fingerprint: str = "a" * 64,
    lifecycle_status: str = "created",
    governance_refs: dict[str, object] | None = None,
) -> dict[str, object]:
    now = _now()
    return {
        "communication_intent_id": INTENT_ID,
        "source_product_type": "gathering",
        "source_product_id": SOURCE_ID,
        "source_reference": {
            "gathering_id": SOURCE_ID,
            "teacher_intent": "announce_upcoming_gathering",
        },
        "source_reference_fingerprint": "b" * 64,
        "intent_category": "gathering_event",
        "intent_purpose": "Tell learners that a shared Gathering is scheduled.",
        "priority_ref": "normal",
        "policy_ref": "delivery_policy_ref.durable_availability",
        "template_family_ref": "surface_summary",
        "lifecycle_status": lifecycle_status,
        "governance_refs": governance_refs
        or {
            "authority_phase": "CP.3",
            "recipient_resolution": False,
            "channel_routing": False,
            "delivery": False,
            "delivery_evidence": False,
            "history": False,
            "recovery": False,
            "provider_authority": False,
            "frontend_authority": False,
        },
        "request_id": "intent-create-request",
        "request_fingerprint": request_fingerprint,
        "created_by_subject_id": ACTOR_ID,
        "updated_by_subject_id": None,
        "cancelled_at": None,
        "completed_at": None,
        "superseded_at": None,
        "expired_at": None,
        "failed_at": None,
        "created_at": now,
        "updated_at": now,
    }


def test_communication_intent_dto_rejects_downstream_authority_payload() -> None:
    with pytest.raises(ValueError, match="downstream recipient_ids truth"):
        CommunicationIntentCreateRequest(
            request_id="intent-create-request",
            source_product_type="gathering",
            source_product_id=SOURCE_ID,
            source_reference={"recipient_ids": [str(uuid4())]},
            intent_category="gathering_event",
            intent_purpose="Tell learners that a shared Gathering is scheduled.",
            priority_ref="normal",
            policy_ref="delivery_policy_ref.durable_availability",
            template_family_ref="surface_summary",
            created_by_subject_id=ACTOR_ID,
        )


async def test_create_communication_intent_persists_one_identity(monkeypatch) -> None:
    fake_pool = _FakePool()
    payload = _payload()
    captured: dict[str, object] = {"events": []}

    async def fake_get_intent_by_source_request(**kwargs):  # noqa: ANN001
        captured["get_request"] = kwargs
        return None

    async def fake_create_communication_intent(**kwargs):  # noqa: ANN001
        captured["create_intent"] = kwargs
        return _intent_row(
            request_fingerprint=kwargs["request_fingerprint"],
            governance_refs=kwargs["governance_refs"],
        )

    async def fake_append_lifecycle_event(**kwargs):  # noqa: ANN001
        captured["events"].append(kwargs)
        return {"event_id": str(uuid4()), **kwargs}

    monkeypatch.setattr(communication_intent_service, "pool", fake_pool)
    monkeypatch.setattr(
        communication_intent_service.intent_repo,
        "get_intent_by_source_request",
        fake_get_intent_by_source_request,
    )
    monkeypatch.setattr(
        communication_intent_service.intent_repo,
        "create_communication_intent",
        fake_create_communication_intent,
    )
    monkeypatch.setattr(
        communication_intent_service.intent_repo,
        "append_lifecycle_event",
        fake_append_lifecycle_event,
    )

    response = await communication_intent_service.create_communication_intent(payload)

    assert fake_pool.conn.commits == 1
    assert response.communication_intent.communication_intent_id == INTENT_ID
    assert response.communication_intent.lifecycle_status == "created"
    assert response.communication_intent.governance_refs["authority_phase"] == "CP.3"
    assert response.communication_intent.governance_refs["recipient_resolution"] is False
    assert response.communication_intent.governance_refs["channel_routing"] is False
    assert response.communication_intent.governance_refs["delivery"] is False
    assert response.communication_intent.governance_refs["delivery_evidence"] is False
    assert response.communication_intent.governance_refs["history"] is False
    assert response.communication_intent.governance_refs["recovery"] is False
    assert captured["create_intent"]["source_product_type"] == "gathering"
    assert captured["create_intent"]["lifecycle_status"] == "created"
    assert len(captured["events"]) == 1
    event = captured["events"][0]
    assert event["event_type"] == "intent_created"
    assert event["audit_metadata"]["communication_intent_identity"] is True
    assert event["audit_metadata"]["delivery"] is False
    assert event["audit_metadata"]["provider_authority"] is False


async def test_create_communication_intent_idempotent_replay_does_not_duplicate(
    monkeypatch,
) -> None:
    fake_pool = _FakePool()
    payload = _payload()
    fingerprint = communication_intent_service._request_fingerprint(payload)
    captured = {"create_called": False}

    async def fake_get_intent_by_source_request(**kwargs):  # noqa: ANN001
        return _intent_row(request_fingerprint=fingerprint)

    async def fake_create_communication_intent(**kwargs):  # noqa: ANN001
        captured["create_called"] = True
        raise AssertionError("idempotent replay must not create another Intent")

    monkeypatch.setattr(communication_intent_service, "pool", fake_pool)
    monkeypatch.setattr(
        communication_intent_service.intent_repo,
        "get_intent_by_source_request",
        fake_get_intent_by_source_request,
    )
    monkeypatch.setattr(
        communication_intent_service.intent_repo,
        "create_communication_intent",
        fake_create_communication_intent,
    )

    response = await communication_intent_service.create_communication_intent(payload)

    assert response.communication_intent.communication_intent_id == INTENT_ID
    assert captured["create_called"] is False


async def test_create_communication_intent_rejects_ungoverned_reference() -> None:
    payload = _payload().model_copy(update={"priority_ref": "unguarded"})

    with pytest.raises(
        communication_intent_service.CommunicationIntentValidationError,
        match="ungoverned communication priority",
    ):
        await communication_intent_service.create_communication_intent_in_transaction(
            payload,
            conn=_FakeConn(),
        )


async def test_lifecycle_transition_changes_only_intent_lifecycle(monkeypatch) -> None:
    fake_pool = _FakePool()
    captured: dict[str, object] = {"events": []}

    async def fake_get_intent_by_id_for_update(**kwargs):  # noqa: ANN001
        return _intent_row(lifecycle_status="created")

    async def fake_get_lifecycle_event_by_request_id(**kwargs):  # noqa: ANN001
        return None

    async def fake_update_intent_lifecycle(**kwargs):  # noqa: ANN001
        captured["update"] = kwargs
        row = _intent_row(lifecycle_status=kwargs["next_lifecycle_status"])
        row["updated_by_subject_id"] = kwargs["updated_by_subject_id"]
        return row

    async def fake_append_lifecycle_event(**kwargs):  # noqa: ANN001
        captured["events"].append(kwargs)
        return {"event_id": str(uuid4()), **kwargs}

    monkeypatch.setattr(communication_intent_service, "pool", fake_pool)
    monkeypatch.setattr(
        communication_intent_service.intent_repo,
        "get_intent_by_id_for_update",
        fake_get_intent_by_id_for_update,
    )
    monkeypatch.setattr(
        communication_intent_service.intent_repo,
        "get_lifecycle_event_by_request_id",
        fake_get_lifecycle_event_by_request_id,
    )
    monkeypatch.setattr(
        communication_intent_service.intent_repo,
        "update_intent_lifecycle",
        fake_update_intent_lifecycle,
    )
    monkeypatch.setattr(
        communication_intent_service.intent_repo,
        "append_lifecycle_event",
        fake_append_lifecycle_event,
    )

    response = await communication_intent_service.transition_communication_intent_lifecycle(
        INTENT_ID,
        CommunicationIntentLifecycleTransitionRequest(
            request_id="intent-activate-request",
            next_lifecycle_status="active",
            reason_code="source.accepted",
            actor_subject_id=ACTOR_ID,
        ),
    )

    assert fake_pool.conn.commits == 1
    assert response.communication_intent.lifecycle_status == "active"
    assert captured["update"]["communication_intent_id"] == INTENT_ID
    assert captured["update"]["next_lifecycle_status"] == "active"
    assert len(captured["events"]) == 1
    event = captured["events"][0]
    assert event["event_type"] == "intent_lifecycle_changed"
    assert event["previous_lifecycle_status"] == "created"
    assert event["next_lifecycle_status"] == "active"
    assert event["audit_metadata"]["recipient_resolution"] is False
    assert event["audit_metadata"]["channel_routing"] is False
    assert event["audit_metadata"]["delivery"] is False


def test_communication_intent_capability_classification_has_no_route_or_delivery() -> None:
    capabilities = (
        communication_intent_service.communication_intent_capability_classification()
    )
    ids = {capability.id for capability in capabilities}

    assert {
        "communication_intent.identity_runtime",
        "communication_intent.lifecycle_runtime",
        "communication_intent.audit_runtime",
    } <= ids
    assert all(capability.authority_phase == "CP.3" for capability in capabilities)
    assert all(capability.route_authority is False for capability in capabilities)
    assert all(capability.delivery_authority is False for capability in capabilities)
    assert all(capability.provider_authority is False for capability in capabilities)
    assert all(capability.frontend_authority is False for capability in capabilities)


def test_cp3_modules_do_not_import_forbidden_future_runtime_owners() -> None:
    forbidden = (
        "communication_campaign_service",
        "recipient_resolution",
        "channel_routing",
        "delivery_service",
        "delivery_evidence_service",
        "communication_history",
        "communication_recovery",
        "push_provider",
        "email_service",
        "notifications_dispatcher_worker",
        "home_projection",
        "celestial_timeline",
    )
    source_lines = "\n".join(
        (
            inspect.getsource(communication_intent_service),
        )
    ).splitlines()
    import_lines = "\n".join(
        line for line in source_lines if line.startswith(("import ", "from "))
    )

    for forbidden_name in forbidden:
        assert forbidden_name not in import_lines


def test_cp3_baseline_slot_contains_only_intent_identity_and_lifecycle_audit() -> None:
    source = (
        Path(__file__).resolve().parents[2]
        / "backend/supabase/baseline_v2_slots"
        / "V2_0116_communication_intent_foundation.sql"
    ).read_text(encoding="utf-8")

    assert "create table if not exists app.communication_intents" in source
    assert (
        "create table if not exists app.communication_intent_lifecycle_events"
        in source
    )
    assert "create table if not exists app.communication_campaign" not in source
    assert "create table if not exists app.communication_recipient" not in source
    assert "create table if not exists app.communication_route" not in source
    assert "create table if not exists app.communication_delivery" not in source
    assert "create table if not exists app.communication_evidence" not in source
    assert "create table if not exists app.communication_history" not in source
    assert "create table if not exists app.communication_recovery" not in source
    assert "provider_id uuid" not in source
