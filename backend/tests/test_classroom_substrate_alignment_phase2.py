from __future__ import annotations

import hashlib
import inspect
from pathlib import Path

import pytest

from app import schemas
from app.repositories import classrooms as classrooms_repo
from app.services import studio_classroom_service


pytestmark = pytest.mark.anyio("asyncio")

ROOT_DIR = Path(__file__).resolve().parents[2]
SLOTS_DIR = ROOT_DIR / "backend" / "supabase" / "baseline_v2_slots"
PHASE2_SLOT = SLOTS_DIR / "V2_0105_classroom_course_family_identity.sql"

TEACHER_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
COURSE_GROUP_ID = "99999999-9999-9999-9999-999999999999"
OTHER_COURSE_GROUP_ID = "88888888-8888-8888-8888-888888888888"
COURSE_ID = "11111111-1111-1111-1111-111111111111"
LESSON_ID = "22222222-2222-2222-2222-222222222222"
CLASSROOM_ID = "33333333-3333-3333-3333-333333333333"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def test_phase2_slot_appends_course_family_identity_without_editing_history() -> None:
    source = PHASE2_SLOT.read_text(encoding="utf-8").lower()

    assert _sha256(SLOTS_DIR / "V2_0055_live_classroom_identity_schedule_session.sql") == (
        "7e100def799346eaa84fbff94380fb63d6927ba2d3f088b5c96bcf9020c191e5"
    )
    assert _sha256(SLOTS_DIR / "V2_0056_live_classroom_participant_current_state.sql") == (
        "a799ddb5c3452f66522a7e5f1155ae2d518a14d7b63d8a1b70f3133f095eb487"
    )
    assert "alter table app.classrooms" in source
    assert "add column if not exists course_group_id uuid" in source
    assert "alter column course_group_id set not null" in source
    assert "alter column course_id drop not null" in source
    assert "references app.course_families (id)" in source
    assert "classrooms_current_course_group_id_key" in source
    assert "where lifecycle_status in ('draft', 'active')" in source
    assert "compatibility pointer" in source
    for forbidden in (
        "app.livekit",
        "provider_room",
        "create table app.classroom_chat",
        "insert into app.notifications",
        "app.lesson_completions",
        "app.course_drip",
    ):
        assert forbidden not in source


def test_phase2_slot_fails_closed_for_missing_or_ambiguous_mapping() -> None:
    source = PHASE2_SLOT.read_text(encoding="utf-8").lower()

    assert "cannot be aligned to a course family" in source
    assert "multiple current classrooms" in source
    assert "raise exception" in source
    assert "classrooms_course_family_match" in source
    assert "course_id must belong to classroom course_group_id" in source


def test_classroom_repository_reads_and_writes_course_family_identity() -> None:
    source = "\n".join(
        [
            inspect.getsource(classrooms_repo.create_classroom),
            inspect.getsource(classrooms_repo.get_classroom_by_id),
            inspect.getsource(classrooms_repo.get_classroom_by_id_for_update),
            inspect.getsource(classrooms_repo.get_session_by_id),
            inspect.getsource(classrooms_repo.get_session_by_id_for_update),
            inspect.getsource(classrooms_repo.get_current_classroom_by_course_group_id),
        ]
    ).lower()

    assert "course_group_id" in source
    assert "from app.classrooms" in source
    assert "from app.classroom_sessions" in source
    assert "ambiguous current course family classroom mapping" in source
    for forbidden in (
        "update app.courses",
        "insert into app.courses",
        "delete from app.courses",
        "update app.lessons",
        "insert into app.lessons",
        "delete from app.lessons",
        "app.livekit",
        "provider_room",
        "chat",
    ):
        assert forbidden not in source


async def test_mismatched_legacy_course_family_fails_closed_before_create(
    monkeypatch,
) -> None:
    async def fake_get_course_for_teacher_or_404(course_id: str, teacher_id: str):
        return {"id": course_id, "course_group_id": COURSE_GROUP_ID}

    async def forbidden_create_classroom(**kwargs):  # noqa: ANN003
        raise AssertionError("mismatched identity must not create a classroom")

    monkeypatch.setattr(
        studio_classroom_service.studio_authority,
        "get_course_for_teacher_or_404",
        fake_get_course_for_teacher_or_404,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "create_classroom",
        forbidden_create_classroom,
    )

    with pytest.raises(studio_classroom_service.ClassroomCourseFamilyMismatchError):
        await studio_classroom_service.create_classroom(
            schemas.StudioClassroomCreateRequest(
                course_group_id=OTHER_COURSE_GROUP_ID,
                course_id=COURSE_ID,
            ),
            teacher_id=TEACHER_ID,
        )


