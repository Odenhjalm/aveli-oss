from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import replace
from datetime import datetime, timezone
from typing import Any, Mapping

from ..browser_capability_classification.dtos import (
    BROWSER_CAPABILITY_CLASSIFICATION_STATES,
)
from ..browser_comparison_projection.capabilities import (
    BROWSER_COMPARISON_PROJECTION_CAPABILITY_FORBIDDEN,
    BrowserComparisonProjectionCapabilityDecision,
    classify_browser_comparison_projection_capability,
)
from ..browser_comparison_projection.dtos import (
    CANONICAL_COMPARISON_BROWSER_IDS,
    LIMITATION_CLASSIFICATION_STATES,
    BrowserCapabilityComparison,
    BrowserComparisonEntry,
    BrowserComparisonOwners,
    BrowserComparisonRequest,
    SupportProjectionEntry,
    SupportProjectionOwners,
    SupportProjectionRequest,
    normalize_comparison_projection_metadata,
    validate_browser_comparison_request,
    validate_support_projection_request,
)
from ..browser_comparison_projection.lifecycle import (
    validate_browser_comparison_transition,
    validate_support_projection_transition,
)
from ..repositories.browser_comparison_projection import (
    BrowserComparisonAuditEvent,
    BrowserComparisonRecord,
    BrowserComparisonRepository,
    InMemoryBrowserComparisonRepository,
    InMemorySupportProjectionRepository,
    SupportProjectionAuditEvent,
    SupportProjectionRecord,
    SupportProjectionRepository,
    new_browser_comparison_audit_event,
    new_browser_comparison_record,
    new_support_projection_audit_event,
    new_support_projection_record,
)

DEFAULT_BROWSER_COMPARISON_ACTOR = "pr8_browser_comparison"
DEFAULT_SUPPORT_PROJECTION_ACTOR = "pr8_support_projection"


class BrowserComparisonProjectionError(RuntimeError):
    pass


class BrowserComparisonProjectionBlockedError(BrowserComparisonProjectionError):
    pass


class BrowserComparisonProjectionNotFoundError(BrowserComparisonProjectionError):
    pass


class BrowserComparisonProjectionTransitionError(BrowserComparisonProjectionError):
    pass


