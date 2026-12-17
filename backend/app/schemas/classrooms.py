from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .course_entry_summary import CourseEntrySummary


ClassroomLifecycleStatus = Literal["draft", "active", "archived"]
TeacherCourseFamilyOperationalState = Literal[
    "existing_classroom",
    "no_current_classroom",
    "unavailable",
]
ClassroomScheduleStatus = Literal["draft", "scheduled", "cancelled", "archived"]
ClassroomSessionLifecycleStatus = Literal[
    "draft",
    "scheduled",
    "live",
    "ended",
    "cancelled",
]


class ClassroomJoinAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["join_live"] = "join_live"
    gathering_id: UUID


class ClassroomJoinPresenceIndicator(BaseModel):
    model_config = ConfigDict(extra="forbid")

    join_presence_id: str = Field(
        pattern=r"^join_presence:[0-9a-f-]{36}$",
        max_length=50,
    )
    gathering_id: UUID
    style_token: Literal["constellation.blue"] = "constellation.blue"
    semantic_color: Literal["blue"] = "blue"

    @model_validator(mode="after")
    def _validate_canonical_identity(self) -> "ClassroomJoinPresenceIndicator":
        if self.join_presence_id != f"join_presence:{self.gathering_id}":
            raise ValueError("Join Presence identity must derive from Gathering")
        return self


