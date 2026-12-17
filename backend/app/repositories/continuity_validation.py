from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from threading import RLock
from types import MappingProxyType
from typing import Any, Mapping, Protocol

from ..continuity_validation.dtos import ContinuityValidationEntry


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _safe_metadata(metadata: Mapping[str, Any] | None) -> Mapping[str, Any]:
    return MappingProxyType(dict(metadata or {}))


@dataclass(frozen=True, slots=True)
class ContinuityValidationRecord:
    entry: ContinuityValidationEntry

    @property
    def continuity_validation_id(self) -> str:
        return self.entry.continuity_validation_id

    @property
    def lifecycle_state(self) -> str:
        return self.entry.lifecycle_state

    def with_entry(self, entry: ContinuityValidationEntry) -> "ContinuityValidationRecord":
        return replace(self, entry=entry)


@dataclass(frozen=True, slots=True)
class ContinuityValidationAuditEvent:
    audit_event_id: str
    continuity_validation_id: str
    event_type: str
    lifecycle_state: str
    occurred_at: datetime
    actor: str
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "metadata", _safe_metadata(self.metadata))


class ContinuityValidationRepository(Protocol):
    def create_record(
        self,
        record: ContinuityValidationRecord,
    ) -> ContinuityValidationRecord:
        ...

    def update_record(
        self,
        record: ContinuityValidationRecord,
    ) -> ContinuityValidationRecord:
        ...

    def get_record(
        self,
        continuity_validation_id: str,
    ) -> ContinuityValidationRecord | None:
        ...

    def list_records(self) -> tuple[ContinuityValidationRecord, ...]:
        ...

    def append_audit_event(
        self,
        event: ContinuityValidationAuditEvent,
    ) -> ContinuityValidationAuditEvent:
        ...

    def list_audit_events(
        self,
        continuity_validation_id: str | None = None,
    ) -> tuple[ContinuityValidationAuditEvent, ...]:
        ...


class InMemoryContinuityValidationRepository:

    def __init__(self) -> None:
        self._lock = RLock()
        self._records: dict[str, ContinuityValidationRecord] = {}
        self._audit_events: list[ContinuityValidationAuditEvent] = []

    def create_record(
        self,
        record: ContinuityValidationRecord,
    ) -> ContinuityValidationRecord:
        with self._lock:
            if record.continuity_validation_id in self._records:
                raise ValueError("continuity validation record already exists")
            self._records[record.continuity_validation_id] = record
            return record

    def update_record(
        self,
        record: ContinuityValidationRecord,
    ) -> ContinuityValidationRecord:
        with self._lock:
            if record.continuity_validation_id not in self._records:
                raise KeyError("continuity validation record not found")
            self._records[record.continuity_validation_id] = record
            return record

    def get_record(
        self,
        continuity_validation_id: str,
    ) -> ContinuityValidationRecord | None:
        with self._lock:
            return self._records.get(
                str(continuity_validation_id or "").strip().lower()
            )

    def list_records(self) -> tuple[ContinuityValidationRecord, ...]:
        with self._lock:
            return tuple(
                self._records[continuity_validation_id]
                for continuity_validation_id in sorted(self._records.keys())
            )

    def append_audit_event(
        self,
        event: ContinuityValidationAuditEvent,
    ) -> ContinuityValidationAuditEvent:
        with self._lock:
            if event.continuity_validation_id not in self._records:
                raise KeyError(
                    "continuity validation record not found for audit append"
                )
            self._audit_events.append(event)
            return event

    def list_audit_events(
        self,
        continuity_validation_id: str | None = None,
    ) -> tuple[ContinuityValidationAuditEvent, ...]:
        with self._lock:
            if continuity_validation_id is None:
                return tuple(self._audit_events)
            normalized = str(continuity_validation_id or "").strip().lower()
            return tuple(
                event
                for event in self._audit_events
                if event.continuity_validation_id == normalized
            )


def new_continuity_validation_record(
    entry: ContinuityValidationEntry,
) -> ContinuityValidationRecord:
    return ContinuityValidationRecord(entry=entry)


def new_continuity_validation_audit_event(
    *,
    continuity_validation_id: str,
    event_type: str,
    lifecycle_state: str,
    actor: str,
    metadata: Mapping[str, Any] | None = None,
    now: datetime | None = None,
) -> ContinuityValidationAuditEvent:
    timestamp = now or _utc_now()
    return ContinuityValidationAuditEvent(
        audit_event_id=(
            f"continuity-validation-audit-"
            f"{continuity_validation_id}-{timestamp.timestamp()}"
        ),
        continuity_validation_id=continuity_validation_id,
        event_type=event_type,
        lifecycle_state=lifecycle_state,
        occurred_at=timestamp,
        actor=actor,
        metadata=_safe_metadata(metadata),
    )


__all__ = [
    "ContinuityValidationAuditEvent",
    "ContinuityValidationRecord",
    "ContinuityValidationRepository",
    "InMemoryContinuityValidationRepository",
    "new_continuity_validation_audit_event",
    "new_continuity_validation_record",
]
