from __future__ import annotations

from datetime import datetime
import re
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


CoursesOperationalSummaryFreshness = Literal[
    "fresh",
    "stale",
    "unavailable",
    "absent",
    "degraded",
    "conflicting",
    "recovering",
    "unknown",
]
CoursesOperationalSummaryAvailability = Literal[
    "available",
    "unavailable",
    "absent",
    "degraded",
]
CoursesOperationalSummaryLifecycle = Literal[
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
CoursesOperationalSummaryRelevance = Literal[
    "none",
    "normal",
    "high",
    "blocked",
]
CoursesOperationalSummaryMeaningKind = Literal[
    "learning_design",
    "course_readiness",
    "publication_readiness",
    "course_entry_readiness",
    "lesson_view_readiness",
    "access_readiness",
    "drip_schedule",
    "monetization_readiness",
    "media_readiness",
    "safe_wait",
]
CoursesDelegatedActionAvailability = Literal[
    "available",
    "unavailable",
    "recovering",
    "blocked",
]

COURSES_OPERATIONAL_SUMMARY_ENVELOPE_ID = "courses_operational_summary_envelope"
COURSES_OPERATIONAL_SUMMARY_ENVELOPE_VERSION = (
    "courses_operational_summary_envelope_v1"
)
COURSES_OPERATIONAL_SPACE = "courses"
COURSES_SUMMARY_OWNER = "course_authority"

COURSE_DOMAIN_AUTHORITY = "aveli_course_domain_authority"
COURSE_AND_LESSON_EDITOR_AUTHORITY = "course_and_lesson_editor_authority"
LESSON_EDITOR_REBUILD_MANIFEST_AUTHORITY = "lesson_editor_rebuild_manifest_authority"
LESSON_IDENTITY_AUTHORITY = "lesson_identity_authority"
LESSON_EXERCISE_AUTHORITY = "lesson_exercise_authority"
COURSE_DRIP_SCHEDULE_AUTHORITY = "course_drip_schedule_authority"
DRIP_RECONCILIATION_AUTHORITY = "drip_reconciliation_authority"
PROGRESSION_RECONCILIATION_AUTHORITY = "progression_reconciliation_authority"
NAVIGATION_RECOMPUTE_AUTHORITY = "navigation_recompute_authority"
COMPLETION_TRUTH_AUTHORITY = "completion_truth_authority"
CONTINUE_LEARNING_AUTHORITY = "continue_learning_authority"
COURSE_PUBLIC_SURFACE_AUTHORITY = "course_public_surface_authority"
COURSE_ACCESS_AUTHORITY = "course_access"
COURSE_MONETIZATION_AUTHORITY = "course_monetization_authority"
MEDIA_UNIFIED_AUTHORITY = "media_unified_authority"
MEDIA_PIPELINE_AUTHORITY = "media_pipeline_authority"
LESSON_MEDIA_EDGE_AUTHORITY = "lesson_media_edge_authority"
LESSON_DOCUMENT_EDGE_AUTHORITY = "lesson_document_edge_authority"
EXERCISE_MEDIA_EDGE_AUTHORITY = "exercise_media_edge_authority"
LESSON_PLAYBACK_EDGE_AUTHORITY = "lesson_playback_edge_authority"
COURSE_COVER_READ_AUTHORITY = "course_cover_read_contract"
CLASSROOM_COURSE_MATERIAL_AUTHORITY = "classroom_course_material_authority"
CLASSROOM_AUTHORIZED_COURSES_AUTHORITY = (
    "classroom_authorized_courses_projection_authority"
)
LEARNER_COURSE_FAMILY_PROGRESSION_AUTHORITY = (
    "learner_course_family_progression_authority"
)
INTRO_COURSE_SELECTION_AND_PROGRESSION_AUTHORITY = (
    "intro_course_selection_and_progression_authority"
)
FAMILY_PREMIUM_PROGRESSION_AUTHORITY = "family_premium_progression_authority"
DIRECT_ACCESS_GRANT_AUTHORITY = "direct_access_grant_authority"
TEXT_AUTHORITY = "text_authority"
PROFILE_AUTHORITY = "profile_projection"

COURSES_ENVELOPE_ACCEPTED_AUTHORITIES = {
    COURSE_DOMAIN_AUTHORITY,
    COURSE_AND_LESSON_EDITOR_AUTHORITY,
    LESSON_EDITOR_REBUILD_MANIFEST_AUTHORITY,
    LESSON_IDENTITY_AUTHORITY,
    LESSON_EXERCISE_AUTHORITY,
    COURSE_DRIP_SCHEDULE_AUTHORITY,
    DRIP_RECONCILIATION_AUTHORITY,
    PROGRESSION_RECONCILIATION_AUTHORITY,
    NAVIGATION_RECOMPUTE_AUTHORITY,
    COMPLETION_TRUTH_AUTHORITY,
    CONTINUE_LEARNING_AUTHORITY,
    COURSE_PUBLIC_SURFACE_AUTHORITY,
    COURSE_ACCESS_AUTHORITY,
    COURSE_MONETIZATION_AUTHORITY,
    MEDIA_UNIFIED_AUTHORITY,
    MEDIA_PIPELINE_AUTHORITY,
    LESSON_MEDIA_EDGE_AUTHORITY,
    LESSON_DOCUMENT_EDGE_AUTHORITY,
    EXERCISE_MEDIA_EDGE_AUTHORITY,
    LESSON_PLAYBACK_EDGE_AUTHORITY,
    COURSE_COVER_READ_AUTHORITY,
    CLASSROOM_COURSE_MATERIAL_AUTHORITY,
    CLASSROOM_AUTHORIZED_COURSES_AUTHORITY,
    LEARNER_COURSE_FAMILY_PROGRESSION_AUTHORITY,
    INTRO_COURSE_SELECTION_AND_PROGRESSION_AUTHORITY,
    FAMILY_PREMIUM_PROGRESSION_AUTHORITY,
    DIRECT_ACCESS_GRANT_AUTHORITY,
    TEXT_AUTHORITY,
    PROFILE_AUTHORITY,
}

COURSES_DELEGATED_ACTION_TARGET_AUTHORITIES = {
    COURSE_AND_LESSON_EDITOR_AUTHORITY,
    COURSE_PUBLIC_SURFACE_AUTHORITY,
    COURSE_ACCESS_AUTHORITY,
    COURSE_MONETIZATION_AUTHORITY,
    COURSE_DRIP_SCHEDULE_AUTHORITY,
    MEDIA_UNIFIED_AUTHORITY,
    MEDIA_PIPELINE_AUTHORITY,
    LESSON_MEDIA_EDGE_AUTHORITY,
    LESSON_DOCUMENT_EDGE_AUTHORITY,
    EXERCISE_MEDIA_EDGE_AUTHORITY,
    LESSON_PLAYBACK_EDGE_AUTHORITY,
    COURSE_COVER_READ_AUTHORITY,
    DIRECT_ACCESS_GRANT_AUTHORITY,
    INTRO_COURSE_SELECTION_AND_PROGRESSION_AUTHORITY,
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


class CoursesOperationalSummarySourceReference(BaseModel):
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
    ) -> "CoursesOperationalSummarySourceReference":
        if self.source_authority not in COURSES_ENVELOPE_ACCEPTED_AUTHORITIES:
            raise ValueError(
                "courses envelope source reference must use an accepted "
                "Courses authority"
            )
        return self


class CoursesOperationalSummaryProjectionReference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    projection_ref: str
    source_authority: str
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
    def _projection_authority_is_accepted(
        self,
    ) -> "CoursesOperationalSummaryProjectionReference":
        if self.source_authority not in COURSES_ENVELOPE_ACCEPTED_AUTHORITIES:
            raise ValueError(
                "courses projection references must be owned by accepted "
                "Courses Source Authorities"
            )
        return self


class CoursesOperationalSummaryMeaning(BaseModel):
    model_config = ConfigDict(extra="forbid")

    meaning_id: str
    kind: CoursesOperationalSummaryMeaningKind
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
    def _meaning_authority_is_accepted(self) -> "CoursesOperationalSummaryMeaning":
        if self.source_authority not in COURSES_ENVELOPE_ACCEPTED_AUTHORITIES:
            raise ValueError("courses meaning must use an accepted Courses authority")
        return self


class CoursesOperationalSummaryDelegatedActionReference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action_ref: str
    target_source_authority: str
    teacher_intent: str = Field(min_length=1, max_length=160)
    availability: CoursesDelegatedActionAvailability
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
    ) -> "CoursesOperationalSummaryDelegatedActionReference":
        if (
            self.target_source_authority
            not in COURSES_DELEGATED_ACTION_TARGET_AUTHORITIES
        ):
            raise ValueError(
                "courses delegated-action references must target accepted "
                "Courses Source Authorities"
            )
        return self


class CoursesOperationalSummaryEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    envelope_id: str = COURSES_OPERATIONAL_SUMMARY_ENVELOPE_ID
    envelope_version: str = COURSES_OPERATIONAL_SUMMARY_ENVELOPE_VERSION
    operational_space: str = COURSES_OPERATIONAL_SPACE
    envelope_owner: str = COURSES_SUMMARY_OWNER
    summary_owner: str = COURSES_SUMMARY_OWNER
    produced_by_authority: str = COURSES_SUMMARY_OWNER
    freshness_owner: str = COURSES_SUMMARY_OWNER
    degradation_owner: str = COURSES_SUMMARY_OWNER
    conflict_owner: str = COURSES_SUMMARY_OWNER
    freshness: CoursesOperationalSummaryFreshness
    availability: CoursesOperationalSummaryAvailability
    lifecycle: CoursesOperationalSummaryLifecycle
    accepted_teacher_relevance: CoursesOperationalSummaryRelevance
    summary_meaning: str = Field(min_length=1, max_length=280)
    accepted_teacher_orientation: tuple[str, ...] = ()
    source_authorities: tuple[str, ...] = ()
    source_references: tuple[CoursesOperationalSummarySourceReference, ...] = ()
    source_projection_references: tuple[
        CoursesOperationalSummaryProjectionReference,
        ...,
    ] = ()
    meaning: tuple[CoursesOperationalSummaryMeaning, ...] = ()
    delegated_action_references: tuple[
        CoursesOperationalSummaryDelegatedActionReference,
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
        rejected = sorted(set(authorities) - COURSES_ENVELOPE_ACCEPTED_AUTHORITIES)
        if rejected:
            raise ValueError(
                "courses envelope contains unaccepted source authorities: "
                + ", ".join(rejected)
            )
        return authorities

    @model_validator(mode="after")
    def _courses_boundary_is_fixed(self) -> "CoursesOperationalSummaryEnvelope":
        fixed_values = {
            "envelope_id": COURSES_OPERATIONAL_SUMMARY_ENVELOPE_ID,
            "envelope_version": COURSES_OPERATIONAL_SUMMARY_ENVELOPE_VERSION,
            "operational_space": COURSES_OPERATIONAL_SPACE,
            "envelope_owner": COURSES_SUMMARY_OWNER,
            "summary_owner": COURSES_SUMMARY_OWNER,
            "produced_by_authority": COURSES_SUMMARY_OWNER,
            "freshness_owner": COURSES_SUMMARY_OWNER,
            "degradation_owner": COURSES_SUMMARY_OWNER,
            "conflict_owner": COURSES_SUMMARY_OWNER,
        }
        for field_name, expected in fixed_values.items():
            if getattr(self, field_name) != expected:
                raise ValueError(
                    f"courses envelope {field_name} must remain {expected}"
                )
        return self
