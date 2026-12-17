from __future__ import annotations

from datetime import datetime
import re
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


CommunicationRetryLifecycleState = Literal["scheduled"]
CommunicationRetryAuditEventType = Literal["retry_scheduled"]
CommunicationRecoveryLifecycleState = Literal["planned"]
CommunicationRecoveryActionState = Literal["planned"]
CommunicationRecoveryActionKind = Literal[
    "schedule_retry",
    "operator_review",
    "escalation_review",
]
CommunicationRecoveryAuditEventType = Literal["recovery_planned"]

_REASON_RE = re.compile(r"^[a-z0-9_.:-]+$")

_FORBIDDEN_CP12_METADATA_KEYS = {
    "analytics",
    "apns_token",
    "communication_projection",
    "dashboard",
    "delivery_mutation",
    "delivery_truth",
    "email_address",
    "evidence_mutation",
    "evidence_truth",
    "failure_classification",
    "fcm_token",
    "frontend_authority",
    "history_mutation",
    "history_rewrite",
    "projection",
    "provider_result",
    "provider_secret",
    "provider_truth",
    "raw_payload",
    "recipient_resolution",
    "routing_truth",
    "source_product_truth",
    "source_truth",
    "template",
    "transport_result",
    "transport_send",
}


def _contains_forbidden_cp12_key(value: Any) -> str | None:
    if isinstance(value, dict):
        for key, nested in value.items():
            normalized = str(key).strip().lower()
            if normalized in _FORBIDDEN_CP12_METADATA_KEYS:
                return normalized
            found = _contains_forbidden_cp12_key(nested)
            if found is not None:
                return found
    if isinstance(value, list):
        for item in value:
            found = _contains_forbidden_cp12_key(item)
            if found is not None:
                return found
    return None


