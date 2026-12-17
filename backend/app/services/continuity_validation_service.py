from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timezone
from typing import Mapping

from ..continuity_validation.capabilities import (
    CONTINUITY_VALIDATION_CAPABILITY_FORBIDDEN,
    ContinuityValidationCapabilityDecision,
    classify_continuity_validation_capability,
)
from ..continuity_validation.dtos import (
    CANONICAL_CONTINUITY_VALIDATION_DOMAIN_DEFINITIONS,
    CANONICAL_CONTINUITY_VALIDATION_DOMAIN_REGISTRY,
    ContinuityValidationDomainDefinition,
    ContinuityValidationEntry,
    ContinuityValidationOwners,
    ContinuityValidationRequest,
    normalize_continuity_validation_metadata,
)
from ..continuity_validation.lifecycle import (
    validate_continuity_validation_transition,
)
from ..repositories.continuity_validation import (
    ContinuityValidationAuditEvent,
    ContinuityValidationRecord,
    ContinuityValidationRepository,
    InMemoryContinuityValidationRepository,
    new_continuity_validation_audit_event,
    new_continuity_validation_record,
)

DEFAULT_CONTINUITY_VALIDATION_ACTOR = "pr9_continuity_validation"


class ContinuityValidationError(RuntimeError):
    pass


class ContinuityValidationBlockedError(ContinuityValidationError):
    pass


class ContinuityValidationRecordNotFoundError(ContinuityValidationError):
    pass


class ContinuityValidationTransitionError(ContinuityValidationError):
    pass


