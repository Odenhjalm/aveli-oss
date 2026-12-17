from __future__ import annotations

import inspect
import json
from pathlib import Path
from uuid import uuid4

import pytest

from app import schemas
from app.repositories import courses as courses_repo
from app.routes import studio
from app.services import courses_service, safe_removal_worker

pytestmark = pytest.mark.anyio("asyncio")

ROOT = Path(__file__).resolve().parents[2]
PHASE_2A_SLOT = (
    ROOT
    / "backend"
    / "supabase"
    / "baseline_v2_slots"
    / "V2_0062_phase_2a_safe_course_content_removal.sql"
)


async def test_correction_remove_lesson_route_returns_retired_audit(monkeypatch):
    lesson_id = str(uuid4())
    course_id = str(uuid4())
    audit_id = str(uuid4())
    hard_delete_audit_id = str(uuid4())
    teacher_id = str(uuid4())
    calls: list[dict[str, str]] = []

    async def fake_correction_remove_lesson(
        lesson_id_arg: str,
        *,
        teacher_id: str,
        reason: str,
    ) -> dict[str, str]:
        calls.append(
            {
                "lesson_id": lesson_id_arg,
                "teacher_id": teacher_id,
                "reason": reason,
            }
        )
        return {
            "id": lesson_id_arg,
            "course_id": course_id,
            "audit_id": audit_id,
            "hard_deleted": True,
            "hard_delete_audit_id": hard_delete_audit_id,
        }

    async def fake_get_lesson_for_teacher_or_404(
        lesson_id_arg: str,
        teacher_id_arg: str,
    ) -> dict[str, str]:
        return {
            "id": lesson_id_arg,
            "course_id": course_id,
            "teacher_id": teacher_id_arg,
        }

    async def fake_dependency_confirmation(**_kwargs):
        return None

    async def fake_append_invalidation(*_args, **_kwargs) -> None:
        return None

    monkeypatch.setattr(
        studio.courses_service,
        "correction_remove_lesson",
        fake_correction_remove_lesson,
    )
    monkeypatch.setattr(
        studio.studio_authority,
        "get_lesson_for_teacher_or_404",
        fake_get_lesson_for_teacher_or_404,
    )
    monkeypatch.setattr(
        studio,
        "_require_special_offer_course_dependency_confirmation",
        fake_dependency_confirmation,
    )
    monkeypatch.setattr(
        studio,
        "_append_special_offer_package_description_invalidation",
        fake_append_invalidation,
    )

    response = await studio.correction_remove_lesson(
        lesson_id,
        schemas.StudioCorrectionRemoveRequest(reason="teacher correction"),
        {"id": teacher_id},
    )

    assert response.removed is True
    assert response.retired is True
    assert response.target == "lesson"
    assert str(response.target_id) == lesson_id
    assert str(response.course_id) == course_id
    assert str(response.lesson_id) == lesson_id
    assert response.exercise_id is None
    assert str(response.audit_id) == audit_id
    assert response.hard_deleted is True
    assert str(response.hard_delete_audit_id) == hard_delete_audit_id
    assert calls == [
        {
            "lesson_id": lesson_id,
            "teacher_id": teacher_id,
            "reason": "teacher correction",
        }
    ]


async def test_correction_remove_exercise_route_maps_guard_violation(monkeypatch):
    exercise_id = str(uuid4())
    course_id = str(uuid4())

    async def fake_correction_remove_lesson_exercise(*args, **kwargs):
        raise courses_service.StudioSafeRemovalBlockedError(
            target="exercise",
            target_id=exercise_id,
            course_id=course_id,
            reason_code="completion_exists",
        )

    monkeypatch.setattr(
        studio.courses_service,
        "correction_remove_lesson_exercise",
        fake_correction_remove_lesson_exercise,
    )

    response = await studio.correction_remove_lesson_exercise(
        exercise_id,
        schemas.StudioCorrectionRemoveRequest(reason="teacher correction"),
        {"id": str(uuid4())},
    )
    payload = json.loads(response.body)

    assert response.status_code == 409
    assert payload == {
        "code": "studio_correction_remove_blocked",
        "detail": "studio_correction_remove_blocked",
        "target": "exercise",
        "target_id": exercise_id,
        "course_id": course_id,
        "blocked": True,
        "reason_code": "completion_exists",
    }


