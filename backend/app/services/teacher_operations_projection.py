from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence
from uuid import UUID

from fastapi import HTTPException, status

from ..db import pool
from ..repositories import learner_continue_learning_state
from ..repositories import teacher_operations as teacher_operations_repo
from . import teacher_operations_observability
from ..schemas.teacher_operations import (
    SourceProvenance,
    TeacherAttentionCode,
    TeacherAttentionItem,
    TeacherAttentionSeverity,
    TeacherAttentionStateSeverity,
    TeacherContinueLearning,
    TeacherContinueLearningTarget,
    TeacherCourseDripAuthoring,
    TeacherCourseSummary,
    TeacherCurrentLesson,
    TeacherLatestCompletion,
    TeacherLearnerAccess,
    TeacherLearnerAttentionState,
    TeacherLearnerCourseRef,
    TeacherLearnerDetailProjection,
    TeacherLearnerEnrollment,
    TeacherLearnerIdentity,
    TeacherLearnerProgress,
    TeacherLearnerRow,
    TeacherLessonTimelineItem,
    TeacherOperationsProjection,
    TeacherProgressState,
    TeacherProjectionAction,
    TeacherProjectionScope,
    TeacherProjectionTeacher,
)
from . import courses_service
from . import intro_selection_state
from . import learner_course_family_progression_service
from . import studio_authority


SCHEMA_VERSION = "teacher_operations_projection.v1"
PROJECTION_VERSION = "teacher_operations_projection.backend.v1"
SOURCE_AUTHORITY = "teacher_operations_projection"


@dataclass(frozen=True)
class TeacherOperationsFilters:
    course_ids: tuple[str, ...] = ()
    course_family_ids: tuple[str, ...] = ()


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _text(value: Any) -> str:
    return str(value or "").strip()


def _uuid_text(value: Any) -> str:
    return str(UUID(str(value)))


def _optional_uuid_list(values: Sequence[str]) -> list[UUID] | None:
    if not values:
        return None
    return [UUID(_uuid_text(value)) for value in values]


def _normalize_filters(
    filters: TeacherOperationsFilters | None,
) -> TeacherOperationsFilters:
    if filters is None:
        return TeacherOperationsFilters()
    return TeacherOperationsFilters(
        course_ids=tuple(_uuid_text(value) for value in filters.course_ids),
        course_family_ids=tuple(
            _uuid_text(value) for value in filters.course_family_ids
        ),
    )


def _teacher_id(teacher_user: Mapping[str, Any]) -> str:
    normalized = _text(teacher_user.get("id"))
    if not normalized:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="teacher_required",
        )
    return _uuid_text(normalized)


def _source_provenance() -> list[SourceProvenance]:
    return [
        SourceProvenance(
            source="studio_course_scope",
            authority="teacher course ownership",
            module_path="backend.app.services.studio_authority",
            symbol="get_course_for_teacher_or_404",
            note="Teacher detail scope is enforced with existing Studio ownership authority.",
        ),
        SourceProvenance(
            source="course_and_lesson_structure",
            authority="course repository read models",
            module_path="backend.app.repositories.courses",
            symbol="list_studio_course_lessons",
            note="Course and lesson identity/order are read from canonical course tables.",
        ),
        SourceProvenance(
            source="course_enrollment_access",
            authority="course_enrollments + enrollment_lesson_access",
            module_path="backend.app.services.courses_service",
            symbol="read_canonical_course_access",
            note="Access classification follows existing enrollment source and renderability rules.",
        ),
        SourceProvenance(
            source="lesson_completions",
            authority="lesson completion repository",
            module_path="backend.app.repositories.lesson_completions",
            symbol="list_course_lesson_completions",
            note="Completion counts and latest completion are derived from stored completion rows.",
        ),
        SourceProvenance(
            source="continue_learning",
            authority="learner continue-learning repository",
            module_path="backend.app.repositories.learner_continue_learning_state",
            symbol="get_learner_continue_learning_state",
            note="Continue-learning detail is included only for the selected learner/course pair.",
        ),
        SourceProvenance(
            source="course_family_progression",
            authority="learner course-family progression service",
            module_path="backend.app.services.learner_course_family_progression_service",
            symbol="evaluate_after_completion",
            note=(
                "Detail-only: top-level summary defers row-fanout progression "
                "evaluation; volatile evaluator timestamps are omitted from the "
                "teacher projection payload."
            ),
        ),
    ]


