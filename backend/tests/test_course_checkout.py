import json
import uuid

import pytest
from fastapi import HTTPException, status

from app import db, repositories
from app.config import settings
from app.repositories import courses as courses_repo
from app.repositories import payments as payments_repo
from app.routes import stripe_webhooks
from app.services import checkout_service
from app.services import courses_service
from app.services import notification_service
from app.services import payment_settlement
from app.services import stripe_webhook_course_service
from app.services import stripe_webhook_support_service

from .utils import register_user


pytestmark = pytest.mark.anyio("asyncio")


def _set_stripe_test_env(monkeypatch, *, secret: str = "sk_test_value") -> None:
    monkeypatch.delenv("STRIPE_KEYSET", raising=False)
    monkeypatch.delenv("APP_ENV_MODE", raising=False)
    monkeypatch.delenv("STRIPE_SECRET_KEY", raising=False)
    monkeypatch.delenv("STRIPE_TEST_SECRET_KEY", raising=False)
    monkeypatch.delenv("STRIPE_LIVE_SECRET_KEY", raising=False)
    monkeypatch.setenv("STRIPE_KEYSET", "test")
    monkeypatch.setenv("APP_ENV_MODE", "test")
    monkeypatch.setenv("STRIPE_SECRET_KEY", secret)
    monkeypatch.setenv("STRIPE_TEST_SECRET_KEY", secret)
    settings.stripe_secret_key = secret
    settings.stripe_test_secret_key = secret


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


async def _cleanup_course_case(course_id, teacher_id, buyer_id):
    # Keep append-only billing evidence and immutable package snapshots with
    # their foreign keys. The isolated test database owns those fixtures.
    if course_id:
        async with db.pool.connection() as conn:
            retained = (await (await conn.execute(
                """SELECT EXISTS(SELECT 1 FROM app.billing_logs b JOIN app.orders o
                   ON o.id=b.related_order_id WHERE b.step='course_delivery_review' AND o.course_id=%s)
                   OR EXISTS(SELECT 1 FROM app.bundle_order_courses WHERE course_id=%s)""",
                (course_id, course_id),
            )).fetchone())[0]
        if retained:
            return
        await _cleanup_course(course_id)
    await _cleanup_user(teacher_id)
    await _cleanup_user(str(buyer_id))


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


async def _create_course(
    async_client,
    headers: dict[str, str],
    slug: str,
    price_amount_cents: int | None,
    *,
    group_position: int = 1,
    checkout_ready: bool = False,
) -> str:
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
    if checkout_ready:
        await _mark_course_checkout_ready(course_id)
    return course_id


async def _mark_course_checkout_ready(course_id: str) -> None:
    product_id = f"prod_checkout_ready_{uuid.uuid4().hex}"
    price_id = f"price_checkout_ready_{uuid.uuid4().hex}"
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                UPDATE app.courses
                   SET visibility = 'public'::app.course_visibility,
                       content_ready = true,
                       stripe_product_id = %s,
                       active_stripe_price_id = %s,
                       required_enrollment_source = 'purchase'::app.course_enrollment_source,
                       sellable = true
                 WHERE id = %s
                """,
                (product_id, price_id, course_id),
            )
            await conn.commit()


def _install_course_stripe_fakes(
    monkeypatch,
    *,
    checkout_id: str,
    payment_intent: str,
) -> dict[str, object]:
    captured_session: dict[str, object] = {}

    def fail_stripe_entity_create(**kwargs):
        raise AssertionError("course create/update must not create Stripe entities")

    def fake_customer_create(**kwargs):
        return {"id": f"cus_checkout_test_{uuid.uuid4().hex}"}

    def fake_session_create(**kwargs):
        captured_session.update(kwargs)
        return {
            "id": checkout_id,
            "url": f"https://stripe.test/{checkout_id}",
            "payment_intent": payment_intent,
        }

    monkeypatch.setattr('app.stripe_client_facade.Product.create', fail_stripe_entity_create)
    monkeypatch.setattr('app.stripe_client_facade.Price.create', fail_stripe_entity_create)
    monkeypatch.setattr('app.stripe_client_facade.Customer.create', fake_customer_create)
    monkeypatch.setattr('app.stripe_client_facade.checkout.Session.create', fake_session_create)
    monkeypatch.setattr(settings, "checkout_success_url", "https://checkout.test/success")
    monkeypatch.setattr(settings, "checkout_cancel_url", "https://checkout.test/cancel")
    return captured_session


def _captured_course_checkout_metadata(captured_session: dict[str, object]) -> dict:
    metadata = captured_session.get("metadata")
    assert isinstance(metadata, dict)
    return dict(metadata)


async def test_course_checkout_rejects_intro_before_stripe_or_order(monkeypatch):
    course = {
        "id": "course-intro",
        "slug": "intro-course",
        "group_position": 0,
        "sellable": False,
        "price_amount_cents": None,
        "stripe_product_id": None,
        "active_stripe_price_id": None,
        "required_enrollment_source": "intro",
    }
    calls = {"stripe": 0, "customer": 0, "order": 0, "session": 0}

    async def fake_get_course_by_slug(slug: str):
        assert slug == "intro-course"
        return dict(course)

    def fail_require_stripe():
        calls["stripe"] += 1
        raise AssertionError("intro checkout must not require Stripe")

    async def fail_customer(*args, **kwargs):
        calls["customer"] += 1
        raise AssertionError("intro checkout must not create Stripe customer")

    async def fail_order(*args, **kwargs):
        calls["order"] += 1
        raise AssertionError("intro checkout must not create order")

    def fail_session(*args, **kwargs):
        calls["session"] += 1
        raise AssertionError("intro checkout must not create Stripe session")

    monkeypatch.setattr(
        checkout_service.courses_repo,
        "get_course_by_slug",
        fake_get_course_by_slug,
        raising=True,
    )
    monkeypatch.setattr(checkout_service, "_require_stripe", fail_require_stripe)
    monkeypatch.setattr(
        checkout_service.stripe_customers_service,
        "ensure_customer_id",
        fail_customer,
        raising=True,
    )
    monkeypatch.setattr(
        checkout_service.repositories,
        "create_order",
        fail_order,
        raising=True,
    )
    monkeypatch.setattr('app.stripe_client_facade.checkout.Session.create', fail_session)

    with pytest.raises(HTTPException) as excinfo:
        await checkout_service.create_course_checkout(
            {"id": "learner-1"},
            "intro-course",
        )

    assert excinfo.value.status_code == status.HTTP_403_FORBIDDEN
    assert excinfo.value.detail == "Introduction courses cannot be purchased"
    assert calls == {"stripe": 0, "customer": 0, "order": 0, "session": 0}


async def test_course_checkout_allows_premium_course_with_stripe(monkeypatch):
    course = {
        "id": "course-premium",
        "slug": "premium-course",
        "group_position": 1,
        "sellable": True,
        "price_amount_cents": 1500,
        "price_currency": "sek",
        "stripe_product_id": "prod_premium",
        "active_stripe_price_id": "price_premium",
        "required_enrollment_source": "purchase",
    }
    calls = {"stripe": 0, "customer": 0, "order": 0, "session": 0, "reference": 0}

    async def no_course_right(*args, **kwargs):
        return None

    monkeypatch.setattr(checkout_service, "require_no_course_access", no_course_right)

    async def fake_get_course_by_slug(slug: str):
        assert slug == "premium-course"
        return dict(course)

    def fake_require_stripe():
        calls["stripe"] += 1
        return checkout_service.stripe_mode.StripeContext(
            secret_key="sk_test_value",
            secret_source="test",
            mode=checkout_service.stripe_mode.StripeMode.test,
        )

    async def fake_customer(user):
        calls["customer"] += 1
        assert user["id"] == "learner-1"
        return "cus_premium"

    async def fake_order(**kwargs):
        calls["order"] += 1
        assert kwargs["course_id"] == "course-premium"
        assert kwargs["price_id"] == "price_premium"
        assert kwargs["amount_cents"] == 1500
        assert kwargs["metadata"]["checkout_type"] == "course"
        return {"id": "order-premium", "stripe_customer_id": "cus_premium"}

    async def fake_reference(**kwargs):
        calls["reference"] += 1
        assert kwargs["order_id"] == "order-premium"
        assert kwargs["checkout_id"] == "cs_premium"
        assert kwargs["payment_intent"] == "pi_premium"
        assert kwargs["customer_id"] == "cus_premium"
        assert kwargs["metadata_patch"]["stripe_checkout_url"] == (
            "https://stripe.test/cs_premium"
        )

    async def fake_run_in_threadpool(func, *args, **kwargs):
        # Starlette's signature; the account guard is run through
        # it with a positional context, and the session create as a lambda.
        return func(*args, **kwargs)

    def fake_session_create(**kwargs):
        calls["session"] += 1
        # The account guard pins the verified key on every Stripe call.
        assert kwargs["api_key"] == "sk_test_value"
        assert kwargs["line_items"] == [{"price": "price_premium", "quantity": 1}]
        assert "ui_mode" not in kwargs
        assert "success_url" in kwargs
        assert "cancel_url" in kwargs
        assert kwargs["metadata"]["order_id"] == "order-premium"
        assert kwargs["client_reference_id"] == "order-premium"
        assert kwargs["idempotency_key"].startswith(
            "aveli:checkout_order:v1:test:course:order-premium:"
        )
        return {
            "id": "cs_premium",
            "url": "https://stripe.test/cs_premium",
            "payment_intent": "pi_premium",
        }

    monkeypatch.setattr(
        checkout_service.courses_repo,
        "get_course_by_slug",
        fake_get_course_by_slug,
        raising=True,
    )
    monkeypatch.setattr(checkout_service, "_require_stripe", fake_require_stripe)
    monkeypatch.setattr(
        checkout_service.stripe_customers_service,
        "ensure_customer_id",
        fake_customer,
        raising=True,
    )
    monkeypatch.setattr(
        checkout_service.repositories,
        "get_or_create_pending_course_checkout_order",
        fake_order,
        raising=True,
    )
    monkeypatch.setattr(
        checkout_service.repositories,
        "set_order_checkout_reference",
        fake_reference,
        raising=True,
    )
    monkeypatch.setattr(checkout_service, "run_in_threadpool", fake_run_in_threadpool)
    monkeypatch.setattr('app.stripe_client_facade.checkout.Session.create', fake_session_create)

    response = await checkout_service.create_course_checkout(
        {"id": "learner-1"},
        "premium-course",
    )

    assert response.url == "https://stripe.test/cs_premium"
    assert response.session_id == "cs_premium"
    assert response.order_id == "order-premium"
    assert calls == {
        "stripe": 1,
        "customer": 1,
        "order": 1,
        "session": 1,
        "reference": 1,
    }


async def _paid_payment_count(order_id: str) -> int:
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                SELECT count(*)
                  FROM app.payments
                 WHERE order_id = %s
                   AND status = 'paid'
                """,
                (order_id,),
            )
            row = await cur.fetchone()
    return int(row[0])


async def _course_enrollment_count(user_id: str, course_id: str) -> int:
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                SELECT count(*)
                  FROM app.course_enrollments
                 WHERE user_id = %s
                   AND course_id = %s
                """,
                (user_id, course_id),
            )
            row = await cur.fetchone()
    return int(row[0])


async def _payment_event_completed(event_id: str) -> bool:
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                SELECT metadata ->> 'status'
                  FROM app.payment_events
                 WHERE event_id = %s
                """,
                (event_id,),
            )
            row = await cur.fetchone()
    return bool(row and row[0] == "completed")


