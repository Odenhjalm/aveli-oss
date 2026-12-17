from __future__ import annotations

import stripe as stripe_sdk
import json
from copy import deepcopy
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from psycopg import errors

from app import db
from app.schemas.billing import OnboardingCheckoutRecoveryAction, SubscriptionInterval
from app.services import checkout_commercial_semantics as semantics
from app.services import subscription_service


@pytest.fixture(autouse=True)
def synthetic_billing_inventory(monkeypatch):
    monkeypatch.setattr(subscription_service.stripe.Subscription,'list',
        lambda **kwargs: SimpleNamespace(auto_paging_iter=lambda: iter([])))


def _gm7_complete_price(interval="month"):
    return {
        "id": f"price_gm7_{interval}", "object": "price", "type": "recurring",
        "billing_scheme": "per_unit", "currency": "sek",
        "unit_amount": 13000 if interval == "month" else 130000,
        "unit_amount_decimal": "13000" if interval == "month" else "130000",
        "recurring": {"interval": interval, "interval_count": 1, "usage_type": "licensed"},
        "custom_unit_amount": None, "transform_quantity": None, "tiers_mode": None,
        "tax_behavior": "unspecified", "livemode": False,
    }


def _gm7_complete_session(params):
    price = _gm7_complete_price(params["metadata"]["interval"])
    price["id"] = params.get("line_items", [{"price": params["metadata"].get("price_id", price["id"])}])[0]["price"]
    amount = price["unit_amount"]
    return {
        "id": f"cs_{params['metadata']['checkout_attempt_id']}",
        "object": "checkout.session", "client_secret": "synthetic_secret",
        "customer": {"id": params["customer"], "object": "customer", "discount": None, "livemode": False},
        "mode": "subscription", "livemode": False, "status": "open",
        "payment_status": "unpaid", "subscription": None, "payment_intent": None,
        "metadata": deepcopy(params["metadata"]), "currency": "sek",
        "payment_method_collection": "always", "discounts": [], "allow_promotion_codes": None,
        "automatic_tax": {"enabled": False, "status": None, "liability": None},
        "amount_subtotal": amount, "amount_total": amount,
        "total_details": {"amount_discount": 0, "amount_tax": 0, "amount_shipping": 0},
        "line_items": {"object": "list", "has_more": False, "data": [{
            "id": "li_gm7_synthetic", "object": "item", "price": price, "quantity": 1,
            "currency": "sek", "amount_subtotal": amount, "amount_total": amount,
            "amount_discount": 0, "amount_tax": 0, "discounts": [], "taxes": [],
        }]},
        "created": int(datetime.now(timezone.utc).timestamp()),
        "expires_at": int((datetime.now(timezone.utc) + timedelta(hours=1)).timestamp()),
    }


def _gm7_fake_configuration(monkeypatch):
    monkeypatch.setattr(subscription_service.stripe.Subscription,'list',
        lambda **kwargs: SimpleNamespace(auto_paging_iter=lambda: iter([])))
    # The account guard verifies the context by enum identity and
    # the sk_test_ prefix, so the former SimpleNamespace was refused on every
    # checkout; a real test-mode context lets the guard run without network.
    context = subscription_service.stripe_mode.StripeContext(
        secret_key="sk_test_synthetic",
        secret_source="unit_test",
        mode=subscription_service.stripe_mode.StripeMode.test,
    )
    monkeypatch.setattr(subscription_service.stripe_mode, "resolve_stripe_context", lambda: context)
    monkeypatch.setattr(
        subscription_service.stripe_mode,
        "resolve_membership_price",
        lambda interval, context: SimpleNamespace(price_id=f"price_gm7_{interval.value}", env_var="SYNTHETIC"),
    )
    return context


def test_gm7_basil_complete_expanded_creation_resolves_no_trial(monkeypatch):
    context = _gm7_fake_configuration(monkeypatch)
    request = subscription_service._gm7_creation_request(
        user_id="subject",
        attempt_id="attempt",
        order_id="order",
        customer_id="cus_synthetic",
        key_hash="synthetic_digest",
        context=context,
        price=_gm7_complete_price(),
        interval=SubscriptionInterval.month,
        subscription_data={"metadata": {}},
        stripe_request_api_version="2025-08-27.basil",
    )
    session = _gm7_complete_session(
        {
            "customer": "cus_synthetic",
            "metadata": {
                "user_id": "subject",
                "checkout_attempt_id": "attempt",
                "order_id": "order",
                "interval": "month",
                "price_id": "price_gm7_month",
                "product_key": "ordinary_membership",
                "runtime_channel": "ordinary_self_signup",
                "checkout_type": "membership",
                "source": "purchase",
            },
        }
    )
    confirmation = subscription_service._gm7_creation_confirmation(request, session)
    assert confirmation["defaults_resolved"] is True
    attempt, order = _verified_checkout_rows(
        user_id="subject",
        attempt_id="attempt",
        order_id="order",
        customer_id="cus_synthetic",
        session_id=session["id"],
    )
    attempt["metadata"].update(gm7_creation_request=request, gm7_creation_confirmation=confirmation)
    attempt["provider_idempotency_key_hash"] = request["binding"]["idempotency_key_hash"]
    assert (
        semantics.compare_checkout(
            requested=semantics.ordinary_requested_terms(
                interval="month", price_id="price_gm7_month", provider_mode="test"
            ),
            attempt=attempt,
            order=order,
        ).result
        == semantics.Compatibility.COMPATIBLE
    )


def _gm7_basil_fixture(monkeypatch, *, trial_days=0):
    context = _gm7_fake_configuration(monkeypatch)
    metadata = {
        "user_id": "subject",
        "checkout_attempt_id": "attempt",
        "order_id": "order",
        "interval": "month",
        "price_id": "price_gm7_month",
        "product_key": "ordinary_membership",
        "runtime_channel": "ordinary_self_signup",
        "checkout_type": "membership",
        "source": "purchase",
    }
    subscription = {"metadata": metadata}
    if trial_days:
        subscription.update(
            trial_period_days=trial_days, trial_settings={"end_behavior": {"missing_payment_method": "cancel"}}
        )
    request = subscription_service._gm7_creation_request(
        user_id="subject",
        attempt_id="attempt",
        order_id="order",
        customer_id="cus_synthetic",
        key_hash="synthetic_digest",
        context=context,
        price=_gm7_complete_price(),
        interval=SubscriptionInterval.month,
        subscription_data=subscription,
        stripe_request_api_version="2025-08-27.basil",
    )
    return request, _gm7_complete_session({"customer": "cus_synthetic", "metadata": metadata})


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("customer", "discount"), "MISSING"),
        (("customer", "discount"), {"id": "di_unsupported"}),
        (("customer", "id"), "cus_other"),
        (("discounts",), "MISSING"),
        (("discounts",), [{"coupon": "coupon_unsupported"}]),
        (("allow_promotion_codes",), True),
        (("automatic_tax", "enabled"), "MISSING"),
        (("automatic_tax", "enabled"), True),
        (("automatic_tax", "status"), "MISSING"),
        (("total_details", "amount_tax"), "MISSING"),
        (("total_details", "amount_discount"), 1),
        (("amount_total",), 12999),
        (("line_items", "has_more"), True),
        (("line_items", "data", 0, "quantity"), 2),
        (("line_items", "data", 0, "price", "billing_scheme"), "tiered"),
        (("line_items", "data", 0, "price", "recurring", "usage_type"), "metered"),
        (("line_items", "data", 0, "price", "transform_quantity"), {"divide_by": 10, "round": "up"}),
        (("line_items", "data", 0, "price", "unit_amount"), "MISSING"),
        (("line_items", "data", 0, "amount_subtotal"), 0),
        (("livemode",), True),
        (("metadata", "user_id"), "another_subject"),
        (("shipping_cost",), {"amount_total": 100}),
        (("presentment_details",), {"presentment_amount": 1300, "presentment_currency": "eur"}),
    ],
)
def test_gm7_basil_incomplete_or_unsupported_creation_stays_unknown(monkeypatch, path, value):
    request, response = _gm7_basil_fixture(monkeypatch)
    target = response
    for key in path[:-1]:
        target = target[key]
    if value == "MISSING":
        del target[path[-1]]
    else:
        target[path[-1]] = value
    confirmation = subscription_service._gm7_creation_confirmation(request, response)
    assert confirmation["defaults_resolved"] is False
    assert confirmation["terms"] is None
    assert confirmation["observed"]


def test_gm7_basil_customer_credit_is_not_a_creation_discount(monkeypatch):
    request, response = _gm7_basil_fixture(monkeypatch)
    response["customer"]["balance"] = -20000
    original = deepcopy(response)
    result = subscription_service._gm7_creation_confirmation(request, response)
    assert result["defaults_resolved"] is True
    assert result["terms"]["adjustments"] == []
    assert response == original
    assert "client_secret" not in result["observed"]


@pytest.mark.parametrize("field", ["id", "created", "evidence_reference"])
def test_gm7_basil_observed_response_must_match_confirmation_binding(monkeypatch, field):
    request, response = _gm7_basil_fixture(monkeypatch)
    confirmation = subscription_service._gm7_creation_confirmation(request, response)
    attempt, order = _verified_checkout_rows(
        user_id="subject",
        attempt_id="attempt",
        order_id="order",
        customer_id="cus_synthetic",
        session_id=response["id"],
    )
    attempt["metadata"].update(gm7_creation_request=request, gm7_creation_confirmation=confirmation)
    attempt["provider_idempotency_key_hash"] = request["binding"]["idempotency_key_hash"]
    assert semantics.interpret_creation(attempt, order) is not None
    if field == "evidence_reference":
        confirmation[field] = "cs_other"
    elif field == "created":
        confirmation["observed"][field] += 1
    else:
        confirmation["observed"][field] = "cs_other"
    assert semantics.interpret_creation(attempt, order) is None


def test_gm7_basil_complete_trial30_preserves_deferred_terms(monkeypatch):
    request, response = _gm7_basil_fixture(monkeypatch, trial_days=30)
    confirmation = subscription_service._gm7_creation_confirmation(request, response)
    assert confirmation["defaults_resolved"] is True
    terms = semantics.normalize_terms(confirmation["terms"])
    assert terms.trial.duration_days == 30
    assert terms.payment_start.reference == "subscription_created"
    assert terms.payment_start.at is None
    assert terms != semantics.ordinary_requested_terms(
        interval="month", price_id="price_gm7_month", provider_mode="test"
    )


@pytest.mark.parametrize(
    "change", ["version", "binding", "billing_anchor", "manual_tax", "trial_null", "quantity_bool", "quantity_float"]
)
def test_gm7_basil_unbound_or_unsupported_request_stays_unknown(monkeypatch, change):
    request, response = _gm7_basil_fixture(monkeypatch)
    if change == "version":
        request.pop("stripe_request_api_version")
    elif change == "binding":
        request["binding"]["request_id"] = "another_attempt"
    elif change == "billing_anchor":
        request["accepted_parameters"]["subscription_data"]["billing_cycle_anchor"] = response["created"]
    elif change == "manual_tax":
        request["accepted_parameters"]["line_items"][0]["tax_rates"] = []
    elif change == "quantity_bool":
        request["accepted_parameters"]["line_items"][0]["quantity"] = True
    elif change == "quantity_float":
        request["accepted_parameters"]["line_items"][0]["quantity"] = 1.0
    else:
        request["accepted_parameters"]["subscription_data"]["trial_period_days"] = None
    assert subscription_service._gm7_creation_confirmation(request, response)["defaults_resolved"] is False


async def _gm7_real_terminal_fixture(monkeypatch, scenario="terminal", *, payload_change=None):
    import hashlib
    from psycopg.types.json import Jsonb
    from app.repositories import checkout_attempts as repository, orders

    _gm7_fake_configuration(monkeypatch)
    async with db.pool.connection() as conn:
        user = await _gm7_repository_subject(conn)
        attempt, order = await _gm7_repository_open_attempt(conn, user)
        customer_id = f"cus_{user['id']}"
        await orders.set_order_checkout_reference(
            order_id=order["id"],
            checkout_id=attempt["stripe_checkout_id"],
            customer_id=customer_id,
            payment_intent=None,
            subscription_id=None,
            conn=conn,
        )
        await conn.execute(
            "INSERT INTO app.stripe_customers (user_id,customer_id) VALUES (%s,%s)", (user["id"], customer_id)
        )
        await repository.append_ordinary_attempt_evidence(attempt["id"], {"stripe_mode": "test"}, conn=conn)
        await repository.claim_replacement(
            attempt["id"],
            operation_id=str(uuid4()),
            metadata_patch={
                "gm7_replacement": {
                    "version": 1,
                    "predecessor_attempt_id": str(attempt["id"]),
                    "predecessor_session_id": attempt["stripe_checkout_id"],
                    "requested_terms": semantics.terms_payload(
                        semantics.ordinary_requested_terms(
                            interval="month", price_id="price_gm7_month", provider_mode="test"
                        )
                    ),
                }
            },
            conn=conn,
        )
        await repository.mark_attempt_operator_review(
            attempt_id=attempt["id"], reason="gm7_replacement_provider_proof_required", conn=conn
        )
        payload = {
            "id": attempt["stripe_checkout_id"],
            "object": "checkout.session",
            "customer": customer_id,
            "mode": "subscription",
            "livemode": False,
            "status": "expired",
            "payment_status": "unpaid",
            "subscription": None,
            "payment_intent": None,
            "metadata": {
                "user_id": user["id"],
                "order_id": str(order["id"]),
                "checkout_attempt_id": str(attempt["id"]),
                "interval": "month",
                "product_key": "ordinary_membership",
                "runtime_channel": "ordinary_self_signup",
                "checkout_type": "membership",
                "source": "purchase",
            },
        }
        if scenario == "wrong_identity":
            payload["metadata"]["user_id"] = str(uuid4())
        if payload_change == "missing_subscription":
            payload.pop("subscription")
        elif payload_change == "wrong_mode":
            payload["livemode"] = True
        elif payload_change == "wrong_customer":
            payload["customer"] = "cus_wrong"
        event_id = f"evt_{uuid4()}"
        if scenario != "local_only":
            event = {
                "id": event_id,
                "object": "event",
                "type": "checkout.session.expired",
                "livemode": False,
                "created": int(datetime.now(timezone.utc).timestamp()),
                "data": {"object": payload},
            }
            await conn.execute(
                "INSERT INTO app.payment_events (event_id,payload,metadata) VALUES (%s,%s,%s)",
                (event_id, Jsonb(event), Jsonb({"status": "completed"})),
            )
            fingerprint = hashlib.sha256(
                json.dumps(
                    {"type": event["type"], "object": payload}, sort_keys=True, separators=(",", ":"), default=str
                ).encode()
            ).hexdigest()
            await repository.append_ordinary_attempt_evidence(
                attempt["id"],
                {
                    "gm7_financial_events": {
                        "version": 1,
                        "items": [
                            {
                                "version": 1,
                                "provider": "stripe",
                                "event_id": event_id,
                                "event_type": event["type"],
                                "evidence_fingerprint": fingerprint,
                                "subject_id": user["id"],
                                "attempt_id": str(attempt["id"]),
                                "order_id": str(order["id"]),
                            }
                        ],
                    }
                },
                conn=conn,
            )
        else:
            await conn.execute(
                "UPDATE app.checkout_attempts SET expires_at=now()-interval '1 hour' WHERE id=%s", (attempt["id"],)
            )
        if scenario == "payment":
            await conn.execute("UPDATE app.orders SET status='paid' WHERE id=%s", (order["id"],))
        await conn.commit()
    return user, attempt, order, event_id


@pytest.mark.parametrize("scenario", ["terminal", "wrong_identity", "payment", "local_only"])
async def test_gm7_real_terminal_claim_projects_restart_without_writes(monkeypatch, scenario):
    from app.repositories import checkout_attempts as repository

    user, _, _, _ = await _gm7_real_terminal_fixture(monkeypatch, scenario)
    before = await repository.get_ordinary_purchase_snapshot(user["id"])
    result = await subscription_service.get_onboarding_checkout_state(user, SubscriptionInterval.month)
    after = await repository.get_ordinary_purchase_snapshot(user["id"])
    assert after == before
    assert result.action == (
        OnboardingCheckoutRecoveryAction.restart_checkout
        if scenario == "terminal"
        else OnboardingCheckoutRecoveryAction.wait_for_settlement
        if scenario == "payment"
        else OnboardingCheckoutRecoveryAction.contact_support
    )


@pytest.mark.parametrize(
    "corruption",
    [
        "phase",
        "receipt_collision",
        "missing_subscription",
        "wrong_mode",
        "wrong_customer",
        "unrelated_review",
        "reconciliation",
        "observed_payment_conflict",
        "observed_creation_paid",
        "attempt_only_payment_event",
    ],
)
async def test_gm7_real_terminal_recovery_rejects_incomplete_or_conflicting_proof(monkeypatch, corruption):
    from app.repositories import checkout_attempts as repository
    from psycopg.types.json import Jsonb

    user, predecessor, _, event_id = await _gm7_real_terminal_fixture(monkeypatch, payload_change=corruption)
    async with db.pool.connection() as conn:
        if corruption == "phase":
            await conn.execute(
                (
                    "UPDATE app.checkout_attempts SET metadata=jsonb_set(metadata,'{gm7_replacement,phase}',"
                    "'[]'::jsonb) WHERE id=%s"
                ),
                (predecessor["id"],),
            )
        elif corruption == "receipt_collision":
            await repository.append_ordinary_attempt_evidence(
                attempt_id=predecessor["id"],
                conn=conn,
                metadata_patch={
                    "gm7_provider_observations": {
                        "version": 1,
                        "items": [
                            {"observation_id": f"checkout-terminal:{event_id}", "provenance": "unrelated_observation"}
                        ],
                    }
                },
            )
        elif corruption == "unrelated_review":
            await conn.execute(
                "UPDATE app.checkout_attempts SET operator_review_reason='independent_review' WHERE id=%s",
                (predecessor["id"],),
            )
        elif corruption == "reconciliation":
            await repository.append_ordinary_attempt_evidence(
                attempt_id=predecessor["id"], conn=conn, metadata_patch={"gm7_reconciliation_required": True}
            )
        elif corruption in {"observed_payment_conflict", "observed_creation_paid"}:
            observation = {"observation_id": f"observation_{uuid4()}", "session_id": predecessor["stripe_checkout_id"]}
            if corruption == "observed_payment_conflict":
                observation["payment_conflict"] = True
            else:
                observation["creation_confirmation"] = {
                    "observed": {"id": predecessor["stripe_checkout_id"], "payment_status": "paid"}
                }
            await repository.append_ordinary_attempt_evidence(
                attempt_id=predecessor["id"],
                conn=conn,
                metadata_patch={"gm7_provider_observations": {"version": 1, "items": [observation]}},
            )
        elif corruption == "attempt_only_payment_event":
            payment_event_id = f"evt_{uuid4()}"
            event = {
                "id": payment_event_id,
                "object": "event",
                "type": "payment_intent.succeeded",
                "livemode": False,
                "created": int(datetime.now(timezone.utc).timestamp()),
                "data": {
                    "object": {
                        "id": f"pi_{uuid4()}",
                        "object": "payment_intent",
                        "status": "succeeded",
                        "metadata": {"checkout_attempt_id": str(predecessor["id"])},
                    }
                },
            }
            await conn.execute(
                "INSERT INTO app.payment_events (event_id,payload,metadata) VALUES (%s,%s,%s)",
                (payment_event_id, Jsonb(event), Jsonb({"status": "completed"})),
            )
        await conn.commit()
    before = await repository.get_ordinary_purchase_snapshot(user["id"])
    result = await subscription_service.get_onboarding_checkout_state(user, SubscriptionInterval.month)
    assert result.action == OnboardingCheckoutRecoveryAction.contact_support
    assert result.launch is None
    assert await repository.get_ordinary_purchase_snapshot(user["id"]) == before


