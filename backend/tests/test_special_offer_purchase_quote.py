from __future__ import annotations

from copy import deepcopy
from importlib import import_module
from uuid import uuid4

import pytest


service = import_module("backend.app.services.special_offer_purchase_quote_service")
USER = "11111111-1111-4111-8111-111111111111"
OFFER = "22222222-2222-4222-8222-222222222222"
COURSE_A = "33333333-3333-4333-8333-333333333333"
COURSE_B = "44444444-4444-4444-8444-444444444444"
COURSE_C = "55555555-5555-4555-8555-555555555555"
ORDER = "66666666-6666-4666-8666-666666666666"
BASE = dict(
    user_id=USER,
    special_offer_id=OFFER,
    package_amount_cents=399000,
    currency="sek",
    provider_environment="live",
    included_membership_days=0,
    courses=[
        {"course_id": COURSE_A, "course_title": "Första kursen"},
        {"course_id": COURSE_B, "course_title": "Andra kursen"},
        {"course_id": COURSE_C, "course_title": "Tredje kursen"},
    ],
)


def _order(*, course_id=COURSE_A, amount=149000, order_id=ORDER):
    return {
        "id": order_id,
        "user_id": USER,
        "course_id": course_id,
        "order_type": "one_off",
        "status": "paid",
        "currency": "sek",
        "amount_cents": amount,
        "provider": "stripe",
        "provider_environment": "live",
        "provider_payment_reference": f"pi_{order_id}",
        "payments": [
            {
                "id": f"payment_{order_id}",
                "order_id": order_id,
                "status": "paid",
                "provider": "stripe",
                "provider_environment": "live",
                "provider_reference": f"pi_{order_id}",
                "amount_cents": amount,
                "currency": "sek",
                "raw_payload": {},
            }
        ],
    }


def _quote(**changes):
    return service.build_special_offer_purchase_quote(**{**BASE, **changes})


@pytest.mark.parametrize("user_id,membership_days", [(None, 30), (USER, 30), (USER, 0)])
def test_all_membership_paths_have_same_package_price(user_id, membership_days):
    quote = _quote(user_id=user_id, included_membership_days=membership_days)
    assert quote["package_amount_cents"] == quote["payable_amount_cents"] == 399000
    assert quote["deduction_amount_cents"] == quote["owned_course_count"] == 0
    assert quote["included_membership_days"] == membership_days


def test_partial_owner_gets_actual_paid_amount_with_clear_public_breakdown():
    quote = _quote(owned_course_ids=[COURSE_A], purchase_rows=[_order()])
    assert quote["deduction_amount_cents"] == 149000
    assert quote["payable_amount_cents"] == 250000
    assert quote["formatted_package_price"] == "3 990 kr"
    assert quote["formatted_deduction"] == "1 490 kr"
    assert quote["formatted_payable_price"] == "2 500 kr"
    assert quote["owned_courses"] == [
        {
            "course_id": COURSE_A,
            "course_title": "Första kursen",
            "paid_amount_cents": 149000,
            "deduction_amount_cents": 149000,
        }
    ]
    public = service.public_price_quote(quote)
    assert public["quote_id"] == quote["quote_id"]
    assert not {"buyer_user_id", "payment_evidence"} & public.keys()
    assert "payment_" not in str(public)
    assert public["owned_courses"][0]["formatted_paid_amount"] == "1 490 kr"
    assert public["owned_courses"][0]["formatted_deduction"] == "1 490 kr"
    assert public["owned_courses"][0]["allocation_note"] is None
    service.validate_purchase_quote(quote)  # Display enrichment never changes the freeze.


def test_multiple_paid_courses_are_summed_once_and_capped_without_surcharge():
    order_a = _order(amount=300000)
    order_a["payments"].append({**order_a["payments"][0], "id": "duplicate_event"})
    order_b = _order(course_id=COURSE_B, amount=150000, order_id="order_b")
    quote = _quote(
        owned_course_ids=[COURSE_A, COURSE_A, COURSE_B],
        purchase_rows=[order_a, order_a, order_b],
        included_membership_days=30,
    )
    assert quote["owned_course_count"] == 2
    assert quote["deduction_amount_cents"] == 399000
    assert quote["payable_amount_cents"] == 0
    assert quote["included_membership_days"] == 30
    assert quote["all_courses_owned"] is False
    public = service.public_price_quote(quote)
    assert public["owned_courses"][1]["formatted_paid_amount"] == "1 500 kr"
    assert public["owned_courses"][1]["formatted_deduction"] == "990 kr"


def test_same_course_never_gets_more_than_one_historical_purchase_credit():
    quote = _quote(
        owned_course_ids=[COURSE_A],
        purchase_rows=[_order(amount=49000), _order(amount=149000, order_id="other")],
    )
    assert quote["deduction_amount_cents"] == 149000
    assert len(quote["payment_evidence"]) == 1


