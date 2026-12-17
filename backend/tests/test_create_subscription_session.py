from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app import repositories
from app.config import settings
from app.repositories import orders as orders_repo
from app.services import checkout_service, course_bundles_service, subscription_service

from .utils import register_user


pytestmark = pytest.mark.anyio("asyncio")


@pytest.mark.parametrize("free_membership", [True, False])
async def test_create_subscription_session(async_client, monkeypatch, free_membership):
    from backend.tests.test_gm7_checkout_commercial_semantics import (
        _gm7_complete_price,
        _gm7_complete_session,
    )

    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_value")
    monkeypatch.setenv("STRIPE_TEST_SECRET_KEY", "sk_test_value")
    monkeypatch.delenv("STRIPE_LIVE_SECRET_KEY", raising=False)
    settings.stripe_secret_key = "sk_test_value"
    settings.stripe_test_secret_key = "sk_test_value"
    settings.stripe_test_membership_product_id = "prod_test"
    settings.stripe_test_membership_price_monthly = "price_month_test"
    settings.stripe_test_membership_price_id_yearly = "price_year_test"
    monkeypatch.setattr(settings, "frontend_base_url", "http://localhost:3000")

    headers, user_id, _ = await register_user(async_client)
    if free_membership:
        await repositories.upsert_membership_record(
            str(user_id), status="active", source="free", expires_at=None,
        )
    fake_customer_id = f"cus_{str(user_id).replace('-', '')}"
    fake_session_id = f"cs_test_{str(user_id).replace('-', '')}"
    fake_client_secret = f"{fake_session_id}_secret"

    def fake_customer_create(**kwargs):
        return {"id": fake_customer_id}

    captured_session: dict[str, object] = {}
    captured_attempt: dict[str, object] = {}

    original_snapshot = (
        subscription_service.checkout_attempts_repo.get_ordinary_purchase_snapshot
    )
    original_create = subscription_service.checkout_attempts_repo.create_attempt
    original_attach = subscription_service.checkout_attempts_repo.attach_order
    original_open = subscription_service.checkout_attempts_repo.mark_attempt_open

    async def fake_get_snapshot(user_id, **kwargs):
        captured_attempt["active_query"] = {"user_id": str(user_id), **kwargs}
        return await original_snapshot(user_id, **kwargs)

    async def fake_create_attempt(**kwargs):
        captured_attempt["create"] = kwargs
        return await original_create(**kwargs)

    async def fake_attach_order(**kwargs):
        captured_attempt["attach_order"] = kwargs
        return await original_attach(**kwargs)

    async def fake_mark_attempt_open(**kwargs):
        captured_attempt["open"] = kwargs
        return await original_open(**kwargs)

    def fake_session_create(**kwargs):
        captured_session.update(kwargs)
        response = _gm7_complete_session(kwargs)
        response.update(id=fake_session_id, client_secret=fake_client_secret)
        response["line_items"]["data"][0]["price"]["id"] = kwargs["metadata"]["price_id"]
        return response

    def fake_price_retrieve(price_id, *, api_key):
        assert api_key == "sk_test_value"
        return {
            **_gm7_complete_price(),
            "id": price_id,
            "product": settings.stripe_test_membership_product_id,
        }

    monkeypatch.setattr('app.stripe_client_facade.Customer.create', fake_customer_create)
    monkeypatch.setattr('app.stripe_client_facade.checkout.Session.create', fake_session_create)
    monkeypatch.setattr('app.stripe_client_facade.Price.retrieve', fake_price_retrieve)
    monkeypatch.setattr(
        subscription_service.checkout_attempts_repo,
        "get_ordinary_purchase_snapshot",
        fake_get_snapshot,
    )
    monkeypatch.setattr(
        subscription_service.checkout_attempts_repo,
        "create_attempt",
        fake_create_attempt,
    )
    monkeypatch.setattr(
        subscription_service.checkout_attempts_repo,
        "attach_order",
        fake_attach_order,
    )
    monkeypatch.setattr(
        subscription_service.checkout_attempts_repo,
        "mark_attempt_open",
        fake_mark_attempt_open,
    )

    resp = await async_client.post(
        "/api/billing/create-subscription",
        headers=headers,
        json={"interval": "month"},
    )
    assert resp.status_code == 201, resp.text
    order_id = str(captured_attempt["attach_order"]["order_id"])
    payload = resp.json()
    assert set(payload) == {"client_secret", "session_id", "order_id"}
    assert payload["client_secret"] == fake_client_secret
    assert payload["session_id"] == fake_session_id
    assert payload["order_id"] == order_id
    assert captured_session.get("mode") == "subscription"
    assert captured_session.get("customer") == fake_customer_id
    assert captured_session.get("ui_mode") == "embedded"
    assert "success_url" not in captured_session
    assert "cancel_url" not in captured_session
    assert captured_session.get("return_url") == (
        "http://localhost:3000/#/checkout/return?session_id={CHECKOUT_SESSION_ID}"
    )
    assert captured_session.get("return_url") != (
        "http://localhost:3000/checkout/return?session_id={CHECKOUT_SESSION_ID}"
    )
    assert captured_session.get("line_items")[0]["price"] == "price_month_test"
    assert str(captured_session.get("idempotency_key")).startswith(
        "aveli:checkout_attempt:v1:test:"
    )
    assert captured_attempt["active_query"]["user_id"] == str(user_id)
    assert captured_attempt["create"]["email"]
    assert captured_attempt["create"]["provider_idempotency_key_hash"]
    assert order_id
    assert captured_attempt["open"]["stripe_checkout_id"] == fake_session_id
    assert captured_session.get("metadata")["checkout_type"] == "membership"
    assert captured_session.get("metadata")["source"] == "purchase"
    assert captured_session.get("metadata")["order_id"] == order_id
    assert captured_session.get("metadata")["checkout_attempt_id"]
    assert captured_session.get("payment_method_collection") == "always"
    subscription_data = captured_session.get("subscription_data")
    confirmation = captured_attempt["open"]["metadata"]["gm7_creation_confirmation"]
    assert confirmation["defaults_resolved"] is True
    attempt = await subscription_service.checkout_attempts_repo.get_attempt_by_id(
        captured_attempt["create"]["attempt_id"],
    )
    assert "trial_period_days" not in subscription_data
    assert "trial_settings" not in subscription_data
    assert confirmation["terms"]["trial"]["kind"] == "none"
    assert attempt["state"] == "open"

    membership = await repositories.get_membership(str(user_id))
    if free_membership:
        assert membership["status"] == "active" and membership["source"] == "free"
    else:
        assert membership is None

    order = await repositories.get_order(order_id)
    assert order is not None
    assert order["status"] == "pending"
    assert order["order_type"] == "subscription"
    assert order["course_id"] is None
    assert order["bundle_id"] is None
    assert order["stripe_customer_id"] == fake_customer_id