@pytest.mark.parametrize("reference", ["stripe_subscription_id", "stripe_payment_intent", "provider_payment_reference"])
@pytest.mark.parametrize("surface", ["post_create", "reuse"])
async def test_gm7_positive_order_reference_prevents_launch(monkeypatch, reference, surface):
    harness = _CheckoutHarness(monkeypatch)
    harness.elect_free()
    if surface == "post_create":

        def provider(**params):
            response = harness.create_session(**params)
            next(iter(harness.orders.values()))[reference] = "synthetic_positive_reference"
            return response

        monkeypatch.setattr(subscription_service.stripe.checkout.Session, "create", provider)
    else:
        await harness.create()
        next(iter(harness.orders.values()))[reference] = "synthetic_positive_reference"
    with pytest.raises(subscription_service.SubscriptionError) as refusal:
        await harness.create()
    assert refusal.value.status_code == 409
    assert len(harness.provider_requests) == len(harness.orders) == len(harness.attempts) == 1
    assert next(iter(harness.orders.values()))[reference] == "synthetic_positive_reference"
    if surface == "post_create":
        observations = next(iter(harness.attempts.values()))["metadata"]["gm7_provider_observations"]["items"]
        assert observations[0]["creation_confirmation"]["observed"]["id"] == harness.provider_responses[0]["id"]


async def test_gm7_late_invalid_creation_preserves_response_after_settlement_wins(monkeypatch):
    harness = _CheckoutHarness(monkeypatch)
    harness.elect_free()

    def provider(**params):
        response = harness.create_session(**params)
        next(iter(harness.attempts.values()))["state"] = "settlement_pending"
        response.pop("client_secret")
        return response

    monkeypatch.setattr(subscription_service.stripe.checkout.Session, "create", provider)
    with pytest.raises(subscription_service.SubscriptionError):
        await harness.create()
    attempt = next(iter(harness.attempts.values()))
    assert attempt["state"] == "settlement_pending"
    assert attempt["metadata"]["gm7_reconciliation_required"] is True
    observations = attempt["metadata"]["gm7_provider_observations"]["items"]
    creation = next(item["creation_confirmation"] for item in observations if "creation_confirmation" in item)
    assert creation["observed"]["id"] == harness.provider_responses[0]["id"]
    assert creation["request_digest"] == semantics.evidence_digest(attempt["metadata"]["gm7_creation_request"])
    assert len(harness.provider_requests) == 1


async def _gm7_real_terminal_purchase(monkeypatch):
    from app.repositories import memberships, membership_support

    user, attempt, order, event_id = await _gm7_real_terminal_fixture(monkeypatch)
    async with membership_support.membership_grant_transaction(user["id"]) as conn:
        await memberships.upsert_membership_record(
            user["id"], status="active", source="free", expires_at=None, conn=conn
        )
    monkeypatch.setattr(
        subscription_service.stripe_mode, "ensure_price_accessible", AsyncMock(return_value=_gm7_complete_price())
    )
    monkeypatch.setattr(subscription_service, "_get_or_create_customer", AsyncMock(return_value=f"cus_{user['id']}"))
    calls = []

    def provider(**params):
        calls.append(deepcopy(params))
        return _gm7_complete_session(params)

    monkeypatch.setattr(subscription_service.stripe.checkout.Session, "create", provider)
    return user, attempt, order, event_id, calls


async def test_gm7_real_terminal_proof_overrides_only_older_unpaid_open_evidence(monkeypatch):
    from app.repositories import checkout_attempts as repository

    user, predecessor, _, _ = await _gm7_real_terminal_fixture(monkeypatch)
    async with db.pool.connection() as conn:
        await repository.append_ordinary_attempt_evidence(
            predecessor["id"],
            {
                "gm7_creation_confirmation": {
                    "observed": {
                        "id": predecessor["stripe_checkout_id"],
                        "status": "open",
                        "payment_status": "unpaid",
                        "subscription": None,
                        "payment_intent": None,
                    }
                }
            },
            conn=conn,
        )
        await conn.commit()
    before = await repository.get_ordinary_purchase_snapshot(user["id"])
    result = await subscription_service.get_onboarding_checkout_state(user, SubscriptionInterval.month)
    assert result.action == OnboardingCheckoutRecoveryAction.restart_checkout
    assert await repository.get_ordinary_purchase_snapshot(user["id"]) == before


@pytest.mark.parametrize("field", ["created", "expires_at"])
async def test_gm7_malformed_provider_timestamp_keeps_creation_evidence(monkeypatch, field):
    harness = _CheckoutHarness(monkeypatch)
    harness.elect_free()

    def provider(**params):
        response = harness.create_session(**params)
        response[field] = 10**20
        return response

    monkeypatch.setattr(subscription_service.stripe.checkout.Session, "create", provider)
    with pytest.raises(subscription_service.SubscriptionError):
        await harness.create()
    attempt = next(iter(harness.attempts.values()))
    metadata = attempt["metadata"]
    if field == "created":
        confirmation = metadata["gm7_creation_confirmation"]
        assert confirmation["defaults_resolved"] is False
        assert confirmation["observed"][field] == 10**20
    else:
        confirmation = metadata["gm7_provider_observations"]["items"][0]["creation_confirmation"]
    assert confirmation["observed"]["id"] == harness.provider_responses[0]["id"]
    assert confirmation["request_digest"] == semantics.evidence_digest(metadata["gm7_creation_request"])
    assert len(harness.provider_requests) == 1


async def test_gm7_real_terminal_restart_preserves_claim_and_links_one_successor(monkeypatch):
    from app.repositories import checkout_attempts as repository

    user, predecessor, old_order, event_id, calls = await _gm7_real_terminal_purchase(monkeypatch)
    before = await repository.get_ordinary_purchase_snapshot(user["id"])
    claim = deepcopy(before["attempts"][0]["metadata"]["gm7_replacement"])
    launch = await subscription_service.create_subscription_checkout(user, SubscriptionInterval.month)
    after = await repository.get_ordinary_purchase_snapshot(user["id"])
    old = next(row for row in after["attempts"] if row["id"] == predecessor["id"])
    successor = next(row for row in after["attempts"] if row["id"] != predecessor["id"])
    assert len(calls) == 1 and len(after["attempts"]) == 2
    assert old["state"] == "superseded" and str(old["superseded_by_attempt_id"]) == str(successor["id"])
    assert old["metadata"]["gm7_replacement"] == claim
    assert next(row for row in after["orders"] if row["id"] == old_order["id"])["status"] == "canceled"
    assert successor["state"] == "open" and successor["stripe_checkout_id"] == launch.session_id
    assert "gm7_replacement" not in successor["metadata"]
    assert successor["provider_idempotency_key_hash"] != old["provider_idempotency_key_hash"]
    items = old["metadata"]["gm7_provider_observations"]["items"]
    assert any(item["observation_id"] == f"checkout-terminal:{event_id}" for item in items)
    assert any(item["observation_id"] == f"checkout-terminal-handoff:{old['id']}:{successor['id']}" for item in items)
    projection = await subscription_service.get_onboarding_checkout_state(user, SubscriptionInterval.month)
    assert projection.action == OnboardingCheckoutRecoveryAction.resume_checkout
    assert projection.launch.session_id == launch.session_id
    assert await repository.get_ordinary_purchase_snapshot(user["id"]) == after


@pytest.mark.parametrize("step", ["cancel", "expired", "creating", "superseded"])
async def test_gm7_real_terminal_restart_rolls_back_each_handoff_step(monkeypatch, step):
    from app.repositories import checkout_attempts as repository

    user, _, _, _, calls = await _gm7_real_terminal_purchase(monkeypatch)
    before = await repository.get_ordinary_purchase_snapshot(user["id"])
    original_cancel = subscription_service._cancel_expired_membership_checkout_order
    original_transition = repository.transition_ordinary_attempt
    original_create = repository.create_attempt

    async def cancel(*args, **kwargs):
        result = await original_cancel(*args, **kwargs)
        if step == "cancel":
            raise RuntimeError("synthetic atomic handoff interruption")
        return result

    async def transition(**kwargs):
        result = await original_transition(**kwargs)
        if kwargs["state"] == step:
            raise RuntimeError("synthetic atomic handoff interruption")
        return result

    async def create(**kwargs):
        result = await original_create(**kwargs)
        if step == "creating":
            raise RuntimeError("synthetic atomic handoff interruption")
        return result

    monkeypatch.setattr(subscription_service, "_cancel_expired_membership_checkout_order", cancel)
    monkeypatch.setattr(repository, "transition_ordinary_attempt", transition)
    monkeypatch.setattr(repository, "create_attempt", create)
    with pytest.raises(RuntimeError, match="synthetic atomic handoff interruption"):
        await subscription_service.create_subscription_checkout(user, SubscriptionInterval.month)
    assert not calls
    assert await repository.get_ordinary_purchase_snapshot(user["id"]) == before


@pytest.mark.parametrize("change", ["material", "equivalent"])
@pytest.mark.parametrize("evidence_kind", ["neutral", "basil"])
async def test_gm7_real_post_create_rechecks_current_commercial_state(monkeypatch, change, evidence_kind):
    import asyncio
    import threading
    from app.repositories import checkout_attempts as repository, memberships, membership_support
    from app.services import membership_tier_election_service

    _gm7_fake_configuration(monkeypatch)
    async with db.pool.connection() as conn:
        user = await _gm7_repository_subject(conn)
        await memberships.upsert_membership_record(
            user["id"], status="active", source="free", expires_at=None, conn=conn
        )
        await conn.execute(
            "INSERT INTO app.stripe_customers (user_id,customer_id) VALUES (%s,%s)", (user["id"], f"cus_{user['id']}")
        )
        await conn.commit()
    monkeypatch.setattr(
        subscription_service.stripe_mode, "ensure_price_accessible", AsyncMock(return_value=_gm7_complete_price())
    )
    monkeypatch.setattr(subscription_service, "_get_or_create_customer", AsyncMock(return_value=f"cus_{user['id']}"))
    entered, release = asyncio.Event(), threading.Event()
    loop = asyncio.get_running_loop()
    calls, confirmations = [], []

    def verified_confirmation(request, session):
        # Isolate admission from GAP3 using the established synthetic neutral
        # verification boundary; database/locks/terms/comparison remain real.
        result = {
            "version": 1,
            "provenance": "provider_creation_verification",
            "defaults_resolved": True,
            "stripe_request_api_version": request["stripe_request_api_version"],
            "evidence_reference": f"synthetic-verification:{session['id']}",
            "request_digest": semantics.evidence_digest(request),
            "binding": {**request["binding"], "session_id": session["id"]},
            "terms": deepcopy(request["terms"]),
            "recorded_at": datetime.now(timezone.utc).isoformat(),
            "provider_created_at": datetime.fromtimestamp(session["created"], timezone.utc).isoformat(),
        }
        confirmations.append(deepcopy(result))
        return result

    def provider(**params):
        calls.append(deepcopy(params))
        loop.call_soon_threadsafe(entered.set)
        assert release.wait(10)
        response = _gm7_complete_session(params)
        if evidence_kind == "neutral":
            response["customer"] = params["customer"]
        return response

    if evidence_kind == "neutral":
        monkeypatch.setattr(subscription_service, "_gm7_creation_confirmation", verified_confirmation)
    monkeypatch.setattr(subscription_service.stripe.checkout.Session, "create", provider)
    pending = asyncio.create_task(subscription_service.create_subscription_checkout(user, SubscriptionInterval.month))
    try:
        await asyncio.wait_for(entered.wait(), 10)
        before = await repository.get_ordinary_purchase_snapshot(user["id"])
        request = before["attempts"][0]["metadata"]["gm7_creation_request"]
        assert request["stripe_request_api_version"] == "2025-08-27.basil"
        assert request["terms"]["trial"]["kind"] == "none"
        if change == "material":
            async with membership_support.membership_grant_transaction(user["id"]) as conn:
                await conn.execute(
                    (
                        "UPDATE app.memberships SET source='purchase',status='active',expires_at=now()-interval '1 "
                        "day',provider='stripe',provider_subscription_id='sub_gm7_renewal_due' WHERE user_id=%s"
                    ),
                    (user["id"],),
                )
            current = await memberships.get_membership(user["id"])
            assert current["status"] == "active" and current["source"] == "purchase"
        else:
            await membership_tier_election_service.elect_tier(user["id"], "paid")
            assert (await memberships.get_membership(user["id"]))["source"] == "free"
        release.set()
        if change == "material":
            with pytest.raises(subscription_service.SubscriptionError) as refusal:
                await pending
            assert refusal.value.status_code == 409
        else:
            assert (await pending).session_id.startswith("cs_")
    finally:
        release.set()
        if not pending.done():
            pending.cancel()
        await asyncio.gather(pending, return_exceptions=True)
    after = await repository.get_ordinary_purchase_snapshot(user["id"])
    assert len(calls) == len(after["attempts"]) == 1
    confirmation = after["attempts"][0]["metadata"]["gm7_creation_confirmation"]
    if evidence_kind == "neutral":
        assert confirmations and confirmation == confirmations[-1]
    else:
        assert confirmation["provenance"] == "provider_creation_response"
        assert confirmation["defaults_resolved"] is True
        assert semantics.interpret_creation(after["attempts"][0], after["orders"][0]) is not None
    if change == "equivalent":
        assert (
            semantics.compare_checkout(
                requested=semantics.ordinary_requested_terms(
                    interval="month", price_id="price_gm7_month", provider_mode="test"
                ),
                attempt=after["attempts"][0],
                order=after["orders"][0],
            ).result
            == semantics.Compatibility.COMPATIBLE
        )


pytestmark = pytest.mark.anyio("asyncio")


class _UnitTransaction:
    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _UnitConnection:
    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    def transaction(self):
        return _UnitTransaction()

    async def execute(self, query, params=None):
        assert query == "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"


class _UnitPool:
    def connection(self):
        return _UnitConnection()


@asynccontextmanager
async def _unit_grant_transaction(user_id):
    yield _UnitConnection()


def _record_independent_creation_verification(attempt, order):
    request = attempt["metadata"]["gm7_creation_request"]
    confirmation = {
        "version": 1,
        "provenance": "provider_creation_verification",
        "defaults_resolved": True,
        "evidence_reference": f"synthetic-verification:{attempt['stripe_checkout_id']}",
        "request_digest": semantics.evidence_digest(request),
        "binding": {**request["binding"], "session_id": attempt["stripe_checkout_id"]},
        "terms": deepcopy(request["terms"]),
        "recorded_at": datetime.now(timezone.utc).isoformat(),
        "provider_created_at": attempt["provider_created_at"].isoformat(),
    }
    if "stripe_request_api_version" in request:
        confirmation["stripe_request_api_version"] = request["stripe_request_api_version"]
    metadata = attempt["metadata"]
    metadata["gm7_test_prior_creation_response"] = deepcopy(metadata.get("gm7_creation_confirmation"))
    metadata["gm7_creation_confirmation"] = confirmation
    assert semantics.interpret_creation(attempt, order) is not None


def _verified_checkout_rows(
    *,
    user_id,
    email="gm7@example.test",
    attempt_id="attempt_gm7",
    order_id="order_gm7",
    session_id="cs_gm7",
    customer_id="cus_gm7",
    price_id="price_gm7_month",
    interval="month",
    trial_days=0,
):
    terms = semantics.terms_payload(
        semantics.ordinary_requested_terms(
            interval=interval,
            price_id=price_id,
            provider_mode="test",
        )
    )
    if trial_days:
        terms["trial"] = {
            "kind": "duration",
            "reference": "subscription_created",
            "duration_days": trial_days,
            "ends_at": None,
        }
        terms["payment_start"] = {
            "kind": "deferred",
            "reference": "subscription_created",
            "duration_days": trial_days,
            "at": None,
        }
    recorded = datetime(2026, 1, 1, tzinfo=timezone.utc)
    binding = {
        "subject_id": user_id,
        "attempt_id": attempt_id,
        "order_id": order_id,
        "session_id": None,
        "customer_id": customer_id,
        "request_id": attempt_id,
        "idempotency_key_hash": f"synthetic-hash-{attempt_id}",
    }
    attempt = {
        "id": attempt_id,
        "user_id": user_id,
        "email": email,
        "order_id": order_id,
        "product_key": "ordinary_membership",
        "runtime_channel": "ordinary_self_signup",
        "interval": interval,
        "provider": "stripe",
        "stripe_customer_id": customer_id,
        "stripe_checkout_id": session_id,
        "provider_idempotency_key_hash": binding["idempotency_key_hash"],
        "state": "open",
        "expires_at": datetime.now(timezone.utc) + timedelta(hours=1),
        "provider_created_at": recorded,
        "metadata": {
            "stripe_mode": "test",
            "stripe_client_secret": f"{session_id}_secret",
            "gm7_request_id": attempt_id,
            "gm7_creation_request": {
                "version": 1,
                "stripe_request_api_version": "2025-08-27.basil",
                "provenance": "backend_creation_request",
                "recorded_at": recorded.isoformat(),
                "binding": binding,
                "terms": terms,
            },
        },
    }
    order = {
        "id": order_id,
        "user_id": user_id,
        "order_type": "subscription",
        "course_id": None,
        "bundle_id": None,
        "status": "pending",
        "amount_cents": 13000 if interval == "month" else 130000,
        "currency": "sek",
        "stripe_checkout_id": session_id,
        "stripe_customer_id": customer_id,
    }
    _record_independent_creation_verification(attempt, order)
    return attempt, order