def _global_actions(has_purchase_course: bool) -> list[TeacherProjectionAction]:
    return [
        TeacherProjectionAction(
            action="create_invitation",
            enabled=True,
            target={"scope": "teacher"},
            reason="existing_teacher_invitation_mutation_surface",
            route_path="/studio/invitations",
            authority_note="Descriptor only; mutation remains owned by invitation_service.",
        ),
        TeacherProjectionAction(
            action="create_direct_access_grant",
            enabled=has_purchase_course,
            target={"scope": "teacher"},
            reason=(
                "purchase_course_available"
                if has_purchase_course
                else "no_purchase_classified_course_in_scope"
            ),
            route_path="/studio/direct-access-grants",
            authority_note="Descriptor only; mutation remains owned by direct_access_grant_service.",
        ),
    ]


def _row_actions(row: Mapping[str, Any]) -> list[TeacherProjectionAction]:
    learner_id = _uuid_text(row["learner_id"])
    course_id = _uuid_text(row["course_id"])
    lesson_id = _text(row.get("current_lesson_id")) or None
    purchase_classified = _text(row.get("required_enrollment_source")) == "purchase"
    return [
        TeacherProjectionAction(
            action="open_learner_detail",
            enabled=True,
            target={"learner_id": learner_id, "course_id": course_id},
            route_path=f"/teacher/operations/learners/{learner_id}/courses/{course_id}",
            authority_note="Read-only teacher projection detail endpoint.",
        ),
        TeacherProjectionAction(
            action="open_course_in_studio",
            enabled=True,
            target={"course_id": course_id},
            route_path=f"/studio/courses/{course_id}",
            authority_note="Existing Studio course read surface.",
        ),
        TeacherProjectionAction(
            action="open_lesson_preview",
            enabled=lesson_id is not None,
            target={"course_id": course_id, "lesson_id": lesson_id},
            reason=None if lesson_id is not None else "no_current_lesson",
            route_path=f"/studio/lessons/{lesson_id}/content" if lesson_id else None,
            authority_note="Existing Studio lesson content read surface.",
        ),
        TeacherProjectionAction(
            action="create_direct_access_grant",
            enabled=purchase_classified,
            target={"learner_id": learner_id, "course_id": course_id},
            reason=(
                "purchase_course_available"
                if purchase_classified
                else "course_not_purchase_classified"
            ),
            route_path="/studio/direct-access-grants",
            authority_note="Descriptor only; this projection never creates grants.",
        ),
    ]


def _course_ref(row: Mapping[str, Any]) -> TeacherLearnerCourseRef:
    return TeacherLearnerCourseRef(
        course_id=UUID(_uuid_text(row["course_id"])),
        slug=_text(row.get("slug")),
        title=_text(row.get("title")),
        course_group_id=UUID(_uuid_text(row["course_group_id"])),
        group_position=int(row.get("group_position") or 0),
    )


def _learner_identity(row: Mapping[str, Any]) -> TeacherLearnerIdentity:
    return TeacherLearnerIdentity(
        user_id=UUID(_uuid_text(row["learner_id"])),
        display_name=_text(row.get("learner_display_name")) or None,
    )


def _enrollment(row: Mapping[str, Any]) -> TeacherLearnerEnrollment:
    return TeacherLearnerEnrollment(
        enrollment_id=UUID(_uuid_text(row["enrollment_id"])),
        source=_text(row.get("source")),
        granted_at=row["granted_at"],
        drip_started_at=row["drip_started_at"],
        current_unlock_position=int(row.get("current_unlock_position") or 0),
        next_unlock_at=row.get("next_unlock_at"),
    )


def _can_access(row: Mapping[str, Any]) -> bool:
    return bool(
        row.get("enrollment_source_grants_access") and row.get("course_renderable")
    )


