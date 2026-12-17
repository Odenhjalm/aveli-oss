from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


CommunicationIntentLifecycleStatus = Literal[
    "created",
    "active",
    "cancelled",
    "completed",
    "superseded",
    "expired",
    "failed",
]

_FORBIDDEN_DOWNSTREAM_REFERENCE_KEYS = {
    "apns_token",
    "audience_resolution",
    "channel",
    "channel_routing",
    "channels",
    "delivery",
    "delivery_evidence",
    "delivery_id",
    "email_address",
    "eligible_learner_ids",
    "evidence",
    "fcm_token",
    "history",
    "provider",
    "provider_id",
    "push_token",
    "recipient",
    "recipient_ids",
    "recipient_resolution",
    "recipients",
    "recovery",
    "routing",
}


def _contains_forbidden_downstream_key(value: Any) -> str | None:
    if isinstance(value, dict):
        for key, nested in value.items():
            normalized = str(key).strip().lower()
            if normalized in _FORBIDDEN_DOWNSTREAM_REFERENCE_KEYS:
                return normalized
            found = _contains_forbidden_downstream_key(nested)
            if found is not None:
                return found
    if isinstance(value, list):
        for item in value:
            found = _contains_forbidden_downstream_key(item)
            if found is not None:
                return found
    return None


class CommunicationIntentCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(min_length=1, max_length=128)
    source_product_type: str = Field(min_length=1, max_length=80)
    source_product_id: str | None = Field(default=None, max_length=160)
    source_reference: dict[str, Any] = Field(default_factory=dict)
    intent_category: str = Field(min_length=1, max_length=160)
    intent_purpose: str = Field(min_length=1, max_length=400)
    priority_ref: str = Field(min_length=1, max_length=80)
    policy_ref: str = Field(min_length=1, max_length=120)
    template_family_ref: str | None = Field(default=None, max_length=120)
    created_by_subject_id: str | None = None

    @field_validator(
        "request_id",
        "source_product_type",
        "intent_category",
        "priority_ref",
        "policy_ref",
    )
    @classmethod
    def _compact_identifier(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("identifier must not be blank")
        if any(character.isspace() for character in normalized):
            raise ValueError("identifier must not contain whitespace")
        return normalized

    @field_validator("source_product_id", "template_family_ref")
    @classmethod
    def _optional_compact_identifier(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            return None
        if any(character.isspace() for character in normalized):
            raise ValueError("identifier must not contain whitespace")
        return normalized

    @field_validator("intent_purpose")
    @classmethod
    def _purpose_must_have_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("intent purpose must not be blank")
        return normalized

    @field_validator("created_by_subject_id")
    @classmethod
    def _optional_subject_uuid(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return str(UUID(str(value)))

    @field_validator("source_reference")
    @classmethod
    def _source_reference_is_intent_only(
        cls,
        value: dict[str, Any],
    ) -> dict[str, Any]:
        if not isinstance(value, dict):
            raise ValueError("source_reference must be an object")
        forbidden_key = _contains_forbidden_downstream_key(value)
        if forbidden_key is not None:
            raise ValueError(
                "communication intent source_reference must not contain "
                f"downstream {forbidden_key} truth"
            )
        return value


class CommunicationIntentLifecycleTransitionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(min_length=1, max_length=128)
    next_lifecycle_status: CommunicationIntentLifecycleStatus
    reason_code: str | None = Field(default=None, max_length=128)
    actor_subject_id: str | None = None

    @field_validator("request_id")
    @classmethod
    def _request_id_must_be_compact(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("request_id must not be blank")
        if any(character.isspace() for character in normalized):
            raise ValueError("request_id must not contain whitespace")
        return normalized

    @field_validator("reason_code")
    @classmethod
    def _optional_reason_code(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            return None
        if any(character.isspace() for character in normalized):
            raise ValueError("reason_code must not contain whitespace")
        return normalized

    @field_validator("actor_subject_id")
    @classmethod
    def _optional_actor_uuid(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return str(UUID(str(value)))


class CommunicationIntentSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    communication_intent_id: str
    source_product_type: str
    source_product_id: str | None = None
    source_reference: dict[str, Any]
    source_reference_fingerprint: str
    intent_category: str
    intent_purpose: str
    priority_ref: str
    policy_ref: str
    template_family_ref: str | None = None
    lifecycle_status: CommunicationIntentLifecycleStatus
    governance_refs: dict[str, Any]
    request_id: str
    request_fingerprint: str
    created_by_subject_id: str | None = None
    updated_by_subject_id: str | None = None
    cancelled_at: datetime | None = None
    completed_at: datetime | None = None
    superseded_at: datetime | None = None
    expired_at: datetime | None = None
    failed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class CommunicationIntentResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    communication_intent: CommunicationIntentSummary


class CommunicationIntentMutationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    communication_intent: CommunicationIntentSummary


class CommunicationIntentCapabilityClassification(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    capability_kind: str
    authority_owner: str
    authority_phase: str
    route_authority: bool = False
    delivery_authority: bool = False
    provider_authority: bool = False
    frontend_authority: bool = False
