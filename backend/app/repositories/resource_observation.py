from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from threading import RLock
from types import MappingProxyType
from typing import Any, Mapping, Protocol

from ..resource_observation.dtos import ResourceObservationEntry


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _safe_metadata(metadata: Mapping[str, Any] | None) -> Mapping[str, Any]:
    return MappingProxyType(dict(metadata or {}))


@dataclass(frozen=True, slots=True)
class ResourceObservationRecord:
    entry: ResourceObservationEntry

    @property
    def resource_observation_id(self) -> str:
        return self.entry.resource_observation_id

    @property
    def lifecycle_state(self) -> str:
        return self.entry.lifecycle_state

    def with_entry(self, entry: ResourceObservationEntry) -> "ResourceObservationRecord":
        return replace(self, entry=entry)


@dataclass(frozen=True, slots=True)
class ResourceObservationAuditEvent:
    audit_event_id: str
    resource_observation_id: str
    event_type: str
    lifecycle_state: str
    occurred_at: datetime
    actor: str
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "metadata", _safe_metadata(self.metadata))


class ResourceObservationRepository(Protocol):
    def create_record(
        self,
        record: ResourceObservationRecord,
    ) -> ResourceObservationRecord:
        ...

    def update_record(
        self,
        record: ResourceObservationRecord,
    ) -> ResourceObservationRecord:
        ...

    def get_record(
        self,
        resource_observation_id: str,
    ) -> ResourceObservationRecord | None:
        ...

    def list_records(self) -> tuple[ResourceObservationRecord, ...]:
        ...

    def append_audit_event(
        self,
        event: ResourceObservationAuditEvent,
    ) -> ResourceObservationAuditEvent:
        ...

    def list_audit_events(
        self,
        resource_observation_id: str | None = None,
    ) -> tuple[ResourceObservationAuditEvent, ...]:
        ...


class InMemoryResourceObservationRepository:

    def __init__(self) -> None:
        self._lock = RLock()
        self._records: dict[str, ResourceObservationRecord] = {}
        self._audit_events: list[ResourceObservationAuditEvent] = []

    def create_record(
        self,
        record: ResourceObservationRecord,
    ) -> ResourceObservationRecord:
        with self._lock:
            if record.resource_observation_id in self._records:
                raise ValueError("resource observation record already exists")
            self._records[record.resource_observation_id] = record
            return record

    def update_record(
        self,
        record: ResourceObservationRecord,
    ) -> ResourceObservationRecord:
        with self._lock:
            if record.resource_observation_id not in self._records:
                raise KeyError("resource observation record not found")
            self._records[record.resource_observation_id] = record
            return record

    def get_record(
        self,
        resource_observation_id: str,
    ) -> ResourceObservationRecord | None:
        with self._lock:
            return self._records.get(
                str(resource_observation_id or "").strip().lower()
            )

    def list_records(self) -> tuple[ResourceObservationRecord, ...]:
        with self._lock:
            return tuple(
                self._records[resource_observation_id]
                for resource_observation_id in sorted(self._records.keys())
            )

    def append_audit_event(
        self,
        event: ResourceObservationAuditEvent,
    ) -> ResourceObservationAuditEvent:
        with self._lock:
            if event.resource_observation_id not in self._records:
                raise KeyError(
                    "resource observation record not found for audit append"
                )
            self._audit_events.append(event)
            return event

    def list_audit_events(
        self,
        resource_observation_id: str | None = None,
    ) -> tuple[ResourceObservationAuditEvent, ...]:
        with self._lock:
            if resource_observation_id is None:
                return tuple(self._audit_events)
            normalized = str(resource_observation_id or "").strip().lower()
            return tuple(
                event
                for event in self._audit_events
                if event.resource_observation_id == normalized
            )


def new_resource_observation_record(
    entry: ResourceObservationEntry,
) -> ResourceObservationRecord:
    return ResourceObservationRecord(entry=entry)


def new_resource_observation_audit_event(
    *,
    resource_observation_id: str,
    event_type: str,
    lifecycle_state: str,
    actor: str,
    metadata: Mapping[str, Any] | None = None,
    now: datetime | None = None,
) -> ResourceObservationAuditEvent:
    timestamp = now or _utc_now()
    return ResourceObservationAuditEvent(
        audit_event_id=(
            f"resource-observation-audit-"
            f"{resource_observation_id}-{timestamp.timestamp()}"
        ),
        resource_observation_id=resource_observation_id,
        event_type=event_type,
        lifecycle_state=lifecycle_state,
        occurred_at=timestamp,
        actor=actor,
        metadata=_safe_metadata(metadata),
    )


__all__ = [
    "InMemoryResourceObservationRepository",
    "ResourceObservationAuditEvent",
    "ResourceObservationRecord",
    "ResourceObservationRepository",
    "new_resource_observation_audit_event",
    "new_resource_observation_record",
]
