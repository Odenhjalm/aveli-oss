from __future__ import annotations

import inspect

import pytest
from fastapi.routing import APIRoute

from app import auth, permissions, schemas
from app.main import app
from app.routes import classrooms as classroom_routes
from app.services import classroom_projection_service


pytestmark = pytest.mark.anyio("asyncio")

CLASSROOM_ID = "11111111-1111-1111-1111-111111111111"
COURSE_GROUP_ID = "99999999-9999-9999-9999-999999999999"
COURSE_ID = "22222222-2222-2222-2222-222222222222"
USER_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"


def _course_entry_summary() -> schemas.CourseEntrySummary:
    return schemas.CourseEntrySummary(
        cover=schemas.CourseEntrySummaryCover(
            url="https://cdn.example/course-cover.jpg",
            alt="Course title cover",
        ),
        lesson_title="Lesson 1",
        lesson_label="Introduktion",
        cta=schemas.CourseEntrySummaryCTA(
            label="Fortsätt",
            action=schemas.CourseEntrySummaryCTAAction(
                route="/course/course-title",
                course_id=COURSE_ID,
                course_slug="course-title",
            ),
        ),
    )


@pytest.fixture(autouse=True)
def _clear_dependency_overrides():
    yield
    app.dependency_overrides.clear()


def _override_app_entry(user_id: str = USER_ID) -> None:
    async def fake_require_app_entry() -> dict[str, object]:
        return {
            "id": user_id,
            "email": f"{user_id}@example.com",
            "onboarding_state": "completed",
            "role": "learner",
        }

    app.dependency_overrides[auth.require_app_entry] = fake_require_app_entry


def _override_teacher(user_id: str = USER_ID) -> None:
    async def fake_require_teacher() -> dict[str, object]:
        return {
            "id": user_id,
            "email": f"{user_id}@example.com",
            "onboarding_state": "completed",
            "role": "teacher",
        }

    app.dependency_overrides[permissions.require_teacher] = fake_require_teacher


def _entry_view() -> schemas.ClassroomEntryView:
    return schemas.ClassroomEntryView(
        classroom_id=CLASSROOM_ID,
        course_group_id=COURSE_GROUP_ID,
        course_id=COURSE_ID,
        lesson_id=None,
        classroom_status="active",
        lifecycle_state=schemas.ClassroomLifecycleState(
            classroom_status="active",
            state_code="active",
        ),
        access=schemas.ClassroomAccessDecision(
            allowed=True,
            role="learner",
            reason_code="learner_authorized_course",
            authority_source="course_access",
        ),
        classroom_identity=schemas.ClassroomIdentityProjection(
            course_family_name="Meditation",
        ),
        authorized_courses=[
            schemas.ClassroomAuthorizedCourse(
                course_id=COURSE_ID,
                slug="course-title",
                title="Course title",
                group_position=0,
                progression_label="Introduktion",
                entry=_course_entry_summary(),
            )
        ],
        teacher_board=schemas.ClassroomTeacherBoardProjection(
            state="empty",
            visibility="visible",
            reason_code="teacher_board_empty",
        ),
        next_gathering=schemas.ClassroomNextGatheringProjection(
            state="empty",
            visibility="visible",
            reason_code="next_gathering_empty",
        ),
        conversation=schemas.ClassroomConversationSummaryProjection(
            state="empty",
            visibility="visible",
            reason_code="conversation_empty",
            conversation_id="66666666-6666-6666-6666-666666666666",
            root_thread_id="77777777-7777-7777-7777-777777777777",
            lifecycle_status="active",
            unread_count=0,
            latest_message_sequence=None,
            pinned_count=0,
        ),
        live_conversation_authoring=(
            schemas.ClassroomLiveConversationAuthoringProjection(
                state="available",
                reason_code="authoring_available",
                authority_source="classroom_access_authority",
            )
        ),
        live_conversation_moderation=(
            schemas.ClassroomLiveConversationModerationProjection(
                state="unavailable",
                reason_code="no_live_gathering_for_classroom",
                authority_source="gathering_teacher_ownership",
            )
        ),
        course_material=schemas.ClassroomCourseMaterialProjection(
            state="empty",
            visibility="visible",
            reason_code="course_material_empty",
            items=[],
            unread_count=0,
        ),
        live_state=schemas.ClassroomLiveProjection(
            state="unavailable",
            visibility="visible",
            reason_code="live_unavailable",
        ),
        timely_area=schemas.ClassroomTimelyAreaProjection(
            visibility="hidden",
            reason_code="timely_area.no_current_event",
            event=None,
        ),
        waiting_room=schemas.ClassroomWaitingRoomProjection(
            state="unavailable",
            visibility="visible",
            reason_code="classroom.waiting_room.unavailable",
            label="Väntrummet är inte tillgängligt",
            summary="Klassrummet saknar en backendägd beredskapssignal.",
            teacher=schemas.ClassroomWaitingRoomReadinessItem(
                state="unavailable",
                reason_code="classroom.waiting_room.teacher.unavailable",
                label="Läraråtkomst saknas",
                detail="Väntrummet kräver läraråtkomst.",
            ),
            gathering=schemas.ClassroomWaitingRoomReadinessItem(
                state="waiting",
                reason_code="classroom.waiting_room.gathering.waiting",
                label="Samling saknas",
                detail="Planera eller välj nästa samling innan undervisningen börjar.",
            ),
            live=schemas.ClassroomWaitingRoomReadinessItem(
                state="unavailable",
                reason_code="classroom.waiting_room.live.unavailable",
                label="Live är inte tillgängligt",
                detail="Klassrummet saknar en tillgänglig live-stund.",
            ),
            participants=schemas.ClassroomWaitingRoomParticipantReadiness(
                state="unavailable",
                reason_code="classroom.waiting_room.participants.unavailable",
                label="Deltagarberedskap saknas",
                detail="Klassrummet kunde inte läsa deltagarberedskap just nu.",
                expected_count=0,
                joined_count=0,
                ready_count=0,
                waiting_count=0,
                pending_count=0,
            ),
        ),
        recording=schemas.ClassroomRecordingProjection(
            state="unavailable",
            visibility="visible",
            reason_code="classroom.recording.unavailable",
        ),
        replay=schemas.ClassroomReplayProjection(
            state="unavailable",
            visibility="visible",
            reason_code="classroom.replay.unavailable",
            items=[],
            pending_count=0,
        ),
        cta=schemas.ClassroomCTA(),
    )