class _CheckoutHarness:
    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.user = {"id": str(uuid4()), "email": "gm7@example.test"}
        self.membership: dict[str, Any] | None = None
        self.attempts: dict[str, dict[str, Any]] = {}
        self.orders: dict[str, dict[str, Any]] = {}
        self.provider_requests: list[dict[str, Any]] = []
        self.provider_responses: list[dict[str, Any]] = []
        self.mutations: list[str] = []
        self.hide_next_lookup = False
        self.conflict_next_create = False
        self.conflicts = 0
        self.order_id_override: str | None = None
        self.session_id_override: str | None = None

        monkeypatch.setattr(
            subscription_service.membership_support_repo,
            "membership_grant_transaction",
            _unit_grant_transaction,
        )
        monkeypatch.setattr(subscription_service, "pool", _UnitPool())
        monkeypatch.setattr(
            subscription_service.membership_tier_elections_repo, "read_election", AsyncMock(return_value=None)
        )
        monkeypatch.setattr(
            subscription_service.membership_support_repo, "get_checkout_subject_identity", self.subject_identity
        )
        monkeypatch.setattr(
            subscription_service.membership_support_repo, "list_payment_event_evidence", AsyncMock(return_value=[])
        )
        monkeypatch.setattr(subscription_service.memberships_repo, "get_membership", self.get_membership)
        monkeypatch.setattr(
            subscription_service.memberships_repo,
            "upsert_membership_record",
            self.fail_membership_write,
        )
        monkeypatch.setattr(
            subscription_service,
            "_settle_membership_checkout_session",
            self.fail_membership_write,
        )
        monkeypatch.setattr(
            subscription_service.checkout_attempts_repo,
            "get_active_compatible_attempt",
            self.active_attempt,
        )
        monkeypatch.setattr(
            subscription_service.checkout_attempts_repo,
            "get_latest_compatible_attempt",
            self.latest_attempt,
        )
        monkeypatch.setattr(
            subscription_service.checkout_attempts_repo,
            "get_ordinary_purchase_snapshot",
            self.snapshot,
        )
        monkeypatch.setattr(
            subscription_service.checkout_attempts_repo,
            "get_attempt_by_id",
            self.get_attempt,
        )
        monkeypatch.setattr(
            subscription_service.checkout_attempts_repo,
            "append_ordinary_attempt_evidence",
            self.append_evidence,
        )
        monkeypatch.setattr(
            subscription_service.checkout_attempts_repo,
            "transition_ordinary_attempt",
            self.transition_attempt,
        )
        monkeypatch.setattr(
            subscription_service.checkout_attempts_repo,
            "create_attempt",
            self.create_attempt,
        )
        monkeypatch.setattr(
            subscription_service.checkout_attempts_repo,
            "attach_order",
            self.attach_order,
        )
        monkeypatch.setattr(
            subscription_service.checkout_attempts_repo,
            "mark_attempt_open",
            self.mark_open,
        )
        monkeypatch.setattr(
            subscription_service.checkout_attempts_repo,
            "mark_attempt_operator_review",
            self.mark_review,
        )
        monkeypatch.setattr(
            subscription_service.checkout_attempts_repo,
            "mark_attempt_creation_unknown",
            self.mark_unknown,
        )
        monkeypatch.setattr(subscription_service.orders_repo, "create_order", self.create_order)
        monkeypatch.setattr(subscription_service.orders_repo, "get_order", self.get_order)
        monkeypatch.setattr(
            subscription_service.orders_repo,
            "set_order_checkout_reference",
            self.set_checkout_reference,
        )
        monkeypatch.setattr(
            subscription_service.membership_support_repo,
            "insert_billing_log",
            self.billing_log,
        )
        # Exercise the commercial parser and admission with synthetic repositories.
        # Concurrent registry access requires separate integration coverage.
        monkeypatch.setattr(subscription_service,'_reconcile_billing_inventory_before_start',AsyncMock())
        for name in ('reserve_start','reserve_reactivation','release_expired_session','release_rejected_start','mark_creation_unknown'):
            monkeypatch.setattr(subscription_service.billing_registry,name,AsyncMock())
        monkeypatch.setattr(subscription_service, "_get_or_create_customer", self.customer)
        # The StripeClient facade uses the explicit context; there is no
        # process-global credential to configure on the application boundary.
        # A real test-mode context: the account guard checks the
        # mode by enum identity and refused the former SimpleNamespace.
        monkeypatch.setattr(
            subscription_service.stripe_mode,
            "resolve_stripe_context",
            lambda: subscription_service.stripe_mode.StripeContext(
                secret_key="sk_test_gm7_fake",
                secret_source="process_owned_test",
                mode=subscription_service.stripe_mode.StripeMode.test,
            ),
        )
        monkeypatch.setattr(
            subscription_service.stripe_mode,
            "resolve_membership_price",
            lambda interval, context: SimpleNamespace(
                price_id=f"price_gm7_{interval.value}",
                product_id="prod_gm7_membership",
                env_var=f"PROCESS_OWNED_GM7_{interval.value.upper()}",
            ),
        )
        monkeypatch.setattr(subscription_service.stripe_mode, "ensure_price_accessible", self.price)
        monkeypatch.setattr(subscription_service.stripe.checkout.Session, "create", self.create_session)
        for name in ("retrieve", "expire", "modify"):
            monkeypatch.setattr(
                subscription_service.stripe.checkout.Session,
                name,
                self.fail_provider,
                raising=False,
            )

    def elect_free(self) -> None:
        self.membership = {"status": "active", "source": "free", "expires_at": None}

    def seed_historical_trial(self):
        """Arrange an already-open trial checkout from before final admission."""
        attempt, order = _verified_checkout_rows(
            user_id=self.user["id"], email=self.user["email"], trial_days=30, session_id="cs_gm7_1"
        )
        self.attempts[attempt["id"]] = attempt
        self.orders[order["id"]] = order
        return SimpleNamespace(
            order_id=order["id"],
            session_id=attempt["stripe_checkout_id"],
            client_secret=attempt["metadata"]["stripe_client_secret"],
        )

    async def get_membership(self, user_id, **kwargs):
        assert str(user_id) == self.user["id"]
        return deepcopy(self.membership)

    async def fail_membership_write(self, *args, **kwargs):
        raise AssertionError("checkout initiation/recovery cannot grant membership or settle payment")

    def fail_provider(self, *args, **kwargs):
        raise AssertionError("GM7 recovery cannot contact or close a provider session")

    async def active_attempt(self, **query):
        if self.hide_next_lookup:
            self.hide_next_lookup = False
            return None
        for attempt in self.attempts.values():
            if all(attempt.get(key) == value for key, value in query.items()):
                if attempt["state"] in subscription_service.checkout_attempts_repo.ACTIVE_COMPATIBLE_STATES:
                    return deepcopy(attempt)
        return None

    async def latest_attempt(self, **query):
        for attempt in reversed(list(self.attempts.values())):
            if all(attempt.get(key) == value for key, value in query.items()):
                return deepcopy(attempt)
        return None

    async def subject_identity(self, user_id, *, conn):
        return {
            "user_id": user_id,
            "email": subscription_service._normalized_checkout_email(self.user),
            "role": "learner",
            "onboarding_state": "completed",
            "deletion_state": "active",
            "auth_user_present": False,
            "auth_user_email": None,
        }

    async def snapshot(self, user_id, **kwargs):
        assert str(user_id) == self.user["id"]
        attempts = list(self.attempts.values())
        orders = list(self.orders.values())
        if self.hide_next_lookup:
            self.hide_next_lookup = False
            attempts, orders = [], []
        return deepcopy(
            {
                "attempts": attempts,
                "orders": orders,
                "payments": [],
                "orphan_orders": [],
                "customer_mapping": {
                    "user_id": self.user["id"],
                    "customer_id": "cus_gm7",
                },
            }
        )

    async def get_attempt(self, attempt_id, **kwargs):
        return deepcopy(self.attempts.get(str(attempt_id)))

    async def append_evidence(self, *, attempt_id, metadata_patch, **kwargs):
        row = self.attempts[str(attempt_id)]
        row["metadata"].update(deepcopy(metadata_patch))
        self.mutations.append("append_evidence")
        return deepcopy(row)

    async def transition_attempt(self, *, attempt_id, expected_states, state, metadata_patch=None, **kwargs):
        row = self.attempts[str(attempt_id)]
        if row["state"] not in expected_states:
            return None
        row["state"] = state
        row.update({key: value for key, value in kwargs.items() if key != "conn"})
        row["metadata"].update(deepcopy(metadata_patch or {}))
        self.mutations.append("transition_attempt")
        return deepcopy(row)

    def verify_created(self, order_id):
        order = self.orders[order_id]
        attempt = next(row for row in self.attempts.values() if row["order_id"] == order_id)
        _record_independent_creation_verification(attempt, order)

    async def create_attempt(self, **kwargs):
        if self.conflict_next_create:
            self.conflict_next_create = False
            self.conflicts += 1
            raise subscription_service.checkout_attempts_repo.CheckoutAttemptConflict(
                "checkout_attempts_active_compatible_attempt_idx"
            )
        attempt_id = str(kwargs["attempt_id"])
        row = deepcopy({key: value for key, value in kwargs.items() if key != "conn"})
        row.update(id=attempt_id, state="creating", provider="stripe", order_id=None)
        self.attempts[attempt_id] = row
        self.mutations.append("create_attempt")
        return deepcopy(row)

    async def attach_order(self, **kwargs):
        row = self.attempts[str(kwargs["attempt_id"])]
        row["order_id"] = str(kwargs["order_id"])
        row["metadata"].update(deepcopy(kwargs.get("metadata") or {}))
        self.mutations.append("attach_order")
        return deepcopy(row)

    async def mark_open(self, **kwargs):
        row = self.attempts[str(kwargs["attempt_id"])]
        row.update(
            {
                key: value
                for key, value in kwargs.items()
                if key
                not in {
                    "metadata",
                    "attempt_id",
                    "conn",
                    "expected_states",
                    "expected_request_id",
                }
            }
        )
        row["metadata"].update(deepcopy(kwargs.get("metadata") or {}))
        row["state"] = "open"
        self.mutations.append("mark_open")
        return deepcopy(row)

    async def mark_review(self, **kwargs):
        row = self.attempts[str(kwargs["attempt_id"])]
        row.update(state="operator_review", operator_review_reason=kwargs["reason"])
        row["metadata"].update(deepcopy(kwargs.get("metadata") or {}))
        self.mutations.append("mark_review")
        return deepcopy(row)

    async def mark_unknown(self, **kwargs):
        row = self.attempts[str(kwargs["attempt_id"])]
        row.update(state="creation_unknown", last_error_code=kwargs["error_code"])
        row["metadata"].update(deepcopy(kwargs.get("metadata") or {}))
        self.mutations.append("mark_unknown")
        return deepcopy(row)

    async def create_order(self, **kwargs):
        order_id = self.order_id_override or str(uuid4())
        row = deepcopy({key: value for key, value in kwargs.items() if key != "conn"})
        row.update(id=order_id, status="pending")
        self.orders[order_id] = row
        self.mutations.append("create_order")
        return deepcopy(row)

    async def get_order(self, order_id, **kwargs):
        return deepcopy(self.orders.get(str(order_id)))

    async def set_checkout_reference(self, **kwargs):
        row = self.orders[str(kwargs["order_id"])]
        row.update(
            stripe_checkout_id=kwargs["checkout_id"],
            stripe_customer_id=kwargs["customer_id"],
        )
        self.mutations.append("set_checkout_reference")
        return deepcopy(row)

    async def billing_log(self, **kwargs):
        self.mutations.append("billing_log")

    async def customer(self, user):
        assert user["id"] == self.user["id"]
        return "cus_gm7"

    async def price(self, price_config, stripe_context):
        interval = price_config.price_id.rsplit("_", 1)[1]
        return {**_gm7_complete_price(interval), "id": price_config.price_id, "product": "prod_gm7_membership"}

    def create_session(self, **kwargs):
        self.provider_requests.append(deepcopy(kwargs))
        session_id = self.session_id_override or f"cs_gm7_{len(self.provider_requests)}"
        now = datetime.now(timezone.utc)
        response = {
            "id": session_id,
            "object": "checkout.session",
            "client_secret": f"{session_id}_secret",
            "mode": kwargs["mode"],
            "customer": kwargs["customer"],
            "metadata": deepcopy(kwargs["metadata"]),
            "livemode": False,
            "status": "open",
            "payment_status": "unpaid",
            "currency": "sek",
            "created": int(now.timestamp()),
            "expires_at": int((now + timedelta(days=1)).timestamp()),
            "subscription": None,
        }
        if kwargs.get("metadata", {}).get("checkout_attempt_id"):
            response = {**_gm7_complete_session(kwargs), "id": session_id, "client_secret": f"{session_id}_secret"}
        self.provider_responses.append(deepcopy(response))
        return response

    async def create(self, interval=SubscriptionInterval.month):
        return await subscription_service.create_subscription_checkout(self.user, interval)

    async def reuse(self, surface: str):
        if surface == "get":
            before = deepcopy((self.attempts, self.orders, self.mutations, self.provider_requests))
            result = await subscription_service.get_onboarding_checkout_state(self.user, SubscriptionInterval.month)
            assert (
                self.attempts,
                self.orders,
                self.mutations,
                self.provider_requests,
            ) == before
            return result
        if surface == "conflict":
            self.hide_next_lookup = True
            self.conflict_next_create = True
        try:
            return await self.create()
        except subscription_service.SubscriptionError as exc:
            return exc


def _assert_blocked(result, surface: str) -> None:
    if surface == "get":
        assert result.launch is None, "commercially inadmissible checkout escaped through GET launch"
        assert result.action in {
            OnboardingCheckoutRecoveryAction.contact_support,
            OnboardingCheckoutRecoveryAction.wait_for_settlement,
        }
    else:
        assert isinstance(
            result, subscription_service.SubscriptionError
        ), f"commercially inadmissible checkout escaped through {surface} POST launch: {result!r}"
        assert result.status_code == 409


@pytest.mark.parametrize("surface", ["initial", "conflict", "get"])
async def test_gm7_prior_trial_checkout_never_returns_immediate_pay_launch(monkeypatch, surface):
    harness = _CheckoutHarness(monkeypatch)
    original = harness.seed_historical_trial()
    harness.elect_free()

    result = await harness.reuse(surface)

    assert len(harness.provider_requests) == 0
    assert original.session_id == "cs_gm7_1"
    assert harness.conflicts == (1 if surface == "conflict" else 0)
    _assert_blocked(result, surface)


@pytest.mark.parametrize("surface", ["initial", "conflict", "get"])
async def test_gm7_unknown_legacy_checkout_never_returns_launch(monkeypatch, surface):
    harness = _CheckoutHarness(monkeypatch)
    harness.elect_free()
    original = await harness.create()
    attempt = next(iter(harness.attempts.values()))
    attempt["metadata"] = {"stripe_client_secret": original.client_secret}
    harness.orders[original.order_id]["metadata"] = {}

    result = await harness.reuse(surface)

    assert len(harness.provider_requests) == 1
    assert harness.conflicts == (1 if surface == "conflict" else 0)
    _assert_blocked(result, surface)


@pytest.mark.parametrize("surface", ["initial", "conflict", "get"])
async def test_gm7_compatible_checkout_preserves_idempotent_launch_without_settlement(monkeypatch, surface):
    harness = _CheckoutHarness(monkeypatch)
    harness.elect_free()
    original = await harness.create()
    assert "trial_period_days" not in harness.provider_requests[0]["subscription_data"]
    harness.verify_created(original.order_id)

    result = await harness.reuse(surface)

    if surface == "get":
        assert result.action == OnboardingCheckoutRecoveryAction.resume_checkout
        result = result.launch
    assert result is not None
    assert result.session_id == original.session_id
    assert result.order_id == original.order_id
    assert result.client_secret == original.client_secret
    assert len(harness.provider_requests) == len(harness.orders) == len(harness.attempts) == 1
    assert all(order["status"] == "pending" for order in harness.orders.values())
    assert harness.membership["source"] == "free"


async def test_gm7_month_then_year_admits_only_one_payable_checkout(monkeypatch):
    harness = _CheckoutHarness(monkeypatch)
    harness.elect_free()
    await harness.create(SubscriptionInterval.month)
    try:
        await harness.create(SubscriptionInterval.year)
    except subscription_service.SubscriptionError as exc:
        assert exc.status_code == 409

    assert len(harness.provider_requests) == 1, "one ordinary-membership intent created two payable sessions"
    assert len(harness.attempts) == len(harness.orders) == 1


@pytest.mark.parametrize("source", ["invitation", "teacher_manual_grant"])
async def test_gm7_existing_grant_still_prevents_checkout_launch(monkeypatch, source):
    harness = _CheckoutHarness(monkeypatch)
    harness.elect_free()
    await harness.create()
    harness.membership = {
        "status": "active",
        "source": source,
        "expires_at": datetime.now(timezone.utc) + timedelta(days=365),
    }

    result = await harness.reuse("initial")

    _assert_blocked(result, "initial")
    assert len(harness.provider_requests) == 1
    assert harness.membership["source"] == source


