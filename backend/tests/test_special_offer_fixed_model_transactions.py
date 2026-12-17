"""Special Offer transaction invariants across September 11/12 generations.

Current v2 acquisition uses real order/member/intent persistence and a fake
provider. Explicit legacy fixtures preserve v1 settlement and crash/replay law.
"""

import hashlib
import json
import logging
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import psycopg
import pytest
import stripe

from app import db, stripe_mode
from app.repositories import acquisition_intents, memberships, membership_tier_elections
from app.repositories import intro_completion_special_offer_eligibilities as window_repo
from app.repositories import orders, payments
from app.schemas.special_offers import SpecialOfferCourse, SpecialOfferRead
from app.services import acquisition_intent_service, membership_tier_election_service
from app.services import home_entry_view_service
from app.services import intro_completion_special_offer_checkout_eligibility as intro_window
from app.services import membership_grant_service, subscription_service
from app.services import special_offer_acquisition_checkout_service as checkout
from app.services import stripe_webhook_special_offer_service as fulfillment
from app.utils.membership_status import is_membership_row_active
from tests._special_offer_readiness_support import make_special_offer_checkout_ready

pytestmark = pytest.mark.anyio("asyncio")


async def _buyer():
    user = {"id": str(uuid4()), "email": f"fixed-model-{uuid4()}@example.test"}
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
    # Existing explicit election authority, not a fabricated free row.
    await membership_tier_election_service.elect_tier(user["id"], "free")
    row = await memberships.get_membership(user["id"])
    assert row["source"] == "free" and is_membership_row_active(row)
    assert await membership_tier_elections.read_election(user["id"]) == "free"
    assert row["provider"] is None and row["expires_at"] is None
    return user


