from __future__ import annotations

import inspect
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app import permissions, schemas
from app.main import app
from app.repositories import classrooms as classrooms_repo
from app.routes import classrooms as classroom_routes
from app.services import classroom_projection_service, studio_classroom_service


pytestmark = pytest.mark.anyio("asyncio")

TEACHER_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
COURSE_GROUP_ID = "99999999-9999-9999-9999-999999999999"
COURSE_ID = "11111111-1111-1111-1111-111111111111"
CLASSROOM_ID = "33333333-3333-3333-3333-333333333333"
SCHEDULE_ID = "44444444-4444-4444-4444-444444444444"
SESSION_ID = "55555555-5555-5555-5555-555555555555"


class _FakePool:
    def __init__(self) -> None:
        self.conn = _FakeConn()

    def connection(self):
        return _FakeConnectionContext(self.conn)


class _FakeConnectionContext:
    def __init__(self, conn: "_FakeConn") -> None:
        self.conn = conn

    async def __aenter__(self) -> "_FakeConn":
        return self.conn

    async def __aexit__(self, exc_type, exc, tb) -> None:  # noqa: ANN001
        return None


class _FakeConn:
    def __init__(self) -> None:
        self.commits = 0
        self.rollbacks = 0

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        self.rollbacks += 1


@pytest.fixture(autouse=True)
def _clear_dependency_overrides():
    yield
    app.dependency_overrides.clear()


def _override_teacher(user_id: str = TEACHER_ID) -> None:
    async def fake_require_teacher() -> dict[str, object]:
        return {
            "id": user_id,
            "email": f"{user_id}@example.com",
            "onboarding_state": "completed",
            "role": "teacher",
        }

    app.dependency_overrides[permissions.require_teacher] = fake_require_teacher


def _timestamp(minute: int) -> datetime:
    return datetime(2026, 5, 11, 16, minute, tzinfo=timezone.utc)


def _action_request(
    request_id: str = "req-lifecycle-1",
    reason_code: str | None = "teacher_action",
) -> schemas.StudioClassroomSessionLifecycleActionRequest:
    return schemas.StudioClassroomSessionLifecycleActionRequest(
        request_id=request_id,
        reason_code=reason_code,
    )


def _session_row(
    *,
    status: str,
    classroom_status: str = "active",
) -> dict[str, object]:
    return {
        "id": SESSION_ID,
        "classroom_id": CLASSROOM_ID,
        "schedule_id": SCHEDULE_ID,
        "lifecycle_status": status,
        "started_at": _timestamp(20) if status in ("live", "ended") else None,
        "ended_at": _timestamp(30) if status == "ended" else None,
        "cancelled_at": _timestamp(30) if status == "cancelled" else None,
        "course_group_id": COURSE_GROUP_ID,
        "course_id": COURSE_ID,
        "classroom_lifecycle_status": classroom_status,
    }


def _event_row(
    *,
    event_type: str,
    previous_lifecycle_status: str | None,
    next_lifecycle_status: str,
    sequence: int,
) -> dict[str, object]:
    return {
        "id": str(uuid4()),
        "session_id": SESSION_ID,
        "classroom_id": CLASSROOM_ID,
        "event_type": event_type,
        "previous_lifecycle_status": previous_lifecycle_status,
        "next_lifecycle_status": next_lifecycle_status,
        "session_event_sequence": sequence,
        "occurred_at": _timestamp(sequence),
    }


def _action_response(
    *,
    event_type: str,
    previous_lifecycle_status: str | None,
    next_lifecycle_status: str,
    sequence: int,
) -> schemas.StudioClassroomSessionLifecycleActionResponse:
    return schemas.StudioClassroomSessionLifecycleActionResponse(
        session=schemas.ClassroomSessionLifecycleActionState(
            session_id=SESSION_ID,
            classroom_id=CLASSROOM_ID,
            lifecycle_status=next_lifecycle_status,
            started_at=(
                _timestamp(20)
                if next_lifecycle_status in ("live", "ended")
                else None
            ),
            ended_at=_timestamp(30) if next_lifecycle_status == "ended" else None,
            cancelled_at=_timestamp(30)
            if next_lifecycle_status == "cancelled"
            else None,
            latest_session_event_sequence=sequence,
        ),
        event=schemas.ClassroomSessionLifecycleEventSummary(
            event_id=str(uuid4()),
            session_id=SESSION_ID,
            classroom_id=CLASSROOM_ID,
            event_type=event_type,
            previous_lifecycle_status=previous_lifecycle_status,
            next_lifecycle_status=next_lifecycle_status,
            session_event_sequence=sequence,
            occurred_at=_timestamp(sequence),
        ),
    )


