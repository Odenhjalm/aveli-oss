from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import pytest

from app import auth
from app.main import app
from app.schemas.checkout import CheckoutCreateResponse
from app.services import (
    acquisition_intent_service,
    special_offer_acquisition_checkout_service,
    special_offer_checkout_service,
    special_offers_service,
)

pytestmark = pytest.mark.anyio("asyncio")


def _route_keys() -> set[tuple[str, str]]:
    return {
        (method, route.path)
        for route in app.routes
        for method in sorted(
            (getattr(route, "methods", None) or set()) - {"HEAD", "OPTIONS"}
        )
    }


def _install_current_user_override() -> None:
    app.dependency_overrides[auth.get_current_user] = lambda: {
        "id": "00000000-0000-0000-0000-000000000111",
        "email": "learner@example.com",
        "onboarding_state": "completed",
        "role": "learner",
    }


def _clear_current_user_override() -> None:
    app.dependency_overrides.pop(auth.get_current_user, None)


async def test_special_offer_checkout_route_exists() -> None:
    assert (
        "POST",
        "/api/special-offers/{special_offer_id}/checkout-session",
    ) in _route_keys()
    assert (
        "POST",
        "/api/special-offers/{special_offer_id}/acquisition-checkout-session",
    ) in _route_keys()


async def test_special_offer_checkout_route_is_retired_before_service(
    async_client,
    monkeypatch,
) -> None:
    async def fail_checkout(*args, **kwargs):
        raise AssertionError("retired checkout route must not reach checkout service")

    monkeypatch.setattr(
        special_offer_checkout_service,
        "create_checkout_session",
        fail_checkout,
    )
    _install_current_user_override()
    try:
        response = await async_client.post(
            f"/api/special-offers/{uuid4()}/checkout-session",
            json={"unexpected": True},
        )
    finally:
        _clear_current_user_override()

    assert response.status_code == 410
    assert response.json()["detail"] == {
        "error_code": special_offer_checkout_service.DIRECT_CHECKOUT_RETIRED
    }


async def test_special_offer_checkout_route_returns_retired_error(
    async_client,
    monkeypatch,
) -> None:
    async def fail_checkout(*args, **kwargs):
        raise AssertionError("retired checkout route must not reach checkout service")

    monkeypatch.setattr(
        special_offer_checkout_service,
        "create_checkout_session",
        fail_checkout,
    )
    response = await async_client.post(
        f"/api/special-offers/{uuid4()}/checkout-session",
        json={},
    )

    assert response.status_code == 410
    assert response.json()["detail"] == {
        "error_code": special_offer_checkout_service.DIRECT_CHECKOUT_RETIRED
    }


async def test_special_offer_checkout_route_does_not_return_session_payload(
    async_client,
    monkeypatch,
) -> None:
    async def fake_checkout(*args, **kwargs):
        raise AssertionError("retired checkout route must not create checkout payload")

    monkeypatch.setattr(
        special_offer_checkout_service,
        "create_checkout_session",
        fake_checkout,
    )
    _install_current_user_override()
    try:
        response = await async_client.post(
            f"/api/special-offers/{uuid4()}/checkout-session",
            json={},
        )
    finally:
        _clear_current_user_override()

    assert response.status_code == 410
    assert response.json()["detail"] == {
        "error_code": special_offer_checkout_service.DIRECT_CHECKOUT_RETIRED
    }


async def test_special_offer_acquisition_checkout_route_passes_opaque_intent(
    async_client,
    monkeypatch,
) -> None:
    captured: dict[str, object] = {}

    async def fake_checkout(*args, **kwargs):
        captured["args"] = args
        captured["kwargs"] = kwargs
        return CheckoutCreateResponse(
            url="https://checkout.test/acquisition",
            session_id="cs_acquisition",
            order_id="00000000-0000-0000-0000-000000000123",
        )

    monkeypatch.setattr(
        special_offer_acquisition_checkout_service,
        "create_checkout_session",
        fake_checkout,
    )
    _install_current_user_override()
    try:
        authority_special_offer_id = str(uuid4())
        course_group_id = str(uuid4())
        binding_id = str(uuid4())
        response = await async_client.post(
            f"/api/special-offers/{authority_special_offer_id}/acquisition-checkout-session",
            json={
                "acquisition_intent_id": "00000000-0000-0000-0000-000000000777",
                "acquisition_intent_token": "opaque-token",
                "source_authority": (
                    "intro_transition_milestone"
                ),
                "eligibility_id": "00000000-0000-0000-0000-000000000888",
                "course_group_id": course_group_id,
                "premium_offer_family_binding_id": binding_id,
                "special_offer_id": authority_special_offer_id,
            },
        )
    finally:
        _clear_current_user_override()

    assert response.status_code == 201
    assert response.json()["session_id"] == "cs_acquisition"
    assert captured["kwargs"]["acquisition_intent_id"] == (
        "00000000-0000-0000-0000-000000000777"
    )
    assert captured["kwargs"]["acquisition_intent_token"] == "opaque-token"
    assert captured["kwargs"]["source_authority"] == (
        "intro_transition_milestone"
    )
    assert captured["kwargs"]["eligibility_id"] == (
        "00000000-0000-0000-0000-000000000888"
    )
    assert captured["kwargs"]["course_group_id"] == course_group_id
    assert captured["kwargs"]["premium_offer_family_binding_id"] == binding_id
    assert captured["kwargs"]["authority_special_offer_id"] == (
        authority_special_offer_id
    )


