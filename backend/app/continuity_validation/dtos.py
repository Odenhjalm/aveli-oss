from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from types import MappingProxyType
from typing import Any, Mapping

from ..operational_observation_runtime.dtos import (
    CANONICAL_OPERATIONAL_OBSERVATION_DOMAINS,
)
from ..resource_observation.dtos import CANONICAL_RESOURCE_OBSERVATION_DOMAINS

CANONICAL_CONTINUITY_VALIDATION_DOMAINS = frozenset(
    {
        "teacher_session_continuity",
        "learner_session_continuity",
        "live_session_continuity",
        "media_continuity",
        "audio_continuity",
        "video_continuity",
        "synchronization_continuity",
        "interaction_continuity",
        "browser_continuity",
        "network_continuity",
        "scenario_continuity",
        "validation_continuity",
    }
)

CANONICAL_CONTINUITY_VALIDATION_DOMAIN_GROUPS = frozenset(
    {
        "session",
        "media",
        "synchronization",
        "interaction",
        "browser",
        "network",
        "scenario",
        "validation",
    }
)

CANONICAL_CONTINUITY_VALIDATION_ADMISSION_STATUSES = frozenset({"required"})

CANONICAL_CONTINUITY_VALIDATION_POLICIES = frozenset(
    {
        "passive_required_continuity_validation",
    }
)

CANONICAL_CONTINUITY_VALIDATION_STATUSES = frozenset(
    {
        "preserved",
        "interrupted",
        "inconclusive",
    }
)

FORBIDDEN_CONTINUITY_VALIDATION_METADATA_KEYS = frozenset(
    {
        "access_token",
        "authorization",
        "browser_quality",
        "cause",
        "classification",
        "confidence",
        "credential",
        "credentials",
        "diagnosis",
        "diagnostic",
        "engineering_quality",
        "evidence_payload",
        "failure_analysis",
        "judgement",
        "judgment",
        "operational_confidence",
        "password",
        "performance_diagnosis",
        "performance_score",
        "product_quality",
        "product_truth",
        "raw_secret",
        "recovery_validation",
        "release_readiness",
        "repair",
        "root_cause",
        "runtime_control",
        "runtime_execution",
        "score",
        "secret",
        "token",
    }
)

