from __future__ import annotations

from datetime import datetime
import re
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .communication_projection import CommunicationProjectionSurfaceRef


CommunicationOperationalSummaryFreshness = Literal[
    "fresh",
    "stale",
    "unavailable",
    "absent",
    "degraded",
    "conflicting",
    "recovering",
    "unknown",
]
CommunicationOperationalSummaryAvailability = Literal[
    "available",
    "unavailable",
    "absent",
    "degraded",
]
CommunicationOperationalSummaryLifecycle = Literal[
    "produced",
    "accepted",
    "stale",
    "unavailable",
    "absent",
    "degraded",
    "conflicting",
    "recovering",
    "quiet",
    "resolved",
    "rejected",
]
CommunicationOperationalSummaryRelevance = Literal[
    "none",
    "normal",
    "high",
    "blocked",
]
CommunicationOperationalSummaryMeaningKind = Literal[
    "relationship_continuity",
    "meaningful_learner_attention",
    "communication_health",
    "current_opportunity",
    "communication_risk",
    "safe_wait",
]
CommunicationDelegatedActionAvailability = Literal[
    "available",
    "unavailable",
    "recovering",
    "blocked",
]

COMMUNICATION_OPERATIONAL_SUMMARY_ENVELOPE_ID = (
    "communication_operational_summary_envelope"
)
COMMUNICATION_OPERATIONAL_SUMMARY_ENVELOPE_VERSION = (
    "communication_operational_summary_envelope_v1"
)
COMMUNICATION_OPERATIONAL_SPACE = "communication"
COMMUNICATION_SUMMARY_OWNER = "communication_authority"

COMMUNICATION_PROJECTION_AUTHORITY = "backend_communication_projection_authority"
COMMUNICATION_RETRY_AUTHORITY = "backend_communication_retry_authority"
COMMUNICATION_RECOVERY_AUTHORITY = "backend_communication_recovery_authority"

COMMUNICATION_ENVELOPE_ACCEPTED_AUTHORITIES = {
    "backend_communication_campaign_authority",
    "backend_communication_intent_authority",
    "backend_communication_projection_authority",
    "backend_communication_recovery_authority",
    "backend_communication_retry_authority",
    "backend_delivery_evidence_authority",
    "backend_communication_history_authority",
}

_TOKEN_RE = re.compile(r"^[a-z0-9_.:-]+$")


def _compact_token(value: str, *, field_name: str) -> str:
    normalized = value.strip()
    if not normalized:
        raise ValueError(f"{field_name} must not be blank")
    if any(character.isspace() for character in normalized):
        raise ValueError(f"{field_name} must not contain whitespace")
    if len(normalized) > 180:
        raise ValueError(f"{field_name} must be 180 characters or fewer")
    if not _TOKEN_RE.match(normalized):
        raise ValueError(f"{field_name} must be a normalized token")
    return normalized


def _uuid_or_token(value: str, *, field_name: str) -> str:
    normalized = value.strip()
    if not normalized:
        raise ValueError(f"{field_name} must not be blank")
    try:
        return str(UUID(normalized))
    except ValueError:
        return _compact_token(normalized, field_name=field_name)


class CommunicationOperationalSummarySourceReference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_authority: str
    source_reference_type: str
    source_reference_id: str

    @field_validator("source_authority", "source_reference_type")
    @classmethod
    def _tokens_are_normalized(cls, value: str, info) -> str:  # noqa: ANN001
        return _compact_token(value, field_name=str(info.field_name))

    @field_validator("source_reference_id")
    @classmethod
    def _reference_id_is_safe(cls, value: str, info) -> str:  # noqa: ANN001
        return _uuid_or_token(value, field_name=str(info.field_name))

    @model_validator(mode="after")
    def _source_authority_is_accepted(self) -> "CommunicationOperationalSummarySourceReference":
        if self.source_authority not in COMMUNICATION_ENVELOPE_ACCEPTED_AUTHORITIES:
            raise ValueError(
                "communication envelope source reference must use an accepted "
                "Communication authority"
            )
        return self


class CommunicationOperationalSummaryProjectionReference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    communication_projection_id: str
    source_authority: str = COMMUNICATION_PROJECTION_AUTHORITY
    surface_ref: CommunicationProjectionSurfaceRef
    projection_context_ref: str
    accepted_at: datetime

    @field_validator("communication_projection_id")
    @classmethod
    def _projection_id_is_uuid(cls, value: str) -> str:
        return str(UUID(str(value)))

    @field_validator("source_authority", "projection_context_ref")
    @classmethod
    def _tokens_are_normalized(cls, value: str, info) -> str:  # noqa: ANN001
        return _compact_token(value, field_name=str(info.field_name))

    @model_validator(mode="after")
    def _projection_authority_is_fixed(self) -> "CommunicationOperationalSummaryProjectionReference":
        if self.source_authority != COMMUNICATION_PROJECTION_AUTHORITY:
            raise ValueError(
                "communication projection references must be owned by "
                "Communication Projection Authority"
            )
        return self


