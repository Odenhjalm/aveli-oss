
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import psycopg
import pytest
import stripe

from app import db
from app.repositories import acquisition_intents, memberships, orders, payments
from app.repositories import checkout_attempts as attempts_repo
from app.schemas.special_offers import SpecialOfferCourse, SpecialOfferRead
from app.services import acquisition_intent_service, membership_tier_election_service
from app.services import intro_completion_special_offer_checkout_eligibility as intro_window
from app.services import special_offer_acquisition_checkout_service as checkout
from app.services import stripe_webhook_special_offer_service as fulfillment
from app.utils.membership_status import is_membership_row_active

pytestmark = pytest.mark.anyio("asyncio")

AMOUNT = 39900
CheckoutError = checkout.special_offer_checkout_service.SpecialOfferCheckoutError


async def _buyer() -> dict[str, str]:
    user = {"id": str(uuid4()), "email": f"stale-attempt-{uuid4()}@example.test"}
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
    await membership_tier_election_service.elect_tier(user["id"], "free")
    row = await memberships.get_membership(user["id"])
    assert row["source"] == "free" and is_membership_row_active(row)
    return user


class FakeStripe:
    """Checkout Sessions as Stripe keeps them: open until `expires_at`, then
    expired; `expire` ends an open one and refuses anything else."""

    def __init__(self) -> None:
        self.sessions: dict[str, dict] = {}
        self.calls: list[tuple[str, str]] = []
        self.unreachable = False

    def create(self, **kwargs):
        now = datetime.now(timezone.utc)
        session = {
            "id": f"cs_{uuid4().hex}",
            "url": f"https://checkout.example.test/{uuid4().hex}",
            "created": int(now.timestamp()),
            "expires_at": int((now + timedelta(hours=24)).timestamp()),
            "status": "open",
            "payment_status": "unpaid",
            "client_reference_id": kwargs.get("client_reference_id"),
            "request": kwargs,
        }
        self.sessions[session["id"]] = session
        self.calls.append(("create", session["id"]))
        return session

    def _current(self, session_id: str) -> dict:
        session = self.sessions[session_id]
        if session["status"] == "open" and session["expires_at"] <= datetime.now(
            timezone.utc
        ).timestamp():
            session["status"] = "expired"
        return dict(session)

    def retrieve(self, session_id, *args, **kwargs):
        self.calls.append(("retrieve", session_id))
        if self.unreachable:
            raise stripe.error.APIConnectionError("synthetic outage")
        return self._current(session_id)

    def expire(self, session_id, *args, **kwargs):
        self.calls.append(("expire", session_id))
        if self.unreachable:
            raise stripe.error.APIConnectionError("synthetic outage")
        if self._current(session_id)["status"] != "open":
            raise stripe.error.InvalidRequestError("not open", "session")
        self.sessions[session_id]["status"] = "expired"
        return self._current(session_id)

    def kinds(self) -> list[str]:
        return [kind for kind, _ in self.calls]


def _intro_eligibility(user_id: str, offer_id: str):
    """One validated intro window of this learner for this offer."""
    eligibility_id, group_id, binding_id = (str(uuid4()) for _ in range(3))
    now = datetime.now(timezone.utc).replace(microsecond=0)
    starts_at, ends_at = now - timedelta(days=1), now + timedelta(days=6)
    metadata = {
        "source_authority": intro_window.SOURCE_AUTHORITY,
        "eligibility_id": eligibility_id,
        "eligibility_state": "active",
        "eligibility_action_status": "unavailable",
        "eligibility_started_at": starts_at.isoformat(),
        "eligibility_ends_at": ends_at.isoformat(),
        "eligibility_validation_timestamp": now.isoformat(),
        "eligibility_user_id": user_id,
        "eligibility_special_offer_id": offer_id,
        "eligibility_source_authority": intro_window.ELIGIBILITY_SOURCE_AUTHORITY,
        "course_group_id": group_id,
        "premium_offer_family_binding_id": binding_id,
        "offer_config_id": "intro_completion_offer_v1",
        "eligibility_offer_config_id": "intro_completion_offer_v1",
        "eligibility_campaign_id": "intro-completion-v1",
        "campaign_id": "intro-completion-v1",
    }
    return intro_window.ValidatedIntroCompletionCheckoutEligibility(
        eligibility_id=eligibility_id,
        user_id=user_id,
        special_offer_id=offer_id,
        course_group_id=group_id,
        premium_offer_family_binding_id=binding_id,
        eligibility_source_authority=intro_window.ELIGIBILITY_SOURCE_AUTHORITY,
        package_id=None,
        offer_config_id="intro_completion_offer_v1",
        campaign_id="intro-completion-v1",
        eligibility_started_at=starts_at,
        eligibility_ends_at=ends_at,
        validation_timestamp=now,
        state="active",
        action_status="unavailable",
        metadata=metadata,
    )


