from __future__ import annotations

import pytest

from app import schemas
from app.services import classroom_room_occupancy_service as occupancy_service


pytestmark = pytest.mark.anyio("asyncio")

CLASSROOM_ID = "11111111-1111-1111-1111-111111111111"
GATHERING_ID = "22222222-2222-2222-2222-222222222222"
TEACHER_ID = "33333333-3333-3333-3333-333333333333"
LEARNER_A = "44444444-4444-4444-4444-444444444444"
LEARNER_B = "55555555-5555-5555-5555-555555555555"

TEACHER_IDENTITY = f"aveli-subject:{TEACHER_ID}"
LEARNER_A_IDENTITY = f"aveli-subject:{LEARNER_A}"
LEARNER_B_IDENTITY = f"aveli-subject:{LEARNER_B}"

ROOM = "provider-room-name"


@pytest.fixture(autouse=True)
def _clear_cache():
    occupancy_service.reset_cache_for_tests()
    yield
    occupancy_service.reset_cache_for_tests()


_REASON_BY_STATE = {
    "unavailable": "live_unavailable",
    "scheduled": "live_scheduled",
    "preparing": "live_preparing",
    "opening": "live_opening",
    "live": "live_active",
    "ending": "live_ending",
    "ended": "live_ended",
    "cancelled": "live_cancelled",
}


def _live_state(state: str = "live", *, gathering_id: str | None = GATHERING_ID):
    from datetime import datetime, timezone

    if state == "unavailable":
        return schemas.ClassroomLiveProjection(
            state=state,
            visibility="visible",
            reason_code=_REASON_BY_STATE[state],
        )
    return schemas.ClassroomLiveProjection(
        state=state,
        visibility="visible",
        reason_code=_REASON_BY_STATE[state],
        gathering_id=gathering_id,
        starts_at=datetime(2026, 8, 4, 10, 0, tzinfo=timezone.utc),
        ends_at=datetime(2026, 8, 4, 11, 0, tzinfo=timezone.utc),
    )


def _install_room(monkeypatch, *, room: str = ROOM):
    class _Mapping:
        provider_room_for_token = room

    async def fake_resolve(**kwargs):  # noqa: ANN003
        return _Mapping()

    monkeypatch.setattr(
        occupancy_service.room_mapping_service,
        "resolve_provider_room_mapping_for_gathering",
        fake_resolve,
    )


def _install_provider(monkeypatch, identities, *, calls: list[str] | None = None):
    async def fake_list(name: str):
        if calls is not None:
            calls.append(name)
        if isinstance(identities, Exception):
            raise identities
        return list(identities)

    monkeypatch.setattr(
        occupancy_service.livekit_service,
        "list_participant_identities",
        fake_list,
    )


async def _read(*, live_state=None):
    return await occupancy_service.read_room_occupancy_for_teacher(
        classroom_id=CLASSROOM_ID,
        teacher_subject_id=TEACHER_ID,
        live_state=live_state or _live_state(),
    )


async def test_a_live_room_reports_the_learners_in_it(monkeypatch) -> None:
    _install_room(monkeypatch)
    _install_provider(
        monkeypatch, [TEACHER_IDENTITY, LEARNER_A_IDENTITY, LEARNER_B_IDENTITY]
    )

    occupancy = await _read()

    assert occupancy.state == "counted"
    assert occupancy.learner_count == 2
    assert occupancy.reason_code == "room_occupancy_counted"
    assert occupancy.label == "2 elever är i rummet"


async def test_the_teachers_own_connection_is_not_a_learner(monkeypatch) -> None:
    _install_room(monkeypatch)
    _install_provider(monkeypatch, [TEACHER_IDENTITY])

    occupancy = await _read()

    assert occupancy.state == "counted"
    assert occupancy.learner_count == 0
    assert occupancy.label == "0 elever är i rummet"


async def test_the_teacher_on_two_devices_is_still_not_a_learner(
    monkeypatch,
) -> None:
    """The provider would show two connections; the identity is the subject.

    Counting distinct identities means her second device cannot appear as a
    learner, and cannot inflate the number she is reading.
    """
    _install_room(monkeypatch)
    _install_provider(
        monkeypatch, [TEACHER_IDENTITY, TEACHER_IDENTITY, LEARNER_A_IDENTITY]
    )

    occupancy = await _read()

    assert occupancy.learner_count == 1


async def test_one_learner_is_written_in_the_singular(monkeypatch) -> None:
    _install_room(monkeypatch)
    _install_provider(monkeypatch, [TEACHER_IDENTITY, LEARNER_A_IDENTITY])

    occupancy = await _read()

    assert occupancy.label == "1 elev är i rummet"


async def test_a_provider_that_does_not_answer_is_unknown_and_never_zero(
    monkeypatch,
) -> None:
    """The load-bearing test of this node.

    A zero here would tell a teacher her room had emptied. The failure is about
    the reading, not the room, and the projection must say so — the schema
    refuses to carry a count outside the counted state, so this cannot regress
    quietly.
    """
    _install_room(monkeypatch)
    _install_provider(
        monkeypatch,
        occupancy_service.livekit_service.LiveKitRESTError(
            "livekit_provider_unavailable",
            failure_class="network",
        ),
    )

    occupancy = await _read()

    assert occupancy.state == "unknown"
    assert occupancy.reason_code == "room_occupancy_provider_unreachable"
    assert occupancy.learner_count is None
    assert occupancy.label == "Antalet i rummet kunde inte läsas"


