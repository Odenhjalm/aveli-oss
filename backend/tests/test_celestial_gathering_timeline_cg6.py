from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app import schemas
from app.services import celestial_gathering_timeline_service
from app.services import home_entry_view_service
from app.services import intro_exploration_recommendation_service


pytestmark = pytest.mark.anyio("asyncio")

LEARNER_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
GATHERING_ID = "11111111-1111-1111-1111-111111111111"
SECOND_GATHERING_ID = "12121212-1212-1212-1212-121212121212"
AUDIENCE_ID = "22222222-2222-2222-2222-222222222222"
RESOLUTION_ID = "33333333-3333-3333-3333-333333333333"
TEACHER_ID = "44444444-4444-4444-4444-444444444444"
CLASSROOM_ID = "55555555-5555-5555-5555-555555555555"
SECOND_CLASSROOM_ID = "66666666-6666-6666-6666-666666666666"
LEARNER_ELIGIBILITY_ID = "77777777-7777-7777-7777-777777777777"


def _now() -> datetime:
    return datetime(2026, 8, 3, 16, 30, tzinfo=timezone.utc)


def _starts_at(offset_minutes: int = 30) -> datetime:
    return _now() + timedelta(minutes=offset_minutes)


def _ends_at(offset_minutes: int = 90) -> datetime:
    return _now() + timedelta(minutes=offset_minutes)


def _home_projection_item(
    *,
    gathering_id: str = GATHERING_ID,
    starts_at: datetime | None = None,
    ends_at: datetime | None = None,
    teacher_display_name: str | None = "Elsa Lind",
) -> schemas.HomeGatheringProjectionItem:
    classroom_ids = [CLASSROOM_ID, SECOND_CLASSROOM_ID]
    return schemas.HomeGatheringProjectionItem(
        gathering_id=gathering_id,
        teacher_subject_id=TEACHER_ID,
        teacher_display_name=teacher_display_name,
        audience_definition_id=AUDIENCE_ID,
        resolution_id=RESOLUTION_ID,
        title="Gemensam live-samling",
        description="En samling for flera klassrum.",
        starts_at=starts_at or _starts_at(),
        ends_at=ends_at or _ends_at(),
        lifecycle_status="scheduled",
        visibility_status="visible",
        audience_type="specific_classrooms",
        eligible_classroom_count=len(classroom_ids),
        eligible_learner_count=9,
        eligible_classroom_ids=classroom_ids,
        learner_eligibility_id=LEARNER_ELIGIBILITY_ID,
        learner_reason_code="specific_classroom_enrollment",
        learner_source_authority="backend_audience_resolution_authority",
        learner_source_snapshot={"classroom_scope": classroom_ids},
        eligible_since=_now(),
        resolved_at=_now(),
    )


async def test_celestial_gathering_timeline_emits_one_blue_event_for_many_classrooms(
    monkeypatch,
) -> None:
    captured: dict[str, object] = {}

    async def fake_home_projection(**kwargs):  # noqa: ANN001
        captured.update(kwargs)
        return [_home_projection_item()]

    monkeypatch.setattr(
        celestial_gathering_timeline_service.home_gathering_projection_service,
        "list_home_gathering_projection",
        fake_home_projection,
    )

    events = await celestial_gathering_timeline_service.list_celestial_gathering_events(
        subject_id=LEARNER_ID,
        generated_at=_now(),
        window_start_at=_now(),
        window_end_at=_now() + timedelta(days=30),
        limit=12,
    )

    assert captured["subject_id"] == LEARNER_ID
    assert len(events) == 1
    event = events[0]
    assert event.event_id == f"celestial_gathering:{GATHERING_ID}"
    assert event.category == "live_event"
    assert event.kind == "live_session"
    assert event.source_authority == "backend_gathering_authority"
    assert event.source_id == GATHERING_ID
    assert event.title == "Gemensam live-samling"
    assert event.state == "upcoming"
    assert event.style is not None
    assert event.style.token == "constellation.blue"
    assert event.style.semantic_color == "blue"
    assert event.countdown is not None
    assert event.countdown.mode == "until_occurs"
    assert event.action is not None
    assert event.action.type == "open_live_event"
    assert event.action.enabled is False
    assert event.action.target["gathering_id"] == GATHERING_ID
    assert event.action.target["join_presence_id"] == (f"join_presence:{GATHERING_ID}")
    assert "classroom_id" not in event.action.target
    payload = event.payload["cross_classroom_gathering"]
    assert payload["join_presence_id"] == f"join_presence:{GATHERING_ID}"
    assert payload["eligible_classroom_ids"] == [
        CLASSROOM_ID,
        SECOND_CLASSROOM_ID,
    ]
    assert payload["home_gathering_projection_consumed"] is True
    assert payload["celestial_timeline_projection_only"] is True
    assert payload["classroom_identity_authority"] is False
    assert payload["replay_authority"] is False
    assert payload["recording_authority"] is False
    assert payload["provider_authority"] is False
    assert payload["teacher_display_name"] == "Elsa Lind"


