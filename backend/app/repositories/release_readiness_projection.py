from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from threading import RLock
from types import MappingProxyType
from typing import Any, Mapping, Protocol

from ..release_readiness_projection.dtos import ReleaseReadinessProjectionEntry


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _safe_metadata(metadata: Mapping[str, Any] | None) -> Mapping[str, Any]:
    return MappingProxyType(dict(metadata or {}))


@dataclass(frozen=True, slots=True)
class ReleaseReadinessProjectionRecord:
    entry: ReleaseReadinessProjectionEntry

    @property
    def release_readiness_projection_id(self) -> str:
        return self.entry.release_readiness_projection_id

    @property
    def lifecycle_state(self) -> str:
        return self.entry.lifecycle_state

    def with_entry(
        self,
        entry: ReleaseReadinessProjectionEntry,
    ) -> "ReleaseReadinessProjectionRecord":
        return replace(self, entry=entry)


@dataclass(frozen=True, slots=True)
class ReleaseReadinessProjectionAuditEvent:
    audit_event_id: str
    release_readiness_projection_id: str
    event_type: str
    lifecycle_state: str
    occurred_at: datetime
    actor: str
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "metadata", _safe_metadata(self.metadata))


class ReleaseReadinessProjectionRepository(Protocol):
    def create_record(
        self,
        record: ReleaseReadinessProjectionRecord,
    ) -> ReleaseReadinessProjectionRecord:
        ...

    def update_record(
        self,
        record: ReleaseReadinessProjectionRecord,
    ) -> ReleaseReadinessProjectionRecord:
        ...

    def get_record(
        self,
        release_readiness_projection_id: str,
    ) -> ReleaseReadinessProjectionRecord | None:
        ...

    def list_records(self) -> tuple[ReleaseReadinessProjectionRecord, ...]:
        ...

    def append_audit_event(
        self,
        event: ReleaseReadinessProjectionAuditEvent,
    ) -> ReleaseReadinessProjectionAuditEvent:
        ...

    def list_audit_events(
        self,
        release_readiness_projection_id: str | None = None,
    ) -> tuple[ReleaseReadinessProjectionAuditEvent, ...]:
        ...


class InMemoryReleaseReadinessProjectionRepository:

    def __init__(self) -> None:
        self._lock = RLock()
        self._records: dict[str, ReleaseReadinessProjectionRecord] = {}
        self._audit_events: list[ReleaseReadinessProjectionAuditEvent] = []

    def create_record(
        self,
        record: ReleaseReadinessProjectionRecord,
    ) -> ReleaseReadinessProjectionRecord:
        with self._lock:
            if record.release_readiness_projection_id in self._records:
                raise ValueError("release readiness projection already exists")
            self._records[record.release_readiness_projection_id] = record
            return record

    def update_record(
        self,
        record: ReleaseReadinessProjectionRecord,
    ) -> ReleaseReadinessProjectionRecord:
        with self._lock:
            if record.release_readiness_projection_id not in self._records:
                raise KeyError("release readiness projection not found")
            self._records[record.release_readiness_projection_id] = record
            return record

    def get_record(
        self,
        release_readiness_projection_id: str,
    ) -> ReleaseReadinessProjectionRecord | None:
        with self._lock:
            return self._records.get(
                str(release_readiness_projection_id or "").strip().lower()
            )

    def list_records(self) -> tuple[ReleaseReadinessProjectionRecord, ...]:
        with self._lock:
            return tuple(
                self._records[projection_id]
                for projection_id in sorted(self._records.keys())
            )

    def append_audit_event(
        self,
        event: ReleaseReadinessProjectionAuditEvent,
    ) -> ReleaseReadinessProjectionAuditEvent:
        with self._lock:
            if event.release_readiness_projection_id not in self._records:
                raise KeyError(
                    "release readiness projection not found for audit append"
                )
            self._audit_events.append(event)
            return event

    def list_audit_events(
        self,
        release_readiness_projection_id: str | None = None,
    ) -> tuple[ReleaseReadinessProjectionAuditEvent, ...]:
        with self._lock:
            if release_readiness_projection_id is None:
                return tuple(self._audit_events)
            normalized = str(release_readiness_projection_id or "").strip().lower()
            return tuple(
                event
                for event in self._audit_events
                if event.release_readiness_projection_id == normalized
            )


def new_release_readiness_projection_record(
    entry: ReleaseReadinessProjectionEntry,
) -> ReleaseReadinessProjectionRecord:
    return ReleaseReadinessProjectionRecord(entry=entry)


def new_release_readiness_projection_audit_event(
    *,
    release_readiness_projection_id: str,
    event_type: str,
    lifecycle_state: str,
    actor: str,
    metadata: Mapping[str, Any] | None = None,
    now: datetime | None = None,
) -> ReleaseReadinessProjectionAuditEvent:
    timestamp = now or _utc_now()
    return ReleaseReadinessProjectionAuditEvent(
        audit_event_id=(
            "release-readiness-projection-audit-"
            f"{release_readiness_projection_id}-{timestamp.timestamp()}"
        ),
        release_readiness_projection_id=release_readiness_projection_id,
        event_type=event_type,
        lifecycle_state=lifecycle_state,
        occurred_at=timestamp,
        actor=actor,
        metadata=_safe_metadata(metadata),
    )


__all__ = [
    "InMemoryReleaseReadinessProjectionRepository",
    "ReleaseReadinessProjectionAuditEvent",
    "ReleaseReadinessProjectionRecord",
    "ReleaseReadinessProjectionRepository",
    "new_release_readiness_projection_audit_event",
    "new_release_readiness_projection_record",
]