def test_membership_hash_return_url_is_isolated_from_course_and_bundle_paths():
    assert (
        subscription_service.RETURN_PATH
        == "#/checkout/return?session_id={CHECKOUT_SESSION_ID}"
    )
    assert (
        checkout_service.RETURN_PATH
        == "checkout/return?session_id={CHECKOUT_SESSION_ID}"
    )
    assert (
        course_bundles_service.RETURN_PATH
        == "checkout/return?session_id={CHECKOUT_SESSION_ID}"
    )
    assert (
        checkout_service.RETURN_DEEP_LINK
        == "aveliapp://checkout/return?session_id={CHECKOUT_SESSION_ID}"
    )
    assert (
        course_bundles_service.RETURN_DEEP_LINK
        == "aveliapp://checkout/return?session_id={CHECKOUT_SESSION_ID}"
    )


async def test_create_order_validation_stops_before_sql(monkeypatch):
    def fail_connection():
        raise AssertionError("validation should stop before SQL")

    monkeypatch.setattr(orders_repo.pool, "connection", fail_connection)

    with pytest.raises(ValueError, match="subscription orders cannot target"):
        await orders_repo.create_order(
            user_id=uuid4(),
            course_id=uuid4(),
            bundle_id=None,
            amount_cents=9900,
            currency="sek",
            order_type="subscription",
        )


async def test_create_subscription_validation_error_returns_400(
    async_client,
    monkeypatch,
):
    headers, _, _ = await register_user(async_client)

    async def fail_checkout(user, interval):
        raise ValueError("subscription orders cannot target course or bundle")

    monkeypatch.setattr(
        subscription_service,
        "create_subscription_checkout",
        fail_checkout,
    )

    resp = await async_client.post(
        "/api/billing/create-subscription",
        headers=headers,
        json={"interval": "month"},
    )

    assert resp.status_code == 400, resp.text
    assert resp.json()["detail"] == "subscription orders cannot target course or bundle"


