from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime

from ..schemas.communication_operational_summary import (
    COMMUNICATION_PROJECTION_AUTHORITY,
    COMMUNICATION_RECOVERY_AUTHORITY,
    COMMUNICATION_RETRY_AUTHORITY,
    CommunicationOperationalSummaryDelegatedActionReference,
    CommunicationOperationalSummaryEnvelope,
    CommunicationOperationalSummaryFreshness,
    CommunicationOperationalSummaryMeaning,
    CommunicationOperationalSummaryProjectionReference,
    CommunicationOperationalSummarySourceReference,
)
from ..schemas.communication_projection import (
    CommunicationProjectionSurfaceRef,
    CommunicationProjectionSummary,
)
from . import communication_projection_service


AUTHORITY_PHASE = "COMM-SPH.1"
AUTHORITY_OWNER = "communication_authority"

_RISK_STATES = {
    "delivery_rejected",
    "expired",
    "not_delivered",
    "provider_handoff_adapter_inactive",
    "provider_handoff_blocked",
    "provider_handoff_deferred",
    "provider_handoff_unsupported",
    "provider_rejected",
}


def _dedupe_strings(values: Iterable[str | None]) -> tuple[str, ...]:
    return tuple(sorted({value for value in values if value}))


def _produced_at(
    projections: tuple[CommunicationProjectionSummary, ...],
    produced_at: datetime | None,
) -> datetime:
    if produced_at is not None:
        return produced_at
    if projections:
        return max(projection.projected_at for projection in projections)
    return datetime.now(UTC)


def _freshness_for(
    projections: tuple[CommunicationProjectionSummary, ...],
) -> CommunicationOperationalSummaryFreshness:
    if not projections:
        return "absent"
    lifecycle_states = {
        projection.projection_lifecycle_state for projection in projections
    }
    visibility_states = {projection.visibility_state for projection in projections}
    if "invalid" in lifecycle_states:
        return "conflicting"
    if lifecycle_states <= {"unavailable"} or visibility_states <= {"unavailable"}:
        return "unavailable"
    if "stale" in lifecycle_states:
        return "stale"
    if "hidden" in lifecycle_states or "hidden" in visibility_states:
        return "degraded"
    if any(projection.communication_recovery_id for projection in projections):
        return "recovering"
    return "fresh"


def _availability_for(
    freshness: CommunicationOperationalSummaryFreshness,
) -> str:
    if freshness == "absent":
        return "absent"
    if freshness in {"unavailable", "conflicting"}:
        return "unavailable"
    if freshness in {"stale", "degraded", "recovering", "unknown"}:
        return "degraded"
    return "available"


def _lifecycle_for(
    freshness: CommunicationOperationalSummaryFreshness,
) -> str:
    if freshness in {
        "absent",
        "unavailable",
        "stale",
        "degraded",
        "conflicting",
        "recovering",
    }:
        return freshness
    return "accepted"


def _relevance_for(
    freshness: CommunicationOperationalSummaryFreshness,
    projections: tuple[CommunicationProjectionSummary, ...],
) -> str:
    if freshness == "absent":
        return "none"
    if freshness in {"unavailable", "conflicting"}:
        return "blocked"
    if any(
        projection.presentation_state in {"actionable", "waiting"}
        or projection.source_evidence_state in _RISK_STATES
        or projection.communication_recovery_id is not None
        for projection in projections
    ):
        return "high"
    return "normal"


def _summary_meaning(
    freshness: CommunicationOperationalSummaryFreshness,
    projections: tuple[CommunicationProjectionSummary, ...],
) -> str:
    if freshness == "absent":
        return (
            "Communication has no accepted Operational Summary Envelope available "
            "for TOS consumption."
        )
    if freshness == "unavailable":
        return (
            "Communication has accepted projection meaning, but the envelope is "
            "not currently available for trusted composition."
        )
    if freshness == "conflicting":
        return (
            "Communication projection meaning is conflicting and must remain with "
            "Communication Authority for resolution."
        )
    if freshness == "recovering":
        return (
            "Communication has accepted meaning with source-owned recovery "
            "context available."
        )
    if any(projection.source_evidence_state in _RISK_STATES for projection in projections):
        return (
            "Communication has accepted meaning with delivery or reach risk that "
            "may require teacher awareness."
        )
    return "Communication has accepted teacher-facing meaning for TOS composition."


