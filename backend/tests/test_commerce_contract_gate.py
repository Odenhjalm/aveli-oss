from __future__ import annotations

import json
from types import SimpleNamespace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest

from app import stripe_mode
from fastapi import HTTPException
from pydantic import ValidationError

from app.config import settings
from app.main import app
from app.routes import api_checkout
from app.schemas import CheckoutCreateResponse
from app.schemas.billing import SubscriptionInterval, SubscriptionSessionRequest
from app.services import (
    checkout_service,
    payment_settlement,
    stripe_webhook_support_service,
    subscription_service,
)
from app.utils import membership_status

pytestmark = pytest.mark.anyio("asyncio")


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _set_stripe_test_env(monkeypatch, *, secret: str = "sk_test_value") -> None:
    monkeypatch.delenv("STRIPE_SECRET_KEY", raising=False)
    monkeypatch.delenv("STRIPE_TEST_SECRET_KEY", raising=False)
    monkeypatch.delenv("STRIPE_LIVE_SECRET_KEY", raising=False)
    monkeypatch.setenv("STRIPE_SECRET_KEY", secret)
    monkeypatch.setenv("STRIPE_TEST_SECRET_KEY", secret)
    settings.stripe_secret_key = secret
    settings.stripe_test_secret_key = secret
    settings.stripe_test_membership_product_id = "prod_test"
    settings.stripe_test_membership_price_monthly = "price_month_test"
    settings.stripe_test_membership_price_id_yearly = "price_year_test"
    monkeypatch.setattr(settings, "frontend_base_url", "http://localhost:3000")


class _FakeSettlementTransaction:
    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _FakeSettlementConnection:
    def transaction(self):
        return _FakeSettlementTransaction()


class _FakeSettlementConnectionContext:
    def __init__(self) -> None:
        self.conn = _FakeSettlementConnection()

    async def __aenter__(self):
        return self.conn

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _FakeSettlementPool:
    def connection(self):
        return _FakeSettlementConnectionContext()


def _route_paths() -> set[str]:
    return {
        route.path
        for route in app.routes
        if getattr(route, "path", None)
    }


async def test_forbidden_billing_surfaces_are_not_mounted(async_client) -> None:
    assert "/api/billing/create-subscription" in _route_paths()
    assert "/api/billing/cancel-subscription-intent" in _route_paths()
    assert "/api/billing/session-status" not in _route_paths()
    assert "/api/billing/customer-portal" not in _route_paths()
    assert "/api/billing/cancel-subscription" not in _route_paths()
    assert "/api/billing/create-checkout-session" not in _route_paths()

    for method, path in (
        ("get", "/api/billing/session-status"),
        ("post", "/api/billing/customer-portal"),
        ("post", "/api/billing/cancel-subscription"),
        ("post", "/api/billing/create-checkout-session"),
    ):
        response = await getattr(async_client, method)(path)
        assert response.status_code == 404, response.text




async def test_membership_checkout_rejects_legacy_request_shape() -> None:
    with pytest.raises(ValidationError):
        SubscriptionSessionRequest.model_validate({"plan_interval": "month"})

    parsed = SubscriptionSessionRequest.model_validate({"interval": "month"})
    assert parsed.interval == SubscriptionInterval.month


@pytest.mark.parametrize("extra", [{"type": "course"}, {"price_id": "price_test"}, {"amount": 1}])
async def test_course_checkout_rejects_polymorphic_body(monkeypatch, extra) -> None:
    request = SimpleNamespace(json=AsyncMock(return_value={"slug": "demo", **extra}))
    create_checkout = AsyncMock()
    monkeypatch.setattr(checkout_service, "create_course_checkout", create_checkout)

    with pytest.raises(HTTPException) as error:
        await api_checkout.create_checkout_handler(request, {"id": "local-test-user"})

    assert error.value.status_code == 400
    create_checkout.assert_not_awaited()


@pytest.mark.parametrize("signal", [None, {"fbp": "fb.1.1757700000000.1234567890", "consent_version": 3}])
async def test_course_checkout_accepts_optional_marketing_signal(monkeypatch, signal) -> None:
    payload = {"slug": " demo "}
    if signal is not None:
        payload["marketing_signal"] = signal
    request = SimpleNamespace(json=AsyncMock(return_value=payload))
    current = {"id": "local-test-user"}
    launch = CheckoutCreateResponse(url="https://checkout.example.test", order_id="local-test-order")
    create_checkout = AsyncMock(return_value=launch)
    captured_signal = {"synthetic": "captured"}
    capture = Mock(return_value=captured_signal)
    attach, clear = AsyncMock(), AsyncMock()
    monkeypatch.setattr(checkout_service, "create_course_checkout", create_checkout)
    monkeypatch.setattr(api_checkout.meta_capi_service, "capture_signal", capture)
    monkeypatch.setattr(api_checkout.meta_capi_service, "attach_signal_to_order", attach)
    monkeypatch.setattr(api_checkout.meta_capi_service, "clear_signal_on_order", clear)

    assert await api_checkout.create_checkout_handler(request, current) is launch
    create_checkout.assert_awaited_once_with(current, "demo")
    if signal is None:
        capture.assert_not_called()
        attach.assert_not_awaited()
        clear.assert_awaited_once_with("local-test-order")
    else:
        capture.assert_called_once_with(signal, request)
        # The session's account goes along so the service can consult its
        # consent ledger; never an id from the payload.
        attach.assert_awaited_once_with(
            order_id="local-test-order", user_id="local-test-user", signal=captured_signal
        )
        clear.assert_not_awaited()


class _OrderStore:
    """Just enough of the orders repo for the Conversions API service."""

    def __init__(self, metadata: dict | None = None):
        self.metadata: dict = dict(metadata or {})
        self.patches: list[dict] = []

    async def get_order(self, order_id, *, conn=None):
        return {"id": str(order_id), "status": "pending", "metadata": dict(self.metadata)}

    async def merge_order_metadata(self, order_id, patch, *, conn=None):
        self.patches.append(dict(patch))
        self.metadata.update(patch)
        return {"id": str(order_id), "metadata": dict(self.metadata)}

    async def merge_order_metadata_if_status(self, order_id, patch, *, allowed_statuses, conn=None):
        current = (self.metadata.get("meta_capi") or {}).get("status")
        if current not in set(allowed_statuses):
            return None
        return await self.merge_order_metadata(order_id, patch, conn=conn)

    def install(self, monkeypatch, capi) -> None:
        monkeypatch.setattr(capi.orders_repo, "get_order", self.get_order)
        monkeypatch.setattr(capi.orders_repo, "merge_order_metadata", self.merge_order_metadata)
        monkeypatch.setattr(
            capi.orders_repo, "merge_order_metadata_if_status", self.merge_order_metadata_if_status
        )


def _ledger_answering(monkeypatch, capi, latest: str | None) -> list[str]:
    reads: list[str] = []

    async def latest_decision(*, user_id):
        reads.append(user_id)
        return None if latest is None else {"choice": latest, "consent_version": 4}

    monkeypatch.setattr(capi.marketing_consent_repo, "latest_decision", latest_decision)
    return reads


_V4_GRANT = {"fbp": "fb.1.1757700000000.1234567890", "consent_version": 4}


def _signal_request(payload: dict) -> SimpleNamespace:
    return SimpleNamespace(
        json=AsyncMock(return_value=payload),
        headers={"user-agent": "UA/1.0"},
        client=SimpleNamespace(host="203.0.113.7"),
    )


