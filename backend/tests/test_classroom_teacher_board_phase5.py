from __future__ import annotations

from datetime import datetime, timezone
import inspect

import pytest

from app import schemas
from app.services import classroom_projection_service, classroom_teacher_board_service


pytestmark = pytest.mark.anyio("asyncio")

CLASSROOM_ID = "11111111-1111-1111-1111-111111111111"
COURSE_GROUP_ID = "99999999-9999-9999-9999-999999999999"
COURSE_ID = "22222222-2222-2222-2222-222222222222"
TEACHER_ID = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
LEARNER_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
PUBLISHED_AT = datetime(2026, 5, 11, 17, 0, tzinfo=timezone.utc)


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


def _access_evaluation(
    *,
    allowed: bool,
    role: str | None,
    authority_source: str,
) -> classroom_projection_service.ClassroomAccessEvaluation:
    return classroom_projection_service.ClassroomAccessEvaluation(
        classroom={
            "id": CLASSROOM_ID,
            "course_group_id": COURSE_GROUP_ID,
            "course_id": COURSE_ID,
            "lesson_id": None,
            "lifecycle_status": "active",
        },
        access=schemas.ClassroomAccessDecision(
            allowed=allowed,
            role=role,
            reason_code=(
                "teacher_course_family_owner"
                if allowed and role == "teacher"
                else "learner_authorized_course"
            ),
            authority_source=authority_source,
        ),
        authorized_courses=[],
    )


async def test_teacher_board_empty_projection_is_deterministic(
    monkeypatch,
    caplog,
) -> None:
    async def fake_get_current_teacher_board(classroom_id: str):
        assert classroom_id == CLASSROOM_ID
        return None

    monkeypatch.setattr(
        classroom_teacher_board_service.classrooms_repo,
        "get_current_teacher_board",
        fake_get_current_teacher_board,
    )
    caplog.set_level("INFO", logger=classroom_teacher_board_service.logger.name)

    projection = await classroom_teacher_board_service.read_teacher_board_projection(
        CLASSROOM_ID
    )

    assert projection == schemas.ClassroomTeacherBoardProjection(
        state="empty",
        visibility="visible",
        reason_code="teacher_board_empty",
    )
    events = [
        record.classroom_teacher_board
        for record in caplog.records
        if hasattr(record, "classroom_teacher_board")
    ]
    assert {
        "teacher_board_requested",
        "teacher_board_version_selected",
        "teacher_board_visibility_selected",
        "teacher_board_resolved",
        "projection_completed",
    }.issubset({event["event_type"] for event in events})
    assert all(event["course_mutation"] is False for event in events)
    assert all(event["lesson_mutation"] is False for event in events)
    assert all(event["conversation_mutation"] is False for event in events)
    assert all(event["frontend_authority"] is False for event in events)


async def test_teacher_board_published_projection_selects_effective_version(
    monkeypatch,
) -> None:
    resolver_calls: list[str] = []

    async def fake_get_current_teacher_board(classroom_id: str):
        return {
            "classroom_id": classroom_id,
            "board_version": 5,
            "message": "Welcome to the week.",
            "visibility": "visible",
            "published_at": PUBLISHED_AT,
            "published_by_subject_id": TEACHER_ID,
            "teacher_display_name": "Aveli Teacher",
            "teacher_avatar_media_id": "cccccccc-cccc-cccc-cccc-cccccccccccc",
        }

    async def fake_resolve_profile_avatar_photo_url(media_asset_id: str):
        resolver_calls.append(media_asset_id)
        return "https://cdn.example/profile-avatar.jpg"

    monkeypatch.setattr(
        classroom_teacher_board_service.classrooms_repo,
        "get_current_teacher_board",
        fake_get_current_teacher_board,
    )
    monkeypatch.setattr(
        classroom_teacher_board_service,
        "resolve_profile_avatar_photo_url",
        fake_resolve_profile_avatar_photo_url,
    )

    projection = await classroom_teacher_board_service.read_teacher_board_projection(
        CLASSROOM_ID
    )

    assert projection.state == "published"
    assert projection.visibility == "visible"
    assert projection.reason_code == "teacher_board_published"
    assert projection.message == "Welcome to the week."
    assert projection.effective_version == 5
    assert projection.published_at == PUBLISHED_AT
    assert projection.teacher is not None
    assert str(projection.teacher.id) == TEACHER_ID
    assert projection.teacher.display_name == "Aveli Teacher"
    assert projection.teacher.avatar is not None
    assert projection.teacher.avatar.url == "https://cdn.example/profile-avatar.jpg"
    assert resolver_calls == ["cccccccc-cccc-cccc-cccc-cccccccccccc"]


