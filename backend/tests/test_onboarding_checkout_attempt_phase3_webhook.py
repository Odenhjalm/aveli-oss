from __future__ import annotations

import asyncio
from typing import Any
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from app.services import second_subscription_cancellation, subscription_service
from app import db
from app.repositories import checkout_attempts, memberships, orders, payments
from app.services import stripe_webhook_support_service
from .utils import register_user


pytestmark = pytest.mark.anyio("asyncio")


@pytest.fixture(autouse=True)
def virtual_billing_registry_boundary(monkeypatch):
    original=subscription_service.billing_registry.release_expired_session
    async def release(*,user_id,**kwargs):
        if user_id=='user_phase3':return None
        return await original(user_id=user_id,**kwargs)
    monkeypatch.setattr(subscription_service.billing_registry,'release_expired_session',release)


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


def _membership_order(*, status: str = "pending") -> dict[str, Any]:
    return {
        "id": "order_phase3",
        "user_id": "user_phase3",
        "amount_cents": 9900,
        "currency": "sek",
        "status": status,
        "order_type": "subscription",
        "course_id": None,
        "bundle_id": None,
        "stripe_customer_id": "cus_phase3",
    }


def _checkout_payload() -> dict[str, Any]:
    return {
        "id": "cs_phase3",
        "mode": "subscription",
        "created": 1_700_000_000,
        "subscription": "sub_phase3",
        "customer": "cus_phase3",
        "amount_total": 9900,
        "currency": "sek",
        "metadata": {
            "checkout_type": "membership",
            "user_id": "user_phase3",
            "order_id": "order_phase3",
            "checkout_attempt_id": "attempt_phase3",
        },
    }


def _checkout_attempt(*, state: str = "open") -> dict[str, Any]:
    return {
        "id": "attempt_phase3",
        "user_id": "user_phase3",
        "order_id": "order_phase3",
        "state": state,
        "stripe_customer_id": "cus_phase3",
        "stripe_checkout_id": "cs_phase3",
        "metadata": {},
    }


async def test_completed_checkout_marks_attempt_settlement_pending_then_paid_applied(
    monkeypatch,
) -> None:
    calls: list[str] = []
    order = _membership_order()

    async def fake_get_order(order_id):
        calls.append("get_order")
        assert order_id == "order_phase3"
        return order

    async def fake_get_attempt(checkout_id):
        calls.append("get_attempt")
        assert checkout_id == "cs_phase3"
        return _checkout_attempt()

    async def fake_mark_pending(**kwargs):
        calls.append("mark_settlement_pending")
        assert kwargs["attempt_id"] == "attempt_phase3"
        return {**_checkout_attempt(), "state": "settlement_pending"}

    async def fake_settle(**kwargs):
        calls.append("settle")
        assert kwargs["order"] == order
        return {
            "order_marked_paid": True,
            "payment_recorded": True,
            "membership_activated": True,
        }

    async def fake_mark_paid(**kwargs):
        calls.append("mark_paid_applied")
        assert kwargs["attempt_id"] == "attempt_phase3"
        return {**_checkout_attempt(), "state": "paid_applied"}

    monkeypatch.setattr(subscription_service.orders_repo, "get_order", fake_get_order)
    monkeypatch.setattr(
        subscription_service.checkout_attempts_repo,
        "get_attempt_by_stripe_checkout_id",
        fake_get_attempt,
    )
    monkeypatch.setattr(
        subscription_service.checkout_attempts_repo,
        "mark_attempt_settlement_pending",
        fake_mark_pending,
    )
    monkeypatch.setattr(
        subscription_service,
        "_settle_membership_checkout_session",
        fake_settle,
    )
    monkeypatch.setattr(
        subscription_service.checkout_attempts_repo,
        "mark_attempt_paid_applied",
        fake_mark_paid,
    )

    await subscription_service.process_event(
        {
            "type": "checkout.session.completed",
            "data": {"object": _checkout_payload()},
        }
    )

    assert calls == [
        "get_order",
        "get_attempt",
        "mark_settlement_pending",
        "settle",
        "mark_paid_applied",
    ]


async def test_completed_checkout_preserves_legacy_settlement_when_attempt_is_missing(
    monkeypatch,
) -> None:
    calls: list[str] = []
    order = _membership_order()

    async def fake_get_order(order_id):
        return order

    async def fake_get_attempt(checkout_id):
        calls.append("get_attempt")
        return None

    async def fail_attempt_mutation(**kwargs):
        raise AssertionError("legacy sessions without attempts must not invent attempts")

    async def fake_settle(**kwargs):
        calls.append("settle")
        return {
            "order_marked_paid": False,
            "payment_recorded": False,
            "membership_activated": False,
        }

    monkeypatch.setattr(subscription_service.orders_repo, "get_order", fake_get_order)
    monkeypatch.setattr(
        subscription_service.checkout_attempts_repo,
        "get_attempt_by_stripe_checkout_id",
        fake_get_attempt,
    )
    monkeypatch.setattr(
        subscription_service.checkout_attempts_repo,
        "mark_attempt_settlement_pending",
        fail_attempt_mutation,
    )
    monkeypatch.setattr(
        subscription_service.checkout_attempts_repo,
        "mark_attempt_paid_applied",
        fail_attempt_mutation,
    )
    monkeypatch.setattr(
        subscription_service,
        "_settle_membership_checkout_session",
        fake_settle,
    )

    await subscription_service.process_event(
        {
            "type": "checkout.session.completed",
            "data": {"object": _checkout_payload()},
        }
    )

    assert calls == ["get_attempt", "settle"]


