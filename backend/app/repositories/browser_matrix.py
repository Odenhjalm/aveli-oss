from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from threading import RLock
from types import MappingProxyType
from typing import Any, Mapping, Protocol

from ..browser_matrix.dtos import BrowserMatrixEntry


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _safe_metadata(metadata: Mapping[str, Any] | None) -> Mapping[str, Any]:
    return MappingProxyType(dict(metadata or {}))


@dataclass(frozen=True, slots=True)
class BrowserMatrixRecord:
    entry: BrowserMatrixEntry

    @property
    def browser_id(self) -> str:
        return self.entry.browser_id

    @property
    def lifecycle_state(self) -> str:
        return self.entry.lifecycle_state

    def with_entry(self, entry: BrowserMatrixEntry) -> "BrowserMatrixRecord":
        return replace(self, entry=entry)


@dataclass(frozen=True, slots=True)
class BrowserMatrixAuditEvent:
    audit_event_id: str
    browser_id: str
    event_type: str
    lifecycle_state: str
    occurred_at: datetime
    actor: str
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "metadata", _safe_metadata(self.metadata))


class BrowserMatrixRepository(Protocol):
    def create_record(self, record: BrowserMatrixRecord) -> BrowserMatrixRecord:
        ...

    def update_record(self, record: BrowserMatrixRecord) -> BrowserMatrixRecord:
        ...

    def get_record(self, browser_id: str) -> BrowserMatrixRecord | None:
        ...

    def list_records(self) -> tuple[BrowserMatrixRecord, ...]:
        ...

    def append_audit_event(
        self,
        event: BrowserMatrixAuditEvent,
    ) -> BrowserMatrixAuditEvent:
        ...

    def list_audit_events(
        self,
        browser_id: str | None = None,
    ) -> tuple[BrowserMatrixAuditEvent, ...]:
        ...


class InMemoryBrowserMatrixRepository:

    def __init__(self) -> None:
        self._lock = RLock()
        self._records: dict[str, BrowserMatrixRecord] = {}
        self._audit_events: list[BrowserMatrixAuditEvent] = []

    def create_record(self, record: BrowserMatrixRecord) -> BrowserMatrixRecord:
        with self._lock:
            if record.browser_id in self._records:
                raise ValueError("browser matrix record already exists")
            self._records[record.browser_id] = record
            return record

    def update_record(self, record: BrowserMatrixRecord) -> BrowserMatrixRecord:
        with self._lock:
            if record.browser_id not in self._records:
                raise KeyError("browser matrix record not found")
            self._records[record.browser_id] = record
            return record

    def get_record(self, browser_id: str) -> BrowserMatrixRecord | None:
        with self._lock:
            return self._records.get(str(browser_id or "").strip().lower())

    def list_records(self) -> tuple[BrowserMatrixRecord, ...]:
        with self._lock:
            return tuple(
                self._records[browser_id]
                for browser_id in sorted(self._records.keys())
            )

    def append_audit_event(
        self,
        event: BrowserMatrixAuditEvent,
    ) -> BrowserMatrixAuditEvent:
        with self._lock:
            if event.browser_id not in self._records:
                raise KeyError("browser matrix record not found for audit append")
            self._audit_events.append(event)
            return event

    def list_audit_events(
        self,
        browser_id: str | None = None,
    ) -> tuple[BrowserMatrixAuditEvent, ...]:
        with self._lock:
            if browser_id is None:
                return tuple(self._audit_events)
            normalized = str(browser_id or "").strip().lower()
            return tuple(
                event for event in self._audit_events if event.browser_id == normalized
            )


def new_browser_matrix_record(entry: BrowserMatrixEntry) -> BrowserMatrixRecord:
    return BrowserMatrixRecord(entry=entry)


def new_browser_matrix_audit_event(
    *,
    browser_id: str,
    event_type: str,
    lifecycle_state: str,
    actor: str,
    metadata: Mapping[str, Any] | None = None,
    now: datetime | None = None,
) -> BrowserMatrixAuditEvent:
    return BrowserMatrixAuditEvent(
        audit_event_id=f"browser-matrix-audit-{browser_id}-{(now or _utc_now()).timestamp()}",
        browser_id=browser_id,
        event_type=event_type,
        lifecycle_state=lifecycle_state,
        occurred_at=now or _utc_now(),
        actor=actor,
        metadata=_safe_metadata(metadata),
    )


__all__ = [
    "BrowserMatrixAuditEvent",
    "BrowserMatrixRecord",
    "BrowserMatrixRepository",
    "InMemoryBrowserMatrixRepository",
    "new_browser_matrix_audit_event",
    "new_browser_matrix_record",
]
