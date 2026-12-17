from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from .. import stripe_mode
from ..config import settings
from ..schemas.billing import SubscriptionInterval


class ProductMappingError(ValueError):
    pass


APPLE_MEMBERSHIP_MONTHLY_PRODUCT_ID = "org.example.membership.monthly"
APPLE_MEMBERSHIP_ANNUAL_PRODUCT_ID = "org.example.membership.annual"
APPLE_MEMBERSHIP_PRODUCT_IDS = frozenset(
    {
        APPLE_MEMBERSHIP_MONTHLY_PRODUCT_ID,
        APPLE_MEMBERSHIP_ANNUAL_PRODUCT_ID,
    }
)


@dataclass(frozen=True)
class ProductMapping:
    product_key: str
    stripe_product_id: str | None = None
    stripe_price_id: str | None = None
    apple_product_id: str | None = None
    google_product_id: str | None = None
    amount_cents: int | None = None
    currency: str | None = None


def _required_text(value: Any, field_name: str) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise ProductMappingError(f"{field_name} is required")
    return normalized


def _optional_text(value: Any) -> str | None:
    normalized = str(value or "").strip()
    return normalized or None


def course_purchase_product_key(course_id: str) -> str:
    normalized_course_id = _required_text(course_id, "course_id")
    return f"course:{normalized_course_id}:purchase"


def _membership_interval(interval: SubscriptionInterval | str) -> SubscriptionInterval:
    normalized_interval = str(getattr(interval, "value", interval) or "").strip()
    if normalized_interval == SubscriptionInterval.month.value:
        return SubscriptionInterval.month
    if normalized_interval == SubscriptionInterval.year.value:
        return SubscriptionInterval.year
    raise ProductMappingError("membership interval is unsupported")


def membership_product_key(interval: SubscriptionInterval | str) -> str:
    normalized_interval = _membership_interval(interval)
    if normalized_interval is SubscriptionInterval.month:
        return "membership:month"
    return "membership:year"


def apple_membership_product_id(interval: SubscriptionInterval | str) -> str:
    normalized_interval = _membership_interval(interval)
    if normalized_interval is SubscriptionInterval.month:
        return APPLE_MEMBERSHIP_MONTHLY_PRODUCT_ID
    return APPLE_MEMBERSHIP_ANNUAL_PRODUCT_ID


def membership_interval_for_apple_product_id(
    apple_product_id: str,
) -> SubscriptionInterval | None:
    normalized = _optional_text(apple_product_id)
    if normalized == APPLE_MEMBERSHIP_MONTHLY_PRODUCT_ID:
        return SubscriptionInterval.month
    if normalized == APPLE_MEMBERSHIP_ANNUAL_PRODUCT_ID:
        return SubscriptionInterval.year
    return None


def resolve_course_purchase_mapping(
    course: Mapping[str, Any],
    *,
    require_stripe: bool = False,
) -> ProductMapping:
    course_id = _required_text(course.get("id"), "course_id")
    return resolve_course_purchase_mapping_from_values(
        course_id=course_id,
        stripe_product_id=course.get("stripe_product_id"),
        stripe_price_id=course.get("active_stripe_price_id"),
        require_stripe=require_stripe,
    )


def resolve_course_purchase_mapping_from_values(
    *,
    course_id: str,
    stripe_product_id: Any = None,
    stripe_price_id: Any = None,
    require_stripe: bool = False,
) -> ProductMapping:
    product_key = course_purchase_product_key(course_id)
    normalized_stripe_product_id = _optional_text(stripe_product_id)
    normalized_stripe_price_id = _optional_text(stripe_price_id)

    if require_stripe and (
        normalized_stripe_product_id is None or normalized_stripe_price_id is None
    ):
        raise ProductMappingError("course Stripe product and price mapping is required")

    return ProductMapping(
        product_key=product_key,
        stripe_product_id=normalized_stripe_product_id,
        stripe_price_id=normalized_stripe_price_id,
        apple_product_id=None,
        google_product_id=None,
    )


def resolve_membership_subscription_mapping(
    interval: SubscriptionInterval | str,
    *,
    stripe_context: stripe_mode.StripeContext | None = None,
    require_stripe: bool = True,
) -> ProductMapping:
    normalized_interval = _membership_interval(interval)
    product_key = membership_product_key(normalized_interval)
    normalized_stripe_price_id: str | None = None
    normalized_stripe_product_id: str | None = None
    if require_stripe or stripe_context is not None:
        context = stripe_context or stripe_mode.resolve_stripe_context()
        try:
            price_config = stripe_mode.resolve_membership_price(
                normalized_interval,
                context=context,
            )
        except stripe_mode.StripeConfigurationError as exc:
            raise ProductMappingError(str(exc)) from exc

        normalized_stripe_price_id = _optional_text(price_config.price_id)
        normalized_stripe_product_id = _optional_text(price_config.product_id)
        if require_stripe and normalized_stripe_price_id is None:
            raise ProductMappingError("membership Stripe price mapping is required")

    amount_cents: int | None
    if normalized_interval is SubscriptionInterval.month:
        amount_cents = settings.apple_iap_membership_monthly_amount_cents
    else:
        amount_cents = settings.apple_iap_membership_annual_amount_cents
    currency = _optional_text(settings.apple_iap_membership_currency) or "sek"

    return ProductMapping(
        product_key=product_key,
        stripe_product_id=normalized_stripe_product_id,
        stripe_price_id=normalized_stripe_price_id,
        apple_product_id=apple_membership_product_id(normalized_interval),
        google_product_id=None,
        amount_cents=amount_cents,
        currency=currency.lower(),
    )


__all__ = [
    "APPLE_MEMBERSHIP_ANNUAL_PRODUCT_ID",
    "APPLE_MEMBERSHIP_MONTHLY_PRODUCT_ID",
    "APPLE_MEMBERSHIP_PRODUCT_IDS",
    "ProductMapping",
    "ProductMappingError",
    "apple_membership_product_id",
    "course_purchase_product_key",
    "membership_interval_for_apple_product_id",
    "membership_product_key",
    "resolve_course_purchase_mapping",
    "resolve_course_purchase_mapping_from_values",
    "resolve_membership_subscription_mapping",
]
