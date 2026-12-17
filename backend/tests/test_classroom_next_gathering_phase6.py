from __future__ import annotations

from datetime import datetime, timezone
import inspect

import pytest

from app import schemas
from app.services import classroom_next_gathering_service, classroom_projection_service


pytestmark = pytest.mark.anyio("asyncio")

CLASSROOM_ID = "11111111-1111-1111-1111-111111111111"
COURSE_GROUP_ID = "99999999-9999-9999-9999-999999999999"
COURSE_ID = "22222222-2222-2222-2222-222222222222"
SCHEDULE_ID = "44444444-4444-4444-4444-444444444444"
SESSION_ID = "55555555-5555-5555-5555-555555555555"
USER_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
NOW = datetime(2026, 5, 11, 16, 0, tzinfo=timezone.utc)


def _schedule_row(
    *,
    schedule_id: str = SCHEDULE_ID,
    status: str = "scheduled",
    starts_at: datetime | None = None,
    ends_at: datetime | None = None,
) -> dict[str, object]:
    return {
        "id": schedule_id,
        "classroom_id": CLASSROOM_ID,
        "schedule_status": status,
        "scheduled_start_at": starts_at
        or datetime(2026, 5, 11, 17, 0, tzinfo=timezone.utc),
        "scheduled_end_at": ends_at
        or datetime(2026, 5, 11, 18, 0, tzinfo=timezone.utc),
    }


def _session_row(
    *,
    lifecycle_status: str = "scheduled",
) -> dict[str, object]:
    return {
        "id": SESSION_ID,
        "classroom_id": CLASSROOM_ID,
        "schedule_id": SCHEDULE_ID,
        "lifecycle_status": lifecycle_status,
        "started_at": None,
        "ended_at": None,
        "cancelled_at": None,
    }


def _access_evaluation(
    *,
    allowed: bool = True,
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
            role="learner" if allowed else None,
            reason_code=(
                "learner_authorized_course" if allowed else "course_access_denied"
            ),
            authority_source="course_access",
        ),
        authorized_courses=[],
    )


async def test_next_gathering_empty_state_is_deterministic(
    monkeypatch,
    caplog,
) -> None:
    async def fake_get_next_gathering_schedule(*, classroom_id: str, as_of):
        assert classroom_id == CLASSROOM_ID
        assert as_of == NOW
        return None

    async def forbidden_session_evidence(**kwargs):  # noqa: ANN003
        raise AssertionError("session evidence must not load without a schedule")

    monkeypatch.setattr(
        classroom_next_gathering_service.classrooms_repo,
        "get_next_gathering_schedule",
        fake_get_next_gathering_schedule,
    )
    monkeypatch.setattr(
        classroom_next_gathering_service.classrooms_repo,
        "list_session_evidence_for_schedule",
        forbidden_session_evidence,
    )
    caplog.set_level("INFO", logger=classroom_next_gathering_service.logger.name)

    projection = await classroom_next_gathering_service.read_next_gathering_projection(
        CLASSROOM_ID,
        now=NOW,
    )

    assert projection == schemas.ClassroomNextGatheringProjection(
        state="empty",
        visibility="visible",
        reason_code="next_gathering_empty",
    )
    events = [
        record.classroom_next_gathering
        for record in caplog.records
        if hasattr(record, "classroom_next_gathering")
    ]
    assert {
        "next_gathering_evaluated",
        "authority_source_selected",
        "legacy_session_evidence_used",
        "gathering_unavailable",
        "projection_completed",
    }.issubset({event["event_type"] for event in events})
    assert all(event["session_identity_authority"] is False for event in events)
    assert all(event["provider_authority"] is False for event in events)
    assert all(event["frontend_authority"] is False for event in events)


async def test_next_gathering_scheduled_projection_uses_schedule_identity(
    monkeypatch,
) -> None:
    async def fake_get_next_gathering_schedule(*, classroom_id: str, as_of):
        return _schedule_row()

    async def fake_list_session_evidence_for_schedule(
        *,
        classroom_id: str,
        schedule_id: str,
    ):
        assert (classroom_id, schedule_id) == (CLASSROOM_ID, SCHEDULE_ID)
        return [_session_row(lifecycle_status="live")]

    monkeypatch.setattr(
        classroom_next_gathering_service.classrooms_repo,
        "get_next_gathering_schedule",
        fake_get_next_gathering_schedule,
    )
    monkeypatch.setattr(
        classroom_next_gathering_service.classrooms_repo,
        "list_session_evidence_for_schedule",
        fake_list_session_evidence_for_schedule,
    )

    projection = await classroom_next_gathering_service.read_next_gathering_projection(
        CLASSROOM_ID,
        now=NOW,
    )

    assert projection.state == "scheduled"
    assert projection.reason_code == "next_gathering_scheduled"
    assert str(projection.gathering_id) == SCHEDULE_ID
    assert projection.countdown_seconds == 3600
    assert not hasattr(projection, "session_id")


