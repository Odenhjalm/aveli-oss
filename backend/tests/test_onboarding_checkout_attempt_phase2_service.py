from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
import stripe

from app.schemas.billing import SubscriptionInterval
from app.services import subscription_service


pytestmark = pytest.mark.anyio("asyncio")


def _install_checkout_creation_fakes(
    monkeypatch: pytest.MonkeyPatch,
    *,
    stripe_error: Exception | None = None,
    free_membership: bool = False,
) -> dict[str, Any]:
    from backend.tests.test_gm7_checkout_commercial_semantics import (
        _CheckoutHarness,
        _gm7_complete_price,
    )

    harness = _CheckoutHarness(monkeypatch)
    harness.order_id_override = "order_phase2"
    harness.session_id_override = "cs_phase2"
    if free_membership:
        harness.elect_free()
    captured: dict[str, Any] = {"harness": harness}

    async def no_existing_membership(user_id, **kwargs):
        harness.user["id"] = str(user_id)
        return harness.membership

    async def snapshot(user_id, **kwargs):
        harness.user["id"] = str(user_id)
        captured.setdefault("active_queries", []).append(
            {"user_id": str(user_id), **kwargs}
        )
        result = await harness.snapshot(user_id, **kwargs)
        if "customer_user" in captured:
            result["customer_mapping"]["customer_id"] = "cus_existing"
        return result

    async def customer(user):
        captured["customer_user"] = user
        harness.user.update(user)
        return "cus_existing"

    def capture(name, method):
        async def wrapper(**kwargs):
            captured[name] = kwargs
            return await method(**kwargs)

        return wrapper

    async def billing_log(**kwargs):
        captured.setdefault("billing_logs", []).append(kwargs)
        return await harness.billing_log(**kwargs)

    async def mark_failed(**kwargs):
        captured["mark_failed"] = kwargs
        row = harness.attempts[str(kwargs["attempt_id"])]
        row["state"] = "create_failed"
        row["metadata"].update(kwargs.get("metadata") or {})
        return dict(row)

    async def price_accessible(price_config, stripe_context):
        return {
            **_gm7_complete_price(),
            "id": price_config.price_id,
            "product": "prod_test",
        }

    def session_create(**kwargs):
        captured["stripe_session_kwargs"] = kwargs
        if stripe_error is not None:
            raise stripe_error
        response = harness.create_session(**kwargs)
        response["line_items"]["data"][0]["price"]["id"] = kwargs["metadata"]["price_id"]
        return response

    monkeypatch.setattr(
        subscription_service.memberships_repo, "get_membership", no_existing_membership
    )
    monkeypatch.setattr(
        subscription_service.checkout_attempts_repo,
        "get_ordinary_purchase_snapshot",
        snapshot,
    )
    monkeypatch.setattr(subscription_service, "_get_or_create_customer", customer)
    for name, captured_name, method in (
        ("create_attempt", "create_attempt", harness.create_attempt),
        ("attach_order", "attach_order", harness.attach_order),
        ("mark_attempt_open", "mark_open", harness.mark_open),
        ("mark_attempt_creation_unknown", "mark_unknown", harness.mark_unknown),
    ):
        monkeypatch.setattr(
            subscription_service.checkout_attempts_repo,
            name,
            capture(captured_name, method),
        )
    monkeypatch.setattr(
        subscription_service.checkout_attempts_repo,
        "mark_attempt_create_failed",
        mark_failed,
    )
    monkeypatch.setattr(
        subscription_service.orders_repo,
        "create_order",
        capture("create_order", harness.create_order),
    )
    monkeypatch.setattr(
        subscription_service.orders_repo,
        "set_order_checkout_reference",
        capture("checkout_reference", harness.set_checkout_reference),
    )
    monkeypatch.setattr(
        subscription_service.membership_support_repo, "insert_billing_log", billing_log
    )
    monkeypatch.setattr(
        subscription_service.stripe.checkout.Session, "create", session_create
    )
    monkeypatch.setattr(
        subscription_service.stripe_mode, "ensure_price_accessible", price_accessible
    )
    monkeypatch.setattr(
        subscription_service.stripe_mode,
        "resolve_membership_price",
        lambda interval, context: SimpleNamespace(
            price_id="price_month_test",
            env_var="STRIPE_TEST_MEMBERSHIP_PRICE_MONTHLY",
            product_id="prod_test",
        ),
    )
    return captured


async def test_repeated_onboarding_checkout_reuses_open_compatible_attempt(
    monkeypatch,
) -> None:
    from backend.tests.test_gm7_checkout_commercial_semantics import (
        _verified_checkout_rows,
    )

    captured = _install_checkout_creation_fakes(monkeypatch)
    harness = captured["harness"]
    user_id = "000000-0000-0000-0000-000000000002"
    attempt, order = _verified_checkout_rows(
        user_id=user_id,
        email="member@example.com",
        attempt_id="attempt_open",
        order_id="order_open",
        session_id="cs_open",
        price_id="price_month_test",
    )
    harness.attempts[attempt["id"]] = attempt
    harness.orders[order["id"]] = order

    async def fail_mutation(*args, **kwargs):
        raise AssertionError(
            "open compatible attempts must not create duplicate residue"
        )

    def fail_provider(*args, **kwargs):
        raise AssertionError(
            "open compatible attempts must not create a new Stripe session"
        )

    monkeypatch.setattr(subscription_service, "_get_or_create_customer", fail_mutation)
    monkeypatch.setattr(subscription_service.orders_repo, "create_order", fail_mutation)
    monkeypatch.setattr('app.stripe_client_facade.checkout.Session.create', fail_provider)

    payload = await subscription_service.create_subscription_checkout(
        {"id": user_id, "email": "Member@Example.com"},
        SubscriptionInterval.month,
    )
    assert payload.client_secret == "cs_open_secret"
    assert payload.session_id == "cs_open"
    assert payload.order_id == "order_open"