async def test_safe_removal_worker_deletes_only_eligible_candidates(monkeypatch):
    deleted: list[tuple[str, str]] = []
    blocked_exercise_id = str(uuid4())
    course_id = str(uuid4())

    async def fake_candidates(*, limit: int):
        assert limit == 10
        return [
            {
                "target_type": "lesson",
                "lesson_id": str(uuid4()),
            },
            {
                "target_type": "exercise",
                "exercise_id": blocked_exercise_id,
            },
        ]

    async def fake_hard_delete_lesson(lesson_id: str, **kwargs):
        deleted.append(("lesson", lesson_id))
        return True

    async def fake_hard_delete_exercise(exercise_id: str, **kwargs):
        raise courses_repo.SafeRemovalBlockedError(
            target="exercise",
            target_id=exercise_id,
            course_id=course_id,
            reason_code="active_learner_not_past_target",
        )

    monkeypatch.setattr(
        safe_removal_worker.courses_repo,
        "list_retired_course_content_removal_candidates",
        fake_candidates,
    )
    monkeypatch.setattr(
        safe_removal_worker.courses_repo,
        "hard_delete_retired_lesson",
        fake_hard_delete_lesson,
    )
    monkeypatch.setattr(
        safe_removal_worker.courses_repo,
        "hard_delete_retired_exercise",
        fake_hard_delete_exercise,
    )

    assert await safe_removal_worker.run_once(limit=10) == 1
    assert [item[0] for item in deleted] == ["lesson"]


async def test_correction_remove_service_uses_immediate_hard_delete_repo_paths(
    monkeypatch,
):
    lesson_id = str(uuid4())
    exercise_id = str(uuid4())
    course_id = str(uuid4())
    teacher_id = str(uuid4())
    calls: list[tuple[str, str, str]] = []

    async def fake_get_studio_lesson(lesson_id_arg: str):
        assert lesson_id_arg == lesson_id
        return {"id": lesson_id_arg, "course_id": course_id}

    async def fake_is_course_owner(teacher_id_arg: str, course_id_arg: str):
        assert teacher_id_arg == teacher_id
        assert course_id_arg == course_id
        return True

    async def fake_lesson_exercise_for_teacher(
        exercise_id_arg: str,
        teacher_id_arg: str,
    ):
        assert exercise_id_arg == exercise_id
        assert teacher_id_arg == teacher_id
        return {"id": exercise_id_arg, "course_id": course_id}

    async def fake_correction_remove_lesson_immediately(
        lesson_id_arg: str,
        *,
        actor_user_id: str,
        reason: str,
    ):
        calls.append(("lesson", lesson_id_arg, reason))
        assert actor_user_id == teacher_id
        return {"id": lesson_id_arg, "course_id": course_id, "audit_id": str(uuid4())}

    async def fake_correction_remove_exercise_immediately(
        exercise_id_arg: str,
        *,
        actor_user_id: str,
        reason: str,
    ):
        calls.append(("exercise", exercise_id_arg, reason))
        assert actor_user_id == teacher_id
        return {
            "id": exercise_id_arg,
            "course_id": course_id,
            "lesson_id": str(uuid4()),
            "audit_id": str(uuid4()),
        }

    async def fail_mark_lesson_retired(*args, **kwargs):
        raise AssertionError("correction remove must not stop at soft retire")

    async def fail_mark_exercise_retired(*args, **kwargs):
        raise AssertionError("correction remove must not stop at soft retire")

    monkeypatch.setattr(
        courses_service.courses_repo,
        "get_studio_lesson",
        fake_get_studio_lesson,
    )
    monkeypatch.setattr(courses_service, "is_course_owner", fake_is_course_owner)
    monkeypatch.setattr(
        courses_service,
        "_lesson_exercise_for_teacher",
        fake_lesson_exercise_for_teacher,
    )
    monkeypatch.setattr(
        courses_service.courses_repo,
        "correction_remove_lesson_immediately",
        fake_correction_remove_lesson_immediately,
    )
    monkeypatch.setattr(
        courses_service.courses_repo,
        "correction_remove_exercise_immediately",
        fake_correction_remove_exercise_immediately,
    )
    monkeypatch.setattr(
        courses_service.courses_repo,
        "mark_lesson_retired",
        fail_mark_lesson_retired,
    )
    monkeypatch.setattr(
        courses_service.courses_repo,
        "mark_exercise_retired",
        fail_mark_exercise_retired,
    )

    await courses_service.correction_remove_lesson(
        lesson_id,
        teacher_id=teacher_id,
        reason=" correction ",
    )
    await courses_service.correction_remove_lesson_exercise(
        exercise_id,
        teacher_id=teacher_id,
        reason=" correction ",
    )

    assert calls == [
        ("lesson", lesson_id, "correction"),
        ("exercise", exercise_id, "correction"),
    ]


