from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from starlette.requests import Request

from app import auth
from app.beta_policy import BetaPolicyDecisionValue, BetaReasonCode
from app.beta_route_dependencies import evaluate_beta_route_request
from app.config import settings
from app.main import app
from app.routes import native_payments
from app.services.apple_iap_adapter import AppleIapAdapter
from app.services.google_play_billing_adapter import GooglePlayBillingAdapter
from app.services.product_mapping import ProductMapping


pytestmark = pytest.mark.anyio("asyncio")


@pytest.fixture(autouse=True)
def _test_session_scope():
    yield "native-payment-beta-routes"


@pytest.fixture(autouse=True)
def _clear_dependency_overrides():
    yield
    app.dependency_overrides.clear()


def _client() -> AsyncClient:
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    return AsyncClient(transport=transport, base_url="http://testserver")


def _current_user() -> dict[str, object]:
    return {
        "id": "11111111-1111-4111-8111-111111111111",
        "user_id": "11111111-1111-4111-8111-111111111111",
        "email": "learner@example.com",
        "onboarding_state": "completed",
        "role": "learner",
    }


def _override_current_user() -> None:
    async def _fake_get_current_user() -> dict[str, object]:
        return _current_user()

    app.dependency_overrides[auth.get_current_user] = _fake_get_current_user


def _beta_headers() -> dict[str, str]:
    return {"X-Aveli-Build-Channel": "testflight_beta"}


def _apple_evidence() -> dict[str, str]:
    return {
        "product_id": "apple.course.test",
        "transaction_id": "apple_tx_123",
        "original_transaction_id": "apple_original_tx_123",
        "app_account_token": str(uuid4()),
        "signed_transaction_jws": "signed.apple.transaction.jws",
        "raw_payload_reference": "apple:transaction:apple_tx_123",
    }


def _google_evidence() -> dict[str, str]:
    return {
        "package_name": "org.example.test",
        "product_id": "google.course.test",
        "purchase_token": "google_purchase_token_123",
        "obfuscated_external_account_id": "account_binding_123",
        "order_id": "GPA.1234-5678-9012-34567",
        "linked_purchase_token": "google_original_purchase_token_123",
        "raw_payload_reference": "google:purchase:google_purchase_token_123",
    }


def _response_error_code(payload: dict[str, object]) -> object:
    detail = payload.get("detail")
    if isinstance(detail, dict):
        return detail.get("error_code")
    return payload.get("error_code")


async def test_external_beta_prepare_denied_before_mapping_side_effect(
    monkeypatch,
) -> None:
    _override_current_user()
    monkeypatch.setattr(settings, "apple_iap_enabled", True, raising=True)
    mapping_called = False

    async def _fail_mapping(*args, **kwargs):
        nonlocal mapping_called
        mapping_called = True
        raise AssertionError("native prepare mapping must not execute")

    monkeypatch.setattr(
        native_payments,
        "_resolve_prepare_product_mapping",
        _fail_mapping,
        raising=True,
    )

    async with _client() as client:
        response = await client.post(
            "/api/native-payments/prepare",
            headers=_beta_headers(),
            json={"course_id": "course_native_prepare", "platform": "ios"},
        )

    assert response.status_code == 403, response.text
    assert _response_error_code(response.json()) == "beta_purchase_denied"
    assert mapping_called is False


async def test_external_beta_apple_verify_denied_before_provider_side_effect(
    monkeypatch,
) -> None:
    _override_current_user()
    monkeypatch.setattr(settings, "apple_iap_enabled", True, raising=True)
    mapping_called = False
    adapter_called = False

    def _fail_mapping(*args, **kwargs):
        nonlocal mapping_called
        mapping_called = True
        raise AssertionError("Apple mapping must not execute")

    def _fail_adapter(*args, **kwargs):
        nonlocal adapter_called
        adapter_called = True
        raise AssertionError("Apple adapter must not execute")

    monkeypatch.setattr(
        native_payments,
        "_resolve_apple_product_mapping",
        _fail_mapping,
        raising=True,
    )
    monkeypatch.setattr(
        AppleIapAdapter,
        "verify_evidence",
        _fail_adapter,
        raising=True,
    )

    async with _client() as client:
        response = await client.post(
            "/api/native-payments/apple/verify",
            headers=_beta_headers(),
            json=_apple_evidence(),
        )

    assert response.status_code == 403, response.text
    assert _response_error_code(response.json()) == "beta_purchase_denied"
    assert mapping_called is False
    assert adapter_called is False


