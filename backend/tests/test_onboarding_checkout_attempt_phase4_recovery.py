from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

from app.schemas.billing import OnboardingCheckoutRecoveryAction
from app.services import subscription_service
from backend.tests.test_gm7_checkout_commercial_semantics import (
    _CheckoutHarness,
    _verified_checkout_rows,
)


pytestmark = pytest.mark.anyio("asyncio")
SUBJECT = "40000000-0000-0000-0000-000000000004"


def _attempt(state: str, **overrides: Any) -> dict[str, Any]:
    payload, _ = _verified_checkout_rows(
        user_id=SUBJECT, email="member@example.com", attempt_id=f"attempt_{state}",
        order_id="order_phase4", session_id="cs_phase4",
    )
    payload["state"] = state
    if state == "superseded":
        payload["superseded_by_attempt_id"] = "missing_successor"
    payload.update(overrides)
    return payload


def _order(status: str = "pending", **overrides: Any) -> dict[str, Any]:
    _, payload = _verified_checkout_rows(
        user_id=SUBJECT, email="member@example.com", attempt_id="attempt_open",
        order_id="order_phase4", session_id="cs_phase4",
    )
    payload["status"] = status
    payload.update(overrides)
    return payload


def _install_recovery(monkeypatch, *, attempt=None, order=None, membership=None):
    harness = _CheckoutHarness(monkeypatch)
    harness.user = {"id": SUBJECT, "email": "Member@Example.com"}
    harness.membership = membership
    if attempt is not None:
        harness.attempts[attempt["id"]] = attempt
    if order is not None:
        harness.orders[order["id"]] = order
    return harness


async def test_onboarding_checkout_state_endpoint_requires_auth(async_client) -> None:
    response = await async_client.get("/api/billing/onboarding-checkout-state")
    assert response.status_code == 401


async def test_open_attempt_returns_backend_owned_resume_launch(monkeypatch) -> None:
    harness = _install_recovery(monkeypatch, attempt=_attempt("open"), order=_order())
    response = await harness.reuse("get")
    assert response.action == OnboardingCheckoutRecoveryAction.resume_checkout
    assert response.launch is not None
    assert response.launch.client_secret == "cs_phase4_secret"
    assert response.launch.session_id == "cs_phase4"
    assert response.launch.order_id == "order_phase4"
    assert harness.mutations == []
    assert harness.provider_requests == []


@pytest.mark.parametrize("state", ["expired", "canceled", "superseded", "create_failed"])
async def test_closed_unpaid_attempt_without_terminal_evidence_cannot_restart(monkeypatch, state) -> None:
    harness = _install_recovery(monkeypatch, attempt=_attempt(state), order=_order())
    response = await harness.reuse("get")
    assert response.action == OnboardingCheckoutRecoveryAction.contact_support
    assert response.launch is None
    assert harness.mutations == []


async def test_verified_expired_unpaid_attempt_preserves_safe_restart(monkeypatch) -> None:
    attempt = _attempt("expired")
    attempt["metadata"].update({
        "backfill_phase": "phase5d",
        "provider_verification": {
            "status": "verified", "lifecycle": "expired_unpaid", "provider_status": "expired",
            "payment_status": "unpaid", "subscription_id": None, "session_id": "cs_phase4",
            "customer_id": "cus_gm7", "expires_at": "2026-01-01T00:00:00+00:00",
        },
    })
    harness = _install_recovery(monkeypatch, attempt=attempt, order=_order())
    response = await harness.reuse("get")
    assert response.action == OnboardingCheckoutRecoveryAction.restart_checkout
    assert response.reason == "expired"
    assert response.launch is None
    assert harness.mutations == []