async def _register_teacher(async_client) -> tuple[dict[str, str], str]:
    _, user_id, email = await register_user(async_client)
    await _promote_to_teacher(str(user_id))
    login_resp = await async_client.post(
        "/auth/login",
        json={"email": email, "password": "Secret123!"},
    )
    assert login_resp.status_code == 200, login_resp.text
    return {"Authorization": f"Bearer {login_resp.json()['access_token']}"}, str(user_id)


async def test_course_checkout_unknown_slug(async_client, monkeypatch):
    _set_stripe_test_env(monkeypatch)
    headers, user_id, _ = await register_user(async_client)
    try:
        response = await async_client.post(
            "/api/checkout/create",
            headers=headers,
            json={"slug": "missing-course"},
        )
        assert response.status_code == 404
        assert response.json()["detail"] == "Kursen hittades inte"
    finally:
        await _cleanup_user(str(user_id))


async def test_course_checkout_rejects_non_canonical_body(async_client, monkeypatch):
    _set_stripe_test_env(monkeypatch)
    headers, user_id, _ = await register_user(async_client)
    try:
        extra_keys = await async_client.post(
            "/api/checkout/create",
            headers=headers,
            json={"type": "course", "slug": "demo"},
        )
        assert extra_keys.status_code == 400, extra_keys.text
        assert extra_keys.json()["detail"] == (
            "Kursbetalning accepterar bara fälten slug och marketing_signal"
        )

        empty_slug = await async_client.post(
            "/api/checkout/create",
            headers=headers,
            json={"slug": ""},
        )
        assert empty_slug.status_code == 400, empty_slug.text
        assert empty_slug.json()["detail"] == "Kursbetalning kräver en ifylld slug"
    finally:
        await _cleanup_user(str(user_id))


async def test_course_pricing_requires_exact_slug(async_client, monkeypatch):
    _set_stripe_test_env(monkeypatch)
    _install_course_stripe_fakes(
        monkeypatch,
        checkout_id="cs_pricing_contract",
        payment_intent="pi_pricing_contract",
    )

    teacher_headers, teacher_id = await _register_teacher(async_client)
    course_id = None
    try:
        slug = f"pricing-{uuid.uuid4().hex[:8]}"
        course_id = await _create_course(
            async_client,
            teacher_headers,
            slug,
            2750,
            group_position=1,
        )

        exact = await async_client.get(f"/api/courses/{slug}/pricing")
        assert exact.status_code == 200, exact.text
        assert exact.json() == {"amount_cents": 2750, "currency": "sek"}

        variant = await async_client.get(f"/api/courses/{slug}-random/pricing")
        assert variant.status_code == 404, variant.text
    finally:
        if course_id:
            await _cleanup_course(course_id)
        await _cleanup_user(teacher_id)


async def test_course_checkout_success(async_client, monkeypatch):
    _set_stripe_test_env(monkeypatch)
    captured_session = _install_course_stripe_fakes(
        monkeypatch,
        checkout_id="cs_checkout_success",
        payment_intent="pi_checkout_success",
    )

    teacher_headers, teacher_id = await _register_teacher(async_client)
    student_headers, student_id, _ = await register_user(async_client)
    course_id = None
    try:
        slug = f"premium-{uuid.uuid4().hex[:8]}"
        course_id = await _create_course(
            async_client,
            teacher_headers,
            slug,
            1500,
            group_position=1,
            checkout_ready=True,
        )

        response = await async_client.post(
            "/api/checkout/create",
            headers=student_headers,
            json={"slug": slug},
        )
        assert response.status_code == 201, response.text
        payload = response.json()
        assert payload["url"] == "https://stripe.test/cs_checkout_success"
        assert payload["session_id"] == "cs_checkout_success"
        assert payload["order_id"]

        metadata = captured_session.get("metadata") or {}
        assert metadata["course_slug"] == slug
        assert metadata["checkout_type"] == "course"
        assert metadata["order_id"] == payload["order_id"]
        assert captured_session["success_url"] == f"https://checkout.test/success?purchase_order_id={captured_session['client_reference_id']}"
        assert captured_session["cancel_url"] == f"https://checkout.test/cancel?purchase_order_id={captured_session['client_reference_id']}"
        assert "ui_mode" not in captured_session
        assert captured_session["locale"] == "sv"
        order = await repositories.get_order(payload["order_id"])
        assert order is not None
        assert order["status"] == "pending"
        assert await repositories.get_membership(str(student_id)) is None
    finally:
        if course_id:
            await _cleanup_course(course_id)
        await _cleanup_user(teacher_id)
        await _cleanup_user(str(student_id))


async def test_course_checkout_retry_reuses_pending_order_and_session(
    async_client,
    monkeypatch,
):
    _set_stripe_test_env(monkeypatch)

    session_calls = 0
    captured_session: dict[str, object] = {}

    def fail_stripe_entity_create(**kwargs):
        raise AssertionError("course checkout must not create Stripe entities")

    def fake_customer_create(**kwargs):
        return {"id": "cus_course_retry"}

    def fake_session_create(**kwargs):
        nonlocal session_calls
        session_calls += 1
        if session_calls > 1:
            raise AssertionError("retry must not create another Stripe session")
        captured_session.update(kwargs)
        return {
            "id": "cs_course_retry",
            "url": "https://stripe.test/cs_course_retry",
            "payment_intent": "pi_course_retry",
        }

    retrieved: list[str] = []

    def fake_session_retrieve(session_id, **kwargs):
        # The saved session is read at Stripe before it is handed out again.
        retrieved.append(session_id)
        return {
            "id": session_id,
            "status": "open",
            "payment_status": "unpaid",
            "url": "https://stripe.test/cs_course_retry",
            "payment_intent": "pi_course_retry",
        }

    monkeypatch.setattr('app.stripe_client_facade.Product.create', fail_stripe_entity_create)
    monkeypatch.setattr('app.stripe_client_facade.Price.create', fail_stripe_entity_create)
    monkeypatch.setattr('app.stripe_client_facade.Customer.create', fake_customer_create)
    monkeypatch.setattr('app.stripe_client_facade.checkout.Session.create', fake_session_create)
    monkeypatch.setattr('app.stripe_client_facade.checkout.Session.retrieve', fake_session_retrieve)
    monkeypatch.setattr(settings, "checkout_success_url", "https://checkout.test/success")
    monkeypatch.setattr(settings, "checkout_cancel_url", "https://checkout.test/cancel")

    teacher_headers, teacher_id = await _register_teacher(async_client)
    student_headers, student_id, _ = await register_user(async_client)
    course_id = None
    try:
        slug = f"course-retry-{uuid.uuid4().hex[:8]}"
        course_id = await _create_course(
            async_client,
            teacher_headers,
            slug,
            1500,
            group_position=1,
            checkout_ready=True,
        )

        first = await async_client.post(
            "/api/checkout/create",
            headers=student_headers,
            json={"slug": slug},
        )
        assert first.status_code == 201, first.text
        second = await async_client.post(
            "/api/checkout/create",
            headers=student_headers,
            json={"slug": slug},
        )
        assert second.status_code == 201, second.text

        assert second.json() == first.json()
        assert session_calls == 1
        assert retrieved == ["cs_course_retry"]
        payload = first.json()
        assert captured_session["client_reference_id"] == payload["order_id"]
        assert str(captured_session["idempotency_key"]).startswith(
            f"aveli:checkout_order:v1:test:course:{payload['order_id']}:"
        )

        orders = [
            order
            for order in await repositories.list_user_orders(str(student_id))
            if str(order.get("course_id")) == course_id
        ]
        assert len(orders) == 1
        assert str(orders[0]["id"]) == payload["order_id"]
        assert orders[0]["metadata"]["stripe_checkout_url"] == payload["url"]
        assert orders[0]["metadata"]["idempotency_key_hash"]
        assert "aveli:checkout_order" not in str(orders[0]["metadata"])
    finally:
        if course_id:
            await _cleanup_course(course_id)
        await _cleanup_user(teacher_id)
        await _cleanup_user(str(student_id))


async def test_step2_course_checkout_uses_canonical_sellable_flow(async_client, monkeypatch):
    _set_stripe_test_env(monkeypatch)
    _install_course_stripe_fakes(
        monkeypatch,
        checkout_id="cs_step2_checkout",
        payment_intent="pi_step2_checkout",
    )

    teacher_headers, teacher_id = await _register_teacher(async_client)
    student_headers, student_id, _ = await register_user(async_client)
    course_id = None
    try:
        slug = f"step2-{uuid.uuid4().hex[:8]}"
        course_id = await _create_course(
            async_client,
            teacher_headers,
            slug,
            1900,
            group_position=2,
            checkout_ready=True,
        )

        response = await async_client.post(
            "/api/checkout/create",
            headers=student_headers,
            json={"slug": slug},
        )
        assert response.status_code == 201, response.text
        assert response.json()["order_id"]
    finally:
        if course_id:
            await _cleanup_course(course_id)
        await _cleanup_user(teacher_id)
        await _cleanup_user(str(student_id))


async def test_webhook_checkout_session_grants_entitlement(async_client, monkeypatch):
    _set_stripe_test_env(monkeypatch)
    settings.stripe_test_webhook_secret = "whsec_test"
    captured_session = _install_course_stripe_fakes(
        monkeypatch,
        checkout_id="cs_checkout_webhook",
        payment_intent="pi_checkout_webhook",
    )

    teacher_headers, teacher_id = await _register_teacher(async_client)
    student_headers, student_id, _ = await register_user(async_client)
    course_id = None
    try:
        slug = f"checkout-webhook-{uuid.uuid4().hex[:8]}"
        course_id = await _create_course(
            async_client,
            teacher_headers,
            slug,
            1500,
            group_position=1,
            checkout_ready=True,
        )

        checkout_response = await async_client.post(
            "/api/checkout/create",
            headers=student_headers,
            json={"slug": slug},
        )
        assert checkout_response.status_code == 201, checkout_response.text
        checkout_payload = checkout_response.json()

        receipt_path = "/api/checkout/result"
        references = {"session_id": checkout_payload["session_id"], "order_id": checkout_payload["order_id"]}
        pending = await async_client.get(receipt_path, params=references, headers=student_headers)
        assert pending.status_code == 200, pending.text
        assert pending.json()["status"] == "pending"
        assert (await async_client.get(receipt_path, params=references, headers=teacher_headers)).status_code == 404
        assert (await async_client.get(receipt_path, params={**references, "session_id": "cs_wrong"}, headers=student_headers)).status_code == 404

        def fake_construct_event(payload, sig_header, secret):
            assert sig_header == "sig_test"
            assert secret == "whsec_test"
            body = json.loads(payload)
            return {"type": body["event_type"], "data": {"object": body["object"]}}

        monkeypatch.setattr('app.stripe_client_facade.Webhook.construct_event', fake_construct_event)

        webhook_response = await async_client.post(
            "/api/stripe/webhook",
            content=json.dumps(
                {
                    "event_type": "checkout.session.completed",
                    "object": {
                        "id": "cs_checkout_webhook",
                        "mode": "payment",
                        # DRIFT_T5: Stripe's own session fields; a completion settles only as complete+paid.
                        "status": "complete",
                        "payment_status": "paid",
                        "metadata": _captured_course_checkout_metadata(
                            captured_session
                        ),
                        "customer": "cus_checkout_webhook",
                        "payment_intent": "pi_checkout_webhook",
                        "amount_total": 1500,
                        "currency": "sek",
                    },
                }
            ),
            headers={"stripe-signature": "sig_test"},
        )
        assert webhook_response.status_code == 200, webhook_response.text

        order = await repositories.get_order(checkout_payload["order_id"])
        assert order is not None
        assert order["status"] == "paid"
        assert order["stripe_payment_intent"] == "pi_checkout_webhook"
        payment = await payments_repo.get_latest_payment_for_order(
            checkout_payload["order_id"],
            status="paid",
        )
        assert payment is not None
        assert payment["provider"] == "stripe"
        assert payment["provider_reference"] == "pi_checkout_webhook"
        assert await repositories.get_membership(str(student_id)) is None

        enrollment = await courses_repo.get_course_enrollment(
            str(student_id),
            course_id,
        )
        assert enrollment is not None
        assert enrollment["source"] == "purchase"
        for reference in (references, {"order_id": references["order_id"]}, {"session_id": references["session_id"]}):
            receipt = await async_client.get(receipt_path, params=reference, headers=student_headers)
            assert receipt.status_code == 200, receipt.text
            assert receipt.json() == {"order_id":references["order_id"], "status":"fulfilled",
                                      "amount_cents":1500, "currency":"sek", "course_slug":slug}

        # Older rows used the Checkout session ID instead of the PI as their
        # payment reference. Require its original session payload on that path.
        async with db.pool.connection() as conn:
            await conn.execute("""UPDATE app.payments SET provider_reference=%s,
                raw_payload=jsonb_build_object('id', %s::text) WHERE order_id=%s""",
                (references["session_id"], references["session_id"], references["order_id"]))
            await conn.commit()
        legacy = await async_client.get(receipt_path, params=references, headers=student_headers)
        assert legacy.json()["status"] == "fulfilled"
        async with db.pool.connection() as conn:
            await conn.execute("UPDATE app.payments SET raw_payload='{}' WHERE order_id=%s", (references["order_id"],))
            await conn.commit()
        uncertain = await async_client.get(receipt_path, params=references, headers=student_headers)
        assert uncertain.json()["status"] == "review"
        assert (await async_client.get(receipt_path, params={"order_id": str(uuid.uuid4())}, headers=student_headers)).status_code == 404
    finally:
        if course_id:
            await _cleanup_course(course_id)
        await _cleanup_user(teacher_id)
        await _cleanup_user(str(student_id))


