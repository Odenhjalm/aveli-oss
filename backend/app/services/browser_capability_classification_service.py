from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timezone
from typing import Mapping

from ..browser_capability_classification.capabilities import (
    BROWSER_CAPABILITY_CLASSIFICATION_CAPABILITY_FORBIDDEN,
    BrowserCapabilityClassificationCapabilityDecision,
    classify_browser_capability_classification_capability,
)
from ..browser_capability_classification.dtos import (
    BrowserCapabilityClassificationEntry,
    BrowserCapabilityClassificationOwners,
    BrowserCapabilityClassificationRequest,
    normalize_browser_capability_classification_metadata,
    validate_browser_capability_classification_request,
)
from ..browser_capability_classification.lifecycle import (
    validate_browser_capability_classification_transition,
)
from ..browser_capability_classification.registry import (
    BROWSER_CAPABILITY_CLASSIFICATION_REGISTRY,
    BROWSER_CAPABILITY_SURFACE_REGISTRY,
)
from ..repositories.browser_capability_classification import (
    BrowserCapabilityClassificationAuditEvent,
    BrowserCapabilityClassificationRecord,
    BrowserCapabilityClassificationRepository,
    InMemoryBrowserCapabilityClassificationRepository,
    new_browser_capability_classification_audit_event,
    new_browser_capability_classification_record,
)

DEFAULT_BROWSER_CAPABILITY_CLASSIFICATION_ACTOR = (
    "pr8_browser_capability_classification"
)


class BrowserCapabilityClassificationError(RuntimeError):
    pass


class BrowserCapabilityClassificationBlockedError(
    BrowserCapabilityClassificationError
):
    pass


class BrowserCapabilityClassificationNotFoundError(
    BrowserCapabilityClassificationError
):
    pass


class BrowserCapabilityClassificationTransitionError(
    BrowserCapabilityClassificationError
):
    pass