def _conversation_projection() -> schemas.ClassroomConversationProjection:
    created_at = "2026-05-11T17:00:00Z"
    message = schemas.ClassroomConversationMessageProjection(
        message_id="88888888-8888-8888-8888-888888888888",
        thread_id="77777777-7777-7777-7777-777777777777",
        message_sequence=1,
        author_subject_id=USER_ID,
        author_display=schemas.ClassroomConversationAuthorDisplayProjection(
            display_name="Deltagare",
        ),
        lifecycle_status="accepted",
        visibility="visible",
        message_body="A calm question.",
        pinned=False,
        created_at=created_at,
        updated_at=created_at,
    )
    return schemas.ClassroomConversationProjection(
        summary=schemas.ClassroomConversationSummaryProjection(
            state="active",
            visibility="visible",
            reason_code="conversation_active",
            conversation_id="66666666-6666-6666-6666-666666666666",
            root_thread_id="77777777-7777-7777-7777-777777777777",
            lifecycle_status="active",
            unread_count=1,
            latest_message_sequence=1,
            pinned_count=0,
        ),
        messages=[message],
        pinned_messages=[],
    )


async def test_classroom_entry_view_route_returns_projection(
    async_client,
    monkeypatch,
) -> None:
    _override_app_entry()
    calls: list[tuple[str, str]] = []

    async def fake_read_classroom_entry_view(
        classroom_id: str,
        *,
        user_id: str,
        subject_role: str,
        app_entry_allowed: bool,
        runtime_segment: str | None = None,
    ):
        assert subject_role == "learner"
        assert app_entry_allowed is True
        # The route hands on the segment the request already resolved; a
        # request without a beta build channel is the canonical web runtime.
        assert runtime_segment == "canonical_production_web"
        calls.append((classroom_id, user_id))
        return _entry_view()

    monkeypatch.setattr(
        classroom_routes.classroom_projection_service,
        "read_classroom_entry_view",
        fake_read_classroom_entry_view,
    )

    response = await async_client.get(f"/classrooms/{CLASSROOM_ID}/entry-view")

    assert response.status_code == 200
    assert calls == [(CLASSROOM_ID, USER_ID)]
    payload = response.json()
    assert payload["classroom_id"] == CLASSROOM_ID
    assert payload["course_group_id"] == COURSE_GROUP_ID
    assert payload["course_id"] == COURSE_ID
    assert payload["lesson_id"] is None
    assert payload["classroom_status"] == "active"
    assert payload["access"]["allowed"] is True
    assert payload["access"]["authority_source"] == "course_access"
    assert payload["classroom_identity"] == {"course_family_name": "Meditation"}
    assert payload["authorized_courses"] == [
        {
            "course_id": COURSE_ID,
            "slug": "course-title",
            "title": "Course title",
            "group_position": 0,
            "progression_label": "Introduktion",
            "entry": {
                "cover": {
                    "url": "https://cdn.example/course-cover.jpg",
                    "alt": "Course title cover",
                },
                "lesson_title": "Lesson 1",
                "lesson_label": "Introduktion",
                "cta": {
                    "type": "open_course_entry",
                    "label": "Fortsätt",
                    "enabled": True,
                    "reason_code": None,
                    "reason_text": None,
                    "action": {
                        "type": "open_course_entry",
                        "route": "/course/course-title",
                        "course_id": COURSE_ID,
                        "course_slug": "course-title",
                    },
                },
            },
            "access_source": "course_access",
        }
    ]
    assert payload["teacher_board"] == {
        "state": "empty",
        "visibility": "visible",
        "reason_code": "teacher_board_empty",
        "message": None,
        "effective_version": None,
        "published_at": None,
        "teacher": None,
    }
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
    assert payload["conversation"] == {
        "state": "empty",
        "visibility": "visible",
        "reason_code": "conversation_empty",
        "conversation_id": "66666666-6666-6666-6666-666666666666",
        "root_thread_id": "77777777-7777-7777-7777-777777777777",
        "lifecycle_status": "active",
        "unread_count": 0,
        "latest_message_sequence": None,
        "pinned_count": 0,
    }
    assert payload["course_material"] == {
        "state": "empty",
        "visibility": "visible",
        "reason_code": "course_material_empty",
        "items": [],
        "unread_count": 0,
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
    assert payload["timely_area"] == {
        "visibility": "hidden",
        "reason_code": "timely_area.no_current_event",
        "event": None,
    }
    assert payload["waiting_room"]["state"] == "unavailable"
    assert payload["waiting_room"]["participants"] == {
        "state": "unavailable",
        "reason_code": "classroom.waiting_room.participants.unavailable",
        "label": "Deltagarberedskap saknas",
        "detail": "Klassrummet kunde inte läsa deltagarberedskap just nu.",
        "expected_count": 0,
        "joined_count": 0,
        "ready_count": 0,
        "waiting_count": 0,
        "pending_count": 0,
    }
    assert payload["replay"] == {
        "state": "unavailable",
        "visibility": "visible",
        "reason_code": "classroom.replay.unavailable",
        "items": [],
        "pending_count": 0,
    }
    assert payload["recording"] == {
        "state": "unavailable",
        "visibility": "visible",
        "reason_code": "classroom.recording.unavailable",
    }
    assert payload["cta"] == {
        "type": "unavailable",
        "enabled": False,
        "reason_code": "join_unavailable",
        "action": None,
    }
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
        "lesson_position",
        "progression_state",
        "completion",
        "exercise",
        "content",
        "provider_room_id",
        "scheduled_start_at",
        "messages",
    ):
        assert forbidden not in payload_text
    entry_text = str(payload["authorized_courses"][0]["entry"]).lower()
    assert "lesson_id" not in entry_text


