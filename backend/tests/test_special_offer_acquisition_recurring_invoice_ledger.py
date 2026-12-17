
from __future__ import annotations

import pytest

from app.services import subscription_service

pytestmark = pytest.mark.anyio("asyncio")


ORDER_AMOUNT_CENTS = 350000
INVOICE_AMOUNT_CENTS = 13000
INVOICE_ID = "in_paket_fornyelse"


def _paketorder() -> dict:
    return {
        "id": "00000000-0000-0000-0000-000000000101",
        "user_id": "00000000-0000-0000-0000-000000000202",
        "status": "paid",
        "order_type": "special_offer",
        "amount_cents": ORDER_AMOUNT_CENTS,
        "currency": "sek",
        "metadata": {
            "checkout_type": "special_offer_acquisition",
            "membership_flow": "special_offer_acquisition",
        },
        "stripe_subscription_id": "sub_special_acquisition",
        "stripe_customer_id": "cus_special_acquisition",
    }


def _fornyelsefaktura() -> dict:
    """Simulate a Stripe subscription renewal invoice."""
    return {
        "id": INVOICE_ID,
        "subscription": "sub_special_acquisition",
        "customer": "cus_special_acquisition",
        "payment_intent": None,
        "amount_paid": INVOICE_AMOUNT_CENTS,
        "amount_due": INVOICE_AMOUNT_CENTS,
        "currency": "sek",
        "lines": {
            "data": [
                {"period": {"start": 1_702_592_000, "end": 1_705_184_000}}
            ]
        },
        "metadata": {
            "order_id": _paketorder()["id"],
            "membership_flow": "special_offer_acquisition",
        },
    }


def _montera(monkeypatch, order: dict, *, befintliga: list[dict]) -> dict:
    """Isolate the ledger with a supplied set of existing payment records."""
    fangat: dict[str, object] = {"skrivna": [], "referens_uppslag": []}

    async def fake_resolve(payload):
        return order

    async def fake_ignore_stale(*args, **kwargs):
        return False

    async def fake_set_order_checkout_reference(**kwargs):
        return {**order, "stripe_subscription_id": kwargs["subscription_id"]}

    async def fail_mark_order_paid(*args, **kwargs):
        raise AssertionError('a renewal must never settle the package order')

    async def fake_record_payment(**kwargs):
        rad = {**kwargs, "id": f"pay_{len(fangat['skrivna']) + 1}"}
        fangat["skrivna"].append(kwargs)
        befintliga.append(
            {
                "provider_reference": kwargs.get("provider_reference"),
                "status": kwargs.get("status"),
                "amount_cents": kwargs.get("amount_cents"),
            }
        )
        return rad

    async def fake_get_payment_for_order_by_reference(
        order_id, provider_reference, *, status=None, conn=None
    ):
        fangat["referens_uppslag"].append((order_id, provider_reference, status))
        for rad in befintliga:
            if rad.get("provider_reference") == provider_reference and (
                status is None or rad.get("status") == status
            ):
                return rad
        return None

    async def fake_apply_membership_state(*args, **kwargs):
        fangat["medlemstillstand"] = {"args": args, **kwargs}

    monkeypatch.setattr(
        subscription_service, "_resolve_membership_order_from_invoice", fake_resolve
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
        subscription_service.payments_repo, "mark_order_paid", fail_mark_order_paid
    )
    monkeypatch.setattr(
        subscription_service.payments_repo, "record_payment", fake_record_payment
    )
    monkeypatch.setattr(
        subscription_service.payments_repo,
        "get_payment_for_order_by_reference",
        fake_get_payment_for_order_by_reference,
    )
    monkeypatch.setattr(
        subscription_service, "_apply_membership_state", fake_apply_membership_state
    )
    return fangat


async def test_fornyelsen_bokfors_med_fakturans_belopp(monkeypatch) -> None:
    """Record the invoice total once without substituting the package price."""
    order = _paketorder()
    fangat = _montera(monkeypatch, order, befintliga=[])

    await subscription_service._handle_invoice_payment_succeeded(_fornyelsefaktura())

    skrivna = fangat["skrivna"]
    assert len(skrivna) == 1, 'renewal must create one payment record'
    rad = skrivna[0]
    assert rad["amount_cents"] == INVOICE_AMOUNT_CENTS
    assert rad["amount_cents"] != ORDER_AMOUNT_CENTS, (
        'never use the package order amount as the renewal amount'
    )
    assert rad["order_id"] == order["id"]
    assert rad["status"] == "paid"
    assert rad["currency"] == "sek"

    # Preserve the membership renewal behavior.
    tillstand = fangat["medlemstillstand"]
    assert tillstand["status"] == "active"
    assert tillstand["info"]["membership_flow"] == "special_offer_acquisition"


async def test_samma_faktura_tva_ganger_ger_en_rad(monkeypatch) -> None:
    """Process both Stripe success events for the same invoice."""
    order = _paketorder()
    befintliga: list[dict] = []
    fangat = _montera(monkeypatch, order, befintliga=befintliga)

    await subscription_service._handle_invoice_payment_succeeded(_fornyelsefaktura())
    await subscription_service._handle_invoice_payment_succeeded(_fornyelsefaktura())

    assert len(fangat["skrivna"]) == 1, (
        'a repeated invoice must not create another payment row'
    )
    assert fangat["skrivna"][0]["amount_cents"] == INVOICE_AMOUNT_CENTS
    # Use the ledger's provider reference and accounting type for idempotency.
    assert fangat["referens_uppslag"], 'expected a provider_reference lookup'
    assert all(
        uppslag[1] == INVOICE_ID for uppslag in fangat["referens_uppslag"]
    ), 'use the invoice ID when payment_intent is absent'
