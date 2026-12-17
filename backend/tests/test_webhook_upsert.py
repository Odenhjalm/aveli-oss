import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app import db, repositories
from app.config import settings
from app.repositories import courses as courses_repo
from app.repositories import checkout_attempts, memberships, stripe_customers
from app.services import second_subscription_cancellation, subscription_service

from .utils import register_user
from .test_onboarding_checkout_attempt_phase3_webhook import (
    _gm7_event_payload,
    _gm7_replacement_fixture,
)


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.anyio("asyncio")
async def test_gm7_reconciled_completed_webhook_retains_original_event_and_replays_once(async_client, monkeypatch):
    from app.routes import stripe_webhooks

    fixture = await _gm7_replacement_fixture(async_client)
    before = await memberships.get_membership(fixture["user_id"])
    event_id = f"evt_ingress_gm7_{fixture['suffix']}"
    event = {"id": event_id, "type": "checkout.session.completed",
             "data": {"object": _gm7_event_payload(fixture, "checkout.session.completed")}}
    monkeypatch.setattr(stripe_webhooks.stripe_mode, "resolve_stripe_context", lambda: object())
    monkeypatch.setattr(stripe_webhooks.stripe_mode, "resolve_webhook_secret", lambda *_: ("whsec_local_fake", "test"))
    monkeypatch.setattr('app.stripe_client_facade.Webhook.construct_event', lambda **_: event)

    async def no_provider_action(*args, **kwargs):
        raise AssertionError("a replaced predecessor must use manual reconciliation")

    monkeypatch.setattr(second_subscription_cancellation, "enqueue", no_provider_action)
    for _ in range(2):
        response = await async_client.post(
            "/api/stripe/webhook", content=json.dumps(event), headers={"stripe-signature": "local_fake"},
        )
        assert response.status_code == 200, response.text
    async with db.pool.connection() as conn:
        cursor = await conn.execute("SELECT payload, metadata FROM app.payment_events WHERE event_id = %s", (event_id,))
        saved = await cursor.fetchone()
    assert saved[0] == event
    assert saved[1]["status"] == "completed"
    attempt = await checkout_attempts.get_attempt_by_id(fixture["old"]["attempt_id"])
    assert attempt["state"] == "superseded"
    assert str(attempt["superseded_by_attempt_id"]) == fixture["current"]["attempt_id"]
    assert attempt["metadata"]["gm7_reconciliation_required"] is True
    assert len(attempt["metadata"]["gm7_financial_events"]["items"]) == 1
    snapshot = await checkout_attempts.get_ordinary_purchase_snapshot(fixture["user_id"])
    recorded = [row for row in snapshot["payments"] if str(row["order_id"]) == fixture["old"]["order_id"]]
    assert len(recorded) == 1
    assert await memberships.get_membership(fixture["user_id"]) == before


class _FakePaymentEventClaim:
    def __init__(self, event_id: str, status: str) -> None:
        self.event_id = event_id
        self.status = status
        self.released = False

    @property
    def claimed(self) -> bool:
        return self.status == "claimed"

    @property
    def completed(self) -> bool:
        return self.status == "completed"

    @property
    def processing(self) -> bool:
        return self.status == "processing"

    async def release(self) -> None:
        self.released = True