async def test_classroom_entry_view_route_fails_closed_when_projection_missing(
    async_client,
    monkeypatch,
) -> None:
    _override_app_entry()

    async def fake_read_classroom_entry_view(
        classroom_id: str,
        *,
        user_id: str,
        subject_role: str,
        app_entry_allowed: bool,
        runtime_segment: str | None = None,
    ):
        return None

    monkeypatch.setattr(
        classroom_routes.classroom_projection_service,
        "read_classroom_entry_view",
        fake_read_classroom_entry_view,
    )

    response = await async_client.get(f"/classrooms/{CLASSROOM_ID}/entry-view")

    assert response.status_code == 404
    assert response.json() == {"detail": "classroom_not_found"}


async def test_classroom_access_route_returns_backend_access(
    async_client,
    monkeypatch,
) -> None:
    _override_app_entry()
    calls: list[tuple[str, str, str, bool]] = []

    async def fake_read_classroom_access(
        classroom_id: str,
        *,
        user_id: str,
        subject_role: str,
        app_entry_allowed: bool,
    ):
        calls.append((classroom_id, user_id, subject_role, app_entry_allowed))
        return classroom_projection_service.ClassroomAccessEvaluation(
            classroom={
                "id": classroom_id,
                "course_group_id": COURSE_GROUP_ID,
                "course_id": COURSE_ID,
                "lesson_id": None,
                "lifecycle_status": "active",
            },
            access=schemas.ClassroomAccessDecision(
                allowed=True,
                role="learner",
                reason_code="learner_authorized_course",
                authority_source="course_access",
            ),
            authorized_courses=[],
        )

    monkeypatch.setattr(
        classroom_routes.classroom_projection_service,
        "read_classroom_access",
        fake_read_classroom_access,
    )

    response = await async_client.get(f"/classrooms/{CLASSROOM_ID}/access")

    assert response.status_code == 200
    assert calls == [(CLASSROOM_ID, USER_ID, "learner", True)]
    assert response.json() == {
        "classroom_id": CLASSROOM_ID,
        "course_group_id": COURSE_GROUP_ID,
        "access": {
            "allowed": True,
            "role": "learner",
            "reason_code": "learner_authorized_course",
            "authority_source": "course_access",
        },
    }