async def test_teacher_board_suppresses_avatar_when_canonical_media_unresolved(
    monkeypatch,
) -> None:
    async def fake_get_current_teacher_board(classroom_id: str):
        return {
            "classroom_id": classroom_id,
            "board_version": 5,
            "message": "Welcome to the week.",
            "visibility": "visible",
            "published_at": PUBLISHED_AT,
            "published_by_subject_id": TEACHER_ID,
            "teacher_display_name": "Aveli Teacher",
            "teacher_avatar_media_id": "cccccccc-cccc-cccc-cccc-cccccccccccc",
        }

    async def fake_resolve_profile_avatar_photo_url(media_asset_id: str):
        assert media_asset_id == "cccccccc-cccc-cccc-cccc-cccccccccccc"
        return None

    monkeypatch.setattr(
        classroom_teacher_board_service.classrooms_repo,
        "get_current_teacher_board",
        fake_get_current_teacher_board,
    )
    monkeypatch.setattr(
        classroom_teacher_board_service,
        "resolve_profile_avatar_photo_url",
        fake_resolve_profile_avatar_photo_url,
    )

    projection = await classroom_teacher_board_service.read_teacher_board_projection(
        CLASSROOM_ID
    )

    assert projection.teacher is not None
    assert projection.teacher.display_name == "Aveli Teacher"
    assert projection.teacher.avatar is None


async def test_teacher_board_published_projection_uses_backend_teacher_fallback(
    monkeypatch,
) -> None:
    async def fake_get_current_teacher_board(classroom_id: str):
        return {
            "classroom_id": classroom_id,
            "board_version": 5,
            "message": "Welcome to the week.",
            "visibility": "visible",
            "published_at": PUBLISHED_AT,
            "published_by_subject_id": TEACHER_ID,
            "teacher_display_name": "   ",
            "teacher_avatar_media_id": None,
        }

    monkeypatch.setattr(
        classroom_teacher_board_service.classrooms_repo,
        "get_current_teacher_board",
        fake_get_current_teacher_board,
    )

    projection = await classroom_teacher_board_service.read_teacher_board_projection(
        CLASSROOM_ID
    )

    assert projection.teacher is not None
    assert str(projection.teacher.id) == TEACHER_ID
    assert projection.teacher.display_name == "Läraren"
    assert projection.teacher.avatar is None


async def test_teacher_board_hidden_projection_does_not_expose_message(
    monkeypatch,
) -> None:
    async def fake_get_current_teacher_board(classroom_id: str):
        return {
            "classroom_id": classroom_id,
            "board_version": 6,
            "message": "Internal teacher text",
            "visibility": "hidden",
            "published_at": PUBLISHED_AT,
            "published_by_subject_id": TEACHER_ID,
            "teacher_display_name": "Aveli Teacher",
            "teacher_avatar_media_id": "cccccccc-cccc-cccc-cccc-cccccccccccc",
        }

    async def forbidden_resolve_profile_avatar_photo_url(media_asset_id: str):
        raise AssertionError(f"hidden Teacher Board resolved avatar {media_asset_id}")

    monkeypatch.setattr(
        classroom_teacher_board_service.classrooms_repo,
        "get_current_teacher_board",
        fake_get_current_teacher_board,
    )
    monkeypatch.setattr(
        classroom_teacher_board_service,
        "resolve_profile_avatar_photo_url",
        forbidden_resolve_profile_avatar_photo_url,
    )

    projection = await classroom_teacher_board_service.read_teacher_board_projection(
        CLASSROOM_ID
    )

    assert projection.state == "hidden"
    assert projection.visibility == "hidden"
    assert projection.reason_code == "teacher_board_hidden"
    assert projection.message is None
    assert projection.effective_version == 6


