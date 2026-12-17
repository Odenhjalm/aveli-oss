from __future__ import annotations

from datetime import datetime
import re
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


CommunicationProjectionSurfaceRef = Literal[
    "home",
    "celestial_timeline",
    "teacher_classroom",
    "learner_classroom",
    "push",
    "email",
    "in_app",
    "marketplace",
    "bookings_sittningar",
    "community",
]
CommunicationProjectionLifecycleState = Literal[
    "fresh",
    "stale",
    "hidden",
    "unavailable",
    "invalid",
]
CommunicationProjectionVisibilityState = Literal[
    "visible",
    "hidden",
    "unavailable",
]
CommunicationProjectionPresentationState = Literal[
    "informational",
    "actionable",
    "waiting",
    "terminal",
]
CommunicationProjectionAuditEventType = Literal["projection_created"]

_REASON_RE = re.compile(r"^[a-z0-9_.:-]+$")

_FORBIDDEN_PROJECTION_METADATA_KEYS = {
    "analytics",
    "apns_token",
    "campaign_truth",
    "channel_routing",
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
    "source_product_mutation",
    "source_product_truth",
    "source_truth",
    "template_rendering",
    "template_truth",
    "transport_result",
    "transport_send",
}


def _contains_forbidden_projection_key(value: Any) -> str | None:
    if isinstance(value, dict):
        for key, nested in value.items():
            normalized = str(key).strip().lower()
            if normalized in _FORBIDDEN_PROJECTION_METADATA_KEYS:
                return normalized
            found = _contains_forbidden_projection_key(nested)
            if found is not None:
                return found
    if isinstance(value, list):
        for item in value:
            found = _contains_forbidden_projection_key(item)
            if found is not None:
                return found
    return None


def _projection_metadata_validator(value: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("communication projection metadata must be an object")
    forbidden_key = _contains_forbidden_projection_key(value)
    if forbidden_key is not None:
        raise ValueError(
            "communication projection metadata must not contain "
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


def _reason_token(value: str, *, field_name: str) -> str:
    normalized = _compact_token(value, field_name=field_name)
    if len(normalized) > 160:
        raise ValueError(f"{field_name} must be 160 characters or fewer")
    if not _REASON_RE.match(normalized):
        raise ValueError(f"{field_name} must be a normalized reason code")
    return normalized


class CommunicationProjectionCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(min_length=1, max_length=128)
    communication_intent_id: str
    communication_history_id: str
    surface_ref: CommunicationProjectionSurfaceRef
    projection_context_ref: str = Field(default="default", min_length=1, max_length=160)
    projection_lifecycle_state: CommunicationProjectionLifecycleState = "fresh"
    visibility_state: CommunicationProjectionVisibilityState = "visible"
    presentation_state: CommunicationProjectionPresentationState = "informational"
    projection_reason: str = Field(default="communication_projection", min_length=1, max_length=160)
    projection_metadata: dict[str, Any] = Field(default_factory=dict)
    projected_by_subject_id: str | None = None

    @field_validator("request_id", "projection_context_ref")
    @classmethod
    def _tokens_are_compact(cls, value: str, info) -> str:  # noqa: ANN001
        return _compact_token(value, field_name=str(info.field_name))

    @field_validator("projection_reason")
    @classmethod
    def _reason_is_normalized(cls, value: str, info) -> str:  # noqa: ANN001
        return _reason_token(value, field_name=str(info.field_name))

    @field_validator(
        "communication_intent_id",
        "communication_history_id",
        "projected_by_subject_id",
    )
    @classmethod
    def _optional_or_required_uuid(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return str(UUID(str(value)))

    @field_validator("projection_metadata")
    @classmethod
    def _metadata_is_projection_only(cls, value: dict[str, Any]) -> dict[str, Any]:
        return _projection_metadata_validator(value)


class CommunicationProjectionSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    communication_projection_id: str
    communication_intent_id: str
    communication_campaign_id: str | None = None
    communication_delivery_id: str
    communication_delivery_request_id: str
    communication_delivery_evidence_id: str
    communication_history_id: str
    communication_retry_id: str | None = None
    communication_recovery_id: str | None = None
    communication_recovery_action_id: str | None = None
    communication_recipient_id: str
    subject_id: str
    channel_ref: str
    surface_ref: CommunicationProjectionSurfaceRef
    projection_context_ref: str
    projection_sequence: int
    intent_projection_sequence: int
    surface_projection_sequence: int
    projection_lifecycle_state: CommunicationProjectionLifecycleState
    visibility_state: CommunicationProjectionVisibilityState
    presentation_state: CommunicationProjectionPresentationState
    projection_reason: str
    source_history_event_state: str
    source_evidence_state: str
    retry_lifecycle_state: str | None = None
    recovery_lifecycle_state: str | None = None
    recovery_action_state: str | None = None
    correlation_ref: str | None = None
    projection_metadata: dict[str, Any]
    request_id: str
    request_fingerprint: str
    projected_by_subject_id: str | None = None
    projected_at: datetime
    created_at: datetime


class CommunicationProjectionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    projection: CommunicationProjectionSummary


class CommunicationProjectionListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    projections: tuple[CommunicationProjectionSummary, ...]


class CommunicationProjectionCapabilityClassification(BaseModel):
    model_config = ConfigDict(extra="forbid")

    authority_phase: str = "CP.13"
    authority_owner: str = "backend_communication_projection_authority"
    canonical_communication_projection: bool = True
    communication_projection_authority: bool = True
    projection_identity: bool = True
    projection_composition: bool = True
    projection_visibility: bool = True
    projection_presentation_state: bool = True
    projection_lifecycle: bool = True
    projection_audit: bool = True
    surface_safe_representation: bool = True
    product_surface_consumption_boundary: bool = True
    duplicate_projection_prevention: bool = True
    history_input: bool = True
    retry_recovery_input: bool = True
    communication_intent_truth: bool = False
    communication_campaign_truth: bool = False
    recipient_resolution: bool = False
    channel_routing: bool = False
    delivery_truth: bool = False
    delivery_evidence_truth: bool = False
    history_truth: bool = False
    retry_truth: bool = False
    recovery_truth: bool = False
    provider_truth: bool = False
    templates: bool = False
    transport_send: bool = False
    analytics: bool = False
    dashboard: bool = False
    source_product_truth: bool = False
    frontend_authority: bool = False