async def test_classroom_teacher_board_route_returns_backend_projection(
    async_client,
    monkeypatch,
) -> None:
    _override_app_entry()
    calls: list[tuple[str, str, str, bool]] = []

    async def fake_read_teacher_board_for_subject(
        classroom_id: str,
        *,
        user_id: str,
        subject_role: str,
        app_entry_allowed: bool,
    ):
        calls.append((classroom_id, user_id, subject_role, app_entry_allowed))
        return schemas.ClassroomTeacherBoardProjection(
            state="published",
            visibility="visible",
            reason_code="teacher_board_published",
            message="Welcome learners.",
            effective_version=2,
            published_at="2026-05-11T17:00:00Z",
            teacher=schemas.ClassroomTeacherBoardTeacherProjection(
                id=USER_ID,
                display_name="Aveli Teacher",
                avatar=schemas.ClassroomTeacherBoardAvatarProjection(
                    url="https://cdn.example/profile-avatar.jpg"
                ),
            ),
        )

    monkeypatch.setattr(
        classroom_routes.classroom_teacher_board_service,
        "read_teacher_board_for_subject",
        fake_read_teacher_board_for_subject,
    )

    response = await async_client.get(f"/classrooms/{CLASSROOM_ID}/teacher-board")

    assert response.status_code == 200
    assert calls == [(CLASSROOM_ID, USER_ID, "learner", True)]
    assert response.json() == {
        "state": "published",
        "visibility": "visible",
        "reason_code": "teacher_board_published",
        "message": "Welcome learners.",
        "effective_version": 2,
        "published_at": "2026-05-11T17:00:00Z",
        "teacher": {
            "id": USER_ID,
            "display_name": "Aveli Teacher",
            "avatar": {"url": "https://cdn.example/profile-avatar.jpg"},
        },
    }


async def test_classroom_next_gathering_route_returns_backend_projection(
    async_client,
    monkeypatch,
) -> None:
    _override_app_entry()
    calls: list[tuple[str, str, str, bool]] = []

    async def fake_read_next_gathering_for_subject(
        classroom_id: str,
        *,
        user_id: str,
        subject_role: str,
        app_entry_allowed: bool,
    ):
        calls.append((classroom_id, user_id, subject_role, app_entry_allowed))
        return schemas.ClassroomNextGatheringProjection(
            state="scheduled",
            visibility="visible",
            reason_code="next_gathering_scheduled",
            gathering_id="44444444-4444-4444-4444-444444444444",
            starts_at="2026-05-11T17:00:00Z",
            ends_at="2026-05-11T18:00:00Z",
            countdown_seconds=3600,
        )

    monkeypatch.setattr(
        classroom_routes.classroom_next_gathering_service,
        "read_next_gathering_for_subject",
        fake_read_next_gathering_for_subject,
    )

    response = await async_client.get(f"/classrooms/{CLASSROOM_ID}/next-gathering")

    assert response.status_code == 200
    assert calls == [(CLASSROOM_ID, USER_ID, "learner", True)]
    assert response.json() == {
        "state": "scheduled",
        "visibility": "visible",
        "reason_code": "next_gathering_scheduled",
        "gathering_id": "44444444-4444-4444-4444-444444444444",
        "title": None,
        "description": None,
        "starts_at": "2026-05-11T17:00:00Z",
        "ends_at": "2026-05-11T18:00:00Z",
        "countdown_seconds": 3600,
    }


