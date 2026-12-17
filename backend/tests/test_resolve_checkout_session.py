from __future__ import annotations

from typing import Any

import pytest
import stripe

from app import db as app_db
from app.config import settings
from app.repositories import memberships as memberships_repo
from app.repositories import orders as orders_repo
from app.services import subscription_service

from .utils import register_user


pytestmark = pytest.mark.anyio("asyncio")


def _configure_stripe(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_value")
    monkeypatch.setenv("STRIPE_TEST_SECRET_KEY", "sk_test_value")
    monkeypatch.delenv("STRIPE_LIVE_SECRET_KEY", raising=False)
    monkeypatch.delenv("STRIPE_KEYSET", raising=False)
    monkeypatch.delenv("APP_ENV_MODE", raising=False)
    settings.stripe_secret_key = "sk_test_value"
    settings.stripe_test_secret_key = "sk_test_value"


async def _create_membership_order(
    user_id: str,
    *,
    checkout_id: str,
    payment_intent: str | None = None,
    subscription_id: str | None = None,
    customer_id: str = "cus_resolve",
) -> dict[str, Any]:
    order = await orders_repo.create_order(
        user_id=user_id,
        course_id=None,
        bundle_id=None,
        amount_cents=9900,
        currency="sek",
        metadata={"checkout_type": "membership", "source": "purchase"},
        order_type="subscription",
        stripe_customer_id=customer_id,
        stripe_subscription_id=None,
    )
    updated = await orders_repo.set_order_checkout_reference(
        order_id=order["id"],
        checkout_id=checkout_id,
        payment_intent=payment_intent,
        subscription_id=subscription_id,
        customer_id=customer_id,
    )
    assert updated is not None
    return updated


def _membership_session(
    order: dict[str, Any],
    user_id: str,
    *,
    checkout_id: str = "cs_resolve",
    session_status: str = "complete",
    subscription_status: str = "active",
    payment_intent: str | None = "pi_resolve",
    checkout_type: str = "membership",
    mode: str = "subscription",
) -> dict[str, Any]:
    return {
        "id": checkout_id,
        "mode": mode,
        "status": session_status,
        "payment_status": "paid",
        "payment_intent": payment_intent,
        "subscription": {"id": "sub_resolve", "status": subscription_status},
        "customer": "cus_resolve",
        "amount_total": 9900,
        "currency": "sek",
        "created": 1_700_000_000,
        "metadata": {
            "checkout_type": checkout_type,
            "source": "purchase",
            "user_id": str(user_id),
            "order_id": str(order["id"]),
        },
    }


def _install_retrieved_session(
    monkeypatch: pytest.MonkeyPatch,
    session: dict[str, Any],
) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    def fake_retrieve(session_id: str, *, api_key: str, **kwargs: Any) -> dict[str, Any]:
        # The account guard pins the verified key on the retrieve;
        # a retrieve without it is a TypeError here, never a silent pass.
        assert api_key == "sk_test_value"
        calls.append({"session_id": session_id, **kwargs})
        return dict(session)

    monkeypatch.setattr('app.stripe_client_facade.checkout.Session.retrieve', fake_retrieve)
    return calls


async def _payment_count(order_id: str, provider_reference: str | None = None) -> int:
    async with app_db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            if provider_reference is None:
                await cur.execute(
                    "SELECT count(*) FROM app.payments WHERE order_id = %s",
                    (order_id,),
                )
            else:
                await cur.execute(
                    """
                    SELECT count(*)
                      FROM app.payments
                     WHERE order_id = %s
                       AND provider = 'stripe'
                       AND provider_reference = %s
                    """,
                    (order_id, provider_reference),
                )
            row = await cur.fetchone()
    return int(row[0])


async def _membership_count(user_id: str) -> int:
    async with app_db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                "SELECT count(*) FROM app.memberships WHERE user_id = %s",
                (user_id,),
            )
            row = await cur.fetchone()
    return int(row[0])


