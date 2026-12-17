from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient

from app import stripe_mode
from app.main import app
from app.routes import entry_state
from app.services import subscription_service

pytestmark = pytest.mark.anyio("asyncio")

USER_ID = "user_cancel_runtime"
SUBSCRIPTION_ID = "sub_cancel_runtime"
CUSTOMER_ID = "cus_cancel_runtime"
PERIOD_END_TS = 1735689600


@pytest.fixture(scope="session", autouse=True)
def _database_pool_session():
    """All repository calls in these runtime unit tests are replaced locally."""
    yield


@pytest.fixture(autouse=True)
def _test_session_scope():
    yield "cancel-subscription-runtime-unit"


@pytest.fixture(autouse=True)
def _stripe_context(monkeypatch):
    monkeypatch.setattr(subscription_service.billing_registry,'record_confirmed_cancel',AsyncMock())
    monkeypatch.setattr(
        subscription_service.stripe_mode,
        "resolve_stripe_context",
        lambda: stripe_mode.StripeContext(
            secret_key="sk_test_runtime",
            secret_source="unit_test",
            mode=stripe_mode.StripeMode.test,
        ),
    )


def _membership(**overrides: Any) -> dict[str, Any]:
    return {
        "membership_id": "membership_cancel_runtime",
        "user_id": USER_ID,
        "status": "active",
        "source": "purchase",
        "expires_at": None,
        "canceled_at": None,
        "provider": "stripe",
        "provider_customer_id": CUSTOMER_ID,
        "provider_subscription_id": SUBSCRIPTION_ID,
        **overrides,
    }


def _subscription_order(**overrides: Any) -> dict[str, Any]:
    return {
        "id": "order_cancel_runtime",
        "user_id": USER_ID,
        "order_type": "subscription",
        "status": "paid",
        "stripe_subscription_id": SUBSCRIPTION_ID,
        "stripe_customer_id": CUSTOMER_ID,
        **overrides,
    }


def _stripe_subscription(**overrides: Any) -> dict[str, Any]:
    return {
        "id": SUBSCRIPTION_ID,
        "status": "active",
        "cancel_at_period_end": False,
        "current_period_end": PERIOD_END_TS,
        **overrides,
    }


