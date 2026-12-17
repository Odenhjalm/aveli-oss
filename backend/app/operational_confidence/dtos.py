from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from types import MappingProxyType
from typing import Any, Mapping

from ..continuity_validation.dtos import CANONICAL_CONTINUITY_VALIDATION_STATUSES
from ..long_session_matrix.dtos import CANONICAL_LONG_SESSION_CLASSES
from ..recovery_validation.dtos import CANONICAL_RECOVERY_VALIDATION_STATUSES
from ..validation_scenario_matrix.dtos import CANONICAL_VALIDATION_SCENARIO_IDS

CANONICAL_OPERATIONAL_CONFIDENCE_DOMAINS = frozenset(
    {
        "required_confidence_foundation",
        "optional_confidence_growth",
        "future_confidence_extension",
    }
)

CANONICAL_OPERATIONAL_CONFIDENCE_DOMAIN_GROUPS = frozenset(
    {
        "foundation",
        "growth",
        "future",
    }
)

CANONICAL_OPERATIONAL_CONFIDENCE_ADMISSION_STATUSES = frozenset(
    {
        "required",
        "optional",
        "future",
    }
)

CANONICAL_OPERATIONAL_CONFIDENCE_POLICIES = frozenset(
    {
        "evidence_derived_confidence_composition",
    }
)

CANONICAL_OPERATIONAL_CONFIDENCE_STATES = frozenset(
    {
        "supports_sustained_operation",
        "does_not_support_sustained_operation",
        "inconclusive",
    }
)

CANONICAL_CONFIDENCE_ACCEPTANCE_EVIDENCE_STATUSES = frozenset(
    {
        "verified",
        "missing",
        "incomplete",
    }
)

CANONICAL_CONFIDENCE_OBSERVATION_STATUSES = frozenset({"observed", "missing"})
CANONICAL_CONFIDENCE_VALIDATION_STATUSES = frozenset({"admitted", "missing"})

