from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from fastapi import HTTPException

from app import auth
from app.routes import entry_state
from app.services import subscription_service

pytestmark = pytest.mark.anyio("asyncio")


@pytest.fixture(autouse=True)
def _stub_tier_election_read(monkeypatch):
    async def read_election(user_id: str):
        return None

    monkeypatch.setattr(
        entry_state.membership_tier_elections, "read_election", read_election,
    )


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


class _FakeTransaction:
    async def __aenter__(self):
        return None

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _FakeConnection:
    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    def transaction(self):
        return _FakeTransaction()


class _FakePool:
    def connection(self):
        return _FakeConnection()


def _stub_entry_membership_projection_dependencies(monkeypatch) -> None:
    async def fake_list_user_orders(user_id: str, *, limit: int = 200):
        assert user_id
        assert limit == 200
        return []

    async def fake_get_latest_paid_membership_payment(
        user_id: str,
        *,
        provider_subscription_id: str | None,
    ):
        assert user_id
        assert provider_subscription_id is None
        return None

    monkeypatch.setattr(
        entry_state.orders_repo,
        "list_user_orders",
        fake_list_user_orders,
    )
    monkeypatch.setattr(
        entry_state.payments_repo,
        "get_latest_paid_membership_payment",
        fake_get_latest_paid_membership_payment,
    )


async def test_payment_state_creates_purchase_membership_without_existing_row(
    monkeypatch,
) -> None:
    captured: dict[str, Any] = {}
    now = datetime.now(timezone.utc)

    async def fake_get_membership(user_id: str):
        captured["lookup_user_id"] = user_id
        return None

    async def fake_upsert_membership_record(user_id: str, **kwargs):
        captured["membership_write"] = {"user_id": user_id, **kwargs}
        return {"membership_id": "membership_purchase_123", "user_id": user_id, **kwargs}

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

    membership, updated = await subscription_service._write_payment_membership_state(
        "user_purchase_123",
        status="active",
        effective_at=now,
        expires_at=now + timedelta(days=30),
        canceled_at=None,
        ended_at=None,
    )

    assert updated is True
    assert membership is not None
    assert captured["lookup_user_id"] == "user_purchase_123"
    assert captured["membership_write"]["source"] == "purchase"
    assert captured["membership_write"]["status"] == "active"
    assert captured["membership_write"]["expires_at"] == now + timedelta(days=30)


async def test_checkout_return_without_membership_cannot_enter_app(monkeypatch) -> None:
    async def fake_get_membership(user_id: str):
        assert user_id == "user_no_membership_123"
        return None

    monkeypatch.setattr(entry_state.memberships_repo, "get_membership", fake_get_membership)

    with pytest.raises(HTTPException) as excinfo:
        await auth.require_app_entry(
            {
                "id": "user_no_membership_123",
                "email": "member@example.com",
                "onboarding_state": "completed",
                "role": "learner",
            }
        )

    assert excinfo.value.status_code == 403


async def test_active_payment_membership_still_requires_onboarding(
    monkeypatch,
) -> None:
    async def fake_get_membership(user_id: str):
        assert user_id == "user_incomplete_123"
        return {
            "membership_id": "membership_purchase_123",
            "user_id": user_id,
            "status": "active",
            "source": "purchase",
            "expires_at": None,
        }

    _stub_entry_membership_projection_dependencies(monkeypatch)
    monkeypatch.setattr(entry_state.memberships_repo, "get_membership", fake_get_membership)

    with pytest.raises(HTTPException) as excinfo:
        await auth.require_app_entry(
            {
                "id": "user_incomplete_123",
                "email": "member@example.com",
                "onboarding_state": "incomplete",
                "role": "learner",
            }
        )

    assert excinfo.value.status_code == 403


async def test_completed_onboarding_and_active_payment_membership_can_enter_app(
    monkeypatch,
) -> None:
    current = {
        "id": "user_complete_123",
        "email": "member@example.com",
        "onboarding_state": "completed",
        "role": "learner",
    }

    async def fake_get_membership(user_id: str):
        assert user_id == "user_complete_123"
        return {
            "membership_id": "membership_purchase_123",
            "user_id": user_id,
            "status": "active",
            "source": "purchase",
            "expires_at": None,
        }

    _stub_entry_membership_projection_dependencies(monkeypatch)
    monkeypatch.setattr(entry_state.memberships_repo, "get_membership", fake_get_membership)

    assert await auth.require_app_entry(current) == current


async def test_stale_active_expired_payment_membership_cannot_enter_app(
    monkeypatch,
) -> None:
    current = {
        "id": "user_expired_123",
        "email": "member@example.com",
        "onboarding_state": "completed",
        "role": "learner",
    }

    async def fake_get_membership(user_id: str):
        assert user_id == "user_expired_123"
        return {
            "membership_id": "membership_purchase_123",
            "user_id": user_id,
            "status": "active",
            "source": "purchase",
            "expires_at": datetime.now(timezone.utc) - timedelta(seconds=1),
        }

    _stub_entry_membership_projection_dependencies(monkeypatch)
    monkeypatch.setattr(
        entry_state.memberships_repo, "get_membership", fake_get_membership
    )

    with pytest.raises(HTTPException) as excinfo:
        await auth.require_app_entry(current)

    assert excinfo.value.status_code == 403