async def test_completed_membership_resolver_waits_for_webhook_without_mutation(
    async_client,
    monkeypatch,
) -> None:
    _configure_stripe(monkeypatch)
    headers, user_id, _ = await register_user(async_client)
    order = await _create_membership_order(str(user_id), checkout_id="cs_resolve")
    session = _membership_session(order, str(user_id))
    calls = _install_retrieved_session(monkeypatch, session)

    response = await async_client.post(
        "/api/billing/resolve-checkout-session",
        headers=headers,
        json={"session_id": "cs_resolve", "order_id": str(order["id"])},
    )

    assert response.status_code == 202, response.text
    assert response.json() == {
        "resolution_status": "pending",
        "session_id": "cs_resolve",
        "order_id": str(order["id"]),
        "retry_after_ms": 1500,
    }
    assert calls == [{"session_id": "cs_resolve", "expand": ["subscription"]}]

    assert await memberships_repo.get_membership(str(user_id)) is None

    entry_state = await async_client.get("/entry-state", headers=headers)
    assert entry_state.status_code == 200, entry_state.text
    assert entry_state.json()["needs_payment"] is True


async def test_webhook_first_then_resolver_returns_already_resolved_without_duplicates(
    async_client,
    monkeypatch,
) -> None:
    _configure_stripe(monkeypatch)
    headers, user_id, _ = await register_user(async_client)
    order = await _create_membership_order(str(user_id), checkout_id="cs_webhook_first")
    session = _membership_session(
        order,
        str(user_id),
        checkout_id="cs_webhook_first",
        payment_intent="pi_webhook_first",
    )

    await subscription_service.process_event(
        {
            "id": "evt_webhook_first",
            "type": "checkout.session.completed",
            "data": {"object": session},
        }
    )
    _install_retrieved_session(monkeypatch, session)

    response = await async_client.post(
        "/api/billing/resolve-checkout-session",
        headers=headers,
        json={"session_id": "cs_webhook_first"},
    )

    assert response.status_code == 200, response.text
    assert response.json()["resolution_status"] == "already_resolved"
    assert await _payment_count(str(order["id"]), "pi_webhook_first") == 1
    assert await _membership_count(str(user_id)) == 1


async def test_resolver_first_then_webhook_is_idempotent(
    async_client,
    monkeypatch,
) -> None:
    _configure_stripe(monkeypatch)
    headers, user_id, _ = await register_user(async_client)
    order = await _create_membership_order(
        str(user_id), checkout_id="cs_resolver_first"
    )
    session = _membership_session(
        order,
        str(user_id),
        checkout_id="cs_resolver_first",
        payment_intent="pi_resolver_first",
    )
    _install_retrieved_session(monkeypatch, session)

    response = await async_client.post(
        "/api/billing/resolve-checkout-session",
        headers=headers,
        json={"session_id": "cs_resolver_first"},
    )
    assert response.status_code == 202, response.text
    assert response.json()["resolution_status"] == "pending"
    assert await _payment_count(str(order["id"]), "pi_resolver_first") == 0
    assert await _membership_count(str(user_id)) == 0

    await subscription_service.process_event(
        {
            "id": "evt_resolver_first",
            "type": "checkout.session.completed",
            "data": {"object": session},
        }
    )

    assert await _payment_count(str(order["id"]), "pi_resolver_first") == 1
    assert await _membership_count(str(user_id)) == 1


async def test_open_session_returns_pending_without_mutation(
    async_client,
    monkeypatch,
) -> None:
    _configure_stripe(monkeypatch)
    headers, user_id, _ = await register_user(async_client)
    order = await _create_membership_order(str(user_id), checkout_id="cs_open")
    session = _membership_session(
        order,
        str(user_id),
        checkout_id="cs_open",
        session_status="open",
    )
    _install_retrieved_session(monkeypatch, session)

    response = await async_client.post(
        "/api/billing/resolve-checkout-session",
        headers=headers,
        json={"session_id": "cs_open"},
    )

    assert response.status_code == 202, response.text
    assert response.json() == {
        "resolution_status": "pending",
        "session_id": "cs_open",
        "order_id": str(order["id"]),
        "retry_after_ms": 1500,
    }
    assert await memberships_repo.get_membership(str(user_id)) is None
    assert await _payment_count(str(order["id"])) == 0


