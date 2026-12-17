
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest

from app.services import subscription_service

pytestmark = pytest.mark.anyio("asyncio")


@pytest.mark.parametrize("event", ["updated", "deleted"])
@pytest.mark.parametrize("free", [False, True])
@pytest.mark.parametrize("order_status", ["pending", "paid"])
@pytest.mark.parametrize("payment_status", [None, "processing", "failed", "unknown", "paid"])
@pytest.mark.parametrize("amount", [0, 9900])
async def test_ordinary_lifecycle_requires_paid_ledger(
    monkeypatch, event, free, order_status, payment_status, amount,
):
    order = {**ORDER, "status": order_status, "stripe_subscription_id": "sub_ordinary"}
    membership = {"source": "free", "status": "active"} if free else None
    monkeypatch.setattr(subscription_service, "_sync_membership_order_references", AsyncMock(return_value=order))
    monkeypatch.setattr(
        subscription_service, "_ignore_stale_membership_subscription_event", AsyncMock(return_value=False)
    )
    monkeypatch.setattr(subscription_service.memberships_repo, "get_membership", AsyncMock(return_value=membership))
    payment = None if payment_status is None else {"order_id": order["id"], "status": payment_status, "amount": amount}
    monkeypatch.setattr(
        subscription_service.payments_repo, "get_latest_payment_for_order", AsyncMock(return_value=payment)
    )
    monkeypatch.setattr(subscription_service.membership_support_repo, "insert_billing_log", AsyncMock())
    writer = AsyncMock()
    monkeypatch.setattr(subscription_service, "_gm7_apply_membership_state", writer)
    payload = {
        "id": "sub_ordinary",
        "status": "active" if event == "updated" else "canceled",
        "cancel_at_period_end": True,
        "current_period_start": int(datetime.now(timezone.utc).timestamp()),
        "current_period_end": int((datetime.now(timezone.utc) + timedelta(days=20)).timestamp()),
        "metadata": {"checkout_type": "membership", "source": "purchase", "runtime_channel": "ordinary_self_signup"},
    }
    handler = getattr(subscription_service, "_handle_subscription_" + event)
    if payment_status == "paid" and order_status == "paid":
        await handler(payload)
        writer.assert_awaited_once()
    else:
        with pytest.raises(subscription_service.SubscriptionError, match="väntar på bokförd betalning"):
            await handler(payload)
        writer.assert_not_awaited()
        # The same delivery is retryable after canonical settlement; no fake payment is written.
        settled_order = {**order, "status": "paid"}
        monkeypatch.setattr(
            subscription_service, "_sync_membership_order_references", AsyncMock(return_value=settled_order)
        )
        monkeypatch.setattr(
            subscription_service.payments_repo,
            "get_latest_payment_for_order",
            AsyncMock(return_value={"order_id": order["id"], "status": "paid", "amount_cents": amount}),
        )
        await handler(payload)
        writer.assert_awaited_once()


ORDER = {
    "id": "order_hk11",
    "user_id": "user_hk11",
    "amount_cents": 9900,
    "currency": "sek",
    "status": "pending",
    "order_type": "subscription",
    "course_id": None,
    "bundle_id": None,
}


def _assert_membership_write_follows_payment(calls: list[str]) -> None:
    """Verify the order of writes independently of reads."""
    assert "record_payment" in calls, f'payment was never recorded: {calls}'
    assert "membership_write" in calls, f'membership was never activated: {calls}'
    assert calls.index("membership_write") > calls.index("record_payment"), (
        f'membership was written before payment was recorded. Order: {calls}'
    )


class _FakeTransaction:
    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _FakeConnection:
    def transaction(self):
        return _FakeTransaction()


class _FakeConnectionContext:
    def __init__(self) -> None:
        self.conn = _FakeConnection()

    async def __aenter__(self):
        return self.conn

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _FakePool:
    def connection(self):
        return _FakeConnectionContext()