async def test_existing_current_course_family_classroom_blocks_duplicate(
    monkeypatch,
) -> None:
    async def fake_get_course_family(course_group_id: str):
        return {"id": course_group_id, "teacher_id": TEACHER_ID}

    async def fake_get_current_classroom_by_course_group_id(course_group_id: str):
        return {
            "id": CLASSROOM_ID,
            "course_group_id": course_group_id,
            "course_id": None,
            "lesson_id": None,
            "lifecycle_status": "active",
        }

    async def forbidden_create_classroom(**kwargs):  # noqa: ANN003
        raise AssertionError("duplicate Course Family Classroom must not be created")

    monkeypatch.setattr(
        studio_classroom_service.courses_repo,
        "get_course_family",
        fake_get_course_family,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "get_current_classroom_by_course_group_id",
        fake_get_current_classroom_by_course_group_id,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "create_classroom",
        forbidden_create_classroom,
    )

    with pytest.raises(studio_classroom_service.ClassroomCourseFamilyAlreadyExistsError):
        await studio_classroom_service.create_classroom(
            schemas.StudioClassroomCreateRequest(course_group_id=COURSE_GROUP_ID),
            teacher_id=TEACHER_ID,
        )


async def test_alignment_observability_records_authority_class_without_mutation(
    monkeypatch,
    caplog,
) -> None:
    async def fake_get_course_for_teacher_or_404(course_id: str, teacher_id: str):
        return {"id": course_id, "course_group_id": COURSE_GROUP_ID}

    async def fake_get_course_family(course_group_id: str):
        return {"id": course_group_id, "teacher_id": TEACHER_ID}

    monkeypatch.setattr(
        studio_classroom_service.studio_authority,
        "get_course_for_teacher_or_404",
        fake_get_course_for_teacher_or_404,
    )
    monkeypatch.setattr(
        studio_classroom_service.courses_repo,
        "get_course_family",
        fake_get_course_family,
    )

    caplog.set_level("INFO", logger=studio_classroom_service.__name__)
    resolved = await studio_classroom_service._resolve_classroom_create_identity(
        schemas.StudioClassroomCreateRequest(
            course_group_id=COURSE_GROUP_ID,
            course_id=COURSE_ID,
            lesson_id=None,
        ),
        teacher_id=TEACHER_ID,
    )

    assert resolved == (COURSE_GROUP_ID, COURSE_ID, None)
    events = [
        record.classroom_substrate_alignment
        for record in caplog.records
        if hasattr(record, "classroom_substrate_alignment")
    ]
    assert [event["event_type"] for event in events] == [
        "legacy_mapping_evaluated",
        "substrate_alignment_evaluated",
    ]
    assert all(
        event["authority_class"] == "course_family_classroom_identity"
        for event in events
    )
    assert all(event["course_mutation"] is False for event in events)
    assert all(event["lesson_mutation"] is False for event in events)


def test_phase2_keeps_subordinate_surfaces_subordinate() -> None:
    source = "\n".join(
        [
            PHASE2_SLOT.read_text(encoding="utf-8"),
            inspect.getsource(classrooms_repo.create_active_teacher_participant),
            inspect.getsource(classrooms_repo.create_schedule),
            inspect.getsource(classrooms_repo.create_session),
            inspect.getsource(classrooms_repo.append_session_lifecycle_event),
        ]
    ).lower()

    assert "course_group_id" in source
    assert "classroom_id" in source
    for subordinate in (
        "app.classroom_participants",
        "app.classroom_schedules",
        "app.classroom_sessions",
        "app.classroom_session_events",
    ):
        assert subordinate in source
    assert "authorized_courses" not in source
    assert "teacher_board" not in source
    assert "course_material" not in source
    assert "create table app.classroom_replays" not in source
    assert "livekit" not in source