async def test_gm7_schema_preserves_valid_superseded_successor_relationship():
    user_id, order_id, old_id, new_id = (uuid4() for _ in range(4))
    async with db.pool.connection() as conn:
        async with conn.transaction(force_rollback=True):
            async with conn.cursor() as cur:
                await cur.execute(
                    (
                        "INSERT INTO app.auth_subjects (user_id,email,role,onboarding_state) VALUES (%s,%s,'learner',"
                        "'completed')"
                    ),
                    (user_id, f"gm7-{user_id}@example.test"),
                )
                await cur.execute(
                    (
                        'INSERT INTO app.orders (id,user_id,order_type,amount_cents,currency,status) VALUES (%s,%s,'
                        "'subscription',13000,'sek','pending')"
                    ),
                    (order_id, user_id),
                )
                for attempt_id, state, bound_order in (
                    (old_id, "canceled", order_id),
                    (new_id, "creating", None),
                ):
                    await cur.execute(
                        (
                            'INSERT INTO app.checkout_attempts\n'
                            '                        (id,user_id,email,order_id,product_key,interval,runtime_channel,'
                            'provider_idempotency_key_hash,state)\n'
                            "                        VALUES (%s,%s,%s,%s,'ordinary_membership','month',"
                            "'ordinary_self_signup',%s,%s::app.checkout_attempt_state)"
                        ),
                        (
                            attempt_id,
                            user_id,
                            f"gm7-{user_id}@example.test",
                            bound_order,
                            str(attempt_id),
                            state,
                        ),
                    )
                await cur.execute(
                    "UPDATE app.checkout_attempts SET state='superseded',superseded_by_attempt_id=%s WHERE id=%s",
                    (new_id, old_id),
                )
                with pytest.raises(errors.CheckViolation) as refusal:
                    async with conn.transaction():
                        await cur.execute(
                            (
                                "UPDATE app.checkout_attempts SET state='operator_review',"
                                "operator_review_reason='late_payment' WHERE id=%s"
                            ),
                            (old_id,),
                        )
                assert refusal.value.diag.constraint_name == "checkout_attempts_superseded_target_check"
                await cur.execute(
                    "SELECT state::text,superseded_by_attempt_id FROM app.checkout_attempts WHERE id=%s",
                    (old_id,),
                )
                assert await cur.fetchone() == ("superseded", new_id)


# GM7 repository/transaction proofs. These use the real local database and real
# membership_grant_transaction; only provider work is replaced in service races.
async def _gm7_repository_subject(conn):
    user_id = str(uuid4())
    user = {"id": user_id, "email": f"gm7-repository-{user_id}@example.test"}
    await conn.execute(
        "INSERT INTO app.auth_subjects (user_id,email,role,onboarding_state) " "VALUES (%s,%s,'learner','completed')",
        (user_id, user["email"]),
    )
    return user


async def _gm7_repository_order(conn, user):
    from app.repositories import orders

    return await orders.create_order(
        user_id=user["id"],
        course_id=None,
        bundle_id=None,
        order_type="subscription",
        amount_cents=13000,
        currency="sek",
        stripe_customer_id=f"cus_{user['id']}",
        conn=conn,
    )


def _gm7_repository_attempt_params(user, *, interval="month"):
    attempt_id = str(uuid4())
    return {
        "attempt_id": attempt_id,
        "user_id": user["id"],
        "email": user["email"],
        "product_key": "ordinary_membership",
        "runtime_channel": "ordinary_self_signup",
        "interval": interval,
        "stripe_customer_id": f"cus_{user['id']}",
        "provider_idempotency_key_hash": f"gm7-test-{attempt_id}",
        "metadata": {"gm7_request_id": attempt_id},
    }


async def _gm7_repository_open_attempt(conn, user):
    from app.repositories import checkout_attempts as repository

    params = _gm7_repository_attempt_params(user)
    attempt = await repository.create_attempt(**params, conn=conn)
    order = await _gm7_repository_order(conn, user)
    await repository.attach_order(attempt_id=attempt["id"], order_id=order["id"], conn=conn)
    attempt = await repository.mark_attempt_open(
        attempt_id=attempt["id"],
        stripe_checkout_id=f"cs_{attempt['id']}",
        stripe_customer_id=params["stripe_customer_id"],
        expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        provider_created_at=datetime.now(timezone.utc),
        conn=conn,
        expected_states=("creating",),
        expected_request_id=params["attempt_id"],
    )
    assert attempt is not None
    return attempt, order


async def test_gm7_repository_shared_connection_and_conflict_savepoint_rollback():
    from app.repositories import checkout_attempts as repository

    async with db.pool.connection() as conn:
        async with conn.transaction(force_rollback=True):
            user = await _gm7_repository_subject(conn)
            attempt, order = await _gm7_repository_open_attempt(conn, user)
            with pytest.raises(repository.CheckoutAttemptConflict):
                await repository.create_attempt(**_gm7_repository_attempt_params(user), conn=conn)
            # The uniqueness loser must preserve the caller's transaction.
            snapshot = await repository.get_ordinary_purchase_snapshot(user["id"], conn=conn, for_update=True)
            assert [row["id"] for row in snapshot["attempts"]] == [attempt["id"]]
            assert [row["id"] for row in snapshot["orders"]] == [order["id"]]
            assert snapshot["orphan_orders"] == []
            async with db.pool.connection() as other:
                assert await repository.get_attempt_by_id(attempt["id"], conn=other) is None
        assert await repository.get_attempt_by_id(attempt["id"], conn=conn) is None


async def test_gm7_repository_creation_cas_cannot_overwrite_payment_state():
    from app.repositories import checkout_attempts as repository

    async with db.pool.connection() as conn:
        async with conn.transaction(force_rollback=True):
            user = await _gm7_repository_subject(conn)
            params = _gm7_repository_attempt_params(user)
            attempt = await repository.create_attempt(**params, conn=conn)
            order = await _gm7_repository_order(conn, user)
            await repository.attach_order(attempt_id=attempt["id"], order_id=order["id"], conn=conn)
            assert (
                await repository.mark_attempt_open(
                    attempt_id=attempt["id"],
                    stripe_checkout_id="cs_wrong_request",
                    stripe_customer_id=params["stripe_customer_id"],
                    expires_at=datetime.now(timezone.utc),
                    provider_created_at=datetime.now(timezone.utc),
                    conn=conn,
                    expected_states=("creating",),
                    expected_request_id="different-request",
                )
                is None
            )
            await repository.mark_attempt_settlement_pending(attempt_id=attempt["id"], conn=conn)
            assert (
                await repository.mark_attempt_open(
                    attempt_id=attempt["id"],
                    stripe_checkout_id="cs_late_creation",
                    stripe_customer_id=params["stripe_customer_id"],
                    expires_at=datetime.now(timezone.utc),
                    provider_created_at=datetime.now(timezone.utc),
                    conn=conn,
                    expected_states=("creating",),
                    expected_request_id=params["attempt_id"],
                )
                is None
            )
            for method in (
                repository.mark_attempt_create_failed,
                repository.mark_attempt_creation_unknown,
            ):
                assert (
                    await method(
                        attempt_id=attempt["id"],
                        error_code="late_provider_response",
                        conn=conn,
                        expected_states=("creating",),
                        expected_request_id=params["attempt_id"],
                    )
                    is None
                )
            current = await repository.get_attempt_by_id(attempt["id"], conn=conn)
            assert current["state"] == "settlement_pending"
            assert current["stripe_checkout_id"] is None


async def _gm7_repository_handoff_fixture(conn):
    from app.repositories import checkout_attempts as repository

    user = await _gm7_repository_subject(conn)
    attempt, _ = await _gm7_repository_open_attempt(conn, user)
    operation_id, observation_id = str(uuid4()), str(uuid4())
    await repository.claim_replacement(
        attempt["id"],
        operation_id=operation_id,
        conn=conn,
        metadata_patch={
            "gm7_replacement": {
                "version": 1,
                "operation_id": operation_id,
                "predecessor_attempt_id": str(attempt["id"]),
                "predecessor_session_id": attempt["stripe_checkout_id"],
                "requested_terms": {"synthetic_repository_test": True},
            }
        },
    )
    # A stored reference proves repository binding only. It does not provide a
    # provider guarantee, and this test never invokes a provider operation.
    await repository.append_ordinary_attempt_evidence(
        attempt["id"],
        {
            "gm7_provider_observations": {
                "version": 1,
                "items": [
                    {
                        "observation_id": observation_id,
                        "synthetic_repository_test": True,
                    }
                ],
            }
        },
        conn=conn,
    )
    successor = _gm7_repository_attempt_params(user)
    order = await _gm7_repository_order(conn, user)
    return attempt, {
        "successor_params": successor,
        "successor_order_id": order["id"],
        "operation_id": operation_id,
        "terminal_state": "expired",
        "proof_observation_id": observation_id,
        "conn": conn,
    }


@pytest.mark.parametrize(
    "interruption",
    ["after_terminal", "after_insert", "after_order_binding", "after_lineage"],
)
async def test_gm7_repository_handoff_failure_preserves_durable_predecessor(monkeypatch, interruption):
    from app.repositories import checkout_attempts as repository

    class InjectedInterruption(RuntimeError):
        pass

    original_create = repository.create_attempt
    original_attach = repository.attach_order
    original_transition = repository.transition_ordinary_attempt

    async def interrupted_create(**kwargs):
        if interruption == "after_terminal":
            raise InjectedInterruption(interruption)
        return await original_create(**kwargs)

    async def interrupted_attach(**kwargs):
        if interruption == "after_insert":
            raise InjectedInterruption(interruption)
        return await original_attach(**kwargs)

    async def interrupted_transition(**kwargs):
        if kwargs["state"] == "superseded" and interruption == "after_order_binding":
            raise InjectedInterruption(interruption)
        result = await original_transition(**kwargs)
        if kwargs["state"] == "superseded" and interruption == "after_lineage":
            raise InjectedInterruption(interruption)
        return result

    async with db.pool.connection() as conn:
        async with conn.transaction(force_rollback=True):
            predecessor, kwargs = await _gm7_repository_handoff_fixture(conn)
            monkeypatch.setattr(repository, "create_attempt", interrupted_create)
            monkeypatch.setattr(repository, "attach_order", interrupted_attach)
            monkeypatch.setattr(repository, "transition_ordinary_attempt", interrupted_transition)
            with pytest.raises(InjectedInterruption, match=interruption):
                await repository.handoff_replacement(predecessor["id"], **kwargs)
            current = await repository.get_attempt_by_id(predecessor["id"], conn=conn)
            assert current["state"] == "operator_review"
            assert current["superseded_by_attempt_id"] is None
            assert current["metadata"]["gm7_replacement"]["operation_id"] == kwargs["operation_id"]
            assert current["metadata"]["gm7_provider_observations"]["items"]
            assert await repository.get_attempt_by_id(kwargs["successor_params"]["attempt_id"], conn=conn) is None


async def test_gm7_repository_handoff_replay_and_late_review_preserve_lineage():
    from app.repositories import checkout_attempts as repository

    async with db.pool.connection() as conn:
        async with conn.transaction(force_rollback=True):
            predecessor, kwargs = await _gm7_repository_handoff_fixture(conn)
            invalid = {**kwargs, "proof_observation_id": "unrecorded-proof"}
            assert await repository.handoff_replacement(predecessor["id"], **invalid) is None
            result = await repository.handoff_replacement(predecessor["id"], **kwargs)
            assert result is not None
            assert result["predecessor"]["state"] == "superseded"
            assert result["successor"]["state"] == "creating"
            assert result["predecessor"]["superseded_by_attempt_id"] == result["successor"]["id"]
            assert (await repository.handoff_replacement(predecessor["id"], **kwargs)) == result
            reviewed = await repository.mark_attempt_operator_review(
                attempt_id=predecessor["id"],
                reason="late_genuine_payment",
                conn=conn,
                metadata={"gm7_reconciliation_required": True},
            )
            assert reviewed["state"] == "superseded"
            assert reviewed["superseded_by_attempt_id"] == result["successor"]["id"]
            assert reviewed["recovery_action"] == "contact_support"
            assert await repository.handoff_replacement(predecessor["id"], **kwargs) is None


async def test_gm7_repository_evidence_conflicts_are_retained_without_rebinding():
    from app.repositories import checkout_attempts as repository

    async with db.pool.connection() as conn:
        async with conn.transaction(force_rollback=True):
            user = await _gm7_repository_subject(conn)
            attempt = await repository.create_attempt(**_gm7_repository_attempt_params(user), conn=conn)
            original_request = {"version": 1, "binding": {"request_id": "original"}}
            event = {
                "version": 1,
                "provider": "stripe",
                "event_id": "evt_same",
                "payment_status": "paid",
            }
            observation = {
                "observation_id": "observation_same",
                "terminal_state": "expired",
            }
            patch = {
                "gm7_creation_request": original_request,
                "gm7_replacement": {
                    "version": 1,
                    "operation_id": "operation",
                    "requested_terms": {"amount": 13000},
                },
                "gm7_financial_events": {"version": 1, "items": [event]},
                "gm7_provider_observations": {"version": 1, "items": [observation]},
            }
            await repository.append_ordinary_attempt_evidence(attempt["id"], patch, conn=conn)
            replay = await repository.append_ordinary_attempt_evidence(attempt["id"], patch, conn=conn)
            assert replay["metadata"]["gm7_financial_events"]["items"] == [event]
            assert replay["metadata"]["gm7_provider_observations"]["items"] == [observation]
            assert not replay["metadata"].get("gm7_reconciliation_required")
            result = await repository.append_ordinary_attempt_evidence(
                attempt["id"],
                {
                    "gm7_creation_request": {
                        "version": 1,
                        "binding": {"request_id": "different"},
                    },
                    "gm7_replacement": {
                        "version": 1,
                        "operation_id": "operation",
                        "requested_terms": {"amount": 0},
                    },
                    "gm7_financial_events": {
                        "version": 1,
                        "items": [{**event, "payment_status": "unpaid"}],
                    },
                    "gm7_provider_observations": {
                        "version": 1,
                        "items": [{**observation, "terminal_state": "canceled"}],
                    },
                },
                conn=conn,
            )
            assert result["state"] == "creating"
            assert result["metadata"]["gm7_creation_request"] == original_request
            assert result["metadata"]["gm7_replacement"]["requested_terms"] == {"amount": 13000}
            assert len(result["metadata"]["gm7_financial_events"]["items"]) == 2
            assert len(result["metadata"]["gm7_provider_observations"]["items"]) == 4
            assert result["metadata"]["gm7_reconciliation_required"] is True


@pytest.mark.parametrize("race", ["year_request", "settlement"])
async def test_gm7_repository_real_subject_lock_serializes_creation_and_payment(monkeypatch, race):
    import asyncio
    import hashlib
    import threading

    from app.repositories import checkout_attempts as repository
    from app.repositories import membership_support

    async with db.pool.connection() as conn:
        user = await _gm7_repository_subject(conn)
        await conn.commit()
    async with db.pool.connection() as conn:
        cursor = await conn.execute("SELECT membership_id FROM app.memberships WHERE user_id=%s", (user["id"],))
        assert await cursor.fetchone() is None

    from app.services import membership_tier_election_service

    await membership_tier_election_service.elect_tier(user["id"], "free")
    async with db.pool.connection() as conn:
        await conn.execute(
            "INSERT INTO app.stripe_customers (user_id, customer_id) VALUES (%s,%s)", (user["id"], f"cus_{user['id']}")
        )
        await conn.commit()

    snapshot_reader = repository.get_ordinary_purchase_snapshot
    lock_verified_before_reservation = False

    async def locked_snapshot(user_id, **kwargs):
        nonlocal lock_verified_before_reservation
        if kwargs.get("for_update") and not lock_verified_before_reservation:
            # Verify the actual service owns the established user key before
            # reserving either interval, even without any membership row.
            lock_key = int.from_bytes(
                hashlib.blake2b(user_id.encode("utf-8"), digest_size=8, person=b"aveli-memgrant").digest(),
                byteorder="big",
                signed=True,
            )
            async with db.pool.connection() as contender:
                cur = await contender.execute("SELECT pg_try_advisory_xact_lock(%s::bigint)", (lock_key,))
                assert await cur.fetchone() == (False,)
            lock_verified_before_reservation = True
        return await snapshot_reader(user_id, **kwargs)

    monkeypatch.setattr(repository, "get_ordinary_purchase_snapshot", locked_snapshot)

    async def no_intent(**kwargs):
        return None

    async def customer(_user):
        return f"cus_{user['id']}"

    async def price(config, context):
        interval = "year" if config.price_id.endswith("year") else "month"
        return {
            "id": config.price_id,
            "unit_amount": 130000 if interval == "year" else 13000,
            "currency": "sek",
            "recurring": {"interval": interval, "interval_count": 1},
        }

    monkeypatch.setattr(
        subscription_service.acquisition_intent_service,
        "prepare_membership_checkout",
        no_intent,
    )
    monkeypatch.setattr(
        subscription_service.acquisition_intent_service,
        "mark_checkout_started",
        no_intent,
    )
    monkeypatch.setattr(subscription_service, "_get_or_create_customer", customer)
    monkeypatch.setattr(
        subscription_service.stripe_mode,
        "resolve_stripe_context",
        lambda: subscription_service.stripe_mode.StripeContext(
            secret_key="sk_test_gm7_fake",
            secret_source="process_owned_test",
            mode=subscription_service.stripe_mode.StripeMode.test,
        ),
    )
    monkeypatch.setattr(
        subscription_service.stripe_mode,
        "resolve_membership_price",
        lambda interval, context: SimpleNamespace(
            price_id=f"price_gm7_{interval.value}",
            env_var="PROCESS_OWNED_GM7_TEST",
        ),
    )
    monkeypatch.setattr(subscription_service.stripe_mode, "ensure_price_accessible", price)
    entered = asyncio.Event()
    release = threading.Event()
    loop = asyncio.get_running_loop()
    calls = []

    def create_session(**kwargs):
        calls.append(deepcopy(kwargs))
        loop.call_soon_threadsafe(entered.set)
        assert release.wait(timeout=10), "test did not release the local provider fake"
        response = _gm7_complete_session(kwargs)
        response["id"] = f"cs_{user['id']}"
        return response

    monkeypatch.setattr(subscription_service.stripe.checkout.Session, "create", create_session)
    pending = asyncio.create_task(subscription_service.create_subscription_checkout(user, SubscriptionInterval.month))
    try:
        await asyncio.wait_for(entered.wait(), timeout=10)
        # A separate connection sees the committed version before the fake
        # provider returns; attach_order alone is not a durability proof.
        persisted = await repository.get_ordinary_purchase_snapshot(user["id"])
        persisted_request = persisted["attempts"][0]["metadata"]["gm7_creation_request"]
        assert persisted_request["stripe_request_api_version"] == "2025-08-27.basil"
        assert persisted_request["stripe_request_api_version"] == calls[0]["stripe_version"]
        if race == "year_request":
            with pytest.raises(subscription_service.SubscriptionError) as refusal:
                await subscription_service.create_subscription_checkout(user, SubscriptionInterval.year)
            assert refusal.value.status_code == 409
        else:
            # A different real connection acquires the same subject lock while
            # provider work is outside transactions, then wins settlement.
            async with membership_support.membership_grant_transaction(user["id"]) as conn:
                snapshot = await repository.get_ordinary_purchase_snapshot(user["id"], conn=conn, for_update=True)
                assert len(snapshot["attempts"]) == 1
                await repository.mark_attempt_settlement_pending(attempt_id=snapshot["attempts"][0]["id"], conn=conn)
        release.set()
        if race == "settlement":
            with pytest.raises(subscription_service.SubscriptionError) as refusal:
                await pending
            assert refusal.value.status_code == 409
        else:
            assert (await pending).session_id == f"cs_{user['id']}"
    finally:
        release.set()
        if not pending.done():
            pending.cancel()
        await asyncio.gather(pending, return_exceptions=True)
    snapshot = await repository.get_ordinary_purchase_snapshot(user["id"])
    assert lock_verified_before_reservation
    assert len(calls) == len(snapshot["attempts"]) == len(snapshot["orders"]) == 1
    current = snapshot["attempts"][0]
    assert current["interval"] == "month"
    if race == "settlement":
        assert current["state"] == "settlement_pending"
        assert current["stripe_checkout_id"] is None
        assert current["metadata"]["gm7_reconciliation_required"] is True
        assert current["metadata"]["gm7_provider_observations"]["items"][0]["session_id"] == f"cs_{user['id']}"