async def _world(monkeypatch, *, offer_class: str = "teacher_authored"):
    """An offer with one course, a free buyer and a fake Stripe.

    `replace_price()` does what the 22/9 replacement did in production: the
    teacher's text changes the state hash, and the next prepare mints a new
    Stripe price with the same amount. For an intro offer, `open_window()`
    gives the learner a new validated window.
    """
    user = await _buyer()
    offer_id, course_id, teacher_id, family_id = (str(uuid4()) for _ in range(4))
    intro = offer_class == "intro_transition"
    async with db.pool.connection() as conn:
        await conn.execute(
            "INSERT INTO app.auth_subjects (user_id,email,role,onboarding_state) "
            "VALUES (%s,%s,'teacher','completed')",
            (teacher_id, f"stale-attempt-teacher-{teacher_id}@example.test"),
        )
        await conn.execute(
            "INSERT INTO app.courses (id,teacher_id,title,slug,course_group_id,"
            "group_position,visibility,content_ready,required_enrollment_source) "
            "VALUES (%s,%s,'Paketkurs',%s,%s,0,'public',true,'purchase')",
            (course_id, teacher_id, f"stale-attempt-{course_id}", family_id),
        )
        await conn.execute(
            "INSERT INTO app.special_offers (id,teacher_id,price_amount_cents,"
            "price_currency,product_title,product_description,offer_class,"
            "course_group_id,generation_ordinal) "
            "VALUES (%s,%s,%s,'sek','Paket','En kurs',%s,%s,%s)",
            (
                offer_id,
                teacher_id,
                AMOUNT,
                offer_class,
                family_id if intro else None,
                1 if intro else None,
            ),
        )
        await conn.execute(
            "INSERT INTO app.special_offer_courses (special_offer_id,course_id,position) "
            "VALUES (%s,%s,1)",
            (offer_id, course_id),
        )
        cursor = await conn.execute(
            "SELECT state_hash FROM app.special_offers WHERE id=%s", (offer_id,)
        )
        state_hash = (await cursor.fetchone())[0]
        await conn.commit()

    current = {
        "price_id": f"price_{offer_id}_first",
        "state_hash": state_hash,
        "window": _intro_eligibility(user["id"], offer_id) if intro else None,
    }

    def authority():
        from backend.tests.test_special_offer_acquisition_checkout import _readiness

        offer = SpecialOfferRead(
            id=UUID(offer_id),
            teacher_id=UUID(teacher_id),
            price_amount_cents=AMOUNT,
            price_currency="sek",
            product_title="Paket",
            product_description="En kurs",
            state_hash=current["state_hash"],
            prepared_state_hash=current["state_hash"],
            stripe_product_id=f"prod_{offer_id}",
            active_stripe_price_id=current["price_id"],
            sellable=True,
            lifecycle_status="active",
            offer_class=offer_class,
            courses=[SpecialOfferCourse(course_id=UUID(course_id), position=1)],
        )
        readiness = {
            **_readiness(),
            "special_offer_id": offer_id,
            "teacher_id": teacher_id,
            "price_amount_cents": AMOUNT,
            "price_currency": "sek",
            "state_hash": current["state_hash"],
            "prepared_state_hash": current["state_hash"],
            "stripe_product_id": offer.stripe_product_id,
            "active_stripe_price_id": current["price_id"],
        }
        rows = [
            {
                "special_offer_id": offer_id,
                "course_id": course_id,
                "position": 1,
                "title": "Paketkurs",
            }
        ]
        return offer, readiness, rows

    async def load_checkout_authority(*args, **kwargs):
        return authority()

    monkeypatch.setattr(
        checkout.special_offer_checkout_service,
        "_load_checkout_authority",
        load_checkout_authority,
    )
    monkeypatch.setattr(
        acquisition_intent_service, "_assert_public_offer_available", AsyncMock()
    )
    monkeypatch.setattr(
        checkout.special_offer_checkout_service.special_offer_checkout_availability.settings,
        "special_offer_checkout_enabled",
        True,
    )
    # A real test-mode context: the account guard checks the mode
    # by enum identity and the sk_test_ prefix, and refused the former
    # SimpleNamespace before any Stripe call.
    monkeypatch.setattr(
        checkout.special_offer_checkout_service,
        "_require_stripe_context",
        lambda: checkout.special_offer_checkout_service.stripe_mode.StripeContext(
            secret_key="sk_test_synthetic",
            secret_source="unit_test",
            mode=checkout.special_offer_checkout_service.stripe_mode.StripeMode.test,
        ),
    )
    monkeypatch.setattr(
        checkout.stripe_customers_service,
        "ensure_customer_id",
        AsyncMock(return_value=f"cus_{user['id']}"),
    )
    fake = FakeStripe()
    monkeypatch.setattr('app.stripe_client_facade.checkout.Session.create', fake.create)
    monkeypatch.setattr('app.stripe_client_facade.checkout.Session.retrieve', fake.retrieve)
    monkeypatch.setattr('app.stripe_client_facade.checkout.Session.expire', fake.expire)

    if intro:
        # The window's own lookups are other tests' business; here the
        # checkout receives whichever window is open now, or none.
        async def intro_authority(**kwargs):
            if current["window"] is None:
                raise checkout.IntroWindowNotOpenError()
            return checkout._IntroCheckoutAuthority(validated=current["window"])

        async def revalidate(**kwargs):
            assert kwargs["eligibility_id"] == current["window"].eligibility_id
            return current["window"]

        monkeypatch.setattr(checkout, "_intro_authority_for_checkout", intro_authority)
        monkeypatch.setattr(
            checkout.intro_checkout_eligibility,
            "validate_checkout_eligibility",
            revalidate,
        )

    async def new_intent() -> tuple[str, str]:
        """Every press of the buy button creates its own intent."""
        intent_id, token = str(uuid4()), f"stale-attempt-token-{uuid4().hex}"
        await acquisition_intents.create_intent(
            intent_id=intent_id,
            offer_id=offer_id,
            package_id=offer_id,
            campaign_id=None,
            referrer_user_id=None,
            anonymous_token_hash=acquisition_intent_service._hash_token(token),
            user_id=None,
            originating_path=f"/offers/{offer_id}",
            destination_path=f"/offers/{offer_id}",
            status="created",
            expires_at=datetime.now(timezone.utc) + timedelta(days=30),
        )
        return intent_id, token

    async def launch(intent: tuple[str, str] | None = None):
        intent_id, token = intent or await new_intent()
        return await checkout.create_checkout_session(
            None,
            special_offer_id=UUID(offer_id),
            user=user,
            acquisition_intent_id=intent_id,
            acquisition_intent_token=token,
        )

    async def replace_price():
        async with db.pool.connection() as conn:
            await conn.execute(
                "UPDATE app.special_offers SET product_tagline=%s WHERE id=%s",
                (f"Ny text {uuid4().hex[:6]}", offer_id),
            )
            cursor = await conn.execute(
                "SELECT state_hash FROM app.special_offers WHERE id=%s", (offer_id,)
            )
            new_hash = (await cursor.fetchone())[0]
            await conn.commit()
        assert new_hash != current["state_hash"]
        current["price_id"] = f"price_{offer_id}_{uuid4().hex[:6]}"
        current["state_hash"] = new_hash

    def open_window():
        current["window"] = _intro_eligibility(user["id"], offer_id)
        return current["window"]

    def close_window():
        current["window"] = None

    async def age(attempt_id: str, *, days: int = 7) -> None:
        """The attempt's Stripe session ran out `days` ago, at Stripe too."""
        async with db.pool.connection() as conn:
            cursor = await conn.execute(
                "UPDATE app.checkout_attempts "
                "SET expires_at = now() - make_interval(days => %s), "
                "    provider_created_at = now() - make_interval(days => %s + 1), "
                "    created_at = now() - make_interval(days => %s + 1), "
                "    updated_at = now() - make_interval(days => %s) "
                "WHERE id = %s RETURNING stripe_checkout_id, expires_at",
                (days, days, days, days, attempt_id),
            )
            session_id, expires_at = await cursor.fetchone()
            await conn.commit()
        if session_id in fake.sessions:
            fake.sessions[session_id]["expires_at"] = int(expires_at.timestamp())

    return SimpleNamespace(
        user=user,
        offer_id=offer_id,
        product_key=f"special_offer:{offer_id}:purchase",
        stripe=fake,
        current=current,
        launch=launch,
        new_intent=new_intent,
        replace_price=replace_price,
        open_window=open_window,
        close_window=close_window,
        age=age,
    )


async def _attempts(w) -> list[dict]:
    async with db.pool.connection() as conn:
        async with conn.cursor(row_factory=psycopg.rows.dict_row) as cur:
            await cur.execute(
                "SELECT id::text, state::text, recovery_action::text, order_id::text, "
                "stripe_checkout_id, metadata, superseded_by_attempt_id, updated_at "
                "FROM app.checkout_attempts WHERE user_id=%s AND product_key=%s "
                "ORDER BY created_at, id",
                (w.user["id"], w.product_key),
            )
            return [dict(row) for row in await cur.fetchall()]


async def _set_attempt(attempt_id: str, **columns) -> None:
    assignments = ", ".join(f"{key} = %s" for key in columns)
    async with db.pool.connection() as conn:
        await conn.execute(
            f"UPDATE app.checkout_attempts SET {assignments} WHERE id = %s",
            (*columns.values(), attempt_id),
        )
        await conn.commit()


def _completed(w, launch, order, *, payment_intent: str | None = None) -> dict:
    """The `checkout.session.completed` payload Stripe sends for this session."""
    request = w.stripe.sessions[launch.session_id]["request"]
    return {
        "id": launch.session_id,
        "object": "checkout.session",
        "client_reference_id": str(order["id"]),
        "metadata": dict(request["metadata"]),
        "mode": "payment",
        "livemode": False,
        "status": "complete",
        "payment_status": "paid",
        "amount_total": order["amount_cents"],
        "currency": order["currency"],
        "payment_intent": payment_intent or f"pi_{uuid4().hex}",
        "customer": order["stripe_customer_id"],
        "created": int(datetime.now(timezone.utc).timestamp()),
    }


def _quiet_fulfillment(monkeypatch) -> None:
    monkeypatch.setattr(fulfillment, "sync_onboarding_state", AsyncMock())


# --- the checkout ------------------------------------------------------------


async def test_stale_attempt_with_replaced_price_no_longer_blocks_a_new_checkout(
    monkeypatch,
):
    """Alex's offer: the reproduced 409, now a purchase."""
    w = await _world(monkeypatch)
    first = await w.launch()
    (stale,) = await _attempts(w)
    assert stale["state"] == "open" and stale["order_id"] == first.order_id
    await w.age(stale["id"])
    first_order = await orders.get_order(first.order_id)
    await w.replace_price()

    second = await w.launch()

    assert second.order_id != first.order_id
    assert second.session_id != first.session_id
    old, new = await _attempts(w)
    assert old["id"] == stale["id"] and old["state"] == "expired"
    assert old["recovery_action"] == "restart_checkout"
    assert old["metadata"]["checkout_closed"]["reason"] == "past_expiry"
    # Stripe was asked, and said the session had already run out: nothing ended.
    assert old["metadata"]["checkout_closed"]["provider_outcome"] == "expired"
    assert w.stripe.kinds() == ["create", "retrieve", "create"]
    assert new["state"] == "open" and new["order_id"] == second.order_id
    assert new["metadata"]["price_id"] == w.current["price_id"]
    # The old order keeps its frozen terms for a late settlement.
    assert await orders.get_order(first.order_id) == first_order


async def test_expired_attempt_at_an_unchanged_price_is_replaced_not_reused(
    monkeypatch,
):
    """The reproduced order-layer 409: a new press after the session ran out."""
    w = await _world(monkeypatch)
    first = await w.launch()
    (stale,) = await _attempts(w)
    await w.age(stale["id"])

    second = await w.launch()

    assert second.order_id != first.order_id
    assert second.url != first.url
    old, new = await _attempts(w)
    assert old["state"] == "expired" and new["state"] == "open"
    assert (await orders.get_order(first.order_id))["status"] == "pending"
    new_order = await orders.get_order(second.order_id)
    assert new_order["metadata"]["price_id"] == w.current["price_id"]
    assert w.stripe.kinds() == ["create", "retrieve", "create"]