async def test_expired_checkout_marks_attempt_expired_and_cancels_pending_order(
    monkeypatch,
) -> None:
    calls: list[str] = []
    order = _membership_order()

    async def fake_get_order(order_id):
        return order

    async def fake_get_attempt(checkout_id):
        return _checkout_attempt()

    async def fake_get_order_for_update(order_id, **kwargs):
        calls.append("lock_order")
        return order

    async def fake_cancel_order(order_id, **kwargs):
        calls.append("cancel_order")
        return {**order, "status": "canceled"}

    async def fake_billing_log(**kwargs):
        calls.append("billing_log")

    async def fake_mark_expired(**kwargs):
        calls.append("mark_attempt_expired")
        return {**_checkout_attempt(), "state": "expired"}

    async def fail_payment_or_membership(*args, **kwargs):
        raise AssertionError("expiration must not create payment or membership state")

    monkeypatch.setattr(subscription_service, "pool", _FakeSettlementPool())
    monkeypatch.setattr(subscription_service.orders_repo, "get_order", fake_get_order)
    monkeypatch.setattr(
        subscription_service.orders_repo,
        "get_order_for_update",
        fake_get_order_for_update,
    )
    monkeypatch.setattr(
        subscription_service.orders_repo,
        "mark_membership_order_canceled",
        fake_cancel_order,
    )
    monkeypatch.setattr(
        subscription_service.membership_support_repo,
        "insert_billing_log",
        fake_billing_log,
    )
    monkeypatch.setattr(
        subscription_service.checkout_attempts_repo,
        "get_attempt_by_stripe_checkout_id",
        fake_get_attempt,
    )
    monkeypatch.setattr(
        subscription_service.checkout_attempts_repo,
        "mark_attempt_expired",
        fake_mark_expired,
    )
    monkeypatch.setattr(
        subscription_service.payments_repo,
        "record_payment",
        fail_payment_or_membership,
    )
    monkeypatch.setattr(
        subscription_service.memberships_repo,
        "upsert_membership_record",
        fail_payment_or_membership,
    )

    await subscription_service.process_event(
        {
            "type": "checkout.session.expired",
            "data": {"object": _checkout_payload()},
        }
    )

    assert calls == [
        "lock_order",
        "cancel_order",
        "billing_log",
        "mark_attempt_expired",
    ]




def _expired_checkout_payload(**overrides: Any) -> dict[str, Any]:
    """Stripe's ``checkout.session.expired`` object as it reaches the webhook."""
    payload = {
        "id": "cs_phase3",
        "object": "checkout.session",
        "mode": "subscription",
        "livemode": False,
        "created": 1_700_000_000,
        "expires_at": 1_700_086_400,
        "status": "expired",
        "payment_status": "unpaid",
        "subscription": None,
        "payment_intent": None,
        "customer": "cus_phase3",
        "amount_total": 9900,
        "currency": "sek",
        "metadata": {
            "checkout_type": "membership",
            "user_id": "user_phase3",
            "order_id": "order_phase3",
            "checkout_attempt_id": "attempt_phase3",
        },
    }
    payload.update(overrides)
    return payload


def _bound_membership_order(*, status: str = "pending") -> dict[str, Any]:
    return {**_membership_order(status=status), "stripe_checkout_id": "cs_phase3"}


def _install_expiry_path(monkeypatch, *, order: dict[str, Any], attempt: dict[str, Any]) -> dict[str, Any]:
    """The expiry handler with every writer captured; returns what each writer received."""
    received: dict[str, Any] = {"calls": []}

    async def fake_get_order(order_id, **kwargs):
        return order

    async def fake_get_attempt(checkout_id, **kwargs):
        return attempt

    async def fake_get_order_for_update(order_id, **kwargs):
        received["calls"].append("lock_order")
        return order

    async def fake_cancel_order(order_id, **kwargs):
        received["calls"].append("cancel_order")
        return {**order, "status": "canceled"}

    async def fake_billing_log(**kwargs):
        received["calls"].append("billing_log")

    async def fake_mark_expired(**kwargs):
        received["calls"].append("mark_attempt_expired")
        received["expired"] = kwargs
        return {**attempt, "state": "expired", "metadata": {**attempt["metadata"], **kwargs["metadata"]}}

    async def fake_operator_review(**kwargs):
        received["calls"].append("mark_attempt_operator_review")
        received["review"] = kwargs
        return {**attempt, "state": "operator_review"}

    async def fail_payment_or_membership(*args, **kwargs):
        raise AssertionError("expiration must not create payment or membership state")

    monkeypatch.setattr(subscription_service, "pool", _FakeSettlementPool())
    monkeypatch.setattr(subscription_service.orders_repo, "get_order", fake_get_order)
    monkeypatch.setattr(subscription_service.orders_repo, "get_order_for_update", fake_get_order_for_update)
    monkeypatch.setattr(subscription_service.orders_repo, "mark_membership_order_canceled", fake_cancel_order)
    monkeypatch.setattr(subscription_service.membership_support_repo, "insert_billing_log", fake_billing_log)
    monkeypatch.setattr(
        subscription_service.checkout_attempts_repo, "get_attempt_by_stripe_checkout_id", fake_get_attempt
    )
    monkeypatch.setattr(subscription_service.checkout_attempts_repo, "mark_attempt_expired", fake_mark_expired)
    monkeypatch.setattr(
        subscription_service.checkout_attempts_repo, "mark_attempt_operator_review", fake_operator_review
    )
    monkeypatch.setattr(subscription_service.payments_repo, "record_payment", fail_payment_or_membership)
    monkeypatch.setattr(subscription_service.memberships_repo, "upsert_membership_record", fail_payment_or_membership)
    return received


async def test_expired_checkout_writes_stripe_terminal_evidence_onto_attempt(monkeypatch) -> None:
    order = _bound_membership_order()
    attempt = _checkout_attempt()
    received = _install_expiry_path(monkeypatch, order=order, attempt=attempt)

    await subscription_service.process_event(
        {
            "id": "evt_phase3_expired",
            "type": "checkout.session.expired",
            "data": {"object": _expired_checkout_payload()},
        }
    )

    assert received["calls"] == ["lock_order", "cancel_order", "billing_log", "mark_attempt_expired"]
    metadata = received["expired"]["metadata"]
    assert metadata["session_id"] == "cs_phase3" and metadata["subscription_id"] is None
    proof = metadata["provider_verification"]
    assert proof["provenance"] == subscription_service.EXPIRED_CHECKOUT_SESSION_EVIDENCE_PROVENANCE
    assert (proof["status"], proof["lifecycle"], proof["reason"]) == (
        "verified",
        "expired_unpaid",
        "provider_session_expired",
    )
    assert (proof["provider_status"], proof["payment_status"], proof["subscription_id"]) == ("expired", "unpaid", None)
    assert proof["session_id"] == "cs_phase3" and proof["customer_id"] == "cus_phase3"
    assert proof["expires_at"] == datetime.fromtimestamp(1_700_086_400, tz=timezone.utc).isoformat()
    assert proof["provider_created_at"] == datetime.fromtimestamp(1_700_000_000, tz=timezone.utc).isoformat()
    # The written row is exactly what GM7 reads back as a safe restart.
    expired_attempt = {**attempt, "state": "expired", "metadata": metadata}
    canceled_order = {**order, "status": "canceled"}
    assert subscription_service._gm7_safe_restart(expired_attempt, canceled_order, []) is True
    assert subscription_service._gm7_safe_restart(expired_attempt, {**order, "status": "paid"}, []) is False
    assert (
        subscription_service._gm7_safe_restart(
            expired_attempt, canceled_order, [{"order_id": "order_phase3", "status": "paid"}]
        )
        is False
    )


