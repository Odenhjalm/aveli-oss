from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from types import MappingProxyType
from typing import Any, Mapping

from ..long_session_matrix.dtos import CANONICAL_LONG_SESSION_CLASSES
from ..validation_scenario_matrix.dtos import CANONICAL_VALIDATION_SCENARIO_IDS

CANONICAL_OPERATIONAL_OBSERVATION_DOMAINS = frozenset(
    {
        "teacher_session_lifecycle",
        "learner_session_lifecycle",
        "session_continuity",
        "media_continuity",
        "interaction_continuity",
        "synchronization_continuity",
        "scenario_transitions",
        "observation_timestamps",
        "validation_progression",
    }
)

CANONICAL_OPERATIONAL_OBSERVATION_DOMAIN_GROUPS = frozenset(
    {
        "session_lifecycle",
        "continuity",
        "scenario",
        "time",
        "validation",
    }
)

CANONICAL_OPERATIONAL_OBSERVATION_ADMISSION_STATUSES = frozenset(
    {
        "required",
    }
)

CANONICAL_OPERATIONAL_OBSERVATION_POLICIES = frozenset(
    {
        "passive_required_observation",
    }
)

FORBIDDEN_OPERATIONAL_OBSERVATION_METADATA_KEYS = frozenset(
    {
        "access_token",
        "authorization",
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
        "performance_measurement",
        "performance_score",
        "product_quality",
        "product_truth",
        "raw_secret",
        "release_readiness",
        "resource_observation",
        "runtime_control",
        "runtime_execution",
        "score",
        "secret",
        "token",
        "validation_result",
    }
)

FORBIDDEN_OPERATIONAL_OBSERVATION_METADATA_MARKERS = (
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


def normalize_operational_observation_metadata(
    metadata: Mapping[str, Any],
) -> Mapping[str, Any]:
    normalized: dict[str, Any] = {}
    for raw_key, raw_value in dict(metadata).items():
        key = str(raw_key or "").strip()
        if not key:
            raise ValueError("operational observation metadata keys must not be blank")
        lowered = key.lower()
        if lowered in FORBIDDEN_OPERATIONAL_OBSERVATION_METADATA_KEYS:
            raise ValueError(
                f"operational observation metadata key is forbidden: {key}"
            )
        value_text = str(raw_value).lower()
        if any(
            marker in lowered
            for marker in FORBIDDEN_OPERATIONAL_OBSERVATION_METADATA_MARKERS
        ):
            raise ValueError(
                f"operational observation metadata contains forbidden marker: {key}"
            )
        if any(
            marker in value_text
            for marker in FORBIDDEN_OPERATIONAL_OBSERVATION_METADATA_MARKERS
        ):
            raise ValueError(
                f"operational observation metadata contains forbidden marker: {key}"
            )
        if value_text in {"production", "prod"} or value_text.startswith(
            ("production-", "production_", "prod-", "prod_")
        ):
            raise ValueError(
                f"operational observation metadata references production: {key}"
            )
        if isinstance(raw_value, Mapping):
            normalized[key] = normalize_operational_observation_metadata(raw_value)
        elif isinstance(raw_value, (list, tuple)):
            normalized[key] = tuple(raw_value)
        else:
            normalized[key] = raw_value
    return MappingProxyType(normalized)


def normalize_observation_id(value: str, *, field_name: str = "observation_id") -> str:
    normalized = _normalize_token(value, field_name=field_name)
    if normalized.startswith(("diagnosis_", "score_", "confidence_")):
        raise ValueError(f"{field_name} must remain observation-only")
    return normalized


def normalize_domain_id(domain_id: str) -> str:
    normalized = _normalize_token(domain_id, field_name="observation_domain_id")
    if normalized not in CANONICAL_OPERATIONAL_OBSERVATION_DOMAINS:
        raise ValueError("operational observation domain is not canonical")
    return normalized


def normalize_session_class_id(session_class_id: str) -> str:
    normalized = _normalize_token(session_class_id, field_name="session_class_id")
    if normalized not in CANONICAL_LONG_SESSION_CLASSES:
        raise ValueError("operational observation session class is not canonical")
    return normalized


def normalize_validation_scenario_id(scenario_id: str) -> str:
    normalized = _normalize_token(scenario_id, field_name="scenario_id")
    if normalized not in CANONICAL_VALIDATION_SCENARIO_IDS:
        raise ValueError("operational observation scenario is not canonical")
    return normalized


@dataclass(frozen=True, slots=True)
class OperationalObservationOwners:
    runtime_owner: str
    authority_owner: str
    lifecycle_owner: str
    registry_owner: str
    admission_owner: str
    timestamp_owner: str
    metadata_owner: str
    audit_owner: str
    persistence_owner: str
    acceptance_trace_owner_ref: str
    acceptance_runtime_owner_ref: str
    acceptance_evidence_owner_ref: str
    validation_scenario_owner_ref: str
    long_session_matrix_owner_ref: str
    operational_confidence_owner_ref: str

    def __post_init__(self) -> None:
        for field_name in (
            "runtime_owner",
            "authority_owner",
            "lifecycle_owner",
            "registry_owner",
            "admission_owner",
            "timestamp_owner",
            "metadata_owner",
            "audit_owner",
            "persistence_owner",
            "acceptance_trace_owner_ref",
            "acceptance_runtime_owner_ref",
            "acceptance_evidence_owner_ref",
            "validation_scenario_owner_ref",
            "long_session_matrix_owner_ref",
            "operational_confidence_owner_ref",
        ):
            object.__setattr__(
                self,
                field_name,
                _normalize_nonblank(getattr(self, field_name), field_name=field_name),
            )


def validate_operational_observation_domain(
    domain: "OperationalObservationDomainDefinition",
) -> None:
    if domain.domain_id not in CANONICAL_OPERATIONAL_OBSERVATION_DOMAINS:
        raise ValueError("operational observation domain is not canonical")
    if domain.domain_group not in CANONICAL_OPERATIONAL_OBSERVATION_DOMAIN_GROUPS:
        raise ValueError("operational observation domain group is not canonical")
    if (
        domain.admission_status
        not in CANONICAL_OPERATIONAL_OBSERVATION_ADMISSION_STATUSES
    ):
        raise ValueError("operational observation admission is not canonical")
    if domain.observation_policy not in CANONICAL_OPERATIONAL_OBSERVATION_POLICIES:
        raise ValueError("operational observation policy is not canonical")


@dataclass(frozen=True, slots=True)
class OperationalObservationDomainDefinition:
    domain_id: str
    domain_name: str
    domain_group: str
    admission_status: str
    observation_policy: str
    description: str
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "domain_id", normalize_domain_id(self.domain_id))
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
            normalize_operational_observation_metadata(self.metadata),
        )
        validate_operational_observation_domain(self)