async def test_celestial_gathering_payload_omits_a_missing_teacher_name(
    monkeypatch,
) -> None:
    async def fake_home_projection(**kwargs):  # noqa: ANN001
        del kwargs
        return [_home_projection_item(teacher_display_name=None)]

    monkeypatch.setattr(
        celestial_gathering_timeline_service.home_gathering_projection_service,
        "list_home_gathering_projection",
        fake_home_projection,
    )

    events = await celestial_gathering_timeline_service.list_celestial_gathering_events(
        subject_id=LEARNER_ID,
        generated_at=_now(),
        window_start_at=_now(),
        window_end_at=_now() + timedelta(days=30),
        limit=12,
    )

    payload = events[0].payload["cross_classroom_gathering"]
    assert "teacher_display_name" not in payload


async def test_completed_gathering_has_no_join_presence_identity(
    monkeypatch,
) -> None:
    async def fake_home_projection(**kwargs):  # noqa: ANN001
        del kwargs
        return [
            _home_projection_item(
                starts_at=_now() - timedelta(hours=2),
                ends_at=_now() - timedelta(hours=1),
            )
        ]

    monkeypatch.setattr(
        celestial_gathering_timeline_service.home_gathering_projection_service,
        "list_home_gathering_projection",
        fake_home_projection,
    )

    events = await celestial_gathering_timeline_service.list_celestial_gathering_events(
        subject_id=LEARNER_ID,
        generated_at=_now(),
        window_start_at=_now() - timedelta(days=1),
        window_end_at=_now() + timedelta(days=30),
        limit=12,
    )

    assert len(events) == 1
    event = events[0]
    assert event.state == "past"
    assert event.style is not None
    assert event.style.token == "constellation.turquoise_reserved"
    assert event.style.semantic_color == "turquoise_reserved"
    assert event.action is not None
    assert "join_presence_id" not in event.action.target
    assert "join_presence_id" not in event.payload["cross_classroom_gathering"]


async def test_celestial_gathering_timeline_fails_closed_on_duplicate_gathering(
    monkeypatch,
) -> None:
    async def duplicate_home_projection(**kwargs):  # noqa: ANN001
        del kwargs
        return [_home_projection_item(), _home_projection_item()]

    monkeypatch.setattr(
        celestial_gathering_timeline_service.home_gathering_projection_service,
        "list_home_gathering_projection",
        duplicate_home_projection,
    )

    with pytest.raises(
        celestial_gathering_timeline_service.CelestialGatheringTimelineConflictError,
        match="celestial_gathering_timeline_duplicate_gathering",
    ):
        await celestial_gathering_timeline_service.list_celestial_gathering_events(
            subject_id=LEARNER_ID,
            generated_at=_now(),
            window_start_at=_now(),
            window_end_at=_now() + timedelta(days=30),
            limit=12,
        )