async def _paid(user):
    now = datetime.now(timezone.utc)
    customer, subscription = f"cus_{uuid4().hex}", f"sub_{uuid4().hex}"
    reference = f"pi_{uuid4().hex}"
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
        await payments.mark_order_paid(
            order["id"],
            payment_intent=reference,
            subscription_id=subscription,
            customer_id=customer,
            conn=conn,
        )
        payment = await payments.record_payment(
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
    row = await memberships.get_membership(user["id"])
    persisted_payment = await payments.get_latest_payment_for_order(order["id"])
    persisted_order = await orders.get_order(order["id"])
    assert row["source"] == "purchase" and is_membership_row_active(row)
    assert persisted_order["status"] == persisted_payment["status"] == "paid"
    assert str(persisted_payment["id"]) == str(payment["id"])
    assert persisted_order["stripe_subscription_id"] == row["provider_subscription_id"]
    return row


async def _acquisition(
    monkeypatch,
    *,
    amount=19900,
    currency="sek",
    offer_class="teacher_authored",
    legacy_composition=False,
):
    if legacy_composition:
        current_builder = checkout._build_special_offer_composition

        def historical_builder(*args, **kwargs):
            # Reproduce the persisted September 11 writer shape before provider
            # creation; current application paths must never backfill it.
            composition = current_builder(*args, **kwargs)
            for key in (
                "purchase_authority",
                "price_quote",
                "course_payment_allocations",
            ):
                composition.pop(key)
            composition["format_version"] = 1
            composition["authority_generation"] = (
                orders.SPECIAL_OFFER_COMPOSITION_GENERATION
            )
            composition["composition_digest"] = orders.special_offer_composition_digest(
                composition
            )
            orders.validate_special_offer_composition(composition)
            return composition

        monkeypatch.setattr(
            checkout, "_build_special_offer_composition", historical_builder
        )
    user = await _buyer()
    offer_id, course_id, teacher_id, intent_id = [str(uuid4()) for _ in range(4)]
    family_id = str(uuid4())
    token = "step1-synthetic-intent-token"
    async with db.pool.connection() as conn:
        await conn.execute(
            "INSERT INTO app.auth_subjects (user_id,email,role,onboarding_state) "
            "VALUES (%s,%s,'teacher','completed')",
            (teacher_id, f"fixed-model-teacher-{teacher_id}@example.test"),
        )
        await conn.execute(
            "INSERT INTO app.courses (id,teacher_id,title,slug,course_group_id,"
            "group_position,visibility,content_ready,required_enrollment_source) "
            "VALUES (%s,%s,'Paketkurs',%s,%s,0,'public',true,'purchase')",
            (course_id, teacher_id, f"fixed-model-{course_id}", family_id),
        )
        await conn.execute(
            "INSERT INTO app.special_offers (id,teacher_id,price_amount_cents,"
            "price_currency,product_title,product_description,offer_class,course_group_id,generation_ordinal) "
            "VALUES (%s,%s,%s,%s,'Paket','En kurs',%s,%s,%s)",
            (
                offer_id,
                teacher_id,
                amount,
                currency,
                offer_class,
                family_id if offer_class == "intro_transition" else None,
                1 if offer_class == "intro_transition" else None,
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
    offer = SpecialOfferRead(
        id=UUID(offer_id),
        teacher_id=UUID(teacher_id),
        price_amount_cents=amount,
        price_currency=currency,
        product_title="Paket",
        product_description="En kurs",
        state_hash=state_hash,
        prepared_state_hash=state_hash,
        stripe_product_id=f"prod_{offer_id}",
        active_stripe_price_id=f"price_{offer_id}",
        sellable=True,
        lifecycle_status="active",
        offer_class=offer_class,
        courses=[SpecialOfferCourse(course_id=UUID(course_id), position=1)],
    )
    from backend.tests.test_special_offer_acquisition_checkout import _readiness

    readiness = {
        **_readiness(),
        "special_offer_id": offer_id,
        "teacher_id": teacher_id,
        "price_amount_cents": amount,
        "price_currency": currency,
        "state_hash": state_hash,
        "prepared_state_hash": state_hash,
        "stripe_product_id": offer.stripe_product_id,
        "active_stripe_price_id": offer.active_stripe_price_id,
    }
    monkeypatch.setattr(
        checkout.special_offer_checkout_service,
        "_load_checkout_authority",
        AsyncMock(
            return_value=(
                offer,
                readiness,
                [
                    {
                        "special_offer_id": offer_id,
                        "course_id": course_id,
                        "position": 1,
                        "title": "Paketkurs",
                    }
                ],
            )
        ),
    )
    # Isolate existing media/readiness projection; real intent binding still runs.
    monkeypatch.setattr(
        acquisition_intent_service, "_assert_public_offer_available", AsyncMock()
    )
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
        expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
    )
    monkeypatch.setattr(
        checkout.special_offer_checkout_service.special_offer_checkout_availability.settings,
        "special_offer_checkout_enabled",
        True,
    )
    monkeypatch.setattr(
        checkout.special_offer_checkout_service,
        "_require_stripe_context",
        # The account guard checks the context by enum identity;
        # a SimpleNamespace is refused as a mode mismatch before any checkout.
        lambda: stripe_mode.StripeContext(
            secret_key="sk_test_synthetic",
            secret_source="unit_test",
            mode=stripe_mode.StripeMode.test,
        ),
    )
    monkeypatch.setattr(
        checkout.stripe_customers_service,
        "ensure_customer_id",
        AsyncMock(return_value=f"cus_{user['id']}"),
    )
    sessions = []
    by_id: dict[str, dict] = {}

    def create_session(*, api_key, **kwargs):
        # The account guard pins the verified key on every Stripe call; a
        # call that bypasses it is a TypeError here, never a silent pass.
        assert api_key == "sk_test_synthetic"
        session = {
            "id": f"cs_{uuid4().hex}",
            "url": "https://checkout.example.test/synthetic",
            "created": int(datetime.now(timezone.utc).timestamp()),
            "expires_at": int(
                (datetime.now(timezone.utc) + timedelta(hours=1)).timestamp()
            ),
            "status": "open",
            "payment_status": "unpaid",
            "client_reference_id": kwargs.get("client_reference_id"),
            "request": kwargs,
        }
        sessions.append(session)
        by_id[session["id"]] = session
        return session

    # A saved session is read at Stripe before it is handed out, and a
    # session still payable is ended there before a new one opens.
    def retrieve_session(session_id, *args, api_key, **kwargs):
        assert api_key == "sk_test_synthetic"
        return dict(by_id[session_id])

    def expire_session(session_id, *args, api_key, **kwargs):
        assert api_key == "sk_test_synthetic"
        if by_id[session_id]["status"] != "open":
            raise stripe.error.InvalidRequestError("not open", "session")
        by_id[session_id]["status"] = "expired"
        return dict(by_id[session_id])

    monkeypatch.setattr('app.stripe_client_facade.checkout.Session.create', create_session)
    monkeypatch.setattr('app.stripe_client_facade.checkout.Session.retrieve', retrieve_session)
    monkeypatch.setattr('app.stripe_client_facade.checkout.Session.expire', expire_session)

    async def launch(**presented_context):
        return await checkout.create_checkout_session(
            None,
            special_offer_id=UUID(offer_id),
            user=user,
            acquisition_intent_id=intent_id,
            acquisition_intent_token=token,
            **presented_context,
        )

    return SimpleNamespace(
        user=user, offer=offer, intent_id=intent_id, launch=launch, sessions=sessions
    )


def _composition(order, scenario):
    composition = order["metadata"].get("special_offer_composition")
    assert isinstance(composition, dict), f"{scenario}: order lacks frozen composition"
    assert composition["format_version"] == 2
    assert (
        composition["authority_generation"] == orders.SPECIAL_OFFER_PURCHASE_GENERATION
    )
    assert composition["purchase_authority"] == orders.SPECIAL_OFFER_PURCHASE_AUTHORITY
    assert composition["offer_class"] == "teacher_authored"
    assert composition["buyer_class"] == "FREE_NYFIKEN"
    assert composition["amount_cents"] == order["amount_cents"]
    assert composition["currency"] == "sek"
    membership_amount = min(13000, order["amount_cents"])
    assert composition["membership_component_amount_cents"] == membership_amount
    assert (
        composition["content_component_amount_cents"]
        == order["amount_cents"] - membership_amount
    )
    assert composition["price_quote"]["payable_amount_cents"] == order["amount_cents"]
    assert composition["membership_grant"] is True
    assert composition["duration_days"] == 30
    assert composition["start_rule"] == "post_settlement_fulfillment"
    for field, value in {
        "buyer_user_id": order["user_id"],
        "special_offer_id": order["special_offer_id"],
        "acquisition_intent_id": order["metadata"]["acquisition_intent_id"],
        "snapshot_signature": order["metadata"]["snapshot_signature"],
    }.items():
        assert str(composition[field]) == str(value)


async def test_fixed_model_r1_free_acquisition_persists_composition(monkeypatch):
    h = await _acquisition(monkeypatch)
    launch = await h.launch()
    order = await orders.get_order(launch.order_id)
    assert order["amount_cents"] == 19900
    assert h.sessions[0]["request"]["mode"] == "payment"
    (item,) = h.sessions[0]["request"]["line_items"]
    assert item["quantity"] == 1
    assert item["price_data"]["unit_amount"] == order["amount_cents"]
    assert item["price_data"]["currency"] == order["currency"]
    assert item["price_data"]["product_data"]["name"] == h.offer.product_title
    _composition(order, "R1")


async def test_fixed_model_r4_pending_reuse_rechecks_changed_paid_provenance(
    monkeypatch,
):
    h = await _acquisition(monkeypatch)
    first = await h.launch()
    before = await orders.get_order(first.order_id)
    await _paid(h.user)

    second = await h.launch()

    assert (
        second.order_id != first.order_id
    ), "R4: same pending order reused after FREE to verified PAID transition"
    assert len(h.sessions) == 2
    assert h.sessions[0]["status"] == "expired"
    assert h.sessions[1]["status"] == "open"
    assert await orders.get_order(first.order_id) == before
    composition = (await orders.get_order(second.order_id))["metadata"][
        "special_offer_composition"
    ]
    assert composition["buyer_class"] == "CURRENT_PAID"
    assert composition["membership_grant"] is False


async def test_fixed_model_r8_intro_requires_intro_authority(monkeypatch):
    h = await _acquisition(monkeypatch, offer_class="intro_transition")
    error = None
    try:
        await h.launch()
    except checkout.special_offer_checkout_service.SpecialOfferCheckoutError as exc:
        error = exc
    assert (
        not h.sessions
    ), "R8: intro_transition without Intro context reached provider Checkout"
    assert error is not None


@pytest.mark.parametrize("amount,currency", [(19900, "usd")])
async def test_fixed_model_r11_invalid_free_composition_rejected_before_provider(
    monkeypatch, amount, currency
):
    h = await _acquisition(monkeypatch, amount=amount, currency=currency)
    error = None
    try:
        await h.launch()
    except checkout.special_offer_checkout_service.SpecialOfferCheckoutError as exc:
        error = exc
    assert (
        not h.sessions
    ), "R11: inadmissible free composition reached provider Checkout"
    assert error is not None


@pytest.mark.parametrize("amount", [12900, 13000, 19900])
async def test_fixed_model_r11_valid_free_composition_arithmetic(monkeypatch, amount):
    h = await _acquisition(monkeypatch, amount=amount)
    launch = await h.launch()
    order = await orders.get_order(launch.order_id)
    assert order["amount_cents"] == amount and len(h.sessions) == 1
    _composition(order, "R11")


async def _settle(h, monkeypatch, *, created, now):
    launch = await h.launch()
    order = await orders.get_order(launch.order_id)
    session = {
        "id": launch.session_id,
        "client_reference_id": launch.order_id,
        "metadata": {**h.sessions[0]["request"]["metadata"]},
        "mode": "payment",
        "livemode": False,
        "status": "complete",
        "payment_status": "paid",
        "amount_total": order["amount_cents"],
        "currency": order["currency"],
        "payment_intent": f"pi_{uuid4().hex}",
        "customer": order["stripe_customer_id"],
        "created": int(created.timestamp()),
    }

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now if tz else now.replace(tzinfo=None)

    monkeypatch.setattr(fulfillment, "datetime", Clock)
    monkeypatch.setattr(membership_grant_service, "_utc_now", lambda: now)
    defer = AsyncMock(return_value="synthetic-deferred")
    monkeypatch.setattr(subscription_service, "defer_membership_billing_until", defer)
    monkeypatch.setattr(fulfillment, "sync_onboarding_state", AsyncMock())
    await fulfillment.handle_checkout_session_completion(
        session, "checkout.session.completed"
    )
    paid = await orders.get_order(launch.order_id)
    ledger = await payments.get_latest_payment_for_order(launch.order_id)
    assert paid["status"] == ledger["status"] == "paid"
    assert ledger["amount_cents"] == paid["amount_cents"] == order["amount_cents"]
    return await memberships.get_membership(h.user["id"]), defer


async def test_fixed_model_r2_paid_buyer_has_no_package_membership_effect(monkeypatch):
    h = await _acquisition(monkeypatch)
    before = await _paid(h.user)
    now = datetime.now(timezone.utc)
    after, defer = await _settle(h, monkeypatch, created=now, now=now)
    assert (
        defer.await_count == 0
    ), "R2: paid buyer's billing was deferred by package settlement"
    for key in (
        "effective_at",
        "expires_at",
        "provider",
        "provider_customer_id",
        "provider_subscription_id",
    ):
        assert after[key] == before[key]


async def test_fixed_model_r3_free_period_starts_at_authorized_fulfillment(monkeypatch):
    h = await _acquisition(monkeypatch)
    created = datetime.now(timezone.utc)
    now = (created + timedelta(days=2)).replace(microsecond=0)
    # No wall-clock sleep: the independent settlement clock is fixed two days later.
    after, defer = await _settle(h, monkeypatch, created=created, now=now)
    assert defer.await_count == 0
    assert (
        after["effective_at"] == now
    ), "R3: purchased period starts at Session.created, two days too early"
    assert after["expires_at"] == now + timedelta(days=30)


def _seed_orb_window(h) -> dict[str, str]:
    offer_id = str(h.offer.id)
    course_id = str(h.offer.courses[0].course_id)
    teacher_id = str(h.offer.teacher_id)
    learner_id = h.user["id"]
    teacher_offer = h.offer.offer_class == "teacher_authored"
    intro_id, binding_id, enrollment_id, eligibility_id = (
        str(uuid4()) for _ in range(4)
    )
    static_id = str(uuid4()) if teacher_offer else offer_id
    started_at = datetime.now(timezone.utc) - timedelta(hours=1)
    with psycopg.connect(db.pool.conninfo, autocommit=True) as conn:
        family_id = conn.execute(
            "SELECT course_group_id::text FROM app.courses WHERE id=%s", (course_id,)
        ).fetchone()[0]
        with conn.transaction(), conn.cursor() as cur:
            cur.execute(
                "INSERT INTO app.courses (id,teacher_id,title,slug,course_group_id,"
                "group_position,visibility,content_ready,required_enrollment_source) "
                "VALUES (%s,%s,'Introkurs',%s,%s,1,'public',true,'intro')",
                (intro_id, teacher_id, f"fixed-model-intro-{intro_id}", family_id),
            )
            if teacher_offer:
                cur.execute(
                    "INSERT INTO app.special_offers (id,teacher_id,"
                    "price_amount_cents,price_currency,product_title,"
                    "lifecycle_status,sellable,offer_class,course_group_id,"
                    "generation_ordinal) VALUES (%s,%s,390000,'sek','Statiskt',"
                    "'active',false,'intro_transition',%s,1)",
                    (static_id, teacher_id, family_id),
                )
                cur.execute(
                    "INSERT INTO app.special_offer_courses (special_offer_id,"
                    "course_id,position) VALUES (%s,%s,1)",
                    (static_id, course_id),
                )
            cur.execute(
                "INSERT INTO app.premium_offer_family_bindings (id,course_group_id,"
                "special_offer_id,package_id,binding_state,rollout_state,"
                "source_evidence,readiness_snapshot,family_snapshot_hash,"
                "offer_snapshot_hash,idempotency_key_hash,created_by_subject_id) "
                "VALUES (%s,%s,%s,%s,'active','write','{}'::jsonb,'{}'::jsonb,"
                "%s,%s,%s,%s)",
                (
                    binding_id,
                    family_id,
                    static_id,
                    static_id,
                    "a" * 64,
                    "b" * 64,
                    hashlib.sha256(binding_id.encode()).hexdigest(),
                    teacher_id,
                ),
            )
        with conn.transaction(), conn.cursor() as cur:
            cur.execute(
                "SELECT set_config('app.canonical_enrollment_function_context',"
                " 'on', true)"
            )
            cur.execute(
                "INSERT INTO app.course_enrollments (id,user_id,course_id,source,"
                "granted_at,drip_started_at,current_unlock_position) "
                "VALUES (%s,%s,%s,'intro',now(),now(),0)",
                (enrollment_id, learner_id, intro_id),
            )
        offer_config_id = f"premium_offer_family_binding:{binding_id}"
        completion_basis = {
            "source_authority": "intro_transition_milestone",
            "milestone_id": str(uuid4()),
            "window_anchor": "learner_open_v1",
            "premium_offer_family_binding": {
                "binding_id": binding_id,
                "course_group_id": family_id,
                "special_offer_id": static_id,
            },
            "offer_binding": {
                "offer_config_id": offer_config_id,
                "special_offer_id": static_id,
                "package_id": static_id,
                "campaign_id": None,
            },
        }
        conn.execute(
            "INSERT INTO app.intro_completion_special_offer_eligibilities (id,"
            "user_id,intro_enrollment_id,intro_course_id,special_offer_id,"
            "package_id,offer_config_id,completion_basis,completion_basis_hash,"
            "idempotency_key_hash,eligibility_started_at,eligibility_ends_at,"
            "action_status) VALUES (%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s,%s,%s,%s,"
            "'available')",
            (
                eligibility_id,
                learner_id,
                enrollment_id,
                intro_id,
                static_id,
                static_id,
                offer_config_id,
                json.dumps(completion_basis),
                hashlib.sha256(
                    json.dumps(completion_basis, sort_keys=True).encode()
                ).hexdigest(),
                hashlib.sha256(eligibility_id.encode()).hexdigest(),
                started_at,
                started_at + timedelta(days=7),
            ),
        )
        if teacher_offer:
            conn.execute(
                "UPDATE app.special_offers SET lifecycle_status='active' WHERE id=%s",
                (offer_id,),
            )
            make_special_offer_checkout_ready(
                conn,
                offer_id,
                cover_course_id=course_id,
                price_amount_cents=h.offer.price_amount_cents,
            )
    return {
        "course_id": course_id,
        "binding_id": binding_id,
        "eligibility_id": eligibility_id,
    }


async def _home_orb_context(h, seeded) -> dict[str, str]:
    """Build the five action target fields through the Home projection."""
    rows = await window_repo.list_home_entry_active_milestone_family_special_offer_eligibilities(
        user_id=h.user["id"], generated_at=datetime.now(timezone.utc)
    )
    assert len(rows) == 1
    target = home_entry_view_service._home_special_offer_action_target(rows[0])
    assert target is not None
    # Confirm that the family displays the selected offer in the buyer's window.
    assert target["special_offer_id"] == str(h.offer.id)
    assert target["eligibility_id"] == seeded["eligibility_id"]
    assert target["premium_offer_family_binding_id"] == seeded["binding_id"]
    own = await intro_window.resolve_own_open_window_authority(
        user_id=h.user["id"], special_offer_id=str(h.offer.id)
    )
    assert own is not None
    assert {key: own[key] for key in target} == target
    return {
        "source_authority": target["source_authority"],
        "eligibility_id": target["eligibility_id"],
        "course_group_id": target["course_group_id"],
        "premium_offer_family_binding_id": target["premium_offer_family_binding_id"],
        "authority_special_offer_id": target["special_offer_id"],
    }


async def test_fixed_model_orb_teacher_offer_settles_and_delivers(
    monkeypatch, caplog
):
    h = await _acquisition(monkeypatch)
    orb = _seed_orb_window(h)
    orb_context = await _home_orb_context(h, orb)
    launch = h.launch
    h.launch = lambda: launch(**orb_context)
    caplog.set_level(logging.INFO, logger=checkout.__name__)

    now = datetime.now(timezone.utc)
    await _settle(h, monkeypatch, created=now, now=now)

    session_metadata = h.sessions[0]["request"]["metadata"]
    order = await orders.get_order(session_metadata["order_id"])
    composition = order["metadata"]["special_offer_composition"]
    receipt = order["metadata"]["special_offer_fulfillment"]
    assert receipt["status"] == "fulfilled"
    assert receipt["courses_complete"] is True
    assert order["amount_cents"] == h.offer.price_amount_cents
    # Omit introductory fields from settlement and reuse metadata.
    for carrier in (
        order["metadata"],
        composition["authorized_acquisition_context"],
        session_metadata,
    ):
        assert [
            key for key in intro_window._SETTLEMENT_REQUIRED_KEYS if key in carrier
        ] == []
    assert "own_open_window=true" in caplog.text
    async with db.pool.connection() as conn:
        cur = await conn.execute(
            "SELECT source::text FROM app.course_enrollments "
            "WHERE user_id=%s AND course_id=%s",
            (h.user["id"], orb["course_id"]),
        )
        assert await cur.fetchone() == ("purchase",)
        # Preserve the window because it played no role in purchase authorization.
        cur = await conn.execute(
            "SELECT state::text, consumed_at, consumed_order_id "
            "FROM app.intro_completion_special_offer_eligibilities WHERE id=%s",
            (orb["eligibility_id"],),
        )
        assert await cur.fetchone() == ("active", None, None)
        cur = await conn.execute(
            "SELECT count(*) FROM app.intro_completion_special_offer_eligibility_events "
            "WHERE eligibility_id=%s",
            (orb["eligibility_id"],),
        )
        assert (await cur.fetchone())[0] == 0
    # Hide the offer prompt after the buyer acquires a family course.
    assert await intro_window.resolve_own_open_window_authority(
        user_id=h.user["id"], special_offer_id=str(h.offer.id)
    ) is None


async def test_fixed_model_orb_intro_offer_settles_and_consumes_its_window(
    monkeypatch, caplog
):
    h = await _acquisition(monkeypatch, offer_class="intro_transition")
    orb = _seed_orb_window(h)
    orb_context = await _home_orb_context(h, orb)
    launch = h.launch
    h.launch = lambda: launch(**orb_context)
    caplog.set_level(logging.INFO, logger=checkout.__name__)

    now = datetime.now(timezone.utc)
    await _settle(h, monkeypatch, created=now, now=now)

    session_metadata = h.sessions[0]["request"]["metadata"]
    assert session_metadata["source_authority"] == "intro_transition_milestone"
    assert session_metadata["eligibility_id"] == orb["eligibility_id"]
    assert session_metadata["eligibility_special_offer_id"] == str(h.offer.id)
    order = await orders.get_order(session_metadata["order_id"])
    for key in intro_window._SETTLEMENT_REQUIRED_KEYS:
        assert order["metadata"][key] == session_metadata[key], key
    assert "intro_checkout_context_origin=presented" in caplog.text
    assert checkout.TEACHER_OFFER_WINDOW_CONTEXT_IGNORED not in caplog.text
    async with db.pool.connection() as conn:
        cur = await conn.execute(
            "SELECT state::text, consumed_order_id::text "
            "FROM app.intro_completion_special_offer_eligibilities WHERE id=%s",
            (orb["eligibility_id"],),
        )
        assert await cur.fetchone() == ("consumed", session_metadata["order_id"])
        cur = await conn.execute(
            "SELECT event_type::text, event_metadata->>'result', order_id::text "
            "FROM app.intro_completion_special_offer_eligibility_events "
            "WHERE eligibility_id=%s ORDER BY occurred_at, event_id",
            (orb["eligibility_id"],),
        )
        assert await cur.fetchall() == [
            ("checkout_revalidated", "passed", None),
            ("consumed", None, session_metadata["order_id"]),
        ]
        cur = await conn.execute(
            "SELECT source::text FROM app.course_enrollments "
            "WHERE user_id=%s AND course_id=%s",
            (h.user["id"], orb["course_id"]),
        )
        assert await cur.fetchone() == ("purchase",)


def _buy_family_course(h, course_id: str) -> None:
    """Set up a paid family course purchased separately."""
    with psycopg.connect(db.pool.conninfo, autocommit=True) as conn:
        with conn.transaction(), conn.cursor() as cur:
            cur.execute(
                "SELECT set_config('app.canonical_enrollment_function_context',"
                " 'on', true)"
            )
            cur.execute(
                "INSERT INTO app.course_enrollments (id,user_id,course_id,source,"
                "granted_at,drip_started_at,current_unlock_position) "
                "VALUES (%s,%s,%s,'purchase',now(),now(),0)",
                (str(uuid4()), h.user["id"], course_id),
            )


async def test_fixed_model_intro_offer_refused_after_buyer_owns_family_course(
    monkeypatch,
):
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    from app.auth import get_current_user
    from app.routes.special_offers import router

    h = await _acquisition(monkeypatch, offer_class="intro_transition")
    orb = _seed_orb_window(h)
    orb_context = await _home_orb_context(h, orb)
    # Start an introductory purchase with no prior ownership and leave a pending order.
    first = await h.launch(**orb_context)
    assert len(h.sessions) == 1

    _buy_family_course(h, orb["course_id"])
    now = datetime.now(timezone.utc)
    # Hide the prompt in Home but resolve the window in checkout for validation.
    assert await window_repo.list_home_entry_active_milestone_family_special_offer_eligibilities(
        user_id=h.user["id"], generated_at=now
    ) == []
    assert await intro_window.resolve_own_open_window_authority(
        user_id=h.user["id"], special_offer_id=str(h.offer.id)
    ) is None
    own = await intro_window.resolve_own_open_window_authority(
        user_id=h.user["id"],
        special_offer_id=str(h.offer.id),
        apply_ownership_suppression=False,
    )
    assert own is not None and own["eligibility_id"] == orb["eligibility_id"]

    for presented_context in (orb_context, {}):
        with pytest.raises(checkout.IntroOfferFamilyCourseOwnedError) as exc:
            await h.launch(**presented_context)
        assert exc.value.status_code == 409
    # Withhold the pending link and avoid creating another session.
    assert len(h.sessions) == 1
    assert (await orders.get_order(first.order_id))["status"] == "pending"

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_current_user] = lambda: h.user
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            f"/api/special-offers/{h.offer.id}/acquisition-checkout-session",
            json={
                "acquisition_intent_id": h.intent_id,
                "acquisition_intent_token": "step1-synthetic-intent-token",
            },
        )
    assert response.status_code == 409
    expected = checkout.IntroOfferFamilyCourseOwnedError()
    assert response.json() == {
        "status": "error",
        "error_code": "intro_completion_eligibility_family_course_owned",
        "message": expected.message,
    }
    assert len(h.sessions) == 1

    async with db.pool.connection() as conn:
        cur = await conn.execute(
            "SELECT state::text, consumed_at, consumed_order_id "
            "FROM app.intro_completion_special_offer_eligibilities WHERE id=%s",
            (orb["eligibility_id"],),
        )
        assert await cur.fetchone() == ("active", None, None)
        # Record each rejection and its reason on the window.
        cur = await conn.execute(
            "SELECT event_type::text, event_metadata->>'result', "
            "event_metadata->>'reason' "
            "FROM app.intro_completion_special_offer_eligibility_events "
            "WHERE eligibility_id=%s ORDER BY occurred_at, event_id",
            (orb["eligibility_id"],),
        )
        assert await cur.fetchall() == [
            ("checkout_revalidated", "passed", "valid"),
            ("checkout_revalidated", "failed", "ownership_suppressed"),
            ("checkout_revalidated", "failed", "ownership_suppressed"),
            ("checkout_revalidated", "failed", "ownership_suppressed"),
        ]


