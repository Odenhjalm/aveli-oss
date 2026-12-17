from __future__ import annotations

from datetime import datetime, timezone
import inspect
from pathlib import Path

import pytest

from app import schemas
from app.repositories import classroom_conversations as conversation_repo
from app.services import classroom_conversation_service, classroom_projection_service


pytestmark = pytest.mark.anyio("asyncio")

CLASSROOM_ID = "11111111-1111-1111-1111-111111111111"
COURSE_GROUP_ID = "99999999-9999-9999-9999-999999999999"
COURSE_ID = "22222222-2222-2222-2222-222222222222"
CONVERSATION_ID = "66666666-6666-6666-6666-666666666666"
THREAD_ID = "77777777-7777-7777-7777-777777777777"
MESSAGE_ID = "88888888-8888-8888-8888-888888888888"
MESSAGE_B_ID = "88888888-8888-8888-8888-888888888889"
LEARNER_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
TEACHER_ID = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
OTHER_USER_ID = "cccccccc-cccc-cccc-cccc-cccccccccccc"
NOW = datetime(2026, 5, 11, 17, 0, tzinfo=timezone.utc)
ROOT_DIR = Path(__file__).resolve().parents[2]
PHASE7_SLOT = (
    ROOT_DIR
    / "backend"
    / "supabase"
    / "baseline_v2_slots"
    / "V2_0107_classroom_conversation.sql"
)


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


def _identity() -> dict[str, object]:
    return {
        "conversation_id": CONVERSATION_ID,
        "classroom_id": CLASSROOM_ID,
        "lifecycle_status": "active",
        "root_thread_id": THREAD_ID,
    }


def _message_row(
    *,
    message_id: str = MESSAGE_ID,
    sequence: int = 1,
    author_id: str | None = LEARNER_ID,
    lifecycle_status: str = "accepted",
    visibility: str = "visible",
    message_body: str | None = "A calm question.",
    pinned: bool = False,
) -> dict[str, object]:
    return {
        "message_id": message_id,
        "conversation_id": CONVERSATION_ID,
        "thread_id": THREAD_ID,
        "message_sequence": sequence,
        "author_subject_id": author_id,
        "author_state": "active" if author_id else "tombstoned",
        "author_display_name": None,
        "author_avatar_media_id": None,
        "message_body": message_body,
        "content_hash": "hash",
        "lifecycle_status": lifecycle_status,
        "visibility": visibility,
        "created_at": NOW,
        "updated_at": NOW,
        "pinned": pinned,
    }


def _access_evaluation(
    *,
    allowed: bool = True,
    role: str = "learner",
    authority_source: str = "course_access",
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
            role=role if allowed else None,
            reason_code=(
                "teacher_course_family_owner"
                if role == "teacher"
                else "learner_authorized_course"
            )
            if allowed
            else "no_authorized_courses",
            authority_source=authority_source,
        ),
        authorized_courses=[],
    )


def _install_read_basis(
    monkeypatch,
    *,
    evaluation: classroom_projection_service.ClassroomAccessEvaluation | None = None,
    messages: list[dict[str, object]] | None = None,
    read_sequence: int = 0,
) -> None:
    async def fake_read_classroom_access(
        classroom_id: str,
        *,
        user_id: str,
        subject_role: str | None,
        app_entry_allowed: bool,
    ):
        assert classroom_id == CLASSROOM_ID
        assert app_entry_allowed is True
        return evaluation if evaluation is not None else _access_evaluation()

    async def fake_get_identity(classroom_id: str):
        assert classroom_id == CLASSROOM_ID
        return _identity()

    async def fake_list_messages_for_conversation(
        *,
        conversation_id: str,
        include_teacher_only: bool,
    ):
        assert conversation_id == CONVERSATION_ID
        return messages or []

    async def fake_get_read_state(*, conversation_id: str, subject_id: str):
        assert conversation_id == CONVERSATION_ID
        return {
            "conversation_id": conversation_id,
            "subject_id": subject_id,
            "last_read_message_sequence": read_sequence,
            "read_at": NOW,
            "updated_at": NOW,
        }

    monkeypatch.setattr(
        classroom_projection_service,
        "read_classroom_access",
        fake_read_classroom_access,
    )
    monkeypatch.setattr(
        classroom_conversation_service.conversation_repo,
        "get_conversation_identity_by_classroom_id",
        fake_get_identity,
    )
    monkeypatch.setattr(
        classroom_conversation_service.conversation_repo,
        "list_messages_for_conversation",
        fake_list_messages_for_conversation,
    )
    monkeypatch.setattr(
        classroom_conversation_service.conversation_repo,
        "get_read_state",
        fake_get_read_state,
    )