@pytest.mark.parametrize("latest", [None, "granted", "declined"])
async def test_course_checkout_stores_a_signal_only_under_an_open_consent_ledger(
    monkeypatch, latest
) -> None:
    from app.services import meta_capi_service as capi

    monkeypatch.setattr(settings, "meta_capi_access_token", "test-token")
    monkeypatch.setattr(settings, "meta_pixel_id", "1000000000000001")
    monkeypatch.setattr(settings, "meta_capi_min_consent_version", 2)
    store = _OrderStore()
    store.install(monkeypatch, capi)
    reads = _ledger_answering(monkeypatch, capi, latest)
    launch = CheckoutCreateResponse(url="https://checkout.example.test", order_id="local-test-order")
    monkeypatch.setattr(checkout_service, "create_course_checkout", AsyncMock(return_value=launch))
    request = _signal_request({"slug": "demo", "marketing_signal": _V4_GRANT})

    assert await api_checkout.create_checkout_handler(request, {"id": "local-test-user"}) is launch

    assert reads == ["local-test-user"]
    if latest == "declined":
        assert store.patches == []
        assert "meta_capi" not in store.metadata
    else:
        stored = store.metadata["meta_capi"]
        assert stored["status"] == "pending" and stored["consent_version"] == 4
        assert stored["client_ip"] == "203.0.113.7"


@pytest.mark.parametrize("latest", [None, "granted", "declined"])
async def test_membership_checkout_stores_a_signal_only_under_an_open_consent_ledger(
    monkeypatch, latest
) -> None:
    from app.routes import billing
    from app.schemas.billing import SubscriptionCheckoutResponse
    from app.services import meta_capi_service as capi

    monkeypatch.setattr(settings, "meta_capi_access_token", "test-token")
    monkeypatch.setattr(settings, "meta_pixel_id", "1000000000000001")
    monkeypatch.setattr(settings, "meta_capi_min_consent_version", 2)
    earlier = {
        "fbp": "fb.1.1757600000000.9999999999",
        "fbc": None,
        "client_ip": "198.51.100.4",
        "client_user_agent": "EarlierUA/1.0",
        "consent_version": 4,
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "status": "pending",
        "attempts": 0,
    }
    store = _OrderStore({"meta_capi": earlier})
    store.install(monkeypatch, capi)
    reads = _ledger_answering(monkeypatch, capi, latest)
    launch = SubscriptionCheckoutResponse(
        client_secret="cs_secret", session_id="cs_test", order_id="local-test-order"
    )
    monkeypatch.setattr(
        subscription_service, "create_subscription_checkout", AsyncMock(return_value=launch)
    )
    payload = SubscriptionSessionRequest.model_validate(
        {"interval": "month", "marketing_signal": _V4_GRANT}
    )
    request = _signal_request({})

    assert await billing.create_subscription_endpoint(
        payload, request, {"id": "local-test-user"}, None
    ) is launch

    assert reads == ["local-test-user"]
    stored = store.metadata["meta_capi"]
    if latest == "declined":
        assert stored["status"] == "revoked"
        assert stored["fbp"] is None and stored["client_ip"] is None
        assert stored["client_user_agent"] is None
        assert "203.0.113.7" not in json.dumps(store.patches)
    else:
        assert stored["status"] == "pending"
        assert stored["fbp"] == _V4_GRANT["fbp"] and stored["client_ip"] == "203.0.113.7"


@pytest.mark.parametrize("free_membership", [True, False])
async def test_membership_checkout_is_order_backed_and_non_authoritative(
    monkeypatch, free_membership,
) -> None:
    _set_stripe_test_env(monkeypatch)
    from backend.tests.test_gm7_checkout_commercial_semantics import (
        _CheckoutHarness,
        _gm7_complete_price,
        _gm7_complete_session,
    )

    harness = _CheckoutHarness(monkeypatch)
    harness.order_id_override = "order_123"
    if free_membership:
        harness.elect_free()
    captured: dict[str, object] = {}

    async def fake_get_customer(user):
        captured["customer_user_id"] = user["id"]
        harness.user.update(user)
        return "cus_test"

    async def fake_create_order(**kwargs):
        captured["order_kwargs"] = kwargs
        return await harness.create_order(**kwargs)

    async def fake_set_checkout_reference(**kwargs):
        captured["checkout_reference"] = kwargs
        return await harness.set_checkout_reference(**kwargs)

    async def fake_insert_billing_log(**kwargs):
        captured.setdefault("billing_logs", []).append(kwargs)

    async def fake_get_snapshot(user_id, **kwargs):
        captured["active_attempt_query"] = {"user_id": str(user_id), **kwargs}
        harness.user["id"] = str(user_id)
        result = await harness.snapshot(user_id, **kwargs)
        result["customer_mapping"]["customer_id"] = "cus_test"
        return result

    async def fake_create_attempt(**kwargs):
        captured["checkout_attempt"] = kwargs
        return await harness.create_attempt(**kwargs)

    async def fake_attach_order(**kwargs):
        captured["checkout_attempt_order"] = kwargs
        return await harness.attach_order(**kwargs)

    async def fake_mark_attempt_open(**kwargs):
        captured["checkout_attempt_open"] = kwargs
        return await harness.mark_open(**kwargs)

    async def current_membership(*_args, **_kwargs):
        # Read the pre-existing free/absent state; checkout still cannot grant.
        return harness.membership

    async def fail_membership_write(*args, **kwargs):
        raise AssertionError(
            "membership must not be written during checkout initiation"
        )

    async def fake_price_accessible(price_config, stripe_context):
        return {
            **_gm7_complete_price(),
            "id": price_config.price_id,
            "product": settings.stripe_test_membership_product_id,
        }

    def fake_session_create(**kwargs):
        captured["session_kwargs"] = kwargs
        response = _gm7_complete_session(kwargs)
        response.update(id="cs_test", client_secret="cs_test_secret")
        response["line_items"]["data"][0]["price"]["id"] = kwargs["metadata"]["price_id"]
        return response

    monkeypatch.setattr(
        subscription_service,
        "_get_or_create_customer",
        fake_get_customer,
    )
    monkeypatch.setattr(
        subscription_service.orders_repo,
        "create_order",
        fake_create_order,
    )
    monkeypatch.setattr(
        subscription_service.orders_repo,
        "set_order_checkout_reference",
        fake_set_checkout_reference,
    )
    monkeypatch.setattr(
        subscription_service.membership_support_repo,
        "insert_billing_log",
        fake_insert_billing_log,
    )
    monkeypatch.setattr(
        subscription_service.checkout_attempts_repo,
        "get_ordinary_purchase_snapshot",
        fake_get_snapshot,
    )
    monkeypatch.setattr(
        subscription_service.checkout_attempts_repo,
        "create_attempt",
        fake_create_attempt,
    )
    monkeypatch.setattr(
        subscription_service.checkout_attempts_repo,
        "attach_order",
        fake_attach_order,
    )
    monkeypatch.setattr(
        subscription_service.checkout_attempts_repo,
        "mark_attempt_open",
        fake_mark_attempt_open,
    )
    monkeypatch.setattr(
        subscription_service.memberships_repo,
        "get_membership",
        current_membership,
    )
    monkeypatch.setattr(
        subscription_service.memberships_repo,
        "upsert_membership_record",
        fail_membership_write,
    )
    monkeypatch.setattr(
        'app.stripe_client_facade.checkout.Session.create',
        fake_session_create,
    )
    monkeypatch.setattr(
        subscription_service.stripe_mode,
        "resolve_stripe_context",
        lambda: stripe_mode.StripeContext(
            secret_key="sk_test_value", secret_source="unit_test", mode=stripe_mode.StripeMode.test,
        ),
    )
    monkeypatch.setattr(
        subscription_service.stripe_mode,
        "resolve_membership_price",
        lambda interval, context: SimpleNamespace(
            price_id="price_month_test",
            env_var="STRIPE_TEST_MEMBERSHIP_PRICE_MONTHLY",
        ),
    )
    monkeypatch.setattr(
        subscription_service.stripe_mode,
        "ensure_price_accessible",
        fake_price_accessible,
    )

    async def create():
        return await subscription_service.create_subscription_checkout(
            {
                "id": "50000000-0000-0000-0000-000000000005",
                "email": "member@example.com",
                "display_name": "Member",
            },
            SubscriptionInterval.month,
        )

    payload = await create()
    assert payload.client_secret == "cs_test_secret"
    assert payload.session_id == "cs_test"
    assert payload.order_id == "order_123"
    assert captured["order_kwargs"]["user_id"] == "50000000-0000-0000-0000-000000000005"
    assert captured["order_kwargs"]["order_type"] == "subscription"
    assert (
        captured["active_attempt_query"]["user_id"]
        == "50000000-0000-0000-0000-000000000005"
    )
    assert captured["active_attempt_query"]["for_update"] is True
    assert captured["checkout_attempt"]["email"] == "member@example.com"
    assert captured["checkout_attempt_order"]["order_id"] == "order_123"
    assert captured["checkout_attempt_open"]["stripe_checkout_id"] == "cs_test"
    assert captured["session_kwargs"]["idempotency_key"].startswith(
        "aveli:checkout_attempt:v1:test:"
    )
    assert captured["session_kwargs"]["metadata"]["checkout_type"] == "membership"
    assert captured["session_kwargs"]["metadata"]["source"] == "purchase"
    assert captured["session_kwargs"]["metadata"]["order_id"] == "order_123"
    assert captured["session_kwargs"]["metadata"]["checkout_attempt_id"]
    assert captured["session_kwargs"]["ui_mode"] == "embedded"
    assert "success_url" not in captured["session_kwargs"]
    assert "cancel_url" not in captured["session_kwargs"]
    assert captured["session_kwargs"]["return_url"] == (
        "http://localhost:3000/#/checkout/return?session_id={CHECKOUT_SESSION_ID}"
    )
    assert captured["session_kwargs"]["return_url"] != (
        "http://localhost:3000/checkout/return?session_id={CHECKOUT_SESSION_ID}"
    )
    assert captured["session_kwargs"]["payment_method_collection"] == "always"
    subscription_data = captured["session_kwargs"]["subscription_data"]
    confirmation = captured["checkout_attempt_open"]["metadata"]["gm7_creation_confirmation"]
    assert confirmation["defaults_resolved"] is True
    attempt = next(iter(harness.attempts.values()))
    assert harness.orders["order_123"]["status"] == "pending"
    assert "trial_period_days" not in subscription_data
    assert "trial_settings" not in subscription_data
    assert confirmation["terms"]["trial"]["kind"] == "none"
    assert attempt["state"] == "open"
    assert harness.membership == (
        {"status": "active", "source": "free", "expires_at": None} if free_membership else None
    )


