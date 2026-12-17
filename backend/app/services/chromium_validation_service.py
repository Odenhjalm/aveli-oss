from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timezone
from typing import Mapping

from ..browser_capability_classification.dtos import (
    BrowserCapabilityClassificationRequest,
)
from ..chromium_validation.capabilities import (
    CHROMIUM_VALIDATION_CAPABILITY_FORBIDDEN,
    ChromiumValidationCapabilityDecision,
    classify_chromium_validation_capability,
)
from ..chromium_validation.dtos import (
    CHROMIUM_BROWSER_CLASS,
    CHROMIUM_BROWSER_ID,
    CHROMIUM_ENGINE_FAMILY,
    ChromiumCapabilityObservationRequest,
    ChromiumEvidenceHookRequest,
    ChromiumValidationEntry,
    ChromiumValidationOwners,
    ChromiumValidationRequest,
    normalize_chromium_validation_metadata,
    validate_chromium_validation_request,
)
from ..chromium_validation.lifecycle import validate_chromium_validation_transition
from ..cross_browser_evidence.dtos import CrossBrowserEvidenceCompositionRequest
from ..cross_browser_runtime.dtos import CrossBrowserExecutionRecord
from ..repositories.chromium_validation import (
    ChromiumValidationAuditEvent,
    ChromiumValidationRecord,
    ChromiumValidationRepository,
    InMemoryChromiumValidationRepository,
    new_chromium_validation_audit_event,
    new_chromium_validation_record,
)
from .browser_capability_classification_service import (
    BrowserCapabilityClassificationService,
    default_browser_capability_classification_owners,
)
from .cross_browser_evidence_service import (
    CrossBrowserEvidenceService,
    default_cross_browser_evidence_owners,
)

DEFAULT_CHROMIUM_VALIDATION_ACTOR = "pr8_chromium_validation"


class ChromiumValidationError(RuntimeError):
    pass


class ChromiumValidationBlockedError(ChromiumValidationError):
    pass


class ChromiumValidationNotFoundError(ChromiumValidationError):
    pass


class ChromiumValidationTransitionError(ChromiumValidationError):
    pass