def _cp12_metadata_validator(value: dict[str, Any], *, owner: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{owner} metadata must be an object")
    forbidden_key = _contains_forbidden_cp12_key(value)
    if forbidden_key is not None:
        raise ValueError(f"{owner} metadata must not contain {forbidden_key} truth")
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


class CommunicationRetryScheduleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(min_length=1, max_length=128)
    communication_intent_id: str
    communication_history_id: str
    retry_policy_ref: str = Field(default="bounded_retry", min_length=1, max_length=120)
    retry_reason: str = Field(default="objective_evidence_retry", min_length=1, max_length=160)
    scheduled_for: datetime | None = None
    retry_delay_seconds: int = Field(default=300, ge=0, le=86400)
    max_retry_attempts: int = Field(default=3, ge=1, le=20)
    retry_metadata: dict[str, Any] = Field(default_factory=dict)
    scheduled_by_subject_id: str | None = None

    @field_validator("request_id", "retry_policy_ref")
    @classmethod
    def _tokens_are_compact(cls, value: str, info) -> str:  # noqa: ANN001
        return _compact_token(value, field_name=str(info.field_name))

    @field_validator("retry_reason")
    @classmethod
    def _reason_is_normalized(cls, value: str, info) -> str:  # noqa: ANN001
        return _reason_token(value, field_name=str(info.field_name))

    @field_validator(
        "communication_intent_id",
        "communication_history_id",
        "scheduled_by_subject_id",
    )
    @classmethod
    def _optional_or_required_uuid(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return str(UUID(str(value)))

    @field_validator("retry_metadata")
    @classmethod
    def _metadata_is_retry_only(cls, value: dict[str, Any]) -> dict[str, Any]:
        return _cp12_metadata_validator(value, owner="communication retry")


class CommunicationRetrySummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    communication_retry_id: str
    communication_intent_id: str
    communication_campaign_id: str | None = None
    communication_delivery_id: str
    communication_delivery_request_id: str
    communication_delivery_evidence_id: str
    communication_history_id: str
    communication_recipient_id: str
    subject_id: str
    channel_ref: str
    retry_sequence: int
    intent_retry_sequence: int
    delivery_request_retry_attempt: int
    retry_lifecycle_state: CommunicationRetryLifecycleState
    retry_policy_ref: str
    retry_reason: str
    source_history_event_state: str
    source_evidence_state: str
    correlation_ref: str | None = None
    retry_scheduled_for: datetime
    retry_metadata: dict[str, Any]
    request_id: str
    request_fingerprint: str
    scheduled_by_subject_id: str | None = None
    scheduled_at: datetime
    created_at: datetime


class CommunicationRetryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    retry: CommunicationRetrySummary


class CommunicationRecoveryPlanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(min_length=1, max_length=128)
    communication_intent_id: str
    communication_history_id: str
    recovery_policy_ref: str = Field(default="bounded_recovery", min_length=1, max_length=120)
    recovery_reason: str = Field(default="objective_evidence_recovery", min_length=1, max_length=160)
    recovery_action_kind: CommunicationRecoveryActionKind = "operator_review"
    planned_for: datetime | None = None
    recovery_delay_seconds: int = Field(default=0, ge=0, le=86400)
    max_recovery_actions: int = Field(default=1, ge=1, le=10)
    recovery_metadata: dict[str, Any] = Field(default_factory=dict)
    planned_by_subject_id: str | None = None

    @field_validator("request_id", "recovery_policy_ref")
    @classmethod
    def _tokens_are_compact(cls, value: str, info) -> str:  # noqa: ANN001
        return _compact_token(value, field_name=str(info.field_name))

    @field_validator("recovery_reason")
    @classmethod
    def _reason_is_normalized(cls, value: str, info) -> str:  # noqa: ANN001
        return _reason_token(value, field_name=str(info.field_name))

    @field_validator(
        "communication_intent_id",
        "communication_history_id",
        "planned_by_subject_id",
    )
    @classmethod
    def _optional_or_required_uuid(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return str(UUID(str(value)))

    @field_validator("recovery_metadata")
    @classmethod
    def _metadata_is_recovery_only(cls, value: dict[str, Any]) -> dict[str, Any]:
        return _cp12_metadata_validator(value, owner="communication recovery")


class CommunicationRecoverySummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    communication_recovery_id: str
    communication_recovery_action_id: str
    communication_intent_id: str
    communication_campaign_id: str | None = None
    communication_delivery_id: str
    communication_delivery_request_id: str
    communication_delivery_evidence_id: str
    communication_history_id: str
    communication_recipient_id: str
    subject_id: str
    channel_ref: str
    recovery_sequence: int
    intent_recovery_sequence: int
    recovery_lifecycle_state: CommunicationRecoveryLifecycleState
    recovery_policy_ref: str
    recovery_reason: str
    recovery_action_kind: CommunicationRecoveryActionKind
    recovery_action_state: CommunicationRecoveryActionState
    escalation_eligible: bool
    source_history_event_state: str
    source_evidence_state: str
    correlation_ref: str | None = None
    planned_for: datetime
    recovery_metadata: dict[str, Any]
    request_id: str
    request_fingerprint: str
    planned_by_subject_id: str | None = None
    planned_at: datetime
    created_at: datetime


class CommunicationRecoveryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recovery: CommunicationRecoverySummary


class CommunicationRetryRecoveryCapabilityClassification(BaseModel):
    model_config = ConfigDict(extra="forbid")

    authority_phase: str = "CP.12"
    authority_owner: str = "backend_communication_retry_recovery_authority"
    canonical_retry_engine: bool = True
    canonical_recovery_engine: bool = True
    retry_authority: bool = True
    recovery_authority: bool = True
    retry_identity: bool = True
    recovery_identity: bool = True
    retry_lifecycle: bool = True
    recovery_lifecycle: bool = True
    retry_policies: bool = True
    recovery_policies: bool = True
    retry_eligibility: bool = True
    recovery_eligibility: bool = True
    retry_scheduling: bool = True
    retry_sequencing: bool = True
    retry_limits: bool = True
    recovery_orchestration: bool = True
    recovery_actions: bool = True
    escalation_eligibility: bool = True
    history_input: bool = True
    delivery_evidence_input: bool = True
    history_mutation: bool = False
    evidence_mutation: bool = False
    evidence_interpretation: bool = False
    failure_classification: bool = False
    communication_intent_truth: bool = False
    recipient_resolution: bool = False
    channel_routing: bool = False
    delivery_truth: bool = False
    provider_truth: bool = False
    templates: bool = False
    transport_send: bool = False
    projection: bool = False
    analytics: bool = False
    dashboard: bool = False
    frontend_authority: bool = False
