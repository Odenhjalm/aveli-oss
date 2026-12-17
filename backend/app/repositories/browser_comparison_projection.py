from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from threading import RLock
from types import MappingProxyType
from typing import Any, Mapping, Protocol
from uuid import uuid4

from ..browser_comparison_projection.dtos import (
    BrowserComparisonEntry,
    SupportProjectionEntry,
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _safe_metadata(metadata: Mapping[str, Any] | None) -> Mapping[str, Any]:
    return MappingProxyType(dict(metadata or {}))


@dataclass(frozen=True, slots=True)
class BrowserComparisonRecord:
    entry: BrowserComparisonEntry

    @property
    def comparison_id(self) -> str:
        return self.entry.comparison_id

    @property
    def lifecycle_state(self) -> str:
        return self.entry.lifecycle_state

    def with_entry(self, entry: BrowserComparisonEntry) -> "BrowserComparisonRecord":
        return replace(self, entry=entry)


@dataclass(frozen=True, slots=True)
class SupportProjectionRecord:
    entry: SupportProjectionEntry

    @property
    def projection_id(self) -> str:
        return self.entry.projection_id

    @property
    def lifecycle_state(self) -> str:
        return self.entry.lifecycle_state

    def with_entry(self, entry: SupportProjectionEntry) -> "SupportProjectionRecord":
        return replace(self, entry=entry)


@dataclass(frozen=True, slots=True)
class BrowserComparisonAuditEvent:
    audit_event_id: str
    comparison_id: str
    orchestration_id: str
    event_type: str
    lifecycle_state: str
    occurred_at: datetime
    actor: str
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "metadata", _safe_metadata(self.metadata))


@dataclass(frozen=True, slots=True)
class SupportProjectionAuditEvent:
    audit_event_id: str
    projection_id: str
    comparison_id: str
    event_type: str
    lifecycle_state: str
    occurred_at: datetime
    actor: str
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "metadata", _safe_metadata(self.metadata))


class BrowserComparisonRepository(Protocol):
    def create_record(
        self,
        record: BrowserComparisonRecord,
    ) -> BrowserComparisonRecord:
        ...

    def update_record(
        self,
        record: BrowserComparisonRecord,
    ) -> BrowserComparisonRecord:
        ...

    def get_record(
        self,
        comparison_id: str,
    ) -> BrowserComparisonRecord | None:
        ...

    def list_records(self) -> tuple[BrowserComparisonRecord, ...]:
        ...

    def append_audit_event(
        self,
        event: BrowserComparisonAuditEvent,
    ) -> BrowserComparisonAuditEvent:
        ...

    def list_audit_events(
        self,
        comparison_id: str | None = None,
    ) -> tuple[BrowserComparisonAuditEvent, ...]:
        ...


class SupportProjectionRepository(Protocol):
    def create_record(
        self,
        record: SupportProjectionRecord,
    ) -> SupportProjectionRecord:
        ...

    def update_record(
        self,
        record: SupportProjectionRecord,
    ) -> SupportProjectionRecord:
        ...

    def get_record(
        self,
        projection_id: str,
    ) -> SupportProjectionRecord | None:
        ...

    def list_records(self) -> tuple[SupportProjectionRecord, ...]:
        ...

    def append_audit_event(
        self,
        event: SupportProjectionAuditEvent,
    ) -> SupportProjectionAuditEvent:
        ...

    def list_audit_events(
        self,
        projection_id: str | None = None,
    ) -> tuple[SupportProjectionAuditEvent, ...]:
        ...


class InMemoryBrowserComparisonRepository:

    def __init__(self) -> None:
        self._lock = RLock()
        self._records: dict[str, BrowserComparisonRecord] = {}
        self._audit_events: list[BrowserComparisonAuditEvent] = []

    def create_record(
        self,
        record: BrowserComparisonRecord,
    ) -> BrowserComparisonRecord:
        with self._lock:
            if record.comparison_id in self._records:
                raise ValueError("browser comparison already exists")
            self._records[record.comparison_id] = record
            return record

    def update_record(
        self,
        record: BrowserComparisonRecord,
    ) -> BrowserComparisonRecord:
        with self._lock:
            if record.comparison_id not in self._records:
                raise KeyError("browser comparison not found")
            self._records[record.comparison_id] = record
            return record

    def get_record(self, comparison_id: str) -> BrowserComparisonRecord | None:
        with self._lock:
            return self._records.get(str(comparison_id or "").strip().lower())

    def list_records(self) -> tuple[BrowserComparisonRecord, ...]:
        with self._lock:
            return tuple(
                self._records[comparison_id]
                for comparison_id in sorted(self._records.keys())
            )

    def append_audit_event(
        self,
        event: BrowserComparisonAuditEvent,
    ) -> BrowserComparisonAuditEvent:
        with self._lock:
            if event.comparison_id not in self._records:
                raise KeyError("browser comparison not found for audit append")
            self._audit_events.append(event)
            return event

    def list_audit_events(
        self,
        comparison_id: str | None = None,
    ) -> tuple[BrowserComparisonAuditEvent, ...]:
        with self._lock:
            if comparison_id is None:
                return tuple(self._audit_events)
            normalized = str(comparison_id or "").strip().lower()
            return tuple(
                event
                for event in self._audit_events
                if event.comparison_id == normalized
            )


