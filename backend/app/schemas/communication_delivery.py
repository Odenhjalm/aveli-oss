from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


CommunicationDeliveryStatus = Literal[
    "pending",
    "ready_for_provider",
    "deferred",
    "blocked",
    "cancelled",
    "failed",
    "completed",
    "superseded",
]

CommunicationDeliveryStrategy = Literal[
    "route_decision_orchestration",
    "scheduled_orchestration",
    "campaign_orchestration",
    "future_provider_ready",
]

CommunicationDeliveryRequestState = Literal[
    "ready_for_provider",
    "deferred",
    "blocked",
    "cancelled",
    "failed",
    "completed",
    "superseded",
]

CommunicationDeliveryEventType = Literal[
    "delivery_orchestrated",
    "delivery_deferred",
    "delivery_blocked",
    "delivery_cancelled",
    "delivery_failed",
    "delivery_completed",
    "delivery_superseded",
]

_FORBIDDEN_DOWNSTREAM_DELIVERY_KEYS = {
    "apns",
    "apns_token",
    "delivery_evidence",
    "delivery_evidence_id",
    "email_address",
    "email_payload",
    "fcm",
    "fcm_token",
    "history",
    "provider",
    "provider_id",
    "push_payload",
    "push_token",
    "recovery",
    "rendered_payload",
    "resend",
    "retry",
    "smtp",
    "template",
    "transport",
}


def _contains_forbidden_delivery_key(value: Any) -> str | None:
    if isinstance(value, dict):
        for key, nested in value.items():
            normalized = str(key).strip().lower()
            if normalized in _FORBIDDEN_DOWNSTREAM_DELIVERY_KEYS:
                return normalized
            found = _contains_forbidden_delivery_key(nested)
            if found is not None:
                return found
    if isinstance(value, list):
        for item in value:
            found = _contains_forbidden_delivery_key(item)
            if found is not None:
                return found
    return None


def _delivery_metadata_validator(value: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("communication delivery metadata must be an object")
    forbidden_key = _contains_forbidden_delivery_key(value)
    if forbidden_key is not None:
        raise ValueError(
            "communication delivery metadata must not contain downstream "
            f"{forbidden_key} truth"
        )
    return value


class CommunicationDeliveryOrchestrationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(min_length=1, max_length=128)
    communication_intent_id: str
    communication_campaign_id: str | None = None
    recipient_resolution_id: str | None = None
    channel_routing_id: str | None = None
    communication_schedule_id: str | None = None
    delivery_strategy: CommunicationDeliveryStrategy = "route_decision_orchestration"
    orchestration_metadata: dict[str, Any] = Field(default_factory=dict)
    orchestrated_by_subject_id: str | None = None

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
        "channel_routing_id",
        "communication_schedule_id",
        "orchestrated_by_subject_id",
    )
    @classmethod
    def _optional_or_required_uuid(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return str(UUID(str(value)))

    @field_validator("orchestration_metadata")
    @classmethod
    def _metadata_is_delivery_only(cls, value: dict[str, Any]) -> dict[str, Any]:
        return _delivery_metadata_validator(value)


class CommunicationDeliveryRequestSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    communication_delivery_request_id: str
    communication_delivery_id: str
    communication_intent_id: str
    channel_routing_id: str
    communication_route_decision_id: str
    communication_recipient_id: str
    subject_id: str
    communication_preference_id: str | None = None
    communication_schedule_id: str | None = None
    channel_ref: str
    delivery_request_state: CommunicationDeliveryRequestState
    orchestration_reason: str
    orchestration_rank: int
    priority_rank: int
    delivery_orchestration_context: dict[str, Any]
    created_at: datetime
    updated_at: datetime


class CommunicationDeliverySummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    communication_delivery_id: str
    communication_intent_id: str
    communication_campaign_id: str | None = None
    recipient_resolution_id: str
    channel_routing_id: str
    communication_schedule_id: str | None = None
    delivery_status: CommunicationDeliveryStatus
    delivery_strategy: CommunicationDeliveryStrategy
    selected_request_count: int
    deferred_request_count: int
    blocked_request_count: int
    request_id: str
    request_fingerprint: str
    orchestration_metadata: dict[str, Any]
    failure_code: str | None = None
    failure_detail: str | None = None
    orchestrated_by_subject_id: str | None = None
    orchestrated_at: datetime
    ready_at: datetime | None = None
    deferred_at: datetime | None = None
    blocked_at: datetime | None = None
    cancelled_at: datetime | None = None
    failed_at: datetime | None = None
    completed_at: datetime | None = None
    superseded_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    requests: tuple[CommunicationDeliveryRequestSummary, ...] = ()


class CommunicationDeliveryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    delivery: CommunicationDeliverySummary


class CommunicationDeliveryMutationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    delivery: CommunicationDeliverySummary


class CommunicationDeliveryCapabilityClassification(BaseModel):
    model_config = ConfigDict(extra="forbid")

    authority_phase: str = "CP.8"
    authority_owner: str = "backend_delivery_authority"
    canonical_communication_delivery_engine: bool = True
    delivery_orchestration_output: bool = True
    communication_intent_truth: bool = False
    communication_campaign_truth: bool = False
    recipient_resolution: bool = False
    channel_routing: bool = False
    preferences: bool = False
    scheduling: bool = False
    delivery_evidence: bool = False
    history: bool = False
    recovery: bool = False
    provider_authority: bool = False
    transport_authority: bool = False
    rendering_authority: bool = False
    frontend_authority: bool = False