@pytest.mark.parametrize(
    "change",
    [
        {"subscription": "sub_phase3"},
        {"payment_intent": "pi_phase3"},
        {"payment_status": "paid"},
        {"status": "complete"},
        {"customer": "cus_other"},
        {"id": "cs_other"},
        {"invoice": "in_phase3"},
        {"mode": "payment"},
        {"order_stripe_customer_id": "cus_other"},
    ],
)
async def test_expired_checkout_without_terminal_unpaid_facts_writes_no_evidence(monkeypatch, change) -> None:
    order = _bound_membership_order()
    attempt = _checkout_attempt()
    payload_change = dict(change)
    order_customer_id = payload_change.pop("order_stripe_customer_id", None)
    if order_customer_id:
        # Stripe's session and the attempt agree; only the order names another customer.
        order = {**order, "stripe_customer_id": order_customer_id}
    if payload_change.get("id") == "cs_other":
        # The attempt is found by session id; only the bound order disagrees.
        attempt = {**attempt, "stripe_checkout_id": "cs_other"}
    received = _install_expiry_path(monkeypatch, order=order, attempt=attempt)

    try:
        await subscription_service.process_event(
            {"type": "checkout.session.expired", "data": {"object": _expired_checkout_payload(**payload_change)}}
        )
    except subscription_service.SubscriptionError:
        pass

    if "expired" in received:
        assert "provider_verification" not in received["expired"]["metadata"]
    assert "provider_verification" not in received.get("review", {}).get("metadata", {})


def test_terminal_evidence_is_derived_only_from_a_complete_unpaid_expiry() -> None:
    """Every fact the evidence writer requires, checked one at a time on the writer itself."""
    attempt = _checkout_attempt()
    order = _bound_membership_order()
    derive = subscription_service._expired_checkout_session_terminal_evidence

    proof = derive(_expired_checkout_payload(), attempt=attempt, order=order, event_id="evt_phase3")
    assert proof is not None and proof["event_id"] == "evt_phase3"
    # ``subscription`` and ``payment_intent`` must be present and null, not merely absent.
    for absent in ("subscription", "payment_intent"):
        payload = _expired_checkout_payload()
        del payload[absent]
        assert derive(payload, attempt=attempt, order=order, event_id=None) is None
    # ``expires_at`` comes from Stripe or the attempt; without both there is no evidence.
    stored_expiry = datetime(2026, 9, 13, 12, tzinfo=timezone.utc)
    from_attempt = derive(
        _expired_checkout_payload(expires_at=None),
        attempt={**attempt, "expires_at": stored_expiry},
        order=order,
        event_id=None,
    )
    assert from_attempt is not None and from_attempt["expires_at"] == stored_expiry.isoformat()
    assert derive(_expired_checkout_payload(expires_at=None), attempt=attempt, order=order, event_id=None) is None
    for payload_change in (
        {"id": ""},
        {"customer": None},
        {"object": "invoice"},
        {"mode": "payment"},
        {"status": "open"},
        {"payment_status": "no_payment_required"},
        {"subscription": "sub_phase3"},
        {"payment_intent": "pi_phase3"},
        {"invoice": "in_phase3"},
        {"customer": "cus_other"},
        {"id": "cs_other"},
    ):
        assert (
            derive(_expired_checkout_payload(**payload_change), attempt=attempt, order=order, event_id=None) is None
        ), payload_change
    for attempt_change in (
        {"stripe_checkout_id": "cs_other"},
        {"stripe_customer_id": "cus_other"},
        {"user_id": "user_other"},
    ):
        assert (
            derive(_expired_checkout_payload(), attempt={**attempt, **attempt_change}, order=order, event_id=None)
            is None
        ), attempt_change
    for order_change in (
        {"stripe_checkout_id": "cs_other"},
        {"stripe_customer_id": "cus_other"},
        {"user_id": "user_other"},
    ):
        assert (
            derive(_expired_checkout_payload(), attempt=attempt, order={**order, **order_change}, event_id=None) is None
        ), order_change


async def test_expired_checkout_redelivery_keeps_the_evidence_already_written(monkeypatch) -> None:
    first = subscription_service._expired_checkout_session_terminal_evidence(
        _expired_checkout_payload(), attempt=_checkout_attempt(), order=_bound_membership_order(), event_id="evt_first"
    )
    attempt = {**_checkout_attempt(state="expired"), "metadata": {"provider_verification": first}}
    received = _install_expiry_path(monkeypatch, order=_bound_membership_order(status="canceled"), attempt=attempt)

    with payments.provider_event_scope("evt_redelivered"):
        await subscription_service.process_event(
            {
                "id": "evt_redelivered",
                "type": "checkout.session.expired",
                "data": {"object": _expired_checkout_payload()},
            }
        )

    assert received["calls"] == ["lock_order", "mark_attempt_expired"]
    # The merge carries no evidence, so the row keeps the first event's.
    assert "provider_verification" not in received["expired"]["metadata"]


async def test_expired_checkout_webhook_completes_the_evidence_the_poll_wrote(monkeypatch) -> None:
    """The return-URL poll expired the attempt first; its evidence names no event. The webhook's does."""
    polled = subscription_service._expired_checkout_session_terminal_evidence(
        _expired_checkout_payload(), attempt=_checkout_attempt(), order=_bound_membership_order(), event_id=None
    )
    attempt = {**_checkout_attempt(state="expired"), "metadata": {"provider_verification": polled}}
    received = _install_expiry_path(monkeypatch, order=_bound_membership_order(status="canceled"), attempt=attempt)

    with payments.provider_event_scope("evt_phase3_expired"):
        await subscription_service.process_event(
            {
                "id": "evt_phase3_expired",
                "type": "checkout.session.expired",
                "data": {"object": _expired_checkout_payload()},
            }
        )

    proof = received["expired"]["metadata"]["provider_verification"]
    assert proof["event_id"] == "evt_phase3_expired"
    assert {k: v for k, v in proof.items() if k not in {"event_id", "recorded_at"}} == {
        k: v for k, v in polled.items() if k not in {"event_id", "recorded_at"}
    }


