from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


TeacherAttentionSeverity = Literal["info", "action_needed", "blocked"]
TeacherAttentionStateSeverity = Literal["none", "info", "action_needed", "blocked"]
TeacherAttentionCode = Literal[
    "access_missing",
    "course_access_denied",
    "lesson_drip_locked",
    "intro_selection_locked",
    "course_family_progression_blocked",
    "authoring_lock_risk",
]
TeacherProgressState = Literal[
    "not_started",
    "in_progress",
    "completed",
    "blocked",
    "unknown",
]


class SourceProvenance(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: str
    authority: str
    module_path: str
    symbol: str
    note: str | None = None


class TeacherProjectionAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: str
    enabled: bool
    target: dict[str, Any] = Field(default_factory=dict)
    reason: str | None = None
    route_path: str | None = None
    authority_note: str | None = None


class TeacherProjectionTeacher(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: UUID
    role: str
    status: str


class TeacherProjectionScope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    teacher_id: UUID
    course_ids: list[UUID] | None = None
    course_family_ids: list[UUID] | None = None


class TeacherCourseDripAuthoring(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: str
    schedule_locked: bool
    lock_reason: str | None = None


class TeacherCourseSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_id: UUID
    slug: str
    title: str
    course_group_id: UUID
    group_position: int
    visibility: str | None = None
    required_enrollment_source: str | None = None
    enrollable: bool
    purchasable: bool
    drip_authoring: TeacherCourseDripAuthoring
    learner_count: int = Field(ge=0)


class TeacherLearnerIdentity(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: UUID
    display_name: str | None = None


class TeacherLearnerCourseRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_id: UUID
    slug: str
    title: str
    course_group_id: UUID
    group_position: int


class TeacherLearnerEnrollment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enrollment_id: UUID
    source: str
    granted_at: datetime
    drip_started_at: datetime
    current_unlock_position: int
    next_unlock_at: datetime | None = None


class TeacherLearnerAccess(BaseModel):
    model_config = ConfigDict(extra="forbid")

    can_access: bool
    required_enrollment_source: str | None = None
    is_in_drip: bool


class TeacherLearnerProgress(BaseModel):
    model_config = ConfigDict(extra="forbid")

    completed_lesson_count: int = Field(ge=0)
    total_lesson_count: int = Field(ge=0)
    available_lesson_count: int = Field(ge=0)
    percent: float = Field(ge=0, le=100)
    last_activity_at: datetime | None = None
    state: TeacherProgressState


class TeacherCurrentLesson(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lesson_id: UUID
    title: str
    position: int
    availability_state: str
    progression_state: str


class TeacherLearnerAttentionState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    severity: TeacherAttentionStateSeverity
    codes: list[TeacherAttentionCode] = Field(default_factory=list)


class TeacherAttentionItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    attention_id: str
    severity: TeacherAttentionSeverity
    code: TeacherAttentionCode
    learner_id: UUID
    course_id: UUID
    lesson_id: UUID | None = None
    source_authority: str
    reason_code: str
    message_text_id: str | None = None
    retry_after: datetime | None = None
    evidence: dict[str, Any] = Field(default_factory=dict)
    allowed_actions: list[TeacherProjectionAction] = Field(default_factory=list)


class TeacherLearnerRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    row_id: str
    learner: TeacherLearnerIdentity
    course: TeacherLearnerCourseRef
    enrollment: TeacherLearnerEnrollment
    access: TeacherLearnerAccess
    progress: TeacherLearnerProgress
    current_lesson: TeacherCurrentLesson | None = None
    attention_state: TeacherLearnerAttentionState
    actions: list[TeacherProjectionAction] = Field(default_factory=list)


class TeacherLessonTimelineItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lesson_id: UUID
    title: str
    position: int
    availability: str
    progression: str
    completed_at: datetime | None = None


class TeacherContinueLearningTarget(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lesson_id: UUID
    course_id: UUID


class TeacherContinueLearning(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str
    target: TeacherContinueLearningTarget | None = None
    last_opened_at: datetime | None = None
    update_source: str | None = None


class TeacherLatestCompletion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    completion_id: UUID
    lesson_id: UUID
    completed_at: datetime
    completion_source: str


class TeacherLearnerDetailProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    learner: TeacherLearnerIdentity
    course: TeacherLearnerCourseRef
    enrollment: TeacherLearnerEnrollment
    course_access: TeacherLearnerAccess
    progress_summary: TeacherLearnerProgress
    lesson_timeline: list[TeacherLessonTimelineItem]
    continue_learning: TeacherContinueLearning | None = None
    latest_completion: TeacherLatestCompletion | None = None
    course_family_next_step: dict[str, Any] | None = None
    attention: list[TeacherAttentionItem] = Field(default_factory=list)
    actions: list[TeacherProjectionAction] = Field(default_factory=list)
    sources: list[SourceProvenance] = Field(default_factory=list)


class TeacherOperationsProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str
    projection_version: str
    generated_at: datetime
    source_authority: Literal["teacher_operations_projection"]
    teacher: TeacherProjectionTeacher
    scope: TeacherProjectionScope
    courses: list[TeacherCourseSummary]
    learners: list[TeacherLearnerRow]
    attention: list[TeacherAttentionItem]
    actions: list[TeacherProjectionAction]
    sources: list[SourceProvenance]