def _access(row: Mapping[str, Any]) -> TeacherLearnerAccess:
    total = int(row.get("total_lesson_count") or 0)
    available = int(row.get("available_lesson_count") or 0)
    return TeacherLearnerAccess(
        can_access=_can_access(row),
        required_enrollment_source=_text(row.get("required_enrollment_source")) or None,
        is_in_drip=bool(_can_access(row) and available < total),
    )


def _progress_state(row: Mapping[str, Any]) -> TeacherProgressState:
    total = int(row.get("total_lesson_count") or 0)
    completed = int(row.get("completed_lesson_count") or 0)
    if not _can_access(row):
        return "blocked"
    if total <= 0 or completed <= 0:
        return "not_started"
    if completed >= total:
        return "completed"
    return "in_progress"


def _last_activity_at(row: Mapping[str, Any]) -> datetime | None:
    values = [
        value
        for value in (row.get("latest_completed_at"), row.get("last_opened_at"))
        if value is not None
    ]
    if not values:
        return None
    return max(values)


def _progress(row: Mapping[str, Any]) -> TeacherLearnerProgress:
    total = int(row.get("total_lesson_count") or 0)
    completed = int(row.get("completed_lesson_count") or 0)
    percent = round((completed / total) * 100, 2) if total > 0 else 0.0
    return TeacherLearnerProgress(
        completed_lesson_count=completed,
        total_lesson_count=total,
        available_lesson_count=int(row.get("available_lesson_count") or 0),
        percent=percent,
        last_activity_at=_last_activity_at(row),
        state=_progress_state(row),
    )


def _current_lesson(row: Mapping[str, Any]) -> TeacherCurrentLesson | None:
    lesson_id = _text(row.get("current_lesson_id"))
    if not lesson_id:
        return None
    access_granted = bool(row.get("current_lesson_access_granted"))
    return TeacherCurrentLesson(
        lesson_id=UUID(_uuid_text(lesson_id)),
        title=_text(row.get("current_lesson_title")),
        position=int(row.get("current_lesson_position") or 0),
        availability_state="unlocked" if access_granted else "locked",
        progression_state="current" if access_granted else "upcoming",
    )


def _attention_id(
    *,
    code: str,
    learner_id: str,
    course_id: str,
    lesson_id: str | None = None,
) -> str:
    parts = [SOURCE_AUTHORITY, code, learner_id, course_id]
    if lesson_id:
        parts.append(lesson_id)
    return ":".join(parts)


def _attention_item(
    *,
    code: TeacherAttentionCode,
    severity: TeacherAttentionSeverity,
    row: Mapping[str, Any],
    reason_code: str,
    lesson_id: str | None = None,
    retry_after: Any | None = None,
    evidence: Mapping[str, Any] | None = None,
) -> TeacherAttentionItem:
    learner_id = _uuid_text(row["learner_id"])
    course_id = _uuid_text(row["course_id"])
    return TeacherAttentionItem(
        attention_id=_attention_id(
            code=code,
            learner_id=learner_id,
            course_id=course_id,
            lesson_id=lesson_id,
        ),
        severity=severity,
        code=code,
        learner_id=UUID(learner_id),
        course_id=UUID(course_id),
        lesson_id=UUID(_uuid_text(lesson_id)) if lesson_id else None,
        source_authority=SOURCE_AUTHORITY,
        reason_code=reason_code,
        message_text_id=f"teacher_operations.attention.{code}",
        retry_after=retry_after,
        evidence=dict(evidence or {}),
        allowed_actions=_row_actions(row),
    )


async def _intro_lock_states(
    rows: Sequence[Mapping[str, Any]],
    *,
    teacher_id: str,
) -> dict[str, dict[str, Any]]:
    learner_ids = sorted({_uuid_text(row["learner_id"]) for row in rows})
    return await intro_selection_state.read_intro_selection_locks(
        user_ids=learner_ids,
        teacher_id=teacher_id,
    )


