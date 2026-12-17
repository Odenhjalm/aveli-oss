from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import pytest

from app.services import acquisition_intent_service, membership_grant_service
from app.services import special_offer_acquisition_checkout_service as checkout
from app.services import stripe_webhook_special_offer_service as fulfillment
from app.services import subscription_service

from .test_gm7_checkout_commercial_semantics import _CheckoutHarness
from .test_special_offer_acquisition_checkout import (
    BUYER_ID,
    OFFER_ID,
    TEACHER_ID,
    _install_common,
)

pytestmark = pytest.mark.anyio("asyncio")

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 9, 7, tzinfo=timezone.utc)


async def _create_package_session(monkeypatch) -> dict[str, object]:
    captured: dict[str, object] = {}
    _install_common(monkeypatch, captured)
    intent_id = str(uuid4())
    prepared = acquisition_intent_service.PreparedAcquisitionIntent(
        row={"id": intent_id},
        metadata={
            "acquisition_intent_id": intent_id,
            "offer_id": str(OFFER_ID),
            "package_id": str(OFFER_ID),
            "referrer_user_id": str(TEACHER_ID),
        },
        bound_to_user=True,
    )

    async def fake_prepare(**kwargs):
        return prepared

    monkeypatch.setattr(
        checkout.acquisition_intent_service,
        "prepare_special_offer_acquisition_checkout",
        fake_prepare,
    )
    await checkout.create_checkout_session(
        object(),
        special_offer_id=OFFER_ID,
        user={"id": BUYER_ID, "email": "buyer@example.test"},
        acquisition_intent_id=intent_id,
        acquisition_intent_token="token",
    )
    return captured


async def test_paketkassan_skapar_en_betalning_och_ingen_prenumeration(monkeypatch) -> None:
    """Verify that a package checkout contains only the offer price in payment mode."""
    captured = await _create_package_session(monkeypatch)

    session_kwargs = captured["session_kwargs"]
    assert session_kwargs["mode"] == "payment"
    assert len(session_kwargs["line_items"]) == 1
    assert session_kwargs["line_items"][0]["quantity"] == 1
    assert session_kwargs["line_items"][0]["price_data"]["unit_amount"] == 19900
    assert session_kwargs["line_items"][0]["price_data"]["currency"] == "sek"
    assert "subscription_data" not in session_kwargs
    assert "payment_method_collection" not in session_kwargs
    text = str(session_kwargs).lower()
    assert "trial" not in text
    assert "price_membership_monthly" not in text
    assert "subscription_id" not in captured["set_reference_kwargs"]


async def test_paketets_leverans_kraver_ingen_prenumeration() -> None:
    """Require a PaymentIntent to validate payment-mode package delivery."""
    source = Path(fulfillment.__file__).read_text(encoding="utf-8")
    assert "saknar prenumerationsreferens" not in source
    assert "membership_price_id" not in source
    assert fulfillment.SPECIAL_OFFER_ACQUISITION_MEMBERSHIP_DAYS == 30
    assert "_grant_acquisition_membership_month" in source
    assert "resolve_membership_time_application" in source


async def test_ordinarie_sjalvregistrering_saknar_provperiod_och_behaller_kortkrav(monkeypatch) -> None:
    """Keep a regular membership as a separate subscription without a trial."""
    harness = _CheckoutHarness(monkeypatch)
    captured = []

    class RequestCaptured(Exception):
        pass

    def capture_request(**kwargs):
        captured.append(kwargs)
        raise RequestCaptured

    monkeypatch.setattr(
        subscription_service.stripe.checkout.Session, "create", capture_request
    )
    with pytest.raises(RequestCaptured):
        await harness.create()

    assert len(captured) == 1
    request = captured[0]
    assert request["mode"] == "subscription"
    assert request["payment_method_collection"] == "always"
    assert not hasattr(subscription_service, "ORDINARY_MEMBERSHIP_TRIAL_DAYS")
    subscription_data = request["subscription_data"]
    assert not {"trial_period_days", "trial_end", "trial_from_plan", "trial_settings"} & subscription_data.keys()


def _row(**overrides) -> dict[str, object]:
    row = {
        "membership_id": "membership_guard",
        "user_id": "user_guard",
        "status": "active",
        "source": "purchase",
        "effective_at": NOW - timedelta(days=10),
        "expires_at": NOW + timedelta(days=20),
        "provider": None,
        "provider_customer_id": None,
        "provider_subscription_id": None,
        "canceled_at": None,
        "ended_at": None,
    }
    row.update(overrides)
    return row


def test_tidsregelns_tva_grenar_utesluter_varandra() -> None:
    """Defer the next recurring charge without also adding a second period."""
    start, end = NOW, NOW + timedelta(days=30)

    subscriber = membership_grant_service.resolve_membership_time_application(
        _row(provider="stripe", provider_subscription_id="sub_guard"),
        original_start=start,
        original_end=end,
        now=NOW,
    )
    assert subscriber.defer_billing is True
    assert subscriber.granted_end == end
    assert subscriber.time_application == "billing_deferral"

    no_subscription = membership_grant_service.resolve_membership_time_application(
        _row(),
        original_start=start,
        original_end=end,
        now=NOW,
    )
    assert no_subscription.defer_billing is False
    assert no_subscription.granted_end == NOW + timedelta(days=50)
    assert no_subscription.time_application == "additive_duration"

    stopped = membership_grant_service.resolve_membership_time_application(
        _row(provider="stripe", provider_subscription_id="sub_guard", status="canceled",
             canceled_at=NOW - timedelta(days=1)),
        original_start=start,
        original_end=end,
        now=NOW,
    )
    assert stopped.defer_billing is False
    assert stopped.granted_end == NOW + timedelta(days=50)

    fixed = membership_grant_service.resolve_membership_time_application(
        _row(provider="stripe", provider_subscription_id="sub_guard"),
        original_start=start,
        original_end=end,
        preserve_period=True,
        now=NOW,
    )
    assert fixed.defer_billing is False
    assert fixed.granted_end == end
    assert fixed.time_application == "fixed_period"

    with pytest.raises(ValueError, match="explicit decision"):
        membership_grant_service.resolve_membership_time_application(
            _row(expires_at=None), original_start=start, original_end=end, now=NOW
        )
