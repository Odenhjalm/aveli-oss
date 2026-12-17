from __future__ import annotations

from datetime import datetime, timedelta, timezone
import inspect
import re

import pytest

from app import permissions, schemas
from app.main import app
from app.repositories import classrooms as classrooms_repo
from app.routes import classrooms as classroom_routes
from app.services import booking_calendar_projection_service


pytestmark = pytest.mark.anyio("asyncio")

TEACHER_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
OTHER_TEACHER_ID = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
CLASSROOM_ID = "11111111-1111-1111-1111-111111111111"
OTHER_CLASSROOM_ID = "22222222-2222-2222-2222-222222222222"
BOOKING_ID = "33333333-3333-3333-3333-333333333333"
OTHER_BOOKING_ID = "44444444-4444-4444-4444-444444444444"
THIRD_BOOKING_ID = "55555555-5555-5555-5555-555555555555"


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


def _at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 5, day, hour, minute, tzinfo=timezone.utc)


def _row(
    *,
    booking_id: str = BOOKING_ID,
    classroom_id: str = CLASSROOM_ID,
    teacher_id: str = TEACHER_ID,
    starts_at: datetime | None = None,
    ends_at: datetime | None = None,
    status: str = "scheduled",
) -> dict[str, object]:
    return {
        "booking_id": booking_id,
        "classroom_id": classroom_id,
        "teacher_id": teacher_id,
        "scheduled_start_at": starts_at or _at(11, 10),
        "scheduled_end_at": ends_at or _at(11, 11),
        "booking_status": status,
    }


async def _projection_for_rows(
    monkeypatch,
    rows: list[dict[str, object]],
) -> schemas.BookingCalendarProjection:
    async def fake_list_booking_calendar_schedule_rows(
        **_kwargs: object,
    ) -> list[dict[str, object]]:
        return rows

    monkeypatch.setattr(
        booking_calendar_projection_service.classrooms_repo,
        "list_booking_calendar_schedule_rows",
        fake_list_booking_calendar_schedule_rows,
    )
    return await booking_calendar_projection_service.read_booking_calendar_projection(
        teacher_id=TEACHER_ID,
        view_mode="day",
        range_start_at=_at(11, 0),
        range_end_at=_at(12, 0),
    )


def _blocks_by_booking_id(
    projection: schemas.BookingCalendarProjection,
) -> dict[str, schemas.BookingCalendarBlock]:
    return {
        str(block.booking_id): block
        for block in projection.bookings
    }


def _related_booking_ids(block: schemas.BookingCalendarBlock) -> list[str]:
    return [
        str(booking_id)
        for booking_id in block.advisory.related_booking_ids
    ]


async def test_service_supports_day_week_and_month_windows(monkeypatch) -> None:
    calls: list[tuple[datetime, datetime]] = []
    range_start_at = _at(11, 0)
    range_end_at = _at(12, 0)

    async def fake_list_booking_calendar_schedule_rows(
        *,
        range_start_at: datetime,
        range_end_at: datetime,
    ) -> list[dict[str, object]]:
        calls.append((range_start_at, range_end_at))
        return []

    monkeypatch.setattr(
        booking_calendar_projection_service.classrooms_repo,
        "list_booking_calendar_schedule_rows",
        fake_list_booking_calendar_schedule_rows,
    )

    for view_mode in ("day", "week", "month"):
        projection = await (
            booking_calendar_projection_service.read_booking_calendar_projection(
                teacher_id=TEACHER_ID,
                view_mode=view_mode,
                range_start_at=range_start_at,
                range_end_at=range_end_at,
            )
        )
        assert projection.view_mode == view_mode
        assert projection.range_start_at == range_start_at
        assert projection.range_end_at == range_end_at
        assert projection.bookings == []

    assert calls == [(range_start_at, range_end_at)] * 3


def test_awareness_threshold_constants_are_backend_owned() -> None:
    assert booking_calendar_projection_service.ADJACENT_BOOKING_THRESHOLD_MINUTES == 5
    assert booking_calendar_projection_service.ADJACENT_BOOKING_THRESHOLD == timedelta(
        minutes=5
    )
    assert (
        booking_calendar_projection_service.OVERLAP_DETECTION_THRESHOLD
        == timedelta(0)
    )


