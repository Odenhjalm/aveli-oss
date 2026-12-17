"""One platform Checkout Session per reserved Aveli order."""

import asyncio
import logging
from datetime import datetime, timezone
from urllib.parse import urlsplit
from uuid import UUID, uuid5

from psycopg.types.json import Jsonb
from .. import config, stripe_account_guard, stripe_mode
from ..config import settings
from ..db import pool
from ..repositories import payments
from ..repositories import pro as repo
from . import company_session_service as sessions
from . import stripe_customers
from .education_stripe_client import EducationStripeClient, reference

log = logging.getLogger(__name__)


def platform(context):
    client = EducationStripeClient(context)
    if context.mode == stripe_mode.StripeMode.test:
        expected = (
            stripe_account_guard.EXPECTED_LIVE_ACCOUNT_ID
        )  # Same platform ID verified for ordinary test commerce.
        if (
            not expected
            or stripe_account_guard._retrieve_account_id(context.secret_key) != expected
        ):
            sessions.refuse("Testkontot för betalningar kunde inte verifieras.", 503)
        return client, expected
    return client, stripe_account_guard.ensure_expected_account(context)


def is_company(obj):
    return (obj.get("metadata") or {}).get("checkout_type") == "own_session"


def local_test_return(url, environment):
    return (
        url.scheme == "http"
        and environment == "test"
        and url.hostname in ("127.0.0.1", "::1")
        and bool(url.port)
        and not url.path
        and config._app_env_lower() == "local"
        and not config._is_cloud_runtime()
        and urlsplit(str(settings.database_url)).hostname in ("127.0.0.1", "::1")
    )


def parameters(order, purchase):
    origin = str(settings.frontend_base_url or "").rstrip("/")
    url = urlsplit(origin)
    if (
        (
            url.scheme != "https"
            and not local_test_return(url, order["provider_environment"])
        )
        or not url.hostname
        or url.username
        or url.password
        or url.query
        or url.fragment
    ):
        sessions.refuse("Kassan är inte tillgänglig.", 503)
    back = origin + "/#/booking?order=" + str(order["id"])
    metadata = {
        "checkout_type": "own_session",
        "order_id": str(order["id"]),
        "reservation_id": str(purchase["reservation_id"]),
        "terms_digest": purchase["terms_digest"],
    }
    price = (purchase.get("frozen_facts") or {}).get("stripe_price_id")
    # Orders reserved before catalogue publication retain their original price data.
    line_item = (
        {"price": price}
        if price
        else {
            "price_data": {
                "currency": "sek",
                "unit_amount": order["amount_cents"],
                "product_data": {"name": "Individuell session hos Exempelbolag AB"},
            }
        }
    )
    return {
        "mode": "payment",
        "ui_mode": "hosted_page",
        "locale": "sv",
        "customer": order["stripe_customer_id"],
        "client_reference_id": str(order["id"]),
        "success_url": back,
        "cancel_url": back + "&avbruten=1",
        "metadata": metadata,
        "payment_intent_data": {"metadata": metadata},
        "line_items": [{"quantity": 1, **line_item}],
    }