@pytest.mark.parametrize(
    "binding_field",
    [
        "subject_id",
        "attempt_id",
        "order_id",
        "session_id",
        "customer_id",
        "request_id",
        "idempotency_key_hash",
    ],
)
async def test_gm7_typed_creation_rejects_each_unbound_identity(binding_field):
    attempt, order = _verified_checkout_rows(user_id="subject_gm7")
    requested = semantics.ordinary_requested_terms(interval="month", price_id="price_gm7_month", provider_mode="test")
    attempt["metadata"]["gm7_creation_confirmation"]["binding"][binding_field] = "different_identity"
    result = semantics.compare_checkout(requested=requested, attempt=attempt, order=order)
    assert result.result == semantics.Compatibility.UNKNOWN
    assert result.reason == "commercial_profile_unknown"


@pytest.mark.parametrize(
    ("target", "path", "value"),
    [
        ("attempt", ("metadata", "gm7_creation_confirmation"), None),
        ("attempt", ("metadata", "gm7_creation_request"), None),
        ("attempt", ("metadata", "gm7_creation_confirmation", "version"), 2),
        ("attempt", ("metadata", "gm7_creation_confirmation", "version"), True),
        (
            "attempt",
            ("metadata", "gm7_creation_confirmation", "defaults_resolved"),
            False,
        ),
        (
            "attempt",
            ("metadata", "gm7_creation_confirmation", "request_digest"),
            "opaque-unbound-hash",
        ),
        ("attempt", ("metadata", "gm7_creation_confirmation", "terms", "trial"), None),
        (
            "attempt",
            ("metadata", "gm7_creation_confirmation", "terms", "payment_mode"),
            "unrecognized_mode",
        ),
        (
            "attempt",
            (
                "metadata",
                "gm7_creation_confirmation",
                "terms",
                "payment_method_collection",
            ),
            "unrecognized_collection",
        ),
        (
            "attempt",
            (
                "metadata",
                "gm7_creation_confirmation",
                "terms",
                "components",
                0,
                "amount_minor",
            ),
            None,
        ),
        (
            "attempt",
            (
                "metadata",
                "gm7_creation_confirmation",
                "terms",
                "components",
                0,
                "amount_minor",
            ),
            True,
        ),
        (
            "attempt",
            ("metadata", "gm7_creation_confirmation", "recorded_at"),
            "2026-01-01T00:00:00",
        ),
        (
            "attempt",
            ("metadata", "gm7_creation_confirmation", "recorded_at"),
            "2025-01-01T00:00:00+00:00",
        ),
        (
            "attempt",
            ("metadata", "gm7_creation_confirmation", "provider_created_at"),
            "2027-01-01T00:00:00+00:00",
        ),
        ("order", ("amount_cents",), 13001),
        ("order", ("currency",), "usd"),
    ],
)
async def test_gm7_typed_unknown_does_not_become_incompatible(target, path, value):
    attempt, order = _verified_checkout_rows(user_id="subject_gm7")
    requested = semantics.ordinary_requested_terms(interval="month", price_id="price_gm7_month", provider_mode="test")
    owner = attempt if target == "attempt" else order
    for key in path[:-1]:
        owner = owner[key]
    owner[path[-1]] = value
    if path[-1] in {"payment_mode", "payment_method_collection"}:
        request = attempt["metadata"]["gm7_creation_request"]
        request["terms"][path[-1]] = value
        attempt["metadata"]["gm7_creation_confirmation"]["request_digest"] = semantics.evidence_digest(request)
    result = semantics.compare_checkout(requested=requested, attempt=attempt, order=order)
    assert result.result == semantics.Compatibility.UNKNOWN


@pytest.mark.parametrize("change", ["price", "amount", "currency", "quantity", "trial", "year"])
async def test_gm7_typed_known_material_change_is_incompatible(change):
    attempt, order = _verified_checkout_rows(
        user_id="subject_gm7",
        trial_days=30 if change == "trial" else 0,
        interval="year" if change == "year" else "month",
    )
    requested = semantics.ordinary_requested_terms(interval="month", price_id="price_gm7_month", provider_mode="test")
    request = attempt["metadata"]["gm7_creation_request"]
    component = request["terms"]["components"][0]
    if change == "price":
        component["price_id"] = "price_different_verified"
    elif change == "amount":
        component["amount_minor"] = order["amount_cents"] = 12900
    elif change == "currency":
        component["currency"] = order["currency"] = "usd"
    elif change == "quantity":
        component["quantity"] = 2
        order["amount_cents"] = 26000
    confirmation = attempt["metadata"]["gm7_creation_confirmation"]
    confirmation["terms"] = deepcopy(request["terms"])
    confirmation["request_digest"] = semantics.evidence_digest(request)
    result = semantics.compare_checkout(requested=requested, attempt=attempt, order=order)
    assert result.result == semantics.Compatibility.INCOMPATIBLE
    assert result.differences


async def test_gm7_equivalent_normalization_and_tier_labels_preserve_compatibility():
    attempt, order = _verified_checkout_rows(user_id="subject_gm7")
    requested = semantics.ordinary_requested_terms(interval="month", price_id="price_gm7_month", provider_mode="test")
    metadata = attempt["metadata"]
    request = metadata["gm7_creation_request"]
    request["terms"]["components"][0]["currency"] = "SEK"
    request["recorded_at"] = "2026-01-01T01:00:00+01:00"
    metadata["gm7_creation_confirmation"]["request_digest"] = semantics.evidence_digest(request)
    metadata["membership_tier_at_creation"] = "free"
    metadata["later_election_label"] = "Nyfiken"
    result = semantics.compare_checkout(requested=requested, attempt=attempt, order=order)
    assert result.result == semantics.Compatibility.COMPATIBLE


@pytest.mark.parametrize("surface", ["initial", "conflict", "get"])
async def test_gm7_former_member_resumes_her_open_no_trial_checkout(monkeypatch, surface):
    harness = _CheckoutHarness(monkeypatch)
    harness.elect_free()
    original = await harness.create()
    harness.verify_created(original.order_id)
    harness.membership = {
        "status": "expired",
        "source": "purchase",
        "expires_at": "2020-01-01T00:00:00Z",
    }
    result = await harness.reuse(surface)
    if surface == "get":
        assert result.action == OnboardingCheckoutRecoveryAction.resume_checkout
        assert result.launch.session_id == original.session_id
    else:
        assert isinstance(result, subscription_service.SubscriptionCheckoutResponse), result
        assert result.session_id == original.session_id
    assert len(harness.provider_requests) == 1
    assert not any(row["metadata"].get("gm7_replacement") for row in harness.attempts.values())


async def test_gm7_fresh_free_creation_preserves_unknown_provider_defaults(monkeypatch):
    harness = _CheckoutHarness(monkeypatch)
    harness.elect_free()

    def partial_response(**params):
        response = harness.create_session(**params)
        del response["customer"]["discount"]
        return response

    monkeypatch.setattr(subscription_service.stripe.checkout.Session, "create", partial_response)
    with pytest.raises(subscription_service.SubscriptionError) as refusal:
        await harness.create()
    assert refusal.value.status_code == 409
    attempt = next(iter(harness.attempts.values()))
    request = attempt["metadata"]["gm7_creation_request"]
    confirmation = attempt["metadata"]["gm7_creation_confirmation"]
    assert "trial_period_days" not in harness.provider_requests[0]["subscription_data"]
    assert confirmation["defaults_resolved"] is False
    assert confirmation["request_digest"] == semantics.evidence_digest(request)
    requested = semantics.ordinary_requested_terms(interval="month", price_id="price_gm7_month", provider_mode="test")
    assert (
        semantics.compare_checkout(
            requested=requested,
            attempt=attempt,
            order=harness.orders[attempt["order_id"]],
        ).result
        == semantics.Compatibility.UNKNOWN
    )
    _assert_blocked(await harness.reuse("initial"), "initial")
    assert len(harness.provider_requests) == 1


@pytest.mark.parametrize("interval", [SubscriptionInterval.month, SubscriptionInterval.year])
async def test_ordinary_signup_request_has_no_trial(monkeypatch, interval):
    harness = _CheckoutHarness(monkeypatch)
    try:
        await harness.create(interval)
    except subscription_service.SubscriptionError as refusal:
        assert refusal.status_code == 409
    assert len(harness.provider_requests) == 1
    request = harness.provider_requests[0]
    assert (
        not {"trial_period_days", "trial_end", "trial_from_plan", "trial_settings"}
        & request["subscription_data"].keys()
    )
    assert request["payment_method_collection"] == "always"
    assert request["stripe_version"] == "2025-08-27.basil"


@pytest.mark.parametrize("interval", [SubscriptionInterval.month, SubscriptionInterval.year])
async def test_ordinary_signup_gm7_admits_created_no_trial_checkout(monkeypatch, interval):
    harness = _CheckoutHarness(monkeypatch)
    result = await harness.create(interval)
    assert result.client_secret
    attempt = next(iter(harness.attempts.values()))
    actual = semantics.interpret_creation(attempt, harness.orders[attempt["order_id"]])
    assert actual is not None
    assert actual.terms.trial.kind == "none"
    assert actual.terms.payment_start.kind == "immediate"
    assert attempt["state"] == "open"
    assert harness.membership is None


_ENDED = (datetime.now(timezone.utc) - timedelta(days=40)).isoformat()
_RENEWAL_DUE = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
_TRIAL_KEYS = {"trial_period_days", "trial_end", "trial_from_plan", "trial_settings"}
_FORMER_MEMBER_ROWS = {
    "expired": {
        "status": "expired",
        "source": "purchase",
        "expires_at": _ENDED,
        "provider": "stripe",
        "provider_customer_id": "cus_gm7",
        "provider_subscription_id": "sub_gm7_former",
    },
    "canceled_past_expiry": {
        "status": "canceled",
        "source": "purchase",
        "expires_at": _ENDED,
        "canceled_at": _ENDED,
        "provider": "stripe",
        "provider_customer_id": "cus_gm7",
        "provider_subscription_id": "sub_gm7_former",
    },
    "inactive": {"status": "inactive", "source": "purchase", "expires_at": None},
    "grant_ran_out": {"status": "active", "source": "coupon", "expires_at": _ENDED},
    # J7 releases this one to the checkout; she then buys like anyone else.
    "past_due_ended_by_stripe": {
        "status": "past_due",
        "source": "purchase",
        "expires_at": _ENDED,
        "provider": "stripe",
        "provider_subscription_id": "sub_gm7_former",
    },
}
# Rows a subscription may still stand behind: no ordinary purchase, as before.
_STILL_BLOCKED_ROWS = {
    # Stripe is about to renew: the subscription behind the row is alive.
    "renewal_due": {
        "status": "active",
        "source": "purchase",
        "expires_at": _RENEWAL_DUE,
        "provider": "stripe",
        "provider_subscription_id": "sub_gm7_live",
    },
    "past_due_apple_lapsed": {
        "status": "past_due",
        "source": "purchase",
        "expires_at": _ENDED,
        "provider": "apple_iap",
        "provider_subscription_id": "2000000123456789",
    },
}
_RENEWAL_DUE_ROW = _STILL_BLOCKED_ROWS["renewal_due"]


def _stripe_subscription_status(monkeypatch, answer):
    """Stub the one Stripe read; `answer` is a status or an exception to raise."""
    reads = []

    def status(subscription_id):
        reads.append(subscription_id)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(
        subscription_service.membership_past_due_release, "retrieve_subscription_status", status
    )
    return reads


def _stripe_has_ended_subscriptions(monkeypatch):
    return _stripe_subscription_status(monkeypatch, "canceled")


@pytest.mark.parametrize("row", sorted(_FORMER_MEMBER_ROWS))
@pytest.mark.parametrize("interval", [SubscriptionInterval.month, SubscriptionInterval.year])
async def test_gm7_lapsed_member_pays_immediately_without_trial(monkeypatch, row, interval):
    reads = _stripe_has_ended_subscriptions(monkeypatch)
    harness = _CheckoutHarness(monkeypatch)
    harness.membership = deepcopy(_FORMER_MEMBER_ROWS[row])
    result = await harness.create(interval)
    assert result.client_secret
    assert reads == (["sub_gm7_former"] if row == "past_due_ended_by_stripe" else [])
    assert len(harness.provider_requests) == 1
    request = harness.provider_requests[0]
    assert not _TRIAL_KEYS & request["subscription_data"].keys()
    assert request["payment_method_collection"] == "always"
    attempt = next(iter(harness.attempts.values()))
    stored = attempt["metadata"]["gm7_creation_request"]
    assert stored["trial_explicitly_requested"] is False
    assert stored["terms"]["trial"]["kind"] == "none"
    actual = semantics.interpret_creation(attempt, harness.orders[attempt["order_id"]])
    assert actual is not None
    assert actual.terms.trial.kind == "none"
    assert actual.terms.payment_start.kind == "immediate"
    assert actual.terms.components[0].amount_minor == (13000 if interval == SubscriptionInterval.month else 130000)
    assert attempt["state"] == "open"
    assert "gm7_final_admission_refusal" not in attempt["metadata"]


@pytest.mark.parametrize("row", sorted(_STILL_BLOCKED_ROWS))
async def test_gm7_still_blocked_row_gets_no_trial_and_stays_blocked(monkeypatch, row):
    reads = _stripe_has_ended_subscriptions(monkeypatch)
    harness = _CheckoutHarness(monkeypatch)
    harness.membership = deepcopy(_STILL_BLOCKED_ROWS[row])
    with pytest.raises(subscription_service.SubscriptionError) as refusal:
        await harness.create()
    assert refusal.value.status_code == 409
    assert reads == []
    assert not _TRIAL_KEYS & harness.provider_requests[0]["subscription_data"].keys()
    attempt = next(iter(harness.attempts.values()))
    assert attempt["state"] == "operator_review"
    assert attempt["metadata"]["gm7_final_admission_refusal"] == "requested_commercial_semantics_unknown"


@pytest.mark.parametrize("row", sorted(_STILL_BLOCKED_ROWS))
@pytest.mark.parametrize("surface", ["initial", "conflict", "get"])
async def test_gm7_lapsed_unowned_purchase_policy_stays_unknown(monkeypatch, surface, row):
    """An open checkout is never resumed while its requested terms are unknown."""
    harness = _CheckoutHarness(monkeypatch)
    harness.elect_free()
    original = await harness.create()
    harness.verify_created(original.order_id)
    harness.membership = deepcopy(_STILL_BLOCKED_ROWS[row])
    result = await harness.reuse(surface)
    _assert_blocked(result, surface)
    assert len(harness.provider_requests) == 1
    assert not any(attempt["metadata"].get("gm7_replacement") for attempt in harness.attempts.values())


def _seed_settled_purchase(harness):
    attempt, order = _verified_checkout_rows(
        user_id=harness.user["id"], email=harness.user["email"], session_id="cs_gm7_settled"
    )
    attempt["state"] = "paid_applied"
    order.update(status="paid", stripe_subscription_id="sub_gm7_former")
    harness.attempts[attempt["id"]] = attempt
    harness.orders[order["id"]] = order
    return attempt


@pytest.mark.parametrize("row", sorted(_FORMER_MEMBER_ROWS) + ["free"])
async def test_gm7_former_member_after_settled_purchase_may_buy_again(monkeypatch, row):
    """A settled earlier purchase no longer sends her to support (M-010 b).

    Only once its subscription is shown to have ended: by the ended Stripe
    row that carries it, or else by one read at Stripe on each surface.
    """
    reads = _stripe_has_ended_subscriptions(monkeypatch)
    harness = _CheckoutHarness(monkeypatch)
    _seed_settled_purchase(harness)
    if row == "free":
        harness.elect_free()
    else:
        harness.membership = deepcopy(_FORMER_MEMBER_ROWS[row])
    state = await harness.reuse("get")
    assert state.action == OnboardingCheckoutRecoveryAction.none
    assert state.reason == "previous_membership_ended"
    assert state.launch is None
    result = await harness.create()
    assert result.client_secret
    assert len(harness.provider_requests) == 1
    assert not _TRIAL_KEYS & harness.provider_requests[0]["subscription_data"].keys()
    states = sorted(attempt["state"] for attempt in harness.attempts.values())
    assert states == ["open", "paid_applied"]
    if row in {"expired", "canceled_past_expiry"}:
        # The ended row carries the very subscription she paid: no read.
        assert reads == []
    else:
        # J7's own read for the released past_due row; the settled read otherwise.
        assert reads == ["sub_gm7_former", "sub_gm7_former"]


@pytest.mark.parametrize(
    "answer",
    [
        "canceled",
        "incomplete_expired",
        subscription_service.stripe.error.InvalidRequestError(  # type: ignore[attr-defined]
            "No such subscription", param="id", code="resource_missing"
        ),
    ],
    ids=["canceled", "incomplete_expired", "missing_at_stripe"],
)
async def test_gm7_settled_subscription_ended_at_stripe_frees_a_free_row(monkeypatch, answer):
    reads = _stripe_subscription_status(monkeypatch, answer)
    harness = _CheckoutHarness(monkeypatch)
    _seed_settled_purchase(harness)
    harness.elect_free()
    state = await harness.reuse("get")
    assert state.reason == "previous_membership_ended"
    assert reads == ["sub_gm7_former"]


