from __future__ import annotations

from datetime import datetime, timezone
import inspect

import pytest
from pydantic import ValidationError

from app.schemas.communication_operational_summary import (
    COMMUNICATION_OPERATIONAL_SUMMARY_ENVELOPE_ID,
    CommunicationOperationalSummaryEnvelope,
)
from app.schemas.communication_projection import (
    CommunicationProjectionListResponse,
    CommunicationProjectionSummary,
)
from app.services import communication_operational_summary_service


pytestmark = pytest.mark.anyio("asyncio")

PROJECTION_ID = "07070707-0707-0707-0707-070707070707"
SECOND_PROJECTION_ID = "08080808-0808-0808-0808-080808080808"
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


def _now() -> datetime:
    return datetime(2026, 7, 10, 12, 0, tzinfo=timezone.utc)


def _projection(**overrides: object) -> CommunicationProjectionSummary:
    values = {
        "communication_projection_id": PROJECTION_ID,
        "communication_intent_id": INTENT_ID,
        "communication_campaign_id": CAMPAIGN_ID,
        "communication_delivery_id": DELIVERY_ID,
        "communication_delivery_request_id": DELIVERY_REQUEST_ID,
        "communication_delivery_evidence_id": EVIDENCE_ID,
        "communication_history_id": HISTORY_ID,
        "communication_retry_id": None,
        "communication_recovery_id": None,
        "communication_recovery_action_id": None,
        "communication_recipient_id": RECIPIENT_ID,
        "subject_id": SUBJECT_ID,
        "channel_ref": "push",
        "surface_ref": "home",
        "projection_context_ref": "home.primary",
        "projection_sequence": 1,
        "intent_projection_sequence": 1,
        "surface_projection_sequence": 1,
        "projection_lifecycle_state": "fresh",
        "visibility_state": "visible",
        "presentation_state": "informational",
        "projection_reason": "communication.projection",
        "source_history_event_state": "delivered",
        "source_evidence_state": "delivered",
        "retry_lifecycle_state": None,
        "recovery_lifecycle_state": None,
        "recovery_action_state": None,
        "correlation_ref": "delivery-correlation-1",
        "projection_metadata": {
            "authority_phase": "CP.13",
            "projection_composition": True,
        },
        "request_id": "projection-request",
        "request_fingerprint": "0" * 64,
        "projected_by_subject_id": ACTOR_ID,
        "projected_at": _now(),
        "created_at": _now(),
    } | overrides
    return CommunicationProjectionSummary(**values)


def test_envelope_preserves_communication_summary_ownership() -> None:
    envelope = (
        communication_operational_summary_service.produce_communication_operational_summary_envelope(
            (
                _projection(
                    presentation_state="actionable",
                    source_evidence_state="not_delivered",
                    communication_retry_id=RETRY_ID,
                    retry_lifecycle_state="scheduled",
                    communication_recovery_id=RECOVERY_ID,
                    communication_recovery_action_id=RECOVERY_ACTION_ID,
                    recovery_lifecycle_state="planned",
                    recovery_action_state="planned",
                ),
            ),
            produced_at=_now(),
        )
    )

    assert envelope.envelope_id == COMMUNICATION_OPERATIONAL_SUMMARY_ENVELOPE_ID
    assert envelope.operational_space == "communication"
    assert envelope.envelope_owner == "communication_authority"
    assert envelope.summary_owner == "communication_authority"
    assert envelope.freshness == "recovering"
    assert envelope.availability == "degraded"
    assert envelope.accepted_teacher_relevance == "high"
    assert "backend_communication_projection_authority" in envelope.source_authorities
    assert "backend_delivery_evidence_authority" in envelope.source_authorities
    assert {
        action.target_source_authority
        for action in envelope.delegated_action_references
    } == {
        "backend_communication_recovery_authority",
        "backend_communication_retry_authority",
    }


def test_envelope_exposes_references_not_raw_projection_payload() -> None:
    envelope = (
        communication_operational_summary_service.produce_communication_operational_summary_envelope(
            (_projection(),),
            produced_at=_now(),
        )
    )

    dumped = envelope.model_dump(mode="json")
    rendered = repr(dumped)

    assert dumped["source_projection_references"] == [
        {
            "communication_projection_id": PROJECTION_ID,
            "source_authority": "backend_communication_projection_authority",
            "surface_ref": "home",
            "projection_context_ref": "home.primary",
            "accepted_at": "2026-07-10T12:00:00Z",
        }
    ]
    assert "projection_metadata" not in rendered
    assert "communication_delivery_request_id" not in rendered
    assert "channel_ref" not in rendered
    assert "subject_id" not in rendered
    assert "primary_teacher_outcome" not in rendered
    assert "teacher_capability" not in rendered
    assert "summary_composition" not in rendered