async def checkout(user, data):
    if not (
        settings.company_session_calendar_enabled
        and settings.company_session_checkout_enabled
    ):
        sessions.refuse("Nya bokningar är stängda.", 403)
    async with pool.connection() as conn:
        await sessions.active(conn, user["id"])
        if not data.telephone:
            resumed = await repo.one(
                conn,
                """select 1 from app.company_session_purchases p join app.orders o on o.id=p.order_id
                   where p.order_id=%s and o.user_id=%s""",
                (uuid5(data.request_id, str(user["id"])), user["id"]),
            )
            if not resumed:
                sessions.refuse(
                    "Ange telefonnumret som Alex ska ringa, med landskod.", 422
                )
    try:
        client, account = await asyncio.to_thread(
            platform, stripe_mode.resolve_stripe_context()
        )
        customer = await stripe_customers.ensure_customer_id(user)
    except Exception:
        log.warning("company_session_provider_preflight_failed")
        sessions.refuse("Kassan kunde inte öppnas. Försök igen senare.", 503)
    async with pool.connection() as conn, conn.transaction():
        oid = await sessions.reserve(
            conn,
            user["id"],
            data,
            customer=customer,
            environment=client.environment,
            account=account,
        )
        order = await repo.one(
            conn, "select * from app.orders where id=%s for update", (oid,)
        )
        purchase = await repo.one(
            conn,
            "select p.*,r.state,r.expires_at from app.company_session_purchases p join app.dpp_reservations r on r.id=p.reservation_id where p.order_id=%s",
            (oid,),
        )
        if (
            order["provider_environment"] != client.environment
            or purchase["frozen_facts"]["account"] != account
            or customer != order["stripe_customer_id"]
        ):
            sessions.refuse("Beställningens betalningskonto behöver kontrolleras.")
        if (
            purchase["confirmed_at"]
            or purchase["review_reason"]
            or purchase["cancelled_at"]
        ):
            return {"order_id": str(oid), "checkout_url": None}
        if purchase["state"] != "active" or purchase["expires_at"] <= await repo.now(
            conn
        ):
            sessions.refuse("Reservationen har löpt ut. Välj en ny tid.")
        params = purchase["checkout_parameters"]
        if params is None:
            params = parameters(order, purchase)
            await conn.execute(
                "update app.company_session_purchases set checkout_parameters=%s,checkout_started_at=clock_timestamp() where order_id=%s",
                (Jsonb(params), oid),
            )
    try:
        if order["stripe_checkout_id"]:
            obj = (
                await asyncio.to_thread(
                    client.checkout_retrieve, order["stripe_checkout_id"]
                )
            ).data
        else:
            obj = (
                await asyncio.to_thread(
                    client.checkout_create, params, "own-session-" + str(oid)
                )
            ).data
        validate_session(obj, order, params, client.environment)
    except Exception:
        log.warning("company_session_checkout_unknown")
        sessions.refuse(
            "Utfallet är oklart. Öppna samma beställning igen för att följa betalningen.",
            503,
        )
    async with pool.connection() as conn, conn.transaction():
        bound = await repo.one(
            conn,
            """update app.orders set stripe_checkout_id=%s,provider_checkout_id=%s where id=%s
                     and (stripe_checkout_id is null or stripe_checkout_id=%s) returning id""",
            (obj["id"], obj["id"], oid, obj["id"]),
        )
        if not bound:
            raise ValueError("Contradictory Checkout Session")
    if obj["status"] != "open":
        return {"order_id": str(oid), "checkout_url": None}
    url = urlsplit(str(obj.get("url") or ""))
    local_test_return = (
        url.scheme == "http"
        and order["provider_environment"] == "test"
        and url.hostname in ("127.0.0.1", "::1")
        and bool(url.port)
        and not url.path
        and config._app_env_lower() == "local"
        and not config._is_cloud_runtime()
        and urlsplit(str(settings.database_url)).hostname in ("127.0.0.1", "::1")
    )
    if (
        (
            url.scheme != "https"
            and not local_test_return(url, order["provider_environment"])
        )
        or url.hostname != "checkout.stripe.com"
        or url.username
        or url.password
    ):
        sessions.refuse("Betalningslänken kunde inte verifieras.", 503)
    return {"order_id": str(oid), "checkout_url": obj["url"]}


def validate_session(obj, order, params, environment):
    if (
        not str(obj.get("id", "")).startswith("cs_")
        or obj.get("mode") != "payment"
        or obj.get("livemode") is not (environment == "live")
        or order["provider_environment"] != environment
        or obj.get("metadata") != params["metadata"]
        or obj.get("client_reference_id") != str(order["id"])
        or reference(obj.get("customer")) != order["stripe_customer_id"]
        or obj.get("currency") != "sek"
        or obj.get("amount_total") != order["amount_cents"]
        or order["stripe_checkout_id"] not in (None, obj["id"])
    ):
        raise ValueError("Company Checkout Session mismatch")


