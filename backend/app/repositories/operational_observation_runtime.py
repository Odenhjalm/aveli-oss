from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from threading import RLock
from types import MappingProxyType
from typing import Any, Mapping, Protocol

from ..operational_observation_runtime.dtos import OperationalObservationEntry


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _safe_metadata(metadata: Mapping[str, Any] | None) -> Mapping[str, Any]:
    return MappingProxyType(dict(metadata or {}))


@dataclass(frozen=True, slots=True)
class OperationalObservationRecord:
    entry: OperationalObservationEntry

    @property
    def observation_id(self) -> str:
        return self.entry.observation_id

    @property
    def lifecycle_state(self) -> str:
        return self.entry.lifecycle_state

    def with_entry(
        self,
        entry: OperationalObservationEntry,
    ) -> "OperationalObservationRecord":
        return replace(self, entry=entry)


@dataclass(frozen=True, slots=True)
class OperationalObservationAuditEvent:
    audit_event_id: str
    observation_id: str
    event_type: str
    lifecycle_state: str
    occurred_at: datetime
    actor: str
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "metadata", _safe_metadata(self.metadata))


class OperationalObservationRepository(Protocol):
    def create_record(
        self,
        record: OperationalObservationRecord,
    ) -> OperationalObservationRecord:
        ...

    def update_record(
        self,
        record: OperationalObservationRecord,
    ) -> OperationalObservationRecord:
        ...

    def get_record(
        self,
        observation_id: str,
    ) -> OperationalObservationRecord | None:
        ...

    def list_records(self) -> tuple[OperationalObservationRecord, ...]:
        ...

    def append_audit_event(
        self,
        event: OperationalObservationAuditEvent,
    ) -> OperationalObservationAuditEvent:
        ...

    def list_audit_events(
        self,
        observation_id: str | None = None,
    ) -> tuple[OperationalObservationAuditEvent, ...]:
        ...


class InMemoryOperationalObservationRepository:

    def __init__(self) -> None:
        self._lock = RLock()
        self._records: dict[str, OperationalObservationRecord] = {}
        self._audit_events: list[OperationalObservationAuditEvent] = []

    def create_record(
        self,
        record: OperationalObservationRecord,
    ) -> OperationalObservationRecord:
        with self._lock:
            if record.observation_id in self._records:
                raise ValueError("operational observation record already exists")
            self._records[record.observation_id] = record
            return record

    def update_record(
        self,
        record: OperationalObservationRecord,
    ) -> OperationalObservationRecord:
        with self._lock:
            if record.observation_id not in self._records:
                raise KeyError("operational observation record not found")
            self._records[record.observation_id] = record
            return record

    def get_record(
        self,
        observation_id: str,
    ) -> OperationalObservationRecord | None:
        with self._lock:
            return self._records.get(str(observation_id or "").strip().lower())

    def list_records(self) -> tuple[OperationalObservationRecord, ...]:
        with self._lock:
            return tuple(
                self._records[observation_id]
                for observation_id in sorted(self._records.keys())
            )

    def append_audit_event(
        self,
        event: OperationalObservationAuditEvent,
    ) -> OperationalObservationAuditEvent:
        with self._lock:
            if event.observation_id not in self._records:
                raise KeyError(
                    "operational observation record not found for audit append"
                )
            self._audit_events.append(event)
            return event

    def list_audit_events(
        self,
        observation_id: str | None = None,
    ) -> tuple[OperationalObservationAuditEvent, ...]:
        with self._lock:
            if observation_id is None:
                return tuple(self._audit_events)
            normalized = str(observation_id or "").strip().lower()
            return tuple(
                event
                for event in self._audit_events
                if event.observation_id == normalized
            )


def new_operational_observation_record(
    entry: OperationalObservationEntry,
) -> OperationalObservationRecord:
    return OperationalObservationRecord(entry=entry)


def new_operational_observation_audit_event(
    *,
    observation_id: str,
    event_type: str,
    lifecycle_state: str,
    actor: str,
    metadata: Mapping[str, Any] | None = None,
    now: datetime | None = None,
) -> OperationalObservationAuditEvent:
    timestamp = now or _utc_now()
    return OperationalObservationAuditEvent(
        audit_event_id=(
            f"operational-observation-audit-{observation_id}-{timestamp.timestamp()}"
        ),
        observation_id=observation_id,
        event_type=event_type,
        lifecycle_state=lifecycle_state,
        occurred_at=timestamp,
        actor=actor,
        metadata=_safe_metadata(metadata),
    )


__all__ = [
    "InMemoryOperationalObservationRepository",
    "OperationalObservationAuditEvent",
    "OperationalObservationRecord",
    "OperationalObservationRepository",
    "new_operational_observation_audit_event",
    "new_operational_observation_record",
]