FORBIDDEN_OPERATIONAL_CONFIDENCE_METADATA_KEYS = frozenset(
    {
        "access_token",
        "authorization",
        "benchmark_only_confidence",
        "browser_preference",
        "browser_quality",
        "confidence",
        "confidence_override",
        "credential",
        "credentials",
        "developer_intent",
        "diagnosis",
        "diagnostic",
        "engineering_quality",
        "evidence_payload",
        "heuristic_confidence",
        "judgement",
        "judgment",
        "manual_confidence",
        "manual_override",
        "operational_confidence",
        "password",
        "performance_diagnosis",
        "performance_score",
        "product_preference",
        "product_quality",
        "product_truth",
        "raw_secret",
        "release_decision",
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

FORBIDDEN_OPERATIONAL_CONFIDENCE_METADATA_MARKERS = (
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


def normalize_operational_confidence_metadata(
    metadata: Mapping[str, Any],
) -> Mapping[str, Any]:
    normalized: dict[str, Any] = {}
    for raw_key, raw_value in dict(metadata).items():
        key = str(raw_key or "").strip()
        if not key:
            raise ValueError("operational confidence metadata keys must not be blank")
        lowered = key.lower()
        if lowered in FORBIDDEN_OPERATIONAL_CONFIDENCE_METADATA_KEYS:
            raise ValueError(f"operational confidence metadata key is forbidden: {key}")
        value_text = str(raw_value).lower()
        if any(
            marker in lowered
            for marker in FORBIDDEN_OPERATIONAL_CONFIDENCE_METADATA_MARKERS
        ):
            raise ValueError(
                f"operational confidence metadata contains forbidden marker: {key}"
            )
        if any(
            marker in value_text
            for marker in FORBIDDEN_OPERATIONAL_CONFIDENCE_METADATA_MARKERS
        ):
            raise ValueError(
                f"operational confidence metadata contains forbidden marker: {key}"
            )
        if value_text in {"production", "prod"} or value_text.startswith(
            ("production-", "production_", "prod-", "prod_")
        ):
            raise ValueError(
                f"operational confidence metadata references production: {key}"
            )
        if isinstance(raw_value, Mapping):
            normalized[key] = normalize_operational_confidence_metadata(raw_value)
        elif isinstance(raw_value, (list, tuple)):
            normalized[key] = tuple(raw_value)
        else:
            normalized[key] = raw_value
    return MappingProxyType(normalized)


def normalize_operational_confidence_id(
    value: str,
    *,
    field_name: str = "operational_confidence_id",
) -> str:
    normalized = _normalize_token(value, field_name=field_name)
    if normalized.startswith(("manual_", "diagnosis_", "score_", "release_")):
        raise ValueError(f"{field_name} must remain evidence-derived")
    return normalized


def normalize_confidence_domain_id(domain_id: str) -> str:
    normalized = _normalize_token(domain_id, field_name="confidence_domain_id")
    if normalized not in CANONICAL_OPERATIONAL_CONFIDENCE_DOMAINS:
        raise ValueError("operational confidence domain is not canonical")
    return normalized


def normalize_confidence_state(state: str) -> str:
    normalized = _normalize_token(state, field_name="confidence_state")
    if normalized not in CANONICAL_OPERATIONAL_CONFIDENCE_STATES:
        raise ValueError("operational confidence state is not canonical")
    return normalized


def normalize_acceptance_evidence_status(status: str) -> str:
    normalized = _normalize_token(status, field_name="acceptance_evidence_status")
    if normalized not in CANONICAL_CONFIDENCE_ACCEPTANCE_EVIDENCE_STATUSES:
        raise ValueError("operational confidence evidence status is not canonical")
    return normalized


def normalize_observation_status(status: str, *, field_name: str) -> str:
    normalized = _normalize_token(status, field_name=field_name)
    if normalized not in CANONICAL_CONFIDENCE_OBSERVATION_STATUSES:
        raise ValueError(f"{field_name} is not canonical")
    return normalized


def normalize_validation_status(status: str, *, field_name: str) -> str:
    normalized = _normalize_token(status, field_name=field_name)
    if normalized not in CANONICAL_CONFIDENCE_VALIDATION_STATUSES:
        raise ValueError(f"{field_name} is not canonical")
    return normalized


def normalize_continuity_status(status: str) -> str:
    normalized = _normalize_token(status, field_name="continuity_status")
    if normalized not in CANONICAL_CONTINUITY_VALIDATION_STATUSES:
        raise ValueError("operational confidence continuity status is not canonical")
    return normalized


def normalize_recovery_status(status: str) -> str:
    normalized = _normalize_token(status, field_name="recovery_status")
    if normalized not in CANONICAL_RECOVERY_VALIDATION_STATUSES:
        raise ValueError("operational confidence recovery status is not canonical")
    return normalized


def normalize_session_class_id(session_class_id: str) -> str:
    normalized = _normalize_token(session_class_id, field_name="session_class_id")
    if normalized not in CANONICAL_LONG_SESSION_CLASSES:
        raise ValueError("operational confidence session class is not canonical")
    return normalized


def normalize_validation_scenario_id(scenario_id: str) -> str:
    normalized = _normalize_token(scenario_id, field_name="scenario_id")
    if normalized not in CANONICAL_VALIDATION_SCENARIO_IDS:
        raise ValueError("operational confidence scenario is not canonical")
    return normalized


def normalize_source_ref(value: str, *, field_name: str) -> str:
    return _normalize_nonblank(value, field_name=field_name)


@dataclass(frozen=True, slots=True)
class OperationalConfidenceOwners:
    confidence_owner: str
    authority_owner: str
    lifecycle_owner: str
    registry_owner: str
    admission_owner: str
    composition_owner: str
    metadata_owner: str
    audit_owner: str
    persistence_owner: str
    history_owner: str
    acceptance_evidence_owner_ref: str
    operational_observation_owner_ref: str
    resource_observation_owner_ref: str
    continuity_validation_owner_ref: str
    recovery_validation_owner_ref: str
    release_readiness_owner_ref: str

    def __post_init__(self) -> None:
        for field_name in (
            "confidence_owner",
            "authority_owner",
            "lifecycle_owner",
            "registry_owner",
            "admission_owner",
            "composition_owner",
            "metadata_owner",
            "audit_owner",
            "persistence_owner",
            "history_owner",
            "acceptance_evidence_owner_ref",
            "operational_observation_owner_ref",
            "resource_observation_owner_ref",
            "continuity_validation_owner_ref",
            "recovery_validation_owner_ref",
            "release_readiness_owner_ref",
        ):
            object.__setattr__(
                self,
                field_name,
                _normalize_nonblank(getattr(self, field_name), field_name=field_name),
            )


def validate_operational_confidence_domain(
    domain: "OperationalConfidenceDomainDefinition",
) -> None:
    if domain.domain_id not in CANONICAL_OPERATIONAL_CONFIDENCE_DOMAINS:
        raise ValueError("operational confidence domain is not canonical")
    if domain.domain_group not in CANONICAL_OPERATIONAL_CONFIDENCE_DOMAIN_GROUPS:
        raise ValueError("operational confidence domain group is not canonical")
    if (
        domain.admission_status
        not in CANONICAL_OPERATIONAL_CONFIDENCE_ADMISSION_STATUSES
    ):
        raise ValueError("operational confidence admission is not canonical")
    if domain.composition_policy not in CANONICAL_OPERATIONAL_CONFIDENCE_POLICIES:
        raise ValueError("operational confidence policy is not canonical")


@dataclass(frozen=True, slots=True)
class OperationalConfidenceDomainDefinition:
    domain_id: str
    domain_name: str
    domain_group: str
    admission_status: str
    composition_policy: str
    description: str
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "domain_id",
            normalize_confidence_domain_id(self.domain_id),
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
            "composition_policy",
            _normalize_token(self.composition_policy, field_name="composition_policy"),
        )
        object.__setattr__(
            self,
            "description",
            _normalize_nonblank(self.description, field_name="description"),
        )
        object.__setattr__(
            self,
            "metadata",
            normalize_operational_confidence_metadata(self.metadata),
        )
        validate_operational_confidence_domain(self)


CANONICAL_OPERATIONAL_CONFIDENCE_DOMAIN_DEFINITIONS: tuple[
    OperationalConfidenceDomainDefinition,
    ...
] = (
    OperationalConfidenceDomainDefinition(
        domain_id="required_confidence_foundation",
        domain_name="Required confidence foundation",
        domain_group="foundation",
        admission_status="required",
        composition_policy="evidence_derived_confidence_composition",
        description="Composes the required PR.9 operational confidence foundation.",
    ),
    OperationalConfidenceDomainDefinition(
        domain_id="optional_confidence_growth",
        domain_name="Optional confidence growth",
        domain_group="growth",
        admission_status="optional",
        composition_policy="evidence_derived_confidence_composition",
        description="Composes accepted optional evidence into confidence growth.",
    ),
    OperationalConfidenceDomainDefinition(
        domain_id="future_confidence_extension",
        domain_name="Future confidence extension",
        domain_group="future",
        admission_status="future",
        composition_policy="evidence_derived_confidence_composition",
        description="Reserved for future authority-approved confidence extensions.",
    ),
)

CANONICAL_OPERATIONAL_CONFIDENCE_DOMAIN_REGISTRY = MappingProxyType(
    {
        domain.domain_id: domain
        for domain in CANONICAL_OPERATIONAL_CONFIDENCE_DOMAIN_DEFINITIONS
    }
)


@dataclass(frozen=True, slots=True)
class OperationalConfidenceCompositionRequest:
    operational_confidence_id: str
    confidence_domain_id: str
    acceptance_trace_ref: str
    acceptance_evidence_ref: str
    acceptance_evidence_status: str
    operational_observation_ref: str
    operational_observation_status: str
    resource_observation_ref: str
    resource_observation_status: str
    continuity_validation_ref: str
    continuity_status: str
    recovery_validation_ref: str
    recovery_status: str
    validation_scenario_id: str
    validation_scenario_status: str
    session_class_id: str
    long_session_status: str
    composition_marker: str
    composed_at: datetime | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "operational_confidence_id",
            normalize_operational_confidence_id(self.operational_confidence_id),
        )
        object.__setattr__(
            self,
            "confidence_domain_id",
            normalize_confidence_domain_id(self.confidence_domain_id),
        )
        for field_name in (
            "acceptance_trace_ref",
            "acceptance_evidence_ref",
            "operational_observation_ref",
            "resource_observation_ref",
            "continuity_validation_ref",
            "recovery_validation_ref",
            "composition_marker",
        ):
            object.__setattr__(
                self,
                field_name,
                normalize_source_ref(getattr(self, field_name), field_name=field_name),
            )
        object.__setattr__(
            self,
            "acceptance_evidence_status",
            normalize_acceptance_evidence_status(self.acceptance_evidence_status),
        )
        object.__setattr__(
            self,
            "operational_observation_status",
            normalize_observation_status(
                self.operational_observation_status,
                field_name="operational_observation_status",
            ),
        )
        object.__setattr__(
            self,
            "resource_observation_status",
            normalize_observation_status(
                self.resource_observation_status,
                field_name="resource_observation_status",
            ),
        )
        object.__setattr__(
            self,
            "continuity_status",
            normalize_continuity_status(self.continuity_status),
        )
        object.__setattr__(
            self,
            "recovery_status",
            normalize_recovery_status(self.recovery_status),
        )
        object.__setattr__(
            self,
            "validation_scenario_id",
            normalize_validation_scenario_id(self.validation_scenario_id),
        )
        object.__setattr__(
            self,
            "validation_scenario_status",
            normalize_validation_status(
                self.validation_scenario_status,
                field_name="validation_scenario_status",
            ),
        )
        object.__setattr__(
            self,
            "session_class_id",
            normalize_session_class_id(self.session_class_id),
        )
        object.__setattr__(
            self,
            "long_session_status",
            normalize_validation_status(
                self.long_session_status,
                field_name="long_session_status",
            ),
        )
        if self.composed_at is not None:
            object.__setattr__(self, "composed_at", _as_utc(self.composed_at))
        object.__setattr__(
            self,
            "metadata",
            normalize_operational_confidence_metadata(self.metadata),
        )


@dataclass(frozen=True, slots=True)
class OperationalConfidenceEntry:
    operational_confidence_id: str
    confidence_domain_id: str
    confidence_state: str
    acceptance_trace_ref: str
    acceptance_evidence_ref: str
    acceptance_evidence_status: str
    operational_observation_ref: str
    operational_observation_status: str
    resource_observation_ref: str
    resource_observation_status: str
    continuity_validation_ref: str
    continuity_status: str
    recovery_validation_ref: str
    recovery_status: str
    validation_scenario_id: str
    validation_scenario_status: str
    session_class_id: str
    long_session_status: str
    lifecycle_state: str
    composition_marker: str
    owners: OperationalConfidenceOwners
    created_at: datetime
    updated_at: datetime
    composed_at: datetime | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "operational_confidence_id",
            normalize_operational_confidence_id(self.operational_confidence_id),
        )
        object.__setattr__(
            self,
            "confidence_domain_id",
            normalize_confidence_domain_id(self.confidence_domain_id),
        )
        object.__setattr__(
            self,
            "confidence_state",
            normalize_confidence_state(self.confidence_state),
        )
        for field_name in (
            "acceptance_trace_ref",
            "acceptance_evidence_ref",
            "operational_observation_ref",
            "resource_observation_ref",
            "continuity_validation_ref",
            "recovery_validation_ref",
            "composition_marker",
        ):
            object.__setattr__(
                self,
                field_name,
                normalize_source_ref(getattr(self, field_name), field_name=field_name),
            )
        object.__setattr__(
            self,
            "acceptance_evidence_status",
            normalize_acceptance_evidence_status(self.acceptance_evidence_status),
        )
        object.__setattr__(
            self,
            "operational_observation_status",
            normalize_observation_status(
                self.operational_observation_status,
                field_name="operational_observation_status",
            ),
        )
        object.__setattr__(
            self,
            "resource_observation_status",
            normalize_observation_status(
                self.resource_observation_status,
                field_name="resource_observation_status",
            ),
        )
        object.__setattr__(
            self,
            "continuity_status",
            normalize_continuity_status(self.continuity_status),
        )
        object.__setattr__(
            self,
            "recovery_status",
            normalize_recovery_status(self.recovery_status),
        )
        object.__setattr__(
            self,
            "validation_scenario_id",
            normalize_validation_scenario_id(self.validation_scenario_id),
        )
        object.__setattr__(
            self,
            "validation_scenario_status",
            normalize_validation_status(
                self.validation_scenario_status,
                field_name="validation_scenario_status",
            ),
        )
        object.__setattr__(
            self,
            "session_class_id",
            normalize_session_class_id(self.session_class_id),
        )
        object.__setattr__(
            self,
            "long_session_status",
            normalize_validation_status(
                self.long_session_status,
                field_name="long_session_status",
            ),
        )
        object.__setattr__(
            self,
            "lifecycle_state",
            _normalize_token(self.lifecycle_state, field_name="lifecycle_state"),
        )
        object.__setattr__(self, "created_at", _as_utc(self.created_at))
        object.__setattr__(self, "updated_at", _as_utc(self.updated_at))
        if self.composed_at is not None:
            object.__setattr__(self, "composed_at", _as_utc(self.composed_at))
        object.__setattr__(
            self,
            "metadata",
            normalize_operational_confidence_metadata(self.metadata),
        )
        validate_operational_confidence_entry(self)


