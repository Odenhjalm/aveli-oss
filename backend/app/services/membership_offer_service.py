"""Read upgrade offers from the same price authority as membership checkout."""

from starlette.concurrency import run_in_threadpool
from .. import stripe_client_facade as stripe

from .. import stripe_account_guard, stripe_mode
from ..schemas.billing import SubscriptionInterval


async def read_membership_offers() -> list[dict]:
    context = stripe_mode.resolve_stripe_context()
    offers = []
    for interval in SubscriptionInterval:
        config = stripe_mode.resolve_membership_price(interval, context)
        price = await stripe_mode.ensure_price_accessible(config, context)
        product = price.get("product")
        if isinstance(product, str):
            product = await run_in_threadpool(
                stripe_account_guard.call, context, stripe.Product.retrieve, product,
            )
        recurring = price.get("recurring") or {}
        if (
            not product or not product.get("name")
            or price.get("unit_amount") is None
            or not price.get("currency") or not recurring.get("interval")
            or not recurring.get("interval_count")
        ):
            raise stripe_mode.StripeConfigurationError(
                "Medlemskapets fullständiga prisuppgifter kunde inte hämtas."
            )
        offers.append({
            "checkout_interval": interval.value,
            "name": product["name"],
            "amount_minor": price["unit_amount"],
            "currency": price["currency"],
            "interval": recurring["interval"],
            "interval_count": recurring["interval_count"],
        })
    return offers