async def test_teacher_board_read_requires_classroom_access(monkeypatch) -> None:
    read_calls: list[str] = []

    async def fake_read_classroom_access(
        classroom_id: str,
        *,
        user_id: str,
        subject_role: str | None,
        app_entry_allowed: bool,
    ):
        assert (classroom_id, user_id, subject_role, app_entry_allowed) == (
            CLASSROOM_ID,
            LEARNER_ID,
            "learner",
            True,
        )
        return _access_evaluation(
            allowed=False,
            role=None,
            authority_source="course_access",
        )

    async def forbidden_read_teacher_board_projection(classroom_id: str):
        read_calls.append(classroom_id)
        raise AssertionError("Teacher Board must not load when access is denied")

    monkeypatch.setattr(
        classroom_projection_service,
        "read_classroom_access",
        fake_read_classroom_access,
    )
    monkeypatch.setattr(
        classroom_teacher_board_service,
        "read_teacher_board_projection",
        forbidden_read_teacher_board_projection,
    )

    projection = await classroom_teacher_board_service.read_teacher_board_for_subject(
        CLASSROOM_ID,
        user_id=LEARNER_ID,
        subject_role="learner",
    )

    assert projection is None
    assert read_calls == []


async def test_teacher_board_publish_requires_teacher_rights_and_appends_version(
    monkeypatch,
    caplog,
) -> None:
    append_calls: list[tuple[str, str, str, str]] = []
    conn = _FakeConnection()

    async def fake_read_classroom_access(
        classroom_id: str,
        *,
        user_id: str,
        subject_role: str | None,
        app_entry_allowed: bool,
    ):
        assert (classroom_id, user_id, subject_role, app_entry_allowed) == (
            CLASSROOM_ID,
            TEACHER_ID,
            "teacher",
            True,
        )
        return _access_evaluation(
            allowed=True,
            role="teacher",
            authority_source="teacher_rights_course_family_ownership",
        )

    async def fake_append_teacher_board_version(
        *,
        classroom_id: str,
        message: str,
        visibility: str,
        published_by_subject_id: str,
        conn,
    ):
        append_calls.append(
            (classroom_id, message, visibility, published_by_subject_id)
        )
        return {
            "classroom_id": classroom_id,
            "board_version": 1,
            "message": message,
            "visibility": visibility,
            "published_at": PUBLISHED_AT,
            "published_by_subject_id": published_by_subject_id,
        }

    async def fake_get_current_teacher_board(classroom_id: str):
        return {
            "classroom_id": classroom_id,
            "board_version": 1,
            "message": "Teacher notice.",
            "visibility": "visible",
            "published_at": PUBLISHED_AT,
            "published_by_subject_id": TEACHER_ID,
            "teacher_display_name": "Aveli Teacher",
            "teacher_avatar_media_id": "cccccccc-cccc-cccc-cccc-cccccccccccc",
        }

    async def fake_resolve_profile_avatar_photo_url(media_asset_id: str):
        assert media_asset_id == "cccccccc-cccc-cccc-cccc-cccccccccccc"
        return "https://cdn.example/profile-avatar.jpg"

    monkeypatch.setattr(
        classroom_projection_service,
        "read_classroom_access",
        fake_read_classroom_access,
    )
    monkeypatch.setattr(classroom_teacher_board_service, "pool", _FakePool(conn))
    monkeypatch.setattr(
        classroom_teacher_board_service.classrooms_repo,
        "append_teacher_board_version",
        fake_append_teacher_board_version,
    )
    monkeypatch.setattr(
        classroom_teacher_board_service.classrooms_repo,
        "get_current_teacher_board",
        fake_get_current_teacher_board,
    )
    monkeypatch.setattr(
        classroom_teacher_board_service,
        "resolve_profile_avatar_photo_url",
        fake_resolve_profile_avatar_photo_url,
    )
    caplog.set_level("INFO", logger=classroom_teacher_board_service.logger.name)

    response = await classroom_teacher_board_service.publish_teacher_board(
        CLASSROOM_ID,
        schemas.StudioTeacherBoardPublishRequest(
            message="  Teacher notice.  ",
        ),
        teacher_id=TEACHER_ID,
    )

    assert append_calls == [(CLASSROOM_ID, "Teacher notice.", "visible", TEACHER_ID)]
    assert conn.commits == 1
    assert conn.rollbacks == 0
    assert response.teacher_board.state == "published"
    assert response.teacher_board.message == "Teacher notice."
    assert response.teacher_board.effective_version == 1
    assert response.teacher_board.teacher is not None
    assert response.teacher_board.teacher.display_name == "Aveli Teacher"
    assert response.teacher_board.teacher.avatar is not None
    assert (
        response.teacher_board.teacher.avatar.url
        == "https://cdn.example/profile-avatar.jpg"
    )
    events = [
        record.classroom_teacher_board
        for record in caplog.records
        if hasattr(record, "classroom_teacher_board")
    ]
    assert {
        "teacher_board_requested",
        "teacher_authority_evaluated",
        "teacher_board_version_selected",
        "teacher_board_visibility_selected",
        "teacher_board_resolved",
        "projection_completed",
    }.issubset({event["event_type"] for event in events})
    assert any(
        event["event_type"] == "teacher_authority_evaluated"
        and event["authority_source"] == "teacher_rights_course_family_ownership"
        for event in events
    )
    assert all(event["conversation_mutation"] is False for event in events)