async def test_live_attempt_with_replaced_price_is_ended_at_stripe_before_a_new_one(
    monkeypatch,
):
    w = await _world(monkeypatch)
    first = await w.launch()
    (live,) = await _attempts(w)
    await w.replace_price()

    second = await w.launch()

    assert second.order_id != first.order_id
    # The old session is still payable: it is ended at Stripe, and only then
    # is the new one created. Never two payable sessions at once.
    assert w.stripe.calls == [
        ("create", first.session_id),
        ("retrieve", first.session_id),
        ("expire", first.session_id),
        ("create", second.session_id),
    ]
    assert w.stripe.sessions[first.session_id]["status"] == "expired"
    old, new = await _attempts(w)
    assert old["id"] == live["id"] and old["state"] == "expired"
    assert old["metadata"]["checkout_closed"] == {
        **old["metadata"]["checkout_closed"],
        "reason": "terms_changed",
        "provider_outcome": "expired_by_aveli",
    }
    assert new["state"] == "open" and new["stripe_checkout_id"] == second.session_id


async def test_matching_live_attempt_is_reused_without_a_second_session(monkeypatch):
    w = await _world(monkeypatch)
    intent = await w.new_intent()
    first = await w.launch(intent)

    again = await w.launch(intent)

    assert (again.order_id, again.session_id, again.url) == (
        first.order_id,
        first.session_id,
        first.url,
    )
    # Stripe is asked whether the saved session can still be paid; it can.
    assert w.stripe.kinds() == ["create", "retrieve"]
    (attempt,) = await _attempts(w)
    assert attempt["state"] == "open" and "checkout_closed" not in attempt["metadata"]


@pytest.mark.parametrize("payment_status", ["paid", "unpaid"])
async def test_completed_previous_session_means_payment_processing_never_a_new_one(
    monkeypatch, caplog, payment_status
):
    w = await _world(monkeypatch)
    first = await w.launch()
    (before,) = await _attempts(w)
    # Completed at Stripe; the webhook has not settled it here yet.
    w.stripe.sessions[first.session_id].update(
        status="complete", payment_status=payment_status
    )
    await w.replace_price()
    caplog.set_level(logging.WARNING, logger=checkout.logger.name)

    with pytest.raises(checkout.CheckoutPaymentProcessingError) as refused:
        await w.launch()

    assert refused.value.error_code == checkout.CHECKOUT_PAYMENT_PROCESSING
    assert refused.value.status_code == 409
    assert "inte betala igen" in refused.value.message
    assert w.stripe.kinds() == ["create", "retrieve"]
    assert await _attempts(w) == [before]
    # An asynchronous payment that may yet fail has a line of its own: nothing
    # handles `async_payment_failed`, so a person has to find this one.
    assert (
        "special_offer_checkout_previous_session_complete_unpaid" in caplog.text
    ) == (payment_status == "unpaid")


async def test_previous_session_paid_between_our_look_and_our_expire(monkeypatch):
    """The buyer pays the old session after Stripe said `open` and before our
    `expire`: Stripe refuses the expire, is asked again, and the answer is a
    payment under way. Never a second session."""
    w = await _world(monkeypatch)
    first = await w.launch()
    (before,) = await _attempts(w)
    await w.replace_price()

    def paid_in_between(session_id, *args, **kwargs):
        w.stripe.calls.append(("expire", session_id))
        w.stripe.sessions[session_id].update(status="complete", payment_status="paid")
        raise stripe.error.InvalidRequestError("not open", "session")

    monkeypatch.setattr('app.stripe_client_facade.checkout.Session.expire', paid_in_between)

    with pytest.raises(checkout.CheckoutPaymentProcessingError):
        await w.launch()

    assert w.stripe.calls == [
        ("create", first.session_id),
        ("retrieve", first.session_id),
        ("expire", first.session_id),
        ("retrieve", first.session_id),
    ]
    assert await _attempts(w) == [before]


async def test_a_session_naming_another_order_is_never_ended(monkeypatch):
    w = await _world(monkeypatch)
    first = await w.launch()
    (before,) = await _attempts(w)
    await w.replace_price()
    w.stripe.sessions[first.session_id]["client_reference_id"] = str(uuid4())

    with pytest.raises(checkout.PreviousCheckoutUnresolvedError):
        await w.launch()

    assert w.stripe.kinds() == ["create", "retrieve"]
    assert w.stripe.sessions[first.session_id]["status"] == "open"
    assert await _attempts(w) == [before]


async def test_attempt_and_order_naming_different_sessions_both_are_ended(
    monkeypatch,
):
    """Two presses at once can leave the attempt and its order on different
    sessions. Both are ended before a new one opens: neither stays payable."""
    w = await _world(monkeypatch)
    first = await w.launch()
    (attempt,) = await _attempts(w)
    other = w.stripe.create(client_reference_id=first.order_id)["id"]
    await _set_attempt(attempt["id"], stripe_checkout_id=other)
    await w.replace_price()

    second = await w.launch()

    assert w.stripe.calls[2:] == [
        ("retrieve", other),
        ("expire", other),
        ("retrieve", first.session_id),
        ("expire", first.session_id),
        ("create", second.session_id),
    ]
    assert w.stripe.sessions[other]["status"] == "expired"
    assert w.stripe.sessions[first.session_id]["status"] == "expired"
    closed, _new = await _attempts(w)
    assert closed["state"] == "expired"
    assert closed["metadata"]["checkout_closed"]["provider_outcome"] == (
        "expired_by_aveli"
    )


async def test_a_closed_attempt_is_never_opened_again(monkeypatch):
    """A press beside this one closes the attempt while this one is creating
    its session: the closed attempt stays closed and no URL is handed out."""
    w = await _world(monkeypatch)
    original = checkout.repositories.set_order_checkout_reference

    async def closed_meanwhile(**kwargs):
        await original(**kwargs)
        await _set_attempt(
            kwargs["metadata_patch"]["checkout_attempt_id"],
            state="expired",
            recovery_action="restart_checkout",
        )

    monkeypatch.setattr(
        checkout.repositories, "set_order_checkout_reference", closed_meanwhile
    )

    with pytest.raises(CheckoutError) as refused:
        await w.launch()

    assert refused.value.error_code == checkout.ACQUISITION_REUSE_CONFLICT
    assert refused.value.status_code == 409
    (attempt,) = await _attempts(w)
    assert attempt["state"] == "expired" and attempt["stripe_checkout_id"] is None


async def test_the_retry_loop_closes_each_attempt_once_and_at_most_two(monkeypatch):
    w = await _world(monkeypatch)
    closed: list[str] = []

    async def close(stale, *, user_id):
        closed.append(str(stale.attempt["id"]))

    monkeypatch.setattr(checkout, "_close_replaceable_attempt", close)
    same = {"id": str(uuid4()), "state": "open"}

    async def the_same_one_again(**kwargs):
        raise checkout._ReplaceableCheckoutAttempt(same, "past_expiry")

    monkeypatch.setattr(checkout, "_open_checkout", the_same_one_again)
    with pytest.raises(CheckoutError) as refused:
        await w.launch()
    assert refused.value.error_code == checkout.ACQUISITION_REUSE_CONFLICT
    assert closed == [same["id"]]

    closed.clear()

    async def always_another(**kwargs):
        raise checkout._ReplaceableCheckoutAttempt({"id": str(uuid4())}, "terms_changed")

    monkeypatch.setattr(checkout, "_open_checkout", always_another)
    with pytest.raises(CheckoutError) as refused:
        await w.launch()
    assert refused.value.error_code == checkout.ACQUISITION_REUSE_CONFLICT
    assert len(closed) == checkout._MAX_CLOSED_ATTEMPTS_PER_CHECKOUT == 2
    assert w.stripe.calls == []


async def test_an_attempt_changed_under_the_close_is_refused_not_guessed(monkeypatch):
    w = await _world(monkeypatch)
    await w.launch()
    (stale,) = await _attempts(w)
    await w.age(stale["id"])
    live_again = datetime.now(timezone.utc) + timedelta(hours=1)

    async def changed_in_between(**kwargs):
        # The compare-and-set finds the attempt changed since it was read:
        # something recorded a live session on it meanwhile.
        await _set_attempt(kwargs["attempt_id"], expires_at=live_again)
        return None

    monkeypatch.setattr(
        checkout.checkout_attempts_repo,
        "close_special_offer_attempt",
        changed_in_between,
    )

    with pytest.raises(CheckoutError) as refused:
        await w.launch()

    assert refused.value.error_code == checkout.ACQUISITION_REUSE_CONFLICT
    assert w.stripe.kinds() == ["create", "retrieve"]
    (after,) = await _attempts(w)
    assert after["state"] == "open" and "checkout_closed" not in after["metadata"]


async def test_a_new_press_while_the_session_is_still_payable_reuses_it(
    monkeypatch,
):
    w = await _world(monkeypatch)
    first_intent = await w.new_intent()
    first = await w.launch(first_intent)
    (attempt,) = await _attempts(w)
    first_order = await orders.get_order(first.order_id)
    second_intent = await w.new_intent()

    again = await w.launch(second_intent)

    assert (again.order_id, again.session_id, again.url) == (
        first.order_id,
        first.session_id,
        first.url,
    )
    assert w.stripe.kinds() == ["create", "retrieve"]
    assert w.stripe.sessions[first.session_id]["status"] == "open"
    assert await _attempts(w) == [attempt]
    # The order keeps the composition frozen under the first press.
    assert await orders.get_order(first.order_id) == first_order
    for intent_id, _token in (first_intent, second_intent):
        intent = await acquisition_intents.get_intent(intent_id)
        assert intent["status"] == "checkout_started"
        assert str(intent["order_id"]) == first.order_id
        assert str(intent["checkout_attempt_id"]) == attempt["id"]