async def test_mark_order_paid_returns_v2_order_shape(async_client):
    _, user_id, _ = await register_user(async_client)
    fake_customer_id = f"cus_paid_{str(user_id).replace('-', '')}"
    order = await repositories.create_order(
        user_id=str(user_id),
        course_id=None,
        bundle_id=None,
        amount_cents=9900,
        currency="sek",
        metadata={"checkout_type": "membership", "source": "purchase"},
        order_type="subscription",
        stripe_customer_id=fake_customer_id,
        stripe_subscription_id=None,
    )

    updated = await repositories.mark_order_paid(
        order["id"],
        payment_intent="pi_paid_test",
        checkout_id="cs_paid_test",
        subscription_id="sub_paid_test",
        customer_id=fake_customer_id,
    )

    assert updated is not None
    assert "service_id" not in updated
    assert updated["status"] == "paid"
    assert updated["order_type"] == "subscription"
    assert updated["course_id"] is None
    assert updated["bundle_id"] is None
    assert updated["stripe_customer_id"] == fake_customer_id


async def test_reactivation_cannot_create_second_subscription_while_previous_is_open(
    async_client,
    monkeypatch,
):
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_value")
    monkeypatch.setenv("STRIPE_TEST_SECRET_KEY", "sk_test_value")
    monkeypatch.delenv("STRIPE_LIVE_SECRET_KEY", raising=False)
    settings.stripe_secret_key = "sk_test_value"
    settings.stripe_test_secret_key = "sk_test_value"
    settings.stripe_test_membership_product_id = "prod_test"
    settings.stripe_test_membership_price_monthly = "price_month_test"
    monkeypatch.setattr(settings, "frontend_base_url", "http://localhost:3000")

    headers, user_id, _ = await register_user(async_client)
    original_access_ends_at = datetime.now(timezone.utc) + timedelta(days=12)
    reactivation_access_ends_at = original_access_ends_at + timedelta(days=30)
    await repositories.upsert_membership_record(
        str(user_id),
        status="canceled",
        effective_at=original_access_ends_at - timedelta(days=18),
        expires_at=original_access_ends_at,
        canceled_at=original_access_ends_at - timedelta(days=1),
        ended_at=None,
        source="purchase",
        provider="stripe",
        provider_customer_id="cus_existing",
        provider_subscription_id="sub_previous",
    )

    captured_session: dict[str, object] = {}
    session_calls = 0

    def fake_session_create(**kwargs):
        nonlocal session_calls
        session_calls += 1
        if session_calls > 1:
            raise AssertionError("retry must not create another reactivation session")
        captured_session.update(kwargs)
        return {
            "id": "cs_reactivate",
            "client_secret": "cs_reactivate_secret",
            "subscription": "sub_reactivated",
        }

    def fake_price_retrieve(price_id, *, api_key):
        assert api_key == "sk_test_value"
        return {
            "id": price_id,
            "unit_amount": 13000,
            "currency": "sek",
            "product": settings.stripe_test_membership_product_id,
            "livemode": False,
        }

    def fake_subscription_retrieve(subscription_id, *, api_key):
        assert api_key == "sk_test_value"
        assert subscription_id == "sub_previous"
        return {
            "id": subscription_id,
            "customer": "cus_existing",
            "cancel_at_period_end": True,
            "current_period_end": int(original_access_ends_at.timestamp()),
        }

    monkeypatch.setattr('app.stripe_client_facade.checkout.Session.create', fake_session_create)
    monkeypatch.setattr('app.stripe_client_facade.Price.retrieve', fake_price_retrieve)
    monkeypatch.setattr('app.stripe_client_facade.Subscription.retrieve', fake_subscription_retrieve)

    resp = await async_client.post(
        "/api/billing/reactivate-membership",
        headers=headers,
    )

    assert resp.status_code == 409, resp.text
    assert "Ett andra abonnemang" in resp.json()["detail"]
    retry_resp = await async_client.post("/api/billing/reactivate-membership", headers=headers)
    assert retry_resp.status_code == 409
    assert session_calls == 0 and captured_session == {}
    membership = await repositories.get_membership(str(user_id))
    assert membership["status"] == "canceled"
    assert membership["provider_subscription_id"] == "sub_previous"
    assert membership["expires_at"] == original_access_ends_at


