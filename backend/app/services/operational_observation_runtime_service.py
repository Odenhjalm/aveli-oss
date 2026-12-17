from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timezone
from typing import Mapping

from ..operational_observation_runtime.capabilities import (
    OPERATIONAL_OBSERVATION_CAPABILITY_FORBIDDEN,
    OperationalObservationCapabilityDecision,
    classify_operational_observation_capability,
)
from ..operational_observation_runtime.dtos import (
    CANONICAL_OPERATIONAL_OBSERVATION_DOMAIN_DEFINITIONS,
    CANONICAL_OPERATIONAL_OBSERVATION_DOMAIN_REGISTRY,
    OperationalObservationDomainDefinition,
    OperationalObservationEntry,
    OperationalObservationOwners,
    OperationalObservationRequest,
    normalize_operational_observation_metadata,
)
from ..operational_observation_runtime.lifecycle import (
    validate_operational_observation_transition,
)
from ..repositories.operational_observation_runtime import (
    InMemoryOperationalObservationRepository,
    OperationalObservationAuditEvent,
    OperationalObservationRecord,
    OperationalObservationRepository,
    new_operational_observation_audit_event,
    new_operational_observation_record,
)

DEFAULT_OPERATIONAL_OBSERVATION_ACTOR = "pr9_operational_observation_runtime"


class OperationalObservationError(RuntimeError):
    pass


class OperationalObservationBlockedError(OperationalObservationError):
    pass


class OperationalObservationRecordNotFoundError(OperationalObservationError):
    pass


class OperationalObservationTransitionError(OperationalObservationError):
    pass