async def test_a_new_press_under_changed_terms_ends_the_old_session_first(
    monkeypatch,
):
    """The same buyer, a new press, but the terms changed between the presses
    (here: the buyer became a paying member, so the package carries no
    membership month): the old order is not reused. Its session, still
    payable, is ended at Stripe before the new one opens, and the old order
    keeps its frozen terms."""
    w = await _world(monkeypatch)
    first = await w.launch()
    (old,) = await _attempts(w)
    first_order = await orders.get_order(first.order_id)
    assert first_order["metadata"]["special_offer_composition"]["membership_grant"]
    await _becomes_paying_member(w.user)

    second = await w.launch()

    assert second.order_id != first.order_id
    assert w.stripe.calls == [
        ("create", first.session_id),
        ("retrieve", first.session_id),
        ("expire", first.session_id),
        ("create", second.session_id),
    ]
    closed, live = await _attempts(w)
    assert closed["id"] == old["id"] and closed["state"] == "expired"
    assert closed["metadata"]["checkout_closed"]["reason"] == "terms_changed"
    assert live["state"] == "open" and live["order_id"] == second.order_id
    assert await orders.get_order(first.order_id) == first_order
    second_order = await orders.get_order(second.order_id)
    assert not second_order["metadata"]["special_offer_composition"]["membership_grant"]


@pytest.mark.parametrize("word", ["expired", "complete", "unreachable"])
async def test_a_saved_link_is_handed_out_only_on_stripes_word(monkeypatch, word):
    """The back button, or the same link a day later: the saved session is
    read at Stripe before it is handed out. Expired at Stripe (before our own
    clock says so): the attempt is replaced and a new session opens. Complete:
    the payment is being processed, never a new session. Unreachable: a clear
    refusal, and nothing new."""
    w = await _world(monkeypatch)
    intent = await w.new_intent()
    first = await w.launch(intent)
    (before,) = await _attempts(w)
    first_order = await orders.get_order(first.order_id)
    if word == "unreachable":
        w.stripe.unreachable = True
    else:
        w.stripe.sessions[first.session_id]["status"] = word

    if word == "expired":
        again = await w.launch(intent)
        assert again.order_id != first.order_id
        assert again.session_id != first.session_id
        # Read once for the link, once more before the attempt is closed.
        assert w.stripe.kinds() == ["create", "retrieve", "retrieve", "create"]
        old, new = await _attempts(w)
        assert old["id"] == before["id"] and old["state"] == "expired"
        assert old["metadata"]["checkout_closed"] == {
            **old["metadata"]["checkout_closed"],
            "reason": "past_expiry",
            "provider_outcome": "expired",
        }
        assert new["state"] == "open" and new["order_id"] == again.order_id
        assert await orders.get_order(first.order_id) == first_order
        return

    expected = (
        checkout.CheckoutPaymentProcessingError
        if word == "complete"
        else checkout.PreviousCheckoutUnresolvedError
    )
    with pytest.raises(expected):
        await w.launch(intent)

    assert w.stripe.kinds() == ["create", "retrieve"]
    assert await _attempts(w) == [before]
    assert await orders.get_order(first.order_id) == first_order


async def test_a_saved_session_naming_another_order_is_never_handed_out(monkeypatch):
    """Stripe says the saved session is open, but it names another order (a
    mis-written reference): it carries that order's amount and buyer, so it
    is never handed out, and nothing new opens."""
    w = await _world(monkeypatch)
    intent = await w.new_intent()
    first = await w.launch(intent)
    (before,) = await _attempts(w)
    w.stripe.sessions[first.session_id]["client_reference_id"] = str(uuid4())

    with pytest.raises(CheckoutError) as refused:
        await w.launch(intent)

    assert refused.value.error_code == (
        checkout.special_offer_checkout_service.CHECKOUT_SESSION_INVALID
    )
    assert refused.value.status_code == 409
    assert w.stripe.kinds() == ["create", "retrieve"]
    assert await _attempts(w) == [before]


async def test_an_order_without_an_attempt_gets_a_new_session_on_its_own_frozen_terms(
    monkeypatch,
):
    w = await _world(monkeypatch)
    first = await w.launch(await w.new_intent())
    (attempt,) = await _attempts(w)
    first_order = await orders.get_order(first.order_id)
    async with db.pool.connection() as conn:
        # The intent's binding and the attempt row go, as if they never were.
        await conn.execute(
            "UPDATE app.acquisition_intents SET status='bound_to_user', "
            "checkout_attempt_id=NULL, order_id=NULL WHERE checkout_attempt_id=%s",
            (attempt["id"],),
        )
        await conn.execute(
            "DELETE FROM app.checkout_attempts WHERE id=%s", (attempt["id"],)
        )
        await conn.commit()
    w.stripe.sessions[first.session_id]["status"] = "expired"

    again = await w.launch(await w.new_intent())

    assert again.order_id == first.order_id
    assert again.session_id != first.session_id
    assert w.stripe.kinds() == ["create", "retrieve", "create"]
    (fresh,) = await _attempts(w)
    assert fresh["id"] != attempt["id"]
    assert fresh["state"] == "open" and fresh["stripe_checkout_id"] == again.session_id
    assert "checkout_closed" not in fresh["metadata"]
    order = await orders.get_order(first.order_id)
    assert order["status"] == "pending"
    assert order["stripe_checkout_id"] == again.session_id
    assert order["metadata"]["replaced_stripe_checkout_id"] == first.session_id
    assert order["metadata"]["checkout_attempt_id"] == fresh["id"]
    assert (
        order["metadata"]["special_offer_composition"]
        == first_order["metadata"]["special_offer_composition"]
    )
    requests = [w.stripe.sessions[s]["request"] for s in (first.session_id, again.session_id)]
    assert requests[0]["idempotency_key"] != requests[1]["idempotency_key"]


async def test_a_new_press_after_a_failed_create_validates_its_own_intent(
    monkeypatch,
):
    w = await _world(monkeypatch)
    first_intent = await w.new_intent()

    def failing_create(**kwargs):
        raise stripe.error.APIConnectionError("synthetic outage")

    monkeypatch.setattr('app.stripe_client_facade.checkout.Session.create', failing_create)
    with pytest.raises(CheckoutError):
        await w.launch(first_intent)
    monkeypatch.setattr('app.stripe_client_facade.checkout.Session.create', w.stripe.create)
    (unknown,) = await _attempts(w)
    assert unknown["state"] == "creation_unknown" and unknown["order_id"]
    async with db.pool.connection() as conn:
        await conn.execute(
            "UPDATE app.acquisition_intents SET created_at = now() - interval '31 days', "
            "expires_at = now() - interval '1 day' WHERE id=%s",
            (first_intent[0],),
        )
        await conn.commit()

    launched = await w.launch(await w.new_intent())

    assert launched.order_id == unknown["order_id"]
    (attempt,) = await _attempts(w)
    assert attempt["id"] == unknown["id"] and attempt["state"] == "open"
    assert attempt["stripe_checkout_id"] == launched.session_id
    assert w.stripe.kinds() == ["create"]




async def test_an_election_the_database_stamped_an_instant_ago_is_a_free_buyer(
    monkeypatch,
):
    w = await _world(monkeypatch)
    repo = checkout.membership_support_repo
    real_facts = repo.read_special_offer_buyer_facts
    real_clock = repo.read_decision_clock
    real_classify = checkout.classify_special_offer_buyer
    seen: dict[str, list] = {"clock": [], "classified_at": [], "restamped": []}

    async def restamped_facts(user_id, *, conn):
        facts = await real_facts(user_id, conn=conn)
        if not seen["restamped"]:
            cursor = await conn.execute(
                "UPDATE app.membership_tier_elections SET elected_at = clock_timestamp() "
                "WHERE user_id = %s RETURNING elected_at",
                (user_id,),
            )
            (facts["election"]["elected_at"],) = await cursor.fetchone()
            seen["restamped"].append(facts["election"]["elected_at"])
        return facts

    async def recorded_clock(*, conn):
        moment = await real_clock(conn=conn)
        seen["clock"].append(moment)
        return moment

    def recorded_classify(facts, *, user_id, now, provider_environment=None):
        seen["classified_at"].append(now)
        return real_classify(
            facts, user_id=user_id, now=now, provider_environment=provider_environment
        )

    monkeypatch.setattr(repo, "read_special_offer_buyer_facts", restamped_facts)
    monkeypatch.setattr(repo, "read_decision_clock", recorded_clock)
    monkeypatch.setattr(checkout, "classify_special_offer_buyer", recorded_classify)

    launched = await w.launch()

    order = await orders.get_order(launched.order_id)
    composition = order["metadata"]["special_offer_composition"]
    assert composition["buyer_class"] == "FREE_NYFIKEN"
    assert composition["classification_provenance"]["elected_tier"] == "free"
    (restamped,) = seen["restamped"]
    assert composition["classification_provenance"]["elected_at"] == restamped.isoformat()
    # Two freezes, each deciding at the database's instant; the first is the
    # frozen instant, and the re-stamped election lies before it.
    assert len(seen["clock"]) == 2
    assert seen["classified_at"] == seen["clock"]
    assert all(moment.tzinfo is not None for moment in seen["clock"])
    assert restamped < seen["clock"][0]
    assert composition["frozen_at"] == seen["clock"][0].isoformat()
    (attempt,) = await _attempts(w)
    assert attempt["state"] == "open"
    assert attempt["stripe_checkout_id"] == launched.session_id
    assert w.stripe.kinds() == ["create"]


