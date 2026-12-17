from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from types import MappingProxyType
from typing import Any, Mapping

from ..continuity_validation.dtos import CANONICAL_CONTINUITY_VALIDATION_DOMAINS
from ..operational_observation_runtime.dtos import (
    CANONICAL_OPERATIONAL_OBSERVATION_DOMAINS,
)
from ..resource_observation.dtos import CANONICAL_RESOURCE_OBSERVATION_DOMAINS

CANONICAL_RECOVERY_VALIDATION_DOMAINS = frozenset(
    {
        "teacher_reconnect",
        "learner_reconnect",
        "media_recovery",
        "audio_recovery",
        "video_recovery",
        "synchronization_recovery",
        "network_recovery",
        "browser_recovery",
        "scenario_recovery",
        "validation_recovery",
        "long_session_recovery",
        "recovery_completion",
    }
)

CANONICAL_RECOVERY_VALIDATION_DOMAIN_GROUPS = frozenset(
    {
        "session",
        "media",
        "synchronization",
        "network",
        "browser",
        "scenario",
        "validation",
        "completion",
    }
)

CANONICAL_RECOVERY_VALIDATION_ADMISSION_STATUSES = frozenset({"required"})

CANONICAL_RECOVERY_VALIDATION_POLICIES = frozenset(
    {
        "passive_required_recovery_validation",
    }
)

CANONICAL_RECOVERY_VALIDATION_STATUSES = frozenset(
    {
        "recovered",
        "unrecovered",
        "inconclusive",
    }
)

FORBIDDEN_RECOVERY_VALIDATION_METADATA_KEYS = frozenset(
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
        "fix",
        "judgement",
        "judgment",
        "operational_confidence",
        "password",
        "performance_diagnosis",
        "performance_score",
        "product_quality",
        "product_truth",
        "raw_secret",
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

FORBIDDEN_RECOVERY_VALIDATION_METADATA_MARKERS = (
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


def normalize_recovery_validation_metadata(
    metadata: Mapping[str, Any],
) -> Mapping[str, Any]:
    normalized: dict[str, Any] = {}
    for raw_key, raw_value in dict(metadata).items():
        key = str(raw_key or "").strip()
        if not key:
            raise ValueError("recovery validation metadata keys must not be blank")
        lowered = key.lower()
        if lowered in FORBIDDEN_RECOVERY_VALIDATION_METADATA_KEYS:
            raise ValueError(f"recovery validation metadata key is forbidden: {key}")
        value_text = str(raw_value).lower()
        if any(
            marker in lowered
            for marker in FORBIDDEN_RECOVERY_VALIDATION_METADATA_MARKERS
        ):
            raise ValueError(
                f"recovery validation metadata contains forbidden marker: {key}"
            )
        if any(
            marker in value_text
            for marker in FORBIDDEN_RECOVERY_VALIDATION_METADATA_MARKERS
        ):
            raise ValueError(
                f"recovery validation metadata contains forbidden marker: {key}"
            )
        if value_text in {"production", "prod"} or value_text.startswith(
            ("production-", "production_", "prod-", "prod_")
        ):
            raise ValueError(
                f"recovery validation metadata references production: {key}"
            )
        if isinstance(raw_value, Mapping):
            normalized[key] = normalize_recovery_validation_metadata(raw_value)
        elif isinstance(raw_value, (list, tuple)):
            normalized[key] = tuple(raw_value)
        else:
            normalized[key] = raw_value
    return MappingProxyType(normalized)


def normalize_recovery_validation_id(
    value: str,
    *,
    field_name: str = "recovery_validation_id",
) -> str:
    normalized = _normalize_token(value, field_name=field_name)
    if normalized.startswith(("diagnosis_", "score_", "confidence_", "repair_")):
        raise ValueError(f"{field_name} must remain recovery-validation-only")
    return normalized


def normalize_recovery_domain_id(domain_id: str) -> str:
    normalized = _normalize_token(domain_id, field_name="recovery_domain_id")
    if normalized not in CANONICAL_RECOVERY_VALIDATION_DOMAINS:
        raise ValueError("recovery validation domain is not canonical")
    return normalized


def normalize_recovery_status(status: str) -> str:
    normalized = _normalize_token(status, field_name="recovery_status")
    if normalized not in CANONICAL_RECOVERY_VALIDATION_STATUSES:
        raise ValueError("recovery validation status is not canonical")
    return normalized


def normalize_operational_observation_id(observation_id: str) -> str:
    return _normalize_token(
        observation_id,
        field_name="operational_observation_id",
    )


def normalize_operational_domain_id(domain_id: str) -> str:
    normalized = _normalize_token(domain_id, field_name="operational_domain_id")
    if normalized not in CANONICAL_OPERATIONAL_OBSERVATION_DOMAINS:
        raise ValueError("recovery validation operational domain is not canonical")
    return normalized


def normalize_resource_observation_id(resource_observation_id: str) -> str:
    return _normalize_token(
        resource_observation_id,
        field_name="resource_observation_id",
    )


def normalize_resource_domain_id(domain_id: str) -> str:
    normalized = _normalize_token(domain_id, field_name="resource_domain_id")
    if normalized not in CANONICAL_RESOURCE_OBSERVATION_DOMAINS:
        raise ValueError("recovery validation resource domain is not canonical")
    return normalized


def normalize_continuity_validation_id(continuity_validation_id: str) -> str:
    return _normalize_token(
        continuity_validation_id,
        field_name="continuity_validation_id",
    )


def normalize_continuity_domain_id(domain_id: str) -> str:
    normalized = _normalize_token(domain_id, field_name="continuity_domain_id")
    if normalized not in CANONICAL_CONTINUITY_VALIDATION_DOMAINS:
        raise ValueError("recovery validation continuity domain is not canonical")
    return normalized


@dataclass(frozen=True, slots=True)
class RecoveryValidationOwners:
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
    continuity_validation_owner_ref: str
    acceptance_runtime_owner_ref: str
    acceptance_evidence_owner_ref: str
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
            "continuity_validation_owner_ref",
            "acceptance_runtime_owner_ref",
            "acceptance_evidence_owner_ref",
            "operational_confidence_owner_ref",
        ):
            object.__setattr__(
                self,
                field_name,
                _normalize_nonblank(getattr(self, field_name), field_name=field_name),
            )


def validate_recovery_validation_domain(
    domain: "RecoveryValidationDomainDefinition",
) -> None:
    if domain.domain_id not in CANONICAL_RECOVERY_VALIDATION_DOMAINS:
        raise ValueError("recovery validation domain is not canonical")
    if domain.domain_group not in CANONICAL_RECOVERY_VALIDATION_DOMAIN_GROUPS:
        raise ValueError("recovery validation domain group is not canonical")
    if (
        domain.admission_status
        not in CANONICAL_RECOVERY_VALIDATION_ADMISSION_STATUSES
    ):
        raise ValueError("recovery validation admission is not canonical")
    if domain.validation_policy not in CANONICAL_RECOVERY_VALIDATION_POLICIES:
        raise ValueError("recovery validation policy is not canonical")


@dataclass(frozen=True, slots=True)
class RecoveryValidationDomainDefinition:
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
            normalize_recovery_domain_id(self.domain_id),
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
            normalize_recovery_validation_metadata(self.metadata),
        )
        validate_recovery_validation_domain(self)