async def test_course_checkout_webhook_duplicate_is_idempotent(
    async_client,
    monkeypatch,
):
    _set_stripe_test_env(monkeypatch)
    settings.stripe_test_webhook_secret = "whsec_test"
    captured_session = _install_course_stripe_fakes(
        monkeypatch,
        checkout_id="cs_checkout_duplicate",
        payment_intent="pi_checkout_duplicate",
    )

    teacher_headers, teacher_id = await _register_teacher(async_client)
    student_headers, student_id, _ = await register_user(async_client)
    course_id = None
    try:
        slug = f"checkout-duplicate-{uuid.uuid4().hex[:8]}"
        course_id = await _create_course(
            async_client,
            teacher_headers,
            slug,
            1500,
            group_position=1,
            checkout_ready=True,
        )
        checkout_response = await async_client.post(
            "/api/checkout/create",
            headers=student_headers,
            json={"slug": slug},
        )
        assert checkout_response.status_code == 201, checkout_response.text
        checkout_payload = checkout_response.json()
        event_id = f"evt_checkout_duplicate_{uuid.uuid4().hex}"

        def fake_construct_event(payload, sig_header, secret):
            assert sig_header == "sig_test"
            assert secret == "whsec_test"
            return {
                "id": event_id,
                "type": "checkout.session.completed",
                "data": {
                    "object": {
                        "id": "cs_checkout_duplicate",
                        "mode": "payment",
                        # DRIFT_T5: Stripe's own session fields; a completion settles only as complete+paid.
                        "status": "complete",
                        "payment_status": "paid",
                        "metadata": _captured_course_checkout_metadata(
                            captured_session
                        ),
                        "customer": "cus_checkout_duplicate",
                        "payment_intent": "pi_checkout_duplicate",
                        "amount_total": 1500,
                        "currency": "sek",
                    }
                },
            }

        monkeypatch.setattr('app.stripe_client_facade.Webhook.construct_event', fake_construct_event)

        for _ in range(2):
            response = await async_client.post(
                "/api/stripe/webhook",
                content=json.dumps({}),
                headers={"stripe-signature": "sig_test"},
            )
            assert response.status_code == 200, response.text

        assert await _paid_payment_count(checkout_payload["order_id"]) == 1
        assert await _course_enrollment_count(str(student_id), course_id) == 1
    finally:
        if course_id:
            await _cleanup_course(course_id)
        await _cleanup_user(teacher_id)
        await _cleanup_user(str(student_id))


async def test_course_checkout_webhook_rolls_back_when_enrollment_fails(
    async_client,
    monkeypatch,
):
    _set_stripe_test_env(monkeypatch)
    settings.stripe_test_webhook_secret = "whsec_test"
    captured_session = _install_course_stripe_fakes(
        monkeypatch,
        checkout_id="cs_checkout_enrollment_failure",
        payment_intent="pi_checkout_enrollment_failure",
    )

    teacher_headers, teacher_id = await _register_teacher(async_client)
    student_headers, student_id, _ = await register_user(async_client)
    course_id = None
    try:
        slug = f"checkout-enroll-fail-{uuid.uuid4().hex[:8]}"
        course_id = await _create_course(
            async_client,
            teacher_headers,
            slug,
            1500,
            group_position=1,
            checkout_ready=True,
        )
        checkout_response = await async_client.post(
            "/api/checkout/create",
            headers=student_headers,
            json={"slug": slug},
        )
        assert checkout_response.status_code == 201, checkout_response.text
        checkout_payload = checkout_response.json()
        event_id = f"evt_checkout_enrollment_failure_{uuid.uuid4().hex}"

        async def fail_create_course_enrollment(**kwargs):
            raise RuntimeError("enrollment write failed")

        monkeypatch.setattr(
            courses_repo,
            "create_course_enrollment",
            fail_create_course_enrollment,
        )

        def fake_construct_event(payload, sig_header, secret):
            assert sig_header == "sig_test"
            assert secret == "whsec_test"
            return {
                "id": event_id,
                "type": "checkout.session.completed",
                "data": {
                    "object": {
                        "id": "cs_checkout_enrollment_failure",
                        "mode": "payment",
                        # DRIFT_T5: Stripe's own session fields; a completion settles only as complete+paid.
                        "status": "complete",
                        "payment_status": "paid",
                        "metadata": _captured_course_checkout_metadata(
                            captured_session
                        ),
                        "customer": "cus_checkout_enrollment_failure",
                        "payment_intent": "pi_checkout_enrollment_failure",
                        "amount_total": 1500,
                        "currency": "sek",
                    }
                },
            }

        monkeypatch.setattr('app.stripe_client_facade.Webhook.construct_event', fake_construct_event)

        response = await async_client.post(
            "/api/stripe/webhook",
            content=json.dumps({}),
            headers={"stripe-signature": "sig_test"},
        )
        assert response.status_code == 500, response.text

        order = await repositories.get_order(checkout_payload["order_id"])
        assert order is not None
        assert order["status"] == "pending"
        assert await _paid_payment_count(checkout_payload["order_id"]) == 0
        assert await _course_enrollment_count(str(student_id), course_id) == 0
        assert not await _payment_event_completed(event_id)
    finally:
        if course_id:
            await _cleanup_course(course_id)
        await _cleanup_user(teacher_id)
        await _cleanup_user(str(student_id))


async def test_course_checkout_webhook_rejects_amount_and_currency_mismatch(
    async_client,
    monkeypatch,
):
    _set_stripe_test_env(monkeypatch)
    settings.stripe_test_webhook_secret = "whsec_test"
    captured_session = _install_course_stripe_fakes(
        monkeypatch,
        checkout_id="cs_checkout_mismatch",
        payment_intent="pi_checkout_mismatch",
    )

    teacher_headers, teacher_id = await _register_teacher(async_client)
    student_headers, student_id, _ = await register_user(async_client)
    course_id = None
    try:
        slug = f"checkout-mismatch-{uuid.uuid4().hex[:8]}"
        course_id = await _create_course(
            async_client,
            teacher_headers,
            slug,
            1500,
            group_position=1,
            checkout_ready=True,
        )
        checkout_response = await async_client.post(
            "/api/checkout/create",
            headers=student_headers,
            json={"slug": slug},
        )
        assert checkout_response.status_code == 201, checkout_response.text
        checkout_payload = checkout_response.json()
        event_id = f"evt_checkout_mismatch_{uuid.uuid4().hex}"

        def fake_construct_event(payload, sig_header, secret):
            assert sig_header == "sig_test"
            assert secret == "whsec_test"
            return {
                "id": event_id,
                "type": "checkout.session.completed",
                "data": {
                    "object": {
                        "id": "cs_checkout_mismatch",
                        "mode": "payment",
                        # DRIFT_T5: Stripe's own session fields; a completion settles only as complete+paid.
                        "status": "complete",
                        "payment_status": "paid",
                        "metadata": _captured_course_checkout_metadata(
                            captured_session
                        ),
                        "customer": "cus_checkout_mismatch",
                        "payment_intent": "pi_checkout_mismatch",
                        "amount_total": 1400,
                        "currency": "eur",
                    }
                },
            }

        monkeypatch.setattr('app.stripe_client_facade.Webhook.construct_event', fake_construct_event)

        response = await async_client.post(
            "/api/stripe/webhook",
            content=json.dumps({}),
            headers={"stripe-signature": "sig_test"},
        )
        assert response.status_code == 400, response.text

        order = await repositories.get_order(checkout_payload["order_id"])
        assert order is not None
        assert order["status"] == "pending"
        assert await _paid_payment_count(checkout_payload["order_id"]) == 0
        assert await _course_enrollment_count(str(student_id), course_id) == 0
        assert not await _payment_event_completed(event_id)
    finally:
        if course_id:
            await _cleanup_course(course_id)
        await _cleanup_user(teacher_id)
        await _cleanup_user(str(student_id))


async def test_course_checkout_webhook_conflicting_enrollment_source_fails_closed(
    async_client,
    monkeypatch,
):
    _set_stripe_test_env(monkeypatch)
    settings.stripe_test_webhook_secret = "whsec_test"
    checkout_reference = f"cs_conflict_{uuid.uuid4().hex}"
    payment_reference = f"pi_conflict_{uuid.uuid4().hex}"
    captured_session = _install_course_stripe_fakes(
        monkeypatch,
        checkout_id=checkout_reference,
        payment_intent=payment_reference,
    )

    teacher_headers, teacher_id = await _register_teacher(async_client)
    student_headers, student_id, _ = await register_user(async_client)
    course_id = None
    try:
        slug = f"checkout-conflict-{uuid.uuid4().hex[:8]}"
        course_id = await _create_course(
            async_client,
            teacher_headers,
            slug,
            1500,
            group_position=1,
            checkout_ready=True,
        )
        checkout_response = await async_client.post(
            "/api/checkout/create",
            headers=student_headers,
            json={"slug": slug},
        )
        assert checkout_response.status_code == 201, checkout_response.text
        checkout_payload = checkout_response.json()

        async with db.pool.connection() as conn:  # type: ignore[attr-defined]
            async with conn.cursor() as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    "SELECT set_config('app.canonical_enrollment_function_context', 'on', true)"
                )
                await cur.execute(
                    """
                    INSERT INTO app.course_enrollments (
                        id,
                        user_id,
                        course_id,
                        source,
                        granted_at,
                        drip_started_at,
                        current_unlock_position
                    )
                    VALUES (
                        %s,
                        %s,
                        %s,
                        'intro',
                        now(),
                        now(),
                        0
                    )
                    """,
                    (str(uuid.uuid4()), str(student_id), course_id),
                )
                await cur.execute(
                    "SELECT set_config('app.canonical_enrollment_function_context', 'off', true)"
                )
                await conn.commit()

        def fake_construct_event(payload, sig_header, secret):
            assert sig_header == "sig_test"
            assert secret == "whsec_test"
            return {
                "id": f"evt_checkout_conflict_{uuid.uuid4().hex}",
                "type": "checkout.session.completed",
                "data": {
                    "object": {
                        "id": checkout_reference,
                        "mode": "payment",
                        # DRIFT_T5: Stripe's own session fields; a completion settles only as complete+paid.
                        "status": "complete",
                        "payment_status": "paid",
                        "metadata": _captured_course_checkout_metadata(
                            captured_session
                        ),
                        "customer": "cus_checkout_conflict",
                        "payment_intent": payment_reference,
                        "amount_total": 1500,
                        "currency": "sek",
                    }
                },
            }

        monkeypatch.setattr('app.stripe_client_facade.Webhook.construct_event', fake_construct_event)

        response = await async_client.post(
            "/api/stripe/webhook",
            content=json.dumps({}),
            headers={"stripe-signature": "sig_test"},
        )
        assert response.status_code == 200, response.text

        order = await repositories.get_order(checkout_payload["order_id"])
        assert order is not None
        assert order["status"] == "paid"
        assert order["metadata"]["course_delivery_review"]["existing_source"] == "intro"
        assert await _paid_payment_count(checkout_payload["order_id"]) == 1
        enrollment = await courses_repo.get_course_enrollment(
            str(student_id),
            course_id,
        )
        assert enrollment is not None
        assert enrollment["source"] == "intro"
    finally:
        await _cleanup_course_case(course_id, teacher_id, student_id)


