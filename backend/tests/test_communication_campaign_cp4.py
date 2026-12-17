from __future__ import annotations

from datetime import datetime, timezone
import inspect
from pathlib import Path
from uuid import uuid4

import pytest

from app.schemas.communication_campaigns import (
    CommunicationCampaignCreateRequest,
    CommunicationCampaignIntentLinkRequest,
    CommunicationCampaignLifecycleTransitionRequest,
)
from app.services import communication_campaign_service
from app.services import communication_intent_service


pytestmark = pytest.mark.anyio("asyncio")

CAMPAIGN_ID = "11111111-1111-1111-1111-111111111111"
INTENT_ID = "22222222-2222-2222-2222-222222222222"
SOURCE_ID = "33333333-3333-3333-3333-333333333333"
ACTOR_ID = "44444444-4444-4444-4444-444444444444"
MEMBERSHIP_ID = "55555555-5555-5555-5555-555555555555"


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


def _payload(*, request_id: str = "campaign-create-request") -> (
    CommunicationCampaignCreateRequest
):
    return CommunicationCampaignCreateRequest(
        request_id=request_id,
        source_product_type="gathering",
        source_product_id=SOURCE_ID,
        source_reference={"gathering_id": SOURCE_ID},
        campaign_category="gathering_event",
        objective="Coordinate reminders around an upcoming Gathering.",
        priority_ref="normal",
        policy_ref="delivery_policy_ref.durable_availability",
        schedule_kind="sequenced",
        schedule_anchor_at=_now(),
        cadence={"kind": "campaign_level_only"},
        recurrence={"rule": "none"},
        sequencing={"steps": ["announce", "remind"]},
        success_criteria={"target": "intent_grouped"},
        reporting_refs={"reporting_family": "campaign_progress"},
        analytics_refs={"analytics_family": "campaign_rollup"},
        audience_refs={"audience_source": "gathering_audience_definition"},
        campaign_metadata={"source": "cp4_test"},
        created_by_subject_id=ACTOR_ID,
    )


def _campaign_row(
    *,
    request_fingerprint: str = "a" * 64,
    lifecycle_status: str = "draft",
    governance_refs: dict[str, object] | None = None,
) -> dict[str, object]:
    now = _now()
    return {
        "communication_campaign_id": CAMPAIGN_ID,
        "source_product_type": "gathering",
        "source_product_id": SOURCE_ID,
        "source_reference": {"gathering_id": SOURCE_ID},
        "source_reference_fingerprint": "b" * 64,
        "campaign_category": "gathering_event",
        "objective": "Coordinate reminders around an upcoming Gathering.",
        "priority_ref": "normal",
        "policy_ref": "delivery_policy_ref.durable_availability",
        "schedule_kind": "sequenced",
        "schedule_anchor_at": now,
        "schedule_end_at": None,
        "cadence": {"kind": "campaign_level_only"},
        "recurrence": {"rule": "none"},
        "sequencing": {"steps": ["announce", "remind"]},
        "success_criteria": {"target": "intent_grouped"},
        "reporting_refs": {"reporting_family": "campaign_progress"},
        "analytics_refs": {"analytics_family": "campaign_rollup"},
        "audience_refs": {"audience_source": "gathering_audience_definition"},
        "campaign_metadata": {"source": "cp4_test"},
        "progress_state": {
            "intents_grouped": 0,
            "campaign_completion": "not_started",
        },
        "lifecycle_status": lifecycle_status,
        "governance_refs": governance_refs
        or {
            "authority_phase": "CP.4",
            "campaign_orchestration": True,
            "communication_intent_truth": False,
            "recipient_resolution": False,
            "channel_routing": False,
            "delivery": False,
            "delivery_evidence": False,
            "history": False,
            "recovery": False,
            "provider_authority": False,
            "frontend_authority": False,
        },
        "request_id": "campaign-create-request",
        "request_fingerprint": request_fingerprint,
        "created_by_subject_id": ACTOR_ID,
        "updated_by_subject_id": None,
        "scheduled_at": None,
        "activated_at": None,
        "paused_at": None,
        "completed_at": None,
        "cancelled_at": None,
        "expired_at": None,
        "superseded_at": None,
        "failed_at": None,
        "archived_at": None,
        "created_at": now,
        "updated_at": now,
    }