@pytest.mark.parametrize("state", ["creating", "settlement_pending"])
async def test_in_progress_attempt_returns_wait_for_settlement(monkeypatch, state) -> None:
    harness = _install_recovery(monkeypatch, attempt=_attempt(state), order=_order())
    response = await harness.reuse("get")
    assert response.action == OnboardingCheckoutRecoveryAction.wait_for_settlement
    assert response.retry_after_ms == subscription_service.CHECKOUT_RESOLUTION_RETRY_AFTER_MS
    assert response.entry_state_refresh_required is True
    assert response.launch is None


@pytest.mark.parametrize("state", ["creation_unknown", "operator_review"])
async def test_ambiguous_attempt_returns_contact_support(monkeypatch, state) -> None:
    harness = _install_recovery(monkeypatch, attempt=_attempt(state), order=_order())
    response = await harness.reuse("get")
    assert response.action == OnboardingCheckoutRecoveryAction.contact_support
    assert response.reason == state
    assert response.launch is None


async def test_projection_fails_closed_on_owner_mismatch(monkeypatch) -> None:
    harness = _install_recovery(monkeypatch, attempt=_attempt("open"), order=_order(user_id="other_user"))
    response = await harness.reuse("get")
    assert response.action == OnboardingCheckoutRecoveryAction.contact_support
    assert response.reason == "attempt_order_user_mismatch"
    assert response.launch is None


async def test_active_membership_returns_none_without_launching_checkout(monkeypatch) -> None:
    harness = _install_recovery(monkeypatch, membership={
        "status": "active", "expires_at": datetime.now(timezone.utc) + timedelta(days=30),
    })

    async def fail_attempt_query(*args, **kwargs):
        raise AssertionError("active membership must not inspect checkout launch state")

    monkeypatch.setattr(
        subscription_service.checkout_attempts_repo, "get_ordinary_purchase_snapshot", fail_attempt_query
    )
    response = await harness.reuse("get")
    assert response.action == OnboardingCheckoutRecoveryAction.none
    assert response.reason == "active_membership"
    assert response.entry_state_refresh_required is True
    assert response.launch is None




def _stripe_expiry_evidence(**overrides: Any) -> dict[str, Any]:
    """What the expiry paths write from Stripe's own expired session (Phase 5D form)."""
    evidence = {
        "status": "verified",
        "reason": "provider_session_expired",
        "lifecycle": "expired_unpaid",
        "session_id": "cs_phase4",
        "customer_id": "cus_gm7",
        "provider_status": "expired",
        "payment_status": "unpaid",
        "subscription_id": None,
        "expires_at": "2026-09-13T12:00:00+00:00",
        "provider_created_at": "2026-09-12T12:00:00+00:00",
        "provenance": subscription_service.EXPIRED_CHECKOUT_SESSION_EVIDENCE_PROVENANCE,
        "event_id": "evt_phase4_expired",
        "recorded_at": "2026-09-13T12:00:05+00:00",
    }
    evidence.update(overrides)
    return evidence


def _released_expired_attempt(**overrides: Any) -> dict[str, Any]:
    attempt = _attempt(overrides.pop("state", "expired"), **overrides)
    attempt["metadata"]["provider_verification"] = _stripe_expiry_evidence(
        session_id=attempt["stripe_checkout_id"]
    )
    return attempt


async def test_expired_attempt_with_stripe_expiry_evidence_restarts(monkeypatch) -> None:
    harness = _install_recovery(monkeypatch, attempt=_released_expired_attempt(), order=_order("canceled"))
    response = await harness.reuse("get")
    assert response.action == OnboardingCheckoutRecoveryAction.restart_checkout
    assert response.reason == "expired"
    assert response.launch is None
    assert harness.mutations == []


async def test_expired_attempt_with_stripe_expiry_evidence_admits_one_new_checkout(monkeypatch) -> None:
    harness = _install_recovery(monkeypatch, attempt=_released_expired_attempt(), order=_order("canceled"))
    created = await harness.create()
    assert created.session_id != "cs_phase4"
    assert len(harness.provider_requests) == 1
    assert harness.attempts["attempt_expired"]["state"] == "expired"
    assert len(harness.attempts) == 2
    payable = [a for a in harness.attempts.values() if a["state"] in {"creating", "open"}]
    assert len(payable) == 1 and payable[0]["stripe_checkout_id"] == created.session_id