def _assert_no_forbidden_runtime_fields(payload: dict[str, object]) -> None:
    runtime_payload = dict(payload)
    runtime_payload.pop("join_presence", None)
    payload_text = str(runtime_payload).lower()
    for forbidden in (
        "provider",
        "livekit",
        "token",
        "chat",
        "presence",
        "attendance",
        "media",
        "notification",
        "completion",
        "drip",
    ):
        assert forbidden not in payload_text


@pytest.mark.parametrize(
    ("status", "sequence"),
    [
        ("live", 3),
        ("ended", 4),
        ("cancelled", 3),
    ],
)
async def test_read_projection_remains_coherent_after_lifecycle_actions(
    monkeypatch,
    status: str,
    sequence: int,
) -> None:
    async def fake_get_classroom_by_id(classroom_id: str):
        return {
            "id": classroom_id,
            "course_group_id": COURSE_GROUP_ID,
            "course_id": COURSE_ID,
            "lesson_id": None,
            "lifecycle_status": "active",
        }

    async def fake_get_participant_by_classroom_subject(
        *,
        classroom_id: str,
        subject_id: str,
    ):
        return {
            "id": str(uuid4()),
            "classroom_id": classroom_id,
            "subject_id": subject_id,
            "participant_role": "teacher",
            "participant_status": "active",
        }

    async def fake_get_course_family(course_group_id: str):
        assert course_group_id == COURSE_GROUP_ID
        return {
            "id": COURSE_GROUP_ID,
            "teacher_id": TEACHER_ID,
            "name": "Course Family",
        }

    async def fake_list_course_family_courses(course_group_id: str):
        assert course_group_id == COURSE_GROUP_ID
        return [
            {
                "id": COURSE_ID,
                "title": "Intro",
                "slug": "intro",
                "course_group_id": COURSE_GROUP_ID,
                "group_position": 0,
            }
        ]

    async def fake_read_canonical_course_access(
        user_id: str, course_id: str, **_llp006_kwargs
    ):
        assert user_id == TEACHER_ID
        assert course_id == COURSE_ID
        return {
            "can_access": True,
            "course": {
                "id": COURSE_ID,
                "course_group_id": COURSE_GROUP_ID,
            },
        }

    async def fake_read_course_entry_summary(
        course_id_or_slug: str,
        user_id_or_subject: object | None = None,
        **_llp006_kwargs,
    ):
        assert course_id_or_slug == COURSE_ID
        assert user_id_or_subject == TEACHER_ID
        return schemas.CourseEntrySummary(
            lesson_title="Intro",
            lesson_label="Introduktion",
            cta=schemas.CourseEntrySummaryCTA(
                label="Fortsätt",
                action=schemas.CourseEntrySummaryCTAAction(
                    route="/course/intro",
                    course_id=COURSE_ID,
                    course_slug="intro",
                ),
            ),
        )

    async def forbidden_list_schedules_for_classroom(
        classroom_id: str,
    ):  # pragma: no cover
        raise AssertionError("Entry View must consume Next Gathering service only")

    async def forbidden_list_sessions_for_classroom(
        classroom_id: str,
    ):  # pragma: no cover
        raise AssertionError("Live remains a placeholder in Phase 4")

    async def fake_read_teacher_board_projection(classroom_id: str):
        assert classroom_id == CLASSROOM_ID
        return schemas.ClassroomTeacherBoardProjection(
            state="empty",
            visibility="visible",
            reason_code="teacher_board_empty",
        )

    async def fake_read_next_gathering_projection(classroom_id: str):
        assert classroom_id == CLASSROOM_ID
        return schemas.ClassroomNextGatheringProjection(
            state="empty",
            visibility="visible",
            reason_code="next_gathering_empty",
        )

    async def fake_read_conversation_summary_for_entry_view(
        *,
        classroom_id: str,
        user_id: str,
        subject_role: str | None = None,
        **_llp006_kwargs,
    ):
        assert classroom_id == CLASSROOM_ID
        assert user_id == TEACHER_ID
        assert subject_role == "teacher"
        return schemas.ClassroomConversationSummaryProjection(
            state="empty",
            visibility="visible",
            reason_code="conversation_empty",
            conversation_id="66666666-6666-6666-6666-666666666666",
            root_thread_id="77777777-7777-7777-7777-777777777777",
            lifecycle_status="active",
            unread_count=0,
            latest_message_sequence=None,
            pinned_count=0,
        )

    async def fake_read_course_material_summary_for_entry_view(
        *,
        classroom_id: str,
        user_id: str,
        subject_role: str | None = None,
    ):
        assert classroom_id == CLASSROOM_ID
        assert user_id == TEACHER_ID
        assert subject_role == "teacher"
        return schemas.ClassroomCourseMaterialProjection(
            state="empty",
            visibility="visible",
            reason_code="course_material_empty",
            items=[],
            unread_count=0,
        )

    async def fake_read_live_state_summary_for_entry_view(
        *,
        classroom_id: str,
        user_id: str,
        subject_role: str | None = None,
    ):
        assert classroom_id == CLASSROOM_ID
        assert user_id == TEACHER_ID
        assert subject_role == "teacher"
        return schemas.ClassroomLiveProjection(
            state="unavailable",
            visibility="visible",
            reason_code="live_unavailable",
        )

    async def fake_read_replay_summary_for_entry_view(
        *,
        classroom_id: str,
        user_id: str,
        subject_role: str | None = None,
    ):
        assert classroom_id == CLASSROOM_ID
        assert user_id == TEACHER_ID
        assert subject_role == "teacher"
        return schemas.ClassroomReplayProjection(
            state="unavailable",
            visibility="visible",
            reason_code="classroom.replay.unavailable",
            items=[],
            pending_count=0,
        )

    async def fake_list_participants_for_classroom(*, classroom_id: str):
        assert classroom_id == CLASSROOM_ID
        return []

    monkeypatch.setattr(
        classroom_projection_service.classrooms_repo,
        "get_classroom_by_id",
        fake_get_classroom_by_id,
    )
    monkeypatch.setattr(
        classroom_projection_service.classrooms_repo,
        "get_participant_by_classroom_subject",
        fake_get_participant_by_classroom_subject,
    )
    monkeypatch.setattr(
        classroom_projection_service.courses_repo,
        "get_course_family",
        fake_get_course_family,
    )
    monkeypatch.setattr(
        classroom_projection_service.courses_repo,
        "list_course_family_courses",
        fake_list_course_family_courses,
    )
    monkeypatch.setattr(
        classroom_projection_service.courses_service,
        "read_canonical_course_access",
        fake_read_canonical_course_access,
    )
    monkeypatch.setattr(
        classroom_projection_service.courses_service,
        "read_course_entry_summary",
        fake_read_course_entry_summary,
    )
    monkeypatch.setattr(
        classroom_projection_service.classrooms_repo,
        "list_schedules_for_classroom",
        forbidden_list_schedules_for_classroom,
    )
    monkeypatch.setattr(
        classroom_projection_service.classrooms_repo,
        "list_sessions_for_classroom",
        forbidden_list_sessions_for_classroom,
    )
    monkeypatch.setattr(
        classroom_projection_service.classroom_teacher_board_service,
        "read_teacher_board_projection",
        fake_read_teacher_board_projection,
    )
    monkeypatch.setattr(
        classroom_projection_service.classroom_next_gathering_service,
        "read_next_gathering_projection",
        fake_read_next_gathering_projection,
    )
    monkeypatch.setattr(
        classroom_projection_service.classroom_conversation_service,
        "read_conversation_summary_for_entry_view",
        fake_read_conversation_summary_for_entry_view,
    )
    monkeypatch.setattr(
        classroom_projection_service.classroom_course_material_service,
        "read_course_material_summary_for_entry_view",
        fake_read_course_material_summary_for_entry_view,
    )
    monkeypatch.setattr(
        classroom_projection_service.classroom_live_projection_service,
        "read_live_state_summary_for_entry_view",
        fake_read_live_state_summary_for_entry_view,
    )
    monkeypatch.setattr(
        classroom_projection_service.classroom_replay_service,
        "read_replay_summary_for_entry_view",
        fake_read_replay_summary_for_entry_view,
    )
    monkeypatch.setattr(
        classroom_projection_service.classrooms_repo,
        "list_participants_for_classroom",
        fake_list_participants_for_classroom,
    )

    view = await classroom_projection_service.read_classroom_entry_view(
        CLASSROOM_ID,
        user_id=TEACHER_ID,
        subject_role="teacher",
    )

    assert view is not None
    payload = view.model_dump(mode="json")
    assert "sessions" not in payload
    assert "schedules" not in payload
    assert payload["next_gathering"] == {
        "state": "empty",
        "visibility": "visible",
        "reason_code": "next_gathering_empty",
        "gathering_id": None,
        "title": None,
        "description": None,
        "starts_at": None,
        "ends_at": None,
        "countdown_seconds": None,
    }
    assert payload["live_state"] == {
        "state": "unavailable",
        "visibility": "visible",
        "reason_code": "live_unavailable",
        "gathering_id": None,
        "starts_at": None,
        "ends_at": None,
        "allowed_actions": [],
    }
    assert "latest_session_event_sequence" not in payload["lifecycle_state"]
    _assert_no_forbidden_runtime_fields(payload)