async def _promote_to_teacher(user_id: str) -> None:
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                UPDATE app.auth_subjects
                   SET onboarding_state = 'completed',

                       role = 'teacher'
                 WHERE user_id = %s
                """,
                (user_id,),
            )
            await cur.execute(
                """
                INSERT INTO app.memberships (
                    membership_id,
                    user_id,
                    status,
                    effective_at,
                    expires_at,
                    source,
                    created_at,
                    updated_at
                )
                VALUES (%s, %s, 'active', now(), now() + interval '30 days', 'purchase', now(), now())
                ON CONFLICT (user_id) DO UPDATE
                SET status = 'active',
                    effective_at = COALESCE(app.memberships.effective_at, now()),
                    expires_at = now() + interval '30 days',
                    source = 'purchase',
                    updated_at = now()
                """,
                (str(uuid.uuid4()), user_id),
            )
            await conn.commit()


async def _cleanup_user(user_id: str) -> None:
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute("DELETE FROM app.orders WHERE user_id = %s", (user_id,))
            await cur.execute("DELETE FROM app.memberships WHERE user_id = %s", (user_id,))
            await cur.execute(
                "DELETE FROM app.course_enrollments WHERE user_id = %s",
                (user_id,),
            )
            await cur.execute(
                "DELETE FROM app.stripe_customers WHERE user_id = %s",
                (user_id,),
            )
            await cur.execute("DELETE FROM auth.users WHERE id = %s", (user_id,))
            await conn.commit()


async def _create_membership_order(
    *,
    user_id: str,
    customer_id: str,
    subscription_id: str | None = None,
):
    await stripe_customers.upsert_customer(user_id, customer_id)
    return await repositories.create_order(
        user_id=user_id,
        course_id=None,
        amount_cents=9900,
        currency="sek",
        metadata={"checkout_type": "membership", "source": "purchase"},
        order_type="subscription",
        stripe_subscription_id=subscription_id,
        stripe_customer_id=customer_id,
    )


async def _assert_entry_state_reactivation(
    async_client,
    *,
    headers: dict[str, str],
) -> None:
    response = await async_client.get("/entry-state", headers=headers)
    assert response.status_code == 200, response.text
    membership = response.json()["membership"]
    assert membership["lifecycle_state"] == "canceled_active_until_expiry"
    assert membership["future_billing_state"] == "no_more_billing"
    assert membership["can_reactivate"] is True
    assert "can_cancel_at_period_end" not in membership
    assert "can_purchase" not in membership


async def _cleanup_course(course_id: str) -> None:
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                "DELETE FROM app.course_enrollments WHERE course_id = %s",
                (course_id,),
            )
            await cur.execute("DELETE FROM app.orders WHERE course_id = %s", (course_id,))
            await cur.execute("DELETE FROM app.courses WHERE id = %s", (course_id,))
            await conn.commit()


async def _create_course(async_client, headers: dict[str, str], slug: str, price_amount_cents: int) -> str:
    response = await async_client.post(
        "/studio/courses",
        headers=headers,
        json={
            "title": f"Course {slug}",
            "slug": slug,
            "course_group_id": str(uuid.uuid4()),
            "price_amount_cents": price_amount_cents,
            "drip_enabled": False,
            "drip_interval_days": None,
        },
    )
    assert response.status_code == 200, response.text
    course_id = str(response.json()["id"])
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                UPDATE app.courses
                   SET visibility = 'public'::app.course_visibility,
                       content_ready = true,
                       required_enrollment_source =
                           'purchase'::app.course_enrollment_source,
                       stripe_product_id = %s,
                       active_stripe_price_id = %s,
                       sellable = true
                 WHERE id = %s
                """,
                (
                    f"prod_webhook_ready_{uuid.uuid4().hex}",
                    f"price_webhook_ready_{uuid.uuid4().hex}",
                    course_id,
                ),
            )
            await conn.commit()
    return course_id


async def _login_user(async_client, email: str, password: str) -> dict[str, str]:
    login_resp = await async_client.post(
        "/auth/login",
        json={"email": email, "password": password},
    )
    assert login_resp.status_code == 200, login_resp.text
    return {"Authorization": f"Bearer {login_resp.json()['access_token']}"}


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize("stripe_status", ["active", "trialing"])
async def test_subscription_updated_cancel_at_period_end_enters_canceled_lifecycle(
    async_client,
    stripe_status,
):
    headers, user_id, _ = await register_user(async_client)
    user_id = str(user_id)
    now = datetime.now(timezone.utc).replace(microsecond=0)
    access_ends_at = now + timedelta(days=30)
    subscription_id = f"sub_cancel_update_{stripe_status}_{uuid.uuid4().hex[:8]}"
    customer_id = f"cus_cancel_update_{uuid.uuid4().hex[:8]}"
    order = await _create_membership_order(
        user_id=user_id,
        customer_id=customer_id,
        subscription_id=subscription_id,
    )
    await repositories.upsert_membership_record(
        user_id,
        status="active",
        effective_at=now - timedelta(days=1),
        expires_at=None,
        canceled_at=None,
        ended_at=None,
        source="purchase",
        provider="stripe",
        provider_customer_id=customer_id,
        provider_subscription_id=subscription_id,
    )

    await subscription_service.process_event(
        {
            "id": f"evt_cancel_update_{uuid.uuid4().hex}",
            "object": "event",
            "livemode": False,
            "created": int(now.timestamp()),
            "type": "customer.subscription.updated",
            "data": {
                "object": {
                    "id": subscription_id,
                    "customer": customer_id,
                    "status": stripe_status,
                    "cancel_at_period_end": True,
                    "current_period_start": int(
                        (now - timedelta(days=1)).timestamp()
                    ),
                    "current_period_end": int(access_ends_at.timestamp())
                    if stripe_status == "active"
                    else None,
                    "cancel_at": int(access_ends_at.timestamp()),
                    "canceled_at": int(now.timestamp()),
                    "metadata": {
                        "checkout_type": "membership",
                        "source": "purchase",
                        "user_id": user_id,
                        "order_id": str(order["id"]),
                    },
                }
            },
        }
    )

    membership = await repositories.get_membership(user_id)
    assert membership is not None
    assert membership["status"] == "canceled"
    assert membership["source"] == "purchase"
    assert membership["provider"] == "stripe"
    assert membership["provider_subscription_id"] == subscription_id
    assert membership["expires_at"] == access_ends_at
    assert membership["canceled_at"] == now

    await _assert_entry_state_reactivation(async_client, headers=headers)


