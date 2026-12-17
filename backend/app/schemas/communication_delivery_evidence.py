from __future__ import annotations

from datetime import datetime
import re
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


CommunicationDeliveryEvidenceState = Literal[
    "delivery_requested",
    "delivery_accepted",
    "delivery_rejected",
    "delivery_queued",
    "delivery_dispatched",
    "provider_handoff_prepared",
    "provider_handoff_deferred",
    "provider_handoff_blocked",
    "provider_handoff_unsupported",
    "provider_handoff_adapter_inactive",
    "provider_accepted",
    "provider_rejected",
    "provider_queued",
    "provider_dispatched",
    "delivered",
    "not_delivered",
    "expired",
]

CommunicationDeliveryEvidenceSourceKind = Literal[
    "delivery_request",
    "provider_adapter_handoff",
    "provider_signal",
    "channel_signal",
    "backend_evidence",
]

CommunicationDeliveryEvidenceSignalKind = CommunicationDeliveryEvidenceState

CommunicationDeliveryEvidenceLifecycleState = Literal["accepted"]

CommunicationDeliveryEvidenceEventType = Literal["evidence_recorded"]

_REASON_RE = re.compile(r"^[a-z0-9_.:-]+$")

_DELIVERY_REQUEST_STATES = {
    "delivery_requested",
    "delivery_accepted",
    "delivery_rejected",
    "delivery_queued",
    "delivery_dispatched",
}
_PROVIDER_HANDOFF_STATES = {
    "provider_handoff_prepared",
    "provider_handoff_deferred",
    "provider_handoff_blocked",
    "provider_handoff_unsupported",
    "provider_handoff_adapter_inactive",
}
_PROVIDER_SIGNAL_STATES = {
    "provider_accepted",
    "provider_rejected",
    "provider_queued",
    "provider_dispatched",
    "delivered",
    "not_delivered",
    "expired",
}
_CHANNEL_SIGNAL_STATES = {"delivered", "not_delivered", "expired"}

_FORBIDDEN_EVIDENCE_METADATA_KEYS = {
    "apns_token",
    "communication_history",
    "delivery_truth",
    "email_address",
    "fcm_token",
    "frontend_authority",
    "history",
    "projection",
    "provider_secret",
    "provider_truth",
    "raw_payload",
    "recipient_resolution",
    "recovery",
    "recovery_action",
    "retry",
    "routing_truth",
    "source_product_truth",
    "source_truth",
    "template",
    "transport_result",
    "transport_send",
}


def _contains_forbidden_evidence_key(value: Any) -> str | None:
    if isinstance(value, dict):
        for key, nested in value.items():
            normalized = str(key).strip().lower()
            if normalized in _FORBIDDEN_EVIDENCE_METADATA_KEYS:
                return normalized
            found = _contains_forbidden_evidence_key(nested)
            if found is not None:
                return found
    if isinstance(value, list):
        for item in value:
            found = _contains_forbidden_evidence_key(item)
            if found is not None:
                return found
    return None


