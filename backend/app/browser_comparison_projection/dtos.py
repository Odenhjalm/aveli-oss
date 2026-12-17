from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from types import MappingProxyType
from typing import Any, Mapping

from ..browser_capability_classification.dtos import (
    BROWSER_CAPABILITY_CLASSIFICATION_STATES,
    BROWSER_CAPABILITY_SURFACES,
)

CANONICAL_COMPARISON_BROWSER_IDS = ("chromium", "firefox", "webkit")

BROWSER_COMPARISON_OUTCOMES = frozenset(
    {
        "not_started",
        "equivalent",
        "differences_recorded",
        "blocked",
        "cancelled",
    }
)

BROWSER_COMPARISON_DIFFERENCE_KINDS = frozenset(
    {
        "equivalent",
        "shared_limitation",
        "browser_specific_difference",
    }
)

SUPPORT_PROJECTION_POSTURES = frozenset(
    {
        "supported",
        "supported_with_limitations",
        "unsupported",
        "blocked",
        "unavailable",
        "experimental",
        "unknown",
    }
)

LIMITATION_CLASSIFICATION_STATES = frozenset(
    {
        "permission_denied",
        "browser_limitation",
        "platform_limitation",
        "hardware_limitation",
        "graphics_limitation",
        "media_limitation",
        "flutter_limitation",
        "webrtc_limitation",
        "network_limitation",
        "environment_limitation",
    }
)

FORBIDDEN_COMPARISON_PROJECTION_METADATA_KEYS = frozenset(
    {
        "access_token",
        "authorization",
        "browser_preference",
        "browser_rank",
        "browser_ranking",
        "browser_score",
        "credential",
        "credentials",
        "deployment",
        "evidence_payload",
        "password",
        "product_quality",
        "product_support_activation",
        "product_truth",
        "production_readiness",
        "raw_evidence",
        "raw_secret",
        "reference_browser",
        "secret",
        "source_product_truth",
        "token",
    }
)

FORBIDDEN_COMPARISON_PROJECTION_METADATA_MARKERS = (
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


def _safe_mapping(value: Mapping[str, str]) -> Mapping[str, str]:
    return MappingProxyType(dict(value))


def normalize_comparison_projection_metadata(
    metadata: Mapping[str, Any],
) -> Mapping[str, Any]:
    normalized: dict[str, Any] = {}
    for raw_key, raw_value in dict(metadata).items():
        key = str(raw_key or "").strip()
        if not key:
            raise ValueError("comparison/projection metadata keys must not be blank")
        lowered = key.lower()
        if lowered in FORBIDDEN_COMPARISON_PROJECTION_METADATA_KEYS:
            raise ValueError(
                f"comparison/projection metadata key is forbidden: {key}"
            )
        value_text = str(raw_value).lower()
        if any(
            marker in lowered
            for marker in FORBIDDEN_COMPARISON_PROJECTION_METADATA_MARKERS
        ):
            raise ValueError(
                "comparison/projection metadata contains forbidden marker: "
                f"{key}"
            )
        if any(
            marker in value_text
            for marker in FORBIDDEN_COMPARISON_PROJECTION_METADATA_MARKERS
        ):
            raise ValueError(
                "comparison/projection metadata contains forbidden marker: "
                f"{key}"
            )
        if value_text in {"production", "prod"} or value_text.startswith(
            ("production-", "production_", "prod-", "prod_")
        ):
            raise ValueError(
                "comparison/projection metadata references production: "
                f"{key}"
            )
        if isinstance(raw_value, Mapping):
            normalized[key] = normalize_comparison_projection_metadata(raw_value)
        elif isinstance(raw_value, (list, tuple)):
            normalized[key] = tuple(raw_value)
        else:
            normalized[key] = raw_value
    return MappingProxyType(normalized)


@dataclass(frozen=True, slots=True)
class BrowserComparisonOwners:
    comparison_owner: str
    lifecycle_owner: str
    composition_owner: str
    difference_owner: str
    audit_owner: str
    persistence_owner: str
    browser_matrix_owner_ref: str
    runtime_orchestration_owner_ref: str
    capability_classification_owner_ref: str
    cross_browser_evidence_owner_ref: str
    browser_validation_owner_ref: str
    acceptance_platform_owner_ref: str

    def __post_init__(self) -> None:
        for field_name in (
            "comparison_owner",
            "lifecycle_owner",
            "composition_owner",
            "difference_owner",
            "audit_owner",
            "persistence_owner",
            "browser_matrix_owner_ref",
            "runtime_orchestration_owner_ref",
            "capability_classification_owner_ref",
            "cross_browser_evidence_owner_ref",
            "browser_validation_owner_ref",
            "acceptance_platform_owner_ref",
        ):
            object.__setattr__(
                self,
                field_name,
                _normalize_nonblank(getattr(self, field_name), field_name=field_name),
            )


@dataclass(frozen=True, slots=True)
class SupportProjectionOwners:
    projection_owner: str
    lifecycle_owner: str
    posture_owner: str
    summary_owner: str
    audit_owner: str
    persistence_owner: str
    comparison_owner_ref: str
    capability_classification_owner_ref: str
    acceptance_platform_owner_ref: str
    source_product_owner_ref: str

    def __post_init__(self) -> None:
        for field_name in (
            "projection_owner",
            "lifecycle_owner",
            "posture_owner",
            "summary_owner",
            "audit_owner",
            "persistence_owner",
            "comparison_owner_ref",
            "capability_classification_owner_ref",
            "acceptance_platform_owner_ref",
            "source_product_owner_ref",
        ):
            object.__setattr__(
                self,
                field_name,
                _normalize_nonblank(getattr(self, field_name), field_name=field_name),
            )


@dataclass(frozen=True, slots=True)
class BrowserComparisonRequest:
    comparison_id: str
    trace_id: str
    orchestration_id: str
    required_browser_ids: tuple[str, ...]
    owners: BrowserComparisonOwners
    compared_at: datetime
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "comparison_id",
            _normalize_token(self.comparison_id, field_name="comparison_id"),
        )
        for field_name in ("trace_id", "orchestration_id"):
            object.__setattr__(
                self,
                field_name,
                _normalize_nonblank(getattr(self, field_name), field_name=field_name),
            )
        object.__setattr__(
            self,
            "required_browser_ids",
            tuple(
                _normalize_token(value, field_name="required_browser_id")
                for value in self.required_browser_ids
            ),
        )
        object.__setattr__(self, "compared_at", _as_utc(self.compared_at))
        object.__setattr__(
            self,
            "metadata",
            normalize_comparison_projection_metadata(self.metadata),
        )
        validate_browser_comparison_request(self)


