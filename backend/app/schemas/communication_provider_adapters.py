from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


CommunicationProviderAdapterKind = Literal[
    "push",
    "email",
    "in_app",
    "sms",
    "calendar",
    "whatsapp",
    "teams",
    "slack",
    "future_channel",
]

CommunicationProviderAdapterLifecycleStatus = Literal[
    "draft",
    "active",
    "disabled",
    "deprecated",
    "retired",
]

CommunicationProviderAdapterHandoffState = Literal[
    "prepared",
    "deferred",
    "blocked",
    "unsupported",
    "adapter_inactive",
]

CommunicationProviderAdapterEventType = Literal[
    "adapter_registered",
    "adapter_activated",
    "adapter_disabled",
    "adapter_deprecated",
    "adapter_retired",
    "adapter_handoffs_prepared",
    "adapter_handoffs_blocked",
]

_FORBIDDEN_ADAPTER_TRUTH_KEYS = {
    "acknowledged",
    "apns_token",
    "communication_history",
    "delivered",
    "delivery_evidence",
    "delivery_evidence_id",
    "email_address",
    "evidence",
    "fcm_token",
    "history",
    "product_semantics",
    "provider_event",
    "provider_response",
    "provider_result",
    "provider_truth",
    "push_token",
    "recipient_resolution",
    "recovery",
    "rendered_payload",
    "routing_truth",
    "seen",
    "template",
    "transport_result",
}


def _contains_forbidden_adapter_key(value: Any) -> str | None:
    if isinstance(value, dict):
        for key, nested in value.items():
            normalized = str(key).strip().lower()
            if normalized in _FORBIDDEN_ADAPTER_TRUTH_KEYS:
                return normalized
            found = _contains_forbidden_adapter_key(nested)
            if found is not None:
                return found
    if isinstance(value, list):
        for item in value:
            found = _contains_forbidden_adapter_key(item)
            if found is not None:
                return found
    return None