async def test_service_populates_ownership_visibility_ordering_and_advisory(
    monkeypatch,
) -> None:
    rows = [
        _row(
            booking_id=BOOKING_ID,
            teacher_id=TEACHER_ID,
            starts_at=_at(11, 9),
            ends_at=_at(11, 10),
        ),
        _row(
            booking_id=OTHER_BOOKING_ID,
            classroom_id=OTHER_CLASSROOM_ID,
            teacher_id=OTHER_TEACHER_ID,
            starts_at=_at(11, 12),
            ends_at=_at(11, 13, 30),
            status="cancelled",
        ),
    ]

    async def fake_list_booking_calendar_schedule_rows(
        **_kwargs: object,
    ) -> list[dict[str, object]]:
        return rows

    monkeypatch.setattr(
        booking_calendar_projection_service.classrooms_repo,
        "list_booking_calendar_schedule_rows",
        fake_list_booking_calendar_schedule_rows,
    )

    projection = await (
        booking_calendar_projection_service.read_booking_calendar_projection(
            teacher_id=TEACHER_ID,
            view_mode="week",
            range_start_at=_at(11, 0),
            range_end_at=_at(18, 0),
        )
    )

    assert [str(block.booking_id) for block in projection.bookings] == [
        BOOKING_ID,
        OTHER_BOOKING_ID,
    ]
    assert projection.bookings[0].ownership == "current_teacher"
    assert projection.bookings[0].visibility_level == "current_teacher_full"
    assert projection.bookings[0].duration_minutes == 60
    assert projection.bookings[1].ownership == "other_teacher"
    assert projection.bookings[1].visibility_level == "other_teacher_planning"
    assert projection.bookings[1].duration_minutes == 90
    assert projection.bookings[1].booking_status == "cancelled"
    assert projection.bookings[0].advisory.awareness_level == "normal"
    assert (
        projection.bookings[0].advisory.reason_code
        == "booking_calendar.advisory.normal"
    )
    assert projection.bookings[0].advisory.recommendation_code is None
    assert projection.bookings[0].advisory.related_booking_ids == []
    assert (
        projection.bookings[1].advisory.awareness_level
        == "global_teacher_awareness"
    )
    assert (
        projection.bookings[1].advisory.reason_code
        == "booking_calendar.advisory.global_teacher_awareness"
    )
    assert projection.bookings[1].advisory.recommendation_code is None
    assert projection.bookings[1].advisory.related_booking_ids == []

    payload = projection.model_dump(mode="json")
    forbidden_payload_keys = (
        "title",
        "description",
        "lesson",
        "learner",
        "provider",
        "transport",
        "session_id",
    )
    assert not any(key in str(payload).lower() for key in forbidden_payload_keys)


async def test_service_populates_normal_advisory(monkeypatch) -> None:
    projection = await _projection_for_rows(
        monkeypatch,
        [
            _row(
                booking_id=BOOKING_ID,
                starts_at=_at(11, 10),
                ends_at=_at(11, 11),
            )
        ],
    )

    block = projection.bookings[0]
    assert block.advisory.awareness_level == "normal"
    assert block.advisory.reason_code == "booking_calendar.advisory.normal"
    assert block.advisory.recommendation_code is None
    assert block.advisory.related_booking_ids == []


async def test_service_populates_adjacent_advisory(monkeypatch) -> None:
    projection = await _projection_for_rows(
        monkeypatch,
        [
            _row(
                booking_id=BOOKING_ID,
                starts_at=_at(11, 10),
                ends_at=_at(11, 11),
            ),
            _row(
                booking_id=OTHER_BOOKING_ID,
                starts_at=_at(11, 11),
                ends_at=_at(11, 12),
            ),
        ],
    )

    blocks = _blocks_by_booking_id(projection)
    for booking_id, related_id in (
        (BOOKING_ID, OTHER_BOOKING_ID),
        (OTHER_BOOKING_ID, BOOKING_ID),
    ):
        block = blocks[booking_id]
        assert block.advisory.awareness_level == "adjacent"
        assert block.advisory.reason_code == "booking_calendar.advisory.adjacent"
        assert (
            block.advisory.recommendation_code
            == "booking_calendar.recommendation.consider_transition_time"
        )
        assert _related_booking_ids(block) == [related_id]


async def test_service_treats_threshold_boundary_overlap_as_adjacent(
    monkeypatch,
) -> None:
    projection = await _projection_for_rows(
        monkeypatch,
        [
            _row(
                booking_id=BOOKING_ID,
                starts_at=_at(11, 10),
                ends_at=_at(11, 11),
            ),
            _row(
                booking_id=OTHER_BOOKING_ID,
                starts_at=_at(11, 10, 55),
                ends_at=_at(11, 11, 55),
            ),
        ],
    )

    assert {
        block.advisory.awareness_level
        for block in projection.bookings
    } == {"adjacent"}