async def test_pending_cancel_membership_reactivation_checkout_is_stripe_verified(
    async_client,
    monkeypatch,
):
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_value")
    monkeypatch.setenv("STRIPE_TEST_SECRET_KEY", "sk_test_value")
    monkeypatch.delenv("STRIPE_LIVE_SECRET_KEY", raising=False)
    settings.stripe_secret_key = "sk_test_value"
    settings.stripe_test_secret_key = "sk_test_value"
    settings.stripe_test_membership_product_id = "prod_test"
    settings.stripe_test_membership_price_monthly = "price_month_test"
    monkeypatch.setattr(settings, "frontend_base_url", "http://localhost:3000")

    headers, user_id, _ = await register_user(async_client)
    current_access_ends_at = datetime.now(timezone.utc) + timedelta(days=12)
    await repositories.upsert_membership_record(
        str(user_id),
        status="active",
        effective_at=current_access_ends_at - timedelta(days=18),
        expires_at=current_access_ends_at,
        canceled_at=None,
        ended_at=None,
        source="purchase",
        provider="stripe",
        provider_customer_id="cus_existing",
        provider_subscription_id="sub_pending_cancel",
    )

    captured_session: dict[str, object] = {}

    def fake_session_create(**kwargs):
        captured_session.update(kwargs)
        return {
            "id": "cs_reactivate_pending",
            "client_secret": "cs_reactivate_pending_secret",
            "subscription": "sub_reactivated",
        }

    def fake_price_retrieve(price_id, *, api_key):
        assert api_key == "sk_test_value"
        return {
            "id": price_id,
            "unit_amount": 13000,
            "currency": "sek",
            "product": settings.stripe_test_membership_product_id,
            "livemode": False,
        }

    def fake_subscription_retrieve(subscription_id, *, api_key):
        assert api_key == "sk_test_value"
        assert subscription_id == "sub_pending_cancel"
        return {
            "id": subscription_id,
            "customer": "cus_existing",
            "cancel_at_period_end": True,
            "current_period_end": int(current_access_ends_at.timestamp()),
        }

    monkeypatch.setattr('app.stripe_client_facade.checkout.Session.create', fake_session_create)
    monkeypatch.setattr('app.stripe_client_facade.Price.retrieve', fake_price_retrieve)
    monkeypatch.setattr('app.stripe_client_facade.Subscription.retrieve', fake_subscription_retrieve)

    resp = await async_client.post(
        "/api/billing/reactivate-membership",
        headers=headers,
    )

    assert resp.status_code == 409, resp.text
    assert "Ett andra abonnemang" in resp.json()["detail"]
    assert captured_session == {}

    membership = await repositories.get_membership(str(user_id))
    assert membership is not None
    assert membership["status"] == "active"
    assert membership["provider_subscription_id"] == "sub_pending_cancel"


async def test_reactivation_checkout_rejects_expired_membership_before_stripe(
    async_client,
    monkeypatch,
):
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_value")
    monkeypatch.setenv("STRIPE_TEST_SECRET_KEY", "sk_test_value")
    monkeypatch.delenv("STRIPE_LIVE_SECRET_KEY", raising=False)
    settings.stripe_secret_key = "sk_test_value"
    settings.stripe_test_secret_key = "sk_test_value"
    settings.stripe_test_membership_product_id = "prod_test"
    settings.stripe_test_membership_price_monthly = "price_month_test"

    headers, user_id, _ = await register_user(async_client)
    await repositories.upsert_membership_record(
        str(user_id),
        status="canceled",
        effective_at=datetime.now(timezone.utc) - timedelta(days=40),
        expires_at=datetime.now(timezone.utc) - timedelta(days=1),
        canceled_at=datetime.now(timezone.utc) - timedelta(days=10),
        ended_at=None,
        source="purchase",
        provider="stripe",
        provider_customer_id="cus_existing",
        provider_subscription_id="sub_previous",
    )

    def fake_session_create(**kwargs):
        raise AssertionError("expired memberships must start a new purchase")

    def fake_price_retrieve(price_id, *, api_key):
        assert api_key == "sk_test_value"
        return {
            "id": price_id,
            "unit_amount": 13000,
            "currency": "sek",
            "product": settings.stripe_test_membership_product_id,
            "livemode": False,
        }

    monkeypatch.setattr('app.stripe_client_facade.checkout.Session.create', fake_session_create)
    monkeypatch.setattr('app.stripe_client_facade.Price.retrieve', fake_price_retrieve)

    resp = await async_client.post(
        "/api/billing/reactivate-membership",
        headers=headers,
    )

    assert resp.status_code == 409, resp.text