def test_same_provider_payment_cannot_fund_two_different_course_orders():
    first = _order()
    second = _order(course_id=COURSE_B, order_id="ambiguous-other-order")
    second["provider_payment_reference"] = first["provider_payment_reference"]
    second["payments"][0]["provider_reference"] = first["provider_payment_reference"]
    quote = _quote(
        owned_course_ids=[COURSE_A, COURSE_B],
        purchase_rows=[first, second],
    )
    assert quote["deduction_amount_cents"] == 0
    assert quote["owned_course_count"] == 2


@pytest.mark.parametrize(
    "remainder,waiver,payable",
    [
        (1, 1, 0),
        (100, 100, 0),
        (299, 299, 0),
        (300, 0, 300),
        (301, 0, 301),
    ],
)
def test_small_sek_remainder_after_owned_course_credit_is_waived(
    remainder, waiver, payable
):
    prior_amount = BASE["package_amount_cents"] - remainder
    quote = _quote(
        owned_course_ids=[COURSE_A], purchase_rows=[_order(amount=prior_amount)]
    )
    assert quote["deduction_amount_cents"] == prior_amount
    assert quote["small_balance_credit_amount_cents"] == waiver
    assert quote["payable_amount_cents"] == payable
    assert (
        sum(row["deduction_amount_cents"] for row in quote["owned_courses"])
        == prior_amount
    )
    assert quote["formatted_small_balance_credit"] == service._format_price(
        waiver, "sek"
    )
    service.validate_purchase_quote(quote)


def test_small_balance_waiver_also_covers_small_base_price_in_supported_currency():
    quote = _quote(package_amount_cents=299)
    assert quote["small_balance_credit_amount_cents"] == 299
    assert quote["payable_amount_cents"] == 0
    order = _order(amount=BASE["package_amount_cents"] - 100)
    order["currency"] = order["payments"][0]["currency"] = "eur"
    quote = _quote(currency="eur", owned_course_ids=[COURSE_A], purchase_rows=[order])
    assert quote["small_balance_credit_amount_cents"] == 0
    assert quote["payable_amount_cents"] == 100


def test_all_owned_is_explicit_even_when_access_was_gifted():
    quote = _quote(owned_course_ids=[COURSE_A, COURSE_B, COURSE_C])
    assert quote["all_courses_owned"] is True
    assert quote["owned_course_count"] == 3
    assert quote["deduction_amount_cents"] == 0


def test_frozen_provider_minimum_survives_future_pricing_configuration(monkeypatch):
    quote = _quote(package_amount_cents=299)
    assert quote["provider_minimum_charge_amount_cents"] == 300
    monkeypatch.setattr(service, "SEK_MINIMUM_CHARGE_CENTS", 100)
    service.validate_purchase_quote(quote)
    assert quote["small_balance_credit_amount_cents"] == 299
    assert _quote(package_amount_cents=299)["payable_amount_cents"] == 299


@pytest.mark.parametrize(
    "mutation",
    [
        lambda o: o.update(status="refunded"),
        lambda o: o.update(status="pending"),
        lambda o: o.update(user_id=OFFER),
        lambda o: o.update(currency="eur"),
        lambda o: o.update(provider_payment_reference="pi_other"),
        lambda o: o["payments"][0].update(status="refunded"),
        lambda o: o["payments"][0].update(currency="eur"),
        lambda o: o["payments"][0].update(provider_environment="test"),
        lambda o: o["payments"][0].update(order_id="other"),
        lambda o: o["payments"][0].update(amount_cents=1),
        lambda o: o["payments"][0].update(raw_payload={"amount_refunded": 100}),
        lambda o: o.update(payments=[]),
    ],
)
def test_noncanonical_or_refunded_payments_never_become_credit(mutation):
    order = _order()
    mutation(order)
    quote = _quote(owned_course_ids=[COURSE_A], purchase_rows=[order])
    assert quote["deduction_amount_cents"] == 0
    assert quote["owned_course_count"] == 1


def test_payment_alone_does_not_prove_current_ownership():
    assert _quote(purchase_rows=[_order()])["deduction_amount_cents"] == 0
    assert (
        _quote(user_id=None, owned_course_ids=[COURSE_A], purchase_rows=[_order()])[
            "deduction_amount_cents"
        ]
        == 0
    )


