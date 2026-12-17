from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timezone
from typing import Mapping

from ..validation_scenario_matrix.capabilities import (
    VALIDATION_SCENARIO_CAPABILITY_FORBIDDEN,
    ValidationScenarioCapabilityDecision,
    classify_validation_scenario_capability,
)
from ..validation_scenario_matrix.dtos import (
    CANONICAL_VALIDATION_SCENARIOS,
    CANONICAL_VALIDATION_SCENARIO_REGISTRY,
    ValidationScenarioDefinition,
    ValidationScenarioEntry,
    ValidationScenarioOwners,
    ValidationScenarioRequest,
    normalize_validation_scenario_metadata,
    validate_validation_scenario_request,
)
from ..validation_scenario_matrix.lifecycle import (
    validate_validation_scenario_transition,
)
from ..repositories.validation_scenario_matrix import (
    InMemoryValidationScenarioRepository,
    ValidationScenarioAuditEvent,
    ValidationScenarioRecord,
    ValidationScenarioRepository,
    new_validation_scenario_audit_event,
    new_validation_scenario_record,
)

DEFAULT_VALIDATION_SCENARIO_ACTOR = "pr9_validation_scenario_matrix"

CANONICAL_VALIDATION_SCENARIO_REQUESTS: tuple[ValidationScenarioRequest, ...] = (
    tuple(
        ValidationScenarioRequest.from_definition(definition)
        for definition in CANONICAL_VALIDATION_SCENARIOS
    )
)


class ValidationScenarioError(RuntimeError):
    pass


class ValidationScenarioBlockedError(ValidationScenarioError):
    pass


class ValidationScenarioRecordNotFoundError(ValidationScenarioError):
    pass


class ValidationScenarioTransitionError(ValidationScenarioError):
    pass


