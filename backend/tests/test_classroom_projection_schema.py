from __future__ import annotations

import copy
from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from app import schemas


CLASSROOM_ID = "11111111-1111-1111-1111-111111111111"
COURSE_GROUP_ID = "99999999-9999-9999-9999-999999999999"
COURSE_ID = "22222222-2222-2222-2222-222222222222"
LESSON_ID = "33333333-3333-3333-3333-333333333333"
SCHEDULE_ID = "44444444-4444-4444-4444-444444444444"
SESSION_ID = "55555555-5555-5555-5555-555555555555"
COURSE_FAMILY_NAME = "Meditation"


def _teacher_board_empty_payload() -> dict:
    return {
        "state": "empty",
        "visibility": "visible",
        "reason_code": "teacher_board_empty",
        "teacher": None,
    }


def _next_gathering_empty_payload() -> dict:
    return {
        "state": "empty",
        "visibility": "visible",
        "reason_code": "next_gathering_empty",
    }


def _conversation_empty_payload() -> dict:
    return {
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


def _course_material_empty_payload() -> dict:
    return {
        "state": "empty",
        "visibility": "visible",
        "reason_code": "course_material_empty",
        "items": [],
        "unread_count": 0,
    }


def _live_unavailable_payload() -> dict:
    return {
        "state": "unavailable",
        "visibility": "visible",
        "reason_code": "live_unavailable",
        "allowed_actions": [],
    }


def _classroom_identity_payload() -> dict:
    return {
        "course_family_name": COURSE_FAMILY_NAME,
    }


def _course_entry_summary_payload() -> dict:
    return {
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
    }


def _timely_area_hidden_payload() -> dict:
    return {
        "visibility": "hidden",
        "reason_code": "timely_area.no_current_event",
        "event": None,
    }


def _replay_unavailable_payload() -> dict:
    return {
        "state": "unavailable",
        "visibility": "visible",
        "reason_code": "classroom.replay.unavailable",
        "items": [],
        "pending_count": 0,
    }


def _recording_unavailable_payload() -> dict:
    return {
        "state": "unavailable",
        "visibility": "visible",
        "reason_code": "classroom.recording.unavailable",
    }


def _waiting_room_unavailable_payload() -> dict:
    return {
        "state": "unavailable",
        "visibility": "visible",
        "reason_code": "classroom.waiting_room.unavailable",
        "label": "Väntrummet är inte tillgängligt",
        "summary": "Klassrummet saknar en backendägd beredskapssignal.",
        "teacher": {
            "state": "unavailable",
            "reason_code": "classroom.waiting_room.teacher.unavailable",
            "label": "Läraråtkomst saknas",
            "detail": "Väntrummet kräver läraråtkomst.",
        },
        "gathering": {
            "state": "waiting",
            "reason_code": "classroom.waiting_room.gathering.waiting",
            "label": "Samling saknas",
            "detail": "Planera eller välj nästa samling innan undervisningen börjar.",
        },
        "live": {
            "state": "unavailable",
            "reason_code": "classroom.waiting_room.live.unavailable",
            "label": "Live är inte tillgängligt",
            "detail": "Klassrummet saknar en tillgänglig live-stund.",
        },
        "participants": {
            "state": "unavailable",
            "reason_code": "classroom.waiting_room.participants.unavailable",
            "label": "Deltagarberedskap saknas",
            "detail": "Klassrummet kunde inte läsa deltagarberedskap just nu.",
            "expected_count": 0,
            "joined_count": 0,
            "ready_count": 0,
            "waiting_count": 0,
            "pending_count": 0,
        },
    }


def _schedule_payload() -> dict:
    scheduled_start_at = datetime(2026, 5, 11, 17, 0, tzinfo=timezone.utc)
    scheduled_end_at = datetime(2026, 5, 11, 18, 0, tzinfo=timezone.utc)
    return {
        "schedule_id": SCHEDULE_ID,
        "classroom_id": CLASSROOM_ID,
        "scheduled_start_at": scheduled_start_at,
        "scheduled_end_at": scheduled_end_at,
        "schedule_status": "scheduled",
    }


def _session_payload() -> dict:
    scheduled_start_at = datetime(2026, 5, 11, 17, 0, tzinfo=timezone.utc)
    scheduled_end_at = datetime(2026, 5, 11, 18, 0, tzinfo=timezone.utc)
    return {
        "session_id": SESSION_ID,
        "classroom_id": CLASSROOM_ID,
        "schedule_id": SCHEDULE_ID,
        "scheduled_start_at": scheduled_start_at,
        "scheduled_end_at": scheduled_end_at,
        "lifecycle_status": "scheduled",
        "started_at": None,
        "ended_at": None,
        "cancelled_at": None,
        "latest_session_event_sequence": 2,
    }


def _live_conversation_authoring_payload() -> dict:
    return {
        "state": "available",
        "reason_code": "authoring_available",
        "authority_source": "classroom_access_authority",
        "message": None,
    }


def _live_conversation_moderation_payload() -> dict:
    return {
        "state": "unavailable",
        "reason_code": "no_live_gathering_for_classroom",
        "authority_source": "gathering_teacher_ownership",
    }


def _entry_payload() -> dict:
    return {
        "classroom_id": CLASSROOM_ID,
        "course_group_id": COURSE_GROUP_ID,
        "course_id": COURSE_ID,
        "lesson_id": LESSON_ID,
        "classroom_status": "active",
        "lifecycle_state": {
            "classroom_status": "active",
            "state_code": "active",
        },
        "access": {
            "allowed": True,
            "role": "learner",
            "reason_code": "learner_authorized_course",
            "authority_source": "course_access",
        },
        "classroom_identity": _classroom_identity_payload(),
        "authorized_courses": [
            {
                "course_id": COURSE_ID,
                "slug": "course-title",
                "title": "Course title",
                "group_position": 0,
                "progression_label": "Introduktion",
                "entry": _course_entry_summary_payload(),
                "access_source": "course_access",
            }
        ],
        "teacher_board": _teacher_board_empty_payload(),
        "next_gathering": _next_gathering_empty_payload(),
        "conversation": _conversation_empty_payload(),
        "live_conversation_authoring": _live_conversation_authoring_payload(),
        "live_conversation_moderation": _live_conversation_moderation_payload(),
        "course_material": _course_material_empty_payload(),
        "live_state": _live_unavailable_payload(),
        "timely_area": _timely_area_hidden_payload(),
        "waiting_room": _waiting_room_unavailable_payload(),
        "recording": _recording_unavailable_payload(),
        "replay": _replay_unavailable_payload(),
        "cta": {
            "type": "unavailable",
            "enabled": False,
            "reason_code": "join_unavailable",
            "action": None,
        },
    }


def _with_extra(path: list[str | int], field: str, value: object) -> dict:
    payload = copy.deepcopy(_entry_payload())
    target = payload
    for key in path:
        target = target[key]
    target[field] = value
    return payload


def test_classroom_entry_view_serializes_minimal_projection() -> None:
    view = schemas.ClassroomEntryView(**_entry_payload())
    payload = view.model_dump(mode="json")

    assert payload["classroom_id"] == CLASSROOM_ID
    assert payload["course_group_id"] == COURSE_GROUP_ID
    assert payload["course_id"] == COURSE_ID
    assert payload["lesson_id"] == LESSON_ID
    assert payload["classroom_status"] == "active"
    assert payload["access"] == {
        "allowed": True,
        "role": "learner",
        "reason_code": "learner_authorized_course",
        "authority_source": "course_access",
    }
    assert payload["classroom_identity"] == {
        "course_family_name": COURSE_FAMILY_NAME,
    }
    assert payload["authorized_courses"] == [
        {
            "course_id": COURSE_ID,
            "slug": "course-title",
            "title": "Course title",
            "group_position": 0,
            "progression_label": "Introduktion",
            "entry": _course_entry_summary_payload(),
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
    assert payload["recording"] == {
        "state": "unavailable",
        "visibility": "visible",
        "reason_code": "classroom.recording.unavailable",
    }
    assert payload["conversation"] == _conversation_empty_payload()
    assert payload["course_material"] == _course_material_empty_payload()
    assert payload["live_state"] == {
        "state": "unavailable",
        "visibility": "visible",
        "reason_code": "live_unavailable",
        "gathering_id": None,
        "starts_at": None,
        "ends_at": None,
        "allowed_actions": [],
    }
    assert payload["timely_area"] == _timely_area_hidden_payload()
    assert payload["waiting_room"] == _waiting_room_unavailable_payload()
    assert payload["replay"] == _replay_unavailable_payload()
    assert payload["cta"] == {
        "type": "unavailable",
        "enabled": False,
        "reason_code": "join_unavailable",
        "action": None,
    }


def test_classroom_identity_requires_course_family_name() -> None:
    with pytest.raises(ValidationError):
        schemas.ClassroomIdentityProjection(course_family_name="  ")


def test_timely_area_accepts_active_live_event() -> None:
    projection = schemas.ClassroomTimelyAreaProjection(
        visibility="visible",
        reason_code="timely_area.live_active",
        event=schemas.ClassroomTimelyEventProjection(
            event_kind="live",
            state="live",
            title="Live pågår",
        ),
    )

    payload = projection.model_dump(mode="json")
    assert payload == {
        "visibility": "visible",
        "reason_code": "timely_area.live_active",
        "event": {
            "event_kind": "live",
            "state": "live",
            "title": "Live pågår",
            "subtitle": None,
        },
    }


def test_timely_area_hidden_requires_null_event() -> None:
    with pytest.raises(ValidationError):
        schemas.ClassroomTimelyAreaProjection(
            visibility="hidden",
            reason_code="timely_area.no_current_event",
            event=schemas.ClassroomTimelyEventProjection(
                event_kind="live",
                state="live",
                title="Live pågår",
            ),
        )


def test_timely_area_rejects_completed_live_as_current_event() -> None:
    with pytest.raises(ValidationError):
        schemas.ClassroomTimelyEventProjection(
            event_kind="live",
            state="ended",
            title="Live är avslutad",
        )


def test_timely_area_visible_requires_backend_event() -> None:
    with pytest.raises(ValidationError):
        schemas.ClassroomTimelyAreaProjection(
            visibility="visible",
            reason_code="timely_area.live_active",
            event=None,
        )


def test_replay_item_accepts_backend_endpoint_only() -> None:
    published_at = datetime(2026, 5, 11, 17, 0, tzinfo=timezone.utc)

    item = schemas.ClassroomReplayItem(
        replay_id="88888888-8888-8888-8888-888888888888",
        recording_artifact_id="99999999-9999-9999-9999-999999999999",
        title="Replay",
        description="Recorded gathering",
        display_order=0,
        media_asset_id="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
        media_type="video",
        playback_endpoint=(
            "/classrooms/11111111-1111-1111-1111-111111111111/replay/88888888-8888-8888-8888-888888888888/media"
        ),
        published_at=published_at,
    )

    assert item.playback_endpoint.startswith("/classrooms/")


@pytest.mark.parametrize(
    "playback_endpoint",
    [
        "https://sample-bde39a.example.invalid/storage/v1/object/sign/replay.mp4",
        "/classrooms/11111111-1111-1111-1111-111111111111/replay/provider-room/media",
        "/classrooms/11111111-1111-1111-1111-111111111111/replay/88888888-8888-8888-8888-888888888888/object/sign",
    ],
)
def test_replay_item_rejects_raw_provider_or_storage_urls(
    playback_endpoint: str,
) -> None:
    with pytest.raises(ValidationError):
        schemas.ClassroomReplayItem(
            replay_id="88888888-8888-8888-8888-888888888888",
            recording_artifact_id="99999999-9999-9999-9999-999999999999",
            title="Replay",
            description=None,
            display_order=0,
            media_asset_id="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
            media_type="video",
            playback_endpoint=playback_endpoint,
            published_at=datetime(2026, 5, 11, 17, 0, tzinfo=timezone.utc),
        )


def test_teacher_board_published_projection_requires_current_content() -> None:
    published_at = datetime(2026, 5, 11, 17, 0, tzinfo=timezone.utc)

    projection = schemas.ClassroomTeacherBoardProjection(
        state="published",
        visibility="visible",
        reason_code="teacher_board_published",
        message="Welcome to this week's practice.",
        effective_version=3,
        published_at=published_at,
        teacher=schemas.ClassroomTeacherBoardTeacherProjection(
            id="bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
            display_name="Aveli Teacher",
            avatar=schemas.ClassroomTeacherBoardAvatarProjection(
                url="https://cdn.example/profile-avatar.jpg"
            ),
        ),
    )

    assert projection.message == "Welcome to this week's practice."
    assert projection.effective_version == 3
    assert projection.published_at == published_at
    assert projection.teacher is not None
    assert projection.teacher.display_name == "Aveli Teacher"
    assert projection.teacher.avatar is not None
    assert (
        projection.teacher.avatar.url
        == "https://cdn.example/profile-avatar.jpg"
    )


def test_teacher_board_hidden_projection_suppresses_message() -> None:
    projection = schemas.ClassroomTeacherBoardProjection(
        state="hidden",
        visibility="hidden",
        reason_code="teacher_board_hidden",
        effective_version=2,
        published_at=datetime(2026, 5, 11, 17, 0, tzinfo=timezone.utc),
    )

    assert projection.message is None


@pytest.mark.parametrize(
    "payload",
    [
        {
            "state": "empty",
            "visibility": "visible",
            "reason_code": "teacher_board_empty",
            "message": "Not empty",
        },
        {
            "state": "published",
            "visibility": "visible",
            "reason_code": "teacher_board_published",
            "message": "",
            "effective_version": 1,
            "published_at": datetime(2026, 5, 11, 17, 0, tzinfo=timezone.utc),
        },
        {
            "state": "published",
            "visibility": "visible",
            "reason_code": "teacher_board_published",
            "message": "Missing teacher",
            "effective_version": 1,
            "published_at": datetime(2026, 5, 11, 17, 0, tzinfo=timezone.utc),
        },
        {
            "state": "published",
            "visibility": "visible",
            "reason_code": "teacher_board_published",
            "message": "Missing version",
            "published_at": datetime(2026, 5, 11, 17, 0, tzinfo=timezone.utc),
        },
        {
            "state": "hidden",
            "visibility": "hidden",
            "reason_code": "teacher_board_hidden",
            "message": "Hidden message must not leak",
            "effective_version": 1,
            "published_at": datetime(2026, 5, 11, 17, 0, tzinfo=timezone.utc),
        },
        {
            "state": "hidden",
            "visibility": "hidden",
            "reason_code": "teacher_board_hidden",
            "effective_version": 1,
            "published_at": datetime(2026, 5, 11, 17, 0, tzinfo=timezone.utc),
            "teacher": {
                "id": "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
                "display_name": "Aveli Teacher",
            },
        },
    ],
)
def test_teacher_board_projection_fails_closed_for_incoherent_state(
    payload: dict,
) -> None:
    with pytest.raises(ValidationError):
        schemas.ClassroomTeacherBoardProjection(**payload)


def test_teacher_board_publish_request_trims_message() -> None:
    payload = schemas.StudioTeacherBoardPublishRequest(
        message="  Welcome learners.  ",
    )

    assert payload.message == "Welcome learners."
    assert payload.visibility == "visible"


def test_next_gathering_scheduled_projection_uses_gathering_identity() -> None:
    starts_at = datetime(2026, 5, 11, 17, 0, tzinfo=timezone.utc)
    ends_at = datetime(2026, 5, 11, 18, 0, tzinfo=timezone.utc)

    projection = schemas.ClassroomNextGatheringProjection(
        state="scheduled",
        visibility="visible",
        reason_code="next_gathering_scheduled",
        gathering_id=SCHEDULE_ID,
        starts_at=starts_at,
        ends_at=ends_at,
        countdown_seconds=3600,
    )

    assert str(projection.gathering_id) == SCHEDULE_ID
    assert projection.starts_at == starts_at
    assert projection.ends_at == ends_at
    assert projection.countdown_seconds == 3600


def test_next_gathering_cancelled_projection_has_no_countdown() -> None:
    projection = schemas.ClassroomNextGatheringProjection(
        state="cancelled",
        visibility="visible",
        reason_code="next_gathering_cancelled",
        gathering_id=SCHEDULE_ID,
        starts_at=datetime(2026, 5, 11, 17, 0, tzinfo=timezone.utc),
        ends_at=datetime(2026, 5, 11, 18, 0, tzinfo=timezone.utc),
    )

    assert projection.countdown_seconds is None


def test_next_gathering_unavailable_projection_has_no_countdown() -> None:
    projection = schemas.ClassroomNextGatheringProjection(
        state="unavailable",
        visibility="visible",
        reason_code="next_gathering_live_transition_deferred",
        gathering_id=SCHEDULE_ID,
        starts_at=datetime(2026, 5, 11, 17, 0, tzinfo=timezone.utc),
        ends_at=datetime(2026, 5, 11, 18, 0, tzinfo=timezone.utc),
    )

    assert projection.countdown_seconds is None


def test_conversation_empty_summary_is_backend_owned() -> None:
    summary = schemas.ClassroomConversationSummaryProjection(
        **_conversation_empty_payload()
    )

    assert summary.state == "empty"
    assert summary.unread_count == 0
    assert summary.latest_message_sequence is None
    assert summary.pinned_count == 0


def test_conversation_active_projection_keeps_messages_off_entry_summary() -> None:
    summary = schemas.ClassroomConversationSummaryProjection(
        state="active",
        visibility="visible",
        reason_code="conversation_active",
        conversation_id="66666666-6666-6666-6666-666666666666",
        root_thread_id="77777777-7777-7777-7777-777777777777",
        lifecycle_status="active",
        unread_count=1,
        latest_message_sequence=3,
        pinned_count=1,
    )

    payload = summary.model_dump(mode="json")
    assert payload["latest_message_sequence"] == 3
    assert "messages" not in payload
    assert "chat" not in str(payload).lower()


@pytest.mark.parametrize(
    "payload",
    [
        {
            **_conversation_empty_payload(),
            "unread_count": 1,
        },
        {
            **_conversation_empty_payload(),
            "latest_message_sequence": 1,
        },
        {
            **_conversation_empty_payload(),
            "state": "active",
            "reason_code": "conversation_empty",
            "latest_message_sequence": 1,
        },
        {
            **_conversation_empty_payload(),
            "state": "active",
            "reason_code": "conversation_active",
        },
    ],
)
def test_conversation_summary_fails_closed_for_incoherent_state(payload: dict) -> None:
    with pytest.raises(ValidationError):
        schemas.ClassroomConversationSummaryProjection(**payload)


def test_conversation_message_projection_suppresses_redacted_and_deleted_body() -> None:
    created_at = datetime(2026, 5, 11, 17, 0, tzinfo=timezone.utc)

    accepted = schemas.ClassroomConversationMessageProjection(
        message_id="88888888-8888-8888-8888-888888888888",
        thread_id="77777777-7777-7777-7777-777777777777",
        message_sequence=1,
        author_subject_id="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
        author_display=schemas.ClassroomConversationAuthorDisplayProjection(
            display_name="Deltagare",
        ),
        lifecycle_status="accepted",
        visibility="visible",
        message_body="A calm question.",
        created_at=created_at,
        updated_at=created_at,
    )
    redacted = schemas.ClassroomConversationMessageProjection(
        message_id="88888888-8888-8888-8888-888888888889",
        thread_id="77777777-7777-7777-7777-777777777777",
        message_sequence=2,
        author_subject_id="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
        author_display=schemas.ClassroomConversationAuthorDisplayProjection(
            display_name="Deltagare",
        ),
        lifecycle_status="redacted",
        visibility="redacted",
        message_body=None,
        created_at=created_at,
        updated_at=created_at,
    )

    assert accepted.message_body == "A calm question."
    assert redacted.message_body is None


def test_conversation_message_projection_gates_tombstoned_author_shape() -> None:
    """CONV-B ANONYMISATION as a shape (mirroring the Gathering validator).

    A tombstoned author is a deleted account: the projection must not be
    constructible with their anchor or an avatar, in either direction --
    a subject on a tombstoned row, or an avatar on a tombstoned display.
    """
    created_at = datetime(2026, 5, 11, 17, 0, tzinfo=timezone.utc)

    tombstoned = schemas.ClassroomConversationMessageProjection(
        message_id="88888888-8888-8888-8888-888888888888",
        thread_id="77777777-7777-7777-7777-777777777777",
        message_sequence=1,
        author_subject_id=None,
        author_state="tombstoned",
        author_display=schemas.ClassroomConversationAuthorDisplayProjection(
            display_name="Borttaget konto",
        ),
        lifecycle_status="accepted",
        visibility="visible",
        message_body="kvar i ordningen",
        created_at=created_at,
        updated_at=created_at,
    )
    assert tombstoned.author_display.avatar_url is None

    with pytest.raises(ValidationError):
        schemas.ClassroomConversationMessageProjection(
            message_id="88888888-8888-8888-8888-888888888888",
            thread_id="77777777-7777-7777-7777-777777777777",
            message_sequence=1,
            author_subject_id=None,
            author_state="tombstoned",
            author_display=schemas.ClassroomConversationAuthorDisplayProjection(
                display_name="Borttaget konto",
                avatar_url="https://media.aveli.test/profile/rut.jpg",
            ),
            lifecycle_status="accepted",
            visibility="visible",
            message_body="kvar i ordningen",
            created_at=created_at,
            updated_at=created_at,
        )

    with pytest.raises(ValidationError):
        schemas.ClassroomConversationMessageProjection(
            message_id="88888888-8888-8888-8888-888888888888",
            thread_id="77777777-7777-7777-7777-777777777777",
            message_sequence=1,
            author_subject_id="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
            author_state="tombstoned",
            author_display=schemas.ClassroomConversationAuthorDisplayProjection(
                display_name="Borttaget konto",
            ),
            lifecycle_status="accepted",
            visibility="visible",
            message_body="kvar i ordningen",
            created_at=created_at,
            updated_at=created_at,
        )


def test_conversation_author_display_refuses_a_blank_name() -> None:
    # A blank name is the one thing that would send a surface looking for a
    # label of its own.
    with pytest.raises(ValidationError):
        schemas.ClassroomConversationAuthorDisplayProjection(display_name="   ")


def test_course_material_available_projection_is_download_only() -> None:
    published_at = datetime(2026, 5, 11, 17, 0, tzinfo=timezone.utc)

    projection = schemas.ClassroomCourseMaterialProjection(
        state="available",
        visibility="visible",
        reason_code="course_material_available",
        unread_count=1,
        items=[
            {
                "material_id": "99999999-1111-1111-1111-111111111111",
                "version_id": "99999999-2222-2222-2222-222222222222",
                "title": "Workbook",
                "description": "Practice pages",
                "group_label": "Week 1",
                "display_order": 2,
                "media_type": "document",
                "download_endpoint": (
                    "/classrooms/11111111-1111-1111-1111-111111111111/"
                    "course-material/99999999-1111-1111-1111-111111111111/"
                    "download"
                ),
                "unread": True,
                "effective_version": 3,
                "published_at": published_at,
            }
        ],
    )

    payload = projection.model_dump(mode="json")
    assert payload["items"][0]["download_endpoint"].startswith("/classrooms/")
    assert "storage" not in str(payload).lower()
    assert "supabase" not in str(payload).lower()
    assert "inline" not in str(payload).lower()


@pytest.mark.parametrize(
    "payload",
    [
        {
            **_course_material_empty_payload(),
            "unread_count": 1,
        },
        {
            **_course_material_empty_payload(),
            "items": [
                {
                    "material_id": "99999999-1111-1111-1111-111111111111",
                    "version_id": "99999999-2222-2222-2222-222222222222",
                    "title": "Workbook",
                    "display_order": 0,
                    "media_type": "document",
                    "download_endpoint": (
                        "/classrooms/11111111-1111-1111-1111-111111111111/"
                        "course-material/99999999-1111-1111-1111-111111111111/"
                        "download"
                    ),
                    "unread": True,
                    "effective_version": 1,
                    "published_at": datetime(2026, 5, 11, 17, 0, tzinfo=timezone.utc),
                }
            ],
        },
        {
            "state": "available",
            "visibility": "visible",
            "reason_code": "course_material_empty",
            "items": [],
            "unread_count": 0,
        },
        {
            "state": "available",
            "visibility": "visible",
            "reason_code": "course_material_available",
            "items": [
                {
                    "material_id": "99999999-1111-1111-1111-111111111111",
                    "version_id": "99999999-2222-2222-2222-222222222222",
                    "title": "Workbook",
                    "display_order": 0,
                    "media_type": "document",
                    "download_endpoint": "https://storage.example.com/raw.pdf",
                    "unread": True,
                    "effective_version": 1,
                    "published_at": datetime(2026, 5, 11, 17, 0, tzinfo=timezone.utc),
                }
            ],
            "unread_count": 1,
        },
        {
            "state": "available",
            "visibility": "visible",
            "reason_code": "course_material_available",
            "items": [
                {
                    "material_id": "99999999-1111-1111-1111-111111111111",
                    "version_id": "99999999-2222-2222-2222-222222222222",
                    "title": "Workbook",
                    "display_order": 0,
                    "media_type": "document",
                    "download_endpoint": (
                        "/classrooms/11111111-1111-1111-1111-111111111111/"
                        "course-material/99999999-1111-1111-1111-111111111111/"
                        "download"
                    ),
                    "unread": False,
                    "effective_version": 1,
                    "published_at": datetime(2026, 5, 11, 17, 0, tzinfo=timezone.utc),
                }
            ],
            "unread_count": 1,
        },
    ],
)
def test_course_material_projection_fails_closed_for_incoherent_state(
    payload: dict,
) -> None:
    with pytest.raises(ValidationError):
        schemas.ClassroomCourseMaterialProjection(**payload)


@pytest.mark.parametrize(
    "payload",
    [
        {
            "state": "empty",
            "visibility": "visible",
            "reason_code": "next_gathering_empty",
            "gathering_id": SCHEDULE_ID,
        },
        {
            "state": "scheduled",
            "visibility": "visible",
            "reason_code": "next_gathering_scheduled",
            "gathering_id": SCHEDULE_ID,
            "starts_at": datetime(2026, 5, 11, 17, 0, tzinfo=timezone.utc),
            "ends_at": datetime(2026, 5, 11, 18, 0, tzinfo=timezone.utc),
        },
        {
            "state": "cancelled",
            "visibility": "visible",
            "reason_code": "next_gathering_cancelled",
            "gathering_id": SCHEDULE_ID,
            "starts_at": datetime(2026, 5, 11, 17, 0, tzinfo=timezone.utc),
            "ends_at": datetime(2026, 5, 11, 18, 0, tzinfo=timezone.utc),
            "countdown_seconds": 3600,
        },
        {
            "state": "unavailable",
            "visibility": "visible",
            "reason_code": "next_gathering_scheduled",
            "gathering_id": SCHEDULE_ID,
            "starts_at": datetime(2026, 5, 11, 17, 0, tzinfo=timezone.utc),
            "ends_at": datetime(2026, 5, 11, 18, 0, tzinfo=timezone.utc),
        },
    ],
)
def test_next_gathering_projection_fails_closed_for_incoherent_state(
    payload: dict,
) -> None:
    with pytest.raises(ValidationError):
        schemas.ClassroomNextGatheringProjection(**payload)


def test_studio_classroom_create_request_rejects_provider_fields() -> None:
    with pytest.raises(ValidationError):
        schemas.StudioClassroomCreateRequest(
            course_id=COURSE_ID,
            provider_room_id="provider-room",
        )


def test_studio_session_create_request_rejects_invalid_timestamp_order() -> None:
    scheduled_at = datetime(2026, 5, 11, 17, 0, tzinfo=timezone.utc)

    with pytest.raises(ValidationError):
        schemas.StudioClassroomSessionCreateRequest(
            scheduled_start_at=scheduled_at,
            scheduled_end_at=scheduled_at,
        )


def test_studio_session_create_response_serializes_lifecycle_events() -> None:
    event_at = datetime(2026, 5, 11, 16, 0, tzinfo=timezone.utc)

    response = schemas.StudioClassroomSessionCreateResponse(
        classroom=schemas.StudioClassroomResponse(
            classroom_id=CLASSROOM_ID,
            course_group_id=COURSE_GROUP_ID,
            course_id=COURSE_ID,
            lesson_id=LESSON_ID,
            classroom_status="active",
        ),
        schedule=schemas.ClassroomScheduleSummary(**_schedule_payload()),
        session=schemas.ClassroomSessionSummary(**_session_payload()),
        events=[
            schemas.ClassroomSessionLifecycleEventSummary(
                event_id="66666666-6666-6666-6666-666666666666",
                session_id=SESSION_ID,
                classroom_id=CLASSROOM_ID,
                event_type="created",
                previous_lifecycle_status=None,
                next_lifecycle_status="draft",
                session_event_sequence=1,
                occurred_at=event_at,
            ),
            schemas.ClassroomSessionLifecycleEventSummary(
                event_id="77777777-7777-7777-7777-777777777777",
                session_id=SESSION_ID,
                classroom_id=CLASSROOM_ID,
                event_type="scheduled",
                previous_lifecycle_status="draft",
                next_lifecycle_status="scheduled",
                session_event_sequence=2,
                occurred_at=event_at,
            ),
        ],
    )

    assert [event.event_type for event in response.events] == ["created", "scheduled"]


@pytest.mark.parametrize(
    ("path", "field"),
    [
        ([], "provider_room_id"),
        ([], "livekit_room_id"),
        ([], "token"),
        ([], "chat"),
        ([], "presence"),
        ([], "attendance"),
        ([], "recordings"),
        ([], "artifacts"),
        ([], "media"),
        ([], "notifications"),
        ([], "completion"),
        ([], "drip_state"),
        ([], "course_title"),
        ([], "lesson_slug"),
        ([], "frontend_route"),
        ([], "schedules"),
        ([], "sessions"),
        (["authorized_courses", 0], "lesson_count"),
        (["authorized_courses", 0], "progression"),
        (["authorized_courses", 0], "completion"),
        (["authorized_courses", 0], "exercise_count"),
        (["authorized_courses", 0], "media"),
        (["authorized_courses", 0], "content"),
        (["authorized_courses", 0, "entry"], "lesson_id"),
        (["authorized_courses", 0, "entry"], "lesson_position"),
        (["authorized_courses", 0, "entry"], "progression"),
        (["authorized_courses", 0, "entry"], "completion"),
        (["authorized_courses", 0, "entry"], "media_id"),
        (["authorized_courses", 0, "entry"], "cover_media_id"),
        (["authorized_courses", 0, "entry"], "lesson_content"),
        (["authorized_courses", 0, "entry"], "lesson_media"),
        (["authorized_courses", 0, "entry"], "provider"),
        (["authorized_courses", 0, "entry"], "storage_path"),
        (["authorized_courses", 0, "entry"], "raw_storage_url"),
        (["authorized_courses", 0, "entry", "cover"], "media_id"),
        (["authorized_courses", 0, "entry", "cover"], "storage_path"),
        (["authorized_courses", 0, "entry", "cta"], "lesson_id"),
        (["authorized_courses", 0, "entry", "cta"], "progression"),
        (["authorized_courses", 0, "entry", "cta"], "completion"),
        (["authorized_courses", 0, "entry", "cta"], "price"),
        (["authorized_courses", 0, "entry", "cta", "action"], "lesson_id"),
        (["authorized_courses", 0, "entry", "cta", "action"], "media_id"),
        (["authorized_courses", 0, "entry", "cta", "action"], "provider"),
        (["teacher_board"], "comments"),
        (["teacher_board"], "replies"),
        (["teacher_board"], "reactions"),
        (["teacher_board"], "conversation"),
        (["next_gathering"], "scheduled_start_at"),
        (["next_gathering"], "session_id"),
        (["next_gathering"], "provider_room_id"),
        (["next_gathering"], "local_clock_state"),
        (["conversation"], "messages"),
        (["conversation"], "chat"),
        (["conversation"], "moderation"),
        (["course_material"], "media"),
        (["course_material"], "uploads"),
        (["course_material"], "files"),
        (["course_material"], "raw_storage_url"),
        (["course_material"], "provider_url"),
        (["course_material"], "lesson_progression"),
        (["live_state"], "provider_room_id"),
        (["live_state"], "livekit_room_id"),
        (["live_state"], "token"),
        (["live_state"], "stream_url"),
        (["waiting_room"], "provider_room_id"),
        (["waiting_room"], "transport_state"),
        (["waiting_room"], "livekit_participants"),
        (["waiting_room", "participants"], "provider_participant_ids"),
        (["waiting_room", "participants"], "connection_ids"),
        (["waiting_room", "teacher"], "provider_identity"),
        (["recording"], "provider_recording_id"),
        (["recording"], "recording_artifact_id"),
        (["recording"], "replay_id"),
        (["recording"], "storage_url"),
        (["replay"], "recording"),
        (["replay"], "playback_url"),
        (["cta"], "label"),
        (["cta"], "text"),
        (["lifecycle_state"], "provider_state"),
        (["lifecycle_state"], "latest_session_event_sequence"),
    ],
)
def test_forbidden_projection_fields_are_rejected(
    path: list[str | int],
    field: str,
) -> None:
    with pytest.raises(ValidationError):
        schemas.ClassroomEntryView(**_with_extra(path, field, "forbidden"))


def test_live_projection_accepts_provider_free_lifecycle_state() -> None:
    projection = schemas.ClassroomLiveProjection(
        state="live",
        visibility="visible",
        reason_code="live_active",
        gathering_id=SCHEDULE_ID,
        starts_at=datetime(2026, 5, 11, 17, 0, tzinfo=timezone.utc),
        ends_at=datetime(2026, 5, 11, 18, 0, tzinfo=timezone.utc),
    )

    payload = projection.model_dump(mode="json")
    assert payload == {
        "state": "live",
        "visibility": "visible",
        "reason_code": "live_active",
        "gathering_id": SCHEDULE_ID,
        "starts_at": "2026-05-11T17:00:00Z",
        "ends_at": "2026-05-11T18:00:00Z",
        "allowed_actions": [],
    }
    payload_text = str(payload).lower()
    assert "provider" not in payload_text
    assert "livekit" not in payload_text
    assert "token" not in payload_text
    assert "transport" not in payload_text


@pytest.mark.parametrize(
    ("state", "reason_code"),
    [
        ("scheduled", "live_preparing"),
        ("unavailable", "live_scheduled"),
        ("cancelled", "live_ended"),
    ],
)
def test_live_projection_fails_closed_for_incoherent_state(
    state: str,
    reason_code: str,
) -> None:
    with pytest.raises(ValidationError):
        schemas.ClassroomLiveProjection(
            state=state,
            visibility="visible",
            reason_code=reason_code,
            gathering_id=SCHEDULE_ID,
            starts_at=datetime(2026, 5, 11, 17, 0, tzinfo=timezone.utc),
            ends_at=datetime(2026, 5, 11, 18, 0, tzinfo=timezone.utc),
        )


def test_unavailable_live_projection_must_not_expose_lifecycle_payload() -> None:
    with pytest.raises(ValidationError):
        schemas.ClassroomLiveProjection(
            state="unavailable",
            visibility="visible",
            reason_code="live_unavailable",
            gathering_id=SCHEDULE_ID,
            starts_at=datetime(2026, 5, 11, 17, 0, tzinfo=timezone.utc),
            ends_at=datetime(2026, 5, 11, 18, 0, tzinfo=timezone.utc),
        )
