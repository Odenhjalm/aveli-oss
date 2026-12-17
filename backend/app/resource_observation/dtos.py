from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from types import MappingProxyType
from typing import Any, Mapping

from ..operational_observation_runtime.dtos import (
    CANONICAL_OPERATIONAL_OBSERVATION_DOMAINS,
)

CANONICAL_RESOURCE_OBSERVATION_DOMAINS = frozenset(
    {
        "memory_consumption",
        "cpu_utilization",
        "browser_resource_usage",
        "media_resource_usage",
        "webrtc_resource_state",
        "network_resource_state",
        "rendering_resource_state",
        "long_session_resource_continuity",
        "resource_timestamps",
        "resource_lifecycle",
    }
)

CANONICAL_RESOURCE_OBSERVATION_DOMAIN_GROUPS = frozenset(
    {
        "compute",
        "browser",
        "media",
        "network",
        "rendering",
        "continuity",
        "time",
        "lifecycle",
    }
)

CANONICAL_RESOURCE_OBSERVATION_ADMISSION_STATUSES = frozenset({"required"})

CANONICAL_RESOURCE_OBSERVATION_POLICIES = frozenset(
    {
        "passive_required_resource_observation",
    }
)

FORBIDDEN_RESOURCE_OBSERVATION_METADATA_KEYS = frozenset(
    {
        "access_token",
        "authorization",
        "browser_quality",
        "classification",
        "confidence",
        "credential",
        "credentials",
        "diagnosis",
        "diagnostic",
        "engineering_quality",
        "evaluation",
        "evidence_payload",
        "judgement",
        "judgment",
        "operational_confidence",
        "password",
        "performance_diagnosis",
        "performance_measurement",
        "performance_score",
        "product_quality",
        "product_truth",
        "raw_secret",
        "release_readiness",
        "runtime_control",
        "runtime_execution",
        "score",
        "secret",
        "token",
        "validation_result",
    }
)

