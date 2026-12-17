from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timezone
from typing import Mapping

from ..cross_browser_evidence.capabilities import (
    CROSS_BROWSER_EVIDENCE_CAPABILITY_FORBIDDEN,
    CrossBrowserEvidenceCapabilityDecision,
    classify_cross_browser_evidence_capability,
)
from ..cross_browser_evidence.dtos import (
    CANONICAL_ACCEPTANCE_EVIDENCE_CLASSES,
    CrossBrowserEvidenceCompositionEntry,
    CrossBrowserEvidenceCompositionRequest,
    CrossBrowserEvidenceOwners,
    normalize_cross_browser_evidence_metadata,
    validate_cross_browser_evidence_request,
)
from ..cross_browser_evidence.lifecycle import (
    validate_cross_browser_evidence_transition,
)
from ..repositories.cross_browser_evidence import (
    CrossBrowserEvidenceAuditEvent,
    CrossBrowserEvidenceRecord,
    CrossBrowserEvidenceRepository,
    InMemoryCrossBrowserEvidenceRepository,
    new_cross_browser_evidence_audit_event,
    new_cross_browser_evidence_record,
)

DEFAULT_CROSS_BROWSER_EVIDENCE_ACTOR = "pr8_cross_browser_evidence_model"


class CrossBrowserEvidenceError(RuntimeError):
    pass


class CrossBrowserEvidenceBlockedError(CrossBrowserEvidenceError):
    pass


class CrossBrowserEvidenceNotFoundError(CrossBrowserEvidenceError):
    pass


class CrossBrowserEvidenceTransitionError(CrossBrowserEvidenceError):
    pass