_SETTLED_SUBSCRIPTION_UNPROVEN_ROWS = {
    # The review's case: a paying member in her renewal window picks Nyfiken,
    # the free row wipes the subscription id, and Stripe then renews.
    "free": {"status": "active", "source": "free", "expires_at": None},
    # A grant issued while her checkout was open; the Stripe subscription
    # lived on behind it (membership_provider_transition_refused).
    "grant_ran_out": _FORMER_MEMBER_ROWS["grant_ran_out"],
    "inactive": _FORMER_MEMBER_ROWS["inactive"],
    # An ended Stripe row, but for another subscription than the one she paid.
    "expired_other_subscription": {
        **_FORMER_MEMBER_ROWS["expired"],
        "provider_subscription_id": "sub_gm7_other",
    },
}


@pytest.mark.parametrize("row", sorted(_SETTLED_SUBSCRIPTION_UNPROVEN_ROWS))
@pytest.mark.parametrize(
    "answer",
    ["active", "trialing", "past_due", "unpaid", RuntimeError("stripe unavailable")],
    ids=["active", "trialing", "past_due", "unpaid", "read_fails"],
)
async def test_gm7_settled_subscription_still_alive_blocks_a_second_purchase(monkeypatch, row, answer):
    """No second subscription while the one she paid for may still renew.

    GET keeps the M-010 b support answer, and a direct POST (an acquisition
    intent skips the GET) is refused before anything is reserved or sent.
    """
    reads = _stripe_subscription_status(monkeypatch, answer)
    harness = _CheckoutHarness(monkeypatch)
    settled = _seed_settled_purchase(harness)
    harness.membership = deepcopy(_SETTLED_SUBSCRIPTION_UNPROVEN_ROWS[row])
    state = await harness.reuse("get")
    assert state.action == OnboardingCheckoutRecoveryAction.contact_support
    assert state.reason == "paid_applied_without_active_membership"
    assert state.launch is None
    with pytest.raises(subscription_service.SubscriptionError) as refusal:
        await harness.create()
    assert refusal.value.status_code == 409
    assert harness.provider_requests == []
    assert list(harness.attempts) == [settled["id"]]
    assert "create_attempt" not in harness.mutations
    assert reads == ["sub_gm7_former", "sub_gm7_former"]


async def test_gm7_settled_subscription_without_stripe_id_is_never_shown_ended(monkeypatch):
    reads = _stripe_has_ended_subscriptions(monkeypatch)
    harness = _CheckoutHarness(monkeypatch)
    settled = _seed_settled_purchase(harness)
    harness.orders[settled["order_id"]]["stripe_subscription_id"] = None
    harness.elect_free()
    state = await harness.reuse("get")
    assert state.action == OnboardingCheckoutRecoveryAction.contact_support
    with pytest.raises(subscription_service.SubscriptionError):
        await harness.create()
    assert harness.provider_requests == []
    assert reads == []


async def test_gm7_settled_subscription_is_read_with_no_connection_or_lock_held(monkeypatch):
    """As J7: Stripe is never read under the subject's lock or in a transaction."""
    harness = _CheckoutHarness(monkeypatch)
    _seed_settled_purchase(harness)
    harness.elect_free()
    held = {"now": 0}
    during_reads = []

    class _TrackedConnection(_UnitConnection):
        async def __aenter__(self):
            held["now"] += 1
            return self

        async def __aexit__(self, exc_type, exc, tb):
            held["now"] -= 1
            return False

    class _TrackedPool:
        def connection(self):
            return _TrackedConnection()

    @asynccontextmanager
    async def _tracked_lock(user_id):
        held["now"] += 1
        try:
            yield _UnitConnection()
        finally:
            held["now"] -= 1

    def status(subscription_id):
        during_reads.append(held["now"])
        return "canceled"

    monkeypatch.setattr(subscription_service, "pool", _TrackedPool())
    monkeypatch.setattr(
        subscription_service.membership_support_repo, "membership_grant_transaction", _tracked_lock
    )
    monkeypatch.setattr(
        subscription_service.membership_past_due_release, "retrieve_subscription_status", status
    )
    state = await harness.reuse("get")
    assert state.reason == "previous_membership_ended"
    assert (await harness.create()).client_secret
    assert during_reads == [0, 0]


@pytest.mark.parametrize("row", ["no_row", "renewal_due"])
async def test_gm7_settled_purchase_without_ended_membership_still_needs_support(monkeypatch, row):
    reads = _stripe_has_ended_subscriptions(monkeypatch)
    harness = _CheckoutHarness(monkeypatch)
    _seed_settled_purchase(harness)
    harness.membership = None if row == "no_row" else deepcopy(_RENEWAL_DUE_ROW)
    state = await harness.reuse("get")
    assert state.action == OnboardingCheckoutRecoveryAction.contact_support
    assert state.reason == "paid_applied_without_active_membership"
    assert harness.provider_requests == []
    assert reads == []


async def test_gm7_version_pin_sdk_request(monkeypatch):
    harness = _CheckoutHarness(monkeypatch)
    harness.elect_free()
    await harness.create()
    assert harness.provider_requests[0].get("stripe_version") == "2025-08-27.basil"


async def test_gm7_version_pin_request_persisted_before_post(monkeypatch):
    harness = _CheckoutHarness(monkeypatch)
    harness.elect_free()
    persisted_at_post = []

    def observe_create(**kwargs):
        attempt = next(iter(harness.attempts.values()))
        persisted_at_post.append(deepcopy(attempt["metadata"]["gm7_creation_request"]))
        return harness.create_session(**kwargs)

    monkeypatch.setattr(subscription_service.stripe.checkout.Session, "create", observe_create)
    await harness.create()
    assert len(persisted_at_post) == 1
    assert persisted_at_post[0]["version"] == 1
    assert persisted_at_post[0].get("stripe_request_api_version") == "2025-08-27.basil"


async def test_gm7_version_pin_confirmation_binding(monkeypatch):
    harness = _CheckoutHarness(monkeypatch)
    harness.elect_free()
    await harness.create()
    metadata = next(iter(harness.attempts.values()))["metadata"]
    confirmation = metadata["gm7_creation_confirmation"]
    assert confirmation.get("stripe_request_api_version") == "2025-08-27.basil"
    assert confirmation["stripe_request_api_version"] == metadata["gm7_creation_request"].get(
        "stripe_request_api_version"
    )
    assert confirmation["request_digest"] == semantics.evidence_digest(
        metadata["gm7_creation_request"]
    )


async def test_gm7_version_pin_historical_unbound_is_unknown():
    attempt, order = _verified_checkout_rows(user_id="subject_gm7")
    request = attempt["metadata"]["gm7_creation_request"]
    confirmation = attempt["metadata"]["gm7_creation_confirmation"]
    request.pop("stripe_request_api_version", None)
    confirmation.pop("stripe_request_api_version", None)
    confirmation["request_digest"] = semantics.evidence_digest(request)
    before = deepcopy((attempt, order))
    requested = semantics.ordinary_requested_terms(
        interval="month", price_id="price_gm7_month", provider_mode="test"
    )
    assert semantics.compare_checkout(
        requested=requested, attempt=attempt, order=order
    ).result == semantics.Compatibility.UNKNOWN
    assert (attempt, order) == before


@pytest.mark.parametrize("interval", [SubscriptionInterval.month, SubscriptionInterval.year])
@pytest.mark.parametrize("free", [True, False])
async def test_gm7_version_pin_preserves_existing_request_branches(monkeypatch, interval, free):
    harness = _CheckoutHarness(monkeypatch)
    if free:
        harness.elect_free()
    original = await harness.create(interval)
    sent = harness.provider_requests[0]
    evidence = next(iter(harness.attempts.values()))["metadata"]
    assert sent["stripe_version"] == "2025-08-27.basil"
    assert evidence["gm7_creation_request"]["stripe_request_api_version"] == sent["stripe_version"]
    assert evidence["gm7_creation_confirmation"]["stripe_request_api_version"] == sent["stripe_version"]
    assert sent["mode"] == "subscription"
    assert sent["ui_mode"] == "embedded"
    assert sent["payment_method_collection"] == "always"
    assert sent["line_items"] == [{"price": f"price_gm7_{interval.value}", "quantity": 1}]
    subscription_data = sent["subscription_data"]
    assert not {"trial_period_days", "trial_end", "trial_from_plan", "trial_settings"} & subscription_data.keys()
    assert evidence["gm7_creation_confirmation"]["defaults_resolved"] is True
    for key in ("gm7_creation_request", "gm7_creation_confirmation"):
        assert evidence[key]["terms"]["trial"]["kind"] == "none"
        assert evidence[key]["terms"]["payment_start"]["kind"] == "immediate"
    assert harness.orders[original.order_id]["status"] == "pending"
    assert original.session_id == harness.provider_responses[0]["id"]
    assert original.client_secret == harness.provider_responses[0]["client_secret"]
    assert len(harness.provider_requests) == 1


@pytest.mark.parametrize("provenance", ["provider_creation_response", "provider_creation_verification"])
@pytest.mark.parametrize("request_version,confirmation_version", [
    (None, "2025-08-27.basil"), ("2025-08-27.basil", None), (None, None),
    ("2025-09-30.clover", "2025-09-30.clover"),
    ("2025-08-27.preview", "2025-08-27.preview"),
    ("2025-08-27.basil", "2025-09-30.clover"),
    ("2025-09-30.clover", "2025-08-27.basil"),
    (1, 1), (True, True), ([], []), ({}, {}), ("", ""),
    ("2025-08-27.basil ", "2025-08-27.basil "),
    ("2025-08-27.basil", 1),
])
async def test_gm7_version_pin_rejects_unqualified_context(
    provenance, request_version, confirmation_version,
):
    attempt, order = _verified_checkout_rows(user_id="subject_gm7")
    request = attempt["metadata"]["gm7_creation_request"]
    confirmation = attempt["metadata"]["gm7_creation_confirmation"]
    for evidence, value in ((request, request_version), (confirmation, confirmation_version)):
        if value is None:
            evidence.pop("stripe_request_api_version", None)
        else:
            evidence["stripe_request_api_version"] = value
    confirmation["provenance"] = provenance
    # Keep every other admission condition valid: this must test the version
    # gate, not the existing digest/defaults rejection.
    confirmation["request_digest"] = semantics.evidence_digest(request)
    assert confirmation["defaults_resolved"] is True
    before = deepcopy((attempt, order))
    requested = semantics.ordinary_requested_terms(
        interval="month", price_id="price_gm7_month", provider_mode="test"
    )
    assert semantics.compare_checkout(
        requested=requested, attempt=attempt, order=order
    ).result == semantics.Compatibility.UNKNOWN
    assert (attempt, order) == before


async def test_gm7_version_pin_frozen_snapshot_survives_external_copy_changes(monkeypatch):
    harness = _CheckoutHarness(monkeypatch)
    harness.elect_free()
    copies = []

    async def attach(**kwargs):
        copies.append(kwargs["metadata"]["gm7_creation_request"])
        return await harness.attach_order(**kwargs)

    async def after_commit(**kwargs):
        copies[0]["stripe_request_api_version"] = "2025-09-30.clover"
        copies[0]["terms"]["trial"]["kind"] = "unknown"
        monkeypatch.setattr(semantics, "ORDINARY_CHECKOUT_STRIPE_REQUEST_API_VERSION", "2025-09-30.clover")

    monkeypatch.setattr(subscription_service.checkout_attempts_repo, "attach_order", attach)
    monkeypatch.setattr(subscription_service.acquisition_intent_service, "mark_checkout_started", after_commit)
    await harness.create()
    metadata = next(iter(harness.attempts.values()))["metadata"]
    assert harness.provider_requests[0]["stripe_version"] == "2025-08-27.basil"
    assert metadata["gm7_creation_request"]["stripe_request_api_version"] == "2025-08-27.basil"
    assert metadata["gm7_creation_confirmation"]["stripe_request_api_version"] == "2025-08-27.basil"
    assert metadata["gm7_creation_confirmation"]["request_digest"] == semantics.evidence_digest(
        metadata["gm7_creation_request"]
    )
    assert metadata["gm7_creation_confirmation"]["terms"]["trial"]["kind"] == "none"


@pytest.mark.parametrize("existing", ["order", "request", "confirmation", "idempotency"])
async def test_gm7_version_pin_never_rebinds_existing_operation(monkeypatch, existing):
    harness = _CheckoutHarness(monkeypatch)

    async def reserve(**kwargs):
        result = await harness.create_attempt(**kwargs)
        attempt = harness.attempts[result["id"]]
        if existing == "order":
            attempt["order_id"] = "old_order"
        elif existing == "idempotency":
            attempt["provider_idempotency_key_hash"] = "old_operation_hash"
        else:
            attempt["metadata"][f"gm7_creation_{existing}"] = {"historical": True}
        return result

    monkeypatch.setattr(subscription_service.checkout_attempts_repo, "create_attempt", reserve)
    with pytest.raises(subscription_service.SubscriptionError) as error:
        await harness.create()
    assert error.value.status_code == 409
    assert not harness.provider_requests
    assert "attach_order" not in harness.mutations


@pytest.mark.parametrize("persisted_copy", [False, True])
async def test_gm7_version_pin_rejects_attach_snapshot_mismatch(monkeypatch, persisted_copy):
    harness = _CheckoutHarness(monkeypatch)

    async def attach(**kwargs):
        result = await harness.attach_order(**kwargs)
        result["metadata"]["gm7_creation_request"]["stripe_request_api_version"] = "2025-09-30.clover"
        if persisted_copy:
            harness.attempts[result["id"]] = deepcopy(result)
        return result

    monkeypatch.setattr(subscription_service.checkout_attempts_repo, "attach_order", attach)
    with pytest.raises(subscription_service.SubscriptionError) as error:
        await harness.create()
    assert error.value.status_code == 409
    assert not harness.provider_requests
    assert "mark_open" not in harness.mutations


@pytest.mark.parametrize("change", ["version", "terms", "binding", "missing"])
async def test_gm7_version_pin_rejects_changed_request_after_provider(monkeypatch, change):
    harness = _CheckoutHarness(monkeypatch)

    def create(**kwargs):
        response = harness.create_session(**kwargs)
        metadata = next(iter(harness.attempts.values()))["metadata"]
        request = metadata["gm7_creation_request"]
        if change == "version":
            request["stripe_request_api_version"] = "2025-09-30.clover"
        elif change == "terms":
            request["terms"]["trial"]["duration_days"] = 90
        elif change == "binding":
            request["binding"]["idempotency_key_hash"] = "other_operation"
        else:
            del metadata["gm7_creation_request"]
        return response

    monkeypatch.setattr(subscription_service.stripe.checkout.Session, "create", create)
    with pytest.raises(subscription_service.SubscriptionError) as error:
        await harness.create()
    assert error.value.status_code == 409
    metadata = next(iter(harness.attempts.values()))["metadata"]
    assert metadata["gm7_reconciliation_required"] is True
    assert "gm7_creation_confirmation" not in metadata
    assert "mark_open" not in harness.mutations
    assert len(harness.provider_requests) == 1
    _assert_blocked(await harness.reuse("initial"), "initial")
    assert len(harness.provider_requests) == 1


@pytest.mark.parametrize("surface", ["initial", "conflict", "get"])
async def test_gm7_version_pin_local_reuse_preserves_evidence(monkeypatch, surface):
    harness = _CheckoutHarness(monkeypatch)
    harness.elect_free()
    original = await harness.create()
    harness.verify_created(original.order_id)
    before = deepcopy((harness.attempts, harness.orders, harness.provider_requests))
    await harness.reuse(surface)
    assert (harness.attempts, harness.orders, harness.provider_requests) == before


async def test_gm7_version_pin_unknown_result_stays_blocked_after_reentry(monkeypatch):
    harness = _CheckoutHarness(monkeypatch)
    harness.elect_free()
    calls = []

    def timeout(**kwargs):
        calls.append(deepcopy(kwargs))
        raise subscription_service.stripe.error.APIConnectionError("synthetic unknown result")

    monkeypatch.setattr(subscription_service.stripe.checkout.Session, "create", timeout)
    with pytest.raises(subscription_service.SubscriptionError):
        await harness.create()
    attempt = next(iter(harness.attempts.values()))
    assert attempt["state"] == "creation_unknown"
    assert "gm7_creation_confirmation" not in attempt["metadata"]
    before = deepcopy((harness.attempts, harness.orders))
    _assert_blocked(await harness.reuse("initial"), "initial")
    assert len(calls) == 1
    assert (harness.attempts, harness.orders) == before
    # Reconstruct the service fixture from durable rows, without any old
    # closure or in-memory operation context.
    restarted = _CheckoutHarness(monkeypatch)
    restarted.user = deepcopy(harness.user)
    restarted.membership = deepcopy(harness.membership)
    restarted.attempts, restarted.orders = deepcopy(before)
    _assert_blocked(await restarted.reuse("initial"), "initial")
    assert not restarted.provider_requests
    assert (restarted.attempts, restarted.orders) == before


async def test_gm7_version_pin_known_rejection_restart_has_new_identity(monkeypatch):
    harness = _CheckoutHarness(monkeypatch)
    harness.elect_free()
    rejected = []

    def reject(**kwargs):
        rejected.append(deepcopy(kwargs))
        raise subscription_service.stripe.error.InvalidRequestError("synthetic rejection", "mode")

    async def mark_failed(**kwargs):
        return await harness.transition_attempt(
            attempt_id=kwargs["attempt_id"], expected_states=kwargs["expected_states"],
            state="create_failed", metadata_patch=kwargs["metadata"],
            last_error_code=kwargs["error_code"],
        )

    monkeypatch.setattr(subscription_service.checkout_attempts_repo, "mark_attempt_create_failed", mark_failed)
    monkeypatch.setattr(subscription_service.stripe.checkout.Session, "create", reject)
    with pytest.raises(subscription_service.SubscriptionError):
        await harness.create()
    old = next(iter(harness.attempts.values()))
    assert old["state"] == "create_failed"
    old_before = deepcopy(old)
    monkeypatch.setattr(subscription_service.stripe.checkout.Session, "create", harness.create_session)
    await harness.create()
    assert len(harness.attempts) == 2
    assert harness.attempts[old["id"]] == old_before
    assert harness.provider_requests[0]["idempotency_key"] != rejected[0]["idempotency_key"]
    assert harness.provider_requests[0]["metadata"]["checkout_attempt_id"] != old["id"]
    assert harness.provider_requests[0]["stripe_version"] == rejected[0]["stripe_version"] == "2025-08-27.basil"


