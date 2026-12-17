from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from threading import RLock
from types import MappingProxyType
from typing import Any, Mapping, Protocol
from uuid import uuid4

from ..firefox_validation.dtos import FirefoxValidationEntry


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _safe_metadata(metadata: Mapping[str, Any] | None) -> Mapping[str, Any]:
    return MappingProxyType(dict(metadata or {}))


@dataclass(frozen=True, slots=True)
class FirefoxValidationRecord:
    entry: FirefoxValidationEntry

    @property
    def validation_id(self) -> str:
        return self.entry.validation_id

    @property
    def lifecycle_state(self) -> str:
        return self.entry.lifecycle_state

    def with_entry(self, entry: FirefoxValidationEntry) -> "FirefoxValidationRecord":
        return replace(self, entry=entry)


@dataclass(frozen=True, slots=True)
class FirefoxValidationAuditEvent:
    audit_event_id: str
    validation_id: str
    orchestration_id: str
    execution_id: str
    event_type: str
    lifecycle_state: str
    occurred_at: datetime
    actor: str
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "metadata", _safe_metadata(self.metadata))


class FirefoxValidationRepository(Protocol):
    def create_record(
        self,
        record: FirefoxValidationRecord,
    ) -> FirefoxValidationRecord:
        ...

    def update_record(
        self,
        record: FirefoxValidationRecord,
    ) -> FirefoxValidationRecord:
        ...

    def get_record(
        self,
        validation_id: str,
    ) -> FirefoxValidationRecord | None:
        ...

    def list_records(self) -> tuple[FirefoxValidationRecord, ...]:
        ...

    def append_audit_event(
        self,
        event: FirefoxValidationAuditEvent,
    ) -> FirefoxValidationAuditEvent:
        ...

    def list_audit_events(
        self,
        validation_id: str | None = None,
    ) -> tuple[FirefoxValidationAuditEvent, ...]:
        ...


class InMemoryFirefoxValidationRepository:

    def __init__(self) -> None:
        self._lock = RLock()
        self._records: dict[str, FirefoxValidationRecord] = {}
        self._audit_events: list[FirefoxValidationAuditEvent] = []

    def create_record(
        self,
        record: FirefoxValidationRecord,
    ) -> FirefoxValidationRecord:
        with self._lock:
            if record.validation_id in self._records:
                raise ValueError("Firefox validation already exists")
            self._records[record.validation_id] = record
            return record

    def update_record(
        self,
        record: FirefoxValidationRecord,
    ) -> FirefoxValidationRecord:
        with self._lock:
            if record.validation_id not in self._records:
                raise KeyError("Firefox validation not found")
            self._records[record.validation_id] = record
            return record

    def get_record(
        self,
        validation_id: str,
    ) -> FirefoxValidationRecord | None:
        with self._lock:
            return self._records.get(str(validation_id or "").strip().lower())

    def list_records(self) -> tuple[FirefoxValidationRecord, ...]:
        with self._lock:
            return tuple(
                self._records[validation_id]
                for validation_id in sorted(self._records.keys())
            )

    def append_audit_event(
        self,
        event: FirefoxValidationAuditEvent,
    ) -> FirefoxValidationAuditEvent:
        with self._lock:
            if event.validation_id not in self._records:
                raise KeyError("Firefox validation not found for audit append")
            self._audit_events.append(event)
            return event

    def list_audit_events(
        self,
        validation_id: str | None = None,
    ) -> tuple[FirefoxValidationAuditEvent, ...]:
        with self._lock:
            if validation_id is None:
                return tuple(self._audit_events)
            normalized = str(validation_id or "").strip().lower()
            return tuple(
                event
                for event in self._audit_events
                if event.validation_id == normalized
            )


def new_firefox_validation_record(
    entry: FirefoxValidationEntry,
) -> FirefoxValidationRecord:
    return FirefoxValidationRecord(entry=entry)


def new_firefox_validation_audit_event(
    *,
    validation_id: str,
    orchestration_id: str,
    execution_id: str,
    event_type: str,
    lifecycle_state: str,
    actor: str,
    metadata: Mapping[str, Any] | None = None,
    now: datetime | None = None,
) -> FirefoxValidationAuditEvent:
    return FirefoxValidationAuditEvent(
        audit_event_id=f"firefox-validation-audit-{uuid4().hex}",
        validation_id=validation_id,
        orchestration_id=orchestration_id,
        execution_id=execution_id,
        event_type=event_type,
        lifecycle_state=lifecycle_state,
        occurred_at=now or _utc_now(),
        actor=actor,
        metadata=_safe_metadata(metadata),
    )


__all__ = [
    "FirefoxValidationAuditEvent",
    "FirefoxValidationRecord",
    "FirefoxValidationRepository",
    "InMemoryFirefoxValidationRepository",
    "new_firefox_validation_audit_event",
    "new_firefox_validation_record",
]