async def test_classroom_live_state_route_returns_backend_projection(
    async_client,
    monkeypatch,
) -> None:
    _override_app_entry()
    calls: list[tuple[str, str, str, bool]] = []

    async def fake_read_live_state_for_subject(
        classroom_id: str,
        *,
        user_id: str,
        subject_role: str,
        app_entry_allowed: bool,
    ):
        calls.append((classroom_id, user_id, subject_role, app_entry_allowed))
        return schemas.ClassroomLiveProjection(
            state="live",
            visibility="visible",
            reason_code="live_active",
            gathering_id="44444444-4444-4444-4444-444444444444",
            starts_at="2026-05-11T17:00:00Z",
            ends_at="2026-05-11T18:00:00Z",
        )

    monkeypatch.setattr(
        classroom_routes.classroom_live_projection_service,
        "read_live_state_for_subject",
        fake_read_live_state_for_subject,
    )

    response = await async_client.get(f"/classrooms/{CLASSROOM_ID}/live-state")

    assert response.status_code == 200
    assert calls == [(CLASSROOM_ID, USER_ID, "learner", True)]
    payload = response.json()
    assert payload == {
        "state": "live",
        "visibility": "visible",
        "reason_code": "live_active",
        "gathering_id": "44444444-4444-4444-4444-444444444444",
        "starts_at": "2026-05-11T17:00:00Z",
        "ends_at": "2026-05-11T18:00:00Z",
        "allowed_actions": [],
    }
    payload_text = str(payload).lower()
    assert "provider" not in payload_text
    assert "livekit" not in payload_text
    assert "token" not in payload_text
    assert "transport" not in payload_text


async def test_classroom_provider_token_route_submits_backend_intent_only(
    async_client,
    monkeypatch,
) -> None:
    _override_app_entry()
    expires_at = "2026-05-11T17:10:00Z"
    calls: list[tuple[str, str, str]] = []

    async def fake_issue_provider_token_for_subject(
        classroom_id: str,
        *,
        user_id: str,
        subject_role: str,
    ):
        calls.append((classroom_id, user_id, subject_role))
        return schemas.ClassroomProviderTokenResponse(
            provider="livekit",
            token="provider-token",
            ws_url="wss://livekit.example.test",
            expires_at=expires_at,
            role="participant",
        )

    monkeypatch.setattr(
        classroom_routes.classroom_provider_token_service,
        "issue_provider_token_for_subject",
        fake_issue_provider_token_for_subject,
    )

    response = await async_client.post(f"/classrooms/{CLASSROOM_ID}/live/token")

    assert response.status_code == 200
    assert calls == [(CLASSROOM_ID, USER_ID, "learner")]
    assert response.json() == {
        "provider": "livekit",
        "token_type": "provider_transport",
        "token": "provider-token",
        "ws_url": "wss://livekit.example.test",
        "expires_at": expires_at,
        "role": "participant",
    }


async def test_classroom_course_material_route_returns_backend_projection(
    async_client,
    monkeypatch,
) -> None:
    _override_app_entry()
    calls: list[tuple[str, str, str]] = []

    async def fake_read_course_material_for_subject(
        classroom_id: str,
        *,
        user_id: str,
        subject_role: str,
    ):
        calls.append((classroom_id, user_id, subject_role))
        return schemas.ClassroomCourseMaterialProjection(
            state="available",
            visibility="visible",
            reason_code="course_material_available",
            items=[
                {
                    "material_id": "33333333-3333-3333-3333-333333333333",
                    "version_id": "44444444-4444-4444-4444-444444444444",
                    "title": "Workbook",
                    "display_order": 0,
                    "media_type": "document",
                    "download_endpoint": (
                        f"/classrooms/{CLASSROOM_ID}/course-material/"
                        "33333333-3333-3333-3333-333333333333/download"
                    ),
                    "unread": True,
                    "effective_version": 1,
                    "published_at": "2026-05-11T17:00:00Z",
                }
            ],
            unread_count=1,
        )

    monkeypatch.setattr(
        classroom_routes.classroom_course_material_service,
        "read_course_material_for_subject",
        fake_read_course_material_for_subject,
    )

    response = await async_client.get(f"/classrooms/{CLASSROOM_ID}/course-material")

    assert response.status_code == 200
    assert calls == [(CLASSROOM_ID, USER_ID, "learner")]
    payload = response.json()
    assert payload["state"] == "available"
    assert payload["unread_count"] == 1
    assert payload["items"][0]["download_endpoint"].startswith("/classrooms/")
    assert "storage" not in str(payload).lower()
    assert "supabase" not in str(payload).lower()