async def test_service_populates_overlapping_advisory(monkeypatch) -> None:
    projection = await _projection_for_rows(
        monkeypatch,
        [
            _row(
                booking_id=BOOKING_ID,
                starts_at=_at(11, 10),
                ends_at=_at(11, 11),
            ),
            _row(
                booking_id=OTHER_BOOKING_ID,
                starts_at=_at(11, 10, 30),
                ends_at=_at(11, 11, 30),
            ),
        ],
    )

    blocks = _blocks_by_booking_id(projection)
    for booking_id, related_id in (
        (BOOKING_ID, OTHER_BOOKING_ID),
        (OTHER_BOOKING_ID, BOOKING_ID),
    ):
        block = blocks[booking_id]
        assert block.advisory.awareness_level == "overlapping"
        assert block.advisory.reason_code == "booking_calendar.advisory.overlapping"
        assert (
            block.advisory.recommendation_code
            == "booking_calendar.recommendation.simultaneous_live_classrooms"
        )
        assert _related_booking_ids(block) == [related_id]


async def test_service_preserves_mixed_teacher_awareness(monkeypatch) -> None:
    projection = await _projection_for_rows(
        monkeypatch,
        [
            _row(
                booking_id=BOOKING_ID,
                teacher_id=TEACHER_ID,
                starts_at=_at(11, 8),
                ends_at=_at(11, 9),
            ),
            _row(
                booking_id=OTHER_BOOKING_ID,
                classroom_id=OTHER_CLASSROOM_ID,
                teacher_id=OTHER_TEACHER_ID,
                starts_at=_at(11, 13),
                ends_at=_at(11, 14),
            ),
        ],
    )

    blocks = _blocks_by_booking_id(projection)
    assert blocks[BOOKING_ID].ownership == "current_teacher"
    assert blocks[BOOKING_ID].advisory.awareness_level == "normal"
    assert blocks[OTHER_BOOKING_ID].ownership == "other_teacher"
    assert (
        blocks[OTHER_BOOKING_ID].advisory.awareness_level
        == "global_teacher_awareness"
    )


async def test_service_produces_identical_advisory_output_for_identical_inputs(
    monkeypatch,
) -> None:
    rows = [
        _row(
            booking_id=BOOKING_ID,
            starts_at=_at(11, 10),
            ends_at=_at(11, 11),
        ),
        _row(
            booking_id=OTHER_BOOKING_ID,
            starts_at=_at(11, 11),
            ends_at=_at(11, 12),
        ),
        _row(
            booking_id=THIRD_BOOKING_ID,
            classroom_id=OTHER_CLASSROOM_ID,
            teacher_id=OTHER_TEACHER_ID,
            starts_at=_at(11, 14),
            ends_at=_at(11, 15),
        ),
    ]

    first = await _projection_for_rows(monkeypatch, rows)
    second = await _projection_for_rows(monkeypatch, rows)

    assert first.model_dump(mode="json") == second.model_dump(mode="json")


def test_booking_calendar_projection_contract_shape_is_unchanged() -> None:
    assert set(schemas.BookingCalendarProjection.model_fields) == {
        "view_mode",
        "range_start_at",
        "range_end_at",
        "bookings",
    }
    assert set(schemas.BookingCalendarBlock.model_fields) == {
        "booking_id",
        "classroom_id",
        "teacher_id",
        "ownership",
        "scheduled_start_at",
        "scheduled_end_at",
        "duration_minutes",
        "booking_status",
        "visibility_level",
        "advisory",
    }
    assert set(schemas.BookingCalendarAdvisoryMetadata.model_fields) == {
        "awareness_level",
        "reason_code",
        "recommendation_code",
        "related_booking_ids",
    }


async def test_service_returns_fresh_snapshot_for_same_projection_window(
    monkeypatch,
) -> None:
    snapshots = [
        [_row(booking_id=BOOKING_ID)],
        [
            _row(booking_id=BOOKING_ID),
            _row(
                booking_id=OTHER_BOOKING_ID,
                classroom_id=OTHER_CLASSROOM_ID,
                teacher_id=OTHER_TEACHER_ID,
                starts_at=_at(11, 12),
                ends_at=_at(11, 13),
            ),
        ],
    ]
    calls = 0

    async def fake_list_booking_calendar_schedule_rows(
        **_kwargs: object,
    ) -> list[dict[str, object]]:
        nonlocal calls
        result = snapshots[calls]
        calls += 1
        return result

    monkeypatch.setattr(
        booking_calendar_projection_service.classrooms_repo,
        "list_booking_calendar_schedule_rows",
        fake_list_booking_calendar_schedule_rows,
    )

    range_start_at = _at(11, 0)
    range_end_at = _at(12, 0)
    first = await booking_calendar_projection_service.read_booking_calendar_projection(
        teacher_id=TEACHER_ID,
        view_mode="day",
        range_start_at=range_start_at,
        range_end_at=range_end_at,
    )
    second = await booking_calendar_projection_service.read_booking_calendar_projection(
        teacher_id=TEACHER_ID,
        view_mode="day",
        range_start_at=range_start_at,
        range_end_at=range_end_at,
    )

    assert calls == 2
    assert first is not second
    assert len(first.bookings) == 1
    assert len(second.bookings) == 2


