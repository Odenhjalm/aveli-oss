
from __future__ import annotations

from fractions import Fraction

import pytest

from app.services.operator_canonical_family_offer_preparation_plan_service import (
    _ITO_PRICE_FLOOR_MINOR_UNITS,
    intro_transition_offer_price_minor_units as rule,
)


def test_the_floor_unit_is_a_hundred_major_units_not_a_hundred_minor_units() -> None:

    assert _ITO_PRICE_FLOOR_MINOR_UNITS == 10_000


@pytest.mark.parametrize(
    ("premium_sum_minor", "expected_step_one_minor", "expected_price_minor"),
    [
        (497_800, 398_240, 390_000),
        (497_900, 398_320, 390_000),
        (299_800, 239_840, 230_000),
    ],
)
def test_acceptance_table(
    premium_sum_minor: int,
    expected_step_one_minor: int,
    expected_price_minor: int,
) -> None:
    assert premium_sum_minor * 4 // 5 == expected_step_one_minor
    assert rule(premium_sum_minor) == expected_price_minor


def test_a_price_of_3900_or_39000000_would_be_the_unit_trap() -> None:
    """Guards the two shapes a wrong unit produces for the same family."""

    price = rule(497_800)
    assert price != 3_900, "floored against 100 minor units — a factor of 100 low"
    assert price != 39_000_000, "floored in the wrong direction — a factor of 100 high"
    assert price == 390_000


def test_the_superseded_rule_is_not_what_is_implemented() -> None:

    assert rule(497_800) != 398_240


def test_floor_removes_nothing_when_step_one_is_already_a_whole_hundred() -> None:
    for premium_sum_minor in (500_000, 12_500, 250_000, 1_000_000):
        step_one = premium_sum_minor * 4 // 5
        assert step_one % _ITO_PRICE_FLOOR_MINOR_UNITS == 0
        assert rule(premium_sum_minor) == step_one


def test_zero_boundary_matches_the_amendment_worked_values() -> None:
    """Amendment §3: S = 124 -> 0 (no offer); S = 125 -> 100; S = 126 -> 100."""

    major = 100
    assert rule(124 * major) == 0
    assert rule(125 * major) == 100 * major
    assert rule(126 * major) == 100 * major


def test_zero_is_produced_for_every_sum_below_one_hundred_and_twenty_five_major() -> None:
    for major_units in range(0, 125):
        assert rule(major_units * 100) == 0
    assert rule(125 * 100) > 0


def test_truncating_the_fifth_never_crosses_a_hundred_boundary() -> None:
    """The §3 remainder question, answered by exhaustion rather than argument.

    `* 4 // 5` discards up to 4/5 of a minor unit. If that discard could ever
    drop the value below a hundred-boundary it would cost the learner a whole
    hundred. It cannot: flooring the truncated value equals flooring the exact
    rational for every sum.
    """

    for premium_sum_minor in range(0, 1_000_001):
        exact = Fraction(4 * premium_sum_minor, 5)
        exact_floor = int(exact // _ITO_PRICE_FLOOR_MINOR_UNITS) * _ITO_PRICE_FLOOR_MINOR_UNITS
        assert rule(premium_sum_minor) == exact_floor


def test_sums_not_divisible_by_five_are_handled_and_shown() -> None:
    """The remainder exists; it just never reaches the price."""

    assert 12_346 * 4 % 5 != 0
    assert 12_346 * 4 // 5 == 9_876
    assert rule(12_346) == 0
    assert rule(12_500) == 10_000
    assert rule(12_501) == 10_000


def test_the_discount_is_at_least_twenty_percent_never_less() -> None:
    """Amendment §3's central claim, checked rather than assumed."""

    for premium_sum_minor in range(12_500, 1_000_001, 7):
        price = rule(premium_sum_minor)
        assert price * 5 <= premium_sum_minor * 4


def test_negative_sums_are_rejected_rather_than_floored() -> None:
    with pytest.raises(ValueError):
        rule(-1)