def _neutral_observation(harness, attempt, operation_id):
    return {
        "version": 1,
        "observation_id": "synthetic_observation_gm7",
        "operation_id": operation_id,
        "subject_id": harness.user["id"],
        "attempt_id": attempt["id"],
        "order_id": attempt["order_id"],
        "session_id": attempt["stripe_checkout_id"],
        "customer_id": attempt["stripe_customer_id"],
        "provider": "stripe",
        "provider_mode": "test",
        "observed_at": datetime.now(timezone.utc).isoformat(),
        "provenance": "provider_neutral_test_observation",
        "guarantee_reference": "synthetic_unadmitted_operation",
        "terminal_state": "expired",
        "unpaid_verified": True,
        "non_payable_verified": True,
        "payment_conflict": False,
    }


@pytest.mark.parametrize(
    ("scenario", "expected_reason"),
    [
        ("positive", "provider_operation_not_admitted"),
        ("unknown", "provider_observation_unknown"),
        ("wrong_customer", "provider_observation_identity_mismatch"),
        ("paid", "checkout_payment_requires_reconciliation"),
        ("changed_interval", "replacement_request_changed"),
    ],
)
async def test_gm7_neutral_observation_cannot_authorize_provider_creation(
    monkeypatch, scenario, expected_reason
):
    harness = _CheckoutHarness(monkeypatch)
    original = harness.seed_historical_trial()
    harness.elect_free()
    _assert_blocked(await harness.reuse("initial"), "initial")
    attempt = next(iter(harness.attempts.values()))
    operation_id = attempt["metadata"]["gm7_replacement"]["operation_id"]
    creation_before = deepcopy(attempt["metadata"]["gm7_creation_request"])
    observation = _neutral_observation(harness, attempt, operation_id)
    interval = SubscriptionInterval.month
    if scenario == "unknown":
        observation["non_payable_verified"] = False
    elif scenario == "wrong_customer":
        observation["customer_id"] = "cus_unrelated"
    elif scenario == "paid":
        harness.orders[original.order_id]["status"] = "paid"
        harness.membership = {
            "status": "active",
            "source": "purchase",
            "expires_at": None,
        }
    elif scenario == "changed_interval":
        interval = SubscriptionInterval.year
    result = (
        await subscription_service.record_ordinary_checkout_replacement_observation(
            harness.user,
            attempt_id=attempt["id"],
            operation_id=operation_id,
            observation=observation,
            interval=interval,
        )
    )
    assert result == {
        "action": "contact_support",
        "reason": expected_reason,
        "provider_creation_allowed": False,
    }
    assert attempt["metadata"]["gm7_creation_request"] == creation_before
    assert (
        len(harness.attempts)
        == len(harness.orders)
        == 1
    )
    assert harness.provider_requests == []
    assert attempt["state"] == "operator_review"
    assert attempt.get("superseded_by_attempt_id") is None
    _assert_blocked(await harness.reuse("initial"), "initial")
    assert len(harness.provider_requests) == 0


async def test_gm7_stale_operation_identity_cannot_attach_observation(monkeypatch):
    harness = _CheckoutHarness(monkeypatch)
    harness.seed_historical_trial()
    harness.elect_free()
    _assert_blocked(await harness.reuse("initial"), "initial")
    attempt = next(iter(harness.attempts.values()))
    observation = _neutral_observation(harness, attempt, "stale_operation")
    before = deepcopy(attempt)
    with pytest.raises(subscription_service.SubscriptionError) as refused:
        await subscription_service.record_ordinary_checkout_replacement_observation(
            harness.user,
            attempt_id=attempt["id"],
            operation_id="stale_operation",
            observation=observation,
            interval=SubscriptionInterval.month,
        )
    assert refused.value.status_code == 409
    assert attempt == before
    assert len(harness.provider_requests) == 0


@pytest.mark.parametrize("contradiction", ["duration", "immediate", "absolute"])
async def test_gm7_contradictory_trial_payment_timing_is_unknown(contradiction):
    attempt, order = _verified_checkout_rows(user_id="subject_gm7", trial_days=30)
    metadata = attempt["metadata"]
    request = metadata["gm7_creation_request"]
    terms = request["terms"]
    if contradiction == "duration":
        terms["payment_start"]["duration_days"] = 29
    elif contradiction == "immediate":
        terms["payment_start"] = {
            "kind": "immediate",
            "reference": "checkout_completion",
            "duration_days": 0,
            "at": None,
        }
    else:
        terms["trial"] = {
            "kind": "absolute",
            "reference": "absolute_boundary",
            "duration_days": 0,
            "ends_at": "2027-01-01T00:00:00+00:00",
        }
        terms["payment_start"] = {
            "kind": "deferred",
            "reference": "absolute_boundary",
            "duration_days": 0,
            "at": "2027-02-01T00:00:00+00:00",
        }
    metadata["gm7_creation_confirmation"]["terms"] = deepcopy(terms)
    metadata["gm7_creation_confirmation"]["request_digest"] = semantics.evidence_digest(
        request
    )
    requested = semantics.ordinary_requested_terms(
        interval="month",
        price_id="price_gm7_month",
        provider_mode="test",
    )
    result = semantics.compare_checkout(
        requested=requested, attempt=attempt, order=order
    )
    assert result.result == semantics.Compatibility.UNKNOWN


@pytest.mark.parametrize("conflict", ["customer", "mode", "session_metadata"])
async def test_gm7_conflicting_first_provider_response_never_launches(
    monkeypatch, conflict
):
    harness = _CheckoutHarness(monkeypatch)
    harness.elect_free()

    def conflicting_response(**kwargs):
        response = harness.create_session(**kwargs)
        if conflict == "customer":
            response["customer"] = "cus_other_subject"
        elif conflict == "mode":
            response["mode"] = "payment"
        else:
            response["metadata"]["order_id"] = str(uuid4())
        harness.provider_responses[-1] = deepcopy(response)
        return response

    monkeypatch.setattr(
        subscription_service.stripe.checkout.Session, "create", conflicting_response
    )
    with pytest.raises(subscription_service.SubscriptionError) as refused:
        await harness.create()
    assert refused.value.status_code == 409
    attempt = next(iter(harness.attempts.values()))
    assert attempt["state"] == "creation_unknown"
    assert attempt["last_error_code"] == "provider_creation_identity_mismatch"
    assert attempt["metadata"]["gm7_reconciliation_required"] is True
    assert attempt.get("stripe_checkout_id") is None
    assert "mark_open" not in harness.mutations
    assert "set_checkout_reference" not in harness.mutations
    _assert_blocked(await harness.reuse("initial"), "initial")
    assert (
        len(harness.provider_requests)
        == len(harness.orders)
        == len(harness.attempts)
        == 1
    )
    assert harness.membership["source"] == "free"


@pytest.mark.parametrize("surface", ["initial", "get"])
async def test_gm7_unverified_older_year_attempt_cannot_hide_behind_compatible_month(
    monkeypatch, surface
):
    harness = _CheckoutHarness(monkeypatch)
    harness.elect_free()
    current = await harness.create()
    harness.verify_created(current.order_id)
    active = next(iter(harness.attempts.values()))
    active["created_at"] = datetime.now(timezone.utc).isoformat()
    requested = semantics.ordinary_requested_terms(
        interval="month",
        price_id="price_gm7_month",
        provider_mode="test",
    )
    assert (
        semantics.compare_checkout(
            requested=requested,
            attempt=active,
            order=harness.orders[current.order_id],
        ).result
        == semantics.Compatibility.COMPATIBLE
    )
    older, older_order = _verified_checkout_rows(
        user_id=harness.user["id"],
        attempt_id="older_year_attempt",
        order_id="older_year_order",
        session_id="cs_older_year",
        price_id="price_gm7_year",
        interval="year",
    )
    older.update(state="expired", created_at="2026-01-01T00:00:00+00:00")
    harness.attempts[older["id"]] = older
    harness.orders[older_order["id"]] = older_order

    result = await harness.reuse(surface)

    _assert_blocked(result, surface)
    if surface == "get":
        assert result.reason == "checkout_terminal_state_unverified"
    assert active["state"] == "open"
    assert len(harness.provider_requests) == 1


async def test_gm7_version_pin_sdk_retry_preserves_frozen_headers_and_body(monkeypatch):
    from stripe import HTTPClient

    stripe = subscription_service.stripe
    sdk_create = stripe.checkout.Session.create
    harness = _CheckoutHarness(monkeypatch)
    harness.elect_free()
    sent = {}
    expected_response = {}

    class LocalRetryClient(HTTPClient):
        name = "gm7_no_network"

        def __init__(self):
            super().__init__()
            self.calls = []

        def _max_network_retries(self):
            return 1

        def _sleep_time_seconds(self, num_retries, response=None):
            return 0

        def request(self, method, url, headers, post_data=None):
            assert method == "post"
            assert url.endswith("/v1/checkout/sessions")
            self.calls.append((dict(headers), post_data))
            attempt = next(iter(harness.attempts.values()))
            request = attempt["metadata"]["gm7_creation_request"]
            assert request["stripe_request_api_version"] == headers["Stripe-Version"]
            if len(self.calls) == 1:
                raise stripe.error.APIConnectionError(
                    "synthetic timeout", should_retry=True
                )
            assert len(self.calls) == 2
            response = harness.create_session(**sent)
            expected_response.update(deepcopy(response))
            return json.dumps(response).encode(), 200, {}

    client = LocalRetryClient()
    monkeypatch.setattr(stripe, "StripeClient", lambda key, **kw: stripe_sdk.StripeClient(
        key, http_client=client, **{**kw, 'max_network_retries': 1}))
    monkeypatch.setattr(stripe_sdk, "api_version", "2020-08-27")

    def through_sdk(*, api_key, **kwargs):
        assert not sent, "The application must not create a second operation"
        # The account guard pins the verified test key on every
        # SDK call; the local transport above never lets it reach a network.
        assert api_key == "sk_test_gm7_fake"
        sent.update(deepcopy(kwargs))
        result = sdk_create(api_key=api_key, **kwargs)
        assert result == expected_response, (json.dumps(result.get('line_items')),json.dumps(expected_response.get('line_items')))
        return result

    monkeypatch.setattr(stripe.checkout.Session, "create", through_sdk)
    await harness.create()

    assert len(client.calls) == 2
    first_headers, first_body = client.calls[0]
    second_headers, second_body = client.calls[1]
    assert first_headers["Stripe-Version"] == "2025-08-27.basil"
    assert second_headers["Stripe-Version"] == first_headers["Stripe-Version"]
    assert first_headers["Idempotency-Key"] == sent["idempotency_key"]
    assert second_headers["Idempotency-Key"] == first_headers["Idempotency-Key"]
    assert second_body == first_body
    assert "stripe_version=" not in first_body
    assert "idempotency_key=" not in first_body
    assert stripe_sdk.api_version == "2020-08-27"
    metadata = next(iter(harness.attempts.values()))["metadata"]
    assert metadata["gm7_creation_confirmation"]["stripe_request_api_version"] == (
        metadata["gm7_creation_request"]["stripe_request_api_version"]
    )
    assert metadata["gm7_creation_confirmation"]["defaults_resolved"] is True


async def test_gm7_version_pin_does_not_pin_customer_creation_inside_ordinary(monkeypatch):
    customer_operation = subscription_service._get_or_create_customer
    harness = _CheckoutHarness(monkeypatch)
    harness.elect_free()
    stripe = subscription_service.stripe
    monkeypatch.setattr(stripe_sdk, "api_version", "2020-08-27")
    monkeypatch.setattr(subscription_service, "_get_or_create_customer", customer_operation)
    monkeypatch.setattr(
        subscription_service.stripe_customers_repo,
        "get_customer_id_for_user",
        AsyncMock(return_value=None),
    )
    upsert = AsyncMock()
    monkeypatch.setattr(subscription_service.stripe_customers_repo, "upsert_customer", upsert)
    customer_create = Mock(return_value={"id": "cus_gm7"})
    monkeypatch.setattr(stripe.Customer, "create", customer_create)

    await harness.create()

    customer_create.assert_called_once_with(
        api_key="sk_test_gm7_fake",
        email=harness.user["email"], name=None, metadata={"user_id": harness.user["id"]}
    )
    upsert.assert_awaited_once_with(harness.user["id"], "cus_gm7")
    assert harness.provider_requests[0]["stripe_version"] == "2025-08-27.basil"
    assert stripe_sdk.api_version == "2020-08-27"


async def test_gm7_version_pin_does_not_pin_reactivation_checkout(monkeypatch):
    harness = _CheckoutHarness(monkeypatch)
    stripe = subscription_service.stripe
    monkeypatch.setattr(stripe_sdk, "api_version", "2020-08-27")
    access_end = datetime.now(timezone.utc) + timedelta(days=12)
    monkeypatch.setattr(subscription_service,'_gm7_read_ended_settled_subscription',AsyncMock(return_value='sub_gm7_previous'))
    monkeypatch.setattr(
        subscription_service,
        "_resolve_reactivation_eligible_membership",
        AsyncMock(return_value={
            "expires_at": access_end,
            "provider_customer_id": "cus_gm7",
            "provider_subscription_id": "sub_gm7_previous",
        }),
    )
    monkeypatch.setattr(
        subscription_service.orders_repo,
        "get_or_create_pending_membership_reactivation_order",
        AsyncMock(return_value={"id": str(uuid4()), "metadata": {}}),
    )
    monkeypatch.setattr(subscription_service.orders_repo, "set_order_checkout_reference", AsyncMock())
    ordinary_create = AsyncMock(side_effect=AssertionError("Unexpected ordinary checkout"))
    monkeypatch.setattr(subscription_service, "create_subscription_checkout", ordinary_create)

    await subscription_service.create_membership_reactivation_checkout(harness.user)

    ordinary_create.assert_not_awaited()
    assert len(harness.provider_requests) == 1
    params = harness.provider_requests[0]
    assert "stripe_version" not in params
    assert params["metadata"]["membership_flow"] == "reactivation"
    assert params["subscription_data"]["trial_end"] == int(
        (access_end + timedelta(days=30)).timestamp()
    )
    assert "trial_period_days" not in params["subscription_data"]
    assert stripe_sdk.api_version == "2020-08-27"


async def test_gm7_version_pin_does_not_pin_bundle_checkout(monkeypatch):
    from app.services import course_bundles_service as service

    harness = _CheckoutHarness(monkeypatch)
    monkeypatch.setattr(stripe_sdk, "api_version", "2020-08-27")
    bundle_id, teacher_id = str(uuid4()), str(uuid4())
    bundle = {
        "title": "GM7 paket",
        "teacher_id": teacher_id, "price_amount_cents": 19900,
        "stripe_product_id": "prod_gm7_bundle",
        "active_stripe_price_id": "price_gm7_bundle", "sellable": True,
    }
    courses = [
        {"course_id": str(uuid4()), "position": position, "teacher_id": teacher_id,
         "content_ready": True, "visibility": "public", "sellable": True}
        for position in (1, 2)
    ]
    # The account guard verifies the context by enum identity and
    # key prefix; the harness above had replaced the shared resolver with a
    # SimpleNamespace, so the guard refused this checkout. A real test-mode
    # context lets it run.
    monkeypatch.setattr(
        service,
        "_require_stripe",
        lambda: service.stripe_mode.StripeContext(
            secret_key="sk_test_gm7_fake",
            secret_source="unit_test",
            mode=service.stripe_mode.StripeMode.test,
        ),
    )
    monkeypatch.setattr(service, "_ensure_customer_id", AsyncMock(return_value="cus_gm7"))
    monkeypatch.setattr(service.bundle_repo, "get_bundle_mapping_subject", AsyncMock(return_value=bundle))
    monkeypatch.setattr(service.bundle_repo, "list_bundle_checkout_courses", AsyncMock(return_value=courses))
    monkeypatch.setattr(
        service.repositories, "get_or_create_pending_bundle_checkout_order",
        AsyncMock(return_value={"id": str(uuid4()), "metadata": {}}),
    )
    monkeypatch.setattr(service.repositories, "set_order_checkout_reference", AsyncMock())
    monkeypatch.setattr(service.repositories, "list_paid_bundle_orders", AsyncMock(return_value=[]))
    monkeypatch.setattr(service.courses_repo, "list_course_entry_enrollments", AsyncMock(return_value={}))
    monkeypatch.setattr(
        service.courses_repo, "list_course_enrollments_for_courses", AsyncMock(return_value={})
    )
    create = Mock(return_value={"id": "cs_gm7_bundle", "url": "https://checkout.test/bundle"})
    monkeypatch.setattr(service.stripe.checkout.Session, "create", create)
    ordinary_create = AsyncMock(side_effect=AssertionError("Unexpected ordinary checkout"))
    monkeypatch.setattr(subscription_service, "create_subscription_checkout", ordinary_create)

    await service.create_checkout_session(harness.user, bundle_id)

    ordinary_create.assert_not_awaited()
    create.assert_called_once()
    params = create.call_args.kwargs
    assert "stripe_version" not in params
    assert params["mode"] == "payment"
    assert params["line_items"] == [{"price": "price_gm7_bundle", "quantity": 1}]
    assert "subscription_data" not in params
    assert stripe_sdk.api_version == "2020-08-27"


async def test_gm7_version_pin_does_not_pin_special_offer_checkout(monkeypatch):
    from . import test_special_offer_checkout_session_creation as fixtures

    service = fixtures.service
    _CheckoutHarness(monkeypatch)
    fixtures._install_authority(monkeypatch)
    fixtures._install_stripe_context(monkeypatch)
    monkeypatch.setattr(stripe_sdk, "api_version", "2020-08-27")
    monkeypatch.setattr(service.stripe_customers_service, "ensure_customer_id", AsyncMock(return_value="cus_special"))
    monkeypatch.setattr(
        service.repositories, "get_or_create_pending_special_offer_checkout_order",
        AsyncMock(return_value={"id": fixtures.ORDER_ID, "metadata": {}}),
    )
    monkeypatch.setattr(service.repositories, "set_order_checkout_reference", AsyncMock())
    create = Mock(return_value={"id": "cs_special", "url": "https://checkout.test/special"})
    monkeypatch.setattr(service.stripe.checkout.Session, "create", create)
    ordinary_create = AsyncMock(side_effect=AssertionError("Unexpected ordinary checkout"))
    monkeypatch.setattr(subscription_service, "create_subscription_checkout", ordinary_create)

    await service.create_checkout_session(
        object(), special_offer_id=fixtures.OFFER_ID,
        user={"id": fixtures.BUYER_ID, "email": "buyer@example.test"},
    )

    ordinary_create.assert_not_awaited()
    create.assert_called_once()
    params = create.call_args.kwargs
    assert "stripe_version" not in params
    assert params["mode"] == "payment"
    assert "subscription_data" not in params
    assert stripe_sdk.api_version == "2020-08-27"