async def prefetch(event, context):
    obj = event["data"]["object"]
    client, account = await asyncio.to_thread(platform, context)
    if (
        not event.get("id")
        or event.get("livemode") is not (client.environment == "live")
        or event.get("account") not in (None, account)
    ):
        raise ValueError("Company event scope mismatch")
    remote = (await asyncio.to_thread(client.checkout_retrieve, obj["id"])).data
    intent = None
    inventory = None
    if remote.get("payment_status") == "paid":
        intent = (
            await asyncio.to_thread(
                client.payment_intent, reference(remote["payment_intent"])
            )
        ).data
        charge_id = reference(intent.get("latest_charge"))
        if not charge_id:
            raise ValueError("Paid intent lacks charge evidence")
        inventory = await asyncio.to_thread(client.refund_snapshot, charge_id)
        inventory = dict(inventory, company_account=account)
    return remote, intent, account, client.environment, inventory


def original_paid_at(event, *, observed_at):
    """Only the original successful event proves when payment was accepted.

    A retrieved Session can have become paid since an unpaid completed event;
    its current state must never backdate payment to that earlier event.
    """
    signed = event.get("data", {}).get("object", {})
    timestamp = event.get("created")
    if (
        event.get("type") not in {
            "checkout.session.completed", "checkout.session.async_payment_succeeded"
        }
        or signed.get("status") != "complete"
        or signed.get("payment_status") != "paid"
        or type(timestamp) is not int
    ):
        return None
    try:
        paid_at = datetime.fromtimestamp(timestamp, timezone.utc)
    except (ValueError, OverflowError, OSError):
        return None
    return paid_at if paid_at <= observed_at else None


