from datetime import datetime, timedelta, timezone

import pytest

from app import repositories
from app.config import settings

from .utils import register_user

pytestmark = pytest.mark.anyio("asyncio")


def _set_stripe_test_env(monkeypatch, *, secret: str = "sk_test_value") -> None:
    monkeypatch.delenv("STRIPE_SECRET_KEY", raising=False)
    monkeypatch.delenv("STRIPE_TEST_SECRET_KEY", raising=False)
    monkeypatch.delenv("STRIPE_LIVE_SECRET_KEY", raising=False)
    monkeypatch.setenv("STRIPE_SECRET_KEY", secret)
    monkeypatch.setenv("STRIPE_TEST_SECRET_KEY", secret)
    settings.stripe_secret_key = secret
    settings.stripe_test_secret_key = secret


async def test_cancel_subscription_requires_membership(async_client, monkeypatch):
    _set_stripe_test_env(monkeypatch)
    headers, user_id, _ = await register_user(async_client)

    resp = await async_client.post(
        "/api/billing/cancel-subscription-intent",
        headers=headers,
        json={"subscription_id": "sub_missing"},
    )
    assert resp.status_code == 404
    payload = resp.json()
    assert "ingen aktiv prenumeration" in payload["detail"].lower()


async def test_cancel_subscription_submits_intent_without_mutating_membership(async_client, monkeypatch):
    _set_stripe_test_env(monkeypatch)
    headers, user_id, _ = await register_user(async_client)

    await repositories.upsert_membership_record(
        str(user_id),
        status="active",
        source="purchase",
    )
    await repositories.create_order(
        user_id=str(user_id),
        course_id=None,
        amount_cents=1000,
        currency="sek",
        metadata={"checkout_type": "membership", "source": "purchase"},
        order_type="subscription",
        stripe_subscription_id="sub_test",
        stripe_customer_id="cus_test",
    )

    captured_payload: dict[str, object] = {}

    def fake_retrieve(sub_id, *, api_key):
        assert api_key == "sk_test_value"
        assert sub_id == "sub_test"
        return {
            "id": sub_id,
            "status": "active",
            "cancel_at_period_end": False,
            "current_period_end": 1735689600,
        }

    def fake_modify(sub_id, **kwargs):
        captured_payload.update({"sub_id": sub_id, "kwargs": kwargs})
        return {
            "id": sub_id,
            "status": "canceled",
            "cancel_at_period_end": True,
            "current_period_end": 1735689600,
        }

    monkeypatch.setattr('app.stripe_client_facade.Subscription.retrieve', fake_retrieve)
    monkeypatch.setattr('app.stripe_client_facade.Subscription.modify', fake_modify)

    resp = await async_client.post(
        "/api/billing/cancel-subscription-intent",
        headers=headers,
        json={"subscription_id": "sub_test"},
    )
    assert resp.status_code == 202, resp.text
    payload = resp.json()
    assert payload["ok"] is True
    assert payload["cancel_at_period_end"] is True
    assert captured_payload["sub_id"] == "sub_test"
    assert captured_payload["kwargs"]["cancel_at_period_end"] is True

    membership = await repositories.get_membership(str(user_id))
    assert membership is not None
    assert membership["status"] == "active"


async def test_cancel_subscription_local_canceled_noops_without_stripe_modify(async_client, monkeypatch):
    _set_stripe_test_env(monkeypatch)
    headers, user_id, _ = await register_user(async_client)
    expires_at = datetime.now(timezone.utc) + timedelta(days=20)

    await repositories.upsert_membership_record(
        str(user_id),
        status="canceled",
        source="purchase",
        expires_at=expires_at,
        provider="stripe",
        provider_subscription_id="sub_test",
    )

    stripe_called = False

    def fail_stripe_call(*args, **kwargs):
        nonlocal stripe_called
        stripe_called = True
        raise AssertionError("already canceled membership must not call Stripe")

    monkeypatch.setattr('app.stripe_client_facade.Subscription.retrieve', fail_stripe_call)
    monkeypatch.setattr('app.stripe_client_facade.Subscription.modify', fail_stripe_call)

    resp = await async_client.post(
        "/api/billing/cancel-subscription-intent",
        headers=headers,
        json={"subscription_id": "sub_test"},
    )
    assert resp.status_code == 202, resp.text
    payload = resp.json()
    assert payload["ok"] is True
    assert payload["no_op"] is True
    assert payload["no_op_reason"] == "local_membership_already_canceled"
    assert payload["cancel_at_period_end"] is True
    assert stripe_called is False

    membership = await repositories.get_membership(str(user_id))
    assert membership is not None
    assert membership["status"] == "canceled"