FORBIDDEN_RESOURCE_OBSERVATION_METADATA_MARKERS = (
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


def normalize_resource_observation_metadata(
    metadata: Mapping[str, Any],
) -> Mapping[str, Any]:
    normalized: dict[str, Any] = {}
    for raw_key, raw_value in dict(metadata).items():
        key = str(raw_key or "").strip()
        if not key:
            raise ValueError("resource observation metadata keys must not be blank")
        lowered = key.lower()
        if lowered in FORBIDDEN_RESOURCE_OBSERVATION_METADATA_KEYS:
            raise ValueError(f"resource observation metadata key is forbidden: {key}")
        value_text = str(raw_value).lower()
        if any(
            marker in lowered
            for marker in FORBIDDEN_RESOURCE_OBSERVATION_METADATA_MARKERS
        ):
            raise ValueError(
                f"resource observation metadata contains forbidden marker: {key}"
            )
        if any(
            marker in value_text
            for marker in FORBIDDEN_RESOURCE_OBSERVATION_METADATA_MARKERS
        ):
            raise ValueError(
                f"resource observation metadata contains forbidden marker: {key}"
            )
        if value_text in {"production", "prod"} or value_text.startswith(
            ("production-", "production_", "prod-", "prod_")
        ):
            raise ValueError(
                f"resource observation metadata references production: {key}"
            )
        if isinstance(raw_value, Mapping):
            normalized[key] = normalize_resource_observation_metadata(raw_value)
        elif isinstance(raw_value, (list, tuple)):
            normalized[key] = tuple(raw_value)
        else:
            normalized[key] = raw_value
    return MappingProxyType(normalized)


def normalize_resource_observation_id(
    value: str,
    *,
    field_name: str = "resource_observation_id",
) -> str:
    normalized = _normalize_token(value, field_name=field_name)
    if normalized.startswith(("diagnosis_", "score_", "confidence_")):
        raise ValueError(f"{field_name} must remain observation-only")
    return normalized


def normalize_resource_domain_id(domain_id: str) -> str:
    normalized = _normalize_token(domain_id, field_name="resource_domain_id")
    if normalized not in CANONICAL_RESOURCE_OBSERVATION_DOMAINS:
        raise ValueError("resource observation domain is not canonical")
    return normalized


def normalize_operational_observation_id(observation_id: str) -> str:
    return _normalize_token(
        observation_id,
        field_name="operational_observation_id",
    )


def normalize_operational_domain_id(domain_id: str) -> str:
    normalized = _normalize_token(domain_id, field_name="operational_domain_id")
    if normalized not in CANONICAL_OPERATIONAL_OBSERVATION_DOMAINS:
        raise ValueError("resource observation operational domain is not canonical")
    return normalized


@dataclass(frozen=True, slots=True)
class ResourceObservationOwners:
    observation_owner: str
    authority_owner: str
    lifecycle_owner: str
    registry_owner: str
    admission_owner: str
    timestamp_owner: str
    metadata_owner: str
    audit_owner: str
    persistence_owner: str
    operational_observation_owner_ref: str
    acceptance_runtime_owner_ref: str
    acceptance_evidence_owner_ref: str
    browser_matrix_owner_ref: str
    operational_confidence_owner_ref: str

    def __post_init__(self) -> None:
        for field_name in (
            "observation_owner",
            "authority_owner",
            "lifecycle_owner",
            "registry_owner",
            "admission_owner",
            "timestamp_owner",
            "metadata_owner",
            "audit_owner",
            "persistence_owner",
            "operational_observation_owner_ref",
            "acceptance_runtime_owner_ref",
            "acceptance_evidence_owner_ref",
            "browser_matrix_owner_ref",
            "operational_confidence_owner_ref",
        ):
            object.__setattr__(
                self,
                field_name,
                _normalize_nonblank(getattr(self, field_name), field_name=field_name),
            )


def validate_resource_observation_domain(
    domain: "ResourceObservationDomainDefinition",
) -> None:
    if domain.domain_id not in CANONICAL_RESOURCE_OBSERVATION_DOMAINS:
        raise ValueError("resource observation domain is not canonical")
    if domain.domain_group not in CANONICAL_RESOURCE_OBSERVATION_DOMAIN_GROUPS:
        raise ValueError("resource observation domain group is not canonical")
    if domain.admission_status not in CANONICAL_RESOURCE_OBSERVATION_ADMISSION_STATUSES:
        raise ValueError("resource observation admission is not canonical")
    if domain.observation_policy not in CANONICAL_RESOURCE_OBSERVATION_POLICIES:
        raise ValueError("resource observation policy is not canonical")


@dataclass(frozen=True, slots=True)
class ResourceObservationDomainDefinition:
    domain_id: str
    domain_name: str
    domain_group: str
    admission_status: str
    observation_policy: str
    description: str
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "domain_id", normalize_resource_domain_id(self.domain_id))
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
            "observation_policy",
            _normalize_token(self.observation_policy, field_name="observation_policy"),
        )
        object.__setattr__(
            self,
            "description",
            _normalize_nonblank(self.description, field_name="description"),
        )
        object.__setattr__(
            self,
            "metadata",
            normalize_resource_observation_metadata(self.metadata),
        )
        validate_resource_observation_domain(self)


CANONICAL_RESOURCE_OBSERVATION_DOMAIN_DEFINITIONS: tuple[
    ResourceObservationDomainDefinition,
    ...
] = (
    ResourceObservationDomainDefinition(
        domain_id="memory_consumption",
        domain_name="Memory consumption",
        domain_group="compute",
        admission_status="required",
        observation_policy="passive_required_resource_observation",
        description="Passively records memory consumption resource observations.",
    ),
    ResourceObservationDomainDefinition(
        domain_id="cpu_utilization",
        domain_name="CPU utilization",
        domain_group="compute",
        admission_status="required",
        observation_policy="passive_required_resource_observation",
        description="Passively records CPU utilization resource observations.",
    ),
    ResourceObservationDomainDefinition(
        domain_id="browser_resource_usage",
        domain_name="Browser resource usage",
        domain_group="browser",
        admission_status="required",
        observation_policy="passive_required_resource_observation",
        description="Passively records browser resource usage observations.",
    ),
    ResourceObservationDomainDefinition(
        domain_id="media_resource_usage",
        domain_name="Media resource usage",
        domain_group="media",
        admission_status="required",
        observation_policy="passive_required_resource_observation",
        description="Passively records media resource usage observations.",
    ),
    ResourceObservationDomainDefinition(
        domain_id="webrtc_resource_state",
        domain_name="WebRTC resource state",
        domain_group="media",
        admission_status="required",
        observation_policy="passive_required_resource_observation",
        description="Passively records WebRTC resource state observations.",
    ),
    ResourceObservationDomainDefinition(
        domain_id="network_resource_state",
        domain_name="Network resource state",
        domain_group="network",
        admission_status="required",
        observation_policy="passive_required_resource_observation",
        description="Passively records network resource state observations.",
    ),
    ResourceObservationDomainDefinition(
        domain_id="rendering_resource_state",
        domain_name="Rendering resource state",
        domain_group="rendering",
        admission_status="required",
        observation_policy="passive_required_resource_observation",
        description="Passively records rendering resource state observations.",
    ),
    ResourceObservationDomainDefinition(
        domain_id="long_session_resource_continuity",
        domain_name="Long-session resource continuity",
        domain_group="continuity",
        admission_status="required",
        observation_policy="passive_required_resource_observation",
        description="Passively records long-session resource continuity observations.",
    ),
    ResourceObservationDomainDefinition(
        domain_id="resource_timestamps",
        domain_name="Resource timestamps",
        domain_group="time",
        admission_status="required",
        observation_policy="passive_required_resource_observation",
        description="Passively records resource observation timestamps.",
    ),
    ResourceObservationDomainDefinition(
        domain_id="resource_lifecycle",
        domain_name="Resource lifecycle",
        domain_group="lifecycle",
        admission_status="required",
        observation_policy="passive_required_resource_observation",
        description="Passively records resource observation lifecycle markers.",
    ),
)

