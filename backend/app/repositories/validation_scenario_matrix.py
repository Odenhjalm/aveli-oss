from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from threading import RLock
from types import MappingProxyType
from typing import Any, Mapping, Protocol

from ..validation_scenario_matrix.dtos import ValidationScenarioEntry


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _safe_metadata(metadata: Mapping[str, Any] | None) -> Mapping[str, Any]:
    return MappingProxyType(dict(metadata or {}))


@dataclass(frozen=True, slots=True)
class ValidationScenarioRecord:
    entry: ValidationScenarioEntry

    @property
    def scenario_id(self) -> str:
        return self.entry.scenario_id

    @property
    def lifecycle_state(self) -> str:
        return self.entry.lifecycle_state

    def with_entry(self, entry: ValidationScenarioEntry) -> "ValidationScenarioRecord":
        return replace(self, entry=entry)


@dataclass(frozen=True, slots=True)
class ValidationScenarioAuditEvent:
    audit_event_id: str
    scenario_id: str
    event_type: str
    lifecycle_state: str
    occurred_at: datetime
    actor: str
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "metadata", _safe_metadata(self.metadata))


class ValidationScenarioRepository(Protocol):
    def create_record(
        self,
        record: ValidationScenarioRecord,
    ) -> ValidationScenarioRecord:
        ...

    def update_record(
        self,
        record: ValidationScenarioRecord,
    ) -> ValidationScenarioRecord:
        ...

    def get_record(self, scenario_id: str) -> ValidationScenarioRecord | None:
        ...

    def list_records(self) -> tuple[ValidationScenarioRecord, ...]:
        ...

    def append_audit_event(
        self,
        event: ValidationScenarioAuditEvent,
    ) -> ValidationScenarioAuditEvent:
        ...

    def list_audit_events(
        self,
        scenario_id: str | None = None,
    ) -> tuple[ValidationScenarioAuditEvent, ...]:
        ...


class InMemoryValidationScenarioRepository:

    def __init__(self) -> None:
        self._lock = RLock()
        self._records: dict[str, ValidationScenarioRecord] = {}
        self._audit_events: list[ValidationScenarioAuditEvent] = []

    def create_record(
        self,
        record: ValidationScenarioRecord,
    ) -> ValidationScenarioRecord:
        with self._lock:
            if record.scenario_id in self._records:
                raise ValueError("validation scenario record already exists")
            self._records[record.scenario_id] = record
            return record

    def update_record(
        self,
        record: ValidationScenarioRecord,
    ) -> ValidationScenarioRecord:
        with self._lock:
            if record.scenario_id not in self._records:
                raise KeyError("validation scenario record not found")
            self._records[record.scenario_id] = record
            return record

    def get_record(self, scenario_id: str) -> ValidationScenarioRecord | None:
        with self._lock:
            return self._records.get(str(scenario_id or "").strip().lower())

    def list_records(self) -> tuple[ValidationScenarioRecord, ...]:
        with self._lock:
            return tuple(
                self._records[scenario_id]
                for scenario_id in sorted(self._records.keys())
            )

    def append_audit_event(
        self,
        event: ValidationScenarioAuditEvent,
    ) -> ValidationScenarioAuditEvent:
        with self._lock:
            if event.scenario_id not in self._records:
                raise KeyError(
                    "validation scenario record not found for audit append"
                )
            self._audit_events.append(event)
            return event

    def list_audit_events(
        self,
        scenario_id: str | None = None,
    ) -> tuple[ValidationScenarioAuditEvent, ...]:
        with self._lock:
            if scenario_id is None:
                return tuple(self._audit_events)
            normalized = str(scenario_id or "").strip().lower()
            return tuple(
                event
                for event in self._audit_events
                if event.scenario_id == normalized
            )


def new_validation_scenario_record(
    entry: ValidationScenarioEntry,
) -> ValidationScenarioRecord:
    return ValidationScenarioRecord(entry=entry)


def new_validation_scenario_audit_event(
    *,
    scenario_id: str,
    event_type: str,
    lifecycle_state: str,
    actor: str,
    metadata: Mapping[str, Any] | None = None,
    now: datetime | None = None,
) -> ValidationScenarioAuditEvent:
    timestamp = now or _utc_now()
    return ValidationScenarioAuditEvent(
        audit_event_id=(
            f"validation-scenario-audit-{scenario_id}-{timestamp.timestamp()}"
        ),
        scenario_id=scenario_id,
        event_type=event_type,
        lifecycle_state=lifecycle_state,
        occurred_at=timestamp,
        actor=actor,
        metadata=_safe_metadata(metadata),
    )


__all__ = [
    "InMemoryValidationScenarioRepository",
    "ValidationScenarioAuditEvent",
    "ValidationScenarioRecord",
    "ValidationScenarioRepository",
    "new_validation_scenario_audit_event",
    "new_validation_scenario_record",
]