@pytest.mark.anyio("asyncio")
async def test_subscription_created_trialing_cancel_at_period_end_enters_canceled_lifecycle(
    async_client,
):
    headers, user_id, _ = await register_user(async_client)
    user_id = str(user_id)
    now = datetime.now(timezone.utc).replace(microsecond=0)
    access_ends_at = now + timedelta(days=30)
    subscription_id = f"sub_cancel_create_{uuid.uuid4().hex[:8]}"
    customer_id = f"cus_cancel_create_{uuid.uuid4().hex[:8]}"
    order = await _create_membership_order(
        user_id=user_id,
        customer_id=customer_id,
    )

    await subscription_service.process_event(
        {
            "id": f"evt_cancel_create_{uuid.uuid4().hex}",
            "object": "event",
            "livemode": False,
            "created": int(now.timestamp()),
            "type": "customer.subscription.created",
            "data": {
                "object": {
                    "id": subscription_id,
                    "customer": customer_id,
                    "status": "trialing",
                    "cancel_at_period_end": True,
                    "trial_start": int((now - timedelta(days=1)).timestamp()),
                    "trial_end": None,
                    "current_period_start": int(
                        (now - timedelta(days=1)).timestamp()
                    ),
                    "current_period_end": None,
                    "cancel_at": int(access_ends_at.timestamp()),
                    "canceled_at": int(now.timestamp()),
                    "metadata": {
                        "checkout_type": "membership",
                        "source": "purchase",
                        "user_id": user_id,
                        "order_id": str(order["id"]),
                    },
                }
            },
        }
    )

    membership = await repositories.get_membership(user_id)
    assert membership is not None
    assert membership["status"] == "canceled"
    assert membership["source"] == "purchase"
    assert membership["provider"] == "stripe"
    assert membership["provider_subscription_id"] == subscription_id
    assert membership["expires_at"] == access_ends_at
    assert membership["canceled_at"] == now

    refreshed_order = await repositories.get_order(str(order["id"]))
    assert refreshed_order is not None
    assert refreshed_order["stripe_subscription_id"] == subscription_id

    await _assert_entry_state_reactivation(async_client, headers=headers)