async def test_checkout_session_completed_activates_membership_from_order(
    monkeypatch,
) -> None:
    captured: dict[str, object] = {}
    calls: list[str] = []
    order = {
        "id": "5ba96c1f-9ce5-5dc3-b695-926cbbe89e59",
        "user_id": "8272db51-9961-517d-8548-e5bbd4e4444d",
        "amount_cents": 9900,
        "currency": "sek",
        "status": "pending",
        "order_type": "subscription",
        "course_id": None,
        "bundle_id": None,
    }

    async def fake_get_order(order_id):
        captured["order_lookup"] = order_id
        return order

    async def fake_get_order_for_update(order_id, **kwargs):
        captured["locked_order_lookup"] = {"order_id": order_id, **kwargs}
        return order

    async def fake_set_checkout_reference(**kwargs):
        captured["checkout_reference"] = kwargs
        return {
            **order,
            "stripe_checkout_id": kwargs.get("checkout_id"),
            "stripe_payment_intent": kwargs.get("payment_intent"),
            "stripe_subscription_id": kwargs.get("subscription_id"),
            "stripe_customer_id": kwargs.get("customer_id"),
        }

    async def fake_mark_order_paid(order_id, **kwargs):
        captured["mark_order_paid"] = {"order_id": order_id, **kwargs}
        return {**order, "status": "paid"}

    async def fake_get_payment_for_order_by_reference(order_id, provider_reference, **kwargs):
        captured["payment_lookup"] = {
            "order_id": order_id,
            "provider_reference": provider_reference,
            **kwargs,
        }
        return None

    async def fake_record_payment(**kwargs):
        calls.append("record_payment")
        captured["payment_write"] = kwargs

    async def fake_get_membership(user_id, **kwargs):
        calls.append("membership_lookup")
        captured["membership_lookup"] = {"user_id": user_id, **kwargs}
        return None

    async def fake_upsert_membership_record(user_id, **kwargs):
        calls.append("membership_write")
        captured["membership_write"] = {"user_id": user_id, **kwargs}
        return {"membership_id": "membership_123", "user_id": user_id, **kwargs}

    async def fake_insert_billing_log(**kwargs):
        kwargs.pop("conn", None)
        captured.setdefault("billing_logs", []).append(kwargs)

    async def fake_get_checkout_attempt(checkout_id):
        captured["checkout_attempt_lookup"] = checkout_id
        return None

    async def fake_sync_onboarding_state(user_id):
        captured["synced_user_id"] = user_id

    async def fake_create_notification(*args, **kwargs):
        captured.setdefault("notifications", []).append({"args": args, **kwargs})

    original_assert_payment_before_entitlement = (
        payment_settlement.assert_paid_payment_result_before_entitlement
    )

    def fake_assert_payment_before_entitlement(payment_result):
        calls.append("payment_boundary")
        captured["payment_boundary"] = payment_result
        original_assert_payment_before_entitlement(payment_result)

    original_membership_entitlement_result = (
        payment_settlement.MembershipEntitlementResult
    )

    def fake_membership_entitlement_result(**kwargs):
        captured["membership_entitlement"] = kwargs
        return original_membership_entitlement_result(**kwargs)

    monkeypatch.setattr(
        subscription_service.orders_repo,
        "get_order",
        fake_get_order,
    )
    monkeypatch.setattr(
        subscription_service.orders_repo,
        "get_order_for_update",
        fake_get_order_for_update,
    )
    monkeypatch.setattr(
        subscription_service.orders_repo,
        "set_order_checkout_reference",
        fake_set_checkout_reference,
    )
    monkeypatch.setattr(
        subscription_service.payments_repo,
        "mark_order_paid",
        fake_mark_order_paid,
    )
    monkeypatch.setattr(
        subscription_service.payments_repo,
        "get_payment_for_order_by_reference",
        fake_get_payment_for_order_by_reference,
    )
    monkeypatch.setattr(
        subscription_service.payments_repo,
        "record_payment",
        fake_record_payment,
    )
    monkeypatch.setattr(
        subscription_service.memberships_repo,
        "get_membership",
        fake_get_membership,
    )
    monkeypatch.setattr(
        subscription_service.memberships_repo,
        "upsert_membership_record",
        fake_upsert_membership_record,
    )
    monkeypatch.setattr(
        subscription_service.membership_support_repo,
        "insert_billing_log",
        fake_insert_billing_log,
    )
    monkeypatch.setattr(
        subscription_service.checkout_attempts_repo,
        "get_attempt_by_stripe_checkout_id",
        fake_get_checkout_attempt,
    )
    monkeypatch.setattr(
        subscription_service,
        "sync_onboarding_state",
        fake_sync_onboarding_state,
    )
    monkeypatch.setattr(
        subscription_service.notification_service,
        "create_notification",
        fake_create_notification,
    )
    monkeypatch.setattr(
        subscription_service.payment_settlement,
        "assert_paid_payment_result_before_entitlement",
        fake_assert_payment_before_entitlement,
    )
    monkeypatch.setattr(
        subscription_service.payment_settlement,
        "MembershipEntitlementResult",
        fake_membership_entitlement_result,
    )
    monkeypatch.setattr(
        subscription_service,
        "pool",
        _FakeSettlementPool(),
    )

    await subscription_service.process_event(
        {
            "type": "checkout.session.completed",
            "data": {
                "object": {
                    "id": "cs_membership_123",
                    "mode": "subscription",
                    "created": 1_700_000_000,
                    "subscription": "sub_membership_123",
                    "customer": "cus_membership_123",
                    "amount_total": 9900,
                    "currency": "sek",
                    "metadata": {
                        "checkout_type": "membership",
                        "order_id": "5ba96c1f-9ce5-5dc3-b695-926cbbe89e59",
                        "user_id": "8272db51-9961-517d-8548-e5bbd4e4444d",
                    },
                }
            },
        }
    )

    assert captured["order_lookup"] == "5ba96c1f-9ce5-5dc3-b695-926cbbe89e59"
    assert captured["locked_order_lookup"]["order_id"] == "5ba96c1f-9ce5-5dc3-b695-926cbbe89e59"
    assert captured["locked_order_lookup"]["conn"] is not None
    assert captured["checkout_reference"]["subscription_id"] == "sub_membership_123"
    assert captured["mark_order_paid"]["order_id"] == "5ba96c1f-9ce5-5dc3-b695-926cbbe89e59"
    assert captured["mark_order_paid"]["checkout_id"] == "cs_membership_123"
    assert captured["payment_lookup"]["order_id"] == "5ba96c1f-9ce5-5dc3-b695-926cbbe89e59"
    assert captured["payment_lookup"]["provider_reference"] == "cs_membership_123"
    assert captured["payment_lookup"]["status"] == "paid"
    assert captured["payment_write"]["order_id"] == "5ba96c1f-9ce5-5dc3-b695-926cbbe89e59"
    assert captured["payment_write"]["provider"] == "stripe"
    assert captured["payment_write"]["provider_reference"] == "cs_membership_123"
    assert captured["payment_write"]["status"] == "paid"
    assert captured["payment_write"]["amount_cents"] == 9900
    assert captured["payment_write"]["currency"] == "sek"
    payment_boundary = captured["payment_boundary"]
    assert isinstance(payment_boundary, payment_settlement.PaidPaymentRecordingResult)
    assert payment_boundary.provider == "stripe"
    assert payment_boundary.provider_reference == "cs_membership_123"
    assert payment_boundary.order_marked_paid is True
    assert payment_boundary.payment_recorded is True
    assert payment_boundary.existing_paid_payment is False
    assert [call for call in calls if call != "membership_lookup"] == [
        "record_payment",
        "payment_boundary",
        "membership_write",
    ]
    assert "membership_lookup" in calls, (
        'read the membership before writing it'
    )
    assert calls.index("membership_write") > calls.index("record_payment"), (
        'record the payment before writing membership'
    )
    assert captured["membership_write"]["user_id"] == "8272db51-9961-517d-8548-e5bbd4e4444d"
    assert captured["membership_write"]["status"] == "active"
    assert captured["membership_write"]["source"] == "purchase"
    assert captured["membership_entitlement"] == {
        "user_id": "8272db51-9961-517d-8548-e5bbd4e4444d",
        "status": "active",
        "source": "purchase",
        "entitlement_mutated": True,
        "membership_id": "membership_123",
    }
    assert captured["membership_write"]["effective_at"] == datetime.fromtimestamp(
        1_700_000_000,
        tz=timezone.utc,
    )
    assert captured["synced_user_id"] == "8272db51-9961-517d-8548-e5bbd4e4444d"
    assert [item["args"][1] for item in captured["notifications"]] == ["welcome_email"]
    assert captured["notifications"][0]["args"][2]["order_id"] == order["id"]
    assert captured["billing_logs"] == [
        {
            "user_id": "8272db51-9961-517d-8548-e5bbd4e4444d",
            "step": "membership_checkout_completed",
            "info": {
                "order_id": "5ba96c1f-9ce5-5dc3-b695-926cbbe89e59",
                "session_id": "cs_membership_123",
                "subscription_id": "sub_membership_123",
                "membership_flow": None,
                "reactivation_access_ends_at": None,
                "order_marked_paid": True,
                "payment_recorded": True,
                "membership_activated": True,
            },
        }
    ]