class OperationalObservationRuntimeService:

    def __init__(
        self,
        *,
        repository: OperationalObservationRepository | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.repository = repository or InMemoryOperationalObservationRepository()
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    def declare_observation(
        self,
        request: OperationalObservationRequest,
        *,
        owners: OperationalObservationOwners | None = None,
        actor: str = DEFAULT_OPERATIONAL_OBSERVATION_ACTOR,
    ) -> OperationalObservationRecord:
        now = self._now()
        entry = OperationalObservationEntry(
            observation_id=request.observation_id,
            observation_domain_id=request.observation_domain_id,
            session_class_id=request.session_class_id,
            scenario_id=request.scenario_id,
            acceptance_trace_ref=request.acceptance_trace_ref,
            lifecycle_state="declared",
            observed_marker=request.observed_marker,
            observed_at=None,
            owners=owners or default_operational_observation_owners(),
            created_at=now,
            updated_at=now,
            metadata=request.metadata,
        )
        record = self.repository.create_record(
            new_operational_observation_record(entry)
        )
        self._append_audit(
            record,
            event_type="operational_observation_declared",
            actor=actor,
            metadata={
                "observation_domain": record.entry.observation_domain_id,
                "scenario_id": record.entry.scenario_id,
                "session_class_id": record.entry.session_class_id,
                "runtime_mutation_boundary": "not_performed",
                "resource_observation_boundary": "not_performed",
                "continuity_validation_boundary": "not_performed",
                "recovery_validation_boundary": "not_performed",
                "diagnosis_boundary": "not_performed",
                "operational_confidence_boundary": "not_composed",
                "release_readiness_boundary": "not_projected",
            },
        )
        return record

    def register_observation(
        self,
        observation_id: str,
        *,
        actor: str = DEFAULT_OPERATIONAL_OBSERVATION_ACTOR,
    ) -> OperationalObservationRecord:
        return self._transition(
            self._get_record(observation_id),
            "registered",
            actor=actor,
            event_type="operational_observation_registered",
            metadata={"observation_registry_only": True},
        )

    def prepare_admission(
        self,
        observation_id: str,
        *,
        actor: str = DEFAULT_OPERATIONAL_OBSERVATION_ACTOR,
    ) -> OperationalObservationRecord:
        return self._transition(
            self._get_record(observation_id),
            "admission_ready",
            actor=actor,
            event_type="operational_observation_admission_ready",
            metadata={"observation_admission_only": True},
        )

    def admit_observation(
        self,
        observation_id: str,
        *,
        actor: str = DEFAULT_OPERATIONAL_OBSERVATION_ACTOR,
    ) -> OperationalObservationRecord:
        record = self._get_record(observation_id)
        if record.lifecycle_state == "declared":
            record = self.register_observation(observation_id, actor=actor)
        if record.lifecycle_state == "registered":
            record = self.prepare_admission(observation_id, actor=actor)
        return self._transition(
            record,
            "admitted",
            actor=actor,
            event_type="operational_observation_admitted",
            metadata={
                "observation_domain": record.entry.observation_domain_id,
                "observation_policy": "passive_only",
                "runtime_mutation_boundary": "not_performed",
                "diagnosis_boundary": "not_performed",
                "operational_confidence_boundary": "not_composed",
            },
        )

    def record_observation(
        self,
        observation_id: str,
        *,
        observed_at: datetime | None = None,
        actor: str = DEFAULT_OPERATIONAL_OBSERVATION_ACTOR,
    ) -> OperationalObservationRecord:
        record = self._get_record(observation_id)
        if record.lifecycle_state == "declared":
            record = self.register_observation(observation_id, actor=actor)
        if record.lifecycle_state == "registered":
            record = self.prepare_admission(observation_id, actor=actor)
        if record.lifecycle_state == "admission_ready":
            record = self.admit_observation(observation_id, actor=actor)
        timestamp = self._normalize_observed_at(observed_at)
        updated_entry = replace(
            record.entry,
            lifecycle_state="observed",
            observed_at=timestamp,
            updated_at=self._now(),
            metadata=record.entry.metadata,
        )
        updated_record = record.with_entry(updated_entry)
        try:
            validate_operational_observation_transition(
                record.lifecycle_state,
                "observed",
            )
        except ValueError as exc:
            raise OperationalObservationTransitionError(str(exc)) from exc
        self.repository.update_record(updated_record)
        self._append_audit(
            updated_record,
            event_type="operational_observation_recorded",
            actor=actor,
            metadata={
                "observation_domain": updated_record.entry.observation_domain_id,
                "observed_marker": updated_record.entry.observed_marker,
                "observed_at": updated_record.entry.observed_at.isoformat(),
                "evaluation_boundary": "not_performed",
                "diagnosis_boundary": "not_performed",
                "operational_confidence_boundary": "not_composed",
            },
        )
        return updated_record

    def declare_and_record_observation(
        self,
        request: OperationalObservationRequest,
        *,
        actor: str = DEFAULT_OPERATIONAL_OBSERVATION_ACTOR,
    ) -> OperationalObservationRecord:
        record = self.declare_observation(request, actor=actor)
        return self.record_observation(
            record.observation_id,
            observed_at=request.observed_at,
            actor=actor,
        )

    def list_domains(self) -> tuple[OperationalObservationDomainDefinition, ...]:
        return CANONICAL_OPERATIONAL_OBSERVATION_DOMAIN_DEFINITIONS

    def definition_for(
        self,
        observation_domain_id: str,
    ) -> OperationalObservationDomainDefinition:
        normalized = str(observation_domain_id or "").strip().lower()
        try:
            return CANONICAL_OPERATIONAL_OBSERVATION_DOMAIN_REGISTRY[normalized]
        except KeyError as exc:
            raise OperationalObservationRecordNotFoundError(
                "operational observation domain definition not found"
            ) from exc

    def get_observation(self, observation_id: str) -> OperationalObservationRecord:
        return self._get_record(observation_id)

    def list_observations(self) -> tuple[OperationalObservationRecord, ...]:
        return self.repository.list_records()

    def list_by_domain(
        self,
        observation_domain_id: str,
    ) -> tuple[OperationalObservationRecord, ...]:
        normalized = str(observation_domain_id or "").strip().lower()
        return tuple(
            record
            for record in self.repository.list_records()
            if record.entry.observation_domain_id == normalized
        )

    def check_capability(
        self,
        capability: str,
        *,
        actor: str = DEFAULT_OPERATIONAL_OBSERVATION_ACTOR,
    ) -> OperationalObservationCapabilityDecision:
        decision = classify_operational_observation_capability(capability)
        if decision.decision == OPERATIONAL_OBSERVATION_CAPABILITY_FORBIDDEN:
            raise OperationalObservationBlockedError(
                f"operational observation capability forbidden: {decision.capability}"
            )
        del actor
        return decision

    def list_audit_events(
        self,
        observation_id: str | None = None,
    ) -> tuple[OperationalObservationAuditEvent, ...]:
        return self.repository.list_audit_events(observation_id)

    def _transition(
        self,
        record: OperationalObservationRecord,
        target_state: str,
        *,
        actor: str,
        event_type: str,
        metadata: Mapping[str, object],
    ) -> OperationalObservationRecord:
        try:
            validate_operational_observation_transition(
                record.lifecycle_state,
                target_state,
            )
        except ValueError as exc:
            raise OperationalObservationTransitionError(str(exc)) from exc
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
        record: OperationalObservationRecord,
        *,
        event_type: str,
        actor: str,
        metadata: Mapping[str, object],
    ) -> OperationalObservationAuditEvent:
        return self.repository.append_audit_event(
            new_operational_observation_audit_event(
                observation_id=record.observation_id,
                event_type=event_type,
                lifecycle_state=record.lifecycle_state,
                actor=actor,
                metadata=normalize_operational_observation_metadata(metadata),
                now=self._now(),
            )
        )

    def _get_record(self, observation_id: str) -> OperationalObservationRecord:
        record = self.repository.get_record(observation_id)
        if record is None:
            raise OperationalObservationRecordNotFoundError(
                "operational observation record not found"
            )
        return record

    def _now(self) -> datetime:
        value = self._clock()
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    def _normalize_observed_at(self, observed_at: datetime | None) -> datetime:
        value = observed_at or self._now()
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


def default_operational_observation_owners() -> OperationalObservationOwners:
    return OperationalObservationOwners(
        runtime_owner="PR.9 Operational Observation Runtime",
        authority_owner="PR.9 Performance & Long Session Validation Authority",
        lifecycle_owner="PR.9 Operational Observation Lifecycle Owner",
        registry_owner="PR.9 Operational Observation Registry Owner",
        admission_owner="PR.9 Operational Observation Admission Owner",
        timestamp_owner="PR.9 Operational Observation Timestamp Owner",
        metadata_owner="PR.9 Operational Observation Metadata Owner",
        audit_owner="PR.9 Operational Observation Audit Owner",
        persistence_owner="PR.9 Operational Observation Persistence Owner",
        acceptance_trace_owner_ref="Acceptance Trace Authority",
        acceptance_runtime_owner_ref="Acceptance Runtime Harness Authority",
        acceptance_evidence_owner_ref="Acceptance Evidence Authority",
        validation_scenario_owner_ref="PR9.3 Validation Scenario Foundation",
        long_session_matrix_owner_ref="PR9.2 Long Session Matrix Foundation",
        operational_confidence_owner_ref="PR.9 Operational Confidence",
    )


__all__ = [
    "DEFAULT_OPERATIONAL_OBSERVATION_ACTOR",
    "OperationalObservationBlockedError",
    "OperationalObservationError",
    "OperationalObservationRecordNotFoundError",
    "OperationalObservationRuntimeService",
    "OperationalObservationTransitionError",
    "default_operational_observation_owners",
]