async def test_expired_checkout_for_paid_order_marks_review_without_evidence(monkeypatch) -> None:
    received = _install_expiry_path(
        monkeypatch, order=_bound_membership_order(status="paid"), attempt=_checkout_attempt()
    )

    await subscription_service.process_event(
        {"type": "checkout.session.expired", "data": {"object": _expired_checkout_payload()}}
    )

    assert received["calls"] == ["lock_order", "mark_attempt_operator_review"]
    assert received["review"]["reason"] == "expired_event_for_paid_order"
    assert "provider_verification" not in received["review"]["metadata"]


async def test_expired_checkout_for_operator_review_attempt_is_left_to_the_operator(monkeypatch) -> None:
    attempt = {**_checkout_attempt(state="operator_review"), "operator_review_reason": "commercial_profile_unknown"}
    received = _install_expiry_path(monkeypatch, order=_bound_membership_order(), attempt=attempt)

    with pytest.raises(subscription_service.SubscriptionError) as exc_info:
        await subscription_service.process_event(
            {"type": "checkout.session.expired", "data": {"object": _expired_checkout_payload()}}
        )

    assert exc_info.value.status_code == 409
    assert received["calls"] == ["mark_attempt_operator_review"]
    assert received["review"]["reason"] == "expired_event_for_operator_review_attempt"
    assert "provider_verification" not in received["review"]["metadata"]


def _install_stripe_session_retrieval(monkeypatch, session: dict[str, Any]) -> None:
    # A real test-mode context: the account guard reads the
    # context's secret_source and checks the mode by enum identity, so the
    # former SimpleNamespace failed before any Stripe call.
    monkeypatch.setattr(
        subscription_service.stripe_mode,
        "resolve_stripe_context",
        lambda: subscription_service.stripe_mode.StripeContext(
            secret_key="sk_test_phase3",
            secret_source="unit_test",
            mode=subscription_service.stripe_mode.StripeMode.test,
        ),
    )
    def fake_session_retrieve(*args, api_key, **kwargs):
        # The account guard pins the verified test key on every SDK call; a
        # retrieve that bypassed it would be a TypeError here.
        assert api_key == "sk_test_phase3"
        return session

    monkeypatch.setattr(subscription_service.stripe.checkout.Session, "retrieve", fake_session_retrieve)


async def _resolve_phase3_session():
    return await subscription_service.resolve_checkout_session(
        {"id": "user_phase3", "email": "phase3@example.test"}, session_id="cs_phase3", order_id="order_phase3"
    )


async def test_resolve_expired_session_closes_the_attempt_with_evidence(monkeypatch) -> None:
    """The return-URL poll is the other expiry path; it writes the same evidence."""
    order = _bound_membership_order()
    attempt = _checkout_attempt()
    received = _install_expiry_path(monkeypatch, order=order, attempt=attempt)
    _install_stripe_session_retrieval(monkeypatch, _expired_checkout_payload())

    response = await _resolve_phase3_session()

    assert response.resolution_status == "expired"
    assert received["calls"] == ["lock_order", "cancel_order", "billing_log", "mark_attempt_expired"]
    proof = received["expired"]["metadata"]["provider_verification"]
    assert proof["provenance"] == subscription_service.EXPIRED_CHECKOUT_SESSION_EVIDENCE_PROVENANCE
    assert proof["event_id"] is None
    assert subscription_service._gm7_safe_restart(
        {**attempt, "state": "expired", "metadata": received["expired"]["metadata"]},
        {**order, "status": "canceled"},
        [],
    )


@pytest.mark.parametrize("state", ["settlement_pending", "paid_applied", "operator_review", "superseded"])
async def test_resolve_expired_session_leaves_settled_or_reviewed_attempts_alone(monkeypatch, state) -> None:
    attempt = _checkout_attempt(state=state)
    if state == "superseded":
        attempt["superseded_by_attempt_id"] = "attempt_phase3_successor"
    received = _install_expiry_path(monkeypatch, order=_bound_membership_order(), attempt=attempt)
    _install_stripe_session_retrieval(monkeypatch, _expired_checkout_payload())

    await _resolve_phase3_session()

    assert "mark_attempt_expired" not in received["calls"]
    assert "mark_attempt_operator_review" not in received["calls"]


@pytest.mark.parametrize(
    "attempt_change",
    [
        {"order_id": "order_other"},
        {"user_id": "user_other"},
        {"superseded_by_attempt_id": "attempt_phase3_successor"},
        {"metadata": {"gm7_replacement": {"version": 1, "operation_id": "op_phase3"}}},
    ],
)
async def test_resolve_expired_session_leaves_an_attempt_bound_elsewhere_alone(monkeypatch, attempt_change) -> None:
    attempt = {**_checkout_attempt(), **attempt_change}
    received = _install_expiry_path(monkeypatch, order=_bound_membership_order(), attempt=attempt)
    _install_stripe_session_retrieval(monkeypatch, _expired_checkout_payload())

    response = await _resolve_phase3_session()

    assert response.resolution_status == "expired"
    assert "mark_attempt_expired" not in received["calls"]
    assert "mark_attempt_operator_review" not in received["calls"]


async def test_resolve_expired_session_writes_evidence_onto_an_attempt_closed_the_old_way(monkeypatch) -> None:
    """A row expired before this change, revisited through its return URL, gains the evidence once."""
    attempt = _checkout_attempt(state="expired")
    received = _install_expiry_path(monkeypatch, order=_bound_membership_order(status="canceled"), attempt=attempt)
    _install_stripe_session_retrieval(monkeypatch, _expired_checkout_payload())

    response = await _resolve_phase3_session()

    assert response.resolution_status == "canceled"
    assert received["calls"] == ["lock_order", "mark_attempt_expired"]
    assert received["expired"]["metadata"]["provider_verification"]["event_id"] is None


