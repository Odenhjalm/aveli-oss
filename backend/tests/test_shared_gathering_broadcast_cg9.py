from __future__ import annotations

from datetime import datetime, timezone
import inspect

import pytest

from app import schemas
from app.repositories import shared_gathering_broadcast as broadcast_repo
from app.services import (
    classroom_live_projection_service,
    classroom_projection_service,
    shared_gathering_broadcast_service as broadcast_service,
)


pytestmark = pytest.mark.anyio("asyncio")

CLASSROOM_ID = "11111111-1111-1111-1111-111111111111"
SECOND_CLASSROOM_ID = "22222222-2222-2222-2222-222222222222"
SOURCE_CLASSROOM_ID = "99999999-9999-9999-9999-999999999999"
LEARNER_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
GATHERING_ID = "33333333-3333-3333-3333-333333333333"
RESOLUTION_ID = "44444444-4444-4444-4444-444444444444"
CLASSROOM_ELIGIBILITY_ID = "55555555-5555-5555-5555-555555555555"
LEARNER_ELIGIBILITY_ID = "66666666-6666-6666-6666-666666666666"
COURSE_GROUP_ID = "77777777-7777-7777-7777-777777777777"
COURSE_ID = "88888888-8888-8888-8888-888888888888"
NOW = datetime(2026, 8, 4, 9, 30, tzinfo=timezone.utc)


def _row(
    *,
    classroom_id: str = CLASSROOM_ID,
    gathering_id: str = GATHERING_ID,
    session_lifecycle_status: str | None = "live",
    starts_at: datetime | None = None,
    ends_at: datetime | None = None,
) -> dict[str, object]:
    return {
        "broadcast_id": gathering_id,
        "gathering_id": gathering_id,
        "classroom_id": classroom_id,
        "source_classroom_id": SOURCE_CLASSROOM_ID,
        "scheduled_start_at": starts_at
        or datetime(2026, 8, 4, 9, 0, tzinfo=timezone.utc),
        "scheduled_end_at": ends_at
        or datetime(2026, 8, 4, 10, 0, tzinfo=timezone.utc),
        "gathering_lifecycle_status": "scheduled",
        "gathering_visibility_status": "visible",
        "schedule_status": "scheduled",
        "session_lifecycle_status": session_lifecycle_status,
        "resolution_id": RESOLUTION_ID,
        "classroom_eligibility_id": CLASSROOM_ELIGIBILITY_ID,
        "learner_eligibility_id": LEARNER_ELIGIBILITY_ID,
        "resolved_at": NOW,
    }


def _access_evaluation(
    *,
    role: str = "learner",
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
            allowed=True,
            role=role,
            reason_code="learner_authorized_course"
            if role == "learner"
            else "teacher_classroom_owner",
            authority_source="course_access" if role == "learner" else "teacher_owner",
        ),
        authorized_courses=[],
    )


async def test_learner_shared_broadcast_is_one_gathering_across_classrooms(
    monkeypatch,
) -> None:
    captured: list[tuple[str, str]] = []

    async def fake_rows(**kwargs):  # noqa: ANN003
        captured.append((kwargs["classroom_id"], kwargs["learner_subject_id"]))
        return [_row(classroom_id=kwargs["classroom_id"])]

    monkeypatch.setattr(
        broadcast_service.broadcast_repo,
        "list_learner_shared_broadcast_basis",
        fake_rows,
    )

    first = await broadcast_service.read_learner_projection_for_classroom(
        CLASSROOM_ID,
        learner_subject_id=LEARNER_ID,
        now=NOW,
    )
    second = await broadcast_service.read_learner_projection_for_classroom(
        SECOND_CLASSROOM_ID,
        learner_subject_id=LEARNER_ID,
        now=NOW,
    )

    assert captured == [
        (CLASSROOM_ID, LEARNER_ID),
        (SECOND_CLASSROOM_ID, LEARNER_ID),
    ]
    assert first.state == "live"
    assert second.state == "live"
    assert str(first.gathering_id) == GATHERING_ID
    assert str(second.gathering_id) == GATHERING_ID


async def test_shared_broadcast_fails_closed_on_duplicate_broadcast_rows(
    monkeypatch,
) -> None:
    async def duplicate_rows(**kwargs):  # noqa: ANN003
        return [_row(), _row()]

    monkeypatch.setattr(
        broadcast_service.broadcast_repo,
        "list_learner_shared_broadcast_basis",
        duplicate_rows,
    )

    with pytest.raises(
        broadcast_service.SharedGatheringBroadcastProjectionConflictError,
        match="duplicate",
    ):
        await broadcast_service.read_learner_projection_for_classroom(
            CLASSROOM_ID,
            learner_subject_id=LEARNER_ID,
            now=NOW,
        )