CANONICAL_OPERATIONAL_OBSERVATION_DOMAIN_DEFINITIONS: tuple[
    OperationalObservationDomainDefinition,
    ...
] = (
    OperationalObservationDomainDefinition(
        domain_id="teacher_session_lifecycle",
        domain_name="Teacher session lifecycle",
        domain_group="session_lifecycle",
        admission_status="required",
        observation_policy="passive_required_observation",
        description="Passively records teacher session lifecycle observations.",
    ),
    OperationalObservationDomainDefinition(
        domain_id="learner_session_lifecycle",
        domain_name="Learner session lifecycle",
        domain_group="session_lifecycle",
        admission_status="required",
        observation_policy="passive_required_observation",
        description="Passively records learner session lifecycle observations.",
    ),
    OperationalObservationDomainDefinition(
        domain_id="session_continuity",
        domain_name="Session continuity",
        domain_group="continuity",
        admission_status="required",
        observation_policy="passive_required_observation",
        description="Passively records session continuity observations.",
    ),
    OperationalObservationDomainDefinition(
        domain_id="media_continuity",
        domain_name="Media continuity",
        domain_group="continuity",
        admission_status="required",
        observation_policy="passive_required_observation",
        description="Passively records media continuity observations.",
    ),
    OperationalObservationDomainDefinition(
        domain_id="interaction_continuity",
        domain_name="Interaction continuity",
        domain_group="continuity",
        admission_status="required",
        observation_policy="passive_required_observation",
        description="Passively records interaction continuity observations.",
    ),
    OperationalObservationDomainDefinition(
        domain_id="synchronization_continuity",
        domain_name="Synchronization continuity",
        domain_group="continuity",
        admission_status="required",
        observation_policy="passive_required_observation",
        description="Passively records synchronization continuity observations.",
    ),
    OperationalObservationDomainDefinition(
        domain_id="scenario_transitions",
        domain_name="Scenario transitions",
        domain_group="scenario",
        admission_status="required",
        observation_policy="passive_required_observation",
        description="Passively records scenario transition observations.",
    ),
    OperationalObservationDomainDefinition(
        domain_id="observation_timestamps",
        domain_name="Observation timestamps",
        domain_group="time",
        admission_status="required",
        observation_policy="passive_required_observation",
        description="Passively records observation timestamps.",
    ),
    OperationalObservationDomainDefinition(
        domain_id="validation_progression",
        domain_name="Validation progression",
        domain_group="validation",
        admission_status="required",
        observation_policy="passive_required_observation",
        description="Passively records validation progression observations.",
    ),
)