async def test_resolve_expired_session_does_not_rewrite_a_closed_attempt(monkeypatch) -> None:
    """Revisiting the return URL of a closed attempt with its evidence writes nothing."""
    proof = subscription_service._expired_checkout_session_terminal_evidence(
        _expired_checkout_payload(), attempt=_checkout_attempt(), order=_bound_membership_order(), event_id="evt_first"
    )
    attempt = {**_checkout_attempt(state="expired"), "metadata": {"provider_verification": proof}}
    received = _install_expiry_path(monkeypatch, order=_bound_membership_order(status="canceled"), attempt=attempt)
    _install_stripe_session_retrieval(monkeypatch, _expired_checkout_payload())

    response = await _resolve_phase3_session()

    assert response.resolution_status == "canceled"
    assert received["calls"] == ["lock_order"]


async def test_resolve_expired_session_leaves_a_closed_attempt_alone_without_proof(monkeypatch) -> None:
    """Closed the old way, and Stripe's session names another customer: no evidence, no write."""
    attempt = _checkout_attempt(state="expired")
    received = _install_expiry_path(monkeypatch, order=_bound_membership_order(status="canceled"), attempt=attempt)
    _install_stripe_session_retrieval(monkeypatch, _expired_checkout_payload(customer="cus_other"))

    response = await _resolve_phase3_session()

    assert response.resolution_status == "canceled"
    assert received["calls"] == ["lock_order"]


async def test_checkout_attempt_customer_mismatch_fails_closed_before_settlement(
    monkeypatch,
) -> None:
    calls: list[str] = []
    order = _membership_order()
    payload = {**_checkout_payload(), "customer": "cus_other"}

    async def fake_get_order(order_id):
        return order

    async def fake_get_attempt(checkout_id):
        return _checkout_attempt()

    async def fake_operator_review(**kwargs):
        calls.append("operator_review")
        assert kwargs["reason"] == "attempt_customer_mismatch"
        return {**_checkout_attempt(), "state": "operator_review"}

    async def fail_settle(**kwargs):
        raise AssertionError("mismatched attempts must not settle")

    monkeypatch.setattr(subscription_service.orders_repo, "get_order", fake_get_order)
    monkeypatch.setattr(
        subscription_service.checkout_attempts_repo,
        "get_attempt_by_stripe_checkout_id",
        fake_get_attempt,
    )
    monkeypatch.setattr(
        subscription_service.checkout_attempts_repo,
        "mark_attempt_operator_review",
        fake_operator_review,
    )
    monkeypatch.setattr(
        subscription_service,
        "_settle_membership_checkout_session",
        fail_settle,
    )

    with pytest.raises(subscription_service.SubscriptionError) as exc_info:
        await subscription_service.process_event(
            {
                "type": "checkout.session.completed",
                "data": {"object": payload},
            }
        )

    assert exc_info.value.status_code == 409
    assert calls == ["operator_review"]


async def _gm7_replacement_fixture(async_client, *, activate_current=True):
    _, user_id, email = await register_user(async_client)
    suffix = uuid4().hex
    customer = f"cus_gm7_{suffix}"
    async with db.pool.connection() as conn:
        await conn.execute('insert into app.stripe_customers(user_id,customer_id) values(%s,%s)',(user_id,customer))
        await conn.commit()
    now = datetime.now(timezone.utc)
    rows = []
    for index, interval in enumerate(("month", "year")):
        attempt_id = str(uuid4())
        metadata = {
            "checkout_type": "membership",
            "user_id": str(user_id),
            "checkout_attempt_id": attempt_id,
            "product_key": "ordinary_membership",
            "runtime_channel": "ordinary_self_signup",
            "stripe_mode": "test",
        }
        order = await orders.create_order(
            user_id=user_id,
            course_id=None,
            amount_cents=9900,
            currency="sek",
            order_type="subscription",
            metadata=metadata,
            stripe_customer_id=customer,
            stripe_subscription_id=f"sub_gm7_{index}_{suffix}",
        )
        metadata["order_id"] = str(order["id"])
        await checkout_attempts.create_attempt(
            attempt_id=attempt_id,
            user_id=user_id,
            email=email,
            product_key="ordinary_membership",
            interval=interval,
            runtime_channel="ordinary_self_signup",
            stripe_customer_id=customer,
            provider_idempotency_key_hash=f"gm7-{index}-{suffix}",
            metadata=metadata,
        )
        await checkout_attempts.attach_order(attempt_id=attempt_id, order_id=order["id"])
        checkout_id = f"cs_gm7_{index}_{suffix}"
        payment_intent_id = f"pi_gm7_{index}_{suffix}"
        await orders.set_order_checkout_reference(
            order_id=order["id"],
            checkout_id=checkout_id,
            payment_intent=payment_intent_id,
        )
        await checkout_attempts.mark_attempt_open(
            attempt_id=attempt_id,
            stripe_checkout_id=checkout_id,
            stripe_customer_id=customer,
            expires_at=now + timedelta(hours=1),
            provider_created_at=now,
        )
        if index == 0:
            await checkout_attempts.mark_attempt_expired(attempt_id=attempt_id)
        rows.append(
            {
                "attempt_id": attempt_id,
                "order_id": str(order["id"]),
                "checkout_id": checkout_id,
                "payment_intent_id": payment_intent_id,
                "subscription_id": order["stripe_subscription_id"],
                "metadata": metadata,
            }
        )
    old, current = rows
    async with db.pool.connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "UPDATE app.checkout_attempts SET state = 'superseded', superseded_by_attempt_id = %s WHERE id = %s",
                (current["attempt_id"], old["attempt_id"]),
            )
        await conn.commit()
    if activate_current:
        await payments.mark_order_paid(current["order_id"])
        await payments.record_payment(
            order_id=current["order_id"],
            provider="stripe",
            provider_reference=current["payment_intent_id"],
            provider_event_id=f"evt_current_{suffix}",
            status="paid",
            amount_cents=9900,
            currency="sek",
        )
        await checkout_attempts.mark_attempt_settlement_pending(attempt_id=current["attempt_id"])
        await checkout_attempts.mark_attempt_paid_applied(attempt_id=current["attempt_id"])
        await memberships.upsert_membership_record(
            str(user_id),
            status="active",
            source="purchase",
            provider="stripe",
            provider_customer_id=customer,
            provider_subscription_id=current["subscription_id"],
            effective_at=now,
            expires_at=now + timedelta(days=30),
        )
        async with db.pool.connection() as conn:
            await conn.execute("""insert into app.membership_billing_registry
                (user_id,provider,environment,state,provider_customer_id,provider_subscription_id)
                values(%s,'stripe','test','active',%s,%s)""",(user_id,customer,current['subscription_id']))
            await conn.commit()
    return {"user_id": str(user_id), "customer": customer, "old": old, "current": current, "suffix": suffix, "now": now}