class ClassroomCTA(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["join_live", "unavailable"] = "unavailable"
    enabled: bool = False
    reason_code: Literal["join_available", "join_unavailable"] = "join_unavailable"
    action: ClassroomJoinAction | None = None

    @model_validator(mode="after")
    def _validate_join_state(self) -> "ClassroomCTA":
        if self.enabled:
            if (
                self.type != "join_live"
                or self.reason_code != "join_available"
                or self.action is None
            ):
                raise ValueError("enabled Join CTA requires one canonical action")
            return self
        if (
            self.type != "unavailable"
            or self.reason_code != "join_unavailable"
            or self.action is not None
        ):
            raise ValueError("unavailable Join CTA must not expose an action")
        return self


class ClassroomLifecycleState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    classroom_status: ClassroomLifecycleStatus
    state_code: ClassroomLifecycleStatus


class TeacherCourseFamilyOpenClassroomAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["open_classroom"] = "open_classroom"
    classroom_id: UUID


class TeacherCourseFamilyActivateClassroomAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["activate_classroom"] = "activate_classroom"
    course_family_id: UUID


TeacherCourseFamilyOperationalAction = Annotated[
    TeacherCourseFamilyOpenClassroomAction
    | TeacherCourseFamilyActivateClassroomAction,
    Field(discriminator="type"),
]


class TeacherCourseFamilyOperationalIndexItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_family_id: UUID
    name: str = Field(min_length=1)
    course_count: int = Field(ge=0)
    operational_state: TeacherCourseFamilyOperationalState
    classroom_id: UUID | None = None
    action: TeacherCourseFamilyOperationalAction | None = None

    @model_validator(mode="after")
    def _validate_operational_state_target(
        self,
    ) -> "TeacherCourseFamilyOperationalIndexItem":
        if self.operational_state == "existing_classroom":
            if self.classroom_id is None:
                raise ValueError("existing Classroom state requires classroom_id")
            if not isinstance(
                self.action, TeacherCourseFamilyOpenClassroomAction
            ) or self.action.classroom_id != self.classroom_id:
                raise ValueError(
                    "existing Classroom state requires matching Open action"
                )
        elif self.operational_state == "no_current_classroom":
            if self.classroom_id is not None:
                raise ValueError(
                    "only existing Classroom state may expose classroom_id"
                )
            if not isinstance(
                self.action, TeacherCourseFamilyActivateClassroomAction
            ) or self.action.course_family_id != self.course_family_id:
                raise ValueError(
                    "no current Classroom state requires matching Activate action"
                )
        elif self.classroom_id is not None or self.action is not None:
            raise ValueError("unavailable state must not expose identity or action")
        return self


class TeacherCourseFamilyOperationalIndexResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[TeacherCourseFamilyOperationalIndexItem] = Field(default_factory=list)


class ClassroomScheduleSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schedule_id: UUID
    classroom_id: UUID
    title: str | None = None
    description: str | None = None
    scheduled_start_at: datetime
    scheduled_end_at: datetime
    schedule_status: ClassroomScheduleStatus


class ClassroomSessionSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: UUID
    classroom_id: UUID
    schedule_id: UUID
    scheduled_start_at: datetime
    scheduled_end_at: datetime
    lifecycle_status: ClassroomSessionLifecycleStatus
    started_at: datetime | None = None
    ended_at: datetime | None = None
    cancelled_at: datetime | None = None
    latest_session_event_sequence: int | None = None


BookingCalendarViewMode = Literal["day", "week", "month"]
BookingCalendarOwnership = Literal["current_teacher", "other_teacher"]
BookingCalendarVisibilityLevel = Literal[
    "current_teacher_full",
    "other_teacher_planning",
]
BookingCalendarAdvisoryLevel = Literal[
    "not_evaluated",
    "normal",
    "adjacent",
    "overlapping",
    "global_teacher_awareness",
]


class BookingCalendarAdvisoryMetadata(BaseModel):
    """Passive placeholder for future advisory awareness projection data."""

    model_config = ConfigDict(extra="forbid")

    awareness_level: BookingCalendarAdvisoryLevel = "not_evaluated"
    reason_code: str = Field(
        default="booking_calendar.advisory.not_evaluated",
        pattern=r"^[a-z0-9_.:-]+$",
        max_length=128,
    )
    recommendation_code: str | None = Field(
        default=None,
        pattern=r"^[a-z0-9_.:-]+$",
        max_length=128,
    )
    related_booking_ids: list[UUID] = Field(default_factory=list)


class BookingCalendarBlock(BaseModel):
    """Backend-owned read projection for one schedule-backed booking block."""

    model_config = ConfigDict(extra="forbid")

    booking_id: UUID
    classroom_id: UUID
    teacher_id: UUID
    ownership: BookingCalendarOwnership
    scheduled_start_at: datetime
    scheduled_end_at: datetime
    duration_minutes: int = Field(ge=1, le=1440)
    booking_status: ClassroomScheduleStatus
    visibility_level: BookingCalendarVisibilityLevel
    advisory: BookingCalendarAdvisoryMetadata = Field(
        default_factory=BookingCalendarAdvisoryMetadata
    )

    @model_validator(mode="after")
    def _validate_booking_block(self) -> "BookingCalendarBlock":
        if self.scheduled_start_at >= self.scheduled_end_at:
            raise ValueError("Booking Calendar block start must be before end")
        if (
            self.ownership == "current_teacher"
            and self.visibility_level != "current_teacher_full"
        ):
            raise ValueError("current teacher bookings require full visibility")
        if (
            self.ownership == "other_teacher"
            and self.visibility_level != "other_teacher_planning"
        ):
            raise ValueError("other teacher bookings require planning visibility")
        return self


class BookingCalendarProjection(BaseModel):
    """Backend-owned read projection for day, week, and month calendar views."""

    model_config = ConfigDict(extra="forbid")

    view_mode: BookingCalendarViewMode
    range_start_at: datetime
    range_end_at: datetime
    bookings: list[BookingCalendarBlock] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_calendar_range(self) -> "BookingCalendarProjection":
        if self.range_start_at >= self.range_end_at:
            raise ValueError("Booking Calendar range start must be before end")
        return self


ClassroomAccessRole = Literal["teacher", "learner"]
ClassroomAccessAuthoritySource = Literal[
    "none",
    "app_entry_authority",
    "course_family_classroom_identity",
    "classroom_lifecycle",
    "classroom_participant_state",
    "teacher_rights_course_family_ownership",
    "course_access",
    "registered_lesson_invitation",
]


class ClassroomAccessDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    allowed: bool
    role: ClassroomAccessRole | None = None
    reason_code: str = Field(pattern=r"^[a-z0-9_.:-]+$", max_length=128)
    authority_source: ClassroomAccessAuthoritySource


class ClassroomAuthorizedCourse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_id: UUID
    slug: str = Field(min_length=1)
    title: str
    group_position: int
    progression_label: str = Field(min_length=1)
    entry: CourseEntrySummary
    access_source: Literal["course_access"] = "course_access"


class ClassroomAccessResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    classroom_id: UUID
    course_group_id: UUID
    access: ClassroomAccessDecision


ClassroomTeacherBoardState = Literal["empty", "published", "hidden"]
ClassroomTeacherBoardVisibility = Literal["visible", "hidden"]
ClassroomTeacherBoardReasonCode = Literal[
    "teacher_board_empty",
    "teacher_board_published",
    "teacher_board_hidden",
]


class ClassroomTeacherBoardAvatarProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str = Field(min_length=1)

    @field_validator("url")
    @classmethod
    def _validate_url(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("teacher avatar url is required")
        return normalized


class ClassroomTeacherBoardTeacherProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    display_name: str = Field(min_length=1)
    avatar: ClassroomTeacherBoardAvatarProjection | None = None

    @field_validator("display_name")
    @classmethod
    def _validate_display_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("teacher display name is required")
        return normalized


class ClassroomTeacherBoardProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: ClassroomTeacherBoardState
    visibility: ClassroomTeacherBoardVisibility
    reason_code: ClassroomTeacherBoardReasonCode
    message: str | None = None
    effective_version: int | None = None
    published_at: datetime | None = None
    teacher: ClassroomTeacherBoardTeacherProjection | None = None

    @model_validator(mode="after")
    def _validate_state_payload(self) -> "ClassroomTeacherBoardProjection":
        if self.state == "empty":
            if (
                self.visibility != "visible"
                or self.reason_code != "teacher_board_empty"
                or self.message is not None
                or self.effective_version is not None
                or self.published_at is not None
                or self.teacher is not None
            ):
                raise ValueError("empty Teacher Board must not expose published state")
            return self

        if self.effective_version is None or self.published_at is None:
            raise ValueError("published Teacher Board state requires effective version")
        if self.state == "published":
            if self.visibility != "visible":
                raise ValueError("published Teacher Board must be visible")
            if self.reason_code != "teacher_board_published":
                raise ValueError("published Teacher Board reason mismatch")
            if self.message is None or not self.message.strip():
                raise ValueError("published Teacher Board requires message")
            if self.teacher is None:
                raise ValueError("published Teacher Board requires teacher identity")
            return self

        if self.visibility != "hidden":
            raise ValueError("hidden Teacher Board must be hidden")
        if self.reason_code != "teacher_board_hidden":
            raise ValueError("hidden Teacher Board reason mismatch")
        if self.message is not None:
            raise ValueError("hidden Teacher Board must not expose message")
        if self.teacher is not None:
            raise ValueError("hidden Teacher Board must not expose teacher identity")
        return self


class StudioTeacherBoardPublishRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1, max_length=2000)
    visibility: ClassroomTeacherBoardVisibility = "visible"

    @field_validator("message")
    @classmethod
    def _validate_message(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("message is required")
        return normalized


class StudioTeacherBoardPublishResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    teacher_board: ClassroomTeacherBoardProjection


class StudioTeacherBoardRemoveResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    teacher_board: ClassroomTeacherBoardProjection


ClassroomNextGatheringState = Literal[
    "empty",
    "scheduled",
    "held",
    "cancelled",
    "unavailable",
]
ClassroomNextGatheringVisibility = Literal["visible"]
ClassroomNextGatheringReasonCode = Literal[
    "next_gathering_empty",
    "next_gathering_scheduled",
    "next_gathering_held",
    "next_gathering_cancelled",
    "next_gathering_live_transition_deferred",
    "next_gathering_unavailable",
]

StudioClassroomLiveAction = Literal[
    "prepare_live",
    "start_live",
    "end_live",
    "abort_live",
]
StudioClassroomRecordingAction = Literal[
    "start_recording",
    "retry_recording",
    "stop_recording",
    "withdraw_recording",
]


class ClassroomNextGatheringProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    all_registered_accounts: bool = False
    state: ClassroomNextGatheringState
    visibility: ClassroomNextGatheringVisibility
    reason_code: ClassroomNextGatheringReasonCode
    gathering_id: UUID | None = None
    title: str | None = None
    description: str | None = None
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    countdown_seconds: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _validate_state_payload(self) -> "ClassroomNextGatheringProjection":
        has_gathering_payload = (
            self.gathering_id is not None
            or self.title is not None
            or self.description is not None
            or self.starts_at is not None
            or self.ends_at is not None
            or self.countdown_seconds is not None
        )
        if self.state == "empty":
            if self.reason_code != "next_gathering_empty" or has_gathering_payload:
                raise ValueError("empty Next Gathering must not expose schedule state")
            return self

        if self.gathering_id is None or self.starts_at is None or self.ends_at is None:
            raise ValueError("Next Gathering state requires gathering timing")
        if self.starts_at >= self.ends_at:
            raise ValueError("Next Gathering starts_at must be before ends_at")

        if self.state == "scheduled":
            if self.reason_code != "next_gathering_scheduled":
                raise ValueError("scheduled Next Gathering reason mismatch")
            if self.countdown_seconds is None:
                raise ValueError("scheduled Next Gathering requires countdown")
            return self

        if self.state == "cancelled":
            if self.reason_code != "next_gathering_cancelled":
                raise ValueError("cancelled Next Gathering reason mismatch")
            if self.countdown_seconds is not None:
                raise ValueError("cancelled Next Gathering must not expose countdown")
            return self

        # A lesson that has been held. There is nothing left to count down to,
        # and a countdown here would be the old bug wearing a new state name.
        if self.state == "held":
            if self.reason_code != "next_gathering_held":
                raise ValueError("held Next Gathering reason mismatch")
            if self.countdown_seconds is not None:
                raise ValueError("held Next Gathering must not expose countdown")
            return self

        if self.reason_code not in {
            "next_gathering_live_transition_deferred",
            "next_gathering_unavailable",
        }:
            raise ValueError("unavailable Next Gathering reason mismatch")
        if self.countdown_seconds is not None:
            raise ValueError("unavailable Next Gathering must not expose countdown")
        return self


class LearnerClassroomGatheringProjectionItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    gathering_id: UUID
    classroom_id: UUID
    title: str = Field(min_length=1, max_length=140)
    description: str | None = Field(default=None, max_length=1200)
    starts_at: datetime
    ends_at: datetime
    lifecycle_status: Literal["scheduled", "cancelled"]
    visibility_status: Literal["visible"]
    # Derived from the session, never carried by the Gathering row — Option B,
    # `repositories/gathering_lifecycle_derivation`. Defaults false so a caller
    # that has not read the derivation cannot silently claim a lesson was held.
    has_begun: bool = False
    # The second question to the same mechanism: is it running *right now*.
    # `has_begun` alone cannot separate a lesson under way from one that is
    # over, and those are two different things to show a learner.
    is_live_now: bool = False
    resolution_id: UUID
    classroom_eligibility_id: UUID
    learner_eligibility_id: UUID
    resolved_at: datetime

    @model_validator(mode="after")
    def _validate_learner_classroom_gathering_projection(
        self,
    ) -> "LearnerClassroomGatheringProjectionItem":
        if self.starts_at >= self.ends_at:
            raise ValueError("Learner Classroom Gathering projection timing mismatch")
        return self


class SharedGatheringBroadcastProjectionItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    broadcast_id: UUID
    gathering_id: UUID
    classroom_id: UUID
    source_classroom_id: UUID | None = None
    starts_at: datetime
    ends_at: datetime
    gathering_lifecycle_status: Literal["scheduled", "cancelled", "archived"]
    gathering_visibility_status: Literal["visible", "hidden"]
    schedule_status: Literal["draft", "scheduled", "cancelled"] | None = None
    session_lifecycle_status: ClassroomSessionLifecycleStatus | None = None
    resolution_id: UUID | None = None
    classroom_eligibility_id: UUID | None = None
    learner_eligibility_id: UUID | None = None
    resolved_at: datetime | None = None

    @model_validator(mode="after")
    def _validate_shared_broadcast_projection(
        self,
    ) -> "SharedGatheringBroadcastProjectionItem":
        if self.broadcast_id != self.gathering_id:
            raise ValueError("Shared Gathering Broadcast identity must be singular")
        if self.starts_at >= self.ends_at:
            raise ValueError("Shared Gathering Broadcast timing mismatch")
        return self


RecordingArtifactStatus = Literal[
    "candidate",
    "promotion_requested",
    "promotion_processing",
    "promotion_failed",
    "promoted",
    "review_pending",
    "approved",
    "rejected",
    "hidden",
    "archived",
    "removed",
]
RecordingArtifactPromotionStatus = Literal[
    "not_requested",
    "requested",
    "processing",
    "failed",
    "completed",
]
RecordingArtifactReviewStatus = Literal["review_pending", "approved", "rejected"]
RecordingArtifactModerationStatus = Literal["pending", "approved", "blocked"]
RecordingArtifactRetentionStatus = Literal[
    "active",
    "retention_locked",
    "archived",
    "removed",
]

CanonicalRecordingLifecycleState = Literal[
    "start_requested",
    "active",
    "stop_requested",
    "finalizing",
    "reconciliation_required",
    "completed",
    "failed",
    "cancelled",
]


class GatheringRecordingLineageProjectionItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recording_lineage_id: UUID
    gathering_id: UUID
    classroom_id: UUID
    source_classroom_id: UUID | None = None
    resolution_id: UUID | None = None
    classroom_eligibility_id: UUID | None = None
    learner_eligibility_id: UUID | None = None
    recording_id: UUID | None = None
    recording_status: CanonicalRecordingLifecycleState | None = None
    recording_reason_code: str | None = Field(
        default=None,
        pattern=r"^[a-z0-9_.:-]+$",
        max_length=128,
    )
    artifact_status: RecordingArtifactStatus | None = None
    promotion_status: RecordingArtifactPromotionStatus | None = None
    review_status: RecordingArtifactReviewStatus | None = None
    moderation_status: RecordingArtifactModerationStatus | None = None
    retention_status: RecordingArtifactRetentionStatus | None = None
    media_state: str | None = Field(default=None, max_length=64)
    recording_artifact_chain_count: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def _validate_recording_lineage_projection(
        self,
    ) -> "GatheringRecordingLineageProjectionItem":
        if self.recording_lineage_id != self.gathering_id:
            raise ValueError("Gathering Recording lineage identity must be singular")
        if self.recording_id is None:
            has_artifact_state = (
                self.artifact_status is not None
                or self.promotion_status is not None
                or self.review_status is not None
                or self.moderation_status is not None
                or self.retention_status is not None
                or self.media_state is not None
                or self.recording_artifact_chain_count > 0
            )
            if (
                self.recording_status is not None
                or has_artifact_state
            ):
                raise ValueError("Recording control absence must not expose runtime")
            return self
        if self.recording_status is None:
            raise ValueError("Recording lineage requires canonical runtime")
        return self


ClassroomLiveState = Literal[
    "unavailable",
    "scheduled",
    "preparing",
    "opening",
    "live",
    "ending",
    "ended",
    "cancelled",
]
ClassroomLiveVisibility = Literal["visible"]
ClassroomLiveReasonCode = Literal[
    "live_unavailable",
    "live_scheduled",
    "live_preparing",
    "live_opening",
    "live_active",
    "live_ending",
    "live_overtime_closure_pending",
    "live_ended",
    "live_cancelled",
]


class ClassroomLiveProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: ClassroomLiveState
    visibility: ClassroomLiveVisibility = "visible"
    reason_code: ClassroomLiveReasonCode
    gathering_id: UUID | None = None
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    allowed_actions: list[StudioClassroomLiveAction] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_state_payload(self) -> "ClassroomLiveProjection":
        reasons_by_state = {
            "unavailable": {"live_unavailable"},
            "scheduled": {"live_scheduled"},
            "preparing": {"live_preparing"},
            "opening": {"live_opening"},
            "live": {"live_active"},
            "ending": {"live_ending", "live_overtime_closure_pending"},
            "ended": {"live_ended"},
            "cancelled": {"live_cancelled"},
        }
        if self.reason_code not in reasons_by_state[self.state]:
            raise ValueError("Live Projection reason mismatch")

        has_lifecycle_payload = (
            self.gathering_id is not None
            or self.starts_at is not None
            or self.ends_at is not None
        )
        if self.state == "unavailable":
            if has_lifecycle_payload:
                raise ValueError(
                    "unavailable Live Projection must not expose lifecycle state"
                )
            return self

        if self.gathering_id is None or self.starts_at is None or self.ends_at is None:
            raise ValueError("Live Projection state requires gathering timing")
        if self.starts_at >= self.ends_at:
            raise ValueError("Live Projection starts_at must be before ends_at")
        return self


class ClassroomIdentityProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_family_name: str = Field(min_length=1, max_length=200)

    @field_validator("course_family_name")
    @classmethod
    def _validate_course_family_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Course Family name is required")
        return normalized


ClassroomTimelyAreaVisibility = Literal["visible", "hidden"]
ClassroomTimelyAreaReasonCode = Literal[
    "timely_area.live_opening",
    "timely_area.live_active",
    "timely_area.live_ending",
    "timely_area.upcoming_gathering",
    "timely_area.held_gathering",
    "timely_area.no_current_event",
]
ClassroomTimelyEventKind = Literal["live", "next_gathering"]
ClassroomTimelyEventState = Literal[
    "opening",
    "live",
    "ending",
    "scheduled",
    "held",
]


class ClassroomTimelyEventProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_kind: ClassroomTimelyEventKind
    state: ClassroomTimelyEventState
    title: str = Field(min_length=1, max_length=160)
    subtitle: str | None = Field(default=None, max_length=240)

    @field_validator("title", "subtitle")
    @classmethod
    def _validate_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            raise ValueError("Timely Area text must not be empty")
        return normalized

    @model_validator(mode="after")
    def _validate_kind_state(self) -> "ClassroomTimelyEventProjection":
        if self.event_kind == "live" and self.state not in {"opening", "live", "ending"}:
            raise ValueError("live Timely Area events require an active live state")
        if self.event_kind == "next_gathering" and self.state not in {
            "scheduled",
            "held",
        }:
            raise ValueError(
                "Next Gathering Timely Area events require scheduled or held state"
            )
        return self


class ClassroomTimelyAreaProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    visibility: ClassroomTimelyAreaVisibility
    reason_code: ClassroomTimelyAreaReasonCode
    event: ClassroomTimelyEventProjection | None = None

    @model_validator(mode="after")
    def _validate_visibility_event(self) -> "ClassroomTimelyAreaProjection":
        if self.visibility == "hidden":
            if self.reason_code != "timely_area.no_current_event":
                raise ValueError("hidden Timely Area requires no-current-event reason")
            if self.event is not None:
                raise ValueError("hidden Timely Area must not expose an event")
            return self

        if self.event is None:
            raise ValueError("visible Timely Area requires an event")
        expected_reason = {
            ("live", "opening"): "timely_area.live_opening",
            ("live", "live"): "timely_area.live_active",
            ("live", "ending"): "timely_area.live_ending",
            ("next_gathering", "scheduled"): "timely_area.upcoming_gathering",
            ("next_gathering", "held"): "timely_area.held_gathering",
        }[(self.event.event_kind, self.event.state)]
        if self.reason_code != expected_reason:
            raise ValueError("Timely Area reason mismatch")
        return self


ClassroomWaitingRoomState = Literal["waiting", "ready", "unavailable"]
ClassroomWaitingRoomReasonCode = Literal[
    "classroom.waiting_room.waiting",
    "classroom.waiting_room.ready",
    "classroom.waiting_room.unavailable",
]
ClassroomWaitingRoomVisibility = Literal["visible"]
ClassroomWaitingRoomReadinessState = Literal["waiting", "ready", "unavailable"]


class ClassroomWaitingRoomReadinessItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: ClassroomWaitingRoomReadinessState
    reason_code: str = Field(pattern=r"^classroom\.waiting_room\.[a-z0-9_.:-]+$")
    label: str = Field(min_length=1, max_length=120)
    detail: str | None = Field(default=None, max_length=240)

    @field_validator("label", "detail")
    @classmethod
    def _validate_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            raise ValueError("Waiting Room label text must not be empty")
        return normalized


ClassroomRoomOccupancyState = Literal["counted", "unknown", "absent"]
ClassroomRoomOccupancyReasonCode = Literal[
    "room_occupancy_counted",
    "room_occupancy_provider_unreachable",
    "room_occupancy_room_unmapped",
    "room_occupancy_no_live_session",
]


class ClassroomRoomOccupancyProjection(BaseModel):

    model_config = ConfigDict(extra="forbid")

    state: ClassroomRoomOccupancyState
    reason_code: ClassroomRoomOccupancyReasonCode
    label: str = Field(min_length=1, max_length=120)
    learner_count: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _validate_occupancy(self) -> "ClassroomRoomOccupancyProjection":
        if self.state == "counted":
            if self.learner_count is None:
                raise ValueError("counted room occupancy requires a learner count")
            if self.reason_code != "room_occupancy_counted":
                raise ValueError("counted room occupancy reason mismatch")
            return self
        if self.learner_count is not None:
            raise ValueError(
                "room occupancy may not report a count outside the counted state"
            )
        if self.reason_code == "room_occupancy_counted":
            raise ValueError("only counted room occupancy may claim the counted reason")
        return self


class ClassroomWaitingRoomParticipantReadiness(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: ClassroomWaitingRoomReadinessState
    reason_code: str = Field(
        pattern=r"^classroom\.waiting_room\.participants\.[a-z0-9_.:-]+$"
    )
    label: str = Field(min_length=1, max_length=120)
    detail: str | None = Field(default=None, max_length=240)
    expected_count: int = Field(ge=0)
    joined_count: int = Field(ge=0)
    ready_count: int = Field(ge=0)
    waiting_count: int = Field(ge=0)
    pending_count: int = Field(ge=0)

    @field_validator("label", "detail")
    @classmethod
    def _validate_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            raise ValueError("Waiting Room participant text must not be empty")
        return normalized

    @model_validator(mode="after")
    def _validate_counts(self) -> "ClassroomWaitingRoomParticipantReadiness":
        if self.joined_count > self.expected_count:
            raise ValueError("joined participants cannot exceed expected participants")
        if self.ready_count > self.expected_count:
            raise ValueError("ready participants cannot exceed expected participants")
        if self.waiting_count > self.expected_count:
            raise ValueError("waiting participants cannot exceed expected participants")
        if self.pending_count > self.expected_count:
            raise ValueError("pending participants cannot exceed expected participants")
        if self.state == "ready" and self.ready_count != self.expected_count:
            raise ValueError(
                "ready participant state requires all expected participants ready"
            )
        return self


class ClassroomWaitingRoomProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: ClassroomWaitingRoomState
    visibility: ClassroomWaitingRoomVisibility = "visible"
    reason_code: ClassroomWaitingRoomReasonCode
    label: str = Field(min_length=1, max_length=120)
    summary: str | None = Field(default=None, max_length=280)
    teacher: ClassroomWaitingRoomReadinessItem
    gathering: ClassroomWaitingRoomReadinessItem
    live: ClassroomWaitingRoomReadinessItem
    participants: ClassroomWaitingRoomParticipantReadiness

    @field_validator("label", "summary")
    @classmethod
    def _validate_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            raise ValueError("Waiting Room text must not be empty")
        return normalized

    @model_validator(mode="after")
    def _validate_projection_state(self) -> "ClassroomWaitingRoomProjection":
        reason_by_state: dict[str, str] = {
            "waiting": "classroom.waiting_room.waiting",
            "ready": "classroom.waiting_room.ready",
            "unavailable": "classroom.waiting_room.unavailable",
        }
        if self.reason_code != reason_by_state[self.state]:
            raise ValueError("Waiting Room reason mismatch")
        if self.state == "ready":
            readiness = (
                self.teacher.state,
                self.gathering.state,
                self.live.state,
                self.participants.state,
            )
            if any(state != "ready" for state in readiness):
                raise ValueError("ready Waiting Room requires ready readiness items")
        return self


StudioClassroomRecordingStatus = Literal[
    "available",
    "unavailable",
    "starting",
    "recording",
    "stopping",
    "finalizing",
    "completed",
    "failed",
    "cancelled",
    "support_required",
]


ClassroomRecordingVisibility = Literal["visible"]


class ClassroomRecordingProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: StudioClassroomRecordingStatus
    visibility: ClassroomRecordingVisibility = "visible"
    reason_code: str = Field(
        pattern=r"^[a-z0-9_.:-]+$",
        max_length=128,
    )


class StudioClassroomRecordingControlProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    classroom_id: UUID
    gathering_id: UUID
    recording_status: StudioClassroomRecordingStatus
    allowed_actions: list[StudioClassroomRecordingAction] = Field(default_factory=list)
    reason_code: str | None = Field(
        default=None,
        pattern=r"^[a-z0-9_.:-]+$",
        max_length=128,
    )

    @model_validator(mode="after")
    def _validate_allowed_actions(self) -> "StudioClassroomRecordingControlProjection":
        allowed_by_status: dict[str, set[str]] = {
            "available": {"start_recording"},
            "unavailable": set(),
            "starting": {
                "retry_recording",
                "stop_recording",
                "withdraw_recording",
            },
            "recording": {"stop_recording"},
            "stopping": set(),
            "finalizing": set(),
            "completed": set(),
            "failed": set(),
            "cancelled": set(),
            "support_required": set(),
        }
        if not set(self.allowed_actions).issubset(
            allowed_by_status[self.recording_status]
        ):
            raise ValueError("Recording allowed actions do not match status")
        return self


class ClassroomProviderTokenResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: Literal["livekit"]
    token_type: Literal["provider_transport"] = "provider_transport"
    token: str = Field(min_length=1)
    ws_url: str = Field(min_length=1)
    expires_at: datetime
    role: Literal["host", "participant"]

    @field_validator("ws_url")
    @classmethod
    def _validate_ws_url(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized.startswith("wss://"):
            raise ValueError("provider ws_url must use wss")
        return normalized


class ClassroomLiveConversationSocketTicketResponse(BaseModel):

    model_config = ConfigDict(extra="forbid")

    token_type: Literal["conversation_socket"] = "conversation_socket"
    ticket: str = Field(min_length=1)
    expires_at: datetime


ClassroomLiveJoinFunnelEventType = Literal[
    "join_requested",
    "join_blocked",
    "token_issued",
    "token_denied",
    "transport_connected",
    "runtime_failed",
]


class ClassroomLiveJoinFunnelEvent(BaseModel):

    model_config = ConfigDict(extra="forbid")

    funnel_event: ClassroomLiveJoinFunnelEventType
    audience: Literal["teacher", "learner"]
    # Correlates the two edges of one attempt. Client-generated and opaque; it
    # identifies an attempt, never a person.
    attempt_id: str = Field(pattern=r"^[A-Za-z0-9_.:-]+$", max_length=64)
    gathering_id: UUID | None = None
    live_state: str | None = Field(
        default=None, pattern=r"^[a-z_]+$", max_length=32
    )
    can_join_live: bool | None = None
    transport_phase: str | None = Field(
        default=None, pattern=r"^[A-Za-z0-9_.:-]+$", max_length=48
    )
    failure_reason_code: str | None = Field(
        default=None, pattern=r"^[A-Za-z0-9_.:-]+$", max_length=128
    )
    failure_kind: str | None = Field(
        default=None, pattern=r"^[A-Za-z0-9_.:-]+$", max_length=64
    )
    failure_class: str | None = Field(
        default=None, pattern=r"^[A-Za-z0-9_.:<>-]+$", max_length=64
    )
    http_status_class: Literal["2xx", "3xx", "4xx", "5xx"] | None = None
    duration_ms: int | None = Field(default=None, ge=0, le=86_400_000)

    @model_validator(mode="after")
    def _validate_event_payload(self) -> "ClassroomLiveJoinFunnelEvent":
        if self.funnel_event == "token_denied" and self.http_status_class is None:
            raise ValueError("token_denied requires http_status_class")
        if self.funnel_event == "runtime_failed" and not (
            self.failure_reason_code or self.failure_kind or self.failure_class
        ):
            raise ValueError("runtime_failed requires a failure descriptor")
        return self


class ClassroomLiveJoinFunnelAck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recorded: bool = True


ClassroomConversationState = Literal["empty", "active"]
ClassroomConversationVisibility = Literal["visible"]
ClassroomConversationReasonCode = Literal[
    "conversation_empty",
    "conversation_active",
]
ClassroomConversationLifecycleStatus = Literal["active"]
ClassroomConversationMessageLifecycle = Literal[
    "accepted",
    "hidden",
    "redacted",
    "deleted",
    "restored",
]
ClassroomConversationMessageVisibility = Literal[
    "visible",
    "teacher_only",
    "redacted",
    "deleted",
]


class ClassroomConversationSummaryProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: ClassroomConversationState
    visibility: ClassroomConversationVisibility = "visible"
    reason_code: ClassroomConversationReasonCode
    conversation_id: UUID
    root_thread_id: UUID
    lifecycle_status: ClassroomConversationLifecycleStatus = "active"
    unread_count: int = Field(ge=0)
    latest_message_sequence: int | None = Field(default=None, ge=1)
    pinned_count: int = Field(ge=0)

    @model_validator(mode="after")
    def _validate_summary_state(self) -> "ClassroomConversationSummaryProjection":
        if self.state == "empty":
            if (
                self.reason_code != "conversation_empty"
                or self.unread_count != 0
                or self.latest_message_sequence is not None
                or self.pinned_count != 0
            ):
                raise ValueError("empty Conversation summary must not expose activity")
            return self

        if self.reason_code != "conversation_active":
            raise ValueError("active Conversation summary reason mismatch")
        if self.latest_message_sequence is None:
            raise ValueError("active Conversation summary requires latest message")
        return self


ClassroomLiveConversationAuthoringState = Literal["available", "read_only"]


class ClassroomLiveConversationAuthoringProjection(BaseModel):

    model_config = ConfigDict(extra="forbid")

    state: ClassroomLiveConversationAuthoringState
    reason_code: str = Field(pattern=r"^[a-z0-9_.:-]+$", max_length=128)
    authority_source: str = Field(pattern=r"^[a-z0-9_.:-]+$", max_length=128)
    message: str | None = None

    @model_validator(mode="after")
    def _validate_authoring_projection(
        self,
    ) -> "ClassroomLiveConversationAuthoringProjection":
        if self.state == "read_only":
            if self.message is None or not self.message.strip():
                raise ValueError(
                    "read-only authoring state requires an honest backend message"
                )
            return self
        if self.message is not None:
            raise ValueError("available authoring state carries no message")
        return self


ClassroomLiveConversationModerationState = Literal["available", "unavailable"]


class ClassroomLiveConversationModerationProjection(BaseModel):

    model_config = ConfigDict(extra="forbid")

    state: ClassroomLiveConversationModerationState
    reason_code: str = Field(pattern=r"^[a-z0-9_.:-]+$", max_length=128)
    authority_source: str = Field(pattern=r"^[a-z0-9_.:-]+$", max_length=128)


class ClassroomConversationAuthorDisplayProjection(BaseModel):

    model_config = ConfigDict(extra="forbid")

    display_name: str = Field(min_length=1)
    avatar_url: str | None = None

    @field_validator("display_name")
    @classmethod
    def _validate_display_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("author display name is required")
        return normalized


class ClassroomConversationMessageProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message_id: UUID
    thread_id: UUID
    message_sequence: int = Field(ge=1)
    author_subject_id: UUID | None = None
    author_state: Literal["active", "tombstoned"] = "active"
    author_display: ClassroomConversationAuthorDisplayProjection
    lifecycle_status: ClassroomConversationMessageLifecycle
    visibility: ClassroomConversationMessageVisibility
    message_body: str | None = None
    pinned: bool = False
    created_at: datetime
    updated_at: datetime

    @model_validator(mode="after")
    def _validate_message_projection(self) -> "ClassroomConversationMessageProjection":
        # A tombstoned author is a deleted account, and a projection is one of
        # the places their identity could leak back out. The anchor is already
        # dropped upstream; this states the same thing as a shape, so no author
        # display carrying an avatar can be constructed for one at all.
        if self.author_state == "tombstoned":
            if self.author_subject_id is not None:
                raise ValueError("tombstoned Conversation authors expose no subject")
            if self.author_display.avatar_url is not None:
                raise ValueError("tombstoned Conversation authors expose no avatar")

        if self.lifecycle_status in {"accepted", "restored"}:
            if self.visibility != "visible":
                raise ValueError("accepted Conversation messages must be visible")
            if self.message_body is None or not self.message_body.strip():
                raise ValueError("visible Conversation messages require body")
            return self

        if self.lifecycle_status == "hidden":
            if self.visibility != "teacher_only":
                raise ValueError("hidden Conversation messages must be teacher-only")
            if self.message_body is None or not self.message_body.strip():
                raise ValueError("hidden teacher projection requires body")
            return self

        if self.lifecycle_status == "redacted":
            if self.visibility != "redacted" or self.message_body is not None:
                raise ValueError("redacted Conversation messages must not expose body")
            return self

        if self.visibility != "deleted" or self.message_body is not None:
            raise ValueError("deleted Conversation messages must not expose body")
        return self


class ClassroomConversationProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: ClassroomConversationSummaryProjection
    messages: list[ClassroomConversationMessageProjection]
    pinned_messages: list[ClassroomConversationMessageProjection]

    @model_validator(mode="after")
    def _validate_projection(self) -> "ClassroomConversationProjection":
        if self.summary.state == "empty" and (self.messages or self.pinned_messages):
            raise ValueError("empty Conversation must not expose messages")
        pinned_ids = {message.message_id for message in self.pinned_messages}
        message_ids = {message.message_id for message in self.messages}
        if not pinned_ids.issubset(message_ids):
            raise ValueError("pinned messages must be part of the projection")
        if any(message.pinned is False for message in self.pinned_messages):
            raise ValueError("pinned projection requires pinned messages")
        return self


class ClassroomConversationPostMessageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message_body: str = Field(min_length=1, max_length=4000)

    @field_validator("message_body")
    @classmethod
    def _validate_message_body(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("message_body is required")
        return normalized


class ClassroomConversationMessageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    conversation: ClassroomConversationProjection
    message: ClassroomConversationMessageProjection


class ClassroomConversationReadStateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    through_message_id: UUID | None = None


class ClassroomConversationReadStateResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    conversation: ClassroomConversationProjection
    last_read_message_sequence: int = Field(ge=0)


class ClassroomConversationReasonRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason_code: str | None = Field(
        default=None,
        pattern=r"^[a-z0-9_.:-]+$",
        max_length=128,
    )

    @field_validator("reason_code")
    @classmethod
    def _validate_reason_code(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            raise ValueError("reason_code must not be empty")
        if normalized != normalized.lower():
            raise ValueError("reason_code must be lowercase")
        return normalized


ClassroomCourseMaterialState = Literal["empty", "available"]
ClassroomCourseMaterialVisibility = Literal["visible"]
ClassroomCourseMaterialReasonCode = Literal[
    "course_material_empty",
    "course_material_available",
]
ClassroomCourseMaterialMediaType = Literal["audio", "image", "video", "document"]


class ClassroomCourseMaterialItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    material_id: UUID
    version_id: UUID
    title: str = Field(max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    group_label: str | None = Field(default=None, max_length=128)
    display_order: int = Field(ge=0)
    media_type: ClassroomCourseMaterialMediaType
    download_endpoint: str
    unread: bool
    effective_version: int = Field(ge=1)
    published_at: datetime

    @field_validator("title")
    @classmethod
    def _validate_title(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Course Material title is required")
        return normalized

    @field_validator("description", "group_label")
    @classmethod
    def _validate_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        return normalized or None

    @field_validator("download_endpoint")
    @classmethod
    def _validate_download_endpoint(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Course Material download endpoint is required")
        lowered = normalized.lower()
        if lowered.startswith(("http://", "https://")):
            raise ValueError("Course Material must not expose provider URLs")
        if any(fragment in lowered for fragment in ("storage", "supabase", "object/")):
            raise ValueError("Course Material must not expose storage URLs")
        if "/course-material/" not in normalized:
            raise ValueError("Course Material download endpoint must be canonical")
        return normalized


class ClassroomCourseMaterialProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: ClassroomCourseMaterialState
    visibility: ClassroomCourseMaterialVisibility = "visible"
    reason_code: ClassroomCourseMaterialReasonCode
    items: list[ClassroomCourseMaterialItem]
    unread_count: int = Field(ge=0)

    @model_validator(mode="after")
    def _validate_projection_state(self) -> "ClassroomCourseMaterialProjection":
        if self.state == "empty":
            if (
                self.reason_code != "course_material_empty"
                or self.items
                or self.unread_count != 0
            ):
                raise ValueError("empty Course Material must not expose items")
            return self

        if self.reason_code != "course_material_available":
            raise ValueError("available Course Material reason mismatch")
        if not self.items:
            raise ValueError("available Course Material requires items")
        unread_count = len([item for item in self.items if item.unread])
        if self.unread_count != unread_count:
            raise ValueError("Course Material unread count mismatch")
        return self


class StudioCourseMaterialPublishRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    material_id: UUID | None = None
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    group_label: str | None = Field(default=None, max_length=128)
    display_order: int = Field(default=0, ge=0)
    visibility: Literal["visible", "hidden"] = "visible"
    media_asset_id: UUID

    @field_validator("title")
    @classmethod
    def _validate_title(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("title is required")
        return normalized

    @field_validator("description", "group_label")
    @classmethod
    def _validate_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        return normalized or None


class StudioCourseMaterialPublishResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_material: ClassroomCourseMaterialProjection


class StudioCourseMaterialUploadUrlRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    media_type: ClassroomCourseMaterialMediaType
    filename: str = Field(min_length=1, max_length=512)
    mime_type: str = Field(min_length=1, max_length=255)
    size_bytes: int = Field(ge=1)

    @field_validator("filename", "mime_type")
    @classmethod
    def _validate_required_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("upload field is required")
        return normalized


class StudioCourseMaterialUploadUrlResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    media_asset_id: UUID
    asset_state: Literal["pending_upload"]
    upload_session_id: UUID
    upload_endpoint: str
    upload_method: Literal["PUT"]
    upload_headers: dict[str, str]
    expires_at: datetime
    completion_endpoint: str

    @field_validator("upload_endpoint", "completion_endpoint")
    @classmethod
    def _validate_backend_endpoint(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Course Material upload endpoint is required")
        lowered = normalized.lower()
        if lowered.startswith(("http://", "https://")):
            raise ValueError("Course Material upload must use backend endpoint")
        if any(fragment in lowered for fragment in ("storage", "supabase", "object/")):
            raise ValueError("Course Material upload must not expose storage URLs")
        return normalized


StudioCourseMaterialTeacherState = Literal["empty", "available"]
StudioCourseMaterialTeacherReasonCode = Literal[
    "course_material_teacher_empty",
    "course_material_teacher_available",
]
StudioCourseMaterialTeacherVisibility = Literal["visible", "hidden"]
StudioCourseMaterialTeacherStatus = Literal["active", "archived"]


class StudioCourseMaterialTeacherItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    material_id: UUID
    version_id: UUID
    title: str = Field(max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    group_label: str | None = Field(default=None, max_length=128)
    display_order: int = Field(ge=0)
    visibility: StudioCourseMaterialTeacherVisibility
    material_status: StudioCourseMaterialTeacherStatus
    media_type: ClassroomCourseMaterialMediaType
    effective_version: int = Field(ge=1)
    published_at: datetime

    @field_validator("title")
    @classmethod
    def _validate_title(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Course Material title is required")
        return normalized

    @field_validator("description", "group_label")
    @classmethod
    def _validate_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        return normalized or None


class StudioCourseMaterialTeacherProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: StudioCourseMaterialTeacherState
    reason_code: StudioCourseMaterialTeacherReasonCode
    items: list[StudioCourseMaterialTeacherItem]

    @model_validator(mode="after")
    def _validate_projection_state(self) -> "StudioCourseMaterialTeacherProjection":
        if self.state == "empty":
            if self.reason_code != "course_material_teacher_empty" or self.items:
                raise ValueError("empty teacher Course Material must not expose items")
            return self
        if self.reason_code != "course_material_teacher_available":
            raise ValueError("available teacher Course Material reason mismatch")
        if not self.items:
            raise ValueError("available teacher Course Material requires items")
        return self


class StudioCourseMaterialTeacherProjectionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_material: StudioCourseMaterialTeacherProjection


class StudioCourseMaterialUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    group_label: str | None = Field(default=None, max_length=128)
    display_order: int = Field(default=0, ge=0)
    visibility: StudioCourseMaterialTeacherVisibility = "visible"

    @field_validator("title")
    @classmethod
    def _validate_title(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("title is required")
        return normalized

    @field_validator("description", "group_label")
    @classmethod
    def _validate_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        return normalized or None


ClassroomReplayState = Literal[
    "unavailable",
    "pending",
    "published",
    "hidden",
    "archived",
    "removed",
]
ClassroomReplayVisibility = Literal["visible", "hidden"]
ClassroomReplayReasonCode = Literal[
    "classroom.replay.unavailable",
    "classroom.replay.pending",
    "classroom.replay.published",
    "classroom.replay.hidden",
    "classroom.replay.archived",
    "classroom.replay.removed",
]
ClassroomReplayMediaType = Literal["audio", "image", "video", "document"]


class ClassroomReplayItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    replay_id: UUID
    recording_artifact_id: UUID
    title: str = Field(max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    display_order: int = Field(ge=0)
    media_asset_id: UUID
    media_type: ClassroomReplayMediaType
    playback_endpoint: str
    # CG.11.6-D AMENDMENT VI: the learner's first proof of entry rides the
    # projection, beside the endpoint it opens — minted in the surface service
    # after the same audience chain that authorized this read. Optional, so
    # every existing reader of this item keeps parsing.
    playback_token: str | None = Field(default=None, max_length=2048)
    published_at: datetime

    @field_validator("title")
    @classmethod
    def _validate_title(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Replay title is required")
        return normalized

    @field_validator("description")
    @classmethod
    def _validate_description(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        return normalized or None

    @field_validator("playback_endpoint")
    @classmethod
    def _validate_playback_endpoint(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Replay playback endpoint is required")
        lowered = normalized.lower()
        if lowered.startswith(("http://", "https://")):
            raise ValueError("Replay must not expose provider or storage URLs")
        forbidden_fragments = (
            "storage",
            "supabase",
            "livekit",
            "provider",
            "recording",
            "object/",
            "sign",
        )
        if any(fragment in lowered for fragment in forbidden_fragments):
            raise ValueError(
                "Replay endpoint must not expose raw provider/storage truth"
            )
        if "/replay/" not in normalized:
            raise ValueError("Replay playback endpoint must be canonical")
        return normalized


class ClassroomReplayProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: ClassroomReplayState
    visibility: ClassroomReplayVisibility = "visible"
    reason_code: ClassroomReplayReasonCode
    items: list[ClassroomReplayItem]
    pending_count: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def _validate_projection_state(self) -> "ClassroomReplayProjection":
        reason_by_state: dict[str, str] = {
            "unavailable": "classroom.replay.unavailable",
            "pending": "classroom.replay.pending",
            "published": "classroom.replay.published",
            "hidden": "classroom.replay.hidden",
            "archived": "classroom.replay.archived",
            "removed": "classroom.replay.removed",
        }
        if self.reason_code != reason_by_state[self.state]:
            raise ValueError("Replay reason mismatch")

        if self.state == "published":
            if self.visibility != "visible" or not self.items:
                raise ValueError("published Replay requires visible published items")
            return self

        if self.items:
            raise ValueError("non-published Replay states must not expose items")
        if (
            self.state in {"hidden", "archived", "removed"}
            and self.visibility != "hidden"
        ):
            raise ValueError("hidden Replay states must be hidden")
        if self.state == "pending" and self.pending_count <= 0:
            raise ValueError("pending Replay requires pending count")
        if self.state not in {"pending", "published"} and self.pending_count != 0:
            raise ValueError("only pending/published Replay may expose pending count")
        return self


class StudioReplayPublishRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recording_artifact_id: UUID
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    display_order: int = Field(default=0, ge=0)

    @field_validator("title")
    @classmethod
    def _validate_title(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("title is required")
        return normalized

    @field_validator("description")
    @classmethod
    def _validate_optional_description(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        return normalized or None


class StudioReplayPublishResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    replay: ClassroomReplayProjection


StudioReplayTeacherPublicationStatus = Literal[
    "pending",
    "processing",
    "published",
    "hidden",
    "archived",
    "removed",
    "reconciliation_required",
    "deleted",
    "unavailable",
]


class StudioReplayTeacherItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    replay_id: UUID | None = None
    recording_artifact_id: UUID
    title: str = Field(max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    display_order: int = Field(default=0, ge=0)
    publication_status: StudioReplayTeacherPublicationStatus
    media_type: ClassroomReplayMediaType | None = None
    published_at: datetime | None = None
    can_publish: bool = False
    can_remove: bool = False
    # True when this Replay is `hidden` only because REPRIS2's auto-publication
    # guard held it: the recording was shorter than
    # `MINIMUM_AUTO_PUBLISH_SECONDS`. It is the one case in which a teacher
    # still publishes by hand, so the surface says so rather than showing a
    # button with no explanation.
    awaiting_teacher_publish: bool = False

    @field_validator("title")
    @classmethod
    def _validate_title(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Replay teacher item title is required")
        return normalized

    @field_validator("description")
    @classmethod
    def _validate_description(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        return normalized or None


class StudioReplayTeacherProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: StudioReplayTeacherPublicationStatus
    reason_code: str
    items: list[StudioReplayTeacherItem]

    @field_validator("reason_code")
    @classmethod
    def _validate_reason_code(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized.startswith("classroom.replay."):
            raise ValueError("Replay teacher reason code must be backend-owned")
        return normalized


class StudioReplayTeacherProjectionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    replay: StudioReplayTeacherProjection


# ---------------------------------------------------------------------------
# CG.11.3-T-b — the teacher's preparation truth.
#
# How far a finished recording has travelled toward being a Replay.  The phase's
# OWN vocabulary, deliberately not `StudioReplayTeacherPublicationStatus`:
# CG.11.3-T owns that type, and §2 of the charter promises this phase mints no
# third word in it.
#
# `silent` is not a word the teacher ever reads.  It is how the phase says "no
# answer" at step 1 — the recording panel already speaks — and at step 5, where
# CG.11.3-T's words own the surface.  A `silent` projection carries no label and
# no detail, and the client renders nothing.
# ---------------------------------------------------------------------------

StudioTeacherReplayPreparationState = Literal[
    "silent",
    "processing",
    "pending",
    "preparation_failed",
]


class StudioTeacherReplayPreparationProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: StudioTeacherReplayPreparationState
    reason_code: str
    # `backend_status_text`: the Swedish is born here and the frontend renders
    # only (`system_text_authority_contract.md` §3).  `None` exactly when the
    # phase has no answer.
    label: str | None = None
    detail: str | None = None

    @field_validator("reason_code")
    @classmethod
    def _validate_reason_code(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized.startswith("classroom.replay.preparation."):
            raise ValueError(
                "Replay preparation reason code must be backend-owned"
            )
        return normalized

    @model_validator(mode="after")
    def _validate_silence_carries_no_word(
        self,
    ) -> "StudioTeacherReplayPreparationProjection":
        if self.state == "silent":
            if self.label is not None or self.detail is not None:
                raise ValueError("A silent preparation projection carries no word")
            return self
        if not (self.label or "").strip() or not (self.detail or "").strip():
            raise ValueError("A speaking preparation projection needs its words")
        return self


class StudioTeacherReplayPreparationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    preparation: StudioTeacherReplayPreparationProjection


StudioClassroomNotificationIntentType = Literal[
    "teacher_board_published",
    "live_starts_soon",
    "live_starts_now",
    "course_material_published",
    "replay_published",
    "important_announcement",
    "manual_message",
]
StudioClassroomNotificationIntentStatus = Literal[
    "pending",
    "queued",
    "delivered",
    "cancelled",
    "unavailable",
]
StudioClassroomNotificationIntentState = Literal["empty", "available", "unavailable"]
StudioClassroomNotificationIntentReasonCode = Literal[
    "classroom.notifications.empty",
    "classroom.notifications.available",
    "classroom.notifications.unavailable",
]


class StudioClassroomNotificationIntentItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intent_id: UUID
    classroom_id: UUID
    intent_type: StudioClassroomNotificationIntentType
    status: StudioClassroomNotificationIntentStatus
    title: str = Field(max_length=160)
    message: str | None = Field(default=None, max_length=500)
    audience_count: int = Field(ge=0)
    notification_count: int = Field(ge=0)
    delivery_count: int = Field(ge=0)
    communication_intent_id: UUID | None = None
    communication_projection_count: int = Field(default=0, ge=0)
    communication_projection_ids: tuple[UUID, ...] = Field(default_factory=tuple)
    reason_code: str | None = Field(
        default=None,
        pattern=r"^[a-z0-9_.:-]+$",
        max_length=128,
    )
    created_at: datetime
    updated_at: datetime

    @field_validator("title")
    @classmethod
    def _validate_title(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("notification title is required")
        return normalized

    @field_validator("message")
    @classmethod
    def _validate_message(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        return normalized or None


class StudioClassroomNotificationIntentProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: StudioClassroomNotificationIntentState
    reason_code: StudioClassroomNotificationIntentReasonCode
    items: list[StudioClassroomNotificationIntentItem]
    allowed_intents: list[StudioClassroomNotificationIntentType]

    @model_validator(mode="after")
    def _validate_projection_state(
        self,
    ) -> "StudioClassroomNotificationIntentProjection":
        if self.state == "empty":
            if self.reason_code != "classroom.notifications.empty" or self.items:
                raise ValueError("empty notification projection must not expose items")
            return self
        if self.state == "unavailable":
            if self.reason_code != "classroom.notifications.unavailable":
                raise ValueError("unavailable notification projection reason mismatch")
            return self
        if self.reason_code != "classroom.notifications.available":
            raise ValueError("available notification projection reason mismatch")
        if not self.items:
            raise ValueError("available notification projection requires items")
        return self


class StudioClassroomNotificationIntentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intent_type: StudioClassroomNotificationIntentType
    message: str | None = Field(default=None, max_length=500)
    source_entity_id: UUID | None = None
    request_id: str = Field(min_length=1, max_length=128)

    @field_validator("message")
    @classmethod
    def _validate_message(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        return normalized or None

    @field_validator("request_id")
    @classmethod
    def _validate_request_id(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("request_id is required")
        return normalized


class StudioClassroomNotificationIntentCancelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(min_length=1, max_length=128)
    reason_code: str | None = Field(
        default=None,
        pattern=r"^[a-z0-9_.:-]+$",
        max_length=128,
    )

    @field_validator("request_id")
    @classmethod
    def _validate_request_id(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("request_id is required")
        return normalized

    @field_validator("reason_code")
    @classmethod
    def _validate_reason_code(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            raise ValueError("reason_code must not be empty")
        if normalized != normalized.lower():
            raise ValueError("reason_code must be lowercase")
        return normalized


class StudioClassroomNotificationIntentResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    notifications: StudioClassroomNotificationIntentProjection
    intent: StudioClassroomNotificationIntentItem | None = None


ClassroomEntryPlaceholderState = Literal["placeholder"]
ClassroomEntryPlaceholderVisibility = Literal["visible"]
ClassroomEntryPlaceholderReasonCode = Literal["phase_deferred"]


class ClassroomEntryPlaceholder(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: ClassroomEntryPlaceholderState = "placeholder"
    visibility: ClassroomEntryPlaceholderVisibility = "visible"
    reason_code: ClassroomEntryPlaceholderReasonCode = "phase_deferred"


class ClassroomLessonEndStateProjection(BaseModel):

    model_config = ConfigDict(extra="forbid")

    # `ended` only when the live state has reached closure. Everything else is
    # `inactive`, and carries no texts — the surface has nothing to say before
    # the lesson has ended.
    state: Literal["ended", "inactive"] = "inactive"

    # `system_text_authority_contract.md` §2's chain: contract text ID ->
    # backend catalog -> typed API response -> frontend render model -> UI.
    # This field is the third link, and it fails closed exactly as the closure
    # window's does: an end-state whose texts could not be composed carries
    # none, and the surface renders nothing rather than inventing a fallback.
    text_bundles: list[dict[str, Any]] = Field(default_factory=list)


class ClassroomLiveWaitingStateProjection(BaseModel):

    model_config = ConfigDict(extra="forbid")

    # `waiting` only while the live state is `live`. Everything else is
    # `inactive` and carries no texts.
    state: Literal["waiting", "inactive"] = "inactive"

    # `system_text_authority_contract.md` §2's chain. Fails closed exactly as
    # the end-state's does: a waiting state whose texts could not be composed
    # carries none, and the surface renders nothing rather than inventing a
    # fallback.
    text_bundles: list[dict[str, Any]] = Field(default_factory=list)


class ClassroomLivePreliveWindowProjection(BaseModel):

    model_config = ConfigDict(extra="forbid")

    # `waiting` only in the pre-live window. Everything else is `inactive` and
    # carries no texts.
    state: Literal["waiting", "inactive"] = "inactive"

    # Fails closed exactly as the waiting state's does: a window whose texts
    # could not be composed carries none, and the surface renders nothing
    # rather than inventing a fallback (`system_text_authority_contract.md`
    # §1, §8).
    text_bundles: list[dict[str, Any]] = Field(default_factory=list)


class ClassroomGatheringCountdownProjection(BaseModel):

    model_config = ConfigDict(extra="forbid")

    mode: Literal["none", "until_starts", "due"] = "none"
    target_at: datetime | None = None
    text_bundles: list[dict[str, Any]] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_target(self) -> "ClassroomGatheringCountdownProjection":
        if self.mode == "until_starts" and self.target_at is None:
            raise ValueError("countdown target_at is required for until_starts")
        return self


class ClassroomEntryView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    classroom_id: UUID
    course_group_id: UUID
    course_id: UUID | None = None
    lesson_id: UUID | None = None
    classroom_status: ClassroomLifecycleStatus
    lifecycle_state: ClassroomLifecycleState
    access: ClassroomAccessDecision
    classroom_identity: ClassroomIdentityProjection
    authorized_courses: list[ClassroomAuthorizedCourse]
    teacher_board: ClassroomTeacherBoardProjection
    next_gathering: ClassroomNextGatheringProjection
    conversation: ClassroomConversationSummaryProjection
    live_conversation_authoring: ClassroomLiveConversationAuthoringProjection
    live_conversation_moderation: ClassroomLiveConversationModerationProjection
    course_material: ClassroomCourseMaterialProjection
    live_state: ClassroomLiveProjection
    # Teacher-only. `None` for every learner payload, by composition — row 6
    # asks how many, and *which* is a different fact with its own privacy
    # surface that this does not open.
    room_occupancy: ClassroomRoomOccupancyProjection | None = None
    lesson_end_state: ClassroomLessonEndStateProjection = Field(
        default_factory=ClassroomLessonEndStateProjection
    )
    live_waiting_state: ClassroomLiveWaitingStateProjection = Field(
        default_factory=ClassroomLiveWaitingStateProjection
    )
    live_prelive_window: ClassroomLivePreliveWindowProjection = Field(
        default_factory=ClassroomLivePreliveWindowProjection
    )
    gathering_countdown: ClassroomGatheringCountdownProjection = Field(
        default_factory=ClassroomGatheringCountdownProjection
    )
    timely_area: ClassroomTimelyAreaProjection
    waiting_room: ClassroomWaitingRoomProjection
    recording: ClassroomRecordingProjection
    replay: ClassroomReplayProjection
    join_presence: ClassroomJoinPresenceIndicator | None = None
    cta: ClassroomCTA


class StudioClassroomCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_group_id: UUID | None = None
    course_id: UUID | None = None
    lesson_id: UUID | None = None
    classroom_status: Literal["draft", "active"] = "draft"

    @model_validator(mode="after")
    def _require_canonical_or_legacy_identity(self) -> "StudioClassroomCreateRequest":
        if self.course_group_id is None and self.course_id is None:
            raise ValueError("course_group_id is required")
        return self


class StudioClassroomResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    classroom_id: UUID
    course_group_id: UUID
    course_id: UUID | None = None
    lesson_id: UUID | None = None
    classroom_status: ClassroomLifecycleStatus


class StudioClassroomCreateResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    classroom: StudioClassroomResponse


class StudioClassroomSessionCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scheduled_start_at: datetime
    scheduled_end_at: datetime

    @model_validator(mode="after")
    def _validate_time_order(self) -> "StudioClassroomSessionCreateRequest":
        if self.scheduled_start_at >= self.scheduled_end_at:
            raise ValueError("scheduled_start_at must be before scheduled_end_at")
        return self


class ClassroomGatheringSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    gathering_id: UUID
    classroom_id: UUID
    title: str | None = None
    description: str | None = None
    starts_at: datetime
    ends_at: datetime
    duration_minutes: int = Field(ge=1, le=1440)
    gathering_status: ClassroomScheduleStatus


class StudioGatheringAudienceConfirmationRequest(BaseModel):
    """The audience the teacher was shown, handed back with the save.

    Not advice: without it the gathering is not created. The learner ids are
    carried alongside the fingerprint so a save refused for drift can name who
    arrived and who fell away instead of only reporting that something moved.
    """

    model_config = ConfigDict(extra="forbid")

    audience_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    learner_subject_ids: list[UUID] = Field(default_factory=list)
    classroom_ids: list[UUID] = Field(default_factory=list)


class StudioClassroomGatheringRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=140)
    description: str | None = Field(default=None, max_length=1200)
    starts_at: datetime
    duration_minutes: int = Field(ge=1, le=1440)
    audience: StudioGatheringAudienceDefinitionRequest | None = None
    audience_selection: StudioGatheringAudienceSelectionRequest | None = None
    audience_confirmation: StudioGatheringAudienceConfirmationRequest | None = None

    @field_validator("title")
    @classmethod
    def _strip_title(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("title is required")
        return normalized

    @field_validator("description")
    @classmethod
    def _strip_description(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        return normalized or None


class StudioClassroomGatheringCancelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason_code: str | None = Field(
        default=None,
        pattern=r"^[a-z0-9_.:-]+$",
        max_length=128,
    )


class StudioClassroomGatheringMutationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    classroom: StudioClassroomResponse
    gathering: ClassroomGatheringSummary


GatheringLifecycleStatus = Literal["scheduled", "cancelled", "archived"]
GatheringAudienceDefinitionStatus = Literal["active", "archived"]
GatheringAudienceType = Literal[
    "specific_classrooms",
    "course_families",
    "intro_learners",
    "progression_stage",
    "membership_tier",
    "teacher_selection",
    "dynamic_audience",
    "future_cohort",
]

_FORBIDDEN_AUDIENCE_RESOLUTION_KEYS = frozenset(
    {
        "eligible_classroom_ids",
        "eligible_learner_ids",
        "eligible_classrooms",
        "eligible_learners",
        "resolved_classroom_ids",
        "resolved_learner_ids",
        "resolved_classrooms",
        "resolved_learners",
        "resolution_state",
        "audience_resolution",
    }
)


def _criteria_contains_resolution_key(value: Any) -> bool:
    if isinstance(value, dict):
        for key, nested in value.items():
            if str(key) in _FORBIDDEN_AUDIENCE_RESOLUTION_KEYS:
                return True
            if _criteria_contains_resolution_key(nested):
                return True
    if isinstance(value, list):
        return any(_criteria_contains_resolution_key(item) for item in value)
    return False


def _uuid_list_criteria(criteria: dict[str, Any], key: str) -> list[str]:
    raw_items = criteria.get(key)
    if not isinstance(raw_items, list) or not raw_items:
        raise ValueError(f"{key} must be a non-empty list")
    normalized: list[str] = []
    for item in raw_items:
        try:
            normalized.append(str(UUID(str(item))))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{key} must contain UUID values") from exc
    return normalized


class StudioGatheringAudienceDefinitionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    audience_type: GatheringAudienceType
    criteria: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_definition_only_criteria(
        self,
    ) -> "StudioGatheringAudienceDefinitionRequest":
        if _criteria_contains_resolution_key(self.criteria):
            raise ValueError("Audience definition must not contain resolution output")

        if self.audience_type == "specific_classrooms":
            _uuid_list_criteria(self.criteria, "classroom_ids")
        elif self.audience_type == "course_families":
            _uuid_list_criteria(self.criteria, "course_family_ids")
        elif self.audience_type == "progression_stage":
            if not str(self.criteria.get("stage_code") or "").strip():
                raise ValueError("progression_stage requires stage_code")
        elif self.audience_type == "membership_tier":
            tiers = self.criteria.get("membership_tier_ids")
            if not isinstance(tiers, list) or not tiers:
                raise ValueError("membership_tier requires membership_tier_ids")
            if any(not str(item).strip() for item in tiers):
                raise ValueError("membership_tier_ids must not contain empty values")
        elif self.audience_type == "teacher_selection":
            if not str(self.criteria.get("selection_id") or "").strip():
                raise ValueError("teacher_selection requires selection_id")
        elif self.audience_type == "dynamic_audience":
            if not str(self.criteria.get("dynamic_key") or "").strip():
                raise ValueError("dynamic_audience requires dynamic_key")
        elif self.audience_type == "future_cohort":
            if not str(self.criteria.get("cohort_key") or "").strip():
                raise ValueError("future_cohort requires cohort_key")

        return self


GatheringAudienceGroupSelectorType = Literal[
    "intro_learners",
    "progression_stage",
]


class StudioGatheringAudienceGroupSelector(BaseModel):
    """One `Grupper` checkbox the teacher ticked, as a marker only.

    The marker is expanded into Classroom ids by the backend at save time. It is
    never persisted as an `audience_type`: the saved definition is always the
    expanded `specific_classrooms` union.
    """

    model_config = ConfigDict(extra="forbid")

    audience_type: GatheringAudienceGroupSelectorType
    criteria: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_selector_is_intent_only(
        self,
    ) -> "StudioGatheringAudienceGroupSelector":
        if _criteria_contains_resolution_key(self.criteria):
            raise ValueError("Audience group selector must not contain resolution output")
        if self.audience_type == "progression_stage":
            if not str(self.criteria.get("stage_code") or "").strip():
                raise ValueError("progression_stage selector requires stage_code")
        return self


class StudioGatheringAudienceSelectionRequest(BaseModel):
    """Combine classrooms, course families and group markers into the selected audience."""

    model_config = ConfigDict(extra="forbid")

    all_registered_accounts: bool = False
    classroom_ids: list[UUID] = Field(default_factory=list)
    course_family_ids: list[UUID] = Field(default_factory=list)
    audience_groups: list[StudioGatheringAudienceGroupSelector] = Field(
        default_factory=list
    )

    @model_validator(mode="after")
    def _validate_scope(self) -> "StudioGatheringAudienceSelectionRequest":
        if self.all_registered_accounts and (
            self.classroom_ids or self.course_family_ids or self.audience_groups
        ):
            raise ValueError("Choose registered accounts or classroom groups")
        return self

    @property
    def is_empty(self) -> bool:
        return not (self.all_registered_accounts or self.classroom_ids or self.course_family_ids or self.audience_groups)


class StudioGatheringAudienceCourseFamilyOption(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_family_id: UUID
    label: str = Field(min_length=1, max_length=200)
    classroom_count: int = Field(default=0, ge=0)
    learner_count: int = Field(default=0, ge=0)


class StudioGatheringAudienceGroupOption(BaseModel):
    model_config = ConfigDict(extra="forbid")

    audience_type: GatheringAudienceType
    label: str = Field(min_length=1, max_length=200)
    criteria: dict[str, Any] = Field(default_factory=dict)
    classroom_count: int = Field(default=0, ge=0)
    learner_count: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def _validate_option_is_definition_only(
        self,
    ) -> "StudioGatheringAudienceGroupOption":
        if _criteria_contains_resolution_key(self.criteria):
            raise ValueError("Audience option must not contain resolution output")
        return self


class StudioGatheringAudienceOptionsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    supports_all_registered_accounts: bool = True
    course_families: list[StudioGatheringAudienceCourseFamilyOption]
    audience_groups: list[StudioGatheringAudienceGroupOption]


GatheringAudienceSource = Literal[
    "teacher_selection",
    "explicit_definition",
    "current_classroom",
]


class StudioGatheringAudiencePreviewRequest(BaseModel):
    """One selection, asked about rather than saved.

    Carries the same two audience fields the gathering write carries, so the
    preview is answering the question the save will be asked.
    """

    model_config = ConfigDict(extra="forbid")

    audience: StudioGatheringAudienceDefinitionRequest | None = None
    audience_selection: StudioGatheringAudienceSelectionRequest | None = None


class StudioGatheringAudiencePreviewClassroom(BaseModel):
    model_config = ConfigDict(extra="forbid")

    classroom_id: UUID
    label: str = Field(default="", max_length=200)
    learner_count: int = Field(default=0, ge=0)
    purchase_sourced_learner_count: int = Field(default=0, ge=0)


class StudioGatheringAudiencePreviewResponse(BaseModel):
    """What this selection will do, before it does it.

    `learner_subject_ids` and `audience_fingerprint` are what the client hands
    back at save time: the fingerprint is recomputed inside the write
    transaction and the save is refused if it moved.
    """

    model_config = ConfigDict(extra="forbid")

    audience_type: GatheringAudienceType
    audience_source: GatheringAudienceSource
    criteria: dict[str, Any] = Field(default_factory=dict)
    classrooms: list[StudioGatheringAudiencePreviewClassroom] = Field(
        default_factory=list
    )
    learner_count: int = Field(default=0, ge=0)
    purchase_sourced_learner_count: int = Field(default=0, ge=0)
    learner_subject_ids: list[UUID] = Field(default_factory=list)
    audience_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")


class StudioGatheringAudienceDifferenceLearner(BaseModel):
    model_config = ConfigDict(extra="forbid")

    learner_subject_id: UUID
    classrooms: list[StudioGatheringAudiencePreviewClassroom] = Field(
        default_factory=list
    )


class StudioGatheringAudienceDifference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    added_learners: list[StudioGatheringAudienceDifferenceLearner] = Field(
        default_factory=list
    )
    removed_learners: list[StudioGatheringAudienceDifferenceLearner] = Field(
        default_factory=list
    )
    added_classrooms: list[StudioGatheringAudiencePreviewClassroom] = Field(
        default_factory=list
    )
    removed_classrooms: list[StudioGatheringAudiencePreviewClassroom] = Field(
        default_factory=list
    )


class GatheringAudienceDefinitionSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    audience_definition_id: UUID
    gathering_id: UUID
    audience_type: GatheringAudienceType
    criteria: dict[str, Any]
    criteria_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    definition_status: GatheringAudienceDefinitionStatus

    @model_validator(mode="after")
    def _validate_summary_is_definition_only(
        self,
    ) -> "GatheringAudienceDefinitionSummary":
        if _criteria_contains_resolution_key(self.criteria):
            raise ValueError("Audience summary must not expose resolution output")
        return self


class GatheringIdentitySummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    gathering_id: UUID
    teacher_subject_id: UUID
    title: str = Field(min_length=1, max_length=140)
    description: str | None = Field(default=None, max_length=1200)
    starts_at: datetime
    ends_at: datetime
    duration_minutes: int = Field(ge=1, le=1440)
    lifecycle_status: GatheringLifecycleStatus
    audience: GatheringAudienceDefinitionSummary

    @model_validator(mode="after")
    def _validate_schedule_meaning(self) -> "GatheringIdentitySummary":
        if self.starts_at >= self.ends_at:
            raise ValueError("Gathering starts_at must be before ends_at")
        return self


class StudioGatheringIdentityRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(min_length=1, max_length=128)
    title: str = Field(min_length=1, max_length=140)
    description: str | None = Field(default=None, max_length=1200)
    starts_at: datetime
    duration_minutes: int = Field(ge=1, le=1440)
    audience: StudioGatheringAudienceDefinitionRequest

    @field_validator("request_id", "title")
    @classmethod
    def _strip_required_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("value is required")
        return normalized

    @field_validator("description")
    @classmethod
    def _strip_optional_description(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        return normalized or None


class StudioGatheringCancelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(min_length=1, max_length=128)
    reason_code: str | None = Field(
        default=None,
        pattern=r"^[a-z0-9_.:-]+$",
        max_length=128,
    )

    @field_validator("request_id")
    @classmethod
    def _strip_request_id(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("request_id is required")
        return normalized

    @field_validator("reason_code")
    @classmethod
    def _strip_reason_code(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        return normalized or None


class StudioGatheringIdentityResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    gathering: GatheringIdentitySummary


class StudioGatheringIdentityMutationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    gathering: GatheringIdentitySummary


AudienceResolutionStatus = Literal["current", "blocked", "stale", "unavailable"]


class StudioAudienceResolutionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(min_length=1, max_length=128)

    @field_validator("request_id")
    @classmethod
    def _strip_request_id(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("request_id is required")
        return normalized


class GatheringEligibleClassroomSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    eligibility_id: UUID
    gathering_id: UUID
    audience_definition_id: UUID
    classroom_id: UUID
    eligibility_state: Literal["eligible"]
    reason_code: str = Field(pattern=r"^[a-z0-9_.:-]+$", max_length=128)
    source_authority: str = Field(min_length=1, max_length=160)
    source_snapshot: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class GatheringEligibleLearnerSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    eligibility_id: UUID
    gathering_id: UUID
    audience_definition_id: UUID
    learner_subject_id: UUID
    eligibility_state: Literal["eligible"]
    reason_code: str = Field(pattern=r"^[a-z0-9_.:-]+$", max_length=128)
    source_authority: str = Field(min_length=1, max_length=160)
    source_snapshot: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class GatheringAudienceResolutionSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resolution_id: UUID
    gathering_id: UUID
    audience_definition_id: UUID
    resolution_status: AudienceResolutionStatus
    audience_type: GatheringAudienceType
    criteria_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    input_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    request_id: str = Field(min_length=1, max_length=128)
    request_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    eligible_classroom_count: int = Field(ge=0)
    eligible_learner_count: int = Field(ge=0)
    failure_code: str | None = Field(
        default=None,
        pattern=r"^[a-z0-9_.:-]+$",
        max_length=128,
    )
    failure_detail: str | None = Field(default=None, max_length=512)
    resolution_metadata: dict[str, Any] = Field(default_factory=dict)
    resolved_by_subject_id: UUID | None = None
    resolved_at: datetime
    stale_at: datetime | None = None
    eligible_classrooms: list[GatheringEligibleClassroomSummary] = Field(
        default_factory=list
    )
    eligible_learners: list[GatheringEligibleLearnerSummary] = Field(
        default_factory=list
    )

    @model_validator(mode="after")
    def _validate_resolution_output(self) -> "GatheringAudienceResolutionSummary":
        if len(self.eligible_classrooms) != self.eligible_classroom_count:
            raise ValueError("eligible Classroom count must match output rows")
        if self.resolution_status == "current" and self.failure_code is not None:
            raise ValueError("current Audience Resolution must not expose failure")
        if self.resolution_status != "current" and (
            self.eligible_classrooms or self.eligible_learners
        ):
            raise ValueError("non-current Audience Resolution must not expose output")
        return self


class StudioAudienceResolutionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    audience_resolution: GatheringAudienceResolutionSummary


class StudioAudienceResolutionMutationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    audience_resolution: GatheringAudienceResolutionSummary


EligibleClassroomProjectionStatus = Literal[
    "ready",
    "unresolved",
    "blocked",
    "unavailable",
    "stale",
]


class EligibleClassroomProjectionItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    eligibility_id: UUID
    resolution_id: UUID
    gathering_id: UUID
    audience_definition_id: UUID
    classroom_id: UUID
    course_group_id: UUID
    classroom_lifecycle_status: ClassroomLifecycleStatus
    eligibility_state: Literal["eligible"]
    reason_code: str = Field(pattern=r"^[a-z0-9_.:-]+$", max_length=128)
    source_authority: str = Field(min_length=1, max_length=160)
    source_snapshot: dict[str, Any] = Field(default_factory=dict)
    eligible_since: datetime


class EligibleClassroomProjectionSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    gathering_id: UUID
    audience_definition_id: UUID | None = None
    resolution_id: UUID | None = None
    projection_status: EligibleClassroomProjectionStatus
    resolution_status: AudienceResolutionStatus | None = None
    audience_type: GatheringAudienceType | None = None
    eligible_classroom_count: int = Field(ge=0)
    resolution_eligible_classroom_count: int = Field(ge=0)
    resolution_eligible_learner_count: int = Field(ge=0)
    failure_code: str | None = Field(
        default=None,
        pattern=r"^[a-z0-9_.:-]+$",
        max_length=128,
    )
    failure_detail: str | None = Field(default=None, max_length=512)
    resolved_at: datetime | None = None
    stale_at: datetime | None = None
    eligible_classrooms: list[EligibleClassroomProjectionItem] = Field(
        default_factory=list
    )

    @model_validator(mode="after")
    def _validate_projection_state(self) -> "EligibleClassroomProjectionSummary":
        classroom_ids = [item.classroom_id for item in self.eligible_classrooms]
        if len(classroom_ids) != len(set(classroom_ids)):
            raise ValueError("Eligible Classroom Projection must not duplicate rows")
        if len(self.eligible_classrooms) != self.eligible_classroom_count:
            raise ValueError("eligible Classroom projection count mismatch")
        if self.projection_status == "ready":
            if self.resolution_id is None or self.resolution_status != "current":
                raise ValueError("ready projection requires current Audience Resolution")
            if (
                self.eligible_classroom_count
                != self.resolution_eligible_classroom_count
            ):
                raise ValueError("ready projection must match resolution count")
            return self

        if self.eligible_classrooms:
            raise ValueError("non-ready projection must not expose Classroom rows")
        return self


class StudioEligibleClassroomProjectionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    eligible_classroom_projection: EligibleClassroomProjectionSummary


class StudioClassroomLiveLifecycleActionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(min_length=1, max_length=128)
    reason_code: str | None = Field(
        default=None,
        pattern=r"^[a-z0-9_.:-]+$",
        max_length=128,
    )

    @field_validator("request_id")
    @classmethod
    def _validate_request_id(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("request_id is required")
        return normalized

    @field_validator("reason_code")
    @classmethod
    def _validate_reason_code(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            raise ValueError("reason_code must not be empty")
        if normalized != normalized.lower():
            raise ValueError("reason_code must be lowercase")
        return normalized


class StudioClassroomLiveLifecycleActionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    live_state: ClassroomLiveProjection
    allowed_actions: list[StudioClassroomLiveAction]


class StudioClassroomRecordingControlRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(min_length=1, max_length=128)
    reason_code: str | None = Field(
        default=None,
        pattern=r"^[a-z0-9_.:-]+$",
        max_length=128,
    )

    @field_validator("request_id")
    @classmethod
    def _validate_request_id(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("request_id is required")
        return normalized

    @field_validator("reason_code")
    @classmethod
    def _validate_reason_code(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            raise ValueError("reason_code must not be empty")
        if normalized != normalized.lower():
            raise ValueError("reason_code must be lowercase")
        return normalized


class StudioClassroomRecordingControlResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recording: StudioClassroomRecordingControlProjection
    allowed_actions: list[StudioClassroomRecordingAction]


class ClassroomSessionLifecycleEventSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: UUID
    session_id: UUID
    classroom_id: UUID
    event_type: Literal[
        "created",
        "scheduled",
        "started",
        "ended",
        "cancelled",
        "correction_recorded",
    ]
    previous_lifecycle_status: ClassroomSessionLifecycleStatus | None = None
    next_lifecycle_status: ClassroomSessionLifecycleStatus
    session_event_sequence: int
    occurred_at: datetime


class StudioClassroomSessionCreateResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    classroom: StudioClassroomResponse
    schedule: ClassroomScheduleSummary
    session: ClassroomSessionSummary
    events: list[ClassroomSessionLifecycleEventSummary]


class StudioClassroomSessionLifecycleActionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(min_length=1, max_length=128)
    reason_code: str | None = Field(
        default=None,
        pattern=r"^[a-z0-9_.:-]+$",
        max_length=128,
    )

    @field_validator("request_id")
    @classmethod
    def _validate_request_id(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("request_id is required")
        return normalized

    @field_validator("reason_code")
    @classmethod
    def _validate_reason_code(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            raise ValueError("reason_code must not be empty")
        if normalized != normalized.lower():
            raise ValueError("reason_code must be lowercase")
        return normalized


class ClassroomSessionLifecycleActionState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: UUID
    classroom_id: UUID
    lifecycle_status: ClassroomSessionLifecycleStatus
    started_at: datetime | None = None
    ended_at: datetime | None = None
    cancelled_at: datetime | None = None
    latest_session_event_sequence: int


class StudioClassroomSessionLifecycleActionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session: ClassroomSessionLifecycleActionState
    event: ClassroomSessionLifecycleEventSummary
