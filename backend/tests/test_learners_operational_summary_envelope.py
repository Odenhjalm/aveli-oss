from __future__ import annotations

from datetime import datetime, timezone
import inspect
from uuid import UUID

import pytest
from pydantic import ValidationError

from app.schemas.learners_operational_summary import (
    LEARNERS_OPERATIONAL_SUMMARY_ENVELOPE_ID,
    LearnersOperationalSummaryEnvelope,
)
from app.schemas.teacher_operations import (
    SourceProvenance,
    TeacherAttentionItem,
    TeacherCourseDripAuthoring,
    TeacherCourseSummary,
    TeacherCurrentLesson,
    TeacherLearnerAccess,
    TeacherLearnerAttentionState,
    TeacherLearnerCourseRef,
    TeacherLearnerEnrollment,
    TeacherLearnerIdentity,
    TeacherLearnerProgress,
    TeacherLearnerRow,
    TeacherOperationsProjection,
    TeacherProjectionAction,
    TeacherProjectionScope,
    TeacherProjectionTeacher,
)
from app.services import learners_operational_summary_service


pytestmark = pytest.mark.anyio("asyncio")

TEACHER_ID = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
LEARNER_ID = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
SECOND_LEARNER_ID = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbc"
COURSE_ID = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"
LESSON_ID = "dddddddd-dddd-4ddd-8ddd-dddddddddddd"
ENROLLMENT_ID = "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee"
COURSE_GROUP_ID = "ffffffff-ffff-4fff-8fff-ffffffffffff"


def _now() -> datetime:
    return datetime(2026, 7, 10, 12, 0, tzinfo=timezone.utc)


def _action(
    action: str,
    *,
    enabled: bool = True,
    route_path: str | None = "/teacher/operations/learners/hidden/courses/hidden",
) -> TeacherProjectionAction:
    return TeacherProjectionAction(
        action=action,
        enabled=enabled,
        target={"learner_id": LEARNER_ID, "course_id": COURSE_ID},
        reason=None if enabled else "source_blocked",
        route_path=route_path,
        authority_note="Projection descriptor only.",
    )


def _learner_row(
    *,
    learner_id: str = LEARNER_ID,
    course_id: str = COURSE_ID,
    completed: int = 1,
    total: int = 3,
    state: str = "in_progress",
    actions: list[TeacherProjectionAction] | None = None,
) -> TeacherLearnerRow:
    return TeacherLearnerRow(
        row_id=f"{learner_id}:{course_id}",
        learner=TeacherLearnerIdentity(
            user_id=UUID(learner_id),
            display_name="Learner One",
        ),
        course=TeacherLearnerCourseRef(
            course_id=UUID(course_id),
            slug="course-one",
            title="Course One",
            course_group_id=UUID(COURSE_GROUP_ID),
            group_position=1,
        ),
        enrollment=TeacherLearnerEnrollment(
            enrollment_id=UUID(ENROLLMENT_ID),
            source="purchase",
            granted_at=_now(),
            drip_started_at=_now(),
            current_unlock_position=2,
            next_unlock_at=_now(),
        ),
        access=TeacherLearnerAccess(
            can_access=True,
            required_enrollment_source="purchase",
            is_in_drip=True,
        ),
        progress=TeacherLearnerProgress(
            completed_lesson_count=completed,
            total_lesson_count=total,
            available_lesson_count=2,
            percent=round((completed / total) * 100, 2),
            last_activity_at=_now(),
            state=state,  # type: ignore[arg-type]
        ),
        current_lesson=TeacherCurrentLesson(
            lesson_id=UUID(LESSON_ID),
            title="Hidden Lesson Title",
            position=2,
            availability_state="unlocked",
            progression_state="current",
        ),
        attention_state=TeacherLearnerAttentionState(
            severity="blocked",
            codes=["access_missing"],
        ),
        actions=actions if actions is not None else [_action("create_direct_access_grant")],
    )


def _attention(
    *,
    learner_id: str = LEARNER_ID,
    course_id: str = COURSE_ID,
    code: str = "access_missing",
    severity: str = "blocked",
) -> TeacherAttentionItem:
    return TeacherAttentionItem(
        attention_id=f"teacher_operations_projection:{code}:{learner_id}:{course_id}",
        severity=severity,  # type: ignore[arg-type]
        code=code,  # type: ignore[arg-type]
        learner_id=UUID(learner_id),
        course_id=UUID(course_id),
        lesson_id=UUID(LESSON_ID),
        source_authority="teacher_operations_projection",
        reason_code="enrollment_source_does_not_grant_course_access",
        message_text_id=f"teacher_operations.attention.{code}",
        retry_after=_now(),
        evidence={
            "available_lesson_count": 2,
            "total_lesson_count": 3,
            "private_detail": "must_not_be_exposed",
        },
        allowed_actions=[_action("open_learner_detail")],
    )