async def test_learner_live_state_route_consumes_shared_broadcast_projection(
    monkeypatch,
) -> None:
    calls: list[tuple[str, str]] = []

    async def fake_access(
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
        return _access_evaluation(role="learner")

    async def fake_shared_projection(
        classroom_id: str,
        *,
        learner_subject_id: str,
        now: datetime | None = None,
    ):
        calls.append((classroom_id, learner_subject_id))
        return schemas.ClassroomLiveProjection(
            state="live",
            visibility="visible",
            reason_code="live_active",
            gathering_id=GATHERING_ID,
            starts_at=datetime(2026, 8, 4, 9, 0, tzinfo=timezone.utc),
            ends_at=datetime(2026, 8, 4, 10, 0, tzinfo=timezone.utc),
        )

    monkeypatch.setattr(
        classroom_projection_service,
        "read_classroom_access",
        fake_access,
    )
    monkeypatch.setattr(
        classroom_live_projection_service.shared_gathering_broadcast_service,
        "read_learner_projection_for_classroom",
        fake_shared_projection,
    )

    projection = await classroom_live_projection_service.read_live_state_for_subject(
        CLASSROOM_ID,
        user_id=LEARNER_ID,
        subject_role="learner",
    )

    assert calls == [(CLASSROOM_ID, LEARNER_ID)]
    assert projection is not None
    assert projection.state == "live"
    assert str(projection.gathering_id) == GATHERING_ID


async def test_teacher_live_state_prefers_shared_broadcast_and_keeps_actions(
    monkeypatch,
) -> None:
    async def fake_shared_teacher_projection(
        classroom_id: str,
        *,
        now: datetime | None = None,
    ):
        assert classroom_id == CLASSROOM_ID
        return schemas.ClassroomLiveProjection(
            state="scheduled",
            visibility="visible",
            reason_code="live_scheduled",
            gathering_id=GATHERING_ID,
            starts_at=datetime(2026, 8, 4, 10, 0, tzinfo=timezone.utc),
            ends_at=datetime(2026, 8, 4, 11, 0, tzinfo=timezone.utc),
        )

    monkeypatch.setattr(
        classroom_live_projection_service.shared_gathering_broadcast_service,
        "read_teacher_projection_for_classroom",
        fake_shared_teacher_projection,
    )

    projection = (
        await classroom_live_projection_service.read_live_state_summary_for_entry_view(
            classroom_id=CLASSROOM_ID,
            user_id=LEARNER_ID,
            subject_role="teacher",
        )
    )

    assert projection.state == "scheduled"
    assert str(projection.gathering_id) == GATHERING_ID
    assert projection.allowed_actions == ["start_live", "abort_live"]


def test_repository_reads_broadcast_by_gathering_not_eligible_classroom_session() -> None:
    source = inspect.getsource(broadcast_repo)

    assert "app.gathering_audience_resolution_classrooms" in source
    assert "app.gathering_audience_resolution_learners" in source
    assert "resolution.resolution_status = 'current'" in source
    assert "selected_session.schedule_id = gathering.id" in source
    assert "classroom_eligibility.classroom_id = %s::uuid" in source
    assert "classroom_eligibility.classroom_id = schedule_row.classroom_id" not in source
    assert "provider" not in source.lower()


def test_service_keeps_shared_broadcast_projection_only() -> None:
    source = inspect.getsource(broadcast_service)
    audit_stripped = source
    for marker in (
        '"eligible_classroom_projection_consumer": True',
        '"audience_resolution_mutation": False',
        '"gathering_mutation": False',
        '"classroom_identity_authority": False',
        '"replay_authority": False',
        '"recording_authority": False',
        '"notification_authority": False',
        '"provider_authority": False',
        '"frontend_authority": False',
    ):
        audit_stripped = audit_stripped.replace(marker, "")

    assert "audience_resolution_service" not in source
    assert "resolve_audience" not in source
    assert "home" not in audit_stripped.lower()
    assert "replay" not in audit_stripped.lower()
    assert "recording" not in audit_stripped.lower()
    assert "provider" not in audit_stripped.lower()


def test_the_fallback_ordering_is_gone_rather_than_merely_unreached() -> None:

    import inspect
    from pathlib import Path

    source = inspect.getsource(classroom_live_projection_service)
    assert "get_live_projection_basis" not in source
    assert "live_projection_repo" not in source
    # Measured over code rather than prose: the retirement is explained in a
    # comment, and a comment that names what it retired is the point.
    code = "\n".join(
        line for line in source.splitlines() if not line.lstrip().startswith("#")
    )
    assert "classroom_lifecycle" not in code, (
        "`classroom_lifecycle` is retired as an authority source"
    )
    assert not Path(
        "backend/app/repositories/classroom_live_projection.py"
    ).exists(), "the retired ordering's repository is removed, not orphaned"