@pytest.mark.anyio("asyncio")
async def test_webhook_upserts_membership(async_client, monkeypatch):
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_value")
    monkeypatch.setenv("STRIPE_TEST_SECRET_KEY", "sk_test_value")
    monkeypatch.delenv("STRIPE_LIVE_SECRET_KEY", raising=False)
    settings.stripe_secret_key = "sk_test_value"
    settings.stripe_test_secret_key = "sk_test_value"
    settings.stripe_test_webhook_billing_secret = "whsec_test"
    settings.stripe_test_webhook_secret = "whsec_test"
    settings.stripe_test_membership_price_monthly = "price_month_test"
    settings.stripe_test_membership_price_id_yearly = "price_year_test"

    _, user_id, _ = await register_user(async_client)
    event_suffix = uuid.uuid4().hex
    customer_id = f"cus_{event_suffix}"
    subscription_id = f"sub_{event_suffix}"
    order = await _create_membership_order(user_id=str(user_id), customer_id=customer_id)
    period_start = int(datetime.now(timezone.utc).timestamp())
    period_end = period_start + 30 * 24 * 60 * 60

    created_event = {
        "id": f"evt_sub_create_{event_suffix}",
        "object": "event",
        "livemode": False,
        "created": period_start,
        "type": "customer.subscription.created",
        "data": {
            "object": {
                "id": subscription_id,
                "customer": customer_id,
                "status": "trialing",
                "metadata": {"user_id": str(user_id), "order_id": str(order["id"])},
                "items": {
                    "data": [
                        {
                            "price": {
                                "id": settings.stripe_test_membership_price_monthly,
                                "recurring": {"interval": "month"},
                            }
                        }
                    ]
                },
                "current_period_start": period_start,
                "current_period_end": period_end,
            }
        },
    }

    invoice_event = {
        "id": f"evt_invoice_{event_suffix}",
        "object": "event",
        "livemode": False,
        "created": period_start,
        "type": "invoice.payment_succeeded",
        "data": {
            "object": {
                "id": f"in_{event_suffix}",
                "object": "invoice",
                "status": "paid",
                "paid": True,
                "currency": "sek",
                "amount_paid": 9900,
                "payment_intent": f"pi_{event_suffix}",
                "subscription": subscription_id,
                "customer": customer_id,
                "lines": {
                    "data": [
                        {
                            "price": {
                                "id": settings.stripe_test_membership_price_monthly,
                                "recurring": {"interval": "month"},
                            },
                            "period": {"start": period_start, "end": period_end},
                        }
                    ]
                },
            }
        },
    }

    events = [created_event, invoice_event]

    def fake_construct_event(payload, sig_header, secret):
        assert secret == "whsec_test"
        assert sig_header == "sig"
        return events.pop(0)

    monkeypatch.setattr('app.stripe_client_facade.Webhook.construct_event', fake_construct_event)

    create_resp = await async_client.post(
        "/api/stripe/webhook",
        content=json.dumps({}),
        headers={"stripe-signature": "sig"},
    )
    assert create_resp.status_code == 200, create_resp.text

    invoice_resp = await async_client.post(
        "/api/stripe/webhook",
        content=json.dumps({}),
        headers={"stripe-signature": "sig"},
    )
    assert invoice_resp.status_code == 200

    membership = await repositories.get_membership(str(user_id))
    assert membership is not None
    assert membership["status"] == "active"
    assert membership["source"] == "purchase"
    refreshed_order = await repositories.get_order(str(order["id"]))
    assert refreshed_order is not None
    assert refreshed_order["stripe_subscription_id"] == subscription_id