async def test_a_press_whose_two_freezes_classify_differently_gets_one_session(
    monkeypatch, caplog
):
    w = await _world(monkeypatch)
    real_classify = checkout.classify_special_offer_buyer
    classified: list[str] = []

    def first_freeze_reads_differently(facts, *, user_id, now, provider_environment=None):
        buyer_class, provenance = real_classify(
            facts, user_id=user_id, now=now, provider_environment=provider_environment
        )
        classified.append(buyer_class)
        if len(classified) == 1:
            return "NEW_MEMBER", {
                **{k: v for k, v in provenance.items() if k not in {"elected_tier", "elected_at"}},
                "entitlement_state": "free",
            }
        return buyer_class, provenance

    monkeypatch.setattr(
        checkout, "classify_special_offer_buyer", first_freeze_reads_differently
    )
    caplog.set_level(logging.WARNING, logger=checkout.logger.name)

    launched = await w.launch()

    assert classified == ["FREE_NYFIKEN", "FREE_NYFIKEN"]
    order = await orders.get_order(launched.order_id)
    composition = order["metadata"]["special_offer_composition"]
    # The press's own first freeze stands, same price and same 30-day grant.
    assert composition["buyer_class"] == "NEW_MEMBER"
    assert composition["membership_grant"] is True
    assert composition["price_quote"]["included_membership_days"] == 30
    assert composition["total_amount_minor"] == AMOUNT
    (attempt,) = await _attempts(w)
    assert attempt["state"] == "open" and attempt["order_id"] == launched.order_id
    assert attempt["stripe_checkout_id"] == launched.session_id
    assert w.stripe.kinds() == ["create"]
    assert (
        "special_offer_checkout_pending_order_reused_under_same_intent "
        "frozen_class=NEW_MEMBER current_class=FREE_NYFIKEN"
    ) in caplog.text


async def test_a_failed_session_create_never_marks_an_attempt_another_press_opened(
    monkeypatch,
):
    """Two presses on the same terms before any session existed: the other
    press's create succeeded and its attempt is `open` with a live session;
    this press's create is refused by Stripe (an idempotency error, say). The
    refusal must not stamp `creation_unknown` over the live attempt, whose
    session the next press hands out."""
    w = await _world(monkeypatch)
    original = checkout._create_or_reuse_checkout_attempt
    live: dict[str, str] = {}

    async def opened_by_the_other_press(**kwargs):
        attempt = await original(**kwargs)
        # The call right before this press's Stripe create (outside the
        # freeze's transaction): the other press has opened the attempt by now.
        if kwargs.get("conn") is None and not live:
            session = w.stripe.create(client_reference_id=kwargs["order_id"])
            live["id"] = session["id"]
            now = datetime.now(timezone.utc)
            await attempts_repo.mark_attempt_open(
                attempt_id=attempt["id"],
                stripe_checkout_id=session["id"],
                stripe_customer_id=f"cus_{w.user['id']}",
                expires_at=now + timedelta(hours=24),
                provider_created_at=now,
            )
        return attempt

    def refused_by_stripe(**kwargs):
        raise stripe.error.IdempotencyError("synthetic")

    monkeypatch.setattr(checkout, "_create_or_reuse_checkout_attempt", opened_by_the_other_press)
    monkeypatch.setattr('app.stripe_client_facade.checkout.Session.create', refused_by_stripe)

    with pytest.raises(CheckoutError) as refused:
        await w.launch()

    assert refused.value.error_code == (
        checkout.special_offer_checkout_service.CHECKOUT_SESSION_CREATE_FAILED
    )
    (attempt,) = await _attempts(w)
    assert attempt["state"] == "open"
    assert attempt["stripe_checkout_id"] == live["id"]
    assert attempt["recovery_action"] != "contact_support"
    assert "stripe_error_type" not in attempt["metadata"]


async def _becomes_paying_member(user: dict[str, str]) -> None:
    """The buyer's membership is a paid subscription now, as `_paid` in
    test_special_offer_fixed_model_transactions.py makes it."""
    now = datetime.now(timezone.utc)
    customer, subscription = f"cus_{uuid4().hex}", f"sub_{uuid4().hex}"
    async with db.pool.connection() as conn:
        order = await orders.create_order(
            user_id=user["id"],
            course_id=None,
            bundle_id=None,
            order_type="subscription",
            amount_cents=13000,
            currency="sek",
            stripe_customer_id=customer,
            conn=conn,
        )
        reference = f"pi_{uuid4().hex}"
        await payments.mark_order_paid(
            order["id"],
            payment_intent=reference,
            subscription_id=subscription,
            customer_id=customer,
            conn=conn,
        )
        await payments.record_payment(
            order_id=order["id"],
            provider="stripe",
            provider_reference=reference,
            status="paid",
            amount_cents=13000,
            currency="sek",
            provider_environment="test",
            payload={
                "object": "invoice",
                "id": f"in_{uuid4().hex}",
                "subscription": subscription,
                "customer": customer,
                "period_start": int((now - timedelta(days=10)).timestamp()),
                "period_end": int((now + timedelta(days=20)).timestamp()),
                "status": "paid",
                "paid": True,
            },
            conn=conn,
        )
        await memberships.upsert_membership_record(
            user["id"],
            status="active",
            source="purchase",
            effective_at=now - timedelta(days=10),
            expires_at=now + timedelta(days=20),
            provider="stripe",
            provider_customer_id=customer,
            provider_subscription_id=subscription,
            conn=conn,
        )
        await conn.commit()


@pytest.mark.parametrize(
    "state,moment,past",
    [
        ("open", timedelta(minutes=4), False),
        ("open", timedelta(minutes=6), True),
        ("creation_unknown", timedelta(hours=24, minutes=4), False),
        ("creation_unknown", timedelta(hours=24, minutes=6), True),
        ("creating", timedelta(hours=24, minutes=6), True),
        ("settlement_pending", timedelta(days=30), False),
        ("operator_review", timedelta(days=30), False),
    ],
)
def test_time_alone_proves_a_session_gone_only_past_its_grace(state, moment, past):
    """Five minutes of clock skew past Stripe's `expires_at`; a session never
    recorded, 24 hours and five minutes past the attempt's last write."""
    now = datetime.now(timezone.utc)
    attempt = {
        "state": state,
        "expires_at": now - moment if state == "open" else None,
        "created_at": now - moment - timedelta(hours=1),
        "updated_at": now - moment,
    }
    assert checkout._attempt_is_past_expiry(attempt, now=now) is past


async def test_settlement_pending_attempt_means_payment_processing(monkeypatch):
    w = await _world(monkeypatch)
    await w.launch()
    (attempt,) = await _attempts(w)
    await _set_attempt(attempt["id"], state="settlement_pending")
    await w.replace_price()

    with pytest.raises(checkout.CheckoutPaymentProcessingError):
        await w.launch()

    assert w.stripe.kinds() == ["create"]
    (after,) = await _attempts(w)
    assert after["state"] == "settlement_pending"


@pytest.mark.parametrize("aged", [False, True])
async def test_unreachable_stripe_refuses_and_changes_nothing(monkeypatch, aged):
    w = await _world(monkeypatch)
    await w.launch()
    (attempt,) = await _attempts(w)
    if aged:
        await w.age(attempt["id"])
    else:
        await w.replace_price()
    (before,) = await _attempts(w)
    w.stripe.unreachable = True

    with pytest.raises(checkout.PreviousCheckoutUnresolvedError) as refused:
        await w.launch()

    assert refused.value.error_code == checkout.CHECKOUT_PREVIOUS_SESSION_UNRESOLVED
    assert "inget nytt köp har startats" in refused.value.message
    assert w.stripe.kinds() == ["create", "retrieve"]
    assert await _attempts(w) == [before]


