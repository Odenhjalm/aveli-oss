from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timezone
from typing import Mapping

from ..release_readiness_projection.capabilities import (
    RELEASE_READINESS_CAPABILITY_FORBIDDEN,
    ReleaseReadinessCapabilityDecision,
    classify_release_readiness_capability,
)
from ..release_readiness_projection.dtos import (
    CANONICAL_RELEASE_READINESS_DOMAIN_DEFINITIONS,
    CANONICAL_RELEASE_READINESS_DOMAIN_REGISTRY,
    ReleaseReadinessDomainDefinition,
    ReleaseReadinessOwners,
    ReleaseReadinessProjectionEntry,
    ReleaseReadinessProjectionRequest,
    normalize_release_readiness_metadata,
    project_readiness_state_from_request,
)
from ..release_readiness_projection.lifecycle import (
    validate_release_readiness_transition,
)
from ..repositories.release_readiness_projection import (
    InMemoryReleaseReadinessProjectionRepository,
    ReleaseReadinessProjectionAuditEvent,
    ReleaseReadinessProjectionRecord,
    ReleaseReadinessProjectionRepository,
    new_release_readiness_projection_audit_event,
    new_release_readiness_projection_record,
)

DEFAULT_RELEASE_READINESS_ACTOR = "pr9_release_readiness_projection"


class ReleaseReadinessProjectionError(RuntimeError):
    pass


class ReleaseReadinessProjectionBlockedError(ReleaseReadinessProjectionError):
    pass


class ReleaseReadinessProjectionRecordNotFoundError(
    ReleaseReadinessProjectionError
):
    pass


class ReleaseReadinessProjectionTransitionError(ReleaseReadinessProjectionError):
    pass