def compose_confidence_state_from_sources(
    *,
    acceptance_evidence_status: str,
    operational_observation_status: str,
    resource_observation_status: str,
    continuity_status: str,
    recovery_status: str,
    validation_scenario_status: str,
    long_session_status: str,
) -> str:
    evidence_status = normalize_acceptance_evidence_status(
        acceptance_evidence_status
    )
    operational_status = normalize_observation_status(
        operational_observation_status,
        field_name="operational_observation_status",
    )
    resource_status = normalize_observation_status(
        resource_observation_status,
        field_name="resource_observation_status",
    )
    normalized_continuity = normalize_continuity_status(continuity_status)
    normalized_recovery = normalize_recovery_status(recovery_status)
    scenario_status = normalize_validation_status(
        validation_scenario_status,
        field_name="validation_scenario_status",
    )
    session_status = normalize_validation_status(
        long_session_status,
        field_name="long_session_status",
    )
    if (
        evidence_status != "verified"
        or operational_status != "observed"
        or resource_status != "observed"
        or scenario_status != "admitted"
        or session_status != "admitted"
    ):
        return "inconclusive"
    if normalized_continuity == "interrupted" or normalized_recovery == "unrecovered":
        return "does_not_support_sustained_operation"
    if normalized_continuity == "preserved" and normalized_recovery == "recovered":
        return "supports_sustained_operation"
    return "inconclusive"