class ContinuityValidationService:

    def __init__(
        self,
        *,
        repository: ContinuityValidationRepository | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.repository = repository or InMemoryContinuityValidationRepository()
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    def declare_continuity_validation(
        self,
        request: ContinuityValidationRequest,
        *,
        owners: ContinuityValidationOwners | None = None,
        actor: str = DEFAULT_CONTINUITY_VALIDATION_ACTOR,
    ) -> ContinuityValidationRecord:
        now = self._now()
        entry = ContinuityValidationEntry(
            continuity_validation_id=request.continuity_validation_id,
            continuity_domain_id=request.continuity_domain_id,
            operational_observation_id=request.operational_observation_id,
            operational_domain_id=request.operational_domain_id,
            resource_observation_id=request.resource_observation_id,
            resource_domain_id=request.resource_domain_id,
            acceptance_trace_ref=request.acceptance_trace_ref,
            lifecycle_state="declared",
            continuity_marker=request.continuity_marker,
            continuity_status=request.continuity_status,
            validated_at=None,
            owners=owners or default_continuity_validation_owners(),
            created_at=now,
            updated_at=now,
            metadata=request.metadata,
        )
        record = self.repository.create_record(new_continuity_validation_record(entry))
        self._append_audit(
            record,
            event_type="continuity_validation_declared",
            actor=actor,
            metadata={
                "continuity_domain": record.entry.continuity_domain_id,
                "continuity_status": record.entry.continuity_status,
                "operational_observation_id": (
                    record.entry.operational_observation_id
                ),
                "resource_observation_id": record.entry.resource_observation_id,
                "runtime_mutation_boundary": "not_performed",
                "recovery_validation_boundary": "not_performed",
                "diagnosis_boundary": "not_performed",
                "performance_scoring_boundary": "not_performed",
                "operational_confidence_boundary": "not_composed",
                "release_readiness_boundary": "not_projected",
            },
        )
        return record

    def register_continuity_validation(
        self,
        continuity_validation_id: str,
        *,
        actor: str = DEFAULT_CONTINUITY_VALIDATION_ACTOR,
    ) -> ContinuityValidationRecord:
        return self._transition(
            self._get_record(continuity_validation_id),
            "registered",
            actor=actor,
            event_type="continuity_validation_registered",
            metadata={"continuity_validation_registry_only": True},
        )

    def prepare_admission(
        self,
        continuity_validation_id: str,
        *,
        actor: str = DEFAULT_CONTINUITY_VALIDATION_ACTOR,
    ) -> ContinuityValidationRecord:
        return self._transition(
            self._get_record(continuity_validation_id),
            "admission_ready",
            actor=actor,
            event_type="continuity_validation_admission_ready",
            metadata={"continuity_validation_admission_only": True},
        )

    def admit_continuity_validation(
        self,
        continuity_validation_id: str,
        *,
        actor: str = DEFAULT_CONTINUITY_VALIDATION_ACTOR,
    ) -> ContinuityValidationRecord:
        record = self._get_record(continuity_validation_id)
        if record.lifecycle_state == "declared":
            record = self.register_continuity_validation(
                continuity_validation_id,
                actor=actor,
            )
        if record.lifecycle_state == "registered":
            record = self.prepare_admission(continuity_validation_id, actor=actor)
        return self._transition(
            record,
            "admitted",
            actor=actor,
            event_type="continuity_validation_admitted",
            metadata={
                "continuity_domain": record.entry.continuity_domain_id,
                "validation_policy": "passive_only",
                "runtime_mutation_boundary": "not_performed",
                "diagnosis_boundary": "not_performed",
                "performance_scoring_boundary": "not_performed",
                "operational_confidence_boundary": "not_composed",
            },
        )

    def record_continuity_validation(
        self,
        continuity_validation_id: str,
        *,
        validated_at: datetime | None = None,
        actor: str = DEFAULT_CONTINUITY_VALIDATION_ACTOR,
    ) -> ContinuityValidationRecord:
        record = self._get_record(continuity_validation_id)
        if record.lifecycle_state == "declared":
            record = self.register_continuity_validation(
                continuity_validation_id,
                actor=actor,
            )
        if record.lifecycle_state == "registered":
            record = self.prepare_admission(continuity_validation_id, actor=actor)
        if record.lifecycle_state == "admission_ready":
            record = self.admit_continuity_validation(
                continuity_validation_id,
                actor=actor,
            )
        timestamp = self._normalize_validated_at(validated_at)
        updated_entry = replace(
            record.entry,
            lifecycle_state="validated",
            validated_at=timestamp,
            updated_at=self._now(),
            metadata=record.entry.metadata,
        )
        updated_record = record.with_entry(updated_entry)
        try:
            validate_continuity_validation_transition(
                record.lifecycle_state,
                "validated",
            )
        except ValueError as exc:
            raise ContinuityValidationTransitionError(str(exc)) from exc
        self.repository.update_record(updated_record)
        self._append_audit(
            updated_record,
            event_type="continuity_validation_recorded",
            actor=actor,
            metadata={
                "continuity_domain": updated_record.entry.continuity_domain_id,
                "continuity_marker": updated_record.entry.continuity_marker,
                "continuity_status": updated_record.entry.continuity_status,
                "validated_at": updated_record.entry.validated_at.isoformat(),
                "recovery_validation_boundary": "not_performed",
                "diagnosis_boundary": "not_performed",
                "performance_scoring_boundary": "not_performed",
                "operational_confidence_boundary": "not_composed",
            },
        )
        return updated_record

    def declare_and_record_continuity_validation(
        self,
        request: ContinuityValidationRequest,
        *,
        actor: str = DEFAULT_CONTINUITY_VALIDATION_ACTOR,
    ) -> ContinuityValidationRecord:
        record = self.declare_continuity_validation(request, actor=actor)
        return self.record_continuity_validation(
            record.continuity_validation_id,
            validated_at=request.validated_at,
            actor=actor,
        )

    def list_domains(self) -> tuple[ContinuityValidationDomainDefinition, ...]:
        return CANONICAL_CONTINUITY_VALIDATION_DOMAIN_DEFINITIONS

    def definition_for(
        self,
        continuity_domain_id: str,
    ) -> ContinuityValidationDomainDefinition:
        normalized = str(continuity_domain_id or "").strip().lower()
        try:
            return CANONICAL_CONTINUITY_VALIDATION_DOMAIN_REGISTRY[normalized]
        except KeyError as exc:
            raise ContinuityValidationRecordNotFoundError(
                "continuity validation domain definition not found"
            ) from exc

    def get_continuity_validation(
        self,
        continuity_validation_id: str,
    ) -> ContinuityValidationRecord:
        return self._get_record(continuity_validation_id)

    def list_continuity_validations(self) -> tuple[ContinuityValidationRecord, ...]:
        return self.repository.list_records()

    def list_by_domain(
        self,
        continuity_domain_id: str,
    ) -> tuple[ContinuityValidationRecord, ...]:
        normalized = str(continuity_domain_id or "").strip().lower()
        return tuple(
            record
            for record in self.repository.list_records()
            if record.entry.continuity_domain_id == normalized
        )

    def check_capability(
        self,
        capability: str,
    ) -> ContinuityValidationCapabilityDecision:
        decision = classify_continuity_validation_capability(capability)
        if decision.decision == CONTINUITY_VALIDATION_CAPABILITY_FORBIDDEN:
            raise ContinuityValidationBlockedError(decision.reason_code)
        return decision

    def list_audit_events(
        self,
        continuity_validation_id: str | None = None,
    ) -> tuple[ContinuityValidationAuditEvent, ...]:
        return self.repository.list_audit_events(continuity_validation_id)

    def _transition(
        self,
        record: ContinuityValidationRecord,
        target_state: str,
        *,
        actor: str,
        event_type: str,
        metadata: Mapping[str, object],
    ) -> ContinuityValidationRecord:
        try:
            validate_continuity_validation_transition(
                record.lifecycle_state,
                target_state,
            )
        except ValueError as exc:
            raise ContinuityValidationTransitionError(str(exc)) from exc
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
        record: ContinuityValidationRecord,
        *,
        event_type: str,
        actor: str,
        metadata: Mapping[str, object],
    ) -> ContinuityValidationAuditEvent:
        event = new_continuity_validation_audit_event(
            continuity_validation_id=record.continuity_validation_id,
            event_type=event_type,
            lifecycle_state=record.lifecycle_state,
            actor=actor,
            metadata=normalize_continuity_validation_metadata(metadata),
            now=self._now(),
        )
        return self.repository.append_audit_event(event)

    def _get_record(
        self,
        continuity_validation_id: str,
    ) -> ContinuityValidationRecord:
        normalized = str(continuity_validation_id or "").strip().lower()
        record = self.repository.get_record(normalized)
        if record is None:
            raise ContinuityValidationRecordNotFoundError(
                "continuity validation record not found"
            )
        return record

    def _now(self) -> datetime:
        value = self._clock()
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    def _normalize_validated_at(self, value: datetime | None) -> datetime:
        if value is None:
            return self._now()
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


