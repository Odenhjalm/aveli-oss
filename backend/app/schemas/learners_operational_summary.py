from __future__ import annotations

from datetime import datetime
import re
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


LearnersOperationalSummaryFreshness = Literal[
    "fresh",
    "stale",
    "unavailable",
    "absent",
    "degraded",
    "conflicting",
    "recovering",
    "unknown",
]
LearnersOperationalSummaryAvailability = Literal[
    "available",
    "unavailable",
    "absent",
    "degraded",
]
LearnersOperationalSummaryLifecycle = Literal[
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
LearnersOperationalSummaryRelevance = Literal[
    "none",
    "normal",
    "high",
    "blocked",
]
LearnersOperationalSummaryMeaningKind = Literal[
    "learner_care",
    "learner_progress",
    "learner_risk",
    "learner_milestone",
    "follow_up_need",
    "relationship_memory",
    "access_effect",
    "learner_readiness",
    "safe_wait",
]
LearnersDelegatedActionAvailability = Literal[
    "available",
    "unavailable",
    "recovering",
    "blocked",
]

LEARNERS_OPERATIONAL_SUMMARY_ENVELOPE_ID = "learners_operational_summary_envelope"
LEARNERS_OPERATIONAL_SUMMARY_ENVELOPE_VERSION = (
    "learners_operational_summary_envelope_v1"
)
LEARNERS_OPERATIONAL_SPACE = "learners"
LEARNERS_SUMMARY_OWNER = "learner_authority"

TEACHER_OPERATIONS_PROJECTION_AUTHORITY = "teacher_operations_projection"
STUDIO_COURSE_SCOPE_AUTHORITY = "studio_course_scope"
COURSE_AND_LESSON_STRUCTURE_AUTHORITY = "course_and_lesson_structure"
COURSE_ENROLLMENT_ACCESS_AUTHORITY = "course_enrollment_access"
LESSON_COMPLETIONS_AUTHORITY = "lesson_completions"
CONTINUE_LEARNING_AUTHORITY = "continue_learning"
LEARNER_COURSE_FAMILY_PROGRESSION_AUTHORITY = "learner_course_family_progression"
DIRECT_ACCESS_GRANT_AUTHORITY = "direct_access_grant_authority"
COMMUNICATION_INTENT_PLATFORM_AUTHORITY = "communication_intent_platform_authority"
ACCEPTED_COURSE_AND_LESSON_AUTHORITY = "accepted_course_and_lesson_authority"

LEARNERS_ENVELOPE_ACCEPTED_AUTHORITIES = {
    TEACHER_OPERATIONS_PROJECTION_AUTHORITY,
    STUDIO_COURSE_SCOPE_AUTHORITY,
    COURSE_AND_LESSON_STRUCTURE_AUTHORITY,
    COURSE_ENROLLMENT_ACCESS_AUTHORITY,
    LESSON_COMPLETIONS_AUTHORITY,
    CONTINUE_LEARNING_AUTHORITY,
    LEARNER_COURSE_FAMILY_PROGRESSION_AUTHORITY,
    DIRECT_ACCESS_GRANT_AUTHORITY,
    COMMUNICATION_INTENT_PLATFORM_AUTHORITY,
    ACCEPTED_COURSE_AND_LESSON_AUTHORITY,
    "profile_projection",
    "course_access",
    "completion_truth",
    "intro_course_selection_and_progression",
    "intro_transition_milestone",
    "intro_completion_special_offer_eligibility",
    "commerce_membership_authority",
    "backend_classroom_access_authority",
    "backend_classroom_conversation_authority",
    "communication_operational_space_authority",
}

LEARNERS_DELEGATED_ACTION_TARGET_AUTHORITIES = {
    TEACHER_OPERATIONS_PROJECTION_AUTHORITY,
    DIRECT_ACCESS_GRANT_AUTHORITY,
    COMMUNICATION_INTENT_PLATFORM_AUTHORITY,
    ACCEPTED_COURSE_AND_LESSON_AUTHORITY,
    LEARNER_COURSE_FAMILY_PROGRESSION_AUTHORITY,
    COURSE_ENROLLMENT_ACCESS_AUTHORITY,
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


class LearnersOperationalSummarySourceReference(BaseModel):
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
    ) -> "LearnersOperationalSummarySourceReference":
        if self.source_authority not in LEARNERS_ENVELOPE_ACCEPTED_AUTHORITIES:
            raise ValueError(
                "learners envelope source reference must use an accepted "
                "Learners authority"
            )
        return self


class LearnersOperationalSummaryProjectionReference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    projection_ref: str
    source_authority: str = TEACHER_OPERATIONS_PROJECTION_AUTHORITY
    projection_type: str
    projection_version: str
    accepted_at: datetime

    @field_validator("projection_ref")
    @classmethod
    def _projection_ref_is_safe(cls, value: str) -> str:
        return _uuid_or_token(value, field_name="projection_ref")

    @field_validator("source_authority", "projection_type", "projection_version")
    @classmethod
    def _tokens_are_normalized(cls, value: str, info) -> str:  # noqa: ANN001
        return _compact_token(value, field_name=str(info.field_name))

    @model_validator(mode="after")
    def _projection_authority_is_fixed(
        self,
    ) -> "LearnersOperationalSummaryProjectionReference":
        if self.source_authority != TEACHER_OPERATIONS_PROJECTION_AUTHORITY:
            raise ValueError(
                "learners projection references must be owned by Teacher "
                "Operations Projection Authority"
            )
        return self


class LearnersOperationalSummaryMeaning(BaseModel):
    model_config = ConfigDict(extra="forbid")

    meaning_id: str
    kind: LearnersOperationalSummaryMeaningKind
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
    def _meaning_authority_is_accepted(self) -> "LearnersOperationalSummaryMeaning":
        if self.source_authority not in LEARNERS_ENVELOPE_ACCEPTED_AUTHORITIES:
            raise ValueError(
                "learners meaning must use an accepted Learners authority"
            )
        return self


class LearnersOperationalSummaryDelegatedActionReference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action_ref: str
    target_source_authority: str
    teacher_intent: str = Field(min_length=1, max_length=160)
    availability: LearnersDelegatedActionAvailability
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
    ) -> "LearnersOperationalSummaryDelegatedActionReference":
        if self.target_source_authority not in LEARNERS_DELEGATED_ACTION_TARGET_AUTHORITIES:
            raise ValueError(
                "learners delegated-action references must target accepted "
                "Learners Source Authorities"
            )
        return self


class LearnersOperationalSummaryEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    envelope_id: str = LEARNERS_OPERATIONAL_SUMMARY_ENVELOPE_ID
    envelope_version: str = LEARNERS_OPERATIONAL_SUMMARY_ENVELOPE_VERSION
    operational_space: str = LEARNERS_OPERATIONAL_SPACE
    envelope_owner: str = LEARNERS_SUMMARY_OWNER
    summary_owner: str = LEARNERS_SUMMARY_OWNER
    produced_by_authority: str = LEARNERS_SUMMARY_OWNER
    freshness_owner: str = LEARNERS_SUMMARY_OWNER
    degradation_owner: str = LEARNERS_SUMMARY_OWNER
    conflict_owner: str = LEARNERS_SUMMARY_OWNER
    freshness: LearnersOperationalSummaryFreshness
    availability: LearnersOperationalSummaryAvailability
    lifecycle: LearnersOperationalSummaryLifecycle
    accepted_teacher_relevance: LearnersOperationalSummaryRelevance
    summary_meaning: str = Field(min_length=1, max_length=280)
    accepted_teacher_orientation: tuple[str, ...] = ()
    source_authorities: tuple[str, ...] = ()
    source_references: tuple[LearnersOperationalSummarySourceReference, ...] = ()
    source_projection_references: tuple[
        LearnersOperationalSummaryProjectionReference,
        ...,
    ] = ()
    meaning: tuple[LearnersOperationalSummaryMeaning, ...] = ()
    delegated_action_references: tuple[
        LearnersOperationalSummaryDelegatedActionReference,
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
        rejected = sorted(set(authorities) - LEARNERS_ENVELOPE_ACCEPTED_AUTHORITIES)
        if rejected:
            raise ValueError(
                "learners envelope contains unaccepted source authorities: "
                + ", ".join(rejected)
            )
        return authorities

    @model_validator(mode="after")
    def _learners_boundary_is_fixed(self) -> "LearnersOperationalSummaryEnvelope":
        fixed_values = {
            "envelope_id": LEARNERS_OPERATIONAL_SUMMARY_ENVELOPE_ID,
            "envelope_version": LEARNERS_OPERATIONAL_SUMMARY_ENVELOPE_VERSION,
            "operational_space": LEARNERS_OPERATIONAL_SPACE,
            "envelope_owner": LEARNERS_SUMMARY_OWNER,
            "summary_owner": LEARNERS_SUMMARY_OWNER,
            "produced_by_authority": LEARNERS_SUMMARY_OWNER,
            "freshness_owner": LEARNERS_SUMMARY_OWNER,
            "degradation_owner": LEARNERS_SUMMARY_OWNER,
            "conflict_owner": LEARNERS_SUMMARY_OWNER,
        }
        for field_name, expected in fixed_values.items():
            if getattr(self, field_name) != expected:
                raise ValueError(
                    f"learners envelope {field_name} must remain {expected}"
                )
        return self
