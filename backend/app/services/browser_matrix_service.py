from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timezone
from typing import Mapping

from ..browser_matrix.capabilities import (
    BROWSER_MATRIX_CAPABILITY_FORBIDDEN,
    BrowserMatrixCapabilityDecision,
    classify_browser_matrix_capability,
)
from ..browser_matrix.dtos import (
    BrowserMatrixAdmissionRequest,
    BrowserMatrixEntry,
    BrowserMatrixOwners,
    browser_class_for_engine_family,
    normalize_browser_metadata,
)
from ..browser_matrix.lifecycle import validate_browser_matrix_transition
from ..repositories.browser_matrix import (
    BrowserMatrixAuditEvent,
    BrowserMatrixRecord,
    BrowserMatrixRepository,
    InMemoryBrowserMatrixRepository,
    new_browser_matrix_audit_event,
    new_browser_matrix_record,
)

DEFAULT_BROWSER_MATRIX_ACTOR = "pr8_browser_matrix"

CANONICAL_BROWSER_MATRIX_REQUESTS: tuple[BrowserMatrixAdmissionRequest, ...] = (
    BrowserMatrixAdmissionRequest(
        browser_id="chromium",
        engine_family="chromium",
        execution_capability="browser_engine_execution_available",
        support_policy="required_validation",
        experimental_status="stable",
        version_metadata={"engine_family": "chromium"},
    ),
    BrowserMatrixAdmissionRequest(
        browser_id="firefox",
        engine_family="firefox",
        execution_capability="browser_engine_execution_available",
        support_policy="required_validation",
        experimental_status="stable",
        version_metadata={"engine_family": "firefox"},
    ),
    BrowserMatrixAdmissionRequest(
        browser_id="webkit",
        engine_family="webkit",
        execution_capability="browser_engine_execution_available",
        support_policy="required_validation",
        experimental_status="stable",
        version_metadata={"engine_family": "webkit"},
    ),
    BrowserMatrixAdmissionRequest(
        browser_id="future_mobile_browser_engine",
        engine_family="future_mobile_browser_engine",
        execution_capability="future_execution_not_admitted",
        support_policy="future_validation",
        experimental_status="future",
        version_metadata={"engine_family": "future_mobile_browser_engine"},
    ),
    BrowserMatrixAdmissionRequest(
        browser_id="experimental_browser_engine",
        engine_family="experimental_browser_engine",
        execution_capability="experimental_execution_not_admitted",
        support_policy="experimental_not_admitted",
        experimental_status="experimental",
        version_metadata={"engine_family": "experimental_browser_engine"},
    ),
    BrowserMatrixAdmissionRequest(
        browser_id="unsupported_browser_engine",
        engine_family="unsupported_browser_engine",
        execution_capability="unsupported_execution_not_admitted",
        support_policy="unsupported_not_admitted",
        experimental_status="unsupported",
        version_metadata={"engine_family": "unsupported_browser_engine"},
    ),
)


class BrowserMatrixError(RuntimeError):
    pass


class BrowserMatrixBlockedError(BrowserMatrixError):
    pass


class BrowserMatrixRecordNotFoundError(BrowserMatrixError):
    pass


class BrowserMatrixTransitionError(BrowserMatrixError):
    pass


