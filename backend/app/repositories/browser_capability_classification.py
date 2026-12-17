from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from threading import RLock
from types import MappingProxyType
from typing import Any, Mapping, Protocol
from uuid import uuid4

from ..browser_capability_classification.dtos import (
    BrowserCapabilityClassificationEntry,
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _safe_metadata(metadata: Mapping[str, Any] | None) -> Mapping[str, Any]:
    return MappingProxyType(dict(metadata or {}))


@dataclass(frozen=True, slots=True)
class BrowserCapabilityClassificationRecord:
    entry: BrowserCapabilityClassificationEntry

    @property
    def classification_id(self) -> str:
        return self.entry.classification_id

    @property
    def lifecycle_state(self) -> str:
        return self.entry.lifecycle_state

    def with_entry(
        self,
        entry: BrowserCapabilityClassificationEntry,
    ) -> "BrowserCapabilityClassificationRecord":
        return replace(self, entry=entry)


@dataclass(frozen=True, slots=True)
class BrowserCapabilityClassificationAuditEvent:
    audit_event_id: str
    classification_id: str
    orchestration_id: str
    execution_id: str
    event_type: str
    lifecycle_state: str
    occurred_at: datetime
    actor: str
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "metadata", _safe_metadata(self.metadata))


class BrowserCapabilityClassificationRepository(Protocol):
    def create_record(
        self,
        record: BrowserCapabilityClassificationRecord,
    ) -> BrowserCapabilityClassificationRecord:
        ...

    def update_record(
        self,
        record: BrowserCapabilityClassificationRecord,
    ) -> BrowserCapabilityClassificationRecord:
        ...

    def get_record(
        self,
        classification_id: str,
    ) -> BrowserCapabilityClassificationRecord | None:
        ...

    def list_records(self) -> tuple[BrowserCapabilityClassificationRecord, ...]:
        ...

    def append_audit_event(
        self,
        event: BrowserCapabilityClassificationAuditEvent,
    ) -> BrowserCapabilityClassificationAuditEvent:
        ...

    def list_audit_events(
        self,
        classification_id: str | None = None,
    ) -> tuple[BrowserCapabilityClassificationAuditEvent, ...]:
        ...


class InMemoryBrowserCapabilityClassificationRepository:

    def __init__(self) -> None:
        self._lock = RLock()
        self._records: dict[str, BrowserCapabilityClassificationRecord] = {}
        self._audit_events: list[BrowserCapabilityClassificationAuditEvent] = []

    def create_record(
        self,
        record: BrowserCapabilityClassificationRecord,
    ) -> BrowserCapabilityClassificationRecord:
        with self._lock:
            if record.classification_id in self._records:
                raise ValueError("browser capability classification already exists")
            self._records[record.classification_id] = record
            return record

    def update_record(
        self,
        record: BrowserCapabilityClassificationRecord,
    ) -> BrowserCapabilityClassificationRecord:
        with self._lock:
            if record.classification_id not in self._records:
                raise KeyError("browser capability classification not found")
            self._records[record.classification_id] = record
            return record

    def get_record(
        self,
        classification_id: str,
    ) -> BrowserCapabilityClassificationRecord | None:
        with self._lock:
            return self._records.get(str(classification_id or "").strip().lower())

    def list_records(self) -> tuple[BrowserCapabilityClassificationRecord, ...]:
        with self._lock:
            return tuple(
                self._records[classification_id]
                for classification_id in sorted(self._records.keys())
            )

    def append_audit_event(
        self,
        event: BrowserCapabilityClassificationAuditEvent,
    ) -> BrowserCapabilityClassificationAuditEvent:
        with self._lock:
            if event.classification_id not in self._records:
                raise KeyError(
                    "browser capability classification not found for audit append"
                )
            self._audit_events.append(event)
            return event

    def list_audit_events(
        self,
        classification_id: str | None = None,
    ) -> tuple[BrowserCapabilityClassificationAuditEvent, ...]:
        with self._lock:
            if classification_id is None:
                return tuple(self._audit_events)
            normalized = str(classification_id or "").strip().lower()
            return tuple(
                event
                for event in self._audit_events
                if event.classification_id == normalized
            )


def new_browser_capability_classification_record(
    entry: BrowserCapabilityClassificationEntry,
) -> BrowserCapabilityClassificationRecord:
    return BrowserCapabilityClassificationRecord(entry=entry)


def new_browser_capability_classification_audit_event(
    *,
    classification_id: str,
    orchestration_id: str,
    execution_id: str,
    event_type: str,
    lifecycle_state: str,
    actor: str,
    metadata: Mapping[str, Any] | None = None,
    now: datetime | None = None,
) -> BrowserCapabilityClassificationAuditEvent:
    return BrowserCapabilityClassificationAuditEvent(
        audit_event_id=f"browser-capability-classification-audit-{uuid4().hex}",
        classification_id=classification_id,
        orchestration_id=orchestration_id,
        execution_id=execution_id,
        event_type=event_type,
        lifecycle_state=lifecycle_state,
        occurred_at=now or _utc_now(),
        actor=actor,
        metadata=_safe_metadata(metadata),
    )


__all__ = [
    "BrowserCapabilityClassificationAuditEvent",
    "BrowserCapabilityClassificationRecord",
    "BrowserCapabilityClassificationRepository",
    "InMemoryBrowserCapabilityClassificationRepository",
    "new_browser_capability_classification_audit_event",
    "new_browser_capability_classification_record",
]