def default_continuity_validation_owners() -> ContinuityValidationOwners:
    return ContinuityValidationOwners(
        validation_owner="PR9.6 Continuity Validation",
        authority_owner="PR.9 Performance & Long Session Validation Authority",
        lifecycle_owner="PR9.6 Continuity Validation",
        registry_owner="PR9.6 Continuity Validation",
        admission_owner="PR9.6 Continuity Validation",
        timestamp_owner="PR9.6 Continuity Validation",
        metadata_owner="PR9.6 Continuity Validation",
        audit_owner="PR9.6 Continuity Validation",
        persistence_owner="PR9.6 Continuity Validation",
        operational_observation_owner_ref="PR9.4 Operational Observation Runtime",
        resource_observation_owner_ref="PR9.5 Resource Observation",
        acceptance_runtime_owner_ref="Acceptance Runtime",
        acceptance_evidence_owner_ref="Acceptance Evidence",
        recovery_validation_owner_ref="PR9.7 Recovery Validation",
        operational_confidence_owner_ref="PR9.8 Operational Confidence Composition",
    )


__all__ = [
    "DEFAULT_CONTINUITY_VALIDATION_ACTOR",
    "ContinuityValidationBlockedError",
    "ContinuityValidationError",
    "ContinuityValidationRecordNotFoundError",
    "ContinuityValidationService",
    "ContinuityValidationTransitionError",
    "default_continuity_validation_owners",
]