async def test_external_beta_google_verify_denied_before_provider_side_effect(
    monkeypatch,
) -> None:
    _override_current_user()
    monkeypatch.setattr(settings, "google_play_billing_enabled", True, raising=True)
    mapping_called = False
    adapter_called = False

    def _fail_mapping(*args, **kwargs):
        nonlocal mapping_called
        mapping_called = True
        raise AssertionError("Google mapping must not execute")

    def _fail_adapter(*args, **kwargs):
        nonlocal adapter_called
        adapter_called = True
        raise AssertionError("Google adapter must not execute")

    monkeypatch.setattr(
        native_payments,
        "_resolve_google_product_mapping",
        _fail_mapping,
        raising=True,
    )
    monkeypatch.setattr(
        GooglePlayBillingAdapter,
        "verify_evidence",
        _fail_adapter,
        raising=True,
    )

    async with _client() as client:
        response = await client.post(
            "/api/native-payments/google/verify",
            headers=_beta_headers(),
            json=_google_evidence(),
        )

    assert response.status_code == 403, response.text
    assert _response_error_code(response.json()) == "beta_purchase_denied"
    assert mapping_called is False
    assert adapter_called is False


async def test_native_routes_remain_mounted_but_blocked_for_beta() -> None:
    _override_current_user()

    async with _client() as client:
        prepare = await client.post(
            "/api/native-payments/prepare",
            headers=_beta_headers(),
            json={"membership_interval": "month", "platform": "ios"},
        )
        apple = await client.post(
            "/api/native-payments/apple/verify",
            headers=_beta_headers(),
            json=_apple_evidence(),
        )
        google = await client.post(
            "/api/native-payments/google/verify",
            headers=_beta_headers(),
            json=_google_evidence(),
        )

    assert prepare.status_code == 403
    assert apple.status_code == 403
    assert google.status_code == 403
    assert _response_error_code(prepare.json()) == "beta_purchase_denied"
    assert _response_error_code(apple.json()) == "beta_purchase_denied"
    assert _response_error_code(google.json()) == "beta_purchase_denied"


async def test_non_beta_requests_preserve_provider_disabled_posture(
    monkeypatch,
) -> None:
    _override_current_user()
    monkeypatch.setattr(settings, "apple_iap_enabled", False, raising=True)
    monkeypatch.setattr(settings, "google_play_billing_enabled", False, raising=True)

    async with _client() as client:
        prepare = await client.post(
            "/api/native-payments/prepare",
            json={"membership_interval": "month", "platform": "ios"},
        )
        apple = await client.post(
            "/api/native-payments/apple/verify",
            json=_apple_evidence(),
        )
        google = await client.post(
            "/api/native-payments/google/verify",
            json=_google_evidence(),
        )

    assert prepare.status_code == 503
    assert prepare.json()["detail"] == "native_provider_disabled"
    assert apple.status_code == 503
    assert apple.json()["detail"] == "native_provider_disabled"
    assert google.status_code == 503
    assert google.json()["detail"] == "native_provider_disabled"


async def test_non_beta_prepare_still_does_not_call_settlement_or_adapters(
    monkeypatch,
) -> None:
    _override_current_user()
    monkeypatch.setattr(settings, "apple_iap_enabled", True, raising=True)
    adapter_called = False

    async def _mapping(*args, **kwargs):
        return ProductMapping(
            product_key="course:course_native_prepare:purchase",
            apple_product_id="apple.course.native.prepare",
        )

    def _fail_adapter(*args, **kwargs):
        nonlocal adapter_called
        adapter_called = True
        raise AssertionError("prepare must not call native verification adapters")

    monkeypatch.setattr(
        native_payments,
        "_resolve_prepare_product_mapping",
        _mapping,
        raising=True,
    )
    monkeypatch.setattr(
        AppleIapAdapter,
        "verify_evidence",
        _fail_adapter,
        raising=True,
    )
    monkeypatch.setattr(
        GooglePlayBillingAdapter,
        "verify_evidence",
        _fail_adapter,
        raising=True,
    )

    async with _client() as client:
        response = await client.post(
            "/api/native-payments/prepare",
            json={"course_id": "course_native_prepare", "platform": "ios"},
        )

    assert response.status_code == 200, response.text
    assert response.json()["product_key"] == "course:course_native_prepare:purchase"
    assert adapter_called is False


async def test_unknown_native_payment_route_classification_fails_closed() -> None:
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/native-payments/apple/restore",
        "root_path": "",
        "scheme": "http",
        "query_string": b"",
        "headers": [(b"x-aveli-build-channel", b"testflight_beta")],
        "client": ("testclient", 50000),
        "server": ("testserver", 80),
        "route": SimpleNamespace(path="/api/native-payments/apple/restore"),
    }
    request = Request(scope)
    request.state.request_id = "req-native-unknown"

    decision = evaluate_beta_route_request(request)

    assert decision.allowed is False
    assert decision.decision == BetaPolicyDecisionValue.DENY_UNKNOWN_ROUTE
    assert decision.reason_code == BetaReasonCode.UNKNOWN_ROUTE
