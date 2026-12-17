from __future__ import annotations

import re
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .communication_projection import CommunicationProjectionSurfaceRef
from .communication_recipients import (
    CommunicationRecipientRole,
    CommunicationRecipientState,
)
from .communication_routing import CommunicationChannelRoutingStrategy


_REASON_RE = re.compile(r"^[a-z0-9_.:-]+$")

_FORBIDDEN_SOURCE_PRODUCT_METADATA_KEYS = {
    "analytics",
    "apns_token",
    "campaign_truth",
    "channel_route",
    "communication_campaign_truth",
    "communication_intent_truth",
    "dashboard",
    "delivery_mutation",
    "delivery_truth",
    "email_address",
    "evidence_mutation",
    "evidence_truth",
    "failure_classification",
    "fcm_token",
    "frontend_authority",
    "frontend_state",
    "history_mutation",
    "history_truth",
    "provider_response",
    "provider_result",
    "provider_secret",
    "provider_truth",
    "raw_payload",
    "recipient_resolution",
    "recovery_mutation",
    "recovery_truth",
    "retry_mutation",
    "retry_truth",
    "routing_truth",
    "source_product_truth",
    "source_truth",
    "template_rendering",
    "template_truth",
    "transport_result",
    "transport_send",
}


def _contains_forbidden_source_product_key(value: Any) -> str | None:
    if isinstance(value, dict):
        for key, nested in value.items():
            normalized = str(key).strip().lower()
            if normalized in _FORBIDDEN_SOURCE_PRODUCT_METADATA_KEYS:
                return normalized
            found = _contains_forbidden_source_product_key(nested)
            if found is not None:
                return found
    if isinstance(value, list):
        for item in value:
            found = _contains_forbidden_source_product_key(item)
            if found is not None:
                return found
    return None