async def test_payment_intent_webhook_does_not_settle_checkout_backed_purchase(
    async_client,
    monkeypatch,
):
    _set_stripe_test_env(monkeypatch)
    settings.stripe_test_webhook_secret = "whsec_test"
    _install_course_stripe_fakes(
        monkeypatch,
        checkout_id="cs_checkout_guard",
        payment_intent="pi_checkout_guard",
    )

    teacher_headers, teacher_id = await _register_teacher(async_client)
    student_headers, student_id, _ = await register_user(async_client)
    course_id = None
    try:
        slug = f"checkout-guard-{uuid.uuid4().hex[:8]}"
        course_id = await _create_course(
            async_client,
            teacher_headers,
            slug,
            1500,
            group_position=1,
            checkout_ready=True,
        )

        checkout_response = await async_client.post(
            "/api/checkout/create",
            headers=student_headers,
            json={"slug": slug},
        )
        assert checkout_response.status_code == 201, checkout_response.text
        checkout_payload = checkout_response.json()

        def fake_construct_event(payload, sig_header, secret):
            assert sig_header == "sig_test"
            assert secret == "whsec_test"
            return {
                "type": "payment_intent.succeeded",
                "data": {
                    "object": {
                        "id": "pi_checkout_guard",
                        "metadata": {"order_id": checkout_payload["order_id"]},
                    }
                },
            }

        monkeypatch.setattr('app.stripe_client_facade.Webhook.construct_event', fake_construct_event)

        webhook_response = await async_client.post(
            "/api/stripe/webhook",
            content=json.dumps({}),
            headers={"stripe-signature": "sig_test"},
        )
        assert webhook_response.status_code == 200, webhook_response.text

        order = await repositories.get_order(checkout_payload["order_id"])
        assert order is not None
        assert order["status"] == "pending"

        assert (
            await courses_repo.get_course_enrollment(str(student_id), course_id)
            is None
        )
    finally:
        if course_id:
            await _cleanup_course(course_id)
        await _cleanup_user(teacher_id)
        await _cleanup_user(str(student_id))


class _FakeCourseStripe:

    def __init__(self) -> None:
        self.created: list[dict[str, object]] = []
        self.says: dict[str, dict[str, object]] = {}
        self.retrieved: list[str] = []
        self.unreachable = False

    def create(self, **kwargs):
        session = {
            "id": f"cs_course_{uuid.uuid4().hex[:12]}",
            "url": f"https://stripe.test/cs_course_{len(self.created) + 1}",
            "payment_intent": f"pi_course_{uuid.uuid4().hex[:12]}",
            "request": kwargs,
        }
        self.created.append(session)
        self.says[session["id"]] = {
            "id": session["id"],
            "status": "open",
            "payment_status": "unpaid",
            "url": session["url"],
            "payment_intent": session["payment_intent"],
        }
        return {key: value for key, value in session.items() if key != "request"}

    def retrieve(self, session_id, *args, **kwargs):
        import stripe

        self.retrieved.append(session_id)
        if self.unreachable:
            raise stripe.error.APIConnectionError("synthetic outage")
        return dict(self.says[session_id])


def _install_fake_course_stripe(monkeypatch) -> _FakeCourseStripe:
    fake = _FakeCourseStripe()

    def fail_stripe_entity_create(**kwargs):
        raise AssertionError("course checkout must not create Stripe entities")

    def fake_customer_create(**kwargs):
        return {"id": f"cus_checkout_test_{uuid.uuid4().hex}"}

    monkeypatch.setattr('app.stripe_client_facade.Product.create', fail_stripe_entity_create)
    monkeypatch.setattr('app.stripe_client_facade.Price.create', fail_stripe_entity_create)
    monkeypatch.setattr('app.stripe_client_facade.Customer.create', fake_customer_create)
    monkeypatch.setattr('app.stripe_client_facade.checkout.Session.create', fake.create)
    monkeypatch.setattr('app.stripe_client_facade.checkout.Session.retrieve', fake.retrieve)
    monkeypatch.setattr(settings, "checkout_success_url", "https://checkout.test/success")
    monkeypatch.setattr(settings, "checkout_cancel_url", "https://checkout.test/cancel")
    return fake


def _install_webhook_construct(monkeypatch) -> None:
    settings.stripe_test_webhook_secret = "whsec_test"

    def fake_construct_event(payload, sig_header, secret):
        assert sig_header == "sig_test"
        assert secret == "whsec_test"
        body = json.loads(payload)
        return {
            "id": body.get("event_id"),
            "type": body["event_type"],
            "data": {"object": body["object"]},
        }

    monkeypatch.setattr('app.stripe_client_facade.Webhook.construct_event', fake_construct_event)


async def _async_payment_failed(async_client, *, session_id: str, order_id: str):
    return await async_client.post(
        "/api/stripe/webhook",
        content=json.dumps(
            {
                "event_id": f"evt_{uuid.uuid4().hex}",
                "event_type": "checkout.session.async_payment_failed",
                "object": {
                    "id": session_id,
                    "mode": "payment",
                    "status": "complete",
                    "payment_status": "unpaid",
                    "client_reference_id": order_id,
                    "metadata": {"checkout_type": "course", "order_id": order_id},
                },
            }
        ),
        headers={"stripe-signature": "sig_test"},
    )


@pytest.mark.parametrize("word", ["expired", "complete", "unreachable", "another_order"])
async def test_course_checkout_hands_out_a_saved_link_only_on_stripes_word(
    async_client, monkeypatch, word
):
    _set_stripe_test_env(monkeypatch)
    fake = _install_fake_course_stripe(monkeypatch)

    teacher_headers, teacher_id = await _register_teacher(async_client)
    student_headers, student_id, _ = await register_user(async_client)
    course_id = None
    try:
        slug = f"course-saved-{uuid.uuid4().hex[:8]}"
        course_id = await _create_course(
            async_client, teacher_headers, slug, 1500, group_position=1, checkout_ready=True
        )
        first = await async_client.post(
            "/api/checkout/create", headers=student_headers, json={"slug": slug}
        )
        assert first.status_code == 201, first.text
        first_payload = first.json()
        first_key = fake.created[0]["request"]["idempotency_key"]
        if word == "unreachable":
            fake.unreachable = True
        elif word == "complete":
            fake.says[first_payload["session_id"]].update(
                status="complete", payment_status="paid"
            )
        elif word == "another_order":
            fake.says[first_payload["session_id"]]["client_reference_id"] = str(
                uuid.uuid4()
            )
        else:
            fake.says[first_payload["session_id"]].update(status="expired", url=None)

        second = await async_client.post(
            "/api/checkout/create", headers=student_headers, json={"slug": slug}
        )

        assert fake.retrieved == [first_payload["session_id"]]
        order = await repositories.get_order(first_payload["order_id"])
        assert order["status"] == "pending"
        if word == "expired":
            assert second.status_code == 201, second.text
            payload = second.json()
            assert payload["order_id"] == first_payload["order_id"]
            assert payload["session_id"] != first_payload["session_id"]
            assert payload["url"] != first_payload["url"]
            assert len(fake.created) == 2
            assert fake.created[1]["request"]["idempotency_key"] != first_key
            assert order["stripe_checkout_id"] == payload["session_id"]
            assert order["metadata"]["stripe_checkout_url"] == payload["url"]
            assert order["metadata"]["replaced_stripe_checkout_id"] == (
                first_payload["session_id"]
            )
            return
        assert len(fake.created) == 1
        assert order["stripe_checkout_id"] == first_payload["session_id"]
        if word == "complete":
            assert second.status_code == 409, second.text
            assert second.json() == {
                "status": "error",
                "error_code": checkout_service.COURSE_CHECKOUT_PAYMENT_PROCESSING,
                "message": checkout_service.PAYMENT_PROCESSING_DETAIL,
            }
        elif word == "another_order":
            assert second.status_code == 409, second.text
            assert second.json()["detail"] == "Stripe-sessionen kan inte återupptas"
        else:
            assert second.status_code == 502, second.text
            assert second.json() == {
                "status": "error",
                "error_code": checkout_service.COURSE_CHECKOUT_SESSION_UNVERIFIED,
                "message": checkout_service.SESSION_UNVERIFIED_DETAIL,
            }
    finally:
        if course_id:
            await _cleanup_course(course_id)
        await _cleanup_user(teacher_id)
        await _cleanup_user(str(student_id))


async def test_course_checkout_async_payment_failed_lets_the_buyer_start_again(
    async_client, monkeypatch
):
    _set_stripe_test_env(monkeypatch)
    fake = _install_fake_course_stripe(monkeypatch)
    _install_webhook_construct(monkeypatch)

    teacher_headers, teacher_id = await _register_teacher(async_client)
    student_headers, student_id, _ = await register_user(async_client)
    course_id = None
    try:
        slug = f"course-async-{uuid.uuid4().hex[:8]}"
        course_id = await _create_course(
            async_client, teacher_headers, slug, 1500, group_position=1, checkout_ready=True
        )
        first = await async_client.post(
            "/api/checkout/create", headers=student_headers, json={"slug": slug}
        )
        assert first.status_code == 201, first.text
        first_payload = first.json()
        session_id, order_id = first_payload["session_id"], first_payload["order_id"]
        fake.says[session_id].update(status="complete", payment_status="unpaid")

        processing = await async_client.post(
            "/api/checkout/create", headers=student_headers, json={"slug": slug}
        )
        assert processing.status_code == 409, processing.text
        assert len(fake.created) == 1

        failed = await _async_payment_failed(
            async_client, session_id=session_id, order_id=order_id
        )
        assert failed.status_code == 200, failed.text
        order = await repositories.get_order(order_id)
        assert order["status"] == "pending"
        assert order["stripe_checkout_id"] == session_id
        record = order["metadata"]["checkout_session_failed"]
        assert record["session_id"] == session_id
        assert record["event_type"] == "checkout.session.async_payment_failed"
        assert record["event_id"].startswith("evt_")
        # A replay writes the same thing again and changes nothing else.
        replayed = await _async_payment_failed(
            async_client, session_id=session_id, order_id=order_id
        )
        assert replayed.status_code == 200, replayed.text

        again = await async_client.post(
            "/api/checkout/create", headers=student_headers, json={"slug": slug}
        )

        assert again.status_code == 201, again.text
        payload = again.json()
        assert payload["order_id"] == order_id
        assert payload["session_id"] != session_id
        assert len(fake.created) == 2
        order = await repositories.get_order(order_id)
        assert order["status"] == "pending"
        assert order["stripe_checkout_id"] == payload["session_id"]
        assert order["metadata"]["replaced_stripe_checkout_id"] == session_id
        assert await courses_repo.get_course_enrollment(str(student_id), course_id) is None
    finally:
        if course_id:
            await _cleanup_course(course_id)
        await _cleanup_user(teacher_id)
        await _cleanup_user(str(student_id))


