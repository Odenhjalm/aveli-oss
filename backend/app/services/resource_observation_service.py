from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timezone
from typing import Mapping

from ..repositories.resource_observation import (
    InMemoryResourceObservationRepository,
    ResourceObservationAuditEvent,
    ResourceObservationRecord,
    ResourceObservationRepository,
    new_resource_observation_audit_event,
    new_resource_observation_record,
)
from ..resource_observation.capabilities import (
    RESOURCE_OBSERVATION_CAPABILITY_FORBIDDEN,
    ResourceObservationCapabilityDecision,
    classify_resource_observation_capability,
)
from ..resource_observation.dtos import (
    CANONICAL_RESOURCE_OBSERVATION_DOMAIN_DEFINITIONS,
    CANONICAL_RESOURCE_OBSERVATION_DOMAIN_REGISTRY,
    ResourceObservationDomainDefinition,
    ResourceObservationEntry,
    ResourceObservationOwners,
    ResourceObservationRequest,
    normalize_resource_observation_metadata,
)
from ..resource_observation.lifecycle import validate_resource_observation_transition

DEFAULT_RESOURCE_OBSERVATION_ACTOR = "pr9_resource_observation"


class ResourceObservationError(RuntimeError):
    pass


class ResourceObservationBlockedError(ResourceObservationError):
    pass


class ResourceObservationRecordNotFoundError(ResourceObservationError):
    pass


class ResourceObservationTransitionError(ResourceObservationError):
    pass