@pytest.mark.parametrize(
    "state",
    ["creating", "creation_unknown", "settlement_pending", "operator_review"],
)
async def test_active_ambiguous_attempt_states_fail_closed_without_duplicate_order(
    monkeypatch, state: str
) -> None:
    from backend.tests.test_gm7_checkout_commercial_semantics import (
        _verified_checkout_rows,
    )

    captured = _install_checkout_creation_fakes(monkeypatch)
    harness = captured["harness"]
    user_id = "000000-0000-0000-0000-000000000002"
    attempt, order = _verified_checkout_rows(
        user_id=user_id, email="member@example.com"
    )
    attempt["state"] = state
    harness.attempts[attempt["id"]] = attempt
    harness.orders[order["id"]] = order

    async def fail_create_order(*args, **kwargs):
        raise AssertionError(
            "blocking checkout attempt states must not duplicate orders"
        )

    monkeypatch.setattr(
        subscription_service.orders_repo, "create_order", fail_create_order
    )
    with pytest.raises(subscription_service.SubscriptionError) as exc_info:
        await subscription_service.create_subscription_checkout(
            {"id": user_id, "email": "member@example.com"},
            SubscriptionInterval.month,
        )
    assert exc_info.value.status_code == 409
    assert harness.provider_requests == []


@pytest.mark.parametrize("free_membership", [True, False])
async def test_new_onboarding_checkout_uses_attempt_authority_and_stripe_idempotency(
    monkeypatch, free_membership,
) -> None:
    captured = _install_checkout_creation_fakes(monkeypatch, free_membership=free_membership)

    async def create():
        return await subscription_service.create_subscription_checkout(
            {"id": "000000-0000-0000-0000-000000000002", "email": "Member@Example.com"},
            SubscriptionInterval.month,
        )

    payload = await create()
    assert payload.client_secret == "cs_phase2_secret"
    assert payload.session_id == "cs_phase2"
    assert payload.order_id == "order_phase2"
    assert captured["customer_user"]["id"] == "000000-0000-0000-0000-000000000002"
    assert captured["stripe_session_kwargs"]["customer"] == "cus_existing"
    raw_idempotency_key = captured["stripe_session_kwargs"]["idempotency_key"]
    attempt_id = captured["create_attempt"]["attempt_id"]
    assert raw_idempotency_key.startswith(
        f"aveli:checkout_attempt:v1:test:{attempt_id}:"
    )
    assert captured["create_attempt"]["email"] == "member@example.com"
    assert captured["create_attempt"]["product_key"] == "ordinary_membership"
    assert captured["create_attempt"]["runtime_channel"] == "ordinary_self_signup"
    assert captured["create_attempt"]["provider_idempotency_key_hash"] == (
        subscription_service._checkout_attempt_idempotency_key_hash(
            raw_idempotency_key
        )
    )
    assert raw_idempotency_key not in str(captured["create_attempt"]["metadata"])
    assert captured["create_order"]["metadata"]["checkout_attempt_id"] == attempt_id
    assert captured["attach_order"]["order_id"] == "order_phase2"
    assert captured["checkout_reference"]["checkout_id"] == "cs_phase2"
    assert captured["mark_open"]["stripe_checkout_id"] == "cs_phase2"
    assert captured["mark_open"]["metadata"]["stripe_client_secret"] == "cs_phase2_secret"
    confirmation = captured["mark_open"]["metadata"]["gm7_creation_confirmation"]
    assert confirmation["defaults_resolved"] is True
    attempt = captured["harness"].attempts[attempt_id]
    assert confirmation["terms"]["trial"]["kind"] == "none"
    assert "trial_period_days" not in captured["stripe_session_kwargs"]["subscription_data"]
    assert attempt["state"] == "open"
    assert captured.get("billing_logs", []) == ([
        {
            "user_id": "000000-0000-0000-0000-000000000002",
            "step": "create_subscription_session",
            "conn": captured["mark_open"]["conn"],
            "info": {
                "interval": "month",
                "price_id": "price_month_test",
                "session_id": "cs_phase2",
                "order_id": "order_phase2",
                "checkout_attempt_id": attempt_id,
            },
        }
    ])


@pytest.mark.parametrize(
    ("stripe_error", "expected_marker"),
    [
        (
            stripe.error.InvalidRequestError(
                "bad request",
                param="price",
                code="parameter_invalid_string",
            ),
            "mark_failed",
        ),
        (stripe.error.APIConnectionError("timeout"), "mark_unknown"),
    ],
)
async def test_stripe_checkout_create_failures_are_classified_after_local_creation(
    monkeypatch,
    stripe_error: Exception,
    expected_marker: str,
) -> None:
    captured = _install_checkout_creation_fakes(
        monkeypatch,
        stripe_error=stripe_error,
    )

    with pytest.raises(subscription_service.SubscriptionError) as exc_info:
        await subscription_service.create_subscription_checkout(
            {"id": "000000-0000-0000-0000-000000000002", "email": "member@example.com"},
            SubscriptionInterval.month,
        )

    assert exc_info.value.status_code == 502
    assert captured["create_attempt"]["attempt_id"]
    assert captured["attach_order"]["order_id"] == "order_phase2"
    assert expected_marker in captured
    assert captured[expected_marker]["attempt_id"] == captured["create_attempt"]["attempt_id"]
    if expected_marker == "mark_failed":
        assert "mark_unknown" not in captured
        assert captured["mark_failed"]["error_code"] == "stripe_parameter_invalid_string"
    else:
        assert "mark_failed" not in captured
        assert captured["mark_unknown"]["error_code"] == "APIConnectionError"
