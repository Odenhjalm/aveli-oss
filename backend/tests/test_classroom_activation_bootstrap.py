from __future__ import annotations

import inspect

from fastapi import HTTPException
import pytest

from app import schemas
from app.repositories import classroom_conversations as conversation_repo
from app.services import (
    classroom_projection_service,
    home_entry_view_service,
    studio_classroom_service,
)


pytestmark = pytest.mark.anyio("asyncio")

TEACHER_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
OTHER_TEACHER_ID = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
COURSE_GROUP_ID = "99999999-9999-9999-9999-999999999999"
CLASSROOM_ID = "33333333-3333-3333-3333-333333333333"
COURSE_ID = "11111111-1111-1111-1111-111111111111"
CONVERSATION_ID = "44444444-4444-4444-4444-444444444444"
ROOT_THREAD_ID = "55555555-5555-5555-5555-555555555555"


class _FakeConnection:
    def __init__(self) -> None:
        self.commits = 0
        self.rollbacks = 0

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        self.rollbacks += 1


class _FakeConnectionContext:
    def __init__(self, conn: _FakeConnection) -> None:
        self.conn = conn

    async def __aenter__(self) -> _FakeConnection:
        return self.conn

    async def __aexit__(self, exc_type, exc, tb) -> None:  # noqa: ANN001
        return None


class _FakePool:
    def __init__(self, conn: _FakeConnection) -> None:
        self.conn = conn

    def connection(self) -> _FakeConnectionContext:
        return _FakeConnectionContext(self.conn)


class _FakeCursor:
    def __init__(self, conn: "_FakeCursorConnection") -> None:
        self.conn = conn

    async def __aenter__(self) -> "_FakeCursor":
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:  # noqa: ANN001
        return None

    async def execute(self, query: str, params: tuple[object, ...]) -> None:
        self.conn.queries.append((query, params))

    async def fetchone(self) -> dict[str, object] | None:
        return self.conn.rows.pop(0)


class _FakeCursorConnection:
    def __init__(self, rows: list[dict[str, object] | None]) -> None:
        self.rows = rows
        self.queries: list[tuple[str, tuple[object, ...]]] = []

    def cursor(self, *, row_factory=None) -> _FakeCursor:  # noqa: ANN001
        return _FakeCursor(self)


def _classroom_row() -> dict[str, object]:
    return {
        "id": CLASSROOM_ID,
        "course_group_id": COURSE_GROUP_ID,
        "course_id": None,
        "lesson_id": None,
        "lifecycle_status": "active",
    }


def _conversation_identity() -> dict[str, object]:
    return {
        "conversation_id": CONVERSATION_ID,
        "classroom_id": CLASSROOM_ID,
        "lifecycle_status": "active",
        "root_thread_id": ROOT_THREAD_ID,
    }


def _course_entry_summary() -> schemas.CourseEntrySummary:
    return schemas.CourseEntrySummary(
        cover=schemas.CourseEntrySummaryCover(
            url="https://cdn.example/course-cover.jpg",
            alt="Course A cover",
        ),
        lesson_title="Lesson 1",
        lesson_label="Introduktion",
        cta=schemas.CourseEntrySummaryCTA(
            label="Fortsätt",
            action=schemas.CourseEntrySummaryCTAAction(
                route="/course/course-a",
                course_id=COURSE_ID,
                course_slug="course-a",
            ),
        ),
    )


def _access_evaluation() -> classroom_projection_service.ClassroomAccessEvaluation:
    return classroom_projection_service.ClassroomAccessEvaluation(
        classroom=_classroom_row(),
        access=schemas.ClassroomAccessDecision(
            allowed=True,
            role="teacher",
            reason_code="teacher_course_family_owner",
            authority_source="teacher_rights_course_family_ownership",
        ),
        authorized_courses=[
            schemas.ClassroomAuthorizedCourse(
                course_id=COURSE_ID,
                slug="course-a",
                title="Course A",
                group_position=0,
                progression_label="Introduktion",
                entry=_course_entry_summary(),
            )
        ],
        course_family_name="Course Family",
    )