class TestOrdinaryMembershipExpansionContract:
    """DB-free billing-router/service contract, not an auth or DB integration test.

    The class-local fixture overrides only conftest's eager database pool for
    these tests. Repository ports use the established in-memory GM7 harness;
    the real router, beta admission, checkout service and commercial parser run.
    The existing integration tests outside this class retain their DB fixtures.
    """

    expansions = [
        "line_items", "customer",
        "line_items.data.discounts", "line_items.data.taxes",
    ]

    @pytest.fixture(scope="class", autouse=True)
    @classmethod
    def _database_pool_session(cls):
        import socket

        import psycopg

        from app import db

        attempts = []

        def forbidden(*args, **kwargs):
            attempts.append("real_io_attempt")
            raise AssertionError("Expansion contract attempted real database or network I/O")

        # libpq can bypass Python sockets, so guard both database entrypoints
        # and sockets. Do not replace socket construction: asyncio uses a local
        # socketpair internally, which is not a provider/database connection.
        with pytest.MonkeyPatch.context() as isolation:
            for name in ("open", "connection", "getconn"):
                isolation.setattr(db.pool, name, forbidden)
            isolation.setattr(psycopg, "connect", forbidden)
            isolation.setattr(psycopg.Connection, "connect", forbidden)
            isolation.setattr(psycopg.AsyncConnection, "connect", forbidden)
            isolation.setattr(socket.socket, "connect", forbidden)
            isolation.setattr(socket.socket, "connect_ex", forbidden)
            isolation.setattr(socket, "create_connection", forbidden)
            try:
                yield
            finally:
                assert attempts == [], "A caught exception concealed real database/network I/O"

    def _install(self, monkeypatch, *, account="new", response_change=None):
        from backend.tests.test_gm7_checkout_commercial_semantics import _CheckoutHarness

        harness = _CheckoutHarness(monkeypatch)
        harness.user.update(role="learner", onboarding_state="incomplete")
        if account == "free":
            harness.elect_free()
        elif account == "paid":
            harness.membership = {
                "status": "active", "source": "purchase", "expires_at": None,
                "provider": "stripe", "provider_subscription_id": "sub_existing",
            }
        monkeypatch.setattr(
            subscription_service.membership_tier_elections_repo,
            "read_election", AsyncMock(return_value="paid"),
        )
        monkeypatch.setattr(
            subscription_service.membership_support_repo,
            "get_checkout_subject_identity",
            AsyncMock(return_value={
                "user_id": harness.user["id"], "email": harness.user["email"],
                "role": "learner", "onboarding_state": "incomplete",
                "deletion_state": "active", "auth_user_present": True,
                "auth_user_email": harness.user["email"],
            }),
        )
        complete_session = harness.create_session

        def expansion_aware_session(**params):
            response = complete_session(**params)
            line = response["line_items"]["data"][0]
            for field in ("discounts", "taxes"):
                if f"line_items.data.{field}" not in params["expand"]:
                    line.pop(field, None)
            if response_change is not None:
                response_change(response)
            harness.provider_responses[-1] = deepcopy(response)
            return response

        monkeypatch.setattr(
            subscription_service.stripe.checkout.Session, "create", expansion_aware_session,
        )
        return harness

    @staticmethod
    def _client(harness):
        from fastapi import FastAPI
        from httpx import ASGITransport, AsyncClient

        from app.auth import get_current_user
        from app.routes import billing

        app = FastAPI()
        app.include_router(billing.router)
        app.dependency_overrides[get_current_user] = lambda: dict(harness.user)
        return AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver")

    @staticmethod
    async def _start(client, harness, interval):
        before = deepcopy((harness.attempts, harness.orders, harness.mutations))
        state = await client.get(
            "/api/billing/onboarding-checkout-state", params={"interval": interval},
        )
        assert state.status_code == 200, state.text
        assert state.json() == {"action": "none", "reason": "no_checkout_attempt"}
        assert (harness.attempts, harness.orders, harness.mutations) == before
        assert harness.provider_requests == []
        return await client.post(
            "/api/billing/create-subscription", json={"interval": interval},
        )

    @staticmethod
    def _evidence(harness):
        assert len(harness.attempts) == len(harness.orders) == len(harness.provider_requests) == 1
        attempt = next(iter(harness.attempts.values()))
        order = next(iter(harness.orders.values()))
        return attempt, order, attempt["metadata"]["gm7_creation_confirmation"]

    def _assert_unknown(self, response, harness):
        from app.services import checkout_commercial_semantics as semantics

        attempt, order, confirmation = self._evidence(harness)
        assert response.status_code == 409, response.text
        assert set(response.json()) == {"detail"}
        assert attempt["state"] == "operator_review"
        assert attempt["operator_review_reason"] == "commercial_profile_unknown"
        assert order["status"] == "pending"
        assert confirmation["defaults_resolved"] is False
        assert confirmation["terms"] is None
        assert semantics.interpret_creation(attempt, order) is None
        interval = harness.provider_requests[0]["metadata"]["interval"]
        comparison = semantics.compare_checkout(
            requested=semantics.ordinary_requested_terms(
                interval=interval, price_id=f"price_gm7_{interval}", provider_mode="test",
            ), attempt=attempt, order=order,
        )
        assert comparison.result == semantics.Compatibility.UNKNOWN
        assert comparison.reason == "commercial_profile_unknown"
        return attempt, order, confirmation

    def _assert_launch(self, response, harness, interval, membership_before):
        from app.services import checkout_commercial_semantics as semantics

        if response.status_code == 409:
            self._assert_unknown(response, harness)
        attempt, order, confirmation = self._evidence(harness)
        request = harness.provider_requests[0]
        evidence = {
            "http_status": response.status_code, "response": response.json(),
            "expand": request["expand"], "session_create_calls": len(harness.provider_requests),
            "attempt_state": attempt["state"], "order_state": order["status"],
            "reason": attempt.get("operator_review_reason"),
            "defaults_resolved": confirmation["defaults_resolved"],
        }
        assert response.status_code == 201, evidence
        assert request["expand"] == self.expansions
        assert request["stripe_version"] == "2025-08-27.basil"
        assert request["line_items"] == [{"price": f"price_gm7_{interval}", "quantity": 1}]
        assert request["metadata"]["interval"] == interval
        assert request["metadata"]["price_id"] == f"price_gm7_{interval}"
        assert request["mode"] == "subscription" and request["ui_mode"] == "embedded"
        assert request["payment_method_collection"] == "always"
        assert "trial_period_days" not in request["subscription_data"]
        assert "trial_settings" not in request["subscription_data"]
        assert attempt["state"] == "open" and order["status"] == "pending"
        assert confirmation["defaults_resolved"] is True
        assert confirmation["provenance"] == "provider_creation_response"
        assert confirmation["terms"]["trial"]["kind"] == "none"
        assert confirmation["observed"]["line_items"]["data"][0]["discounts"] == []
        assert confirmation["observed"]["line_items"]["data"][0]["taxes"] == []
        assert response.json() == {
            "client_secret": harness.provider_responses[0]["client_secret"],
            "session_id": attempt["stripe_checkout_id"], "order_id": order["id"],
        }
        assert semantics.compare_checkout(
            requested=semantics.ordinary_requested_terms(
                interval=interval, price_id=f"price_gm7_{interval}", provider_mode="test",
            ), attempt=attempt, order=order,
        ).result == semantics.Compatibility.COMPATIBLE
        # The harness raises immediately if checkout tries to settle payment or
        # grant membership; the existing membership also remains byte-identical.
        assert harness.membership == membership_before
        return attempt, order

    @pytest.mark.parametrize("account", ["new", "free"])
    @pytest.mark.parametrize("interval", ["month", "year"])
    async def test_expanded_evidence_admits_real_get_post(
        self, monkeypatch, record_property, account, interval,
    ):
        harness = self._install(monkeypatch, account=account)
        membership_before = deepcopy(harness.membership)
        async with self._client(harness) as client:
            response = await self._start(client, harness, interval)
            self._assert_launch(response, harness, interval, membership_before)

            recovery = await client.get(
                "/api/billing/onboarding-checkout-state", params={"interval": interval},
            )
            assert recovery.status_code == 200
            assert recovery.json()["action"] == "resume_checkout"
            assert recovery.json()["launch"] == response.json()
            retry = await client.post(
                "/api/billing/create-subscription", json={"interval": interval},
            )
            assert retry.status_code == 201 and retry.json() == response.json()
            attempt, order, confirmation = self._evidence(harness)
            assert harness.membership == membership_before
            record_property("checkout_evidence", json.dumps({
                "account": account, "interval": interval, "get_status": 200,
                "post_status": response.status_code, "launch": response.json(),
                "stripe_request": harness.provider_requests[0],
                "session_create_calls": len(harness.provider_requests),
                "attempt_state": attempt["state"], "order_state": order["status"],
                "defaults_resolved": confirmation["defaults_resolved"],
                "commercial_terms": confirmation["terms"],
                "recovery": recovery.json(), "retry_status": retry.status_code,
                "membership_unchanged": harness.membership == membership_before,
            }, sort_keys=True))

    @pytest.mark.parametrize("interval", ["month", "year"])
    @pytest.mark.parametrize("defect", [
        "missing_discounts", "missing_taxes", "malformed_discounts", "malformed_taxes",
        "discount", "tax",
    ])
    async def test_missing_or_disallowed_evidence_remains_protected(self, monkeypatch, interval, defect):
        def change(response):
            line = response["line_items"]["data"][0]
            field = "discounts" if "discount" in defect else "taxes"
            if defect.startswith("missing_"):
                line.pop(field, None)
            elif defect.startswith("malformed_"):
                line[field] = {"invalid": "not a list"}
            else:
                adjustment = (
                    {"amount": 100, "discount": {
                        "id": "di_synthetic", "object": "discount",
                        "coupon": {"id": "coupon_synthetic", "object": "coupon", "amount_off": 100},
                    }} if defect == "discount" else
                    {"amount": 100, "rate": {
                        "id": "txr_synthetic", "object": "tax_rate", "inclusive": False,
                    }}
                )
                line[field] = [adjustment]
                line[f"amount_{defect}"] = 100
                response["total_details"][f"amount_{defect}"] = 100
                line["amount_total"] += -100 if defect == "discount" else 100
                response["amount_total"] = line["amount_total"]

        harness = self._install(monkeypatch, response_change=change)
        async with self._client(harness) as client:
            response = await self._start(client, harness, interval)
            self._assert_unknown(response, harness)
            assert harness.provider_requests[0]["expand"] == self.expansions
            recovery = await client.get(
                "/api/billing/onboarding-checkout-state", params={"interval": interval},
            )
            assert recovery.status_code == 200
            assert recovery.json()["action"] == "contact_support"
            assert recovery.json()["reason"] == "operator_review"
            assert "launch" not in recovery.json()
            retry = await client.post(
                "/api/billing/create-subscription", json={"interval": interval},
            )
            assert retry.status_code == 409
            self._evidence(harness)
            assert harness.membership is None

    @pytest.mark.parametrize("interval", ["month", "year"])
    async def test_interval_switch_never_creates_second_payable_session(self, monkeypatch, interval):
        harness = self._install(monkeypatch)
        other = "year" if interval == "month" else "month"
        async with self._client(harness) as client:
            response = await self._start(client, harness, interval)
            self._assert_launch(response, harness, interval, None)
            switched = await client.post(
                "/api/billing/create-subscription", json={"interval": other},
            )
            assert switched.status_code == 409, switched.text
            assert "client_secret" not in switched.json()
            attempt, order, confirmation = self._evidence(harness)
            assert attempt["state"] == "operator_review"
            assert attempt["operator_review_reason"] == "commercial_terms_incompatible"
            assert attempt["metadata"]["gm7_replacement"]["phase"] == "provider_operation_not_admitted"
            assert order["status"] == "pending"
            assert confirmation["defaults_resolved"] is True
            assert harness.provider_requests[0]["metadata"]["interval"] == interval
            recovery = await client.get(
                "/api/billing/onboarding-checkout-state", params={"interval": other},
            )
            assert recovery.status_code == 200
            assert recovery.json() == {"action": "contact_support", "reason": "operator_review"}

    @pytest.mark.parametrize("interval", ["month", "year"])
    async def test_active_paid_member_still_cannot_start_checkout(self, monkeypatch, interval):
        harness = self._install(monkeypatch, account="paid")
        membership_before = deepcopy(harness.membership)
        async with self._client(harness) as client:
            state = await client.get(
                "/api/billing/onboarding-checkout-state", params={"interval": interval},
            )
            assert state.status_code == 200
            assert state.json()["reason"] == "active_membership"
            response = await client.post(
                "/api/billing/create-subscription", json={"interval": interval},
            )
            assert response.status_code == 409
        assert harness.provider_requests == []
        assert harness.attempts == harness.orders == {}
        assert harness.membership == membership_before

    @pytest.mark.parametrize("legacy", [True, False])
    @pytest.mark.parametrize("trial_days", [0, 30])
    def test_exact_profiles_accept_only_complete_independent_evidence(
        self, monkeypatch, legacy, trial_days,
    ):
        from app.services import checkout_commercial_semantics as semantics
        from backend.tests.test_gm7_checkout_commercial_semantics import (
            _gm7_basil_fixture, _verified_checkout_rows,
        )

        request, response = _gm7_basil_fixture(monkeypatch, trial_days=trial_days)
        request["accepted_parameters"]["expand"] = (
            ["line_items", "customer"] if legacy else list(self.expansions)
        )
        before = deepcopy((request, response))
        confirmation = subscription_service._gm7_creation_confirmation(request, response)
        assert confirmation["defaults_resolved"] is True
        assert confirmation["terms"]["trial"]["kind"] == ("duration" if trial_days else "none")
        assert semantics.basil_creation_profile(request, response) is not None
        assert (request, response) == before
        binding = request["binding"]
        attempt, order = _verified_checkout_rows(
            user_id=binding["subject_id"], attempt_id=binding["attempt_id"],
            order_id=binding["order_id"], customer_id=binding["customer_id"],
            session_id=response["id"], trial_days=trial_days,
        )
        attempt["metadata"].update(
            gm7_creation_request=deepcopy(request),
            gm7_creation_confirmation=deepcopy(confirmation),
        )
        attempt["provider_idempotency_key_hash"] = binding["idempotency_key_hash"]
        persisted_before = deepcopy((attempt, order))
        assert semantics.interpret_creation(attempt, order) is not None
        comparison = semantics.compare_checkout(
            requested=semantics.ordinary_requested_terms(
                interval="month", price_id="price_gm7_month", provider_mode="test",
            ), attempt=attempt, order=order,
        )
        # Historic trial evidence stays interpretable; it must not become
        # compatible with a new immediate-payment/no-trial purchase.
        expected = semantics.Compatibility.INCOMPATIBLE if trial_days else semantics.Compatibility.COMPATIBLE
        assert comparison.result == expected
        assert (attempt, order) == persisted_before
        for field in ("discounts", "taxes"):
            incomplete = deepcopy(response)
            del incomplete["line_items"]["data"][0][field]
            assert semantics.basil_creation_profile(request, incomplete) is None
            incomplete_attempt = deepcopy(attempt)
            incomplete_attempt["metadata"]["gm7_creation_confirmation"] = (
                subscription_service._gm7_creation_confirmation(request, incomplete)
            )
            assert semantics.interpret_creation(incomplete_attempt, order) is None

    @pytest.mark.parametrize("expansions", [
        ["line_items", "customer", "line_items.data.discounts"],
        ["line_items", "customer", "line_items.data.taxes"],
        ["line_items", "customer", "line_items.data.discounts", "line_items.data.taxes", "subscription"],
        ["line_items", "customer", "customer"],
    ])
    def test_arbitrary_request_expansions_remain_unknown(self, monkeypatch, expansions):
        from app.services import checkout_commercial_semantics as semantics
        from backend.tests.test_gm7_checkout_commercial_semantics import _gm7_basil_fixture

        request, response = _gm7_basil_fixture(monkeypatch)
        request["accepted_parameters"]["expand"] = expansions
        assert semantics.basil_creation_profile(request, response) is None
        assert subscription_service._gm7_creation_confirmation(
            request, response,
        )["defaults_resolved"] is False