class BrowserComparisonService:

    def __init__(
        self,
        *,
        repository: BrowserComparisonRepository | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.repository = repository or InMemoryBrowserComparisonRepository()
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    def declare_comparison(
        self,
        request: BrowserComparisonRequest,
        *,
        actor: str = DEFAULT_BROWSER_COMPARISON_ACTOR,
    ) -> BrowserComparisonRecord:
        validate_browser_comparison_request(request)
        now = self._now()
        entry = BrowserComparisonEntry(
            comparison_id=request.comparison_id,
            trace_id=request.trace_id,
            orchestration_id=request.orchestration_id,
            required_browser_ids=request.required_browser_ids,
            validation_ids={},
            evidence_composition_ids=(),
            capability_surfaces=(),
            differences=(),
            lifecycle_state="declared",
            comparison_outcome="not_started",
            deterministic_difference_count=0,
            browser_neutral=True,
            acceptance_truth_unchanged=True,
            product_truth_unchanged=True,
            owners=request.owners,
            created_at=now,
            updated_at=now,
            compared_at=request.compared_at,
            metadata=request.metadata,
        )
        record = self.repository.create_record(new_browser_comparison_record(entry))
        self._append_audit(
            record,
            event_type="browser_comparison_declared",
            actor=actor,
            metadata={
                "browser_validation_status": "not_yet_bound",
                "cross_browser_evidence_status": "not_yet_bound",
                "support_projection_status": "not_performed",
                "browser_scoring_status": "not_performed",
                "browser_ranking_status": "not_performed",
                "product_truth_status": "unchanged",
            },
        )
        return record

    def bind_browser_evidence(
        self,
        comparison_id: str,
        *,
        validation_records: Iterable[Any],
        evidence_records: Iterable[Any],
        actor: str = DEFAULT_BROWSER_COMPARISON_ACTOR,
    ) -> BrowserComparisonRecord:
        record = self._get_record(comparison_id)
        validations = self._validate_validation_records(
            record,
            tuple(validation_records),
        )
        evidence = self._validate_evidence_records(
            record,
            validations,
            tuple(evidence_records),
        )
        differences = self._build_differences(
            required_browser_ids=record.entry.required_browser_ids,
            evidence_records=evidence,
        )
        validation_ids = {
            browser_id: validation.entry.validation_id
            for browser_id, validation in validations.items()
        }
        outcome = (
            "equivalent"
            if all(
                difference.difference_kind == "equivalent"
                for difference in differences
            )
            else "differences_recorded"
        )
        updated_entry = replace(
            record.entry,
            validation_ids=validation_ids,
            evidence_composition_ids=tuple(
                evidence_record.entry.composition_id
                for evidence_record in evidence
            ),
            capability_surfaces=tuple(
                sorted(
                    {
                        evidence_record.entry.capability_surface
                        for evidence_record in evidence
                    }
                )
            ),
            differences=differences,
            comparison_outcome=outcome,
            deterministic_difference_count=sum(
                1
                for difference in differences
                if difference.difference_kind != "equivalent"
            ),
        )
        return self._transition(
            record.with_entry(updated_entry),
            "browser_evidence_bound",
            actor=actor,
            event_type="browser_comparison_evidence_bound",
            metadata={
                "browser_validation_status": "consumed_only",
                "cross_browser_evidence_status": "consumed_only",
                "browser_count": len(validation_ids),
                "evidence_count": len(evidence),
                "support_projection_status": "not_performed",
            },
        )

    def record_differences(
        self,
        comparison_id: str,
        *,
        actor: str = DEFAULT_BROWSER_COMPARISON_ACTOR,
    ) -> BrowserComparisonRecord:
        record = self._get_record(comparison_id)
        if not record.entry.differences:
            raise BrowserComparisonProjectionBlockedError(
                "browser comparison requires evidence differences before recording"
            )
        return self._transition(
            record,
            "differences_recorded",
            actor=actor,
            event_type="browser_comparison_differences_recorded",
            metadata={
                "deterministic_difference_count": (
                    record.entry.deterministic_difference_count
                ),
                "support_projection_status": "not_performed",
                "browser_scoring_status": "not_performed",
                "browser_ranking_status": "not_performed",
            },
        )

    def complete_comparison(
        self,
        comparison_id: str,
        *,
        actor: str = DEFAULT_BROWSER_COMPARISON_ACTOR,
    ) -> BrowserComparisonRecord:
        return self._transition(
            self._get_record(comparison_id),
            "completed",
            actor=actor,
            event_type="browser_comparison_completed",
            metadata={
                "comparison_outcome": self._get_record(
                    comparison_id
                ).entry.comparison_outcome,
                "support_projection_status": "ready_for_projection",
                "product_truth_status": "unchanged",
            },
        )

    def compare_browser_evidence(
        self,
        request: BrowserComparisonRequest,
        *,
        validation_records: Iterable[Any],
        evidence_records: Iterable[Any],
        actor: str = DEFAULT_BROWSER_COMPARISON_ACTOR,
    ) -> BrowserComparisonRecord:
        record = self.declare_comparison(request, actor=actor)
        record = self.bind_browser_evidence(
            record.comparison_id,
            validation_records=validation_records,
            evidence_records=evidence_records,
            actor=actor,
        )
        record = self.record_differences(record.comparison_id, actor=actor)
        return self.complete_comparison(record.comparison_id, actor=actor)

    def cancel_comparison(
        self,
        comparison_id: str,
        *,
        actor: str = DEFAULT_BROWSER_COMPARISON_ACTOR,
        reason: str = "cancelled_by_browser_comparison_lifecycle_owner",
    ) -> BrowserComparisonRecord:
        return self._transition(
            self._get_record(comparison_id),
            "cancelled",
            actor=actor,
            event_type="browser_comparison_cancelled",
            metadata={"reason": reason},
        )

    def check_capability(
        self,
        capability: str,
        *,
        actor: str = DEFAULT_BROWSER_COMPARISON_ACTOR,
    ) -> BrowserComparisonProjectionCapabilityDecision:
        decision = classify_browser_comparison_projection_capability(capability)
        if decision.decision == BROWSER_COMPARISON_PROJECTION_CAPABILITY_FORBIDDEN:
            raise BrowserComparisonProjectionBlockedError(
                "browser comparison/projection capability forbidden: "
                f"{decision.capability}"
            )
        del actor
        return decision

    def get_comparison(self, comparison_id: str) -> BrowserComparisonRecord:
        return self._get_record(comparison_id)

    def list_comparisons(self) -> tuple[BrowserComparisonRecord, ...]:
        return self.repository.list_records()

    def list_audit_events(
        self,
        comparison_id: str | None = None,
    ) -> tuple[BrowserComparisonAuditEvent, ...]:
        return self.repository.list_audit_events(comparison_id)

    def _transition(
        self,
        record: BrowserComparisonRecord,
        target_state: str,
        *,
        actor: str,
        event_type: str,
        metadata: Mapping[str, object],
    ) -> BrowserComparisonRecord:
        try:
            validate_browser_comparison_transition(
                record.lifecycle_state,
                target_state,
            )
        except ValueError as exc:
            raise BrowserComparisonProjectionTransitionError(str(exc)) from exc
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
        record: BrowserComparisonRecord,
        *,
        event_type: str,
        actor: str,
        metadata: Mapping[str, object],
    ) -> BrowserComparisonAuditEvent:
        return self.repository.append_audit_event(
            new_browser_comparison_audit_event(
                comparison_id=record.comparison_id,
                orchestration_id=record.entry.orchestration_id,
                event_type=event_type,
                lifecycle_state=record.lifecycle_state,
                actor=actor,
                metadata=normalize_comparison_projection_metadata(metadata),
                now=self._now(),
            )
        )

    def _validate_validation_records(
        self,
        record: BrowserComparisonRecord,
        validation_records: tuple[Any, ...],
    ) -> dict[str, Any]:
        validations: dict[str, Any] = {}
        for validation in validation_records:
            entry = validation.entry
            browser_id = str(entry.browser_id or "").strip().lower()
            if browser_id not in record.entry.required_browser_ids:
                raise BrowserComparisonProjectionBlockedError(
                    "browser comparison validation browser is not required"
                )
            if browser_id in validations:
                raise BrowserComparisonProjectionBlockedError(
                    "browser comparison validation browser duplicated"
                )
            if entry.trace_id != record.entry.trace_id:
                raise BrowserComparisonProjectionBlockedError(
                    "browser comparison validation trace mismatch"
                )
            if entry.orchestration_id != record.entry.orchestration_id:
                raise BrowserComparisonProjectionBlockedError(
                    "browser comparison validation orchestration mismatch"
                )
            if entry.lifecycle_state != "completed":
                raise BrowserComparisonProjectionBlockedError(
                    "browser comparison requires completed validation records"
                )
            if entry.validation_outcome != "validated":
                raise BrowserComparisonProjectionBlockedError(
                    "browser comparison requires validated browser records"
                )
            if not entry.cleanup_verified:
                raise BrowserComparisonProjectionBlockedError(
                    "browser comparison requires cleanup-verified validations"
                )
            if not entry.capability_classification_ids:
                raise BrowserComparisonProjectionBlockedError(
                    "browser comparison requires validation classifications"
                )
            if not entry.evidence_composition_ids:
                raise BrowserComparisonProjectionBlockedError(
                    "browser comparison requires validation evidence"
                )
            if getattr(entry, f"{browser_id}_is_reference", False) is not False:
                raise BrowserComparisonProjectionBlockedError(
                    "browser comparison requires non-reference browser validation"
                )
            if entry.browser_neutral is not True:
                raise BrowserComparisonProjectionBlockedError(
                    "browser comparison requires browser-neutral validation"
                )
            if entry.acceptance_truth_unchanged is not True:
                raise BrowserComparisonProjectionBlockedError(
                    "browser comparison requires unchanged Acceptance truth"
                )
            validations[browser_id] = validation
        if set(validations.keys()) != set(record.entry.required_browser_ids):
            raise BrowserComparisonProjectionBlockedError(
                "browser comparison requires Chromium, Firefox, and WebKit"
            )
        return validations

    def _validate_evidence_records(
        self,
        record: BrowserComparisonRecord,
        validations: Mapping[str, Any],
        evidence_records: tuple[Any, ...],
    ) -> tuple[Any, ...]:
        if not evidence_records:
            raise BrowserComparisonProjectionBlockedError(
                "browser comparison requires retained cross-browser evidence"
            )
        expected_evidence_ids = {
            evidence_id
            for validation in validations.values()
            for evidence_id in validation.entry.evidence_composition_ids
        }
        actual_evidence_ids: set[str] = set()
        seen_group_browsers: set[tuple[str, str, str]] = set()
        for evidence in evidence_records:
            entry = evidence.entry
            browser_id = str(entry.browser_id or "").strip().lower()
            actual_evidence_ids.add(entry.composition_id)
            if browser_id not in record.entry.required_browser_ids:
                raise BrowserComparisonProjectionBlockedError(
                    "browser comparison evidence browser is not required"
                )
            if evidence.lifecycle_state != "retained":
                raise BrowserComparisonProjectionBlockedError(
                    "browser comparison requires retained evidence"
                )
            if entry.trace_id != record.entry.trace_id:
                raise BrowserComparisonProjectionBlockedError(
                    "browser comparison evidence trace mismatch"
                )
            if entry.orchestration_id != record.entry.orchestration_id:
                raise BrowserComparisonProjectionBlockedError(
                    "browser comparison evidence orchestration mismatch"
                )
            if (
                entry.capability_classification_id
                not in validations[browser_id].entry.capability_classification_ids
            ):
                raise BrowserComparisonProjectionBlockedError(
                    "browser comparison evidence classification not validated"
                )
            if entry.composition_id not in validations[browser_id].entry.evidence_composition_ids:
                raise BrowserComparisonProjectionBlockedError(
                    "browser comparison evidence composition not validated"
                )
            if entry.classification_state not in BROWSER_CAPABILITY_CLASSIFICATION_STATES:
                raise BrowserComparisonProjectionBlockedError(
                    "browser comparison evidence state is not canonical"
                )
            if entry.browser_neutral is not True:
                raise BrowserComparisonProjectionBlockedError(
                    "browser comparison requires browser-neutral evidence"
                )
            if entry.acceptance_truth_unchanged is not True:
                raise BrowserComparisonProjectionBlockedError(
                    "browser comparison requires unchanged evidence truth"
                )
            if entry.evidence_authority_unchanged is not True:
                raise BrowserComparisonProjectionBlockedError(
                    "browser comparison requires unchanged evidence authority"
                )
            group_key = (
                entry.correlation_key,
                entry.capability_surface,
                browser_id,
            )
            if group_key in seen_group_browsers:
                raise BrowserComparisonProjectionBlockedError(
                    "browser comparison evidence browser duplicated for capability"
                )
            seen_group_browsers.add(group_key)
        if expected_evidence_ids != actual_evidence_ids:
            raise BrowserComparisonProjectionBlockedError(
                "browser comparison evidence must match validation evidence"
            )
        return tuple(
            sorted(
                evidence_records,
                key=lambda evidence: (
                    evidence.entry.correlation_key,
                    evidence.entry.capability_surface,
                    evidence.entry.browser_id,
                ),
            )
        )

    def _build_differences(
        self,
        *,
        required_browser_ids: tuple[str, ...],
        evidence_records: tuple[Any, ...],
    ) -> tuple[BrowserCapabilityComparison, ...]:
        grouped: dict[tuple[str, str], dict[str, Any]] = {}
        for evidence in evidence_records:
            key = (evidence.entry.correlation_key, evidence.entry.capability_surface)
            grouped.setdefault(key, {})[evidence.entry.browser_id] = evidence
        differences: list[BrowserCapabilityComparison] = []
        for (correlation_key, capability_surface), records in sorted(
            grouped.items()
        ):
            if set(records.keys()) != set(required_browser_ids):
                raise BrowserComparisonProjectionBlockedError(
                    "browser comparison evidence must be comparable across browsers"
                )
            browser_states = {
                browser_id: records[browser_id].entry.classification_state
                for browser_id in required_browser_ids
            }
            browser_evidence_ids = {
                browser_id: records[browser_id].entry.composition_id
                for browser_id in required_browser_ids
            }
            states = set(browser_states.values())
            if states == {"supported"}:
                difference_kind = "equivalent"
            elif len(states) == 1:
                difference_kind = "shared_limitation"
            else:
                difference_kind = "browser_specific_difference"
            limitations = tuple(
                browser_id
                for browser_id in required_browser_ids
                if browser_states[browser_id] != "supported"
            )
            differences.append(
                BrowserCapabilityComparison(
                    capability_surface=capability_surface,
                    correlation_key=correlation_key,
                    browser_states=browser_states,
                    browser_evidence_ids=browser_evidence_ids,
                    difference_kind=difference_kind,
                    limitation_browser_ids=limitations,
                )
            )
        return tuple(differences)

    def _get_record(self, comparison_id: str) -> BrowserComparisonRecord:
        record = self.repository.get_record(str(comparison_id))
        if record is None:
            raise BrowserComparisonProjectionNotFoundError(
                "browser comparison record not found"
            )
        return record

    def _now(self) -> datetime:
        value = self._clock()
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