def _gm7_event_payload(fixture, event_type, *, current=False, invoice_suffix="1", amount=9900):
    row = fixture["current"] if current else fixture["old"]
    payload = {
        "customer": fixture["customer"],
        "livemode": False,
        "metadata": row["metadata"],
        "currency": "sek",
        "status": "active",
        "payment_status": "paid",
    }
    if event_type.startswith("checkout.session."):
        payload.update(
            id=row["checkout_id"],
            object="checkout.session",
            mode="subscription",
            subscription=row["subscription_id"],
            payment_intent=row["payment_intent_id"],
            amount_total=amount,
        )
    elif event_type.startswith("customer.subscription."):
        payload.update(
            id=row["subscription_id"],
            object="subscription",
            status="trialing",
            current_period_start=int(fixture["now"].timestamp()),
            current_period_end=int((fixture["now"] + timedelta(days=40)).timestamp()),
        )
    else:
        payload.update(
            id=f"in_gm7_{invoice_suffix}_{fixture['suffix']}",
            object="invoice",
            parent={"subscription_details": {"subscription": row["subscription_id"]}},
            amount_paid=amount,
            amount_due=amount,
            lines={
                "data": [
                    {
                        "period": {
                            "start": int(fixture["now"].timestamp()),
                            "end": int((fixture["now"] + timedelta(days=40)).timestamp()),
                        }
                    }
                ]
            },
        )
    return payload


@pytest.mark.parametrize(
    "event_type",
    [
        "checkout.session.completed",
        "checkout.session.async_payment_succeeded",
        "checkout.session.expired",
        "customer.subscription.created",
        "customer.subscription.updated",
        "customer.subscription.deleted",
        "invoice.paid",
        "invoice.payment_succeeded",
        "invoice.payment_failed",
    ],
)
async def test_gm7_replaced_predecessor_events_preserve_lineage_and_membership(async_client, monkeypatch, event_type):
    fixture = await _gm7_replacement_fixture(async_client)

    async def forbidden_provider_action(*args, **kwargs):
        raise AssertionError("GM7 reconciliation must not cancel a provider subscription")

    monkeypatch.setattr(second_subscription_cancellation, "enqueue", forbidden_provider_action)
    payload = _gm7_event_payload(fixture, event_type)
    event = {"id": f"evt_gm7_{uuid4().hex}", "livemode": False, "type": event_type, "data": {"object": payload}}
    before = await memberships.get_membership(fixture["user_id"])
    await subscription_service.process_event(event)
    await subscription_service.process_event(event)
    assert await memberships.get_membership(fixture["user_id"]) == before
    attempt = await checkout_attempts.get_attempt_by_id(fixture["old"]["attempt_id"])
    assert attempt["state"] == "superseded"
    assert str(attempt["superseded_by_attempt_id"]) == fixture["current"]["attempt_id"]
    assert len(attempt["metadata"]["gm7_financial_events"]["items"]) == 1
    if event_type != "checkout.session.expired":
        assert attempt["metadata"]["gm7_reconciliation_required"] is True
    snapshot = await checkout_attempts.get_ordinary_purchase_snapshot(fixture["user_id"])
    old_payments = [row for row in snapshot["payments"] if str(row["order_id"]) == fixture["old"]["order_id"]]
    expected_payment = event_type in {
        "checkout.session.completed",
        "checkout.session.async_payment_succeeded",
        "invoice.paid",
        "invoice.payment_succeeded",
        "invoice.payment_failed",
    }
    assert len(old_payments) == int(expected_payment)


async def test_gm7_distinct_late_invoices_and_zero_amount_are_preserved(async_client):
    fixture = await _gm7_replacement_fixture(async_client)
    for invoice_suffix, amount in (("zero", 0), ("paid", 9900)):
        payload = _gm7_event_payload(fixture, "invoice.paid", invoice_suffix=invoice_suffix, amount=amount)
        for event_type in ("invoice.paid", "invoice.payment_succeeded"):
            await subscription_service.process_event(
                {"id": f"evt_{uuid4().hex}", "type": event_type, "data": {"object": payload}}
            )
    snapshot = await checkout_attempts.get_ordinary_purchase_snapshot(fixture["user_id"])
    old_payments = [row for row in snapshot["payments"] if str(row["order_id"]) == fixture["old"]["order_id"]]
    assert sorted(row["amount_cents"] for row in old_payments) == [0, 9900]
    attempt = await checkout_attempts.get_attempt_by_id(fixture["old"]["attempt_id"])
    assert len(attempt["metadata"]["gm7_financial_events"]["items"]) == 4
    companion = {"id": f"ip_{uuid4().hex}", "object": "invoice_payment", "invoice": payload["id"]}
    await subscription_service.process_event(
        {"id": f"evt_{uuid4().hex}", "type": "invoice_payment.paid", "data": {"object": companion}}
    )
    attempt = await checkout_attempts.get_attempt_by_id(fixture["old"]["attempt_id"])
    assert len(attempt["metadata"]["gm7_financial_events"]["items"]) == 5


async def test_gm7_legacy_commercial_unknown_does_not_block_current_renewal(async_client):
    fixture = await _gm7_replacement_fixture(async_client)
    payload = _gm7_event_payload(fixture, "invoice.paid", current=True, invoice_suffix="renewal")
    await subscription_service.process_event(
        {"id": f"evt_{uuid4().hex}", "type": "invoice.paid", "data": {"object": payload}}
    )
    membership = await memberships.get_membership(fixture["user_id"])
    assert membership["provider_subscription_id"] == fixture["current"]["subscription_id"]
    assert membership["expires_at"] > fixture["now"] + timedelta(days=39)
    attempt = await checkout_attempts.get_attempt_by_id(fixture["current"]["attempt_id"])
    assert not attempt["metadata"].get("gm7_reconciliation_required")