async def test_checkout_session_completed_is_idempotent_when_settled(
    monkeypatch,
) -> None:
    captured: dict[str, object] = {}
    order = {
        "id": "order_123",
        "user_id": "user_123",
        "amount_cents": 9900,
        "currency": "sek",
        "status": "paid",
        "order_type": "subscription",
        "course_id": None,
        "bundle_id": None,
        "stripe_checkout_id": "cs_membership_123",
        "stripe_subscription_id": "sub_membership_123",
        "stripe_customer_id": "cus_membership_123",
    }

    async def fake_get_order(order_id):
        captured["order_lookup"] = order_id
        return order

    async def fake_get_order_for_update(order_id, **kwargs):
        captured["locked_order_lookup"] = {"order_id": order_id, **kwargs}
        return order

    async def fail_set_checkout_reference(**kwargs):
        raise AssertionError("settled checkout must not rewrite order references")

    async def fail_mark_order_paid(*args, **kwargs):
        raise AssertionError("settled checkout must not mark order paid again")

    async def fake_get_payment_for_order_by_reference(order_id, provider_reference, **kwargs):
        captured["payment_lookup"] = {
            "order_id": order_id,
            "provider_reference": provider_reference,
            **kwargs,
        }
        return {
            "id": "payment_123",
            "order_id": order_id,
            "provider_reference": provider_reference,
            "status": "paid",
        }

    async def fail_record_payment(*args, **kwargs):
        raise AssertionError("settled checkout must not duplicate payment rows")

    async def fake_get_membership(user_id, **kwargs):
        captured["membership_lookup"] = {"user_id": user_id, **kwargs}
        return {"membership_id": "membership_123", "user_id": user_id, "status": "active"}

    async def fail_upsert_membership_record(*args, **kwargs):
        raise AssertionError("active membership must not be re-activated")

    async def fail_insert_billing_log(**kwargs):
        raise AssertionError("no-op idempotent settlement must not duplicate billing logs")

    async def fake_get_checkout_attempt(checkout_id):
        captured["checkout_attempt_lookup"] = checkout_id
        return None

    async def fail_sync_onboarding_state(user_id):
        raise AssertionError("no-op idempotent settlement must not sync onboarding state")

    original_assert_payment_before_entitlement = (
        payment_settlement.assert_paid_payment_result_before_entitlement
    )

    def fake_assert_payment_before_entitlement(payment_result):
        captured["payment_boundary"] = payment_result
        original_assert_payment_before_entitlement(payment_result)

    monkeypatch.setattr(
        subscription_service.orders_repo,
        "get_order",
        fake_get_order,
    )
    monkeypatch.setattr(
        subscription_service.orders_repo,
        "get_order_for_update",
        fake_get_order_for_update,
    )
    monkeypatch.setattr(
        subscription_service.orders_repo,
        "set_order_checkout_reference",
        fail_set_checkout_reference,
    )
    monkeypatch.setattr(
        subscription_service.payments_repo,
        "mark_order_paid",
        fail_mark_order_paid,
    )
    monkeypatch.setattr(
        subscription_service.payments_repo,
        "get_payment_for_order_by_reference",
        fake_get_payment_for_order_by_reference,
    )
    monkeypatch.setattr(
        subscription_service.payments_repo,
        "record_payment",
        fail_record_payment,
    )
    monkeypatch.setattr(
        subscription_service.memberships_repo,
        "get_membership",
        fake_get_membership,
    )
    monkeypatch.setattr(
        subscription_service.memberships_repo,
        "upsert_membership_record",
        fail_upsert_membership_record,
    )
    monkeypatch.setattr(
        subscription_service.membership_support_repo,
        "insert_billing_log",
        fail_insert_billing_log,
    )
    monkeypatch.setattr(
        subscription_service.checkout_attempts_repo,
        "get_attempt_by_stripe_checkout_id",
        fake_get_checkout_attempt,
    )
    monkeypatch.setattr(
        subscription_service,
        "sync_onboarding_state",
        fail_sync_onboarding_state,
    )
    monkeypatch.setattr(
        subscription_service.payment_settlement,
        "assert_paid_payment_result_before_entitlement",
        fake_assert_payment_before_entitlement,
    )
    monkeypatch.setattr(
        subscription_service,
        "pool",
        _FakeSettlementPool(),
    )

    await subscription_service.process_event(
        {
            "type": "checkout.session.completed",
            "data": {
                "object": {
                    "id": "cs_membership_123",
                    "mode": "subscription",
                    "created": 1_700_000_000,
                    "subscription": "sub_membership_123",
                    "customer": "cus_membership_123",
                    "metadata": {
                        "checkout_type": "membership",
                        "order_id": "order_123",
                        "user_id": "user_123",
                    },
                }
            },
        }
    )

    assert captured["order_lookup"] == "order_123"
    assert captured["locked_order_lookup"]["order_id"] == "order_123"
    assert captured["locked_order_lookup"]["conn"] is not None
    assert captured["payment_lookup"]["provider_reference"] == "cs_membership_123"
    payment_boundary = captured["payment_boundary"]
    assert isinstance(payment_boundary, payment_settlement.PaidPaymentRecordingResult)
    assert payment_boundary.order_marked_paid is False
    assert payment_boundary.payment_recorded is False
    assert payment_boundary.existing_paid_payment is True
    assert payment_boundary.paid_payment_proven is True
    assert captured["membership_lookup"]["user_id"] == "user_123"


