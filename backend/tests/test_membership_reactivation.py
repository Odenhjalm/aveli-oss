from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

from app import repositories
from app.repositories import payments as payments_repo
from app.repositories import stripe_customers
from app.services import subscription_service

from .utils import register_user


pytestmark = pytest.mark.anyio("asyncio")


async def _create_reactivation_order(
    user_id: str,
    *,
    original_access_ends_at: datetime,
    reactivation_access_ends_at: datetime,
) -> dict[str, Any]:
    metadata = {
        "checkout_type": "membership_reactivation",
        "membership_flow": "reactivation",
        "source": "purchase",
        "user_id": user_id,
        "interval": "month",
        "price_id": "price_month_test",
        "reactivation_extension_days": 30,
        "reactivation_previous_subscription_id": f"sub_previous_{user_id}",
        "reactivation_original_access_ends_at": original_access_ends_at.isoformat(),
        "reactivation_access_ends_at": reactivation_access_ends_at.isoformat(),
    }
    return await repositories.create_order(
        user_id=user_id,
        course_id=None,
        bundle_id=None,
        amount_cents=13000,
        currency="sek",
        metadata=metadata,
        order_type="subscription",
        stripe_customer_id=f"cus_existing_{user_id}",
        stripe_subscription_id=None,
    )


async def test_reactivation_checkout_webhook_restores_renewing_access_plus_30_days(
    async_client,
) -> None:
    headers, user_id, _ = await register_user(async_client)
    del headers
    user_id = str(user_id)
    await stripe_customers.upsert_customer(user_id, f"cus_existing_{user_id}")
    original_access_ends_at = datetime.now(timezone.utc) + timedelta(days=12)
    reactivation_access_ends_at = original_access_ends_at + timedelta(days=30)

    await repositories.upsert_membership_record(
        user_id,
        status="canceled",
        effective_at=original_access_ends_at - timedelta(days=18),
        expires_at=original_access_ends_at,
        canceled_at=original_access_ends_at - timedelta(days=1),
        ended_at=None,
        source="purchase",
        provider="stripe",
        provider_customer_id=f"cus_existing_{user_id}",
        provider_subscription_id=f"sub_previous_{user_id}",
    )
    order = await _create_reactivation_order(
        user_id,
        original_access_ends_at=original_access_ends_at,
        reactivation_access_ends_at=reactivation_access_ends_at,
    )

    session_payload = {
        "id": "cs_reactivation_paid",
        "mode": "subscription",
        "status": "complete",
        "payment_status": "paid",
        "payment_intent": "pi_reactivation_paid",
        "subscription": f"sub_reactivated_{user_id}",
        "customer": f"cus_existing_{user_id}",
        "amount_total": 13000,
        "currency": "sek",
        "created": int(datetime.now(timezone.utc).timestamp()),
        "metadata": {
            **order["metadata"],
            "order_id": str(order["id"]),
        },
    }

    await subscription_service.process_event(
        {
            "id": "evt_reactivation_paid",
            "type": "checkout.session.completed",
            "data": {"object": session_payload},
        }
    )

    updated_order = await repositories.get_order(order["id"])
    assert updated_order is not None
    assert updated_order["status"] == "paid"
    assert updated_order["stripe_subscription_id"] == f"sub_reactivated_{user_id}"

    payment = await payments_repo.get_latest_payment_for_order(
        order["id"],
        status="paid",
    )
    assert payment is not None
    assert payment["provider"] == "stripe"
    assert payment["provider_reference"] == "pi_reactivation_paid"
    assert payment["amount_cents"] == 13000
    assert payment["currency"] == "sek"

    membership = await repositories.get_membership(user_id)
    assert membership is not None
    assert membership["status"] == "active"
    assert membership["source"] == "purchase"
    assert membership["provider"] == "stripe"
    assert membership["provider_customer_id"] == f"cus_existing_{user_id}"
    assert membership["provider_subscription_id"] == f"sub_reactivated_{user_id}"
    assert membership["expires_at"] == reactivation_access_ends_at
    assert membership["canceled_at"] is None
    assert membership["ended_at"] is None


