from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timezone
from typing import Mapping

from ..operational_confidence.capabilities import (
    OPERATIONAL_CONFIDENCE_CAPABILITY_FORBIDDEN,
    OperationalConfidenceCapabilityDecision,
    classify_operational_confidence_capability,
)
from ..operational_confidence.dtos import (
    CANONICAL_OPERATIONAL_CONFIDENCE_DOMAIN_DEFINITIONS,
    CANONICAL_OPERATIONAL_CONFIDENCE_DOMAIN_REGISTRY,
    OperationalConfidenceCompositionRequest,
    OperationalConfidenceDomainDefinition,
    OperationalConfidenceEntry,
    OperationalConfidenceOwners,
    compose_confidence_state_from_request,
    normalize_operational_confidence_metadata,
)
from ..operational_confidence.lifecycle import (
    validate_operational_confidence_transition,
)
from ..repositories.operational_confidence import (
    InMemoryOperationalConfidenceRepository,
    OperationalConfidenceAuditEvent,
    OperationalConfidenceRecord,
    OperationalConfidenceRepository,
    new_operational_confidence_audit_event,
    new_operational_confidence_record,
)

DEFAULT_OPERATIONAL_CONFIDENCE_ACTOR = "pr9_operational_confidence"


class OperationalConfidenceError(RuntimeError):
    pass


class OperationalConfidenceBlockedError(OperationalConfidenceError):
    pass


class OperationalConfidenceRecordNotFoundError(OperationalConfidenceError):
    pass


class OperationalConfidenceTransitionError(OperationalConfidenceError):
    pass


