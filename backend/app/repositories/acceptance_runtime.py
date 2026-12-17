from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from threading import RLock
from types import MappingProxyType
from typing import Any, Mapping, Protocol
from uuid import uuid4

from ..acceptance_runtime.dtos import AcceptanceRuntimeContext


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _safe_metadata(metadata: Mapping[str, Any] | None) -> Mapping[str, Any]:
    return MappingProxyType(dict(metadata or {}))


@dataclass(frozen=True, slots=True)
class AcceptanceRuntimeSession:
    runtime_session_id: str
    context: AcceptanceRuntimeContext
    lifecycle_state: str
    created_at: datetime
    updated_at: datetime
    orchestration_metadata: Mapping[str, Any] = field(default_factory=dict)
    capability_decisions: tuple[Mapping[str, Any], ...] = ()

    def with_state(
        self,
        lifecycle_state: str,
        *,
        updated_at: datetime | None = None,
        orchestration_metadata: Mapping[str, Any] | None = None,
        capability_decisions: tuple[Mapping[str, Any], ...] | None = None,
    ) -> "AcceptanceRuntimeSession":
        return replace(
            self,
            lifecycle_state=lifecycle_state,
            updated_at=updated_at or _utc_now(),
            orchestration_metadata=_safe_metadata(
                orchestration_metadata
                if orchestration_metadata is not None
                else self.orchestration_metadata
            ),
            capability_decisions=(
                capability_decisions
                if capability_decisions is not None
                else self.capability_decisions
            ),
        )


@dataclass(frozen=True, slots=True)
class AcceptanceRuntimeAuditEvent:
    audit_event_id: str
    runtime_session_id: str
    trace_id: str
    event_type: str
    lifecycle_state: str
    occurred_at: datetime
    actor: str
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "metadata", _safe_metadata(self.metadata))


class AcceptanceRuntimeRepository(Protocol):
    def create_session(
        self, session: AcceptanceRuntimeSession
    ) -> AcceptanceRuntimeSession:
        ...

    def update_session(
        self, session: AcceptanceRuntimeSession
    ) -> AcceptanceRuntimeSession:
        ...

    def get_session(self, runtime_session_id: str) -> AcceptanceRuntimeSession | None:
        ...

    def append_audit_event(
        self, event: AcceptanceRuntimeAuditEvent
    ) -> AcceptanceRuntimeAuditEvent:
        ...

    def list_audit_events(
        self, runtime_session_id: str | None = None
    ) -> tuple[AcceptanceRuntimeAuditEvent, ...]:
        ...


class InMemoryAcceptanceRuntimeRepository:

    def __init__(self) -> None:
        self._lock = RLock()
        self._sessions: dict[str, AcceptanceRuntimeSession] = {}
        self._audit_events: list[AcceptanceRuntimeAuditEvent] = []

    def create_session(
        self, session: AcceptanceRuntimeSession
    ) -> AcceptanceRuntimeSession:
        with self._lock:
            if session.runtime_session_id in self._sessions:
                raise ValueError("runtime session already exists")
            self._sessions[session.runtime_session_id] = session
            return session

    def update_session(
        self, session: AcceptanceRuntimeSession
    ) -> AcceptanceRuntimeSession:
        with self._lock:
            if session.runtime_session_id not in self._sessions:
                raise KeyError("runtime session not found")
            self._sessions[session.runtime_session_id] = session
            return session

    def get_session(self, runtime_session_id: str) -> AcceptanceRuntimeSession | None:
        with self._lock:
            return self._sessions.get(runtime_session_id)

    def append_audit_event(
        self, event: AcceptanceRuntimeAuditEvent
    ) -> AcceptanceRuntimeAuditEvent:
        with self._lock:
            if event.runtime_session_id not in self._sessions:
                raise KeyError("runtime session not found for audit append")
            self._audit_events.append(event)
            return event

    def list_audit_events(
        self, runtime_session_id: str | None = None
    ) -> tuple[AcceptanceRuntimeAuditEvent, ...]:
        with self._lock:
            if runtime_session_id is None:
                return tuple(self._audit_events)
            return tuple(
                event
                for event in self._audit_events
                if event.runtime_session_id == runtime_session_id
            )


def new_runtime_session(
    *,
    context: AcceptanceRuntimeContext,
    lifecycle_state: str = "declared",
    now: datetime | None = None,
) -> AcceptanceRuntimeSession:
    timestamp = now or _utc_now()
    return AcceptanceRuntimeSession(
        runtime_session_id=f"acceptance-runtime-{uuid4().hex}",
        context=context,
        lifecycle_state=lifecycle_state,
        created_at=timestamp,
        updated_at=timestamp,
        orchestration_metadata=MappingProxyType({}),
        capability_decisions=(),
    )


def new_audit_event(
    *,
    runtime_session_id: str,
    trace_id: str,
    event_type: str,
    lifecycle_state: str,
    actor: str,
    metadata: Mapping[str, Any] | None = None,
    now: datetime | None = None,
) -> AcceptanceRuntimeAuditEvent:
    return AcceptanceRuntimeAuditEvent(
        audit_event_id=f"acceptance-runtime-audit-{uuid4().hex}",
        runtime_session_id=runtime_session_id,
        trace_id=trace_id,
        event_type=event_type,
        lifecycle_state=lifecycle_state,
        occurred_at=now or _utc_now(),
        actor=actor,
        metadata=_safe_metadata(metadata),
    )


__all__ = [
    "AcceptanceRuntimeAuditEvent",
    "AcceptanceRuntimeRepository",
    "AcceptanceRuntimeSession",
    "InMemoryAcceptanceRuntimeRepository",
    "new_audit_event",
    "new_runtime_session",
]