def _attention_for_row(
    row: Mapping[str, Any],
    *,
    intro_lock: Mapping[str, Any] | None = None,
    course_family_next_step: Mapping[str, Any] | None = None,
) -> list[TeacherAttentionItem]:
    items: list[TeacherAttentionItem] = []
    source_grants_access = bool(row.get("enrollment_source_grants_access"))
    course_renderable = bool(row.get("course_renderable"))
    if not source_grants_access:
        items.append(
            _attention_item(
                code="access_missing",
                severity="blocked",
                row=row,
                reason_code="enrollment_source_does_not_grant_course_access",
                evidence={
                    "enrollment_source": row.get("source"),
                    "required_enrollment_source": row.get("required_enrollment_source"),
                },
            )
        )
    elif not course_renderable:
        items.append(
            _attention_item(
                code="course_access_denied",
                severity="blocked",
                row=row,
                reason_code="course_not_renderable_for_learner_access",
                evidence={
                    "visibility": row.get("visibility"),
                    "content_ready": row.get("content_ready"),
                },
            )
        )
    elif _access(row).is_in_drip:
        lesson_id = _text(row.get("current_lesson_id")) or None
        items.append(
            _attention_item(
                code="lesson_drip_locked",
                severity="info",
                row=row,
                lesson_id=lesson_id,
                retry_after=row.get("next_unlock_at"),
                reason_code="learner_has_locked_lessons",
                evidence={
                    "available_lesson_count": row.get("available_lesson_count"),
                    "total_lesson_count": row.get("total_lesson_count"),
                    "current_unlock_position": row.get("current_unlock_position"),
                },
            )
        )

    if (
        _text(row.get("required_enrollment_source")) == "intro"
        and intro_lock
        and bool(intro_lock.get("selection_locked"))
    ):
        items.append(
            _attention_item(
                code="intro_selection_locked",
                severity="action_needed",
                row=row,
                reason_code=_text(intro_lock.get("selection_lock_reason"))
                or "intro_selection_locked",
                evidence=dict(intro_lock),
            )
        )

    if course_family_next_step and course_family_next_step.get("outcome") == "blocked":
        blocked_reason = course_family_next_step.get("blocked_reason")
        reason_code = (
            _text(blocked_reason.get("code"))
            if isinstance(blocked_reason, Mapping)
            else _text(course_family_next_step.get("reason_code"))
        )
        items.append(
            _attention_item(
                code="course_family_progression_blocked",
                severity="blocked",
                row=row,
                reason_code=reason_code or "course_family_progression_blocked",
                evidence={
                    "outcome": course_family_next_step.get("outcome"),
                    "target_course_id": course_family_next_step.get("target_course_id"),
                    "target_lesson_id": course_family_next_step.get("target_lesson_id"),
                },
            )
        )

    if bool(row.get("schedule_locked")):
        items.append(
            _attention_item(
                code="authoring_lock_risk",
                severity="info",
                row=row,
                reason_code="course_schedule_locked_after_first_enrollment",
                evidence={
                    "drip_mode": row.get("drip_mode"),
                    "schedule_locked": row.get("schedule_locked"),
                },
            )
        )
    return items


def _attention_state(
    items: Sequence[TeacherAttentionItem],
) -> TeacherLearnerAttentionState:
    if any(item.severity == "blocked" for item in items):
        severity: TeacherAttentionStateSeverity = "blocked"
    elif any(item.severity == "action_needed" for item in items):
        severity = "action_needed"
    elif items:
        severity = "info"
    else:
        severity = "none"
    return TeacherLearnerAttentionState(
        severity=severity,
        codes=[item.code for item in items],
    )


def _learner_row(
    row: Mapping[str, Any],
    attention: Sequence[TeacherAttentionItem],
) -> TeacherLearnerRow:
    return TeacherLearnerRow(
        row_id=f"{_uuid_text(row['learner_id'])}:{_uuid_text(row['course_id'])}",
        learner=_learner_identity(row),
        course=_course_ref(row),
        enrollment=_enrollment(row),
        access=_access(row),
        progress=_progress(row),
        current_lesson=_current_lesson(row),
        attention_state=_attention_state(attention),
        actions=_row_actions(row),
    )