async def test_conversation_empty_projection_is_backend_owned(
    monkeypatch,
    caplog,
) -> None:
    _install_read_basis(monkeypatch)
    caplog.set_level("INFO", logger=classroom_conversation_service.logger.name)

    projection = await classroom_conversation_service.read_conversation_for_subject(
        CLASSROOM_ID,
        user_id=LEARNER_ID,
        subject_role="learner",
    )

    assert projection is not None
    assert projection.summary.state == "empty"
    assert projection.summary.conversation_id
    assert projection.summary.root_thread_id
    assert projection.messages == []
    events = [
        record.classroom_conversation
        for record in caplog.records
        if hasattr(record, "classroom_conversation")
    ]
    assert {
        "conversation_requested",
        "conversation_resolved",
        "thread_resolved",
        "authority_source_selected",
        "read_state_evaluation",
        "projection_complete",
    }.issubset({event["event_type"] for event in events})
    assert all(event["raw_content_logged"] is False for event in events)
    assert all(event["frontend_authority"] is False for event in events)
    assert all(event["legacy_community_authority"] is False for event in events)
    assert all(event["conversation_health_dependency"] is False for event in events)
    assert all(event["notification_dependency"] is False for event in events)
    assert all(event["provider_dependency"] is False for event in events)


async def test_conversation_projection_uses_teacher_visibility_only_for_teacher(
    monkeypatch,
) -> None:
    calls: list[bool] = []

    async def fake_list_messages_for_conversation(
        *,
        conversation_id: str,
        include_teacher_only: bool,
    ):
        calls.append(include_teacher_only)
        return [
            _message_row(),
            _message_row(
                message_id=MESSAGE_B_ID,
                sequence=2,
                lifecycle_status="hidden",
                visibility="teacher_only",
                message_body="Teacher review text.",
            ),
        ]

    _install_read_basis(
        monkeypatch,
        evaluation=_access_evaluation(
            role="teacher",
            authority_source="teacher_rights_course_family_ownership",
        ),
    )
    monkeypatch.setattr(
        classroom_conversation_service.conversation_repo,
        "list_messages_for_conversation",
        fake_list_messages_for_conversation,
    )

    projection = await classroom_conversation_service.read_conversation_for_subject(
        CLASSROOM_ID,
        user_id=TEACHER_ID,
        subject_role="teacher",
    )

    assert projection is not None
    assert calls == [True]
    assert [message.lifecycle_status for message in projection.messages] == [
        "accepted",
        "hidden",
    ]


async def test_post_message_uses_backend_identity_and_ordering(
    monkeypatch,
) -> None:
    conn = _FakeConnection()
    appended: list[dict[str, object]] = []
    messages: list[dict[str, object]] = []
    _install_read_basis(monkeypatch, messages=messages)

    async def fake_get_subject_deletion_state(subject_id: str):
        assert subject_id == LEARNER_ID
        return "active"

    async def fake_append_message(**kwargs):  # noqa: ANN003
        assert kwargs["conversation_id"] == CONVERSATION_ID
        assert kwargs["root_thread_id"] == THREAD_ID
        assert kwargs["author_subject_id"] == LEARNER_ID
        assert kwargs["message_body"] == "A calm question."
        assert kwargs["authority_source"] == "course_access"
        assert len(kwargs["content_hash"]) == 64
        assert kwargs["conn"] is conn
        row = _message_row(message_body=kwargs["message_body"])
        appended.append(row)
        messages.append(row)
        return row

    monkeypatch.setattr(classroom_conversation_service, "pool", _FakePool(conn))
    monkeypatch.setattr(
        classroom_conversation_service.conversation_repo,
        "get_subject_deletion_state",
        fake_get_subject_deletion_state,
    )
    monkeypatch.setattr(
        classroom_conversation_service.conversation_repo,
        "append_message",
        fake_append_message,
    )

    response = await classroom_conversation_service.post_message(
        CLASSROOM_ID,
        schemas.ClassroomConversationPostMessageRequest(
            message_body="  A calm question.  "
        ),
        user_id=LEARNER_ID,
        subject_role="learner",
    )

    assert conn.commits == 1
    assert conn.rollbacks == 0
    assert len(appended) == 1
    assert str(response.message.message_id) == MESSAGE_ID
    assert response.message.message_sequence == 1
    # The accepted post is taken from the re-read projection, so it carries
    # the backend-owned author display -- here the fallback, because the fake
    # row names no profile.
    assert response.message.author_display.display_name == "Deltagare"
    assert response.message.author_display.avatar_url is None
    assert response.conversation.summary.latest_message_sequence == 1


