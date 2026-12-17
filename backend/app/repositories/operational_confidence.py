from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from threading import RLock
from types import MappingProxyType
from typing import Any, Mapping, Protocol

from ..operational_confidence.dtos import OperationalConfidenceEntry


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _safe_metadata(metadata: Mapping[str, Any] | None) -> Mapping[str, Any]:
    return MappingProxyType(dict(metadata or {}))


@dataclass(frozen=True, slots=True)
class OperationalConfidenceRecord:
    entry: OperationalConfidenceEntry

    @property
    def operational_confidence_id(self) -> str:
        return self.entry.operational_confidence_id

    @property
    def lifecycle_state(self) -> str:
        return self.entry.lifecycle_state

    def with_entry(
        self,
        entry: OperationalConfidenceEntry,
    ) -> "OperationalConfidenceRecord":
        return replace(self, entry=entry)


@dataclass(frozen=True, slots=True)
class OperationalConfidenceAuditEvent:
    audit_event_id: str
    operational_confidence_id: str
    event_type: str
    lifecycle_state: str
    occurred_at: datetime
    actor: str
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "metadata", _safe_metadata(self.metadata))


class OperationalConfidenceRepository(Protocol):
    def create_record(
        self,
        record: OperationalConfidenceRecord,
    ) -> OperationalConfidenceRecord:
        ...

    def update_record(
        self,
        record: OperationalConfidenceRecord,
    ) -> OperationalConfidenceRecord:
        ...

    def get_record(
        self,
        operational_confidence_id: str,
    ) -> OperationalConfidenceRecord | None:
        ...

    def list_records(self) -> tuple[OperationalConfidenceRecord, ...]:
        ...

    def append_audit_event(
        self,
        event: OperationalConfidenceAuditEvent,
    ) -> OperationalConfidenceAuditEvent:
        ...

    def list_audit_events(
        self,
        operational_confidence_id: str | None = None,
    ) -> tuple[OperationalConfidenceAuditEvent, ...]:
        ...


class InMemoryOperationalConfidenceRepository:

    def __init__(self) -> None:
        self._lock = RLock()
        self._records: dict[str, OperationalConfidenceRecord] = {}
        self._audit_events: list[OperationalConfidenceAuditEvent] = []

    def create_record(
        self,
        record: OperationalConfidenceRecord,
    ) -> OperationalConfidenceRecord:
        with self._lock:
            if record.operational_confidence_id in self._records:
                raise ValueError("operational confidence record already exists")
            self._records[record.operational_confidence_id] = record
            return record

    def update_record(
        self,
        record: OperationalConfidenceRecord,
    ) -> OperationalConfidenceRecord:
        with self._lock:
            if record.operational_confidence_id not in self._records:
                raise KeyError("operational confidence record not found")
            self._records[record.operational_confidence_id] = record
            return record

    def get_record(
        self,
        operational_confidence_id: str,
    ) -> OperationalConfidenceRecord | None:
        with self._lock:
            return self._records.get(
                str(operational_confidence_id or "").strip().lower()
            )

    def list_records(self) -> tuple[OperationalConfidenceRecord, ...]:
        with self._lock:
            return tuple(
                self._records[operational_confidence_id]
                for operational_confidence_id in sorted(self._records.keys())
            )

    def append_audit_event(
        self,
        event: OperationalConfidenceAuditEvent,
    ) -> OperationalConfidenceAuditEvent:
        with self._lock:
            if event.operational_confidence_id not in self._records:
                raise KeyError(
                    "operational confidence record not found for audit append"
                )
            self._audit_events.append(event)
            return event

    def list_audit_events(
        self,
        operational_confidence_id: str | None = None,
    ) -> tuple[OperationalConfidenceAuditEvent, ...]:
        with self._lock:
            if operational_confidence_id is None:
                return tuple(self._audit_events)
            normalized = str(operational_confidence_id or "").strip().lower()
            return tuple(
                event
                for event in self._audit_events
                if event.operational_confidence_id == normalized
            )


def new_operational_confidence_record(
    entry: OperationalConfidenceEntry,
) -> OperationalConfidenceRecord:
    return OperationalConfidenceRecord(entry=entry)


def new_operational_confidence_audit_event(
    *,
    operational_confidence_id: str,
    event_type: str,
    lifecycle_state: str,
    actor: str,
    metadata: Mapping[str, Any] | None = None,
    now: datetime | None = None,
) -> OperationalConfidenceAuditEvent:
    timestamp = now or _utc_now()
    return OperationalConfidenceAuditEvent(
        audit_event_id=(
            f"operational-confidence-audit-"
            f"{operational_confidence_id}-{timestamp.timestamp()}"
        ),
        operational_confidence_id=operational_confidence_id,
        event_type=event_type,
        lifecycle_state=lifecycle_state,
        occurred_at=timestamp,
        actor=actor,
        metadata=_safe_metadata(metadata),
    )


__all__ = [
    "InMemoryOperationalConfidenceRepository",
    "OperationalConfidenceAuditEvent",
    "OperationalConfidenceRecord",
    "OperationalConfidenceRepository",
    "new_operational_confidence_audit_event",
    "new_operational_confidence_record",
]
