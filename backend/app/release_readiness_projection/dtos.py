from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from types import MappingProxyType
from typing import Any, Mapping

from ..operational_confidence.dtos import (
    CANONICAL_OPERATIONAL_CONFIDENCE_STATES,
    normalize_confidence_state,
)

CANONICAL_RELEASE_READINESS_DOMAINS = frozenset(
    {
        "release_owner_review_projection",
        "optional_readiness_context",
        "future_readiness_extension",
    }
)

CANONICAL_RELEASE_READINESS_DOMAIN_GROUPS = frozenset(
    {
        "foundation",
        "context",
        "future",
    }
)

CANONICAL_RELEASE_READINESS_ADMISSION_STATUSES = frozenset(
    {
        "required",
        "optional",
        "future",
    }
)

CANONICAL_RELEASE_READINESS_POLICIES = frozenset(
    {
        "operational_confidence_only_release_readiness_projection",
    }
)

CANONICAL_RELEASE_READINESS_STATES = frozenset(
    {
        "ready_for_release_owner_review",
        "not_ready_for_release_owner_review",
        "inconclusive",
    }
)

FORBIDDEN_RELEASE_READINESS_METADATA_KEYS = frozenset(
    {
        "access_token",
        "approval",
        "approve_release",
        "authorization",
        "browser_preference",
        "browser_quality",
        "credential",
        "credentials",
        "deployment_authority",
        "deployment_decision",
        "deployment_preference",
        "developer_intent",
        "diagnosis",
        "diagnostic",
        "engineering_quality",
        "evidence_payload",
        "feature_activation",
        "heuristic_override",
        "manual_override",
        "manual_readiness",
        "operational_confidence_override",
        "password",
        "performance_diagnosis",
        "performance_repair",
        "performance_score",
        "product_preference",
        "product_quality",
        "product_truth",
        "production_mutation",
        "raw_secret",
        "readiness_override",
        "readiness_state",
        "release_approval",
        "release_authority",
        "release_decision",
        "rollback_authority",
        "rollback_decision",
        "runtime_control",
        "runtime_execution",
        "runtime_mutation",
        "score",
        "secret",
        "token",
    }
)

FORBIDDEN_RELEASE_READINESS_METADATA_MARKERS = (
    "backend/.env",
    "service_role",
    "supabase.co",
)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _normalize_nonblank(value: str, *, field_name: str) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise ValueError(f"{field_name} must not be blank")
    return normalized


def _normalize_token(value: str, *, field_name: str) -> str:
    return _normalize_nonblank(value, field_name=field_name).lower()


def normalize_release_readiness_metadata(
    metadata: Mapping[str, Any],
) -> Mapping[str, Any]:
    normalized: dict[str, Any] = {}
    for raw_key, raw_value in dict(metadata).items():
        key = str(raw_key or "").strip()
        if not key:
            raise ValueError("release readiness metadata keys must not be blank")
        lowered = key.lower()
        if lowered in FORBIDDEN_RELEASE_READINESS_METADATA_KEYS:
            raise ValueError(f"release readiness metadata key is forbidden: {key}")
        value_text = str(raw_value).lower()
        if any(
            marker in lowered
            for marker in FORBIDDEN_RELEASE_READINESS_METADATA_MARKERS
        ):
            raise ValueError(
                f"release readiness metadata contains forbidden marker: {key}"
            )
        if any(
            marker in value_text
            for marker in FORBIDDEN_RELEASE_READINESS_METADATA_MARKERS
        ):
            raise ValueError(
                f"release readiness metadata contains forbidden marker: {key}"
            )
        if value_text in {"production", "prod"} or value_text.startswith(
            ("production-", "production_", "prod-", "prod_")
        ):
            raise ValueError(
                f"release readiness metadata references production: {key}"
            )
        if isinstance(raw_value, Mapping):
            normalized[key] = normalize_release_readiness_metadata(raw_value)
        elif isinstance(raw_value, (list, tuple)):
            normalized[key] = tuple(raw_value)
        else:
            normalized[key] = raw_value
    return MappingProxyType(normalized)


def normalize_release_readiness_id(
    value: str,
    *,
    field_name: str = "release_readiness_projection_id",
) -> str:
    normalized = _normalize_token(value, field_name=field_name)
    if normalized.startswith(
        (
            "approval_",
            "deploy_",
            "diagnosis_",
            "feature_activation_",
            "manual_",
            "release_decision_",
            "rollback_",
            "score_",
        )
    ):
        raise ValueError(f"{field_name} must remain projection-only")
    return normalized


def normalize_release_readiness_domain_id(domain_id: str) -> str:
    normalized = _normalize_token(
        domain_id,
        field_name="release_readiness_domain_id",
    )
    if normalized not in CANONICAL_RELEASE_READINESS_DOMAINS:
        raise ValueError("release readiness domain is not canonical")
    return normalized


def normalize_release_readiness_state(state: str) -> str:
    normalized = _normalize_token(state, field_name="release_readiness_state")
    if normalized not in CANONICAL_RELEASE_READINESS_STATES:
        raise ValueError("release readiness state is not canonical")
    return normalized