class InMemorySupportProjectionRepository:

    def __init__(self) -> None:
        self._lock = RLock()
        self._records: dict[str, SupportProjectionRecord] = {}
        self._audit_events: list[SupportProjectionAuditEvent] = []

    def create_record(
        self,
        record: SupportProjectionRecord,
    ) -> SupportProjectionRecord:
        with self._lock:
            if record.projection_id in self._records:
                raise ValueError("support projection already exists")
            self._records[record.projection_id] = record
            return record

    def update_record(
        self,
        record: SupportProjectionRecord,
    ) -> SupportProjectionRecord:
        with self._lock:
            if record.projection_id not in self._records:
                raise KeyError("support projection not found")
            self._records[record.projection_id] = record
            return record

    def get_record(self, projection_id: str) -> SupportProjectionRecord | None:
        with self._lock:
            return self._records.get(str(projection_id or "").strip().lower())

    def list_records(self) -> tuple[SupportProjectionRecord, ...]:
        with self._lock:
            return tuple(
                self._records[projection_id]
                for projection_id in sorted(self._records.keys())
            )

    def append_audit_event(
        self,
        event: SupportProjectionAuditEvent,
    ) -> SupportProjectionAuditEvent:
        with self._lock:
            if event.projection_id not in self._records:
                raise KeyError("support projection not found for audit append")
            self._audit_events.append(event)
            return event

    def list_audit_events(
        self,
        projection_id: str | None = None,
    ) -> tuple[SupportProjectionAuditEvent, ...]:
        with self._lock:
            if projection_id is None:
                return tuple(self._audit_events)
            normalized = str(projection_id or "").strip().lower()
            return tuple(
                event
                for event in self._audit_events
                if event.projection_id == normalized
            )


def new_browser_comparison_record(
    entry: BrowserComparisonEntry,
) -> BrowserComparisonRecord:
    return BrowserComparisonRecord(entry=entry)


def new_support_projection_record(
    entry: SupportProjectionEntry,
) -> SupportProjectionRecord:
    return SupportProjectionRecord(entry=entry)


def new_browser_comparison_audit_event(
    *,
    comparison_id: str,
    orchestration_id: str,
    event_type: str,
    lifecycle_state: str,
    actor: str,
    metadata: Mapping[str, Any] | None = None,
    now: datetime | None = None,
) -> BrowserComparisonAuditEvent:
    return BrowserComparisonAuditEvent(
        audit_event_id=f"browser-comparison-audit-{uuid4().hex}",
        comparison_id=comparison_id,
        orchestration_id=orchestration_id,
        event_type=event_type,
        lifecycle_state=lifecycle_state,
        occurred_at=now or _utc_now(),
        actor=actor,
        metadata=_safe_metadata(metadata),
    )


def new_support_projection_audit_event(
    *,
    projection_id: str,
    comparison_id: str,
    event_type: str,
    lifecycle_state: str,
    actor: str,
    metadata: Mapping[str, Any] | None = None,
    now: datetime | None = None,
) -> SupportProjectionAuditEvent:
    return SupportProjectionAuditEvent(
        audit_event_id=f"support-projection-audit-{uuid4().hex}",
        projection_id=projection_id,
        comparison_id=comparison_id,
        event_type=event_type,
        lifecycle_state=lifecycle_state,
        occurred_at=now or _utc_now(),
        actor=actor,
        metadata=_safe_metadata(metadata),
    )


__all__ = [
    "BrowserComparisonAuditEvent",
    "BrowserComparisonRecord",
    "BrowserComparisonRepository",
    "InMemoryBrowserComparisonRepository",
    "InMemorySupportProjectionRepository",
    "SupportProjectionAuditEvent",
    "SupportProjectionRecord",
    "SupportProjectionRepository",
    "new_browser_comparison_audit_event",
    "new_browser_comparison_record",
    "new_support_projection_audit_event",
    "new_support_projection_record",
]