def _course_summary(
    course: Mapping[str, Any],
    *,
    learner_count: int,
) -> TeacherCourseSummary:
    drip_authoring = course.get("drip_authoring")
    if not isinstance(drip_authoring, Mapping):
        drip_authoring = {
            "mode": "no_drip_immediate_access",
            "schedule_locked": False,
            "lock_reason": None,
        }
    return TeacherCourseSummary(
        course_id=UUID(_uuid_text(course["id"])),
        slug=_text(course.get("slug")),
        title=_text(course.get("title")),
        course_group_id=UUID(_uuid_text(course["course_group_id"])),
        group_position=int(course.get("group_position") or 0),
        visibility=_text(course.get("visibility")) or None,
        required_enrollment_source=_text(course.get("required_enrollment_source"))
        or None,
        enrollable=bool(course.get("enrollable")),
        purchasable=bool(course.get("purchasable")),
        drip_authoring=TeacherCourseDripAuthoring(
            mode=_text(drip_authoring.get("mode")),
            schedule_locked=bool(drip_authoring.get("schedule_locked")),
            lock_reason=_text(drip_authoring.get("lock_reason")) or None,
        ),
        learner_count=learner_count,
    )


def _filter_courses(
    courses: Sequence[Mapping[str, Any]],
    filters: TeacherOperationsFilters,
) -> list[Mapping[str, Any]]:
    course_ids = set(filters.course_ids)
    family_ids = set(filters.course_family_ids)
    filtered = []
    for course in courses:
        course_id = _uuid_text(course["id"])
        family_id = _uuid_text(course["course_group_id"])
        if course_ids and course_id not in course_ids:
            continue
        if family_ids and family_id not in family_ids:
            continue
        filtered.append(course)
    return filtered


async def build_teacher_operations_projection(
    teacher_user: Mapping[str, Any],
    filters: TeacherOperationsFilters | None = None,
) -> TeacherOperationsProjection:
    service_started_at = teacher_operations_observability.start_boundary(
        "service_entered",
        "service",
        active_only=True,
    )
    try:
        teacher_id = _teacher_id(teacher_user)
        normalized_filters = _normalize_filters(filters)
        course_started_at = teacher_operations_observability.start_boundary(
            "course_projection_started",
            "course_projection",
            active_only=True,
        )
        try:
            all_courses = list(
                await courses_service.list_studio_courses(teacher_id=teacher_id)
            )
            scoped_courses = _filter_courses(all_courses, normalized_filters)
            scoped_course_ids = tuple(
                _uuid_text(course["id"]) for course in scoped_courses
            )
            scoped_family_ids = tuple(
                sorted(
                    {_uuid_text(course["course_group_id"]) for course in scoped_courses}
                )
            )
        except Exception as exc:
            teacher_operations_observability.complete_boundary(
                "course_projection_completed",
                "course_projection",
                "failed",
                started_at=course_started_at,
                failure_class=teacher_operations_observability.failure_class(exc),
                active_only=True,
            )
            raise
        teacher_operations_observability.complete_boundary(
            "course_projection_completed",
            "course_projection",
            "completed",
            started_at=course_started_at,
            active_only=True,
        )

        learner_started_at = teacher_operations_observability.start_boundary(
            "learner_projection_started",
            "learner_projection",
            active_only=True,
        )
        try:
            learner_counts = (
                await teacher_operations_repo.count_teacher_learners_by_course(
                    teacher_id=teacher_id,
                    course_ids=scoped_course_ids if scoped_course_ids else (),
                )
            )
            learner_rows = await teacher_operations_repo.list_teacher_learner_rows(
                teacher_id=teacher_id,
                course_ids=scoped_course_ids if scoped_course_ids else (),
            )
        except Exception as exc:
            teacher_operations_observability.complete_boundary(
                "learner_projection_completed",
                "learner_projection",
                "failed",
                started_at=learner_started_at,
                failure_class=teacher_operations_observability.failure_class(exc),
                active_only=True,
            )
            raise
        teacher_operations_observability.complete_boundary(
            "learner_projection_completed",
            "learner_projection",
            "completed",
            started_at=learner_started_at,
            active_only=True,
        )

        attention_started_at = teacher_operations_observability.start_boundary(
            "attention_projection_started",
            "attention_projection",
            active_only=True,
        )
        try:
            intro_locks = await _intro_lock_states(learner_rows, teacher_id=teacher_id)

            attention: list[TeacherAttentionItem] = []
            learners: list[TeacherLearnerRow] = []
            for row in learner_rows:
                row_attention = _attention_for_row(
                    row,
                    intro_lock=intro_locks.get(_uuid_text(row["learner_id"])),
                )
                attention.extend(row_attention)
                learners.append(_learner_row(row, row_attention))
        except Exception as exc:
            teacher_operations_observability.complete_boundary(
                "attention_projection_completed",
                "attention_projection",
                "failed",
                started_at=attention_started_at,
                failure_class=teacher_operations_observability.failure_class(exc),
                active_only=True,
            )
            raise
        teacher_operations_observability.complete_boundary(
            "attention_projection_completed",
            "attention_projection",
            "completed",
            started_at=attention_started_at,
            active_only=True,
        )

        course_summaries = [
            _course_summary(
                course,
                learner_count=learner_counts.get(_uuid_text(course["id"]), 0),
            )
            for course in scoped_courses
        ]
        has_purchase_course = any(course.purchasable for course in course_summaries)
        projection = TeacherOperationsProjection(
            schema_version=SCHEMA_VERSION,
            projection_version=PROJECTION_VERSION,
            generated_at=_utcnow(),
            source_authority=SOURCE_AUTHORITY,
            teacher=TeacherProjectionTeacher(
                user_id=UUID(teacher_id),
                role=_text(teacher_user.get("role")) or "teacher",
                status="active",
            ),
            scope=TeacherProjectionScope(
                teacher_id=UUID(teacher_id),
                course_ids=_optional_uuid_list(normalized_filters.course_ids),
                course_family_ids=_optional_uuid_list(
                    normalized_filters.course_family_ids
                )
                or (
                    [UUID(value) for value in scoped_family_ids]
                    if scoped_family_ids
                    else None
                ),
            ),
            courses=course_summaries,
            learners=learners,
            attention=attention,
            actions=_global_actions(has_purchase_course),
            sources=_source_provenance(),
        )
    except Exception as exc:
        teacher_operations_observability.complete_boundary(
            "service_completed",
            "service",
            "failed",
            started_at=service_started_at,
            failure_class=teacher_operations_observability.failure_class(exc),
            active_only=True,
        )
        raise
    teacher_operations_observability.complete_boundary(
        "service_completed",
        "service",
        "completed",
        started_at=service_started_at,
        active_only=True,
    )
    return projection