def _sources() -> list[SourceProvenance]:
    return [
        SourceProvenance(
            source="studio_course_scope",
            authority="teacher course ownership",
            module_path="backend.app.services.studio_authority",
            symbol="get_course_for_teacher_or_404",
            note="Teacher detail scope is enforced with existing Studio ownership authority.",
        ),
        SourceProvenance(
            source="course_enrollment_access",
            authority="course_enrollments + enrollment_lesson_access",
            module_path="backend.app.services.courses_service",
            symbol="read_canonical_course_access",
            note="Access classification follows existing enrollment rules.",
        ),
        SourceProvenance(
            source="lesson_completions",
            authority="lesson completion repository",
            module_path="backend.app.repositories.lesson_completions",
            symbol="list_course_lesson_completions",
            note="Completion evidence stays upstream.",
        ),
        SourceProvenance(
            source="course_family_progression",
            authority="learner course-family progression service",
            module_path="backend.app.services.learner_course_family_progression_service",
            symbol="evaluate_after_completion",
            note="Detail-only progression evidence remains source-owned.",
        ),
    ]


def _projection(
    *,
    learners: list[TeacherLearnerRow] | None = None,
    attention: list[TeacherAttentionItem] | None = None,
    actions: list[TeacherProjectionAction] | None = None,
    sources: list[SourceProvenance] | None = None,
) -> TeacherOperationsProjection:
    return TeacherOperationsProjection(
        schema_version="teacher_operations_projection.v1",
        projection_version="teacher_operations_projection.backend.v1",
        generated_at=_now(),
        source_authority="teacher_operations_projection",
        teacher=TeacherProjectionTeacher(
            user_id=UUID(TEACHER_ID),
            role="teacher",
            status="active",
        ),
        scope=TeacherProjectionScope(
            teacher_id=UUID(TEACHER_ID),
            course_ids=None,
            course_family_ids=[UUID(COURSE_GROUP_ID)],
        ),
        courses=[
            TeacherCourseSummary(
                course_id=UUID(COURSE_ID),
                slug="course-one",
                title="Course One",
                course_group_id=UUID(COURSE_GROUP_ID),
                group_position=1,
                visibility="public",
                required_enrollment_source="purchase",
                enrollable=True,
                purchasable=True,
                drip_authoring=TeacherCourseDripAuthoring(
                    mode="drip",
                    schedule_locked=True,
                    lock_reason="existing_enrollments",
                ),
                learner_count=1,
            )
        ],
        learners=learners if learners is not None else [_learner_row()],
        attention=attention if attention is not None else [_attention()],
        actions=actions if actions is not None else [_action("create_invitation")],
        sources=sources if sources is not None else _sources(),
    )


def test_envelope_preserves_learners_summary_ownership() -> None:
    envelope = (
        learners_operational_summary_service.produce_learners_operational_summary_envelope(
            _projection(),
            produced_at=_now(),
        )
    )

    assert envelope.envelope_id == LEARNERS_OPERATIONAL_SUMMARY_ENVELOPE_ID
    assert envelope.operational_space == "learners"
    assert envelope.envelope_owner == "learner_authority"
    assert envelope.summary_owner == "learner_authority"
    assert envelope.freshness == "fresh"
    assert envelope.availability == "available"
    assert envelope.accepted_teacher_relevance == "blocked"
    assert "teacher_operations_projection" in envelope.source_authorities
    assert "course_enrollment_access" in envelope.source_authorities
    assert {
        action.target_source_authority
        for action in envelope.delegated_action_references
    } >= {
        "communication_intent_platform_authority",
        "direct_access_grant_authority",
        "teacher_operations_projection",
    }
    assert any(item.kind == "learner_risk" for item in envelope.meaning)
    assert any(item.kind == "access_effect" for item in envelope.meaning)


def test_envelope_exposes_references_not_raw_projection_payload() -> None:
    envelope = (
        learners_operational_summary_service.produce_learners_operational_summary_envelope(
            _projection(),
            produced_at=_now(),
        )
    )

    dumped = envelope.model_dump(mode="json")
    rendered = repr(dumped)

    assert dumped["source_projection_references"] == [
        {
            "projection_ref": f"teacher_operations_projection:{TEACHER_ID}",
            "source_authority": "teacher_operations_projection",
            "projection_type": "teacher_operations_projection",
            "projection_version": "teacher_operations_projection.backend.v1",
            "accepted_at": "2026-07-10T12:00:00Z",
        }
    ]
    assert "Learner One" not in rendered
    assert "Course One" not in rendered
    assert "Hidden Lesson Title" not in rendered
    assert ENROLLMENT_ID not in rendered
    assert "available_lesson_count" not in rendered
    assert "total_lesson_count" not in rendered
    assert "private_detail" not in rendered
    assert "route_path" not in rendered
    assert "/teacher/operations" not in rendered
    assert "primary_teacher_outcome" not in rendered
    assert "teacher_capability" not in rendered
    assert "summary_composition" not in rendered