async def _run_settlement(monkeypatch, *, write_membership_early: bool = False):
    """Run checkout settlement and report the order of calls."""
    calls: list[str] = []

    async def fake_get_order(order_id):
        return ORDER

    async def fake_get_order_for_update(order_id, **kwargs):
        return ORDER

    async def fake_set_checkout_reference(**kwargs):
        return {**ORDER, "stripe_subscription_id": kwargs.get("subscription_id")}

    async def fake_upsert_membership_record(user_id, **kwargs):
        calls.append("membership_write")
        return {"membership_id": "membership_hk11", "user_id": user_id, **kwargs}

    async def fake_mark_order_paid(order_id, **kwargs):
        if write_membership_early:
            await fake_upsert_membership_record(ORDER["user_id"], status="active")
        return {**ORDER, "status": "paid"}

    async def fake_get_payment_for_order_by_reference(order_id, reference, **kwargs):
        return None

    async def fake_record_payment(**kwargs):
        calls.append("record_payment")

    async def fake_get_membership(user_id, **kwargs):
        calls.append("membership_lookup")
        return None

    async def fake_insert_billing_log(**kwargs):
        return None

    async def fake_get_checkout_attempt(checkout_id):
        return None

    async def fake_sync_onboarding_state(user_id):
        return None

    async def fake_create_notification(*args, **kwargs):
        return None

    async def fake_queue_welcome(**kwargs):
        assert kwargs["variant"] == "member"
        assert "record_payment" in calls and "membership_write" in calls
        calls.append("welcome_queued")

    for target, name, value in (
        (subscription_service.orders_repo, "get_order", fake_get_order),
        (subscription_service.orders_repo, "get_order_for_update", fake_get_order_for_update),
        (subscription_service.orders_repo, "set_order_checkout_reference", fake_set_checkout_reference),
        (subscription_service.payments_repo, "mark_order_paid", fake_mark_order_paid),
        (
            subscription_service.payments_repo,
            "get_payment_for_order_by_reference",
            fake_get_payment_for_order_by_reference,
        ),
        (subscription_service.payments_repo, "record_payment", fake_record_payment),
        (subscription_service.memberships_repo, "get_membership", fake_get_membership),
        (subscription_service.memberships_repo, "upsert_membership_record", fake_upsert_membership_record),
        (subscription_service.membership_support_repo, "insert_billing_log", fake_insert_billing_log),
        (subscription_service, "sync_onboarding_state", fake_sync_onboarding_state),
        (subscription_service.notification_service, "create_notification", fake_create_notification),
        (subscription_service.welcome_email_service, "queue_welcome_email", fake_queue_welcome),
        (subscription_service, "pool", _FakePool()),
    ):
        monkeypatch.setattr(target, name, value)

    await subscription_service.process_event(
        {
            "type": "checkout.session.completed",
            "data": {
                "object": {
                    "id": "cs_hk11",
                    "mode": "subscription",
                    "created": 1_700_000_000,
                    "subscription": "sub_hk11",
                    "customer": "cus_hk11",
                    "amount_total": 9900,
                    "currency": "sek",
                    "metadata": {
                        "checkout_type": "membership",
                        "order_id": ORDER["id"],
                        "user_id": ORDER["user_id"],
                    },
                }
            },
        }
    )
    return calls


async def test_medlemsskrivningen_ligger_efter_betalningsbokforingen(
    monkeypatch,
) -> None:
    """Check the invariant against the current implementation."""
    calls = await _run_settlement(monkeypatch)

    _assert_membership_write_follows_payment(calls)

    # Exclude reads from write ordering, including the membership check.
    assert calls.count("membership_lookup") >= 1
    assert calls.index("membership_lookup") < calls.index("record_payment"), (
        'the membership guard must read the row before recording payment'
    )


async def test_provet_falsifierar_en_forflyttad_medlemsskrivning(
    monkeypatch,
) -> None:
    """Inject an out-of-order write to prove the check detects it."""
    calls = await _run_settlement(monkeypatch, write_membership_early=True)

    assert calls.index("membership_write") < calls.index("record_payment"), (
        'test setup failed to inject the invalid write'
    )
    with pytest.raises(AssertionError, match="skrevs före betalningen"):
        _assert_membership_write_follows_payment(calls)
