from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from types import MappingProxyType
from typing import Any, Mapping

ACCEPTED_TRACE_CLASSES = frozenset(
    {
        "automated_acceptance_trace",
        "manual_acceptance_trace",
        "cleanup_verification_trace",
        "diagnostic_acceptance_trace",
    }
)

ACCEPTED_RUNTIME_ENVIRONMENT_CLASSES = frozenset(
    {
        "sandbox",
        "local_sandbox",
        "staging",
        "ephemeral_acceptance",
        "performance_acceptance",
        "browser_validation",
    }
)

FORBIDDEN_RUNTIME_ENVIRONMENT_CLASSES = frozenset({"production", "unknown", "mixed"})

FORBIDDEN_RUNTIME_METADATA_KEYS = frozenset(
    {
        "access_token",
        "authorization",
        "checkout_secret",
        "credential",
        "credentials",
        "evidence_payload",
        "password",
        "payment_id",
        "production_url",
        "provider_room_id",
        "raw_secret",
        "refresh_token",
        "resource_id",
        "secret",
        "signed_url",
        "storage_path",
        "token",
    }
)

FORBIDDEN_RUNTIME_METADATA_MARKERS = (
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


def normalize_runtime_metadata(metadata: Mapping[str, Any]) -> Mapping[str, Any]:
    normalized: dict[str, Any] = {}
    for raw_key, raw_value in dict(metadata).items():
        key = str(raw_key or "").strip()
        if not key:
            raise ValueError("runtime metadata keys must not be blank")
        lowered = key.lower()
        if lowered in FORBIDDEN_RUNTIME_METADATA_KEYS:
            raise ValueError(f"runtime metadata key is forbidden: {key}")
        value_text = str(raw_value).lower()
        if any(marker in lowered for marker in FORBIDDEN_RUNTIME_METADATA_MARKERS):
            raise ValueError(f"runtime metadata contains forbidden marker: {key}")
        if any(marker in value_text for marker in FORBIDDEN_RUNTIME_METADATA_MARKERS):
            raise ValueError(f"runtime metadata contains forbidden marker: {key}")
        if value_text in {"production", "prod"} or value_text.startswith(
            ("production-", "production_", "prod-", "prod_")
        ):
            raise ValueError(f"runtime metadata references production: {key}")
        if isinstance(raw_value, Mapping):
            normalized[key] = normalize_runtime_metadata(raw_value)
        elif isinstance(raw_value, (list, tuple)):
            normalized[key] = tuple(raw_value)
        else:
            normalized[key] = raw_value
    return MappingProxyType(normalized)


@dataclass(frozen=True, slots=True)
class RuntimeAuthorityReferences:
    trace_owner: str
    authority_owner: str
    lifecycle_owner: str
    environment_owner: str
    execution_owner: str
    cleanup_owner_ref: str
    evidence_owner_ref: str
    retention_owner_ref: str
    visibility_owner_ref: str

    def __post_init__(self) -> None:
        for field_name in (
            "trace_owner",
            "authority_owner",
            "lifecycle_owner",
            "environment_owner",
            "execution_owner",
            "cleanup_owner_ref",
            "evidence_owner_ref",
            "retention_owner_ref",
            "visibility_owner_ref",
        ):
            object.__setattr__(
                self,
                field_name,
                _normalize_nonblank(getattr(self, field_name), field_name=field_name),
            )


@dataclass(frozen=True, slots=True)
class AcceptanceRuntimeContext:
    trace_id: str
    trace_class: str
    environment_id: str
    environment_class: str
    sandbox_id: str
    authority_scope: str
    execution_policy: str
    capability_scope: tuple[str, ...]
    owners: RuntimeAuthorityReferences
    created_at: datetime
    expires_at: datetime
    orchestration_subject: str = "acceptance_runtime_harness"
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "trace_id",
            _normalize_nonblank(self.trace_id, field_name="trace_id"),
        )
        object.__setattr__(
            self,
            "trace_class",
            _normalize_nonblank(self.trace_class, field_name="trace_class").lower(),
        )
        object.__setattr__(
            self,
            "environment_id",
            _normalize_nonblank(self.environment_id, field_name="environment_id"),
        )
        object.__setattr__(
            self,
            "environment_class",
            _normalize_nonblank(
                self.environment_class, field_name="environment_class"
            ).lower(),
        )
        object.__setattr__(
            self,
            "sandbox_id",
            _normalize_nonblank(self.sandbox_id, field_name="sandbox_id"),
        )
        object.__setattr__(
            self,
            "authority_scope",
            _normalize_nonblank(self.authority_scope, field_name="authority_scope"),
        )
        object.__setattr__(
            self,
            "execution_policy",
            _normalize_nonblank(self.execution_policy, field_name="execution_policy"),
        )
        object.__setattr__(
            self,
            "capability_scope",
            tuple(
                _normalize_nonblank(capability, field_name="capability_scope").lower()
                for capability in self.capability_scope
            ),
        )
        object.__setattr__(self, "created_at", _as_utc(self.created_at))
        object.__setattr__(self, "expires_at", _as_utc(self.expires_at))
        object.__setattr__(
            self,
            "orchestration_subject",
            _normalize_nonblank(
                self.orchestration_subject, field_name="orchestration_subject"
            ),
        )
        object.__setattr__(self, "metadata", normalize_runtime_metadata(self.metadata))
        validate_runtime_context(self)


def validate_runtime_context(context: AcceptanceRuntimeContext) -> None:
    if context.trace_class not in ACCEPTED_TRACE_CLASSES:
        raise ValueError("runtime context references non-canonical trace class")
    if context.environment_class in FORBIDDEN_RUNTIME_ENVIRONMENT_CLASSES:
        raise ValueError("runtime context references forbidden environment class")
    if context.environment_class not in ACCEPTED_RUNTIME_ENVIRONMENT_CLASSES:
        raise ValueError("runtime context references non-canonical environment class")
    if context.expires_at <= context.created_at:
        raise ValueError("runtime context expiration must be after creation")
    if not context.capability_scope:
        raise ValueError("runtime context capability scope must not be empty")
    inspected_values = (
        context.trace_id,
        context.environment_id,
        context.sandbox_id,
        context.authority_scope,
        context.execution_policy,
    )
    for value in inspected_values:
        lowered = value.lower()
        if "production" in lowered or lowered.startswith(("prod-", "prod_")):
            raise ValueError("runtime context must not reference production")