def _install_entry_view_empty_surfaces(monkeypatch) -> None:
    async def fake_teacher_board(classroom_id: str):
        return schemas.ClassroomTeacherBoardProjection(
            state="empty",
            visibility="visible",
            reason_code="teacher_board_empty",
        )

    async def fake_next_gathering(classroom_id: str):
        return schemas.ClassroomNextGatheringProjection(
            state="empty",
            visibility="visible",
            reason_code="next_gathering_empty",
        )

    async def fake_course_material(
        *,
        classroom_id: str,
        user_id: str,
        subject_role: str | None = None,
    ):
        return schemas.ClassroomCourseMaterialProjection(
            state="empty",
            visibility="visible",
            reason_code="course_material_empty",
            items=[],
            unread_count=0,
        )

    async def fake_live_state(
        *,
        classroom_id: str,
        user_id: str,
        subject_role: str | None = None,
    ):
        return schemas.ClassroomLiveProjection(
            state="unavailable",
            visibility="visible",
            reason_code="live_unavailable",
        )

    async def fake_replay(
        *,
        classroom_id: str,
        user_id: str,
        subject_role: str | None = None,
    ):
        return schemas.ClassroomReplayProjection(
            state="unavailable",
            visibility="visible",
            reason_code="classroom.replay.unavailable",
            items=[],
            pending_count=0,
        )

    monkeypatch.setattr(
        classroom_projection_service.classroom_teacher_board_service,
        "read_teacher_board_projection",
        fake_teacher_board,
    )
    monkeypatch.setattr(
        classroom_projection_service.classroom_next_gathering_service,
        "read_next_gathering_projection",
        fake_next_gathering,
    )
    monkeypatch.setattr(
        classroom_projection_service.classroom_course_material_service,
        "read_course_material_summary_for_entry_view",
        fake_course_material,
    )
    monkeypatch.setattr(
        classroom_projection_service.classroom_live_projection_service,
        "read_live_state_summary_for_entry_view",
        fake_live_state,
    )
    monkeypatch.setattr(
        classroom_projection_service.classroom_replay_service,
        "read_replay_summary_for_entry_view",
        fake_replay,
    )