async def test_fixed_model_route_preserves_admission_message(monkeypatch):
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    from app.auth import get_current_user
    from app.routes.special_offers import router

    h = await _acquisition(monkeypatch, currency="usd")
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_current_user] = lambda: h.user
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            f"/api/special-offers/{h.offer.id}/acquisition-checkout-session",
            json={
                "acquisition_intent_id": h.intent_id,
                "acquisition_intent_token": "step1-synthetic-intent-token",
            },
        )
    assert response.status_code == 409
    assert h.sessions == []
    body = response.json()
    expected = checkout.SpecialOfferAdmissionError()
    assert (
        body.get("error_code", body.get("detail", {}).get("error_code"))
        == expected.error_code
    )
    assert body.get("message") == expected.message
    assert body["status"] == "error"


@pytest.mark.parametrize(
    "case",
    [
        "deleted",
        "wrong_subject",
        "wrong_auth",
        "wrong_member",
        "malformed_start",
        "malformed_end",
        "future_start",
        "wrong_customer",
        "wrong_payment",
    ],
)
async def test_fixed_model_negative_buyer_matrix(monkeypatch, case):
    h = await _acquisition(monkeypatch)
    if case in {"wrong_customer", "wrong_payment"}:
        await _paid(h.user)
    original = checkout.membership_support_repo.read_special_offer_buyer_facts

    async def read_facts(*args, **kwargs):
        facts = await original(*args, **kwargs)
        now = datetime.now(timezone.utc)
        if case == "deleted":
            facts["identity"]["deletion_state"] = "tombstoned"
        elif case == "wrong_subject":
            facts["identity"]["user_id"] = uuid4()
        elif case == "wrong_auth":
            facts["identity"]["auth_user_id"] = uuid4()
        elif case == "wrong_member":
            facts["membership"]["user_id"] = uuid4()
        elif case == "malformed_start":
            facts["membership"]["effective_at"] = "not-a-date"
        elif case == "malformed_end":
            facts["membership"]["expires_at"] = "not-a-date"
        elif case == "future_start":
            facts["membership"]["effective_at"] = now + timedelta(days=1)
        elif case == "wrong_customer":
            facts["membership"]["provider_customer_id"] = "cus_wrong"
        elif case == "wrong_payment":
            subscription_order = next(
                order
                for order in facts["orders"]
                if order.get("stripe_subscription_id")
                == facts["membership"]["provider_subscription_id"]
            )
            assert subscription_order[
                "payments"
            ], "Paid fixture must have invoice evidence"
            subscription_order["payments"][0]["provider_reference"] = "pi_wrong"
        return facts

    monkeypatch.setattr(
        checkout.membership_support_repo, "read_special_offer_buyer_facts", read_facts
    )
    with pytest.raises(checkout.SpecialOfferAdmissionError):
        await h.launch()
    assert h.sessions == []
    checkout.stripe_customers_service.ensure_customer_id.assert_not_awaited()
    assert await orders.list_user_orders(h.user["id"], status="pending") == []


@pytest.mark.parametrize(
    "source", ["coupon", "invitation", "referral", "teacher_manual_grant", "purchase"]
)
async def test_fixed_model_active_grants_buy_content_without_invoice(
    monkeypatch, source
):
    h = await _acquisition(monkeypatch)
    now = datetime.now(timezone.utc)
    before = await memberships.upsert_membership_record(
        h.user["id"],
        source=source,
        status="active",
        effective_at=now - timedelta(days=1),
        expires_at=now + timedelta(days=20),
        provider=None,
        provider_customer_id=None,
        provider_subscription_id=None,
    )
    assert await orders.list_user_orders(h.user["id"]) == []
    launch = await h.launch()
    order = await orders.get_order(launch.order_id)
    composition = order["metadata"]["special_offer_composition"]
    assert composition["buyer_class"] == "CURRENT_MEMBER"
    assert composition["classification_provenance"]["source"] == source
    assert composition["membership_grant"] is False
    assert composition["membership_component_minor"] == 0
    assert (
        composition["total_amount_minor"]
        == composition["content_component_minor"]
        == 19900
    )
    assert await memberships.get_membership(h.user["id"]) == before
    assert len(h.sessions) == 1


async def test_fixed_model_gift_source_uses_current_right_not_paid_invoice(monkeypatch):
    # Gift grants currently persist as coupon; the classifier also consumes an
    # explicit gift-source projection without inventing Stripe-paid provenance.
    h = await _acquisition(monkeypatch)
    async with checkout.membership_support_repo.membership_subject_session(
        h.user["id"]
    ) as conn:
        facts = await checkout.membership_support_repo.read_special_offer_buyer_facts(
            h.user["id"],
            conn=conn,
        )
        await conn.rollback()
    facts["membership"]["source"] = "gift"
    buyer_class, provenance = checkout.classify_special_offer_buyer(
        facts,
        user_id=h.user["id"],
        now=datetime.now(timezone.utc),
        provider_environment="test",
    )
    assert buyer_class == "CURRENT_MEMBER"
    assert provenance["source"] == "gift"
    assert provenance["entitlement_state"] == "active"
    assert "payment_id" not in provenance


async def test_fixed_model_new_buyer_needs_no_intermediate_free_election(monkeypatch):
    h = await _acquisition(monkeypatch)
    async with db.pool.connection() as conn:
        await conn.execute(
            "DELETE FROM app.memberships WHERE user_id=%s", (h.user["id"],)
        )
        await conn.execute(
            "DELETE FROM app.membership_tier_elections WHERE user_id=%s",
            (h.user["id"],),
        )
        await conn.commit()
    launch = await h.launch()
    order = await orders.get_order(launch.order_id)
    composition = order["metadata"]["special_offer_composition"]
    assert composition["buyer_class"] == "NEW_MEMBER"
    assert composition["membership_grant"] is True
    assert composition["membership_period_days"] == 30
    assert composition["total_amount_minor"] == 19900
    assert await memberships.get_membership(h.user["id"]) is None
    assert await membership_tier_elections.read_election(h.user["id"]) is None
    assert len(h.sessions) == 1


@pytest.mark.parametrize("canceled", [False, True])
async def test_fixed_model_positive_paid_composition(monkeypatch, canceled):
    h = await _acquisition(monkeypatch)
    before = await _paid(h.user)
    if canceled:
        before = await memberships.upsert_membership_record(
            h.user["id"],
            status="canceled",
            source="purchase",
            effective_at=before["effective_at"],
            expires_at=before["expires_at"],
            canceled_at=datetime.now(timezone.utc),
            provider="stripe",
            provider_customer_id=before["provider_customer_id"],
            provider_subscription_id=before["provider_subscription_id"],
        )
    launch = await h.launch()
    order = await orders.get_order(launch.order_id)
    c = order["metadata"]["special_offer_composition"]
    assert c["buyer_class"] == (
        "CURRENT_PAID_CANCELLED_THROUGH_FUTURE_DATE" if canceled else "CURRENT_PAID"
    )
    assert c["total_amount_minor"] == c["content_component_minor"] == 19900
    assert c["membership_component_minor"] == 0 and c["membership_grant"] is False
    assert c["membership_period_days"] is None and c["membership_start_rule"] is None
    assert await memberships.get_membership(h.user["id"]) == before
    assert h.sessions[0]["request"]["customer"] == before["provider_customer_id"]
    assert h.sessions[0]["request"]["mode"] == "payment"
    (item,) = h.sessions[0]["request"]["line_items"]
    assert item["quantity"] == 1
    assert item["price_data"]["unit_amount"] == order["amount_cents"]
    assert item["price_data"]["currency"] == order["currency"]
    assert item["price_data"]["product_data"]["name"] == h.offer.product_title
    checkout.stripe_customers_service.ensure_customer_id.assert_not_awaited()


async def test_fixed_model_compatible_reuse_preserves_frozen_document(monkeypatch):
    h = await _acquisition(monkeypatch)
    first = await h.launch()
    before = await orders.get_order(first.order_id)
    second = await h.launch()
    after = await orders.get_order(first.order_id)
    assert second.order_id == first.order_id
    assert (
        after["metadata"]["special_offer_composition"]
        == before["metadata"]["special_offer_composition"]
    )
    assert len(h.sessions) == 1


@pytest.mark.parametrize("replacement", [None, {}, {"format_version": 999}])
async def test_fixed_model_generic_metadata_cannot_replace_composition(
    monkeypatch, replacement
):
    h = await _acquisition(monkeypatch)
    result = await h.launch()
    before = await orders.get_order(result.order_id)
    with pytest.raises(ValueError):
        await orders.set_order_checkout_reference(
            order_id=result.order_id,
            checkout_id=None,
            payment_intent=None,
            metadata_patch={"special_offer_composition": replacement},
        )
    assert await orders.get_order(result.order_id) == before