FORBIDDEN_CONTINUITY_VALIDATION_METADATA_MARKERS = (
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


def normalize_continuity_validation_metadata(
    metadata: Mapping[str, Any],
) -> Mapping[str, Any]:
    normalized: dict[str, Any] = {}
    for raw_key, raw_value in dict(metadata).items():
        key = str(raw_key or "").strip()
        if not key:
            raise ValueError("continuity validation metadata keys must not be blank")
        lowered = key.lower()
        if lowered in FORBIDDEN_CONTINUITY_VALIDATION_METADATA_KEYS:
            raise ValueError(f"continuity validation metadata key is forbidden: {key}")
        value_text = str(raw_value).lower()
        if any(
            marker in lowered
            for marker in FORBIDDEN_CONTINUITY_VALIDATION_METADATA_MARKERS
        ):
            raise ValueError(
                f"continuity validation metadata contains forbidden marker: {key}"
            )
        if any(
            marker in value_text
            for marker in FORBIDDEN_CONTINUITY_VALIDATION_METADATA_MARKERS
        ):
            raise ValueError(
                f"continuity validation metadata contains forbidden marker: {key}"
            )
        if value_text in {"production", "prod"} or value_text.startswith(
            ("production-", "production_", "prod-", "prod_")
        ):
            raise ValueError(
                f"continuity validation metadata references production: {key}"
            )
        if isinstance(raw_value, Mapping):
            normalized[key] = normalize_continuity_validation_metadata(raw_value)
        elif isinstance(raw_value, (list, tuple)):
            normalized[key] = tuple(raw_value)
        else:
            normalized[key] = raw_value
    return MappingProxyType(normalized)


def normalize_continuity_validation_id(
    value: str,
    *,
    field_name: str = "continuity_validation_id",
) -> str:
    normalized = _normalize_token(value, field_name=field_name)
    if normalized.startswith(("diagnosis_", "score_", "confidence_", "recovery_")):
        raise ValueError(f"{field_name} must remain continuity-only")
    return normalized


def normalize_continuity_domain_id(domain_id: str) -> str:
    normalized = _normalize_token(domain_id, field_name="continuity_domain_id")
    if normalized not in CANONICAL_CONTINUITY_VALIDATION_DOMAINS:
        raise ValueError("continuity validation domain is not canonical")
    return normalized


def normalize_continuity_status(status: str) -> str:
    normalized = _normalize_token(status, field_name="continuity_status")
    if normalized not in CANONICAL_CONTINUITY_VALIDATION_STATUSES:
        raise ValueError("continuity validation status is not canonical")
    return normalized


def normalize_operational_observation_id(observation_id: str) -> str:
    return _normalize_token(
        observation_id,
        field_name="operational_observation_id",
    )


def normalize_operational_domain_id(domain_id: str) -> str:
    normalized = _normalize_token(domain_id, field_name="operational_domain_id")
    if normalized not in CANONICAL_OPERATIONAL_OBSERVATION_DOMAINS:
        raise ValueError("continuity validation operational domain is not canonical")
    return normalized


def normalize_resource_observation_id(resource_observation_id: str) -> str:
    return _normalize_token(
        resource_observation_id,
        field_name="resource_observation_id",
    )


def normalize_resource_domain_id(domain_id: str) -> str:
    normalized = _normalize_token(domain_id, field_name="resource_domain_id")
    if normalized not in CANONICAL_RESOURCE_OBSERVATION_DOMAINS:
        raise ValueError("continuity validation resource domain is not canonical")
    return normalized


@dataclass(frozen=True, slots=True)
class ContinuityValidationOwners:
    validation_owner: str
    authority_owner: str
    lifecycle_owner: str
    registry_owner: str
    admission_owner: str
    timestamp_owner: str
    metadata_owner: str
    audit_owner: str
    persistence_owner: str
    operational_observation_owner_ref: str
    resource_observation_owner_ref: str
    acceptance_runtime_owner_ref: str
    acceptance_evidence_owner_ref: str
    recovery_validation_owner_ref: str
    operational_confidence_owner_ref: str

    def __post_init__(self) -> None:
        for field_name in (
            "validation_owner",
            "authority_owner",
            "lifecycle_owner",
            "registry_owner",
            "admission_owner",
            "timestamp_owner",
            "metadata_owner",
            "audit_owner",
            "persistence_owner",
            "operational_observation_owner_ref",
            "resource_observation_owner_ref",
            "acceptance_runtime_owner_ref",
            "acceptance_evidence_owner_ref",
            "recovery_validation_owner_ref",
            "operational_confidence_owner_ref",
        ):
            object.__setattr__(
                self,
                field_name,
                _normalize_nonblank(getattr(self, field_name), field_name=field_name),
            )


def validate_continuity_validation_domain(
    domain: "ContinuityValidationDomainDefinition",
) -> None:
    if domain.domain_id not in CANONICAL_CONTINUITY_VALIDATION_DOMAINS:
        raise ValueError("continuity validation domain is not canonical")
    if domain.domain_group not in CANONICAL_CONTINUITY_VALIDATION_DOMAIN_GROUPS:
        raise ValueError("continuity validation domain group is not canonical")
    if (
        domain.admission_status
        not in CANONICAL_CONTINUITY_VALIDATION_ADMISSION_STATUSES
    ):
        raise ValueError("continuity validation admission is not canonical")
    if domain.validation_policy not in CANONICAL_CONTINUITY_VALIDATION_POLICIES:
        raise ValueError("continuity validation policy is not canonical")


@dataclass(frozen=True, slots=True)
class ContinuityValidationDomainDefinition:
    domain_id: str
    domain_name: str
    domain_group: str
    admission_status: str
    validation_policy: str
    description: str
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "domain_id",
            normalize_continuity_domain_id(self.domain_id),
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
            "validation_policy",
            _normalize_token(self.validation_policy, field_name="validation_policy"),
        )
        object.__setattr__(
            self,
            "description",
            _normalize_nonblank(self.description, field_name="description"),
        )
        object.__setattr__(
            self,
            "metadata",
            normalize_continuity_validation_metadata(self.metadata),
        )
        validate_continuity_validation_domain(self)