def _membership_row(
    *,
    request_fingerprint: str = "c" * 64,
) -> dict[str, object]:
    now = _now()
    return {
        "campaign_intent_membership_id": MEMBERSHIP_ID,
        "communication_campaign_id": CAMPAIGN_ID,
        "communication_intent_id": INTENT_ID,
        "membership_status": "active",
        "orchestration_role": "announcement",
        "sequence_position": 1,
        "sequence_key": "step-1",
        "orchestration_metadata": {"role": "campaign_grouping_only"},
        "request_id": "campaign-intent-link-request",
        "request_fingerprint": request_fingerprint,
        "created_by_subject_id": ACTOR_ID,
        "updated_by_subject_id": None,
        "created_at": now,
        "updated_at": now,
    }


def test_campaign_dto_rejects_downstream_authority_payload() -> None:
    with pytest.raises(ValueError, match="downstream recipient_ids truth"):
        CommunicationCampaignCreateRequest(
            request_id="campaign-create-request",
            source_product_type="gathering",
            source_product_id=SOURCE_ID,
            source_reference={"recipient_ids": [str(uuid4())]},
            campaign_category="gathering_event",
            objective="Coordinate reminders around an upcoming Gathering.",
            priority_ref="normal",
            policy_ref="delivery_policy_ref.durable_availability",
            created_by_subject_id=ACTOR_ID,
        )


def test_campaign_schedule_is_campaign_level_only_and_requires_anchor() -> None:
    with pytest.raises(ValueError, match="requires schedule_anchor_at"):
        CommunicationCampaignCreateRequest(
            request_id="campaign-create-request",
            source_product_type="gathering",
            source_product_id=SOURCE_ID,
            campaign_category="gathering_event",
            objective="Coordinate reminders around an upcoming Gathering.",
            priority_ref="normal",
            policy_ref="delivery_policy_ref.durable_availability",
            schedule_kind="scheduled",
            created_by_subject_id=ACTOR_ID,
        )


async def test_create_campaign_persists_one_identity_and_orchestration(
    monkeypatch,
) -> None:
    fake_pool = _FakePool()
    payload = _payload()
    captured: dict[str, object] = {"events": []}

    async def fake_get_campaign_by_source_request(**kwargs):  # noqa: ANN001
        captured["get_request"] = kwargs
        return None

    async def fake_create_campaign(**kwargs):  # noqa: ANN001
        captured["create_campaign"] = kwargs
        return _campaign_row(
            request_fingerprint=kwargs["request_fingerprint"],
            governance_refs=kwargs["governance_refs"],
        )

    async def fake_append_campaign_event(**kwargs):  # noqa: ANN001
        captured["events"].append(kwargs)
        return {"event_id": str(uuid4()), **kwargs}

    monkeypatch.setattr(communication_campaign_service, "pool", fake_pool)
    monkeypatch.setattr(
        communication_campaign_service.campaign_repo,
        "get_campaign_by_source_request",
        fake_get_campaign_by_source_request,
    )
    monkeypatch.setattr(
        communication_campaign_service.campaign_repo,
        "create_campaign",
        fake_create_campaign,
    )
    monkeypatch.setattr(
        communication_campaign_service.campaign_repo,
        "append_campaign_event",
        fake_append_campaign_event,
    )

    response = await communication_campaign_service.create_campaign(payload)

    assert fake_pool.conn.commits == 1
    assert response.communication_campaign.communication_campaign_id == CAMPAIGN_ID
    assert response.communication_campaign.lifecycle_status == "draft"
    assert response.communication_campaign.schedule_kind == "sequenced"
    assert response.communication_campaign.governance_refs["authority_phase"] == "CP.4"
    assert response.communication_campaign.governance_refs["campaign_orchestration"] is True
    assert response.communication_campaign.governance_refs["communication_intent_truth"] is False
    assert response.communication_campaign.governance_refs["recipient_resolution"] is False
    assert response.communication_campaign.governance_refs["channel_routing"] is False
    assert response.communication_campaign.governance_refs["delivery"] is False
    assert captured["create_campaign"]["lifecycle_status"] == "draft"
    assert captured["create_campaign"]["schedule_kind"] == "sequenced"
    assert len(captured["events"]) == 1
    event = captured["events"][0]
    assert event["event_type"] == "campaign_created"
    assert event["audit_metadata"]["communication_campaign_identity"] is True
    assert event["audit_metadata"]["communication_intent_truth"] is False
    assert event["audit_metadata"]["delivery"] is False