async def test_fixed_model_incompatible_reuse_preserves_original_order(monkeypatch):
    h = await _acquisition(monkeypatch)
    first = await h.launch()
    before = await orders.get_order(first.order_id)
    await _paid(h.user)

    second = await h.launch()

    assert second.order_id != first.order_id
    assert await orders.get_order(first.order_id) == before
    assert len(h.sessions) == 2
    assert h.sessions[0]["id"] == first.session_id
    assert h.sessions[0]["status"] == "expired"
    assert h.sessions[1]["id"] == second.session_id


@pytest.mark.parametrize("state", ["missing_election", "paid_election", "past_due"])
async def test_fixed_model_free_source_acquires_without_election_detour(
    monkeypatch, state
):
    h = await _acquisition(monkeypatch)
    async with db.pool.connection() as conn:
        if state == "missing_election":
            await conn.execute(
                "DELETE FROM app.membership_tier_elections WHERE user_id=%s",
                (h.user["id"],),
            )
        elif state == "paid_election":
            await membership_tier_elections.record_election(
                h.user["id"], "paid", conn=conn
            )
        else:
            await conn.execute(
                "UPDATE app.memberships SET status='past_due' WHERE user_id=%s",
                (h.user["id"],),
            )
        await conn.commit()
    before = await memberships.get_membership(h.user["id"])
    elected_before = await membership_tier_elections.read_election(h.user["id"])
    launch = await h.launch()
    order = await orders.get_order(launch.order_id)
    composition = order["metadata"]["special_offer_composition"]
    assert composition["buyer_class"] == "NEW_MEMBER"
    assert composition["membership_grant"] is True
    assert composition["membership_period_days"] == 30
    assert composition["total_amount_minor"] == 19900
    assert await memberships.get_membership(h.user["id"]) == before
    assert await membership_tier_elections.read_election(h.user["id"]) == elected_before
    assert len(h.sessions) == 1


@pytest.mark.parametrize("status", ["past_due", "expired", "canceled"])
@pytest.mark.parametrize(
    "has_subscription", [False, True], ids=["no-billing", "existing-billing"]
)
async def test_fixed_model_inactive_membership_does_not_block_purchase(
    monkeypatch,
    status,
    has_subscription,
):
    h = await _acquisition(monkeypatch)
    now = datetime.now(timezone.utc)
    existing = await _paid(h.user) if has_subscription else None
    before = await memberships.upsert_membership_record(
        h.user["id"],
        status=status,
        source="purchase" if has_subscription else "coupon",
        effective_at=now - timedelta(days=10),
        expires_at=now - timedelta(seconds=1),
        canceled_at=now - timedelta(days=1) if status == "canceled" else None,
        ended_at=None,
        provider="stripe" if has_subscription else None,
        provider_customer_id=existing["provider_customer_id"] if existing else None,
        provider_subscription_id=existing["provider_subscription_id"]
        if existing
        else None,
        allow_downgrade=True,
    )
    launch = await h.launch()
    order = await orders.get_order(launch.order_id)
    composition = order["metadata"]["special_offer_composition"]
    assert composition["buyer_class"] == (
        "CURRENT_MEMBER" if has_subscription else "NEW_MEMBER"
    )
    assert composition["membership_grant"] is (not has_subscription)
    assert composition["membership_component_minor"] == (
        0 if has_subscription else 13000
    )
    assert composition["total_amount_minor"] == 19900
    assert await memberships.get_membership(h.user["id"]) == before
    assert len(h.sessions) == 1


async def test_fixed_model_freeze_committed_before_provider(monkeypatch):
    import os

    import psycopg
    from psycopg.conninfo import conninfo_to_dict

    h = await _acquisition(monkeypatch)
    original = checkout.stripe.checkout.Session.create
    observations = []

    def create(**kwargs):
        target = conninfo_to_dict(db.pool.conninfo)
        configured = conninfo_to_dict(os.environ["DATABASE_URL"])
        assert target["host"] in {"localhost", "127.0.0.1"}
        assert (
            target["host"], target.get("port", "5432"), target["dbname"]
        ) == (
            configured["host"], configured.get("port", "5432"), configured["dbname"]
        )
        with psycopg.connect(
            db.pool.conninfo, options="-c default_transaction_read_only=on"
        ) as conn:
            order_id = kwargs["metadata"]["order_id"]
            composition = conn.execute(
                "SELECT metadata->'special_offer_composition' FROM app.orders WHERE id=%s",
                (order_id,),
            ).fetchone()[0]
            courses = conn.execute(
                "SELECT count(*) FROM app.special_offer_order_courses WHERE order_id=%s",
                (order_id,),
            ).fetchone()[0]
            attempts = conn.execute(
                "SELECT count(*) FROM app.checkout_attempts WHERE order_id=%s",
                (order_id,),
            ).fetchone()[0]
            assert composition["buyer_class"] == "FREE_NYFIKEN"
            assert courses == composition["course_count"] == 1
            assert attempts == 1
            observations.append(composition)
        assert all(isinstance(v, str) for v in kwargs["metadata"].values())
        assert "special_offer_composition" not in kwargs["metadata"]
        return original(**kwargs)

    monkeypatch.setattr('app.stripe_client_facade.checkout.Session.create', create)
    await h.launch()
    assert len(observations) == 1


async def test_fixed_model_attempt_failure_rolls_back_order_and_snapshot(monkeypatch):
    h = await _acquisition(monkeypatch)
    monkeypatch.setattr(
        checkout.checkout_attempts_repo,
        "attach_order",
        AsyncMock(side_effect=RuntimeError("synthetic attach failure")),
    )
    with pytest.raises(RuntimeError, match="synthetic attach failure"):
        await h.launch()
    assert await orders.list_user_orders(h.user["id"]) == []
    assert h.sessions == []
    async with db.pool.connection() as conn:
        row = await (
            await conn.execute(
                "SELECT count(*) FROM app.checkout_attempts WHERE user_id=%s",
                (h.user["id"],),
            )
        ).fetchone()
        assert row[0] == 0


async def test_fixed_model_missing_row_is_coordinated_before_classification(
    monkeypatch,
):
    import asyncio

    h = await _acquisition(monkeypatch)
    original = checkout.membership_support_repo.membership_subject_session
    entered = asyncio.Event()
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def coordinated(user_id):
        entered.set()
        async with original(user_id) as conn:
            yield conn

    async with original(h.user["id"]) as writer:
        monkeypatch.setattr(
            checkout.membership_support_repo, "membership_subject_session", coordinated
        )
        task = asyncio.create_task(h.launch())
        await asyncio.wait_for(entered.wait(), timeout=5)
        assert not task.done()
        await writer.execute(
            "DELETE FROM app.memberships WHERE user_id=%s", (h.user["id"],)
        )
        await writer.commit()
    launched = await asyncio.wait_for(task, timeout=5)
    order = await orders.get_order(launched.order_id)
    composition = order["metadata"]["special_offer_composition"]
    assert composition["buyer_class"] == "NEW_MEMBER"
    assert composition["membership_grant"] is True
    assert composition["classification_provenance"]["membership_id"] is None
    assert await memberships.get_membership(h.user["id"]) is None
    assert len(h.sessions) == 1


async def test_fixed_model_historical_pending_order_is_not_backfilled(monkeypatch):
    h = await _acquisition(monkeypatch)
    (
        offer,
        readiness,
        courses,
    ) = await checkout.special_offer_checkout_service._load_checkout_authority(
        None, special_offer_id=h.offer.id
    )
    subject = checkout.special_offer_checkout_service._validate_checkout_subject(
        offer=offer, readiness=readiness, course_rows=courses
    )
    prepared = (
        await acquisition_intent_service.prepare_special_offer_acquisition_checkout(
            user=h.user,
            intent_id=h.intent_id,
            intent_token="step1-synthetic-intent-token",
            special_offer_id=str(h.offer.id),
        )
    )
    metadata = checkout._checkout_metadata(
        subject,
        user_id=h.user["id"],
        stripe_mode="test",
        acquisition_metadata=prepared.metadata,
        intro_eligibility_metadata=None,
    )
    historical = await orders.get_or_create_pending_special_offer_checkout_order(
        user_id=h.user["id"],
        special_offer_id=subject.special_offer_id,
        teacher_id=subject.teacher_id,
        amount_cents=subject.amount_cents,
        currency=subject.currency,
        price_id=subject.stripe_price_id,
        special_offer_state_hash=subject.state_hash,
        snapshot_signature=subject.snapshot_signature,
        snapshot_courses=subject.snapshot_courses,
        metadata=metadata,
        checkout_type=checkout.SPECIAL_OFFER_ACQUISITION_CHECKOUT_TYPE,
    )
    with pytest.raises(checkout.SpecialOfferAdmissionError):
        await h.launch()
    assert await orders.get_order(historical["id"]) == historical
    assert h.sessions == []


@pytest.mark.parametrize(
    "field,value",
    [
        ("format_version", 99),
        ("membership_component_minor", -1),
        ("composition_digest", "bad"),
        ("unexpected_field", True),
    ],
)
async def test_fixed_model_malformed_frozen_document_is_not_reused(
    monkeypatch, field, value
):
    from psycopg.types.json import Jsonb

    h = await _acquisition(monkeypatch)
    first = await h.launch()
    before = await orders.get_order(first.order_id)
    metadata = before["metadata"]
    metadata["special_offer_composition"][field] = value
    async with db.pool.connection() as conn:
        await conn.execute(
            "UPDATE app.orders SET metadata=%s WHERE id=%s",
            (Jsonb(metadata), first.order_id),
        )
        await conn.commit()
    with pytest.raises(checkout.SpecialOfferAdmissionError):
        await h.launch()
    assert (await orders.get_order(first.order_id))["metadata"] == metadata
    assert len(h.sessions) == 1


async def test_fixed_model_generic_writer_cannot_create_composition(monkeypatch):
    h = await _acquisition(monkeypatch)
    with pytest.raises(ValueError):
        await orders.create_order(
            user_id=h.user["id"],
            course_id=None,
            bundle_id=None,
            order_type="subscription",
            amount_cents=13000,
            currency="sek",
            metadata={"special_offer_composition": {}},
        )
    assert await orders.list_user_orders(h.user["id"]) == []


async def test_fixed_model_current_membership_without_invoice_is_content_only(
    monkeypatch,
):
    h = await _acquisition(monkeypatch)
    await _paid(h.user)
    original = checkout.membership_support_repo.read_special_offer_buyer_facts

    async def facts(*args, **kwargs):
        result = await original(*args, **kwargs)
        for order in result["orders"]:
            order["payments"] = []
        return result

    monkeypatch.setattr(
        checkout.membership_support_repo, "read_special_offer_buyer_facts", facts
    )
    before = await memberships.get_membership(h.user["id"])
    launch = await h.launch()
    order = await orders.get_order(launch.order_id)
    composition = order["metadata"]["special_offer_composition"]
    assert composition["buyer_class"] == "CURRENT_MEMBER"
    assert composition["membership_grant"] is False
    assert composition["membership_component_minor"] == 0
    assert (
        composition["total_amount_minor"]
        == composition["content_component_minor"]
        == 19900
    )
    assert await memberships.get_membership(h.user["id"]) == before
    assert len(h.sessions) == 1


async def test_fixed_model_conflicting_current_payment_blocks_free_class(monkeypatch):
    h = await _acquisition(monkeypatch)
    await _paid(h.user)
    original = checkout.membership_support_repo.read_special_offer_buyer_facts

    async def facts(*args, **kwargs):
        result = await original(*args, **kwargs)
        result["membership"].update(
            source="free",
            status="active",
            expires_at=None,
            provider=None,
            provider_customer_id=None,
            provider_subscription_id=None,
        )
        return result

    monkeypatch.setattr(
        checkout.membership_support_repo, "read_special_offer_buyer_facts", facts
    )
    with pytest.raises(checkout.SpecialOfferAdmissionError):
        await h.launch()
    assert h.sessions == []


async def test_fixed_model_parallel_checkout_uses_one_order_and_provider_key(
    monkeypatch,
):
    import asyncio
    import threading

    h = await _acquisition(monkeypatch)
    rendezvous = threading.Barrier(2, timeout=8)
    keys = []
    session_id = f"cs_{uuid4().hex}"

    def create(**kwargs):
        keys.append((kwargs["idempotency_key"], kwargs["metadata"]["order_id"]))
        rendezvous.wait()
        now = int(datetime.now(timezone.utc).timestamp())
        return {
            "id": session_id,
            "url": "https://checkout.test/idempotent",
            "created": now,
            "expires_at": now + 1800,
        }

    monkeypatch.setattr('app.stripe_client_facade.checkout.Session.create', create)
    first, second = await asyncio.wait_for(
        asyncio.gather(h.launch(), h.launch()), timeout=12
    )
    assert first.order_id == second.order_id
    assert first.session_id == second.session_id == session_id
    assert len(keys) == 2 and keys[0] == keys[1]
    assert len(await orders.list_user_orders(h.user["id"], status="pending")) == 1


