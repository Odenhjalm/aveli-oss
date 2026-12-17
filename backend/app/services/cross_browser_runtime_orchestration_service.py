from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timezone
from typing import Mapping, Protocol

from ..browser_matrix.dtos import BrowserMatrixEntry
from ..cross_browser_runtime.capabilities import (
    CROSS_BROWSER_ORCHESTRATION_CAPABILITY_FORBIDDEN,
    CrossBrowserOrchestrationCapabilityDecision,
    classify_cross_browser_orchestration_capability,
)
from ..cross_browser_runtime.dtos import (
    CANONICAL_PR8_BROWSER_EXECUTION_ORDER,
    CrossBrowserExecutionDelegateResult,
    CrossBrowserExecutionRecord,
    CrossBrowserOrchestrationContext,
    CrossBrowserOrchestrationOwners,
    normalize_cross_browser_orchestration_metadata,
    validate_cross_browser_orchestration_context,
)
from ..cross_browser_runtime.lifecycle import (
    validate_cross_browser_execution_transition,
    validate_cross_browser_orchestration_transition,
)
from ..repositories.browser_matrix import BrowserMatrixRecord
from ..repositories.cross_browser_runtime import (
    CrossBrowserOrchestrationRecord,
    CrossBrowserRuntimeAuditEvent,
    CrossBrowserRuntimeRepository,
    InMemoryCrossBrowserRuntimeRepository,
    new_cross_browser_orchestration_record,
    new_cross_browser_runtime_audit_event,
)

DEFAULT_CROSS_BROWSER_ORCHESTRATION_ACTOR = "pr8_cross_browser_runtime"


class CrossBrowserExecutionDelegate(Protocol):
    def execute_browser_class(
        self,
        execution: CrossBrowserExecutionRecord,
        context: CrossBrowserOrchestrationContext,
    ) -> CrossBrowserExecutionDelegateResult:
        ...


class CrossBrowserRuntimeOrchestrationError(RuntimeError):
    pass


class CrossBrowserRuntimeOrchestrationBlockedError(
    CrossBrowserRuntimeOrchestrationError
):
    pass


class CrossBrowserRuntimeOrchestrationNotFoundError(
    CrossBrowserRuntimeOrchestrationError
):
    pass


class CrossBrowserRuntimeOrchestrationTransitionError(
    CrossBrowserRuntimeOrchestrationError
):
    pass