async def settle(event, snapshot, conn):
    remote, intent, account, environment, inventory = snapshot
    signed = event["data"]["object"]
    oid = UUID(signed["metadata"]["order_id"])
    # Match the subject -> reservation -> order lock order used when reserving and cancelling.
    pair = await repo.one(
        conn,
        """select r.* from app.company_session_purchases p join app.dpp_reservations r on r.id=p.reservation_id
                       where p.order_id=%s""",
        (oid,),
    )
    if not pair:
        raise ValueError("Unknown company order")
    await repo.lock(conn, [pair["provider_subject_id"], pair["recipient_subject_id"]])
    r = await repo.one(
        conn, "select * from app.dpp_reservations where id=%s for update", (pair["id"],)
    )
    order = await repo.one(
        conn,
        "select * from app.orders where id=%s and order_type='own_session' for update",
        (oid,),
    )
    p = await repo.one(
        conn,
        "select * from app.company_session_purchases where order_id=%s for update",
        (oid,),
    )
    params = p["checkout_parameters"]
    if (
        not params
        or account != p["frozen_facts"]["account"]
        or event.get("account") not in (None, account)
        or signed.get("id") != remote.get("id")
        or not event.get("id")
        or event.get("livemode") is not (environment == "live")
    ):
        raise ValueError("Company event/order mismatch")
    validate_session(signed, order, params, environment)
    validate_session(remote, order, params, environment)
    if intent is None:
        if p["confirmed_at"] or order["status"] in ("paid", "refunded"):
            return
        failed = (
            event["type"] == "checkout.session.async_payment_failed"
            and remote.get("status") == "complete"
        )
        expired = (
            event["type"] == "checkout.session.expired"
            and remote.get("status") == "expired"
        )
        if remote.get("payment_status") == "unpaid" and (expired or failed):
            if r["state"] == "active":
                await conn.execute(
                    "update app.dpp_reservations set state='released',terminal_at=clock_timestamp() where id=%s",
                    (r["id"],),
                )
            await conn.execute(
                "update app.orders set status='failed' where id=%s and status='pending'",
                (oid,),
            )
        return
    ref = intent["id"]
    if (
        remote.get("status") != "complete"
        or remote.get("payment_status") != "paid"
        or not ref.startswith("pi_")
        or reference(remote.get("payment_intent")) != ref
        or intent.get("status") != "succeeded"
        or intent.get("amount_received") != order["amount_cents"]
        or intent.get("currency") != order["currency"]
        or intent.get("metadata") != params["metadata"]
        or reference(intent.get("customer")) != order["stripe_customer_id"]
        or intent.get("livemode") is not (environment == "live")
        or any(
            intent.get(k)
            for k in ("on_behalf_of", "transfer_data", "application_fee_amount")
        )
    ):
        raise ValueError("Company payment mismatch")
    from .education_package_refund_service import validate_original_charge_refunds

    charge = inventory["charge"]
    refund_payload = {
        "id": reference(intent["latest_charge"]),
        "payment_intent": ref,
        "livemode": environment == "live",
    }
    refunds, _ = validate_original_charge_refunds(
        order, refund_payload, inventory, payment=ref, environment=environment
    )
    if charge.get("amount_refunded") != sum(entry["amount"] for entry in refunds):
        raise ValueError("Incomplete company refund inventory")
    await payments.lock_special_offer_payment_reference(ref, conn=conn)
    prior = await repo.one(
        conn,
        "select * from app.payments where provider='stripe' and provider_reference=%s and status='paid'",
        (ref,),
    )
    if (
        (
            prior
            and (
                prior["order_id"] != oid
                or prior["amount_cents"] != order["amount_cents"]
                or prior["provider_environment"] != environment
                or prior["currency"] != order["currency"]
            )
        )
        or order["stripe_payment_intent"] not in (None, ref)
        or await repo.one(
            conn,
            "select id from app.orders where id<>%s and (stripe_payment_intent=%s or stripe_checkout_id=%s)",
            (oid, ref, remote["id"]),
        )
    ):
        raise ValueError("Company payment reference collision")
    if p["confirmed_at"] or (prior and p["review_reason"]):
        return
    paid = prior or await payments.record_payment(
        order_id=oid,
        provider="stripe",
        provider_reference=ref,
        status="paid",
        amount_cents=order["amount_cents"],
        currency="sek",
        provider_environment=environment,
        provider_event_id=event["id"],
        product_key=order["product_key"],
        conn=conn,
    )
    if order["status"] == "refunded":
        await conn.execute(
            "update app.company_session_purchases set review_reason='prior_refund' where order_id=%s",
            (oid,),
        )
        return
    await payments.mark_order_paid(
        oid,
        payment_intent=ref,
        checkout_id=remote["id"],
        customer_id=order["stripe_customer_id"],
        provider="stripe",
        provider_checkout_id=remote["id"],
        provider_payment_reference=ref,
        provider_customer_id=order["stripe_customer_id"],
        provider_environment=environment,
        conn=conn,
    )
    if refunds or charge.get("disputed"):
        from .company_session_rights import verified_refunds

        await conn.execute(
            "update app.company_session_purchases set review_reason='prior_financial_event' where order_id=%s",
            (oid,),
        )
        if refunds:
            await verified_refunds(
                conn,
                dict(order, stripe_payment_intent=ref),
                refund_payload,
                inventory,
                event["id"],
            )
        return
    observed_at = await repo.now(conn)
    elapsed = r["expires_at"] <= observed_at
    recovered = False
    if elapsed:
        paid_at = original_paid_at(event, observed_at=observed_at)
        if paid_at is None:
            # Keep the whole payment transaction retryable. Neither a late
            # refund nor a booking can be inferred from an unknown success time.
            raise ValueError("Company payment requires its original successful event time")
        if paid_at < r["reserved_at"]:
            raise ValueError("Company payment event predates its reservation")
        if paid_at < r["expires_at"]:
            available = await repo.one(
                conn,
                "select app.company_session_recovery_available(%s) as available",
                (oid,),
            )
            if not available or not available["available"]:
                await conn.execute(
                    "update app.company_session_purchases set review_reason='paid_in_time_recovery_required' where order_id=%s",
                    (oid,),
                )
                return
            await conn.execute(
                """insert into app.company_session_payment_evidence
                (order_id,payment_id,reservation_id,provider_event_id,provider_paid_at)
                values(%s,%s,%s,%s,%s)""",
                (oid, paid["id"], r["id"], event["id"], paid_at),
            )
            recovered = True
    if r["state"] != "active" or p["cancelled_at"] or (elapsed and not recovered):
        await conn.execute(
            "update app.company_session_purchases set review_reason='late_payment' where order_id=%s",
            (oid,),
        )
        await conn.execute(
            "insert into app.company_session_adjustments(id,order_id,basis,amount_ore) values(%s,%s,'late_payment',%s) on conflict(id) do nothing",
            (uuid5(oid, "late_payment"), oid, order["amount_cents"]),
        )
        return
    await conn.execute(
        "update app.company_session_purchases set confirmed_at=clock_timestamp(),confirmed_payment_id=%s where order_id=%s",
        (paid["id"], oid),
    )
    from . import company_session_documents

    await company_session_documents.confirmation(conn, oid)
    from . import company_session_performer_notices

    await company_session_performer_notices.schedule(conn, oid)
    if p["frozen_facts"].get("booking_sms") and environment == "live":
        from .company_session_sms import schedule

        await schedule(conn, oid)


