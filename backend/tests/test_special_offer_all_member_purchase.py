"""Current offer purchase paths through real orders, signed events and delivery.

The provider's Session.create is synthetic; account, enrollment, price quote,
order snapshots, payment/event ledger and fulfillment use the local database.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from psycopg.rows import dict_row
import pytest

from app import db
from app.repositories import memberships, orders, payments
from app.routes import stripe_webhooks
from app.schemas.special_offers import SpecialOfferCourse
from app.services import special_offer_acquisition_checkout_service as checkout
from app.services import special_offer_purchase_quote_service as quotes
from app.services import stripe_webhook_special_offer_service as fulfillment
from app.services import subscription_service
from backend.tests import test_special_offer_fixed_model_transactions as harness

pytestmark = pytest.mark.anyio("asyncio")
SECRET = "whsec_example_only"


async def _fresh_buyer():
    user = {"id": str(uuid4()), "email": f"offer-new-{uuid4()}@example.test"}
    async with db.pool.connection() as conn:
        await conn.execute(
            "INSERT INTO auth.users (id,email) VALUES (%s,%s)",
            (user["id"], user["email"]),
        )
        await conn.execute(
            "INSERT INTO app.auth_subjects (user_id,email,role,onboarding_state) "
            "VALUES (%s,%s,'learner','completed') ON CONFLICT (user_id) DO NOTHING",
            (user["id"], user["email"]),
        )
        await conn.commit()
    assert await memberships.get_membership(user["id"]) is None
    return user


async def _setup(monkeypatch, *, amount=399000, new_member=False):
    if new_member:
        monkeypatch.setattr(harness, "_buyer", _fresh_buyer)
    h = await harness._acquisition(monkeypatch, amount=amount)
    authority = checkout.special_offer_checkout_service._load_checkout_authority
    offer, readiness, course_rows = authority.return_value
    second_id = str(uuid4())
    async with db.pool.connection() as conn:
        await conn.execute(
            "INSERT INTO app.courses (id,teacher_id,title,slug,course_group_id,"
            "group_position,visibility,content_ready,required_enrollment_source,price_amount_cents) "
            "VALUES (%s,%s,'Andra kursen',%s,%s,0,'public',true,'purchase',299000)",
            (second_id, str(offer.teacher_id), f"three-path-{second_id}", str(uuid4())),
        )
        await conn.execute(
            "INSERT INTO app.special_offer_courses (special_offer_id,course_id,position) VALUES (%s,%s,2)",
            (str(offer.id), second_id),
        )
        state = (
            await (
                await conn.execute(
                    "SELECT state_hash FROM app.special_offers WHERE id=%s",
                    (str(offer.id),),
                )
            ).fetchone()
        )[0]
        await conn.commit()
    h.offer = offer.model_copy(
        update={
            "state_hash": state,
            "prepared_state_hash": state,
            "courses": [
                *offer.courses,
                SpecialOfferCourse(course_id=UUID(second_id), position=2),
            ],
        }
    )
    h.courses = [
        *course_rows,
        {
            "special_offer_id": str(offer.id),
            "course_id": second_id,
            "position": 2,
            "title": "Andra kursen",
        },
    ]
    authority.return_value = (
        h.offer,
        {**readiness, "state_hash": state, "prepared_state_hash": state},
        h.courses,
    )
    monkeypatch.setattr(fulfillment, "sync_onboarding_state", AsyncMock())
    # Use the test-mode context provided by the acquisition harness.
    h.defer = AsyncMock()
    monkeypatch.setattr(subscription_service, "defer_membership_billing_until", h.defer)
    monkeypatch.setattr(
        stripe_webhooks.stripe_mode, "resolve_stripe_context", lambda: SimpleNamespace()
    )
    monkeypatch.setattr(
        stripe_webhooks.stripe_mode,
        "resolve_webhook_secret",
        lambda *a: (SECRET, "local"),
    )
    return h


async def _current_member(h, source="coupon"):
    now = datetime.now(timezone.utc)
    return await memberships.upsert_membership_record(
        h.user["id"],
        status="active",
        source=source,
        effective_at=now - timedelta(days=2),
        expires_at=now + timedelta(days=90),
        provider="stripe" if source == "purchase" else None,
        provider_customer_id=f"cus_{h.user['id']}" if source == "purchase" else None,
        provider_subscription_id=None,
        canceled_at=None,
        ended_at=None,
    )


async def _buy_course(h, *, index=0, amount=149000):
    course_id = str(h.courses[index]["course_id"])
    async with db.pool.connection() as conn:
        order = await orders.create_order(
            user_id=h.user["id"],
            course_id=course_id,
            bundle_id=None,
            order_type="one_off",
            amount_cents=amount,
            currency="sek",
            conn=conn,
        )
        reference = f"pi_prior_{uuid4().hex}"
        await payments.mark_order_paid(order["id"], payment_intent=reference, conn=conn)
        await payments.record_payment(
            order_id=order["id"],
            provider="stripe",
            provider_reference=reference,
            status="paid",
            amount_cents=amount,
            currency="sek",
            provider_environment="test",
            payload={"livemode": False},
            conn=conn,
        )
        await conn.execute(
            "SELECT app.canonical_create_course_enrollment(%s,%s,%s,'purchase',%s)",
            (
                str(uuid4()),
                h.user["id"],
                course_id,
                datetime.now(timezone.utc) - timedelta(days=10),
            ),
        )
        await conn.commit()
    return (await _enrollments(h))[course_id]


async def _enrollments(h):
    async with db.pool.connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                "SELECT * FROM app.course_enrollments WHERE user_id=%s", (h.user["id"],)
            )
            return {str(row["course_id"]): dict(row) for row in await cur.fetchall()}


async def _quote(h, *, membership_days=0):
    return await quotes.read_special_offer_purchase_quote(
        user_id=h.user["id"],
        special_offer_id=str(h.offer.id),
        package_amount_cents=h.offer.price_amount_cents,
        currency="sek",
        courses=h.courses,
        included_membership_days=membership_days,
        provider_environment="test",
    )


async def _launch(h, *, quote_id=None):
    return await checkout.create_checkout_session(
        None,
        special_offer_id=h.offer.id,
        user=h.user,
        acquisition_intent_id=h.intent_id,
        acquisition_intent_token="step1-synthetic-intent-token",
        expected_quote_id=quote_id,
    )


async def _session(h, *, quote_id=None):
    launch = await _launch(h, quote_id=quote_id)
    order = await orders.get_order(launch.order_id)
    session = {
        "id": launch.session_id,
        "object": "checkout.session",
        "client_reference_id": str(order["id"]),
        "metadata": dict(h.sessions[-1]["request"]["metadata"]),
        "mode": "payment",
        "livemode": False,
        "status": "complete",
        "payment_status": "paid" if order["amount_cents"] else "no_payment_required",
        "amount_total": order["amount_cents"],
        "currency": "sek",
        "payment_intent": f"pi_{uuid4().hex}" if order["amount_cents"] else None,
        "customer": order["stripe_customer_id"],
        "created": int(time.time()),
    }
    return order, session


async def _post_signed(session, *, event_id=None, valid_signature=True):
    event_id = event_id or f"evt_{uuid4().hex}"
    event = {
        "id": event_id,
        "object": "event",
        "type": "checkout.session.completed",
        "livemode": False,
        "data": {"object": session},
    }
    payload = json.dumps(event, separators=(",", ":"))
    timestamp = int(time.time())
    signature = hmac.new(
        SECRET.encode(), f"{timestamp}.{payload}".encode(), hashlib.sha256
    ).hexdigest()
    app = FastAPI()
    app.include_router(stripe_webhooks.router)
    with payments.provider_event_scope(None):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post(
                "/api/stripe/webhook",
                content=payload,
                headers={
                    "stripe-signature": f"t={timestamp},v1={signature if valid_signature else 'forged'}",
                    "content-type": "application/json",
                },
            )
    return response, event_id


async def _assert_delivery(h, order_id):
    order = await orders.get_order(order_id)
    ledger = await payments.get_latest_payment_for_order(order_id)
    assert order["status"] == ledger["status"] == "paid"
    assert ledger["amount_cents"] == order["amount_cents"]
    receipt = order["metadata"]["special_offer_fulfillment"]
    assert receipt["status"] == "fulfilled" and receipt["courses_complete"] is True
    assert set(await _enrollments(h)) == {str(c["course_id"]) for c in h.courses}
    h.defer.assert_not_awaited()
    return order, ledger, receipt


@pytest.mark.parametrize(
    "source", ["coupon", "referral", "invitation", "teacher_manual_grant", "purchase"]
)
async def test_active_members_at_every_source_buy_content_without_membership_changes(
    monkeypatch, source
):
    h = await _setup(monkeypatch)
    before = await _current_member(h, source)
    quote = await _quote(h)
    order, session = await _session(h, quote_id=quote["quote_id"])
    composition = order["metadata"]["special_offer_composition"]
    assert composition["format_version"] == 2
    assert composition["buyer_class"] == "CURRENT_MEMBER"
    assert composition["membership_grant"] is False
    assert composition["content_component_minor"] == 399000
    response, _ = await _post_signed(session)
    assert response.status_code == 200, response.text
    await _assert_delivery(h, order["id"])
    assert await memberships.get_membership(h.user["id"]) == before


@pytest.mark.parametrize(
    "new_member", [False, True], ids=["nyfiken", "anonymous_registers"]
)
async def test_nonmember_gets_same_price_and_one_month_after_signed_settlement(
    monkeypatch, new_member
):
    h = await _setup(monkeypatch, new_member=new_member)
    quote = await _quote(h, membership_days=30)
    order, session = await _session(h, quote_id=quote["quote_id"])
    composition = order["metadata"]["special_offer_composition"]
    assert composition["buyer_class"] == (
        "NEW_MEMBER" if new_member else "FREE_NYFIKEN"
    )
    assert composition["price_quote"]["included_membership_days"] == 30
    assert composition["total_amount_minor"] == 399000
    before = datetime.now(timezone.utc)
    response, event_id = await _post_signed(session)
    assert response.status_code == 200, response.text
    settled, _, receipt = await _assert_delivery(h, order["id"])
    after = await memberships.get_membership(h.user["id"])
    assert before <= after["effective_at"] <= datetime.now(timezone.utc)
    assert after["expires_at"] - after["effective_at"] == timedelta(days=30)
    assert after["provider_subscription_id"] is None
    assert receipt["membership_delivered"] is True
    repeated, _ = await _post_signed(session, event_id=event_id)
    assert repeated.status_code == 200, repeated.text
    assert await memberships.get_membership(h.user["id"]) == after
    assert (await orders.get_order(order["id"]))["metadata"][
        "special_offer_fulfillment"
    ] == settled["metadata"]["special_offer_fulfillment"]


async def test_partial_paid_owner_sees_discount_and_checkout_delivers_only_missing_access(
    monkeypatch,
):
    h = await _setup(monkeypatch)
    await _current_member(h)
    previous = await _buy_course(h, amount=149000)
    quote = await _quote(h)
    assert quote["deduction_amount_cents"] == 149000
    assert quote["payable_amount_cents"] == 250000
    order, session = await _session(h, quote_id=quote["quote_id"])
    assert (
        h.sessions[0]["request"]["line_items"][0]["price_data"]["unit_amount"] == 250000
    )
    assert order["amount_cents"] == session["amount_total"] == 250000
    assert (
        order["metadata"]["special_offer_composition"]["price_quote"]["quote_id"]
        == quote["quote_id"]
    )
    response, event_id = await _post_signed(session)
    assert response.status_code == 200, response.text
    _, _, receipt = await _assert_delivery(h, order["id"])
    assert (await _enrollments(h))[str(previous["course_id"])] == previous
    repeated, _ = await _post_signed(session, event_id=event_id)
    assert repeated.status_code == 200, repeated.text
    assert (await orders.get_order(order["id"]))["metadata"][
        "special_offer_fulfillment"
    ] == receipt
    async with db.pool.connection() as conn:
        count = (
            await (
                await conn.execute(
                    "SELECT count(*) FROM app.payments WHERE order_id=%s",
                    (order["id"],),
                )
            ).fetchone()
        )[0]
    assert count == 1


async def test_changed_quote_is_rejected_before_stripe_and_before_pending_order(
    monkeypatch,
):
    h = await _setup(monkeypatch)
    await _current_member(h)
    old_quote = await _quote(h)
    await _buy_course(h)
    with pytest.raises(
        checkout.special_offer_checkout_service.SpecialOfferCheckoutError
    ) as error:
        await _launch(h, quote_id=old_quote["quote_id"])
    assert error.value.error_code == "special_offer_quote_changed"
    assert h.sessions == []
    assert not [
        o
        for o in await orders.list_user_orders(h.user["id"])
        if o["order_type"] == "special_offer"
    ]


def _signed_out_quote_id(h):
    return quotes.build_special_offer_purchase_quote(
        user_id=None,
        special_offer_id=str(h.offer.id),
        package_amount_cents=h.offer.price_amount_cents,
        currency="sek",
        courses=h.courses,
        included_membership_days=30,
        provider_environment="test",
    )["quote_id"]


@pytest.mark.parametrize(
    "new_member", [False, True], ids=["nyfiken", "anonymous_registers"]
)
async def test_buyer_who_saw_the_price_signed_out_goes_straight_to_checkout(
    monkeypatch, new_member
):
    h = await _setup(monkeypatch, new_member=new_member)
    own_quote = await _quote(h, membership_days=30)
    seen = _signed_out_quote_id(h)
    assert seen != own_quote["quote_id"]
    order, session = await _session(h, quote_id=seen)
    assert order["amount_cents"] == session["amount_total"] == 399000
    assert (
        order["metadata"]["special_offer_composition"]["price_quote"]["quote_id"]
        == own_quote["quote_id"]
    )


async def test_member_who_saw_the_price_signed_out_is_shown_the_difference(
    monkeypatch,
):
    h = await _setup(monkeypatch)
    await _current_member(h)
    with pytest.raises(
        checkout.special_offer_checkout_service.SpecialOfferCheckoutError
    ) as error:
        await _launch(h, quote_id=_signed_out_quote_id(h))
    assert error.value.error_code == "special_offer_quote_changed"
    assert h.sessions == []


async def test_course_credit_found_after_signing_in_is_shown_before_checkout(
    monkeypatch,
):
    h = await _setup(monkeypatch)
    await _buy_course(h)
    with pytest.raises(
        checkout.special_offer_checkout_service.SpecialOfferCheckoutError
    ) as error:
        await _launch(h, quote_id=_signed_out_quote_id(h))
    assert error.value.error_code == "special_offer_quote_changed"
    assert h.sessions == []


async def test_refunded_credited_course_is_not_regranted_by_later_package_settlement(
    monkeypatch,
):
    h = await _setup(monkeypatch)
    await _current_member(h)
    previous = await _buy_course(h, amount=149000)
    order, session = await _session(h, quote_id=(await _quote(h))["quote_id"])
    async with db.pool.connection() as conn:
        # Represent the settled refund/revocation after the package was frozen.
        await conn.execute(
            "UPDATE app.orders SET status='refunded' WHERE user_id=%s AND course_id=%s",
            (h.user["id"], previous["course_id"]),
        )
        await conn.execute(
            "DELETE FROM app.course_enrollments WHERE id=%s", (previous["id"],)
        )
        await conn.commit()
    response, _ = await _post_signed(session)
    assert response.status_code == 200, response.text
    granted = await _enrollments(h)
    assert set(granted) == {str(h.courses[1]["course_id"])}
    settled = await orders.get_order(order["id"])
    assert settled["metadata"]["special_offer_fulfillment"]["status"] == "fulfilled"
    assert settled["amount_cents"] == 250000


async def test_all_owned_prevents_duplicate_checkout(monkeypatch):
    h = await _setup(monkeypatch)
    await _current_member(h)
    await _buy_course(h, index=0)
    await _buy_course(h, index=1)
    assert (await _quote(h))["all_courses_owned"] is True
    with pytest.raises(
        checkout.special_offer_checkout_service.SpecialOfferCheckoutError
    ) as error:
        await _launch(h)
    assert error.value.error_code == "special_offer_already_owned"
    assert h.sessions == []


@pytest.mark.parametrize(
    "prior_amount,waiver", [(399000, 0), (450000, 0), (398900, 100)]
)
@pytest.mark.parametrize("current_member", [True, False], ids=["member", "nyfiken"])
async def test_zero_cost_or_waived_remainder_delivers_via_no_payment_required(
    monkeypatch, prior_amount, waiver, current_member
):
    h = await _setup(monkeypatch)
    if current_member:
        await _current_member(h)
    await _buy_course(h, amount=prior_amount)
    quote = await _quote(h, membership_days=0 if current_member else 30)
    assert quote["payable_amount_cents"] == 0
    assert quote["small_balance_credit_amount_cents"] == waiver
    order, session = await _session(h, quote_id=quote["quote_id"])
    assert h.sessions[0]["request"]["line_items"][0]["price_data"]["unit_amount"] == 0
    assert session["payment_intent"] is None
    response, _ = await _post_signed(session)
    assert response.status_code == 200, response.text
    settled, ledger, receipt = await _assert_delivery(h, order["id"])
    assert settled["amount_cents"] == ledger["amount_cents"] == 0
    assert settled["stripe_payment_intent"] is None
    assert ledger["provider_reference"] == session["id"]
    assert receipt["membership_delivered"] is (not current_member)
    if not current_member:
        after = await memberships.get_membership(h.user["id"])
        assert after["expires_at"] - after["effective_at"] == timedelta(days=30)


@pytest.mark.parametrize("buyer", ["member", "nyfiken", "anonymous_registers"])
async def test_low_advertised_price_without_prior_credit_is_waived_for_every_buyer(
    monkeypatch, buyer
):
    h = await _setup(monkeypatch, amount=299, new_member=buyer == "anonymous_registers")
    current_member = buyer == "member"
    before = await _current_member(h) if current_member else None
    quote = await _quote(h, membership_days=0 if current_member else 30)
    assert quote["package_amount_cents"] == 299
    assert quote["owned_course_count"] == quote["deduction_amount_cents"] == 0
    assert quote["small_balance_credit_amount_cents"] == 299
    assert quote["payable_amount_cents"] == 0
    order, session = await _session(h, quote_id=quote["quote_id"])
    assert h.sessions[0]["request"]["line_items"][0]["price_data"]["unit_amount"] == 0
    assert session["payment_intent"] is None
    response, event_id = await _post_signed(session)
    assert response.status_code == 200, response.text
    settled, ledger, receipt = await _assert_delivery(h, order["id"])
    assert settled["amount_cents"] == ledger["amount_cents"] == 0
    assert settled["stripe_payment_intent"] is None
    assert ledger["provider_reference"] == session["id"]
    assert receipt["membership_delivered"] is (not current_member)
    after = await memberships.get_membership(h.user["id"])
    if current_member:
        assert after == before
    else:
        assert after["expires_at"] - after["effective_at"] == timedelta(days=30)
    repeated, _ = await _post_signed(session, event_id=event_id)
    assert repeated.status_code == 200, repeated.text
    assert await memberships.get_membership(h.user["id"]) == after


@pytest.mark.parametrize("tamper", ["amount", "snapshot", "signature"])
async def test_untrusted_or_contradictory_completion_cannot_deliver(
    monkeypatch, tamper
):
    h = await _setup(monkeypatch)
    await _current_member(h)
    order, session = await _session(h)
    if tamper == "amount":
        session["amount_total"] -= 100
    elif tamper == "snapshot":
        session["metadata"]["snapshot_signature"] = "f" * 64
    response, _ = await _post_signed(session, valid_signature=tamper != "signature")
    assert response.status_code == 400, response.text
    assert (await orders.get_order(order["id"]))["status"] == "pending"
    assert await payments.get_latest_payment_for_order(order["id"]) is None
    assert await _enrollments(h) == {}