async def test_teacher_post_message_uses_teacher_conversation_authority(
    monkeypatch,
) -> None:
    conn = _FakeConnection()
    appended: list[dict[str, object]] = []
    messages: list[dict[str, object]] = []
    _install_read_basis(
        monkeypatch,
        evaluation=_access_evaluation(
            role="teacher",
            authority_source="teacher_rights_course_family_ownership",
        ),
        messages=messages,
    )

    async def fake_get_subject_deletion_state(subject_id: str):
        assert subject_id == TEACHER_ID
        return "active"

    async def fake_append_message(**kwargs):  # noqa: ANN003
        assert kwargs["conversation_id"] == CONVERSATION_ID
        assert kwargs["root_thread_id"] == THREAD_ID
        assert kwargs["author_subject_id"] == TEACHER_ID
        assert kwargs["message_body"] == "A teacher reflection."
        assert kwargs["authority_source"] == "teacher_rights_course_family_ownership"
        assert len(kwargs["content_hash"]) == 64
        assert kwargs["conn"] is conn
        row = _message_row(
            author_id=TEACHER_ID,
            message_body=kwargs["message_body"],
        )
        appended.append(row)
        messages.append(row)
        return row

    monkeypatch.setattr(classroom_conversation_service, "pool", _FakePool(conn))
    monkeypatch.setattr(
        classroom_conversation_service.conversation_repo,
        "get_subject_deletion_state",
        fake_get_subject_deletion_state,
    )
    monkeypatch.setattr(
        classroom_conversation_service.conversation_repo,
        "append_message",
        fake_append_message,
    )

    response = await classroom_conversation_service.post_message(
        CLASSROOM_ID,
        schemas.ClassroomConversationPostMessageRequest(
            message_body="  A teacher reflection.  "
        ),
        user_id=TEACHER_ID,
        subject_role="teacher",
    )

    assert conn.commits == 1
    assert conn.rollbacks == 0
    assert len(appended) == 1
    assert str(response.message.author_subject_id) == TEACHER_ID
    assert response.message.message_sequence == 1
    assert response.conversation.summary.latest_message_sequence == 1


async def test_tombstoned_subject_cannot_post_and_no_message_is_appended(
    monkeypatch,
) -> None:
    _install_read_basis(monkeypatch)

    async def fake_get_subject_deletion_state(subject_id: str):
        assert subject_id == LEARNER_ID
        return "tombstoned"

    async def forbidden_append_message(**kwargs):  # noqa: ANN003
        raise AssertionError("tombstoned subject must not append Conversation message")

    monkeypatch.setattr(
        classroom_conversation_service.conversation_repo,
        "get_subject_deletion_state",
        fake_get_subject_deletion_state,
    )
    monkeypatch.setattr(
        classroom_conversation_service.conversation_repo,
        "append_message",
        forbidden_append_message,
    )

    with pytest.raises(
        classroom_conversation_service.ConversationForbiddenError,
        match="account_deletion_state_blocks_posting",
    ):
        await classroom_conversation_service.post_message(
            CLASSROOM_ID,
            schemas.ClassroomConversationPostMessageRequest(message_body="Hello"),
            user_id=LEARNER_ID,
            subject_role="learner",
        )