@pytest.mark.anyio("asyncio")
async def test_unified_webhook_processes_subscription_and_checkout(async_client, monkeypatch):
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_value")
    monkeypatch.setenv("STRIPE_TEST_SECRET_KEY", "sk_test_value")
    monkeypatch.delenv("STRIPE_LIVE_SECRET_KEY", raising=False)
    settings.stripe_secret_key = "sk_test_value"
    settings.stripe_test_secret_key = "sk_test_value"
    settings.stripe_test_webhook_secret = "whsec_test"
    settings.stripe_test_membership_price_monthly = "price_month_test"

    teacher_headers, teacher_id, teacher_email = await register_user(async_client)
    await _promote_to_teacher(str(teacher_id))
    teacher_headers = await _login_user(async_client, teacher_email, "Secret123!")
    student_headers, student_id, _ = await register_user(async_client)

    event_suffix = uuid.uuid4().hex
    customer_id = f"cus_{event_suffix}"
    subscription_id = f"sub_{event_suffix}"
    course_session_id = f"cs_{event_suffix}"
    course_payment = f"pi_course_{event_suffix}"
    period_start = int(datetime.now(timezone.utc).timestamp())
    period_end = period_start + 30 * 24 * 60 * 60

    course_id = None
    captured_session: dict[str, object] = {}

    def fail_stripe_entity_create(**kwargs):
        raise AssertionError("course create/update must not create Stripe entities")

    def fake_customer_create(**kwargs):
        return {"id": customer_id}

    def fake_checkout_create(**kwargs):
        captured_session.update(kwargs)
        return {
            "id": course_session_id,
            "url": f"https://stripe.test/{course_session_id}",
            "payment_intent": course_payment,
        }

    monkeypatch.setattr('app.stripe_client_facade.Product.create', fail_stripe_entity_create)
    monkeypatch.setattr('app.stripe_client_facade.Price.create', fail_stripe_entity_create)
    monkeypatch.setattr('app.stripe_client_facade.Customer.create', fake_customer_create)
    monkeypatch.setattr('app.stripe_client_facade.checkout.Session.create', fake_checkout_create)

    try:
        membership_order = await _create_membership_order(user_id=str(student_id), customer_id=customer_id)
        course_slug = f"integration-webhook-course-{uuid.uuid4().hex[:8]}"
        course_id = await _create_course(async_client, teacher_headers, course_slug, 1500)
        checkout_create_resp = await async_client.post(
            "/api/checkout/create",
            headers=student_headers,
            json={"slug": course_slug},
        )
        assert checkout_create_resp.status_code == 201, checkout_create_resp.text
        checkout_payload = checkout_create_resp.json()
        assert checkout_payload["order_id"]

        events = [
            {
                "id": f"evt_sub_create_canonical_{event_suffix}",
                "object": "event",
                "livemode": False,
                "created": period_start,
                "type": "customer.subscription.created",
                "data": {
                    "object": {
                        "id": subscription_id,
                        "customer": customer_id,
                        "status": "active",
                        "metadata": {"user_id": str(student_id), "order_id": str(membership_order["id"])},
                        "items": {
                            "data": [
                                {
                                    "price": {
                                        "id": "price_month_test",
                                        "recurring": {"interval": "month"},
                                    }
                                }
                            ]
                        },
                        "current_period_start": period_start,
                        "current_period_end": period_end,
                    }
                },
            },
            {
                "id": f"evt_invoice_canonical_{event_suffix}",
                "object": "event",
                "livemode": False,
                "created": period_start,
                "type": "invoice.payment_succeeded",
                "data": {
                    "object": {
                        "id": f"in_{event_suffix}",
                        "object": "invoice",
                        "status": "paid",
                        "paid": True,
                        "currency": "sek",
                        "amount_paid": 9900,
                        "subscription": subscription_id,
                        "customer": customer_id,
                        "payment_intent": f"pi_invoice_{event_suffix}",
                        "lines": {
                            "data": [
                                {
                                    "price": {
                                        "id": "price_month_test",
                                        "recurring": {"interval": "month"},
                                    },
                                    "period": {"start": period_start, "end": period_end},
                                }
                            ]
                        },
                    }
                },
            },
            {
                "id": f"evt_checkout_complete_canonical_{event_suffix}",
                "object": "event",
                "livemode": False,
                "created": period_start,
                "type": "checkout.session.completed",
                "data": {
                    "object": {
                        "id": course_session_id,
                        "mode": "payment",
                        # DRIFT_T5: Stripe's own session fields; a completion settles only as complete+paid.
                        "status": "complete",
                        "payment_status": "paid",
                        "metadata": dict(captured_session.get("metadata") or {}),
                        "customer": customer_id,
                        "payment_intent": course_payment,
                        "amount_total": 1500,
                        "currency": "sek",
                    }
                },
            },
        ]

        def fake_construct_event(payload, sig_header, secret):
            assert sig_header == "sig"
            assert secret == "whsec_test"
            return events.pop(0)

        monkeypatch.setattr('app.stripe_client_facade.Webhook.construct_event', fake_construct_event)

        subscription_resp = await async_client.post(
            "/api/stripe/webhook",
            content=json.dumps({}),
            headers={"stripe-signature": "sig"},
        )
        assert subscription_resp.status_code == 200, subscription_resp.text

        invoice_resp = await async_client.post(
            "/api/stripe/webhook",
            content=json.dumps({}),
            headers={"stripe-signature": "sig"},
        )
        assert invoice_resp.status_code == 200, invoice_resp.text

        checkout_resp = await async_client.post(
            "/api/stripe/webhook",
            content=json.dumps({}),
            headers={"stripe-signature": "sig"},
        )
        assert checkout_resp.status_code == 200, checkout_resp.text

        membership = await repositories.get_membership(str(student_id))
        assert membership is not None
        assert membership["status"] == "active"
        assert membership["source"] == "purchase"
        refreshed_order = await repositories.get_order(str(membership_order["id"]))
        assert refreshed_order is not None
        assert refreshed_order["stripe_subscription_id"] == subscription_id

        assert captured_session.get("metadata", {}).get("order_id") == checkout_payload["order_id"]
        enrollment = await courses_repo.get_course_enrollment(
            str(student_id),
            course_id,
        )
        assert enrollment is not None
        assert enrollment["source"] == "purchase"
    finally:
        if course_id:
            await _cleanup_course(course_id)
        await _cleanup_user(str(teacher_id))
        # Membership webhook evidence is append-only and retains this unique
        # synthetic buyer in the isolated database for the life of the run.