async def test_expired_session_cancels_order_only(
    async_client,
    monkeypatch,
) -> None:
    _configure_stripe(monkeypatch)
    headers, user_id, _ = await register_user(async_client)
    order = await _create_membership_order(str(user_id), checkout_id="cs_expired")
    session = _membership_session(
        order,
        str(user_id),
        checkout_id="cs_expired",
        session_status="expired",
    )
    _install_retrieved_session(monkeypatch, session)

    response = await async_client.post(
        "/api/billing/resolve-checkout-session",
        headers=headers,
        json={"session_id": "cs_expired"},
    )

    assert response.status_code == 200, response.text
    assert response.json()["resolution_status"] == "expired"
    updated = await orders_repo.get_order(order["id"])
    assert updated is not None
    assert updated["status"] == "canceled"
    assert await memberships_repo.get_membership(str(user_id)) is None
    assert await _payment_count(str(order["id"])) == 0


async def test_invalid_metadata_returns_invalid_request(
    async_client,
    monkeypatch,
) -> None:
    _configure_stripe(monkeypatch)
    headers, user_id, _ = await register_user(async_client)
    order = await _create_membership_order(str(user_id), checkout_id="cs_invalid")
    session = _membership_session(order, str(user_id), checkout_id="cs_invalid")
    session["metadata"] = {"checkout_type": "membership"}
    _install_retrieved_session(monkeypatch, session)

    response = await async_client.post(
        "/api/billing/resolve-checkout-session",
        headers=headers,
        json={"session_id": "cs_invalid"},
    )

    assert response.status_code == 400, response.text
    assert response.json()["detail"] == "invalid_request"


async def test_ownership_mismatch_returns_ownership_mismatch(
    async_client,
    monkeypatch,
) -> None:
    _configure_stripe(monkeypatch)
    headers, _, _ = await register_user(async_client)
    _, owner_user_id, _ = await register_user(async_client)
    order = await _create_membership_order(
        str(owner_user_id),
        checkout_id="cs_owner_mismatch",
    )
    session = _membership_session(
        order,
        str(owner_user_id),
        checkout_id="cs_owner_mismatch",
    )
    _install_retrieved_session(monkeypatch, session)

    response = await async_client.post(
        "/api/billing/resolve-checkout-session",
        headers=headers,
        json={"session_id": "cs_owner_mismatch"},
    )

    assert response.status_code == 403, response.text
    assert response.json()["detail"] == "ownership_mismatch"


@pytest.mark.parametrize("checkout_type", ["course", "bundle"])
async def test_course_or_bundle_session_returns_unsupported_and_mutates_nothing(
    async_client,
    monkeypatch,
    checkout_type: str,
) -> None:
    _configure_stripe(monkeypatch)
    headers, user_id, _ = await register_user(async_client)
    checkout_id = f"cs_{checkout_type}_unsupported"
    order = await _create_membership_order(str(user_id), checkout_id=checkout_id)
    session = _membership_session(
        order,
        str(user_id),
        checkout_id=checkout_id,
        checkout_type=checkout_type,
        mode="payment",
    )
    _install_retrieved_session(monkeypatch, session)

    response = await async_client.post(
        "/api/billing/resolve-checkout-session",
        headers=headers,
        json={"session_id": checkout_id},
    )

    assert response.status_code == 409, response.text
    assert response.json()["detail"] == "unsupported_checkout_type"
    unchanged = await orders_repo.get_order(order["id"])
    assert unchanged is not None
    assert unchanged["status"] == "pending"
    assert await memberships_repo.get_membership(str(user_id)) is None
    assert await _payment_count(str(order["id"])) == 0