async def test_create_campaign_idempotent_replay_does_not_duplicate(
    monkeypatch,
) -> None:
    fake_pool = _FakePool()
    payload = _payload()
    fingerprint = communication_campaign_service._campaign_request_fingerprint(payload)
    captured = {"create_called": False}

    async def fake_get_campaign_by_source_request(**kwargs):  # noqa: ANN001
        return _campaign_row(request_fingerprint=fingerprint)

    async def fake_create_campaign(**kwargs):  # noqa: ANN001
        captured["create_called"] = True
        raise AssertionError("idempotent replay must not create another Campaign")

    monkeypatch.setattr(communication_campaign_service, "pool", fake_pool)
    monkeypatch.setattr(
        communication_campaign_service.campaign_repo,
        "get_campaign_by_source_request",
        fake_get_campaign_by_source_request,
    )
    monkeypatch.setattr(
        communication_campaign_service.campaign_repo,
        "create_campaign",
        fake_create_campaign,
    )

    response = await communication_campaign_service.create_campaign(payload)

    assert response.communication_campaign.communication_campaign_id == CAMPAIGN_ID
    assert captured["create_called"] is False


async def test_create_campaign_rejects_ungoverned_reference() -> None:
    payload = _payload().model_copy(update={"priority_ref": "unguarded"})

    with pytest.raises(
        communication_campaign_service.CommunicationCampaignValidationError,
        match="ungoverned communication priority",
    ):
        await communication_campaign_service.create_campaign_in_transaction(
            payload,
            conn=_FakeConn(),
        )


async def test_campaign_lifecycle_transition_is_campaign_only(monkeypatch) -> None:
    fake_pool = _FakePool()
    captured: dict[str, object] = {"events": []}

    async def fake_get_campaign_by_id_for_update(**kwargs):  # noqa: ANN001
        return _campaign_row(lifecycle_status="draft")

    async def fake_get_campaign_event_by_request_id(**kwargs):  # noqa: ANN001
        return None

    async def fake_update_campaign_lifecycle(**kwargs):  # noqa: ANN001
        captured["update"] = kwargs
        row = _campaign_row(lifecycle_status=kwargs["next_lifecycle_status"])
        row["updated_by_subject_id"] = kwargs["updated_by_subject_id"]
        return row

    async def fake_append_campaign_event(**kwargs):  # noqa: ANN001
        captured["events"].append(kwargs)
        return {"event_id": str(uuid4()), **kwargs}

    monkeypatch.setattr(communication_campaign_service, "pool", fake_pool)
    monkeypatch.setattr(
        communication_campaign_service.campaign_repo,
        "get_campaign_by_id_for_update",
        fake_get_campaign_by_id_for_update,
    )
    monkeypatch.setattr(
        communication_campaign_service.campaign_repo,
        "get_campaign_event_by_request_id",
        fake_get_campaign_event_by_request_id,
    )
    monkeypatch.setattr(
        communication_campaign_service.campaign_repo,
        "update_campaign_lifecycle",
        fake_update_campaign_lifecycle,
    )
    monkeypatch.setattr(
        communication_campaign_service.campaign_repo,
        "append_campaign_event",
        fake_append_campaign_event,
    )

    response = await communication_campaign_service.transition_campaign_lifecycle(
        CAMPAIGN_ID,
        CommunicationCampaignLifecycleTransitionRequest(
            request_id="campaign-activate-request",
            next_lifecycle_status="active",
            reason_code="campaign.ready",
            actor_subject_id=ACTOR_ID,
        ),
    )

    assert fake_pool.conn.commits == 1
    assert response.communication_campaign.lifecycle_status == "active"
    assert captured["update"]["communication_campaign_id"] == CAMPAIGN_ID
    assert captured["update"]["next_lifecycle_status"] == "active"
    assert len(captured["events"]) == 1
    event = captured["events"][0]
    assert event["event_type"] == "campaign_lifecycle_changed"
    assert event["previous_lifecycle_status"] == "draft"
    assert event["next_lifecycle_status"] == "active"
    assert event["audit_metadata"]["communication_intent_truth"] is False
    assert event["audit_metadata"]["recipient_resolution"] is False
    assert event["audit_metadata"]["delivery"] is False