async def release(user, oid):
    """The buyer can abandon an unpaid hold only after the hosted Checkout is verified expired."""
    from .company_session_rights import locked

    async with pool.connection() as conn, conn.transaction():
        o = await locked(conn, oid)
        if str(o["user_id"]) != str(user):
            sessions.refuse("Bokningen finns inte.", 404)
        if o["confirmed_at"] or o["status"] in ("paid", "refunded"):
            sessions.refuse(
                "Betalningen är registrerad. Öppna bokningen för att avboka."
            )
        if o["state"] != "active":
            return {"message": "Reservationen har upphört."}
        order = await repo.one(conn, "select * from app.orders where id=%s", (oid,))
        if not order["stripe_checkout_id"]:
            sessions.refuse(
                "Kassan behöver kontrolleras. Reservationen löper ut efter 30 minuter."
            )
    client, account = await asyncio.to_thread(
        platform, stripe_mode.resolve_stripe_context()
    )
    if (
        account != o["frozen_facts"]["account"]
        or client.environment != order["provider_environment"]
    ):
        sessions.refuse("Betalningskontot kunde inte verifieras.", 503)
    sid = order["stripe_checkout_id"]
    try:
        remote = (await asyncio.to_thread(client.checkout_retrieve, sid)).data
        if remote.get("status") == "open":
            remote = (
                await asyncio.to_thread(
                    client.checkout_expire, sid, "company-release-" + str(oid)
                )
            ).data
        validate_session(remote, order, o["checkout_parameters"], client.environment)
    except Exception:
        sessions.refuse("Kassans status är oklar. Kontrollera samma bokning igen.", 503)
    if remote.get("status") != "expired" or remote.get("payment_status") != "unpaid":
        sessions.refuse("Betalningen behandlas. Kontrollera samma bokning igen.")
    async with pool.connection() as conn, conn.transaction():
        current = await locked(conn, oid)
        if current["confirmed_at"] or current["status"] in ("paid", "refunded"):
            sessions.refuse("Betalningen har redan registrerats.")
        await conn.execute(
            "update app.dpp_reservations set state='released',terminal_at=clock_timestamp() where id=%s and state='active'",
            (o["reservation_id"],),
        )
        await conn.execute(
            "update app.orders set status='canceled' where id=%s and status='pending'",
            (oid,),
        )
    return {"message": "Kassan har stängts och reservationen har släppts."}