@pytest.mark.anyio("asyncio")
async def test_subscription_webhook_is_idempotent(async_client, monkeypatch):
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_value")
    monkeypatch.setenv("STRIPE_TEST_SECRET_KEY", "sk_test_value")
    monkeypatch.delenv("STRIPE_LIVE_SECRET_KEY", raising=False)
    settings.stripe_secret_key = "sk_test_value"
    settings.stripe_test_secret_key = "sk_test_value"
    settings.stripe_test_webhook_billing_secret = "whsec_test"
    settings.stripe_test_webhook_secret = "whsec_test"
    settings.stripe_test_membership_price_monthly = "price_month_test"

    event = {
        "id": "evt_duplicate_subscription",
        "type": "customer.subscription.created",
        "data": {
            "object": {
                "id": "sub_duplicate",
                "customer": "cus_duplicate",
                "status": "active",
                "metadata": {"user_id": str(uuid.uuid4()), "order_id": str(uuid.uuid4())},
                "items": {
                    "data": [
                        {
                            "price": {
                                "id": settings.stripe_test_membership_price_monthly,
                                "recurring": {"interval": "month"},
                            }
                        }
                    ]
                },
                "current_period_start": 1,
                "current_period_end": 2,
            }
        },
    }

    def fake_construct_event(payload, sig_header, secret):
        assert sig_header == "sig"
        assert secret == "whsec_test"
        return event

    claimed_event_ids: list[str] = []
    completed_event_ids: set[str] = set()
    handled_event_ids: list[str] = []

    async def fake_claim_payment_event(event_id: str) -> _FakePaymentEventClaim:
        claimed_event_ids.append(event_id)
        if event_id in completed_event_ids:
            return _FakePaymentEventClaim(event_id, "completed")
        return _FakePaymentEventClaim(event_id, "claimed")

    async def fake_complete_payment_event(
        claim: _FakePaymentEventClaim,
        payload: dict[str, object],
    ) -> None:
        assert payload["id"] == claim.event_id
        completed_event_ids.add(claim.event_id)

    async def fake_handle_event(event_payload: dict[str, object]) -> None:
        handled_event_ids.append(str(event_payload["id"]))

    monkeypatch.setattr('app.stripe_client_facade.Webhook.construct_event', fake_construct_event)
    monkeypatch.setattr(
        "app.routes.stripe_webhooks.membership_support_repo.claim_payment_event",
        fake_claim_payment_event,
    )
    monkeypatch.setattr(
        "app.routes.stripe_webhooks.membership_support_repo.complete_payment_event",
        fake_complete_payment_event,
    )
    monkeypatch.setattr(
        "app.routes.stripe_webhooks.stripe_webhook_membership_service.handle_event",
        fake_handle_event,
    )

    first_response = await async_client.post(
        "/api/stripe/webhook",
        content=json.dumps({}),
        headers={"stripe-signature": "sig"},
    )
    assert first_response.status_code == 200, first_response.text

    second_response = await async_client.post(
        "/api/stripe/webhook",
        content=json.dumps({}),
        headers={"stripe-signature": "sig"},
    )
    assert second_response.status_code == 200, second_response.text

    assert claimed_event_ids == [event["id"], event["id"]]
    assert completed_event_ids == {event["id"]}
    assert handled_event_ids == [event["id"]]