def _patch_cancel_membership_runtime(
    monkeypatch,
    *,
    membership: dict[str, Any],
    orders: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    logs: list[dict[str, Any]] = []

    async def fake_get_membership(user_id: str):
        assert user_id == USER_ID
        return membership

    async def fake_list_user_orders(user_id: str, *, limit: int = 200):
        assert user_id == USER_ID
        assert limit == 200
        return orders or [_subscription_order()]

    async def fake_insert_billing_log(**kwargs):
        logs.append(kwargs)

    monkeypatch.setattr(
        subscription_service.memberships_repo,
        "get_membership",
        fake_get_membership,
    )
    monkeypatch.setattr(
        subscription_service.orders_repo,
        "list_user_orders",
        fake_list_user_orders,
    )
    monkeypatch.setattr(
        subscription_service.membership_support_repo,
        "insert_billing_log",
        fake_insert_billing_log,
    )
    return logs


@pytest.mark.parametrize(
    ("local_membership", "provider_subscription"),
    [
        (
            _membership(
                status="active",
                expires_at=datetime.now(timezone.utc) + timedelta(days=14),
            ),
            _stripe_subscription(status="trialing"),
        ),
        (
            _membership(status="past_due"),
            _stripe_subscription(status="past_due"),
        ),
    ],
)
async def test_stripe_trial_and_past_due_memberships_can_cancel_before_billing(
    monkeypatch,
    local_membership,
    provider_subscription,
) -> None:
    _patch_cancel_membership_runtime(monkeypatch, membership=local_membership)
    modify_calls: list[tuple[str, dict[str, Any]]] = []

    def fake_retrieve(subscription_id: str, *, api_key: str):
        assert api_key == "sk_test_runtime"
        assert subscription_id == SUBSCRIPTION_ID
        return provider_subscription

    def fake_modify(subscription_id: str, **kwargs):
        modify_calls.append((subscription_id, kwargs))
        return _stripe_subscription(cancel_at_period_end=True)

    monkeypatch.setattr('app.stripe_client_facade.Subscription.retrieve', fake_retrieve)
    monkeypatch.setattr('app.stripe_client_facade.Subscription.modify', fake_modify)

    result = await subscription_service.cancel_subscription_intent(
        {"id": USER_ID},
        subscription_id=SUBSCRIPTION_ID,
    )

    assert result["ok"] is True
    assert result["provider"] == "stripe"
    assert result["cancel_at_period_end"] is True
    assert result["provider_mutation_performed"] is True
    assert result["current_period_end"] == datetime.fromtimestamp(
        PERIOD_END_TS,
        tz=timezone.utc,
    ).isoformat()
    assert (
        result["message"]
        == "Avslutningen är mottagen. Du behåller åtkomsten till periodens slut och debiteras inte igen."
    )
    assert "webhook" not in result["message"].lower()
    assert "provider" not in result["message"].lower()
    assert modify_calls == [
        (SUBSCRIPTION_ID, {"api_key": "sk_test_runtime", "cancel_at_period_end": True}),
    ]


async def test_local_canceled_stripe_membership_noops_without_stripe_call(
    monkeypatch,
) -> None:
    _patch_cancel_membership_runtime(
        monkeypatch,
        membership=_membership(
            status="canceled",
            expires_at=datetime.now(timezone.utc) - timedelta(days=1),
            canceled_at=datetime.now(timezone.utc) - timedelta(days=2),
        ),
    )
    stripe_calls: list[str] = []

    def fail_stripe_call(*args, **kwargs):
        stripe_calls.append("called")
        raise AssertionError("local canceled no-op must not call Stripe")

    monkeypatch.setattr('app.stripe_client_facade.Subscription.retrieve', fail_stripe_call)
    monkeypatch.setattr('app.stripe_client_facade.Subscription.modify', fail_stripe_call)

    result = await subscription_service.cancel_subscription_intent(
        {"id": USER_ID},
        subscription_id=SUBSCRIPTION_ID,
    )

    assert result["ok"] is True
    assert result["no_op"] is True
    assert result["no_op_reason"] == "local_membership_already_canceled"
    assert result["cancel_at_period_end"] is True
    assert result["provider_mutation_performed"] is False
    assert stripe_calls == []


async def test_provider_cancel_at_period_end_noops_without_duplicate_modify(
    monkeypatch,
) -> None:
    _patch_cancel_membership_runtime(monkeypatch, membership=_membership())
    modify_calls: list[str] = []

    def fake_retrieve(subscription_id: str, *, api_key: str):
        assert api_key == "sk_test_runtime"
        assert subscription_id == SUBSCRIPTION_ID
        return _stripe_subscription(cancel_at_period_end=True)

    def fake_modify(*args, **kwargs):
        modify_calls.append("called")
        raise AssertionError("already canceling subscription must not be modified")

    monkeypatch.setattr('app.stripe_client_facade.Subscription.retrieve', fake_retrieve)
    monkeypatch.setattr('app.stripe_client_facade.Subscription.modify', fake_modify)

    result = await subscription_service.cancel_subscription_intent(
        {"id": USER_ID},
        subscription_id=SUBSCRIPTION_ID,
    )

    assert result["ok"] is True
    assert result["no_op"] is True
    assert result["no_op_reason"] == "stripe_subscription_already_canceling"
    assert result["provider_mutation_performed"] is False
    assert modify_calls == []


async def test_pending_cancel_projection_verifies_stripe_cancel_at_period_end(
    monkeypatch,
) -> None:
    retrieve_calls: list[str] = []

    def fake_retrieve(subscription_id: str, *, api_key: str):
        assert api_key == "sk_test_runtime"
        retrieve_calls.append(subscription_id)
        return _stripe_subscription(cancel_at_period_end=True)

    monkeypatch.setattr('app.stripe_client_facade.Subscription.retrieve', fake_retrieve)

    result = await subscription_service.verify_stripe_subscription_cancel_at_period_end(
        SUBSCRIPTION_ID
    )

    assert retrieve_calls == [SUBSCRIPTION_ID]
    assert result == {
        "subscription_id": SUBSCRIPTION_ID,
        "cancel_at_period_end": True,
        "current_period_end": datetime.fromtimestamp(
            PERIOD_END_TS,
            tz=timezone.utc,
        ),
    }


async def test_pending_cancel_projection_does_not_claim_billing_block_without_stripe(
    monkeypatch,
) -> None:
    def fake_retrieve(subscription_id: str, *, api_key: str):
        assert api_key == "sk_test_runtime"
        assert subscription_id == SUBSCRIPTION_ID
        return _stripe_subscription(cancel_at_period_end=False)

    monkeypatch.setattr('app.stripe_client_facade.Subscription.retrieve', fake_retrieve)

    result = await subscription_service.verify_stripe_subscription_cancel_at_period_end(
        SUBSCRIPTION_ID
    )

    assert result is None


async def test_reactivation_eligibility_accepts_verified_pending_cancel(
    monkeypatch,
) -> None:
    now = datetime.now(timezone.utc)
    membership = _membership(
        status="active",
        expires_at=now + timedelta(days=12),
    )
    verify_calls: list[str] = []

    async def fake_get_membership(user_id: str):
        assert user_id == USER_ID
        return membership

    async def fake_verify(subscription_id: str):
        verify_calls.append(subscription_id)
        return {
            "subscription_id": subscription_id,
            "cancel_at_period_end": True,
            "customer_id": CUSTOMER_ID,
            "current_period_end": now + timedelta(days=12),
        }

    monkeypatch.setattr(
        subscription_service.memberships_repo,
        "get_membership",
        fake_get_membership,
    )
    monkeypatch.setattr(
        subscription_service,
        "verify_stripe_subscription_cancel_at_period_end",
        fake_verify,
    )

    result = await subscription_service._resolve_reactivation_eligible_membership(
        USER_ID,
        now=now,
    )

    assert result is membership
    assert verify_calls == [SUBSCRIPTION_ID]


async def test_reactivation_eligibility_rejects_active_renewing(
    monkeypatch,
) -> None:
    now = datetime.now(timezone.utc)

    async def fake_get_membership(user_id: str):
        assert user_id == USER_ID
        return _membership(
            status="active",
            expires_at=now + timedelta(days=12),
        )

    async def fake_verify(subscription_id: str):
        assert subscription_id == SUBSCRIPTION_ID
        return None

    monkeypatch.setattr(
        subscription_service.memberships_repo,
        "get_membership",
        fake_get_membership,
    )
    monkeypatch.setattr(
        subscription_service,
        "verify_stripe_subscription_cancel_at_period_end",
        fake_verify,
    )

    with pytest.raises(subscription_service.SubscriptionError) as exc:
        await subscription_service._resolve_reactivation_eligible_membership(
            USER_ID,
            now=now,
        )

    assert exc.value.status_code == 409


async def test_reactivation_eligibility_rejects_expired_before_stripe(
    monkeypatch,
) -> None:
    now = datetime.now(timezone.utc)

    async def fake_get_membership(user_id: str):
        assert user_id == USER_ID
        return _membership(
            status="active",
            expires_at=now - timedelta(seconds=1),
        )

    async def fail_verify(subscription_id: str):
        raise AssertionError("expired memberships must not call Stripe")

    monkeypatch.setattr(
        subscription_service.memberships_repo,
        "get_membership",
        fake_get_membership,
    )
    monkeypatch.setattr(
        subscription_service,
        "verify_stripe_subscription_cancel_at_period_end",
        fail_verify,
    )

    with pytest.raises(subscription_service.SubscriptionError) as exc:
        await subscription_service._resolve_reactivation_eligible_membership(
            USER_ID,
            now=now,
        )

    assert exc.value.status_code == 409


async def test_entry_state_reconciles_stripe_provider_from_subscription_order(
    monkeypatch,
) -> None:
    async def fake_get_membership(user_id: str):
        assert user_id == USER_ID
        return _membership(provider=None, provider_subscription_id=None)

    async def fake_list_user_orders(user_id: str, *, limit: int = 200):
        assert user_id == USER_ID
        assert limit == 200
        return [_subscription_order()]

    async def fake_latest_paid_membership_payment(
        user_id: str,
        *,
        provider_subscription_id: str | None = None,
    ):
        assert user_id == USER_ID
        assert provider_subscription_id == SUBSCRIPTION_ID
        return None

    async def fake_latest_cancel_subscription_intent(
        user_id: str,
        *,
        provider_subscription_id: str | None = None,
    ):
        assert user_id == USER_ID
        assert provider_subscription_id == SUBSCRIPTION_ID
        return None

    monkeypatch.setattr(
        entry_state.memberships_repo,
        "get_membership",
        fake_get_membership,
    )
    monkeypatch.setattr(
        entry_state.orders_repo,
        "list_user_orders",
        fake_list_user_orders,
    )
    monkeypatch.setattr(
        entry_state.payments_repo,
        "get_latest_paid_membership_payment",
        fake_latest_paid_membership_payment,
    )
    monkeypatch.setattr(
        entry_state.membership_support_repo,
        "get_latest_cancel_subscription_intent",
        fake_latest_cancel_subscription_intent,
    )

    result = await entry_state.build_entry_state(
        {"id": USER_ID, "onboarding_state": "completed", "role": "learner"}
    )

    assert result.membership is not None
    assert result.membership["provider"] == "stripe"
    assert result.membership["provider_subscription_id"] == SUBSCRIPTION_ID
    assert result.membership["provider_customer_id"] == CUSTOMER_ID


async def test_cancel_subscription_route_requires_normal_auth() -> None:
    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport,
        base_url="http://testserver",
    ) as client:
        response = await client.post(
            "/api/billing/cancel-subscription-intent",
            json={},
        )

    assert response.status_code == 401
