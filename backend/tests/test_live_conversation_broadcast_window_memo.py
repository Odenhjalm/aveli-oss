
from __future__ import annotations

import asyncio
from typing import Any

import pytest

from app.services import live_conversation_intake_service as intake_service
from app.services import live_conversation_socket_service as socket_service


CLASSROOM_ID = "12ad1506-7f24-59d0-a9bc-c2bb4af25d63"
GATHERING_ID = "1ea176bd-8413-5307-a654-dad27cf25525"
OTHER_GATHERING_ID = "73093df1-5398-57dc-8450-fb2e85a2c5d8"
SUBJECT_ID = "5fd2bdd6-e10e-5cee-8fac-3f4d43b8f9cd"


class _LiveProjection:
    def __init__(self, state: str, gathering_id: str | None) -> None:
        self.state = state
        self.gathering_id = gathering_id


class _Access:
    """Just enough of a classroom access evaluation for the live-state read."""

    def __init__(self, allowed: bool = True, role: str = "learner") -> None:
        self.access = type("_Decision", (), {"allowed": allowed, "role": role})()
        self.classroom = {"id": CLASSROOM_ID}


class _World:
    """The substrate the two authorities read, with a switch for each fact.

    It mirrors the shipped composition rather than replacing it: access first,
    reused where one is supplied, then the projection that carries both Audience
    Resolution eligibility and the session's live state.
    """

    def __init__(self) -> None:
        self.access_allowed = True
        self.eligible = True
        self.session_state = "live"
        self.gathering_id: str | None = GATHERING_ID
        self.access_calls = 0
        self.projection_calls = 0

    async def read_classroom_access(
        self,
        classroom_id: str,
        *,
        user_id: str,
        subject_role: str | None = None,
        app_entry_allowed: bool = True,
    ) -> Any:
        self.access_calls += 1
        return _Access(allowed=self.access_allowed)

    async def read_live_state_for_subject(
        self,
        classroom_id: str,
        *,
        user_id: str,
        subject_role: str | None = None,
        app_entry_allowed: bool = True,
        access_evaluation: Any | None = None,
    ) -> Any:
        evaluation = access_evaluation
        if evaluation is None:
            evaluation = await self.read_classroom_access(
                classroom_id, user_id=user_id, subject_role=subject_role
            )
        if evaluation is None or not evaluation.access.allowed:
            return None
        self.projection_calls += 1
        if not self.eligible:
            # No audience row for this subject: the projection carries nothing.
            return _LiveProjection(state="unavailable", gathering_id=None)
        return _LiveProjection(
            state=self.session_state, gathering_id=self.gathering_id
        )


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch):
    intake_service.reset_broadcast_window_access_memo()
    substrate = _World()

    import app.services as services_package

    monkeypatch.setattr(
        services_package,
        "classroom_live_projection_service",
        substrate,
        raising=False,
    )

    class _ProjectionModule:
        read_classroom_access = staticmethod(substrate.read_classroom_access)

    monkeypatch.setattr(
        services_package,
        "classroom_projection_service",
        _ProjectionModule,
        raising=False,
    )
    try:
        yield substrate
    finally:
        intake_service.reset_broadcast_window_access_memo()


def _window(gathering_id: str = GATHERING_ID):
    return asyncio.run(
        intake_service.resolve_broadcast_window(
            classroom_id=CLASSROOM_ID,
            subject={"id": SUBJECT_ID, "role": "learner"},
            gathering_id=gathering_id,
        )
    )


# --- the bound is derived, not written ---------------------------------------


