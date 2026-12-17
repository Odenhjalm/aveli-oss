from __future__ import annotations

from datetime import datetime
import re
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


CommunicationHistoryEventType = Literal["delivery_evidence_recorded"]
CommunicationHistoryLifecycleState = Literal["recorded"]
CommunicationHistoryAuditEventType = Literal["history_recorded"]

_REASON_RE = re.compile(r"^[a-z0-9_.:-]+$")

_FORBIDDEN_HISTORY_METADATA_KEYS = {
    "analytics",
    "apns_token",
    "communication_projection",
    "dashboard",
    "delivery_evidence",
    "delivery_evidence_id",
    "delivery_truth",
    "email_address",
    "failure",
    "failure_classification",
    "fcm_token",
    "frontend_authority",
    "projection",
    "provider_response",
    "provider_result",
    "provider_secret",
    "provider_truth",
    "raw_payload",
    "recovery",
    "recovery_action",
    "retry",
    "retry_attempt",
    "source_product_truth",
    "source_truth",
    "template",
    "transport_result",
    "transport_send",
}


def _contains_forbidden_history_key(value: Any) -> str | None:
    if isinstance(value, dict):
        for key, nested in value.items():
            normalized = str(key).strip().lower()
            if normalized in _FORBIDDEN_HISTORY_METADATA_KEYS:
                return normalized
            found = _contains_forbidden_history_key(nested)
            if found is not None:
                return found
    if isinstance(value, list):
        for item in value:
            found = _contains_forbidden_history_key(item)
            if found is not None:
                return found
    return None


def _history_metadata_validator(value: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("communication history metadata must be an object")
    forbidden_key = _contains_forbidden_history_key(value)
    if forbidden_key is not None:
        raise ValueError(
            "communication history metadata must not contain "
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


class CommunicationHistoryRecordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(min_length=1, max_length=128)
    communication_intent_id: str
    communication_delivery_evidence_id: str
    history_metadata: dict[str, Any] = Field(default_factory=dict)
    recorded_by_subject_id: str | None = None

    @field_validator("request_id")
    @classmethod
    def _request_id_is_compact(cls, value: str) -> str:
        return _compact_token(value, field_name="request_id")

    @field_validator(
        "communication_intent_id",
        "communication_delivery_evidence_id",
        "recorded_by_subject_id",
    )
    @classmethod
    def _optional_or_required_uuid(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return str(UUID(str(value)))

    @field_validator("history_metadata")
    @classmethod
    def _metadata_is_history_only(cls, value: dict[str, Any]) -> dict[str, Any]:
        return _history_metadata_validator(value)


class CommunicationHistorySummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    communication_history_id: str
    communication_intent_id: str
    communication_campaign_id: str | None = None
    communication_delivery_id: str
    communication_delivery_request_id: str
    communication_delivery_evidence_id: str
    communication_recipient_id: str
    subject_id: str
    channel_ref: str
    history_sequence: int
    intent_history_sequence: int
    history_lifecycle_state: CommunicationHistoryLifecycleState
    history_event_type: CommunicationHistoryEventType
    history_event_state: str
    history_event_reason: str
    correlation_ref: str | None = None
    history_occurred_at: datetime
    history_metadata: dict[str, Any]
    request_id: str
    request_fingerprint: str
    recorded_by_subject_id: str | None = None
    recorded_at: datetime
    created_at: datetime


class CommunicationHistoryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    history: CommunicationHistorySummary


class CommunicationHistoryListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    history: tuple[CommunicationHistorySummary, ...]


class CommunicationHistoryCapabilityClassification(BaseModel):
    model_config = ConfigDict(extra="forbid")

    authority_phase: str = "CP.11"
    authority_owner: str = "backend_communication_history_authority"
    canonical_communication_history_engine: bool = True
    communication_history_authority: bool = True
    history_identity: bool = True
    history_lifecycle: bool = True
    history_audit: bool = True
    immutable_history: bool = True
    canonical_chronology: bool = True
    historical_sequence: bool = True
    historical_correlation: bool = True
    historical_timestamps: bool = True
    duplicate_history_prevention: bool = True
    delivery_evidence_input: bool = True
    communication_intent_truth: bool = False
    recipient_resolution: bool = False
    delivery_truth: bool = False
    delivery_evidence_authority: bool = False
    evidence_interpretation: bool = False
    failure_classification: bool = False
    retry: bool = False
    recovery: bool = False
    provider_truth: bool = False
    templates: bool = False
    rendering: bool = False
    projection: bool = False
    analytics: bool = False
    dashboard: bool = False
    frontend_authority: bool = False
