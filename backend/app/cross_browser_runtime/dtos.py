from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from types import MappingProxyType
from typing import Any, Mapping

CANONICAL_PR8_BROWSER_EXECUTION_ORDER = ("chromium", "firefox", "webkit")

CROSS_BROWSER_EXECUTION_POLICIES = frozenset(
    {
        "sequential_fail_fast",
        "sequential_collect_all",
    }
)

CROSS_BROWSER_PARALLEL_POLICIES = frozenset(
    {
        "sequential_only",
        "parallel_reserved_future",
    }
)

CROSS_BROWSER_EXECUTION_OUTCOMES = frozenset(
    {
        "not_started",
        "completed",
        "failed",
        "cancelled",
    }
)

FORBIDDEN_CROSS_BROWSER_ORCHESTRATION_METADATA_KEYS = frozenset(
    {
        "access_token",
        "authorization",
        "browser_capability_classification",
        "classification",
        "comparison",
        "credential",
        "credentials",
        "evidence",
        "evidence_payload",
        "password",
        "product_truth",
        "raw_secret",
        "secret",
        "support_decision",
        "support_projection",
        "token",
    }
)

FORBIDDEN_CROSS_BROWSER_ORCHESTRATION_METADATA_MARKERS = (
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


def normalize_cross_browser_orchestration_metadata(
    metadata: Mapping[str, Any],
) -> Mapping[str, Any]:
    normalized: dict[str, Any] = {}
    for raw_key, raw_value in dict(metadata).items():
        key = str(raw_key or "").strip()
        if not key:
            raise ValueError("cross-browser orchestration metadata keys must not be blank")
        lowered = key.lower()
        if lowered in FORBIDDEN_CROSS_BROWSER_ORCHESTRATION_METADATA_KEYS:
            raise ValueError(
                f"cross-browser orchestration metadata key is forbidden: {key}"
            )
        value_text = str(raw_value).lower()
        if any(
            marker in lowered
            for marker in FORBIDDEN_CROSS_BROWSER_ORCHESTRATION_METADATA_MARKERS
        ):
            raise ValueError(
                "cross-browser orchestration metadata contains forbidden marker: "
                f"{key}"
            )
        if any(
            marker in value_text
            for marker in FORBIDDEN_CROSS_BROWSER_ORCHESTRATION_METADATA_MARKERS
        ):
            raise ValueError(
                "cross-browser orchestration metadata contains forbidden marker: "
                f"{key}"
            )
        if value_text in {"production", "prod"} or value_text.startswith(
            ("production-", "production_", "prod-", "prod_")
        ):
            raise ValueError(
                "cross-browser orchestration metadata references production: "
                f"{key}"
            )
        if isinstance(raw_value, Mapping):
            normalized[key] = normalize_cross_browser_orchestration_metadata(raw_value)
        elif isinstance(raw_value, (list, tuple)):
            normalized[key] = tuple(raw_value)
        else:
            normalized[key] = raw_value
    return MappingProxyType(normalized)


@dataclass(frozen=True, slots=True)
class CrossBrowserOrchestrationOwners:
    orchestration_owner: str
    execution_owner: str
    sequencing_owner: str
    scheduling_owner: str
    lifecycle_owner: str
    registry_owner: str
    browser_matrix_owner_ref: str
    acceptance_platform_owner_ref: str
    cleanup_owner_ref: str

    def __post_init__(self) -> None:
        for field_name in (
            "orchestration_owner",
            "execution_owner",
            "sequencing_owner",
            "scheduling_owner",
            "lifecycle_owner",
            "registry_owner",
            "browser_matrix_owner_ref",
            "acceptance_platform_owner_ref",
            "cleanup_owner_ref",
        ):
            object.__setattr__(
                self,
                field_name,
                _normalize_nonblank(getattr(self, field_name), field_name=field_name),
            )


@dataclass(frozen=True, slots=True)
class CrossBrowserOrchestrationContext:
    orchestration_id: str
    acceptance_runtime_session_id: str
    trace_id: str
    environment_id: str
    sandbox_id: str
    execution_policy: str
    parallel_policy: str
    runner_ref: str
    owners: CrossBrowserOrchestrationOwners
    created_at: datetime
    expires_at: datetime
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "orchestration_id",
            _normalize_token(self.orchestration_id, field_name="orchestration_id"),
        )
        for field_name in (
            "acceptance_runtime_session_id",
            "trace_id",
            "environment_id",
            "sandbox_id",
            "runner_ref",
        ):
            object.__setattr__(
                self,
                field_name,
                _normalize_nonblank(getattr(self, field_name), field_name=field_name),
            )
        object.__setattr__(
            self,
            "execution_policy",
            _normalize_token(self.execution_policy, field_name="execution_policy"),
        )
        object.__setattr__(
            self,
            "parallel_policy",
            _normalize_token(self.parallel_policy, field_name="parallel_policy"),
        )
        object.__setattr__(self, "created_at", _as_utc(self.created_at))
        object.__setattr__(self, "expires_at", _as_utc(self.expires_at))
        object.__setattr__(
            self,
            "metadata",
            normalize_cross_browser_orchestration_metadata(self.metadata),
        )
        validate_cross_browser_orchestration_context(self)