async def test_fixed_model_route_preserves_unrelated_errors(monkeypatch):
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    from app.auth import get_current_user
    from app.routes.special_offers import router

    h = await _acquisition(monkeypatch)
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_current_user] = lambda: h.user
    failure = checkout.special_offer_checkout_service.SpecialOfferCheckoutError(
        "offer_not_found", status_code=404
    )
    monkeypatch.setattr(
        checkout, "create_checkout_session", AsyncMock(side_effect=failure)
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            f"/api/special-offers/{h.offer.id}/acquisition-checkout-session",
            json={
                "acquisition_intent_id": h.intent_id,
                "acquisition_intent_token": "synthetic",
            },
        )
    assert response.status_code == 404
    assert response.json() == {"detail": {"error_code": "offer_not_found"}}
    assert h.sessions == []


async def _step3_session(h):
    launch = await h.launch()
    order = await orders.get_order(launch.order_id)
    return order, {
        "id": launch.session_id,
        "client_reference_id": str(order["id"]),
        "metadata": dict(h.sessions[0]["request"]["metadata"]),
        "mode": "payment",
        "livemode": False,
        "status": "complete",
        "payment_status": "paid",
        "amount_total": order["amount_cents"],
        "currency": order["currency"],
        "payment_intent": f"pi_{uuid4().hex}",
        "customer": order["stripe_customer_id"],
        "created": int(datetime.now(timezone.utc).timestamp()),
    }


async def _step3_enrollments(h):
    async with db.pool.connection() as conn:
        cur = await conn.execute(
            "SELECT count(*) FROM app.course_enrollments WHERE user_id=%s",
            (h.user["id"],),
        )
        return (await cur.fetchone())[0]


async def test_step3_r6_payment_survives_competing_right(monkeypatch):
    h = await _acquisition(monkeypatch)
    original_order, session = await _step3_session(h)
    original = fulfillment._fulfill_fixed_order
    before = None

    async def conflict(order_id, user_id):
        nonlocal before
        paid = await orders.get_order(order_id)
        assert paid["status"] == "paid"
        assert paid["metadata"]["special_offer_fulfillment"]["status"] == "pending"
        before = await _paid(h.user)
        return await original(order_id, user_id)

    monkeypatch.setattr(fulfillment, "_fulfill_fixed_order", conflict)
    defer = AsyncMock()
    monkeypatch.setattr(subscription_service, "defer_membership_billing_until", defer)
    result = await fulfillment.handle_checkout_session_completion(
        session, "checkout.session.completed"
    )
    paid = await orders.get_order(original_order["id"])
    assert result["status"] == "blocked"
    assert paid["status"] == "paid"
    assert (await payments.get_latest_payment_for_order(paid["id"]))["status"] == "paid"
    assert (
        paid["metadata"]["special_offer_composition"]
        == original_order["metadata"]["special_offer_composition"]
    )
    receipt = paid["metadata"]["special_offer_fulfillment"]
    assert receipt["conflict_provenance"]["membership_id"] == str(
        before["membership_id"]
    )
    assert (
        receipt["membership_delivered"] is False
        and receipt["courses_complete"] is False
    )
    assert await memberships.get_membership(h.user["id"]) == before
    assert await _step3_enrollments(h) == 0
    defer.assert_not_awaited()
    assert len(h.sessions) == 1
    monkeypatch.setattr(fulfillment, "_fulfill_fixed_order", original)
    replay = await fulfillment.handle_checkout_session_completion(
        session, "checkout.session.completed", stripe_event_id=f"evt_{uuid4().hex}"
    )
    assert replay["status"] == "blocked"
    assert (await orders.get_order(paid["id"]))["metadata"] == paid["metadata"]


@pytest.mark.parametrize(
    "point",
    ["before_t1", "after_t1", "during_membership", "after_membership", "after_t2"],
)
@pytest.mark.parametrize("legacy_composition", [False, True], ids=["v2", "legacy-v1"])
async def test_step3_crash_matrix(monkeypatch, point, legacy_composition):
    h = await _acquisition(monkeypatch, legacy_composition=legacy_composition)
    order, session = await _step3_session(h)
    before = await memberships.get_membership(h.user["id"])
    event_id = f"evt_{uuid4().hex}"

    async def fail(*args, **kwargs):
        raise RuntimeError("synthetic crash")

    target, name = {
        "before_t1": (payments, "mark_order_paid"),
        "after_t1": (fulfillment, "_fulfill_fixed_order"),
        "during_membership": (memberships, "upsert_membership_record"),
        "after_membership": (fulfillment, "_fulfill_special_offer_order"),
        "after_t2": (fulfillment, "sync_onboarding_state"),
    }[point]
    with monkeypatch.context() as patch:
        patch.setattr(target, name, fail)
        with pytest.raises(fulfillment.SpecialOfferFulfillmentError):
            await fulfillment.handle_checkout_session_completion(
                session, "checkout.session.completed", stripe_event_id=event_id
            )
    intermediate = await orders.get_order(order["id"])
    payment = await payments.get_latest_payment_for_order(order["id"])
    if point == "before_t1":
        assert payment is None and intermediate["status"] == "pending"
        assert "special_offer_fulfillment" not in intermediate["metadata"]
    else:
        assert payment["status"] == intermediate["status"] == "paid"
        assert intermediate["metadata"]["special_offer_fulfillment"]["status"] == (
            "fulfilled" if point == "after_t2" else "pending"
        )
    if point != "after_t2":
        assert await memberships.get_membership(h.user["id"]) == before
        assert await _step3_enrollments(h) == 0
    monkeypatch.setattr(fulfillment, "sync_onboarding_state", AsyncMock())
    result = await fulfillment.handle_checkout_session_completion(
        session, "checkout.session.completed", stripe_event_id=event_id
    )
    assert result["status"] == "fulfilled"
    delivered = await orders.get_order(order["id"])
    member = await memberships.get_membership(h.user["id"])
    if point == "after_t2":
        assert delivered["metadata"] == intermediate["metadata"]
    for replay_id in (event_id, f"evt_{uuid4().hex}"):
        await fulfillment.handle_checkout_session_completion(
            session, "checkout.session.completed", stripe_event_id=replay_id
        )
        assert await memberships.get_membership(h.user["id"]) == member
        assert (await orders.get_order(order["id"]))["metadata"] == delivered[
            "metadata"
        ]
    assert await _step3_enrollments(h) == 1
    async with db.pool.connection() as conn:
        cur = await conn.execute(
            "SELECT count(*) FROM app.payments WHERE order_id=%s", (order["id"],)
        )
        assert (await cur.fetchone())[0] == 1


@pytest.mark.parametrize(
    "field,value",
    [
        ("status", None),
        ("status", ""),
        ("status", True),
        ("payment_status", None),
        ("payment_status", "unpaid"),
        ("mode", "subscription"),
        ("mode", None),
        ("subscription", "sub_invalid"),
        ("payment_intent", {}),
        ("payment_intent", ""),
        ("payment_intent", "pi_ "),
        ("payment_intent", "pi_bad reference"),
        ("amount_total", True),
        ("amount_total", "19900"),
        ("amount_total", 19901),
        ("currency", "usd"),
        ("livemode", None),
        ("livemode", True),
        ("customer", "cus_wrong"),
        ("client_reference_id", "00000000-0000-0000-0000-000000000099"),
    ],
)
@pytest.mark.parametrize("legacy_composition", [False, True], ids=["v2", "legacy-v1"])
async def test_step3_strict_settlement_negative(
    monkeypatch, field, value, legacy_composition
):
    h = await _acquisition(monkeypatch, legacy_composition=legacy_composition)
    order, session = await _step3_session(h)
    session[field] = value
    with pytest.raises(fulfillment.SpecialOfferCheckoutValidationError):
        await fulfillment.handle_checkout_session_completion(
            session, "checkout.session.completed"
        )
    assert await payments.get_latest_payment_for_order(order["id"]) is None
    assert (await orders.get_order(order["id"]))["metadata"] == order["metadata"]
    assert await _step3_enrollments(h) == 0


@pytest.mark.parametrize(
    "key", ["special_offer_composition", "special_offer_fulfillment"]
)
@pytest.mark.parametrize("value", [None, {}, {"status": "fulfilled"}])
async def test_step3_generic_reserved_metadata_rejected(monkeypatch, key, value):
    h = await _acquisition(monkeypatch)
    order, _ = await _step3_session(h)
    with pytest.raises(ValueError):
        await orders.set_order_checkout_reference(
            order_id=order["id"],
            checkout_id=order["stripe_checkout_id"],
            payment_intent=None,
            metadata_patch={key: value},
        )
    assert (await orders.get_order(order["id"]))["metadata"] == order["metadata"]


async def test_step3_paid_expired_after_checkout_still_no_membership(monkeypatch):
    h = await _acquisition(monkeypatch)
    await _paid(h.user)
    order, session = await _step3_session(h)
    async with db.pool.connection() as conn:
        await conn.execute(
            (
                "UPDATE app.memberships SET effective_at=now()-interval '40 days', expires_at=now()-interval '10 days' "
                'WHERE user_id=%s'
            ),
            (h.user["id"],),
        )
        await conn.commit()
    before = await memberships.get_membership(h.user["id"])
    monkeypatch.setattr(
        memberships,
        "upsert_membership_record",
        AsyncMock(side_effect=AssertionError("no membership write")),
    )
    monkeypatch.setattr(fulfillment, "sync_onboarding_state", AsyncMock())
    await fulfillment.handle_checkout_session_completion(
        session, "checkout.session.completed"
    )
    assert await memberships.get_membership(h.user["id"]) == before
    receipt = (await orders.get_order(order["id"]))["metadata"][
        "special_offer_fulfillment"
    ]
    assert receipt["status"] == "fulfilled" and receipt["membership_delivered"] is False
    assert receipt["membership_start"] is receipt["membership_end"] is None


async def test_step3_refunded_pending_never_delivers(monkeypatch):
    h = await _acquisition(monkeypatch)
    order, session = await _step3_session(h)
    with monkeypatch.context() as patch:
        patch.setattr(
            fulfillment,
            "_fulfill_fixed_order",
            AsyncMock(side_effect=RuntimeError("after T1")),
        )
        with pytest.raises(fulfillment.SpecialOfferFulfillmentError):
            await fulfillment.handle_checkout_session_completion(
                session, "checkout.session.completed"
            )
    paid = await orders.get_order(order["id"])
    # Existing canonical refund writer; no new refund economics are introduced.
    await orders.mark_order_refunded(
        order["id"], payment_intent=session["payment_intent"]
    )
    result = await fulfillment.handle_checkout_session_completion(
        session, "checkout.session.completed"
    )
    after = await orders.get_order(order["id"])
    assert result["status"] == after["status"] == "refunded"
    assert after["metadata"] == paid["metadata"]
    assert await _step3_enrollments(h) == 0


@pytest.mark.parametrize(
    "mismatch", ["order", "provider", "reference", "amount", "currency", "environment"]
)
async def test_step3_payment_dedup_requires_exact_identity(monkeypatch, mismatch):
    h = await _acquisition(monkeypatch)
    order, session = await _step3_session(h)
    values = dict(
        order_id=order["id"],
        provider="stripe",
        provider_reference=session["payment_intent"],
        status="paid",
        amount_cents=order["amount_cents"],
        currency="sek",
        provider_environment="test",
    )
    if mismatch == "order":
        other = await orders.create_order(
            user_id=h.user["id"],
            course_id=None,
            bundle_id=None,
            order_type="subscription",
            amount_cents=19900,
            currency="sek",
        )
        values["order_id"] = other["id"]
    elif mismatch == "provider":
        values["provider"] = "apple"
    elif mismatch == "reference":
        values["provider_reference"] = f"pi_{uuid4().hex}"
    elif mismatch == "amount":
        values["amount_cents"] = 1
    elif mismatch == "currency":
        values["currency"] = "usd"
    else:
        values["provider_environment"] = "live"
    await payments.record_payment(**values)
    with pytest.raises(fulfillment.SpecialOfferCheckoutValidationError):
        await fulfillment.handle_checkout_session_completion(
            session, "checkout.session.completed"
        )
    after = await orders.get_order(order["id"])
    assert after["status"] == "pending" and after["metadata"] == order["metadata"]
    assert await _step3_enrollments(h) == 0


@pytest.mark.parametrize(
    "field,value",
    [
        ("format_version", 99),
        ("composition_digest", "bad"),
        ("buyer_user_id", "00000000-0000-0000-0000-000000000099"),
    ],
)
async def test_step3_unknown_composition_never_uses_history(monkeypatch, field, value):
    from psycopg.types.json import Jsonb

    h = await _acquisition(monkeypatch)
    order, session = await _step3_session(h)
    composition = {**order["metadata"]["special_offer_composition"], field: value}
    async with db.pool.connection() as conn:
        await conn.execute(
            "UPDATE app.orders SET metadata=metadata || %s WHERE id=%s",
            (Jsonb({"special_offer_composition": composition}), order["id"]),
        )
        await conn.commit()
    with pytest.raises(fulfillment.SpecialOfferCheckoutValidationError):
        await fulfillment.handle_checkout_session_completion(
            session, "checkout.session.completed"
        )
    assert await payments.get_latest_payment_for_order(order["id"]) is None
    assert await _step3_enrollments(h) == 0


