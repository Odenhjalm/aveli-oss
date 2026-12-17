from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


CommunicationScheduleKind = Literal[
    "immediate",
    "scheduled",
    "delayed",
    "reminder",
    "recurring",
    "campaign_cadence",
    "expiry",
    "cancellation",
    "future_escalation",
]

CommunicationScheduleStatus = Literal[
    "scheduled",
    "due",
    "paused",
    "expired",
    "rescheduled",
    "cancelled",
    "completed",
]

CommunicationScheduleEventType = Literal[
    "schedule_created",
    "schedule_due",
    "schedule_paused",
    "schedule_rescheduled",
    "schedule_cancelled",
    "schedule_expired",
    "schedule_completed",
]

_FORBIDDEN_DOWNSTREAM_SCHEDULE_KEYS = {
    "apns_token",
    "channel",
    "channel_route",
    "channel_routing",
    "channels",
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
    "retry",
    "route",
    "routing",
}


def _contains_forbidden_schedule_key(value: Any) -> str | None:
    if isinstance(value, dict):
        for key, nested in value.items():
            normalized = str(key).strip().lower()
            if normalized in _FORBIDDEN_DOWNSTREAM_SCHEDULE_KEYS:
                return normalized
            found = _contains_forbidden_schedule_key(nested)
            if found is not None:
                return found
    if isinstance(value, list):
        for item in value:
            found = _contains_forbidden_schedule_key(item)
            if found is not None:
                return found
    return None


def _schedule_metadata_validator(value: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("communication schedule metadata must be an object")
    forbidden_key = _contains_forbidden_schedule_key(value)
    if forbidden_key is not None:
        raise ValueError(
            "communication schedule metadata must not contain downstream "
            f"{forbidden_key} truth"
        )
    return value


class CommunicationScheduleCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(min_length=1, max_length=128)
    communication_intent_id: str
    communication_campaign_id: str | None = None
    recipient_resolution_id: str | None = None
    schedule_kind: CommunicationScheduleKind = "immediate"
    due_at: datetime | None = None
    not_before_at: datetime | None = None
    not_after_at: datetime | None = None
    durable_available_until_at: datetime | None = None
    expires_at: datetime | None = None
    recurrence: dict[str, Any] = Field(default_factory=dict)
    reminder_policy: dict[str, Any] = Field(default_factory=dict)
    cadence_ref: dict[str, Any] = Field(default_factory=dict)
    timing_refs: dict[str, Any] = Field(default_factory=dict)
    schedule_metadata: dict[str, Any] = Field(default_factory=dict)
    created_by_subject_id: str | None = None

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
        "created_by_subject_id",
    )
    @classmethod
    def _optional_or_required_uuid(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return str(UUID(str(value)))

    @field_validator(
        "recurrence",
        "reminder_policy",
        "cadence_ref",
        "timing_refs",
        "schedule_metadata",
    )
    @classmethod
    def _metadata_is_schedule_only(cls, value: dict[str, Any]) -> dict[str, Any]:
        return _schedule_metadata_validator(value)

    @model_validator(mode="after")
    def _schedule_kind_has_required_timing(self) -> "CommunicationScheduleCreateRequest":
        if self.schedule_kind != "immediate" and self.due_at is None:
            raise ValueError("non-immediate communication scheduling requires due_at")
        if self.schedule_kind == "recurring" and not self.recurrence:
            raise ValueError("recurring communication scheduling requires recurrence")
        if self.schedule_kind == "campaign_cadence" and not self.cadence_ref:
            raise ValueError("campaign cadence scheduling requires cadence_ref")
        if (
            self.not_before_at is not None
            and self.not_after_at is not None
            and self.not_before_at >= self.not_after_at
        ):
            raise ValueError("not_before_at must be before not_after_at")
        if (
            self.due_at is not None
            and self.not_after_at is not None
            and self.due_at > self.not_after_at
        ):
            raise ValueError("due_at must not be after not_after_at")
        if (
            self.due_at is not None
            and self.expires_at is not None
            and self.due_at >= self.expires_at
        ):
            raise ValueError("due_at must be before expires_at")
        return self


class CommunicationScheduleLifecycleTransitionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(min_length=1, max_length=128)
    next_schedule_status: CommunicationScheduleStatus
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


class CommunicationScheduleSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    communication_schedule_id: str
    communication_intent_id: str
    communication_campaign_id: str | None = None
    recipient_resolution_id: str | None = None
    schedule_kind: CommunicationScheduleKind
    schedule_status: CommunicationScheduleStatus
    due_at: datetime
    not_before_at: datetime | None = None
    not_after_at: datetime | None = None
    durable_available_until_at: datetime | None = None
    expires_at: datetime | None = None
    recurrence: dict[str, Any]
    reminder_policy: dict[str, Any]
    cadence_ref: dict[str, Any]
    timing_refs: dict[str, Any]
    request_id: str
    request_fingerprint: str
    schedule_metadata: dict[str, Any]
    created_by_subject_id: str | None = None
    updated_by_subject_id: str | None = None
    paused_at: datetime | None = None
    due_marked_at: datetime | None = None
    rescheduled_at: datetime | None = None
    cancelled_at: datetime | None = None
    expired_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class CommunicationScheduleResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schedule: CommunicationScheduleSummary


class CommunicationScheduleMutationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schedule: CommunicationScheduleSummary


class CommunicationSchedulingCapabilityClassification(BaseModel):
    model_config = ConfigDict(extra="forbid")

    authority_phase: str = "CP.6"
    authority_owner: str = "backend_communication_scheduling_authority"
    canonical_scheduling_foundation: bool = True
    scheduling_constraints_output: bool = True
    communication_intent_truth: bool = False
    communication_campaign_truth: bool = False
    recipient_resolution: bool = False
    channel_routing: bool = False
    delivery: bool = False
    delivery_evidence: bool = False
    history: bool = False
    recovery: bool = False
    provider_authority: bool = False
    frontend_authority: bool = False