class ReleaseReadinessProjectionService:

    def __init__(
        self,
        *,
        repository: ReleaseReadinessProjectionRepository | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.repository = repository or InMemoryReleaseReadinessProjectionRepository()
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    def declare_release_readiness_projection(
        self,
        request: ReleaseReadinessProjectionRequest,
        *,
        owners: ReleaseReadinessOwners | None = None,
        actor: str = DEFAULT_RELEASE_READINESS_ACTOR,
    ) -> ReleaseReadinessProjectionRecord:
        now = self._now()
        readiness_state = project_readiness_state_from_request(request)
        entry = ReleaseReadinessProjectionEntry(
            release_readiness_projection_id=request.release_readiness_projection_id,
            release_readiness_domain_id=request.release_readiness_domain_id,
            release_readiness_state=readiness_state,
            operational_confidence_ref=request.operational_confidence_ref,
            operational_confidence_state=request.operational_confidence_state,
            acceptance_evidence_ref=request.acceptance_evidence_ref,
            long_session_evidence_ref=request.long_session_evidence_ref,
            cross_browser_evidence_ref=request.cross_browser_evidence_ref,
            acceptance_platform_evidence_ref=(
                request.acceptance_platform_evidence_ref
            ),
            lifecycle_state="declared",
            projection_marker=request.projection_marker,
            owners=owners or default_release_readiness_owners(),
            created_at=now,
            updated_at=now,
            projected_at=None,
            metadata=request.metadata,
        )
        record = self.repository.create_record(
            new_release_readiness_projection_record(entry)
        )
        self._append_audit(
            record,
            event_type="release_readiness_projection_declared",
            actor=actor,
            metadata={
                "projected_state": record.entry.release_readiness_state,
                "operational_confidence_state": (
                    record.entry.operational_confidence_state
                ),
                "operational_confidence_boundary": "consumed_only",
                "release_decision_boundary": "not_performed",
                "deployment_boundary": "not_performed",
                "rollback_boundary": "not_performed",
                "feature_activation_boundary": "not_performed",
                "diagnosis_boundary": "not_performed",
                "runtime_mutation_boundary": "not_performed",
            },
        )
        return record

    def register_release_readiness_projection(
        self,
        release_readiness_projection_id: str,
        *,
        actor: str = DEFAULT_RELEASE_READINESS_ACTOR,
    ) -> ReleaseReadinessProjectionRecord:
        return self._transition(
            self._get_record(release_readiness_projection_id),
            "registered",
            actor=actor,
            event_type="release_readiness_projection_registered",
            metadata={"release_readiness_projection_registry_only": True},
        )

    def prepare_admission(
        self,
        release_readiness_projection_id: str,
        *,
        actor: str = DEFAULT_RELEASE_READINESS_ACTOR,
    ) -> ReleaseReadinessProjectionRecord:
        return self._transition(
            self._get_record(release_readiness_projection_id),
            "admission_ready",
            actor=actor,
            event_type="release_readiness_projection_admission_ready",
            metadata={"release_readiness_projection_admission_only": True},
        )

    def admit_release_readiness_projection(
        self,
        release_readiness_projection_id: str,
        *,
        actor: str = DEFAULT_RELEASE_READINESS_ACTOR,
    ) -> ReleaseReadinessProjectionRecord:
        record = self._get_record(release_readiness_projection_id)
        if record.lifecycle_state == "declared":
            record = self.register_release_readiness_projection(
                release_readiness_projection_id,
                actor=actor,
            )
        if record.lifecycle_state == "registered":
            record = self.prepare_admission(
                release_readiness_projection_id,
                actor=actor,
            )
        return self._transition(
            record,
            "admitted",
            actor=actor,
            event_type="release_readiness_projection_admitted",
            metadata={
                "release_readiness_domain": (
                    record.entry.release_readiness_domain_id
                ),
                "projection_policy": "operational_confidence_only",
                "operational_confidence_boundary": "consumed_only",
                "release_decision_boundary": "not_performed",
                "deployment_boundary": "not_performed",
                "production_mutation_boundary": "not_performed",
            },
        )

    def project_release_readiness(
        self,
        release_readiness_projection_id: str,
        *,
        projected_at: datetime | None = None,
        actor: str = DEFAULT_RELEASE_READINESS_ACTOR,
    ) -> ReleaseReadinessProjectionRecord:
        record = self._get_record(release_readiness_projection_id)
        if record.lifecycle_state == "declared":
            record = self.register_release_readiness_projection(
                release_readiness_projection_id,
                actor=actor,
            )
        if record.lifecycle_state == "registered":
            record = self.prepare_admission(
                release_readiness_projection_id,
                actor=actor,
            )
        if record.lifecycle_state == "admission_ready":
            record = self.admit_release_readiness_projection(
                release_readiness_projection_id,
                actor=actor,
            )
        timestamp = self._normalize_projected_at(projected_at)
        updated_entry = replace(
            record.entry,
            lifecycle_state="projected",
            projected_at=timestamp,
            updated_at=self._now(),
            metadata=record.entry.metadata,
        )
        updated_record = record.with_entry(updated_entry)
        try:
            validate_release_readiness_transition(
                record.lifecycle_state,
                "projected",
            )
        except ValueError as exc:
            raise ReleaseReadinessProjectionTransitionError(str(exc)) from exc
        self.repository.update_record(updated_record)
        self._append_audit(
            updated_record,
            event_type="release_readiness_projected",
            actor=actor,
            metadata={
                "projected_state": updated_record.entry.release_readiness_state,
                "projection_marker": updated_record.entry.projection_marker,
                "projected_at": updated_record.entry.projected_at.isoformat(),
                "operational_confidence_state": (
                    updated_record.entry.operational_confidence_state
                ),
                "operational_confidence_boundary": "consumed_only",
                "release_decision_boundary": "not_performed",
                "deployment_boundary": "not_performed",
                "rollback_boundary": "not_performed",
                "feature_activation_boundary": "not_performed",
                "production_mutation_boundary": "not_performed",
                "diagnosis_boundary": "not_performed",
            },
        )
        return updated_record

    def declare_and_project_release_readiness(
        self,
        request: ReleaseReadinessProjectionRequest,
        *,
        actor: str = DEFAULT_RELEASE_READINESS_ACTOR,
    ) -> ReleaseReadinessProjectionRecord:
        record = self.declare_release_readiness_projection(request, actor=actor)
        return self.project_release_readiness(
            record.release_readiness_projection_id,
            projected_at=request.projected_at,
            actor=actor,
        )

    def list_domains(self) -> tuple[ReleaseReadinessDomainDefinition, ...]:
        return CANONICAL_RELEASE_READINESS_DOMAIN_DEFINITIONS

    def definition_for(
        self,
        release_readiness_domain_id: str,
    ) -> ReleaseReadinessDomainDefinition:
        normalized = str(release_readiness_domain_id or "").strip().lower()
        try:
            return CANONICAL_RELEASE_READINESS_DOMAIN_REGISTRY[normalized]
        except KeyError as exc:
            raise ReleaseReadinessProjectionRecordNotFoundError(
                "release readiness domain definition not found"
            ) from exc

    def get_release_readiness_projection(
        self,
        release_readiness_projection_id: str,
    ) -> ReleaseReadinessProjectionRecord:
        return self._get_record(release_readiness_projection_id)

    def list_release_readiness_projections(
        self,
    ) -> tuple[ReleaseReadinessProjectionRecord, ...]:
        return self.repository.list_records()

    def list_by_domain(
        self,
        release_readiness_domain_id: str,
    ) -> tuple[ReleaseReadinessProjectionRecord, ...]:
        normalized = str(release_readiness_domain_id or "").strip().lower()
        return tuple(
            record
            for record in self.repository.list_records()
            if record.entry.release_readiness_domain_id == normalized
        )

    def check_capability(
        self,
        capability: str,
    ) -> ReleaseReadinessCapabilityDecision:
        decision = classify_release_readiness_capability(capability)
        if decision.decision == RELEASE_READINESS_CAPABILITY_FORBIDDEN:
            raise ReleaseReadinessProjectionBlockedError(decision.reason_code)
        return decision

    def list_audit_events(
        self,
        release_readiness_projection_id: str | None = None,
    ) -> tuple[ReleaseReadinessProjectionAuditEvent, ...]:
        return self.repository.list_audit_events(release_readiness_projection_id)

    def _transition(
        self,
        record: ReleaseReadinessProjectionRecord,
        target_state: str,
        *,
        actor: str,
        event_type: str,
        metadata: Mapping[str, object],
    ) -> ReleaseReadinessProjectionRecord:
        try:
            validate_release_readiness_transition(
                record.lifecycle_state,
                target_state,
            )
        except ValueError as exc:
            raise ReleaseReadinessProjectionTransitionError(str(exc)) from exc
        updated_entry = replace(
            record.entry,
            lifecycle_state=target_state,
            updated_at=self._now(),
            metadata=record.entry.metadata,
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
        record: ReleaseReadinessProjectionRecord,
        *,
        event_type: str,
        actor: str,
        metadata: Mapping[str, object],
    ) -> ReleaseReadinessProjectionAuditEvent:
        event = new_release_readiness_projection_audit_event(
            release_readiness_projection_id=record.release_readiness_projection_id,
            event_type=event_type,
            lifecycle_state=record.lifecycle_state,
            actor=actor,
            metadata=normalize_release_readiness_metadata(metadata),
            now=self._now(),
        )
        return self.repository.append_audit_event(event)

    def _get_record(
        self,
        release_readiness_projection_id: str,
    ) -> ReleaseReadinessProjectionRecord:
        normalized = str(release_readiness_projection_id or "").strip().lower()
        record = self.repository.get_record(normalized)
        if record is None:
            raise ReleaseReadinessProjectionRecordNotFoundError(
                "release readiness projection not found"
            )
        return record

    def _now(self) -> datetime:
        value = self._clock()
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    def _normalize_projected_at(self, value: datetime | None) -> datetime:
        if value is None:
            return self._now()
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


def default_release_readiness_owners() -> ReleaseReadinessOwners:
    return ReleaseReadinessOwners(
        projection_owner="PR9.9 Release Readiness Projection",
        authority_owner="PR.9 Performance & Long Session Validation Authority",
        lifecycle_owner="PR9.9 Release Readiness Projection",
        registry_owner="PR9.9 Release Readiness Projection",
        admission_owner="PR9.9 Release Readiness Projection",
        metadata_owner="PR9.9 Release Readiness Projection",
        audit_owner="PR9.9 Release Readiness Projection",
        persistence_owner="PR9.9 Release Readiness Projection",
        consumption_boundary_owner="Release Owner Review",
        operational_confidence_owner_ref="PR9.8 Operational Confidence Composition",
        acceptance_evidence_owner_ref="Acceptance Evidence",
        long_session_validation_owner_ref="PR9.2 Long Session Matrix Foundation",
        cross_browser_validation_owner_ref="PR.8 Cross-Browser Acceptance Validation",
        acceptance_platform_owner_ref="Acceptance Platform",
        release_authority_owner_ref="Release Authority",
        deployment_authority_owner_ref="Deployment Authority",
        product_authority_owner_ref="Product Authority",
    )


__all__ = [
    "DEFAULT_RELEASE_READINESS_ACTOR",
    "ReleaseReadinessProjectionBlockedError",
    "ReleaseReadinessProjectionError",
    "ReleaseReadinessProjectionRecordNotFoundError",
    "ReleaseReadinessProjectionService",
    "ReleaseReadinessProjectionTransitionError",
    "default_release_readiness_owners",
]