async def test_teacher_hide_requires_teacher_rights_and_updates_visibility(
    monkeypatch,
) -> None:
    conn = _FakeConnection()
    events: list[tuple[str, str | None, str]] = []
    messages = [
        _message_row(
            lifecycle_status="hidden",
            visibility="teacher_only",
            message_body="A calm question.",
        )
    ]
    _install_read_basis(
        monkeypatch,
        evaluation=_access_evaluation(
            role="teacher",
            authority_source="teacher_rights_course_family_ownership",
        ),
        messages=messages,
    )

    async def fake_get_message_for_update(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is conn
        return _message_row()

    async def fake_update_message_lifecycle(**kwargs):  # noqa: ANN003
        assert kwargs["next_lifecycle_status"] == "hidden"
        assert kwargs["visibility"] == "teacher_only"
        assert kwargs["message_body"] == "A calm question."
        return messages[0]

    async def fake_remove_active_pin_for_message(**kwargs):  # noqa: ANN003
        assert kwargs["message_id"] == MESSAGE_ID
        return 1

    async def fake_append_message_event(**kwargs):  # noqa: ANN003
        events.append(
            (
                kwargs["event_type"],
                kwargs["previous_lifecycle_status"],
                kwargs["next_lifecycle_status"],
            )
        )
        return {"event_id": "event"}

    monkeypatch.setattr(classroom_conversation_service, "pool", _FakePool(conn))
    monkeypatch.setattr(
        classroom_conversation_service.conversation_repo,
        "get_message_for_update",
        fake_get_message_for_update,
    )
    monkeypatch.setattr(
        classroom_conversation_service.conversation_repo,
        "update_message_lifecycle",
        fake_update_message_lifecycle,
    )
    monkeypatch.setattr(
        classroom_conversation_service.conversation_repo,
        "remove_active_pin_for_message",
        fake_remove_active_pin_for_message,
    )
    monkeypatch.setattr(
        classroom_conversation_service.conversation_repo,
        "append_message_event",
        fake_append_message_event,
    )

    response = await classroom_conversation_service.hide_message(
        CLASSROOM_ID,
        MESSAGE_ID,
        schemas.ClassroomConversationReasonRequest(reason_code="teacher_review"),
        teacher_id=TEACHER_ID,
    )

    assert conn.commits == 1
    assert response.message.lifecycle_status == "hidden"
    assert response.message.visibility == "teacher_only"
    assert events == [("message_hidden", "accepted", "hidden")]


async def test_learner_cannot_hide_messages(monkeypatch) -> None:
    _install_read_basis(monkeypatch, evaluation=_access_evaluation(role="learner"))

    with pytest.raises(
        classroom_conversation_service.ConversationForbiddenError,
        match="teacher_conversation_authority_required",
    ):
        await classroom_conversation_service.hide_message(
            CLASSROOM_ID,
            MESSAGE_ID,
            schemas.ClassroomConversationReasonRequest(),
            teacher_id=LEARNER_ID,
        )


async def test_author_delete_requires_message_author(monkeypatch) -> None:
    conn = _FakeConnection()
    _install_read_basis(monkeypatch)

    async def fake_get_message_for_update(**kwargs):  # noqa: ANN003
        return _message_row(author_id=OTHER_USER_ID)

    async def forbidden_update(**kwargs):  # noqa: ANN003
        raise AssertionError("non-author must not delete Conversation message")

    monkeypatch.setattr(classroom_conversation_service, "pool", _FakePool(conn))
    monkeypatch.setattr(
        classroom_conversation_service.conversation_repo,
        "get_message_for_update",
        fake_get_message_for_update,
    )
    monkeypatch.setattr(
        classroom_conversation_service.conversation_repo,
        "update_message_lifecycle",
        forbidden_update,
    )

    with pytest.raises(
        classroom_conversation_service.ConversationForbiddenError,
        match="conversation_author_required",
    ):
        await classroom_conversation_service.delete_own_message(
            CLASSROOM_ID,
            MESSAGE_ID,
            schemas.ClassroomConversationReasonRequest(),
            user_id=LEARNER_ID,
            subject_role="learner",
        )


async def test_mark_read_is_backend_owned_and_requires_visible_message(
    monkeypatch,
) -> None:
    conn = _FakeConnection()
    messages = [_message_row()]
    read_state_sequence = 0
    _install_read_basis(monkeypatch, messages=messages)

    async def fake_get_read_state(*, conversation_id: str, subject_id: str):
        return {
            "conversation_id": conversation_id,
            "subject_id": subject_id,
            "last_read_message_sequence": read_state_sequence,
            "read_at": NOW,
            "updated_at": NOW,
        }

    async def fake_upsert_read_state(**kwargs):  # noqa: ANN003
        nonlocal read_state_sequence
        assert kwargs["conversation_id"] == CONVERSATION_ID
        assert kwargs["subject_id"] == LEARNER_ID
        assert kwargs["last_read_message_sequence"] == 1
        assert kwargs["conn"] is conn
        read_state_sequence = 1
        return {
            "conversation_id": CONVERSATION_ID,
            "subject_id": LEARNER_ID,
            "last_read_message_sequence": 1,
            "read_at": NOW,
            "updated_at": NOW,
        }

    async def fake_get_message_for_update(**kwargs):  # noqa: ANN003
        assert kwargs["message_id"] == MESSAGE_ID
        return _message_row()

    async def fake_append_message_event(**kwargs):  # noqa: ANN003
        assert kwargs["event_type"] == "read_state_updated"
        return {"event_id": "event"}

    monkeypatch.setattr(classroom_conversation_service, "pool", _FakePool(conn))
    monkeypatch.setattr(
        classroom_conversation_service.conversation_repo,
        "get_read_state",
        fake_get_read_state,
    )
    monkeypatch.setattr(
        classroom_conversation_service.conversation_repo,
        "upsert_read_state",
        fake_upsert_read_state,
    )
    monkeypatch.setattr(
        classroom_conversation_service.conversation_repo,
        "get_message_for_update",
        fake_get_message_for_update,
    )
    monkeypatch.setattr(
        classroom_conversation_service.conversation_repo,
        "append_message_event",
        fake_append_message_event,
    )

    response = await classroom_conversation_service.mark_read(
        CLASSROOM_ID,
        schemas.ClassroomConversationReadStateRequest(through_message_id=MESSAGE_ID),
        user_id=LEARNER_ID,
        subject_role="learner",
    )

    assert conn.commits == 1
    assert response.last_read_message_sequence == 1
    assert response.conversation.summary.unread_count == 0


def test_phase7_does_not_reuse_legacy_community_or_health_runtime() -> None:
    service_source = inspect.getsource(classroom_conversation_service).lower()
    repo_source = inspect.getsource(conversation_repo).lower()

    assert "app.classroom_conversation_messages" in repo_source
    assert "app.messages" not in repo_source
    assert "app.messages" not in service_source
    assert "community_service" not in service_source
    assert "/community" not in service_source
    assert "livekit" not in service_source
    assert "provider" not in service_source.replace('"provider_dependency": false', "")
    assert "conversation_health" not in service_source.replace(
        '"conversation_health_dependency": false',
        "",
    )


def test_phase7_slot_appends_canonical_conversation_substrate_only() -> None:
    source = PHASE7_SLOT.read_text(encoding="utf-8").lower()

    for required in (
        "create table if not exists app.classroom_conversations",
        "create table if not exists app.classroom_conversation_threads",
        "create table if not exists app.classroom_conversation_messages",
        "create table if not exists app.classroom_conversation_message_events",
        "create table if not exists app.classroom_conversation_read_states",
        "create table if not exists app.classroom_conversation_pins",
        "message_sequence",
        "thread_kind = 'root'",
        "ensure_classroom_conversation_identity",
        "classrooms_conversation_identity",
    ):
        assert required in source

    for forbidden in (
        "app.messages",
        "conversation_health",
        "openai",
        "livekit",
        "provider_room",
        "insert into app.notifications",
        "app.lesson_completions",
        "app.course_material",
        "app.classroom_replays",
    ):
        assert forbidden not in source