CANONICAL_CONTINUITY_VALIDATION_DOMAIN_DEFINITIONS: tuple[
    ContinuityValidationDomainDefinition,
    ...
] = (
    ContinuityValidationDomainDefinition(
        domain_id="teacher_session_continuity",
        domain_name="Teacher session continuity",
        domain_group="session",
        admission_status="required",
        validation_policy="passive_required_continuity_validation",
        description="Validates whether teacher session continuity was preserved.",
    ),
    ContinuityValidationDomainDefinition(
        domain_id="learner_session_continuity",
        domain_name="Learner session continuity",
        domain_group="session",
        admission_status="required",
        validation_policy="passive_required_continuity_validation",
        description="Validates whether learner session continuity was preserved.",
    ),
    ContinuityValidationDomainDefinition(
        domain_id="live_session_continuity",
        domain_name="Live session continuity",
        domain_group="session",
        admission_status="required",
        validation_policy="passive_required_continuity_validation",
        description="Validates whether Live Classroom session continuity was preserved.",
    ),
    ContinuityValidationDomainDefinition(
        domain_id="media_continuity",
        domain_name="Media continuity",
        domain_group="media",
        admission_status="required",
        validation_policy="passive_required_continuity_validation",
        description="Validates whether media continuity was preserved.",
    ),
    ContinuityValidationDomainDefinition(
        domain_id="audio_continuity",
        domain_name="Audio continuity",
        domain_group="media",
        admission_status="required",
        validation_policy="passive_required_continuity_validation",
        description="Validates whether audio continuity was preserved.",
    ),
    ContinuityValidationDomainDefinition(
        domain_id="video_continuity",
        domain_name="Video continuity",
        domain_group="media",
        admission_status="required",
        validation_policy="passive_required_continuity_validation",
        description="Validates whether video continuity was preserved.",
    ),
    ContinuityValidationDomainDefinition(
        domain_id="synchronization_continuity",
        domain_name="Synchronization continuity",
        domain_group="synchronization",
        admission_status="required",
        validation_policy="passive_required_continuity_validation",
        description="Validates whether synchronization continuity was preserved.",
    ),
    ContinuityValidationDomainDefinition(
        domain_id="interaction_continuity",
        domain_name="Interaction continuity",
        domain_group="interaction",
        admission_status="required",
        validation_policy="passive_required_continuity_validation",
        description="Validates whether interaction continuity was preserved.",
    ),
    ContinuityValidationDomainDefinition(
        domain_id="browser_continuity",
        domain_name="Browser continuity",
        domain_group="browser",
        admission_status="required",
        validation_policy="passive_required_continuity_validation",
        description="Validates whether browser continuity was preserved.",
    ),
    ContinuityValidationDomainDefinition(
        domain_id="network_continuity",
        domain_name="Network continuity",
        domain_group="network",
        admission_status="required",
        validation_policy="passive_required_continuity_validation",
        description="Validates whether network continuity was preserved.",
    ),
    ContinuityValidationDomainDefinition(
        domain_id="scenario_continuity",
        domain_name="Scenario continuity",
        domain_group="scenario",
        admission_status="required",
        validation_policy="passive_required_continuity_validation",
        description="Validates whether scenario continuity was preserved.",
    ),
    ContinuityValidationDomainDefinition(
        domain_id="validation_continuity",
        domain_name="Validation continuity",
        domain_group="validation",
        admission_status="required",
        validation_policy="passive_required_continuity_validation",
        description="Validates whether validation continuity was preserved.",
    ),
)

CANONICAL_CONTINUITY_VALIDATION_DOMAIN_REGISTRY = MappingProxyType(
    {
        domain.domain_id: domain
        for domain in CANONICAL_CONTINUITY_VALIDATION_DOMAIN_DEFINITIONS
    }
)