def _install_lifecycle_fakes(
    monkeypatch: pytest.MonkeyPatch,
    *,
    locked_status: str,
    event_type: str,
    next_lifecycle_status: str,
    sequence: int,
    existing_event: dict[str, object] | None = None,
    classroom_status: str = "active",
) -> tuple[_FakePool, dict[str, list[object]]]:
    fake_pool = _FakePool()
    calls: dict[str, list[object]] = {
        "updates": [],
        "events": [],
        "ownership": [],
        "idempotency": [],
    }

    async def fake_get_session_by_id(session_id: str):
        assert session_id == SESSION_ID
        return _session_row(status=locked_status, classroom_status=classroom_status)

    async def fake_get_session_by_id_for_update(session_id: str, *, conn):
        assert session_id == SESSION_ID
        assert conn is fake_pool.conn
        return _session_row(status=locked_status, classroom_status=classroom_status)

    async def fake_get_course_family(course_group_id: str):
        calls["ownership"].append((course_group_id, TEACHER_ID))
        return {"id": course_group_id, "teacher_id": TEACHER_ID}

    async def fake_get_session_lifecycle_event_by_request_id(
        *,
        session_id: str,
        request_id: str,
        conn,
    ):
        assert session_id == SESSION_ID
        assert request_id == "req-lifecycle-1"
        assert conn is fake_pool.conn
        calls["idempotency"].append(request_id)
        return existing_event

    async def fake_update_session_lifecycle_state(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is fake_pool.conn
        calls["updates"].append(kwargs)
        return _session_row(status=next_lifecycle_status)

    async def fake_append_session_lifecycle_event(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is fake_pool.conn
        calls["events"].append(kwargs)
        return _event_row(
            event_type=event_type,
            previous_lifecycle_status=locked_status,
            next_lifecycle_status=next_lifecycle_status,
            sequence=sequence,
        )

    monkeypatch.setattr(studio_classroom_service, "pool", fake_pool)
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "get_session_by_id",
        fake_get_session_by_id,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "get_session_by_id_for_update",
        fake_get_session_by_id_for_update,
    )
    monkeypatch.setattr(
        studio_classroom_service.courses_repo,
        "get_course_family",
        fake_get_course_family,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "get_session_lifecycle_event_by_request_id",
        fake_get_session_lifecycle_event_by_request_id,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "update_session_lifecycle_state",
        fake_update_session_lifecycle_state,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "append_session_lifecycle_event",
        fake_append_session_lifecycle_event,
    )

    return fake_pool, calls


async def test_studio_start_session_route_returns_safe_projection(
    async_client,
    monkeypatch,
) -> None:
    _override_teacher()

    async def fake_start_session(
        session_id: str,
        payload: schemas.StudioClassroomSessionLifecycleActionRequest,
        *,
        teacher_id: str,
    ):
        assert session_id == SESSION_ID
        assert payload.request_id == "req-lifecycle-1"
        assert payload.reason_code == "teacher_action"
        assert teacher_id == TEACHER_ID
        return _action_response(
            event_type="started",
            previous_lifecycle_status="scheduled",
            next_lifecycle_status="live",
            sequence=3,
        )

    monkeypatch.setattr(
        classroom_routes.studio_classroom_service,
        "start_session",
        fake_start_session,
    )

    response = await async_client.post(
        f"/studio/classrooms/sessions/{SESSION_ID}/start",
        json={"request_id": "req-lifecycle-1", "reason_code": "teacher_action"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["session"]["lifecycle_status"] == "live"
    assert payload["event"]["event_type"] == "started"
    assert payload["event"]["session_event_sequence"] == 3
    _assert_no_forbidden_runtime_fields(payload)


async def test_teacher_owner_can_start_scheduled_session(monkeypatch) -> None:
    fake_pool, calls = _install_lifecycle_fakes(
        monkeypatch,
        locked_status="scheduled",
        event_type="started",
        next_lifecycle_status="live",
        sequence=3,
    )

    response = await studio_classroom_service.start_session(
        SESSION_ID,
        _action_request(),
        teacher_id=TEACHER_ID,
    )

    assert response.session.lifecycle_status == "live"
    assert response.session.latest_session_event_sequence == 3
    assert response.event.event_type == "started"
    assert calls["ownership"] == [(COURSE_GROUP_ID, TEACHER_ID)]
    assert calls["updates"][0]["lifecycle_status"] == "live"
    assert calls["events"][0]["previous_lifecycle_status"] == "scheduled"
    assert calls["events"][0]["next_lifecycle_status"] == "live"
    assert calls["events"][0]["request_id"] == "req-lifecycle-1"
    assert calls["events"][0]["reason_code"] == "teacher_action"
    assert fake_pool.conn.commits == 1
    assert fake_pool.conn.rollbacks == 0


async def test_teacher_owner_can_end_live_session(monkeypatch) -> None:
    fake_pool, calls = _install_lifecycle_fakes(
        monkeypatch,
        locked_status="live",
        event_type="ended",
        next_lifecycle_status="ended",
        sequence=4,
    )

    response = await studio_classroom_service.end_session(
        SESSION_ID,
        _action_request(),
        teacher_id=TEACHER_ID,
    )

    assert response.session.lifecycle_status == "ended"
    assert response.session.ended_at == _timestamp(30)
    assert response.event.event_type == "ended"
    assert calls["updates"][0]["lifecycle_status"] == "ended"
    assert calls["events"][0]["previous_lifecycle_status"] == "live"
    assert calls["events"][0]["next_lifecycle_status"] == "ended"
    assert fake_pool.conn.commits == 1
    assert fake_pool.conn.rollbacks == 0


async def test_end_live_durably_satisfies_recording_obligation_before_ended(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_pool = _FakePool()
    order: list[str] = []

    async def fake_get_schedule_by_id_for_update(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is fake_pool.conn
        return {
            "id": SCHEDULE_ID,
            "classroom_id": CLASSROOM_ID,
            "course_group_id": COURSE_GROUP_ID,
            "classroom_lifecycle_status": "active",
            "schedule_status": "scheduled",
        }

    async def fake_teacher_authority(**kwargs):  # noqa: ANN003
        assert kwargs == {
            "course_group_id": COURSE_GROUP_ID,
            "teacher_id": TEACHER_ID,
        }
        return {"id": COURSE_GROUP_ID, "teacher_id": TEACHER_ID}

    async def fake_sessions(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is fake_pool.conn
        return [_session_row(status="live")]

    async def fake_existing_event(**kwargs):  # noqa: ANN003
        return None

    async def fake_recording_obligation(**kwargs):  # noqa: ANN003
        assert kwargs["gathering_id"] == SCHEDULE_ID
        assert kwargs["actor_subject_id"] == TEACHER_ID
        assert kwargs["request_id"] == ("req-live-end-1:recording_end_live")
        assert kwargs["conn"] is fake_pool.conn
        assert order == []
        order.append("recording_obligation")
        return SimpleNamespace(
            command_id=None,
            disposition="stop_requested",
        )

    async def fake_provider_cleanup_obligation(**kwargs):  # noqa: ANN003
        assert kwargs["conn"] is fake_pool.conn
        assert kwargs["authorized_live_state"] == "live"
        assert order == ["recording_obligation"]
        order.append("provider_cleanup_obligation")
        return SimpleNamespace(
            status="ending",
            reason_code="provider_room_cleanup_obligation_durable",
        )

    async def fake_update_session(**kwargs):  # noqa: ANN003
        assert order == ["recording_obligation", "provider_cleanup_obligation"]
        assert kwargs["lifecycle_status"] == "ended"
        assert kwargs["conn"] is fake_pool.conn
        order.append("live_ended")
        return _session_row(status="ended")

    async def fake_append_event(**kwargs):  # noqa: ANN003
        assert order == [
            "recording_obligation",
            "provider_cleanup_obligation",
            "live_ended",
        ]
        assert kwargs["event_type"] == "ended"
        assert kwargs["request_id"] == "req-live-end-1"
        assert kwargs["conn"] is fake_pool.conn
        order.append("ended_event")
        return _event_row(
            event_type="ended",
            previous_lifecycle_status="live",
            next_lifecycle_status="ended",
            sequence=4,
        )

    async def fake_shutdown(**kwargs):  # noqa: ANN003
        assert fake_pool.conn.commits == 1
        assert order == [
            "recording_obligation",
            "provider_cleanup_obligation",
            "live_ended",
            "ended_event",
        ]
        order.append("provider_shutdown")

    async def fake_projection(classroom_id: str):
        assert classroom_id == CLASSROOM_ID
        return schemas.ClassroomLiveProjection(
            state="ended",
            visibility="visible",
            reason_code="live_ended",
            gathering_id=SCHEDULE_ID,
            starts_at=_timestamp(20),
            ends_at=_timestamp(30),
        )

    monkeypatch.setattr(studio_classroom_service, "pool", fake_pool)
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "get_schedule_by_id_for_update",
        fake_get_schedule_by_id_for_update,
    )
    monkeypatch.setattr(
        studio_classroom_service,
        "_get_course_family_for_teacher_or_404",
        fake_teacher_authority,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "list_session_evidence_for_schedule_for_update",
        fake_sessions,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "get_session_lifecycle_event_by_request_id",
        fake_existing_event,
    )
    monkeypatch.setattr(
        studio_classroom_service.gathering_recording_service,
        "ensure_end_live_obligation",
        fake_recording_obligation,
    )
    monkeypatch.setattr(
        studio_classroom_service.classroom_provider_room_lifecycle_service,
        "prepare_provider_room_shutdown_for_live",
        fake_provider_cleanup_obligation,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "update_session_lifecycle_state",
        fake_update_session,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "append_session_lifecycle_event",
        fake_append_event,
    )
    monkeypatch.setattr(
        studio_classroom_service,
        "_shutdown_provider_room_after_live_end",
        fake_shutdown,
    )
    monkeypatch.setattr(
        studio_classroom_service.classroom_live_projection_service,
        "read_live_projection",
        fake_projection,
    )
    monkeypatch.setattr(
        studio_classroom_service.settings,
        "recording_provider_runtime_enabled",
        False,
    )

    response = await studio_classroom_service.end_live(
        CLASSROOM_ID,
        SCHEDULE_ID,
        schemas.StudioClassroomLiveLifecycleActionRequest(
            request_id="req-live-end-1",
            reason_code="teacher_live_end",
        ),
        teacher_id=TEACHER_ID,
    )

    assert order == [
        "recording_obligation",
        "provider_cleanup_obligation",
        "live_ended",
        "ended_event",
        "provider_shutdown",
    ]
    assert response.live_state.state == "ended"
    assert fake_pool.conn.commits == 1
    assert fake_pool.conn.rollbacks == 0


async def test_end_live_obligation_failure_prevents_ended_truth(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_pool = _FakePool()
    writes: list[str] = []

    async def fake_get_schedule_by_id_for_update(**kwargs):  # noqa: ANN003
        return {
            "id": SCHEDULE_ID,
            "classroom_id": CLASSROOM_ID,
            "course_group_id": COURSE_GROUP_ID,
            "classroom_lifecycle_status": "active",
            "schedule_status": "scheduled",
        }

    async def fake_teacher_authority(**kwargs):  # noqa: ANN003
        return {"id": COURSE_GROUP_ID, "teacher_id": TEACHER_ID}

    async def fake_sessions(**kwargs):  # noqa: ANN003
        return [_session_row(status="live")]

    async def fake_existing_event(**kwargs):  # noqa: ANN003
        return None

    async def failed_recording_obligation(**kwargs):  # noqa: ANN003
        raise RuntimeError("recording_obligation_failed")

    async def forbidden_write(**kwargs):  # noqa: ANN003
        writes.append("forbidden")
        raise AssertionError("Live ended truth must wait for Recording obligation")

    monkeypatch.setattr(studio_classroom_service, "pool", fake_pool)
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "get_schedule_by_id_for_update",
        fake_get_schedule_by_id_for_update,
    )
    monkeypatch.setattr(
        studio_classroom_service,
        "_get_course_family_for_teacher_or_404",
        fake_teacher_authority,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "list_session_evidence_for_schedule_for_update",
        fake_sessions,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "get_session_lifecycle_event_by_request_id",
        fake_existing_event,
    )
    monkeypatch.setattr(
        studio_classroom_service.gathering_recording_service,
        "ensure_end_live_obligation",
        failed_recording_obligation,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "update_session_lifecycle_state",
        forbidden_write,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "append_session_lifecycle_event",
        forbidden_write,
    )

    with pytest.raises(RuntimeError, match="recording_obligation_failed"):
        await studio_classroom_service.end_live(
            CLASSROOM_ID,
            SCHEDULE_ID,
            schemas.StudioClassroomLiveLifecycleActionRequest(
                request_id="req-live-end-failed",
            ),
            teacher_id=TEACHER_ID,
        )

    assert writes == []
    assert fake_pool.conn.commits == 0
    assert fake_pool.conn.rollbacks == 1


@pytest.mark.parametrize("locked_status", ["draft", "scheduled"])
async def test_teacher_owner_can_cancel_draft_or_scheduled_session(
    monkeypatch,
    locked_status: str,
) -> None:
    fake_pool, calls = _install_lifecycle_fakes(
        monkeypatch,
        locked_status=locked_status,
        event_type="cancelled",
        next_lifecycle_status="cancelled",
        sequence=3,
    )

    response = await studio_classroom_service.cancel_session(
        SESSION_ID,
        _action_request(),
        teacher_id=TEACHER_ID,
    )

    assert response.session.lifecycle_status == "cancelled"
    assert response.session.cancelled_at == _timestamp(30)
    assert response.event.event_type == "cancelled"
    assert calls["updates"][0]["lifecycle_status"] == "cancelled"
    assert calls["events"][0]["previous_lifecycle_status"] == locked_status
    assert calls["events"][0]["next_lifecycle_status"] == "cancelled"
    assert fake_pool.conn.commits == 1
    assert fake_pool.conn.rollbacks == 0


async def test_invalid_transition_fails_without_state_update_or_event(
    monkeypatch,
) -> None:
    fake_pool, calls = _install_lifecycle_fakes(
        monkeypatch,
        locked_status="live",
        event_type="started",
        next_lifecycle_status="live",
        sequence=3,
    )

    with pytest.raises(studio_classroom_service.ClassroomSessionTransitionError):
        await studio_classroom_service.start_session(
            SESSION_ID,
            _action_request(),
            teacher_id=TEACHER_ID,
        )

    assert calls["updates"] == []
    assert calls["events"] == []
    assert fake_pool.conn.commits == 0
    assert fake_pool.conn.rollbacks == 1


async def test_non_owner_fails_closed_before_lifecycle_writes(monkeypatch) -> None:
    fake_pool = _FakePool()

    async def fake_get_session_by_id(session_id: str):
        return _session_row(status="scheduled")

    async def fake_get_course_family(course_group_id: str):
        return {"id": course_group_id, "teacher_id": "different-teacher"}

    async def forbidden_update_session_lifecycle_state(**kwargs):  # noqa: ANN003
        raise AssertionError("non-owner must not update lifecycle state")

    monkeypatch.setattr(studio_classroom_service, "pool", fake_pool)
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "get_session_by_id",
        fake_get_session_by_id,
    )
    monkeypatch.setattr(
        studio_classroom_service.courses_repo,
        "get_course_family",
        fake_get_course_family,
    )
    monkeypatch.setattr(
        studio_classroom_service.classrooms_repo,
        "update_session_lifecycle_state",
        forbidden_update_session_lifecycle_state,
    )

    with pytest.raises(HTTPException) as exc_info:
        await studio_classroom_service.start_session(
            SESSION_ID,
            _action_request(),
            teacher_id=TEACHER_ID,
        )

    assert exc_info.value.status_code == 403
    assert fake_pool.conn.commits == 0
    assert fake_pool.conn.rollbacks == 0


async def test_repeated_request_id_returns_existing_action_when_safe(
    monkeypatch,
) -> None:
    existing_event = _event_row(
        event_type="started",
        previous_lifecycle_status="scheduled",
        next_lifecycle_status="live",
        sequence=3,
    )
    fake_pool, calls = _install_lifecycle_fakes(
        monkeypatch,
        locked_status="live",
        event_type="started",
        next_lifecycle_status="live",
        sequence=3,
        existing_event=existing_event,
    )

    response = await studio_classroom_service.start_session(
        SESSION_ID,
        _action_request(),
        teacher_id=TEACHER_ID,
    )

    assert response.session.lifecycle_status == "live"
    assert response.event.event_type == "started"
    assert response.event.session_event_sequence == 3
    assert calls["updates"] == []
    assert calls["events"] == []
    assert fake_pool.conn.commits == 1
    assert fake_pool.conn.rollbacks == 0


async def test_repeated_request_id_conflict_fails_closed(monkeypatch) -> None:
    existing_event = _event_row(
        event_type="ended",
        previous_lifecycle_status="live",
        next_lifecycle_status="ended",
        sequence=4,
    )
    fake_pool, calls = _install_lifecycle_fakes(
        monkeypatch,
        locked_status="live",
        event_type="started",
        next_lifecycle_status="live",
        sequence=3,
        existing_event=existing_event,
    )

    with pytest.raises(studio_classroom_service.ClassroomLifecycleRequestConflictError):
        await studio_classroom_service.start_session(
            SESSION_ID,
            _action_request(),
            teacher_id=TEACHER_ID,
        )

    assert calls["updates"] == []
    assert calls["events"] == []
    assert fake_pool.conn.commits == 0
    assert fake_pool.conn.rollbacks == 1


def test_lifecycle_action_request_requires_request_id_and_forbids_extra() -> None:
    with pytest.raises(ValidationError):
        schemas.StudioClassroomSessionLifecycleActionRequest(
            request_id="",
        )

    with pytest.raises(ValidationError):
        schemas.StudioClassroomSessionLifecycleActionRequest(
            request_id="req-lifecycle-1",
            provider_room_id="forbidden",
        )

    with pytest.raises(ValidationError):
        schemas.StudioClassroomSessionLifecycleActionRequest(
            request_id="req-lifecycle-1",
            reason_code="Teacher Action",
        )


def test_lifecycle_repository_helpers_preserve_event_ledger_rules() -> None:
    lock_source = inspect.getsource(classrooms_repo.get_session_by_id_for_update)
    update_source = inspect.getsource(classrooms_repo.update_session_lifecycle_state)
    append_source = inspect.getsource(classrooms_repo.append_session_lifecycle_event)

    assert "for update of session_row" in lock_source.lower()
    assert "update app.classroom_sessions" in update_source.lower()
    assert "clock_timestamp()" in update_source.lower()
    assert "insert into app.classroom_session_events" in append_source.lower()
    assert "coalesce(max(existing.session_event_sequence), 0) + 1" in append_source
    assert "reason_code" in append_source
    assert "request_id" in append_source
    assert "update app.classroom_session_events" not in append_source.lower()
    assert "delete from app.classroom_session_events" not in append_source.lower()


def test_lifecycle_action_routes_are_explicit_and_avoid_legacy_families() -> None:
    route_paths = [getattr(route, "path", "") for route in app.routes]

    assert "/studio/classrooms/sessions/{session_id}/start" in route_paths
    assert "/studio/classrooms/sessions/{session_id}/end" in route_paths
    assert "/studio/classrooms/sessions/{session_id}/cancel" in route_paths
    assert "/sessions/{session_id}/start" not in route_paths
    assert "/seminars/{session_id}/start" not in route_paths
    assert "/sfu/{session_id}/start" not in route_paths