class SupportProjectionService:

    def __init__(
        self,
        *,
        repository: SupportProjectionRepository | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.repository = repository or InMemorySupportProjectionRepository()
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    def declare_projection(
        self,
        request: SupportProjectionRequest,
        *,
        actor: str = DEFAULT_SUPPORT_PROJECTION_ACTOR,
    ) -> SupportProjectionRecord:
        validate_support_projection_request(request)
        now = self._now()
        entry = SupportProjectionEntry(
            projection_id=request.projection_id,
            comparison_id=request.comparison_id,
            trace_id="pending-comparison-bind",
            orchestration_id="pending-comparison-bind",
            support_posture="unknown",
            lifecycle_state="declared",
            supporting_browser_ids=(),
            limited_browser_ids=(),
            unsupported_browser_ids=(),
            blocked_browser_ids=(),
            unavailable_browser_ids=(),
            unknown_browser_ids=(),
            limitation_summary=(),
            comparison_difference_count=0,
            browser_neutral=True,
            acceptance_truth_unchanged=True,
            product_truth_unchanged=True,
            owners=request.owners,
            created_at=now,
            updated_at=now,
            projected_at=request.projected_at,
            metadata=request.metadata,
        )
        record = self.repository.create_record(new_support_projection_record(entry))
        self._append_audit(
            record,
            event_type="support_projection_declared",
            actor=actor,
            metadata={
                "browser_comparison_status": "not_yet_bound",
                "production_readiness_status": "not_performed",
                "browser_scoring_status": "not_performed",
                "browser_ranking_status": "not_performed",
                "product_truth_status": "unchanged",
            },
        )
        return record

    def bind_comparison(
        self,
        projection_id: str,
        comparison_record: BrowserComparisonRecord,
        *,
        actor: str = DEFAULT_SUPPORT_PROJECTION_ACTOR,
    ) -> SupportProjectionRecord:
        record = self._get_record(projection_id)
        if comparison_record.comparison_id != record.entry.comparison_id:
            raise BrowserComparisonProjectionBlockedError(
                "support projection comparison id mismatch"
            )
        if comparison_record.lifecycle_state != "completed":
            raise BrowserComparisonProjectionBlockedError(
                "support projection requires completed browser comparison"
            )
        updated_entry = replace(
            record.entry,
            trace_id=comparison_record.entry.trace_id,
            orchestration_id=comparison_record.entry.orchestration_id,
            comparison_difference_count=(
                comparison_record.entry.deterministic_difference_count
            ),
        )
        return self._transition(
            record.with_entry(updated_entry),
            "comparison_bound",
            actor=actor,
            event_type="support_projection_comparison_bound",
            metadata={
                "browser_comparison_status": "consumed_only",
                "comparison_difference_count": (
                    comparison_record.entry.deterministic_difference_count
                ),
                "production_readiness_status": "not_performed",
            },
        )

    def derive_posture(
        self,
        projection_id: str,
        comparison_record: BrowserComparisonRecord,
        *,
        actor: str = DEFAULT_SUPPORT_PROJECTION_ACTOR,
    ) -> SupportProjectionRecord:
        record = self._get_record(projection_id)
        if record.lifecycle_state == "declared":
            record = self.bind_comparison(
                projection_id,
                comparison_record,
                actor=actor,
            )
        if comparison_record.comparison_id != record.entry.comparison_id:
            raise BrowserComparisonProjectionBlockedError(
                "support projection comparison id mismatch"
            )
        posture_summary = _derive_support_posture(comparison_record.entry)
        updated_entry = replace(
            record.entry,
            support_posture=posture_summary["support_posture"],
            supporting_browser_ids=posture_summary["supporting_browser_ids"],
            limited_browser_ids=posture_summary["limited_browser_ids"],
            unsupported_browser_ids=posture_summary["unsupported_browser_ids"],
            blocked_browser_ids=posture_summary["blocked_browser_ids"],
            unavailable_browser_ids=posture_summary["unavailable_browser_ids"],
            unknown_browser_ids=posture_summary["unknown_browser_ids"],
            limitation_summary=posture_summary["limitation_summary"],
            comparison_difference_count=(
                comparison_record.entry.deterministic_difference_count
            ),
        )
        return self._transition(
            record.with_entry(updated_entry),
            "posture_derived",
            actor=actor,
            event_type="support_projection_posture_derived",
            metadata={
                "support_posture": posture_summary["support_posture"],
                "production_readiness_status": "not_performed",
                "browser_preference_status": "not_performed",
            },
        )

    def complete_projection(
        self,
        projection_id: str,
        *,
        actor: str = DEFAULT_SUPPORT_PROJECTION_ACTOR,
    ) -> SupportProjectionRecord:
        return self._transition(
            self._get_record(projection_id),
            "completed",
            actor=actor,
            event_type="support_projection_completed",
            metadata={
                "support_posture": self._get_record(
                    projection_id
                ).entry.support_posture,
                "production_readiness_status": "ready_for_pr8_10",
                "product_truth_status": "unchanged",
            },
        )

    def project_support(
        self,
        request: SupportProjectionRequest,
        comparison_record: BrowserComparisonRecord,
        *,
        actor: str = DEFAULT_SUPPORT_PROJECTION_ACTOR,
    ) -> SupportProjectionRecord:
        record = self.declare_projection(request, actor=actor)
        record = self.bind_comparison(
            record.projection_id,
            comparison_record,
            actor=actor,
        )
        record = self.derive_posture(
            record.projection_id,
            comparison_record,
            actor=actor,
        )
        return self.complete_projection(record.projection_id, actor=actor)

    def cancel_projection(
        self,
        projection_id: str,
        *,
        actor: str = DEFAULT_SUPPORT_PROJECTION_ACTOR,
        reason: str = "cancelled_by_support_projection_lifecycle_owner",
    ) -> SupportProjectionRecord:
        return self._transition(
            self._get_record(projection_id),
            "cancelled",
            actor=actor,
            event_type="support_projection_cancelled",
            metadata={"reason": reason},
        )

    def check_capability(
        self,
        capability: str,
        *,
        actor: str = DEFAULT_SUPPORT_PROJECTION_ACTOR,
    ) -> BrowserComparisonProjectionCapabilityDecision:
        decision = classify_browser_comparison_projection_capability(capability)
        if decision.decision == BROWSER_COMPARISON_PROJECTION_CAPABILITY_FORBIDDEN:
            raise BrowserComparisonProjectionBlockedError(
                "browser comparison/projection capability forbidden: "
                f"{decision.capability}"
            )
        del actor
        return decision

    def get_projection(self, projection_id: str) -> SupportProjectionRecord:
        return self._get_record(projection_id)

    def list_projections(self) -> tuple[SupportProjectionRecord, ...]:
        return self.repository.list_records()

    def list_audit_events(
        self,
        projection_id: str | None = None,
    ) -> tuple[SupportProjectionAuditEvent, ...]:
        return self.repository.list_audit_events(projection_id)

    def _transition(
        self,
        record: SupportProjectionRecord,
        target_state: str,
        *,
        actor: str,
        event_type: str,
        metadata: Mapping[str, object],
    ) -> SupportProjectionRecord:
        try:
            validate_support_projection_transition(
                record.lifecycle_state,
                target_state,
            )
        except ValueError as exc:
            raise BrowserComparisonProjectionTransitionError(str(exc)) from exc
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
        record: SupportProjectionRecord,
        *,
        event_type: str,
        actor: str,
        metadata: Mapping[str, object],
    ) -> SupportProjectionAuditEvent:
        return self.repository.append_audit_event(
            new_support_projection_audit_event(
                projection_id=record.projection_id,
                comparison_id=record.entry.comparison_id,
                event_type=event_type,
                lifecycle_state=record.lifecycle_state,
                actor=actor,
                metadata=normalize_comparison_projection_metadata(metadata),
                now=self._now(),
            )
        )

    def _get_record(self, projection_id: str) -> SupportProjectionRecord:
        record = self.repository.get_record(str(projection_id))
        if record is None:
            raise BrowserComparisonProjectionNotFoundError(
                "support projection record not found"
            )
        return record

    def _now(self) -> datetime:
        value = self._clock()
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