class OperationalConfidenceService:

    def __init__(
        self,
        *,
        repository: OperationalConfidenceRepository | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.repository = repository or InMemoryOperationalConfidenceRepository()
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    def declare_operational_confidence(
        self,
        request: OperationalConfidenceCompositionRequest,
        *,
        owners: OperationalConfidenceOwners | None = None,
        actor: str = DEFAULT_OPERATIONAL_CONFIDENCE_ACTOR,
    ) -> OperationalConfidenceRecord:
        now = self._now()
        confidence_state = compose_confidence_state_from_request(request)
        entry = OperationalConfidenceEntry(
            operational_confidence_id=request.operational_confidence_id,
            confidence_domain_id=request.confidence_domain_id,
            confidence_state=confidence_state,
            acceptance_trace_ref=request.acceptance_trace_ref,
            acceptance_evidence_ref=request.acceptance_evidence_ref,
            acceptance_evidence_status=request.acceptance_evidence_status,
            operational_observation_ref=request.operational_observation_ref,
            operational_observation_status=request.operational_observation_status,
            resource_observation_ref=request.resource_observation_ref,
            resource_observation_status=request.resource_observation_status,
            continuity_validation_ref=request.continuity_validation_ref,
            continuity_status=request.continuity_status,
            recovery_validation_ref=request.recovery_validation_ref,
            recovery_status=request.recovery_status,
            validation_scenario_id=request.validation_scenario_id,
            validation_scenario_status=request.validation_scenario_status,
            session_class_id=request.session_class_id,
            long_session_status=request.long_session_status,
            lifecycle_state="declared",
            composition_marker=request.composition_marker,
            owners=owners or default_operational_confidence_owners(),
            created_at=now,
            updated_at=now,
            composed_at=None,
            metadata=request.metadata,
        )
        record = self.repository.create_record(new_operational_confidence_record(entry))
        self._append_audit(
            record,
            event_type="operational_confidence_declared",
            actor=actor,
            metadata={
                "composed_state": record.entry.confidence_state,
                "acceptance_evidence_status": (
                    record.entry.acceptance_evidence_status
                ),
                "continuity_status": record.entry.continuity_status,
                "recovery_status": record.entry.recovery_status,
                "manual_authoring_boundary": "not_accepted",
                "runtime_mutation_boundary": "not_performed",
                "diagnosis_boundary": "not_performed",
                "performance_scoring_boundary": "not_performed",
                "release_readiness_boundary": "not_projected",
            },
        )
        return record

    def register_operational_confidence(
        self,
        operational_confidence_id: str,
        *,
        actor: str = DEFAULT_OPERATIONAL_CONFIDENCE_ACTOR,
    ) -> OperationalConfidenceRecord:
        return self._transition(
            self._get_record(operational_confidence_id),
            "registered",
            actor=actor,
            event_type="operational_confidence_registered",
            metadata={"operational_confidence_registry_only": True},
        )

    def prepare_admission(
        self,
        operational_confidence_id: str,
        *,
        actor: str = DEFAULT_OPERATIONAL_CONFIDENCE_ACTOR,
    ) -> OperationalConfidenceRecord:
        return self._transition(
            self._get_record(operational_confidence_id),
            "admission_ready",
            actor=actor,
            event_type="operational_confidence_admission_ready",
            metadata={"operational_confidence_admission_only": True},
        )

    def admit_operational_confidence(
        self,
        operational_confidence_id: str,
        *,
        actor: str = DEFAULT_OPERATIONAL_CONFIDENCE_ACTOR,
    ) -> OperationalConfidenceRecord:
        record = self._get_record(operational_confidence_id)
        if record.lifecycle_state == "declared":
            record = self.register_operational_confidence(
                operational_confidence_id,
                actor=actor,
            )
        if record.lifecycle_state == "registered":
            record = self.prepare_admission(operational_confidence_id, actor=actor)
        return self._transition(
            record,
            "admitted",
            actor=actor,
            event_type="operational_confidence_admitted",
            metadata={
                "confidence_domain": record.entry.confidence_domain_id,
                "composition_policy": "evidence_derived_only",
                "manual_authoring_boundary": "not_accepted",
                "runtime_mutation_boundary": "not_performed",
                "diagnosis_boundary": "not_performed",
                "release_readiness_boundary": "not_projected",
            },
        )

    def compose_operational_confidence(
        self,
        operational_confidence_id: str,
        *,
        composed_at: datetime | None = None,
        actor: str = DEFAULT_OPERATIONAL_CONFIDENCE_ACTOR,
    ) -> OperationalConfidenceRecord:
        record = self._get_record(operational_confidence_id)
        if record.lifecycle_state == "declared":
            record = self.register_operational_confidence(
                operational_confidence_id,
                actor=actor,
            )
        if record.lifecycle_state == "registered":
            record = self.prepare_admission(operational_confidence_id, actor=actor)
        if record.lifecycle_state == "admission_ready":
            record = self.admit_operational_confidence(
                operational_confidence_id,
                actor=actor,
            )
        timestamp = self._normalize_composed_at(composed_at)
        updated_entry = replace(
            record.entry,
            lifecycle_state="composed",
            composed_at=timestamp,
            updated_at=self._now(),
            metadata=record.entry.metadata,
        )
        updated_record = record.with_entry(updated_entry)
        try:
            validate_operational_confidence_transition(
                record.lifecycle_state,
                "composed",
            )
        except ValueError as exc:
            raise OperationalConfidenceTransitionError(str(exc)) from exc
        self.repository.update_record(updated_record)
        self._append_audit(
            updated_record,
            event_type="operational_confidence_composed",
            actor=actor,
            metadata={
                "composed_state": updated_record.entry.confidence_state,
                "composition_marker": updated_record.entry.composition_marker,
                "composed_at": updated_record.entry.composed_at.isoformat(),
                "manual_authoring_boundary": "not_accepted",
                "benchmark_only_boundary": "not_accepted",
                "anecdotal_boundary": "not_accepted",
                "diagnosis_boundary": "not_performed",
                "release_readiness_boundary": "not_projected",
            },
        )
        return updated_record

    def declare_and_compose_operational_confidence(
        self,
        request: OperationalConfidenceCompositionRequest,
        *,
        actor: str = DEFAULT_OPERATIONAL_CONFIDENCE_ACTOR,
    ) -> OperationalConfidenceRecord:
        record = self.declare_operational_confidence(request, actor=actor)
        return self.compose_operational_confidence(
            record.operational_confidence_id,
            composed_at=request.composed_at,
            actor=actor,
        )

    def list_domains(self) -> tuple[OperationalConfidenceDomainDefinition, ...]:
        return CANONICAL_OPERATIONAL_CONFIDENCE_DOMAIN_DEFINITIONS

    def definition_for(
        self,
        confidence_domain_id: str,
    ) -> OperationalConfidenceDomainDefinition:
        normalized = str(confidence_domain_id or "").strip().lower()
        try:
            return CANONICAL_OPERATIONAL_CONFIDENCE_DOMAIN_REGISTRY[normalized]
        except KeyError as exc:
            raise OperationalConfidenceRecordNotFoundError(
                "operational confidence domain definition not found"
            ) from exc

    def get_operational_confidence(
        self,
        operational_confidence_id: str,
    ) -> OperationalConfidenceRecord:
        return self._get_record(operational_confidence_id)

    def list_operational_confidence_history(
        self,
    ) -> tuple[OperationalConfidenceRecord, ...]:
        return self.repository.list_records()

    def list_by_domain(
        self,
        confidence_domain_id: str,
    ) -> tuple[OperationalConfidenceRecord, ...]:
        normalized = str(confidence_domain_id or "").strip().lower()
        return tuple(
            record
            for record in self.repository.list_records()
            if record.entry.confidence_domain_id == normalized
        )

    def check_capability(
        self,
        capability: str,
    ) -> OperationalConfidenceCapabilityDecision:
        decision = classify_operational_confidence_capability(capability)
        if decision.decision == OPERATIONAL_CONFIDENCE_CAPABILITY_FORBIDDEN:
            raise OperationalConfidenceBlockedError(decision.reason_code)
        return decision

    def list_audit_events(
        self,
        operational_confidence_id: str | None = None,
    ) -> tuple[OperationalConfidenceAuditEvent, ...]:
        return self.repository.list_audit_events(operational_confidence_id)

    def _transition(
        self,
        record: OperationalConfidenceRecord,
        target_state: str,
        *,
        actor: str,
        event_type: str,
        metadata: Mapping[str, object],
    ) -> OperationalConfidenceRecord:
        try:
            validate_operational_confidence_transition(
                record.lifecycle_state,
                target_state,
            )
        except ValueError as exc:
            raise OperationalConfidenceTransitionError(str(exc)) from exc
        updated_entry = replace(
            record.entry,
            lifecycle_state=target_state,
            updated_at=self._now(),
            metadata=record.entry.metadata,
        )
        updated_record = record.with_entry(updated_entry)
        self.repository.update_record(updated_record)
        self._append_audit(
            updated_record,
            event_type=event_type,
            actor=actor,
            metadata=metadata,
        )
        return updated_record

    def _append_audit(
        self,
        record: OperationalConfidenceRecord,
        *,
        event_type: str,
        actor: str,
        metadata: Mapping[str, object],
    ) -> OperationalConfidenceAuditEvent:
        event = new_operational_confidence_audit_event(
            operational_confidence_id=record.operational_confidence_id,
            event_type=event_type,
            lifecycle_state=record.lifecycle_state,
            actor=actor,
            metadata=normalize_operational_confidence_metadata(metadata),
            now=self._now(),
        )
        return self.repository.append_audit_event(event)

    def _get_record(
        self,
        operational_confidence_id: str,
    ) -> OperationalConfidenceRecord:
        normalized = str(operational_confidence_id or "").strip().lower()
        record = self.repository.get_record(normalized)
        if record is None:
            raise OperationalConfidenceRecordNotFoundError(
                "operational confidence record not found"
            )
        return record

    def _now(self) -> datetime:
        value = self._clock()
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    def _normalize_composed_at(self, value: datetime | None) -> datetime:
        if value is None:
            return self._now()
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


def default_operational_confidence_owners() -> OperationalConfidenceOwners:
    return OperationalConfidenceOwners(
        confidence_owner="PR9.8 Operational Confidence Composition",
        authority_owner="PR.9 Performance & Long Session Validation Authority",
        lifecycle_owner="PR9.8 Operational Confidence Composition",
        registry_owner="PR9.8 Operational Confidence Composition",
        admission_owner="PR9.8 Operational Confidence Composition",
        composition_owner="PR9.8 Operational Confidence Composition",
        metadata_owner="PR9.8 Operational Confidence Composition",
        audit_owner="PR9.8 Operational Confidence Composition",
        persistence_owner="PR9.8 Operational Confidence Composition",
        history_owner="PR9.8 Operational Confidence Composition",
        acceptance_evidence_owner_ref="Acceptance Evidence",
        operational_observation_owner_ref="PR9.4 Operational Observation Runtime",
        resource_observation_owner_ref="PR9.5 Resource Observation",
        continuity_validation_owner_ref="PR9.6 Continuity Validation",
        recovery_validation_owner_ref="PR9.7 Recovery Validation",
        release_readiness_owner_ref="PR9.9 Release Readiness Projection",
    )


__all__ = [
    "DEFAULT_OPERATIONAL_CONFIDENCE_ACTOR",
    "OperationalConfidenceBlockedError",
    "OperationalConfidenceError",
    "OperationalConfidenceRecordNotFoundError",
    "OperationalConfidenceService",
    "OperationalConfidenceTransitionError",
    "default_operational_confidence_owners",
]