def test_absent_envelope_preserves_absence_without_claiming_empty_work() -> None:
    envelope = (
        learners_operational_summary_service.produce_learners_operational_summary_envelope(
            None,
            produced_at=_now(),
        )
    )

    assert envelope.freshness == "absent"
    assert envelope.availability == "absent"
    assert envelope.lifecycle == "absent"
    assert envelope.accepted_teacher_relevance == "none"
    assert envelope.meaning == ()
    assert envelope.source_projection_references == ()
    assert any(
        "not proof that learner source work is absent" in limit
        for limit in envelope.trust_limits
    )


def test_degraded_and_conflicting_projection_states_remain_visible() -> None:
    degraded = (
        learners_operational_summary_service.produce_learners_operational_summary_envelope(
            _projection(sources=[]),
            produced_at=_now(),
        )
    )
    conflicting = (
        learners_operational_summary_service.produce_learners_operational_summary_envelope(
            _projection(
                learners=[_learner_row()],
                attention=[
                    _attention(
                        learner_id=SECOND_LEARNER_ID,
                        course_id=COURSE_ID,
                    )
                ],
            ),
            produced_at=_now(),
        )
    )

    assert degraded.freshness == "degraded"
    assert degraded.availability == "degraded"
    assert any(item.kind == "safe_wait" for item in degraded.meaning)
    assert conflicting.freshness == "conflicting"
    assert conflicting.availability == "unavailable"
    assert conflicting.accepted_teacher_relevance == "blocked"


def test_schema_rejects_tos_owned_or_unaccepted_envelope_content() -> None:
    with pytest.raises(ValidationError):
        LearnersOperationalSummaryEnvelope(
            freshness="fresh",
            availability="available",
            lifecycle="accepted",
            accepted_teacher_relevance="normal",
            summary_meaning="Invalid owner.",
            produced_at=_now(),
            summary_owner="teacher_operating_system",
        )

    with pytest.raises(ValidationError):
        LearnersOperationalSummaryEnvelope(
            freshness="fresh",
            availability="available",
            lifecycle="accepted",
            accepted_teacher_relevance="normal",
            summary_meaning="No unaccepted authority.",
            produced_at=_now(),
            source_authorities=("teacher_operating_system",),
        )

    with pytest.raises(ValidationError):
        LearnersOperationalSummaryEnvelope(
            freshness="fresh",
            availability="available",
            lifecycle="accepted",
            accepted_teacher_relevance="normal",
            summary_meaning="No extra TOS fields.",
            produced_at=_now(),
            primary_teacher_outcome="guide_learner_forward",
        )


def test_rejects_mismatched_projection_authority() -> None:
    projection = _projection().model_copy(
        update={"source_authority": "teacher_operating_system"}
    )

    with pytest.raises(ValueError, match="accepted Teacher Operations projection"):
        learners_operational_summary_service.produce_learners_operational_summary_envelope(
            projection,  # type: ignore[arg-type]
            produced_at=_now(),
        )


def test_service_imports_no_forbidden_consumers_or_raw_storage() -> None:
    source = inspect.getsource(learners_operational_summary_service)

    forbidden_imports = (
        "from ..repositories",
        "import repositories",
        "frontend.",
        "providers.",
        "from ..routes",
        "import routes",
        "teacher_operating_system",
        "communication_operational_summary",
        "teaching_operational_summary",
    )
    for forbidden in forbidden_imports:
        assert forbidden not in source


def test_learners_capabilities_boundary_flags() -> None:
    capabilities = (
        learners_operational_summary_service.read_learners_operational_summary_capabilities()
    )

    assert capabilities["canonical_operational_summary_envelope"] is True
    assert capabilities["source_authorities_own_truth"] is True
    assert capabilities["learner_authority_owns_envelope"] is True
    assert capabilities["tos_owns_summary_composition_only"] is True
    assert capabilities["consumes_accepted_teacher_operations_projection"] is True
    assert capabilities["raw_projection_exposure"] is False
    assert capabilities["raw_database_rows"] is False
    assert capabilities["raw_learner_lists"] is False
    assert capabilities["frontend_inference"] is False
    assert capabilities["dashboard_behavior"] is False
    assert capabilities["provider_state"] is False
    assert capabilities["primary_teacher_outcome"] is False
    assert capabilities["teacher_capability"] is False
    assert capabilities["summary_composition"] is False
    assert capabilities["command_execution"] is False
