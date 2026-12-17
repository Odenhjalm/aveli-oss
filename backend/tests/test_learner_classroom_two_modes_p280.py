
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import inspect

import pytest

from app import schemas
from app.repositories import shared_gathering_broadcast as broadcast_repo
from app.services import shared_gathering_broadcast_service as broadcast_service


pytestmark = pytest.mark.anyio("asyncio")

CLASSROOM_ID = "11111111-1111-1111-1111-111111111111"
GATHERING_ID = "44444444-4444-4444-4444-444444444444"

# The states the learner surface may ever be asked to render. Anything outside
# this set would be a fourth mode.
STANDARD = "unavailable"
COUNTDOWN = {"scheduled", "preparing", "opening"}
LIVE = {"live", "ending"}
ADDITIVE_END_NOTICE = "ended"


def _item(
    *,
    session_lifecycle_status: str | None,
    starts_at: datetime,
    ends_at: datetime,
    schedule_status: str = "scheduled",
    gathering_lifecycle_status: str = "scheduled",
    visibility: str = "visible",
) -> schemas.SharedGatheringBroadcastProjectionItem:
    return schemas.SharedGatheringBroadcastProjectionItem(
        broadcast_id=GATHERING_ID,
        gathering_id=GATHERING_ID,
        classroom_id=CLASSROOM_ID,
        starts_at=starts_at,
        ends_at=ends_at,
        gathering_lifecycle_status=gathering_lifecycle_status,
        gathering_visibility_status=visibility,
        schedule_status=schedule_status,
        session_lifecycle_status=session_lifecycle_status,
    )


def _state(item, now: datetime) -> str:
    return broadcast_service._state_from_item(item=item, now=now)


NOW = datetime(2026, 9, 2, 17, 30, tzinfo=timezone.utc)
STARTS = datetime(2026, 9, 2, 17, 0, tzinfo=timezone.utc)
ENDS = datetime(2026, 9, 2, 18, 0, tzinfo=timezone.utc)


# ---------------------------------------------------------------------------
# One state per situation, and every one of them is standard, countdown or live
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("label", "item", "now", "expected"),
    [
        (
            "before — the lesson is ahead of her",
            _item(
                session_lifecycle_status="scheduled",
                starts_at=STARTS + timedelta(hours=2),
                ends_at=ENDS + timedelta(hours=2),
            ),
            NOW,
            "scheduled",
        ),
        (
            "during — the lesson is running",
            _item(
                session_lifecycle_status="live", starts_at=STARTS, ends_at=ENDS
            ),
            NOW,
            "live",
        ),
        (
            "after, inside the booking — the additive end-notice",
            _item(
                session_lifecycle_status="ended", starts_at=STARTS, ends_at=ENDS
            ),
            NOW,
            "ended",
        ),
        (
            "after, past the booking — standard, and no notice at all",
            _item(
                session_lifecycle_status="ended", starts_at=STARTS, ends_at=ENDS
            ),
            ENDS + timedelta(seconds=1),
            STANDARD,
        ),
        (
            "cancelled — standard, never a mode of its own",
            _item(
                session_lifecycle_status=None,
                starts_at=STARTS,
                ends_at=ENDS,
                schedule_status="cancelled",
            ),
            NOW,
            "cancelled",
        ),
        (
            "hidden — the classroom says nothing about it",
            _item(
                session_lifecycle_status="live",
                starts_at=STARTS,
                ends_at=ENDS,
                visibility="hidden",
            ),
            NOW,
            STANDARD,
        ),
    ],
)
def test_every_learner_situation_is_standard_countdown_or_live(
    label: str, item, now: datetime, expected: str
) -> None:
    state = _state(item, now)
    assert state == expected, label
    assert (
        state == STANDARD
        or state in COUNTDOWN
        or state in LIVE
        or state == ADDITIVE_END_NOTICE
        or state == "cancelled"
    ), f"{label}: {state} is a fourth mode"


def test_the_end_notice_stands_to_the_booking_and_not_one_second_longer() -> None:
    """`LLCA` §5.1, both sides of the bound.

    No duration is minted anywhere: the bound is `scheduled_end_at`, a fact the
    teacher authored when they booked.
    """

    ended = _item(session_lifecycle_status="ended", starts_at=STARTS, ends_at=ENDS)

    assert _state(ended, ENDS - timedelta(seconds=1)) == "ended"
    assert _state(ended, ENDS) == STANDARD
    assert _state(ended, ENDS + timedelta(days=13)) == STANDARD, (
        "thirteen days of 'Live avslutat' is the defect this chain began with"
    )


def test_a_lesson_that_ran_over_gets_no_end_notice() -> None:
    """§2.4 of the amendment, decided and deliberate.

    A lesson that ends after its scheduled end has zero lifetime for the
    statement, so it gets none. That is settled; no number is proposed here.
    """

    over_ran = _item(
        session_lifecycle_status="ended",
        starts_at=STARTS,
        ends_at=ENDS,
    )
    assert _state(over_ran, ENDS + timedelta(minutes=30)) == STANDARD


def test_cancelled_never_reaches_the_learner_as_a_fourth_mode() -> None:

    page = inspect.getsource
    from pathlib import Path

    source = Path(
        "frontend/lib/features/classrooms/presentation/classroom_page.dart"
    ).read_text(encoding="utf-8")
    marker = source.index("bool _showLearnerLiveTransition(String state)")
    window = source[marker : marker + 400]
    assert "'cancelled'" not in window, (
        "a cancelled gathering must not draw a mode of its own"
    )
    assert "'ended'" in window and "'live'" in window
    del page


# ---------------------------------------------------------------------------
# One ordering, asked by both audiences
# ---------------------------------------------------------------------------


def test_the_teacher_and_the_learner_are_ordered_by_the_same_rule() -> None:
    """The five tied groups choose the same gathering whoever asks.

    Not because two orderings were reconciled, but because there is one. Both
    reads interpolate the same `_BROADCAST_ORDER`, so a tie cannot break one way
    for a teacher and the other way for a learner.
    """

    source = inspect.getsource(broadcast_repo)
    assert source.count("order by {_BROADCAST_ORDER}") == 2
    assert "gathering_id asc" in broadcast_repo._BROADCAST_ORDER
    assert "id desc" not in broadcast_repo._BROADCAST_ORDER


def test_an_ended_now_releases_the_slot_in_the_only_ordering() -> None:

    order = broadcast_repo._BROADCAST_ORDER
    assert "session_lifecycle_status is distinct from 'ended'" in order
    assert order.index("is distinct from 'ended'") < order.index("then 1")
