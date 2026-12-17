from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timezone
from typing import Mapping

from ..long_session_matrix.capabilities import (
    LONG_SESSION_MATRIX_CAPABILITY_FORBIDDEN,
    LongSessionMatrixCapabilityDecision,
    classify_long_session_matrix_capability,
)
from ..long_session_matrix.dtos import (
    CANONICAL_LONG_SESSION_SCENARIOS,
    FUTURE_LONG_SESSION_SCENARIO_IDS,
    OPTIONAL_LONG_SESSION_SCENARIO_IDS,
    REQUIRED_LONG_SESSION_SCENARIO_IDS,
    LongSessionMatrixEntry,
    LongSessionMatrixOwners,
    LongSessionMatrixRequest,
    LongSessionScenarioDefinition,
    normalize_long_session_metadata,
)
from ..long_session_matrix.lifecycle import validate_long_session_matrix_transition
from ..repositories.long_session_matrix import (
    InMemoryLongSessionMatrixRepository,
    LongSessionMatrixAuditEvent,
    LongSessionMatrixRecord,
    LongSessionMatrixRepository,
    new_long_session_matrix_audit_event,
    new_long_session_matrix_record,
)

DEFAULT_LONG_SESSION_MATRIX_ACTOR = "pr9_long_session_matrix"

CANONICAL_LONG_SESSION_MATRIX_REQUESTS: tuple[LongSessionMatrixRequest, ...] = (
    LongSessionMatrixRequest(
        session_class_id="short_session",
        duration_minutes=15,
        validation_policy="optional_validation",
        scenario_ids=tuple(sorted(REQUIRED_LONG_SESSION_SCENARIO_IDS)),
        scheduling_metadata={"duration_class": "short_session"},
    ),
    LongSessionMatrixRequest(
        session_class_id="30_minutes",
        duration_minutes=30,
        validation_policy="required_validation",
        scenario_ids=tuple(sorted(REQUIRED_LONG_SESSION_SCENARIO_IDS)),
        scheduling_metadata={"duration_class": "30_minutes"},
    ),
    LongSessionMatrixRequest(
        session_class_id="60_minutes",
        duration_minutes=60,
        validation_policy="required_validation",
        scenario_ids=tuple(sorted(REQUIRED_LONG_SESSION_SCENARIO_IDS)),
        scheduling_metadata={"duration_class": "60_minutes"},
    ),
    LongSessionMatrixRequest(
        session_class_id="90_minutes",
        duration_minutes=90,
        validation_policy="optional_validation",
        scenario_ids=tuple(
            sorted(REQUIRED_LONG_SESSION_SCENARIO_IDS | OPTIONAL_LONG_SESSION_SCENARIO_IDS)
        ),
        scheduling_metadata={"duration_class": "90_minutes"},
    ),
    LongSessionMatrixRequest(
        session_class_id="120_minutes",
        duration_minutes=120,
        validation_policy="future_validation",
        scenario_ids=tuple(
            sorted(
                REQUIRED_LONG_SESSION_SCENARIO_IDS
                | OPTIONAL_LONG_SESSION_SCENARIO_IDS
                | FUTURE_LONG_SESSION_SCENARIO_IDS
            )
        ),
        scheduling_metadata={"duration_class": "120_minutes"},
    ),
    LongSessionMatrixRequest(
        session_class_id="extended_session",
        duration_minutes=None,
        validation_policy="future_validation",
        scenario_ids=tuple(
            sorted(
                REQUIRED_LONG_SESSION_SCENARIO_IDS
                | OPTIONAL_LONG_SESSION_SCENARIO_IDS
                | FUTURE_LONG_SESSION_SCENARIO_IDS
            )
        ),
        scheduling_metadata={"duration_class": "extended_session"},
    ),
    LongSessionMatrixRequest(
        session_class_id="future_endurance",
        duration_minutes=None,
        validation_policy="future_validation",
        scenario_ids=tuple(
            sorted(
                REQUIRED_LONG_SESSION_SCENARIO_IDS
                | OPTIONAL_LONG_SESSION_SCENARIO_IDS
                | FUTURE_LONG_SESSION_SCENARIO_IDS
            )
        ),
        scheduling_metadata={"duration_class": "future_endurance"},
    ),
)