async def test_classroom_conversation_route_returns_backend_projection(
    async_client,
    monkeypatch,
) -> None:
    _override_app_entry()
    calls: list[tuple[str, str, str]] = []

    async def fake_read_conversation_for_subject(
        classroom_id: str,
        *,
        user_id: str,
        subject_role: str,
    ):
        calls.append((classroom_id, user_id, subject_role))
        return _conversation_projection()

    monkeypatch.setattr(
        classroom_routes.classroom_conversation_service,
        "read_conversation_for_subject",
        fake_read_conversation_for_subject,
    )

    response = await async_client.get(f"/classrooms/{CLASSROOM_ID}/conversation")

    assert response.status_code == 200
    assert calls == [(CLASSROOM_ID, USER_ID, "learner")]
    payload = response.json()
    assert payload["summary"]["state"] == "active"
    assert payload["messages"][0]["message_body"] == "A calm question."
    assert "conversation_health" not in str(payload).lower()
    assert "provider" not in str(payload).lower()


async def test_classroom_conversation_post_route_submits_intent_only(
    async_client,
    monkeypatch,
) -> None:
    _override_app_entry()
    calls: list[tuple[str, str, str, str]] = []

    async def fake_post_message(
        classroom_id: str,
        payload: schemas.ClassroomConversationPostMessageRequest,
        *,
        user_id: str,
        subject_role: str,
    ):
        calls.append((classroom_id, payload.message_body, user_id, subject_role))
        projection = _conversation_projection()
        return schemas.ClassroomConversationMessageResponse(
            conversation=projection,
            message=projection.messages[0],
        )

    monkeypatch.setattr(
        classroom_routes.classroom_conversation_service,
        "post_message",
        fake_post_message,
    )

    response = await async_client.post(
        f"/classrooms/{CLASSROOM_ID}/conversation/messages",
        json={"message_body": "  A calm question.  "},
    )

    assert response.status_code == 201
    assert calls == [(CLASSROOM_ID, "A calm question.", USER_ID, "learner")]
    assert response.json()["message"]["message_sequence"] == 1


async def test_studio_conversation_hide_route_requires_teacher_entry(
    async_client,
    monkeypatch,
) -> None:
    _override_teacher()
    calls: list[tuple[str, str, str, str | None]] = []
    message_id = "88888888-8888-8888-8888-888888888888"

    async def fake_hide_message(
        classroom_id: str,
        target_message_id: str,
        payload: schemas.ClassroomConversationReasonRequest,
        *,
        teacher_id: str,
    ):
        calls.append((classroom_id, target_message_id, teacher_id, payload.reason_code))
        projection = _conversation_projection()
        return schemas.ClassroomConversationMessageResponse(
            conversation=projection,
            message=projection.messages[0],
        )

    monkeypatch.setattr(
        classroom_routes.classroom_conversation_service,
        "hide_message",
        fake_hide_message,
    )

    response = await async_client.post(
        f"/studio/classrooms/{CLASSROOM_ID}/conversation/messages/{message_id}/hide",
        json={"reason_code": "teacher_review"},
    )

    assert response.status_code == 200
    assert calls == [(CLASSROOM_ID, message_id, USER_ID, "teacher_review")]