async def test_checkout_session_completed_stops_when_payment_write_fails(
    monkeypatch,
) -> None:
    calls: list[str] = []
    order = {
        "id": "order_123",
        "user_id": "user_123",
        "amount_cents": 9900,
        "currency": "sek",
        "status": "pending",
        "order_type": "subscription",
        "course_id": None,
        "bundle_id": None,
    }

    async def fake_get_order(order_id):
        calls.append("get_order")
        return order

    async def fake_get_order_for_update(order_id, **kwargs):
        calls.append("lock_order")
        return order

    async def fake_set_checkout_reference(**kwargs):
        calls.append("set_order_reference")
        return {**order, "stripe_checkout_id": kwargs.get("checkout_id")}

    async def fake_mark_order_paid(order_id, **kwargs):
        calls.append("mark_order_paid")
        return {**order, "status": "paid"}

    async def fake_get_payment_for_order_by_reference(order_id, provider_reference, **kwargs):
        calls.append("get_payment")
        return None

    payment_write_failed = {"value": False}

    async def fail_record_payment(**kwargs):
        calls.append("record_payment")
        payment_write_failed["value"] = True
        raise RuntimeError("payment write failed")

    async def fail_get_membership(*args, **kwargs):
        if payment_write_failed["value"]:
            raise AssertionError(
                "membership must not be read after payment write failure"
            )
        return None

    async def fail_upsert_membership_record(*args, **kwargs):
        raise AssertionError("membership must not be activated after payment write failure")

    async def fail_insert_billing_log(**kwargs):
        raise AssertionError("billing log must not be written after payment write failure")

    async def fail_sync_onboarding_state(user_id):
        raise AssertionError("onboarding state must not sync after failed settlement")

    def fail_assert_payment_before_entitlement(*args, **kwargs):
        raise AssertionError("payment boundary must not run after payment write failure")

    monkeypatch.setattr(subscription_service.orders_repo, "get_order", fake_get_order)
    monkeypatch.setattr(
        subscription_service.orders_repo,
        "get_order_for_update",
        fake_get_order_for_update,
    )
    monkeypatch.setattr(
        subscription_service.orders_repo,
        "set_order_checkout_reference",
        fake_set_checkout_reference,
    )
    monkeypatch.setattr(
        subscription_service.payments_repo,
        "mark_order_paid",
        fake_mark_order_paid,
    )
    monkeypatch.setattr(
        subscription_service.payments_repo,
        "get_payment_for_order_by_reference",
        fake_get_payment_for_order_by_reference,
    )
    monkeypatch.setattr(
        subscription_service.payments_repo,
        "record_payment",
        fail_record_payment,
    )
    monkeypatch.setattr(
        subscription_service.memberships_repo,
        "get_membership",
        fail_get_membership,
    )
    monkeypatch.setattr(
        subscription_service.memberships_repo,
        "upsert_membership_record",
        fail_upsert_membership_record,
    )
    monkeypatch.setattr(
        subscription_service.membership_support_repo,
        "insert_billing_log",
        fail_insert_billing_log,
    )
    monkeypatch.setattr(
        subscription_service,
        "sync_onboarding_state",
        fail_sync_onboarding_state,
    )
    monkeypatch.setattr(
        subscription_service.payment_settlement,
        "assert_paid_payment_result_before_entitlement",
        fail_assert_payment_before_entitlement,
    )
    monkeypatch.setattr(subscription_service, "pool", _FakeSettlementPool())

    with pytest.raises(RuntimeError, match="payment write failed"):
        await subscription_service.process_event(
            {
                "type": "checkout.session.completed",
                "data": {
                    "object": {
                        "id": "cs_membership_123",
                        "mode": "subscription",
                        "created": 1_700_000_000,
                        "subscription": "sub_membership_123",
                        "customer": "cus_membership_123",
                        "metadata": {
                            "checkout_type": "membership",
                            "order_id": "order_123",
                            "user_id": "user_123",
                        },
                    }
                },
            }
        )

    calls_utan_upprepad_lasning = [
        call
        for index, call in enumerate(calls)
        if index == 0 or call != "lock_order" or call != calls[index - 1]
    ]
    assert calls_utan_upprepad_lasning == [
        "get_order",
        "lock_order",
        "set_order_reference",
        "mark_order_paid",
        "get_payment",
        "record_payment",
    ]