@dataclass(frozen=True, slots=True)
class BrowserCapabilityComparison:
    capability_surface: str
    correlation_key: str
    browser_states: Mapping[str, str]
    browser_evidence_ids: Mapping[str, str]
    difference_kind: str
    limitation_browser_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "capability_surface",
            _normalize_token(self.capability_surface, field_name="capability_surface"),
        )
        object.__setattr__(
            self,
            "correlation_key",
            _normalize_token(self.correlation_key, field_name="correlation_key"),
        )
        browser_states = {
            _normalize_token(browser_id, field_name="browser_id"): _normalize_token(
                state,
                field_name="classification_state",
            )
            for browser_id, state in dict(self.browser_states).items()
        }
        browser_evidence_ids = {
            _normalize_token(browser_id, field_name="browser_id"): (
                _normalize_token(evidence_id, field_name="evidence_composition_id")
            )
            for browser_id, evidence_id in dict(self.browser_evidence_ids).items()
        }
        object.__setattr__(self, "browser_states", _safe_mapping(browser_states))
        object.__setattr__(
            self,
            "browser_evidence_ids",
            _safe_mapping(browser_evidence_ids),
        )
        object.__setattr__(
            self,
            "difference_kind",
            _normalize_token(self.difference_kind, field_name="difference_kind"),
        )
        object.__setattr__(
            self,
            "limitation_browser_ids",
            tuple(
                _normalize_token(value, field_name="limitation_browser_id")
                for value in self.limitation_browser_ids
            ),
        )
        validate_browser_capability_comparison(self)


