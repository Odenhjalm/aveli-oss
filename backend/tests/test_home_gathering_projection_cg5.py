from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

import inspect

from app import schemas
from app.repositories import celestial_gathering_timeline as timeline_repo
from app.repositories import home_gathering_projection as projection_repo
from app.services import celestial_gathering_timeline_service as celestial_service
from app.services import home_gathering_projection_service


pytestmark = pytest.mark.anyio("asyncio")

LEARNER_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
GATHERING_ID = "11111111-1111-1111-1111-111111111111"
AUDIENCE_ID = "22222222-2222-2222-2222-222222222222"
RESOLUTION_ID = "33333333-3333-3333-3333-333333333333"
TEACHER_ID = "44444444-4444-4444-4444-444444444444"
CLASSROOM_ID = "55555555-5555-5555-5555-555555555555"
SECOND_CLASSROOM_ID = "66666666-6666-6666-6666-666666666666"
LEARNER_ELIGIBILITY_ID = "77777777-7777-7777-7777-777777777777"


def _now() -> datetime:
    return datetime(2026, 8, 3, 16, 30, tzinfo=timezone.utc)


def _starts_at() -> datetime:
    return datetime(2026, 8, 3, 17, 0, tzinfo=timezone.utc)


def _ends_at() -> datetime:
    return datetime(2026, 8, 3, 18, 0, tzinfo=timezone.utc)


def _projection_row(
    *,
    gathering_id: str = GATHERING_ID,
    eligible_classroom_ids: list[str] | None = None,
    teacher_display_name: str | None = "Elsa Lind",
) -> dict[str, object]:
    classroom_ids = eligible_classroom_ids or [CLASSROOM_ID, SECOND_CLASSROOM_ID]
    return {
        "gathering_id": gathering_id,
        "teacher_subject_id": TEACHER_ID,
        "teacher_display_name": teacher_display_name,
        "title": "Gemensam live-samling",
        "description": "En samling f\u00f6r flera klassrum.",
        "scheduled_start_at": _starts_at(),
        "scheduled_end_at": _ends_at(),
        "lifecycle_status": "scheduled",
        "visibility_status": "visible",
        "audience_definition_id": AUDIENCE_ID,
        "audience_type": "specific_classrooms",
        "resolution_id": RESOLUTION_ID,
        "eligible_classroom_count": len(classroom_ids),
        "eligible_learner_count": 9,
        "resolved_at": _now(),
        "learner_eligibility_id": LEARNER_ELIGIBILITY_ID,
        "learner_reason_code": "specific_classroom_enrollment",
        "learner_source_authority": "backend_audience_resolution_authority",
        "learner_source_snapshot": {"classroom_scope": classroom_ids},
        "eligible_since": _now(),
        "eligible_classroom_ids": classroom_ids,
    }


def _eligible_projection(
    classroom_ids: list[str] | None = None,
) -> SimpleNamespace:
    ids = classroom_ids or [CLASSROOM_ID, SECOND_CLASSROOM_ID]
    return SimpleNamespace(
        eligible_classroom_projection=SimpleNamespace(
            eligible_classrooms=[
                SimpleNamespace(classroom_id=classroom_id)
                for classroom_id in ids
            ],
            eligible_classroom_count=len(ids),
            resolution_eligible_learner_count=9,
        )
    )


async def test_home_gathering_projection_emits_one_projection_for_many_classrooms(
    monkeypatch,
) -> None:
    captured: dict[str, object] = {}
    eligible_calls: list[dict[str, str]] = []

    async def fake_rows(**kwargs):  # noqa: ANN001
        captured.update(kwargs)
        return [_projection_row()]

    async def fake_eligible_projection(gathering_id, *, teacher_id):  # noqa: ANN001
        eligible_calls.append(
            {"gathering_id": str(gathering_id), "teacher_id": str(teacher_id)}
        )
        return _eligible_projection()

    monkeypatch.setattr(
        home_gathering_projection_service.projection_repo,
        "list_home_gathering_projection_rows",
        fake_rows,
    )
    monkeypatch.setattr(
        home_gathering_projection_service.eligible_classroom_projection_service,
        "read_projection",
        fake_eligible_projection,
    )

    items = await home_gathering_projection_service.list_home_gathering_projection(
        subject_id=LEARNER_ID,
        generated_at=_now(),
        window_start_at=_now(),
        window_end_at=_now() + timedelta(days=30),
        limit=12,
    )

    assert captured["subject_id"] == LEARNER_ID
    assert eligible_calls == [
        {"gathering_id": GATHERING_ID, "teacher_id": TEACHER_ID}
    ]
    assert len(items) == 1
    item = items[0]
    assert str(item.gathering_id) == GATHERING_ID
    assert item.title == "Gemensam live-samling"
    assert [str(classroom_id) for classroom_id in item.eligible_classroom_ids] == [
        CLASSROOM_ID,
        SECOND_CLASSROOM_ID,
    ]
    assert item.eligible_classroom_count == 2
    assert item.eligible_learner_count == 9


