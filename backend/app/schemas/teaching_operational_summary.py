from __future__ import annotations

from datetime import datetime
import re
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


TeachingOperationalSummaryFreshness = Literal[
    "fresh",
    "stale",
    "unavailable",
    "absent",
    "degraded",
    "conflicting",
    "recovering",
    "unknown",
]
TeachingOperationalSummaryAvailability = Literal[
    "available",
    "unavailable",
    "absent",
    "degraded",
]
TeachingOperationalSummaryLifecycle = Literal[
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
TeachingOperationalSummaryRelevance = Literal[
    "none",
    "normal",
    "high",
    "blocked",
]
TeachingOperationalSummaryMeaningKind = Literal[
    "instructional_continuity",
    "teaching_readiness",
    "gathering_readiness",
    "live_teaching",
    "teacher_board",
    "course_material",
    "replay_readiness",
    "teaching_risk",
    "safe_wait",
]
TeachingDelegatedActionAvailability = Literal[
    "available",
    "unavailable",
    "recovering",
    "blocked",
]

TEACHING_OPERATIONAL_SUMMARY_ENVELOPE_ID = "teaching_operational_summary_envelope"
TEACHING_OPERATIONAL_SUMMARY_ENVELOPE_VERSION = (
    "teaching_operational_summary_envelope_v1"
)
TEACHING_OPERATIONAL_SPACE = "teaching"
TEACHING_SUMMARY_OWNER = "teaching_authority"

BACKEND_CLASSROOM_AUTHORITY = "backend_classroom_authority"
BACKEND_CLASSROOM_ENTRY_VIEW_AUTHORITY = "backend_classroom_entry_view_authority"
BACKEND_CLASSROOM_ACCESS_AUTHORITY = "backend_classroom_access_authority"
BACKEND_AUTHORIZED_COURSES_PROJECTION_AUTHORITY = (
    "backend_authorized_courses_projection_authority"
)
BACKEND_TEACHER_BOARD_AUTHORITY = "backend_teacher_board_authority"
BACKEND_CLASSROOM_COURSE_MATERIAL_AUTHORITY = (
    "backend_classroom_course_material_authority"
)
BACKEND_NEXT_GATHERING_AUTHORITY = "backend_next_gathering_authority"
BACKEND_LIVE_BROADCAST_AUTHORITY = "backend_live_broadcast_authority"
BACKEND_LIVE_CLASSROOM_DOMAIN_AUTHORITY = "backend_live_classroom_domain_authority"
BACKEND_LIVE_CLASSROOM_SCHEDULER_DOMAIN = (
    "backend_live_classroom_scheduler_domain"
)
BACKEND_CLASSROOM_TRANSPORT_BOUNDARY_AUTHORITY = (
    "backend_classroom_transport_boundary_authority"
)
BACKEND_CLASSROOM_PRESENCE_ATTENDANCE_DOMAIN = (
    "backend_classroom_presence_attendance_domain"
)
BACKEND_CLASSROOM_CHAT_MODERATION_DOMAIN = (
    "backend_classroom_chat_moderation_domain"
)
BACKEND_CONVERSATION_AUTHORITY = "backend_conversation_authority"
BACKEND_CLASSROOM_RECORDING_ARTIFACT_DOMAIN = (
    "backend_classroom_recording_artifact_domain"
)
BACKEND_REPLAY_AUTHORITY = "backend_replay_authority"
BACKEND_CLASSROOM_READ_PROJECTION_CACHE_AUTHORITY = (
    "backend_classroom_read_projection_cache_authority"
)
CLASSROOM_CANONICAL_API_EXPOSURE_AUTHORITY = (
    "classroom_canonical_api_exposure_authority"
)
TEACHER_PRESENCE_ASSETS_AUTHORITY = "teacher_presence_assets_authority"
HOME_CLASSROOMS_PROJECTION_AUTHORITY = "home_classrooms_projection_authority"
LIVE_CLASSROOM_BOOKING_CALENDAR_PROJECTION_AUTHORITY = (
    "live_classroom_booking_calendar_projection_authority"
)

TEACHING_ENVELOPE_ACCEPTED_AUTHORITIES = {
    BACKEND_CLASSROOM_AUTHORITY,
    BACKEND_CLASSROOM_ENTRY_VIEW_AUTHORITY,
    BACKEND_CLASSROOM_ACCESS_AUTHORITY,
    BACKEND_AUTHORIZED_COURSES_PROJECTION_AUTHORITY,
    BACKEND_TEACHER_BOARD_AUTHORITY,
    BACKEND_CLASSROOM_COURSE_MATERIAL_AUTHORITY,
    BACKEND_NEXT_GATHERING_AUTHORITY,
    BACKEND_LIVE_BROADCAST_AUTHORITY,
    BACKEND_LIVE_CLASSROOM_DOMAIN_AUTHORITY,
    BACKEND_LIVE_CLASSROOM_SCHEDULER_DOMAIN,
    BACKEND_CLASSROOM_TRANSPORT_BOUNDARY_AUTHORITY,
    BACKEND_CLASSROOM_PRESENCE_ATTENDANCE_DOMAIN,
    BACKEND_CLASSROOM_CHAT_MODERATION_DOMAIN,
    BACKEND_CONVERSATION_AUTHORITY,
    BACKEND_CLASSROOM_RECORDING_ARTIFACT_DOMAIN,
    BACKEND_REPLAY_AUTHORITY,
    BACKEND_CLASSROOM_READ_PROJECTION_CACHE_AUTHORITY,
    CLASSROOM_CANONICAL_API_EXPOSURE_AUTHORITY,
    TEACHER_PRESENCE_ASSETS_AUTHORITY,
    HOME_CLASSROOMS_PROJECTION_AUTHORITY,
    LIVE_CLASSROOM_BOOKING_CALENDAR_PROJECTION_AUTHORITY,
}

TEACHING_DELEGATED_ACTION_TARGET_AUTHORITIES = {
    BACKEND_CLASSROOM_AUTHORITY,
    BACKEND_CLASSROOM_ENTRY_VIEW_AUTHORITY,
    BACKEND_CLASSROOM_ACCESS_AUTHORITY,
    BACKEND_TEACHER_BOARD_AUTHORITY,
    BACKEND_CLASSROOM_COURSE_MATERIAL_AUTHORITY,
    BACKEND_NEXT_GATHERING_AUTHORITY,
    BACKEND_LIVE_BROADCAST_AUTHORITY,
    BACKEND_LIVE_CLASSROOM_DOMAIN_AUTHORITY,
    BACKEND_LIVE_CLASSROOM_SCHEDULER_DOMAIN,
    BACKEND_CLASSROOM_TRANSPORT_BOUNDARY_AUTHORITY,
    BACKEND_CLASSROOM_PRESENCE_ATTENDANCE_DOMAIN,
    BACKEND_CLASSROOM_CHAT_MODERATION_DOMAIN,
    BACKEND_CLASSROOM_RECORDING_ARTIFACT_DOMAIN,
    BACKEND_REPLAY_AUTHORITY,
    BACKEND_CLASSROOM_READ_PROJECTION_CACHE_AUTHORITY,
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


class TeachingOperationalSummarySourceReference(BaseModel):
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
    def _source_authority_is_accepted(
        self,
    ) -> "TeachingOperationalSummarySourceReference":
        if self.source_authority not in TEACHING_ENVELOPE_ACCEPTED_AUTHORITIES:
            raise ValueError(
                "teaching envelope source reference must use an accepted "
                "Teaching authority"
            )
        return self


class TeachingOperationalSummaryProjectionReference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    projection_ref: str
    source_authority: str
    projection_type: str
    accepted_at: datetime

    @field_validator("projection_ref")
    @classmethod
    def _projection_ref_is_safe(cls, value: str) -> str:
        return _uuid_or_token(value, field_name="projection_ref")

    @field_validator("source_authority", "projection_type")
    @classmethod
    def _tokens_are_normalized(cls, value: str, info) -> str:  # noqa: ANN001
        return _compact_token(value, field_name=str(info.field_name))

    @model_validator(mode="after")
    def _projection_authority_is_accepted(
        self,
    ) -> "TeachingOperationalSummaryProjectionReference":
        if self.source_authority not in TEACHING_ENVELOPE_ACCEPTED_AUTHORITIES:
            raise ValueError(
                "teaching projection references must use accepted Teaching "
                "authorities"
            )
        return self


class TeachingOperationalSummaryMeaning(BaseModel):
    model_config = ConfigDict(extra="forbid")

    meaning_id: str
    kind: TeachingOperationalSummaryMeaningKind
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
    def _meaning_authority_is_accepted(self) -> "TeachingOperationalSummaryMeaning":
        if self.source_authority not in TEACHING_ENVELOPE_ACCEPTED_AUTHORITIES:
            raise ValueError(
                "teaching meaning must use an accepted Teaching authority"
            )
        return self


class TeachingOperationalSummaryDelegatedActionReference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action_ref: str
    target_source_authority: str
    teacher_intent: str = Field(min_length=1, max_length=160)
    availability: TeachingDelegatedActionAvailability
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
    def _delegation_target_is_accepted(
        self,
    ) -> "TeachingOperationalSummaryDelegatedActionReference":
        if self.target_source_authority not in TEACHING_DELEGATED_ACTION_TARGET_AUTHORITIES:
            raise ValueError(
                "teaching delegated-action references must target accepted "
                "Teaching Source Authorities"
            )
        return self


class TeachingOperationalSummaryEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    envelope_id: str = TEACHING_OPERATIONAL_SUMMARY_ENVELOPE_ID
    envelope_version: str = TEACHING_OPERATIONAL_SUMMARY_ENVELOPE_VERSION
    operational_space: str = TEACHING_OPERATIONAL_SPACE
    envelope_owner: str = TEACHING_SUMMARY_OWNER
    summary_owner: str = TEACHING_SUMMARY_OWNER
    produced_by_authority: str = TEACHING_SUMMARY_OWNER
    freshness_owner: str = TEACHING_SUMMARY_OWNER
    degradation_owner: str = TEACHING_SUMMARY_OWNER
    conflict_owner: str = TEACHING_SUMMARY_OWNER
    freshness: TeachingOperationalSummaryFreshness
    availability: TeachingOperationalSummaryAvailability
    lifecycle: TeachingOperationalSummaryLifecycle
    accepted_teacher_relevance: TeachingOperationalSummaryRelevance
    summary_meaning: str = Field(min_length=1, max_length=280)
    accepted_teacher_orientation: tuple[str, ...] = ()
    source_authorities: tuple[str, ...] = ()
    source_references: tuple[TeachingOperationalSummarySourceReference, ...] = ()
    source_projection_references: tuple[
        TeachingOperationalSummaryProjectionReference,
        ...,
    ] = ()
    meaning: tuple[TeachingOperationalSummaryMeaning, ...] = ()
    delegated_action_references: tuple[
        TeachingOperationalSummaryDelegatedActionReference,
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
        authorities = tuple(
            _compact_token(item, field_name="source_authorities") for item in value
        )
        rejected = sorted(set(authorities) - TEACHING_ENVELOPE_ACCEPTED_AUTHORITIES)
        if rejected:
            raise ValueError(
                "teaching envelope contains unaccepted source authorities: "
                + ", ".join(rejected)
            )
        return authorities

    @model_validator(mode="after")
    def _teaching_boundary_is_fixed(self) -> "TeachingOperationalSummaryEnvelope":
        fixed_values = {
            "envelope_id": TEACHING_OPERATIONAL_SUMMARY_ENVELOPE_ID,
            "envelope_version": TEACHING_OPERATIONAL_SUMMARY_ENVELOPE_VERSION,
            "operational_space": TEACHING_OPERATIONAL_SPACE,
            "envelope_owner": TEACHING_SUMMARY_OWNER,
            "summary_owner": TEACHING_SUMMARY_OWNER,
            "produced_by_authority": TEACHING_SUMMARY_OWNER,
            "freshness_owner": TEACHING_SUMMARY_OWNER,
            "degradation_owner": TEACHING_SUMMARY_OWNER,
            "conflict_owner": TEACHING_SUMMARY_OWNER,
        }
        for field_name, expected in fixed_values.items():
            if getattr(self, field_name) != expected:
                raise ValueError(
                    f"teaching envelope {field_name} must remain {expected}"
                )
        return self