async def test_teacher_board_remove_requires_teacher_rights_and_appends_hidden_version(
    monkeypatch,
    caplog,
) -> None:
    remove_calls: list[tuple[str, str]] = []
    conn = _FakeConnection()

    async def fake_read_classroom_access(
        classroom_id: str,
        *,
        user_id: str,
        subject_role: str | None,
        app_entry_allowed: bool,
    ):
        assert (classroom_id, user_id, subject_role, app_entry_allowed) == (
            CLASSROOM_ID,
            TEACHER_ID,
            "teacher",
            True,
        )
        return _access_evaluation(
            allowed=True,
            role="teacher",
            authority_source="teacher_rights_course_family_ownership",
        )

    async def fake_append_teacher_board_removal_version(
        *,
        classroom_id: str,
        published_by_subject_id: str,
        conn,
    ):
        remove_calls.append((classroom_id, published_by_subject_id))
        return {
            "classroom_id": classroom_id,
            "board_version": 2,
            "message": "Removed guidance remains historical.",
            "visibility": "hidden",
            "published_at": PUBLISHED_AT,
        }

    monkeypatch.setattr(
        classroom_projection_service,
        "read_classroom_access",
        fake_read_classroom_access,
    )
    monkeypatch.setattr(classroom_teacher_board_service, "pool", _FakePool(conn))
    monkeypatch.setattr(
        classroom_teacher_board_service.classrooms_repo,
        "append_teacher_board_removal_version",
        fake_append_teacher_board_removal_version,
    )
    caplog.set_level("INFO", logger=classroom_teacher_board_service.logger.name)

    response = await classroom_teacher_board_service.remove_teacher_board(
        CLASSROOM_ID,
        teacher_id=TEACHER_ID,
    )

    assert remove_calls == [(CLASSROOM_ID, TEACHER_ID)]
    assert conn.commits == 1
    assert conn.rollbacks == 0
    assert response.teacher_board.state == "hidden"
    assert response.teacher_board.visibility == "hidden"
    assert response.teacher_board.message is None
    assert response.teacher_board.effective_version == 2
    events = [
        record.classroom_teacher_board
        for record in caplog.records
        if hasattr(record, "classroom_teacher_board")
    ]
    assert {
        "teacher_board_requested",
        "teacher_authority_evaluated",
        "teacher_board_version_selected",
        "teacher_board_visibility_selected",
        "teacher_board_resolved",
        "projection_completed",
    }.issubset({event["event_type"] for event in events})
    assert any(
        event["event_type"] == "teacher_board_requested"
        and event["result"] == "remove_intent"
        for event in events
    )
    assert all(event["conversation_mutation"] is False for event in events)