def _derive_support_posture(
    comparison: BrowserComparisonEntry,
) -> Mapping[str, Any]:
    browser_states: dict[str, set[str]] = {
        browser_id: set() for browser_id in CANONICAL_COMPARISON_BROWSER_IDS
    }
    limitation_summary: list[str] = []
    for difference in comparison.differences:
        for browser_id, state in difference.browser_states.items():
            browser_states[browser_id].add(state)
            if state != "supported":
                limitation_summary.append(
                    f"{difference.capability_surface}:{browser_id}={state}"
                )
    blocked = _browsers_with_state(browser_states, "blocked")
    unavailable = _browsers_with_state(browser_states, "unavailable")
    unsupported = _browsers_with_state(browser_states, "unsupported")
    unknown = _browsers_with_state(browser_states, "unknown")
    limited = tuple(
        browser_id
        for browser_id in CANONICAL_COMPARISON_BROWSER_IDS
        if browser_states[browser_id] & LIMITATION_CLASSIFICATION_STATES
    )
    blocked_set = set(blocked)
    unavailable_set = set(unavailable)
    unsupported_set = set(unsupported)
    unknown_set = set(unknown)
    limited_set = set(limited)
    supporting = tuple(
        browser_id
        for browser_id in CANONICAL_COMPARISON_BROWSER_IDS
        if browser_id
        not in (
            blocked_set
            | unavailable_set
            | unsupported_set
            | unknown_set
            | limited_set
        )
    )
    if blocked:
        posture = "blocked"
    elif unavailable:
        posture = "unavailable"
    elif unsupported:
        posture = "unsupported"
    elif unknown:
        posture = "unknown"
    elif limited:
        posture = "supported_with_limitations"
    else:
        posture = "supported"
    return {
        "support_posture": posture,
        "supporting_browser_ids": supporting,
        "limited_browser_ids": limited,
        "unsupported_browser_ids": unsupported,
        "blocked_browser_ids": blocked,
        "unavailable_browser_ids": unavailable,
        "unknown_browser_ids": unknown,
        "limitation_summary": tuple(limitation_summary),
    }


