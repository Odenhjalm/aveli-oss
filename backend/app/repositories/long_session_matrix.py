from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from threading import RLock
from types import MappingProxyType
from typing import Any, Mapping, Protocol

from ..long_session_matrix.dtos import LongSessionMatrixEntry


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _safe_metadata(metadata: Mapping[str, Any] | None) -> Mapping[str, Any]:
    return MappingProxyType(dict(metadata or {}))


@dataclass(frozen=True, slots=True)
class LongSessionMatrixRecord:
    entry: LongSessionMatrixEntry

    @property
    def session_class_id(self) -> str:
        return self.entry.session_class_id

    @property
    def lifecycle_state(self) -> str:
        return self.entry.lifecycle_state

    def with_entry(self, entry: LongSessionMatrixEntry) -> "LongSessionMatrixRecord":
        return replace(self, entry=entry)


@dataclass(frozen=True, slots=True)
class LongSessionMatrixAuditEvent:
    audit_event_id: str
    session_class_id: str
    event_type: str
    lifecycle_state: str
    occurred_at: datetime
    actor: str
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "metadata", _safe_metadata(self.metadata))


class LongSessionMatrixRepository(Protocol):
    def create_record(
        self,
        record: LongSessionMatrixRecord,
    ) -> LongSessionMatrixRecord:
        ...

    def update_record(
        self,
        record: LongSessionMatrixRecord,
    ) -> LongSessionMatrixRecord:
        ...

    def get_record(self, session_class_id: str) -> LongSessionMatrixRecord | None:
        ...

    def list_records(self) -> tuple[LongSessionMatrixRecord, ...]:
        ...

    def append_audit_event(
        self,
        event: LongSessionMatrixAuditEvent,
    ) -> LongSessionMatrixAuditEvent:
        ...

    def list_audit_events(
        self,
        session_class_id: str | None = None,
    ) -> tuple[LongSessionMatrixAuditEvent, ...]:
        ...


class InMemoryLongSessionMatrixRepository:

    def __init__(self) -> None:
        self._lock = RLock()
        self._records: dict[str, LongSessionMatrixRecord] = {}
        self._audit_events: list[LongSessionMatrixAuditEvent] = []

    def create_record(
        self,
        record: LongSessionMatrixRecord,
    ) -> LongSessionMatrixRecord:
        with self._lock:
            if record.session_class_id in self._records:
                raise ValueError("long session matrix record already exists")
            self._records[record.session_class_id] = record
            return record

    def update_record(
        self,
        record: LongSessionMatrixRecord,
    ) -> LongSessionMatrixRecord:
        with self._lock:
            if record.session_class_id not in self._records:
                raise KeyError("long session matrix record not found")
            self._records[record.session_class_id] = record
            return record

    def get_record(self, session_class_id: str) -> LongSessionMatrixRecord | None:
        with self._lock:
            return self._records.get(str(session_class_id or "").strip().lower())

    def list_records(self) -> tuple[LongSessionMatrixRecord, ...]:
        with self._lock:
            return tuple(
                self._records[session_class_id]
                for session_class_id in sorted(self._records.keys())
            )

    def append_audit_event(
        self,
        event: LongSessionMatrixAuditEvent,
    ) -> LongSessionMatrixAuditEvent:
        with self._lock:
            if event.session_class_id not in self._records:
                raise KeyError(
                    "long session matrix record not found for audit append"
                )
            self._audit_events.append(event)
            return event

    def list_audit_events(
        self,
        session_class_id: str | None = None,
    ) -> tuple[LongSessionMatrixAuditEvent, ...]:
        with self._lock:
            if session_class_id is None:
                return tuple(self._audit_events)
            normalized = str(session_class_id or "").strip().lower()
            return tuple(
                event
                for event in self._audit_events
                if event.session_class_id == normalized
            )


def new_long_session_matrix_record(
    entry: LongSessionMatrixEntry,
) -> LongSessionMatrixRecord:
    return LongSessionMatrixRecord(entry=entry)


def new_long_session_matrix_audit_event(
    *,
    session_class_id: str,
    event_type: str,
    lifecycle_state: str,
    actor: str,
    metadata: Mapping[str, Any] | None = None,
    now: datetime | None = None,
) -> LongSessionMatrixAuditEvent:
    timestamp = now or _utc_now()
    return LongSessionMatrixAuditEvent(
        audit_event_id=(
            f"long-session-matrix-audit-{session_class_id}-{timestamp.timestamp()}"
        ),
        session_class_id=session_class_id,
        event_type=event_type,
        lifecycle_state=lifecycle_state,
        occurred_at=timestamp,
        actor=actor,
        metadata=_safe_metadata(metadata),
    )


__all__ = [
    "InMemoryLongSessionMatrixRepository",
    "LongSessionMatrixAuditEvent",
    "LongSessionMatrixRecord",
    "LongSessionMatrixRepository",
    "new_long_session_matrix_audit_event",
    "new_long_session_matrix_record",
]