CANONICAL_RESOURCE_OBSERVATION_DOMAIN_REGISTRY = MappingProxyType(
    {
        domain.domain_id: domain
        for domain in CANONICAL_RESOURCE_OBSERVATION_DOMAIN_DEFINITIONS
    }
)


@dataclass(frozen=True, slots=True)
class ResourceObservationRequest:
    resource_observation_id: str
    resource_domain_id: str
    operational_observation_id: str
    operational_domain_id: str
    acceptance_trace_ref: str
    resource_marker: str
    observed_at: datetime | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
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
            "acceptance_trace_ref",
            _normalize_nonblank(
                self.acceptance_trace_ref,
                field_name="acceptance_trace_ref",
            ),
        )
        object.__setattr__(
            self,
            "resource_marker",
            _normalize_nonblank(self.resource_marker, field_name="resource_marker"),
        )
        if self.observed_at is not None:
            object.__setattr__(self, "observed_at", _as_utc(self.observed_at))
        object.__setattr__(
            self,
            "metadata",
            normalize_resource_observation_metadata(self.metadata),
        )


@dataclass(frozen=True, slots=True)
class ResourceObservationEntry:
    resource_observation_id: str
    resource_domain_id: str
    operational_observation_id: str
    operational_domain_id: str
    acceptance_trace_ref: str
    lifecycle_state: str
    resource_marker: str
    owners: ResourceObservationOwners
    created_at: datetime
    updated_at: datetime
    observed_at: datetime | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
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
            "resource_marker",
            _normalize_nonblank(self.resource_marker, field_name="resource_marker"),
        )
        object.__setattr__(self, "created_at", _as_utc(self.created_at))
        object.__setattr__(self, "updated_at", _as_utc(self.updated_at))
        if self.observed_at is not None:
            object.__setattr__(self, "observed_at", _as_utc(self.observed_at))
        object.__setattr__(
            self,
            "metadata",
            normalize_resource_observation_metadata(self.metadata),
        )
        validate_resource_observation_entry(self)


def validate_resource_observation_entry(entry: ResourceObservationEntry) -> None:
    if entry.updated_at < entry.created_at:
        raise ValueError("resource observation update time cannot precede creation")
    if entry.lifecycle_state == "observed" and entry.observed_at is None:
        raise ValueError("observed resource observation requires observed_at")
    if entry.observed_at is not None and entry.observed_at < entry.created_at:
        raise ValueError("resource observation observed_at cannot precede creation")


def validate_resource_observation_domain_registry() -> None:
    if (
        len(CANONICAL_RESOURCE_OBSERVATION_DOMAIN_DEFINITIONS)
        != len(CANONICAL_RESOURCE_OBSERVATION_DOMAINS)
    ):
        raise ValueError("canonical resource observation domains must be complete")
    if (
        set(CANONICAL_RESOURCE_OBSERVATION_DOMAIN_REGISTRY)
        != CANONICAL_RESOURCE_OBSERVATION_DOMAINS
    ):
        raise ValueError("canonical resource observation registry mismatch")


validate_resource_observation_domain_registry()