def _timeline_items(
    rows: Sequence[Mapping[str, Any]],
) -> list[TeacherLessonTimelineItem]:
    items: list[TeacherLessonTimelineItem] = []
    first_available_incomplete = next(
        (
            row
            for row in rows
            if row.get("completed_at") is None
            and bool(row.get("identity_access_granted"))
        ),
        None,
    )
    current_lesson_id = (
        _uuid_text(first_available_incomplete["lesson_id"])
        if first_available_incomplete
        else None
    )
    for row in rows:
        lesson_id = _uuid_text(row["lesson_id"])
        completed = row.get("completed_at") is not None
        available = bool(row.get("identity_access_granted"))
        if completed:
            progression = "completed"
        elif current_lesson_id == lesson_id:
            progression = "current"
        else:
            progression = "upcoming"
        items.append(
            TeacherLessonTimelineItem(
                lesson_id=UUID(lesson_id),
                title=_text(row.get("title")),
                position=int(row.get("position") or 0),
                availability="unlocked" if available else "locked",
                progression=progression,
                completed_at=row.get("completed_at"),
            )
        )
    return items


def _latest_completion(
    timeline: Sequence[Mapping[str, Any]],
) -> TeacherLatestCompletion | None:
    completed = [row for row in timeline if row.get("completed_at") is not None]
    if not completed:
        return None
    latest = max(
        completed,
        key=lambda row: (row["completed_at"], _uuid_text(row["lesson_id"])),
    )
    completion_id = _text(latest.get("completion_id")) or None
    if completion_id is None:
        return None
    return TeacherLatestCompletion(
        completion_id=UUID(_uuid_text(completion_id)),
        lesson_id=UUID(_uuid_text(latest["lesson_id"])),
        completed_at=latest["completed_at"],
        completion_source=_text(latest.get("completion_source")) or "unknown",
    )


