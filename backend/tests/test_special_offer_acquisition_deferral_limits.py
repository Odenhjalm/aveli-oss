
from __future__ import annotations

import pytest

import stripe

from app.services import special_offer_acquisition_checkout_service as acquisition
from app.services import special_offer_checkout_service


@pytest.mark.anyio("asyncio")
async def test_vart_eget_felformade_anrop_ar_inte_en_leverantorsfel(
    monkeypatch,
) -> None:
    """Report a client integration InvalidRequestError as HTTP 500."""
    markerade: list[dict] = []

    async def _fake_mark(**kwargs):
        markerade.append(kwargs)

    monkeypatch.setattr(
        acquisition.checkout_attempts_repo, "mark_attempt_creation_unknown", _fake_mark
    )

    fel = stripe.error.InvalidRequestError(
        "The maximum number of trial period days is 730 (2 years).",
        "subscription_data[trial_end]",
    )
    with pytest.raises(
        special_offer_checkout_service.SpecialOfferCheckoutError
    ) as raised:
        await acquisition._fail_session_create(attempt_id="attempt-1", exc=fel)

    assert raised.value.status_code == 500, 'a malformed local request must not be reported as HTTP 502'
    assert markerade[0]["error_code"] == (
        "stripe_special_offer_acquisition_session_create_invalid_request"
    )
    assert markerade[0]["metadata"]["fault"] == "aveli_request"


@pytest.mark.anyio("asyncio")
async def test_leverantorsfel_ar_fortfarande_502(monkeypatch) -> None:
    """Preserve HTTP 502 for an upstream Stripe failure."""
    markerade: list[dict] = []

    async def _fake_mark(**kwargs):
        markerade.append(kwargs)

    monkeypatch.setattr(
        acquisition.checkout_attempts_repo, "mark_attempt_creation_unknown", _fake_mark
    )

    fel = stripe.error.APIConnectionError("Stripe svarade inte")
    with pytest.raises(
        special_offer_checkout_service.SpecialOfferCheckoutError
    ) as raised:
        await acquisition._fail_session_create(attempt_id="attempt-2", exc=fel)

    assert raised.value.status_code == 502
    assert markerade[0]["error_code"] == (
        "stripe_special_offer_acquisition_session_create_failed"
    )
    assert markerade[0]["metadata"]["fault"] == "provider"