class CommunicationOperationalSummaryMeaning(BaseModel):
    model_config = ConfigDict(extra="forbid")

    meaning_id: str
    kind: CommunicationOperationalSummaryMeaningKind
    source_authority: str
    teacher_meaning: str = Field(min_length=1, max_length=240)
    reason: str = Field(min_length=1, max_length=240)
    source_reference_ids: tuple[str, ...] = ()

    @field_validator("meaning_id", "source_authority")
    @classmethod
    def _tokens_are_normalized(cls, value: str, info) -> str:  # noqa: ANN001
        return _compact_token(value, field_name=str(info.field_name))

    @field_validator("source_reference_ids")
    @classmethod
    def _reference_ids_are_safe(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(
            _uuid_or_token(item, field_name="source_reference_ids") for item in value
        )

    @model_validator(mode="after")
    def _meaning_authority_is_accepted(self) -> "CommunicationOperationalSummaryMeaning":
        if self.source_authority not in COMMUNICATION_ENVELOPE_ACCEPTED_AUTHORITIES:
            raise ValueError(
                "communication meaning must use an accepted Communication authority"
            )
        return self


class CommunicationOperationalSummaryDelegatedActionReference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action_ref: str
    target_source_authority: str
    teacher_intent: str = Field(min_length=1, max_length=160)
    availability: CommunicationDelegatedActionAvailability
    reason: str = Field(min_length=1, max_length=240)
    source_reference_ids: tuple[str, ...] = ()

    @field_validator("action_ref", "target_source_authority")
    @classmethod
    def _tokens_are_normalized(cls, value: str, info) -> str:  # noqa: ANN001
        return _compact_token(value, field_name=str(info.field_name))

    @field_validator("source_reference_ids")
    @classmethod
    def _reference_ids_are_safe(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(
            _uuid_or_token(item, field_name="source_reference_ids") for item in value
        )

    @model_validator(mode="after")
    def _delegation_target_is_accepted(self) -> "CommunicationOperationalSummaryDelegatedActionReference":
        if self.target_source_authority not in {
            COMMUNICATION_RETRY_AUTHORITY,
            COMMUNICATION_RECOVERY_AUTHORITY,
        }:
            raise ValueError(
                "communication delegated-action references must target a "
                "Communication retry or recovery authority"
            )
        return self


class CommunicationOperationalSummaryEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    envelope_id: str = COMMUNICATION_OPERATIONAL_SUMMARY_ENVELOPE_ID
    envelope_version: str = COMMUNICATION_OPERATIONAL_SUMMARY_ENVELOPE_VERSION
    operational_space: str = COMMUNICATION_OPERATIONAL_SPACE
    envelope_owner: str = COMMUNICATION_SUMMARY_OWNER
    summary_owner: str = COMMUNICATION_SUMMARY_OWNER
    produced_by_authority: str = COMMUNICATION_SUMMARY_OWNER
    freshness_owner: str = COMMUNICATION_SUMMARY_OWNER
    degradation_owner: str = COMMUNICATION_SUMMARY_OWNER
    conflict_owner: str = COMMUNICATION_SUMMARY_OWNER
    freshness: CommunicationOperationalSummaryFreshness
    availability: CommunicationOperationalSummaryAvailability
    lifecycle: CommunicationOperationalSummaryLifecycle
    accepted_teacher_relevance: CommunicationOperationalSummaryRelevance
    summary_meaning: str = Field(min_length=1, max_length=280)
    accepted_teacher_orientation: tuple[str, ...] = ()
    source_authorities: tuple[str, ...] = ()
    source_references: tuple[CommunicationOperationalSummarySourceReference, ...] = ()
    source_projection_references: tuple[
        CommunicationOperationalSummaryProjectionReference,
        ...,
    ] = ()
    meaning: tuple[CommunicationOperationalSummaryMeaning, ...] = ()
    delegated_action_references: tuple[
        CommunicationOperationalSummaryDelegatedActionReference,
        ...,
    ] = ()
    trust_limits: tuple[str, ...] = ()
    produced_at: datetime

    @field_validator(
        "envelope_id",
        "envelope_version",
        "operational_space",
        "envelope_owner",
        "summary_owner",
        "produced_by_authority",
        "freshness_owner",
        "degradation_owner",
        "conflict_owner",
    )
    @classmethod
    def _tokens_are_normalized(cls, value: str, info) -> str:  # noqa: ANN001
        return _compact_token(value, field_name=str(info.field_name))

    @field_validator("source_authorities")
    @classmethod
    def _source_authorities_are_accepted(
        cls,
        value: tuple[str, ...],
    ) -> tuple[str, ...]:
        authorities = tuple(_compact_token(item, field_name="source_authorities") for item in value)
        rejected = sorted(set(authorities) - COMMUNICATION_ENVELOPE_ACCEPTED_AUTHORITIES)
        if rejected:
            raise ValueError(
                "communication envelope contains unaccepted source authorities: "
                + ", ".join(rejected)
            )
        return authorities

    @model_validator(mode="after")
    def _communication_boundary_is_fixed(self) -> "CommunicationOperationalSummaryEnvelope":
        fixed_values = {
            "envelope_id": COMMUNICATION_OPERATIONAL_SUMMARY_ENVELOPE_ID,
            "envelope_version": COMMUNICATION_OPERATIONAL_SUMMARY_ENVELOPE_VERSION,
            "operational_space": COMMUNICATION_OPERATIONAL_SPACE,
            "envelope_owner": COMMUNICATION_SUMMARY_OWNER,
            "summary_owner": COMMUNICATION_SUMMARY_OWNER,
            "produced_by_authority": COMMUNICATION_SUMMARY_OWNER,
            "freshness_owner": COMMUNICATION_SUMMARY_OWNER,
            "degradation_owner": COMMUNICATION_SUMMARY_OWNER,
            "conflict_owner": COMMUNICATION_SUMMARY_OWNER,
        }
        for field_name, expected in fixed_values.items():
            if getattr(self, field_name) != expected:
                raise ValueError(
                    f"communication envelope {field_name} must remain {expected}"
                )
        return self