async def test_studio_teacher_board_publish_route_returns_backend_projection(
    async_client,
    monkeypatch,
) -> None:
    _override_teacher()
    calls: list[tuple[str, str, str]] = []

    async def fake_publish_teacher_board(
        classroom_id: str,
        payload: schemas.StudioTeacherBoardPublishRequest,
        *,
        teacher_id: str,
    ):
        calls.append((classroom_id, payload.message, teacher_id))
        return schemas.StudioTeacherBoardPublishResponse(
            teacher_board=schemas.ClassroomTeacherBoardProjection(
                state="published",
                visibility="visible",
                reason_code="teacher_board_published",
                message=payload.message,
                effective_version=1,
                published_at="2026-05-11T17:00:00Z",
                teacher=schemas.ClassroomTeacherBoardTeacherProjection(
                    id=teacher_id,
                    display_name="Aveli Teacher",
                    avatar=schemas.ClassroomTeacherBoardAvatarProjection(
                        url="https://cdn.example/profile-avatar.jpg"
                    ),
                ),
            )
        )

    monkeypatch.setattr(
        classroom_routes.classroom_teacher_board_service,
        "publish_teacher_board",
        fake_publish_teacher_board,
    )

    response = await async_client.post(
        f"/studio/classrooms/{CLASSROOM_ID}/teacher-board",
        json={"message": "  Teacher update.  "},
    )

    assert response.status_code == 200
    assert calls == [(CLASSROOM_ID, "Teacher update.", USER_ID)]
    assert response.json()["teacher_board"]["message"] == "Teacher update."
    assert response.json()["teacher_board"]["teacher"] == {
        "id": USER_ID,
        "display_name": "Aveli Teacher",
        "avatar": {"url": "https://cdn.example/profile-avatar.jpg"},
    }


async def test_studio_teacher_board_remove_route_returns_backend_projection(
    async_client,
    monkeypatch,
) -> None:
    _override_teacher()
    calls: list[tuple[str, str]] = []

    async def fake_remove_teacher_board(
        classroom_id: str,
        *,
        teacher_id: str,
    ):
        calls.append((classroom_id, teacher_id))
        return schemas.StudioTeacherBoardRemoveResponse(
            teacher_board=schemas.ClassroomTeacherBoardProjection(
                state="empty",
                visibility="visible",
                reason_code="teacher_board_empty",
            )
        )

    monkeypatch.setattr(
        classroom_routes.classroom_teacher_board_service,
        "remove_teacher_board",
        fake_remove_teacher_board,
    )

    response = await async_client.post(
        f"/studio/classrooms/{CLASSROOM_ID}/teacher-board/remove",
    )

    assert response.status_code == 200
    assert calls == [(CLASSROOM_ID, USER_ID)]
    assert response.json()["teacher_board"] == {
        "state": "empty",
        "visibility": "visible",
        "reason_code": "teacher_board_empty",
        "message": None,
        "effective_version": None,
        "published_at": None,
        "teacher": None,
    }


async def test_studio_course_material_publish_route_submits_teacher_intent(
    async_client,
    monkeypatch,
) -> None:
    _override_teacher()
    calls: list[tuple[str, str, str, str]] = []
    media_asset_id = "55555555-5555-5555-5555-555555555555"

    async def fake_publish_course_material(
        classroom_id: str,
        payload: schemas.StudioCourseMaterialPublishRequest,
        *,
        teacher_id: str,
    ):
        calls.append(
            (classroom_id, payload.title, str(payload.media_asset_id), teacher_id)
        )
        return schemas.StudioCourseMaterialPublishResponse(
            course_material=schemas.ClassroomCourseMaterialProjection(
                state="available",
                visibility="visible",
                reason_code="course_material_available",
                items=[
                    {
                        "material_id": "33333333-3333-3333-3333-333333333333",
                        "version_id": "44444444-4444-4444-4444-444444444444",
                        "title": payload.title,
                        "display_order": 0,
                        "media_type": "document",
                        "download_endpoint": (
                            f"/classrooms/{CLASSROOM_ID}/course-material/"
                            "33333333-3333-3333-3333-333333333333/download"
                        ),
                        "unread": True,
                        "effective_version": 1,
                        "published_at": "2026-05-11T17:00:00Z",
                    }
                ],
                unread_count=1,
            )
        )

    monkeypatch.setattr(
        classroom_routes.classroom_course_material_service,
        "publish_course_material",
        fake_publish_course_material,
    )

    response = await async_client.post(
        f"/studio/classrooms/{CLASSROOM_ID}/course-material",
        json={"title": "  Workbook  ", "media_asset_id": media_asset_id},
    )

    assert response.status_code == 200
    assert calls == [(CLASSROOM_ID, "Workbook", media_asset_id, USER_ID)]
    assert response.json()["course_material"]["items"][0]["title"] == "Workbook"