async def test_active_classroom_creation_bootstraps_conversation_identity(
    monkeypatch,
    caplog,
) -> None:
    conn = _FakeConnection()
    calls: list[tuple[str, object]] = []

    async def fake_get_course_family(course_group_id: str):
        return {"id": course_group_id, "teacher_id": TEACHER_ID}

    async def fake_get_current_classroom_by_course_group_id(course_group_id: str):
        return None

    async def fake_create_classroom(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is conn
        calls.append(("classroom", kwargs))
        return _classroom_row()

    async def fake_create_active_teacher_participant(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is conn
        calls.append(("teacher_participant", kwargs))
        return {
            "classroom_id": kwargs["classroom_id"],
            "subject_id": kwargs["subject_id"],
            "participant_role": "teacher",
            "participant_status": "active",
        }

    async def fake_ensure_classroom_conversation_identity(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is conn
        calls.append(("conversation_identity", kwargs))
        return _conversation_identity()

    monkeypatch.setattr(studio_classroom_service, "pool", _FakePool(conn))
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
        fake_create_classroom,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "create_active_teacher_participant",
        fake_create_active_teacher_participant,
    )
    monkeypatch.setattr(
        studio_classroom_service.conversation_repo,
        "ensure_classroom_conversation_identity",
        fake_ensure_classroom_conversation_identity,
    )

    caplog.set_level("INFO", logger=studio_classroom_service.__name__)
    response = await studio_classroom_service.create_classroom(
        schemas.StudioClassroomCreateRequest(
            course_group_id=COURSE_GROUP_ID,
            classroom_status="active",
        ),
        teacher_id=TEACHER_ID,
    )

    assert str(response.classroom.classroom_id) == CLASSROOM_ID
    assert response.classroom.classroom_status == "active"
    assert [name for name, _ in calls] == [
        "classroom",
        "teacher_participant",
        "conversation_identity",
    ]
    assert conn.commits == 1
    assert conn.rollbacks == 0
    teacher_call = calls[1][1]
    assert teacher_call["classroom_id"] == CLASSROOM_ID
    assert teacher_call["subject_id"] == TEACHER_ID
    conversation_call = calls[2][1]
    assert conversation_call["classroom_id"] == CLASSROOM_ID

    events = [
        record.classroom_substrate_alignment
        for record in caplog.records
        if hasattr(record, "classroom_substrate_alignment")
    ]
    assert any(
        event["event_type"] == "conversation_identity_bootstrapped"
        and event["authority_class"] == "classroom_conversation_identity"
        and event["conversation_id"] == CONVERSATION_ID
        and event["root_thread_id"] == ROOT_THREAD_ID
        for event in events
    )


async def test_activation_bootstrap_rolls_back_when_conversation_identity_fails(
    monkeypatch,
) -> None:
    conn = _FakeConnection()

    async def fake_get_course_family(course_group_id: str):
        return {"id": course_group_id, "teacher_id": TEACHER_ID}

    async def fake_get_current_classroom_by_course_group_id(course_group_id: str):
        return None

    async def fake_create_classroom(**kwargs):  # noqa: ANN003
        return _classroom_row()

    async def fake_create_active_teacher_participant(**kwargs):  # noqa: ANN003
        return {}

    async def failing_ensure_classroom_conversation_identity(**kwargs):  # noqa: ANN003
        raise RuntimeError("conversation_missing")

    monkeypatch.setattr(studio_classroom_service, "pool", _FakePool(conn))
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
        fake_create_classroom,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "create_active_teacher_participant",
        fake_create_active_teacher_participant,
    )
    monkeypatch.setattr(
        studio_classroom_service.conversation_repo,
        "ensure_classroom_conversation_identity",
        failing_ensure_classroom_conversation_identity,
    )

    with pytest.raises(RuntimeError, match="conversation_missing"):
        await studio_classroom_service.create_classroom(
            schemas.StudioClassroomCreateRequest(
                course_group_id=COURSE_GROUP_ID,
                classroom_status="active",
            ),
            teacher_id=TEACHER_ID,
        )

    assert conn.commits == 0
    assert conn.rollbacks == 1


async def test_duplicate_classroom_does_not_duplicate_conversation_identity(
    monkeypatch,
) -> None:
    async def fake_get_course_family(course_group_id: str):
        return {"id": course_group_id, "teacher_id": TEACHER_ID}

    async def fake_get_current_classroom_by_course_group_id(course_group_id: str):
        return _classroom_row()

    async def forbidden_create_classroom(**kwargs):  # noqa: ANN003
        raise AssertionError("duplicate creation must be blocked before insert")

    async def forbidden_ensure_classroom_conversation_identity(**kwargs):  # noqa: ANN003
        raise AssertionError("duplicate creation must not create conversation identity")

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
    monkeypatch.setattr(
        studio_classroom_service.conversation_repo,
        "ensure_classroom_conversation_identity",
        forbidden_ensure_classroom_conversation_identity,
    )

    with pytest.raises(studio_classroom_service.ClassroomCourseFamilyAlreadyExistsError):
        await studio_classroom_service.create_classroom(
            schemas.StudioClassroomCreateRequest(course_group_id=COURSE_GROUP_ID),
            teacher_id=TEACHER_ID,
        )


async def test_classroom_creation_still_requires_course_family_teacher_owner(
    monkeypatch,
) -> None:
    async def fake_get_course_family(course_group_id: str):
        return {"id": course_group_id, "teacher_id": OTHER_TEACHER_ID}

    async def forbidden_get_current_classroom_by_course_group_id(course_group_id: str):
        raise AssertionError("ownership denial must happen before classroom lookup")

    monkeypatch.setattr(
        studio_classroom_service.courses_repo,
        "get_course_family",
        fake_get_course_family,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "get_current_classroom_by_course_group_id",
        forbidden_get_current_classroom_by_course_group_id,
    )

    with pytest.raises(HTTPException) as exc_info:
        await studio_classroom_service.create_classroom(
            schemas.StudioClassroomCreateRequest(course_group_id=COURSE_GROUP_ID),
            teacher_id=TEACHER_ID,
        )

    assert exc_info.value.status_code == 403


async def test_activation_bundle_unblocks_entry_view_and_home_projection(
    monkeypatch,
) -> None:
    conn = _FakeConnection()
    identity_by_classroom: dict[str, dict[str, object]] = {}

    async def fake_get_course_family(course_group_id: str):
        return {"id": course_group_id, "teacher_id": TEACHER_ID}

    async def fake_get_current_classroom_by_course_group_id(course_group_id: str):
        return None

    async def fake_create_classroom(**kwargs):  # noqa: ANN003
        return _classroom_row()

    async def fake_create_active_teacher_participant(**kwargs):  # noqa: ANN003
        return {}

    async def fake_ensure_classroom_conversation_identity(**kwargs):  # noqa: ANN003
        identity_by_classroom[kwargs["classroom_id"]] = _conversation_identity()
        return identity_by_classroom[kwargs["classroom_id"]]

    async def fake_read_classroom_access(
        classroom_id: str,
        *,
        user_id: str,
        subject_role: str | None,
        app_entry_allowed: bool,
    ):
        assert classroom_id == CLASSROOM_ID
        assert app_entry_allowed is True
        return _access_evaluation()

    async def fake_get_conversation_identity_by_classroom_id(classroom_id: str):
        return identity_by_classroom.get(classroom_id)

    async def fake_list_messages_for_conversation(
        *,
        conversation_id: str,
        include_teacher_only: bool,
    ):
        return []

    async def fake_get_read_state(*, conversation_id: str, subject_id: str):
        return None

    async def fake_list_home_classroom_candidate_rows(
        *,
        subject_id: str,
        limit: int | None = None,
    ):
        return [
            {
                "classroom_id": CLASSROOM_ID,
                "course_group_id": COURSE_GROUP_ID,
                "course_family_title": "Course Family",
            }
        ]

    async def fake_read_home_classroom_access_summary(
        classroom_id: str,
        *,
        user_id: str,
        subject_role: str | None,
        app_entry_allowed: bool,
        access_facts=None,
    ):
        assert classroom_id == CLASSROOM_ID
        assert user_id == TEACHER_ID
        assert subject_role == "teacher"
        assert app_entry_allowed is True
        access = _access_evaluation().access
        return classroom_projection_service.HomeClassroomAccessSummary(
            access=access,
            visible=True,
            routable=True,
            authorized_course_count=1,
        )

    monkeypatch.setattr(studio_classroom_service, "pool", _FakePool(conn))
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
        fake_create_classroom,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "create_active_teacher_participant",
        fake_create_active_teacher_participant,
    )
    monkeypatch.setattr(
        studio_classroom_service.conversation_repo,
        "ensure_classroom_conversation_identity",
        fake_ensure_classroom_conversation_identity,
    )
    monkeypatch.setattr(
        classroom_projection_service,
        "read_classroom_access",
        fake_read_classroom_access,
    )
    monkeypatch.setattr(
        home_entry_view_service.classrooms_repo,
        "list_home_classroom_candidate_rows",
        fake_list_home_classroom_candidate_rows,
    )
    monkeypatch.setattr(
        classroom_projection_service,
        "read_home_classroom_access_summary",
        fake_read_home_classroom_access_summary,
    )
    monkeypatch.setattr(
        conversation_repo,
        "get_conversation_identity_by_classroom_id",
        fake_get_conversation_identity_by_classroom_id,
    )
    monkeypatch.setattr(
        conversation_repo,
        "list_messages_for_conversation",
        fake_list_messages_for_conversation,
    )
    monkeypatch.setattr(conversation_repo, "get_read_state", fake_get_read_state)
    _install_entry_view_empty_surfaces(monkeypatch)

    await studio_classroom_service.create_classroom(
        schemas.StudioClassroomCreateRequest(
            course_group_id=COURSE_GROUP_ID,
            classroom_status="active",
        ),
        teacher_id=TEACHER_ID,
    )

    view = await classroom_projection_service.read_classroom_entry_view(
        CLASSROOM_ID,
        user_id=TEACHER_ID,
        subject_role="teacher",
    )
    assert view is not None
    assert str(view.conversation.conversation_id) == CONVERSATION_ID
    assert str(view.conversation.root_thread_id) == ROOT_THREAD_ID
    assert view.teacher_board.state == "empty"
    assert view.course_material.state == "empty"
    assert view.replay.state == "unavailable"
    assert view.live_state.state == "unavailable"

    home_classrooms = await home_entry_view_service._home_classrooms_projection(
        user_id=TEACHER_ID,
        subject_role="teacher",
    )
    assert len(home_classrooms) == 1
    assert str(home_classrooms[0].classroom_id) == CLASSROOM_ID
    assert home_classrooms[0].action.route == f"/classrooms/{CLASSROOM_ID}"