class LongSessionMatrixError(RuntimeError):
    pass


class LongSessionMatrixBlockedError(LongSessionMatrixError):
    pass


class LongSessionMatrixRecordNotFoundError(LongSessionMatrixError):
    pass


class LongSessionMatrixTransitionError(LongSessionMatrixError):
    pass


class LongSessionMatrixService:

    def __init__(
        self,
        *,
        repository: LongSessionMatrixRepository | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.repository = repository or InMemoryLongSessionMatrixRepository()
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    def declare_session_class(
        self,
        request: LongSessionMatrixRequest,
        *,
        owners: LongSessionMatrixOwners | None = None,
        actor: str = DEFAULT_LONG_SESSION_MATRIX_ACTOR,
    ) -> LongSessionMatrixRecord:
        now = self._now()
        entry = LongSessionMatrixEntry(
            session_class_id=request.session_class_id,
            duration_minutes=request.duration_minutes,
            admission_status=self._admission_status_for_request(request),
            validation_policy=request.validation_policy,
            lifecycle_state="declared",
            scenario_ids=request.scenario_ids,
            owners=owners or default_long_session_matrix_owners(),
            created_at=now,
            updated_at=now,
            scheduling_metadata=request.scheduling_metadata,
            metadata=request.metadata,
        )
        record = self.repository.create_record(new_long_session_matrix_record(entry))
        self._append_audit(
            record,
            event_type="long_session_matrix_declared",
            actor=actor,
            metadata={
                "validation_duration": record.entry.session_class_id,
                "scenario_count": len(record.entry.scenario_ids),
                "validation_execution_boundary": "not_performed",
                "operational_observation_boundary": "not_performed",
                "resource_observation_boundary": "not_performed",
                "operational_confidence_boundary": "not_composed",
                "release_readiness_boundary": "not_projected",
            },
        )
        return record

    def register_session_class(
        self,
        session_class_id: str,
        *,
        actor: str = DEFAULT_LONG_SESSION_MATRIX_ACTOR,
    ) -> LongSessionMatrixRecord:
        return self._transition(
            self._get_record(session_class_id),
            "registered",
            actor=actor,
            event_type="long_session_matrix_registered",
            metadata={"validation_execution_boundary": "not_performed"},
        )

    def prepare_admission(
        self,
        session_class_id: str,
        *,
        actor: str = DEFAULT_LONG_SESSION_MATRIX_ACTOR,
    ) -> LongSessionMatrixRecord:
        return self._transition(
            self._get_record(session_class_id),
            "admission_ready",
            actor=actor,
            event_type="long_session_matrix_admission_ready",
            metadata={"matrix_admission_only": True},
        )

    def admit_session_class(
        self,
        session_class_id: str,
        *,
        actor: str = DEFAULT_LONG_SESSION_MATRIX_ACTOR,
    ) -> LongSessionMatrixRecord:
        record = self._get_record(session_class_id)
        if record.lifecycle_state == "declared":
            record = self.register_session_class(session_class_id, actor=actor)
        if record.lifecycle_state == "registered":
            record = self.prepare_admission(session_class_id, actor=actor)
        target_state = record.entry.admission_status
        return self._transition(
            record,
            target_state,
            actor=actor,
            event_type=f"long_session_matrix_{target_state}",
            metadata={
                "admission_status": target_state,
                "validation_policy": record.entry.validation_policy,
                "validation_execution_boundary": "not_performed",
                "operational_observation_boundary": "not_performed",
                "resource_observation_boundary": "not_performed",
                "operational_confidence_boundary": "not_composed",
                "release_readiness_boundary": "not_projected",
            },
        )

    def declare_and_admit_session_class(
        self,
        request: LongSessionMatrixRequest,
        *,
        actor: str = DEFAULT_LONG_SESSION_MATRIX_ACTOR,
    ) -> LongSessionMatrixRecord:
        record = self.declare_session_class(request, actor=actor)
        return self.admit_session_class(record.session_class_id, actor=actor)

    def seed_canonical_matrix(
        self,
        *,
        actor: str = DEFAULT_LONG_SESSION_MATRIX_ACTOR,
    ) -> tuple[LongSessionMatrixRecord, ...]:
        records: list[LongSessionMatrixRecord] = []
        for request in CANONICAL_LONG_SESSION_MATRIX_REQUESTS:
            records.append(self.declare_and_admit_session_class(request, actor=actor))
        return tuple(records)

    def list_scenarios(self) -> tuple[LongSessionScenarioDefinition, ...]:
        return CANONICAL_LONG_SESSION_SCENARIOS

    def get_session_class(self, session_class_id: str) -> LongSessionMatrixRecord:
        return self._get_record(session_class_id)

    def list_session_classes(self) -> tuple[LongSessionMatrixRecord, ...]:
        return self.repository.list_records()

    def check_capability(
        self,
        capability: str,
        *,
        actor: str = DEFAULT_LONG_SESSION_MATRIX_ACTOR,
    ) -> LongSessionMatrixCapabilityDecision:
        decision = classify_long_session_matrix_capability(capability)
        if decision.decision == LONG_SESSION_MATRIX_CAPABILITY_FORBIDDEN:
            raise LongSessionMatrixBlockedError(
                f"long session matrix capability forbidden: {decision.capability}"
            )
        del actor
        return decision

    def list_audit_events(
        self,
        session_class_id: str | None = None,
    ) -> tuple[LongSessionMatrixAuditEvent, ...]:
        return self.repository.list_audit_events(session_class_id)

    def _transition(
        self,
        record: LongSessionMatrixRecord,
        target_state: str,
        *,
        actor: str,
        event_type: str,
        metadata: Mapping[str, object],
    ) -> LongSessionMatrixRecord:
        try:
            validate_long_session_matrix_transition(
                record.lifecycle_state,
                target_state,
            )
        except ValueError as exc:
            raise LongSessionMatrixTransitionError(str(exc)) from exc
        updated_entry = replace(
            record.entry,
            lifecycle_state=target_state,
            updated_at=self._now(),
            metadata=record.entry.metadata,
            scheduling_metadata=record.entry.scheduling_metadata,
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
        record: LongSessionMatrixRecord,
        *,
        event_type: str,
        actor: str,
        metadata: Mapping[str, object],
    ) -> LongSessionMatrixAuditEvent:
        return self.repository.append_audit_event(
            new_long_session_matrix_audit_event(
                session_class_id=record.session_class_id,
                event_type=event_type,
                lifecycle_state=record.lifecycle_state,
                actor=actor,
                metadata=normalize_long_session_metadata(metadata),
                now=self._now(),
            )
        )

    def _get_record(self, session_class_id: str) -> LongSessionMatrixRecord:
        record = self.repository.get_record(session_class_id)
        if record is None:
            raise LongSessionMatrixRecordNotFoundError(
                "long session matrix record not found"
            )
        return record

    def _now(self) -> datetime:
        value = self._clock()
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    @staticmethod
    def _admission_status_for_request(request: LongSessionMatrixRequest) -> str:
        if request.validation_policy in {"required_validation", "optional_validation"}:
            return "admitted"
        return "future"


def default_long_session_matrix_owners() -> LongSessionMatrixOwners:
    return LongSessionMatrixOwners(
        matrix_owner="PR.9 Long Session Matrix Foundation",
        authority_owner="PR.9 Performance & Long Session Validation Authority",
        lifecycle_owner="PR.9 Long Session Matrix Lifecycle Owner",
        registry_owner="PR.9 Long Session Matrix Registry Owner",
        admission_owner="PR.9 Long Session Admission Owner",
        metadata_owner="PR.9 Long Session Metadata Owner",
        scenario_registry_owner="PR.9 Validation Scenario Registry Owner",
        validation_registry_owner="PR.9 Validation Registry Owner",
        acceptance_platform_owner_ref="PR.7 Two-Party Acceptance Platform",
        cross_browser_owner_ref="PR.8 Cross-Browser Acceptance Validation",
        operational_confidence_owner_ref="PR.9 Operational Confidence",
    )


__all__ = [
    "CANONICAL_LONG_SESSION_MATRIX_REQUESTS",
    "DEFAULT_LONG_SESSION_MATRIX_ACTOR",
    "LongSessionMatrixBlockedError",
    "LongSessionMatrixError",
    "LongSessionMatrixRecordNotFoundError",
    "LongSessionMatrixService",
    "LongSessionMatrixTransitionError",
    "default_long_session_matrix_owners",
]
