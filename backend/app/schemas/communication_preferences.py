from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


CommunicationPreferenceScope = Literal[
    "global",
    "communication_category",
    "channel",
    "channel_category",
    "priority",
    "future_user_choice",
]

CommunicationPreferenceStatus = Literal[
    "active",
    "changed",
    "revoked",
    "inherited",
    "overridden_by_policy",
    "historical",
]

CommunicationDigestParticipation = Literal[
    "inherit",
    "enabled",
    "disabled",
]

CommunicationPreferenceSourceKind = Literal[
    "user_preference",
    "system_default",
    "policy_override",
    "legacy_notification_preference",
    "future_user_choice",
]

CommunicationPreferenceEventType = Literal[
    "preference_created",
    "preference_changed",
    "preference_revoked",
    "preference_inherited",
    "preference_overridden_by_policy",
]

_FORBIDDEN_DOWNSTREAM_PREFERENCE_KEYS = {
    "apns_token",
    "channel_route",
    "channel_routing",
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


def _contains_forbidden_preference_key(value: Any) -> str | None:
    if isinstance(value, dict):
        for key, nested in value.items():
            normalized = str(key).strip().lower()
            if normalized in _FORBIDDEN_DOWNSTREAM_PREFERENCE_KEYS:
                return normalized
            found = _contains_forbidden_preference_key(nested)
            if found is not None:
                return found
    if isinstance(value, list):
        for item in value:
            found = _contains_forbidden_preference_key(item)
            if found is not None:
                return found
    return None


def _preference_metadata_validator(value: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("communication preference metadata must be an object")
    forbidden_key = _contains_forbidden_preference_key(value)
    if forbidden_key is not None:
        raise ValueError(
            "communication preference metadata must not contain downstream "
            f"{forbidden_key} truth"
        )
    return value


class CommunicationPreferenceSetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(min_length=1, max_length=128)
    subject_id: str
    preference_scope: CommunicationPreferenceScope = "global"
    preference_key: str | None = Field(default=None, max_length=180)
    communication_category: str | None = Field(default=None, max_length=160)
    channel_ref: str | None = Field(default=None, max_length=120)
    allowed_channels: tuple[str, ...] = ()
    disabled_channels: tuple[str, ...] = ()
    priority_overrides: dict[str, Any] = Field(default_factory=dict)
    delivery_windows: tuple[dict[str, Any], ...] = ()
    quiet_hours: tuple[dict[str, Any], ...] = ()
    digest_participation: CommunicationDigestParticipation = "inherit"
    policy_override_ref: str | None = Field(default=None, max_length=160)
    source_kind: CommunicationPreferenceSourceKind = "user_preference"
    preference_metadata: dict[str, Any] = Field(default_factory=dict)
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

    @field_validator("subject_id", "actor_subject_id")
    @classmethod
    def _optional_or_required_uuid(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return str(UUID(str(value)))

    @field_validator(
        "preference_key",
        "communication_category",
        "channel_ref",
        "policy_override_ref",
    )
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

    @field_validator("allowed_channels", "disabled_channels")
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

    @field_validator(
        "priority_overrides",
        "preference_metadata",
    )
    @classmethod
    def _metadata_is_preference_only(cls, value: dict[str, Any]) -> dict[str, Any]:
        return _preference_metadata_validator(value)

    @field_validator("delivery_windows", "quiet_hours")
    @classmethod
    def _window_metadata_is_preference_only(
        cls,
        value: tuple[dict[str, Any], ...],
    ) -> tuple[dict[str, Any], ...]:
        return tuple(_preference_metadata_validator(dict(item)) for item in value)

    @model_validator(mode="after")
    def _scope_has_anchor(self) -> "CommunicationPreferenceSetRequest":
        if self.preference_scope == "communication_category" and not self.communication_category:
            raise ValueError("communication_category preference requires communication_category")
        if self.preference_scope == "channel" and not self.channel_ref:
            raise ValueError("channel preference requires channel_ref")
        overlap = set(self.allowed_channels) & set(self.disabled_channels)
        if overlap:
            raise ValueError("allowed_channels and disabled_channels must not overlap")
        return self


class CommunicationPreferenceLifecycleTransitionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(min_length=1, max_length=128)
    next_preference_status: CommunicationPreferenceStatus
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


class CommunicationPreferenceSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    communication_preference_id: str
    subject_id: str
    preference_scope: CommunicationPreferenceScope
    preference_key: str
    communication_category: str | None = None
    channel_ref: str | None = None
    allowed_channels: tuple[str, ...]
    disabled_channels: tuple[str, ...]
    priority_overrides: dict[str, Any]
    delivery_windows: tuple[dict[str, Any], ...]
    quiet_hours: tuple[dict[str, Any], ...]
    digest_participation: CommunicationDigestParticipation
    preference_status: CommunicationPreferenceStatus
    policy_override_ref: str | None = None
    source_kind: CommunicationPreferenceSourceKind
    request_id: str
    request_fingerprint: str
    preference_metadata: dict[str, Any]
    created_by_subject_id: str | None = None
    updated_by_subject_id: str | None = None
    revoked_at: datetime | None = None
    changed_at: datetime | None = None
    inherited_at: datetime | None = None
    overridden_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class CommunicationPreferenceResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    preference: CommunicationPreferenceSummary


class CommunicationPreferenceMutationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    preference: CommunicationPreferenceSummary


class CommunicationPreferenceCapabilityClassification(BaseModel):
    model_config = ConfigDict(extra="forbid")

    authority_phase: str = "CP.6"
    authority_owner: str = "backend_delivery_preferences_authority"
    canonical_preference_foundation: bool = True
    preference_constraints_output: bool = True
    communication_intent_truth: bool = False
    recipient_resolution: bool = False
    channel_routing: bool = False
    delivery: bool = False
    delivery_evidence: bool = False
    history: bool = False
    recovery: bool = False
    provider_authority: bool = False
    frontend_authority: bool = False