@pytest.mark.parametrize(
    "corruption",
    ["provenance", "payment_status", "provider_status", "subscription", "session", "customer", "expires_at"],
)
async def test_expired_attempt_with_incomplete_stripe_expiry_evidence_cannot_restart(monkeypatch, corruption) -> None:
    attempt = _released_expired_attempt()
    proof = attempt["metadata"]["provider_verification"]
    if corruption == "provenance":
        proof["provenance"] = "operator_note"
    elif corruption == "payment_status":
        proof["payment_status"] = "paid"
    elif corruption == "provider_status":
        proof["provider_status"] = "complete"
    elif corruption == "subscription":
        proof["subscription_id"] = "sub_late"
    elif corruption == "session":
        proof["session_id"] = "cs_other"
    elif corruption == "customer":
        proof["customer_id"] = "cus_other"
    else:
        proof["expires_at"] = None
    harness = _install_recovery(monkeypatch, attempt=attempt, order=_order("canceled"))
    response = await harness.reuse("get")
    assert response.action == OnboardingCheckoutRecoveryAction.contact_support
    assert response.reason == "checkout_terminal_state_unverified"
    assert isinstance(await harness.reuse("initial"), subscription_service.SubscriptionError)
    assert harness.provider_requests == []


@pytest.mark.parametrize("signal", ["payment_row", "paid_order", "subscription_reference"])
async def test_expired_attempt_that_may_have_been_paid_is_never_released(monkeypatch, signal) -> None:
    order = _order("paid" if signal == "paid_order" else "canceled")
    if signal == "subscription_reference":
        order["stripe_subscription_id"] = "sub_settled_late"
    harness = _install_recovery(monkeypatch, attempt=_released_expired_attempt(), order=order)
    if signal == "payment_row":
        snapshot = harness.snapshot

        async def snapshot_with_payment(user_id, **kwargs):
            payload = await snapshot(user_id, **kwargs)
            payload["payments"] = [{"order_id": "order_phase4", "status": "paid", "amount_cents": 13000}]
            return payload

        monkeypatch.setattr(
            subscription_service.checkout_attempts_repo, "get_ordinary_purchase_snapshot", snapshot_with_payment
        )
    response = await harness.reuse("get")
    assert response.action == OnboardingCheckoutRecoveryAction.contact_support
    assert response.reason == "checkout_terminal_state_unverified"
    assert response.launch is None
    assert isinstance(await harness.reuse("initial"), subscription_service.SubscriptionError)
    assert harness.provider_requests == []


async def test_operator_review_attempt_keeps_blocking_even_with_expiry_evidence(monkeypatch) -> None:
    attempt = _released_expired_attempt(state="operator_review", operator_review_reason="commercial_profile_unknown")
    harness = _install_recovery(monkeypatch, attempt=attempt, order=_order())
    response = await harness.reuse("get")
    assert response.action == OnboardingCheckoutRecoveryAction.contact_support
    assert response.reason == "operator_review"
    refusal = await harness.reuse("initial")
    assert isinstance(refusal, subscription_service.SubscriptionError)
    assert refusal.status_code == 409
    assert harness.provider_requests == []
    assert harness.attempts["attempt_operator_review"]["state"] == "operator_review"