def test_the_reuse_window_is_shorter_than_the_supervision_interval() -> None:
    """The whole correctness argument rests on this inequality.

    `_supervise_lifecycle` re-asks the entire establishment — classroom access
    included — every supervision interval and closes the socket on a refusal. A
    reuse window inside that interval admits no staleness the design does not
    already accept and already end by closing the socket. It is derived from that
    same constant so the two cannot drift apart.
    """
    assert (
        intake_service.BROADCAST_WINDOW_ACCESS_MEMO_TTL_SECONDS
        < socket_service.DEFAULT_LIFECYCLE_SUPERVISION_INTERVAL_SECONDS
    )
    assert intake_service.BROADCAST_WINDOW_ACCESS_MEMO_TTL_SECONDS > 0


# --- what the reuse is for ----------------------------------------------------


def test_the_expensive_half_is_resolved_once_and_the_cheap_half_every_time(
    world: _World,
) -> None:
    """The point of the change, as a count.

    Five intents: one classroom-access resolution, five projection reads. The
    authority that answers "is this lesson still live, and is this subject still
    eligible for it" is asked every single time.
    """
    for _ in range(5):
        assert _window().is_open is True

    assert world.access_calls == 1
    assert world.projection_calls == 5


# --- the two §9.2 conditions: no staleness at all -----------------------------


def test_a_lesson_that_ends_closes_the_window_on_the_very_next_intent(
    world: _World,
) -> None:
    """No interval and no wait: the live state is read fresh on every intent."""
    assert _window().is_open is True
    access_calls_before = world.access_calls

    world.session_state = "ended"

    assert _window().is_open is False
    # It closed without the access authority being re-resolved...
    assert world.access_calls == access_calls_before
    # ...and closing dropped what was remembered, so the next intent resolves the
    # authority in full rather than waiting the interval out.
    assert _window().is_open is False
    assert world.access_calls > access_calls_before


def test_losing_audience_eligibility_closes_the_window_on_the_very_next_intent(
    world: _World,
) -> None:
    assert _window().is_open is True

    world.eligible = False

    assert _window().is_open is False


def test_a_different_live_lesson_closes_the_window_on_the_very_next_intent(
    world: _World,
) -> None:
    """A socket belongs to one lesson and authors into no other."""
    assert _window().is_open is True

    world.gathering_id = OTHER_GATHERING_ID

    assert _window().is_open is False


# --- the one condition the reuse admits staleness for -------------------------