@pytest.mark.anyio("asyncio")
async def test_completed_membership_checkout_verifies_effect_before_skip(
    async_client,
    monkeypatch,
):
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_value")
    monkeypatch.setenv("STRIPE_TEST_SECRET_KEY", "sk_test_value")
    monkeypatch.delenv("STRIPE_LIVE_SECRET_KEY", raising=False)
    settings.stripe_secret_key = "sk_test_value"
    settings.stripe_test_secret_key = "sk_test_value"
    settings.stripe_test_webhook_billing_secret = "whsec_test"
    settings.stripe_test_webhook_secret = "whsec_test"

    event = {
        "id": "evt_completed_membership_checkout",
        "type": "checkout.session.completed",
        "data": {
            "object": {
                "id": "cs_completed_membership",
                "mode": "subscription",
                "metadata": {
                    "checkout_type": "membership",
                    "order_id": str(uuid.uuid4()),
                    "user_id": str(uuid.uuid4()),
                },
            }
        },
    }

    def fake_construct_event(payload, sig_header, secret):
        assert sig_header == "sig"
        assert secret == "whsec_test"
        return event

    call_order: list[str] = []

    async def fake_claim_payment_event(event_id: str) -> _FakePaymentEventClaim:
        assert event_id == event["id"]
        call_order.append("claim")
        return _FakePaymentEventClaim(event_id, "completed")

    async def fake_ensure_completed_event_effect_applied(
        event_payload: dict[str, object],
    ) -> bool:
        assert event_payload["id"] == event["id"]
        call_order.append("verify_membership_effect")
        return True

    async def fail_complete_payment_event(
        claim: _FakePaymentEventClaim,
        payload: dict[str, object],
    ) -> None:
        raise AssertionError("completed event claims must not be completed again")

    async def fail_handle_event(event_payload: dict[str, object]) -> None:
        raise AssertionError("completed event claims must not enter primary handler")

    monkeypatch.setattr('app.stripe_client_facade.Webhook.construct_event', fake_construct_event)
    monkeypatch.setattr(
        "app.routes.stripe_webhooks.membership_support_repo.claim_payment_event",
        fake_claim_payment_event,
    )
    monkeypatch.setattr(
        "app.routes.stripe_webhooks.membership_support_repo.complete_payment_event",
        fail_complete_payment_event,
    )
    monkeypatch.setattr(
        "app.routes.stripe_webhooks.stripe_webhook_membership_service.ensure_completed_event_effect_applied",
        fake_ensure_completed_event_effect_applied,
    )
    monkeypatch.setattr(
        "app.routes.stripe_webhooks.stripe_webhook_membership_service.handle_event",
        fail_handle_event,
    )

    response = await async_client.post(
        "/api/stripe/webhook",
        content=json.dumps({}),
        headers={"stripe-signature": "sig"},
    )

    assert response.status_code == 200, response.text
    assert call_order == ["claim", "verify_membership_effect"]