class BrowserCapabilityClassificationService:

    def __init__(
        self,
        *,
        repository: BrowserCapabilityClassificationRepository | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.repository = (
            repository or InMemoryBrowserCapabilityClassificationRepository()
        )
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    def declare_classification(
        self,
        request: BrowserCapabilityClassificationRequest,
        *,
        actor: str = DEFAULT_BROWSER_CAPABILITY_CLASSIFICATION_ACTOR,
    ) -> BrowserCapabilityClassificationRecord:
        validate_browser_capability_classification_request(request)
        now = self._now()
        definition = BROWSER_CAPABILITY_CLASSIFICATION_REGISTRY[
            request.classification_state
        ]
        entry = BrowserCapabilityClassificationEntry(
            classification_id=request.classification_id,
            orchestration_id=request.orchestration_id,
            execution_id=request.execution_id,
            browser_id=request.browser_id,
            engine_family=request.engine_family,
            capability_surface=request.capability_surface,
            classification_state=request.classification_state,
            observed_capability=request.observed_capability,
            reason_code=request.reason_code,
            lifecycle_state="declared",
            fail_closed=definition.fail_closed,
            product_truth_unchanged=definition.product_truth_unchanged,
            owners=request.owners,
            created_at=now,
            updated_at=now,
            observed_at=request.observed_at,
            metadata=request.metadata,
        )
        record = self.repository.create_record(
            new_browser_capability_classification_record(entry)
        )
        self._append_audit(
            record,
            event_type="browser_capability_classification_declared",
            actor=actor,
            metadata={
                "classification_state": record.entry.classification_state,
                "capability_surface": record.entry.capability_surface,
                "browser_execution": "consumed_only",
                "acceptance_evidence_status": "not_created",
                "acceptance_comparison_status": "not_performed",
                "support_projection_status": "not_performed",
                "product_truth_status": "unchanged",
            },
        )
        return record

    def register_classification(
        self,
        classification_id: str,
        *,
        actor: str = DEFAULT_BROWSER_CAPABILITY_CLASSIFICATION_ACTOR,
    ) -> BrowserCapabilityClassificationRecord:
        return self._transition(
            self._get_record(classification_id),
            "registered",
            actor=actor,
            event_type="browser_capability_classification_registered",
            metadata={"classification_registry": "canonical"},
        )

    def bind_observation(
        self,
        classification_id: str,
        *,
        actor: str = DEFAULT_BROWSER_CAPABILITY_CLASSIFICATION_ACTOR,
    ) -> BrowserCapabilityClassificationRecord:
        return self._transition(
            self._get_record(classification_id),
            "observation_bound",
            actor=actor,
            event_type="browser_capability_observation_bound",
            metadata={
                "browser_execution": "consumed_only",
                "acceptance_evidence_status": "not_created",
            },
        )

    def classify_capability(
        self,
        classification_id: str,
        *,
        actor: str = DEFAULT_BROWSER_CAPABILITY_CLASSIFICATION_ACTOR,
    ) -> BrowserCapabilityClassificationRecord:
        record = self._get_record(classification_id)
        if record.lifecycle_state == "declared":
            record = self.register_classification(classification_id, actor=actor)
        if record.lifecycle_state == "registered":
            record = self.bind_observation(classification_id, actor=actor)
        return self._transition(
            record,
            "classified",
            actor=actor,
            event_type="browser_capability_classified",
            metadata={
                "classification_state": record.entry.classification_state,
                "fail_closed": record.entry.fail_closed,
                "product_truth_status": "unchanged",
                "product_quality_status": "not_evaluated",
                "acceptance_evidence_status": "not_created",
                "acceptance_comparison_status": "not_performed",
                "support_projection_status": "not_performed",
            },
        )

    def declare_and_classify(
        self,
        request: BrowserCapabilityClassificationRequest,
        *,
        actor: str = DEFAULT_BROWSER_CAPABILITY_CLASSIFICATION_ACTOR,
    ) -> BrowserCapabilityClassificationRecord:
        record = self.declare_classification(request, actor=actor)
        return self.classify_capability(record.classification_id, actor=actor)

    def cancel_classification(
        self,
        classification_id: str,
        *,
        actor: str = DEFAULT_BROWSER_CAPABILITY_CLASSIFICATION_ACTOR,
        reason: str = "cancelled_by_capability_lifecycle_owner",
    ) -> BrowserCapabilityClassificationRecord:
        return self._transition(
            self._get_record(classification_id),
            "cancelled",
            actor=actor,
            event_type="browser_capability_classification_cancelled",
            metadata={"reason": reason},
        )

    def check_capability(
        self,
        capability: str,
        *,
        actor: str = DEFAULT_BROWSER_CAPABILITY_CLASSIFICATION_ACTOR,
    ) -> BrowserCapabilityClassificationCapabilityDecision:
        decision = classify_browser_capability_classification_capability(capability)
        if decision.decision == BROWSER_CAPABILITY_CLASSIFICATION_CAPABILITY_FORBIDDEN:
            raise BrowserCapabilityClassificationBlockedError(
                "browser capability classification capability forbidden: "
                f"{decision.capability}"
            )
        del actor
        return decision

    def get_classification(
        self,
        classification_id: str,
    ) -> BrowserCapabilityClassificationRecord:
        return self._get_record(classification_id)

    def list_classifications(self) -> tuple[BrowserCapabilityClassificationRecord, ...]:
        return self.repository.list_records()

    def list_audit_events(
        self,
        classification_id: str | None = None,
    ) -> tuple[BrowserCapabilityClassificationAuditEvent, ...]:
        return self.repository.list_audit_events(classification_id)

    def classification_registry(self) -> Mapping[str, object]:
        return BROWSER_CAPABILITY_CLASSIFICATION_REGISTRY

    def surface_registry(self) -> Mapping[str, object]:
        return BROWSER_CAPABILITY_SURFACE_REGISTRY

    def _transition(
        self,
        record: BrowserCapabilityClassificationRecord,
        target_state: str,
        *,
        actor: str,
        event_type: str,
        metadata: Mapping[str, object],
    ) -> BrowserCapabilityClassificationRecord:
        try:
            validate_browser_capability_classification_transition(
                record.lifecycle_state,
                target_state,
            )
        except ValueError as exc:
            raise BrowserCapabilityClassificationTransitionError(str(exc)) from exc
        updated_entry = replace(
            record.entry,
            lifecycle_state=target_state,
            updated_at=self._now(),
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
        record: BrowserCapabilityClassificationRecord,
        *,
        event_type: str,
        actor: str,
        metadata: Mapping[str, object],
    ) -> BrowserCapabilityClassificationAuditEvent:
        return self.repository.append_audit_event(
            new_browser_capability_classification_audit_event(
                classification_id=record.classification_id,
                orchestration_id=record.entry.orchestration_id,
                execution_id=record.entry.execution_id,
                event_type=event_type,
                lifecycle_state=record.lifecycle_state,
                actor=actor,
                metadata=normalize_browser_capability_classification_metadata(
                    metadata
                ),
                now=self._now(),
            )
        )

    def _get_record(
        self,
        classification_id: str,
    ) -> BrowserCapabilityClassificationRecord:
        record = self.repository.get_record(str(classification_id))
        if record is None:
            raise BrowserCapabilityClassificationNotFoundError(
                "browser capability classification record not found"
            )
        return record

    def _now(self) -> datetime:
        value = self._clock()
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


def default_browser_capability_classification_owners() -> (
    BrowserCapabilityClassificationOwners
):
    return BrowserCapabilityClassificationOwners(
        classification_owner="PR8.4 Browser Capability Classification",
        registry_owner="PR8.4 Browser Capability Registry Owner",
        lifecycle_owner="PR8.4 Browser Capability Lifecycle Owner",
        metadata_owner="PR8.4 Browser Capability Metadata Owner",
        audit_owner="PR8.4 Browser Capability Audit Owner",
        persistence_owner="PR8.4 Browser Capability Persistence Owner",
        browser_matrix_owner_ref="PR8.2 Browser Matrix Foundation",
        runtime_orchestration_owner_ref="PR8.3 Cross-Browser Runtime Orchestration",
        acceptance_platform_owner_ref="PR.7 Two-Party Acceptance Platform",
    )


__all__ = [
    "BrowserCapabilityClassificationBlockedError",
    "BrowserCapabilityClassificationError",
    "BrowserCapabilityClassificationNotFoundError",
    "BrowserCapabilityClassificationService",
    "BrowserCapabilityClassificationTransitionError",
    "default_browser_capability_classification_owners",
]