def _orientation(
    freshness: CommunicationOperationalSummaryFreshness,
    projections: tuple[CommunicationProjectionSummary, ...],
) -> tuple[str, ...]:
    if not projections:
        return (
            "No accepted Communication envelope is currently available.",
            "Absence is not proof that Communication has no meaningful work.",
        )
    orientation = [
        "Communication meaning is available through accepted projections.",
        "Source truth remains with Communication Source Authorities.",
    ]
    if freshness in {"stale", "degraded", "recovering", "conflicting", "unavailable"}:
        orientation.append(
            "Freshness, degradation, recovery, or conflict must remain visible to TOS."
        )
    return tuple(orientation)


def _source_projection_references(
    projections: tuple[CommunicationProjectionSummary, ...],
) -> tuple[CommunicationOperationalSummaryProjectionReference, ...]:
    return tuple(
        CommunicationOperationalSummaryProjectionReference(
            communication_projection_id=projection.communication_projection_id,
            surface_ref=projection.surface_ref,
            projection_context_ref=projection.projection_context_ref,
            accepted_at=projection.projected_at,
        )
        for projection in projections
    )


def _source_references(
    projections: tuple[CommunicationProjectionSummary, ...],
) -> tuple[CommunicationOperationalSummarySourceReference, ...]:
    refs: dict[tuple[str, str, str], CommunicationOperationalSummarySourceReference] = {}

    def add(authority: str, reference_type: str, reference_id: str | None) -> None:
        if reference_id is None:
            return
        key = (authority, reference_type, reference_id)
        refs[key] = CommunicationOperationalSummarySourceReference(
            source_authority=authority,
            source_reference_type=reference_type,
            source_reference_id=reference_id,
        )

    for projection in projections:
        add(
            COMMUNICATION_PROJECTION_AUTHORITY,
            "communication_projection",
            projection.communication_projection_id,
        )
        add(
            "backend_communication_intent_authority",
            "communication_intent",
            projection.communication_intent_id,
        )
        add(
            "backend_communication_campaign_authority",
            "communication_campaign",
            projection.communication_campaign_id,
        )
        add(
            "backend_delivery_evidence_authority",
            "communication_delivery_evidence",
            projection.communication_delivery_evidence_id,
        )
        add(
            "backend_communication_history_authority",
            "communication_history",
            projection.communication_history_id,
        )
        add(
            COMMUNICATION_RETRY_AUTHORITY,
            "communication_retry",
            projection.communication_retry_id,
        )
        add(
            COMMUNICATION_RECOVERY_AUTHORITY,
            "communication_recovery",
            projection.communication_recovery_id,
        )
        add(
            COMMUNICATION_RECOVERY_AUTHORITY,
            "communication_recovery_action",
            projection.communication_recovery_action_id,
        )
    return tuple(refs[key] for key in sorted(refs))


