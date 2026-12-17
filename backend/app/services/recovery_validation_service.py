from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timezone
from typing import Mapping

from ..repositories.recovery_validation import (
    InMemoryRecoveryValidationRepository,
    RecoveryValidationAuditEvent,
    RecoveryValidationRecord,
    RecoveryValidationRepository,
    new_recovery_validation_audit_event,
    new_recovery_validation_record,
)
from ..recovery_validation.capabilities import (
    RECOVERY_VALIDATION_CAPABILITY_FORBIDDEN,
    RecoveryValidationCapabilityDecision,
    classify_recovery_validation_capability,
)
from ..recovery_validation.dtos import (
    CANONICAL_RECOVERY_VALIDATION_DOMAIN_DEFINITIONS,
    CANONICAL_RECOVERY_VALIDATION_DOMAIN_REGISTRY,
    RecoveryValidationDomainDefinition,
    RecoveryValidationEntry,
    RecoveryValidationOwners,
    RecoveryValidationRequest,
    normalize_recovery_validation_metadata,
)
from ..recovery_validation.lifecycle import (
    validate_recovery_validation_transition,
)

DEFAULT_RECOVERY_VALIDATION_ACTOR = "pr9_recovery_validation"


class RecoveryValidationError(RuntimeError):
    pass


class RecoveryValidationBlockedError(RecoveryValidationError):
    pass


class RecoveryValidationRecordNotFoundError(RecoveryValidationError):
    pass


class RecoveryValidationTransitionError(RecoveryValidationError):
    pass