async def test_stripe_missing_resource_returns_not_found(
    async_client,
    monkeypatch,
) -> None:
    _configure_stripe(monkeypatch)
    headers, _, _ = await register_user(async_client)

    def fake_retrieve(session_id: str, **kwargs: Any) -> dict[str, Any]:
        raise stripe.error.InvalidRequestError(
            "No such checkout.session",
            param="id",
            code="resource_missing",
        )

    monkeypatch.setattr('app.stripe_client_facade.checkout.Session.retrieve', fake_retrieve)

    response = await async_client.post(
        "/api/billing/resolve-checkout-session",
        headers=headers,
        json={"session_id": "cs_missing"},
    )

    assert response.status_code == 404, response.text
    assert response.json()["detail"] == "not_found"


async def test_already_resolved_response_carries_amount_total_and_currency(
    async_client,
    monkeypatch,
) -> None:
    _configure_stripe(monkeypatch)
    headers, user_id, _ = await register_user(async_client)
    order = await _create_membership_order(str(user_id), checkout_id="cs_amounts")
    session = _membership_session(
        order,
        str(user_id),
        checkout_id="cs_amounts",
        payment_intent="pi_amounts",
    )

    await subscription_service.process_event(
        {
            "id": "evt_amounts",
            "type": "checkout.session.completed",
            "data": {"object": session},
        }
    )
    _install_retrieved_session(monkeypatch, session)

    response = await async_client.post(
        "/api/billing/resolve-checkout-session",
        headers=headers,
        json={"session_id": "cs_amounts"},
    )

    assert response.status_code == 200, response.text
    assert response.json() == {
        "resolution_status": "already_resolved",
        "session_id": "cs_amounts",
        "order_id": str(order["id"]),
        "entry_state_refresh_required": True,
        "amount_total": 9900,
        "currency": "sek",
    }


async def test_pending_and_expired_responses_do_not_carry_amount_fields(
    async_client,
    monkeypatch,
) -> None:
    _configure_stripe(monkeypatch)
    headers, user_id, _ = await register_user(async_client)

    order = await _create_membership_order(str(user_id), checkout_id="cs_no_amounts")
    pending_session = _membership_session(
        order,
        str(user_id),
        checkout_id="cs_no_amounts",
    )
    _install_retrieved_session(monkeypatch, pending_session)
    pending = await async_client.post(
        "/api/billing/resolve-checkout-session",
        headers=headers,
        json={"session_id": "cs_no_amounts"},
    )
    assert pending.status_code == 202, pending.text
    assert "amount_total" not in pending.json()
    assert "currency" not in pending.json()

    expired_order = await _create_membership_order(
        str(user_id), checkout_id="cs_expired_no_amounts"
    )
    expired_session = _membership_session(
        expired_order,
        str(user_id),
        checkout_id="cs_expired_no_amounts",
        session_status="expired",
    )
    _install_retrieved_session(monkeypatch, expired_session)
    expired = await async_client.post(
        "/api/billing/resolve-checkout-session",
        headers=headers,
        json={"session_id": "cs_expired_no_amounts"},
    )
    assert expired.status_code == 200, expired.text
    assert expired.json()["resolution_status"] == "expired"
    assert "amount_total" not in expired.json()
    assert "currency" not in expired.json()


def test_resolve_schema_exclude_none_keeps_legacy_shape() -> None:
    from app.schemas.billing import ResolveCheckoutSessionResponse

    legacy = ResolveCheckoutSessionResponse(
        resolution_status="pending",
        session_id="cs_schema",
        order_id="order_schema",
        retry_after_ms=1500,
    )
    assert legacy.model_dump(exclude_none=True) == {
        "resolution_status": "pending",
        "session_id": "cs_schema",
        "order_id": "order_schema",
        "retry_after_ms": 1500,
    }


async def test_legacy_session_status_route_remains_absent(async_client) -> None:
    response = await async_client.get(
        "/api/billing/session-status",
        params={"session_id": "cs_resolve"},
    )
    assert response.status_code == 404