def _source_product_metadata_validator(value: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("source product communication metadata must be an object")
    forbidden_key = _contains_forbidden_source_product_key(value)
    if forbidden_key is not None:
        raise ValueError(
            "source product communication metadata must not contain "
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


def _optional_compact_token(value: str | None, *, field_name: str) -> str | None:
    if value is None:
        return None
    normalized = value.strip()
    if not normalized:
        return None
    if any(character.isspace() for character in normalized):
        raise ValueError(f"{field_name} must not contain whitespace")
    return normalized


def _reason_token(value: str, *, field_name: str) -> str:
    normalized = _compact_token(value, field_name=field_name)
    if len(normalized) > 160:
        raise ValueError(f"{field_name} must be 160 characters or fewer")
    if not _REASON_RE.match(normalized):
        raise ValueError(f"{field_name} must be a normalized reason code")
    return normalized


class CommunicationSourceProductRecipient(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subject_id: str
    recipient_role: CommunicationRecipientRole = "learner"
    recipient_state: CommunicationRecipientState = "active"
    resolution_reason: str = Field(min_length=1, max_length=160)
    source_authority: str = Field(min_length=1, max_length=160)
    evidence_refs: dict[str, Any] = Field(default_factory=dict)
    source_snapshot: dict[str, Any] = Field(default_factory=dict)

    @field_validator("subject_id")
    @classmethod
    def _subject_uuid(cls, value: str) -> str:
        return str(UUID(str(value)))

    @field_validator("resolution_reason", "source_authority")
    @classmethod
    def _identifiers_are_compact(cls, value: str, info) -> str:  # noqa: ANN001
        return _compact_token(value, field_name=str(info.field_name))

    @field_validator("evidence_refs", "source_snapshot")
    @classmethod
    def _metadata_is_source_product_only(
        cls,
        value: dict[str, Any],
    ) -> dict[str, Any]:
        return _source_product_metadata_validator(value)


class CommunicationSourceProductRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(min_length=1, max_length=128)
    source_product_type: str = Field(min_length=1, max_length=80)
    source_product_id: str | None = Field(default=None, max_length=160)
    source_reference: dict[str, Any] = Field(default_factory=dict)
    intent_category: str = Field(min_length=1, max_length=160)
    intent_purpose: str = Field(min_length=1, max_length=400)
    priority_ref: str = Field(default="normal", min_length=1, max_length=80)
    policy_ref: str = Field(
        default="delivery_policy_ref.durable_availability",
        min_length=1,
        max_length=120,
    )
    template_family_ref: str | None = Field(default="notification_header", max_length=120)
    recipients: tuple[CommunicationSourceProductRecipient, ...]
    channel_policy_ref: str = Field(
        default="product_surface_policy",
        min_length=1,
        max_length=160,
    )
    routing_strategy: CommunicationChannelRoutingStrategy = "surface_first"
    allowed_channels: tuple[str, ...] = ("in_app",)
    blocked_channels: tuple[str, ...] = ()
    preferred_channels: tuple[str, ...] = ("in_app",)
    projection_surface_ref: CommunicationProjectionSurfaceRef = "in_app"
    projection_context_ref: str = Field(default="source_product", min_length=1, max_length=160)
    projection_reason: str = Field(default="source_product.projection", min_length=1, max_length=160)
    source_product_metadata: dict[str, Any] = Field(default_factory=dict)
    actor_subject_id: str | None = None

    @field_validator(
        "request_id",
        "source_product_type",
        "intent_category",
        "priority_ref",
        "policy_ref",
        "channel_policy_ref",
        "projection_context_ref",
    )
    @classmethod
    def _tokens_are_compact(cls, value: str, info) -> str:  # noqa: ANN001
        return _compact_token(value, field_name=str(info.field_name))

    @field_validator("source_product_id", "template_family_ref")
    @classmethod
    def _optional_tokens_are_compact(cls, value: str | None, info) -> str | None:  # noqa: ANN001
        return _optional_compact_token(value, field_name=str(info.field_name))

    @field_validator("intent_purpose")
    @classmethod
    def _purpose_must_have_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("intent_purpose must not be blank")
        return normalized

    @field_validator("projection_reason")
    @classmethod
    def _projection_reason_is_normalized(cls, value: str, info) -> str:  # noqa: ANN001
        return _reason_token(value, field_name=str(info.field_name))

    @field_validator("allowed_channels", "blocked_channels", "preferred_channels")
    @classmethod
    def _channels_are_compact(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        normalized: list[str] = []
        for item in value:
            channel = str(item).strip()
            if not channel:
                continue
            if any(character.isspace() for character in channel):
                raise ValueError("channel reference must not contain whitespace")
            normalized.append(channel)
        return tuple(sorted(dict.fromkeys(normalized)))

    @field_validator("actor_subject_id")
    @classmethod
    def _optional_actor_uuid(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return str(UUID(str(value)))

    @field_validator(
        "source_reference",
        "source_product_metadata",
    )
    @classmethod
    def _metadata_is_source_product_only(
        cls,
        value: dict[str, Any],
    ) -> dict[str, Any]:
        return _source_product_metadata_validator(value)

    @model_validator(mode="after")
    def _source_product_bridge_has_work(self) -> "CommunicationSourceProductRequest":
        if not self.recipients:
            raise ValueError("source product communication requires recipients")
        if not self.allowed_channels:
            raise ValueError("source product communication requires allowed channels")
        if set(self.allowed_channels) & set(self.blocked_channels):
            raise ValueError("source product communication channel conflict")
        if self.projection_surface_ref not in set(self.allowed_channels):
            raise ValueError("projection surface must be one of the allowed channels")
        return self


class CommunicationSourceProductProjectionSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    communication_projection_id: str
    communication_history_id: str
    communication_delivery_evidence_id: str
    communication_delivery_request_id: str
    communication_recipient_id: str
    subject_id: str
    channel_ref: str
    surface_ref: CommunicationProjectionSurfaceRef
    projection_context_ref: str


class CommunicationSourceProductSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    communication_intent_id: str
    recipient_resolution_id: str
    channel_routing_id: str
    communication_delivery_id: str
    communication_projection_ids: tuple[str, ...]
    recipient_count: int
    delivery_request_count: int
    evidence_count: int
    history_count: int
    projection_count: int
    projections: tuple[CommunicationSourceProductProjectionSummary, ...]


class CommunicationSourceProductResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    communication: CommunicationSourceProductSummary


class CommunicationSourceProductCapabilityClassification(BaseModel):
    model_config = ConfigDict(extra="forbid")

    authority_phase: str = "CP.14"
    authority_owner: str = "backend_source_product_communication_boundary"
    source_product_integration_boundary: bool = True
    source_products_retain_source_truth: bool = True
    canonical_communication_chain: bool = True
    communication_projection_consumption: bool = True
    product_surface_projection_only: bool = True
    duplicate_pipeline_prevention: bool = True
    accessibility_readiness_boundary: bool = True
    observability_readiness_boundary: bool = True
    production_readiness_boundary: bool = True
    communication_intent_truth: bool = False
    communication_campaign_truth: bool = False
    recipient_resolution_truth: bool = False
    channel_routing_truth: bool = False
    delivery_truth: bool = False
    evidence_truth: bool = False
    history_truth: bool = False
    retry_truth: bool = False
    recovery_truth: bool = False
    projection_truth: bool = False
    provider_truth: bool = False
    transport_send: bool = False
    marketplace: bool = False
    sittningar: bool = False
    frontend_authority: bool = False