@pytest.mark.parametrize("kind", ["bundle", "special_offer"])
def test_historical_package_requires_explicit_frozen_course_allocation(kind):
    order = _order(amount=200000)
    order.update(
        order_type=kind, course_id=None, purchased_course_ids=[COURSE_A, COURSE_B]
    )
    assert (
        _quote(owned_course_ids=[COURSE_A], purchase_rows=[order])[
            "deduction_amount_cents"
        ]
        == 0
    )

    order["metadata"] = {
        "course_payment_allocations": [
            {"course_id": COURSE_A, "paid_amount_cents": 90000, "currency": "sek"},
            {"course_id": COURSE_B, "paid_amount_cents": 98000, "currency": "sek"},
        ]
    }
    quote = _quote(owned_course_ids=[COURSE_A], purchase_rows=[order])
    assert quote["deduction_amount_cents"] == 90000
    assert quote["payable_amount_cents"] == 309000
    order["metadata"]["course_payment_allocations"][0]["paid_amount_cents"] = 300000
    assert (
        _quote(owned_course_ids=[COURSE_A], purchase_rows=[order])[
            "deduction_amount_cents"
        ]
        == 0
    )


def test_historical_content_bundle_uses_actual_total_and_immutable_positions():
    order = _order(amount=200001)
    order.update(
        order_type="bundle",
        course_id=None,
        purchased_course_ids=[COURSE_A, COURSE_B],
        purchase_snapshot=[
            {"course_id": COURSE_B, "position": 2},
            {"course_id": COURSE_A, "position": 1},
        ],
    )
    quote = _quote(owned_course_ids=[COURSE_A], purchase_rows=[order])
    assert quote["deduction_amount_cents"] == 100001
    assert (
        quote["payment_evidence"][0]["allocation_basis"] == "historical_bundle_equal_v1"
    )
    assert "jämnt fördelat" in service.public_price_quote(quote)["owned_courses"][0][
        "allocation_note"
    ]
    service.validate_purchase_quote(quote)


@pytest.mark.anyio("asyncio")
async def test_historical_fixed_offer_credits_only_its_frozen_content_payment(
    monkeypatch,
):
    from app import db
    from app.repositories import orders
    from backend.tests.test_special_offer_fixed_model_transactions import (
        _acquisition,
        _step3_session,
        fulfillment,
    )

    h = await _acquisition(monkeypatch, legacy_composition=True)
    order, session = await _step3_session(h)
    await fulfillment.handle_checkout_session_completion(
        session, "checkout.session.completed"
    )
    old_order = await orders.get_order(order["id"])
    course_id = str(h.offer.courses[0].course_id)
    async with db.pool.connection() as conn:
        quote = await service.read_special_offer_purchase_quote(
            user_id=h.user["id"],
            special_offer_id=str(uuid4()),
            package_amount_cents=30000,
            currency="sek",
            provider_environment="test",
            courses=[{"course_id": course_id}, {"course_id": str(uuid4())}],
            included_membership_days=0,
            conn=conn,
        )
    assert quote["deduction_amount_cents"] == 6900  # 19900 paid, 13000 membership.
    assert quote["payable_amount_cents"] == 23100
    assert (
        quote["payment_evidence"][0]["allocation_basis"]
        == "historical_fixed_content_equal_v1"
    )
    assert "kursdelen" in service.public_price_quote(quote)["owned_courses"][0][
        "allocation_note"
    ]
    assert (await orders.get_order(order["id"]))["metadata"] == old_order["metadata"]
    service.validate_purchase_quote(quote)


def test_quote_identifier_binds_economics_and_identity_but_not_course_copy():
    kwargs = dict(owned_course_ids=[COURSE_A], purchase_rows=[_order()])
    first = _quote(**kwargs)
    copy = deepcopy(BASE["courses"])
    copy[0]["course_title"] = "Uppdaterad titel"
    assert _quote(**kwargs, courses=copy)["quote_id"] == first["quote_id"]
    for changes in [
        {"package_amount_cents": 390000},
        {"included_membership_days": 30},
        {"owned_course_ids": [COURSE_A, COURSE_B]},
        {"user_id": OFFER},
        {"special_offer_id": USER},
        {"currency": "eur"},
    ]:
        assert _quote(**{**kwargs, **changes})["quote_id"] != first["quote_id"]


def test_quote_seen_signed_out_matches_only_while_the_buyer_gets_the_same_deal():
    bought = _quote(included_membership_days=30)
    seen = _quote(user_id=None, included_membership_days=30)["quote_id"]
    assert seen != bought["quote_id"]
    assert service.matches_seen_quote(bought, seen)
    assert service.matches_seen_quote(bought, bought["quote_id"])
    for changes in [
        {"included_membership_days": 0},
        {"package_amount_cents": 390000},
        {"owned_course_ids": [COURSE_A], "purchase_rows": [_order()]},
    ]:
        changed = _quote(**{"included_membership_days": 30, **changes})
        assert not service.matches_seen_quote(changed, seen)
    someone_else = _quote(user_id=OFFER, included_membership_days=30)["quote_id"]
    assert not service.matches_seen_quote(bought, someone_else)


