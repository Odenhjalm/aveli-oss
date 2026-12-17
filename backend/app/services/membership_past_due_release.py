
from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Mapping

from .. import stripe_client_facade as stripe
from starlette.concurrency import run_in_threadpool

from .. import stripe_account_guard, stripe_mode
from ..utils.membership_status import (
    is_membership_row_active,
    is_unsettled_past_due_subscription,
)

logger = logging.getLogger(__name__)

LOG_EVENT_RELEASED = "MEMBERSHIP_PAST_DUE_RELEASED_BY_STRIPE"
LOG_EVENT_CHECK_FAILED = "MEMBERSHIP_PAST_DUE_STRIPE_CHECK_FAILED"

RELEASED_STRIPE_SUBSCRIPTION_STATUSES = frozenset({"canceled", "incomplete_expired"})
_RELEASED_BECAUSE_MISSING = "missing_at_stripe"


def retrieve_subscription_status(subscription_id: str) -> str:
    """Read the Stripe subscription status synchronously in a thread pool."""
    context = stripe_mode.resolve_stripe_context()
    subscription = stripe_account_guard.call(
        context,
        stripe.Subscription.retrieve,  # type: ignore[attr-defined]
        subscription_id,
        api_key=context.secret_key,
    )
    return str((subscription or {}).get("status") or "").strip().lower()


def _is_missing_resource(exc: Exception) -> bool:
    return str(getattr(exc, "code", "") or "") == "resource_missing"


def awaits_stripe_read(
    membership: Mapping[str, Any] | None,
    *,
    now: datetime | None = None,
) -> bool:
    """Determine locally whether the restriction requires a Stripe lookup."""
    return is_unsettled_past_due_subscription(membership) and not is_membership_row_active(
        membership, now=now
    )


async def released_past_due_subscription_id(
    membership: Mapping[str, Any] | None,
    *,
    now: datetime | None = None,
) -> str | None:
    """Return the subscription Stripe has ended, or None to retain the restriction."""
    if not awaits_stripe_read(membership, now=now):
        return None
    return await ended_stripe_subscription_id(
        (membership or {}).get("provider_subscription_id")
    )


async def ended_stripe_subscription_id(
    subscription_id: Any,
    *,
    released_event: str = LOG_EVENT_RELEASED,
    failed_event: str = LOG_EVENT_CHECK_FAILED,
) -> str | None:
    subscription_id = str(subscription_id or "").strip()
    if not subscription_id.startswith("sub_"):
        return None
    try:
        status = await run_in_threadpool(retrieve_subscription_status, subscription_id)
    except stripe.error.InvalidRequestError as exc:  # type: ignore[attr-defined]
        if _is_missing_resource(exc):
            status = _RELEASED_BECAUSE_MISSING
        else:
            logger.warning(failed_event, extra={"reason": type(exc).__name__})
            return None
    except Exception as exc:  # noqa: BLE001 - keep the restriction on every failure
        logger.warning(failed_event, extra={"reason": type(exc).__name__})
        return None
    if status == _RELEASED_BECAUSE_MISSING or status in RELEASED_STRIPE_SUBSCRIPTION_STATUSES:
        logger.info(released_event, extra={"stripe_status": status})
        return subscription_id
    return None


def still_owed(
    membership: Mapping[str, Any] | None,
    *,
    released_subscription_id: str | None,
) -> bool:
    """Evaluate the restriction against the row and a prior Stripe response without a network call."""
    if not is_unsettled_past_due_subscription(membership):
        return False
    subscription_id = str((membership or {}).get("provider_subscription_id") or "").strip()
    return not (released_subscription_id and subscription_id == released_subscription_id)


__all__ = [
    "LOG_EVENT_CHECK_FAILED",
    "LOG_EVENT_RELEASED",
    "RELEASED_STRIPE_SUBSCRIPTION_STATUSES",
    "awaits_stripe_read",
    "ended_stripe_subscription_id",
    "released_past_due_subscription_id",
    "retrieve_subscription_status",
    "still_owed",
]