async def test_cancel_subscription_provider_cancel_at_period_end_noops(async_client, monkeypatch):
    _set_stripe_test_env(monkeypatch)
    headers, user_id, _ = await register_user(async_client)

    await repositories.upsert_membership_record(
        str(user_id),
        status="active",
        source="purchase",
    )
    await repositories.create_order(
        user_id=str(user_id),
        course_id=None,
        amount_cents=1000,
        currency="sek",
        metadata={"checkout_type": "membership", "source": "purchase"},
        order_type="subscription",
        stripe_subscription_id="sub_test",
        stripe_customer_id="cus_test",
    )

    def fake_retrieve(sub_id, *, api_key):
        assert api_key == "sk_test_value"
        return {
            "id": sub_id,
            "status": "active",
            "cancel_at_period_end": True,
            "current_period_end": 1735689600,
        }

    modify_called = False

    def fake_modify(*args, **kwargs):
        nonlocal modify_called
        modify_called = True
        raise AssertionError("cancel_at_period_end subscription must not be modified again")

    monkeypatch.setattr('app.stripe_client_facade.Subscription.retrieve', fake_retrieve)
    monkeypatch.setattr('app.stripe_client_facade.Subscription.modify', fake_modify)

    resp = await async_client.post(
        "/api/billing/cancel-subscription-intent",
        headers=headers,
        json={"subscription_id": "sub_test"},
    )
    assert resp.status_code == 202, resp.text
    payload = resp.json()
    assert payload["ok"] is True
    assert payload["no_op"] is True
    assert payload["no_op_reason"] == "stripe_subscription_already_canceling"
    assert payload["cancel_at_period_end"] is True
    assert modify_called is False

    membership = await repositories.get_membership(str(user_id))
    assert membership is not None
    assert membership["status"] == "active"


async def test_cancel_subscription_provider_canceled_noops(async_client, monkeypatch):
    _set_stripe_test_env(monkeypatch)
    headers, user_id, _ = await register_user(async_client)

    await repositories.upsert_membership_record(
        str(user_id),
        status="active",
        source="purchase",
    )
    await repositories.create_order(
        user_id=str(user_id),
        course_id=None,
        amount_cents=1000,
        currency="sek",
        metadata={"checkout_type": "membership", "source": "purchase"},
        order_type="subscription",
        stripe_subscription_id="sub_test",
        stripe_customer_id="cus_test",
    )

    def fake_retrieve(sub_id, *, api_key):
        assert api_key == "sk_test_value"
        return {
            "id": sub_id,
            "status": "canceled",
            "cancel_at_period_end": False,
            "current_period_end": 1735689600,
        }

    modify_called = False

    def fake_modify(*args, **kwargs):
        nonlocal modify_called
        modify_called = True
        raise AssertionError("canceled subscription must not be modified again")

    monkeypatch.setattr('app.stripe_client_facade.Subscription.retrieve', fake_retrieve)
    monkeypatch.setattr('app.stripe_client_facade.Subscription.modify', fake_modify)

    resp = await async_client.post(
        "/api/billing/cancel-subscription-intent",
        headers=headers,
        json={"subscription_id": "sub_test"},
    )
    assert resp.status_code == 202, resp.text
    payload = resp.json()
    assert payload["ok"] is True
    assert payload["no_op"] is True
    assert payload["no_op_reason"] == "stripe_subscription_already_canceled"
    assert payload["cancel_at_period_end"] is True
    assert modify_called is False

    membership = await repositories.get_membership(str(user_id))
    assert membership is not None
    assert membership["status"] == "active"


async def test_cancel_subscription_rejects_mismatched_subscription_id(async_client, monkeypatch):
    _set_stripe_test_env(monkeypatch)
    headers, user_id, _ = await register_user(async_client)

    await repositories.upsert_membership_record(
        str(user_id),
        status="active",
        source="purchase",
    )
    await repositories.create_order(
        user_id=str(user_id),
        course_id=None,
        amount_cents=1000,
        currency="sek",
        metadata={"checkout_type": "membership", "source": "purchase"},
        order_type="subscription",
        stripe_subscription_id="sub_real",
        stripe_customer_id="cus_test",
    )

    stripe_called = False

    def fake_modify(sub_id, **kwargs):
        nonlocal stripe_called
        stripe_called = True
        return {"id": sub_id}

    monkeypatch.setattr('app.stripe_client_facade.Subscription.modify', fake_modify)

    resp = await async_client.post(
        "/api/billing/cancel-subscription-intent",
        headers=headers,
        json={"subscription_id": "sub_other_user"},
    )
    assert resp.status_code == 403, resp.text
    assert "matchar inte ditt konto" in resp.json()["detail"].lower()
    assert stripe_called is False