async def test_live_open_attempt_is_reused_beside_a_released_expired_one(monkeypatch) -> None:
    harness = _install_recovery(monkeypatch, attempt=_attempt("open"), order=_order())
    expired, expired_order = _verified_checkout_rows(
        user_id=SUBJECT, email="member@example.com", attempt_id="attempt_expired_older",
        order_id="order_expired_older", session_id="cs_expired_older",
    )
    expired.update(state="expired", created_at="2026-09-01T00:00:00+00:00")
    expired["metadata"]["provider_verification"] = _stripe_expiry_evidence(session_id="cs_expired_older")
    expired_order["status"] = "canceled"
    harness.attempts[expired["id"]] = expired
    harness.orders[expired_order["id"]] = expired_order

    response = await harness.reuse("get")
    assert response.action == OnboardingCheckoutRecoveryAction.resume_checkout
    assert response.launch is not None and response.launch.session_id == "cs_phase4"

    reused = await harness.reuse("initial")
    assert not isinstance(reused, subscription_service.SubscriptionError), reused
    assert reused.session_id == "cs_phase4"
    assert harness.provider_requests == []
    assert len(harness.attempts) == 2
    assert harness.attempts["attempt_expired_older"]["state"] == "expired"


async def test_expired_attempt_with_retained_expiry_event_restarts_before_evidence_is_written(monkeypatch) -> None:
    """The rows expired between GM7 (11/9) and this change: proof is re-read from the ingress row."""
    attempt = _attempt("expired")
    order = _order("canceled")
    event_id = "evt_phase4_retained_expiry"
    payload = {
        "id": "cs_phase4",
        "object": "checkout.session",
        "customer": "cus_gm7",
        "mode": "subscription",
        "livemode": False,
        "status": "expired",
        "payment_status": "unpaid",
        "subscription": None,
        "payment_intent": None,
        "expires_at": int(datetime(2026, 9, 13, 12, tzinfo=timezone.utc).timestamp()),
        "created": int(datetime(2026, 9, 12, 12, tzinfo=timezone.utc).timestamp()),
        "metadata": {
            "user_id": SUBJECT,
            "order_id": "order_phase4",
            "checkout_attempt_id": "attempt_expired",
            "interval": "month",
            "product_key": "ordinary_membership",
            "runtime_channel": "ordinary_self_signup",
            "checkout_type": "membership",
            "source": "purchase",
        },
    }
    event = {
        "id": event_id,
        "object": "event",
        "type": "checkout.session.expired",
        "livemode": False,
        "created": int(datetime(2026, 9, 13, 12, 0, 2, tzinfo=timezone.utc).timestamp()),
        "data": {"object": payload},
    }
    fingerprint = hashlib.sha256(
        json.dumps({"type": event["type"], "object": payload}, sort_keys=True, separators=(",", ":"), default=str)
        .encode()
    ).hexdigest()
    attempt["metadata"]["gm7_financial_events"] = {
        "version": 1,
        "items": [
            {
                "version": 1,
                "provider": "stripe",
                "event_id": event_id,
                "event_type": "checkout.session.expired",
                "evidence_fingerprint": fingerprint,
                "subject_id": SUBJECT,
                "attempt_id": "attempt_expired",
                "order_id": "order_phase4",
                "correlation_proven": True,
            }
        ],
    }
    harness = _install_recovery(monkeypatch, attempt=attempt, order=order)

    async def retained_rows(**kwargs):
        assert event_id in kwargs["event_ids"]
        return [
            {
                "event_id": event_id,
                "source": "stripe",
                "event_type": "checkout.session.expired",
                "payload": event,
                "metadata": {"status": "completed"},
                "created_at": datetime(2026, 9, 13, 12, 0, 3, tzinfo=timezone.utc),
            }
        ]

    monkeypatch.setattr(subscription_service.membership_support_repo, "list_payment_event_evidence", retained_rows)
    response = await harness.reuse("get")
    assert response.action == OnboardingCheckoutRecoveryAction.restart_checkout
    assert response.reason == "verified_terminal_checkout"
    assert response.launch is None
    assert harness.mutations == []

    created = await harness.create()
    assert created.session_id != "cs_phase4"
    assert len(harness.provider_requests) == 1
    assert harness.attempts["attempt_expired"]["state"] == "expired"
    assert "provider_verification" not in harness.attempts["attempt_expired"]["metadata"]