async def test_course_checkout_async_payment_failed_never_touches_a_paid_order(
    async_client, monkeypatch
):
    _set_stripe_test_env(monkeypatch)
    fake = _install_fake_course_stripe(monkeypatch)
    _install_webhook_construct(monkeypatch)

    teacher_headers, teacher_id = await _register_teacher(async_client)
    student_headers, student_id, _ = await register_user(async_client)
    course_id = None
    try:
        slug = f"course-async-paid-{uuid.uuid4().hex[:8]}"
        course_id = await _create_course(
            async_client, teacher_headers, slug, 1500, group_position=1, checkout_ready=True
        )
        first = await async_client.post(
            "/api/checkout/create", headers=student_headers, json={"slug": slug}
        )
        assert first.status_code == 201, first.text
        session_id, order_id = first.json()["session_id"], first.json()["order_id"]
        completed = await async_client.post(
            "/api/stripe/webhook",
            content=json.dumps(
                {
                    "event_id": f"evt_{uuid.uuid4().hex}",
                    "event_type": "checkout.session.completed",
                    "object": {
                        "id": session_id,
                        "mode": "payment",
                        # DRIFT_T5: Stripe's own session fields; a completion settles only as complete+paid.
                        "status": "complete",
                        "payment_status": "paid",
                        "metadata": dict(fake.created[0]["request"]["metadata"]),
                        "customer": "cus_checkout_async_paid",
                        "payment_intent": fake.created[0]["payment_intent"],
                        "amount_total": 1500,
                        "currency": "sek",
                    },
                }
            ),
            headers={"stripe-signature": "sig_test"},
        )
        assert completed.status_code == 200, completed.text
        paid = await repositories.get_order(order_id)
        assert paid["status"] == "paid"

        failed = await _async_payment_failed(
            async_client, session_id=session_id, order_id=order_id
        )

        assert failed.status_code == 200, failed.text
        assert await repositories.get_order(order_id) == paid
        assert "checkout_session_failed" not in paid["metadata"]
        enrollment = await courses_repo.get_course_enrollment(str(student_id), course_id)
        assert enrollment is not None and enrollment["source"] == "purchase"
    finally:
        if course_id:
            await _cleanup_course(course_id)
        await _cleanup_user(teacher_id)
        await _cleanup_user(str(student_id))


async def test_refunded_paid_course_order_revokes_enrollment(async_client, monkeypatch):
    _set_stripe_test_env(monkeypatch)
    settings.stripe_test_webhook_secret = "whsec_test"
    captured_session = _install_course_stripe_fakes(
        monkeypatch,
        checkout_id="cs_refund_checkout",
        payment_intent="pi_refund_checkout",
    )

    teacher_headers, teacher_id = await _register_teacher(async_client)
    student_headers, student_id, _ = await register_user(async_client)
    course_id = None
    try:
        slug = f"refund-course-{uuid.uuid4().hex[:8]}"
        course_id = await _create_course(
            async_client,
            teacher_headers,
            slug,
            1500,
            group_position=1,
            checkout_ready=True,
        )

        checkout_response = await async_client.post(
            "/api/checkout/create",
            headers=student_headers,
            json={"slug": slug},
        )
        assert checkout_response.status_code == 201, checkout_response.text
        checkout_payload = checkout_response.json()

        events = [
            {
                "id": f"evt_checkout_refund_purchase_{uuid.uuid4().hex}",
                "type": "checkout.session.completed",
                "data": {
                    "object": {
                        "id": "cs_refund_checkout",
                        "mode": "payment",
                        # DRIFT_T5: Stripe's own session fields; a completion settles only as complete+paid.
                        "status": "complete",
                        "payment_status": "paid",
                        "metadata": _captured_course_checkout_metadata(
                            captured_session
                        ),
                        "customer": captured_session["customer"],
                        "payment_intent": "pi_refund_checkout",
                        "amount_total": 1500,
                        "currency": "sek",
                    }
                },
            },
            {
                "id": f"evt_checkout_refund_charge_{uuid.uuid4().hex}",
                "type": "charge.refunded",
                "data": {
                    "object": {
                        "livemode": False,
                        "id": "ch_refund_checkout",
                        "payment_intent": "pi_refund_checkout",
                    }
                },
            },
        ]

        def fake_construct_event(payload, sig_header, secret):
            assert sig_header == "sig_test"
            assert secret == "whsec_test"
            return events.pop(0)

        monkeypatch.setattr(
            "app.stripe_client_facade.Webhook.construct_event", fake_construct_event
        )

        purchase_response = await async_client.post(
            "/api/stripe/webhook",
            content=json.dumps({}),
            headers={"stripe-signature": "sig_test"},
        )
        assert purchase_response.status_code == 200, purchase_response.text

        before_refund = await courses_repo.get_course_enrollment(
            str(student_id),
            course_id,
        )
        assert before_refund is not None
        assert before_refund["source"] == "purchase"

        from ._one_off_refund_fixture import install_refund_inventory

        refund_inventory = []
        install_refund_inventory(
            monkeypatch,
            purchase_intent="pi_refund_checkout",
            customer_id=captured_session["customer"],
            amount=1500,
            refunds=refund_inventory,
        )
        captured_refund: dict[str, object] = {}

        def fake_refund_create(**kwargs):
            refund_inventory.append(("re_refund_checkout", "succeeded", 1500))
            captured_refund.update(kwargs)
            return {
                "id": "re_refund_checkout",
                "charge": "ch_refund_checkout",
                "payment_intent": "pi_refund_checkout",
            }

        monkeypatch.setattr(
            "app.stripe_client_facade.Refund.create", fake_refund_create
        )

        resolution = await checkout_service.apply_valid_one_off_withdrawal(
            {"id": str(student_id)},
            order_id=checkout_payload["order_id"],
        )
        assert resolution["ok"] is True
        assert resolution["resolution_kind"] == "withdrawal"
        assert resolution["payment_intent_id"] == "pi_refund_checkout"
        assert captured_refund["payment_intent"] == "pi_refund_checkout"

        assert (
            await courses_repo.get_course_enrollment(str(student_id), course_id) is None
        )

        refund_response = await async_client.post(
            "/api/stripe/webhook",
            content=json.dumps({}),
            headers={"stripe-signature": "sig_test"},
        )
        assert refund_response.status_code == 200, refund_response.text

        order = await repositories.get_order(checkout_payload["order_id"])
        assert order is not None
        assert order["status"] == "refunded"

        assert (
            await courses_repo.get_course_enrollment(str(student_id), course_id) is None
        )
    finally:
        if course_id:
            await _cleanup_course(course_id)
        await _cleanup_user(teacher_id)
        await _cleanup_user(str(student_id))


@pytest.mark.parametrize("legacy_order", [False, True])
async def test_refund_webhook_revokes_purchase_enrollment_and_access(
    async_client,
    monkeypatch,
    legacy_order,
):
    _set_stripe_test_env(monkeypatch)
    settings.stripe_test_webhook_secret = "whsec_test"
    suffix = uuid.uuid4().hex
    intent = "pi_refund_webhook_access_" + suffix
    session = "cs_refund_webhook_access_" + suffix
    charge = "ch_refund_webhook_access_" + suffix
    captured_session = _install_course_stripe_fakes(
        monkeypatch,
        checkout_id=session,
        payment_intent=intent,
    )

    teacher_headers, teacher_id = await _register_teacher(async_client)
    student_headers, student_id, _ = await register_user(async_client)
    course_id = None
    try:
        slug = f"refund-access-{uuid.uuid4().hex[:8]}"
        course_id = await _create_course(
            async_client,
            teacher_headers,
            slug,
            1500,
            group_position=1,
            checkout_ready=True,
        )

        checkout_response = await async_client.post(
            "/api/checkout/create",
            headers=student_headers,
            json={"slug": slug},
        )
        assert checkout_response.status_code == 201, checkout_response.text
        checkout_payload = checkout_response.json()

        refund_event = {
            "id": f"evt_refund_access_charge_{uuid.uuid4().hex}",
            "type": "charge.refunded",
            "data": {
                "object": {
                    "livemode": False,
                    "id": charge,
                    "payment_intent": intent,
                }
            },
        }
        from ._one_off_refund_fixture import install_refund_inventory

        inventory = [
            ("re_partial_" + suffix, "succeeded", 100),
            ("re_failed", "failed", 1400),
            ("re_pending", "pending", 1400),
        ]
        install_refund_inventory(
            monkeypatch,
            purchase_intent=intent,
            customer_id=captured_session["customer"],
            amount=1500,
            refunds=inventory,
        )
        events = [
            {
                "id": f"evt_refund_access_purchase_{uuid.uuid4().hex}",
                "type": "checkout.session.completed",
                "data": {
                    "object": {
                        "id": session,
                        "mode": "payment",
                        # DRIFT_T5: Stripe's own session fields; a completion settles only as complete+paid.
                        "status": "complete",
                        "payment_status": "paid",
                        "metadata": _captured_course_checkout_metadata(
                            captured_session
                        ),
                        "customer": captured_session["customer"],
                        "payment_intent": intent,
                        "amount_total": 1500,
                        "currency": "sek",
                    }
                },
            },
            refund_event,
            dict(refund_event, id="evt_second_notice_" + uuid.uuid4().hex),
            dict(refund_event, id="evt_final_" + uuid.uuid4().hex),
            dict(refund_event, id="evt_late_replay_" + uuid.uuid4().hex),
        ]

        if legacy_order:
            events.insert(1, dict(refund_event, id="evt_foreign_" + uuid.uuid4().hex))
            events.insert(-2, dict(refund_event, id="evt_rollback_" + uuid.uuid4().hex))

        def fake_construct_event(payload, sig_header, secret):
            assert sig_header == "sig_test"
            assert secret == "whsec_test"
            return events.pop(0)

        monkeypatch.setattr(
            "app.stripe_client_facade.Webhook.construct_event", fake_construct_event
        )

        purchase_response = await async_client.post(
            "/api/stripe/webhook",
            content=json.dumps({}),
            headers={"stripe-signature": "sig_test"},
        )
        assert purchase_response.status_code == 200, purchase_response.text

        access_before = await courses_service.read_canonical_course_access(
            str(student_id),
            course_id,
        )
        assert access_before["can_access"] is True
        if legacy_order:
            async with db.pool.connection() as cn:
                await cn.execute(
                    "UPDATE app.orders SET stripe_payment_intent=NULL WHERE id=%s",
                    (checkout_payload["order_id"],),
                )
        if legacy_order:
            with monkeypatch.context() as mismatch:
                install_refund_inventory(
                    mismatch,
                    purchase_intent=intent,
                    customer_id="cus_wrong_owner",
                    amount=1500,
                    refunds=inventory,
                )
                rejected = await async_client.post(
                    "/api/stripe/webhook",
                    content=b"{}",
                    headers={"stripe-signature": "sig_test"},
                )
                assert rejected.status_code == 200
            review_order = await repositories.get_order(checkout_payload["order_id"])
            assert review_order["status"] == "paid"
            assert (
                review_order["metadata"]["one_off_refund_review"]["state"]
                == "manual_review"
            )
        refund_response = await async_client.post(
            "/api/stripe/webhook",
            content=json.dumps({}),
            headers={"stripe-signature": "sig_test"},
        )
        assert refund_response.status_code == 200, refund_response.text

        assert (await repositories.get_order(checkout_payload["order_id"]))[
            "status"
        ] == "paid"
        assert (
            await courses_service.read_canonical_course_access(
                str(student_id), course_id
            )
        )["can_access"] is True
        async with db.pool.connection() as cn:
            row = await (
                await cn.execute(
                    "SELECT sum(amount_cents),count(*) FROM app.payments WHERE order_id=%s AND status='refunded'",
                    (checkout_payload["order_id"],),
                )
            ).fetchone()
            assert row == (100, 1)

        async def next_refund():
            return await async_client.post(
                "/api/stripe/webhook",
                content=b"{}",
                headers={"stripe-signature": "sig_test"},
            )

        assert (await next_refund()).status_code == 200
        inventory.append(("re_remainder_" + suffix, "succeeded", 1400))
        if legacy_order:
            with monkeypatch.context() as failed:
                from unittest.mock import AsyncMock

                failed.setattr(
                    courses_repo,
                    "revoke_course_enrollment",
                    AsyncMock(side_effect=RuntimeError("synthetic failure")),
                )
                assert (await next_refund()).status_code == 500
            assert (await repositories.get_order(checkout_payload["order_id"]))[
                "status"
            ] == "paid"
            async with db.pool.connection() as cn:
                assert (
                    await (
                        await cn.execute(
                            "SELECT count(*) FROM app.payments WHERE order_id=%s AND status='refunded'",
                            (checkout_payload["order_id"],),
                        )
                    ).fetchone()
                )[0] == 1
        assert (await next_refund()).status_code == 200
        async with db.pool.connection() as cn:
            row = await (
                await cn.execute(
                    "SELECT sum(amount_cents),count(*) FROM app.payments WHERE order_id=%s AND status='refunded'",
                    (checkout_payload["order_id"],),
                )
            ).fetchone()
            assert row == (1500, 2)
        order = await repositories.get_order(checkout_payload["order_id"])
        assert order is not None
        assert order["status"] == "refunded"
        assert (
            await courses_repo.get_course_enrollment(str(student_id), course_id) is None
        )

        access_after = await courses_service.read_canonical_course_access(
            str(student_id),
            course_id,
        )
        assert access_after["can_access"] is False

        duplicate_refund_response = await async_client.post(
            "/api/stripe/webhook",
            content=json.dumps({}),
            headers={"stripe-signature": "sig_test"},
        )
        assert duplicate_refund_response.status_code == 200
        assert (
            await courses_repo.get_course_enrollment(str(student_id), course_id) is None
        )
    finally:
        if course_id:
            await _cleanup_course(course_id)
        await _cleanup_user(teacher_id)
        await _cleanup_user(str(student_id))