CANONICAL_OPERATIONAL_OBSERVATION_DOMAIN_REGISTRY = MappingProxyType(
    {
        domain.domain_id: domain
        for domain in CANONICAL_OPERATIONAL_OBSERVATION_DOMAIN_DEFINITIONS
    }
)


@dataclass(frozen=True, slots=True)
class OperationalObservationRequest:
    observation_id: str
    observation_domain_id: str
    session_class_id: str
    scenario_id: str
    acceptance_trace_ref: str
    observed_marker: str
    observed_at: datetime | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "observation_id", normalize_observation_id(self.observation_id))
        object.__setattr__(
            self,
            "observation_domain_id",
            normalize_domain_id(self.observation_domain_id),
        )
        object.__setattr__(
            self,
            "session_class_id",
            normalize_session_class_id(self.session_class_id),
        )
        object.__setattr__(
            self,
            "scenario_id",
            normalize_validation_scenario_id(self.scenario_id),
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
            "observed_marker",
            _normalize_nonblank(self.observed_marker, field_name="observed_marker"),
        )
        if self.observed_at is not None:
            object.__setattr__(self, "observed_at", _as_utc(self.observed_at))
        object.__setattr__(
            self,
            "metadata",
            normalize_operational_observation_metadata(self.metadata),
        )


@dataclass(frozen=True, slots=True)
class OperationalObservationEntry:
    observation_id: str
    observation_domain_id: str
    session_class_id: str
    scenario_id: str
    acceptance_trace_ref: str
    lifecycle_state: str
    observed_marker: str
    owners: OperationalObservationOwners
    created_at: datetime
    updated_at: datetime
    observed_at: datetime | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "observation_id", normalize_observation_id(self.observation_id))
        object.__setattr__(
            self,
            "observation_domain_id",
            normalize_domain_id(self.observation_domain_id),
        )
        object.__setattr__(
            self,
            "session_class_id",
            normalize_session_class_id(self.session_class_id),
        )
        object.__setattr__(
            self,
            "scenario_id",
            normalize_validation_scenario_id(self.scenario_id),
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
            "observed_marker",
            _normalize_nonblank(self.observed_marker, field_name="observed_marker"),
        )
        object.__setattr__(self, "created_at", _as_utc(self.created_at))
        object.__setattr__(self, "updated_at", _as_utc(self.updated_at))
        if self.observed_at is not None:
            object.__setattr__(self, "observed_at", _as_utc(self.observed_at))
        object.__setattr__(
            self,
            "metadata",
            normalize_operational_observation_metadata(self.metadata),
        )
        validate_operational_observation_entry(self)


def validate_operational_observation_entry(
    entry: OperationalObservationEntry,
) -> None:
    if entry.updated_at < entry.created_at:
        raise ValueError("operational observation update time cannot precede creation")
    if entry.lifecycle_state == "observed" and entry.observed_at is None:
        raise ValueError("observed operational observation requires observed_at")
    if entry.observed_at is not None and entry.observed_at < entry.created_at:
        raise ValueError("operational observation observed_at cannot precede creation")


def validate_operational_observation_domain_registry() -> None:
    if (
        len(CANONICAL_OPERATIONAL_OBSERVATION_DOMAIN_DEFINITIONS)
        != len(CANONICAL_OPERATIONAL_OBSERVATION_DOMAINS)
    ):
        raise ValueError("canonical operational observation domains must be complete")
    if (
        set(CANONICAL_OPERATIONAL_OBSERVATION_DOMAIN_REGISTRY)
        != CANONICAL_OPERATIONAL_OBSERVATION_DOMAINS
    ):
        raise ValueError("canonical operational observation registry mismatch")


validate_operational_observation_domain_registry()