def normalize_source_ref(value: str, *, field_name: str) -> str:
    return _normalize_nonblank(value, field_name=field_name)


@dataclass(frozen=True, slots=True)
class ReleaseReadinessOwners:
    projection_owner: str
    authority_owner: str
    lifecycle_owner: str
    registry_owner: str
    admission_owner: str
    metadata_owner: str
    audit_owner: str
    persistence_owner: str
    consumption_boundary_owner: str
    operational_confidence_owner_ref: str
    acceptance_evidence_owner_ref: str
    long_session_validation_owner_ref: str
    cross_browser_validation_owner_ref: str
    acceptance_platform_owner_ref: str
    release_authority_owner_ref: str
    deployment_authority_owner_ref: str
    product_authority_owner_ref: str

    def __post_init__(self) -> None:
        for field_name in (
            "projection_owner",
            "authority_owner",
            "lifecycle_owner",
            "registry_owner",
            "admission_owner",
            "metadata_owner",
            "audit_owner",
            "persistence_owner",
            "consumption_boundary_owner",
            "operational_confidence_owner_ref",
            "acceptance_evidence_owner_ref",
            "long_session_validation_owner_ref",
            "cross_browser_validation_owner_ref",
            "acceptance_platform_owner_ref",
            "release_authority_owner_ref",
            "deployment_authority_owner_ref",
            "product_authority_owner_ref",
        ):
            object.__setattr__(
                self,
                field_name,
                _normalize_nonblank(getattr(self, field_name), field_name=field_name),
            )


def validate_release_readiness_domain(
    domain: "ReleaseReadinessDomainDefinition",
) -> None:
    if domain.domain_id not in CANONICAL_RELEASE_READINESS_DOMAINS:
        raise ValueError("release readiness domain is not canonical")
    if domain.domain_group not in CANONICAL_RELEASE_READINESS_DOMAIN_GROUPS:
        raise ValueError("release readiness domain group is not canonical")
    if domain.admission_status not in CANONICAL_RELEASE_READINESS_ADMISSION_STATUSES:
        raise ValueError("release readiness admission is not canonical")
    if domain.projection_policy not in CANONICAL_RELEASE_READINESS_POLICIES:
        raise ValueError("release readiness policy is not canonical")


@dataclass(frozen=True, slots=True)
class ReleaseReadinessDomainDefinition:
    domain_id: str
    domain_name: str
    domain_group: str
    admission_status: str
    projection_policy: str
    description: str
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "domain_id",
            normalize_release_readiness_domain_id(self.domain_id),
        )
        object.__setattr__(
            self,
            "domain_name",
            _normalize_nonblank(self.domain_name, field_name="domain_name"),
        )
        object.__setattr__(
            self,
            "domain_group",
            _normalize_token(self.domain_group, field_name="domain_group"),
        )
        object.__setattr__(
            self,
            "admission_status",
            _normalize_token(self.admission_status, field_name="admission_status"),
        )
        object.__setattr__(
            self,
            "projection_policy",
            _normalize_token(self.projection_policy, field_name="projection_policy"),
        )
        object.__setattr__(
            self,
            "description",
            _normalize_nonblank(self.description, field_name="description"),
        )
        object.__setattr__(
            self,
            "metadata",
            normalize_release_readiness_metadata(self.metadata),
        )
        validate_release_readiness_domain(self)


CANONICAL_RELEASE_READINESS_DOMAIN_DEFINITIONS: tuple[
    ReleaseReadinessDomainDefinition,
    ...
] = (
    ReleaseReadinessDomainDefinition(
        domain_id="release_owner_review_projection",
        domain_name="Release owner review projection",
        domain_group="foundation",
        admission_status="required",
        projection_policy="operational_confidence_only_release_readiness_projection",
        description=(
            "Projects whether Operational Confidence supports release-owner "
            "review."
        ),
    ),
    ReleaseReadinessDomainDefinition(
        domain_id="optional_readiness_context",
        domain_name="Optional readiness context",
        domain_group="context",
        admission_status="optional",
        projection_policy="operational_confidence_only_release_readiness_projection",
        description="Projects optional release-owner review context.",
    ),
    ReleaseReadinessDomainDefinition(
        domain_id="future_readiness_extension",
        domain_name="Future readiness extension",
        domain_group="future",
        admission_status="future",
        projection_policy="operational_confidence_only_release_readiness_projection",
        description="Reserved for future authority-approved readiness extensions.",
    ),
)

CANONICAL_RELEASE_READINESS_DOMAIN_REGISTRY = MappingProxyType(
    {
        domain.domain_id: domain
        for domain in CANONICAL_RELEASE_READINESS_DOMAIN_DEFINITIONS
    }
)