class BrowserMatrixService:

    def __init__(
        self,
        *,
        repository: BrowserMatrixRepository | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.repository = repository or InMemoryBrowserMatrixRepository()
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    def declare_browser(
        self,
        request: BrowserMatrixAdmissionRequest,
        *,
        owners: BrowserMatrixOwners | None = None,
        actor: str = DEFAULT_BROWSER_MATRIX_ACTOR,
    ) -> BrowserMatrixRecord:
        now = self._now()
        entry = BrowserMatrixEntry(
            browser_id=request.browser_id,
            engine_family=request.engine_family,
            browser_class=browser_class_for_engine_family(request.engine_family),
            admission_status=self._admission_status_for_request(request),
            execution_capability=request.execution_capability,
            support_policy=request.support_policy,
            experimental_status=request.experimental_status,
            lifecycle_state="declared",
            owners=owners or default_browser_matrix_owners(),
            created_at=now,
            updated_at=now,
            version_metadata=request.version_metadata,
            metadata=request.metadata,
        )
        record = self.repository.create_record(new_browser_matrix_record(entry))
        self._append_audit(
            record,
            event_type="browser_matrix_declared",
            actor=actor,
            metadata={
                "engine_family": record.entry.engine_family,
                "browser_class": record.entry.browser_class,
                "browser_execution": "not_performed",
                "capability_classification": "not_performed",
                "acceptance_evidence": "not_created",
                "acceptance_comparison": "not_performed",
            },
        )
        return record

    def register_browser(
        self,
        browser_id: str,
        *,
        actor: str = DEFAULT_BROWSER_MATRIX_ACTOR,
    ) -> BrowserMatrixRecord:
        return self._transition(
            self._get_record(browser_id),
            "registered",
            actor=actor,
            event_type="browser_matrix_registered",
            metadata={"browser_execution": "not_performed"},
        )

    def prepare_admission(
        self,
        browser_id: str,
        *,
        actor: str = DEFAULT_BROWSER_MATRIX_ACTOR,
    ) -> BrowserMatrixRecord:
        return self._transition(
            self._get_record(browser_id),
            "admission_ready",
            actor=actor,
            event_type="browser_matrix_admission_ready",
            metadata={"admission_only": True},
        )

    def admit_browser(
        self,
        browser_id: str,
        *,
        actor: str = DEFAULT_BROWSER_MATRIX_ACTOR,
    ) -> BrowserMatrixRecord:
        record = self._get_record(browser_id)
        if record.lifecycle_state == "declared":
            record = self.register_browser(browser_id, actor=actor)
        if record.lifecycle_state == "registered":
            record = self.prepare_admission(browser_id, actor=actor)
        target_state = record.entry.admission_status
        return self._transition(
            record,
            target_state,
            actor=actor,
            event_type=f"browser_matrix_{target_state}",
            metadata={
                "admission_status": target_state,
                "support_policy": record.entry.support_policy,
                "browser_execution": "not_performed",
                "capability_classification": "not_performed",
                "acceptance_evidence": "not_created",
                "acceptance_comparison": "not_performed",
            },
        )

    def declare_and_admit_browser(
        self,
        request: BrowserMatrixAdmissionRequest,
        *,
        actor: str = DEFAULT_BROWSER_MATRIX_ACTOR,
    ) -> BrowserMatrixRecord:
        record = self.declare_browser(request, actor=actor)
        return self.admit_browser(record.browser_id, actor=actor)

    def seed_canonical_matrix(
        self,
        *,
        actor: str = DEFAULT_BROWSER_MATRIX_ACTOR,
    ) -> tuple[BrowserMatrixRecord, ...]:
        records: list[BrowserMatrixRecord] = []
        for request in CANONICAL_BROWSER_MATRIX_REQUESTS:
            records.append(self.declare_and_admit_browser(request, actor=actor))
        return tuple(records)

    def check_capability(
        self,
        capability: str,
        *,
        actor: str = DEFAULT_BROWSER_MATRIX_ACTOR,
    ) -> BrowserMatrixCapabilityDecision:
        decision = classify_browser_matrix_capability(capability)
        if decision.decision == BROWSER_MATRIX_CAPABILITY_FORBIDDEN:
            raise BrowserMatrixBlockedError(
                f"browser matrix capability forbidden: {decision.capability}"
            )
        del actor
        return decision

    def get_browser(self, browser_id: str) -> BrowserMatrixRecord:
        return self._get_record(browser_id)

    def list_browsers(self) -> tuple[BrowserMatrixRecord, ...]:
        return self.repository.list_records()

    def list_audit_events(
        self,
        browser_id: str | None = None,
    ) -> tuple[BrowserMatrixAuditEvent, ...]:
        return self.repository.list_audit_events(browser_id)

    def _transition(
        self,
        record: BrowserMatrixRecord,
        target_state: str,
        *,
        actor: str,
        event_type: str,
        metadata: Mapping[str, object],
    ) -> BrowserMatrixRecord:
        try:
            validate_browser_matrix_transition(record.lifecycle_state, target_state)
        except ValueError as exc:
            raise BrowserMatrixTransitionError(str(exc)) from exc
        updated_entry = replace(
            record.entry,
            lifecycle_state=target_state,
            updated_at=self._now(),
            metadata=record.entry.metadata,
            version_metadata=record.entry.version_metadata,
        )
        updated_record = record.with_entry(updated_entry)
        self.repository.update_record(updated_record)
        self._append_audit(
            updated_record,
            event_type=event_type,
            actor=actor,
            metadata=metadata,
        )
        return updated_record

    def _append_audit(
        self,
        record: BrowserMatrixRecord,
        *,
        event_type: str,
        actor: str,
        metadata: Mapping[str, object],
    ) -> BrowserMatrixAuditEvent:
        return self.repository.append_audit_event(
            new_browser_matrix_audit_event(
                browser_id=record.browser_id,
                event_type=event_type,
                lifecycle_state=record.lifecycle_state,
                actor=actor,
                metadata=normalize_browser_metadata(metadata),
                now=self._now(),
            )
        )

    def _get_record(self, browser_id: str) -> BrowserMatrixRecord:
        record = self.repository.get_record(browser_id)
        if record is None:
            raise BrowserMatrixRecordNotFoundError("browser matrix record not found")
        return record

    def _now(self) -> datetime:
        value = self._clock()
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    @staticmethod
    def _admission_status_for_request(request: BrowserMatrixAdmissionRequest) -> str:
        if request.engine_family in {"chromium", "firefox", "webkit"}:
            return "admitted"
        if request.engine_family == "future_mobile_browser_engine":
            return "future"
        return "blocked"


def default_browser_matrix_owners() -> BrowserMatrixOwners:
    return BrowserMatrixOwners(
        matrix_owner="PR.8 Browser Matrix Foundation",
        authority_owner="PR.8 Cross-Browser Acceptance Validation Authority",
        lifecycle_owner="PR.8 Browser Matrix Lifecycle Owner",
        registry_owner="PR.8 Browser Matrix Registry Owner",
        admission_owner="PR.8 Browser Admission Owner",
        metadata_owner="PR.8 Browser Metadata Owner",
        acceptance_platform_owner_ref="PR.7 Two-Party Acceptance Platform",
    )


__all__ = [
    "CANONICAL_BROWSER_MATRIX_REQUESTS",
    "BrowserMatrixBlockedError",
    "BrowserMatrixError",
    "BrowserMatrixRecordNotFoundError",
    "BrowserMatrixService",
    "BrowserMatrixTransitionError",
    "default_browser_matrix_owners",
]