def test_revoked_classroom_access_closes_the_window_within_the_bound(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Access revocation stops authoring within the reuse window, not beyond it.

    This is the staleness the design admits, asserted rather than hidden: inside
    the window the reused answer is still the one in use, and once it expires the
    authority is asked again and refuses. Lifecycle supervision closes the socket
    within its own, larger, interval regardless.
    """
    now = [1_000_000.0]
    monkeypatch.setattr(intake_service.time, "monotonic", lambda: now[0])

    assert _window().is_open is True
    world.access_allowed = False

    # Inside the reuse window, the remembered answer is still used.
    now[0] += intake_service.BROADCAST_WINDOW_ACCESS_MEMO_TTL_SECONDS / 2
    assert _window().is_open is True

    # Past it, the authority is asked again — and refuses.
    now[0] += intake_service.BROADCAST_WINDOW_ACCESS_MEMO_TTL_SECONDS
    assert _window().is_open is False


def test_a_closed_window_is_never_served_from_the_reused_answer(
    world: _World,
) -> None:
    """Fail-closed stays fail-closed: nothing reused can reopen a closed window."""
    world.session_state = "ended"
    for _ in range(3):
        assert _window().is_open is False

    world.session_state = "live"
    world.access_allowed = False
    for _ in range(3):
        assert _window().is_open is False


def test_an_authority_that_cannot_answer_closes_and_forgets(
    world: _World,
) -> None:
    """An unanswered question is not a yes, and is not remembered as one."""
    assert _window().is_open is True

    async def _raise(*_args, **_kwargs):
        raise RuntimeError("authority unavailable")

    # Shadowed on the instance rather than through monkeypatch, whose `undo`
    # would also revert the substrate this fixture installed.
    original = world.read_live_state_for_subject
    world.read_live_state_for_subject = _raise  # type: ignore[method-assign]
    try:
        assert _window().is_open is False
    finally:
        world.read_live_state_for_subject = original  # type: ignore[method-assign]

    # What was remembered was dropped: the next intent resolves access again.
    before = world.access_calls
    assert _window().is_open is True
    assert world.access_calls > before


def test_the_reuse_is_scoped_to_one_subject_and_one_gathering(
    world: _World,
) -> None:
    """A remembered answer never crosses to another subject or another lesson."""
    assert _window().is_open is True
    assert world.access_calls == 1

    # Same subject, a different Gathering: a different key, resolved again.
    asyncio.run(
        intake_service.resolve_broadcast_window(
            classroom_id=CLASSROOM_ID,
            subject={"id": SUBJECT_ID, "role": "learner"},
            gathering_id=OTHER_GATHERING_ID,
        )
    )
    assert world.access_calls == 2

    # A different subject: another key again.
    asyncio.run(
        intake_service.resolve_broadcast_window(
            classroom_id=CLASSROOM_ID,
            subject={"id": "3b14dfad-2c48-5f1e-baa9-a61dbf642c6b", "role": "learner"},
            gathering_id=GATHERING_ID,
        )
    )
    assert world.access_calls == 3


# --- the duplication is guarded ----------------------------------------------


@pytest.mark.parametrize(
    ("access_allowed", "eligible", "session_state", "gathering", "expect_open"),
    [
        (True, True, "live", GATHERING_ID, True),
        (True, True, "ending", GATHERING_ID, True),
        (True, True, "ended", GATHERING_ID, False),
        (True, True, "cancelled", GATHERING_ID, False),
        (True, True, "scheduled", GATHERING_ID, False),
        (True, True, "live", OTHER_GATHERING_ID, False),
        (True, False, "live", GATHERING_ID, False),
        (False, True, "live", GATHERING_ID, False),
    ],
)
def test_the_window_agrees_with_the_establishment_authority_on_every_state(
    world: _World,
    access_allowed: bool,
    eligible: bool,
    session_state: str,
    gathering: str,
    expect_open: bool,
) -> None:
    world.access_allowed = access_allowed
    world.eligible = eligible
    world.session_state = session_state
    world.gathering_id = gathering

    window = _window()

    intake_service.reset_broadcast_window_access_memo()
    resolution = asyncio.run(
        socket_service.resolve_conversation_socket_establishment(
            classroom_id=CLASSROOM_ID,
            subject={"id": SUBJECT_ID, "role": "learner"},
        )
    )
    establishment_open = not isinstance(
        resolution, socket_service.ConversationSocketRefusal
    ) and str(resolution.gathering_id) == str(GATHERING_ID)

    assert window.is_open is expect_open
    assert window.is_open is establishment_open


def test_an_open_window_names_the_authority_exactly_as_establishment_does(
    world: _World,
) -> None:
    """The mirrored literal is pinned to the establishment's own naming."""
    window = _window()
    assert window.is_open is True

    intake_service.reset_broadcast_window_access_memo()
    resolution = asyncio.run(
        socket_service.resolve_conversation_socket_establishment(
            classroom_id=CLASSROOM_ID,
            subject={"id": SUBJECT_ID, "role": "learner"},
        )
    )
    assert window.authority_source == resolution.authority_source
    assert (
        intake_service.BROADCAST_WINDOW_OPEN_AUTHORITY_SOURCE
        == resolution.authority_source
    )


def test_an_unauthenticated_subject_is_refused_before_any_authority_is_asked(
    world: _World,
) -> None:
    window = asyncio.run(
        intake_service.resolve_broadcast_window(
            classroom_id=CLASSROOM_ID,
            subject={"id": "", "role": "learner"},
            gathering_id=GATHERING_ID,
        )
    )
    assert window.is_open is False
    assert world.access_calls == 0
    assert world.projection_calls == 0