async def test_step3_different_events_concurrently_share_exact_order(monkeypatch):
    import asyncio

    h = await _acquisition(monkeypatch)
    order, session = await _step3_session(h)
    monkeypatch.setattr(fulfillment, "sync_onboarding_state", AsyncMock())
    original = fulfillment._fulfill_fixed_order
    arrived, proceed = asyncio.Event(), asyncio.Event()
    arrivals = 0

    async def barrier(order_id, user_id):
        nonlocal arrivals
        arrivals += 1
        if arrivals == 2:
            arrived.set()
        await proceed.wait()
        return await original(order_id, user_id)

    monkeypatch.setattr(fulfillment, "_fulfill_fixed_order", barrier)
    tasks = [
        asyncio.create_task(
            fulfillment.handle_checkout_session_completion(
                session,
                "checkout.session.completed",
                stripe_event_id=f"evt_{uuid4().hex}",
            )
        )
        for _ in range(2)
    ]
    try:
        await asyncio.wait_for(arrived.wait(), timeout=5)
        intermediate = await orders.get_order(order["id"])
        assert intermediate["status"] == "paid"
        assert (
            intermediate["metadata"]["special_offer_fulfillment"]["status"] == "pending"
        )
    finally:
        proceed.set()
    results = await asyncio.wait_for(asyncio.gather(*tasks), timeout=5)
    assert all(r["status"] == "fulfilled" for r in results)
    assert sum(r["created_count"] for r in results) == 1
    async with db.pool.connection() as conn:
        cur = await conn.execute(
            "SELECT count(*) FROM app.payments WHERE order_id=%s", (order["id"],)
        )
        assert (await cur.fetchone())[0] == 1


@pytest.mark.parametrize("mutation", ["revision", "terminal", "payment", "generation"])
async def test_step3_dedicated_fulfillment_writer_fail_closed(monkeypatch, mutation):
    h = await _acquisition(monkeypatch)
    order, session = await _step3_session(h)
    monkeypatch.setattr(fulfillment, "sync_onboarding_state", AsyncMock())
    await fulfillment.handle_checkout_session_completion(
        session, "checkout.session.completed"
    )
    delivered = await orders.get_order(order["id"])
    receipt = delivered["metadata"]["special_offer_fulfillment"]
    document = dict(receipt)
    revision = receipt["revision"]
    digest = receipt["composition_digest"]
    if mutation == "revision":
        revision -= 1
    elif mutation == "terminal":
        document["fulfilled_at"] = (
            datetime.fromisoformat(receipt["fulfilled_at"]) + timedelta(seconds=1)
        ).isoformat()
    elif mutation == "payment":
        document["payment_id"] = str(uuid4())
    else:
        digest = "bad"
    async with db.pool.connection() as conn:
        with pytest.raises(ValueError):
            await orders.write_special_offer_fulfillment(
                str(order["id"]),
                document=document,
                expected_revision=revision,
                expected_composition_digest=digest,
                conn=conn,
            )
        await conn.rollback()
    assert (await orders.get_order(order["id"]))["metadata"] == delivered["metadata"]


async def _step3b_block(monkeypatch, *, conflict="paid"):
    h = await _acquisition(monkeypatch)
    order, session = await _step3_session(h)
    original = fulfillment._fulfill_fixed_order
    conflict_member = None

    async def intervene(order_id, user_id):
        nonlocal conflict_member
        pending = await orders.get_order(order_id)
        assert pending["status"] == "paid"
        if conflict == "paid":
            conflict_member = await _paid(h.user)
        elif conflict == "deletion":
            async with db.pool.connection() as conn:
                await conn.execute(
                    "UPDATE app.auth_subjects SET deletion_state='deletion_requested', "
                    "deletion_requested_at=now() WHERE user_id=%s",
                    (user_id,),
                )
                await conn.commit()
        return await original(order_id, user_id)

    monkeypatch.setattr(fulfillment, "sync_onboarding_state", AsyncMock())
    with monkeypatch.context() as patch:
        patch.setattr(fulfillment, "_fulfill_fixed_order", intervene)
        result = await fulfillment.handle_checkout_session_completion(
            session, "checkout.session.completed", stripe_event_id=f"evt_{uuid4().hex}"
        )
    assert result["status"] == "blocked"
    frozen = await orders.get_order(order["id"])
    assert frozen["status"] == "paid"
    assert await _step3_enrollments(h) == 0
    return h, session, frozen, conflict_member