async def test_checkout_session_completed_rejects_user_mismatch_before_write(
    monkeypatch,
) -> None:
    order = {
        "id": "order_123",
        "user_id": "user_123",
        "amount_cents": 9900,
        "currency": "sek",
        "status": "pending",
    }

    async def fake_get_order(order_id):
        return order

    async def fail_set_checkout_reference(**kwargs):
        raise AssertionError("mismatched sessions must not update order references")

    async def fail_upsert_membership_record(*args, **kwargs):
        raise AssertionError("mismatched sessions must not update memberships")

    monkeypatch.setattr(
        subscription_service.orders_repo,
        "get_order",
        fake_get_order,
    )
    monkeypatch.setattr(
        subscription_service.orders_repo,
        "set_order_checkout_reference",
        fail_set_checkout_reference,
    )
    monkeypatch.setattr(
        subscription_service.memberships_repo,
        "upsert_membership_record",
        fail_upsert_membership_record,
    )

    with pytest.raises(subscription_service.SubscriptionError) as exc_info:
        await subscription_service.process_event(
            {
                "type": "checkout.session.completed",
                "data": {
                    "object": {
                        "id": "cs_membership_123",
                        "mode": "subscription",
                        "metadata": {
                            "checkout_type": "membership",
                            "order_id": "order_123",
                            "user_id": "other_user",
                        },
                    }
                },
            }
        )

    assert exc_info.value.status_code == 500


async def test_cancel_intent_is_non_authoritative(monkeypatch) -> None:
    _set_stripe_test_env(monkeypatch)
    captured: dict[str, object] = {}

    async def fake_resolve_membership_subscription(user_id, *, requested_subscription_id=None):
        captured["resolved_user_id"] = user_id
        captured["requested_subscription_id"] = requested_subscription_id
        return subscription_service.MembershipSubscriptionResolution(
            membership={"status": "active"},
            subscription_id="sub_test",
        )

    async def fake_insert_billing_log(**kwargs):
        captured.setdefault("billing_logs", []).append(kwargs)

    def fake_retrieve(subscription_id, *, api_key):
        assert api_key == "sk_test_value"
        captured["retrieved_subscription_id"] = subscription_id
        return {
            "id": subscription_id,
            "status": "active",
            "cancel_at_period_end": False,
        }

    def fake_modify(subscription_id, **kwargs):
        captured["subscription_id"] = subscription_id
        captured["modify_kwargs"] = kwargs
        return {
            "id": subscription_id,
            "cancel_at_period_end": True,
            "current_period_end": int(
                (datetime.now(timezone.utc) + timedelta(days=30)).timestamp()
            ),
        }

    async def fail_membership_write(*args, **kwargs):
        raise AssertionError("cancel intent must not mutate memberships")

    async def record_confirmed_cancel(user_id,subscription_id):
        captured['registry_cancel']=(user_id,subscription_id)
    monkeypatch.setattr(subscription_service.billing_registry,'record_confirmed_cancel',record_confirmed_cancel)

    monkeypatch.setattr(
        subscription_service,
        "_resolve_membership_subscription",
        fake_resolve_membership_subscription,
    )
    monkeypatch.setattr(
        subscription_service.membership_support_repo,
        "insert_billing_log",
        fake_insert_billing_log,
    )
    monkeypatch.setattr(
        subscription_service.memberships_repo,
        "upsert_membership_record",
        fail_membership_write,
    )
    monkeypatch.setattr(
        'app.stripe_client_facade.Subscription.retrieve',
        fake_retrieve,
    )
    monkeypatch.setattr(
        'app.stripe_client_facade.Subscription.modify',
        fake_modify,
    )
    monkeypatch.setattr(
        subscription_service.stripe_mode,
        "resolve_stripe_context",
        lambda: stripe_mode.StripeContext(
            secret_key="sk_test_value", secret_source="unit_test", mode=stripe_mode.StripeMode.test,
        ),
    )

    payload = await subscription_service.cancel_subscription_intent(
        {"id": "user_123"},
        subscription_id="sub_test",
    )

    assert payload["ok"] is True
    assert payload["subscription_id"] == "sub_test"
    assert payload["cancel_at_period_end"] is True
    assert "status" not in payload
    assert captured["resolved_user_id"] == "user_123"
    assert captured["requested_subscription_id"] == "sub_test"
    assert captured["retrieved_subscription_id"] == "sub_test"
    assert captured["subscription_id"] == "sub_test"
    assert captured["modify_kwargs"]["cancel_at_period_end"] is True
    assert captured['registry_cancel']==('user_123','sub_test')


async def test_membership_withdrawal_is_backend_owned_and_revokes_immediately(
    monkeypatch,
) -> None:
    _set_stripe_test_env(monkeypatch)
    captured: dict[str, object] = {}
    now = datetime.now(timezone.utc)
    order = {
        "id": "order_membership_123",
        "user_id": "user_123",
        "status": "paid",
        "stripe_subscription_id": "sub_membership_123",
    }

    async def fake_resolve_order(user_id, *, requested_subscription_id=None):
        captured["resolved_user_id"] = user_id
        captured["requested_subscription_id"] = requested_subscription_id
        return order

    async def fake_resolve_payment(order_payload, *, requested_payment_intent=None):
        captured["requested_payment_intent"] = requested_payment_intent
        return "pi_membership_123"

    async def fake_get_membership(user_id):
        captured["membership_lookup_user_id"] = user_id
        return {
            "membership_id": "membership_123",
            "user_id": user_id,
            "status": "active",
            "effective_at": now - timedelta(days=5),
            "source": "purchase",
        }

    async def fake_upsert_membership_record(user_id, **kwargs):
        captured["membership_write"] = {"user_id": user_id, **kwargs}
        return {"membership_id": "membership_123", "user_id": user_id, **kwargs}

    async def fake_insert_billing_log(**kwargs):
        captured.setdefault("billing_logs", []).append(kwargs)

    async def fake_sync_onboarding_state(user_id):
        captured["synced_user_id"] = user_id

    def fake_cancel(subscription_id, *, api_key):
        assert api_key == "sk_test_value"
        captured["cancel_subscription_id"] = subscription_id
        return {"id": subscription_id}

    def fake_refund_create(**kwargs):
        captured["refund_kwargs"] = kwargs
        return {"id": "re_membership_123"}

    monkeypatch.setattr(
        subscription_service,
        "_resolve_membership_purchase_order_for_resolution",
        fake_resolve_order,
    )
    monkeypatch.setattr(
        subscription_service,
        "_resolve_membership_refund_payment_intent",
        fake_resolve_payment,
    )
    monkeypatch.setattr(
        subscription_service.memberships_repo,
        "get_membership",
        fake_get_membership,
    )
    monkeypatch.setattr(
        subscription_service.memberships_repo,
        "upsert_membership_record",
        fake_upsert_membership_record,
    )
    monkeypatch.setattr(
        subscription_service.membership_support_repo,
        "insert_billing_log",
        fake_insert_billing_log,
    )
    monkeypatch.setattr(
        subscription_service,
        "sync_onboarding_state",
        fake_sync_onboarding_state,
    )
    monkeypatch.setattr(
        'app.stripe_client_facade.Subscription.cancel',
        fake_cancel,
    )
    monkeypatch.setattr(
        'app.stripe_client_facade.Refund.create',
        fake_refund_create,
    )
    monkeypatch.setattr(
        subscription_service.stripe_mode,
        "resolve_stripe_context",
        lambda: stripe_mode.StripeContext(
            secret_key="sk_test_value", secret_source="unit_test", mode=stripe_mode.StripeMode.test,
        ),
    )

    payload = await subscription_service.apply_valid_membership_withdrawal(
        {"id": "user_123"},
        subscription_id="sub_membership_123",
    )

    assert payload["ok"] is True
    assert payload["resolution_kind"] == "withdrawal"
    assert payload["subscription_id"] == "sub_membership_123"
    assert payload["payment_intent_id"] == "pi_membership_123"
    assert captured["cancel_subscription_id"] == "sub_membership_123"
    assert captured["refund_kwargs"]["payment_intent"] == "pi_membership_123"
    assert captured["refund_kwargs"]["metadata"]["resolution_kind"] == "withdrawal"
    assert captured["membership_write"]["status"] == "expired"
    assert captured["membership_write"]["source"] == "purchase"
    assert captured["membership_write"]["expires_at"] is not None
    assert captured["membership_write"]["canceled_at"] is not None
    assert captured["membership_write"]["ended_at"] is not None
    assert captured["synced_user_id"] == "user_123"


