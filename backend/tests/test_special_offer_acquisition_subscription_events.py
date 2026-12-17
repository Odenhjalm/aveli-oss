from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.services import subscription_service

pytestmark = pytest.mark.anyio("asyncio")


async def test_special_offer_acquisition_recurring_invoice_updates_membership_only(
    monkeypatch,
) -> None:
    order = {
        "id": "00000000-0000-0000-0000-000000000101",
        "user_id": "00000000-0000-0000-0000-000000000202",
        "status": "paid",
        "order_type": "special_offer",
        "metadata": {
            "checkout_type": "special_offer_acquisition",
            "membership_flow": "special_offer_acquisition",
        },
        "stripe_subscription_id": "sub_special_acquisition",
        "stripe_customer_id": "cus_special_acquisition",
    }
    captured: dict[str, object] = {}

    async def fake_resolve_membership_order_from_invoice(payload):
        captured["resolved_payload"] = payload
        return order

    async def fake_ignore_stale(*args, **kwargs):
        return False

    async def fake_set_order_checkout_reference(**kwargs):
        captured["checkout_reference"] = kwargs
        return {
            **order,
            "stripe_subscription_id": kwargs["subscription_id"],
            "stripe_customer_id": kwargs["customer_id"],
        }

    async def fail_mark_order_paid(*args, **kwargs):
        raise AssertionError(
            "recurring acquisition invoices must not settle package orders"
        )

    # Limit the guard to settlement of the package order.
    async def capture_record_payment(**kwargs):
        captured["recorded_payment"] = kwargs
        return {**kwargs, "id": "pay_recurring"}

    async def fake_get_payment_for_order_by_reference(*args, **kwargs):
        return None

    async def fake_apply_membership_state(*args, **kwargs):
        captured["membership_state"] = {"args": args, **kwargs}

    monkeypatch.setattr(
        subscription_service,
        "_resolve_membership_order_from_invoice",
        fake_resolve_membership_order_from_invoice,
    )
    monkeypatch.setattr(
        subscription_service,
        "_ignore_stale_membership_subscription_event",
        fake_ignore_stale,
    )
    monkeypatch.setattr(
        subscription_service.orders_repo,
        "set_order_checkout_reference",
        fake_set_order_checkout_reference,
    )
    monkeypatch.setattr(
        subscription_service.payments_repo,
        "mark_order_paid",
        fail_mark_order_paid,
    )
    monkeypatch.setattr(
        subscription_service.payments_repo,
        "record_payment",
        capture_record_payment,
    )
    monkeypatch.setattr(
        subscription_service.payments_repo,
        "get_payment_for_order_by_reference",
        fake_get_payment_for_order_by_reference,
    )
    monkeypatch.setattr(
        subscription_service,
        "_apply_membership_state",
        fake_apply_membership_state,
    )

    await subscription_service._handle_invoice_payment_succeeded(
        {
            "id": "in_special_acquisition_renewal",
            "subscription": "sub_special_acquisition",
            "customer": "cus_special_acquisition",
            "payment_intent": "pi_membership_renewal",
            "lines": {
                "data": [
                    {
                        "period": {
                            "start": 1_702_592_000,
                            "end": 1_705_184_000,
                        }
                    }
                ]
            },
            "metadata": {
                "order_id": order["id"],
                "membership_flow": "special_offer_acquisition",
            },
        }
    )

    state = captured["membership_state"]
    assert state["args"] == (order,)
    assert state["status"] == "active"
    assert state["effective_at"] == datetime.fromtimestamp(
        1_702_592_000,
        tz=timezone.utc,
    )
    assert state["expires_at"] == datetime.fromtimestamp(
        1_705_184_000,
        tz=timezone.utc,
    )
    assert state["info"]["membership_flow"] == "special_offer_acquisition"

    # Record the payment without falling back to the full order amount.
    recorded = captured["recorded_payment"]
    assert recorded["order_id"] == order["id"]
    assert recorded["provider_reference"] == "pi_membership_renewal"
    assert recorded["amount_cents"] == 0
    assert recorded["metadata"]["order_settled"] is False
