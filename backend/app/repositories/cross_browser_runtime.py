from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from threading import RLock
from types import MappingProxyType
from typing import Any, Mapping, Protocol
from uuid import uuid4

from ..cross_browser_runtime.dtos import (
    CrossBrowserExecutionRecord,
    CrossBrowserOrchestrationContext,
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _safe_metadata(metadata: Mapping[str, Any] | None) -> Mapping[str, Any]:
    return MappingProxyType(dict(metadata or {}))


@dataclass(frozen=True, slots=True)
class CrossBrowserOrchestrationRecord:
    context: CrossBrowserOrchestrationContext
    lifecycle_state: str
    created_at: datetime
    updated_at: datetime
    executions: tuple[CrossBrowserExecutionRecord, ...] = ()
    metadata: Mapping[str, Any] = field(default_factory=dict)

    @property
    def orchestration_id(self) -> str:
        return self.context.orchestration_id

    def with_state(
        self,
        lifecycle_state: str,
        *,
        updated_at: datetime | None = None,
        executions: tuple[CrossBrowserExecutionRecord, ...] | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> "CrossBrowserOrchestrationRecord":
        return replace(
            self,
            lifecycle_state=lifecycle_state,
            updated_at=updated_at or _utc_now(),
            executions=executions if executions is not None else self.executions,
            metadata=_safe_metadata(metadata if metadata is not None else self.metadata),
        )


@dataclass(frozen=True, slots=True)
class CrossBrowserRuntimeAuditEvent:
    audit_event_id: str
    orchestration_id: str
    event_type: str
    lifecycle_state: str
    occurred_at: datetime
    actor: str
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "metadata", _safe_metadata(self.metadata))


class CrossBrowserRuntimeRepository(Protocol):
    def create_record(
        self,
        record: CrossBrowserOrchestrationRecord,
    ) -> CrossBrowserOrchestrationRecord:
        ...

    def update_record(
        self,
        record: CrossBrowserOrchestrationRecord,
    ) -> CrossBrowserOrchestrationRecord:
        ...

    def get_record(
        self,
        orchestration_id: str,
    ) -> CrossBrowserOrchestrationRecord | None:
        ...

    def list_records(self) -> tuple[CrossBrowserOrchestrationRecord, ...]:
        ...

    def append_audit_event(
        self,
        event: CrossBrowserRuntimeAuditEvent,
    ) -> CrossBrowserRuntimeAuditEvent:
        ...

    def list_audit_events(
        self,
        orchestration_id: str | None = None,
    ) -> tuple[CrossBrowserRuntimeAuditEvent, ...]:
        ...


class InMemoryCrossBrowserRuntimeRepository:

    def __init__(self) -> None:
        self._lock = RLock()
        self._records: dict[str, CrossBrowserOrchestrationRecord] = {}
        self._audit_events: list[CrossBrowserRuntimeAuditEvent] = []

    def create_record(
        self,
        record: CrossBrowserOrchestrationRecord,
    ) -> CrossBrowserOrchestrationRecord:
        with self._lock:
            if record.orchestration_id in self._records:
                raise ValueError("cross-browser orchestration record already exists")
            self._records[record.orchestration_id] = record
            return record

    def update_record(
        self,
        record: CrossBrowserOrchestrationRecord,
    ) -> CrossBrowserOrchestrationRecord:
        with self._lock:
            if record.orchestration_id not in self._records:
                raise KeyError("cross-browser orchestration record not found")
            self._records[record.orchestration_id] = record
            return record

    def get_record(
        self,
        orchestration_id: str,
    ) -> CrossBrowserOrchestrationRecord | None:
        with self._lock:
            return self._records.get(str(orchestration_id or "").strip().lower())

    def list_records(self) -> tuple[CrossBrowserOrchestrationRecord, ...]:
        with self._lock:
            return tuple(
                self._records[orchestration_id]
                for orchestration_id in sorted(self._records.keys())
            )

    def append_audit_event(
        self,
        event: CrossBrowserRuntimeAuditEvent,
    ) -> CrossBrowserRuntimeAuditEvent:
        with self._lock:
            if event.orchestration_id not in self._records:
                raise KeyError(
                    "cross-browser orchestration record not found for audit append"
                )
            self._audit_events.append(event)
            return event

    def list_audit_events(
        self,
        orchestration_id: str | None = None,
    ) -> tuple[CrossBrowserRuntimeAuditEvent, ...]:
        with self._lock:
            if orchestration_id is None:
                return tuple(self._audit_events)
            normalized = str(orchestration_id or "").strip().lower()
            return tuple(
                event
                for event in self._audit_events
                if event.orchestration_id == normalized
            )


def new_cross_browser_orchestration_record(
    *,
    context: CrossBrowserOrchestrationContext,
    lifecycle_state: str = "declared",
    now: datetime | None = None,
) -> CrossBrowserOrchestrationRecord:
    timestamp = now or _utc_now()
    return CrossBrowserOrchestrationRecord(
        context=context,
        lifecycle_state=lifecycle_state,
        created_at=timestamp,
        updated_at=timestamp,
        executions=(),
        metadata=MappingProxyType({}),
    )


def new_cross_browser_runtime_audit_event(
    *,
    orchestration_id: str,
    event_type: str,
    lifecycle_state: str,
    actor: str,
    metadata: Mapping[str, Any] | None = None,
    now: datetime | None = None,
) -> CrossBrowserRuntimeAuditEvent:
    return CrossBrowserRuntimeAuditEvent(
        audit_event_id=f"cross-browser-runtime-audit-{uuid4().hex}",
        orchestration_id=orchestration_id,
        event_type=event_type,
        lifecycle_state=lifecycle_state,
        occurred_at=now or _utc_now(),
        actor=actor,
        metadata=_safe_metadata(metadata),
    )


__all__ = [
    "CrossBrowserOrchestrationRecord",
    "CrossBrowserRuntimeAuditEvent",
    "CrossBrowserRuntimeRepository",
    "InMemoryCrossBrowserRuntimeRepository",
    "new_cross_browser_orchestration_record",
    "new_cross_browser_runtime_audit_event",
]