def test_phase_2a_repository_guards_audit_and_media_policy_are_backend_owned():
    lesson_soft_delete = inspect.getsource(courses_repo.mark_lesson_retired)
    exercise_soft_delete = inspect.getsource(courses_repo.mark_exercise_retired)
    lesson_immediate_delete = inspect.getsource(
        courses_repo.correction_remove_lesson_immediately
    )
    exercise_immediate_delete = inspect.getsource(
        courses_repo.correction_remove_exercise_immediately
    )
    lesson_hard_delete = inspect.getsource(courses_repo.hard_delete_retired_lesson)
    exercise_hard_delete = inspect.getsource(courses_repo.hard_delete_retired_exercise)
    dependency_flags = inspect.getsource(courses_repo._safe_removal_course_dependency_flags)
    blocker_map = inspect.getsource(courses_repo._first_safe_removal_blocker)

    for source in (lesson_soft_delete, exercise_soft_delete):
        assert "_insert_course_content_removal_audit" in source
        assert "has_active_later_item" in source
        assert "_safe_removal_course_dependency_flags" in source

    assert "has_entitlement_dependency" in dependency_flags
    assert "teacher_manual_grant" in dependency_flags
    assert "has_certification_dependency" in dependency_flags
    assert "certification_dependency_exists" in blocker_map
    assert "entitlement_dependency_exists" in blocker_map

    assert "has_completion" in lesson_soft_delete
    assert "has_parent_completion" in exercise_soft_delete
    assert "has_active_learner_on_target" in lesson_soft_delete
    assert "has_active_learner_on_target" in exercise_soft_delete

    for source in (lesson_immediate_delete, exercise_immediate_delete):
        assert "_insert_course_content_removal_audit" in source
        assert "action=\"retired\"" in source
        assert "action=\"hard_deleted\"" in source
        assert "immediate_hard_delete" in source
        assert "_set_safe_removal_deferred_delete_context" in source
        assert "has_active_learner_on_target" in source
        assert "has_completion" in source or "has_parent_completion" in source
        assert "has_active_later_item" in source
        assert "delete from app.media_assets" not in source

    assert "update app.lesson_exercises" in lesson_immediate_delete
    assert "delete from app.lesson_media" in lesson_immediate_delete
    assert "delete from app.lesson_contents" in lesson_immediate_delete
    assert "delete from app.lessons" in lesson_immediate_delete
    assert "delete from app.lesson_exercises" in exercise_immediate_delete

    for source in (lesson_hard_delete, exercise_hard_delete):
        assert "_set_safe_removal_deferred_delete_context" in source
        assert "has_active_learner_not_past_target" in source
        assert "hard_deleted" in source
        assert "delete from app.media_assets" not in source

    assert "delete from app.lesson_media" in lesson_hard_delete


def test_phase_2a_slot_hides_retired_forward_path_and_preserves_locks():
    source = PHASE_2A_SLOT.read_text(encoding="utf-8").lower()

    for token in {
        "alter table app.lessons",
        "alter table app.lesson_exercises",
        "app.course_content_removal_audit",
        "create or replace view app.lesson_structure_surface",
        "create or replace view app.course_detail_surface",
        "create or replace view app.lesson_content_surface",
        "create or replace view app.runtime_media",
        "l.retired = false",
        "old.retired = true",
        "phase_1c_safe_optional_additive_exercise_append",
        "phase_2a_deferred_hard_delete",
        "app.safe_removal_authority",
    }:
        assert token in source

    assert "app.canonical_worker_advance_course_enrollment_drip" in source
    assert "ma.media_type <> 'video'::app.media_type" in source
    assert "delete from app.media_assets" not in source


def test_phase_2a_frontend_uses_correction_remove_label_and_endpoint():
    repository_source = (
        ROOT
        / "frontend"
        / "lib"
        / "features"
        / "studio"
        / "data"
        / "studio_repository.dart"
    ).read_text(encoding="utf-8")
    editor_source = (
        ROOT
        / "frontend"
        / "lib"
        / "features"
        / "studio"
        / "presentation"
        / "course_editor_page.dart"
    ).read_text(encoding="utf-8")

    assert "/studio/lessons/$lessonId/correction-remove" in repository_source
    assert "/studio/exercises/$exerciseId/correction-remove" in repository_source
    assert "/studio/lessons/$lessonId/retire" in repository_source
    assert "/studio/exercises/$exerciseId/retire" in repository_source
    assert "retireLesson(" in editor_source
    assert "retireLessonExercise(" in editor_source
    assert "_studioRepo.correctionRemoveLesson(" not in editor_source
    assert "_studioRepo.correctionRemoveLessonExercise(" not in editor_source
    assert "Ta bort från kursen" in editor_source
