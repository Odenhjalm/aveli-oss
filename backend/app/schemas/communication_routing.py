from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


CommunicationChannelRoutingStatus = Literal[
    "current",
    "blocked",
    "failed",
    "stale",
    "superseded",
]

CommunicationChannelRoutingStrategy = Literal[
    "preference_aware",
    "policy_required",
    "surface_first",
    "durable_first",
    "attention_first",
    "future_escalation_ready",
]

CommunicationRouteDecisionState = Literal[
    "selected",
    "skipped",
    "delayed",
    "suppressed",
    "replaced",
    "escalated",
    "expired",
]

CommunicationRouteEligibilityState = Literal[
    "eligible",
    "ineligible",
    "delayed",
    "suppressed",
    "expired",
]

CommunicationRoutePreferenceState = Literal[
    "allowed",
    "disabled",
    "preferred",
    "neutral",
    "policy_required",
    "policy_blocked",
]

CommunicationChannelRoutingEventType = Literal[
    "routing_completed",
    "routing_blocked",
    "routing_failed",
    "routing_superseded",
]

_FORBIDDEN_DOWNSTREAM_ROUTING_KEYS = {
    "apns_token",
    "delivery",
    "delivery_attempt",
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
    "rendered_payload",
    "retry",
    "template",
    "transport",
}


def _contains_forbidden_routing_key(value: Any) -> str | None:
    if isinstance(value, dict):
        for key, nested in value.items():
            normalized = str(key).strip().lower()
            if normalized in _FORBIDDEN_DOWNSTREAM_ROUTING_KEYS:
                return normalized
            found = _contains_forbidden_routing_key(nested)
            if found is not None:
                return found
    if isinstance(value, list):
        for item in value:
            found = _contains_forbidden_routing_key(item)
            if found is not None:
                return found
    return None


def _routing_metadata_validator(value: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("communication routing metadata must be an object")
    forbidden_key = _contains_forbidden_routing_key(value)
    if forbidden_key is not None:
        raise ValueError(
            "communication routing metadata must not contain downstream "
            f"{forbidden_key} truth"
        )
    return value


class CommunicationChannelRoutingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(min_length=1, max_length=128)
    communication_intent_id: str
    communication_campaign_id: str | None = None
    recipient_resolution_id: str | None = None
    communication_schedule_id: str | None = None
    channel_policy_ref: str = Field(default="legacy_notification_policy", max_length=160)
    routing_strategy: CommunicationChannelRoutingStrategy = "preference_aware"
    allowed_channels: tuple[str, ...] = ()
    blocked_channels: tuple[str, ...] = ()
    preferred_channels: tuple[str, ...] = ()
    routing_metadata: dict[str, Any] = Field(default_factory=dict)
    routed_by_subject_id: str | None = None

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
        "recipient_resolution_id",
        "communication_schedule_id",
        "routed_by_subject_id",
    )
    @classmethod
    def _optional_or_required_uuid(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return str(UUID(str(value)))

    @field_validator("channel_policy_ref")
    @classmethod
    def _policy_ref_is_compact(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("channel_policy_ref must not be blank")
        if any(character.isspace() for character in normalized):
            raise ValueError("channel_policy_ref must not contain whitespace")
        return normalized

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

    @field_validator("routing_metadata")
    @classmethod
    def _metadata_is_routing_only(cls, value: dict[str, Any]) -> dict[str, Any]:
        return _routing_metadata_validator(value)

    @model_validator(mode="after")
    def _channel_sets_do_not_conflict(self) -> "CommunicationChannelRoutingRequest":
        blocked = set(self.blocked_channels)
        if set(self.allowed_channels) & blocked:
            raise ValueError("allowed_channels and blocked_channels must not overlap")
        if set(self.preferred_channels) & blocked:
            raise ValueError("preferred_channels and blocked_channels must not overlap")
        return self


class CommunicationRouteDecisionSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    communication_route_decision_id: str
    channel_routing_id: str
    communication_intent_id: str
    communication_recipient_id: str
    subject_id: str
    communication_preference_id: str | None = None
    communication_schedule_id: str | None = None
    channel_ref: str
    decision_state: CommunicationRouteDecisionState
    eligibility_state: CommunicationRouteEligibilityState
    preference_state: CommunicationRoutePreferenceState
    decision_reason: str
    fallback_rank: int
    priority_rank: int
    eligible_for_delivery: bool
    routing_evidence: dict[str, Any]
    created_at: datetime
    updated_at: datetime


class CommunicationChannelRoutingSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    channel_routing_id: str
    communication_intent_id: str
    communication_campaign_id: str | None = None
    recipient_resolution_id: str
    communication_schedule_id: str | None = None
    routing_status: CommunicationChannelRoutingStatus
    channel_policy_ref: str
    routing_strategy: CommunicationChannelRoutingStrategy
    allowed_channel_count: int
    blocked_channel_count: int
    selected_decision_count: int
    request_id: str
    request_fingerprint: str
    routing_metadata: dict[str, Any]
    failure_code: str | None = None
    failure_detail: str | None = None
    routed_by_subject_id: str | None = None
    routed_at: datetime
    stale_at: datetime | None = None
    failed_at: datetime | None = None
    superseded_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    decisions: tuple[CommunicationRouteDecisionSummary, ...] = ()


class CommunicationChannelRoutingResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    routing: CommunicationChannelRoutingSummary


class CommunicationChannelRoutingMutationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    routing: CommunicationChannelRoutingSummary


class CommunicationChannelRoutingCapabilityClassification(BaseModel):
    model_config = ConfigDict(extra="forbid")

    authority_phase: str = "CP.7"
    authority_owner: str = "backend_channel_routing_authority"
    canonical_channel_routing_foundation: bool = True
    routing_decisions_output: bool = True
    communication_intent_truth: bool = False
    communication_campaign_truth: bool = False
    recipient_resolution: bool = False
    preferences: bool = False
    scheduling: bool = False
    delivery: bool = False
    delivery_evidence: bool = False
    history: bool = False
    recovery: bool = False
    provider_authority: bool = False
    frontend_authority: bool = False