def _evidence_metadata_validator(value: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("communication delivery evidence metadata must be an object")
    forbidden_key = _contains_forbidden_evidence_key(value)
    if forbidden_key is not None:
        raise ValueError(
            "communication delivery evidence metadata must not contain "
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


class CommunicationDeliveryEvidenceRecordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(min_length=1, max_length=128)
    communication_intent_id: str
    communication_delivery_id: str | None = None
    communication_delivery_request_id: str
    communication_provider_adapter_handoff_id: str | None = None
    evidence_source_kind: CommunicationDeliveryEvidenceSourceKind
    evidence_source_ref: str = Field(min_length=1, max_length=240)
    evidence_signal_kind: CommunicationDeliveryEvidenceSignalKind
    evidence_state: CommunicationDeliveryEvidenceState
    evidence_reason: str = Field(min_length=1, max_length=160)
    provider_adapter_ref: str | None = None
    provider_message_ref: str | None = None
    correlation_ref: str | None = None
    provider_event_at: datetime | None = None
    evidence_observed_at: datetime | None = None
    evidence_metadata: dict[str, Any] = Field(default_factory=dict)
    recorded_by_subject_id: str | None = None

    @field_validator("request_id", "evidence_source_ref")
    @classmethod
    def _tokens_are_compact(cls, value: str, info) -> str:  # noqa: ANN001
        return _compact_token(value, field_name=str(info.field_name))

    @field_validator("evidence_reason")
    @classmethod
    def _reason_is_normalized(cls, value: str, info) -> str:  # noqa: ANN001
        return _reason_token(value, field_name=str(info.field_name))

    @field_validator(
        "provider_adapter_ref",
        "provider_message_ref",
        "correlation_ref",
    )
    @classmethod
    def _optional_tokens_are_compact(cls, value: str | None, info) -> str | None:  # noqa: ANN001
        if value is None:
            return None
        return _compact_token(value, field_name=str(info.field_name))

    @field_validator(
        "communication_intent_id",
        "communication_delivery_id",
        "communication_delivery_request_id",
        "communication_provider_adapter_handoff_id",
        "recorded_by_subject_id",
    )
    @classmethod
    def _optional_or_required_uuid(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return str(UUID(str(value)))

    @field_validator("evidence_metadata")
    @classmethod
    def _metadata_is_evidence_only(cls, value: dict[str, Any]) -> dict[str, Any]:
        return _evidence_metadata_validator(value)

    @model_validator(mode="after")
    def _evidence_is_factual(self) -> "CommunicationDeliveryEvidenceRecordRequest":
        if self.evidence_signal_kind != self.evidence_state:
            raise ValueError("evidence_signal_kind_must_match_evidence_state")

        if (
            self.evidence_source_kind == "delivery_request"
            and self.evidence_state not in _DELIVERY_REQUEST_STATES
        ):
            raise ValueError("delivery_request_evidence_must_record_delivery_fact")

        if (
            self.evidence_source_kind == "provider_adapter_handoff"
            and self.evidence_state not in _PROVIDER_HANDOFF_STATES
        ):
            raise ValueError("handoff_evidence_must_record_handoff_fact")

        if (
            self.evidence_source_kind == "provider_signal"
            and self.evidence_state not in _PROVIDER_SIGNAL_STATES
        ):
            raise ValueError("provider_signal_evidence_must_record_provider_fact")

        if (
            self.evidence_source_kind == "channel_signal"
            and self.evidence_state not in _CHANNEL_SIGNAL_STATES
        ):
            raise ValueError("channel_signal_evidence_must_record_channel_fact")

        return self


class CommunicationDeliveryEvidenceSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    communication_delivery_evidence_id: str
    communication_delivery_id: str
    communication_delivery_request_id: str
    communication_intent_id: str
    communication_provider_adapter_handoff_id: str | None = None
    provider_adapter_ref: str | None = None
    channel_ref: str
    evidence_state: CommunicationDeliveryEvidenceState
    evidence_lifecycle_state: CommunicationDeliveryEvidenceLifecycleState
    evidence_source_kind: CommunicationDeliveryEvidenceSourceKind
    evidence_source_ref: str
    evidence_signal_kind: CommunicationDeliveryEvidenceSignalKind
    evidence_reason: str
    provider_message_ref: str | None = None
    correlation_ref: str | None = None
    provider_event_at: datetime | None = None
    evidence_observed_at: datetime | None = None
    evidence_metadata: dict[str, Any]
    request_id: str
    request_fingerprint: str
    recorded_by_subject_id: str | None = None
    recorded_at: datetime
    created_at: datetime


class CommunicationDeliveryEvidenceResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evidence: CommunicationDeliveryEvidenceSummary


class CommunicationDeliveryEvidenceCapabilityClassification(BaseModel):
    model_config = ConfigDict(extra="forbid")

    authority_phase: str = "CP.10"
    authority_owner: str = "backend_delivery_evidence_authority"
    canonical_delivery_evidence_engine: bool = True
    delivery_evidence_authority: bool = True
    evidence_identity: bool = True
    evidence_lifecycle: bool = True
    evidence_audit: bool = True
    duplicate_evidence_prevention: bool = True
    delivery_requested_fact: bool = True
    delivery_accepted_fact: bool = True
    delivery_rejected_fact: bool = True
    delivery_queued_fact: bool = True
    delivery_dispatched_fact: bool = True
    provider_accepted_fact: bool = True
    provider_rejected_fact: bool = True
    provider_queued_fact: bool = True
    provider_dispatched_fact: bool = True
    delivered_fact: bool = True
    not_delivered_fact: bool = True
    expired_fact: bool = True
    provider_response_metadata: bool = True
    provider_identifiers: bool = True
    correlation_identifiers: bool = True
    provider_timestamps: bool = True
    evidence_timestamps: bool = True
    provider_output_subordinate: bool = True
    interpretation: bool = False
    delivery_failure_authority: bool = False
    failure_classification: bool = False
    communication_intent_truth: bool = False
    recipient_resolution: bool = False
    channel_routing: bool = False
    delivery_truth: bool = False
    provider_truth: bool = False
    transport_send: bool = False
    history: bool = False
    retry: bool = False
    recovery: bool = False
    projection: bool = False
    frontend_authority: bool = False