@dataclass(frozen=True, slots=True)
class ReleaseReadinessProjectionRequest:
    release_readiness_projection_id: str
    release_readiness_domain_id: str
    operational_confidence_ref: str
    operational_confidence_state: str
    acceptance_evidence_ref: str
    long_session_evidence_ref: str
    cross_browser_evidence_ref: str
    acceptance_platform_evidence_ref: str
    projection_marker: str
    projected_at: datetime | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "release_readiness_projection_id",
            normalize_release_readiness_id(self.release_readiness_projection_id),
        )
        object.__setattr__(
            self,
            "release_readiness_domain_id",
            normalize_release_readiness_domain_id(self.release_readiness_domain_id),
        )
        object.__setattr__(
            self,
            "operational_confidence_state",
            normalize_confidence_state(self.operational_confidence_state),
        )
        for field_name in (
            "operational_confidence_ref",
            "acceptance_evidence_ref",
            "long_session_evidence_ref",
            "cross_browser_evidence_ref",
            "acceptance_platform_evidence_ref",
            "projection_marker",
        ):
            object.__setattr__(
                self,
                field_name,
                normalize_source_ref(getattr(self, field_name), field_name=field_name),
            )
        if self.projected_at is not None:
            object.__setattr__(self, "projected_at", _as_utc(self.projected_at))
        object.__setattr__(
            self,
            "metadata",
            normalize_release_readiness_metadata(self.metadata),
        )


@dataclass(frozen=True, slots=True)
class ReleaseReadinessProjectionEntry:
    release_readiness_projection_id: str
    release_readiness_domain_id: str
    release_readiness_state: str
    operational_confidence_ref: str
    operational_confidence_state: str
    acceptance_evidence_ref: str
    long_session_evidence_ref: str
    cross_browser_evidence_ref: str
    acceptance_platform_evidence_ref: str
    lifecycle_state: str
    projection_marker: str
    owners: ReleaseReadinessOwners
    created_at: datetime
    updated_at: datetime
    projected_at: datetime | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "release_readiness_projection_id",
            normalize_release_readiness_id(self.release_readiness_projection_id),
        )
        object.__setattr__(
            self,
            "release_readiness_domain_id",
            normalize_release_readiness_domain_id(self.release_readiness_domain_id),
        )
        object.__setattr__(
            self,
            "release_readiness_state",
            normalize_release_readiness_state(self.release_readiness_state),
        )
        object.__setattr__(
            self,
            "operational_confidence_state",
            normalize_confidence_state(self.operational_confidence_state),
        )
        for field_name in (
            "operational_confidence_ref",
            "acceptance_evidence_ref",
            "long_session_evidence_ref",
            "cross_browser_evidence_ref",
            "acceptance_platform_evidence_ref",
            "projection_marker",
        ):
            object.__setattr__(
                self,
                field_name,
                normalize_source_ref(getattr(self, field_name), field_name=field_name),
            )
        object.__setattr__(
            self,
            "lifecycle_state",
            _normalize_token(self.lifecycle_state, field_name="lifecycle_state"),
        )
        object.__setattr__(self, "created_at", _as_utc(self.created_at))
        object.__setattr__(self, "updated_at", _as_utc(self.updated_at))
        if self.projected_at is not None:
            object.__setattr__(self, "projected_at", _as_utc(self.projected_at))
        object.__setattr__(
            self,
            "metadata",
            normalize_release_readiness_metadata(self.metadata),
        )
        validate_release_readiness_projection_entry(self)


def project_readiness_state_from_confidence_state(
    operational_confidence_state: str,
) -> str:
    normalized = normalize_confidence_state(operational_confidence_state)
    if normalized == "supports_sustained_operation":
        return "ready_for_release_owner_review"
    if normalized == "does_not_support_sustained_operation":
        return "not_ready_for_release_owner_review"
    return "inconclusive"


def project_readiness_state_from_request(
    request: ReleaseReadinessProjectionRequest,
) -> str:
    return project_readiness_state_from_confidence_state(
        request.operational_confidence_state
    )


def validate_release_readiness_projection_entry(
    entry: ReleaseReadinessProjectionEntry,
) -> None:
    if entry.operational_confidence_state not in CANONICAL_OPERATIONAL_CONFIDENCE_STATES:
        raise ValueError("release readiness confidence state is not canonical")
    expected_state = project_readiness_state_from_confidence_state(
        entry.operational_confidence_state
    )
    if entry.release_readiness_state != expected_state:
        raise ValueError("release readiness projection must be confidence-derived")


__all__ = [
    "CANONICAL_RELEASE_READINESS_ADMISSION_STATUSES",
    "CANONICAL_RELEASE_READINESS_DOMAIN_DEFINITIONS",
    "CANONICAL_RELEASE_READINESS_DOMAIN_GROUPS",
    "CANONICAL_RELEASE_READINESS_DOMAIN_REGISTRY",
    "CANONICAL_RELEASE_READINESS_DOMAINS",
    "CANONICAL_RELEASE_READINESS_POLICIES",
    "CANONICAL_RELEASE_READINESS_STATES",
    "ReleaseReadinessDomainDefinition",
    "ReleaseReadinessOwners",
    "ReleaseReadinessProjectionEntry",
    "ReleaseReadinessProjectionRequest",
    "normalize_release_readiness_metadata",
    "project_readiness_state_from_confidence_state",
    "project_readiness_state_from_request",
]
