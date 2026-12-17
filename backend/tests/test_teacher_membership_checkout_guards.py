from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from app.services import subscription_service


pytestmark = pytest.mark.anyio("asyncio")


@pytest.mark.parametrize("source", ["invitation", "teacher_manual_grant"])
async def test_open_checkout_is_not_returned_after_a_grant(monkeypatch, source):
    membership = {
        "membership_id": "member_granted",
        "status": "active",
        "source": source,
        "expires_at": datetime.now(timezone.utc) + timedelta(days=365),
    }
    monkeypatch.setattr(subscription_service.memberships_repo, "get_membership", AsyncMock(return_value=membership))
    review = AsyncMock()
    monkeypatch.setattr(subscription_service.checkout_attempts_repo, "mark_attempt_operator_review", review)
    provider = AsyncMock(side_effect=AssertionError("provider must not be called"))
    monkeypatch.setattr(subscription_service.stripe_mode, "resolve_stripe_context", provider)
    with pytest.raises(subscription_service.SubscriptionError, match="utan att betala"):
        await subscription_service._handle_active_onboarding_checkout_attempt(
            {
                "id": "attempt_open",
                "email": "member@example.test",
                "state": "open",
                "order_id": "order_open",
                "stripe_checkout_id": "cs_open",
                "expires_at": 4102444800,
                "metadata": {"stripe_client_secret": "synthetic-unused-launch-data"},
            },
            expected_email="member@example.test",
            expected_user_id="member_granted",
        )
    review.assert_awaited_once()
    assert review.call_args.kwargs["reason"] == "active_granted_membership_before_checkout_resume"
    provider.assert_not_called()


async def test_late_checkout_conflict_is_not_presented_as_applied(monkeypatch):
    applied, review = AsyncMock(), AsyncMock()
    monkeypatch.setattr(subscription_service, "_mark_checkout_attempt_paid_applied", applied)
    monkeypatch.setattr(subscription_service.checkout_attempts_repo, "mark_attempt_operator_review", review)
    await subscription_service._finish_membership_checkout_attempt(
        attempt={"id": "attempt_open"},
        payload={"id": "cs_paid"},
        settlement={"membership_requires_review": True, "payment_recorded": True, "membership_activated": False},
    )
    applied.assert_not_called()
    review.assert_awaited_once()


async def test_late_subscription_update_preserves_the_grant(monkeypatch):
    existing = {
        "membership_id": "member_granted",
        "status": "active",
        "source": "teacher_manual_grant",
        "expires_at": datetime.now(timezone.utc) + timedelta(days=365),
    }
    write, log = AsyncMock(), AsyncMock()
    monkeypatch.setattr(subscription_service.memberships_repo, "get_membership", AsyncMock(return_value=existing))
    monkeypatch.setattr(subscription_service.memberships_repo, "upsert_membership_record", write)
    monkeypatch.setattr(subscription_service.membership_support_repo, "insert_billing_log", log)
    member, applied = await subscription_service._write_payment_membership_state(
        "member_granted",
        status="active",
        effective_at=datetime.now(timezone.utc),
        expires_at=datetime.now(timezone.utc) + timedelta(days=400),
        canceled_at=None,
        ended_at=None,
        provider="stripe",
        provider_subscription_id="sub_late",
    )
    assert member == existing
    assert applied is False
    write.assert_not_called()
    assert log.call_args.kwargs["step"] == "membership_provider_transition_refused"


async def test_database_refusal_is_not_reported_as_new_paid_entitlement(monkeypatch):
    # Simulate a recovery committing between the service's read and SQL update.
    original = {"source": "purchase", "status": "expired", "provider_subscription_id": "sub_retired"}
    recovered = {"source": "teacher_manual_grant", "status": "active", "provider_subscription_id": None}
    monkeypatch.setattr(subscription_service.memberships_repo, "get_membership", AsyncMock(return_value=original))
    monkeypatch.setattr(
        subscription_service.memberships_repo, "upsert_membership_record", AsyncMock(return_value=recovered)
    )
    member, applied = await subscription_service._write_payment_membership_state(
        "member_granted",
        status="active",
        effective_at=None,
        expires_at=None,
        canceled_at=None,
        ended_at=None,
        provider="stripe",
        provider_subscription_id="sub_retired",
    )
    assert member == recovered
    assert applied is False


@pytest.mark.parametrize(
    "diagnostic",
    [
        "checkout_active_granted_membership",
        "unrelated_database_refusal",
    ],
)
async def test_reactivation_order_refusal_never_creates_a_stripe_session(monkeypatch, diagnostic):
    class DatabaseRefusal(subscription_service.database_errors.RaiseException):
        @property
        def diag(self):
            return SimpleNamespace(message_primary=diagnostic)

    failure = DatabaseRefusal("synthetic database refusal")
    context = SimpleNamespace(secret_key=None, mode=SimpleNamespace(value="test"))
    price_config = SimpleNamespace(price_id="price_synthetic", product_id="prod_synthetic")
    monkeypatch.setattr(subscription_service, "_reconcile_billing_inventory_before_start", AsyncMock())
    monkeypatch.setattr(subscription_service, "_gm7_read_ended_settled_subscription", AsyncMock(return_value="sub_synthetic"))
    monkeypatch.setattr(subscription_service.stripe_mode, "resolve_stripe_context", Mock(return_value=context))
    monkeypatch.setattr(subscription_service.stripe_mode, "resolve_membership_price", Mock(return_value=price_config))
    monkeypatch.setattr(
        subscription_service.stripe_mode,
        "ensure_price_accessible",
        AsyncMock(
            return_value={
                "unit_amount": 13000,
                "currency": "sek",
                "product": "prod_synthetic",
            }
        ),
    )
    monkeypatch.setattr(
        subscription_service,
        "_resolve_reactivation_eligible_membership",
        AsyncMock(
            return_value={
                "expires_at": datetime.now(timezone.utc) + timedelta(days=10),
                "provider_customer_id": "cus_synthetic",
                "provider_subscription_id": "sub_synthetic",
            }
        ),
    )
    order_start = AsyncMock(side_effect=failure)
    monkeypatch.setattr(
        subscription_service.orders_repo, "get_or_create_pending_membership_reactivation_order", order_start
    )
    session_create = Mock(side_effect=AssertionError("Stripe session creation must not run"))
    monkeypatch.setattr(subscription_service.stripe.checkout.Session, "create", session_create)

    if diagnostic == "checkout_active_granted_membership":
        with pytest.raises(subscription_service.SubscriptionError, match="utan att betala") as error:
            await subscription_service.create_membership_reactivation_checkout({"id": "synthetic_user"})
        assert error.value.status_code == 409
    else:
        with pytest.raises(DatabaseRefusal) as error:
            await subscription_service.create_membership_reactivation_checkout({"id": "synthetic_user"})
        assert error.value is failure
    order_start.assert_awaited_once()
    session_create.assert_not_called()