@pytest.mark.anyio("asyncio")
async def test_subscription_webhook_failure_does_not_complete_and_retry_reprocesses(
    async_client,
    monkeypatch,
):
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_value")
    monkeypatch.setenv("STRIPE_TEST_SECRET_KEY", "sk_test_value")
    monkeypatch.delenv("STRIPE_LIVE_SECRET_KEY", raising=False)
    settings.stripe_secret_key = "sk_test_value"
    settings.stripe_test_secret_key = "sk_test_value"
    settings.stripe_test_webhook_billing_secret = "whsec_test"
    settings.stripe_test_webhook_secret = "whsec_test"
    settings.stripe_test_membership_price_monthly = "price_month_test"

    event = {
        "id": "evt_retry_subscription",
        "type": "customer.subscription.created",
        "data": {
            "object": {
                "id": "sub_retry",
                "customer": "cus_retry",
                "status": "active",
                "metadata": {"user_id": str(uuid.uuid4()), "order_id": str(uuid.uuid4())},
                "items": {
                    "data": [
                        {
                            "price": {
                                "id": settings.stripe_test_membership_price_monthly,
                                "recurring": {"interval": "month"},
                            }
                        }
                    ]
                },
                "current_period_start": 1,
                "current_period_end": 2,
            }
        },
    }

    def fake_construct_event(payload, sig_header, secret):
        assert sig_header == "sig"
        assert secret == "whsec_test"
        return event

    claimed_event_ids: list[str] = []
    completed_event_ids: set[str] = set()
    handled_event_ids: list[str] = []

    async def fake_claim_payment_event(event_id: str) -> _FakePaymentEventClaim:
        claimed_event_ids.append(event_id)
        if event_id in completed_event_ids:
            return _FakePaymentEventClaim(event_id, "completed")
        return _FakePaymentEventClaim(event_id, "claimed")

    async def fake_complete_payment_event(
        claim: _FakePaymentEventClaim,
        payload: dict[str, object],
    ) -> None:
        assert payload["id"] == claim.event_id
        completed_event_ids.add(claim.event_id)

    async def fake_handle_event(event_payload: dict[str, object]) -> None:
        handled_event_ids.append(str(event_payload["id"]))
        if len(handled_event_ids) == 1:
            raise RuntimeError("simulated webhook failure")

    monkeypatch.setattr('app.stripe_client_facade.Webhook.construct_event', fake_construct_event)
    monkeypatch.setattr(
        "app.routes.stripe_webhooks.membership_support_repo.claim_payment_event",
        fake_claim_payment_event,
    )
    monkeypatch.setattr(
        "app.routes.stripe_webhooks.membership_support_repo.complete_payment_event",
        fake_complete_payment_event,
    )
    monkeypatch.setattr(
        "app.routes.stripe_webhooks.stripe_webhook_membership_service.handle_event",
        fake_handle_event,
    )

    first_response = await async_client.post(
        "/api/stripe/webhook",
        content=json.dumps({}),
        headers={"stripe-signature": "sig"},
    )
    assert first_response.status_code == 500, first_response.text
    assert completed_event_ids == set()

    second_response = await async_client.post(
        "/api/stripe/webhook",
        content=json.dumps({}),
        headers={"stripe-signature": "sig"},
    )
    assert second_response.status_code == 200, second_response.text

    assert claimed_event_ids == [event["id"], event["id"]]
    assert completed_event_ids == {event["id"]}
    assert handled_event_ids == [event["id"], event["id"]]


@pytest.mark.anyio("asyncio")
async def test_subscription_webhook_in_progress_claim_returns_retryable_conflict(
    async_client,
    monkeypatch,
):
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_value")
    monkeypatch.setenv("STRIPE_TEST_SECRET_KEY", "sk_test_value")
    monkeypatch.delenv("STRIPE_LIVE_SECRET_KEY", raising=False)
    settings.stripe_secret_key = "sk_test_value"
    settings.stripe_test_secret_key = "sk_test_value"
    settings.stripe_test_webhook_billing_secret = "whsec_test"
    settings.stripe_test_webhook_secret = "whsec_test"

    event = {
        "id": "evt_processing_subscription",
        "type": "customer.subscription.created",
        "data": {"object": {"id": "sub_processing"}},
    }

    def fake_construct_event(payload, sig_header, secret):
        assert sig_header == "sig"
        assert secret == "whsec_test"
        return event

    handled_event_ids: list[str] = []
    completed_event_ids: list[str] = []

    async def fake_claim_payment_event(event_id: str) -> _FakePaymentEventClaim:
        assert event_id == event["id"]
        return _FakePaymentEventClaim(event_id, "processing")

    async def fake_complete_payment_event(
        claim: _FakePaymentEventClaim,
        payload: dict[str, object],
    ) -> None:
        completed_event_ids.append(claim.event_id)

    async def fake_handle_event(event_payload: dict[str, object]) -> None:
        handled_event_ids.append(str(event_payload["id"]))

    monkeypatch.setattr('app.stripe_client_facade.Webhook.construct_event', fake_construct_event)
    monkeypatch.setattr(
        "app.routes.stripe_webhooks.membership_support_repo.claim_payment_event",
        fake_claim_payment_event,
    )
    monkeypatch.setattr(
        "app.routes.stripe_webhooks.membership_support_repo.complete_payment_event",
        fake_complete_payment_event,
    )
    monkeypatch.setattr(
        "app.routes.stripe_webhooks.stripe_webhook_membership_service.handle_event",
        fake_handle_event,
    )

    response = await async_client.post(
        "/api/stripe/webhook",
        content=json.dumps({}),
        headers={"stripe-signature": "sig"},
    )

    assert response.status_code == 409, response.text
    assert handled_event_ids == []
    assert completed_event_ids == []