def compose_confidence_state_from_request(
    request: OperationalConfidenceCompositionRequest,
) -> str:
    return compose_confidence_state_from_sources(
        acceptance_evidence_status=request.acceptance_evidence_status,
        operational_observation_status=request.operational_observation_status,
        resource_observation_status=request.resource_observation_status,
        continuity_status=request.continuity_status,
        recovery_status=request.recovery_status,
        validation_scenario_status=request.validation_scenario_status,
        long_session_status=request.long_session_status,
    )


def validate_operational_confidence_entry(entry: OperationalConfidenceEntry) -> None:
    if entry.updated_at < entry.created_at:
        raise ValueError("operational confidence update time cannot precede creation")
    if entry.lifecycle_state == "composed" and entry.composed_at is None:
        raise ValueError("composed operational confidence requires composed_at")
    if entry.composed_at is not None and entry.composed_at < entry.created_at:
        raise ValueError("operational confidence composed_at cannot precede creation")
    expected_state = compose_confidence_state_from_sources(
        acceptance_evidence_status=entry.acceptance_evidence_status,
        operational_observation_status=entry.operational_observation_status,
        resource_observation_status=entry.resource_observation_status,
        continuity_status=entry.continuity_status,
        recovery_status=entry.recovery_status,
        validation_scenario_status=entry.validation_scenario_status,
        long_session_status=entry.long_session_status,
    )
    if entry.confidence_state != expected_state:
        raise ValueError("operational confidence state must be evidence-derived")


def validate_operational_confidence_domain_registry() -> None:
    if (
        len(CANONICAL_OPERATIONAL_CONFIDENCE_DOMAIN_DEFINITIONS)
        != len(CANONICAL_OPERATIONAL_CONFIDENCE_DOMAINS)
    ):
        raise ValueError("canonical operational confidence domains must be complete")
    if (
        set(CANONICAL_OPERATIONAL_CONFIDENCE_DOMAIN_REGISTRY)
        != CANONICAL_OPERATIONAL_CONFIDENCE_DOMAINS
    ):
        raise ValueError("canonical operational confidence registry mismatch")


validate_operational_confidence_domain_registry()