async def _continue_learning(
    *,
    learner_id: str,
    course_id: str,
) -> TeacherContinueLearning | None:
    state = await learner_continue_learning_state.get_learner_continue_learning_state(
        user_id=learner_id
    )
    if state is None or _uuid_text(state.get("course_id")) != course_id:
        return None
    lesson_id = _text(state.get("lesson_id")) or None
    return TeacherContinueLearning(
        status="available" if lesson_id else "unavailable",
        target=TeacherContinueLearningTarget(
            lesson_id=UUID(_uuid_text(lesson_id)),
            course_id=UUID(course_id),
        )
        if lesson_id
        else None,
        last_opened_at=state.get("last_opened_at"),
        update_source=_text(state.get("update_source")) or None,
    )


async def _course_family_next_step(
    *,
    learner_id: str,
    course_id: str,
    latest_completion: TeacherLatestCompletion | None,
) -> dict[str, Any] | None:
    if latest_completion is None:
        return None
    completion = {
        "id": str(latest_completion.completion_id),
        "course_id": course_id,
        "lesson_id": str(latest_completion.lesson_id),
        "completed_at": latest_completion.completed_at,
        "completion_source": latest_completion.completion_source,
    }
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        outcome = (
            await learner_course_family_progression_service.evaluate_after_completion(
                user_id=learner_id,
                source_course_id=course_id,
                source_lesson_id=str(latest_completion.lesson_id),
                completion=completion,
                completion_status="accepted",
                app_entry_validated=True,
                conn=conn,
            )
        )
    return _sanitize_course_family_next_step(outcome)


def _sanitize_course_family_next_step(
    outcome: Mapping[str, Any],
) -> dict[str, Any]:
    sanitized = dict(outcome)
    evidence = sanitized.get("evidence")
    if isinstance(evidence, Mapping):
        sanitized_evidence = dict(evidence)
        if "evaluated_at" in sanitized_evidence:
            sanitized_evidence.pop("evaluated_at", None)
            sanitized_evidence["evaluated_at_omitted_reason"] = (
                "volatile_source_timestamp"
            )
        sanitized["evidence"] = sanitized_evidence
    return sanitized


async def build_teacher_learner_detail_projection(
    teacher_user: Mapping[str, Any],
    learner_id: str,
    course_id: str,
) -> TeacherLearnerDetailProjection:
    teacher_id = _teacher_id(teacher_user)
    normalized_learner_id = _uuid_text(learner_id)
    normalized_course_id = _uuid_text(course_id)
    try:
        await studio_authority.get_course_for_teacher_or_404(
            normalized_course_id,
            teacher_id,
        )
    except HTTPException as exc:
        if exc.status_code == status.HTTP_403_FORBIDDEN:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Learner course projection not found",
            ) from exc
        raise
    row = await teacher_operations_repo.get_teacher_learner_row(
        teacher_id=teacher_id,
        learner_id=normalized_learner_id,
        course_id=normalized_course_id,
    )
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Learner course projection not found",
        )

    timeline_rows = await teacher_operations_repo.list_teacher_lesson_timeline(
        teacher_id=teacher_id,
        learner_id=normalized_learner_id,
        course_id=normalized_course_id,
    )
    latest_completion = _latest_completion(timeline_rows)
    course_family_next_step = await _course_family_next_step(
        learner_id=normalized_learner_id,
        course_id=normalized_course_id,
        latest_completion=latest_completion,
    )
    intro_lock = await intro_selection_state.read_intro_selection_lock(
        user_id=normalized_learner_id,
        teacher_id=teacher_id,
    )
    attention = _attention_for_row(
        row,
        intro_lock=intro_lock,
        course_family_next_step=course_family_next_step,
    )
    return TeacherLearnerDetailProjection(
        learner=_learner_identity(row),
        course=_course_ref(row),
        enrollment=_enrollment(row),
        course_access=_access(row),
        progress_summary=_progress(row),
        lesson_timeline=_timeline_items(timeline_rows),
        continue_learning=await _continue_learning(
            learner_id=normalized_learner_id,
            course_id=normalized_course_id,
        ),
        latest_completion=latest_completion,
        course_family_next_step=course_family_next_step,
        attention=attention,
        actions=_row_actions(row),
        sources=_source_provenance(),
    )


__all__ = [
    "TeacherOperationsFilters",
    "build_teacher_learner_detail_projection",
    "build_teacher_operations_projection",
]
