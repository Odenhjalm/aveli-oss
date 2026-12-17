from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from threading import RLock
from types import MappingProxyType
from typing import Any, Mapping, Protocol

from ..recovery_validation.dtos import RecoveryValidationEntry


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _safe_metadata(metadata: Mapping[str, Any] | None) -> Mapping[str, Any]:
    return MappingProxyType(dict(metadata or {}))


@dataclass(frozen=True, slots=True)
class RecoveryValidationRecord:
    entry: RecoveryValidationEntry

    @property
    def recovery_validation_id(self) -> str:
        return self.entry.recovery_validation_id

    @property
    def lifecycle_state(self) -> str:
        return self.entry.lifecycle_state

    def with_entry(self, entry: RecoveryValidationEntry) -> "RecoveryValidationRecord":
        return replace(self, entry=entry)


@dataclass(frozen=True, slots=True)
class RecoveryValidationAuditEvent:
    audit_event_id: str
    recovery_validation_id: str
    event_type: str
    lifecycle_state: str
    occurred_at: datetime
    actor: str
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "metadata", _safe_metadata(self.metadata))


class RecoveryValidationRepository(Protocol):
    def create_record(
        self,
        record: RecoveryValidationRecord,
    ) -> RecoveryValidationRecord:
        ...

    def update_record(
        self,
        record: RecoveryValidationRecord,
    ) -> RecoveryValidationRecord:
        ...

    def get_record(
        self,
        recovery_validation_id: str,
    ) -> RecoveryValidationRecord | None:
        ...

    def list_records(self) -> tuple[RecoveryValidationRecord, ...]:
        ...

    def append_audit_event(
        self,
        event: RecoveryValidationAuditEvent,
    ) -> RecoveryValidationAuditEvent:
        ...

    def list_audit_events(
        self,
        recovery_validation_id: str | None = None,
    ) -> tuple[RecoveryValidationAuditEvent, ...]:
        ...


class InMemoryRecoveryValidationRepository:

    def __init__(self) -> None:
        self._lock = RLock()
        self._records: dict[str, RecoveryValidationRecord] = {}
        self._audit_events: list[RecoveryValidationAuditEvent] = []

    def create_record(
        self,
        record: RecoveryValidationRecord,
    ) -> RecoveryValidationRecord:
        with self._lock:
            if record.recovery_validation_id in self._records:
                raise ValueError("recovery validation record already exists")
            self._records[record.recovery_validation_id] = record
            return record

    def update_record(
        self,
        record: RecoveryValidationRecord,
    ) -> RecoveryValidationRecord:
        with self._lock:
            if record.recovery_validation_id not in self._records:
                raise KeyError("recovery validation record not found")
            self._records[record.recovery_validation_id] = record
            return record

    def get_record(
        self,
        recovery_validation_id: str,
    ) -> RecoveryValidationRecord | None:
        with self._lock:
            return self._records.get(
                str(recovery_validation_id or "").strip().lower()
            )

    def list_records(self) -> tuple[RecoveryValidationRecord, ...]:
        with self._lock:
            return tuple(
                self._records[recovery_validation_id]
                for recovery_validation_id in sorted(self._records.keys())
            )

    def append_audit_event(
        self,
        event: RecoveryValidationAuditEvent,
    ) -> RecoveryValidationAuditEvent:
        with self._lock:
            if event.recovery_validation_id not in self._records:
                raise KeyError(
                    "recovery validation record not found for audit append"
                )
            self._audit_events.append(event)
            return event

    def list_audit_events(
        self,
        recovery_validation_id: str | None = None,
    ) -> tuple[RecoveryValidationAuditEvent, ...]:
        with self._lock:
            if recovery_validation_id is None:
                return tuple(self._audit_events)
            normalized = str(recovery_validation_id or "").strip().lower()
            return tuple(
                event
                for event in self._audit_events
                if event.recovery_validation_id == normalized
            )


def new_recovery_validation_record(
    entry: RecoveryValidationEntry,
) -> RecoveryValidationRecord:
    return RecoveryValidationRecord(entry=entry)


def new_recovery_validation_audit_event(
    *,
    recovery_validation_id: str,
    event_type: str,
    lifecycle_state: str,
    actor: str,
    metadata: Mapping[str, Any] | None = None,
    now: datetime | None = None,
) -> RecoveryValidationAuditEvent:
    timestamp = now or _utc_now()
    return RecoveryValidationAuditEvent(
        audit_event_id=(
            f"recovery-validation-audit-"
            f"{recovery_validation_id}-{timestamp.timestamp()}"
        ),
        recovery_validation_id=recovery_validation_id,
        event_type=event_type,
        lifecycle_state=lifecycle_state,
        occurred_at=timestamp,
        actor=actor,
        metadata=_safe_metadata(metadata),
    )


__all__ = [
    "InMemoryRecoveryValidationRepository",
    "RecoveryValidationAuditEvent",
    "RecoveryValidationRecord",
    "RecoveryValidationRepository",
    "new_recovery_validation_audit_event",
    "new_recovery_validation_record",
]