async def test_membership_checkout_settlement_reactivates_stale_active_expired_membership(
    monkeypatch,
) -> None:
    captured: dict[str, Any] = {}
    now = datetime.now(timezone.utc)
    order = {
        "id": "80000000-0000-4000-8000-000000000123",
        "user_id": "user_recovery_123",
        "status": "pending",
        "order_type": "subscription",
        "course_id": None,
        "bundle_id": None,
        "amount_cents": 9900,
        "currency": "sek",
        "stripe_checkout_id": "cs_recovery_123",
        "stripe_payment_intent": "pi_recovery_123",
        "stripe_subscription_id": "sub_recovery_123",
        "stripe_customer_id": "cus_recovery_123",
    }
    payload = {
        "id": "cs_recovery_123",
        "payment_intent": "pi_recovery_123",
        "subscription": "sub_recovery_123",
        "customer": "cus_recovery_123",
        "created": int(now.timestamp()),
        "amount_total": 9900,
        "currency": "sek",
    }

    async def fake_get_order_for_update(order_id: str, conn=None):
        assert order_id == "80000000-0000-4000-8000-000000000123"
        return dict(order)

    async def fake_set_order_checkout_reference(**kwargs):
        captured["reference_update"] = dict(kwargs)
        return {**order, "stripe_checkout_id": kwargs["checkout_id"]}

    async def fake_mark_order_paid(order_id: str, **kwargs):
        captured["paid_order"] = {"order_id": order_id, **kwargs}
        return {**order, "status": "paid"}

    async def fake_get_payment_for_order_by_reference(
        order_id: str,
        payment_reference: str,
        *,
        status: str,
        conn=None,
    ):
        captured["payment_lookup"] = {
            "order_id": order_id,
            "payment_reference": payment_reference,
            "status": status,
        }
        return None

    async def fake_record_payment(**kwargs):
        captured["payment_record"] = dict(kwargs)

    async def fake_get_membership(user_id: str, conn=None):
        assert user_id == "user_recovery_123"
        return {
            "membership_id": "membership_stale_123",
            "user_id": user_id,
            "status": "active",
            "source": "purchase",
            "expires_at": now - timedelta(days=1),
        }

    async def fake_upsert_membership_record(user_id: str, **kwargs):
        captured["membership_write"] = {"user_id": user_id, **kwargs}
        return {
            "id": "membership_reactivated_123",
            "membership_id": "membership_reactivated_123",
            "user_id": user_id,
            **kwargs,
        }

    async def fake_insert_billing_log(*, user_id: str, step: str, info, conn=None):
        captured["billing_log"] = {"user_id": user_id, "step": step, "info": info}

    async def fake_create_notification(
        user_id: str,
        notification_type: str,
        payload,
        idempotency_key: str,
        conn=None,
    ):
        captured["notification"] = {
            "user_id": user_id,
            "notification_type": notification_type,
            "payload": payload,
            "idempotency_key": idempotency_key,
        }

    async def fake_sync_onboarding_state(user_id: str):
        captured["sync_onboarding_state"] = user_id

    monkeypatch.setattr(subscription_service, "pool", _FakePool())
    monkeypatch.setattr(
        subscription_service.orders_repo,
        "get_order_for_update",
        fake_get_order_for_update,
    )
    monkeypatch.setattr(
        subscription_service.orders_repo,
        "set_order_checkout_reference",
        fake_set_order_checkout_reference,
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
        subscription_service.notification_service,
        "create_notification",
        fake_create_notification,
    )
    monkeypatch.setattr(
        subscription_service,
        "sync_onboarding_state",
        fake_sync_onboarding_state,
    )

    result = await subscription_service._settle_membership_checkout_session(
        order=order,
        payload=payload,
    )

    assert result == {
        "order_marked_paid": True,
        "payment_recorded": True,
        "membership_activated": True,
        "membership_requires_review": False,
    }
    assert captured["membership_write"]["user_id"] == "user_recovery_123"
    assert captured["membership_write"]["status"] == "active"
    assert captured["membership_write"]["expires_at"] is None
    assert captured["billing_log"]["info"]["membership_activated"] is True
    assert captured["sync_onboarding_state"] == "user_recovery_123"


async def test_payment_surfaces_do_not_return_entry_or_mutate_onboarding() -> None:
    root = _repo_root()
    payment_surfaces = [
        root / "backend/app/routes/billing.py",
        root / "backend/app/routes/api_checkout.py",
        root / "backend/app/routes/course_bundles.py",
        root / "backend/app/routes/stripe_webhooks.py",
        root / "backend/app/services/subscription_service.py",
        root / "backend/app/services/membership_grant_service.py",
    ]
    source = "\n".join(path.read_text(encoding="utf-8") for path in payment_surfaces)

    assert "require_app_entry" not in source
    assert "can_enter_app" not in source
    assert "access_granted" not in source
    assert "access granted" not in source.lower()
    assert "SET onboarding_state" not in source
    assert "onboarding_state = 'completed'" not in source
    assert "complete_onboarding" not in source