def _step3b_provenance(order):
    import hashlib
    import json

    document = order["metadata"]["special_offer_fulfillment"]["conflict_provenance"]
    assert document.get("format_version") == 1, "First block lacks typed provenance"
    assert document.get("resolver_generation") == "special_offer_bounded_local_v1"
    assert document["order_id"] == str(order["id"])
    assert document["buyer_user_id"] == str(order["user_id"])
    assert (
        document["composition_digest"]
        == order["metadata"]["special_offer_composition"]["composition_digest"]
    )
    content = {k: v for k, v in document.items() if k != "provenance_digest"}
    expected = hashlib.sha256(
        json.dumps(
            content,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode()
    ).hexdigest()
    assert document["provenance_digest"] == expected
    return document


async def test_step3b_first_block_preserves_exact_paid_source(monkeypatch):
    h, _, order, member = await _step3b_block(monkeypatch)
    document = _step3b_provenance(order)
    assert document["conflict_class"] == "C01"
    assert (
        document["resolution_tier"]
        == "TIER_2_DETERMINISTIC_LOCAL_RESOLUTION_WITH_CONDITIONS"
    )
    conflict = next(c for c in document["conflicts"] if c["conflict_class"] == "C01")
    assert conflict["source_entity_id"] == str(member["membership_id"])
    facts = conflict["facts"]
    assert facts["provider_customer_id"] == member["provider_customer_id"]
    assert facts["provider_subscription_id"] == member["provider_subscription_id"]
    assert facts["effective_at"] == member["effective_at"].isoformat()
    assert facts["expires_at"] == member["expires_at"].isoformat()
    assert len(facts["paid_rights"]) == 1
    assert facts["paid_rights"][0]["order_id"] != str(order["id"])
    assert facts["paid_rights"][0]["payment_id"]
    assert await memberships.get_membership(h.user["id"]) == member


async def test_step3b_unsupported_identity_is_durably_classified(monkeypatch):
    _, _, order, _ = await _step3b_block(monkeypatch, conflict="deletion")
    document = _step3b_provenance(order)
    assert document["conflict_class"] == "I02"
    assert document["resolution_tier"] == "TIER_4_OPERATOR_REVIEW_ONLY"
    assert document["recheckable"] is False
    assert document["conflicts"][0]["facts"]["deletion_requested_at"]


async def test_step3b_replay_keeps_original_evidence_after_current_state_change(
    monkeypatch,
):
    h, session, order, _ = await _step3b_block(monkeypatch)
    document = _step3b_provenance(order)
    # A deliberately changed current projection must never rewrite old evidence.
    async with db.pool.connection() as conn:
        await conn.execute(
            "UPDATE app.memberships SET status='expired',expires_at=now(),updated_at=now() WHERE user_id=%s",
            (h.user["id"],),
        )
        await conn.commit()
    for _ in range(2):
        result = await fulfillment.handle_checkout_session_completion(
            session, "checkout.session.completed", stripe_event_id=f"evt_{uuid4().hex}"
        )
        assert result["status"] == "blocked"
        assert (await orders.get_order(order["id"]))["metadata"] == order["metadata"]
    assert _step3b_provenance(await orders.get_order(order["id"])) == document
    assert await _step3_enrollments(h) == 0


@pytest.mark.parametrize("corruption", ["version", "digest", "tier", "owner"])
async def test_step3b_corrupt_provenance_cannot_replay(monkeypatch, corruption):
    import copy
    from psycopg.types.json import Jsonb

    _, session, order, _ = await _step3b_block(monkeypatch)
    metadata = copy.deepcopy(order["metadata"])
    document = metadata["special_offer_fulfillment"]["conflict_provenance"]
    if corruption == "version":
        document["format_version"] = 999
    elif corruption == "digest":
        document["provenance_digest"] = "0" * 64
    elif corruption == "tier":
        document["resolution_tier"] = "TIER_1_DETERMINISTIC_LOCAL_RESOLUTION"
    else:
        document["buyer_user_id"] = str(uuid4())
    async with db.pool.connection() as conn:
        await conn.execute(
            "UPDATE app.orders SET metadata=%s WHERE id=%s",
            (Jsonb(metadata), order["id"]),
        )
        await conn.commit()
    with pytest.raises(fulfillment.SpecialOfferFulfillmentError):
        await fulfillment.handle_checkout_session_completion(
            session, "checkout.session.completed"
        )
    assert (await orders.get_order(order["id"]))["metadata"] == metadata
    assert (await payments.get_latest_payment_for_order(order["id"]))[
        "status"
    ] == "paid"


async def test_step3b_original_gm7_attempt_is_preserved_without_claiming_termination(
    monkeypatch,
):
    from backend.tests.test_gm7_checkout_commercial_semantics import (
        _gm7_repository_open_attempt,
    )

    h = await _acquisition(monkeypatch)
    order, session = await _step3_session(h)
    original = fulfillment._fulfill_fixed_order
    attempt = competing_order = None

    async def intervene(order_id, user_id):
        nonlocal attempt, competing_order
        async with db.pool.connection() as conn:
            attempt, competing_order = await _gm7_repository_open_attempt(conn, h.user)
            await conn.commit()
        return await original(order_id, user_id)

    monkeypatch.setattr(fulfillment, "sync_onboarding_state", AsyncMock())
    with monkeypatch.context() as patch:
        patch.setattr(fulfillment, "_fulfill_fixed_order", intervene)
        result = await fulfillment.handle_checkout_session_completion(
            session, "checkout.session.completed"
        )
    assert result["status"] == "blocked"
    document = _step3b_provenance(await orders.get_order(order["id"]))
    conflict = next(c for c in document["conflicts"] if c["conflict_class"] == "C03")
    assert conflict["source_entity_id"] == str(competing_order["id"])
    source = conflict["facts"]["attempts"][0]
    assert source["attempt_id"] == str(attempt["id"])
    assert source["order_id"] == str(competing_order["id"])
    assert source["session_id"] == attempt["stripe_checkout_id"]
    assert source["product_key"] == "ordinary_membership"
    assert source["terminal_evidence"] is None
    assert await _step3_enrollments(h) == 0


@pytest.mark.parametrize("later_evidence", ["current_free", "lifecycle_log"])
async def test_step3b_later_projection_cannot_replace_original_conflict(
    monkeypatch, later_evidence
):
    h, session, order, _ = await _step3b_block(monkeypatch)
    document = _step3b_provenance(order)
    if later_evidence == "current_free":
        # Deliberately overwrite the test-owned current projection. This is not
        # product recovery authority and must not erase the original paid right.
        async with db.pool.connection() as conn:
            await conn.execute(
                "UPDATE app.memberships SET source='free',status='active',effective_at=now(),"
                "expires_at=NULL,canceled_at=NULL,ended_at=NULL,provider=NULL,"
                "provider_customer_id=NULL,provider_subscription_id=NULL WHERE user_id=%s",
                (h.user["id"],),
            )
            await conn.commit()
    else:
        await fulfillment.membership_support_repo.insert_billing_log(
            user_id=h.user["id"],
            step="membership_expired",
            info={"membership_id": document["membership_id"]},
        )
    result = await fulfillment.handle_checkout_session_completion(
        session, "checkout.session.completed", stripe_event_id=f"evt_{uuid4().hex}"
    )
    assert result["status"] == "blocked"
    assert (await orders.get_order(order["id"]))["metadata"] == order["metadata"]
    assert await _step3_enrollments(h) == 0


@pytest.mark.parametrize(
    "code",
    [
        "I01",
        "I02",
        "I03",
        "I04",
        "I05",
        "M01",
        "M02",
        "M03",
        "M04",
        "M05",
        "M06",
        "M07",
        "M08",
        "M09",
        "C01",
        "C02",
        "C03",
        "C04",
        "S01",
        "S02",
        "S03",
        "S04",
        "P01",
        "P02",
        "P03",
        "P04",
        "P05",
    ],
)
async def test_step3b_each_audited_class_has_exact_tier(monkeypatch, code):
    import copy

    h = await _acquisition(monkeypatch)
    order, _ = await _step3_session(h)
    free = await memberships.get_membership(h.user["id"])
    if code in {"C01", "C02", "C04", "P01", "P02", "P03", "P04", "P05"}:
        await _paid(h.user)
    async with db.pool.connection() as conn:
        facts = (
            await fulfillment.membership_support_repo.read_special_offer_buyer_facts(
                h.user["id"], conn=conn
            )
        )
        await conn.rollback()
    facts = copy.deepcopy(facts)
    now = datetime.now(timezone.utc)
    member = facts["membership"]
    if code == "I01":
        facts["identity"] = None
    elif code in {"I02", "I03", "I04"}:
        state, field = {
            "I02": ("deletion_requested", "deletion_requested_at"),
            "I03": ("tombstoned", "tombstoned_at"),
            "I04": ("anonymized", "anonymized_at"),
        }[code]
        facts["identity"].update(deletion_state=state, **{field: now})
    elif code == "I05":
        facts["identity"]["deletion_review_required"] = True
    elif code == "M01":
        facts["membership"] = None
    elif code == "M02":
        member["effective_at"] = now + timedelta(days=1)
    elif code in {"M03", "M05"}:
        member["status"] = "inactive" if code == "M03" else "past_due"
    elif code == "M04":
        member.update(
            source="coupon",
            effective_at=now - timedelta(days=2),
            expires_at=now - timedelta(days=1),
        )
    elif code == "M06":
        member["ended_at"] = now
    elif code == "M07":
        facts["election"] = None
    elif code == "M08":
        facts["election"]["elected_tier"] = "paid"
    elif code == "M09":
        member["canceled_at"] = now
    elif code == "C02":
        member.update(status="canceled", canceled_at=now)
    elif code == "C03":
        facts["orders"].append(
            {
                "id": uuid4(),
                "user_id": UUID(h.user["id"]),
                "order_type": "subscription",
                "status": "pending",
                "payments": [],
            }
        )
    elif code == "C04":
        facts["membership"] = free
    elif code.startswith("S"):
        member.update(
            source={
                "S01": "coupon",
                "S02": "referral",
                "S03": "invitation",
                "S04": "teacher_manual_grant",
            }[code],
            expires_at=now + timedelta(days=3),
        )
    elif code == "P01":
        member["provider"] = "apple_iap"
    elif code == "P02":
        facts["customers"].append(
            {"user_id": uuid4(), "customer_id": member["provider_customer_id"]}
        )
    elif code in {"P03", "P04", "P05"}:
        paid_order = next(
            o for o in facts["orders"] if o.get("order_type") == "subscription"
        )
        if code == "P03":
            paid_order["provider_customer_id"] = "cus_example_other"
        elif code == "P04":
            paid_order["payments"][0]["provider_environment"] = "live"
        else:
            paid_order["payments"][0]["raw_payload"]["period_start"] -= 1
    document = fulfillment._build_fixed_conflict_provenance(
        facts=facts, sources={}, order=order, now=now
    )
    item = next(c for c in document["conflicts"] if c["conflict_class"] == code)
    expected = (
        "TIER_2_DETERMINISTIC_LOCAL_RESOLUTION_WITH_CONDITIONS"
        if code in {"M02", "M04", "C01", "C02", "C03", "S01", "S02", "S03", "S04"}
        else "TIER_3_PROVIDER_EVIDENCE_REQUIRED"
        if code == "P01"
        else "TIER_5_UNRECOVERABLE_WITH_CURRENT_EVIDENCE"
        if code in {"M01", "P05"}
        else "TIER_4_OPERATOR_REVIEW_ONLY"
    )
    assert item["resolution_tier"] == expected
    assert item["authority_owner"] and item["source_entity_type"]
    assert document["recheckable"] is False


async def test_step3b_concurrent_replays_and_disappeared_membership_keep_receipt(
    monkeypatch,
):
    import asyncio

    h, session, order, _ = await _step3b_block(monkeypatch)
    async with db.pool.connection() as conn:
        await conn.execute(
            "DELETE FROM app.memberships WHERE user_id=%s", (h.user["id"],)
        )
        await conn.commit()
    gate = asyncio.Event()
    ready = [asyncio.Event(), asyncio.Event()]

    async def replay(index):
        ready[index].set()
        await gate.wait()
        return await fulfillment.handle_checkout_session_completion(
            session, "checkout.session.completed", stripe_event_id=f"evt_{uuid4().hex}"
        )

    tasks = [asyncio.create_task(replay(i)) for i in range(2)]
    await asyncio.gather(*(event.wait() for event in ready))
    gate.set()
    results = await asyncio.wait_for(asyncio.gather(*tasks), timeout=10)
    assert all(r["status"] == "blocked" for r in results)
    assert (await orders.get_order(order["id"]))["metadata"] == order["metadata"]
    assert await memberships.get_membership(h.user["id"]) is None
    assert await _step3_enrollments(h) == 0
    async with db.pool.connection() as conn:
        row = await conn.execute(
            "SELECT count(*) FROM app.payments WHERE order_id=%s", (order["id"],)
        )
        assert (await row.fetchone())[0] == 1


async def test_step3b_crash_before_block_commit_keeps_payment_and_retry_freezes_once(
    monkeypatch,
):
    h = await _acquisition(monkeypatch)
    order, session = await _step3_session(h)
    member = await _paid(h.user)
    writer = orders.write_special_offer_fulfillment
    monkeypatch.setattr(fulfillment, "sync_onboarding_state", AsyncMock())

    async def crash(order_id, **kwargs):
        result = await writer(order_id, **kwargs)
        if kwargs["document"]["status"] == "blocked":
            raise RuntimeError("crash after provenance UPDATE before commit")
        return result

    with monkeypatch.context() as patch:
        patch.setattr(orders, "write_special_offer_fulfillment", crash)
        with pytest.raises(fulfillment.SpecialOfferFulfillmentError):
            await fulfillment.handle_checkout_session_completion(
                session, "checkout.session.completed"
            )
    pending = await orders.get_order(order["id"])
    assert pending["status"] == "paid"
    assert pending["metadata"]["special_offer_fulfillment"]["status"] == "pending"
    assert (
        pending["metadata"]["special_offer_fulfillment"]["conflict_provenance"] is None
    )
    payment = await payments.get_latest_payment_for_order(order["id"])
    assert payment["status"] == "paid"
    await fulfillment.handle_checkout_session_completion(
        session, "checkout.session.completed"
    )
    blocked = await orders.get_order(order["id"])
    _step3b_provenance(blocked)
    await fulfillment.handle_checkout_session_completion(
        session, "checkout.session.completed", stripe_event_id=f"evt_{uuid4().hex}"
    )
    assert (await orders.get_order(order["id"]))["metadata"] == blocked["metadata"]
    assert (await payments.get_latest_payment_for_order(order["id"]))["id"] == payment[
        "id"
    ]
    assert await memberships.get_membership(h.user["id"]) == member
    assert await _step3_enrollments(h) == 0


async def test_step3b_membership_writer_waits_for_first_block_snapshot(monkeypatch):
    import asyncio

    h = await _acquisition(monkeypatch)
    order, session = await _step3_session(h)
    before = await _paid(h.user)
    entered, release, writer_started = asyncio.Event(), asyncio.Event(), asyncio.Event()
    reader = fulfillment.membership_support_repo.read_special_offer_conflict_sources
    monkeypatch.setattr(fulfillment, "sync_onboarding_state", AsyncMock())

    async def pause(*args, **kwargs):
        value = await reader(*args, **kwargs)
        entered.set()
        await release.wait()
        return value

    async def change():
        writer_started.set()
        return await memberships.upsert_membership_record(
            h.user["id"],
            status="expired",
            expires_at=datetime.now(timezone.utc),
            allow_downgrade=True,
        )

    with monkeypatch.context() as patch:
        patch.setattr(
            fulfillment.membership_support_repo,
            "read_special_offer_conflict_sources",
            pause,
        )
        delivery = asyncio.create_task(
            fulfillment.handle_checkout_session_completion(
                session, "checkout.session.completed"
            )
        )
        await asyncio.wait_for(entered.wait(), timeout=5)
        changer = asyncio.create_task(change())
        await writer_started.wait()
        await asyncio.sleep(0)
        assert not changer.done()
        release.set()
        result, _ = await asyncio.wait_for(
            asyncio.gather(delivery, changer), timeout=10
        )
    assert result["status"] == "blocked"
    frozen = await orders.get_order(order["id"])
    document = _step3b_provenance(frozen)
    assert (
        document["conflicts"][0]["facts"]["expires_at"]
        == before["expires_at"].isoformat()
    )
    await fulfillment.handle_checkout_session_completion(
        session, "checkout.session.completed"
    )
    assert (await orders.get_order(order["id"]))["metadata"] == frozen["metadata"]
    assert await _step3_enrollments(h) == 0


async def test_step3b_refunded_blocked_order_keeps_original_provenance(monkeypatch):
    h, session, order, _ = await _step3b_block(monkeypatch)
    async with db.pool.connection() as conn:
        await conn.execute(
            "UPDATE app.orders SET status='refunded' WHERE id=%s", (order["id"],)
        )
        await conn.commit()
    result = await fulfillment.handle_checkout_session_completion(
        session, "checkout.session.completed"
    )
    assert result["status"] == "refunded"
    assert (await orders.get_order(order["id"]))["metadata"] == order["metadata"]
    assert await _step3_enrollments(h) == 0


async def test_step3b_rehashed_arbitrary_nested_payload_is_rejected(monkeypatch):
    import copy

    _, _, order, _ = await _step3b_block(monkeypatch)
    document = copy.deepcopy(_step3b_provenance(order))
    document["conflicts"][0]["facts"]["paid_rights"][0]["raw_payload"] = {
        "arbitrary": "not source evidence"
    }
    document["provenance_digest"] = orders.special_offer_provenance_digest(document)
    with pytest.raises(ValueError):
        orders.validate_special_offer_conflict_provenance(document, order=order)


@pytest.mark.parametrize(
    "source", ["coupon", "referral", "invitation", "teacher_manual_grant"]
)
async def test_step3b_source_owned_grant_references_and_missing_binding(
    monkeypatch, source
):
    from app.repositories import referrals
    from app.services import referral_service

    h = await _acquisition(monkeypatch)
    order, session = await _step3_session(h)
    now = datetime.now(timezone.utc)
    monkeypatch.setattr(fulfillment, "sync_onboarding_state", AsyncMock())
    monkeypatch.setattr(membership_grant_service, "sync_onboarding_state", AsyncMock())
    await memberships.upsert_membership_record(
        h.user["id"],
        status="expired",
        source=source,
        effective_at=now - timedelta(days=2),
        expires_at=now - timedelta(days=1),
        allow_downgrade=True,
    )
    referral = None
    if source == "referral":
        referral = await referrals.create_referral_code(
            teacher_id=order["metadata"]["special_offer_composition"]["teacher_id"],
            code=uuid4().hex,
            email=h.user["email"],
            free_days=3,
        )
        await referral_service.redeem_referral(
            code=referral["code"], user_id=h.user["id"], email=h.user["email"]
        )
    elif source == "coupon":
        await membership_grant_service.grant_non_purchase_membership(
            user_id=h.user["id"],
            source=source,
            effective_at=now,
            expires_at=now + timedelta(days=3),
            audit_step="coupon_membership_grant_applied",
        )
    else:
        # A finite right without an independently persisted grant reference must
        # remain explicitly insufficient, never correlated by date similarity.
        await memberships.upsert_membership_record(
            h.user["id"],
            status="active",
            source=source,
            effective_at=now,
            expires_at=now + timedelta(days=3),
        )
    before = await memberships.get_membership(h.user["id"])
    result = await fulfillment.handle_checkout_session_completion(
        session, "checkout.session.completed"
    )
    assert result["status"] == "blocked"
    frozen = await orders.get_order(order["id"])
    document = _step3b_provenance(frozen)
    code = {
        "coupon": "S01",
        "referral": "S02",
        "invitation": "S03",
        "teacher_manual_grant": "S04",
    }[source]
    evidence = next(
        c["facts"] for c in document["conflicts"] if c["conflict_class"] == code
    )
    assert evidence["membership_id"] == str(before["membership_id"])
    if source in {"coupon", "referral"}:
        assert len(evidence["grant_references"]) == 1
        grant = evidence["grant_references"][0]
        assert grant["membership_id"] == str(before["membership_id"])
        assert grant["granted_expires_at"] == before["expires_at"].isoformat()
        if referral:
            assert grant["referral_id"] == str(referral["id"])
            assert grant["redeemed_by_user_id"] == h.user["id"]
            assert referral["code"] not in str(document)
    else:
        assert evidence["missing_source_binding"] is True
        assert evidence["grant_references"] == []
    assert document["recheckable"] is False
    assert await memberships.get_membership(h.user["id"]) == before
    assert await _step3_enrollments(h) == 0


async def test_step3b_later_unrelated_paid_right_does_not_replace_original(monkeypatch):
    h, session, order, old_member = await _step3b_block(monkeypatch)
    later_member = await _paid(h.user)
    assert (
        later_member["provider_subscription_id"]
        != old_member["provider_subscription_id"]
    )
    result = await fulfillment.handle_checkout_session_completion(
        session, "checkout.session.completed", stripe_event_id=f"evt_{uuid4().hex}"
    )
    assert result["status"] == "blocked"
    assert (await orders.get_order(order["id"]))["metadata"] == order["metadata"]
    assert await memberships.get_membership(h.user["id"]) == later_member
    assert await _step3_enrollments(h) == 0


async def test_step3b_existing_unversioned_block_is_never_backfilled(monkeypatch):
    from psycopg.types.json import Jsonb

    h, session, order, _ = await _step3b_block(monkeypatch)
    metadata = dict(order["metadata"])
    metadata["special_offer_fulfillment"] = dict(metadata["special_offer_fulfillment"])
    metadata["special_offer_fulfillment"]["conflict_provenance"] = {
        "membership_id": str(uuid4()),
        "source": "purchase",
    }
    async with db.pool.connection() as conn:
        await conn.execute(
            "UPDATE app.orders SET metadata=%s WHERE id=%s",
            (Jsonb(metadata), order["id"]),
        )
        await conn.commit()
    with pytest.raises(fulfillment.SpecialOfferFulfillmentError):
        await fulfillment.handle_checkout_session_completion(
            session, "checkout.session.completed"
        )
    assert (await orders.get_order(order["id"]))["metadata"] == metadata
    assert await _step3_enrollments(h) == 0


# Test concurrent reservations.


def _serialization_failures(monkeypatch, *, failures: int) -> list[str]:
    """The first ``failures`` reads of the buyer's facts inside the SERIALIZABLE
    freeze collide with a concurrent writer (SQLSTATE 40001)."""
    original = checkout.membership_support_repo.read_special_offer_buyer_facts
    calls: list[str] = []

    async def colliding(user_id, *, conn=None):
        calls.append(str(user_id))
        if len(calls) <= failures:
            raise psycopg.errors.SerializationFailure(
                "could not serialize access due to read/write dependencies"
            )
        return await original(user_id, conn=conn)

    monkeypatch.setattr(
        checkout.membership_support_repo, "read_special_offer_buyer_facts", colliding
    )
    return calls


async def test_teacher_freeze_retries_a_serialization_failure(monkeypatch):
    """Retry an initial reservation conflict before rejecting the purchase."""
    h = await _acquisition(monkeypatch)
    calls = _serialization_failures(monkeypatch, failures=2)

    launch = await h.launch()

    order = await orders.get_order(launch.order_id)
    assert order["amount_cents"] == 19900
    assert len(h.sessions) == 1
    _composition(order, "M-038")
    # Two collisions, then the freeze and the second freeze succeed.
    assert len(calls) >= 3


async def test_teacher_freeze_refuses_after_three_serialization_failures(monkeypatch):
    h = await _acquisition(monkeypatch)
    calls = _serialization_failures(monkeypatch, failures=3)

    with pytest.raises(checkout.SpecialOfferAdmissionError) as exc:
        await h.launch()

    assert exc.value.error_code == "special_offer_admission_unresolved"
    assert len(calls) == 3
    assert h.sessions == []
    async with db.pool.connection() as conn:
        cursor = await conn.execute(
            "SELECT count(*) FROM app.orders WHERE user_id = %s", (h.user["id"],)
        )
        assert (await cursor.fetchone())[0] == 0




async def _assert_fixed_delivery_counts(h, order_id, *, fulfilled):
    row = await orders.get_order(order_id)
    assert row["status"] == "paid"
    assert row["metadata"]["special_offer_fulfillment"]["status"] == (
        "fulfilled" if fulfilled else "pending"
    )
    assert await _step3_enrollments(h) == int(fulfilled)
    async with db.pool.connection() as conn:
        cur = await conn.execute(
            "SELECT count(*) FROM app.payments WHERE order_id=%s", (order_id,),
        )
        assert (await cur.fetchone())[0] == 1
        cur = await conn.execute(
            "SELECT count(*) FROM app.orders WHERE user_id=%s", (h.user["id"],),
        )
        assert (await cur.fetchone())[0] == 1
    return row


async def test_step3_retries_real_concurrent_paid_marker_conflict(monkeypatch):
    import asyncio

    h = await _acquisition(monkeypatch)
    order, session = await _step3_session(h)
    monkeypatch.setattr(fulfillment, "sync_onboarding_state", AsyncMock())
    original_fulfill = fulfillment._fulfill_fixed_order
    original_lock = fulfillment.membership_support_repo.lock_special_offer_acquisition_attempts
    original_marker = fulfillment._mark_checkout_attempt_paid
    both, proceed, snapshot, marked = (asyncio.Event() for _ in range(4))
    arrivals = lock_calls = marker_calls = 0
    conflicts = []

    async def coordinated_fulfill(order_id, user_id):
        nonlocal arrivals
        arrivals += 1
        if arrivals == 2:
            both.set()
        await proceed.wait()
        return await original_fulfill(order_id, user_id)

    async def coordinated_lock(user_id, *, conn):
        nonlocal lock_calls
        lock_calls += 1
        if lock_calls == 2:
            snapshot.set()
            await asyncio.wait_for(marked.wait(), timeout=5)
        try:
            return await original_lock(user_id, conn=conn)
        except psycopg.errors.SerializationFailure as exc:
            conflicts.append(exc.sqlstate)
            raise

    async def coordinated_marker(**kwargs):
        nonlocal marker_calls
        marker_calls += 1
        first = marker_calls == 1
        if first:
            await asyncio.wait_for(snapshot.wait(), timeout=5)
        await original_marker(**kwargs)
        if first:
            marked.set()

    monkeypatch.setattr(fulfillment, "_fulfill_fixed_order", coordinated_fulfill)
    monkeypatch.setattr(fulfillment, "_mark_checkout_attempt_paid", coordinated_marker)
    monkeypatch.setattr(
        fulfillment.membership_support_repo, "lock_special_offer_acquisition_attempts",
        coordinated_lock,
    )
    tasks = [asyncio.create_task(fulfillment.handle_checkout_session_completion(
        session, "checkout.session.completed", stripe_event_id=f"evt_{uuid4().hex}",
    )) for _ in range(2)]
    try:
        await asyncio.wait_for(both.wait(), timeout=5)
        proceed.set()
        results = await asyncio.wait_for(asyncio.gather(*tasks), timeout=5)
    finally:
        proceed.set()
        marked.set()
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    assert conflicts == ["40001"]
    assert lock_calls == 3
    assert all(result["status"] == "fulfilled" for result in results)
    assert sum(result["created_count"] for result in results) == 1
    await _assert_fixed_delivery_counts(h, order["id"], fulfilled=True)


def _collide_after_real_enrollment_writes(monkeypatch, *, failures, before_member):
    original = fulfillment.course_enrollments.fulfill_special_offer_order_snapshot
    transactions = []
    backends = []

    async def collide(*, order_id, user_id, special_offer_id, conn):
        cur = await conn.execute("SELECT pg_current_xact_id()::text, pg_backend_pid()")
        txid, pid = await cur.fetchone()
        transactions.append(txid)
        backends.append(pid)
        # A prior failed attempt must not leave its enrollment behind. The
        # current attempt's membership write is invisible on another connection.
        cur = await conn.execute(
            "SELECT count(*) FROM app.course_enrollments WHERE user_id=%s", (user_id,),
        )
        assert (await cur.fetchone())[0] == 0
        assert await memberships.get_membership(user_id) == before_member
        value = await original(
            order_id=order_id, user_id=user_id, special_offer_id=special_offer_id, conn=conn,
        )
        assert value["created_count"] == 1
        if len(transactions) <= failures:
            # PostgreSQL itself aborts the transaction after real writes.
            await conn.execute(
                "DO $$ BEGIN RAISE EXCEPTION 'synthetic serialization conflict' "
                "USING ERRCODE='40001'; END $$"
            )
        return value

    monkeypatch.setattr(
        fulfillment.course_enrollments, "fulfill_special_offer_order_snapshot", collide,
    )
    return transactions, backends


async def test_step3_serialization_retries_rollback_all_partial_writes(monkeypatch):
    h = await _acquisition(monkeypatch)
    order, session = await _step3_session(h)
    before = await memberships.get_membership(h.user["id"])
    onboard = AsyncMock()
    intent = AsyncMock()
    monkeypatch.setattr(fulfillment, "sync_onboarding_state", onboard)
    monkeypatch.setattr(fulfillment.acquisition_intent_service, "mark_membership_active_by_order", intent)
    transactions, backends = _collide_after_real_enrollment_writes(
        monkeypatch, failures=2, before_member=before,
    )
    result = await fulfillment.handle_checkout_session_completion(session, "checkout.session.completed")
    assert result["status"] == "fulfilled" and result["created_count"] == 1
    assert len(transactions) == len(set(transactions)) == 3
    assert len(set(backends)) == 1
    onboard.assert_awaited_once()
    intent.assert_awaited_once()
    row = await _assert_fixed_delivery_counts(h, order["id"], fulfilled=True)
    assert row["metadata"]["special_offer_fulfillment"]["revision"] == 2


async def test_step3_serialization_exhaustion_preserves_only_committed_settlement(monkeypatch):
    h = await _acquisition(monkeypatch)
    order, session = await _step3_session(h)
    before = await memberships.get_membership(h.user["id"])
    onboard = AsyncMock()
    intent = AsyncMock()
    monkeypatch.setattr(fulfillment, "sync_onboarding_state", onboard)
    monkeypatch.setattr(fulfillment.acquisition_intent_service, "mark_membership_active_by_order", intent)
    transactions, backends = _collide_after_real_enrollment_writes(
        monkeypatch, failures=3, before_member=before,
    )
    with pytest.raises(fulfillment.SpecialOfferFulfillmentError) as caught:
        await fulfillment.handle_checkout_session_completion(session, "checkout.session.completed")
    assert isinstance(caught.value.__cause__, psycopg.errors.SerializationFailure)
    assert len(transactions) == len(set(transactions)) == 3
    assert len(set(backends)) == 1
    assert await memberships.get_membership(h.user["id"]) == before
    onboard.assert_not_awaited()
    intent.assert_not_awaited()
    row = await _assert_fixed_delivery_counts(h, order["id"], fulfilled=False)
    assert row["metadata"]["special_offer_fulfillment"]["revision"] == 1


@pytest.mark.parametrize("failure_kind", ["runtime", "deadlock", "cancelled"])
async def test_step3_does_not_retry_other_errors_or_cancellation(monkeypatch, failure_kind):
    import asyncio

    h = await _acquisition(monkeypatch)
    order, session = await _step3_session(h)
    before = await memberships.get_membership(h.user["id"])
    original = fulfillment.course_enrollments.fulfill_special_offer_order_snapshot
    calls = 0
    onboard = AsyncMock()
    monkeypatch.setattr(fulfillment, "sync_onboarding_state", onboard)

    async def fail_after_writes(**kwargs):
        nonlocal calls
        calls += 1
        await original(**kwargs)
        if failure_kind == "runtime":
            raise RuntimeError("synthetic non-retryable failure")
        if failure_kind == "cancelled":
            raise asyncio.CancelledError()
        await kwargs["conn"].execute(
            "DO $$ BEGIN RAISE EXCEPTION 'synthetic deadlock' USING ERRCODE='40P01'; END $$"
        )

    monkeypatch.setattr(
        fulfillment.course_enrollments, "fulfill_special_offer_order_snapshot", fail_after_writes,
    )
    expected = asyncio.CancelledError if failure_kind == "cancelled" else fulfillment.SpecialOfferFulfillmentError
    with pytest.raises(expected):
        await fulfillment.handle_checkout_session_completion(session, "checkout.session.completed")
    assert calls == 1
    assert await memberships.get_membership(h.user["id"]) == before
    onboard.assert_not_awaited()
    await _assert_fixed_delivery_counts(h, order["id"], fulfilled=False)


async def test_step3_serialization_after_commit_never_repeats_delivery(monkeypatch):
    h = await _acquisition(monkeypatch)
    order, session = await _step3_session(h)
    original = fulfillment.course_enrollments.fulfill_special_offer_order_snapshot
    deliver = AsyncMock(wraps=original)
    onboard = AsyncMock(side_effect=psycopg.errors.SerializationFailure("postcommit conflict"))
    monkeypatch.setattr(fulfillment.course_enrollments, "fulfill_special_offer_order_snapshot", deliver)
    monkeypatch.setattr(fulfillment, "sync_onboarding_state", onboard)
    with pytest.raises(fulfillment.SpecialOfferFulfillmentError):
        await fulfillment.handle_checkout_session_completion(session, "checkout.session.completed")
    deliver.assert_awaited_once()
    onboard.assert_awaited_once()
    delivered = await _assert_fixed_delivery_counts(h, order["id"], fulfilled=True)
    member = await memberships.get_membership(h.user["id"])
    monkeypatch.setattr(fulfillment, "sync_onboarding_state", AsyncMock())
    replay = await fulfillment.handle_checkout_session_completion(session, "checkout.session.completed")
    assert replay["created_count"] == 0
    deliver.assert_awaited_once()
    assert await memberships.get_membership(h.user["id"]) == member
    assert (await orders.get_order(order["id"]))["metadata"] == delivered["metadata"]