def test_frozen_quote_validation_rejects_changed_price_and_double_credit():
    quote = _quote(owned_course_ids=[COURSE_A], purchase_rows=[_order()])
    service.validate_purchase_quote(quote)
    quote["payable_amount_cents"] -= 1
    with pytest.raises(ValueError):
        service.validate_purchase_quote(quote)
    quote = _quote(owned_course_ids=[COURSE_A], purchase_rows=[_order()])
    quote["owned_courses"].append(quote["owned_courses"][0])
    quote["quote_id"] = service._quote_digest(quote)
    with pytest.raises(ValueError):
        service.validate_purchase_quote(quote)


def test_v2_composition_supplies_future_package_course_payment_evidence():
    order = _order(amount=200000)
    order.update(
        order_type="special_offer", course_id=None, purchased_course_ids=[COURSE_A]
    )
    order["metadata"] = {
        "special_offer_composition": {
            "course_payment_allocations": [
                {"course_id": COURSE_A, "paid_amount_cents": 187000, "currency": "sek"},
            ]
        }
    }
    assert (
        _quote(owned_course_ids=[COURSE_A], purchase_rows=[order])[
            "deduction_amount_cents"
        ]
        == 187000
    )


@pytest.mark.anyio
async def test_anonymous_quote_never_opens_private_connection(monkeypatch):
    def forbidden():
        raise AssertionError("Anonymous quote attempted private ownership query")

    monkeypatch.setattr(service.pool, "connection", forbidden)
    quote = await service.read_special_offer_purchase_quote(**{**BASE, "user_id": None})
    assert quote["payable_amount_cents"] == 399000


@pytest.mark.anyio
async def test_repository_reads_account_bound_ownership_and_payment_history():
    class Cursor:
        def __init__(self):
            self.calls = []

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def execute(self, sql, params):
            self.calls.append((sql, params))

        async def fetchall(self):
            return [{"course_id": COURSE_A}] if len(self.calls) == 1 else [_order()]

    class Connection:
        def __init__(self):
            self.result = Cursor()

        def cursor(self, **kwargs):
            return self.result

    conn = Connection()
    quote = await service.read_special_offer_purchase_quote(**BASE, conn=conn)
    assert quote["payable_amount_cents"] == 250000
    assert len(conn.result.calls) == 2
    assert all(params[0] == USER for _, params in conn.result.calls)
    assert "app.payments" in conn.result.calls[1][0]


@pytest.mark.anyio
async def test_real_postgres_quote_uses_stored_paid_amount_not_current_course_price():
    from app.db import pool

    user_id, teacher_id, course_id, other_course, order_id = [
        str(uuid4()) for _ in range(5)
    ]
    async with pool.connection() as conn:
        async with conn.transaction(force_rollback=True):
            for subject_id, role in [(user_id, "learner"), (teacher_id, "teacher")]:
                await conn.execute(
                    "INSERT INTO app.auth_subjects (user_id,email,role,onboarding_state) "
                    "VALUES (%s,%s,%s,'completed')",
                    (subject_id, f"quote-{subject_id}@example.test", role),
                )
            await conn.execute(
                "INSERT INTO app.courses (id,teacher_id,title,slug,course_group_id,"
                "group_position,visibility,content_ready,required_enrollment_source,price_amount_cents) "
                "VALUES (%s,%s,'Kurs',%s,%s,0,'public',true,'purchase',299000)",
                (course_id, teacher_id, f"quote-{course_id}", str(uuid4())),
            )
            await conn.execute(
                "SELECT app.canonical_create_course_enrollment(%s,%s,%s,'purchase',now())",
                (str(uuid4()), user_id, course_id),
            )
            await conn.execute(
                "INSERT INTO app.orders (id,user_id,course_id,order_type,amount_cents,"
                "currency,status,stripe_payment_intent) VALUES (%s,%s,%s,'one_off',149000,'sek','paid',%s)",
                (order_id, user_id, course_id, f"pi_{order_id}"),
            )
            await conn.execute(
                "INSERT INTO app.payments (order_id,provider,provider_reference,status,"
                "amount_cents,currency,provider_environment) VALUES (%s,'stripe',%s,'paid',149000,'sek','live')",
                (order_id, f"pi_{order_id}"),
            )
            quote = await service.read_special_offer_purchase_quote(
                **{
                    **BASE,
                    "user_id": user_id,
                    "courses": [
                        {"course_id": course_id, "course_title": "Kurs"},
                        {"course_id": other_course, "course_title": "Nästa kurs"},
                    ],
                },
                conn=conn,
            )
            assert quote["owned_course_count"] == 1
            assert quote["deduction_amount_cents"] == 149000
            assert quote["payable_amount_cents"] == 250000
            service.validate_purchase_quote(quote)