class RecoveryValidationService:

    def __init__(
        self,
        *,
        repository: RecoveryValidationRepository | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.repository = repository or InMemoryRecoveryValidationRepository()
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    def declare_recovery_validation(
        self,
        request: RecoveryValidationRequest,
        *,
        owners: RecoveryValidationOwners | None = None,
        actor: str = DEFAULT_RECOVERY_VALIDATION_ACTOR,
    ) -> RecoveryValidationRecord:
        now = self._now()
        entry = RecoveryValidationEntry(
            recovery_validation_id=request.recovery_validation_id,
            recovery_domain_id=request.recovery_domain_id,
            continuity_validation_id=request.continuity_validation_id,
            continuity_domain_id=request.continuity_domain_id,
            operational_observation_id=request.operational_observation_id,
            operational_domain_id=request.operational_domain_id,
            resource_observation_id=request.resource_observation_id,
            resource_domain_id=request.resource_domain_id,
            acceptance_trace_ref=request.acceptance_trace_ref,
            lifecycle_state="declared",
            recovery_marker=request.recovery_marker,
            recovery_status=request.recovery_status,
            validated_at=None,
            owners=owners or default_recovery_validation_owners(),
            created_at=now,
            updated_at=now,
            metadata=request.metadata,
        )
        record = self.repository.create_record(new_recovery_validation_record(entry))
        self._append_audit(
            record,
            event_type="recovery_validation_declared",
            actor=actor,
            metadata={
                "recovery_domain": record.entry.recovery_domain_id,
                "recovery_status": record.entry.recovery_status,
                "continuity_validation_id": record.entry.continuity_validation_id,
                "operational_observation_id": (
                    record.entry.operational_observation_id
                ),
                "resource_observation_id": record.entry.resource_observation_id,
                "runtime_mutation_boundary": "not_performed",
                "diagnosis_boundary": "not_performed",
                "performance_scoring_boundary": "not_performed",
                "performance_repair_boundary": "not_performed",
                "operational_confidence_boundary": "not_composed",
                "release_readiness_boundary": "not_projected",
            },
        )
        return record

    def register_recovery_validation(
        self,
        recovery_validation_id: str,
        *,
        actor: str = DEFAULT_RECOVERY_VALIDATION_ACTOR,
    ) -> RecoveryValidationRecord:
        return self._transition(
            self._get_record(recovery_validation_id),
            "registered",
            actor=actor,
            event_type="recovery_validation_registered",
            metadata={"recovery_validation_registry_only": True},
        )

    def prepare_admission(
        self,
        recovery_validation_id: str,
        *,
        actor: str = DEFAULT_RECOVERY_VALIDATION_ACTOR,
    ) -> RecoveryValidationRecord:
        return self._transition(
            self._get_record(recovery_validation_id),
            "admission_ready",
            actor=actor,
            event_type="recovery_validation_admission_ready",
            metadata={"recovery_validation_admission_only": True},
        )

    def admit_recovery_validation(
        self,
        recovery_validation_id: str,
        *,
        actor: str = DEFAULT_RECOVERY_VALIDATION_ACTOR,
    ) -> RecoveryValidationRecord:
        record = self._get_record(recovery_validation_id)
        if record.lifecycle_state == "declared":
            record = self.register_recovery_validation(
                recovery_validation_id,
                actor=actor,
            )
        if record.lifecycle_state == "registered":
            record = self.prepare_admission(recovery_validation_id, actor=actor)
        return self._transition(
            record,
            "admitted",
            actor=actor,
            event_type="recovery_validation_admitted",
            metadata={
                "recovery_domain": record.entry.recovery_domain_id,
                "validation_policy": "passive_only",
                "runtime_mutation_boundary": "not_performed",
                "diagnosis_boundary": "not_performed",
                "performance_scoring_boundary": "not_performed",
                "operational_confidence_boundary": "not_composed",
            },
        )

    def record_recovery_validation(
        self,
        recovery_validation_id: str,
        *,
        validated_at: datetime | None = None,
        actor: str = DEFAULT_RECOVERY_VALIDATION_ACTOR,
    ) -> RecoveryValidationRecord:
        record = self._get_record(recovery_validation_id)
        if record.lifecycle_state == "declared":
            record = self.register_recovery_validation(
                recovery_validation_id,
                actor=actor,
            )
        if record.lifecycle_state == "registered":
            record = self.prepare_admission(recovery_validation_id, actor=actor)
        if record.lifecycle_state == "admission_ready":
            record = self.admit_recovery_validation(
                recovery_validation_id,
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
            validate_recovery_validation_transition(
                record.lifecycle_state,
                "validated",
            )
        except ValueError as exc:
            raise RecoveryValidationTransitionError(str(exc)) from exc
        self.repository.update_record(updated_record)
        self._append_audit(
            updated_record,
            event_type="recovery_validation_recorded",
            actor=actor,
            metadata={
                "recovery_domain": updated_record.entry.recovery_domain_id,
                "recovery_marker": updated_record.entry.recovery_marker,
                "recovery_status": updated_record.entry.recovery_status,
                "validated_at": updated_record.entry.validated_at.isoformat(),
                "diagnosis_boundary": "not_performed",
                "performance_scoring_boundary": "not_performed",
                "performance_repair_boundary": "not_performed",
                "operational_confidence_boundary": "not_composed",
            },
        )
        return updated_record

    def declare_and_record_recovery_validation(
        self,
        request: RecoveryValidationRequest,
        *,
        actor: str = DEFAULT_RECOVERY_VALIDATION_ACTOR,
    ) -> RecoveryValidationRecord:
        record = self.declare_recovery_validation(request, actor=actor)
        return self.record_recovery_validation(
            record.recovery_validation_id,
            validated_at=request.validated_at,
            actor=actor,
        )

    def list_domains(self) -> tuple[RecoveryValidationDomainDefinition, ...]:
        return CANONICAL_RECOVERY_VALIDATION_DOMAIN_DEFINITIONS

    def definition_for(
        self,
        recovery_domain_id: str,
    ) -> RecoveryValidationDomainDefinition:
        normalized = str(recovery_domain_id or "").strip().lower()
        try:
            return CANONICAL_RECOVERY_VALIDATION_DOMAIN_REGISTRY[normalized]
        except KeyError as exc:
            raise RecoveryValidationRecordNotFoundError(
                "recovery validation domain definition not found"
            ) from exc

    def get_recovery_validation(
        self,
        recovery_validation_id: str,
    ) -> RecoveryValidationRecord:
        return self._get_record(recovery_validation_id)

    def list_recovery_validations(self) -> tuple[RecoveryValidationRecord, ...]:
        return self.repository.list_records()

    def list_by_domain(
        self,
        recovery_domain_id: str,
    ) -> tuple[RecoveryValidationRecord, ...]:
        normalized = str(recovery_domain_id or "").strip().lower()
        return tuple(
            record
            for record in self.repository.list_records()
            if record.entry.recovery_domain_id == normalized
        )

    def check_capability(
        self,
        capability: str,
    ) -> RecoveryValidationCapabilityDecision:
        decision = classify_recovery_validation_capability(capability)
        if decision.decision == RECOVERY_VALIDATION_CAPABILITY_FORBIDDEN:
            raise RecoveryValidationBlockedError(decision.reason_code)
        return decision

    def list_audit_events(
        self,
        recovery_validation_id: str | None = None,
    ) -> tuple[RecoveryValidationAuditEvent, ...]:
        return self.repository.list_audit_events(recovery_validation_id)

    def _transition(
        self,
        record: RecoveryValidationRecord,
        target_state: str,
        *,
        actor: str,
        event_type: str,
        metadata: Mapping[str, object],
    ) -> RecoveryValidationRecord:
        try:
            validate_recovery_validation_transition(
                record.lifecycle_state,
                target_state,
            )
        except ValueError as exc:
            raise RecoveryValidationTransitionError(str(exc)) from exc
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
        record: RecoveryValidationRecord,
        *,
        event_type: str,
        actor: str,
        metadata: Mapping[str, object],
    ) -> RecoveryValidationAuditEvent:
        event = new_recovery_validation_audit_event(
            recovery_validation_id=record.recovery_validation_id,
            event_type=event_type,
            lifecycle_state=record.lifecycle_state,
            actor=actor,
            metadata=normalize_recovery_validation_metadata(metadata),
            now=self._now(),
        )
        return self.repository.append_audit_event(event)

    def _get_record(
        self,
        recovery_validation_id: str,
    ) -> RecoveryValidationRecord:
        normalized = str(recovery_validation_id or "").strip().lower()
        record = self.repository.get_record(normalized)
        if record is None:
            raise RecoveryValidationRecordNotFoundError(
                "recovery validation record not found"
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


def default_recovery_validation_owners() -> RecoveryValidationOwners:
    return RecoveryValidationOwners(
        validation_owner="PR9.7 Recovery Validation",
        authority_owner="PR.9 Performance & Long Session Validation Authority",
        lifecycle_owner="PR9.7 Recovery Validation",
        registry_owner="PR9.7 Recovery Validation",
        admission_owner="PR9.7 Recovery Validation",
        timestamp_owner="PR9.7 Recovery Validation",
        metadata_owner="PR9.7 Recovery Validation",
        audit_owner="PR9.7 Recovery Validation",
        persistence_owner="PR9.7 Recovery Validation",
        operational_observation_owner_ref="PR9.4 Operational Observation Runtime",
        resource_observation_owner_ref="PR9.5 Resource Observation",
        continuity_validation_owner_ref="PR9.6 Continuity Validation",
        acceptance_runtime_owner_ref="Acceptance Runtime",
        acceptance_evidence_owner_ref="Acceptance Evidence",
        operational_confidence_owner_ref="PR9.8 Operational Confidence Composition",
    )


__all__ = [
    "DEFAULT_RECOVERY_VALIDATION_ACTOR",
    "RecoveryValidationBlockedError",
    "RecoveryValidationError",
    "RecoveryValidationRecordNotFoundError",
    "RecoveryValidationService",
    "RecoveryValidationTransitionError",
    "default_recovery_validation_owners",
]