class CrossBrowserEvidenceService:

    def __init__(
        self,
        *,
        repository: CrossBrowserEvidenceRepository | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.repository = repository or InMemoryCrossBrowserEvidenceRepository()
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    def declare_composition(
        self,
        request: CrossBrowserEvidenceCompositionRequest,
        *,
        actor: str = DEFAULT_CROSS_BROWSER_EVIDENCE_ACTOR,
    ) -> CrossBrowserEvidenceRecord:
        validate_cross_browser_evidence_request(request)
        now = self._now()
        entry = CrossBrowserEvidenceCompositionEntry(
            composition_id=request.composition_id,
            acceptance_evidence_id=request.acceptance_evidence_id,
            acceptance_evidence_class=request.acceptance_evidence_class,
            trace_id=request.trace_id,
            runtime_id=request.runtime_id,
            orchestration_id=request.orchestration_id,
            execution_id=request.execution_id,
            browser_id=request.browser_id,
            engine_family=request.engine_family,
            capability_classification_id=request.capability_classification_id,
            capability_surface=request.capability_surface,
            classification_state=request.classification_state,
            correlation_key=request.correlation_key,
            lifecycle_state="declared",
            browser_neutral=True,
            acceptance_truth_unchanged=True,
            evidence_authority_unchanged=True,
            owners=request.owners,
            created_at=now,
            updated_at=now,
            observed_at=request.observed_at,
            metadata=request.metadata,
        )
        record = self.repository.create_record(
            new_cross_browser_evidence_record(entry)
        )
        self._append_audit(
            record,
            event_type="cross_browser_evidence_declared",
            actor=actor,
            metadata={
                "acceptance_evidence_status": "consumed_only",
                "capability_classification": "consumed_only",
                "browser_comparison_status": "not_performed",
                "support_projection_status": "not_performed",
                "browser_scoring_status": "not_performed",
                "acceptance_truth_status": "unchanged",
                "evidence_authority_status": "unchanged",
            },
        )
        return record

    def bind_acceptance_evidence(
        self,
        composition_id: str,
        *,
        actor: str = DEFAULT_CROSS_BROWSER_EVIDENCE_ACTOR,
    ) -> CrossBrowserEvidenceRecord:
        return self._transition(
            self._get_record(composition_id),
            "acceptance_evidence_bound",
            actor=actor,
            event_type="cross_browser_acceptance_evidence_bound",
            metadata={
                "acceptance_evidence_status": "consumed_only",
                "evidence_creation_status": "not_performed",
                "evidence_verification_status": "consumed_only",
            },
        )

    def compose_metadata(
        self,
        composition_id: str,
        *,
        actor: str = DEFAULT_CROSS_BROWSER_EVIDENCE_ACTOR,
    ) -> CrossBrowserEvidenceRecord:
        record = self._get_record(composition_id)
        if record.lifecycle_state == "declared":
            record = self.bind_acceptance_evidence(composition_id, actor=actor)
        return self._transition(
            record,
            "metadata_composed",
            actor=actor,
            event_type="cross_browser_evidence_metadata_composed",
            metadata={
                "browser_metadata": "composed",
                "raw_evidence_status": "not_stored",
                "browser_comparison_status": "not_performed",
                "support_projection_status": "not_performed",
            },
        )

    def correlate_evidence(
        self,
        composition_id: str,
        *,
        actor: str = DEFAULT_CROSS_BROWSER_EVIDENCE_ACTOR,
    ) -> CrossBrowserEvidenceRecord:
        record = self._get_record(composition_id)
        if record.lifecycle_state == "declared":
            record = self.bind_acceptance_evidence(composition_id, actor=actor)
        if record.lifecycle_state == "acceptance_evidence_bound":
            record = self.compose_metadata(composition_id, actor=actor)
        return self._transition(
            record,
            "correlated",
            actor=actor,
            event_type="cross_browser_evidence_correlated",
            metadata={
                "correlation_key": record.entry.correlation_key,
                "capability_classification": "linked",
                "browser_comparison_status": "not_performed",
                "support_projection_status": "not_performed",
            },
        )

    def retain_composition(
        self,
        composition_id: str,
        *,
        actor: str = DEFAULT_CROSS_BROWSER_EVIDENCE_ACTOR,
    ) -> CrossBrowserEvidenceRecord:
        record = self._get_record(composition_id)
        if record.lifecycle_state == "declared":
            record = self.bind_acceptance_evidence(composition_id, actor=actor)
        if record.lifecycle_state == "acceptance_evidence_bound":
            record = self.compose_metadata(composition_id, actor=actor)
        if record.lifecycle_state == "metadata_composed":
            record = self.correlate_evidence(composition_id, actor=actor)
        return self._transition(
            record,
            "retained",
            actor=actor,
            event_type="cross_browser_evidence_retained",
            metadata={
                "retention_authority": "acceptance_evidence_consumed",
                "browser_comparison_status": "not_performed",
                "support_projection_status": "not_performed",
                "product_truth_status": "unchanged",
            },
        )

    def declare_and_retain(
        self,
        request: CrossBrowserEvidenceCompositionRequest,
        *,
        actor: str = DEFAULT_CROSS_BROWSER_EVIDENCE_ACTOR,
    ) -> CrossBrowserEvidenceRecord:
        record = self.declare_composition(request, actor=actor)
        return self.retain_composition(record.composition_id, actor=actor)

    def cancel_composition(
        self,
        composition_id: str,
        *,
        actor: str = DEFAULT_CROSS_BROWSER_EVIDENCE_ACTOR,
        reason: str = "cancelled_by_cross_browser_evidence_lifecycle_owner",
    ) -> CrossBrowserEvidenceRecord:
        return self._transition(
            self._get_record(composition_id),
            "cancelled",
            actor=actor,
            event_type="cross_browser_evidence_cancelled",
            metadata={"reason": reason},
        )

    def check_capability(
        self,
        capability: str,
        *,
        actor: str = DEFAULT_CROSS_BROWSER_EVIDENCE_ACTOR,
    ) -> CrossBrowserEvidenceCapabilityDecision:
        decision = classify_cross_browser_evidence_capability(capability)
        if decision.decision == CROSS_BROWSER_EVIDENCE_CAPABILITY_FORBIDDEN:
            raise CrossBrowserEvidenceBlockedError(
                "cross-browser evidence capability forbidden: "
                f"{decision.capability}"
            )
        del actor
        return decision

    def get_composition(
        self,
        composition_id: str,
    ) -> CrossBrowserEvidenceRecord:
        return self._get_record(composition_id)

    def list_compositions(self) -> tuple[CrossBrowserEvidenceRecord, ...]:
        return self.repository.list_records()

    def list_correlated_compositions(
        self,
        correlation_key: str,
    ) -> tuple[CrossBrowserEvidenceRecord, ...]:
        return self.repository.list_records_by_correlation_key(correlation_key)

    def list_audit_events(
        self,
        composition_id: str | None = None,
    ) -> tuple[CrossBrowserEvidenceAuditEvent, ...]:
        return self.repository.list_audit_events(composition_id)

    def acceptance_evidence_classes(self) -> frozenset[str]:
        return CANONICAL_ACCEPTANCE_EVIDENCE_CLASSES

    def _transition(
        self,
        record: CrossBrowserEvidenceRecord,
        target_state: str,
        *,
        actor: str,
        event_type: str,
        metadata: Mapping[str, object],
    ) -> CrossBrowserEvidenceRecord:
        try:
            validate_cross_browser_evidence_transition(
                record.lifecycle_state,
                target_state,
            )
        except ValueError as exc:
            raise CrossBrowserEvidenceTransitionError(str(exc)) from exc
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
        record: CrossBrowserEvidenceRecord,
        *,
        event_type: str,
        actor: str,
        metadata: Mapping[str, object],
    ) -> CrossBrowserEvidenceAuditEvent:
        return self.repository.append_audit_event(
            new_cross_browser_evidence_audit_event(
                composition_id=record.composition_id,
                orchestration_id=record.entry.orchestration_id,
                execution_id=record.entry.execution_id,
                event_type=event_type,
                lifecycle_state=record.lifecycle_state,
                actor=actor,
                metadata=normalize_cross_browser_evidence_metadata(metadata),
                now=self._now(),
            )
        )

    def _get_record(
        self,
        composition_id: str,
    ) -> CrossBrowserEvidenceRecord:
        record = self.repository.get_record(str(composition_id))
        if record is None:
            raise CrossBrowserEvidenceNotFoundError(
                "cross-browser evidence composition record not found"
            )
        return record

    def _now(self) -> datetime:
        value = self._clock()
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