async def test_teacher_board_remove_rejects_learner_authority(monkeypatch) -> None:
    async def fake_read_classroom_access(
        classroom_id: str,
        *,
        user_id: str,
        subject_role: str | None,
        app_entry_allowed: bool,
    ):
        return _access_evaluation(
            allowed=True,
            role="learner",
            authority_source="course_access",
        )

    async def forbidden_append_teacher_board_removal_version(**kwargs):  # noqa: ANN003
        raise AssertionError("learners must not remove Teacher Board publication")

    monkeypatch.setattr(
        classroom_projection_service,
        "read_classroom_access",
        fake_read_classroom_access,
    )
    monkeypatch.setattr(
        classroom_teacher_board_service.classrooms_repo,
        "append_teacher_board_removal_version",
        forbidden_append_teacher_board_removal_version,
    )

    with pytest.raises(classroom_teacher_board_service.TeacherBoardForbiddenError):
        await classroom_teacher_board_service.remove_teacher_board(
            CLASSROOM_ID,
            teacher_id=LEARNER_ID,
        )


async def test_teacher_board_publish_rejects_learner_authority(monkeypatch) -> None:
    async def fake_read_classroom_access(
        classroom_id: str,
        *,
        user_id: str,
        subject_role: str | None,
        app_entry_allowed: bool,
    ):
        return _access_evaluation(
            allowed=True,
            role="learner",
            authority_source="course_access",
        )

    async def forbidden_append_teacher_board_version(**kwargs):  # noqa: ANN003
        raise AssertionError("learners must not publish Teacher Board versions")

    monkeypatch.setattr(
        classroom_projection_service,
        "read_classroom_access",
        fake_read_classroom_access,
    )
    monkeypatch.setattr(
        classroom_teacher_board_service.classrooms_repo,
        "append_teacher_board_version",
        forbidden_append_teacher_board_version,
    )

    with pytest.raises(classroom_teacher_board_service.TeacherBoardForbiddenError):
        await classroom_teacher_board_service.publish_teacher_board(
            CLASSROOM_ID,
            schemas.StudioTeacherBoardPublishRequest(message="Learner attempt."),
            teacher_id=LEARNER_ID,
        )


async def test_teacher_board_publish_fails_closed_when_classroom_missing(
    monkeypatch,
) -> None:
    async def fake_read_classroom_access(
        classroom_id: str,
        *,
        user_id: str,
        subject_role: str | None,
        app_entry_allowed: bool,
    ):
        return None

    monkeypatch.setattr(
        classroom_projection_service,
        "read_classroom_access",
        fake_read_classroom_access,
    )

    with pytest.raises(classroom_teacher_board_service.TeacherBoardNotFoundError):
        await classroom_teacher_board_service.publish_teacher_board(
            CLASSROOM_ID,
            schemas.StudioTeacherBoardPublishRequest(message="Missing classroom."),
            teacher_id=TEACHER_ID,
        )


def test_teacher_board_service_is_not_conversation_or_notification_runtime() -> None:
    source = inspect.getsource(classroom_teacher_board_service).lower()
    source = source.replace('"conversation_mutation": false', "")

    for forbidden in (
        "conversation",
        "chat",
        "forum",
        "feed",
        "comment",
        "reply",
        "reaction",
        "notification",
        "livekit",
        "provider",
        "recording",
        "upload",
        "progression",
        "completion",
        "exercise",
    ):
        assert forbidden not in source
