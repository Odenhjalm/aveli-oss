from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from threading import RLock
from types import MappingProxyType
from typing import Any, Mapping, Protocol
from uuid import uuid4

from ..cross_browser_evidence.dtos import CrossBrowserEvidenceCompositionEntry


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _safe_metadata(metadata: Mapping[str, Any] | None) -> Mapping[str, Any]:
    return MappingProxyType(dict(metadata or {}))


@dataclass(frozen=True, slots=True)
class CrossBrowserEvidenceRecord:
    entry: CrossBrowserEvidenceCompositionEntry

    @property
    def composition_id(self) -> str:
        return self.entry.composition_id

    @property
    def lifecycle_state(self) -> str:
        return self.entry.lifecycle_state

    def with_entry(
        self,
        entry: CrossBrowserEvidenceCompositionEntry,
    ) -> "CrossBrowserEvidenceRecord":
        return replace(self, entry=entry)


@dataclass(frozen=True, slots=True)
class CrossBrowserEvidenceAuditEvent:
    audit_event_id: str
    composition_id: str
    orchestration_id: str
    execution_id: str
    event_type: str
    lifecycle_state: str
    occurred_at: datetime
    actor: str
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "metadata", _safe_metadata(self.metadata))


class CrossBrowserEvidenceRepository(Protocol):
    def create_record(
        self,
        record: CrossBrowserEvidenceRecord,
    ) -> CrossBrowserEvidenceRecord:
        ...

    def update_record(
        self,
        record: CrossBrowserEvidenceRecord,
    ) -> CrossBrowserEvidenceRecord:
        ...

    def get_record(
        self,
        composition_id: str,
    ) -> CrossBrowserEvidenceRecord | None:
        ...

    def list_records(self) -> tuple[CrossBrowserEvidenceRecord, ...]:
        ...

    def list_records_by_correlation_key(
        self,
        correlation_key: str,
    ) -> tuple[CrossBrowserEvidenceRecord, ...]:
        ...

    def append_audit_event(
        self,
        event: CrossBrowserEvidenceAuditEvent,
    ) -> CrossBrowserEvidenceAuditEvent:
        ...

    def list_audit_events(
        self,
        composition_id: str | None = None,
    ) -> tuple[CrossBrowserEvidenceAuditEvent, ...]:
        ...


class InMemoryCrossBrowserEvidenceRepository:

    def __init__(self) -> None:
        self._lock = RLock()
        self._records: dict[str, CrossBrowserEvidenceRecord] = {}
        self._audit_events: list[CrossBrowserEvidenceAuditEvent] = []

    def create_record(
        self,
        record: CrossBrowserEvidenceRecord,
    ) -> CrossBrowserEvidenceRecord:
        with self._lock:
            if record.composition_id in self._records:
                raise ValueError("cross-browser evidence composition already exists")
            self._records[record.composition_id] = record
            return record

    def update_record(
        self,
        record: CrossBrowserEvidenceRecord,
    ) -> CrossBrowserEvidenceRecord:
        with self._lock:
            if record.composition_id not in self._records:
                raise KeyError("cross-browser evidence composition not found")
            self._records[record.composition_id] = record
            return record

    def get_record(
        self,
        composition_id: str,
    ) -> CrossBrowserEvidenceRecord | None:
        with self._lock:
            return self._records.get(str(composition_id or "").strip().lower())

    def list_records(self) -> tuple[CrossBrowserEvidenceRecord, ...]:
        with self._lock:
            return tuple(
                self._records[composition_id]
                for composition_id in sorted(self._records.keys())
            )

    def list_records_by_correlation_key(
        self,
        correlation_key: str,
    ) -> tuple[CrossBrowserEvidenceRecord, ...]:
        normalized = str(correlation_key or "").strip().lower()
        with self._lock:
            return tuple(
                record
                for record in self.list_records()
                if record.entry.correlation_key == normalized
            )

    def append_audit_event(
        self,
        event: CrossBrowserEvidenceAuditEvent,
    ) -> CrossBrowserEvidenceAuditEvent:
        with self._lock:
            if event.composition_id not in self._records:
                raise KeyError(
                    "cross-browser evidence composition not found for audit append"
                )
            self._audit_events.append(event)
            return event

    def list_audit_events(
        self,
        composition_id: str | None = None,
    ) -> tuple[CrossBrowserEvidenceAuditEvent, ...]:
        with self._lock:
            if composition_id is None:
                return tuple(self._audit_events)
            normalized = str(composition_id or "").strip().lower()
            return tuple(
                event
                for event in self._audit_events
                if event.composition_id == normalized
            )


def new_cross_browser_evidence_record(
    entry: CrossBrowserEvidenceCompositionEntry,
) -> CrossBrowserEvidenceRecord:
    return CrossBrowserEvidenceRecord(entry=entry)


def new_cross_browser_evidence_audit_event(
    *,
    composition_id: str,
    orchestration_id: str,
    execution_id: str,
    event_type: str,
    lifecycle_state: str,
    actor: str,
    metadata: Mapping[str, Any] | None = None,
    now: datetime | None = None,
) -> CrossBrowserEvidenceAuditEvent:
    return CrossBrowserEvidenceAuditEvent(
        audit_event_id=f"cross-browser-evidence-audit-{uuid4().hex}",
        composition_id=composition_id,
        orchestration_id=orchestration_id,
        execution_id=execution_id,
        event_type=event_type,
        lifecycle_state=lifecycle_state,
        occurred_at=now or _utc_now(),
        actor=actor,
        metadata=_safe_metadata(metadata),
    )


__all__ = [
    "CrossBrowserEvidenceAuditEvent",
    "CrossBrowserEvidenceRecord",
    "CrossBrowserEvidenceRepository",
    "InMemoryCrossBrowserEvidenceRepository",
    "new_cross_browser_evidence_audit_event",
    "new_cross_browser_evidence_record",
]