def _adapter_metadata_validator(value: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("communication provider adapter metadata must be an object")
    forbidden_key = _contains_forbidden_adapter_key(value)
    if forbidden_key is not None:
        raise ValueError(
            "communication provider adapter metadata must not contain owned "
            f"{forbidden_key} truth"
        )
    return value


def _compact_token(value: str, *, field_name: str) -> str:
    normalized = value.strip()
    if not normalized:
        raise ValueError(f"{field_name} must not be blank")
    if any(character.isspace() for character in normalized):
        raise ValueError(f"{field_name} must not contain whitespace")
    return normalized


class CommunicationProviderAdapterRegistrationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(min_length=1, max_length=128)
    provider_adapter_ref: str = Field(min_length=1, max_length=160)
    channel_ref: str = Field(min_length=1, max_length=120)
    adapter_kind: CommunicationProviderAdapterKind
    transport_family: CommunicationProviderAdapterKind
    lifecycle_status: CommunicationProviderAdapterLifecycleStatus = "active"
    capability_refs: dict[str, Any] = Field(default_factory=dict)
    adapter_metadata: dict[str, Any] = Field(default_factory=dict)
    registered_by_subject_id: str | None = None

    @field_validator("request_id", "provider_adapter_ref", "channel_ref")
    @classmethod
    def _tokens_are_compact(cls, value: str, info) -> str:  # noqa: ANN001
        return _compact_token(value, field_name=str(info.field_name))

    @field_validator("registered_by_subject_id")
    @classmethod
    def _optional_subject_uuid(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return str(UUID(str(value)))

    @field_validator("capability_refs", "adapter_metadata")
    @classmethod
    def _metadata_is_adapter_only(cls, value: dict[str, Any]) -> dict[str, Any]:
        return _adapter_metadata_validator(value)

    @model_validator(mode="after")
    def _adapter_kind_matches_channel_family(
        self,
    ) -> "CommunicationProviderAdapterRegistrationRequest":
        if self.adapter_kind == "future_channel":
            return self
        if self.transport_family == "future_channel":
            return self
        if self.adapter_kind != self.transport_family:
            raise ValueError("adapter_kind and transport_family must match")
        return self


class CommunicationProviderAdapterHandoffPreparationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(min_length=1, max_length=128)
    communication_intent_id: str
    communication_delivery_id: str | None = None
    requested_adapter_refs: tuple[str, ...] = ()
    adapter_policy_ref: str = Field(default="default_provider_adapter_policy")
    handoff_metadata: dict[str, Any] = Field(default_factory=dict)
    prepared_by_subject_id: str | None = None

    @field_validator("request_id", "adapter_policy_ref")
    @classmethod
    def _tokens_are_compact(cls, value: str, info) -> str:  # noqa: ANN001
        return _compact_token(value, field_name=str(info.field_name))

    @field_validator("communication_intent_id", "communication_delivery_id")
    @classmethod
    def _optional_or_required_uuid(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return str(UUID(str(value)))

    @field_validator("requested_adapter_refs")
    @classmethod
    def _adapter_refs_are_compact(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        refs = [_compact_token(item, field_name="requested_adapter_refs") for item in value]
        return tuple(sorted(dict.fromkeys(refs)))

    @field_validator("handoff_metadata")
    @classmethod
    def _metadata_is_adapter_only(cls, value: dict[str, Any]) -> dict[str, Any]:
        return _adapter_metadata_validator(value)

    @field_validator("prepared_by_subject_id")
    @classmethod
    def _optional_subject_uuid(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return str(UUID(str(value)))


class CommunicationProviderAdapterSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    communication_provider_adapter_id: str
    provider_adapter_ref: str
    channel_ref: str
    adapter_kind: CommunicationProviderAdapterKind
    transport_family: CommunicationProviderAdapterKind
    lifecycle_status: CommunicationProviderAdapterLifecycleStatus
    capability_refs: dict[str, Any]
    adapter_metadata: dict[str, Any]
    request_id: str
    request_fingerprint: str
    registered_by_subject_id: str | None = None
    registered_at: datetime
    activated_at: datetime | None = None
    disabled_at: datetime | None = None
    deprecated_at: datetime | None = None
    retired_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class CommunicationProviderAdapterHandoffSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    communication_provider_adapter_handoff_id: str
    communication_provider_adapter_id: str | None = None
    provider_adapter_ref: str
    communication_delivery_id: str
    communication_delivery_request_id: str
    communication_intent_id: str
    channel_ref: str
    handoff_state: CommunicationProviderAdapterHandoffState
    handoff_reason: str
    transport_instruction_ref: str
    adapter_policy_ref: str
    adapter_context: dict[str, Any]
    request_id: str
    request_fingerprint: str
    prepared_by_subject_id: str | None = None
    prepared_at: datetime
    created_at: datetime
    updated_at: datetime


class CommunicationProviderAdapterRegistrationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    adapter: CommunicationProviderAdapterSummary


class CommunicationProviderAdapterHandoffResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    communication_delivery_id: str
    communication_intent_id: str
    prepared_handoff_count: int
    deferred_handoff_count: int
    blocked_handoff_count: int
    unsupported_handoff_count: int
    handoffs: tuple[CommunicationProviderAdapterHandoffSummary, ...]


class CommunicationProviderAdapterCapabilityClassification(BaseModel):
    model_config = ConfigDict(extra="forbid")

    authority_phase: str = "CP.9"
    authority_owner: str = "backend_provider_adapter_boundary"
    canonical_provider_adapter_layer: bool = True
    provider_adapter_registration: bool = True
    delivery_request_consumption: bool = True
    transport_send: bool = False
    provider_truth: bool = False
    communication_intent_truth: bool = False
    recipient_resolution: bool = False
    channel_routing: bool = False
    delivery_truth: bool = False
    delivery_evidence: bool = False
    history: bool = False
    recovery: bool = False
    template_rendering: bool = False
    frontend_authority: bool = False
