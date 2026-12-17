from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

import pytest

from app.schemas.communication_routing import CommunicationChannelRoutingRequest
from app.services import communication_routing_service


pytestmark = pytest.mark.anyio("asyncio")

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


def _intent_row(*, priority_ref: str = "high") -> dict[str, object]:
    return {
        "communication_intent_id": INTENT_ID,
        "communication_campaign_id": CAMPAIGN_ID,
        "priority_ref": priority_ref,
        "policy_ref": "delivery_policy_ref.channel_delivery",
        "lifecycle_status": "created",
    }


def _campaign_row() -> dict[str, object]:
    return {
        "communication_campaign_id": CAMPAIGN_ID,
        "lifecycle_status": "draft",
    }


def _resolution_row() -> dict[str, object]:
    now = _now()
    return {
        "recipient_resolution_id": RESOLUTION_ID,
        "communication_intent_id": INTENT_ID,
        "communication_campaign_id": CAMPAIGN_ID,
        "source_kind": "explicit_users",
        "source_refs": {},
        "source_fingerprint": "a" * 64,
        "resolution_status": "current",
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


def _recipient_row(
    *,
    communication_recipient_id: str,
    subject_id: str,
    recipient_state: str = "active",
) -> dict[str, object]:
    now = _now()
    return {
        "communication_recipient_id": communication_recipient_id,
        "recipient_resolution_id": RESOLUTION_ID,
        "communication_intent_id": INTENT_ID,
        "subject_id": subject_id,
        "recipient_role": "learner",
        "recipient_state": recipient_state,
        "resolution_reason": "explicit_user",
        "exclusion_reason": None,
        "source_authority": "user_identity_authority",
        "evidence_refs": {},
        "source_snapshot": {},
        "created_at": now,
        "updated_at": now,
    }


def _preference_row() -> dict[str, object]:
    now = _now()
    return {
        "communication_preference_id": PREFERENCE_ID,
        "subject_id": USER_A,
        "preference_scope": "communication_category",
        "preference_key": "communication_category:teacher_message",
        "communication_category": "teacher_message",
        "channel_ref": None,
        "allowed_channels": ["push"],
        "disabled_channels": ["email"],
        "priority_overrides": {},
        "delivery_windows": [],
        "quiet_hours": [],
        "digest_participation": "inherit",
        "preference_status": "active",
        "policy_override_ref": None,
        "source_kind": "user_preference",
        "request_id": "preference-request",
        "request_fingerprint": "c" * 64,
        "preference_metadata": {"authority_phase": "CP.6"},
        "created_by_subject_id": ACTOR_ID,
        "updated_by_subject_id": ACTOR_ID,
        "revoked_at": None,
        "changed_at": None,
        "inherited_at": None,
        "overridden_at": None,
        "created_at": now,
        "updated_at": now,
    }


def _schedule_row(*, schedule_status: str = "due") -> dict[str, object]:
    now = _now()
    return {
        "communication_schedule_id": SCHEDULE_ID,
        "communication_intent_id": INTENT_ID,
        "communication_campaign_id": CAMPAIGN_ID,
        "recipient_resolution_id": RESOLUTION_ID,
        "schedule_kind": "immediate",
        "schedule_status": schedule_status,
        "due_at": now,
        "not_before_at": None,
        "not_after_at": None,
        "durable_available_until_at": None,
        "expires_at": None,
        "recurrence": {},
        "reminder_policy": {},
        "cadence_ref": {},
        "timing_refs": {},
        "request_id": "schedule-request",
        "request_fingerprint": "d" * 64,
        "schedule_metadata": {"authority_phase": "CP.6"},
        "created_by_subject_id": ACTOR_ID,
        "updated_by_subject_id": ACTOR_ID,
        "paused_at": None,
        "due_marked_at": now if schedule_status == "due" else None,
        "rescheduled_at": None,
        "cancelled_at": now if schedule_status == "cancelled" else None,
        "expired_at": now if schedule_status == "expired" else None,
        "completed_at": None,
        "created_at": now,
        "updated_at": now,
    }


def _routing_row(**kwargs) -> dict[str, object]:  # noqa: ANN003
    now = _now()
    return {
        "channel_routing_id": ROUTING_ID,
        "communication_intent_id": kwargs.get("communication_intent_id", INTENT_ID),
        "communication_campaign_id": kwargs.get("communication_campaign_id", CAMPAIGN_ID),
        "recipient_resolution_id": kwargs.get("recipient_resolution_id", RESOLUTION_ID),
        "communication_schedule_id": kwargs.get("communication_schedule_id", SCHEDULE_ID),
        "routing_status": kwargs.get("routing_status", "current"),
        "channel_policy_ref": kwargs.get("channel_policy_ref", "legacy_notification_policy"),
        "routing_strategy": kwargs.get("routing_strategy", "preference_aware"),
        "allowed_channel_count": kwargs.get("allowed_channel_count", 0),
        "blocked_channel_count": kwargs.get("blocked_channel_count", 0),
        "selected_decision_count": kwargs.get("selected_decision_count", 0),
        "request_id": kwargs.get("request_id", "route-request"),
        "request_fingerprint": kwargs.get("request_fingerprint", "e" * 64),
        "routing_metadata": kwargs.get("routing_metadata", {"authority_phase": "CP.7"}),
        "failure_code": kwargs.get("failure_code"),
        "failure_detail": kwargs.get("failure_detail"),
        "routed_by_subject_id": kwargs.get("routed_by_subject_id", ACTOR_ID),
        "routed_at": now,
        "stale_at": None,
        "failed_at": None,
        "superseded_at": None,
        "created_at": now,
        "updated_at": now,
    }


def _decision_row(decision: dict[str, object], index: int = 1) -> dict[str, object]:
    now = _now()
    return {
        "communication_route_decision_id": str(uuid4()),
        "channel_routing_id": ROUTING_ID,
        "communication_intent_id": INTENT_ID,
        "communication_recipient_id": decision["communication_recipient_id"],
        "subject_id": decision["subject_id"],
        "communication_preference_id": decision.get("communication_preference_id"),
        "communication_schedule_id": decision.get("communication_schedule_id"),
        "channel_ref": decision["channel_ref"],
        "decision_state": decision["decision_state"],
        "eligibility_state": decision["eligibility_state"],
        "preference_state": decision["preference_state"],
        "decision_reason": decision["decision_reason"],
        "fallback_rank": decision["fallback_rank"],
        "priority_rank": decision["priority_rank"],
        "eligible_for_delivery": decision["eligible_for_delivery"],
        "routing_evidence": decision["routing_evidence"],
        "created_at": now,
        "updated_at": now,
        "_index": index,
    }


async def _install_common_fakes(monkeypatch, captured, *, schedule_status: str = "due"):
    async def fake_get_intent_by_id_for_update(**kwargs):  # noqa: ANN001
        captured["intent_lookup"] = kwargs
        return _intent_row()

    async def fake_get_campaign_by_id_for_update(**kwargs):  # noqa: ANN001
        captured["campaign_lookup"] = kwargs
        return _campaign_row()

    async def fake_get_resolution_by_intent_for_update(**kwargs):  # noqa: ANN001
        captured["resolution_lookup"] = kwargs
        return _resolution_row()

    async def fake_get_schedule_by_intent_for_update(**kwargs):  # noqa: ANN001
        captured["schedule_lookup"] = kwargs
        return _schedule_row(schedule_status=schedule_status)

    async def fake_get_schedule_by_id_for_update(**kwargs):  # noqa: ANN001
        captured["schedule_lookup"] = kwargs
        return _schedule_row(schedule_status=schedule_status)

    async def fake_get_routing_by_intent_for_update(**kwargs):  # noqa: ANN001
        captured["routing_lookup"] = kwargs
        return None

    async def fake_get_event_by_request_id(**kwargs):  # noqa: ANN001
        captured["event_lookup"] = kwargs
        return None

    async def fake_list_recipients_for_resolution(**kwargs):  # noqa: ANN001
        captured["recipient_lookup"] = kwargs
        return [
            _recipient_row(communication_recipient_id=RECIPIENT_A, subject_id=USER_A),
            _recipient_row(communication_recipient_id=RECIPIENT_B, subject_id=USER_B),
        ]

    async def fake_list_active_preferences_for_subjects(**kwargs):  # noqa: ANN001
        captured["preference_lookup"] = kwargs
        return [_preference_row()]

    async def fake_upsert_routing(**kwargs):  # noqa: ANN001
        captured["upsert"] = kwargs
        return _routing_row(**kwargs)

    async def fake_replace_route_decisions(**kwargs):  # noqa: ANN001
        captured["replace"] = kwargs
        return [
            _decision_row(decision, index=index)
            for index, decision in enumerate(kwargs["decisions"], start=1)
        ]

    async def fake_append_routing_event(**kwargs):  # noqa: ANN001
        captured.setdefault("events", []).append(kwargs)
        return {"event_id": str(uuid4()), **kwargs}

    monkeypatch.setattr(
        communication_routing_service.intent_repo,
        "get_intent_by_id_for_update",
        fake_get_intent_by_id_for_update,
    )
    monkeypatch.setattr(
        communication_routing_service.campaign_repo,
        "get_campaign_by_id_for_update",
        fake_get_campaign_by_id_for_update,
    )
    monkeypatch.setattr(
        communication_routing_service.recipient_repo,
        "get_resolution_by_intent_for_update",
        fake_get_resolution_by_intent_for_update,
    )
    monkeypatch.setattr(
        communication_routing_service.scheduling_repo,
        "get_schedule_by_intent_for_update",
        fake_get_schedule_by_intent_for_update,
    )
    monkeypatch.setattr(
        communication_routing_service.scheduling_repo,
        "get_schedule_by_id_for_update",
        fake_get_schedule_by_id_for_update,
    )
    monkeypatch.setattr(
        communication_routing_service.routing_repo,
        "get_routing_by_intent_for_update",
        fake_get_routing_by_intent_for_update,
    )
    monkeypatch.setattr(
        communication_routing_service.routing_repo,
        "get_event_by_request_id",
        fake_get_event_by_request_id,
    )
    monkeypatch.setattr(
        communication_routing_service.recipient_repo,
        "list_recipients_for_resolution",
        fake_list_recipients_for_resolution,
    )
    monkeypatch.setattr(
        communication_routing_service.routing_repo,
        "list_active_preferences_for_subjects",
        fake_list_active_preferences_for_subjects,
    )
    monkeypatch.setattr(
        communication_routing_service.routing_repo,
        "upsert_routing",
        fake_upsert_routing,
    )
    monkeypatch.setattr(
        communication_routing_service.routing_repo,
        "replace_route_decisions",
        fake_replace_route_decisions,
    )
    monkeypatch.setattr(
        communication_routing_service.routing_repo,
        "append_routing_event",
        fake_append_routing_event,
    )


def test_routing_dto_rejects_downstream_delivery_payload() -> None:
    with pytest.raises(ValueError, match="downstream delivery truth"):
        CommunicationChannelRoutingRequest(
            request_id="route-request",
            communication_intent_id=INTENT_ID,
            routing_metadata={"delivery": {"id": str(uuid4())}},
        )


async def test_channel_routing_consumes_preferences_schedule_and_never_delivers(
    monkeypatch,
) -> None:
    captured: dict[str, object] = {"events": []}
    await _install_common_fakes(monkeypatch, captured)

    payload = CommunicationChannelRoutingRequest(
        request_id="route-request",
        communication_intent_id=INTENT_ID,
        communication_campaign_id=CAMPAIGN_ID,
        recipient_resolution_id=RESOLUTION_ID,
        communication_schedule_id=SCHEDULE_ID,
        channel_policy_ref="legacy_notification_policy",
        allowed_channels=("push", "email", "in_app"),
        preferred_channels=("push",),
        routed_by_subject_id=ACTOR_ID,
    )

    response = await communication_routing_service.route_communication_channels_in_transaction(
        payload,
        conn=_FakeConn(),
    )

    assert response.routing.channel_routing_id == ROUTING_ID
    assert response.routing.selected_decision_count == 5
    assert response.routing.allowed_channel_count == 5
    assert response.routing.blocked_channel_count == 1
    assert response.routing.routing_metadata["authority_phase"] == "CP.7"
    assert "delivery" not in response.routing.routing_metadata
    assert captured["upsert"]["selected_decision_count"] == 5
    assert captured["upsert"]["failure_code"] is None
    decisions = response.routing.decisions
    assert len(decisions) == 6
    user_a_email = next(
        decision
        for decision in decisions
        if decision.subject_id == USER_A and decision.channel_ref == "email"
    )
    assert user_a_email.decision_state == "suppressed"
    assert user_a_email.decision_reason == "preference_disabled"
    assert user_a_email.eligible_for_delivery is False
    user_a_push = next(
        decision
        for decision in decisions
        if decision.subject_id == USER_A and decision.channel_ref == "push"
    )
    assert user_a_push.decision_state == "selected"
    assert user_a_push.preference_state == "preferred"
    assert user_a_push.fallback_rank == 1
    assert user_a_push.priority_rank == 2
    assert user_a_push.routing_evidence["provider_authority"] is False
    assert "delivery" not in user_a_push.routing_evidence
    assert captured["events"][0]["event_type"] == "routing_completed"
    assert captured["events"][0]["audit_metadata"]["delivery_authority"] is False


async def test_channel_routing_delays_selected_channels_when_schedule_not_due(
    monkeypatch,
) -> None:
    captured: dict[str, object] = {"events": []}
    await _install_common_fakes(monkeypatch, captured, schedule_status="scheduled")

    payload = CommunicationChannelRoutingRequest(
        request_id="route-request",
        communication_intent_id=INTENT_ID,
        channel_policy_ref="legacy_notification_policy",
        allowed_channels=("push",),
        routed_by_subject_id=ACTOR_ID,
    )

    response = await communication_routing_service.route_communication_channels_in_transaction(
        payload,
        conn=_FakeConn(),
    )

    assert response.routing.routing_status == "current"
    assert response.routing.selected_decision_count == 0
    assert response.routing.allowed_channel_count == 2
    assert all(decision.decision_state == "delayed" for decision in response.routing.decisions)
    assert all(
        decision.eligible_for_delivery is False for decision in response.routing.decisions
    )


async def test_channel_routing_is_idempotent_for_same_request(monkeypatch) -> None:
    captured: dict[str, object] = {"replace_called": False}
    fingerprint_holder: dict[str, str] = {}

    async def fake_get_intent_by_id_for_update(**kwargs):  # noqa: ANN001
        return _intent_row()

    async def fake_get_resolution_by_intent_for_update(**kwargs):  # noqa: ANN001
        return _resolution_row()

    async def fake_get_schedule_by_intent_for_update(**kwargs):  # noqa: ANN001
        return _schedule_row()

    async def fake_get_routing_by_intent_for_update(**kwargs):  # noqa: ANN001
        return _routing_row(request_fingerprint=fingerprint_holder["fingerprint"])

    async def fake_get_event_by_request_id(**kwargs):  # noqa: ANN001
        return {
            "event_id": str(uuid4()),
            "request_fingerprint": fingerprint_holder["fingerprint"],
        }

    async def fake_list_route_decisions_for_routing(**kwargs):  # noqa: ANN001
        return [
            _decision_row(
                {
                    "communication_recipient_id": RECIPIENT_A,
                    "subject_id": USER_A,
                    "communication_preference_id": None,
                    "communication_schedule_id": SCHEDULE_ID,
                    "channel_ref": "push",
                    "decision_state": "selected",
                    "eligibility_state": "eligible",
                    "preference_state": "neutral",
                    "decision_reason": "channel_selected",
                    "fallback_rank": 1,
                    "priority_rank": 2,
                    "eligible_for_delivery": True,
                    "routing_evidence": {"authority_phase": "CP.7"},
                }
            )
        ]

    async def fake_replace_route_decisions(**kwargs):  # noqa: ANN001
        captured["replace_called"] = True
        return []

    payload = CommunicationChannelRoutingRequest(
        request_id="route-request",
        communication_intent_id=INTENT_ID,
        channel_policy_ref="legacy_notification_policy",
        allowed_channels=("push",),
    )
    fingerprint_holder["fingerprint"] = (
        communication_routing_service._request_fingerprint(payload)  # noqa: SLF001
    )

    monkeypatch.setattr(
        communication_routing_service.intent_repo,
        "get_intent_by_id_for_update",
        fake_get_intent_by_id_for_update,
    )
    monkeypatch.setattr(
        communication_routing_service.recipient_repo,
        "get_resolution_by_intent_for_update",
        fake_get_resolution_by_intent_for_update,
    )
    monkeypatch.setattr(
        communication_routing_service.scheduling_repo,
        "get_schedule_by_intent_for_update",
        fake_get_schedule_by_intent_for_update,
    )
    monkeypatch.setattr(
        communication_routing_service.routing_repo,
        "get_routing_by_intent_for_update",
        fake_get_routing_by_intent_for_update,
    )
    monkeypatch.setattr(
        communication_routing_service.routing_repo,
        "get_event_by_request_id",
        fake_get_event_by_request_id,
    )
    monkeypatch.setattr(
        communication_routing_service.routing_repo,
        "list_route_decisions_for_routing",
        fake_list_route_decisions_for_routing,
    )
    monkeypatch.setattr(
        communication_routing_service.routing_repo,
        "replace_route_decisions",
        fake_replace_route_decisions,
    )

    response = await communication_routing_service.route_communication_channels_in_transaction(
        payload,
        conn=_FakeConn(),
    )

    assert response.routing.channel_routing_id == ROUTING_ID
    assert response.routing.decisions[0].channel_ref == "push"
    assert captured["replace_called"] is False


def test_channel_routing_capability_classification() -> None:
    capabilities = (
        communication_routing_service.read_communication_channel_routing_capabilities()
    )
    assert capabilities.authority_phase == "CP.7"
    assert capabilities.canonical_channel_routing_foundation is True
    assert capabilities.routing_decisions_output is True
    assert capabilities.delivery is False
    assert capabilities.delivery_evidence is False
    assert capabilities.provider_authority is False
    assert capabilities.frontend_authority is False