async def test_special_offer_acquisition_checkout_route_returns_intent_errors(
    async_client,
    monkeypatch,
) -> None:
    async def fail_checkout(*args, **kwargs):
        raise acquisition_intent_service.AcquisitionIntentError(
            "acquisition_intent_expired",
            status_code=409,
        )

    monkeypatch.setattr(
        special_offer_acquisition_checkout_service,
        "create_checkout_session",
        fail_checkout,
    )
    _install_current_user_override()
    try:
        response = await async_client.post(
            f"/api/special-offers/{uuid4()}/acquisition-checkout-session",
            json={
                "acquisition_intent_id": "00000000-0000-0000-0000-000000000777",
                "acquisition_intent_token": "opaque-token",
            },
        )
    finally:
        _clear_current_user_override()

    assert response.status_code == 409
    assert response.json()["detail"] == {"error_code": "acquisition_intent_expired"}


async def test_special_offer_acquisition_checkout_route_returns_intro_window_refusal(
    async_client,
    monkeypatch,
) -> None:
    async def refuse_checkout(*args, **kwargs):
        raise special_offer_acquisition_checkout_service.IntroWindowNotOpenError()

    monkeypatch.setattr(
        special_offer_acquisition_checkout_service,
        "create_checkout_session",
        refuse_checkout,
    )
    _install_current_user_override()
    try:
        response = await async_client.post(
            f"/api/special-offers/{uuid4()}/acquisition-checkout-session",
            json={
                "acquisition_intent_id": "00000000-0000-0000-0000-000000000777",
                "acquisition_intent_token": "opaque-token",
            },
        )
    finally:
        _clear_current_user_override()

    assert response.status_code == 409
    assert response.json() == {
        "status": "error",
        "error_code": "intro_offer_window_not_open",
        "message": (
            "Det här erbjudandet är inte öppet för ditt konto just nu. "
            "Tiden kan ha gått ut, erbjudandet kan ha bytts ut, eller så är du "
            "inloggad med ett annat konto än det som fick mejlet."
        ),
    }


async def test_special_offer_acquisition_checkout_route_requires_intent(
    async_client,
    monkeypatch,
) -> None:
    async def fail_checkout(*args, **kwargs):
        raise AssertionError("missing acquisition intent must not reach checkout service")

    monkeypatch.setattr(
        special_offer_acquisition_checkout_service,
        "create_checkout_session",
        fail_checkout,
    )

    _install_current_user_override()
    try:
        response = await async_client.post(
            f"/api/special-offers/{uuid4()}/acquisition-checkout-session",
            json={},
        )
    finally:
        _clear_current_user_override()

    assert response.status_code == 400
    assert response.json()["detail"] == {
        "error_code": "acquisition_intent_required"
    }


async def test_special_offer_checkout_service_maps_missing_offer(monkeypatch) -> None:
    async def fake_get_offer(*args, **kwargs):
        raise special_offers_service.SpecialOfferDomainError(
            "special_offer_not_found",
            status_code=404,
        )

    monkeypatch.setattr(
        special_offer_checkout_service.special_offers_service,
        "get_offer",
        fake_get_offer,
    )

    with pytest.raises(
        special_offer_checkout_service.SpecialOfferCheckoutError
    ) as exc_info:
        await special_offer_checkout_service.create_checkout_session(
            object(),
            special_offer_id=uuid4(),
            user={"id": uuid4()},
        )

    assert exc_info.value.error_code == special_offer_checkout_service.OFFER_NOT_FOUND
    assert exc_info.value.status_code == 404


async def test_special_offer_checkout_service_existing_offer_without_readiness_refuses(
    monkeypatch,
) -> None:
    async def fake_load(*args, **kwargs):
        return object(), {}, []

    monkeypatch.setattr(
        special_offer_checkout_service,
        "_load_checkout_authority",
        fake_load,
    )

    with pytest.raises(
        special_offer_checkout_service.SpecialOfferCheckoutError
    ) as exc_info:
        await special_offer_checkout_service.create_checkout_session(
            object(),
            special_offer_id=uuid4(),
            user={"id": uuid4()},
        )

    assert exc_info.value.error_code == special_offer_checkout_service.OFFER_NOT_FOUND
    assert exc_info.value.status_code == 404


def test_special_offer_checkout_service_has_no_fulfillment_dependencies() -> None:
    source = Path("backend/app/services/special_offer_checkout_service.py").read_text(
        encoding="utf-8"
    )
    forbidden = (
        "mark_order_paid",
        "record_payment",
        "create_course_enrollment",
        "fulfill_bundle_order_snapshot",
        "membership",
    )

    for token in forbidden:
        assert token not in source
