from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from types import MappingProxyType
from typing import Any, Mapping

from ..browser_capability_classification.dtos import (
    BROWSER_CAPABILITY_CLASSIFICATION_STATES,
    BROWSER_CAPABILITY_SURFACES,
)

CANONICAL_ACCEPTANCE_EVIDENCE_CLASSES = frozenset(
    {
        "acceptance_assertion",
        "acceptance_observation",
        "acceptance_artifact",
        "acceptance_measurement",
        "acceptance_screenshot",
        "acceptance_recording",
        "acceptance_log_reference",
        "acceptance_runtime_event",
        "acceptance_failure",
        "acceptance_warning",
        "acceptance_pass",
    }
)

FORBIDDEN_CROSS_BROWSER_EVIDENCE_METADATA_KEYS = frozenset(
    {
        "access_token",
        "acceptance_evidence",
        "authorization",
        "browser_rank",
        "browser_ranking",
        "browser_score",
        "comparison",
        "comparison_result",
        "credential",
        "credentials",
        "evidence_payload",
        "password",
        "product_quality",
        "product_truth",
        "raw_evidence",
        "raw_secret",
        "secret",
        "support_decision",
        "support_projection",
        "token",
    }
)

FORBIDDEN_CROSS_BROWSER_EVIDENCE_METADATA_MARKERS = (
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


def normalize_cross_browser_evidence_metadata(
    metadata: Mapping[str, Any],
) -> Mapping[str, Any]:
    normalized: dict[str, Any] = {}
    for raw_key, raw_value in dict(metadata).items():
        key = str(raw_key or "").strip()
        if not key:
            raise ValueError("cross-browser evidence metadata keys must not be blank")
        lowered = key.lower()
        if lowered in FORBIDDEN_CROSS_BROWSER_EVIDENCE_METADATA_KEYS:
            raise ValueError(
                f"cross-browser evidence metadata key is forbidden: {key}"
            )
        value_text = str(raw_value).lower()
        if any(
            marker in lowered
            for marker in FORBIDDEN_CROSS_BROWSER_EVIDENCE_METADATA_MARKERS
        ):
            raise ValueError(
                "cross-browser evidence metadata contains forbidden marker: "
                f"{key}"
            )
        if any(
            marker in value_text
            for marker in FORBIDDEN_CROSS_BROWSER_EVIDENCE_METADATA_MARKERS
        ):
            raise ValueError(
                "cross-browser evidence metadata contains forbidden marker: "
                f"{key}"
            )
        if value_text in {"production", "prod"} or value_text.startswith(
            ("production-", "production_", "prod-", "prod_")
        ):
            raise ValueError(
                "cross-browser evidence metadata references production: "
                f"{key}"
            )
        if isinstance(raw_value, Mapping):
            normalized[key] = normalize_cross_browser_evidence_metadata(raw_value)
        elif isinstance(raw_value, (list, tuple)):
            normalized[key] = tuple(raw_value)
        else:
            normalized[key] = raw_value
    return MappingProxyType(normalized)


@dataclass(frozen=True, slots=True)
class CrossBrowserEvidenceOwners:
    composition_owner: str
    metadata_owner: str
    lifecycle_owner: str
    correlation_owner: str
    audit_owner: str
    persistence_owner: str
    acceptance_evidence_owner_ref: str
    capability_classification_owner_ref: str
    runtime_orchestration_owner_ref: str
    acceptance_platform_owner_ref: str

    def __post_init__(self) -> None:
        for field_name in (
            "composition_owner",
            "metadata_owner",
            "lifecycle_owner",
            "correlation_owner",
            "audit_owner",
            "persistence_owner",
            "acceptance_evidence_owner_ref",
            "capability_classification_owner_ref",
            "runtime_orchestration_owner_ref",
            "acceptance_platform_owner_ref",
        ):
            object.__setattr__(
                self,
                field_name,
                _normalize_nonblank(getattr(self, field_name), field_name=field_name),
            )


@dataclass(frozen=True, slots=True)
class CrossBrowserEvidenceCompositionRequest:
    composition_id: str
    acceptance_evidence_id: str
    acceptance_evidence_class: str
    trace_id: str
    runtime_id: str
    orchestration_id: str
    execution_id: str
    browser_id: str
    engine_family: str
    capability_classification_id: str
    capability_surface: str
    classification_state: str
    correlation_key: str
    owners: CrossBrowserEvidenceOwners
    observed_at: datetime
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for field_name in (
            "composition_id",
            "acceptance_evidence_class",
            "browser_id",
            "engine_family",
            "capability_classification_id",
            "capability_surface",
            "classification_state",
            "correlation_key",
        ):
            object.__setattr__(
                self,
                field_name,
                _normalize_token(getattr(self, field_name), field_name=field_name),
            )
        for field_name in (
            "acceptance_evidence_id",
            "trace_id",
            "runtime_id",
            "orchestration_id",
            "execution_id",
        ):
            object.__setattr__(
                self,
                field_name,
                _normalize_nonblank(getattr(self, field_name), field_name=field_name),
            )
        object.__setattr__(self, "observed_at", _as_utc(self.observed_at))
        object.__setattr__(
            self,
            "metadata",
            normalize_cross_browser_evidence_metadata(self.metadata),
        )
        validate_cross_browser_evidence_request(self)


@dataclass(frozen=True, slots=True)
class CrossBrowserEvidenceCompositionEntry:
    composition_id: str
    acceptance_evidence_id: str
    acceptance_evidence_class: str
    trace_id: str
    runtime_id: str
    orchestration_id: str
    execution_id: str
    browser_id: str
    engine_family: str
    capability_classification_id: str
    capability_surface: str
    classification_state: str
    correlation_key: str
    lifecycle_state: str
    browser_neutral: bool
    acceptance_truth_unchanged: bool
    evidence_authority_unchanged: bool
    owners: CrossBrowserEvidenceOwners
    created_at: datetime
    updated_at: datetime
    observed_at: datetime
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for field_name in (
            "composition_id",
            "acceptance_evidence_class",
            "browser_id",
            "engine_family",
            "capability_classification_id",
            "capability_surface",
            "classification_state",
            "correlation_key",
            "lifecycle_state",
        ):
            object.__setattr__(
                self,
                field_name,
                _normalize_token(getattr(self, field_name), field_name=field_name),
            )
        for field_name in (
            "acceptance_evidence_id",
            "trace_id",
            "runtime_id",
            "orchestration_id",
            "execution_id",
        ):
            object.__setattr__(
                self,
                field_name,
                _normalize_nonblank(getattr(self, field_name), field_name=field_name),
            )
        object.__setattr__(self, "created_at", _as_utc(self.created_at))
        object.__setattr__(self, "updated_at", _as_utc(self.updated_at))
        object.__setattr__(self, "observed_at", _as_utc(self.observed_at))
        object.__setattr__(
            self,
            "metadata",
            normalize_cross_browser_evidence_metadata(self.metadata),
        )
        validate_cross_browser_evidence_entry(self)


def validate_cross_browser_evidence_request(
    request: CrossBrowserEvidenceCompositionRequest,
) -> None:
    if request.acceptance_evidence_class not in CANONICAL_ACCEPTANCE_EVIDENCE_CLASSES:
        raise ValueError("cross-browser evidence class is not canonical")
    if request.capability_surface not in BROWSER_CAPABILITY_SURFACES:
        raise ValueError("cross-browser evidence capability surface is not canonical")
    if request.classification_state not in BROWSER_CAPABILITY_CLASSIFICATION_STATES:
        raise ValueError("cross-browser evidence classification state is not canonical")


def validate_cross_browser_evidence_entry(
    entry: CrossBrowserEvidenceCompositionEntry,
) -> None:
    if entry.acceptance_evidence_class not in CANONICAL_ACCEPTANCE_EVIDENCE_CLASSES:
        raise ValueError("cross-browser evidence entry class is not canonical")
    if entry.capability_surface not in BROWSER_CAPABILITY_SURFACES:
        raise ValueError(
            "cross-browser evidence entry capability surface is not canonical"
        )
    if entry.classification_state not in BROWSER_CAPABILITY_CLASSIFICATION_STATES:
        raise ValueError(
            "cross-browser evidence entry classification state is not canonical"
        )
    if entry.browser_neutral is not True:
        raise ValueError("cross-browser evidence must remain browser-neutral")
    if entry.acceptance_truth_unchanged is not True:
        raise ValueError("cross-browser evidence cannot change Acceptance truth")
    if entry.evidence_authority_unchanged is not True:
        raise ValueError("cross-browser evidence cannot change Evidence authority")
    if entry.updated_at < entry.created_at:
        raise ValueError("cross-browser evidence update cannot precede creation")