CANONICAL_RECOVERY_VALIDATION_DOMAIN_DEFINITIONS: tuple[
    RecoveryValidationDomainDefinition,
    ...
] = (
    RecoveryValidationDomainDefinition(
        domain_id="teacher_reconnect",
        domain_name="Teacher reconnect",
        domain_group="session",
        admission_status="required",
        validation_policy="passive_required_recovery_validation",
        description="Validates whether teacher reconnect recovery occurred.",
    ),
    RecoveryValidationDomainDefinition(
        domain_id="learner_reconnect",
        domain_name="Learner reconnect",
        domain_group="session",
        admission_status="required",
        validation_policy="passive_required_recovery_validation",
        description="Validates whether learner reconnect recovery occurred.",
    ),
    RecoveryValidationDomainDefinition(
        domain_id="media_recovery",
        domain_name="Media recovery",
        domain_group="media",
        admission_status="required",
        validation_policy="passive_required_recovery_validation",
        description="Validates whether media recovery occurred.",
    ),
    RecoveryValidationDomainDefinition(
        domain_id="audio_recovery",
        domain_name="Audio recovery",
        domain_group="media",
        admission_status="required",
        validation_policy="passive_required_recovery_validation",
        description="Validates whether audio recovery occurred.",
    ),
    RecoveryValidationDomainDefinition(
        domain_id="video_recovery",
        domain_name="Video recovery",
        domain_group="media",
        admission_status="required",
        validation_policy="passive_required_recovery_validation",
        description="Validates whether video recovery occurred.",
    ),
    RecoveryValidationDomainDefinition(
        domain_id="synchronization_recovery",
        domain_name="Synchronization recovery",
        domain_group="synchronization",
        admission_status="required",
        validation_policy="passive_required_recovery_validation",
        description="Validates whether synchronization recovery occurred.",
    ),
    RecoveryValidationDomainDefinition(
        domain_id="network_recovery",
        domain_name="Network recovery",
        domain_group="network",
        admission_status="required",
        validation_policy="passive_required_recovery_validation",
        description="Validates whether network recovery occurred.",
    ),
    RecoveryValidationDomainDefinition(
        domain_id="browser_recovery",
        domain_name="Browser recovery",
        domain_group="browser",
        admission_status="required",
        validation_policy="passive_required_recovery_validation",
        description="Validates whether browser recovery occurred.",
    ),
    RecoveryValidationDomainDefinition(
        domain_id="scenario_recovery",
        domain_name="Scenario recovery",
        domain_group="scenario",
        admission_status="required",
        validation_policy="passive_required_recovery_validation",
        description="Validates whether scenario recovery occurred.",
    ),
    RecoveryValidationDomainDefinition(
        domain_id="validation_recovery",
        domain_name="Validation recovery",
        domain_group="validation",
        admission_status="required",
        validation_policy="passive_required_recovery_validation",
        description="Validates whether validation recovery occurred.",
    ),
    RecoveryValidationDomainDefinition(
        domain_id="long_session_recovery",
        domain_name="Long-session recovery",
        domain_group="session",
        admission_status="required",
        validation_policy="passive_required_recovery_validation",
        description="Validates whether long-session recovery occurred.",
    ),
    RecoveryValidationDomainDefinition(
        domain_id="recovery_completion",
        domain_name="Recovery completion",
        domain_group="completion",
        admission_status="required",
        validation_policy="passive_required_recovery_validation",
        description="Validates whether recovery completion was observed.",
    ),
)