class ResourceObservationService:

    def __init__(
        self,
        *,
        repository: ResourceObservationRepository | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.repository = repository or InMemoryResourceObservationRepository()
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    def declare_resource_observation(
        self,
        request: ResourceObservationRequest,
        *,
        owners: ResourceObservationOwners | None = None,
        actor: str = DEFAULT_RESOURCE_OBSERVATION_ACTOR,
    ) -> ResourceObservationRecord:
        now = self._now()
        entry = ResourceObservationEntry(
            resource_observation_id=request.resource_observation_id,
            resource_domain_id=request.resource_domain_id,
            operational_observation_id=request.operational_observation_id,
            operational_domain_id=request.operational_domain_id,
            acceptance_trace_ref=request.acceptance_trace_ref,
            lifecycle_state="declared",
            resource_marker=request.resource_marker,
            observed_at=None,
            owners=owners or default_resource_observation_owners(),
            created_at=now,
            updated_at=now,
            metadata=request.metadata,
        )
        record = self.repository.create_record(new_resource_observation_record(entry))
        self._append_audit(
            record,
            event_type="resource_observation_declared",
            actor=actor,
            metadata={
                "resource_domain": record.entry.resource_domain_id,
                "operational_observation_id": (
                    record.entry.operational_observation_id
                ),
                "operational_domain": record.entry.operational_domain_id,
                "runtime_mutation_boundary": "not_performed",
                "continuity_validation_boundary": "not_performed",
                "recovery_validation_boundary": "not_performed",
                "diagnosis_boundary": "not_performed",
                "performance_scoring_boundary": "not_performed",
                "operational_confidence_boundary": "not_composed",
                "release_readiness_boundary": "not_projected",
            },
        )
        return record

    def register_resource_observation(
        self,
        resource_observation_id: str,
        *,
        actor: str = DEFAULT_RESOURCE_OBSERVATION_ACTOR,
    ) -> ResourceObservationRecord:
        return self._transition(
            self._get_record(resource_observation_id),
            "registered",
            actor=actor,
            event_type="resource_observation_registered",
            metadata={"resource_observation_registry_only": True},
        )

    def prepare_admission(
        self,
        resource_observation_id: str,
        *,
        actor: str = DEFAULT_RESOURCE_OBSERVATION_ACTOR,
    ) -> ResourceObservationRecord:
        return self._transition(
            self._get_record(resource_observation_id),
            "admission_ready",
            actor=actor,
            event_type="resource_observation_admission_ready",
            metadata={"resource_observation_admission_only": True},
        )

    def admit_resource_observation(
        self,
        resource_observation_id: str,
        *,
        actor: str = DEFAULT_RESOURCE_OBSERVATION_ACTOR,
    ) -> ResourceObservationRecord:
        record = self._get_record(resource_observation_id)
        if record.lifecycle_state == "declared":
            record = self.register_resource_observation(
                resource_observation_id,
                actor=actor,
            )
        if record.lifecycle_state == "registered":
            record = self.prepare_admission(resource_observation_id, actor=actor)
        return self._transition(
            record,
            "admitted",
            actor=actor,
            event_type="resource_observation_admitted",
            metadata={
                "resource_domain": record.entry.resource_domain_id,
                "observation_policy": "passive_only",
                "runtime_mutation_boundary": "not_performed",
                "diagnosis_boundary": "not_performed",
                "performance_scoring_boundary": "not_performed",
                "operational_confidence_boundary": "not_composed",
            },
        )

    def record_resource_observation(
        self,
        resource_observation_id: str,
        *,
        observed_at: datetime | None = None,
        actor: str = DEFAULT_RESOURCE_OBSERVATION_ACTOR,
    ) -> ResourceObservationRecord:
        record = self._get_record(resource_observation_id)
        if record.lifecycle_state == "declared":
            record = self.register_resource_observation(
                resource_observation_id,
                actor=actor,
            )
        if record.lifecycle_state == "registered":
            record = self.prepare_admission(resource_observation_id, actor=actor)
        if record.lifecycle_state == "admission_ready":
            record = self.admit_resource_observation(
                resource_observation_id,
                actor=actor,
            )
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
            validate_resource_observation_transition(
                record.lifecycle_state,
                "observed",
            )
        except ValueError as exc:
            raise ResourceObservationTransitionError(str(exc)) from exc
        self.repository.update_record(updated_record)
        self._append_audit(
            updated_record,
            event_type="resource_observation_recorded",
            actor=actor,
            metadata={
                "resource_domain": updated_record.entry.resource_domain_id,
                "resource_marker": updated_record.entry.resource_marker,
                "observed_at": updated_record.entry.observed_at.isoformat(),
                "evaluation_boundary": "not_performed",
                "diagnosis_boundary": "not_performed",
                "performance_scoring_boundary": "not_performed",
                "operational_confidence_boundary": "not_composed",
            },
        )
        return updated_record

    def declare_and_record_resource_observation(
        self,
        request: ResourceObservationRequest,
        *,
        actor: str = DEFAULT_RESOURCE_OBSERVATION_ACTOR,
    ) -> ResourceObservationRecord:
        record = self.declare_resource_observation(request, actor=actor)
        return self.record_resource_observation(
            record.resource_observation_id,
            observed_at=request.observed_at,
            actor=actor,
        )

    def list_domains(self) -> tuple[ResourceObservationDomainDefinition, ...]:
        return CANONICAL_RESOURCE_OBSERVATION_DOMAIN_DEFINITIONS

    def definition_for(
        self,
        resource_domain_id: str,
    ) -> ResourceObservationDomainDefinition:
        normalized = str(resource_domain_id or "").strip().lower()
        try:
            return CANONICAL_RESOURCE_OBSERVATION_DOMAIN_REGISTRY[normalized]
        except KeyError as exc:
            raise ResourceObservationRecordNotFoundError(
                "resource observation domain definition not found"
            ) from exc

    def get_resource_observation(
        self,
        resource_observation_id: str,
    ) -> ResourceObservationRecord:
        return self._get_record(resource_observation_id)

    def list_resource_observations(self) -> tuple[ResourceObservationRecord, ...]:
        return self.repository.list_records()

    def list_by_domain(
        self,
        resource_domain_id: str,
    ) -> tuple[ResourceObservationRecord, ...]:
        normalized = str(resource_domain_id or "").strip().lower()
        return tuple(
            record
            for record in self.repository.list_records()
            if record.entry.resource_domain_id == normalized
        )

    def check_capability(
        self,
        capability: str,
        *,
        actor: str = DEFAULT_RESOURCE_OBSERVATION_ACTOR,
    ) -> ResourceObservationCapabilityDecision:
        decision = classify_resource_observation_capability(capability)
        if decision.decision == RESOURCE_OBSERVATION_CAPABILITY_FORBIDDEN:
            raise ResourceObservationBlockedError(
                f"resource observation capability forbidden: {decision.capability}"
            )
        del actor
        return decision

    def list_audit_events(
        self,
        resource_observation_id: str | None = None,
    ) -> tuple[ResourceObservationAuditEvent, ...]:
        return self.repository.list_audit_events(resource_observation_id)

    def _transition(
        self,
        record: ResourceObservationRecord,
        target_state: str,
        *,
        actor: str,
        event_type: str,
        metadata: Mapping[str, object],
    ) -> ResourceObservationRecord:
        try:
            validate_resource_observation_transition(
                record.lifecycle_state,
                target_state,
            )
        except ValueError as exc:
            raise ResourceObservationTransitionError(str(exc)) from exc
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
        record: ResourceObservationRecord,
        *,
        event_type: str,
        actor: str,
        metadata: Mapping[str, object],
    ) -> ResourceObservationAuditEvent:
        return self.repository.append_audit_event(
            new_resource_observation_audit_event(
                resource_observation_id=record.resource_observation_id,
                event_type=event_type,
                lifecycle_state=record.lifecycle_state,
                actor=actor,
                metadata=normalize_resource_observation_metadata(metadata),
                now=self._now(),
            )
        )

    def _get_record(
        self,
        resource_observation_id: str,
    ) -> ResourceObservationRecord:
        record = self.repository.get_record(resource_observation_id)
        if record is None:
            raise ResourceObservationRecordNotFoundError(
                "resource observation record not found"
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


def default_resource_observation_owners() -> ResourceObservationOwners:
    return ResourceObservationOwners(
        observation_owner="PR.9 Resource Observation",
        authority_owner="PR.9 Performance & Long Session Validation Authority",
        lifecycle_owner="PR.9 Resource Observation Lifecycle Owner",
        registry_owner="PR.9 Resource Observation Registry Owner",
        admission_owner="PR.9 Resource Observation Admission Owner",
        timestamp_owner="PR.9 Resource Observation Timestamp Owner",
        metadata_owner="PR.9 Resource Observation Metadata Owner",
        audit_owner="PR.9 Resource Observation Audit Owner",
        persistence_owner="PR.9 Resource Observation Persistence Owner",
        operational_observation_owner_ref="PR9.4 Operational Observation Runtime",
        acceptance_runtime_owner_ref="Acceptance Runtime Harness Authority",
        acceptance_evidence_owner_ref="Acceptance Evidence Authority",
        browser_matrix_owner_ref="PR.8 Browser Matrix",
        operational_confidence_owner_ref="PR.9 Operational Confidence",
    )


__all__ = [
    "DEFAULT_RESOURCE_OBSERVATION_ACTOR",
    "ResourceObservationBlockedError",
    "ResourceObservationError",
    "ResourceObservationRecordNotFoundError",
    "ResourceObservationService",
    "ResourceObservationTransitionError",
    "default_resource_observation_owners",
]
