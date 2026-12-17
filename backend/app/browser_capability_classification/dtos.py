from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from types import MappingProxyType
from typing import Any, Mapping

from .registry import (
    BROWSER_CAPABILITY_CLASSIFICATION_REGISTRY,
    BROWSER_CAPABILITY_SURFACE_REGISTRY,
)

BROWSER_CAPABILITY_CLASSIFICATION_STATES = frozenset(
    BROWSER_CAPABILITY_CLASSIFICATION_REGISTRY.keys()
)

BROWSER_CAPABILITY_SURFACES = frozenset(BROWSER_CAPABILITY_SURFACE_REGISTRY.keys())

FORBIDDEN_BROWSER_CAPABILITY_CLASSIFICATION_METADATA_KEYS = frozenset(
    {
        "acceptance_comparison",
        "acceptance_evidence",
        "access_token",
        "authorization",
        "browser_score",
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

FORBIDDEN_BROWSER_CAPABILITY_CLASSIFICATION_METADATA_MARKERS = (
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


def normalize_browser_capability_classification_metadata(
    metadata: Mapping[str, Any],
) -> Mapping[str, Any]:
    normalized: dict[str, Any] = {}
    for raw_key, raw_value in dict(metadata).items():
        key = str(raw_key or "").strip()
        if not key:
            raise ValueError(
                "browser capability classification metadata keys must not be blank"
            )
        lowered = key.lower()
        if lowered in FORBIDDEN_BROWSER_CAPABILITY_CLASSIFICATION_METADATA_KEYS:
            raise ValueError(
                "browser capability classification metadata key is forbidden: "
                f"{key}"
            )
        value_text = str(raw_value).lower()
        if any(
            marker in lowered
            for marker in FORBIDDEN_BROWSER_CAPABILITY_CLASSIFICATION_METADATA_MARKERS
        ):
            raise ValueError(
                "browser capability classification metadata contains forbidden "
                f"marker: {key}"
            )
        if any(
            marker in value_text
            for marker in FORBIDDEN_BROWSER_CAPABILITY_CLASSIFICATION_METADATA_MARKERS
        ):
            raise ValueError(
                "browser capability classification metadata contains forbidden "
                f"marker: {key}"
            )
        if value_text in {"production", "prod"} or value_text.startswith(
            ("production-", "production_", "prod-", "prod_")
        ):
            raise ValueError(
                "browser capability classification metadata references production: "
                f"{key}"
            )
        if isinstance(raw_value, Mapping):
            normalized[key] = normalize_browser_capability_classification_metadata(
                raw_value
            )
        elif isinstance(raw_value, (list, tuple)):
            normalized[key] = tuple(raw_value)
        else:
            normalized[key] = raw_value
    return MappingProxyType(normalized)


@dataclass(frozen=True, slots=True)
class BrowserCapabilityClassificationOwners:
    classification_owner: str
    registry_owner: str
    lifecycle_owner: str
    metadata_owner: str
    audit_owner: str
    persistence_owner: str
    browser_matrix_owner_ref: str
    runtime_orchestration_owner_ref: str
    acceptance_platform_owner_ref: str

    def __post_init__(self) -> None:
        for field_name in (
            "classification_owner",
            "registry_owner",
            "lifecycle_owner",
            "metadata_owner",
            "audit_owner",
            "persistence_owner",
            "browser_matrix_owner_ref",
            "runtime_orchestration_owner_ref",
            "acceptance_platform_owner_ref",
        ):
            object.__setattr__(
                self,
                field_name,
                _normalize_nonblank(getattr(self, field_name), field_name=field_name),
            )


@dataclass(frozen=True, slots=True)
class BrowserCapabilityClassificationRequest:
    classification_id: str
    orchestration_id: str
    execution_id: str
    browser_id: str
    engine_family: str
    capability_surface: str
    classification_state: str
    observed_capability: str
    reason_code: str
    owners: BrowserCapabilityClassificationOwners
    observed_at: datetime
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for field_name in (
            "classification_id",
            "browser_id",
            "engine_family",
            "capability_surface",
            "classification_state",
            "reason_code",
        ):
            object.__setattr__(
                self,
                field_name,
                _normalize_token(getattr(self, field_name), field_name=field_name),
            )
        for field_name in (
            "orchestration_id",
            "execution_id",
            "observed_capability",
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
            normalize_browser_capability_classification_metadata(self.metadata),
        )
        validate_browser_capability_classification_request(self)


@dataclass(frozen=True, slots=True)
class BrowserCapabilityClassificationEntry:
    classification_id: str
    orchestration_id: str
    execution_id: str
    browser_id: str
    engine_family: str
    capability_surface: str
    classification_state: str
    observed_capability: str
    reason_code: str
    lifecycle_state: str
    fail_closed: bool
    product_truth_unchanged: bool
    owners: BrowserCapabilityClassificationOwners
    created_at: datetime
    updated_at: datetime
    observed_at: datetime
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for field_name in (
            "classification_id",
            "browser_id",
            "engine_family",
            "capability_surface",
            "classification_state",
            "reason_code",
            "lifecycle_state",
        ):
            object.__setattr__(
                self,
                field_name,
                _normalize_token(getattr(self, field_name), field_name=field_name),
            )
        for field_name in (
            "orchestration_id",
            "execution_id",
            "observed_capability",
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
            normalize_browser_capability_classification_metadata(self.metadata),
        )
        validate_browser_capability_classification_entry(self)


def validate_browser_capability_classification_request(
    request: BrowserCapabilityClassificationRequest,
) -> None:
    if request.capability_surface not in BROWSER_CAPABILITY_SURFACES:
        raise ValueError("browser capability classification surface is not canonical")
    if request.classification_state not in BROWSER_CAPABILITY_CLASSIFICATION_STATES:
        raise ValueError("browser capability classification state is not canonical")


def validate_browser_capability_classification_entry(
    entry: BrowserCapabilityClassificationEntry,
) -> None:
    if entry.capability_surface not in BROWSER_CAPABILITY_SURFACES:
        raise ValueError("browser capability classification entry surface is not canonical")
    if entry.classification_state not in BROWSER_CAPABILITY_CLASSIFICATION_STATES:
        raise ValueError("browser capability classification entry state is not canonical")
    definition = BROWSER_CAPABILITY_CLASSIFICATION_REGISTRY[
        entry.classification_state
    ]
    if entry.fail_closed != definition.fail_closed:
        raise ValueError("browser capability classification fail-closed value drifted")
    if entry.product_truth_unchanged is not True:
        raise ValueError("browser capability classification cannot change product truth")
    if entry.updated_at < entry.created_at:
        raise ValueError("browser capability classification update cannot precede creation")