CANONICAL_RECOVERY_VALIDATION_DOMAIN_REGISTRY = MappingProxyType(
    {
        domain.domain_id: domain
        for domain in CANONICAL_RECOVERY_VALIDATION_DOMAIN_DEFINITIONS
    }
)


@dataclass(frozen=True, slots=True)
class RecoveryValidationRequest:
    recovery_validation_id: str
    recovery_domain_id: str
    continuity_validation_id: str
    continuity_domain_id: str
    operational_observation_id: str
    operational_domain_id: str
    resource_observation_id: str
    resource_domain_id: str
    acceptance_trace_ref: str
    recovery_marker: str
    recovery_status: str = "recovered"
    validated_at: datetime | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "recovery_validation_id",
            normalize_recovery_validation_id(self.recovery_validation_id),
        )
        object.__setattr__(
            self,
            "recovery_domain_id",
            normalize_recovery_domain_id(self.recovery_domain_id),
        )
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
            "recovery_marker",
            _normalize_nonblank(self.recovery_marker, field_name="recovery_marker"),
        )
        object.__setattr__(
            self,
            "recovery_status",
            normalize_recovery_status(self.recovery_status),
        )
        if self.validated_at is not None:
            object.__setattr__(self, "validated_at", _as_utc(self.validated_at))
        object.__setattr__(
            self,
            "metadata",
            normalize_recovery_validation_metadata(self.metadata),
        )


@dataclass(frozen=True, slots=True)
class RecoveryValidationEntry:
    recovery_validation_id: str
    recovery_domain_id: str
    continuity_validation_id: str
    continuity_domain_id: str
    operational_observation_id: str
    operational_domain_id: str
    resource_observation_id: str
    resource_domain_id: str
    acceptance_trace_ref: str
    lifecycle_state: str
    recovery_marker: str
    recovery_status: str
    owners: RecoveryValidationOwners
    created_at: datetime
    updated_at: datetime
    validated_at: datetime | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "recovery_validation_id",
            normalize_recovery_validation_id(self.recovery_validation_id),
        )
        object.__setattr__(
            self,
            "recovery_domain_id",
            normalize_recovery_domain_id(self.recovery_domain_id),
        )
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
            "recovery_marker",
            _normalize_nonblank(self.recovery_marker, field_name="recovery_marker"),
        )
        object.__setattr__(
            self,
            "recovery_status",
            normalize_recovery_status(self.recovery_status),
        )
        object.__setattr__(self, "created_at", _as_utc(self.created_at))
        object.__setattr__(self, "updated_at", _as_utc(self.updated_at))
        if self.validated_at is not None:
            object.__setattr__(self, "validated_at", _as_utc(self.validated_at))
        object.__setattr__(
            self,
            "metadata",
            normalize_recovery_validation_metadata(self.metadata),
        )
        validate_recovery_validation_entry(self)


def validate_recovery_validation_entry(entry: RecoveryValidationEntry) -> None:
    if entry.updated_at < entry.created_at:
        raise ValueError("recovery validation update time cannot precede creation")
    if entry.lifecycle_state == "validated" and entry.validated_at is None:
        raise ValueError("validated recovery validation requires validated_at")
    if entry.validated_at is not None and entry.validated_at < entry.created_at:
        raise ValueError("recovery validation validated_at cannot precede creation")


def validate_recovery_validation_domain_registry() -> None:
    if (
        len(CANONICAL_RECOVERY_VALIDATION_DOMAIN_DEFINITIONS)
        != len(CANONICAL_RECOVERY_VALIDATION_DOMAINS)
    ):
        raise ValueError("canonical recovery validation domains must be complete")
    if (
        set(CANONICAL_RECOVERY_VALIDATION_DOMAIN_REGISTRY)
        != CANONICAL_RECOVERY_VALIDATION_DOMAINS
    ):
        raise ValueError("canonical recovery validation registry mismatch")


validate_recovery_validation_domain_registry()
