from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any, Mapping

from ..acceptance_runtime.capabilities import (
    RUNTIME_CAPABILITY_FORBIDDEN,
    RuntimeCapabilityClassification,
    classify_runtime_capabilities,
    classify_runtime_capability,
)
from ..acceptance_runtime.dtos import (
    AcceptanceRuntimeContext,
    normalize_runtime_metadata,
    validate_runtime_context,
)
from ..acceptance_runtime.lifecycle import validate_runtime_transition
from ..repositories.acceptance_runtime import (
    AcceptanceRuntimeAuditEvent,
    AcceptanceRuntimeRepository,
    AcceptanceRuntimeSession,
    InMemoryAcceptanceRuntimeRepository,
    new_audit_event,
    new_runtime_session,
)

DEFAULT_RUNTIME_ACTOR = "acceptance_runtime_harness"


class AcceptanceRuntimeHarnessError(RuntimeError):
    pass


class AcceptanceRuntimeHarnessBlockedError(AcceptanceRuntimeHarnessError):
    pass


class AcceptanceRuntimeSessionNotFoundError(AcceptanceRuntimeHarnessError):
    pass


class AcceptanceRuntimeTransitionError(AcceptanceRuntimeHarnessError):
    pass


class AcceptanceRuntimeHarnessService:
    """Canonical SAF.6 runtime coordination harness.

    The service owns runtime sessions, context binding, capability checks,
    lifecycle transitions, audit, and orchestration metadata. It deliberately
    has no API to execute traces, provision environments, provision resources,
    run cleanup, or accept evidence.
    """

    def __init__(
        self,
        *,
        repository: AcceptanceRuntimeRepository | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.repository = repository or InMemoryAcceptanceRuntimeRepository()
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    def declare_session(
        self,
        context: AcceptanceRuntimeContext,
        *,
        actor: str = DEFAULT_RUNTIME_ACTOR,
    ) -> AcceptanceRuntimeSession:
        validate_runtime_context(context)
        classifications = classify_runtime_capabilities(context.capability_scope)
        session = new_runtime_session(context=context, now=self._now())
        self.repository.create_session(session)
        self._append_audit(
            session,
            event_type="runtime_session_declared",
            actor=actor,
            metadata={
                "capability_scope": context.capability_scope,
                "saf_phase": "SAF.6",
                "trace_execution": "not_performed",
            },
        )
        if any(
            classification.decision == RUNTIME_CAPABILITY_FORBIDDEN
            for classification in classifications
        ):
            blocked = self._transition(
                session,
                "blocked",
                actor=actor,
                event_type="runtime_session_blocked",
                metadata={
                    "reason": "capability_scope_forbidden",
                    "classifications": tuple(
                        item.as_safe_dict() for item in classifications
                    ),
                },
            )
            raise AcceptanceRuntimeHarnessBlockedError(
                f"runtime session blocked: {blocked.runtime_session_id}"
            )
        return session

    def bind_context(
        self,
        runtime_session_id: str,
        *,
        actor: str = DEFAULT_RUNTIME_ACTOR,
    ) -> AcceptanceRuntimeSession:
        session = self._get_session(runtime_session_id)
        return self._transition(
            session,
            "context_bound",
            actor=actor,
            event_type="runtime_context_bound",
            metadata={"trace_execution": "not_performed"},
        )

    def check_capability(
        self,
        runtime_session_id: str,
        capability: str,
        *,
        actor: str = DEFAULT_RUNTIME_ACTOR,
    ) -> RuntimeCapabilityClassification:
        session = self._get_session(runtime_session_id)
        classification = classify_runtime_capability(capability)
        self._append_audit(
            session,
            event_type="runtime_capability_checked",
            actor=actor,
            metadata=classification.as_safe_dict(),
        )
        if classification.decision == RUNTIME_CAPABILITY_FORBIDDEN:
            self._transition(
                session,
                "blocked",
                actor=actor,
                event_type="runtime_session_blocked",
                metadata={
                    "reason": "forbidden_runtime_capability",
                    "classification": classification.as_safe_dict(),
                },
            )
            raise AcceptanceRuntimeHarnessBlockedError(
                f"runtime capability forbidden: {classification.capability}"
            )
        if session.lifecycle_state == "context_bound":
            updated = session.with_state(
                "capability_checked",
                updated_at=self._now(),
                capability_decisions=(classification.as_safe_dict(),),
            )
            self.repository.update_session(updated)
            self._append_audit(
                updated,
                event_type="runtime_capability_scope_accepted",
                actor=actor,
                metadata=classification.as_safe_dict(),
            )
        return classification

    def prepare_orchestration(
        self,
        runtime_session_id: str,
        orchestration_metadata: Mapping[str, Any],
        *,
        actor: str = DEFAULT_RUNTIME_ACTOR,
    ) -> AcceptanceRuntimeSession:
        session = self._get_session(runtime_session_id)
        safe_metadata = normalize_runtime_metadata(orchestration_metadata)
        if session.lifecycle_state == "context_bound":
            session = self._transition(
                session,
                "capability_checked",
                actor=actor,
                event_type="runtime_capability_scope_accepted",
                metadata={"reason": "implicit_scope_check_before_orchestration"},
            )
        return self._transition(
            session,
            "orchestration_ready",
            actor=actor,
            event_type="runtime_orchestration_ready",
            metadata=safe_metadata,
            orchestration_metadata=safe_metadata,
        )

    def open_coordination(
        self,
        runtime_session_id: str,
        *,
        actor: str = DEFAULT_RUNTIME_ACTOR,
    ) -> AcceptanceRuntimeSession:
        session = self._get_session(runtime_session_id)
        if session.context.environment_class == "staging":
            self._transition(
                session,
                "blocked",
                actor=actor,
                event_type="runtime_session_blocked",
                metadata={"reason": "staging_execution_forbidden_by_SAF6"},
            )
            raise AcceptanceRuntimeHarnessBlockedError("staging execution forbidden")
        return self._transition(
            session,
            "coordination_open",
            actor=actor,
            event_type="runtime_coordination_opened",
            metadata={
                "trace_execution": "not_performed",
                "environment_provisioning": "not_performed",
                "resource_provisioning": "not_performed",
            },
        )

    def pause_coordination(
        self,
        runtime_session_id: str,
        *,
        actor: str = DEFAULT_RUNTIME_ACTOR,
    ) -> AcceptanceRuntimeSession:
        return self._transition(
            self._get_session(runtime_session_id),
            "coordination_paused",
            actor=actor,
            event_type="runtime_coordination_paused",
            metadata={"trace_execution": "not_performed"},
        )

    def close_coordination(
        self,
        runtime_session_id: str,
        *,
        actor: str = DEFAULT_RUNTIME_ACTOR,
    ) -> AcceptanceRuntimeSession:
        return self._transition(
            self._get_session(runtime_session_id),
            "coordination_closed",
            actor=actor,
            event_type="runtime_coordination_closed",
            metadata={"cleanup_runtime": "not_performed", "evidence": "not_accepted"},
        )

    def cancel_session(
        self,
        runtime_session_id: str,
        *,
        actor: str = DEFAULT_RUNTIME_ACTOR,
        reason: str = "cancelled_by_runtime_lifecycle_owner",
    ) -> AcceptanceRuntimeSession:
        return self._transition(
            self._get_session(runtime_session_id),
            "cancelled",
            actor=actor,
            event_type="runtime_session_cancelled",
            metadata={"reason": reason},
        )

    def get_session(self, runtime_session_id: str) -> AcceptanceRuntimeSession:
        return self._get_session(runtime_session_id)

    def list_audit_events(
        self, runtime_session_id: str | None = None
    ) -> tuple[AcceptanceRuntimeAuditEvent, ...]:
        return self.repository.list_audit_events(runtime_session_id)

    def _transition(
        self,
        session: AcceptanceRuntimeSession,
        target_state: str,
        *,
        actor: str,
        event_type: str,
        metadata: Mapping[str, Any],
        orchestration_metadata: Mapping[str, Any] | None = None,
    ) -> AcceptanceRuntimeSession:
        try:
            validate_runtime_transition(session.lifecycle_state, target_state)
        except ValueError as exc:
            raise AcceptanceRuntimeTransitionError(str(exc)) from exc
        updated = session.with_state(
            target_state,
            updated_at=self._now(),
            orchestration_metadata=orchestration_metadata,
        )
        self.repository.update_session(updated)
        self._append_audit(
            updated,
            event_type=event_type,
            actor=actor,
            metadata=metadata,
        )
        return updated

    def _append_audit(
        self,
        session: AcceptanceRuntimeSession,
        *,
        event_type: str,
        actor: str,
        metadata: Mapping[str, Any],
    ) -> AcceptanceRuntimeAuditEvent:
        return self.repository.append_audit_event(
            new_audit_event(
                runtime_session_id=session.runtime_session_id,
                trace_id=session.context.trace_id,
                event_type=event_type,
                lifecycle_state=session.lifecycle_state,
                actor=actor,
                metadata=normalize_runtime_metadata(metadata),
                now=self._now(),
            )
        )

    def _get_session(self, runtime_session_id: str) -> AcceptanceRuntimeSession:
        session = self.repository.get_session(str(runtime_session_id))
        if session is None:
            raise AcceptanceRuntimeSessionNotFoundError("runtime session not found")
        return session

    def _now(self) -> datetime:
        value = self._clock()
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


__all__ = [
    "AcceptanceRuntimeHarnessBlockedError",
    "AcceptanceRuntimeHarnessError",
    "AcceptanceRuntimeHarnessService",
    "AcceptanceRuntimeSessionNotFoundError",
    "AcceptanceRuntimeTransitionError",
]