def test_classroom_routes_use_only_classroom_route_family() -> None:
    route_paths = [
        route.path
        for route in app.routes
        if isinstance(route, APIRoute) and "classroom" in route.path
    ]

    assert "/classrooms/{classroom_id}/entry-view" in route_paths
    assert "/classrooms/{classroom_id}/access" in route_paths
    assert "/classrooms/{classroom_id}/teacher-board" in route_paths
    assert "/classrooms/{classroom_id}/next-gathering" in route_paths
    assert "/classrooms/{classroom_id}/live-state" in route_paths
    assert "/classrooms/{classroom_id}/live/token" in route_paths
    assert "/classrooms/provider/livekit/webhook" in route_paths
    assert "/classrooms/{classroom_id}/course-material" in route_paths
    assert (
        "/classrooms/{classroom_id}/course-material/{material_id}/download"
        in route_paths
    )
    assert "/studio/classrooms" in route_paths
    assert "/studio/classrooms/{classroom_id}/sessions" in route_paths
    assert "/studio/classrooms/{classroom_id}/teacher-board" in route_paths
    assert "/studio/classrooms/{classroom_id}/teacher-board/remove" in route_paths
    assert "/studio/classrooms/{classroom_id}/course-material" in route_paths
    source = inspect.getsource(classroom_routes)
    for forbidden in ("/sfu", "/seminars", "/courses/lessons"):
        assert forbidden not in source
    assert 'prefix="/sessions"' not in source


def test_non_conversation_classroom_routes_remain_read_only() -> None:
    classroom_routes = [
        route
        for route in app.routes
        if isinstance(route, APIRoute)
        and route.path.startswith("/classrooms")
        and "/conversation" not in route.path
        and route.path != "/classrooms/{classroom_id}/live/token"
        and route.path != "/classrooms/provider/livekit/webhook"
        and route.path != "/classrooms/{classroom_id}/live/join-funnel"
        and route.path != "/classrooms/{classroom_id}/live/socket-ticket"
    ]

    assert classroom_routes
    assert all(route.methods == {"GET"} for route in classroom_routes)


def test_provider_token_route_is_the_only_non_conversation_learner_post() -> None:
    provider_token_routes = [
        route
        for route in app.routes
        if isinstance(route, APIRoute)
        and route.path == "/classrooms/{classroom_id}/live/token"
    ]

    assert len(provider_token_routes) == 1
    assert provider_token_routes[0].methods == {"POST"}


def test_join_funnel_route_is_app_entry_observability_only() -> None:
    funnel_routes = [
        route
        for route in app.routes
        if isinstance(route, APIRoute)
        and route.path == "/classrooms/{classroom_id}/live/join-funnel"
    ]

    assert len(funnel_routes) == 1
    assert funnel_routes[0].methods == {"POST"}
    # Stage 1 acknowledges and nothing more; a durable substrate is stage 2 and
    # is not authorized.
    assert funnel_routes[0].response_model is schemas.ClassroomLiveJoinFunnelAck


def test_provider_webhook_route_is_backend_signature_gated() -> None:
    provider_webhook_routes = [
        route
        for route in app.routes
        if isinstance(route, APIRoute)
        and route.path == "/classrooms/provider/livekit/webhook"
    ]

    assert len(provider_webhook_routes) == 1
    assert provider_webhook_routes[0].methods == {"POST"}


def test_conversation_intent_routes_are_post_only() -> None:
    conversation_mutations = [
        route
        for route in app.routes
        if isinstance(route, APIRoute)
        and route.path.startswith("/classrooms")
        and "/conversation/" in route.path
    ]

    assert conversation_mutations
    assert all(route.methods == {"POST"} for route in conversation_mutations)


def test_teacher_board_mutation_route_requires_teacher_entry() -> None:
    source = "\n".join(
        [
            inspect.getsource(classroom_routes.studio_publish_teacher_board),
            inspect.getsource(classroom_routes.studio_remove_teacher_board),
        ]
    )

    assert "current: TeacherEntryUser" in source
    assert "AppEntryUser" not in source


def test_course_material_mutation_route_requires_teacher_entry() -> None:
    source = inspect.getsource(classroom_routes.studio_publish_course_material)

    assert "current: TeacherEntryUser" in source
    assert "AppEntryUser" not in source