async def test_operator_review_attempt_is_left_to_a_person(monkeypatch):
    w = await _world(monkeypatch)
    await w.launch()
    (attempt,) = await _attempts(w)
    await _set_attempt(
        attempt["id"], state="operator_review", operator_review_reason="synthetic"
    )
    await w.replace_price()

    with pytest.raises(CheckoutError) as refused:
        await w.launch()

    assert refused.value.error_code == checkout.ACQUISITION_REUSE_CONFLICT
    assert w.stripe.kinds() == ["create"]
    (after,) = await _attempts(w)
    assert after["state"] == "operator_review"


async def test_creation_unknown_attempt_without_session(monkeypatch):
    """Session creation failed: no session id anywhere. Within Stripe's 24 h a
    session might exist, so nothing is opened; after them none can."""
    w = await _world(monkeypatch)

    def failing_create(**kwargs):
        raise stripe.error.APIConnectionError("synthetic outage")

    monkeypatch.setattr('app.stripe_client_facade.checkout.Session.create', failing_create)
    with pytest.raises(CheckoutError):
        await w.launch()
    monkeypatch.setattr('app.stripe_client_facade.checkout.Session.create', w.stripe.create)
    (unknown,) = await _attempts(w)
    assert unknown["state"] == "creation_unknown"
    assert unknown["stripe_checkout_id"] is None
    await w.replace_price()

    with pytest.raises(checkout.PreviousCheckoutUnresolvedError):
        await w.launch()
    assert w.stripe.calls == []

    await _set_attempt(
        unknown["id"],
        created_at=datetime.now(timezone.utc) - timedelta(hours=26),
        updated_at=datetime.now(timezone.utc) - timedelta(hours=25),
    )
    launched = await w.launch()

    old, new = await _attempts(w)
    assert old["state"] == "expired"
    assert old["metadata"]["checkout_closed"]["provider_outcome"] == (
        "no_session_within_lifetime"
    )
    assert new["stripe_checkout_id"] == launched.session_id
    assert w.stripe.kinds() == ["create"]


@pytest.mark.parametrize("order_status", ["paid", "refunded"])
async def test_attempt_of_a_paid_order_is_marked_paid_not_closed(
    monkeypatch, order_status
):
    """A pre-fix attempt left `open` on an order that was paid (and perhaps
    refunded since)."""
    w = await _world(monkeypatch)
    _quiet_fulfillment(monkeypatch)
    first = await w.launch()
    order = await orders.get_order(first.order_id)
    await fulfillment._settle_checkout_session_completion(
        _completed(w, first, order), "checkout.session.completed"
    )
    if order_status == "refunded":
        async with db.pool.connection() as conn:
            await conn.execute(
                "UPDATE app.orders SET status='refunded' WHERE id=%s",
                (first.order_id,),
            )
            await conn.commit()
    (attempt,) = await _attempts(w)
    assert attempt["state"] == "open"
    await w.age(attempt["id"])
    await w.replace_price()

    with pytest.raises(CheckoutError) as refused:
        await w.launch()

    # Paid, so owned: the purchase is refused for that reason, not a 409 loop.
    assert refused.value.error_code == "special_offer_already_owned"
    (after,) = await _attempts(w)
    assert after["state"] == "paid_applied"
    assert after["metadata"]["checkout_outcome"]["observed"] == "order_paid"
    assert "retrieve" not in w.stripe.kinds()


@pytest.mark.parametrize("delivery", ["pending", "blocked"])
async def test_a_paid_package_awaiting_delivery_is_never_bought_twice(
    monkeypatch, delivery
):
    """Paid, courses not delivered: the old attempt no longer stands in the
    way (it is paid), so the checkout itself refuses a second payment."""
    w = await _world(monkeypatch)
    first = await w.launch()
    order = await orders.get_order(first.order_id)

    async def delivery_not_reached(order_id, user_id):
        return {"status": "pending", "order_id": order_id}

    monkeypatch.setattr(fulfillment, "_fulfill_fixed_order", delivery_not_reached)
    await fulfillment.handle_checkout_session_completion(
        _completed(w, first, order), "checkout.session.completed"
    )
    paid = await orders.get_order(first.order_id)
    assert paid["status"] == "paid"
    assert paid["metadata"]["special_offer_fulfillment"]["status"] == "pending"
    if delivery == "blocked":
        async with db.pool.connection() as conn:
            await conn.execute(
                "UPDATE app.orders SET metadata = jsonb_set(metadata, "
                "'{special_offer_fulfillment,status}', '\"blocked\"') WHERE id=%s",
                (first.order_id,),
            )
            await conn.commit()
    (attempt,) = await _attempts(w)
    assert attempt["state"] == "paid_applied"
    await w.replace_price()

    with pytest.raises(checkout.CheckoutPaymentProcessingError):
        await w.launch()

    assert w.stripe.kinds() == ["create"]
    assert await _attempts(w) == [attempt]


# --- intro authority ---------------------------------------------------------


async def test_intro_refusal_comes_before_any_stale_attempt_is_touched(monkeypatch):
    w = await _world(monkeypatch, offer_class="intro_transition")
    await w.launch()
    (stale,) = await _attempts(w)
    await w.age(stale["id"])
    (before,) = await _attempts(w)
    w.close_window()

    with pytest.raises(checkout.IntroWindowNotOpenError):
        await w.launch()

    assert await _attempts(w) == [before]
    assert w.stripe.kinds() == ["create"]


@pytest.mark.parametrize("aged", [True, False])
async def test_intro_attempt_of_an_earlier_window_is_replaced_under_the_new_one(
    monkeypatch, aged
):
    w = await _world(monkeypatch, offer_class="intro_transition")
    first_window = w.current["window"]
    first = await w.launch()
    (old,) = await _attempts(w)
    if aged:
        await w.age(old["id"])
    second_window = w.open_window()

    second = await w.launch()

    assert second.order_id != first.order_id
    closed, new = await _attempts(w)
    assert closed["state"] == "expired"
    assert closed["metadata"]["eligibility_id"] == first_window.eligibility_id
    assert new["metadata"]["eligibility_id"] == second_window.eligibility_id
    created = w.stripe.sessions[second.session_id]["request"]["metadata"]
    assert created["eligibility_id"] == second_window.eligibility_id
    if aged:
        assert w.stripe.kinds() == ["create", "retrieve", "create"]
    else:
        # A session of the earlier window was still payable: ended first.
        assert w.stripe.kinds() == ["create", "retrieve", "expire", "create"]
        assert closed["metadata"]["checkout_closed"]["reason"] == "terms_changed"


async def test_intro_matching_reuse_still_revalidates_the_window(monkeypatch):
    w = await _world(monkeypatch, offer_class="intro_transition")
    intent = await w.new_intent()
    first = await w.launch(intent)
    refusal = checkout.special_offer_checkout_service.SpecialOfferCheckoutError(
        "intro_completion_eligibility_expired", status_code=409
    )

    async def expired_window(**kwargs):
        raise refusal

    monkeypatch.setattr(
        checkout.intro_checkout_eligibility,
        "validate_checkout_eligibility",
        expired_window,
    )
    with pytest.raises(CheckoutError) as refused:
        await w.launch(intent)

    assert refused.value is refusal
    # The saved session was read at Stripe, and then the window refused.
    assert w.stripe.kinds() == ["create", "retrieve"]
    (attempt,) = await _attempts(w)
    assert attempt["state"] == "open" and attempt["order_id"] == first.order_id


# --- the webhook -------------------------------------------------------------


async def test_expired_webhook_closes_the_attempt_once(monkeypatch):
    w = await _world(monkeypatch)
    first = await w.launch()
    order_before = await orders.get_order(first.order_id)
    request = w.stripe.sessions[first.session_id]["request"]
    payload = {
        "id": first.session_id,
        "client_reference_id": first.order_id,
        "metadata": dict(request["metadata"]),
        "status": "expired",
    }
    event_id = f"evt_{uuid4().hex}"

    result = await fulfillment.handle_checkout_session_expired(
        payload, stripe_event_id=event_id
    )
    again = await fulfillment.handle_checkout_session_expired(
        payload, stripe_event_id=event_id
    )

    assert result == {"status": "expired"} and again == {"status": "unchanged"}
    (attempt,) = await _attempts(w)
    assert attempt["state"] == "expired"
    assert attempt["recovery_action"] == "restart_checkout"
    outcome = attempt["metadata"]["checkout_outcome"]
    assert outcome["event_type"] == "checkout.session.expired"
    assert outcome["event_id"] == event_id
    assert await orders.get_order(first.order_id) == order_before
    # The next press does not need Stripe: the attempt is already closed.
    await w.launch()
    assert w.stripe.kinds() == ["create", "create"]