@dataclass(frozen=True, slots=True)
class CrossBrowserExecutionRecord:
    execution_id: str
    orchestration_id: str
    browser_id: str
    engine_family: str
    browser_class: str
    execution_order: int
    runner_ref: str
    cleanup_required: bool
    lifecycle_state: str
    outcome: str
    started_at: datetime | None = None
    completed_at: datetime | None = None
    failure_boundary: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "execution_id",
            _normalize_token(self.execution_id, field_name="execution_id"),
        )
        object.__setattr__(
            self,
            "orchestration_id",
            _normalize_token(self.orchestration_id, field_name="orchestration_id"),
        )
        object.__setattr__(
            self,
            "browser_id",
            _normalize_token(self.browser_id, field_name="browser_id"),
        )
        object.__setattr__(
            self,
            "engine_family",
            _normalize_token(self.engine_family, field_name="engine_family"),
        )
        object.__setattr__(
            self,
            "browser_class",
            _normalize_token(self.browser_class, field_name="browser_class"),
        )
        object.__setattr__(
            self,
            "runner_ref",
            _normalize_nonblank(self.runner_ref, field_name="runner_ref"),
        )
        object.__setattr__(
            self,
            "lifecycle_state",
            _normalize_token(self.lifecycle_state, field_name="lifecycle_state"),
        )
        object.__setattr__(
            self,
            "outcome",
            _normalize_token(self.outcome, field_name="outcome"),
        )
        if self.started_at is not None:
            object.__setattr__(self, "started_at", _as_utc(self.started_at))
        if self.completed_at is not None:
            object.__setattr__(self, "completed_at", _as_utc(self.completed_at))
        if self.failure_boundary is not None:
            object.__setattr__(
                self,
                "failure_boundary",
                _normalize_nonblank(
                    self.failure_boundary,
                    field_name="failure_boundary",
                ),
            )
        object.__setattr__(
            self,
            "metadata",
            normalize_cross_browser_orchestration_metadata(self.metadata),
        )
        validate_cross_browser_execution_record(self)


@dataclass(frozen=True, slots=True)
class CrossBrowserExecutionDelegateResult:
    browser_id: str
    completed: bool
    cleanup_invoked: bool
    failure_boundary: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "browser_id",
            _normalize_token(self.browser_id, field_name="browser_id"),
        )
        if self.failure_boundary is not None:
            object.__setattr__(
                self,
                "failure_boundary",
                _normalize_nonblank(
                    self.failure_boundary,
                    field_name="failure_boundary",
                ),
            )
        object.__setattr__(
            self,
            "metadata",
            normalize_cross_browser_orchestration_metadata(self.metadata),
        )


def validate_cross_browser_orchestration_context(
    context: CrossBrowserOrchestrationContext,
) -> None:
    if context.execution_policy not in CROSS_BROWSER_EXECUTION_POLICIES:
        raise ValueError("cross-browser orchestration execution policy is not canonical")
    if context.parallel_policy not in CROSS_BROWSER_PARALLEL_POLICIES:
        raise ValueError("cross-browser orchestration parallel policy is not canonical")
    if context.parallel_policy != "sequential_only":
        raise ValueError("parallel browser execution is reserved for future authority")
    if context.expires_at <= context.created_at:
        raise ValueError("cross-browser orchestration expiration must be after creation")
    if "pr7" not in context.runner_ref.lower():
        raise ValueError("cross-browser orchestration must delegate to PR.7 runner")
    inspected_values = (
        context.orchestration_id,
        context.acceptance_runtime_session_id,
        context.trace_id,
        context.environment_id,
        context.sandbox_id,
        context.execution_policy,
        context.runner_ref,
    )
    for value in inspected_values:
        lowered = value.lower()
        if "production" in lowered or lowered.startswith(("prod-", "prod_")):
            raise ValueError("cross-browser orchestration must not reference production")


def validate_cross_browser_execution_record(
    record: CrossBrowserExecutionRecord,
) -> None:
    if record.execution_order < 1:
        raise ValueError("cross-browser execution order must be positive")
    if record.outcome not in CROSS_BROWSER_EXECUTION_OUTCOMES:
        raise ValueError("cross-browser execution outcome is not canonical")
    if record.cleanup_required is not True:
        raise ValueError("cross-browser execution must require cleanup attachment")
    if (
        record.completed_at is not None
        and record.started_at is None
        and record.lifecycle_state != "cancelled"
    ):
        raise ValueError("cross-browser execution cannot complete before start")
    if (
        record.completed_at is not None
        and record.started_at is not None
        and record.completed_at < record.started_at
    ):
        raise ValueError("cross-browser execution completion cannot precede start")
