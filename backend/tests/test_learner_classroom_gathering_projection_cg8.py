from __future__ import annotations

from datetime import datetime, timezone
import inspect

import pytest

from app.repositories import learner_classroom_gathering_projection as projection_repo
from app.services import (
    classroom_next_gathering_service,
    classroom_projection_service,
    learner_classroom_gathering_projection_service as projection_service,
)


pytestmark = pytest.mark.anyio("asyncio")

CLASSROOM_ID = "11111111-1111-1111-1111-111111111111"
SECOND_CLASSROOM_ID = "22222222-2222-2222-2222-222222222222"
LEARNER_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
GATHERING_ID = "33333333-3333-3333-3333-333333333333"
RESOLUTION_ID = "44444444-4444-4444-4444-444444444444"
CLASSROOM_ELIGIBILITY_ID = "55555555-5555-5555-5555-555555555555"
LEARNER_ELIGIBILITY_ID = "66666666-6666-6666-6666-666666666666"
COURSE_GROUP_ID = "77777777-7777-7777-7777-777777777777"
COURSE_ID = "88888888-8888-8888-8888-888888888888"
NOW = datetime(2026, 8, 4, 9, 0, tzinfo=timezone.utc)


def _row(
    *,
    gathering_id: str = GATHERING_ID,
    classroom_id: str = CLASSROOM_ID,
    starts_at: datetime | None = None,
    ends_at: datetime | None = None,
    lifecycle_status: str = "scheduled",
    has_begun: bool = False,
    is_live_now: bool = False,
) -> dict[str, object]:
    return {
        "gathering_id": gathering_id,
        "title": "Morgoncirkel",
        "description": "Samma samling i flera klassrum.",
        "scheduled_start_at": starts_at
        or datetime(2026, 8, 4, 10, 0, tzinfo=timezone.utc),
        "scheduled_end_at": ends_at
        or datetime(2026, 8, 4, 11, 0, tzinfo=timezone.utc),
        "lifecycle_status": lifecycle_status,
        "visibility_status": "visible",
        "has_begun": has_begun,
        "is_live_now": is_live_now,
        "classroom_id": classroom_id,
        "classroom_eligibility_id": CLASSROOM_ELIGIBILITY_ID,
        "learner_eligibility_id": LEARNER_ELIGIBILITY_ID,
        "resolution_id": RESOLUTION_ID,
        "resolved_at": NOW,
    }


def _access_evaluation() -> classroom_projection_service.ClassroomAccessEvaluation:
    return classroom_projection_service.ClassroomAccessEvaluation(
        classroom={
            "id": CLASSROOM_ID,
            "course_group_id": COURSE_GROUP_ID,
            "course_id": COURSE_ID,
            "lesson_id": None,
            "lifecycle_status": "active",
        },
        access=classroom_projection_service.schemas.ClassroomAccessDecision(
            allowed=True,
            role="learner",
            reason_code="learner_authorized_course",
            authority_source="course_access",
        ),
        authorized_courses=[],
    )


async def test_projection_renders_canonical_gathering_for_learner_classroom(
    monkeypatch,
) -> None:
    captured: dict[str, object] = {}

    async def fake_rows(**kwargs):  # noqa: ANN003
        captured.update(kwargs)
        return [_row()]

    monkeypatch.setattr(
        projection_service.projection_repo,
        "list_next_learner_classroom_gathering_rows",
        fake_rows,
    )

    projection = await projection_service.read_projection_for_entry_view(
        CLASSROOM_ID,
        learner_subject_id=LEARNER_ID,
        now=NOW,
    )

    assert captured == {
        "classroom_id": CLASSROOM_ID,
        "learner_subject_id": LEARNER_ID,
        "as_of": NOW,
    }
    assert projection.state == "scheduled"
    assert projection.reason_code == "next_gathering_scheduled"
    assert str(projection.gathering_id) == GATHERING_ID
    assert projection.title == "Morgoncirkel"
    assert projection.countdown_seconds == 3600
    payload = projection.model_dump(mode="json")
    assert "audience" not in str(payload).lower()
    assert "eligible" not in str(payload).lower()