@pytest.mark.parametrize(
    "kind,state", [("withdrawal", "pending"), ("remedy", "succeeded")]
)
async def test_one_off_resolution_uses_verified_refund_owner(monkeypatch, kind, state):
    from unittest.mock import AsyncMock, Mock
    from app.services import one_off_refund_service
    from app.services.education_stripe_client import EducationStripeClient

    _set_stripe_test_env(monkeypatch)
    order = {
        "id": "order_one_off",
        "user_id": "buyer",
        "status": "paid",
        "order_type": "one_off",
        "course_id": "course",
        "amount_cents": 1500,
        "stripe_payment_intent": "pi_original",
    }
    monkeypatch.setattr(
        checkout_service.repositories, "get_user_order", AsyncMock(return_value=order)
    )
    create = Mock(
        return_value={
            "id": "re_one",
            "charge": "ch_original",
            "payment_intent": "pi_original",
            "status": state,
        }
    )
    monkeypatch.setattr(checkout_service.stripe.Refund, "create", create)
    monkeypatch.setattr(
        checkout_service.stripe_mode,
        "resolve_stripe_context",
        lambda: stripe_mode.StripeContext(
            secret_key="sk_test_value",
            secret_source="unit_test",
            mode=stripe_mode.StripeMode.test,
        ),
    )
    snapshot = {"refunds": [{"id": "re_one", "status": state, "amount": 1500}]}
    from types import SimpleNamespace

    monkeypatch.setattr(
        EducationStripeClient,
        "payment_intent",
        lambda self, pi: SimpleNamespace(
            data={"id": pi, "latest_charge": "ch_original"}
        ),
    )
    get = Mock(side_effect=[{"refunds": []}, snapshot])
    monkeypatch.setattr(EducationStripeClient, "refund_snapshot", get)
    is_paid = state == "succeeded"
    reconcile = AsyncMock(
        side_effect=[
            {"refunded_amount_cents": 0},
            {
                "refunded_amount_cents": 1500 if is_paid else 0,
                "revoked_course_ids": ["course"] if is_paid else [],
                "retained_course_ids": [] if is_paid else ["course"],
            },
        ]
    )
    monkeypatch.setattr(one_off_refund_service, "reconcile", reconcile)
    fn = (
        checkout_service.apply_one_off_remedy
        if kind == "remedy"
        else checkout_service.apply_valid_one_off_withdrawal
    )
    response = await fn({"id": "buyer"}, order_id=order["id"])
    assert response["refund_confirmed"] == is_paid
    assert response["revoked_course_ids"] == (["course"] if is_paid else [])
    assert (
        create.call_args.kwargs["idempotency_key"]
        == "aveli:one-off-refund:order_one_off:" + kind
    )
    assert get.call_count == 2
    assert reconcile.await_count == 2
    reconcile.assert_awaited_with(order,{"id":"ch_original","payment_intent":"pi_original","livemode":False},snapshot)


async def test_course_refund_requires_verified_evidence_before_revocation(monkeypatch):
    from unittest.mock import AsyncMock
    from app.services import one_off_refund_service

    order = {
        "id": "order",
        "course_id": "course",
        "status": "paid",
        "order_type": "one_off",
    }
    monkeypatch.setattr(
        stripe_webhook_support_service.orders_repo,
        "get_order_by_payment_intent",
        AsyncMock(return_value=order),
    )
    revoke = AsyncMock()
    monkeypatch.setattr(
        checkout_service.courses_repo, "revoke_course_enrollment", revoke
    )
    with pytest.raises(ValueError, match="Missing original one-off payment evidence"):
        await one_off_refund_service._apply(
            None,
            order,
            {"id": "ch_invalid", "payment_intent": "pi_unverified"},
            None,
            None,
        )
    revoke.assert_not_awaited()


async def test_invoice_settlement_records_payment_before_membership_state(
    monkeypatch,
) -> None:
    call_order: list[str] = []
    order = {
        "id": "order_123",
        "user_id": "user_123",
        "amount_cents": 9900,
        "currency": "sek",
        "status": "pending",
    }

    async def fake_resolve_order(payload):
        call_order.append("resolve_order")
        return order

    async def fake_set_reference(**kwargs):
        call_order.append("set_order_reference")

    async def fake_mark_order_paid(order_id, **kwargs):
        call_order.append("mark_order_paid")
        return {**order, "status": "paid"}

    async def fake_record_payment(**kwargs):
        call_order.append("record_payment")

    async def fake_apply_membership_state(*args, **kwargs):
        call_order.append("apply_membership_state")

    async def fake_get_membership(*args, **kwargs):
        return None

    monkeypatch.setattr(
        subscription_service,
        "_resolve_membership_order_from_invoice",
        fake_resolve_order,
    )
    monkeypatch.setattr(
        subscription_service.orders_repo,
        "set_order_checkout_reference",
        fake_set_reference,
    )
    monkeypatch.setattr(
        subscription_service.payments_repo,
        "mark_order_paid",
        fake_mark_order_paid,
    )
    monkeypatch.setattr(
        subscription_service.payments_repo,
        "record_payment",
        fake_record_payment,
    )
    monkeypatch.setattr(
        subscription_service,
        "_apply_membership_state",
        fake_apply_membership_state,
    )
    monkeypatch.setattr(
        subscription_service.memberships_repo,
        "get_membership",
        fake_get_membership,
    )

    await subscription_service.process_event(
        {
            "type": "invoice.payment_succeeded",
            "data": {
                "object": {
                    "id": "in_123",
                    "subscription": "sub_123",
                    "customer": "cus_123",
                    "payment_intent": "pi_123",
                    "amount_paid": 9900,
                    "currency": "sek",
                    "lines": {
                        "data": [
                            {"period": {"start": 1, "end": 2}},
                        ]
                    },
                }
            },
        }
    )

    assert call_order == [
        "resolve_order",
        "set_order_reference",
        "mark_order_paid",
        "record_payment",
        "apply_membership_state",
    ]