async def test_service_rejects_invalid_window_without_repository_read(
    monkeypatch,
) -> None:
    async def fail_if_called(**_kwargs: object) -> None:
        raise AssertionError("repository must not be read for invalid windows")

    monkeypatch.setattr(
        booking_calendar_projection_service.classrooms_repo,
        "list_booking_calendar_schedule_rows",
        fail_if_called,
    )

    with pytest.raises(
        booking_calendar_projection_service.BookingCalendarProjectionWindowError
    ):
        await booking_calendar_projection_service.read_booking_calendar_projection(
            teacher_id=TEACHER_ID,
            view_mode="day",
            range_start_at=_at(11, 10),
            range_end_at=_at(11, 10),
        )


async def test_api_endpoint_returns_backend_owned_booking_calendar_projection(
    async_client,
    monkeypatch,
) -> None:
    _override_teacher()
    calls: list[tuple[str, str, datetime, datetime]] = []

    async def fake_read_booking_calendar_projection(
        *,
        teacher_id: str,
        view_mode: schemas.BookingCalendarViewMode,
        range_start_at: datetime,
        range_end_at: datetime,
    ) -> schemas.BookingCalendarProjection:
        calls.append((teacher_id, view_mode, range_start_at, range_end_at))
        return schemas.BookingCalendarProjection(
            view_mode=view_mode,
            range_start_at=range_start_at,
            range_end_at=range_end_at,
            bookings=[
                schemas.BookingCalendarBlock(
                    booking_id=BOOKING_ID,
                    classroom_id=CLASSROOM_ID,
                    teacher_id=TEACHER_ID,
                    ownership="current_teacher",
                    scheduled_start_at=_at(11, 10),
                    scheduled_end_at=_at(11, 11),
                    duration_minutes=60,
                    booking_status="scheduled",
                    visibility_level="current_teacher_full",
                    advisory=schemas.BookingCalendarAdvisoryMetadata(
                        awareness_level="normal",
                        reason_code="booking_calendar.advisory.normal",
                    ),
                )
            ],
        )

    monkeypatch.setattr(
        classroom_routes.booking_calendar_projection_service,
        "read_booking_calendar_projection",
        fake_read_booking_calendar_projection,
    )

    range_start_at = _at(11, 0)
    range_end_at = _at(12, 0)
    response = await async_client.get(
        "/studio/classrooms/booking-calendar",
        params={
            "view_mode": "day",
            "range_start_at": range_start_at.isoformat(),
            "range_end_at": range_end_at.isoformat(),
        },
    )

    assert response.status_code == 200
    assert calls == [(TEACHER_ID, "day", range_start_at, range_end_at)]
    payload = response.json()
    assert payload["view_mode"] == "day"
    assert payload["bookings"][0]["booking_id"] == BOOKING_ID
    assert payload["bookings"][0]["ownership"] == "current_teacher"
    assert payload["bookings"][0]["advisory"]["awareness_level"] == "normal"


async def test_api_endpoint_rejects_invalid_projection_window(
    async_client,
    monkeypatch,
) -> None:
    _override_teacher()

    async def fake_read_booking_calendar_projection(
        **_kwargs: object,
    ) -> schemas.BookingCalendarProjection:
        raise booking_calendar_projection_service.BookingCalendarProjectionWindowError(
            "range_start_at must be before range_end_at"
        )

    monkeypatch.setattr(
        classroom_routes.booking_calendar_projection_service,
        "read_booking_calendar_projection",
        fake_read_booking_calendar_projection,
    )

    response = await async_client.get(
        "/studio/classrooms/booking-calendar",
        params={
            "view_mode": "day",
            "range_start_at": _at(11, 10).isoformat(),
            "range_end_at": _at(11, 10).isoformat(),
        },
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "invalid_booking_calendar_window"


def test_repository_booking_calendar_query_reads_only_schedule_authority() -> None:
    source = inspect.getsource(
        classrooms_repo.list_booking_calendar_schedule_rows
    ).lower()

    assert "from app.classroom_schedules as cs" in source
    assert "join app.classrooms as c" in source
    assert "c.owner_subject_id::text as teacher_id" in source
    assert "cs.scheduled_start_at < %s::timestamptz" in source
    assert "cs.scheduled_end_at > %s::timestamptz" in source
    assert "cs.schedule_status in ('scheduled', 'cancelled')" in source
    assert "order by" in source
    assert "cs.scheduled_start_at asc" in source
    assert "cs.scheduled_end_at asc" in source
    assert "cs.id asc" in source

    for forbidden_sql in ("insert", "update", "delete", "for update"):
        assert re.search(rf"\b{forbidden_sql}\b", source) is None

    for forbidden_source in (
        "app.classroom_sessions",
        "seminar",
        "provider",
        "transport",
        "learner",
        "lesson",
        "title",
        "description",
    ):
        assert forbidden_source not in source