class CrossBrowserRuntimeOrchestrationService:

    def __init__(
        self,
        *,
        repository: CrossBrowserRuntimeRepository | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.repository = repository or InMemoryCrossBrowserRuntimeRepository()
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    def declare_orchestration(
        self,
        context: CrossBrowserOrchestrationContext,
        *,
        actor: str = DEFAULT_CROSS_BROWSER_ORCHESTRATION_ACTOR,
    ) -> CrossBrowserOrchestrationRecord:
        validate_cross_browser_orchestration_context(context)
        record = new_cross_browser_orchestration_record(
            context=context,
            now=self._now(),
        )
        self.repository.create_record(record)
        self._append_audit(
            record,
            event_type="cross_browser_orchestration_declared",
            actor=actor,
            metadata={
                "runner_ref": context.runner_ref,
                "execution_policy": context.execution_policy,
                "parallel_policy": context.parallel_policy,
                "capability_classification": "not_performed",
                "acceptance_evidence": "not_created",
                "acceptance_comparison": "not_performed",
                "support_decision_status": "not_performed",
            },
        )
        return record

    def bind_browser_matrix(
        self,
        orchestration_id: str,
        browser_records: tuple[BrowserMatrixRecord, ...],
        *,
        actor: str = DEFAULT_CROSS_BROWSER_ORCHESTRATION_ACTOR,
    ) -> CrossBrowserOrchestrationRecord:
        record = self._get_record(orchestration_id)
        admitted = self._admitted_browser_entries(browser_records)
        if not admitted:
            blocked = self._transition(
                record,
                "blocked",
                actor=actor,
                event_type="cross_browser_orchestration_blocked",
                metadata={"reason": "no_admitted_browser_matrix_entries"},
            )
            raise CrossBrowserRuntimeOrchestrationBlockedError(
                f"cross-browser orchestration blocked: {blocked.orchestration_id}"
            )
        return self._transition(
            record,
            "matrix_bound",
            actor=actor,
            event_type="cross_browser_matrix_bound",
            metadata={
                "admitted_browsers": tuple(entry.browser_id for entry in admitted),
                "browser_matrix_consumed": True,
                "browser_admission": "consumed_only",
            },
        )

    def schedule_browser_executions(
        self,
        orchestration_id: str,
        browser_records: tuple[BrowserMatrixRecord, ...],
        *,
        actor: str = DEFAULT_CROSS_BROWSER_ORCHESTRATION_ACTOR,
    ) -> CrossBrowserOrchestrationRecord:
        record = self._get_record(orchestration_id)
        if record.lifecycle_state == "declared":
            record = self.bind_browser_matrix(
                orchestration_id,
                browser_records,
                actor=actor,
            )
        admitted = self._admitted_browser_entries(browser_records)
        executions = tuple(
            self._new_execution_record(record.context, entry, index=index)
            for index, entry in enumerate(admitted, start=1)
        )
        return self._transition(
            record,
            "scheduled",
            actor=actor,
            event_type="cross_browser_executions_scheduled",
            metadata={
                "execution_order": tuple(item.browser_id for item in executions),
                "execution_policy": record.context.execution_policy,
                "parallel_policy": record.context.parallel_policy,
                "pr7_runner": "delegated",
            },
            executions=executions,
        )

    def execute_scheduled_browsers(
        self,
        orchestration_id: str,
        delegate: CrossBrowserExecutionDelegate,
        *,
        actor: str = DEFAULT_CROSS_BROWSER_ORCHESTRATION_ACTOR,
    ) -> CrossBrowserOrchestrationRecord:
        record = self._get_record(orchestration_id)
        if record.lifecycle_state != "scheduled":
            raise CrossBrowserRuntimeOrchestrationTransitionError(
                "cross-browser orchestration must be scheduled before execution"
            )
        record = self._transition(
            record,
            "running",
            actor=actor,
            event_type="cross_browser_orchestration_running",
            metadata={
                "browser_execution": "delegated_to_pr7_runner",
                "capability_classification": "not_performed",
                "acceptance_evidence": "not_created",
                "acceptance_comparison": "not_performed",
            },
        )
        current = record
        failed = False
        for execution in current.executions:
            if execution.lifecycle_state != "scheduled":
                continue
            running = self._transition_execution(
                current,
                execution.execution_id,
                "running",
                actor=actor,
                event_type="cross_browser_execution_started",
                metadata={
                    "browser_id": execution.browser_id,
                    "runner_ref": execution.runner_ref,
                    "cleanup_required": execution.cleanup_required,
                },
            )
            current = running
            running_execution = self._execution_by_id(
                current.executions,
                execution.execution_id,
            )
            result = delegate.execute_browser_class(running_execution, current.context)
            if result.browser_id != running_execution.browser_id:
                failed = True
                current = self._complete_execution(
                    current,
                    running_execution,
                    outcome="failed",
                    lifecycle_state="failed",
                    actor=actor,
                    failure_boundary="delegate_browser_identity_mismatch",
                    metadata={"delegate_browser_id": result.browser_id},
                )
            elif not result.cleanup_invoked:
                failed = True
                current = self._complete_execution(
                    current,
                    running_execution,
                    outcome="failed",
                    lifecycle_state="failed",
                    actor=actor,
                    failure_boundary="cleanup_not_attached",
                    metadata=result.metadata,
                )
            elif result.completed:
                current = self._complete_execution(
                    current,
                    running_execution,
                    outcome="completed",
                    lifecycle_state="completed",
                    actor=actor,
                    failure_boundary=None,
                    metadata=result.metadata,
                )
            else:
                failed = True
                current = self._complete_execution(
                    current,
                    running_execution,
                    outcome="failed",
                    lifecycle_state="failed",
                    actor=actor,
                    failure_boundary=(
                        result.failure_boundary or "browser_execution_failed"
                    ),
                    metadata=result.metadata,
                )

            if failed and current.context.execution_policy == "sequential_fail_fast":
                current = self._cancel_pending_executions(
                    current,
                    actor=actor,
                    reason="fail_fast_after_browser_execution_failure",
                )
                return self._transition(
                    current,
                    "failed",
                    actor=actor,
                    event_type="cross_browser_orchestration_failed",
                    metadata={
                        "first_failed_browser": running_execution.browser_id,
                        "failure_boundary": self._execution_by_id(
                            current.executions,
                            running_execution.execution_id,
                        ).failure_boundary,
                        "capability_classification": "not_performed",
                        "acceptance_evidence": "not_created",
                        "acceptance_comparison": "not_performed",
                    },
                )

        return self._transition(
            current,
            "completed",
            actor=actor,
            event_type="cross_browser_orchestration_completed",
            metadata={
                "execution_order": tuple(
                    execution.browser_id for execution in current.executions
                ),
                "capability_classification": "not_performed",
                "acceptance_evidence": "not_created",
                "acceptance_comparison": "not_performed",
                "support_decision_status": "not_performed",
            },
        )

    def cancel_orchestration(
        self,
        orchestration_id: str,
        *,
        actor: str = DEFAULT_CROSS_BROWSER_ORCHESTRATION_ACTOR,
        reason: str = "cancelled_by_cross_browser_lifecycle_owner",
    ) -> CrossBrowserOrchestrationRecord:
        record = self._get_record(orchestration_id)
        current = self._cancel_pending_executions(record, actor=actor, reason=reason)
        return self._transition(
            current,
            "cancelled",
            actor=actor,
            event_type="cross_browser_orchestration_cancelled",
            metadata={"reason": reason},
        )

    def check_capability(
        self,
        capability: str,
        *,
        actor: str = DEFAULT_CROSS_BROWSER_ORCHESTRATION_ACTOR,
    ) -> CrossBrowserOrchestrationCapabilityDecision:
        decision = classify_cross_browser_orchestration_capability(capability)
        if decision.decision == CROSS_BROWSER_ORCHESTRATION_CAPABILITY_FORBIDDEN:
            raise CrossBrowserRuntimeOrchestrationBlockedError(
                "cross-browser orchestration capability forbidden: "
                f"{decision.capability}"
            )
        del actor
        return decision

    def get_orchestration(
        self,
        orchestration_id: str,
    ) -> CrossBrowserOrchestrationRecord:
        return self._get_record(orchestration_id)

    def list_orchestrations(self) -> tuple[CrossBrowserOrchestrationRecord, ...]:
        return self.repository.list_records()

    def list_audit_events(
        self,
        orchestration_id: str | None = None,
    ) -> tuple[CrossBrowserRuntimeAuditEvent, ...]:
        return self.repository.list_audit_events(orchestration_id)

    def _transition(
        self,
        record: CrossBrowserOrchestrationRecord,
        target_state: str,
        *,
        actor: str,
        event_type: str,
        metadata: Mapping[str, object],
        executions: tuple[CrossBrowserExecutionRecord, ...] | None = None,
    ) -> CrossBrowserOrchestrationRecord:
        try:
            validate_cross_browser_orchestration_transition(
                record.lifecycle_state,
                target_state,
            )
        except ValueError as exc:
            raise CrossBrowserRuntimeOrchestrationTransitionError(str(exc)) from exc
        updated = record.with_state(
            target_state,
            updated_at=self._now(),
            executions=executions,
        )
        self.repository.update_record(updated)
        self._append_audit(
            updated,
            event_type=event_type,
            actor=actor,
            metadata=metadata,
        )
        return updated

    def _transition_execution(
        self,
        record: CrossBrowserOrchestrationRecord,
        execution_id: str,
        target_state: str,
        *,
        actor: str,
        event_type: str,
        metadata: Mapping[str, object],
    ) -> CrossBrowserOrchestrationRecord:
        execution = self._execution_by_id(record.executions, execution_id)
        try:
            validate_cross_browser_execution_transition(
                execution.lifecycle_state,
                target_state,
            )
        except ValueError as exc:
            raise CrossBrowserRuntimeOrchestrationTransitionError(str(exc)) from exc
        now = self._now()
        updated_execution = replace(
            execution,
            lifecycle_state=target_state,
            started_at=now if target_state == "running" else execution.started_at,
        )
        updated = record.with_state(
            record.lifecycle_state,
            updated_at=now,
            executions=self._replace_execution(record.executions, updated_execution),
        )
        self.repository.update_record(updated)
        self._append_audit(
            updated,
            event_type=event_type,
            actor=actor,
            metadata=metadata,
        )
        return updated

    def _complete_execution(
        self,
        record: CrossBrowserOrchestrationRecord,
        execution: CrossBrowserExecutionRecord,
        *,
        outcome: str,
        lifecycle_state: str,
        actor: str,
        failure_boundary: str | None,
        metadata: Mapping[str, object],
    ) -> CrossBrowserOrchestrationRecord:
        try:
            validate_cross_browser_execution_transition(
                execution.lifecycle_state,
                lifecycle_state,
            )
        except ValueError as exc:
            raise CrossBrowserRuntimeOrchestrationTransitionError(str(exc)) from exc
        now = self._now()
        updated_execution = replace(
            execution,
            lifecycle_state=lifecycle_state,
            outcome=outcome,
            completed_at=now,
            failure_boundary=failure_boundary,
            metadata=normalize_cross_browser_orchestration_metadata(metadata),
        )
        updated = record.with_state(
            record.lifecycle_state,
            updated_at=now,
            executions=self._replace_execution(record.executions, updated_execution),
        )
        self.repository.update_record(updated)
        self._append_audit(
            updated,
            event_type=f"cross_browser_execution_{lifecycle_state}",
            actor=actor,
            metadata={
                "browser_id": updated_execution.browser_id,
                "outcome": updated_execution.outcome,
                "failure_boundary": updated_execution.failure_boundary or "",
                "capability_classification": "not_performed",
                "acceptance_evidence": "not_created",
                "acceptance_comparison": "not_performed",
            },
        )
        return updated

    def _cancel_pending_executions(
        self,
        record: CrossBrowserOrchestrationRecord,
        *,
        actor: str,
        reason: str,
    ) -> CrossBrowserOrchestrationRecord:
        current = record
        for execution in current.executions:
            if execution.lifecycle_state != "scheduled":
                continue
            current = self._transition_execution(
                current,
                execution.execution_id,
                "cancelled",
                actor=actor,
                event_type="cross_browser_execution_cancelled",
                metadata={"browser_id": execution.browser_id, "reason": reason},
            )
            cancelled_execution = self._execution_by_id(
                current.executions,
                execution.execution_id,
            )
            updated_cancelled = replace(
                cancelled_execution,
                outcome="cancelled",
                completed_at=self._now(),
                failure_boundary=reason,
            )
            current = current.with_state(
                current.lifecycle_state,
                updated_at=self._now(),
                executions=self._replace_execution(
                    current.executions,
                    updated_cancelled,
                ),
            )
            self.repository.update_record(current)
        return current

    def _append_audit(
        self,
        record: CrossBrowserOrchestrationRecord,
        *,
        event_type: str,
        actor: str,
        metadata: Mapping[str, object],
    ) -> CrossBrowserRuntimeAuditEvent:
        return self.repository.append_audit_event(
            new_cross_browser_runtime_audit_event(
                orchestration_id=record.orchestration_id,
                event_type=event_type,
                lifecycle_state=record.lifecycle_state,
                actor=actor,
                metadata=normalize_cross_browser_orchestration_metadata(metadata),
                now=self._now(),
            )
        )

    def _admitted_browser_entries(
        self,
        browser_records: tuple[BrowserMatrixRecord, ...],
    ) -> tuple[BrowserMatrixEntry, ...]:
        admitted_by_id: dict[str, BrowserMatrixEntry] = {}
        for record in browser_records:
            entry = record.entry
            if (
                record.lifecycle_state == "admitted"
                and entry.admission_status == "admitted"
            ):
                if entry.browser_id not in CANONICAL_PR8_BROWSER_EXECUTION_ORDER:
                    raise CrossBrowserRuntimeOrchestrationBlockedError(
                        "admitted browser is outside canonical PR8 execution order: "
                        f"{entry.browser_id}"
                    )
                admitted_by_id[entry.browser_id] = entry
        return tuple(
            admitted_by_id[browser_id]
            for browser_id in CANONICAL_PR8_BROWSER_EXECUTION_ORDER
            if browser_id in admitted_by_id
        )

    def _new_execution_record(
        self,
        context: CrossBrowserOrchestrationContext,
        browser_entry: BrowserMatrixEntry,
        *,
        index: int,
    ) -> CrossBrowserExecutionRecord:
        return CrossBrowserExecutionRecord(
            execution_id=f"{context.orchestration_id}-{index:02d}-{browser_entry.browser_id}",
            orchestration_id=context.orchestration_id,
            browser_id=browser_entry.browser_id,
            engine_family=browser_entry.engine_family,
            browser_class=browser_entry.browser_class,
            execution_order=index,
            runner_ref=context.runner_ref,
            cleanup_required=True,
            lifecycle_state="scheduled",
            outcome="not_started",
            metadata={
                "browser_matrix": "consumed",
                "browser_admission": "consumed_only",
                "capability_classification": "not_performed",
                "acceptance_evidence": "not_created",
                "acceptance_comparison": "not_performed",
            },
        )

    def _get_record(self, orchestration_id: str) -> CrossBrowserOrchestrationRecord:
        record = self.repository.get_record(str(orchestration_id))
        if record is None:
            raise CrossBrowserRuntimeOrchestrationNotFoundError(
                "cross-browser orchestration record not found"
            )
        return record

    @staticmethod
    def _execution_by_id(
        executions: tuple[CrossBrowserExecutionRecord, ...],
        execution_id: str,
    ) -> CrossBrowserExecutionRecord:
        normalized = str(execution_id or "").strip().lower()
        for execution in executions:
            if execution.execution_id == normalized:
                return execution
        raise CrossBrowserRuntimeOrchestrationNotFoundError(
            "cross-browser execution record not found"
        )

    @staticmethod
    def _replace_execution(
        executions: tuple[CrossBrowserExecutionRecord, ...],
        replacement: CrossBrowserExecutionRecord,
    ) -> tuple[CrossBrowserExecutionRecord, ...]:
        return tuple(
            replacement
            if execution.execution_id == replacement.execution_id
            else execution
            for execution in executions
        )

    def _now(self) -> datetime:
        value = self._clock()
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


def default_cross_browser_orchestration_owners() -> CrossBrowserOrchestrationOwners:
    return CrossBrowserOrchestrationOwners(
        orchestration_owner="PR8.3 Cross-Browser Runtime Orchestration",
        execution_owner="PR8.3 Browser Execution Owner",
        sequencing_owner="PR8.3 Browser Sequencing Owner",
        scheduling_owner="PR8.3 Browser Scheduling Owner",
        lifecycle_owner="PR8.3 Runtime Orchestration Lifecycle Owner",
        registry_owner="PR8.3 Browser Execution Registry Owner",
        browser_matrix_owner_ref="PR8.2 Browser Matrix Foundation",
        acceptance_platform_owner_ref="PR.7 Two-Party Acceptance Platform",
        cleanup_owner_ref="Acceptance Trace Cleanup Authority",
    )


__all__ = [
    "CrossBrowserExecutionDelegate",
    "CrossBrowserRuntimeOrchestrationBlockedError",
    "CrossBrowserRuntimeOrchestrationError",
    "CrossBrowserRuntimeOrchestrationNotFoundError",
    "CrossBrowserRuntimeOrchestrationService",
    "CrossBrowserRuntimeOrchestrationTransitionError",
    "default_cross_browser_orchestration_owners",
]