async def test_gm7_payment_intent_leaf_records_barrier_without_legacy_settlement(async_client, monkeypatch):
    fixture = await _gm7_replacement_fixture(async_client)
    payload = {
        "id": fixture["old"]["payment_intent_id"],
        "customer": fixture["customer"],
        "object": "payment_intent",
        "status": "succeeded",
    }

    async def forbidden_legacy(*args, **kwargs):
        raise AssertionError("correlated checkout payment intent is evidence, not another settlement")

    monkeypatch.setattr(
        stripe_webhook_support_service.checkout_service, "handle_payment_intent_succeeded", forbidden_legacy
    )
    with payments.provider_event_scope(f"evt_{uuid4().hex}"):
        await stripe_webhook_support_service.handle_payment_intent_succeeded(payload)
    attempt = await checkout_attempts.get_attempt_by_id(fixture["old"]["attempt_id"])
    assert attempt["metadata"]["gm7_reconciliation_required"] is True
    assert attempt["state"] == "superseded"


async def test_gm7_late_completion_binds_new_subscription_for_invoice_only_followup(async_client):
    fixture = await _gm7_replacement_fixture(async_client)
    before = await memberships.get_membership(fixture["user_id"])
    async with db.pool.connection() as conn:
        await conn.execute(
            "UPDATE app.orders SET stripe_subscription_id = NULL, stripe_payment_intent = NULL WHERE id = %s",
            (fixture["old"]["order_id"],),
        )
        await conn.commit()
    checkout = _gm7_event_payload(fixture, "checkout.session.completed")
    await subscription_service.process_event(
        {
            "id": f"evt_bind_checkout_{fixture['suffix']}",
            "type": "checkout.session.completed",
            "data": {"object": checkout},
        }
    )
    invoice = _gm7_event_payload(fixture, "invoice.paid", invoice_suffix="after_binding")
    invoice["metadata"] = {}
    invoice["payment_intent"] = f"pi_later_{fixture['suffix']}"
    await subscription_service.process_event(
        {
            "id": f"evt_after_binding_{fixture['suffix']}",
            "type": "invoice.paid",
            "data": {"object": invoice},
        }
    )
    saved_order = await orders.get_order(fixture["old"]["order_id"])
    assert saved_order["stripe_subscription_id"] == fixture["old"]["subscription_id"]
    snapshot = await checkout_attempts.get_ordinary_purchase_snapshot(fixture["user_id"])
    recorded = [row for row in snapshot["payments"] if str(row["order_id"]) == fixture["old"]["order_id"]]
    assert len(recorded) == 2
    assert await memberships.get_membership(fixture["user_id"]) == before


async def test_gm7_current_checkout_uses_existing_atomic_settlement(async_client, monkeypatch):
    fixture = await _gm7_replacement_fixture(async_client, activate_current=False)

    async def no_provider_cancellation(*args, **kwargs):
        raise AssertionError("canonical checkout settlement must not invoke a provider cancellation")

    monkeypatch.setattr(second_subscription_cancellation, "enqueue", no_provider_cancellation)
    payload = _gm7_event_payload(fixture, "checkout.session.completed", current=True)
    event_id = f"evt_canonical_{fixture['suffix']}"
    await subscription_service.process_event(
        {"id": event_id, "type": "checkout.session.completed", "data": {"object": payload}}
    )
    current = await checkout_attempts.get_attempt_by_id(fixture["current"]["attempt_id"])
    membership = await memberships.get_membership(fixture["user_id"])
    snapshot = await checkout_attempts.get_ordinary_purchase_snapshot(fixture["user_id"])
    recorded = [row for row in snapshot["payments"] if str(row["order_id"]) == fixture["current"]["order_id"]]
    assert current["state"] == "paid_applied"
    assert membership["provider_subscription_id"] == fixture["current"]["subscription_id"]
    assert membership["status"] == "active"
    assert len(recorded) == 1
    assert recorded[0]["provider_event_id"] == event_id


async def test_gm7_claimed_replacement_expiry_preserves_claim_and_state(async_client):
    fixture = await _gm7_replacement_fixture(async_client, activate_current=False)
    claim = {"version": 1, "operation_id": uuid4().hex, "stage": "claimed"}
    await checkout_attempts.mark_attempt_operator_review(
        attempt_id=fixture["current"]["attempt_id"],
        reason="provider_closure_required",
        metadata={"gm7_replacement": claim},
    )
    payload = _gm7_event_payload(fixture, "checkout.session.expired", current=True)
    await subscription_service.process_event(
        {
            "id": f"evt_claimed_expiry_{fixture['suffix']}",
            "type": "checkout.session.expired",
            "data": {"object": payload},
        }
    )
    attempt = await checkout_attempts.get_attempt_by_id(fixture["current"]["attempt_id"])
    order = await orders.get_order(fixture["current"]["order_id"])
    assert attempt["state"] == "operator_review"
    assert attempt["metadata"]["gm7_replacement"] == claim
    assert len(attempt["metadata"]["gm7_financial_events"]["items"]) == 1
    assert order["status"] == "pending"


async def test_gm7_conflicting_event_identity_retains_evidence_without_second_payment(async_client):
    fixture = await _gm7_replacement_fixture(async_client)
    event_id = f"evt_conflicting_{fixture['suffix']}"
    original = _gm7_event_payload(fixture, "invoice.paid")
    changed = {**original, "amount_paid": 1}
    for payload in (original, changed, changed):
        await subscription_service.process_event({"id": event_id, "type": "invoice.paid", "data": {"object": payload}})
    attempt = await checkout_attempts.get_attempt_by_id(fixture["old"]["attempt_id"])
    snapshot = await checkout_attempts.get_ordinary_purchase_snapshot(fixture["user_id"])
    recorded = [row for row in snapshot["payments"] if str(row["order_id"]) == fixture["old"]["order_id"]]
    assert len(recorded) == 1
    assert recorded[0]["amount_cents"] == 9900
    assert len(attempt["metadata"]["gm7_financial_events"]["items"]) == 2
    assert attempt["metadata"]["gm7_reconciliation_required"] is True