async def test_reactivation_subscription_created_waits_for_paid_order(
    async_client,
) -> None:
    headers, user_id, _ = await register_user(async_client)
    del headers
    user_id = str(user_id)
    await stripe_customers.upsert_customer(user_id, f"cus_existing_{user_id}")
    original_access_ends_at = datetime.now(timezone.utc) + timedelta(days=12)
    reactivation_access_ends_at = original_access_ends_at + timedelta(days=30)

    await repositories.upsert_membership_record(
        user_id,
        status="canceled",
        effective_at=original_access_ends_at - timedelta(days=18),
        expires_at=original_access_ends_at,
        canceled_at=original_access_ends_at - timedelta(days=1),
        ended_at=None,
        source="purchase",
        provider="stripe",
        provider_customer_id=f"cus_existing_{user_id}",
        provider_subscription_id=f"sub_previous_{user_id}",
    )
    order = await _create_reactivation_order(
        user_id,
        original_access_ends_at=original_access_ends_at,
        reactivation_access_ends_at=reactivation_access_ends_at,
    )

    await subscription_service.process_event(
        {
            "id": "evt_reactivation_subscription_created",
            "type": "customer.subscription.created",
            "livemode": False,
            "data": {
                "object": {
                    "id": f"sub_reactivated_{user_id}",
                    "customer": f"cus_existing_{user_id}",
                    "status": "trialing",
                    "current_period_start": int(
                        datetime.now(timezone.utc).timestamp()
                    ),
                    "current_period_end": int(
                        reactivation_access_ends_at.timestamp()
                    ),
                    "trial_end": int(reactivation_access_ends_at.timestamp()),
                    "metadata": {
                        **order["metadata"],
                        "order_id": str(order["id"]),
                    },
                }
            },
        }
    )

    membership = await repositories.get_membership(user_id)
    assert membership is not None
    assert membership["status"] == "canceled"
    assert membership["provider_subscription_id"] == f"sub_previous_{user_id}"
    assert membership["expires_at"] == original_access_ends_at


async def test_previous_subscription_deleted_after_reactivation_is_ignored(
    async_client,
) -> None:
    headers, user_id, _ = await register_user(async_client)
    del headers
    user_id = str(user_id)
    await stripe_customers.upsert_customer(user_id, f"cus_existing_{user_id}")
    now = datetime.now(timezone.utc)

    await repositories.upsert_membership_record(
        user_id,
        status="active",
        effective_at=now - timedelta(days=5),
        expires_at=now + timedelta(days=37),
        canceled_at=None,
        ended_at=None,
        source="purchase",
        provider="stripe",
        provider_customer_id=f"cus_existing_{user_id}",
        provider_subscription_id=f"sub_reactivated_{user_id}",
    )
    await repositories.create_order(
        user_id=user_id,
        course_id=None,
        bundle_id=None,
        amount_cents=9900,
        currency="sek",
        metadata={"checkout_type": "membership", "source": "purchase"},
        order_type="subscription",
        stripe_customer_id=f"cus_existing_{user_id}",
        stripe_subscription_id=f"sub_previous_{user_id}",
    )

    await subscription_service.process_event(
        {
            "id": "evt_previous_deleted",
            "type": "customer.subscription.deleted",
            "livemode": False,
            "data": {
                "object": {
                    "id": f"sub_previous_{user_id}",
                    "customer": f"cus_existing_{user_id}",
                    "status": "canceled",
                    "current_period_start": int((now - timedelta(days=30)).timestamp()),
                    "current_period_end": int((now + timedelta(days=1)).timestamp()),
                    "canceled_at": int(now.timestamp()),
                    "ended_at": int(now.timestamp()),
                    "metadata": {"checkout_type": "membership", "source": "purchase"},
                }
            },
        }
    )

    membership = await repositories.get_membership(user_id)
    assert membership is not None
    assert membership["status"] == "active"
    assert membership["provider_subscription_id"] == f"sub_reactivated_{user_id}"
    assert membership["ended_at"] is None