@dataclass(frozen=True, slots=True)
class ContinuityValidationRequest:
    continuity_validation_id: str
    continuity_domain_id: str
    operational_observation_id: str
    operational_domain_id: str
    resource_observation_id: str
    resource_domain_id: str
    acceptance_trace_ref: str
    continuity_marker: str
    continuity_status: str = "preserved"
    validated_at: datetime | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "continuity_validation_id",
            normalize_continuity_validation_id(self.continuity_validation_id),
        )
        object.__setattr__(
            self,
            "continuity_domain_id",
            normalize_continuity_domain_id(self.continuity_domain_id),
        )
        object.__setattr__(
            self,
            "operational_observation_id",
            normalize_operational_observation_id(self.operational_observation_id),
        )
        object.__setattr__(
            self,
            "operational_domain_id",
            normalize_operational_domain_id(self.operational_domain_id),
        )
        object.__setattr__(
            self,
            "resource_observation_id",
            normalize_resource_observation_id(self.resource_observation_id),
        )
        object.__setattr__(
            self,
            "resource_domain_id",
            normalize_resource_domain_id(self.resource_domain_id),
        )
        object.__setattr__(
            self,
            "acceptance_trace_ref",
            _normalize_nonblank(
                self.acceptance_trace_ref,
                field_name="acceptance_trace_ref",
            ),
        )
        object.__setattr__(
            self,
            "continuity_marker",
            _normalize_nonblank(
                self.continuity_marker,
                field_name="continuity_marker",
            ),
        )
        object.__setattr__(
            self,
            "continuity_status",
            normalize_continuity_status(self.continuity_status),
        )
        if self.validated_at is not None:
            object.__setattr__(self, "validated_at", _as_utc(self.validated_at))
        object.__setattr__(
            self,
            "metadata",
            normalize_continuity_validation_metadata(self.metadata),
        )


@dataclass(frozen=True, slots=True)
class ContinuityValidationEntry:
    continuity_validation_id: str
    continuity_domain_id: str
    operational_observation_id: str
    operational_domain_id: str
    resource_observation_id: str
    resource_domain_id: str
    acceptance_trace_ref: str
    lifecycle_state: str
    continuity_marker: str
    continuity_status: str
    owners: ContinuityValidationOwners
    created_at: datetime
    updated_at: datetime
    validated_at: datetime | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "continuity_validation_id",
            normalize_continuity_validation_id(self.continuity_validation_id),
        )
        object.__setattr__(
            self,
            "continuity_domain_id",
            normalize_continuity_domain_id(self.continuity_domain_id),
        )
        object.__setattr__(
            self,
            "operational_observation_id",
            normalize_operational_observation_id(self.operational_observation_id),
        )
        object.__setattr__(
            self,
            "operational_domain_id",
            normalize_operational_domain_id(self.operational_domain_id),
        )
        object.__setattr__(
            self,
            "resource_observation_id",
            normalize_resource_observation_id(self.resource_observation_id),
        )
        object.__setattr__(
            self,
            "resource_domain_id",
            normalize_resource_domain_id(self.resource_domain_id),
        )
        object.__setattr__(
            self,
            "acceptance_trace_ref",
            _normalize_nonblank(
                self.acceptance_trace_ref,
                field_name="acceptance_trace_ref",
            ),
        )
        object.__setattr__(
            self,
            "lifecycle_state",
            _normalize_token(self.lifecycle_state, field_name="lifecycle_state"),
        )
        object.__setattr__(
            self,
            "continuity_marker",
            _normalize_nonblank(
                self.continuity_marker,
                field_name="continuity_marker",
            ),
        )
        object.__setattr__(
            self,
            "continuity_status",
            normalize_continuity_status(self.continuity_status),
        )
        object.__setattr__(self, "created_at", _as_utc(self.created_at))
        object.__setattr__(self, "updated_at", _as_utc(self.updated_at))
        if self.validated_at is not None:
            object.__setattr__(self, "validated_at", _as_utc(self.validated_at))
        object.__setattr__(
            self,
            "metadata",
            normalize_continuity_validation_metadata(self.metadata),
        )
        validate_continuity_validation_entry(self)


def validate_continuity_validation_entry(entry: ContinuityValidationEntry) -> None:
    if entry.updated_at < entry.created_at:
        raise ValueError("continuity validation update time cannot precede creation")
    if entry.lifecycle_state == "validated" and entry.validated_at is None:
        raise ValueError("validated continuity validation requires validated_at")
    if entry.validated_at is not None and entry.validated_at < entry.created_at:
        raise ValueError("continuity validation validated_at cannot precede creation")


def validate_continuity_validation_domain_registry() -> None:
    if (
        len(CANONICAL_CONTINUITY_VALIDATION_DOMAIN_DEFINITIONS)
        != len(CANONICAL_CONTINUITY_VALIDATION_DOMAINS)
    ):
        raise ValueError("canonical continuity validation domains must be complete")
    if (
        set(CANONICAL_CONTINUITY_VALIDATION_DOMAIN_REGISTRY)
        != CANONICAL_CONTINUITY_VALIDATION_DOMAINS
    ):
        raise ValueError("canonical continuity validation registry mismatch")


validate_continuity_validation_domain_registry()