async def test_an_unmapped_room_is_unknown_and_never_zero(monkeypatch) -> None:
    async def fake_resolve(**kwargs):  # noqa: ANN003
        raise occupancy_service.room_mapping_service.ProviderRoomMappingInvalidError(
            "provider_room_mapping_not_found"
        )

    monkeypatch.setattr(
        occupancy_service.room_mapping_service,
        "resolve_provider_room_mapping_for_gathering",
        fake_resolve,
    )

    occupancy = await _read()

    assert occupancy.state == "unknown"
    assert occupancy.reason_code == "room_occupancy_room_unmapped"
    assert occupancy.learner_count is None


@pytest.mark.parametrize(
    "state", ["scheduled", "preparing", "opening", "ended", "cancelled", "unavailable"]
)
async def test_no_live_session_is_absent_not_a_count(
    monkeypatch, state: str
) -> None:
    calls: list[str] = []
    _install_room(monkeypatch)
    _install_provider(monkeypatch, [TEACHER_IDENTITY], calls=calls)

    occupancy = await _read(live_state=_live_state(state))

    assert occupancy.state == "absent"
    assert occupancy.reason_code == "room_occupancy_no_live_session"
    assert occupancy.learner_count is None
    # The provider is not asked about a room that is not running.
    assert calls == []


async def test_a_lesson_running_over_still_reports_its_room(monkeypatch) -> None:
    """`ending` is a live room past its window. A teacher running over still
    wants to see who is with her."""
    _install_room(monkeypatch)
    _install_provider(monkeypatch, [TEACHER_IDENTITY, LEARNER_A_IDENTITY])

    occupancy = await _read(live_state=_live_state("ending"))

    assert occupancy.state == "counted"
    assert occupancy.learner_count == 1


async def test_two_reads_inside_the_window_ask_the_provider_once(
    monkeypatch,
) -> None:
    """The throttle, as a count of provider calls."""
    calls: list[str] = []
    _install_room(monkeypatch)
    _install_provider(
        monkeypatch, [TEACHER_IDENTITY, LEARNER_A_IDENTITY], calls=calls
    )

    first = await _read()
    second = await _read()

    assert calls == [ROOM]
    assert first.learner_count == second.learner_count == 1


async def test_an_expired_window_asks_again(monkeypatch) -> None:
    calls: list[str] = []
    _install_room(monkeypatch)
    _install_provider(
        monkeypatch, [TEACHER_IDENTITY, LEARNER_A_IDENTITY], calls=calls
    )

    clock = {"now": 1_000.0}
    monkeypatch.setattr(occupancy_service, "_now", lambda: clock["now"])

    await _read()
    clock["now"] += occupancy_service.OCCUPANCY_TTL_SECONDS + 0.1
    await _read()

    assert calls == [ROOM, ROOM]


async def test_a_stale_answer_is_not_served_when_the_provider_fails(
    monkeypatch,
) -> None:
    """Freshness is not traded for a number.

    Once the window has passed, a provider that fails yields unknown rather than
    the last good count. A number that stopped being true, presented with
    nothing on screen saying so, is the same lie as the reconnect banner that
    told a learner the lesson was still there.
    """
    clock = {"now": 1_000.0}
    monkeypatch.setattr(occupancy_service, "_now", lambda: clock["now"])
    _install_room(monkeypatch)
    _install_provider(monkeypatch, [TEACHER_IDENTITY, LEARNER_A_IDENTITY])

    first = await _read()
    assert first.learner_count == 1

    clock["now"] += occupancy_service.OCCUPANCY_TTL_SECONDS + 0.1
    _install_provider(
        monkeypatch,
        occupancy_service.livekit_service.LiveKitRESTError(
            "livekit_provider_timeout",
            failure_class="timeout",
        ),
    )

    second = await _read()

    assert second.state == "unknown"
    assert second.learner_count is None


def test_the_schema_refuses_a_count_outside_the_counted_state() -> None:
    """The honesty rule lives in the type, not in every future caller."""
    with pytest.raises(ValueError, match="may not report a count"):
        schemas.ClassroomRoomOccupancyProjection(
            state="unknown",
            reason_code="room_occupancy_provider_unreachable",
            label="Antalet i rummet kunde inte läsas",
            learner_count=0,
        )


def test_the_schema_refuses_a_counted_state_without_a_count() -> None:
    with pytest.raises(ValueError, match="requires a learner count"):
        schemas.ClassroomRoomOccupancyProjection(
            state="counted",
            reason_code="room_occupancy_counted",
            label="0 elever är i rummet",
        )


def test_occupancy_never_reads_token_evidence_or_stores_presence() -> None:
    import inspect

    # The module docstring names the prohibition in prose; the scan is about
    # the code that runs.
    source = inspect.getsource(occupancy_service)
    body = source.split('"""', 2)[-1].lower()

    for forbidden in (
        "provider_token_evidence",
        "classroom_participants",
        "insert into",
        "update app.",
    ):
        assert forbidden not in body