def _meaning(
    freshness: CommunicationOperationalSummaryFreshness,
    projections: tuple[CommunicationProjectionSummary, ...],
) -> tuple[CommunicationOperationalSummaryMeaning, ...]:
    if not projections:
        return ()

    projection_ids = tuple(
        projection.communication_projection_id for projection in projections
    )
    items: list[CommunicationOperationalSummaryMeaning] = [
        CommunicationOperationalSummaryMeaning(
            meaning_id="communication_health",
            kind="communication_health",
            source_authority=COMMUNICATION_PROJECTION_AUTHORITY,
            teacher_meaning="Communication has accepted projection health meaning.",
            reason="Accepted Communication projections are available for envelope production.",
            source_reference_ids=projection_ids,
        ),
        CommunicationOperationalSummaryMeaning(
            meaning_id="relationship_continuity",
            kind="relationship_continuity",
            source_authority="backend_communication_history_authority",
            teacher_meaning="Communication history preserves relationship continuity.",
            reason="Accepted projections reference Communication History Authority.",
            source_reference_ids=tuple(
                projection.communication_history_id for projection in projections
            ),
        ),
    ]

    actionable_projection_ids = tuple(
        projection.communication_projection_id
        for projection in projections
        if projection.presentation_state in {"actionable", "waiting"}
    )
    if actionable_projection_ids:
        items.append(
            CommunicationOperationalSummaryMeaning(
                meaning_id="meaningful_learner_attention",
                kind="meaningful_learner_attention",
                source_authority=COMMUNICATION_PROJECTION_AUTHORITY,
                teacher_meaning=(
                    "Communication has accepted learner-attention meaning that "
                    "may support teacher awareness."
                ),
                reason="One or more accepted Communication projections are actionable or waiting.",
                source_reference_ids=actionable_projection_ids,
            )
        )

    risk_projection_ids = tuple(
        projection.communication_projection_id
        for projection in projections
        if projection.source_evidence_state in _RISK_STATES
    )
    if risk_projection_ids:
        items.append(
            CommunicationOperationalSummaryMeaning(
                meaning_id="communication_risk",
                kind="communication_risk",
                source_authority="backend_delivery_evidence_authority",
                teacher_meaning=(
                    "Communication has source-owned delivery or reach risk meaning."
                ),
                reason="Accepted projections preserve delivery evidence states that indicate risk.",
                source_reference_ids=risk_projection_ids,
            )
        )

    if freshness in {"stale", "degraded", "recovering", "conflicting"}:
        items.append(
            CommunicationOperationalSummaryMeaning(
                meaning_id="safe_wait",
                kind="safe_wait",
                source_authority=COMMUNICATION_PROJECTION_AUTHORITY,
                teacher_meaning=(
                    "Some Communication meaning may need to stay quiet until "
                    "source freshness or recovery is trustworthy."
                ),
                reason="Envelope freshness is not fully fresh.",
                source_reference_ids=projection_ids,
            )
        )

    return tuple(items)


def _delegated_action_references(
    projections: tuple[CommunicationProjectionSummary, ...],
) -> tuple[CommunicationOperationalSummaryDelegatedActionReference, ...]:
    refs: dict[str, CommunicationOperationalSummaryDelegatedActionReference] = {}
    for projection in projections:
        if projection.communication_retry_id is not None:
            refs[f"communication_retry:{projection.communication_retry_id}"] = (
                CommunicationOperationalSummaryDelegatedActionReference(
                    action_ref=f"communication_retry:{projection.communication_retry_id}",
                    target_source_authority=COMMUNICATION_RETRY_AUTHORITY,
                    teacher_intent="preserve_communication_retry_context",
                    availability="recovering",
                    reason=(
                        "Retry context is source-owned and may be delegated only "
                        "to Communication Retry Authority."
                    ),
                    source_reference_ids=(projection.communication_retry_id,),
                )
            )
        if projection.communication_recovery_action_id is not None:
            availability = (
                "available"
                if projection.recovery_action_state == "planned"
                else "blocked"
            )
            refs[
                f"communication_recovery_action:{projection.communication_recovery_action_id}"
            ] = CommunicationOperationalSummaryDelegatedActionReference(
                action_ref=(
                    "communication_recovery_action:"
                    f"{projection.communication_recovery_action_id}"
                ),
                target_source_authority=COMMUNICATION_RECOVERY_AUTHORITY,
                teacher_intent="preserve_communication_recovery_context",
                availability=availability,
                reason=(
                    "Recovery action context is source-owned and may be "
                    "delegated only to Communication Recovery Authority."
                ),
                source_reference_ids=(projection.communication_recovery_action_id,),
            )
    return tuple(refs[key] for key in sorted(refs))


