from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


RecipientResolutionSourceKind = Literal[
    "explicit_users",
    "teacher_selected_users",
    "gathering_audience",
    "audience_resolution_output",
    "membership_cohort",
    "course_enrollment",
    "course_family",
    "classroom",
    "future_marketplace_audience",
    "future_community_audience",
    "ai_generated_group",
]

RecipientResolutionStatus = Literal[
    "current",
    "blocked",
    "failed",
    "stale",
    "superseded",
]

CommunicationRecipientState = Literal[
    "active",
    "excluded",
    "cancelled",
    "replaced",
]

CommunicationRecipientRole = Literal[
    "learner",
    "teacher",
    "member",
    "buyer",
    "operator",
    "user",
    "system",
]

RecipientResolutionEventType = Literal[
    "resolution_completed",
    "resolution_blocked",
    "resolution_failed",
]

_FORBIDDEN_DOWNSTREAM_RESOLUTION_KEYS = {
    "apns_token",
    "channel",
    "channel_route",
    "channel_routing",
    "channels",
    "delivery",
    "delivery_evidence",
    "delivery_evidence_id",
    "delivery_id",
    "email_address",
    "fcm_token",
    "history",
    "provider",
    "provider_id",
    "push_token",
    "recovery",
    "routing",
}


def _contains_forbidden_resolution_key(value: Any) -> str | None:
    if isinstance(value, dict):
        for key, nested in value.items():
            normalized = str(key).strip().lower()
            if normalized in _FORBIDDEN_DOWNSTREAM_RESOLUTION_KEYS:
                return normalized
            found = _contains_forbidden_resolution_key(nested)
            if found is not None:
                return found
    if isinstance(value, list):
        for item in value:
            found = _contains_forbidden_resolution_key(item)
            if found is not None:
                return found
    return None


def _resolution_metadata_validator(value: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("recipient resolution metadata must be an object")
    forbidden_key = _contains_forbidden_resolution_key(value)
    if forbidden_key is not None:
        raise ValueError(
            "recipient resolution metadata must not contain downstream "
            f"{forbidden_key} truth"
        )
    return value


class RecipientResolutionInputRecipient(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subject_id: str
    recipient_role: CommunicationRecipientRole = "learner"
    recipient_state: CommunicationRecipientState = "active"
    resolution_reason: str = Field(min_length=1, max_length=160)
    exclusion_reason: str | None = Field(default=None, max_length=160)
    source_authority: str = Field(min_length=1, max_length=160)
    evidence_refs: dict[str, Any] = Field(default_factory=dict)
    source_snapshot: dict[str, Any] = Field(default_factory=dict)

    @field_validator("subject_id")
    @classmethod
    def _subject_uuid(cls, value: str) -> str:
        return str(UUID(str(value)))

    @field_validator("resolution_reason", "source_authority")
    @classmethod
    def _compact_identifier(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("identifier must not be blank")
        if any(character.isspace() for character in normalized):
            raise ValueError("identifier must not contain whitespace")
        return normalized

    @field_validator("exclusion_reason")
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

    @field_validator("evidence_refs", "source_snapshot")
    @classmethod
    def _metadata_is_resolution_only(cls, value: dict[str, Any]) -> dict[str, Any]:
        return _resolution_metadata_validator(value)


class RecipientResolutionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(min_length=1, max_length=128)
    communication_intent_id: str
    communication_campaign_id: str | None = None
    source_kind: RecipientResolutionSourceKind
    source_refs: dict[str, Any] = Field(default_factory=dict)
    explicit_recipients: tuple[RecipientResolutionInputRecipient, ...] = Field(
        default_factory=tuple
    )
    resolved_by_subject_id: str | None = None
    resolution_metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("request_id")
    @classmethod
    def _request_id_must_be_compact(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("request_id must not be blank")
        if any(character.isspace() for character in normalized):
            raise ValueError("request_id must not contain whitespace")
        return normalized

    @field_validator(
        "communication_intent_id",
        "communication_campaign_id",
        "resolved_by_subject_id",
    )
    @classmethod
    def _optional_or_required_uuid(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return str(UUID(str(value)))

    @field_validator("source_refs", "resolution_metadata")
    @classmethod
    def _metadata_is_resolution_only(cls, value: dict[str, Any]) -> dict[str, Any]:
        return _resolution_metadata_validator(value)


class CommunicationRecipientSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    communication_recipient_id: str
    recipient_resolution_id: str
    communication_intent_id: str
    subject_id: str
    recipient_role: CommunicationRecipientRole
    recipient_state: CommunicationRecipientState
    resolution_reason: str
    exclusion_reason: str | None = None
    source_authority: str
    evidence_refs: dict[str, Any]
    source_snapshot: dict[str, Any]
    created_at: datetime
    updated_at: datetime


class RecipientResolutionSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recipient_resolution_id: str
    communication_intent_id: str
    communication_campaign_id: str | None = None
    source_kind: RecipientResolutionSourceKind
    source_refs: dict[str, Any]
    source_fingerprint: str
    resolution_status: RecipientResolutionStatus
    recipient_count: int
    excluded_recipient_count: int
    request_id: str
    request_fingerprint: str
    resolution_metadata: dict[str, Any]
    failure_code: str | None = None
    failure_detail: str | None = None
    resolved_by_subject_id: str | None = None
    resolved_at: datetime
    stale_at: datetime | None = None
    failed_at: datetime | None = None
    superseded_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    recipients: tuple[CommunicationRecipientSummary, ...] = ()


class RecipientResolutionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recipient_resolution: RecipientResolutionSummary


class RecipientResolutionMutationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recipient_resolution: RecipientResolutionSummary


class RecipientResolutionCapabilityClassification(BaseModel):
    model_config = ConfigDict(extra="forbid")

    authority_phase: str = "CP.5"
    authority_owner: str = "backend_recipient_resolution_authority"
    canonical_recipient_resolution_engine: bool = True
    resolved_recipients_output: bool = True
    communication_intent_truth: bool = False
    communication_campaign_orchestration: bool = False
    channel_routing: bool = False
    delivery: bool = False
    delivery_evidence: bool = False
    history: bool = False
    recovery: bool = False
    provider_authority: bool = False
    frontend_authority: bool = False