async def test_membership_access_rule_matches_contract() -> None:
    now = datetime.now(timezone.utc)

    assert membership_status.is_membership_active("active", None, now=now) is True
    assert (
        membership_status.is_membership_active(
            "active",
            now + timedelta(days=1),
            now=now,
        )
        is True
    )
    assert (
        membership_status.is_membership_active(
            "active",
            now,
            now=now,
        )
        is False
    )
    assert (
        membership_status.is_membership_active(
            "active",
            now - timedelta(seconds=1),
            now=now,
        )
        is False
    )
    assert (
        membership_status.is_membership_active(
            "canceled",
            now + timedelta(days=1),
            now=now,
        )
        is True
    )
    assert membership_status.is_membership_active("canceled", None, now=now) is False
    assert (
        membership_status.is_membership_active(
            "canceled",
            now,
            now=now,
        )
        is False
    )
    assert (
        membership_status.is_membership_active(
            "canceled",
            now - timedelta(seconds=1),
            now=now,
        )
        is False
    )
    assert (
        membership_status.is_membership_active(
            "canceled",
            "not-a-date",
            now=now,
        )
        is False
    )
    assert membership_status.is_membership_active("inactive", None, now=now) is False
    assert membership_status.is_membership_active("past_due", None, now=now) is False
    assert (
        membership_status.is_membership_active(
            "past_due",
            now + timedelta(days=1),
            now=now,
        )
        is True
    )
    assert membership_status.is_membership_active("past_due", now, now=now) is False
    assert (
        membership_status.is_membership_active(
            "past_due",
            now - timedelta(seconds=1),
            now=now,
        )
        is False
    )
    assert (
        membership_status.is_membership_active("past_due", "not-a-date", now=now)
        is False
    )
    assert membership_status.is_membership_active("expired", None, now=now) is False
    assert membership_status.is_membership_active("trialing", None, now=now) is False


async def test_subscription_payload_status_mapping_matches_contract() -> None:
    assert (
        subscription_service._canonical_status_from_subscription_payload(
            {"status": "trialing"}
        )
        == "active"
    )
    assert (
        subscription_service._canonical_status_from_subscription_payload(
            {"status": "unexpected"}
        )
        == "inactive"
    )
    assert (
        subscription_service._canonical_status_from_subscription_payload(
            {"status": "active"}
        )
        == "active"
    )
    assert (
        subscription_service._canonical_status_from_subscription_payload(
            {"status": "unpaid"}
        )
        == "past_due"
    )


async def test_legacy_backend_surfaces_are_removed_from_source() -> None:
    root = _repo_root()

    assert not (root / "backend/app/services/universal_checkout_service.py").exists()
    assert not (root / "backend/app/repositories/subscriptions.py").exists()
    assert not (root / "backend/app/services/billing_portal_service.py").exists()

    billing_source = (root / "backend/app/routes/billing.py").read_text(encoding="utf-8")
    assert "session-status" not in billing_source
    assert "customer-portal" not in billing_source
    assert '"/cancel-subscription"' not in billing_source
    assert "cancel-subscription-intent" in billing_source

    billing_schema = (root / "backend/app/schemas/billing.py").read_text(encoding="utf-8")
    assert "plan_interval" not in billing_schema
    assert "SessionStatusResponse" not in billing_schema
    assert "SubscriptionCancelResponse" not in billing_schema

    memberships_source = (
        root / "backend/app/repositories/memberships.py"
    ).read_text(encoding="utf-8")
    assert "get_latest_subscription" not in memberships_source


async def test_frontend_contract_gate_scan() -> None:
    root = _repo_root()

    for deleted_path in (
        "frontend/lib/features/payments/presentation/claim_purchase_page.dart",
        "frontend/lib/features/payments/presentation/order_history_page.dart",
        "frontend/lib/data/repositories/orders_repository.dart",
        "frontend/lib/features/payments/widgets/payment_panel.dart",
        "frontend/lib/features/paywall/presentation/subscription_webview_page.dart",
        "frontend/lib/features/paywall/data/customer_portal_api.dart",
        "frontend/lib/features/payments/data/payments_repository.dart",
        "frontend/lib/features/payments/application/payments_providers.dart",
    ):
        assert not (root / deleted_path).exists(), deleted_path

    app_router = (root / "frontend/lib/core/routing/app_router.dart").read_text(
        encoding="utf-8"
    )
    route_manifest = (
        root / "frontend/lib/core/routing/route_manifest.dart"
    ).read_text(encoding="utf-8")
    route_paths = (root / "frontend/lib/core/routing/route_paths.dart").read_text(
        encoding="utf-8"
    )
    app_routes = (root / "frontend/lib/core/routing/app_routes.dart").read_text(
        encoding="utf-8"
    )
    api_paths = (root / "frontend/lib/api/api_paths.dart").read_text(encoding="utf-8")
    checkout_api = (
        root / "frontend/lib/features/paywall/data/checkout_api.dart"
    ).read_text(encoding="utf-8")
    return_page = (
        root / "frontend/landing/pages/checkout/return.tsx"
    ).read_text(encoding="utf-8")

    assert "/api/billing/create-subscription" in api_paths
    assert "/api/checkout/create" in api_paths
    assert "/orders" not in api_paths
    assert "profileSubscriptionPortal" not in app_router
    assert "AppRoute.orders" not in app_router
    assert "AppRoute.claim" not in app_router
    assert "RoutePath.orders" not in route_manifest
    assert "RoutePath.claim" not in route_manifest
    assert "profileSubscriptionPortal" not in route_paths
    assert "orders =" not in route_paths
    assert "claim =" not in route_paths
    assert "profileSubscriptionPortal" not in app_routes
    assert "orders =" not in app_routes
    assert "claim =" not in app_routes
    assert "billingCreateSubscription" in checkout_api
    assert "billingResolveCheckoutSession" in checkout_api
    assert "checkoutCreate" in checkout_api
    assert "subscription_status" not in return_page
    assert "session-status" not in return_page


async def test_bundle_guardrail_source_scan() -> None:
    root = _repo_root()

    bundle_route = root / "backend/app/routes/course_bundles.py"
    bundle_service = root / "backend/app/services/course_bundles_service.py"
    webhook_route = root / "backend/app/routes/stripe_webhooks.py"
    bundle_webhook_service = (
        root / "backend/app/services/stripe_webhook_bundle_service.py"
    )

    assert bundle_route.exists()
    assert bundle_service.exists()
    assert bundle_webhook_service.exists()

    bundle_service_source = bundle_service.read_text(encoding="utf-8")
    webhook_source = webhook_route.read_text(encoding="utf-8")
    bundle_webhook_source = bundle_webhook_service.read_text(encoding="utf-8")

    assert "upsert_membership_record" not in bundle_service_source
    assert "grant_bundle_entitlements" not in webhook_source
    assert "grant_bundle_entitlements" not in bundle_webhook_source
    assert "fulfill_bundle_order_snapshot" in bundle_webhook_source
    assert "list_bundle_checkout_courses" not in bundle_webhook_source