async def test_projection_is_empty_without_backend_resolution_output(
    monkeypatch,
) -> None:
    async def fake_rows(**kwargs):  # noqa: ANN003
        return []

    monkeypatch.setattr(
        projection_service.projection_repo,
        "list_next_learner_classroom_gathering_rows",
        fake_rows,
    )

    projection = await projection_service.read_projection_for_entry_view(
        CLASSROOM_ID,
        learner_subject_id=LEARNER_ID,
        now=NOW,
    )

    assert projection.model_dump(mode="json") == {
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


async def test_projection_fails_closed_on_duplicate_gathering_rows(
    monkeypatch,
) -> None:
    async def duplicate_rows(**kwargs):  # noqa: ANN003
        return [_row(), _row()]

    monkeypatch.setattr(
        projection_service.projection_repo,
        "list_next_learner_classroom_gathering_rows",
        duplicate_rows,
    )

    with pytest.raises(
        projection_service.LearnerClassroomGatheringProjectionConflictError,
        match="duplicate_gathering",
    ):
        await projection_service.read_projection_for_entry_view(
            CLASSROOM_ID,
            learner_subject_id=LEARNER_ID,
            now=NOW,
        )


async def test_same_gathering_can_surface_in_multiple_classrooms(
    monkeypatch,
) -> None:
    async def fake_rows(**kwargs):  # noqa: ANN003
        return [_row(classroom_id=kwargs["classroom_id"])]

    monkeypatch.setattr(
        projection_service.projection_repo,
        "list_next_learner_classroom_gathering_rows",
        fake_rows,
    )

    first = await projection_service.read_projection_for_entry_view(
        CLASSROOM_ID,
        learner_subject_id=LEARNER_ID,
        now=NOW,
    )
    second = await projection_service.read_projection_for_entry_view(
        SECOND_CLASSROOM_ID,
        learner_subject_id=LEARNER_ID,
        now=NOW,
    )

    assert str(first.gathering_id) == GATHERING_ID
    assert str(second.gathering_id) == GATHERING_ID


async def test_learner_next_gathering_route_path_consumes_cg8_projection(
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
        return _access_evaluation()

    async def fake_projection(
        classroom_id: str,
        *,
        learner_subject_id: str,
        now: datetime | None = None,
    ):
        calls.append((classroom_id, learner_subject_id))
        return classroom_projection_service.schemas.ClassroomNextGatheringProjection(
            state="scheduled",
            visibility="visible",
            reason_code="next_gathering_scheduled",
            gathering_id=GATHERING_ID,
            starts_at=datetime(2026, 8, 4, 10, 0, tzinfo=timezone.utc),
            ends_at=datetime(2026, 8, 4, 11, 0, tzinfo=timezone.utc),
            countdown_seconds=3600,
        )

    async def forbidden_legacy_projection(*args, **kwargs):  # noqa: ANN002, ANN003
        raise AssertionError("learner path must not read legacy Classroom schedule")

    monkeypatch.setattr(
        classroom_projection_service,
        "read_classroom_access",
        fake_access,
    )
    monkeypatch.setattr(
        projection_service,
        "read_projection_for_entry_view",
        fake_projection,
    )
    monkeypatch.setattr(
        classroom_next_gathering_service,
        "read_next_gathering_projection",
        forbidden_legacy_projection,
    )

    projection = await classroom_next_gathering_service.read_next_gathering_for_subject(
        CLASSROOM_ID,
        user_id=LEARNER_ID,
        subject_role="learner",
    )

    assert calls == [(CLASSROOM_ID, LEARNER_ID)]
    assert str(projection.gathering_id) == GATHERING_ID


def test_repository_consumes_resolution_output_without_classroom_schedule() -> None:
    source = inspect.getsource(projection_repo)

    assert "app.gathering_audience_resolution_classrooms" in source
    assert "app.gathering_audience_resolution_learners" in source
    assert "resolution.resolution_status = 'current'" in source
    assert "classroom_eligibility.classroom_id = %s::uuid" in source
    assert "learner_eligibility.learner_subject_id = %s::uuid" in source
    assert "app.classroom_schedules" not in source


def test_service_does_not_resolve_audience_or_expose_provider() -> None:
    source = inspect.getsource(projection_service)

    assert "audience_resolution_service" not in source
    assert "resolve_audience" not in source
    assert "classrooms_repo.get_next_gathering_schedule" not in source
    assert "livekit" not in source.lower()
    assert "provider" not in source.replace('"provider_authority": False', "").lower()




async def _projection_for(rows, monkeypatch, *, now=None):
    async def fake_rows(**kwargs):  # noqa: ANN003
        return list(rows)

    monkeypatch.setattr(
        projection_service.projection_repo,
        "list_next_learner_classroom_gathering_rows",
        fake_rows,
    )
    return await projection_service.read_projection_for_entry_view(
        CLASSROOM_ID,
        learner_subject_id=LEARNER_ID,
        now=now or NOW,
    )


async def test_a_held_lesson_reads_as_held_after_its_window_closed(
    monkeypatch,
) -> None:
    after_the_window = datetime(2026, 8, 4, 12, 0, tzinfo=timezone.utc)

    projection = await _projection_for(
        [_row(has_begun=True)], monkeypatch, now=after_the_window
    )

    assert projection.state == "held"
    assert projection.reason_code == "next_gathering_held"
    assert str(projection.gathering_id) == GATHERING_ID
    assert projection.countdown_seconds is None


async def test_a_lesson_held_before_its_scheduled_window_is_not_upcoming(
    monkeypatch,
) -> None:
    before_the_window = datetime(2026, 8, 4, 9, 0, tzinfo=timezone.utc)

    projection = await _projection_for(
        [_row(has_begun=True)], monkeypatch, now=before_the_window
    )

    assert projection.state == "held"
    assert projection.reason_code == "next_gathering_held"


async def test_an_unheld_lesson_is_still_scheduled(monkeypatch) -> None:
    """The derivation must not swallow the ordinary case."""
    projection = await _projection_for([_row(has_begun=False)], monkeypatch)

    assert projection.state == "scheduled"
    assert projection.reason_code == "next_gathering_scheduled"


async def test_something_ahead_beats_something_behind(monkeypatch) -> None:
    """Precedence: an upcoming gathering wins over a held one.

    The repository orders unbegun rows first, so the service sees them first.
    This pins the consequence rather than the ordering clause: with both in
    hand, the card looks forward.
    """
    upcoming = _row(
        gathering_id="22222222-2222-2222-2222-222222222222",
        has_begun=False,
    )
    held = _row(
        gathering_id="33333333-3333-3333-3333-333333333333",
        has_begun=True,
        starts_at=datetime(2026, 8, 1, 10, 0, tzinfo=timezone.utc),
        ends_at=datetime(2026, 8, 1, 11, 0, tzinfo=timezone.utc),
    )

    projection = await _projection_for([upcoming, held], monkeypatch)

    assert projection.state == "scheduled"
    assert str(projection.gathering_id) == (
        "22222222-2222-2222-2222-222222222222"
    )


async def test_a_running_lesson_defers_to_the_classroom_page(
    monkeypatch,
) -> None:
    """While the lesson is actually running the classroom page owns the view.

    The card steps aside and reads `unavailable` /
    `next_gathering_live_transition_deferred`, unchanged.
    """
    mid_window = datetime(2026, 8, 4, 10, 30, tzinfo=timezone.utc)

    projection = await _projection_for(
        [_row(has_begun=True, is_live_now=True)], monkeypatch, now=mid_window
    )

    assert projection.state == "unavailable"
    assert projection.reason_code == "next_gathering_live_transition_deferred"


async def test_the_card_says_held_the_moment_the_teacher_ends(
    monkeypatch,
) -> None:
    mid_window = datetime(2026, 8, 4, 10, 30, tzinfo=timezone.utc)

    projection = await _projection_for(
        [_row(has_begun=True, is_live_now=False)], monkeypatch, now=mid_window
    )

    assert projection.state == "held"
    assert projection.reason_code == "next_gathering_held"


async def test_cancelled_is_unchanged_even_when_the_lesson_had_begun(
    monkeypatch,
) -> None:
    projection = await _projection_for(
        [_row(lifecycle_status="cancelled", has_begun=True)], monkeypatch
    )

    assert projection.state == "cancelled"
    assert projection.reason_code == "next_gathering_cancelled"


def test_the_derivation_has_one_definition_and_the_card_imports_it() -> None:
    repo_source = inspect.getsource(projection_repo)

    assert "from .gathering_lifecycle_derivation import has_begun_sql" in (
        repo_source
    )
    assert "started_at" not in repo_source
