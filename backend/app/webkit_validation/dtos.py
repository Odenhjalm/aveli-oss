from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from types import MappingProxyType
from typing import Any, Mapping

from ..browser_capability_classification.dtos import (
    BROWSER_CAPABILITY_CLASSIFICATION_STATES,
    BROWSER_CAPABILITY_SURFACES,
)
from ..cross_browser_evidence.dtos import CANONICAL_ACCEPTANCE_EVIDENCE_CLASSES

WEBKIT_BROWSER_ID = "webkit"
WEBKIT_ENGINE_FAMILY = "webkit"
WEBKIT_BROWSER_CLASS = "required_desktop_engine"

WEBKIT_VALIDATION_OUTCOMES = frozenset(
    {
        "not_started",
        "validated",
        "blocked",
        "cancelled",
    }
)

FORBIDDEN_WEBKIT_VALIDATION_METADATA_KEYS = frozenset(
    {
        "access_token",
        "acceptance_evidence",
        "authorization",
        "browser_comparison",
        "browser_rank",
        "browser_ranking",
        "browser_score",
        "chromium_truth",
        "chromium_validation",
        "comparison",
        "comparison_result",
        "credential",
        "credentials",
        "evidence_payload",
        "firefox_truth",
        "firefox_validation",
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

FORBIDDEN_WEBKIT_VALIDATION_METADATA_MARKERS = (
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


def normalize_webkit_validation_metadata(
    metadata: Mapping[str, Any],
) -> Mapping[str, Any]:
    normalized: dict[str, Any] = {}
    for raw_key, raw_value in dict(metadata).items():
        key = str(raw_key or "").strip()
        if not key:
            raise ValueError("WebKit validation metadata keys must not be blank")
        lowered = key.lower()
        if lowered in FORBIDDEN_WEBKIT_VALIDATION_METADATA_KEYS:
            raise ValueError(f"WebKit validation metadata key is forbidden: {key}")
        value_text = str(raw_value).lower()
        if any(
            marker in lowered
            for marker in FORBIDDEN_WEBKIT_VALIDATION_METADATA_MARKERS
        ):
            raise ValueError(
                f"WebKit validation metadata contains forbidden marker: {key}"
            )
        if any(
            marker in value_text
            for marker in FORBIDDEN_WEBKIT_VALIDATION_METADATA_MARKERS
        ):
            raise ValueError(
                f"WebKit validation metadata contains forbidden marker: {key}"
            )
        if value_text in {"production", "prod"} or value_text.startswith(
            ("production-", "production_", "prod-", "prod_")
        ):
            raise ValueError(
                f"WebKit validation metadata references production: {key}"
            )
        if isinstance(raw_value, Mapping):
            normalized[key] = normalize_webkit_validation_metadata(raw_value)
        elif isinstance(raw_value, (list, tuple)):
            normalized[key] = tuple(raw_value)
        else:
            normalized[key] = raw_value
    return MappingProxyType(normalized)


@dataclass(frozen=True, slots=True)
class WebKitValidationOwners:
    validation_owner: str
    lifecycle_owner: str
    orchestration_owner: str
    capability_observation_owner: str
    evidence_hook_owner: str
    audit_owner: str
    persistence_owner: str
    acceptance_platform_owner_ref: str
    browser_matrix_owner_ref: str
    runtime_orchestration_owner_ref: str
    capability_classification_owner_ref: str
    cross_browser_evidence_owner_ref: str

    def __post_init__(self) -> None:
        for field_name in (
            "validation_owner",
            "lifecycle_owner",
            "orchestration_owner",
            "capability_observation_owner",
            "evidence_hook_owner",
            "audit_owner",
            "persistence_owner",
            "acceptance_platform_owner_ref",
            "browser_matrix_owner_ref",
            "runtime_orchestration_owner_ref",
            "capability_classification_owner_ref",
            "cross_browser_evidence_owner_ref",
        ):
            object.__setattr__(
                self,
                field_name,
                _normalize_nonblank(getattr(self, field_name), field_name=field_name),
            )


@dataclass(frozen=True, slots=True)
class WebKitValidationRequest:
    validation_id: str
    trace_id: str
    runtime_id: str
    orchestration_id: str
    execution_id: str
    browser_id: str
    engine_family: str
    browser_class: str
    pr7_runner_ref: str
    acceptance_flow_ref: str
    owners: WebKitValidationOwners
    started_at: datetime
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for field_name in (
            "validation_id",
            "browser_id",
            "engine_family",
            "browser_class",
        ):
            object.__setattr__(
                self,
                field_name,
                _normalize_token(getattr(self, field_name), field_name=field_name),
            )
        for field_name in (
            "trace_id",
            "runtime_id",
            "orchestration_id",
            "execution_id",
            "pr7_runner_ref",
            "acceptance_flow_ref",
        ):
            object.__setattr__(
                self,
                field_name,
                _normalize_nonblank(getattr(self, field_name), field_name=field_name),
            )
        object.__setattr__(self, "started_at", _as_utc(self.started_at))
        object.__setattr__(
            self,
            "metadata",
            normalize_webkit_validation_metadata(self.metadata),
        )
        validate_webkit_validation_request(self)


@dataclass(frozen=True, slots=True)
class WebKitCapabilityObservationRequest:
    validation_id: str
    classification_id: str
    capability_surface: str
    classification_state: str
    observed_capability: str
    reason_code: str
    observed_at: datetime
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for field_name in (
            "validation_id",
            "classification_id",
            "capability_surface",
            "classification_state",
            "reason_code",
        ):
            object.__setattr__(
                self,
                field_name,
                _normalize_token(getattr(self, field_name), field_name=field_name),
            )
        object.__setattr__(
            self,
            "observed_capability",
            _normalize_nonblank(
                self.observed_capability,
                field_name="observed_capability",
            ),
        )
        object.__setattr__(self, "observed_at", _as_utc(self.observed_at))
        object.__setattr__(
            self,
            "metadata",
            normalize_webkit_validation_metadata(self.metadata),
        )
        validate_webkit_capability_observation_request(self)


@dataclass(frozen=True, slots=True)
class WebKitEvidenceHookRequest:
    validation_id: str
    composition_id: str
    acceptance_evidence_id: str
    acceptance_evidence_class: str
    capability_classification_id: str
    capability_surface: str
    classification_state: str
    correlation_key: str
    observed_at: datetime
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for field_name in (
            "validation_id",
            "composition_id",
            "acceptance_evidence_class",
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
        object.__setattr__(
            self,
            "acceptance_evidence_id",
            _normalize_nonblank(
                self.acceptance_evidence_id,
                field_name="acceptance_evidence_id",
            ),
        )
        object.__setattr__(self, "observed_at", _as_utc(self.observed_at))
        object.__setattr__(
            self,
            "metadata",
            normalize_webkit_validation_metadata(self.metadata),
        )
        validate_webkit_evidence_hook_request(self)


@dataclass(frozen=True, slots=True)
class WebKitValidationEntry:
    validation_id: str
    trace_id: str
    runtime_id: str
    orchestration_id: str
    execution_id: str
    browser_id: str
    engine_family: str
    browser_class: str
    pr7_runner_ref: str
    acceptance_flow_ref: str
    lifecycle_state: str
    validation_outcome: str
    capability_classification_ids: tuple[str, ...]
    evidence_composition_ids: tuple[str, ...]
    cleanup_verified: bool
    acceptance_flow_reused: bool
    webkit_is_reference: bool
    browser_neutral: bool
    acceptance_truth_unchanged: bool
    owners: WebKitValidationOwners
    created_at: datetime
    updated_at: datetime
    started_at: datetime
    completed_at: datetime | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for field_name in (
            "validation_id",
            "browser_id",
            "engine_family",
            "browser_class",
            "lifecycle_state",
            "validation_outcome",
        ):
            object.__setattr__(
                self,
                field_name,
                _normalize_token(getattr(self, field_name), field_name=field_name),
            )
        for field_name in (
            "trace_id",
            "runtime_id",
            "orchestration_id",
            "execution_id",
            "pr7_runner_ref",
            "acceptance_flow_ref",
        ):
            object.__setattr__(
                self,
                field_name,
                _normalize_nonblank(getattr(self, field_name), field_name=field_name),
            )
        object.__setattr__(
            self,
            "capability_classification_ids",
            tuple(
                _normalize_token(value, field_name="capability_classification_id")
                for value in self.capability_classification_ids
            ),
        )
        object.__setattr__(
            self,
            "evidence_composition_ids",
            tuple(
                _normalize_token(value, field_name="evidence_composition_id")
                for value in self.evidence_composition_ids
            ),
        )
        object.__setattr__(self, "created_at", _as_utc(self.created_at))
        object.__setattr__(self, "updated_at", _as_utc(self.updated_at))
        object.__setattr__(self, "started_at", _as_utc(self.started_at))
        if self.completed_at is not None:
            object.__setattr__(self, "completed_at", _as_utc(self.completed_at))
        object.__setattr__(
            self,
            "metadata",
            normalize_webkit_validation_metadata(self.metadata),
        )
        validate_webkit_validation_entry(self)


def validate_webkit_validation_request(request: WebKitValidationRequest) -> None:
    _validate_webkit_identity(
        browser_id=request.browser_id,
        engine_family=request.engine_family,
        browser_class=request.browser_class,
    )
    _validate_acceptance_flow(request.pr7_runner_ref, request.acceptance_flow_ref)
    for value in (
        request.validation_id,
        request.trace_id,
        request.runtime_id,
        request.orchestration_id,
        request.execution_id,
        request.pr7_runner_ref,
        request.acceptance_flow_ref,
    ):
        lowered = value.lower()
        if "production" in lowered or lowered.startswith(("prod-", "prod_")):
            raise ValueError("WebKit validation must not reference production")


def validate_webkit_capability_observation_request(
    request: WebKitCapabilityObservationRequest,
) -> None:
    if request.capability_surface not in BROWSER_CAPABILITY_SURFACES:
        raise ValueError("WebKit capability observation surface is not canonical")
    if request.classification_state not in BROWSER_CAPABILITY_CLASSIFICATION_STATES:
        raise ValueError("WebKit capability observation state is not canonical")


def validate_webkit_evidence_hook_request(
    request: WebKitEvidenceHookRequest,
) -> None:
    if request.acceptance_evidence_class not in CANONICAL_ACCEPTANCE_EVIDENCE_CLASSES:
        raise ValueError("WebKit evidence hook class is not canonical")
    if request.capability_surface not in BROWSER_CAPABILITY_SURFACES:
        raise ValueError("WebKit evidence hook surface is not canonical")
    if request.classification_state not in BROWSER_CAPABILITY_CLASSIFICATION_STATES:
        raise ValueError("WebKit evidence hook state is not canonical")


def validate_webkit_validation_entry(entry: WebKitValidationEntry) -> None:
    _validate_webkit_identity(
        browser_id=entry.browser_id,
        engine_family=entry.engine_family,
        browser_class=entry.browser_class,
    )
    _validate_acceptance_flow(entry.pr7_runner_ref, entry.acceptance_flow_ref)
    if entry.validation_outcome not in WEBKIT_VALIDATION_OUTCOMES:
        raise ValueError("WebKit validation outcome is not canonical")
    if entry.acceptance_flow_reused is not True:
        raise ValueError("WebKit validation must reuse the Acceptance Platform")
    if entry.webkit_is_reference is not False:
        raise ValueError("WebKit must not become product truth")
    if entry.browser_neutral is not True:
        raise ValueError("WebKit validation must preserve Browser Neutrality")
    if entry.acceptance_truth_unchanged is not True:
        raise ValueError("WebKit validation cannot change Acceptance truth")
    if entry.updated_at < entry.created_at:
        raise ValueError("WebKit validation update cannot precede creation")
    if entry.completed_at is not None and entry.completed_at < entry.started_at:
        raise ValueError("WebKit validation completion cannot precede start")
    if entry.lifecycle_state == "completed":
        if entry.validation_outcome != "validated":
            raise ValueError("completed WebKit validation must be validated")
        if not entry.cleanup_verified:
            raise ValueError("completed WebKit validation requires cleanup proof")
        if not entry.capability_classification_ids:
            raise ValueError("completed WebKit validation requires classification")
        if not entry.evidence_composition_ids:
            raise ValueError("completed WebKit validation requires evidence hook")


def _validate_webkit_identity(
    *,
    browser_id: str,
    engine_family: str,
    browser_class: str,
) -> None:
    if browser_id != WEBKIT_BROWSER_ID:
        raise ValueError("WebKit validation browser id must be webkit")
    if engine_family != WEBKIT_ENGINE_FAMILY:
        raise ValueError("WebKit validation engine family must be webkit")
    if browser_class != WEBKIT_BROWSER_CLASS:
        raise ValueError("WebKit validation browser class must be required desktop")


def _validate_acceptance_flow(pr7_runner_ref: str, acceptance_flow_ref: str) -> None:
    if "pr7" not in pr7_runner_ref.lower():
        raise ValueError("WebKit validation must delegate to PR.7 runner")
    if "pr7" not in acceptance_flow_ref.lower():
        raise ValueError("WebKit validation must reuse PR.7 acceptance flow")
