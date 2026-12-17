from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


CommunicationCampaignLifecycleStatus = Literal[
    "draft",
    "scheduled",
    "active",
    "paused",
    "completed",
    "cancelled",
    "expired",
    "superseded",
    "failed",
    "archived",
]

CommunicationCampaignScheduleKind = Literal[
    "unscheduled",
    "scheduled",
    "recurring",
    "sequenced",
]

CommunicationCampaignIntentMembershipStatus = Literal[
    "active",
    "cancelled",
    "completed",
    "superseded",
]

_FORBIDDEN_DOWNSTREAM_CAMPAIGN_KEYS = {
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


def _contains_forbidden_campaign_key(value: Any) -> str | None:
    if isinstance(value, dict):
        for key, nested in value.items():
            normalized = str(key).strip().lower()
            if normalized in _FORBIDDEN_DOWNSTREAM_CAMPAIGN_KEYS:
                return normalized
            found = _contains_forbidden_campaign_key(nested)
            if found is not None:
                return found
    if isinstance(value, list):
        for item in value:
            found = _contains_forbidden_campaign_key(item)
            if found is not None:
                return found
    return None


def _campaign_metadata_validator(value: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("campaign metadata must be an object")
    forbidden_key = _contains_forbidden_campaign_key(value)
    if forbidden_key is not None:
        raise ValueError(
            "communication campaign metadata must not contain downstream "
            f"{forbidden_key} truth"
        )
    return value


class CommunicationCampaignCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(min_length=1, max_length=128)
    source_product_type: str = Field(min_length=1, max_length=80)
    source_product_id: str | None = Field(default=None, max_length=160)
    source_reference: dict[str, Any] = Field(default_factory=dict)
    campaign_category: str = Field(min_length=1, max_length=160)
    objective: str = Field(min_length=1, max_length=600)
    priority_ref: str = Field(min_length=1, max_length=80)
    policy_ref: str = Field(min_length=1, max_length=120)
    schedule_kind: CommunicationCampaignScheduleKind = "unscheduled"
    schedule_anchor_at: datetime | None = None
    schedule_end_at: datetime | None = None
    cadence: dict[str, Any] = Field(default_factory=dict)
    recurrence: dict[str, Any] = Field(default_factory=dict)
    sequencing: dict[str, Any] = Field(default_factory=dict)
    success_criteria: dict[str, Any] = Field(default_factory=dict)
    reporting_refs: dict[str, Any] = Field(default_factory=dict)
    analytics_refs: dict[str, Any] = Field(default_factory=dict)
    audience_refs: dict[str, Any] = Field(default_factory=dict)
    campaign_metadata: dict[str, Any] = Field(default_factory=dict)
    created_by_subject_id: str | None = None

    @field_validator(
        "request_id",
        "source_product_type",
        "campaign_category",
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

    @field_validator("source_product_id")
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

    @field_validator("objective")
    @classmethod
    def _objective_must_have_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("objective must not be blank")
        return normalized

    @field_validator("created_by_subject_id")
    @classmethod
    def _optional_subject_uuid(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return str(UUID(str(value)))

    @field_validator(
        "source_reference",
        "cadence",
        "recurrence",
        "sequencing",
        "success_criteria",
        "reporting_refs",
        "analytics_refs",
        "audience_refs",
        "campaign_metadata",
    )
    @classmethod
    def _metadata_fields_are_campaign_only(
        cls,
        value: dict[str, Any],
    ) -> dict[str, Any]:
        return _campaign_metadata_validator(value)

    @model_validator(mode="after")
    def _scheduled_campaign_requires_anchor(self) -> "CommunicationCampaignCreateRequest":
        if self.schedule_kind != "unscheduled" and self.schedule_anchor_at is None:
            raise ValueError("scheduled campaign orchestration requires schedule_anchor_at")
        if (
            self.schedule_anchor_at is not None
            and self.schedule_end_at is not None
            and self.schedule_anchor_at >= self.schedule_end_at
        ):
            raise ValueError("campaign schedule_anchor_at must be before schedule_end_at")
        return self


class CommunicationCampaignLifecycleTransitionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(min_length=1, max_length=128)
    next_lifecycle_status: CommunicationCampaignLifecycleStatus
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


class CommunicationCampaignIntentLinkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(min_length=1, max_length=128)
    communication_intent_id: str
    orchestration_role: str = Field(min_length=1, max_length=80)
    sequence_position: int | None = Field(default=None, ge=1)
    sequence_key: str | None = Field(default=None, max_length=120)
    orchestration_metadata: dict[str, Any] = Field(default_factory=dict)
    actor_subject_id: str | None = None

    @field_validator("request_id", "orchestration_role")
    @classmethod
    def _compact_identifier(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("identifier must not be blank")
        if any(character.isspace() for character in normalized):
            raise ValueError("identifier must not contain whitespace")
        return normalized

    @field_validator("communication_intent_id", "actor_subject_id")
    @classmethod
    def _optional_or_required_uuid(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return str(UUID(str(value)))

    @field_validator("sequence_key")
    @classmethod
    def _optional_sequence_key(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            return None
        if any(character.isspace() for character in normalized):
            raise ValueError("sequence_key must not contain whitespace")
        return normalized

    @field_validator("orchestration_metadata")
    @classmethod
    def _orchestration_metadata_is_campaign_only(
        cls,
        value: dict[str, Any],
    ) -> dict[str, Any]:
        return _campaign_metadata_validator(value)


class CommunicationCampaignSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    communication_campaign_id: str
    source_product_type: str
    source_product_id: str | None = None
    source_reference: dict[str, Any]
    source_reference_fingerprint: str
    campaign_category: str
    objective: str
    priority_ref: str
    policy_ref: str
    schedule_kind: CommunicationCampaignScheduleKind
    schedule_anchor_at: datetime | None = None
    schedule_end_at: datetime | None = None
    cadence: dict[str, Any]
    recurrence: dict[str, Any]
    sequencing: dict[str, Any]
    success_criteria: dict[str, Any]
    reporting_refs: dict[str, Any]
    analytics_refs: dict[str, Any]
    audience_refs: dict[str, Any]
    campaign_metadata: dict[str, Any]
    progress_state: dict[str, Any]
    lifecycle_status: CommunicationCampaignLifecycleStatus
    governance_refs: dict[str, Any]
    request_id: str
    request_fingerprint: str
    created_by_subject_id: str | None = None
    updated_by_subject_id: str | None = None
    scheduled_at: datetime | None = None
    activated_at: datetime | None = None
    paused_at: datetime | None = None
    completed_at: datetime | None = None
    cancelled_at: datetime | None = None
    expired_at: datetime | None = None
    superseded_at: datetime | None = None
    failed_at: datetime | None = None
    archived_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class CommunicationCampaignIntentMembershipSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    campaign_intent_membership_id: str
    communication_campaign_id: str
    communication_intent_id: str
    membership_status: CommunicationCampaignIntentMembershipStatus
    orchestration_role: str
    sequence_position: int | None = None
    sequence_key: str | None = None
    orchestration_metadata: dict[str, Any]
    request_id: str
    request_fingerprint: str
    created_by_subject_id: str | None = None
    updated_by_subject_id: str | None = None
    created_at: datetime
    updated_at: datetime


class CommunicationCampaignResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    communication_campaign: CommunicationCampaignSummary


class CommunicationCampaignMutationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    communication_campaign: CommunicationCampaignSummary


class CommunicationCampaignIntentMembershipMutationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    membership: CommunicationCampaignIntentMembershipSummary


class CommunicationCampaignCapabilityClassification(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    capability_kind: str
    authority_owner: str
    authority_phase: str
    route_authority: bool = False
    delivery_authority: bool = False
    recipient_resolution_authority: bool = False
    provider_authority: bool = False
    frontend_authority: bool = False