class ChromiumValidationService:

    def __init__(
        self,
        *,
        repository: ChromiumValidationRepository | None = None,
        classification_service: BrowserCapabilityClassificationService | None = None,
        evidence_service: CrossBrowserEvidenceService | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.repository = repository or InMemoryChromiumValidationRepository()
        self.classification_service = (
            classification_service or BrowserCapabilityClassificationService()
        )
        self.evidence_service = evidence_service or CrossBrowserEvidenceService()
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    def declare_validation(
        self,
        request: ChromiumValidationRequest,
        *,
        actor: str = DEFAULT_CHROMIUM_VALIDATION_ACTOR,
    ) -> ChromiumValidationRecord:
        validate_chromium_validation_request(request)
        now = self._now()
        entry = ChromiumValidationEntry(
            validation_id=request.validation_id,
            trace_id=request.trace_id,
            runtime_id=request.runtime_id,
            orchestration_id=request.orchestration_id,
            execution_id=request.execution_id,
            browser_id=request.browser_id,
            engine_family=request.engine_family,
            browser_class=request.browser_class,
            pr7_runner_ref=request.pr7_runner_ref,
            acceptance_flow_ref=request.acceptance_flow_ref,
            lifecycle_state="declared",
            validation_outcome="not_started",
            capability_classification_ids=(),
            evidence_composition_ids=(),
            cleanup_verified=False,
            acceptance_flow_reused=True,
            chromium_is_reference=False,
            browser_neutral=True,
            acceptance_truth_unchanged=True,
            owners=request.owners,
            created_at=now,
            updated_at=now,
            started_at=request.started_at,
            completed_at=None,
            metadata=request.metadata,
        )
        record = self.repository.create_record(
            new_chromium_validation_record(entry)
        )
        self._append_audit(
            record,
            event_type="chromium_validation_declared",
            actor=actor,
            metadata={
                "acceptance_platform_status": "consumed_only",
                "pr7_acceptance_flow": "reused",
                "chromium_reference_status": "not_product_truth",
                "browser_comparison_status": "not_performed",
                "support_projection_status": "not_performed",
                "browser_scoring_status": "not_performed",
            },
        )
        return record

    def bind_acceptance_platform(
        self,
        validation_id: str,
        *,
        actor: str = DEFAULT_CHROMIUM_VALIDATION_ACTOR,
    ) -> ChromiumValidationRecord:
        return self._transition(
            self._get_record(validation_id),
            "acceptance_platform_bound",
            actor=actor,
            event_type="chromium_acceptance_platform_bound",
            metadata={
                "acceptance_platform_status": "consumed_only",
                "pr7_acceptance_flow": "reused",
            },
        )

    def bind_chromium_execution(
        self,
        validation_id: str,
        execution: CrossBrowserExecutionRecord,
        *,
        actor: str = DEFAULT_CHROMIUM_VALIDATION_ACTOR,
    ) -> ChromiumValidationRecord:
        self._validate_chromium_execution_record(validation_id, execution)
        record = self._get_record(validation_id)
        if record.lifecycle_state == "declared":
            record = self.bind_acceptance_platform(validation_id, actor=actor)
        return self._transition(
            record,
            "chromium_execution_bound",
            actor=actor,
            event_type="chromium_execution_bound",
            metadata={
                "runtime_orchestration_status": "consumed_only",
                "execution_outcome": execution.outcome,
                "execution_lifecycle": execution.lifecycle_state,
                "cleanup_required": execution.cleanup_required,
            },
        )

    def observe_capability(
        self,
        validation_id: str,
        observation: ChromiumCapabilityObservationRequest,
        *,
        actor: str = DEFAULT_CHROMIUM_VALIDATION_ACTOR,
    ) -> ChromiumValidationRecord:
        record = self._get_record(validation_id)
        if observation.validation_id != record.validation_id:
            raise ChromiumValidationBlockedError(
                "Chromium capability observation validation id mismatch"
            )
        if record.lifecycle_state == "declared":
            record = self.bind_acceptance_platform(validation_id, actor=actor)
        if record.lifecycle_state != "chromium_execution_bound":
            raise ChromiumValidationTransitionError(
                "Chromium execution must be bound before capability observation"
            )
        classification = self.classification_service.declare_and_classify(
            BrowserCapabilityClassificationRequest(
                classification_id=observation.classification_id,
                orchestration_id=record.entry.orchestration_id,
                execution_id=record.entry.execution_id,
                browser_id=record.entry.browser_id,
                engine_family=record.entry.engine_family,
                capability_surface=observation.capability_surface,
                classification_state=observation.classification_state,
                observed_capability=observation.observed_capability,
                reason_code=observation.reason_code,
                owners=default_browser_capability_classification_owners(),
                observed_at=observation.observed_at,
                metadata=observation.metadata,
            ),
            actor=actor,
        )
        return self._transition(
            record,
            "capability_observed",
            actor=actor,
            event_type="chromium_capability_observed",
            metadata={
                "capability_classification_status": "delegated_to_pr8_4",
                "classification_id": classification.entry.classification_id,
                "classification_state": classification.entry.classification_state,
                "capability_surface": classification.entry.capability_surface,
                "product_truth_status": "unchanged",
            },
            classification_id=classification.entry.classification_id,
        )

    def attach_evidence_hook(
        self,
        validation_id: str,
        hook: ChromiumEvidenceHookRequest,
        *,
        actor: str = DEFAULT_CHROMIUM_VALIDATION_ACTOR,
    ) -> ChromiumValidationRecord:
        record = self._get_record(validation_id)
        if hook.validation_id != record.validation_id:
            raise ChromiumValidationBlockedError(
                "Chromium evidence hook validation id mismatch"
            )
        if record.lifecycle_state != "capability_observed":
            raise ChromiumValidationTransitionError(
                "Chromium capability must be observed before evidence hook"
            )
        if hook.capability_classification_id not in (
            record.entry.capability_classification_ids
        ):
            raise ChromiumValidationBlockedError(
                "Chromium evidence hook must reference observed classification"
            )
        evidence = self.evidence_service.declare_and_retain(
            CrossBrowserEvidenceCompositionRequest(
                composition_id=hook.composition_id,
                acceptance_evidence_id=hook.acceptance_evidence_id,
                acceptance_evidence_class=hook.acceptance_evidence_class,
                trace_id=record.entry.trace_id,
                runtime_id=record.entry.runtime_id,
                orchestration_id=record.entry.orchestration_id,
                execution_id=record.entry.execution_id,
                browser_id=record.entry.browser_id,
                engine_family=record.entry.engine_family,
                capability_classification_id=hook.capability_classification_id,
                capability_surface=hook.capability_surface,
                classification_state=hook.classification_state,
                correlation_key=hook.correlation_key,
                owners=default_cross_browser_evidence_owners(),
                observed_at=hook.observed_at,
                metadata=hook.metadata,
            ),
            actor=actor,
        )
        return self._transition(
            record,
            "evidence_hook_attached",
            actor=actor,
            event_type="chromium_evidence_hook_attached",
            metadata={
                "cross_browser_evidence_status": "delegated_to_pr8_5",
                "evidence_composition_id": evidence.entry.composition_id,
                "acceptance_evidence_status": "consumed_only",
                "evidence_creation_status": "not_performed",
                "browser_comparison_status": "not_performed",
            },
            evidence_composition_id=evidence.entry.composition_id,
        )

    def verify_cleanup(
        self,
        validation_id: str,
        *,
        actor: str = DEFAULT_CHROMIUM_VALIDATION_ACTOR,
    ) -> ChromiumValidationRecord:
        return self._transition(
            self._get_record(validation_id),
            "cleanup_verified",
            actor=actor,
            event_type="chromium_cleanup_verified",
            metadata={
                "cleanup_authority": "acceptance_trace_cleanup_consumed",
                "cleanup_verified": True,
            },
            cleanup_verified=True,
        )

    def complete_validation(
        self,
        validation_id: str,
        *,
        actor: str = DEFAULT_CHROMIUM_VALIDATION_ACTOR,
    ) -> ChromiumValidationRecord:
        return self._transition(
            self._get_record(validation_id),
            "completed",
            actor=actor,
            event_type="chromium_validation_completed",
            metadata={
                "validation_outcome": "validated",
                "chromium_reference_status": "not_product_truth",
                "browser_comparison_status": "not_performed",
                "support_projection_status": "not_performed",
                "browser_scoring_status": "not_performed",
            },
            validation_outcome="validated",
            completed_at=self._now(),
        )

    def cancel_validation(
        self,
        validation_id: str,
        *,
        actor: str = DEFAULT_CHROMIUM_VALIDATION_ACTOR,
        reason: str = "cancelled_by_chromium_validation_lifecycle_owner",
    ) -> ChromiumValidationRecord:
        return self._transition(
            self._get_record(validation_id),
            "cancelled",
            actor=actor,
            event_type="chromium_validation_cancelled",
            metadata={"reason": reason},
            validation_outcome="cancelled",
            completed_at=self._now(),
        )

    def check_capability(
        self,
        capability: str,
        *,
        actor: str = DEFAULT_CHROMIUM_VALIDATION_ACTOR,
    ) -> ChromiumValidationCapabilityDecision:
        decision = classify_chromium_validation_capability(capability)
        if decision.decision == CHROMIUM_VALIDATION_CAPABILITY_FORBIDDEN:
            raise ChromiumValidationBlockedError(
                f"Chromium validation capability forbidden: {decision.capability}"
            )
        del actor
        return decision

    def get_validation(self, validation_id: str) -> ChromiumValidationRecord:
        return self._get_record(validation_id)

    def list_validations(self) -> tuple[ChromiumValidationRecord, ...]:
        return self.repository.list_records()

    def list_audit_events(
        self,
        validation_id: str | None = None,
    ) -> tuple[ChromiumValidationAuditEvent, ...]:
        return self.repository.list_audit_events(validation_id)

    def _transition(
        self,
        record: ChromiumValidationRecord,
        target_state: str,
        *,
        actor: str,
        event_type: str,
        metadata: Mapping[str, object],
        classification_id: str | None = None,
        evidence_composition_id: str | None = None,
        cleanup_verified: bool | None = None,
        validation_outcome: str | None = None,
        completed_at: datetime | None = None,
    ) -> ChromiumValidationRecord:
        try:
            validate_chromium_validation_transition(
                record.lifecycle_state,
                target_state,
            )
        except ValueError as exc:
            raise ChromiumValidationTransitionError(str(exc)) from exc
        classification_ids = record.entry.capability_classification_ids
        if classification_id is not None:
            normalized_classification_id = str(classification_id).strip().lower()
            classification_ids = (*classification_ids, normalized_classification_id)
        evidence_ids = record.entry.evidence_composition_ids
        if evidence_composition_id is not None:
            normalized_evidence_id = str(evidence_composition_id).strip().lower()
            evidence_ids = (*evidence_ids, normalized_evidence_id)
        updated_entry = replace(
            record.entry,
            lifecycle_state=target_state,
            validation_outcome=validation_outcome or record.entry.validation_outcome,
            capability_classification_ids=classification_ids,
            evidence_composition_ids=evidence_ids,
            cleanup_verified=(
                record.entry.cleanup_verified
                if cleanup_verified is None
                else cleanup_verified
            ),
            completed_at=completed_at or record.entry.completed_at,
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
        record: ChromiumValidationRecord,
        *,
        event_type: str,
        actor: str,
        metadata: Mapping[str, object],
    ) -> ChromiumValidationAuditEvent:
        return self.repository.append_audit_event(
            new_chromium_validation_audit_event(
                validation_id=record.validation_id,
                orchestration_id=record.entry.orchestration_id,
                execution_id=record.entry.execution_id,
                event_type=event_type,
                lifecycle_state=record.lifecycle_state,
                actor=actor,
                metadata=normalize_chromium_validation_metadata(metadata),
                now=self._now(),
            )
        )

    def _get_record(self, validation_id: str) -> ChromiumValidationRecord:
        record = self.repository.get_record(str(validation_id))
        if record is None:
            raise ChromiumValidationNotFoundError(
                "Chromium validation record not found"
            )
        return record

    def _validate_chromium_execution_record(
        self,
        validation_id: str,
        execution: CrossBrowserExecutionRecord,
    ) -> None:
        record = self._get_record(validation_id)
        if execution.browser_id != CHROMIUM_BROWSER_ID:
            raise ChromiumValidationBlockedError(
                "Chromium validation requires chromium browser execution"
            )
        if execution.engine_family != CHROMIUM_ENGINE_FAMILY:
            raise ChromiumValidationBlockedError(
                "Chromium validation requires chromium engine family"
            )
        if execution.browser_class != CHROMIUM_BROWSER_CLASS:
            raise ChromiumValidationBlockedError(
                "Chromium validation requires required desktop browser class"
            )
        if execution.execution_id != record.entry.execution_id:
            raise ChromiumValidationBlockedError(
                "Chromium execution id does not match validation request"
            )
        if execution.orchestration_id != record.entry.orchestration_id:
            raise ChromiumValidationBlockedError(
                "Chromium orchestration id does not match validation request"
            )
        if execution.lifecycle_state != "completed" or execution.outcome != "completed":
            raise ChromiumValidationBlockedError(
                "Chromium validation requires completed runtime execution"
            )
        if execution.cleanup_required is not True:
            raise ChromiumValidationBlockedError(
                "Chromium validation requires cleanup attachment"
            )

    def _now(self) -> datetime:
        value = self._clock()
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


def default_chromium_validation_owners() -> ChromiumValidationOwners:
    return ChromiumValidationOwners(
        validation_owner="PR8.6 Chromium Engine Validation",
        lifecycle_owner="PR8.6 Chromium Validation Lifecycle Owner",
        orchestration_owner="PR8.6 Chromium Validation Orchestration Owner",
        capability_observation_owner=(
            "PR8.6 Chromium Capability Observation Owner"
        ),
        evidence_hook_owner="PR8.6 Chromium Evidence Hook Owner",
        audit_owner="PR8.6 Chromium Validation Audit Owner",
        persistence_owner="PR8.6 Chromium Validation Persistence Owner",
        acceptance_platform_owner_ref="PR.7 Two-Party Acceptance Platform",
        browser_matrix_owner_ref="PR8.2 Browser Matrix Foundation",
        runtime_orchestration_owner_ref="PR8.3 Cross-Browser Runtime Orchestration",
        capability_classification_owner_ref=(
            "PR8.4 Browser Capability Classification"
        ),
        cross_browser_evidence_owner_ref="PR8.5 Cross-Browser Evidence Model",
    )


__all__ = [
    "ChromiumValidationBlockedError",
    "ChromiumValidationError",
    "ChromiumValidationNotFoundError",
    "ChromiumValidationService",
    "ChromiumValidationTransitionError",
    "default_chromium_validation_owners",
]
