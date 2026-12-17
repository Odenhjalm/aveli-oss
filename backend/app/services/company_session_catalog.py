"""Publish an approved revision using the ordinary Exempelbolag AB product catalogue."""

import asyncio
import logging
from uuid import UUID

import stripe
from psycopg.types.json import Jsonb

from .. import stripe_mode
from ..repositories import commerce_catalog
from ..stripe_client_facade import plain
from . import company_session_checkout as money
from . import company_session_service as sessions

log = logging.getLogger(__name__)


def product_id(revision):
    return "prod_as_" + UUID(str(revision)).hex


def ensure_price(client, offer):
    """The stable product ID survives timeouts and Stripe's idempotency-key expiry."""
    product = product_id(offer["revision_id"])
    products = client.client.v1.products
    try:
        item = products.retrieve(product, {"expand": ["default_price"]})
    except stripe.InvalidRequestError as exc:
        if exc.code != "resource_missing":
            raise
        item = products.create(
            {
                "id": product,
                "name": offer["title"],
                "default_price_data": {
                    "currency": "sek",
                    "unit_amount": offer["price_ore"],
                    "tax_behavior": "inclusive",
                },
                "expand": ["default_price"],
            },
            options={"idempotency_key": "publish-" + product},
        )
    item = plain(item)
    price = item.get("default_price")
    live = client.environment == "live"
    if (
        item.get("id") != product
        or item.get("name") != offer["title"]
        or item.get("active") is not True
        or item.get("livemode") is not live
        or not price
        or isinstance(price, str)
        or not price["id"].startswith("price_")
        or price.get("active") is not True
        or price.get("livemode") is not live
        or price.get("product") != product
        or price.get("type") != "one_time"
        or price.get("currency") != "sek"
        or price.get("unit_amount") != offer["price_ore"]
        or price.get("tax_behavior") != "inclusive"
    ):
        raise ValueError("Unexpected session catalogue identity or amount")
    return price["id"]


async def mapping(conn, rev, environment):
    return await commerce_catalog.get_active_provider_mapping_for_product_key(
        "own_session:" + str(rev),
        provider="stripe",
        provider_environment=environment,
        platform="web",
        conn=conn,
    )


async def publish(user, rev):
    from .company_session_variants import members

    async with money.pool.connection() as conn, conn.transaction():
        revisions = await members(conn, user, rev)
        offers = [await sessions.publishable(conn, user, v["id"]) for v in revisions]
    try:
        context = stripe_mode.resolve_stripe_context()
        client, account = await asyncio.to_thread(money.platform, context)
        prices = [
            await asyncio.to_thread(ensure_price, client, offer) for offer in offers
        ]
    except Exception:
        log.warning("company_session_catalogue_unverified")
        sessions.refuse(
            "Stripe-produkten kunde inte verifieras. Försök att publicera igen.", 503
        )
    async with money.pool.connection() as conn, conn.transaction():
        for offer, price in zip(offers, prices, strict=True):
            await sessions.publish(
                conn, user, offer["revision_id"], client.environment, account, price
            )
    return {"published": True}


def publication_evidence(offer):
    if not offer or not offer.get("sales_grant_id"):
        return {}
    from .company_session_documents import sale_decision

    decision = sale_decision(offer)
    if not decision:
        sessions.refuse("Erbjudandet kan inte publiceras med detta uppdrag.")
    return {
        "representative_grant": str(offer["sales_grant_id"]),
        "performer_id": str(offer["performer_id"]),
        "revision_id": str(offer["revision_id"]),
        "terms_digest": sessions.DIGEST,
        "terms_version": sessions.VERSION,
        **decision,
    }


async def bind(conn, offer, environment, account, price):
    rev = offer["revision_id"]
    key = "own_session:" + str(rev)
    await conn.execute(
        """insert into app.commerce_provider_product_mappings
        (product_key,provider,provider_environment,platform,provider_product_id,provider_price_id,
         store_product_type,amount_cents,currency,active,sellable,metadata)
        values(%s,'stripe',%s,'web',%s,%s,'stripe_price',%s,'sek',true,true,%s)
        on conflict do nothing""",
        (
            key,
            environment,
            product_id(rev),
            price,
            offer["price_ore"],
            Jsonb({"account": account, **publication_evidence(offer)}),
        ),
    )
    row = await mapping(conn, rev, environment)
    if (
        not valid(row, rev, offer["price_ore"], account, offer=offer)
        or row["provider_price_id"] != price
    ):
        sessions.refuse("Erbjudandets Stripe-pris behöver kontrolleras.", 409)


def valid(row, rev, amount, account, *, offer=None):
    return bool(
        row
        and row["sellable"]
        and row["provider_product_id"] == product_id(rev)
        and (row["provider_price_id"] or "").startswith("price_")
        and row["currency"] == "sek"
        and row["amount_cents"] == amount
        and row["metadata"].get("account") == account
        and all(
            row["metadata"].get(k) == v for k, v in publication_evidence(offer).items()
        )
    )