def _browsers_with_state(
    browser_states: Mapping[str, set[str]],
    state: str,
) -> tuple[str, ...]:
    return tuple(
        browser_id
        for browser_id in CANONICAL_COMPARISON_BROWSER_IDS
        if state in browser_states[browser_id]
    )


def default_browser_comparison_owners() -> BrowserComparisonOwners:
    return BrowserComparisonOwners(
        comparison_owner="PR8.9 Browser Comparison",
        lifecycle_owner="PR8.9 Browser Comparison Lifecycle Owner",
        composition_owner="PR8.9 Browser Comparison Composition Owner",
        difference_owner="PR8.9 Deterministic Difference Owner",
        audit_owner="PR8.9 Browser Comparison Audit Owner",
        persistence_owner="PR8.9 Browser Comparison Persistence Owner",
        browser_matrix_owner_ref="PR8.2 Browser Matrix Foundation",
        runtime_orchestration_owner_ref="PR8.3 Cross-Browser Runtime Orchestration",
        capability_classification_owner_ref=(
            "PR8.4 Browser Capability Classification"
        ),
        cross_browser_evidence_owner_ref="PR8.5 Cross-Browser Evidence Model",
        browser_validation_owner_ref="PR8.6-PR8.8 Browser Engine Validation",
        acceptance_platform_owner_ref="PR.7 Two-Party Acceptance Platform",
    )


def default_support_projection_owners() -> SupportProjectionOwners:
    return SupportProjectionOwners(
        projection_owner="PR8.9 Support Projection",
        lifecycle_owner="PR8.9 Support Projection Lifecycle Owner",
        posture_owner="PR8.9 Support Posture Owner",
        summary_owner="PR8.9 Deterministic Support Summary Owner",
        audit_owner="PR8.9 Support Projection Audit Owner",
        persistence_owner="PR8.9 Support Projection Persistence Owner",
        comparison_owner_ref="PR8.9 Browser Comparison",
        capability_classification_owner_ref=(
            "PR8.4 Browser Capability Classification"
        ),
        acceptance_platform_owner_ref="PR.7 Two-Party Acceptance Platform",
        source_product_owner_ref="Source Product Authority",
    )


__all__ = [
    "BrowserComparisonProjectionBlockedError",
    "BrowserComparisonProjectionError",
    "BrowserComparisonProjectionNotFoundError",
    "BrowserComparisonProjectionTransitionError",
    "BrowserComparisonService",
    "SupportProjectionService",
    "default_browser_comparison_owners",
    "default_support_projection_owners",
]