async def test_expired_webhook_naming_another_order_changes_nothing(monkeypatch):
    w = await _world(monkeypatch)
    first = await w.launch()
    (before,) = await _attempts(w)

    result = await fulfillment.handle_checkout_session_expired(
        {"id": first.session_id, "client_reference_id": str(uuid4()), "metadata": {}}
    )

    assert result == {"status": "ignored"}
    assert await _attempts(w) == [before]


async def test_expired_webhook_naming_another_attempt_changes_nothing(monkeypatch):
    w = await _world(monkeypatch)
    first = await w.launch()
    (before,) = await _attempts(w)

    result = await fulfillment.handle_checkout_session_expired(
        {
            "id": first.session_id,
            "client_reference_id": first.order_id,
            "metadata": {"checkout_attempt_id": str(uuid4())},
        }
    )

    assert result == {"status": "ignored"}
    assert await _attempts(w) == [before]


async def test_close_is_a_compare_and_set_on_state_and_session(monkeypatch):
    w = await _world(monkeypatch)
    first = await w.launch()
    (attempt,) = await _attempts(w)
    close = attempts_repo.close_special_offer_attempt

    for state, session in (
        ("creation_unknown", first.session_id),
        ("open", f"cs_{uuid4().hex}"),
        ("open", None),
    ):
        assert (
            await close(
                attempt_id=attempt["id"],
                expected_state=state,
                expected_stripe_checkout_id=session,
            )
            is None
        )
    assert await _attempts(w) == [attempt]

    closed = await close(
        attempt_id=attempt["id"],
        expected_state="open",
        expected_stripe_checkout_id=first.session_id,
    )
    assert closed["state"] == "expired"
    assert (
        await close(
            attempt_id=attempt["id"],
            expected_state="expired",
            expected_stripe_checkout_id=first.session_id,
        )
        is None
    )


async def test_an_attempt_of_a_paid_order_is_never_expired_or_closed(monkeypatch):
    w = await _world(monkeypatch)
    _quiet_fulfillment(monkeypatch)
    first = await w.launch()
    order = await orders.get_order(first.order_id)
    await fulfillment._settle_checkout_session_completion(
        _completed(w, first, order), "checkout.session.completed"
    )
    (attempt,) = await _attempts(w)
    assert attempt["state"] == "open"

    assert (
        await attempts_repo.mark_special_offer_attempt_expired(
            stripe_checkout_id=first.session_id
        )
        is None
    )
    assert (
        await attempts_repo.close_special_offer_attempt(
            attempt_id=attempt["id"],
            expected_state="open",
            expected_stripe_checkout_id=first.session_id,
        )
        is None
    )
    assert await _attempts(w) == [attempt]


async def test_paid_follows_the_order_and_only_its_own_session(monkeypatch):
    """An attempt that never recorded its session follows its paid order; one
    that recorded another session than the paying one does not."""
    w = await _world(monkeypatch)
    _quiet_fulfillment(monkeypatch)
    first = await w.launch()
    order = await orders.get_order(first.order_id)
    await fulfillment._settle_checkout_session_completion(
        _completed(w, first, order), "checkout.session.completed"
    )
    (attempt,) = await _attempts(w)
    mark_paid = attempts_repo.mark_special_offer_attempt_paid_applied

    assert (
        await mark_paid(order_id=first.order_id, stripe_checkout_id=f"cs_{uuid4().hex}")
        is None
    )
    await _set_attempt(
        attempt["id"], state="creation_unknown", stripe_checkout_id=None
    )
    paid = await mark_paid(order_id=first.order_id, stripe_checkout_id=first.session_id)
    assert paid is not None and paid["state"] == "paid_applied"


async def test_a_failed_attempt_mark_never_fails_a_settled_payment(monkeypatch):
    """The payment is settled and committed first; the attempt's state is not
    its authority, so the webhook still succeeds, and the checkout marks the
    attempt paid when it next meets it."""
    w = await _world(monkeypatch)
    _quiet_fulfillment(monkeypatch)
    first = await w.launch()
    order = await orders.get_order(first.order_id)
    mark_paid = attempts_repo.mark_special_offer_attempt_paid_applied

    async def database_gone(**kwargs):
        raise psycopg.OperationalError("synthetic")

    monkeypatch.setattr(
        fulfillment.checkout_attempts_repo,
        "mark_special_offer_attempt_paid_applied",
        database_gone,
    )
    result = await fulfillment.handle_checkout_session_completion(
        _completed(w, first, order), "checkout.session.completed"
    )

    assert result["status"] == "fulfilled"
    assert (await orders.get_order(first.order_id))["status"] == "paid"
    (attempt,) = await _attempts(w)
    assert attempt["state"] == "open"

    monkeypatch.setattr(
        fulfillment.checkout_attempts_repo,
        "mark_special_offer_attempt_paid_applied",
        mark_paid,
    )
    await w.age(attempt["id"])
    await w.replace_price()
    with pytest.raises(CheckoutError) as refused:
        await w.launch()
    assert refused.value.error_code == "special_offer_already_owned"
    (after,) = await _attempts(w)
    assert after["state"] == "paid_applied"


async def test_completed_webhook_marks_the_attempt_paid(monkeypatch):
    w = await _world(monkeypatch)
    _quiet_fulfillment(monkeypatch)
    first = await w.launch()
    order = await orders.get_order(first.order_id)
    payload = _completed(w, first, order)
    event_id = f"evt_{uuid4().hex}"

    result = await fulfillment.handle_checkout_session_completion(
        payload, "checkout.session.completed", stripe_event_id=event_id
    )
    # A replay of the same event changes nothing further.
    await fulfillment.handle_checkout_session_completion(
        payload, "checkout.session.completed", stripe_event_id=event_id
    )

    assert result["status"] == "fulfilled"
    (attempt,) = await _attempts(w)
    assert attempt["state"] == "paid_applied" and attempt["recovery_action"] == "none"
    assert attempt["metadata"]["checkout_outcome"]["event_id"] == event_id
    # Expiry after payment never turns a paid attempt into an expired one.
    assert await fulfillment.handle_checkout_session_expired(
        {"id": first.session_id, "client_reference_id": first.order_id}
    ) == {"status": "unchanged"}
    (after,) = await _attempts(w)
    assert after["state"] == "paid_applied"


async def test_expired_webhook_on_a_paid_order_marks_the_attempt_paid(monkeypatch):
    w = await _world(monkeypatch)
    _quiet_fulfillment(monkeypatch)
    first = await w.launch()
    order = await orders.get_order(first.order_id)
    await fulfillment._settle_checkout_session_completion(
        _completed(w, first, order), "checkout.session.completed"
    )

    result = await fulfillment.handle_checkout_session_expired(
        {"id": first.session_id, "client_reference_id": first.order_id}
    )

    assert result == {"status": "paid_applied"}
    (attempt,) = await _attempts(w)
    assert attempt["state"] == "paid_applied"


async def test_late_payment_on_a_closed_attempt_settles_its_own_frozen_order(
    monkeypatch,
):
    """Stripe cannot take payment on an expired session; if it ever did, the
    money lands on the order it was frozen for, and nowhere else."""
    w = await _world(monkeypatch)
    _quiet_fulfillment(monkeypatch)
    first = await w.launch()
    first_order = await orders.get_order(first.order_id)
    (old,) = await _attempts(w)
    await w.age(old["id"])
    await w.replace_price()
    second = await w.launch()
    second_order = await orders.get_order(second.order_id)

    result = await fulfillment.handle_checkout_session_completion(
        _completed(w, first, first_order), "checkout.session.completed"
    )

    assert result["order_id"] == first.order_id
    paid = await orders.get_order(first.order_id)
    assert paid["status"] == "paid"
    assert (
        paid["metadata"]["special_offer_composition"]
        == first_order["metadata"]["special_offer_composition"]
    )
    assert (await payments.get_latest_payment_for_order(first.order_id))[
        "amount_cents"
    ] == first_order["amount_cents"]
    assert await orders.get_order(second.order_id) == second_order
    closed, live = await _attempts(w)
    assert closed["state"] == "paid_applied"
    assert live["state"] == "open"