def _trust_limits(
    freshness: CommunicationOperationalSummaryFreshness,
    projections: tuple[CommunicationProjectionSummary, ...],
) -> tuple[str, ...]:
    if not projections:
        return (
            "Communication Summary absence is not proof that Communication source work is absent.",
            "TOS must not replace the absent envelope by reading raw Communication projections.",
        )
    limits = [
        "Envelope meaning is limited to accepted Communication projection meaning.",
        "The envelope does not expose raw Communication projections or source rows.",
        "TOS must not use this envelope to infer Primary Teacher Outcome or Teacher Capability.",
    ]
    if freshness in {"stale", "degraded", "unavailable", "conflicting", "recovering"}:
        limits.append(
            "TOS must preserve the envelope freshness and degradation state during composition."
        )
    return tuple(limits)


def produce_communication_operational_summary_envelope(
    projections: Iterable[CommunicationProjectionSummary],
    *,
    produced_at: datetime | None = None,
) -> CommunicationOperationalSummaryEnvelope:
    accepted_projections = tuple(projections)
    freshness = _freshness_for(accepted_projections)
    source_references = _source_references(accepted_projections)
    delegated_actions = _delegated_action_references(accepted_projections)
    source_authorities = _dedupe_strings(
        (
            COMMUNICATION_PROJECTION_AUTHORITY,
            *(reference.source_authority for reference in source_references),
            *(
                action.target_source_authority
                for action in delegated_actions
            ),
        )
    )
    return CommunicationOperationalSummaryEnvelope(
        freshness=freshness,
        availability=_availability_for(freshness),
        lifecycle=_lifecycle_for(freshness),
        accepted_teacher_relevance=_relevance_for(freshness, accepted_projections),
        summary_meaning=_summary_meaning(freshness, accepted_projections),
        accepted_teacher_orientation=_orientation(freshness, accepted_projections),
        source_authorities=source_authorities,
        source_references=source_references,
        source_projection_references=_source_projection_references(
            accepted_projections
        ),
        meaning=_meaning(freshness, accepted_projections),
        delegated_action_references=delegated_actions,
        trust_limits=_trust_limits(freshness, accepted_projections),
        produced_at=_produced_at(accepted_projections, produced_at),
    )


async def produce_communication_operational_summary_envelope_for_surface(
    *,
    surface_ref: CommunicationProjectionSurfaceRef,
    projection_context_ref: str | None = None,
    limit: int = 100,
    produced_at: datetime | None = None,
) -> CommunicationOperationalSummaryEnvelope:
    projection_response = (
        await communication_projection_service.list_communication_projections_for_surface(
            surface_ref=surface_ref,
            projection_context_ref=projection_context_ref,
            limit=limit,
        )
    )
    return produce_communication_operational_summary_envelope(
        projection_response.projections,
        produced_at=produced_at,
    )


def read_communication_operational_summary_capabilities() -> dict[str, object]:
    return {
        "authority_phase": AUTHORITY_PHASE,
        "authority_owner": AUTHORITY_OWNER,
        "operational_space": "communication",
        "canonical_operational_summary_envelope": True,
        "source_authorities_own_truth": True,
        "communication_authority_owns_envelope": True,
        "tos_owns_summary_composition_only": True,
        "consumes_accepted_communication_projections": True,
        "raw_projection_exposure": False,
        "raw_database_rows": False,
        "frontend_inference": False,
        "dashboard_behavior": False,
        "primary_teacher_outcome": False,
        "teacher_capability": False,
        "summary_composition": False,
        "command_execution": False,
    }


__all__ = [
    "AUTHORITY_OWNER",
    "AUTHORITY_PHASE",
    "produce_communication_operational_summary_envelope",
    "produce_communication_operational_summary_envelope_for_surface",
    "read_communication_operational_summary_capabilities",
]
