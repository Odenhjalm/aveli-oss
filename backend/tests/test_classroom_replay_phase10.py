from __future__ import annotations

from pathlib import Path

import pytest

from app import schemas
from app.services import classroom_projection_service, classroom_replay_service


pytestmark = pytest.mark.anyio("asyncio")

BACKEND_ROOT = Path(__file__).resolve().parents[1]

CLASSROOM_ID = "11111111-1111-1111-1111-111111111111"
COURSE_GROUP_ID = "99999999-9999-9999-9999-999999999999"
COURSE_ID = "22222222-2222-2222-2222-222222222222"
REPLAY_ID = "33333333-3333-3333-3333-333333333333"
ARTIFACT_ID = "44444444-4444-4444-4444-444444444444"
LEARNER_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
TEACHER_ID = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"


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


def _empty_projection() -> schemas.ClassroomReplayProjection:
    return schemas.ClassroomReplayProjection(
        state="unavailable",
        visibility="visible",
        reason_code="classroom.replay.unavailable",
        items=[],
        pending_count=0,
    )


async def test_legacy_replay_projection_is_backend_owned_empty_state(caplog) -> None:
    caplog.set_level("INFO", logger=classroom_replay_service.logger.name)

    projection = await classroom_replay_service.read_replay_projection(
        CLASSROOM_ID,
        user_id=LEARNER_ID,
    )

    assert projection == _empty_projection()
    events = [
        record.classroom_replay
        for record in caplog.records
        if hasattr(record, "classroom_replay")
    ]
    assert {event["event_type"] for event in events} == {
        "legacy_surface_quarantined"
    }
    assert all(event["provider_truth"] is False for event in events)
    assert all(event["provider_url_exposed"] is False for event in events)
    assert all(event["storage_url_exposed"] is False for event in events)
    assert all(event["frontend_authority"] is False for event in events)


async def test_replay_read_preserves_classroom_access_denial(monkeypatch) -> None:
    async def denied_access(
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
        return _access_evaluation(allowed=False)

    monkeypatch.setattr(
        classroom_projection_service,
        "read_classroom_access",
        denied_access,
    )

    projection = await classroom_replay_service.read_replay_for_subject(
        CLASSROOM_ID,
        user_id=LEARNER_ID,
        subject_role="learner",
    )

    assert projection is None


async def test_teacher_replay_surface_has_no_legacy_controls(monkeypatch) -> None:
    async def teacher_access(classroom_id: str, **kwargs):  # noqa: ANN003
        assert classroom_id == CLASSROOM_ID
        return _access_evaluation(
            role="teacher",
            authority_source="teacher_rights_course_family_ownership",
        )

    monkeypatch.setattr(
        classroom_projection_service,
        "read_classroom_access",
        teacher_access,
    )

    response = await classroom_replay_service.read_teacher_replay_projection(
        CLASSROOM_ID,
        teacher_id=TEACHER_ID,
    )

    assert response.replay.state == "unavailable"
    assert response.replay.reason_code == "classroom.replay.unavailable"
    assert response.replay.items == []


@pytest.mark.parametrize(
    ("operation", "arguments"),
    (
        (
            "publish_replay",
            (
                CLASSROOM_ID,
                schemas.StudioReplayPublishRequest(
                    recording_artifact_id=ARTIFACT_ID,
                    title="Historical legacy Replay",
                    description=None,
                    display_order=0,
                ),
            ),
        ),
        ("hide_replay", (CLASSROOM_ID, REPLAY_ID)),
        ("archive_replay", (CLASSROOM_ID, REPLAY_ID)),
    ),
)
async def test_legacy_replay_service_mutations_are_retired(
    operation: str,
    arguments: tuple[object, ...],
) -> None:
    function = getattr(classroom_replay_service, operation)

    with pytest.raises(
        classroom_replay_service.ReplayRetiredError,
        match="legacy_classroom_replay_surface_retired",
    ):
        await function(*arguments, teacher_id=TEACHER_ID)


async def test_legacy_replay_media_authorization_and_signing_are_retired() -> None:
    with pytest.raises(
        classroom_replay_service.ReplayRetiredError,
        match="legacy_classroom_replay_surface_retired",
    ):
        await classroom_replay_service.authorize_replay_media(
            CLASSROOM_ID,
            REPLAY_ID,
            user_id=LEARNER_ID,
            subject_role="learner",
        )

    with pytest.raises(
        classroom_replay_service.ReplayRetiredError,
        match="legacy_classroom_replay_surface_retired",
    ):
        await classroom_replay_service.sign_replay_media(object())


def test_legacy_replay_service_has_no_persistence_or_delivery_dependency() -> None:
    source = (BACKEND_ROOT / "app/services/classroom_replay_service.py").read_text()

    for forbidden in (
        "repositories",
        "replay_repo",
        "pool.connection",
        "storage_service",
        "httpx",
        "upsert_published_replay",
        "update_replay_publication_state",
        "append_replay_audit_event",
        "get_published_replay_for_playback",
        "playback_object_path",
        "media_asset_id=",
    ):
        assert forbidden not in source