async def test_next_gathering_cancelled_state_derives_from_schedule(
    monkeypatch,
    caplog,
) -> None:
    async def fake_get_next_gathering_schedule(*, classroom_id: str, as_of):
        return _schedule_row(status="cancelled")

    async def fake_list_session_evidence_for_schedule(**kwargs):  # noqa: ANN003
        return [_session_row(lifecycle_status="scheduled")]

    monkeypatch.setattr(
        classroom_next_gathering_service.classrooms_repo,
        "get_next_gathering_schedule",
        fake_get_next_gathering_schedule,
    )
    monkeypatch.setattr(
        classroom_next_gathering_service.classrooms_repo,
        "list_session_evidence_for_schedule",
        fake_list_session_evidence_for_schedule,
    )
    caplog.set_level("INFO", logger=classroom_next_gathering_service.logger.name)

    projection = await classroom_next_gathering_service.read_next_gathering_projection(
        CLASSROOM_ID,
        now=NOW,
    )

    assert projection.state == "cancelled"
    assert projection.reason_code == "next_gathering_cancelled"
    assert projection.countdown_seconds is None
    assert any(
        record.classroom_next_gathering["event_type"] == "gathering_cancelled"
        for record in caplog.records
        if hasattr(record, "classroom_next_gathering")
    )


async def test_next_gathering_unavailable_during_live_transition_without_live_runtime(
    monkeypatch,
) -> None:
    async def fake_get_next_gathering_schedule(*, classroom_id: str, as_of):
        return _schedule_row(
            starts_at=datetime(2026, 5, 11, 15, 30, tzinfo=timezone.utc),
            ends_at=datetime(2026, 5, 11, 16, 30, tzinfo=timezone.utc),
        )

    async def fake_list_session_evidence_for_schedule(**kwargs):  # noqa: ANN003
        return [_session_row(lifecycle_status="live")]

    monkeypatch.setattr(
        classroom_next_gathering_service.classrooms_repo,
        "get_next_gathering_schedule",
        fake_get_next_gathering_schedule,
    )
    monkeypatch.setattr(
        classroom_next_gathering_service.classrooms_repo,
        "list_session_evidence_for_schedule",
        fake_list_session_evidence_for_schedule,
    )

    projection = await classroom_next_gathering_service.read_next_gathering_projection(
        CLASSROOM_ID,
        now=NOW,
    )

    assert projection.state == "unavailable"
    assert projection.reason_code == "next_gathering_live_transition_deferred"
    assert projection.countdown_seconds is None


async def test_next_gathering_read_requires_classroom_access(monkeypatch) -> None:
    async def fake_read_classroom_access(
        classroom_id: str,
        *,
        user_id: str,
        subject_role: str | None,
        app_entry_allowed: bool,
    ):
        assert (classroom_id, user_id, subject_role, app_entry_allowed) == (
            CLASSROOM_ID,
            USER_ID,
            "learner",
            True,
        )
        return _access_evaluation(allowed=False)

    async def forbidden_projection(*args, **kwargs):  # noqa: ANN002, ANN003
        raise AssertionError("Next Gathering must not load when access is denied")

    monkeypatch.setattr(
        classroom_projection_service,
        "read_classroom_access",
        fake_read_classroom_access,
    )
    monkeypatch.setattr(
        classroom_next_gathering_service,
        "read_next_gathering_projection",
        forbidden_projection,
    )

    projection = await classroom_next_gathering_service.read_next_gathering_for_subject(
        CLASSROOM_ID,
        user_id=USER_ID,
        subject_role="learner",
    )

    assert projection is None


def test_next_gathering_service_does_not_make_sessions_canonical() -> None:
    source = inspect.getsource(classroom_next_gathering_service)
    source = source.replace('"session_identity_authority": False', "")
    source = source.replace('"provider_authority": False', "")

    assert "get_next_gathering_schedule" in source
    assert "list_session_evidence_for_schedule" in source
    assert "session_id" not in source
    assert "provider" not in source.lower()
    assert "livekit" not in source.lower()
    assert "notification" not in source.lower()
    assert "conversation" not in source.lower()