async def test_group_intent_in_campaign_records_membership_without_intent_mutation(
    monkeypatch,
) -> None:
    fake_pool = _FakePool()
    captured: dict[str, object] = {"events": []}

    async def fake_get_campaign_by_id_for_update(**kwargs):  # noqa: ANN001
        return _campaign_row(lifecycle_status="draft")

    async def fake_get_intent_membership_by_request_id(**kwargs):  # noqa: ANN001
        return None

    async def fake_get_intent_membership_by_campaign_intent(**kwargs):  # noqa: ANN001
        return None

    async def fake_get_intent_by_id_for_update(**kwargs):  # noqa: ANN001
        captured["intent_lookup"] = kwargs
        return {"communication_intent_id": kwargs["communication_intent_id"]}

    async def fake_create_intent_membership(**kwargs):  # noqa: ANN001
        captured["membership"] = kwargs
        return _membership_row(request_fingerprint=kwargs["request_fingerprint"])

    async def fake_append_campaign_event(**kwargs):  # noqa: ANN001
        captured["events"].append(kwargs)
        return {"event_id": str(uuid4()), **kwargs}

    monkeypatch.setattr(communication_campaign_service, "pool", fake_pool)
    monkeypatch.setattr(
        communication_campaign_service.campaign_repo,
        "get_campaign_by_id_for_update",
        fake_get_campaign_by_id_for_update,
    )
    monkeypatch.setattr(
        communication_campaign_service.campaign_repo,
        "get_intent_membership_by_request_id",
        fake_get_intent_membership_by_request_id,
    )
    monkeypatch.setattr(
        communication_campaign_service.campaign_repo,
        "get_intent_membership_by_campaign_intent",
        fake_get_intent_membership_by_campaign_intent,
    )
    monkeypatch.setattr(
        communication_campaign_service.intent_repo,
        "get_intent_by_id_for_update",
        fake_get_intent_by_id_for_update,
    )
    monkeypatch.setattr(
        communication_campaign_service.campaign_repo,
        "create_intent_membership",
        fake_create_intent_membership,
    )
    monkeypatch.setattr(
        communication_campaign_service.campaign_repo,
        "append_campaign_event",
        fake_append_campaign_event,
    )

    response = await communication_campaign_service.group_intent_in_campaign(
        CAMPAIGN_ID,
        CommunicationCampaignIntentLinkRequest(
            request_id="campaign-intent-link-request",
            communication_intent_id=INTENT_ID,
            orchestration_role="announcement",
            sequence_position=1,
            sequence_key="step-1",
            orchestration_metadata={"role": "campaign_grouping_only"},
            actor_subject_id=ACTOR_ID,
        ),
    )

    assert fake_pool.conn.commits == 1
    assert response.membership.communication_campaign_id == CAMPAIGN_ID
    assert response.membership.communication_intent_id == INTENT_ID
    assert response.membership.membership_status == "active"
    assert captured["intent_lookup"]["communication_intent_id"] == INTENT_ID
    assert captured["membership"]["communication_campaign_id"] == CAMPAIGN_ID
    assert captured["membership"]["communication_intent_id"] == INTENT_ID
    assert len(captured["events"]) == 1
    event = captured["events"][0]
    assert event["event_type"] == "campaign_intent_grouped"
    assert event["communication_intent_id"] == INTENT_ID
    assert event["audit_metadata"]["communication_intent_truth"] is False
    assert event["audit_metadata"]["recipient_resolution"] is False
    assert event["audit_metadata"]["delivery"] is False


