from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from threading import RLock
from types import MappingProxyType
from typing import Any, Mapping, Protocol
from uuid import uuid4

from ..webkit_validation.dtos import WebKitValidationEntry


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _safe_metadata(metadata: Mapping[str, Any] | None) -> Mapping[str, Any]:
    return MappingProxyType(dict(metadata or {}))


@dataclass(frozen=True, slots=True)
class WebKitValidationRecord:
    entry: WebKitValidationEntry

    @property
    def validation_id(self) -> str:
        return self.entry.validation_id

    @property
    def lifecycle_state(self) -> str:
        return self.entry.lifecycle_state

    def with_entry(self, entry: WebKitValidationEntry) -> "WebKitValidationRecord":
        return replace(self, entry=entry)


@dataclass(frozen=True, slots=True)
class WebKitValidationAuditEvent:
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


class WebKitValidationRepository(Protocol):
    def create_record(
        self,
        record: WebKitValidationRecord,
    ) -> WebKitValidationRecord:
        ...

    def update_record(
        self,
        record: WebKitValidationRecord,
    ) -> WebKitValidationRecord:
        ...

    def get_record(
        self,
        validation_id: str,
    ) -> WebKitValidationRecord | None:
        ...

    def list_records(self) -> tuple[WebKitValidationRecord, ...]:
        ...

    def append_audit_event(
        self,
        event: WebKitValidationAuditEvent,
    ) -> WebKitValidationAuditEvent:
        ...

    def list_audit_events(
        self,
        validation_id: str | None = None,
    ) -> tuple[WebKitValidationAuditEvent, ...]:
        ...


class InMemoryWebKitValidationRepository:

    def __init__(self) -> None:
        self._lock = RLock()
        self._records: dict[str, WebKitValidationRecord] = {}
        self._audit_events: list[WebKitValidationAuditEvent] = []

    def create_record(
        self,
        record: WebKitValidationRecord,
    ) -> WebKitValidationRecord:
        with self._lock:
            if record.validation_id in self._records:
                raise ValueError("WebKit validation already exists")
            self._records[record.validation_id] = record
            return record

    def update_record(
        self,
        record: WebKitValidationRecord,
    ) -> WebKitValidationRecord:
        with self._lock:
            if record.validation_id not in self._records:
                raise KeyError("WebKit validation not found")
            self._records[record.validation_id] = record
            return record

    def get_record(
        self,
        validation_id: str,
    ) -> WebKitValidationRecord | None:
        with self._lock:
            return self._records.get(str(validation_id or "").strip().lower())

    def list_records(self) -> tuple[WebKitValidationRecord, ...]:
        with self._lock:
            return tuple(
                self._records[validation_id]
                for validation_id in sorted(self._records.keys())
            )

    def append_audit_event(
        self,
        event: WebKitValidationAuditEvent,
    ) -> WebKitValidationAuditEvent:
        with self._lock:
            if event.validation_id not in self._records:
                raise KeyError("WebKit validation not found for audit append")
            self._audit_events.append(event)
            return event

    def list_audit_events(
        self,
        validation_id: str | None = None,
    ) -> tuple[WebKitValidationAuditEvent, ...]:
        with self._lock:
            if validation_id is None:
                return tuple(self._audit_events)
            normalized = str(validation_id or "").strip().lower()
            return tuple(
                event
                for event in self._audit_events
                if event.validation_id == normalized
            )


def new_webkit_validation_record(
    entry: WebKitValidationEntry,
) -> WebKitValidationRecord:
    return WebKitValidationRecord(entry=entry)


def new_webkit_validation_audit_event(
    *,
    validation_id: str,
    orchestration_id: str,
    execution_id: str,
    event_type: str,
    lifecycle_state: str,
    actor: str,
    metadata: Mapping[str, Any] | None = None,
    now: datetime | None = None,
) -> WebKitValidationAuditEvent:
    return WebKitValidationAuditEvent(
        audit_event_id=f"webkit-validation-audit-{uuid4().hex}",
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
    "InMemoryWebKitValidationRepository",
    "WebKitValidationAuditEvent",
    "WebKitValidationRecord",
    "WebKitValidationRepository",
    "new_webkit_validation_audit_event",
    "new_webkit_validation_record",
]