async def test_gm7_cross_subject_ambiguity_preserves_manual_evidence_without_guessing_owner(async_client):
    first = await _gm7_replacement_fixture(async_client)
    second = await _gm7_replacement_fixture(async_client)
    payload = _gm7_event_payload(first, "checkout.session.completed")
    payload["metadata"] = second["old"]["metadata"]
    event_id = f"evt_ambiguous_{uuid4().hex}"
    before = [await memberships.get_membership(f["user_id"]) for f in (first, second)]
    await subscription_service.process_event(
        {"id": event_id, "type": "checkout.session.completed", "data": {"object": payload}}
    )
    after = [await memberships.get_membership(f["user_id"]) for f in (first, second)]
    assert after == before
    async with db.pool.connection() as conn:
        cursor = await conn.execute(
            (
                "SELECT user_id, info FROM app.billing_logs WHERE step = 'gm7_financial_event_ambiguous' AND "
                "info->>'event_id' = %s"
            ),
            (event_id,),
        )
        rows = await cursor.fetchall()
    assert len(rows) == 1
    assert rows[0][0] is None
    assert rows[0][1]["requires_operator_review"] is True
    assert sorted(rows[0][1]["subject_ids"]) == sorted((first["user_id"], second["user_id"]))


@pytest.mark.parametrize("gm7_created", [False, True])
async def test_gm7_public_normal_duplicate_retains_hk9_after_lock_release(async_client, monkeypatch, gm7_created):
    fixture = await _gm7_replacement_fixture(async_client)
    async with db.pool.connection() as conn:
        await conn.execute(
            "UPDATE app.checkout_attempts SET state = 'open', superseded_by_attempt_id = NULL WHERE id = %s",
            (fixture["old"]["attempt_id"],),
        )
        await conn.commit()
    if gm7_created:
        async with subscription_service.membership_support_repo.membership_grant_transaction(
            fixture["user_id"]
        ) as conn:
            await checkout_attempts.append_ordinary_attempt_evidence(
                fixture["old"]["attempt_id"],
                {"gm7_creation_request": {"version": 1, "operation_id": uuid4().hex}},
                conn=conn,
            )
    before = await memberships.get_membership(fixture["user_id"])
    calls = []

    async def observe_committed_cancellation(order_id):
        async def verify_locks_released():
            async with subscription_service.membership_support_repo.membership_grant_transaction(
                fixture["user_id"]
            ) as conn:
                await checkout_attempts.get_ordinary_purchase_snapshot(fixture["user_id"], conn=conn, for_update=True)

        await asyncio.wait_for(verify_locks_released(), timeout=2)
        order = await orders.get_order(order_id)
        calls.append(order["metadata"][second_subscription_cancellation.KEY])

    monkeypatch.setattr(second_subscription_cancellation, "process_one", observe_committed_cancellation)
    payload = _gm7_event_payload(fixture, "checkout.session.completed", amount=0)
    payload["payment_status"] = "no_payment_required"
    payload["livemode"] = False
    event = {"id": f"evt_hk9_{fixture['suffix']}", "type": "checkout.session.completed", "data": {"object": payload}}
    await subscription_service.process_event(event)
    assert len(calls) == 1
    assert calls[0]["target_id"] == fixture["old"]["subscription_id"]
    assert calls[0]["kept_id"] == fixture["current"]["subscription_id"]
    assert await memberships.get_membership(fixture["user_id"]) == before
    order = await orders.get_order(fixture["old"]["order_id"])
    attempt = await checkout_attempts.get_attempt_by_id(fixture["old"]["attempt_id"])
    assert order["status"] == "canceled"
    assert not attempt["metadata"].get("gm7_reconciliation_required")


async def test_gm7_refund_handoff_commits_barrier_before_legacy_owner(async_client, monkeypatch):
    fixture = await _gm7_replacement_fixture(async_client)
    payload = {
        "id": f"ch_{uuid4().hex}",
        "payment_intent": fixture["old"]["payment_intent_id"],
        "customer": fixture["customer"],
        "object": "charge",
    }

    async def fail_after_barrier(*args, **kwargs):
        attempt = await checkout_attempts.get_attempt_by_id(fixture["old"]["attempt_id"])
        assert attempt["metadata"]["gm7_reconciliation_required"] is True
        raise RuntimeError("interruption after durable observation")

    monkeypatch.setattr(stripe_webhook_support_service.orders_repo, "mark_order_refunded", fail_after_barrier)
    with payments.provider_event_scope(f"evt_{uuid4().hex}"):
        with pytest.raises(RuntimeError, match="interruption after durable observation"):
            await stripe_webhook_support_service.handle_refund_event("charge.refunded", payload)
    attempt = await checkout_attempts.get_attempt_by_id(fixture["old"]["attempt_id"])
    assert attempt["metadata"]["gm7_reconciliation_required"] is True
    assert attempt["state"] == "superseded"


@pytest.mark.parametrize("conflict", ["customer", "foreign_order"])
async def test_gm7_refund_identity_conflict_does_not_reach_existing_order_writer(async_client, monkeypatch, conflict):
    fixture = await _gm7_replacement_fixture(async_client)
    payload = {
        "id": f"ch_conflict_{uuid4().hex}",
        "payment_intent": fixture["old"]["payment_intent_id"],
        "customer": fixture["customer"],
    }
    if conflict == "customer":
        payload["customer"] = f"cus_unrelated_{uuid4().hex}"
    else:
        foreign = await _gm7_replacement_fixture(async_client)
        payload["metadata"] = foreign["old"]["metadata"]

    async def forbidden_refund_write(*args, **kwargs):
        raise AssertionError("unproven correlation must not mutate the PI owner's order")

    monkeypatch.setattr(stripe_webhook_support_service.orders_repo, "mark_order_refunded", forbidden_refund_write)
    with payments.provider_event_scope(f"evt_refund_conflict_{uuid4().hex}"):
        await stripe_webhook_support_service.handle_refund_event("charge.refunded", payload)
    order = await orders.get_order(fixture["old"]["order_id"])
    snapshot = await checkout_attempts.get_ordinary_purchase_snapshot(fixture["user_id"])
    assert order["status"] == "pending"
    assert not [row for row in snapshot["payments"] if str(row["order_id"]) == fixture["old"]["order_id"]]