async def test_refund_webhook_reuses_payment_event_claim_connection(monkeypatch):
    from app.services import one_off_refund_service
    from unittest.mock import AsyncMock

    conn = object()
    order = {"id": "order-replay", "course_id": "course", "order_type": "one_off"}
    lookup = AsyncMock(return_value=order)
    settle = AsyncMock()
    monkeypatch.setattr(
        stripe_webhook_support_service.orders_repo,
        "get_order_by_payment_intent",
        lookup,
    )
    monkeypatch.setattr(one_off_refund_service, "reconcile", settle)
    payload = {"payment_intent": "pi_refund_claim"}
    snapshot = {"environment": "test"}
    await stripe_webhook_support_service.handle_refund_event(
        "charge.refunded", payload, conn=conn, refund_snapshot=snapshot
    )
    lookup.assert_awaited_once_with("pi_refund_claim", conn=conn)
    settle.assert_awaited_once_with(
        order,
        payload,
        snapshot,
        event_id=payments_repo.current_provider_event_id(),
        conn=conn,
    )
    await stripe_webhook_support_service.handle_refund_event(
        "payment_intent.canceled", {"id": "pi_refund_claim"}, conn=conn
    )
    assert settle.await_count==1


@pytest.mark.parametrize(
    "enrollment",
    [
        {"id": "enrollment_reconcile_intro", "source": "intro"},
        {"id": "enrollment_reconcile_invitation", "source": "invitation"},
        {"id": "enrollment_reconcile_blank", "source": ""},
        {"id": "enrollment_reconcile_missing_source"},
    ],
)
async def test_purchase_fulfillment_fails_if_enrollment_source_is_not_purchase(
    monkeypatch,
    enrollment,
):
    sentinel_conn = object()
    order = {
        "id": str(uuid.uuid4()),
        "user_id": str(uuid.uuid4()),
        "course_id": str(uuid.uuid4()),
    }

    async def fake_create_course_enrollment(**kwargs):
        assert kwargs["user_id"] == order["user_id"]
        assert kwargs["course_id"] == order["course_id"]
        assert kwargs["source"] == "purchase"
        assert kwargs["conn"] is sentinel_conn
        return dict(enrollment)

    monkeypatch.setattr(
        stripe_webhook_course_service.courses_repo,
        "create_course_enrollment",
        fake_create_course_enrollment,
    )

    with pytest.raises(RuntimeError, match="source is not purchase"):
        await stripe_webhook_course_service.handle_paid_checkout_order(
            order=order,
            event_type="checkout.session.completed",
            conn=sentinel_conn,
        )


@pytest.mark.parametrize("send_welcome", (True, False))
async def test_course_welcome_uses_confirmed_enrollment_and_settlement_transaction(
    monkeypatch, send_welcome,
):
    conn = object()
    order = {"id": str(uuid.uuid4()), "user_id": str(uuid.uuid4()), "course_id": str(uuid.uuid4())}
    calls = []
    enrollment = {"id": str(uuid.uuid4()), "source": "purchase"}

    async def create_enrollment(**kwargs):
        assert kwargs["conn"] is conn
        calls.append("enrollment")
        return enrollment

    async def queue_welcome(**kwargs):
        assert calls == ["enrollment"]
        assert kwargs == {
            "user_id": order["user_id"], "variant": "course",
            "order_id": order["id"], "course_ids": (order["course_id"],),
            "conn": conn,
        }
        calls.append("welcome")

    monkeypatch.setattr(stripe_webhook_course_service.courses_repo, "create_course_enrollment", create_enrollment)
    monkeypatch.setattr(stripe_webhook_course_service.welcome_email_service, "queue_welcome_email", queue_welcome)
    assert await stripe_webhook_course_service.handle_paid_checkout_order(
        order=order, event_type="checkout.session.completed", conn=conn,
        send_welcome=send_welcome,
    ) == enrollment
    assert calls == (["enrollment", "welcome"] if send_welcome else ["enrollment"])


async def test_course_settlement_uses_payment_settlement_boundary(monkeypatch):
    order_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4())
    course_id = str(uuid.uuid4())
    checkout_id = "cs_course_boundary"
    payment_intent = "pi_course_boundary"
    price_id = "price_course_boundary"
    order = {
        "id": order_id,
        "user_id": user_id,
        "course_id": course_id,
        "bundle_id": None,
        "order_type": "one_off",
        "amount_cents": 1500,
        "currency": "sek",
        "status": "pending",
        "stripe_checkout_id": checkout_id,
        "stripe_payment_intent": payment_intent,
        "stripe_subscription_id": None,
        "stripe_customer_id": None,
        "metadata": {"price_id": price_id},
    }
    session = {
        "id": checkout_id,
        # DRIFT_T5: Stripe's own session fields; a completion settles only as complete+paid.
        "status": "complete",
        "payment_status": "paid",
        "metadata": {
            "checkout_type": "course",
            "order_id": order_id,
            "user_id": user_id,
            "price_id": price_id,
        },
        "payment_intent": payment_intent,
        "amount_total": 1500,
        "currency": "sek",
        "created": 1_700_000_000,
    }
    call_order: list[str] = []
    captured: dict[str, object] = {}

    class FakeConn:
        async def commit(self):
            call_order.append("commit")

        async def rollback(self):
            call_order.append("rollback")

    async def fake_get_course_checkout_order_for_update(active_conn, lookup_order_id):
        call_order.append("lock_order")
        assert lookup_order_id == order_id
        return dict(order)

    async def fake_get_payment_for_order_by_reference(
        lookup_order_id,
        provider_reference,
        *,
        status=None,
        conn=None,
    ):
        call_order.append("lookup_payment")
        captured["payment_lookup"] = {
            "order_id": lookup_order_id,
            "provider_reference": provider_reference,
            "status": status,
            "conn": conn,
        }
        return None

    async def fake_mark_order_paid(lookup_order_id, **kwargs):
        call_order.append("mark_order_paid")
        captured["mark_order_paid"] = {"order_id": lookup_order_id, **kwargs}
        return {
            **order,
            "status": "paid",
            "stripe_payment_intent": kwargs.get("payment_intent"),
            "stripe_checkout_id": kwargs.get("checkout_id"),
        }

    async def fake_record_payment(**kwargs):
        call_order.append("record_payment")
        captured["record_payment"] = kwargs

    async def fake_handle_paid_checkout_order(**kwargs):
        call_order.append("course_entitlement")
        captured["course_entitlement_call"] = kwargs
        return {
            "id": "enrollment_course_boundary",
            "user_id": user_id,
            "course_id": course_id,
            "source": "purchase",
        }

    original_build_settlement_result = payment_settlement.build_settlement_result

    def fake_build_settlement_result(request, **kwargs):
        call_order.append("settlement_boundary")
        captured["settlement_request"] = request
        captured["settlement_kwargs"] = kwargs
        return original_build_settlement_result(request, **kwargs)

    monkeypatch.setattr(
        stripe_webhooks,
        "_get_course_checkout_order_for_update",
        fake_get_course_checkout_order_for_update,
    )
    monkeypatch.setattr(
        stripe_webhooks.payments_repo,
        "get_payment_for_order_by_reference",
        fake_get_payment_for_order_by_reference,
    )
    monkeypatch.setattr(
        stripe_webhooks.payments_repo,
        "mark_order_paid",
        fake_mark_order_paid,
    )
    monkeypatch.setattr(
        stripe_webhooks.payments_repo,
        "record_payment",
        fake_record_payment,
    )
    monkeypatch.setattr(
        stripe_webhooks.stripe_webhook_course_service,
        "handle_paid_checkout_order",
        fake_handle_paid_checkout_order,
    )
    monkeypatch.setattr(
        payment_settlement,
        "build_settlement_result",
        fake_build_settlement_result,
    )

    fake_conn = FakeConn()
    await stripe_webhooks._fulfill_course_checkout_order(
        order=dict(order),
        session=dict(session),
        event_type="checkout.session.completed",
        stripe_event_id="evt_course_boundary",
        conn=fake_conn,
    )

    assert call_order == [
        "lock_order",
        "lookup_payment",
        "mark_order_paid",
        "record_payment",
        "course_entitlement",
        "settlement_boundary",
        "commit",
    ]
    request = captured["settlement_request"]
    assert request.event.provider.value == "stripe"
    assert request.event.provider_event_id == "evt_course_boundary"
    assert request.event.provider_transaction_id == payment_intent
    assert request.event.product_key == f"course:{course_id}:purchase"
    assert request.order_id == order_id

    settlement_kwargs = captured["settlement_kwargs"]
    assert settlement_kwargs["payment"] == payment_settlement.PaidPaymentRecordingResult(
        order_id=order_id,
        provider="stripe",
        provider_reference=payment_intent,
        order_marked_paid=True,
        payment_recorded=True,
    )
    assert settlement_kwargs[
        "course_entitlement"
    ] == payment_settlement.CourseEntitlementResult(
        user_id=user_id,
        course_id=course_id,
        source="purchase",
        entitlement_mutated=True,
        enrollment_id="enrollment_course_boundary",
    )
    assert captured["record_payment"]["metadata"] == {
        "event": "checkout.session.completed",
        "checkout_id": checkout_id,
        "price_id": price_id,
    }