async def test_reactivation_checkout_rejects_active_renewing_membership(
    async_client,
    monkeypatch,
):
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_value")
    monkeypatch.setenv("STRIPE_TEST_SECRET_KEY", "sk_test_value")
    monkeypatch.delenv("STRIPE_LIVE_SECRET_KEY", raising=False)
    settings.stripe_secret_key = "sk_test_value"
    settings.stripe_test_secret_key = "sk_test_value"
    settings.stripe_test_membership_product_id = "prod_test"
    settings.stripe_test_membership_price_monthly = "price_month_test"

    headers, user_id, _ = await register_user(async_client)
    access_ends_at = datetime.now(timezone.utc) + timedelta(days=12)
    await repositories.upsert_membership_record(
        str(user_id),
        status="active",
        effective_at=access_ends_at - timedelta(days=18),
        expires_at=access_ends_at,
        canceled_at=None,
        ended_at=None,
        source="purchase",
        provider="stripe",
        provider_customer_id="cus_existing",
        provider_subscription_id="sub_renewing",
    )

    def fake_session_create(**kwargs):
        raise AssertionError("renewing memberships must not reactivate")

    def fake_price_retrieve(price_id, *, api_key):
        assert api_key == "sk_test_value"
        return {
            "id": price_id,
            "unit_amount": 13000,
            "currency": "sek",
            "product": settings.stripe_test_membership_product_id,
            "livemode": False,
        }

    def fake_subscription_retrieve(subscription_id, *, api_key):
        assert api_key == "sk_test_value"
        assert subscription_id == "sub_renewing"
        return {
            "id": subscription_id,
            "customer": "cus_existing",
            "cancel_at_period_end": False,
            "current_period_end": int(access_ends_at.timestamp()),
        }

    monkeypatch.setattr('app.stripe_client_facade.checkout.Session.create', fake_session_create)
    monkeypatch.setattr('app.stripe_client_facade.Price.retrieve', fake_price_retrieve)
    monkeypatch.setattr('app.stripe_client_facade.Subscription.retrieve', fake_subscription_retrieve)

    resp = await async_client.post(
        "/api/billing/reactivate-membership",
        headers=headers,
    )

    assert resp.status_code == 409, resp.text
