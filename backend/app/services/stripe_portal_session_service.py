
from __future__ import annotations

import logging
from typing import Any, Mapping
from uuid import UUID

from .. import stripe_client_facade as stripe
from starlette.concurrency import run_in_threadpool

from .. import stripe_account_guard, stripe_mode
from ..config import settings
from ..repositories import memberships as memberships_repo
from ..repositories import stripe_customers as stripe_customers_repo

logger = logging.getLogger(__name__)

PORTAL_RETURN_PATH = "#/profile/subscription"


class PortalSessionError(Exception):
    def __init__(self, *, status_code: int, error_code: str, message: str) -> None:
        super().__init__(error_code)
        self.status_code = status_code
        self.error_code = error_code
        self.message = message


def _customer_missing() -> PortalSessionError:
    return PortalSessionError(
        status_code=404,
        error_code="billing_customer_missing",
        message=(
            "Vi hittar ingen betalning kopplad till ditt konto. Skriv till "
            "support@example.invalid om du behöver hjälp."
        ),
    )


def _portal_unavailable() -> PortalSessionError:
    return PortalSessionError(
        status_code=503,
        error_code="billing_portal_unavailable",
        message=(
            "Kundportalen är inte tillgänglig just nu. Försök igen senare eller "
            "skriv till support@example.invalid."
        ),
    )


def _provider_error() -> PortalSessionError:
    return PortalSessionError(
        status_code=502,
        error_code="billing_portal_provider_error",
        message="Kundportalen kunde inte öppnas. Försök igen om en stund.",
    )


def _stripe_customer_id(value: Any) -> str | None:
    normalized = str(value or "").strip()
    return normalized if normalized.startswith("cus_") else None


async def resolve_customer_id(user_id: str) -> str | None:
    """Use the subscription customer first, then the account's Stripe customer."""
    membership = await memberships_repo.get_membership(user_id)
    from_membership = _stripe_customer_id((membership or {}).get("provider_customer_id"))
    if from_membership is not None:
        return from_membership
    return _stripe_customer_id(
        await stripe_customers_repo.get_customer_id_for_user(user_id)
    )


def portal_return_url() -> str:
    base = (settings.frontend_base_url or "http://localhost:3000").rstrip("/")
    return f"{base}/{PORTAL_RETURN_PATH}"


def _is_missing_configuration(exc: Exception) -> bool:
    message = str(getattr(exc, "user_message", None) or exc).lower()
    return "configuration" in message or "portal settings" in message


async def create_portal_session(user: Mapping[str, Any]) -> str:
    """Create a billing portal session and return its URL without changing local records."""
    user_id = str(UUID(str(user["id"])))
    customer_id = await resolve_customer_id(user_id)
    if customer_id is None:
        raise _customer_missing()
    try:
        context = stripe_mode.resolve_stripe_context()
    except stripe_mode.StripeConfigurationError as exc:
        raise _portal_unavailable() from exc

    return_url = portal_return_url()

    def _create() -> Mapping[str, Any]:
        return stripe_account_guard.call(
            context,
            stripe.billing_portal.Session.create,  # type: ignore[attr-defined]
            customer=customer_id,
            return_url=return_url,
        )

    try:
        session = await run_in_threadpool(_create)
    except stripe.error.InvalidRequestError as exc:  # type: ignore[attr-defined]
        if _is_missing_configuration(exc):
            logger.error(
                "BILLING_PORTAL_NOT_CONFIGURED",
                extra={"stripe_mode": context.mode.value},
            )
            raise _portal_unavailable() from exc
        logger.warning("Billing portal session refused by Stripe: %s", exc)
        raise _provider_error() from exc
    except stripe.error.StripeError as exc:  # type: ignore[attr-defined]
        logger.warning("Billing portal session failed: %s", exc)
        raise _provider_error() from exc

    url = str((session or {}).get("url") or "").strip()
    if not url.startswith("https://"):
        raise _provider_error()
    return url


__all__ = [
    "PORTAL_RETURN_PATH",
    "PortalSessionError",
    "create_portal_session",
    "portal_return_url",
    "resolve_customer_id",
]