def test_absent_envelope_preserves_absence_without_claiming_empty_work() -> None:
    envelope = (
        communication_operational_summary_service.produce_communication_operational_summary_envelope(
            (),
            produced_at=_now(),
        )
    )

    assert envelope.freshness == "absent"
    assert envelope.availability == "absent"
    assert envelope.lifecycle == "absent"
    assert envelope.accepted_teacher_relevance == "none"
    assert envelope.meaning == ()
    assert envelope.source_projection_references == ()
    assert any(
        "not proof that Communication source work is absent" in limit
        for limit in envelope.trust_limits
    )


def test_degraded_and_conflicting_projection_states_remain_visible() -> None:
    stale_envelope = (
        communication_operational_summary_service.produce_communication_operational_summary_envelope(
            (_projection(projection_lifecycle_state="stale"),),
            produced_at=_now(),
        )
    )
    conflicting_envelope = (
        communication_operational_summary_service.produce_communication_operational_summary_envelope(
            (
                _projection(
                    communication_projection_id=SECOND_PROJECTION_ID,
                    projection_lifecycle_state="invalid",
                ),
            ),
            produced_at=_now(),
        )
    )

    assert stale_envelope.freshness == "stale"
    assert stale_envelope.availability == "degraded"
    assert any(item.kind == "safe_wait" for item in stale_envelope.meaning)
    assert conflicting_envelope.freshness == "conflicting"
    assert conflicting_envelope.availability == "unavailable"
    assert conflicting_envelope.accepted_teacher_relevance == "blocked"


def test_schema_rejects_tos_owned_or_unaccepted_envelope_content() -> None:
    with pytest.raises(ValidationError):
        CommunicationOperationalSummaryEnvelope(
            freshness="fresh",
            availability="available",
            lifecycle="accepted",
            accepted_teacher_relevance="normal",
            summary_meaning="Invalid owner.",
            produced_at=_now(),
            summary_owner="teacher_operating_system",
        )

    with pytest.raises(ValidationError):
        CommunicationOperationalSummaryEnvelope(
            freshness="fresh",
            availability="available",
            lifecycle="accepted",
            accepted_teacher_relevance="normal",
            summary_meaning="No unaccepted authority.",
            produced_at=_now(),
            source_authorities=("teacher_operating_system",),
        )

    with pytest.raises(ValidationError):
        CommunicationOperationalSummaryEnvelope(
            freshness="fresh",
            availability="available",
            lifecycle="accepted",
            accepted_teacher_relevance="normal",
            summary_meaning="No extra TOS fields.",
            produced_at=_now(),
            primary_teacher_outcome="guide_learner_forward",
        )


async def test_surface_producer_consumes_projection_service_boundary(monkeypatch) -> None:
    captured: dict[str, object] = {}

    async def fake_list(**kwargs):  # noqa: ANN001
        captured.update(kwargs)
        return CommunicationProjectionListResponse(
            projections=(
                _projection(
                    communication_projection_id=SECOND_PROJECTION_ID,
                    surface_ref="in_app",
                    projection_context_ref="teacher_classroom.classroom-1",
                ),
            )
        )

    monkeypatch.setattr(
        communication_operational_summary_service.communication_projection_service,
        "list_communication_projections_for_surface",
        fake_list,
    )

    envelope = await (
        communication_operational_summary_service.produce_communication_operational_summary_envelope_for_surface(
            surface_ref="in_app",
            projection_context_ref="teacher_classroom.classroom-1",
            limit=25,
            produced_at=_now(),
        )
    )

    assert captured == {
        "surface_ref": "in_app",
        "projection_context_ref": "teacher_classroom.classroom-1",
        "limit": 25,
    }
    assert envelope.source_projection_references[0].communication_projection_id == (
        SECOND_PROJECTION_ID
    )
    assert envelope.source_projection_references[0].surface_ref == "in_app"


def test_envelope_service_does_not_import_forbidden_consumers_or_raw_storage() -> None:
    source = inspect.getsource(communication_operational_summary_service)
    import_lines = "\n".join(
        line for line in source.splitlines() if line.startswith(("import ", "from "))
    )

    assert "projection_repo" not in source
    assert "repositories" not in import_lines
    assert "teacher_operating_system" not in import_lines
    assert "frontend" not in import_lines
    assert "provider" not in import_lines
    assert "routes" not in import_lines


def test_capability_classification_preserves_constitutional_boundaries() -> None:
    capabilities = (
        communication_operational_summary_service.read_communication_operational_summary_capabilities()
    )

    assert capabilities["authority_phase"] == "COMM-SPH.1"
    assert capabilities["authority_owner"] == "communication_authority"
    assert capabilities["canonical_operational_summary_envelope"] is True
    assert capabilities["source_authorities_own_truth"] is True
    assert capabilities["communication_authority_owns_envelope"] is True
    assert capabilities["tos_owns_summary_composition_only"] is True
    assert capabilities["raw_projection_exposure"] is False
    assert capabilities["frontend_inference"] is False
    assert capabilities["dashboard_behavior"] is False
    assert capabilities["primary_teacher_outcome"] is False
    assert capabilities["teacher_capability"] is False