async def test_completed_course_event_reconciliation_repairs_missing_enrollment_after_full_proof(
    monkeypatch,
):
    order_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4())
    course_id = str(uuid.uuid4())
    order = {
        "id": order_id,
        "user_id": user_id,
        "course_id": course_id,
        "order_type": "one_off",
        "amount_cents": 1500,
        "currency": "sek",
        "status": "paid",
        "stripe_checkout_id": "cs_reconcile_completed",
        "metadata": {"price_id": "price_reconcile_completed"},
    }
    session = {
        "id": "cs_reconcile_completed",
        # DRIFT_T5: Stripe's own session fields; a completion settles only as complete+paid.
        "status": "complete",
        "payment_status": "paid",
        "metadata": {
            "checkout_type": "course",
            "order_id": order_id,
            "user_id": user_id,
            "price_id": "price_reconcile_completed",
        },
        "payment_intent": "pi_reconcile_completed",
        "amount_total": 1500,
        "currency": "sek",
    }
    captured: dict[str, object] = {}

    async def fake_get_payment_for_order_by_reference(
        lookup_order_id,
        provider_reference,
        *,
        status=None,
        conn=None,
    ):
        captured["payment_lookup"] = {
            "order_id": lookup_order_id,
            "provider_reference": provider_reference,
            "status": status,
            "conn": conn,
        }
        return {"id": "payment_reconcile_completed", "status": "paid"}

    async def fake_assert_purchase_enrollment_exists(**kwargs):
        captured["enrollment_repair"] = kwargs
        return {"id": "enrollment_reconcile_completed", "source": "purchase"}

    async def fake_create_notification(
        notification_user_id,
        notification_type,
        payload,
        dedup_key,
        *,
        channels=None,
        conn=None,
    ):
        captured["notification"] = {
            "user_id": notification_user_id,
            "type": notification_type,
            "payload": dict(payload),
            "dedup_key": dedup_key,
            "channels": channels,
            "conn": conn,
        }
        return None

    monkeypatch.setattr(
        stripe_webhooks.payments_repo,
        "get_payment_for_order_by_reference",
        fake_get_payment_for_order_by_reference,
    )
    monkeypatch.setattr(
        stripe_webhooks.stripe_webhook_course_service,
        "assert_purchase_enrollment_exists",
        fake_assert_purchase_enrollment_exists,
    )
    monkeypatch.setattr(
        notification_service,
        "create_notification",
        fake_create_notification,
    )

    await stripe_webhooks._assert_course_checkout_fulfillment_completed(
        order=order,
        session=session,
        repair_missing_enrollment=True,
        event_type="checkout.session.completed",
    )

    assert captured["payment_lookup"]["status"] == "paid"
    assert captured["enrollment_repair"]["repair_missing_enrollment"] is True
    assert captured["enrollment_repair"]["event_type"] == "checkout.session.completed"
    assert "notification" not in captured


async def test_completed_course_event_reconciliation_requires_paid_payment_before_repair(
    monkeypatch,
):
    order_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4())
    course_id = str(uuid.uuid4())
    order = {
        "id": order_id,
        "user_id": user_id,
        "course_id": course_id,
        "order_type": "one_off",
        "amount_cents": 1500,
        "currency": "sek",
        "status": "paid",
        "stripe_checkout_id": "cs_reconcile_missing_payment",
        "metadata": {"price_id": "price_reconcile_missing_payment"},
    }
    session = {
        "id": "cs_reconcile_missing_payment",
        # DRIFT_T5: Stripe's own session fields; a completion settles only as complete+paid.
        "status": "complete",
        "payment_status": "paid",
        "metadata": {
            "checkout_type": "course",
            "order_id": order_id,
            "user_id": user_id,
            "price_id": "price_reconcile_missing_payment",
        },
        "payment_intent": "pi_reconcile_missing_payment",
        "amount_total": 1500,
        "currency": "sek",
    }

    async def fake_get_payment_for_order_by_reference(*args, **kwargs):
        return None

    async def fail_assert_purchase_enrollment_exists(**kwargs):
        raise AssertionError("missing paid payment must block enrollment repair")

    monkeypatch.setattr(
        stripe_webhooks.payments_repo,
        "get_payment_for_order_by_reference",
        fake_get_payment_for_order_by_reference,
    )
    monkeypatch.setattr(
        stripe_webhooks.stripe_webhook_course_service,
        "assert_purchase_enrollment_exists",
        fail_assert_purchase_enrollment_exists,
    )

    with pytest.raises(RuntimeError, match="payment record is missing"):
        await stripe_webhooks._assert_course_checkout_fulfillment_completed(
            order=order,
            session=session,
            repair_missing_enrollment=True,
            event_type="checkout.session.completed",
        )


async def test_webhook_returns_500_when_subscription_processing_fails(async_client, monkeypatch):
    _set_stripe_test_env(monkeypatch)
    settings.stripe_test_webhook_secret = "whsec_test"

    def fake_construct_event(payload, sig_header, secret):
        assert secret == "whsec_test"
        return {
            "id": f"evt_subscription_fail_{uuid.uuid4().hex}",
            "type": "customer.subscription.updated",
            "data": {"object": {"id": "sub_test"}},
        }

    async def fail_process_event(event):
        raise RuntimeError("processing failed")

    monkeypatch.setattr('app.stripe_client_facade.Webhook.construct_event', fake_construct_event)
    monkeypatch.setattr(
        "app.routes.stripe_webhooks.stripe_webhook_membership_service.handle_event",
        fail_process_event,
    )

    response = await async_client.post(
        "/api/stripe/webhook",
        content=json.dumps({}),
        headers={"stripe-signature": "sig_test"},
    )
    assert response.status_code == 500, response.text
    assert response.json()["detail"] == "Webhook-bearbetningen misslyckades"


async def test_payment_intent_succeeded_marks_a_membership_order_paid(
    monkeypatch,
) -> None:
    payment_intent_id = "pi_test_membership_settlement"
    order_id = "order-under-test"
    unpaid_order = {
        "id": order_id,
        "status": "pending",
        "course_id": None,
        "stripe_checkout_id": None,
    }
    paid_order = dict(unpaid_order, status="paid")
    recorded: dict[str, object] = {}

    async def fake_get_order_by_payment_intent(_payment_intent_id, *, conn=None):
        return None

    async def fake_get_order(requested_order_id, *, conn=None):
        assert requested_order_id == order_id
        return dict(unpaid_order)

    async def fake_mark_order_paid(requested_order_id, **kwargs):
        recorded["order_id"] = requested_order_id
        recorded.update(kwargs)
        return dict(paid_order)

    monkeypatch.setattr(
        checkout_service.repositories,
        "get_order_by_payment_intent",
        fake_get_order_by_payment_intent,
    )
    monkeypatch.setattr(checkout_service.repositories, "get_order", fake_get_order)
    monkeypatch.setattr(
        checkout_service.payments_repo,
        "mark_order_paid",
        fake_mark_order_paid,
    )

    result = await checkout_service.handle_payment_intent_succeeded(
        {"id": payment_intent_id, "metadata": {"order_id": order_id}}
    )

    assert result == paid_order
    assert recorded["order_id"] == order_id
    assert recorded["payment_intent"] == payment_intent_id
    assert recorded["checkout_id"] is None


# --- DRIFT_T5_20261012: paid-state gate for course checkout settlement -----
#
# Stripe: "Check the payment_status property to determine if it requires
# fulfillment"; "Delayed payment methods generate a
# checkout.session.async_payment_succeeded event when payment succeeds later".
# A `checkout.session.completed` event therefore carries paid truth only when
# the session itself says `status=complete, payment_status=paid`.

_T5_ABSENT = object()
_T5_PENDING_STEP = "checkout_session_payment_pending"


async def _t5_course_world(async_client, monkeypatch, slug_prefix: str) -> dict:
    """Teacher, sellable course, buyer and one created course checkout, with
    the fake Stripe and the webhook construct installed. The caller cleans
    up with `_t5_cleanup`."""
    _set_stripe_test_env(monkeypatch)
    fake = _install_fake_course_stripe(monkeypatch)
    _install_webhook_construct(monkeypatch)
    teacher_headers, teacher_id = await _register_teacher(async_client)
    student_headers, student_id, _ = await register_user(async_client)
    world: dict = {
        "teacher_id": teacher_id,
        "student_id": str(student_id),
        "student_headers": student_headers,
        "course_id": None,
        "fake": fake,
    }
    try:
        slug = f"{slug_prefix}-{uuid.uuid4().hex[:8]}"
        world["slug"] = slug
        world["course_id"] = await _create_course(
            async_client, teacher_headers, slug, 1500, group_position=1, checkout_ready=True
        )
        created = await async_client.post(
            "/api/checkout/create", headers=student_headers, json={"slug": slug}
        )
        assert created.status_code == 201, created.text
        payload = created.json()
        world["session_id"] = payload["session_id"]
        world["order_id"] = payload["order_id"]
        world["payment_intent"] = fake.says[payload["session_id"]]["payment_intent"]
        world["metadata"] = _captured_course_checkout_metadata(fake.created[0]["request"])
    except BaseException:
        await _t5_cleanup(world)
        raise
    return world


async def _t5_cleanup(world: dict) -> None:
    if world.get("course_id"):
        await _cleanup_course(world["course_id"])
    await _cleanup_user(world["teacher_id"])
    await _cleanup_user(world["student_id"])


async def _t5_completion_event(
    async_client, world: dict, *, event_type: str, event_id: str, **session_fields
):
    """One completion event through the real webhook route for the world's
    session. The defaults are the session as Stripe reports a settled card
    payment; a keyword overrides a field and `_T5_ABSENT` removes it."""
    session: dict = {
        "id": world["session_id"],
        "mode": "payment",
        "status": "complete",
        "payment_status": "paid",
        "metadata": world["metadata"],
        "customer": "cus_t5_course",
        "payment_intent": world["payment_intent"],
        "amount_total": 1500,
        "currency": "sek",
    }
    for key, value in session_fields.items():
        if value is _T5_ABSENT:
            session.pop(key, None)
        else:
            session[key] = value
    return await async_client.post(
        "/api/stripe/webhook",
        content=json.dumps(
            {"event_id": event_id, "event_type": event_type, "object": session}
        ),
        headers={"stripe-signature": "sig_test"},
    )


async def _t5_course_state(world: dict) -> tuple[str, int, int]:
    """(order status, paid payment rows, enrollment rows) for the world."""
    order = await repositories.get_order(world["order_id"])
    assert order is not None
    return (
        str(order["status"]),
        await _paid_payment_count(world["order_id"]),
        await _course_enrollment_count(world["student_id"], world["course_id"]),
    )


async def _t5_pending_log_count(order_id: str) -> int:
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                SELECT count(*)
                  FROM app.billing_logs
                 WHERE step = %s
                   AND info ->> 'order_id' = %s
                """,
                (_T5_PENDING_STEP, order_id),
            )
            row = await cur.fetchone()
    return int(row[0])


async def _t5_delete_enrollment(world: dict) -> None:
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                DELETE FROM app.course_enrollments
                 WHERE user_id = %s
                   AND course_id = %s
                """,
                (world["student_id"], world["course_id"]),
            )
        await conn.commit()


async def test_t5_completed_course_session_with_unpaid_payment_is_not_settled(
    async_client, monkeypatch
):
    world = await _t5_course_world(async_client, monkeypatch, "t5-unpaid")
    try:
        event_id = f"evt_t5_unpaid_{uuid.uuid4().hex}"
        response = await _t5_completion_event(
            async_client,
            world,
            event_type="checkout.session.completed",
            event_id=event_id,
            payment_status="unpaid",
        )
        assert response.status_code == 200, response.text
        assert await _t5_course_state(world) == ("pending", 0, 0)
        assert await _payment_event_completed(event_id)
    finally:
        await _t5_cleanup(world)