@dataclass(frozen=True, slots=True)
class BrowserComparisonEntry:
    comparison_id: str
    trace_id: str
    orchestration_id: str
    required_browser_ids: tuple[str, ...]
    validation_ids: Mapping[str, str]
    evidence_composition_ids: tuple[str, ...]
    capability_surfaces: tuple[str, ...]
    differences: tuple[BrowserCapabilityComparison, ...]
    lifecycle_state: str
    comparison_outcome: str
    deterministic_difference_count: int
    browser_neutral: bool
    acceptance_truth_unchanged: bool
    product_truth_unchanged: bool
    owners: BrowserComparisonOwners
    created_at: datetime
    updated_at: datetime
    compared_at: datetime
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "comparison_id",
            _normalize_token(self.comparison_id, field_name="comparison_id"),
        )
        for field_name in ("trace_id", "orchestration_id"):
            object.__setattr__(
                self,
                field_name,
                _normalize_nonblank(getattr(self, field_name), field_name=field_name),
            )
        object.__setattr__(
            self,
            "required_browser_ids",
            tuple(
                _normalize_token(value, field_name="required_browser_id")
                for value in self.required_browser_ids
            ),
        )
        object.__setattr__(
            self,
            "validation_ids",
            _safe_mapping(
                {
                    _normalize_token(browser_id, field_name="browser_id"): (
                        _normalize_token(validation_id, field_name="validation_id")
                    )
                    for browser_id, validation_id in dict(
                        self.validation_ids
                    ).items()
                }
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
        object.__setattr__(
            self,
            "capability_surfaces",
            tuple(
                _normalize_token(value, field_name="capability_surface")
                for value in self.capability_surfaces
            ),
        )
        object.__setattr__(
            self,
            "differences",
            tuple(self.differences),
        )
        for field_name in ("lifecycle_state", "comparison_outcome"):
            object.__setattr__(
                self,
                field_name,
                _normalize_token(getattr(self, field_name), field_name=field_name),
            )
        object.__setattr__(self, "created_at", _as_utc(self.created_at))
        object.__setattr__(self, "updated_at", _as_utc(self.updated_at))
        object.__setattr__(self, "compared_at", _as_utc(self.compared_at))
        object.__setattr__(
            self,
            "metadata",
            normalize_comparison_projection_metadata(self.metadata),
        )
        validate_browser_comparison_entry(self)


@dataclass(frozen=True, slots=True)
class SupportProjectionRequest:
    projection_id: str
    comparison_id: str
    owners: SupportProjectionOwners
    projected_at: datetime
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for field_name in ("projection_id", "comparison_id"):
            object.__setattr__(
                self,
                field_name,
                _normalize_token(getattr(self, field_name), field_name=field_name),
            )
        object.__setattr__(self, "projected_at", _as_utc(self.projected_at))
        object.__setattr__(
            self,
            "metadata",
            normalize_comparison_projection_metadata(self.metadata),
        )
        validate_support_projection_request(self)


@dataclass(frozen=True, slots=True)
class SupportProjectionEntry:
    projection_id: str
    comparison_id: str
    trace_id: str
    orchestration_id: str
    support_posture: str
    lifecycle_state: str
    supporting_browser_ids: tuple[str, ...]
    limited_browser_ids: tuple[str, ...]
    unsupported_browser_ids: tuple[str, ...]
    blocked_browser_ids: tuple[str, ...]
    unavailable_browser_ids: tuple[str, ...]
    unknown_browser_ids: tuple[str, ...]
    limitation_summary: tuple[str, ...]
    comparison_difference_count: int
    browser_neutral: bool
    acceptance_truth_unchanged: bool
    product_truth_unchanged: bool
    owners: SupportProjectionOwners
    created_at: datetime
    updated_at: datetime
    projected_at: datetime
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for field_name in (
            "projection_id",
            "comparison_id",
            "support_posture",
            "lifecycle_state",
        ):
            object.__setattr__(
                self,
                field_name,
                _normalize_token(getattr(self, field_name), field_name=field_name),
            )
        for field_name in ("trace_id", "orchestration_id"):
            object.__setattr__(
                self,
                field_name,
                _normalize_nonblank(getattr(self, field_name), field_name=field_name),
            )
        for field_name in (
            "supporting_browser_ids",
            "limited_browser_ids",
            "unsupported_browser_ids",
            "blocked_browser_ids",
            "unavailable_browser_ids",
            "unknown_browser_ids",
        ):
            object.__setattr__(
                self,
                field_name,
                tuple(
                    _normalize_token(value, field_name="browser_id")
                    for value in getattr(self, field_name)
                ),
            )
        object.__setattr__(
            self,
            "limitation_summary",
            tuple(
                _normalize_nonblank(value, field_name="limitation_summary")
                for value in self.limitation_summary
            ),
        )
        object.__setattr__(self, "created_at", _as_utc(self.created_at))
        object.__setattr__(self, "updated_at", _as_utc(self.updated_at))
        object.__setattr__(self, "projected_at", _as_utc(self.projected_at))
        object.__setattr__(
            self,
            "metadata",
            normalize_comparison_projection_metadata(self.metadata),
        )
        validate_support_projection_entry(self)


def validate_browser_comparison_request(request: BrowserComparisonRequest) -> None:
    if set(request.required_browser_ids) != set(CANONICAL_COMPARISON_BROWSER_IDS):
        raise ValueError("browser comparison requires canonical PR8.6-PR8.8 browsers")
    if len(request.required_browser_ids) != len(set(request.required_browser_ids)):
        raise ValueError("browser comparison browser ids must be unique")
    for value in (request.comparison_id, request.trace_id, request.orchestration_id):
        lowered = value.lower()
        if "production" in lowered or lowered.startswith(("prod-", "prod_")):
            raise ValueError("browser comparison must not reference production")


def validate_browser_capability_comparison(
    comparison: BrowserCapabilityComparison,
) -> None:
    if comparison.capability_surface not in BROWSER_CAPABILITY_SURFACES:
        raise ValueError("browser comparison surface is not canonical")
    if comparison.difference_kind not in BROWSER_COMPARISON_DIFFERENCE_KINDS:
        raise ValueError("browser comparison difference kind is not canonical")
    if set(comparison.browser_states.keys()) != set(CANONICAL_COMPARISON_BROWSER_IDS):
        raise ValueError("browser comparison states must include all PR8 browsers")
    if set(comparison.browser_evidence_ids.keys()) != set(
        CANONICAL_COMPARISON_BROWSER_IDS
    ):
        raise ValueError("browser comparison evidence must include all PR8 browsers")
    for state in comparison.browser_states.values():
        if state not in BROWSER_CAPABILITY_CLASSIFICATION_STATES:
            raise ValueError("browser comparison state is not canonical")
    if not set(comparison.limitation_browser_ids).issubset(
        CANONICAL_COMPARISON_BROWSER_IDS
    ):
        raise ValueError("browser comparison limitation browsers must be canonical")


def validate_browser_comparison_entry(entry: BrowserComparisonEntry) -> None:
    if set(entry.required_browser_ids) != set(CANONICAL_COMPARISON_BROWSER_IDS):
        raise ValueError("browser comparison entry requires canonical PR8 browsers")
    if set(entry.validation_ids.keys()) not in (
        set(),
        set(CANONICAL_COMPARISON_BROWSER_IDS),
    ):
        raise ValueError("browser comparison validations must cover PR8 browsers")
    if entry.comparison_outcome not in BROWSER_COMPARISON_OUTCOMES:
        raise ValueError("browser comparison outcome is not canonical")
    if entry.browser_neutral is not True:
        raise ValueError("browser comparison must preserve Browser Neutrality")
    if entry.acceptance_truth_unchanged is not True:
        raise ValueError("browser comparison cannot change Acceptance truth")
    if entry.product_truth_unchanged is not True:
        raise ValueError("browser comparison cannot change product truth")
    if entry.updated_at < entry.created_at:
        raise ValueError("browser comparison update cannot precede creation")
    if entry.lifecycle_state == "completed":
        if entry.comparison_outcome == "not_started":
            raise ValueError("completed browser comparison requires outcome")
        if not entry.evidence_composition_ids:
            raise ValueError("completed browser comparison requires evidence")
        if not entry.differences:
            raise ValueError("completed browser comparison requires differences")


def validate_support_projection_request(request: SupportProjectionRequest) -> None:
    for value in (request.projection_id, request.comparison_id):
        lowered = value.lower()
        if "production" in lowered or lowered.startswith(("prod-", "prod_")):
            raise ValueError("support projection must not reference production")


def validate_support_projection_entry(entry: SupportProjectionEntry) -> None:
    if entry.support_posture not in SUPPORT_PROJECTION_POSTURES:
        raise ValueError("support projection posture is not canonical")
    if entry.browser_neutral is not True:
        raise ValueError("support projection must preserve Browser Neutrality")
    if entry.acceptance_truth_unchanged is not True:
        raise ValueError("support projection cannot change Acceptance truth")
    if entry.product_truth_unchanged is not True:
        raise ValueError("support projection cannot change product truth")
    if entry.updated_at < entry.created_at:
        raise ValueError("support projection update cannot precede creation")
    if entry.lifecycle_state == "completed":
        if entry.support_posture == "unknown" and not entry.unknown_browser_ids:
            raise ValueError("unknown support projection requires unknown browser ids")