async def test_gm7_version_pin_does_not_pin_special_offer_acquisition(monkeypatch):
    from . import test_special_offer_acquisition_checkout as fixtures

    service = fixtures.service
    _CheckoutHarness(monkeypatch)
    captured = {}
    fixtures._install_common(monkeypatch, captured)
    monkeypatch.setattr(stripe_sdk, "api_version", "2020-08-27")
    intent_id = str(uuid4())
    prepared = service.acquisition_intent_service.PreparedAcquisitionIntent(
        row={"id": intent_id}, metadata={"acquisition_intent_id": intent_id},
        bound_to_user=True,
    )
    monkeypatch.setattr(
        service.acquisition_intent_service, "prepare_special_offer_acquisition_checkout",
        AsyncMock(return_value=prepared),
    )
    ordinary_create = AsyncMock(side_effect=AssertionError("Unexpected ordinary checkout"))
    monkeypatch.setattr(subscription_service, "create_subscription_checkout", ordinary_create)

    await service.create_checkout_session(
        object(), special_offer_id=fixtures.OFFER_ID,
        user={"id": fixtures.BUYER_ID, "email": "buyer@example.test"},
        acquisition_intent_id=intent_id, acquisition_intent_token="synthetic-token",
    )

    ordinary_create.assert_not_awaited()
    params = captured["session_kwargs"]
    assert params["stripe_version"] == "2023-08-16"
    assert params["mode"] == "payment"
    assert "subscription_data" not in params
    assert params["metadata"]["membership_flow"] == "special_offer_acquisition"
    assert stripe_sdk.api_version == "2020-08-27"


async def test_gm7_version_pin_does_not_pin_subscription_billing_deferral(monkeypatch):
    harness = _CheckoutHarness(monkeypatch)
    stripe = subscription_service.stripe
    monkeypatch.setattr(stripe_sdk, "api_version", "2020-08-27")
    modify = Mock(return_value={"id": "sub_gm7"})
    monkeypatch.setattr(stripe.Subscription, "modify", modify)
    until = datetime.now(timezone.utc) + timedelta(days=40)

    result = await subscription_service.defer_membership_billing_until(
        harness.user["id"], until,
        membership_before_grant={"provider_subscription_id": "sub_gm7"},
    )

    assert result == "sub_gm7"
    modify.assert_called_once_with(
        "sub_gm7", api_key="sk_test_gm7_fake",
        trial_end=int(until.timestamp()), proration_behavior="none",
    )
    assert stripe_sdk.api_version == "2020-08-27"
    assert not harness.provider_requests


async def test_gm7_version_pin_does_not_pin_membership_refund(monkeypatch):
    harness = _CheckoutHarness(monkeypatch)
    stripe = subscription_service.stripe
    monkeypatch.setattr(stripe_sdk, "api_version", "2020-08-27")
    order = {"id": str(uuid4()), "stripe_subscription_id": "sub_gm7"}
    monkeypatch.setattr(
        subscription_service, "_resolve_membership_purchase_order_for_resolution",
        AsyncMock(return_value=order),
    )
    monkeypatch.setattr(
        subscription_service, "_resolve_membership_refund_payment_intent",
        AsyncMock(return_value="pi_gm7"),
    )
    monkeypatch.setattr(subscription_service, "_write_payment_membership_state", AsyncMock(return_value=({}, None)))
    monkeypatch.setattr(subscription_service, "sync_onboarding_state", AsyncMock())
    cancel, refund = Mock(return_value={}), Mock(return_value={})
    monkeypatch.setattr(stripe.Subscription, "cancel", cancel)
    monkeypatch.setattr(stripe.Refund, "create", refund)

    result = await subscription_service.apply_membership_remedy(harness.user)

    assert result["ok"] is True
    cancel.assert_called_once_with("sub_gm7", api_key="sk_test_gm7_fake")
    refund.assert_called_once_with(api_key="sk_test_gm7_fake", payment_intent="pi_gm7", metadata={
        "resolution_kind": "remedy", "order_id": order["id"],
        "checkout_type": "membership", "user_id": harness.user["id"],
    })
    assert stripe_sdk.api_version == "2020-08-27"
    assert not harness.provider_requests


@pytest.mark.parametrize("bound", [False, True])
@pytest.mark.parametrize("webhook_version", ["2025-08-27.basil", "2025-09-30.clover"])
async def test_gm7_version_pin_webhook_version_cannot_supply_request_provenance(bound, webhook_version):
    attempt, order = _verified_checkout_rows(user_id="subject_gm7")
    metadata = attempt["metadata"]
    request, confirmation = metadata["gm7_creation_request"], metadata["gm7_creation_confirmation"]
    if not bound:
        request.pop("stripe_request_api_version")
        confirmation.pop("stripe_request_api_version")
    request["api_version"] = confirmation["api_version"] = webhook_version
    confirmation["request_digest"] = semantics.evidence_digest(request)
    metadata["gm7_financial_events"] = {"version": 1, "items": [{
        "version": 1, "provider": "stripe", "event_id": "evt_gm7_version",
        "event_type": "checkout.session.completed", "api_version": webhook_version,
        "attempt_id": attempt["id"], "order_id": order["id"],
    }]}
    before = deepcopy((attempt, order))
    requested = semantics.ordinary_requested_terms(
        interval="month", price_id="price_gm7_month", provider_mode="test"
    )

    result = semantics.compare_checkout(requested=requested, attempt=attempt, order=order)

    expected = semantics.Compatibility.COMPATIBLE if bound else semantics.Compatibility.UNKNOWN
    assert result.result == expected
    assert (attempt, order) == before


async def test_gm7_version_pin_preserves_confirmation_inserted_during_provider_call(monkeypatch):
    harness = _CheckoutHarness(monkeypatch)
    historical = {"version": 1, "provenance": "historical-unbound-confirmation"}

    def create(**kwargs):
        response = harness.create_session(**kwargs)
        metadata = next(iter(harness.attempts.values()))["metadata"]
        metadata["gm7_creation_confirmation"] = deepcopy(historical)
        return response

    monkeypatch.setattr(subscription_service.stripe.checkout.Session, "create", create)
    with pytest.raises(subscription_service.SubscriptionError) as error:
        await harness.create()
    assert error.value.status_code == 409
    metadata = next(iter(harness.attempts.values()))["metadata"]
    assert metadata["gm7_creation_confirmation"] == historical
    assert metadata["gm7_reconciliation_required"] is True
    assert "mark_open" not in harness.mutations
    assert len(harness.provider_requests) == 1


# Append only to the existing GM7 test module after Step 5 is implemented.
# These tests keep repository operations and PostgreSQL locks real.


async def _gm7_real_advisory_waiter(user_id):
    import asyncio
    import hashlib

    raw_key = int.from_bytes(
        hashlib.blake2b(
            user_id.encode("utf-8"), digest_size=8, person=b"aveli-memgrant"
        ).digest(),
        byteorder="big",
        signed=False,
    )
    async with asyncio.timeout(10):
        async with db.pool.connection() as conn:
            while True:
                cursor = await conn.execute(
                    "SELECT pid FROM pg_locks WHERE locktype='advisory' "
                    "AND NOT granted AND classid::bigint=%s "
                    "AND objid::bigint=%s AND objsubid=1 ORDER BY pid LIMIT 1",
                    (raw_key >> 32, raw_key & 0xFFFFFFFF),
                )
                row = await cursor.fetchone()
                if row:
                    return row[0]
                await asyncio.sleep(0.01)


async def _gm7_real_assert_subject_lock_released(user_id):
    import hashlib
    from app.repositories import membership_support

    expected_key = int.from_bytes(
        hashlib.blake2b(
            user_id.encode("utf-8"), digest_size=8, person=b"aveli-memgrant"
        ).digest(),
        byteorder="big",
        signed=True,
    )
    assert membership_support.membership_subject_lock_key(user_id) == expected_key
    async with db.pool.connection() as conn:
        async with conn.transaction(force_rollback=True):
            cursor = await conn.execute(
                "SELECT pg_try_advisory_xact_lock(%s::bigint)", (expected_key,)
            )
            assert await cursor.fetchone() == (True,)


@pytest.mark.parametrize("first", ["checkout", "election"])
async def test_gm7_real_final_admission_and_tier_writer_lock_both_orders(
    monkeypatch, first
):
    import asyncio
    import threading
    from app.repositories import memberships, membership_tier_elections
    from app.services import membership_tier_election_service

    _gm7_fake_configuration(monkeypatch)
    async with db.pool.connection() as conn:
        user = await _gm7_repository_subject(conn)
        await memberships.upsert_membership_record(
            user["id"], status="active", source="free", expires_at=None, conn=conn
        )
        await membership_tier_elections.record_election(user["id"], "free", conn=conn)
        await conn.execute(
            "INSERT INTO app.stripe_customers (user_id,customer_id) VALUES (%s,%s)",
            (user["id"], f"cus_{user['id']}"),
        )
        await conn.commit()
    monkeypatch.setattr(
        subscription_service.stripe_mode,
        "ensure_price_accessible",
        AsyncMock(return_value=_gm7_complete_price()),
    )
    monkeypatch.setattr(
        subscription_service,
        "_get_or_create_customer",
        AsyncMock(return_value=f"cus_{user['id']}"),
    )
    provider_entered, holder_entered, holder_release = (
        asyncio.Event(), asyncio.Event(), asyncio.Event()
    )
    provider_release = threading.Event()
    loop = asyncio.get_running_loop()
    provider_calls, observed_elections = [], []
    checkout_task = election_task = None
    paused = False
    original_membership = memberships.get_membership
    original_election = membership_tier_elections.read_election

    async def membership_read(subject_id, *, conn=None):
        nonlocal paused
        row = await original_membership(subject_id, conn=conn)
        owner = checkout_task if first == "checkout" else election_task
        if (
            subject_id == user["id"]
            and conn is not None
            and asyncio.current_task() is owner
            and (first == "election" or provider_release.is_set())
            and not paused
        ):
            paused = True
            holder_entered.set()
            await holder_release.wait()
        return row

    async def election_read(subject_id, *, conn=None):
        value = await original_election(subject_id, conn=conn)
        if asyncio.current_task() is checkout_task and provider_release.is_set():
            assert conn is not None
            observed_elections.append(value)
        return value

    def provider(**params):
        provider_calls.append(deepcopy(params))
        loop.call_soon_threadsafe(provider_entered.set)
        assert provider_release.wait(10)
        return _gm7_complete_session(params)

    monkeypatch.setattr(memberships, "get_membership", membership_read)
    monkeypatch.setattr(membership_tier_elections, "read_election", election_read)
    monkeypatch.setattr(subscription_service.stripe.checkout.Session, "create", provider)
    checkout_task = asyncio.create_task(
        subscription_service.create_subscription_checkout(user, SubscriptionInterval.month)
    )
    try:
        await asyncio.wait_for(provider_entered.wait(), 10)
        if first == "checkout":
            provider_release.set()
            await asyncio.wait_for(holder_entered.wait(), 10)
            election_task = asyncio.create_task(
                membership_tier_election_service.elect_tier(user["id"], "paid")
            )
        else:
            election_task = asyncio.create_task(
                membership_tier_election_service.elect_tier(user["id"], "paid")
            )
            await asyncio.wait_for(holder_entered.wait(), 10)
            provider_release.set()
        await _gm7_real_advisory_waiter(user["id"])
        assert not checkout_task.done() and not election_task.done()
        holder_release.set()
        result = await asyncio.wait_for(checkout_task, 10)
        await asyncio.wait_for(election_task, 10)
    finally:
        provider_release.set()
        holder_release.set()
        tasks = [task for task in (checkout_task, election_task) if task is not None]
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    assert result.session_id.startswith("cs_")
    assert len(provider_calls) == 1
    assert observed_elections and observed_elections[-1] == (
        "free" if first == "checkout" else "paid"
    )
    assert await original_election(user["id"]) == "paid"
    assert (await original_membership(user["id"]))["source"] == "free"
    await _gm7_real_assert_subject_lock_released(user["id"])


async def test_gm7_real_tier_snapshot_begins_after_coordination_wait(monkeypatch):
    import asyncio
    from app.repositories import memberships, membership_support, membership_tier_elections
    from app.services import membership_tier_election_service

    async with db.pool.connection() as conn:
        user = await _gm7_repository_subject(conn)
        await conn.commit()
    observed = []
    writer = None
    original_read = memberships.get_membership

    async def read_membership(subject_id, *, conn=None):
        row = await original_read(subject_id, conn=conn)
        if asyncio.current_task() is writer:
            cursor = await conn.execute("SHOW transaction_isolation")
            observed.append((row, await cursor.fetchone()))
        return row

    monkeypatch.setattr(memberships, "get_membership", read_membership)
    try:
        async with membership_support.membership_grant_transaction(user["id"]) as holder:
            writer = asyncio.create_task(
                membership_tier_election_service.elect_tier(user["id"], "free")
            )
            await _gm7_real_advisory_waiter(user["id"])
            assert observed == []
            await memberships.upsert_membership_record(
                user["id"], status="active", source="purchase",
                expires_at=datetime.now(timezone.utc) + timedelta(days=20), conn=holder,
            )
        await asyncio.wait_for(writer, 10)
    finally:
        if writer is not None and not writer.done():
            writer.cancel()
            await asyncio.gather(writer, return_exceptions=True)
    assert len(observed) == 1
    assert observed[0][0]["source"] == "purchase"
    assert observed[0][1] == ("serializable",)
    assert await membership_tier_elections.read_election(user["id"]) is None
    await _gm7_real_assert_subject_lock_released(user["id"])


async def test_gm7_real_tier_serialization_retry_rechecks_paid_guard(monkeypatch):
    import asyncio
    from app.repositories import memberships, membership_tier_elections
    from app.services import membership_tier_election_service

    async with db.pool.connection() as conn:
        user = await _gm7_repository_subject(conn)
        await conn.commit()
    read_empty, competing_commit = asyncio.Event(), asyncio.Event()
    original_read = memberships.get_membership
    original_write = memberships.upsert_membership_record
    writer = None
    first_read = True
    failures, observed = [], []

    async def read_membership(subject_id, *, conn=None):
        nonlocal first_read
        row = await original_read(subject_id, conn=conn)
        if asyncio.current_task() is writer:
            observed.append(None if row is None else row["source"])
            if first_read:
                first_read = False
                assert row is None
                read_empty.set()
                await competing_commit.wait()
        return row

    async def write_membership(*args, **kwargs):
        try:
            return await original_write(*args, **kwargs)
        except errors.SerializationFailure as exc:
            failures.append(exc.sqlstate)
            raise

    monkeypatch.setattr(memberships, "get_membership", read_membership)
    monkeypatch.setattr(memberships, "upsert_membership_record", write_membership)
    writer = asyncio.create_task(
        membership_tier_election_service.elect_tier(user["id"], "free")
    )
    try:
        await asyncio.wait_for(read_empty.wait(), 10)
        # This models a pre-existing writer outside the advisory protocol.
        # PostgreSQL, rather than an injected exception, must reject the stale insert.
        async with db.pool.connection() as contender:
            await original_write(
                user["id"], status="active", source="purchase",
                expires_at=datetime.now(timezone.utc) + timedelta(days=20), conn=contender,
            )
            await contender.commit()
        competing_commit.set()
        await asyncio.wait_for(writer, 10)
    finally:
        competing_commit.set()
        if not writer.done():
            writer.cancel()
            await asyncio.gather(writer, return_exceptions=True)
    assert failures == ["40001"]
    assert observed[0] is None and observed[-1] == "purchase"
    assert (await original_read(user["id"]))["source"] == "purchase"
    assert await membership_tier_elections.read_election(user["id"]) is None
    await _gm7_real_assert_subject_lock_released(user["id"])


@pytest.mark.parametrize("exit_kind", ["success", "error", "cancel"])
async def test_gm7_real_subject_session_cleanup_releases_pool_lock(exit_kind):
    import asyncio
    from app.repositories import membership_support, membership_tier_elections

    async with db.pool.connection() as conn:
        user = await _gm7_repository_subject(conn)
        await conn.commit()
    entered, release = asyncio.Event(), asyncio.Event()

    async def owner():
        async with membership_support.membership_subject_session(user["id"]) as conn:
            async with conn.transaction():
                await conn.execute("SET TRANSACTION ISOLATION LEVEL SERIALIZABLE")
                await membership_support.lock_membership_subject(user["id"], conn=conn)
                await membership_tier_elections.record_election(user["id"], "paid", conn=conn)
                entered.set()
                await release.wait()
                if exit_kind == "error":
                    raise ValueError("synthetic transaction interruption")

    task = asyncio.create_task(owner())
    try:
        await asyncio.wait_for(entered.wait(), 10)
        if exit_kind == "cancel":
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        elif exit_kind == "error":
            release.set()
            with pytest.raises(ValueError, match="synthetic transaction interruption"):
                await task
        else:
            release.set()
            await asyncio.wait_for(task, 10)
    finally:
        release.set()
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    assert await membership_tier_elections.read_election(user["id"]) == (
        "paid" if exit_kind == "success" else None
    )
    await _gm7_real_assert_subject_lock_released(user["id"])


async def test_gm7_real_cancel_during_subject_session_acquisition_leaks_no_lock():
    import asyncio
    from app.repositories import membership_support

    async with db.pool.connection() as conn:
        user = await _gm7_repository_subject(conn)
        await conn.commit()
    entered = False

    async def waiter():
        nonlocal entered
        async with membership_support.membership_subject_session(user["id"]):
            entered = True

    task = None
    try:
        async with membership_support.membership_grant_transaction(user["id"]):
            task = asyncio.create_task(waiter())
            await _gm7_real_advisory_waiter(user["id"])
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert not entered
    finally:
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    await _gm7_real_assert_subject_lock_released(user["id"])