class ValidationScenarioMatrixService:

    def __init__(
        self,
        *,
        repository: ValidationScenarioRepository | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.repository = repository or InMemoryValidationScenarioRepository()
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    def declare_scenario(
        self,
        request: ValidationScenarioRequest,
        *,
        owners: ValidationScenarioOwners | None = None,
        actor: str = DEFAULT_VALIDATION_SCENARIO_ACTOR,
    ) -> ValidationScenarioRecord:
        validate_validation_scenario_request(request)
        now = self._now()
        entry = ValidationScenarioEntry(
            scenario_id=request.scenario_id,
            scenario_name=request.scenario_name,
            scenario_group=request.scenario_group,
            admission_status=request.admission_status,
            validation_policy=request.validation_policy,
            support_requirement=request.support_requirement,
            lifecycle_state="declared",
            duration_class_ids=request.duration_class_ids,
            relationship_ids=request.relationship_ids,
            source_authority_refs=request.source_authority_refs,
            owners=owners or default_validation_scenario_owners(),
            created_at=now,
            updated_at=now,
            metadata=request.metadata,
        )
        record = self.repository.create_record(new_validation_scenario_record(entry))
        self._append_audit(
            record,
            event_type="validation_scenario_declared",
            actor=actor,
            metadata={
                "scenario_group": record.entry.scenario_group,
                "duration_class_count": len(record.entry.duration_class_ids),
                "relationship_count": len(record.entry.relationship_ids),
                "scenario_execution_boundary": "not_performed",
                "operational_observation_boundary": "not_performed",
                "resource_observation_boundary": "not_performed",
                "performance_measurement_boundary": "not_performed",
                "operational_confidence_boundary": "not_composed",
                "release_readiness_boundary": "not_projected",
            },
        )
        return record

    def register_scenario(
        self,
        scenario_id: str,
        *,
        actor: str = DEFAULT_VALIDATION_SCENARIO_ACTOR,
    ) -> ValidationScenarioRecord:
        return self._transition(
            self._get_record(scenario_id),
            "registered",
            actor=actor,
            event_type="validation_scenario_registered",
            metadata={"scenario_execution_boundary": "not_performed"},
        )

    def prepare_admission(
        self,
        scenario_id: str,
        *,
        actor: str = DEFAULT_VALIDATION_SCENARIO_ACTOR,
    ) -> ValidationScenarioRecord:
        return self._transition(
            self._get_record(scenario_id),
            "admission_ready",
            actor=actor,
            event_type="validation_scenario_admission_ready",
            metadata={"scenario_admission_only": True},
        )

    def admit_scenario(
        self,
        scenario_id: str,
        *,
        actor: str = DEFAULT_VALIDATION_SCENARIO_ACTOR,
    ) -> ValidationScenarioRecord:
        record = self._get_record(scenario_id)
        if record.lifecycle_state == "declared":
            record = self.register_scenario(scenario_id, actor=actor)
        if record.lifecycle_state == "registered":
            record = self.prepare_admission(scenario_id, actor=actor)
        target_state = self._lifecycle_state_for_admission(record.entry)
        return self._transition(
            record,
            target_state,
            actor=actor,
            event_type=f"validation_scenario_{target_state}",
            metadata={
                "admission_status": record.entry.admission_status,
                "validation_policy": record.entry.validation_policy,
                "support_requirement": record.entry.support_requirement,
                "scenario_execution_boundary": "not_performed",
                "operational_observation_boundary": "not_performed",
                "resource_observation_boundary": "not_performed",
                "performance_measurement_boundary": "not_performed",
                "operational_confidence_boundary": "not_composed",
                "release_readiness_boundary": "not_projected",
            },
        )

    def declare_and_admit_scenario(
        self,
        request: ValidationScenarioRequest,
        *,
        actor: str = DEFAULT_VALIDATION_SCENARIO_ACTOR,
    ) -> ValidationScenarioRecord:
        record = self.declare_scenario(request, actor=actor)
        return self.admit_scenario(record.scenario_id, actor=actor)

    def seed_canonical_scenarios(
        self,
        *,
        actor: str = DEFAULT_VALIDATION_SCENARIO_ACTOR,
    ) -> tuple[ValidationScenarioRecord, ...]:
        records: list[ValidationScenarioRecord] = []
        for request in CANONICAL_VALIDATION_SCENARIO_REQUESTS:
            records.append(self.declare_and_admit_scenario(request, actor=actor))
        return tuple(records)

    def list_definitions(self) -> tuple[ValidationScenarioDefinition, ...]:
        return CANONICAL_VALIDATION_SCENARIOS

    def list_scenarios(self) -> tuple[ValidationScenarioRecord, ...]:
        return self.repository.list_records()

    def get_scenario(self, scenario_id: str) -> ValidationScenarioRecord:
        return self._get_record(scenario_id)

    def list_by_group(self, scenario_group: str) -> tuple[ValidationScenarioRecord, ...]:
        normalized = str(scenario_group or "").strip().lower()
        return tuple(
            record
            for record in self.repository.list_records()
            if record.entry.scenario_group == normalized
        )

    def relationship_ids_for(self, scenario_id: str) -> tuple[str, ...]:
        return self._get_record(scenario_id).entry.relationship_ids

    def definition_for(self, scenario_id: str) -> ValidationScenarioDefinition:
        normalized = str(scenario_id or "").strip().lower()
        try:
            return CANONICAL_VALIDATION_SCENARIO_REGISTRY[normalized]
        except KeyError as exc:
            raise ValidationScenarioRecordNotFoundError(
                "validation scenario definition not found"
            ) from exc

    def check_capability(
        self,
        capability: str,
        *,
        actor: str = DEFAULT_VALIDATION_SCENARIO_ACTOR,
    ) -> ValidationScenarioCapabilityDecision:
        decision = classify_validation_scenario_capability(capability)
        if decision.decision == VALIDATION_SCENARIO_CAPABILITY_FORBIDDEN:
            raise ValidationScenarioBlockedError(
                f"validation scenario capability forbidden: {decision.capability}"
            )
        del actor
        return decision

    def list_audit_events(
        self,
        scenario_id: str | None = None,
    ) -> tuple[ValidationScenarioAuditEvent, ...]:
        return self.repository.list_audit_events(scenario_id)

    def _transition(
        self,
        record: ValidationScenarioRecord,
        target_state: str,
        *,
        actor: str,
        event_type: str,
        metadata: Mapping[str, object],
    ) -> ValidationScenarioRecord:
        try:
            validate_validation_scenario_transition(
                record.lifecycle_state,
                target_state,
            )
        except ValueError as exc:
            raise ValidationScenarioTransitionError(str(exc)) from exc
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
        record: ValidationScenarioRecord,
        *,
        event_type: str,
        actor: str,
        metadata: Mapping[str, object],
    ) -> ValidationScenarioAuditEvent:
        return self.repository.append_audit_event(
            new_validation_scenario_audit_event(
                scenario_id=record.scenario_id,
                event_type=event_type,
                lifecycle_state=record.lifecycle_state,
                actor=actor,
                metadata=normalize_validation_scenario_metadata(metadata),
                now=self._now(),
            )
        )

    def _get_record(self, scenario_id: str) -> ValidationScenarioRecord:
        record = self.repository.get_record(scenario_id)
        if record is None:
            raise ValidationScenarioRecordNotFoundError(
                "validation scenario record not found"
            )
        return record

    def _now(self) -> datetime:
        value = self._clock()
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    @staticmethod
    def _lifecycle_state_for_admission(entry: ValidationScenarioEntry) -> str:
        if entry.admission_status in {"required", "optional"}:
            return "admitted"
        if entry.admission_status == "future":
            return "future"
        return "out_of_scope"


def default_validation_scenario_owners() -> ValidationScenarioOwners:
    return ValidationScenarioOwners(
        matrix_owner="PR.9 Validation Scenario Foundation",
        authority_owner="PR.9 Performance & Long Session Validation Authority",
        lifecycle_owner="PR.9 Validation Scenario Lifecycle Owner",
        registry_owner="PR.9 Validation Scenario Registry Owner",
        admission_owner="PR.9 Validation Scenario Admission Owner",
        grouping_owner="PR.9 Validation Scenario Grouping Owner",
        relationship_owner="PR.9 Validation Scenario Relationship Owner",
        metadata_owner="PR.9 Validation Scenario Metadata Owner",
        long_session_matrix_owner_ref="PR9.2 Long Session Matrix Foundation",
        acceptance_platform_owner_ref="PR.7 Two-Party Acceptance Platform",
        cross_browser_owner_ref="PR.8 Cross-Browser Acceptance Validation",
        live_classroom_owner_ref="Live Classroom Authority",
        operational_confidence_owner_ref="PR.9 Operational Confidence",
    )


__all__ = [
    "CANONICAL_VALIDATION_SCENARIO_REQUESTS",
    "DEFAULT_VALIDATION_SCENARIO_ACTOR",
    "ValidationScenarioBlockedError",
    "ValidationScenarioError",
    "ValidationScenarioMatrixService",
    "ValidationScenarioRecordNotFoundError",
    "ValidationScenarioTransitionError",
    "default_validation_scenario_owners",
]