async def test_t5_unpaid_completion_is_acknowledged_and_only_a_paid_event_settles(
    async_client, monkeypatch
):
    world = await _t5_course_world(async_client, monkeypatch, "t5-delayed")
    try:
        unpaid_event = f"evt_t5_unpaid_{uuid.uuid4().hex}"
        paid_event = f"evt_t5_paid_{uuid.uuid4().hex}"
        world["fake"].says[world["session_id"]].update(
            status="complete", payment_status="unpaid"
        )

        first = await _t5_completion_event(
            async_client,
            world,
            event_type="checkout.session.completed",
            event_id=unpaid_event,
            payment_status="unpaid",
        )
        assert first.status_code == 200, first.text
        assert await _t5_course_state(world) == ("pending", 0, 0)
        assert await _payment_event_completed(unpaid_event)
        assert await _t5_pending_log_count(world["order_id"]) == 1

        again = await async_client.post(
            "/api/checkout/create",
            headers=world["student_headers"],
            json={"slug": world["slug"]},
        )
        assert again.status_code == 409, again.text
        assert again.json() == {
            "status": "error",
            "error_code": checkout_service.COURSE_CHECKOUT_PAYMENT_PROCESSING,
            "message": checkout_service.PAYMENT_PROCESSING_DETAIL,
        }
        assert len(world["fake"].created) == 1

        replay = await _t5_completion_event(
            async_client,
            world,
            event_type="checkout.session.completed",
            event_id=unpaid_event,
            payment_status="unpaid",
        )
        assert replay.status_code == 200, replay.text
        assert await _t5_course_state(world) == ("pending", 0, 0)

        paid = await _t5_completion_event(
            async_client,
            world,
            event_type="checkout.session.async_payment_succeeded",
            event_id=paid_event,
        )
        assert paid.status_code == 200, paid.text
        assert await _t5_course_state(world) == ("paid", 1, 1)
        order = await repositories.get_order(world["order_id"])
        assert order["stripe_payment_intent"] == world["payment_intent"]
        assert await _payment_event_completed(paid_event)

        for event_type, event_id, fields in (
            ("checkout.session.async_payment_succeeded", paid_event, {}),
            ("checkout.session.completed", unpaid_event, {"payment_status": "unpaid"}),
        ):
            replayed = await _t5_completion_event(
                async_client, world, event_type=event_type, event_id=event_id, **fields
            )
            assert replayed.status_code == 200, replayed.text
            assert await _t5_course_state(world) == ("paid", 1, 1)

        await _t5_delete_enrollment(world)
        assert await _t5_course_state(world) == ("paid", 1, 0)
        stale = await _t5_completion_event(
            async_client,
            world,
            event_type="checkout.session.completed",
            event_id=unpaid_event,
            payment_status="unpaid",
        )
        assert stale.status_code == 200, stale.text
        assert await _t5_course_state(world) == ("paid", 1, 0)
        repaired = await _t5_completion_event(
            async_client,
            world,
            event_type="checkout.session.async_payment_succeeded",
            event_id=paid_event,
        )
        assert repaired.status_code == 200, repaired.text
        assert await _t5_course_state(world) == ("paid", 1, 1)
        assert await _t5_pending_log_count(world["order_id"]) == 1
    finally:
        await _t5_cleanup(world)


@pytest.mark.parametrize(
    ("event_type", "session_fields", "expected_status", "detail"),
    [
        ("checkout.session.completed", {"status": _T5_ABSENT}, 400, "Checkout-session saknar status"),
        ("checkout.session.completed", {"status": " "}, 400, "Checkout-session saknar status"),
        ("checkout.session.completed", {"status": "open"}, 400, "Checkout-sessionen är inte slutförd"),
        ("checkout.session.completed", {"status": "expired"}, 400, "Checkout-sessionen är inte slutförd"),
        ("checkout.session.completed", {"payment_status": _T5_ABSENT}, 400, "Checkout-session saknar betalstatus"),
        ("checkout.session.completed", {"payment_status": ""}, 400, "Checkout-session saknar betalstatus"),
        ("checkout.session.completed", {"payment_status": "no_payment_required"}, 400, "Checkout-sessionens betalstatus är ogiltig"),
        ("checkout.session.completed", {"payment_status": "unpaid"}, 200, None),
        ("checkout.session.async_payment_succeeded", {"payment_status": "unpaid"}, 200, None),
        ("checkout.session.async_payment_succeeded", {"status": "open"}, 400, "Checkout-sessionen är inte slutförd"),
    ],
    ids=[
        "status-missing",
        "status-blank",
        "status-open",
        "status-expired",
        "payment_status-missing",
        "payment_status-blank",
        "no_payment_required-on-positive-amount",
        "unpaid-completed",
        "unpaid-async-succeeded",
        "open-async-succeeded",
    ],
)
async def test_t5_course_completion_without_paid_proof_never_settles(
    async_client, monkeypatch, event_type, session_fields, expected_status, detail
):
    world = await _t5_course_world(async_client, monkeypatch, "t5-proof")
    try:
        event_id = f"evt_t5_proof_{uuid.uuid4().hex}"
        response = await _t5_completion_event(
            async_client, world, event_type=event_type, event_id=event_id, **session_fields
        )
        assert response.status_code == expected_status, response.text
        assert await _t5_course_state(world) == ("pending", 0, 0)
        if expected_status == 200:
            assert await _payment_event_completed(event_id)
            assert await _t5_pending_log_count(world["order_id"]) == 1
        else:
            assert response.json()["detail"] == detail
            assert not await _payment_event_completed(event_id)
            assert await _t5_pending_log_count(world["order_id"]) == 0
    finally:
        await _t5_cleanup(world)


async def test_t5_concurrent_paid_events_settle_the_course_order_once(
    async_client, monkeypatch
):
    """REGRESSION GUARD (DRIFT_T5): `checkout.session.completed` and
    `checkout.session.async_payment_succeeded`, both paid, arrive at once
    under distinct event ids. The order row lock serializes them: exactly one
    paid payment and one enrollment result, and both deliveries are
    acknowledged and completed."""
    import asyncio

    world = await _t5_course_world(async_client, monkeypatch, "t5-race")
    try:
        completed_event = f"evt_t5_race_a_{uuid.uuid4().hex}"
        succeeded_event = f"evt_t5_race_b_{uuid.uuid4().hex}"
        meeting_point = asyncio.Barrier(2)
        real_resolve = stripe_webhooks._resolve_checkout_order

        async def resolve_then_meet(session, event_type, *, conn=None):
            order = await real_resolve(session, event_type, conn=conn)
            await asyncio.wait_for(meeting_point.wait(), timeout=10)
            return order

        monkeypatch.setattr(stripe_webhooks, "_resolve_checkout_order", resolve_then_meet)
        responses = await asyncio.gather(
            _t5_completion_event(
                async_client,
                world,
                event_type="checkout.session.completed",
                event_id=completed_event,
            ),
            _t5_completion_event(
                async_client,
                world,
                event_type="checkout.session.async_payment_succeeded",
                event_id=succeeded_event,
            ),
        )
        assert [r.status_code for r in responses] == [200, 200], [r.text for r in responses]
        assert await _t5_course_state(world) == ("paid", 1, 1)
        assert await _payment_event_completed(completed_event)
        assert await _payment_event_completed(succeeded_event)
    finally:
        await _t5_cleanup(world)


async def test_t5_course_fulfillment_assert_refuses_an_unpaid_session(monkeypatch):
    """REGRESSION GUARD (DRIFT_T5): the already-paid and replay reconciliation
    (`_assert_course_checkout_fulfillment_completed`) repairs a missing
    enrollment, which is an access grant. It must see a paid session before
    it reads anything; an unpaid session is refused before any repository
    call, even when the order row says paid."""
    order_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4())
    order = {
        "id": order_id,
        "user_id": user_id,
        "course_id": str(uuid.uuid4()),
        "order_type": "one_off",
        "amount_cents": 1500,
        "currency": "sek",
        "status": "paid",
        "stripe_checkout_id": "cs_t5_assert",
        "metadata": {"price_id": "price_t5_assert"},
    }
    session = {
        "id": "cs_t5_assert",
        "status": "complete",
        "payment_status": "unpaid",
        "metadata": {
            "order_id": order_id,
            "checkout_type": "course",
            "user_id": user_id,
            "price_id": "price_t5_assert",
        },
        "payment_intent": "pi_t5_assert",
        "amount_total": 1500,
        "currency": "sek",
    }

    async def fail_payment_read(*args, **kwargs):
        raise AssertionError("no repository read before the paid gate")

    async def fail_enrollment(*args, **kwargs):
        raise AssertionError("no enrollment repair without paid proof")

    monkeypatch.setattr(
        stripe_webhooks.payments_repo, "get_payment_for_order_by_reference", fail_payment_read
    )
    monkeypatch.setattr(
        stripe_webhooks.stripe_webhook_course_service,
        "assert_purchase_enrollment_exists",
        fail_enrollment,
    )

    with pytest.raises(RuntimeError, match="Checkout session is not paid"):
        await stripe_webhooks._assert_course_checkout_fulfillment_completed(
            order=order, session=session, repair_missing_enrollment=True
        )


@pytest.mark.parametrize("kind", ["course", "bundle"])
async def test_refund_before_provider_session_is_bound_retries_only_matching_checkout(
    monkeypatch, kind
):
    """A signed early refund must be retried; an unrelated refund is not an app event."""
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, Mock
    from app.services import one_off_refund_service as ordinary
    from app.services import education_package_refund_service as refunds
    from app.services import education_stripe_client

    order_id, user_id, bundle_id = map(str, (uuid.uuid4(), uuid.uuid4(), uuid.uuid4()))
    order = dict(
        id=order_id,
        user_id=user_id,
        order_type="one_off" if kind == "course" else "bundle",
        bundle_id=bundle_id,
        stripe_customer_id="cus_early",
        stripe_checkout_id=None,
        amount_cents=1500,
        currency="sek",
    )
    metadata = dict(order_id=order_id, checkout_type=kind)
    metadata.update(
        {"user_id": user_id} if kind == "course" else {"bundle_id": bundle_id}
    )
    session = dict(
        id="cs_test_due",
        object="checkout.session",
        mode="payment",
        livemode=False,
        payment_intent="pi_early",
        metadata=metadata,
        client_reference_id=order_id,
        customer="cus_early",
        amount_total=1500,
        currency="sek",
    )
    charge = dict(
        id="ch_early", payment_intent="pi_early", customer="cus_early", livemode=False
    )
    monkeypatch.setattr(
        refunds.orders, "get_order_by_payment_intent", AsyncMock(return_value=None)
    )
    monkeypatch.setattr(
        ordinary, "find_from_paid_payment", AsyncMock(return_value=None)
    )
    candidates = AsyncMock(return_value=[order])
    monkeypatch.setattr(ordinary, "_pending_orders", candidates)
    lookup = Mock(return_value=[session])
    monkeypatch.setattr(
        education_stripe_client,
        "EducationStripeClient",
        lambda _: SimpleNamespace(
            environment="test", checkouts_for_payment_intent=lookup
        ),
    )
    with pytest.raises(RuntimeError, match="before one-off Checkout settlement"):
        await refunds.prefetch("charge.refunded", charge, object())
    session["client_reference_id"] = str(uuid.uuid4())
    assert await refunds.prefetch("charge.refunded", charge, object()) is None
    candidates.return_value = []
    assert await refunds.prefetch("charge.refunded", charge, object()) is None
    assert lookup.call_count==2