async def test_group_intent_idempotent_replay_does_not_duplicate_membership(
    monkeypatch,
) -> None:
    fake_pool = _FakePool()
    captured = {"create_called": False, "intent_lookup_called": False}

    async def fake_get_campaign_by_id_for_update(**kwargs):  # noqa: ANN001
        return _campaign_row()

    async def fake_get_intent_membership_by_request_id(**kwargs):  # noqa: ANN001
        return None

    async def fake_get_intent_membership_by_campaign_intent(**kwargs):  # noqa: ANN001
        return _membership_row()

    async def fake_get_intent_by_id_for_update(**kwargs):  # noqa: ANN001
        captured["intent_lookup_called"] = True
        raise AssertionError("existing membership should not re-read Intent truth")

    async def fake_create_intent_membership(**kwargs):  # noqa: ANN001
        captured["create_called"] = True
        raise AssertionError("idempotent replay must not create another membership")

    monkeypatch.setattr(communication_campaign_service, "pool", fake_pool)
    monkeypatch.setattr(
        communication_campaign_service.campaign_repo,
        "get_campaign_by_id_for_update",
        fake_get_campaign_by_id_for_update,
    )
    monkeypatch.setattr(
        communication_campaign_service.campaign_repo,
        "get_intent_membership_by_request_id",
        fake_get_intent_membership_by_request_id,
    )
    monkeypatch.setattr(
        communication_campaign_service.campaign_repo,
        "get_intent_membership_by_campaign_intent",
        fake_get_intent_membership_by_campaign_intent,
    )
    monkeypatch.setattr(
        communication_campaign_service.intent_repo,
        "get_intent_by_id_for_update",
        fake_get_intent_by_id_for_update,
    )
    monkeypatch.setattr(
        communication_campaign_service.campaign_repo,
        "create_intent_membership",
        fake_create_intent_membership,
    )

    response = await communication_campaign_service.group_intent_in_campaign(
        CAMPAIGN_ID,
        CommunicationCampaignIntentLinkRequest(
            request_id="different-link-request",
            communication_intent_id=INTENT_ID,
            orchestration_role="announcement",
            sequence_position=1,
            sequence_key="step-1",
            actor_subject_id=ACTOR_ID,
        ),
    )

    assert response.membership.campaign_intent_membership_id == MEMBERSHIP_ID
    assert captured["create_called"] is False
    assert captured["intent_lookup_called"] is False


def test_campaign_capability_classification_has_no_route_delivery_or_provider() -> None:
    capabilities = (
        communication_campaign_service.communication_campaign_capability_classification()
    )
    ids = {capability.id for capability in capabilities}

    assert {
        "communication_campaign.identity_runtime",
        "communication_campaign.lifecycle_runtime",
        "communication_campaign.orchestration_runtime",
        "communication_campaign.scheduling_substrate",
    } <= ids
    assert all(capability.authority_phase == "CP.4" for capability in capabilities)
    assert all(capability.route_authority is False for capability in capabilities)
    assert all(capability.delivery_authority is False for capability in capabilities)
    assert all(
        capability.recipient_resolution_authority is False
        for capability in capabilities
    )
    assert all(capability.provider_authority is False for capability in capabilities)
    assert all(capability.frontend_authority is False for capability in capabilities)


def test_direct_intent_runtime_does_not_import_campaign() -> None:
    source_lines = inspect.getsource(communication_intent_service).splitlines()
    import_lines = "\n".join(
        line for line in source_lines if line.startswith(("import ", "from "))
    )

    assert "communication_campaign" not in import_lines


def test_cp4_modules_do_not_import_forbidden_future_runtime_owners() -> None:
    forbidden = (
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
            inspect.getsource(communication_campaign_service),
        )
    ).splitlines()
    import_lines = "\n".join(
        line for line in source_lines if line.startswith(("import ", "from "))
    )

    for forbidden_name in forbidden:
        assert forbidden_name not in import_lines


def test_cp4_baseline_slot_contains_only_campaign_orchestration() -> None:
    source = (
        Path(__file__).resolve().parents[2]
        / "backend/supabase/baseline_v2_slots"
        / "V2_0117_communication_campaign_foundation.sql"
    ).read_text(encoding="utf-8")

    assert "create table if not exists app.communication_campaigns" in source
    assert "create table if not exists app.communication_campaign_intents" in source
    assert "create table if not exists app.communication_campaign_events" in source
    assert "references app.communication_intents" in source
    assert "create table if not exists app.communication_recipient" not in source
    assert "create table if not exists app.communication_route" not in source
    assert "create table if not exists app.communication_delivery" not in source
    assert "create table if not exists app.communication_evidence" not in source
    assert "create table if not exists app.communication_history" not in source
    assert "create table if not exists app.communication_recovery" not in source
    assert "provider_id uuid" not in source
