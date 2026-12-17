"""Real schema denial tests complement signed zero-cost fulfillment tests."""

from copy import deepcopy
from uuid import uuid4

import psycopg
from psycopg.types.json import Jsonb
import pytest

from app import db
from backend.tests.test_special_offer_all_member_purchase import (
    _buy_course,
    _current_member,
    _session,
    _setup,
)

pytestmark = pytest.mark.anyio("asyncio")


@pytest.mark.parametrize(
    "case",
    [
        "missing_composition",
        "missing_quote",
        "legacy_generation",
        "negative",
        "subscription_zero",
        "course_zero",
        "wrong_buyer",
        "wrong_offer",
        "wrong_arithmetic",
        "negative_waiver",
        "large_waiver",
        "no_total_reduction",
        "missing_frozen_minimum",
        "waiver_reaches_frozen_minimum",
    ],
)
async def test_zero_amount_constraint_rejects_missing_or_contradictory_authority(
    monkeypatch, case
):
    h = await _setup(monkeypatch)
    await _current_member(h)
    await _buy_course(h, amount=399000)
    order, _ = await _session(h)
    metadata = deepcopy(order["metadata"])
    composition = metadata["special_offer_composition"]
    quote = composition["price_quote"]
    amount = 0
    order_type, offer_id, course_id = "special_offer", str(h.offer.id), None
    if case == "missing_composition":
        metadata = {}
    elif case == "missing_quote":
        composition.pop("price_quote")
    elif case == "legacy_generation":
        composition["format_version"] = 1
    elif case == "negative":
        amount = -1
    elif case == "subscription_zero":
        order_type, offer_id = "subscription", None
    elif case == "course_zero":
        order_type, offer_id, course_id = "one_off", None, h.courses[0]["course_id"]
    elif case == "wrong_buyer":
        quote["buyer_user_id"] = str(uuid4())
    elif case == "wrong_offer":
        composition["special_offer_id"] = str(uuid4())
    elif case == "wrong_arithmetic":
        quote["deduction_amount_cents"] -= 1
    elif case == "negative_waiver":
        quote["small_balance_credit_amount_cents"] = -1
        quote["deduction_amount_cents"] += 1
    elif case == "large_waiver":
        quote["small_balance_credit_amount_cents"] = 300
        quote["deduction_amount_cents"] -= 300
    elif case == "no_total_reduction":
        quote["package_amount_cents"] = quote["small_balance_credit_amount_cents"] = 0
        quote["deduction_amount_cents"] = 0
    elif case in {"missing_frozen_minimum", "waiver_reaches_frozen_minimum"}:
        quote["small_balance_credit_amount_cents"] = 100
        quote["deduction_amount_cents"] -= 100
        if case == "missing_frozen_minimum":
            quote.pop("provider_minimum_charge_amount_cents")
        else:
            quote["provider_minimum_charge_amount_cents"] = 100
    async with db.pool.connection() as conn:
        with pytest.raises(psycopg.errors.CheckViolation) as rejected:
            async with conn.transaction(force_rollback=True):
                await conn.execute(
                    "INSERT INTO app.orders (id,user_id,special_offer_id,course_id,"
                    "order_type,amount_cents,currency,metadata) VALUES (%s,%s,%s,%s,%s,%s,'sek',%s)",
                    (
                        str(uuid4()),
                        h.user["id"],
                        offer_id,
                        course_id,
                        order_type,
                        amount,
                        Jsonb(metadata),
                    ),
                )
        assert rejected.value.diag.constraint_name == "orders_amount_positive_check"