async def test_home_gathering_projection_fails_closed_on_duplicate_gathering(
    monkeypatch,
) -> None:
    async def duplicate_rows(**kwargs):  # noqa: ANN001
        del kwargs
        return [_projection_row(), _projection_row()]

    async def fake_eligible_projection(gathering_id, *, teacher_id):  # noqa: ANN001
        del gathering_id, teacher_id
        return _eligible_projection()

    monkeypatch.setattr(
        home_gathering_projection_service.projection_repo,
        "list_home_gathering_projection_rows",
        duplicate_rows,
    )
    monkeypatch.setattr(
        home_gathering_projection_service.eligible_classroom_projection_service,
        "read_projection",
        fake_eligible_projection,
    )

    with pytest.raises(
        home_gathering_projection_service.HomeGatheringProjectionConflictError,
        match="home_gathering_projection_duplicate_gathering",
    ):
        await home_gathering_projection_service.list_home_gathering_projection(
            subject_id=LEARNER_ID,
            generated_at=_now(),
            window_start_at=_now(),
            window_end_at=_now() + timedelta(days=30),
            limit=12,
        )


def test_cg5_projection_does_not_resolve_or_own_forbidden_domains() -> None:
    root = Path(__file__).resolve().parents[2]
    service = (
        root / "backend/app/services/home_gathering_projection_service.py"
    ).read_text(encoding="utf-8")
    repository = (
        root / "backend/app/repositories/home_gathering_projection.py"
    ).read_text(encoding="utf-8")

    assert "resolve_audience(" not in service
    assert "audience_resolution_service" not in service
    assert "eligible_classroom_projection_service.read_projection" in service
    assert "HomeEntryCelestialEvent" not in service
    assert "list_home_gathering_events" not in service
    assert "insert " not in repository.lower()
    assert "update " not in repository.lower()
    assert "delete " not in repository.lower()
    assert "app.home" not in repository
    assert "app.gathering_audience_resolution_classrooms" not in repository
    assert "app.classroom_replays" not in repository
    assert "app.classroom_recording" not in repository
    assert "livekit" not in repository.lower()
    assert "frontend/" not in service.lower()


# --- Home points forward, and stops pointing when the lesson is over ---------


def test_home_asks_the_session_whether_the_lesson_is_still_ahead() -> None:
    source = inspect.getsource(projection_repo)

    assert (
        "from .gathering_lifecycle_derivation import has_begun_sql, is_live_now_sql"
        in source
    )
    # Both halves are present: the lesson leaves Home when it is over, and
    # stays while it is running.
    assert 'not {has_begun_sql("gathering")}' in source
    assert 'or {is_live_now_sql("gathering")}' in source
    # And Home owns no copy of either fact.
    assert "started_at" not in source
    assert "lifecycle_status = 'live'" not in source


def test_the_running_lesson_is_still_joinable_from_home() -> None:
    generated_at = _starts_at() + timedelta(minutes=5)
    item = schemas.HomeGatheringProjectionItem(
        gathering_id=GATHERING_ID,
        teacher_subject_id=TEACHER_ID,
        title="Morgoncirkel",
        description=None,
        starts_at=_starts_at(),
        ends_at=_ends_at(),
        audience_definition_id=AUDIENCE_ID,
        lifecycle_status="scheduled",
        visibility_status="visible",
        audience_type="course_families",
        resolution_id=RESOLUTION_ID,
        eligible_classroom_count=1,
        eligible_learner_count=1,
        eligible_classroom_ids=[CLASSROOM_ID],
        learner_eligibility_id=LEARNER_ELIGIBILITY_ID,
        learner_reason_code="learner_eligible",
        learner_source_authority="backend_audience_resolution_authority",
        eligible_since=_now(),
        resolved_at=_now(),
    )

    timeline_items = timeline_repo.list_celestial_gathering_timeline_items(
        [item], generated_at=generated_at
    )
    event = celestial_service.event_for_timeline_item(timeline_items[0])

    assert timeline_items[0].state == "current"
    assert event.style is not None
    assert event.style.token == "constellation.blue"
    assert event.action is not None
    assert event.action.type == "open_live_event"


async def test_home_gathering_projection_carries_the_teacher_display_name(
    monkeypatch,
) -> None:
    async def fake_rows(**kwargs):  # noqa: ANN001
        del kwargs
        return [_projection_row(), _projection_row(
            gathering_id="88888888-8888-8888-8888-888888888888",
            teacher_display_name="   ",
        )]

    async def fake_eligible_projection(gathering_id, *, teacher_id):  # noqa: ANN001
        del gathering_id, teacher_id
        return _eligible_projection()

    monkeypatch.setattr(
        home_gathering_projection_service.projection_repo,
        "list_home_gathering_projection_rows",
        fake_rows,
    )
    monkeypatch.setattr(
        home_gathering_projection_service.eligible_classroom_projection_service,
        "read_projection",
        fake_eligible_projection,
    )

    items = await home_gathering_projection_service.list_home_gathering_projection(
        subject_id=LEARNER_ID,
        generated_at=_now(),
        window_start_at=_now(),
        window_end_at=_now() + timedelta(days=30),
        limit=12,
    )

    assert [item.teacher_display_name for item in items] == ["Elsa Lind", None]


def test_home_gathering_projection_query_reads_the_teacher_profile_name() -> None:
    query_source = inspect.getsource(
        projection_repo.list_home_gathering_projection_rows
    )
    assert "left join app.profiles as teacher_profile" in query_source
    assert "teacher_profile.user_id = gathering.teacher_subject_id" in query_source
    assert "as teacher_display_name" in query_source