async def test_conversation_identity_ensure_is_idempotent_with_database_trigger() -> None:
    conn = _FakeCursorConnection(
        [
            None,
            {
                "conversation_id": CONVERSATION_ID,
                "classroom_id": CLASSROOM_ID,
                "lifecycle_status": "active",
            },
            None,
            {
                "root_thread_id": ROOT_THREAD_ID,
                "conversation_id": CONVERSATION_ID,
                "thread_kind": "root",
                "thread_status": "active",
            },
        ]
    )

    identity = await conversation_repo.ensure_classroom_conversation_identity(
        classroom_id=CLASSROOM_ID,
        conn=conn,
    )

    assert identity == _conversation_identity()
    assert len(conn.queries) == 4
    assert "on conflict (classroom_id) do nothing" in conn.queries[0][0].lower()
    assert (
        "on conflict (conversation_id, thread_kind) do nothing"
        in conn.queries[2][0].lower()
    )


def test_activation_bootstrap_does_not_create_future_subsystems() -> None:
    source = inspect.getsource(studio_classroom_service.create_classroom).lower()

    assert "ensure_classroom_conversation_identity" in source
    assert "create_active_teacher_participant" in source
    for forbidden in (
        "classroom_teacher_board",
        "classroom_course_material",
        "classroom_replay",
        "classroom_live",
        "create_schedule(",
        "create_session(",
        "append_message(",
        "post_message(",
    ):
        assert forbidden not in source