async def test_celestial_gathering_timeline_orders_by_gathering_time(
    monkeypatch,
) -> None:
    async def unordered_home_projection(**kwargs):  # noqa: ANN001
        del kwargs
        return [
            _home_projection_item(
                gathering_id=SECOND_GATHERING_ID,
                starts_at=_starts_at(90),
                ends_at=_ends_at(150),
            ),
            _home_projection_item(
                gathering_id=GATHERING_ID,
                starts_at=_starts_at(30),
                ends_at=_ends_at(90),
            ),
        ]

    monkeypatch.setattr(
        celestial_gathering_timeline_service.home_gathering_projection_service,
        "list_home_gathering_projection",
        unordered_home_projection,
    )

    events = await celestial_gathering_timeline_service.list_celestial_gathering_events(
        subject_id=LEARNER_ID,
        generated_at=_now(),
        window_start_at=_now(),
        window_end_at=_now() + timedelta(days=30),
        limit=12,
    )

    assert [event.source_id for event in events] == [
        GATHERING_ID,
        SECOND_GATHERING_ID,
    ]


async def test_home_timeline_consumes_celestial_gathering_timeline_once(
    monkeypatch,
) -> None:
    calls: list[dict[str, object]] = []
    gathering_event = celestial_gathering_timeline_service.event_for_timeline_item(
        celestial_gathering_timeline_service.timeline_repo.list_celestial_gathering_timeline_items(
            [_home_projection_item()],
            generated_at=_now(),
        )[0]
    )

    async def no_next_lesson_events(**kwargs):  # noqa: ANN001
        del kwargs
        return []

    async def no_intro_explore(**kwargs):  # noqa: ANN001
        del kwargs
        return intro_exploration_recommendation_service.IntroExploreRecommendationProjection(
            event=None,
            suppress_intro_selection_available=False,
        )

    async def no_intro_selection(*args, **kwargs):  # noqa: ANN001
        del args, kwargs
        return None

    async def fake_celestial_gathering_events(**kwargs):  # noqa: ANN001
        calls.append(dict(kwargs))
        return [gathering_event]

    async def no_special_offer_events(**kwargs):  # noqa: ANN001
        del kwargs
        return []

    monkeypatch.setattr(
        home_entry_view_service,
        "_home_next_lesson_release_events",
        no_next_lesson_events,
    )
    monkeypatch.setattr(
        home_entry_view_service.intro_exploration_recommendation_service,
        "read_intro_explore_recommendation",
        no_intro_explore,
    )
    monkeypatch.setattr(
        home_entry_view_service,
        "_intro_selection_available_celestial_event",
        no_intro_selection,
    )
    monkeypatch.setattr(
        home_entry_view_service.celestial_gathering_timeline_service,
        "list_celestial_gathering_events",
        fake_celestial_gathering_events,
    )
    monkeypatch.setattr(
        home_entry_view_service,
        "_intro_completion_special_offer_celestial_events",
        no_special_offer_events,
    )

    timeline = await home_entry_view_service._celestial_timeline_projection(
        LEARNER_ID
    )

    assert len(calls) == 1
    assert calls[0]["subject_id"] == LEARNER_ID
    assert timeline.projection_version == "home_constellation_events_v1"
    assert timeline.density_policy_version == "home_constellation_density_v2"
    assert [event.event_id for event in timeline.events] == [
        f"celestial_gathering:{GATHERING_ID}"
    ]
    assert timeline.events[0].category == "live_event"


def test_cg6_timeline_does_not_resolve_or_own_forbidden_domains() -> None:
    root = Path(__file__).resolve().parents[2]
    service = (
        root / "backend/app/services/celestial_gathering_timeline_service.py"
    ).read_text(encoding="utf-8")
    repository = (
        root / "backend/app/repositories/celestial_gathering_timeline.py"
    ).read_text(encoding="utf-8")

    assert "list_home_gathering_projection" in service
    assert "resolve_audience(" not in service
    assert "audience_resolution_service" not in service
    assert "eligible_classroom_projection_service" not in service
    assert "insert " not in repository.lower()
    assert "update " not in repository.lower()
    assert "delete " not in repository.lower()
    assert "app.home" not in repository
    assert "app.gathering_audience_resolution_classrooms" not in repository
    assert "app.classroom_replays" not in repository
    assert "app.classroom_recording" not in repository
    assert "notification" not in repository.lower()
    assert "livekit" not in repository.lower()
    assert "provider_room" not in service.lower()
    assert "frontend/" not in service.lower()