async def test_async_payment_failed_closes_the_attempt_so_the_buyer_can_start_again(
    monkeypatch,
):
    """A delayed payment (a bank debit, say) completes the session and fails
    later. Until the failure arrives the buyer is told the payment is being
    processed; Stripe's `checkout.session.async_payment_failed` then closes
    the attempt, the order keeps its frozen terms, and the next press opens a
    new order and session. A replay changes nothing further."""
    w = await _world(monkeypatch)
    first = await w.launch()
    order_before = await orders.get_order(first.order_id)
    w.stripe.sessions[first.session_id].update(
        status="complete", payment_status="unpaid"
    )
    with pytest.raises(checkout.CheckoutPaymentProcessingError):
        await w.launch()
    request = w.stripe.sessions[first.session_id]["request"]
    payload = {
        "id": first.session_id,
        "client_reference_id": first.order_id,
        "metadata": dict(request["metadata"]),
        "status": "complete",
        "payment_status": "unpaid",
    }
    event_id = f"evt_{uuid4().hex}"

    result = await fulfillment.handle_checkout_session_async_payment_failed(
        payload, stripe_event_id=event_id
    )
    again = await fulfillment.handle_checkout_session_async_payment_failed(
        payload, stripe_event_id=event_id
    )

    assert result == {"status": "expired"} and again == {"status": "unchanged"}
    (attempt,) = await _attempts(w)
    assert attempt["state"] == "expired"
    assert attempt["recovery_action"] == "restart_checkout"
    outcome = attempt["metadata"]["checkout_outcome"]
    assert outcome["event_type"] == "checkout.session.async_payment_failed"
    assert outcome["event_id"] == event_id
    assert await orders.get_order(first.order_id) == order_before

    second = await w.launch()

    assert second.order_id != first.order_id
    assert second.session_id != first.session_id
    closed, live = await _attempts(w)
    assert closed["id"] == attempt["id"] and closed["state"] == "expired"
    assert live["state"] == "open" and live["order_id"] == second.order_id
    assert w.stripe.kinds() == ["create", "retrieve", "create"]
    assert await orders.get_order(first.order_id) == order_before


async def test_async_payment_failed_never_touches_a_paid_order(monkeypatch):
    w = await _world(monkeypatch)
    _quiet_fulfillment(monkeypatch)
    first = await w.launch()
    order = await orders.get_order(first.order_id)
    await fulfillment.handle_checkout_session_completion(
        _completed(w, first, order), "checkout.session.completed"
    )
    paid = await orders.get_order(first.order_id)
    (attempt,) = await _attempts(w)
    assert paid["status"] == "paid" and attempt["state"] == "paid_applied"

    result = await fulfillment.handle_checkout_session_async_payment_failed(
        {"id": first.session_id, "client_reference_id": first.order_id}
    )

    assert result == {"status": "ignored"}
    assert await _attempts(w) == [attempt]
    assert await orders.get_order(first.order_id) == paid


async def test_async_payment_failed_naming_another_order_changes_nothing(monkeypatch):
    w = await _world(monkeypatch)
    first = await w.launch()
    (before,) = await _attempts(w)

    result = await fulfillment.handle_checkout_session_async_payment_failed(
        {"id": first.session_id, "client_reference_id": str(uuid4()), "metadata": {}}
    )

    assert result == {"status": "ignored"}
    assert await _attempts(w) == [before]
    assert await fulfillment.handle_checkout_session_async_payment_failed(
        {"id": f"cs_{uuid4().hex}", "metadata": {}}
    ) == {"status": "ignored"}


async def test_membership_attempts_are_never_touched(monkeypatch):
    user = await _buyer()
    session_id = f"cs_{uuid4().hex}"
    async with db.pool.connection() as conn:
        order = await orders.create_order(
            user_id=user["id"],
            course_id=None,
            bundle_id=None,
            order_type="subscription",
            amount_cents=13000,
            currency="sek",
            stripe_customer_id=f"cus_{user['id']}",
            conn=conn,
        )
        await conn.commit()
    attempt = await attempts_repo.create_attempt(
        attempt_id=str(uuid4()),
        user_id=user["id"],
        email=user["email"],
        product_key=attempts_repo.ORDINARY_PRODUCT_KEY,
        interval="month",
        runtime_channel=attempts_repo.ORDINARY_RUNTIME_CHANNEL,
        stripe_customer_id=f"cus_{user['id']}",
        provider_idempotency_key_hash=uuid4().hex,
    )
    await attempts_repo.attach_order(attempt_id=attempt["id"], order_id=order["id"])
    await attempts_repo.mark_attempt_open(
        attempt_id=attempt["id"],
        stripe_checkout_id=session_id,
        stripe_customer_id=f"cus_{user['id']}",
        expires_at=datetime.now(timezone.utc) - timedelta(days=3),
        provider_created_at=datetime.now(timezone.utc) - timedelta(days=4),
    )
    before = await attempts_repo.get_attempt_by_id(attempt["id"])

    assert await attempts_repo.mark_special_offer_attempt_expired(
        stripe_checkout_id=session_id
    ) is None
    assert await attempts_repo.close_special_offer_attempt(
        attempt_id=attempt["id"],
        expected_state="open",
        expected_stripe_checkout_id=session_id,
    ) is None
    async with db.pool.connection() as conn:
        await payments.mark_order_paid(
            order["id"],
            payment_intent=f"pi_{uuid4().hex}",
            subscription_id=f"sub_{uuid4().hex}",
            customer_id=f"cus_{user['id']}",
            conn=conn,
        )
        await conn.commit()
    assert await attempts_repo.mark_special_offer_attempt_paid_applied(
        order_id=order["id"], stripe_checkout_id=session_id
    ) is None
    assert await fulfillment.handle_checkout_session_expired(
        {"id": session_id, "client_reference_id": str(order["id"])}
    ) == {"status": "ignored"}
    assert await fulfillment.handle_checkout_session_async_payment_failed(
        {"id": session_id, "client_reference_id": str(order["id"])}
    ) == {"status": "ignored"}
    assert await attempts_repo.get_attempt_by_id(attempt["id"]) == before


@pytest.mark.parametrize(
    "checkout_type,expected",
    [("special_offer_acquisition", "special_offer"), ("membership", "membership")],
)
async def test_expired_event_reaches_the_owner_of_its_session(
    async_client, monkeypatch, checkout_type, expected
):
    from app.routes import stripe_webhooks

    reached: list[str] = []
    session = {"id": f"cs_{uuid4().hex}", "metadata": {"checkout_type": checkout_type}}
    monkeypatch.setattr(
        stripe_webhooks.stripe_mode, "resolve_stripe_context", lambda: object()
    )
    monkeypatch.setattr(
        stripe_webhooks.stripe_mode,
        "resolve_webhook_secret",
        lambda kind, context: ("whsec_test", "default"),
    )
    monkeypatch.setattr(
        stripe_webhooks.stripe.Webhook,
        "construct_event",
        lambda **kwargs: {
            "type": "checkout.session.expired",
            "data": {"object": session},
        },
    )

    async def special_offer(payload, *, stripe_event_id=None, conn=None):
        assert payload == session
        reached.append("special_offer")
        return {"status": "expired"}

    async def membership(event):
        reached.append("membership")

    monkeypatch.setattr(
        stripe_webhooks.stripe_webhook_special_offer_service,
        "handle_checkout_session_expired",
        special_offer,
    )
    monkeypatch.setattr(
        stripe_webhooks.stripe_webhook_membership_service, "handle_event", membership
    )

    response = await async_client.post(
        "/api/stripe/webhook", content=b"{}", headers={"stripe-signature": "sig"}
    )

    assert response.status_code == 200
    assert reached == [expected]


@pytest.mark.parametrize(
    "checkout_type,expected",
    [
        ("special_offer_acquisition", "special_offer"),
        ("course", "course"),
        ("membership", "nobody"),
    ],
)
async def test_async_payment_failed_reaches_the_owner_of_its_session(
    async_client, monkeypatch, checkout_type, expected
):
    from app.routes import stripe_webhooks

    reached: list[str] = []
    session = {"id": f"cs_{uuid4().hex}", "metadata": {"checkout_type": checkout_type}}
    monkeypatch.setattr(
        stripe_webhooks.stripe_mode, "resolve_stripe_context", lambda: object()
    )
    monkeypatch.setattr(
        stripe_webhooks.stripe_mode,
        "resolve_webhook_secret",
        lambda kind, context: ("whsec_test", "default"),
    )
    monkeypatch.setattr(
        stripe_webhooks.stripe.Webhook,
        "construct_event",
        lambda **kwargs: {
            "type": "checkout.session.async_payment_failed",
            "data": {"object": session},
        },
    )

    async def special_offer(payload, *, stripe_event_id=None, conn=None):
        assert payload == session
        reached.append("special_offer")
        return {"status": "expired"}

    async def course(payload, *, stripe_event_id=None, conn=None):
        assert payload == session
        reached.append("course")

    async def membership(event):
        reached.append("membership")

    monkeypatch.setattr(
        stripe_webhooks.stripe_webhook_special_offer_service,
        "handle_checkout_session_async_payment_failed",
        special_offer,
    )
    monkeypatch.setattr(
        stripe_webhooks, "_handle_checkout_session_async_payment_failed", course
    )
    monkeypatch.setattr(
        stripe_webhooks.stripe_webhook_membership_service, "handle_event", membership
    )

    response = await async_client.post(
        "/api/stripe/webhook", content=b"{}", headers={"stripe-signature": "sig"}
    )

    assert response.status_code == 200
    assert reached == ([] if expected == "nobody" else [expected])