def default_cross_browser_evidence_owners() -> CrossBrowserEvidenceOwners:
    return CrossBrowserEvidenceOwners(
        composition_owner="PR8.5 Cross-Browser Evidence Model",
        metadata_owner="PR8.5 Browser-Aware Evidence Metadata Owner",
        lifecycle_owner="PR8.5 Cross-Browser Evidence Lifecycle Owner",
        correlation_owner="PR8.5 Cross-Browser Evidence Correlation Owner",
        audit_owner="PR8.5 Cross-Browser Evidence Audit Owner",
        persistence_owner="PR8.5 Cross-Browser Evidence Persistence Owner",
        acceptance_evidence_owner_ref="SAF.7 Acceptance Evidence Authority",
        capability_classification_owner_ref=(
            "PR8.4 Browser Capability Classification"
        ),
        runtime_orchestration_owner_ref="PR8.3 Cross-Browser Runtime Orchestration",
        acceptance_platform_owner_ref="PR.7 Two-Party Acceptance Platform",
    )


__all__ = [
    "CrossBrowserEvidenceBlockedError",
    "CrossBrowserEvidenceError",
    "CrossBrowserEvidenceNotFoundError",
    "CrossBrowserEvidenceService",
    "CrossBrowserEvidenceTransitionError",
    "default_cross_browser_evidence_owners",
]
