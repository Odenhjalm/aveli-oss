"""Product-bound gifts: buyer payment issues a code; redemption grants access.

This is a separate checkout/fulfillment authority. Ordinary course and package
checkout is deliberately never called with a recipient substituted for a buyer.
"""

from __future__ import annotations

import asyncio
import hashlib
import re
import secrets
import string
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from typing import Mapping
from urllib.parse import urlsplit
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException
from psycopg import errors as pg_errors
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .. import stripe_mode
from ..config import settings
from ..db import pool
from ..repositories import courses, payments, membership_support, memberships
from ..repositories import course_achievements, education_membership_credits as credits
from ..repositories import membership_billing_registry as registry
from ..repositories import education_membership_billing_operations as billing_operations
from ..schemas.gift_cards import (
    GiftAvailability,
    GiftCheckoutResponse,
    GiftOrderResponse,
    GiftRedeemResponse,
)
from . import checkout_service, special_offer_checkout_service as offer_authority
from . import stripe_customers
from .education_membership_terms import add_calendar_months_utc
from .education_stripe_client import EducationStripeClient, reference
from .special_offer_commerce_terms_service import canonical_json_bytes

VERSION = "gift_card_v1"
STOCKHOLM = ZoneInfo("Europe/Stockholm")
MESSAGES = {
    "unavailable": "Presentkortsförsäljningen är stängd just nu.",
    "product_unavailable": "Den här produkten kan inte köpas som presentkort just nu.",
    "terms_changed": "Priset eller innehållet har ändrats. Läs de nya uppgifterna innan du fortsätter.",
    "request_conflict": "Det här köpförsöket gäller ett annat presentkort. Öppna ditt tidigare köp.",
    "provider_unavailable": "Betalningen kunde inte kontrolleras. Försök igen med samma köp.",
    "payment_processing": "Betalningen behandlas. Öppna ditt köp igen om en stund.",
    "checkout_expired": "Kassan har löpt ut utan betalning. Du kan påbörja ett nytt köp.",
    "not_found": "Presentkortet kunde inte hittas.",
    "email_invalid": "Ange en giltig e-postadress.",
    "email_selected": "Det finns redan ett utskick för det här presentkortet.",
    "invalid": "Koden är ogiltig eller presentkortet kan inte lösas in.",
    "expired": "Presentkortets giltighetstid har gått ut.",
    "already_redeemed": "Presentkortet har redan lösts in av ett annat konto.",
    "already_owned": "Du har redan tillgång till innehållet. Presentkortet är fortfarande oanvänt.",
    "membership_review": "Ditt befintliga medlemskap behöver kontrolleras innan presentkortet kan lösas in. Kontakta support. Presentkortet är fortfarande oanvänt.",
    "review": "Presentkortet behöver kontrolleras. Kontakta support med ditt ordernummer.",
}


class GiftCardError(Exception):
    def __init__(self, code: str, status_code: int = 409):
        super().__init__("gift_card_" + code)
        self.code = code
        self.status_code = status_code

    def envelope(self):
        return {
            "status": "error",
            "error_code": "gift_card_" + self.code,
            "message": MESSAGES[self.code],
        }


def now_utc():
    return datetime.now(timezone.utc)


def sales_open(now: datetime | None = None) -> bool:
    moment = now or now_utc()
    if moment.tzinfo is None:
        raise ValueError("Gift sales clock must be timezone aware")
    local = moment.astimezone(STOCKHOLM)
    return bool(
        settings.gift_card_sales_enabled and (local.month == 12 or advent_offer(moment))
    )


def advent_offer(moment: datetime | None = None) -> bool:
    day = (moment or now_utc()).astimezone(STOCKHOLM).date()
    return date(2026, 11, 29) <= day <= date(2026, 12, 31)


def trio_terms(unit):
    return {
        **unit,
        "card_quantity": 3,
        "unit_amount_cents": unit["amount_cents"],
        "amount_cents": unit["amount_cents"] * 2,
    }


def _cipher() -> Fernet:
    key = settings.gift_card_encryption_key
    if not key:
        raise GiftCardError("unavailable", 503)
    try:
        return Fernet(key.encode("ascii"))
    except (ValueError, UnicodeError):
        raise GiftCardError("unavailable", 503) from None


def normalize_code(code: str) -> str:
    normalized = re.sub(r"[\s-]", "", code).upper()
    if not re.fullmatch(r"[A-Z2-7]{32}", normalized):
        raise GiftCardError("invalid", 400)
    return normalized


def code_hash(code: str) -> str:
    return hashlib.sha256(normalize_code(code).encode("ascii")).hexdigest()


def mint_code():
    # 160 random bits; no token, URL or code is placed in provider metadata.
    raw = "".join(secrets.choice(string.ascii_uppercase + "234567") for _ in range(32))
    display = "-".join(raw[i : i + 4] for i in range(0, len(raw), 4))
    return code_hash(raw), _cipher().encrypt(display.encode("ascii")).decode("ascii")


@asynccontextmanager
async def transaction(conn=None):
    if conn is not None:
        async with conn.transaction():
            yield conn
    else:
        async with pool.connection() as active:
            async with active.transaction():
                yield active


async def _one(conn, sql, params=()):
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(sql, params)
        row = await cur.fetchone()
        return dict(row) if row else None


async def _require_storage():
    if not await _storage_ready():
        raise GiftCardError("unavailable", 503)


async def _storage_ready():
    async with transaction() as conn:
        row = await _one(
            conn, "SELECT to_regclass('app.gift_card_mail') IS NOT NULL AS ready"
        )
    return bool(row and row["ready"])


async def _product_terms(kind: str, product_id: str, conn=None) -> dict:
    if kind == "course":
        if conn is not None:
            await conn.execute(
                "SELECT id FROM app.courses WHERE slug=%s FOR SHARE", (product_id,)
            )
        course = await courses.get_course(slug=product_id, conn=conn)
        if not course:
            raise GiftCardError("product_unavailable", 404)
        try:
            state = checkout_service._resolve_course_checkout_state(course)
        except HTTPException:
            raise GiftCardError("product_unavailable", 404) from None
        result = dict(
            kind=kind,
            product_id=str(course["slug"]),
            title=str(course.get("title") or "Kurs"),
            course_ids=[str(course["id"])],
            course_slug=str(course["slug"]),
            teacher_id=str(course["teacher_id"]),
            included_membership_months=0,
            amount_cents=state.amount_cents,
            currency=state.currency,
            source_price_id=state.price_id,
        )
    else:
        try:
            product_id = str(UUID(product_id))
            if conn is not None:
                await conn.execute(
                    "SELECT id FROM app.special_offers WHERE id=%s FOR SHARE",
                    (product_id,),
                )
            offer, readiness, rows = await offer_authority._load_checkout_authority(
                conn or pool, special_offer_id=product_id
            )
            subject = offer_authority._validate_checkout_subject(
                offer=offer, readiness=readiness, course_rows=rows
            )
            # Current v3 packages, including intro-transition packages, are
            # openly purchasable. The full public price has no buyer credit.
            if offer.terms_version != "education_package_v3":
                raise GiftCardError("product_unavailable", 404)
            from .education_package_checkout_service import commerce

            source = commerce(offer, subject)
        except (ValueError, offer_authority.SpecialOfferCheckoutError):
            raise GiftCardError("product_unavailable", 404) from None
        result = dict(
            kind=kind,
            product_id=product_id,
            title=offer.product_title or "Utbildningspaket",
            course_ids=[r["course_id"] for r in subject.snapshot_courses],
            course_slug=None,
            teacher_id=subject.teacher_id,
            included_membership_months=offer.included_membership_months,
            amount_cents=subject.amount_cents,
            currency=subject.currency,
            source_terms_hash=hashlib.sha256(canonical_json_bytes(source)).hexdigest(),
        )
    if result["currency"] != "sek" or result["amount_cents"] <= 0:
        raise GiftCardError("product_unavailable", 404)
    result.update(version=VERSION, validity_months=12)
    return result


def terms_hash(terms):
    return hashlib.sha256(canonical_json_bytes(terms)).hexdigest()


def _checkout_configured():
    """Local, provider-free proof that a started purchase can reach Stripe and return.

    The buy button is shown only when every configured prerequisite of checkout,
    issuance and code display is present, so missing configuration hides it
    instead of opening a purchase that cannot complete.
    """
    _cipher()
    _return_urls(str(uuid4()))
    try:
        stripe_mode.resolve_stripe_context()
    except stripe_mode.StripeConfigurationError:
        raise GiftCardError("unavailable", 503) from None


async def december_packages():
    if not (sales_open() and advent_offer()):
        return []
    _checkout_configured()
    await _require_storage()
    async with pool.connection() as conn:
        cursor = await conn.execute(
            """SELECT id::text FROM app.special_offers
               WHERE lifecycle_status='active' AND terms_version='education_package_v3'
               ORDER BY product_title, id"""
        )
        rows = await cursor.fetchall()
    result = []
    for (offer_id,) in rows:
        try:
            terms = await _product_terms("special_offer", offer_id)
        except GiftCardError as exc:
            if exc.code == "product_unavailable":
                continue
            raise
        result.append({
            "id": offer_id, "title": terms["title"],
            "included_membership_months": terms["included_membership_months"],
            "trio_amount_cents": trio_terms(terms)["amount_cents"],
        })
    return result


async def availability(kind, product_id):
    if not sales_open():
        return GiftAvailability(available=False)
    try:
        _checkout_configured()
        await _require_storage()
        terms = await _product_terms(kind, product_id)
    except GiftCardError:
        return GiftAvailability(available=False)
    trio = trio_terms(terms) if advent_offer() else None
    return GiftAvailability(
        available=True,
        trio_amount_cents=trio["amount_cents"] if trio else None,
        trio_terms_hash=terms_hash(trio) if trio else None,
        title=terms["title"],
        amount_cents=terms["amount_cents"],
        currency=terms["currency"],
        included_membership_months=terms["included_membership_months"],
        terms_hash=terms_hash(terms),
    )


def _return_urls(order_id):
    base = str(settings.frontend_base_url or "").rstrip("/")
    parsed = urlsplit(base)
    if (
        parsed.scheme != "https"
        or not parsed.netloc
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise GiftCardError("unavailable", 503)
    result = f"{base}/#/presentkort/order/{order_id}"
    return result, result + "?canceled=1"


def checkout_parameters(order, gift):
    success, cancel = _return_urls(str(order["id"]))
    metadata = {
        "checkout_type": "gift_card",
        "terms_version": VERSION,
        "order_id": str(order["id"]),
        "user_id": str(order["user_id"]),
        "terms_hash": gift["terms_hash"],
    }
    return dict(
        mode="payment",
        ui_mode="hosted_page",
        customer=order["stripe_customer_id"],
        locale="sv",
        client_reference_id=str(order["id"]),
        integration_identifier="aveli_gift_card_"
        + "".join(secrets.choice(string.ascii_lowercase) for _ in range(8)),
        success_url=success,
        cancel_url=cancel,
        metadata=metadata,
        payment_intent_data={"metadata": metadata},
        line_items=[
            {
                "quantity": 1,
                "price_data": {
                    "currency": order["currency"],
                    "unit_amount": order["amount_cents"],
                    "product_data": {
                        "name": (
                            "Tre presentkort för två – "
                            if gift.get("frozen_terms", {}).get("card_quantity") == 3
                            else "Presentkort – "
                        )
                        + gift["title"],
                        "description": "Produktbundet presentkort. Giltigt i 12 månader från betalning.",
                    },
                },
            }
        ],
    )


async def _buyer_order(conn, order_id, user_id, *, lock=False):
    return await _one(
        conn,
        "SELECT o.*, g.status AS gift_status, g.checkout_started_at, g.checkout_parameters "
        "FROM app.orders o JOIN app.gift_cards g ON g.order_id=o.id "
        "WHERE g.card_number=1 AND o.id=%s AND o.user_id=%s AND g.buyer_user_id=o.user_id AND o.order_type::text='gift_card'"
        + (" FOR UPDATE OF o,g" if lock else ""),
        (order_id, user_id),
    )


async def create_checkout(user: Mapping, request):
    if not settings.gift_card_sales_enabled:
        raise GiftCardError("unavailable")
    await _require_storage()
    user_id = str(user["id"])
    # An accepted request is resumed even after December; never make a new order.
    async with transaction() as conn:
        existing = await _one(
            conn,
            "SELECT order_id FROM app.gift_cards WHERE buyer_user_id=%s AND request_id=%s",
            (user_id, request.request_id),
        )
    if not existing and not sales_open():
        raise GiftCardError("unavailable")
    _cipher()
    try:
        context = stripe_mode.resolve_stripe_context()
        client = await asyncio.to_thread(EducationStripeClient, context)
        customer_id = await stripe_customers.ensure_customer_id(user)
    except (stripe_mode.StripeConfigurationError, RuntimeError):
        raise GiftCardError("provider_unavailable", 503) from None
    async with transaction() as conn:
        await membership_support.lock_membership_subject(user_id, conn=conn)
        from .education_package_settlement_service import _validate_identity

        await _validate_identity(conn, user_id)
        prior = await _one(
            conn,
            "SELECT * FROM app.gift_cards WHERE buyer_user_id=%s AND request_id=%s",
            (user_id, request.request_id),
        )
        if prior:
            if (
                prior["kind"] != request.kind
                or prior["product_id"] != request.product_id
                or prior["terms_hash"] != request.terms_hash
            ):
                raise GiftCardError("request_conflict")
            order = await _buyer_order(conn, prior["order_id"], user_id, lock=True)
            gift = prior
        else:
            if not sales_open():
                raise GiftCardError("unavailable")
            terms = await _product_terms(request.kind, request.product_id, conn)
            if terms_hash(terms) != request.terms_hash:
                terms = trio_terms(terms)
                if not advent_offer() or terms_hash(terms) != request.terms_hash:
                    raise GiftCardError("terms_changed")
            order_id = str(uuid4())
            order = await _one(
                conn,
                """INSERT INTO app.orders
                (id,user_id,order_type,amount_cents,currency,status,stripe_customer_id,provider,
                 provider_customer_id,provider_environment,metadata)
                VALUES (%s,%s,'gift_card',%s,%s,'pending',%s,'stripe',%s,%s,%s) RETURNING *""",
                (
                    order_id,
                    user_id,
                    terms["amount_cents"],
                    terms["currency"],
                    customer_id,
                    customer_id,
                    client.environment,
                    Jsonb(
                        {
                            "checkout_type": "gift_card",
                            "terms_version": VERSION,
                            "terms_hash": request.terms_hash,
                        }
                    ),
                ),
            )
            for number in range(1, terms.get("card_quantity", 1) + 1):
                card = await _one(
                    conn,
                    """INSERT INTO app.gift_cards
                (order_id,buyer_user_id,request_id,kind,product_id,title,course_ids,course_slug,
                 included_membership_months,terms_hash,frozen_terms,status,card_number)
                VALUES (%s,%s,%s,%s,%s,%s,%s::uuid[],%s,%s,%s,%s,'pending',%s) RETURNING *""",
                    (
                        order_id,
                        user_id,
                        request.request_id if number == 1 else uuid4(),
                        request.kind,
                        terms["product_id"],
                        terms["title"],
                        terms["course_ids"],
                        terms["course_slug"],
                        terms["included_membership_months"],
                        request.terms_hash,
                        Jsonb(terms),
                        number,
                    ),
                )
                if number == 1:
                    gift = card
        if (
            not order
            or order["stripe_customer_id"] != customer_id
            or order["provider_environment"] != client.environment
        ):
            raise GiftCardError("review")
        if gift["status"] != "pending":
            return GiftCheckoutResponse(order_id=order["id"], status=gift["status"])
        if not gift.get("checkout_parameters"):
            params = checkout_parameters(order, gift)
            await conn.execute(
                "UPDATE app.gift_cards SET checkout_parameters=%s,checkout_started_at=clock_timestamp(),updated_at=clock_timestamp() WHERE order_id=%s",
                (Jsonb(params), order["id"]),
            )
        else:
            params = gift["checkout_parameters"]
            if not order.get("stripe_checkout_id") and now_utc() - gift[
                "checkout_started_at"
            ] > timedelta(hours=23):
                raise GiftCardError("review")
    # Provider work is outside SQL locks. The immutable payload and per-order
    # idempotency key make concurrent clicks and transport retries the same buy.
    try:
        if order.get("stripe_checkout_id"):
            session = (
                await asyncio.to_thread(
                    client.checkout_retrieve, order["stripe_checkout_id"]
                )
            ).data
        else:
            session = (
                await asyncio.to_thread(
                    client.checkout_create, params, "gift-card:" + str(order["id"])
                )
            ).data
    except Exception:
        raise GiftCardError("provider_unavailable", 502) from None
    validate_session_binding(order, gift, session)
    async with transaction() as conn:
        current = await _buyer_order(conn, order["id"], user_id, lock=True)
        if current["stripe_checkout_id"] not in (None, session["id"]):
            raise GiftCardError("review")
        await conn.execute(
            "UPDATE app.orders SET stripe_checkout_id=%s,provider_checkout_id=%s,updated_at=clock_timestamp() WHERE id=%s",
            (session["id"], session["id"], order["id"]),
        )
    if session.get("status") == "expired":
        raise GiftCardError("checkout_expired")
    if session.get("status") == "complete":
        return GiftCheckoutResponse(order_id=order["id"], status="pending")
    url = str(session.get("url") or "")
    parts = urlsplit(url)
    if (
        session.get("status") != "open"
        or parts.scheme != "https"
        or parts.hostname != "checkout.stripe.com"
        or parts.username
        or parts.password
    ):
        raise GiftCardError("provider_unavailable", 502)
    return GiftCheckoutResponse(
        order_id=order["id"], checkout_url=url, status="pending"
    )


def validate_session_binding(order, gift, session):
    meta = session.get("metadata") or {}
    if (
        session.get("object") != "checkout.session"
        or session.get("mode") != "payment"
        or session.get("subscription") is not None
        or type(session.get("livemode")) is not bool
        or session["livemode"] != (order["provider_environment"] == "live")
        or type(session.get("amount_total")) is not int
        or session["amount_total"] != order["amount_cents"]
        or session.get("currency") != order["currency"]
        or session.get("client_reference_id") != str(order["id"])
        or reference(session.get("customer")) != order["stripe_customer_id"]
        or meta.get("checkout_type") != "gift_card"
        or meta.get("terms_version") != VERSION
        or meta.get("order_id") != str(order["id"])
        or meta.get("user_id") != str(order["user_id"])
        or meta.get("terms_hash") != gift["terms_hash"]
        or not re.fullmatch(r"cs_[A-Za-z0-9_]+", str(session.get("id") or ""))
        or order.get("stripe_checkout_id") not in (None, session["id"])
    ):
        raise ValueError("Gift payment session does not match order")


def is_gift_session(session):
    return (session.get("metadata") or {}).get("checkout_type") == "gift_card"


async def handle_checkout_event(event, *, conn=None):
    session = event["data"]["object"]
    order_id = (session.get("metadata") or {}).get("order_id")
    try:
        order_id = str(UUID(str(order_id)))
    except ValueError:
        raise ValueError("Gift event has no order identity") from None
    async with transaction(conn) as active:
        order = await _one(
            active,
            "SELECT * FROM app.orders WHERE id=%s AND order_type::text='gift_card' FOR UPDATE",
            (order_id,),
        )
        gift = await _one(
            active,
            "SELECT * FROM app.gift_cards WHERE order_id=%s AND card_number=1 FOR UPDATE",
            (order_id,),
        )
        if not order or not gift:
            raise ValueError("Gift event order missing")
        validate_session_binding(order, gift, session)
        owner = await _one(
            active,
            "SELECT user_id FROM app.stripe_customers WHERE customer_id=%s",
            (order["stripe_customer_id"],),
        )
        if not owner or str(owner["user_id"]) != str(order["user_id"]):
            raise ValueError("Gift payment customer ownership mismatch")
        if event["type"] in (
            "checkout.session.expired",
            "checkout.session.async_payment_failed",
        ):
            if gift["status"] == "pending" and session.get("payment_status") != "paid":
                await active.execute(
                    "UPDATE app.gift_cards SET status='failed',updated_at=clock_timestamp() WHERE order_id=%s",
                    (order_id,),
                )
                await active.execute(
                    "UPDATE app.orders SET status='failed',stripe_checkout_id=%s,updated_at=clock_timestamp() WHERE id=%s AND status='pending'",
                    (session["id"], order_id),
                )
            return
        if event["type"] not in (
            "checkout.session.completed",
            "checkout.session.async_payment_succeeded",
        ):
            raise ValueError("Unsupported gift checkout event")
        if session.get("payment_status") == "unpaid":
            return
        payment = reference(session.get("payment_intent"))
        if (
            session.get("status") != "complete"
            or session.get("payment_status") != "paid"
            or not re.fullmatch(r"pi_[A-Za-z0-9]+", str(payment or ""))
            or type(event.get("created")) is not int
        ):
            raise ValueError("Gift payment is not proven paid")
        await payments.lock_special_offer_payment_reference(payment, conn=active)
        collision = await _one(
            active,
            "SELECT id FROM app.orders WHERE id<>%s AND (stripe_payment_intent=%s OR stripe_checkout_id=%s) LIMIT 1",
            (order_id, payment, session["id"]),
        )
        if collision or order.get("stripe_payment_intent") not in (None, payment):
            raise ValueError("Gift economic payment collision")
        prior = await _one(
            active,
            "SELECT * FROM app.payments WHERE provider='stripe' AND provider_reference=%s AND status='paid'",
            (payment,),
        )
        if prior and (
            str(prior["order_id"]) != order_id
            or prior["amount_cents"] != order["amount_cents"]
            or prior["currency"] != order["currency"]
            or prior["provider_environment"] != order["provider_environment"]
        ):
            raise ValueError("Gift recorded payment mismatch")
        if gift["status"] in ("issued", "redeemed"):
            if not prior:
                raise ValueError("Issued gift lacks paid evidence")
            return
        if gift["status"] not in ("pending", "refunded", "review"):
            raise ValueError("Gift payment conflicts with terminal state")
        if not prior:
            await payments.record_payment(
                order_id=order_id,
                provider="stripe",
                provider_reference=payment,
                status="paid",
                amount_cents=order["amount_cents"],
                currency=order["currency"],
                provider_environment=order["provider_environment"],
                provider_event_id=str(event["id"]),
                metadata={"terms_version": VERSION},
                payload=dict(session),
                conn=active,
            )
        # A provider-verified early refund creates a durable barrier before its
        # event is claimed. Record later paid truth without issuing a bearer
        # code or undoing a refund while webhook delivery order catches up.
        if gift["status"] in ("refunded", "review"):
            return
        await payments.mark_order_paid(
            order_id,
            payment_intent=payment,
            checkout_id=session["id"],
            customer_id=order["stripe_customer_id"],
            provider="stripe",
            provider_checkout_id=session["id"],
            provider_payment_reference=payment,
            provider_customer_id=order["stripe_customer_id"],
            provider_environment=order["provider_environment"],
            conn=active,
        )
        issued_at = datetime.fromtimestamp(event["created"], timezone.utc)
        for number in range(
            1, gift.get("frozen_terms", {}).get("card_quantity", 1) + 1
        ):
            digest, ciphertext = mint_code()
            await active.execute(
                """UPDATE app.gift_cards SET status='issued',code_hash=%s,code_ciphertext=%s,
            issued_at=%s,expires_at=%s,updated_at=clock_timestamp() WHERE order_id=%s AND card_number=%s""",
                (
                    digest,
                    ciphertext,
                    issued_at,
                    add_calendar_months_utc(issued_at, 12),
                    order_id,
                    number,
                ),
            )
        await active.execute(
            """INSERT INTO app.gift_card_mail (order_id,card_number,destination)
               SELECT %s,0,email FROM auth.users WHERE id=%s AND email IS NOT NULL
               ON CONFLICT DO NOTHING""",
            (order_id, order["user_id"]),
        )


async def read_order(order_id, user_id):
    await _require_storage()
    async with transaction() as conn:
        row = await _one(
            conn,
            """SELECT g.*,o.amount_cents,o.currency,o.status AS order_status,
            app.gift_card_exact_payment(o.id) AS payment_verified,
            (SELECT jsonb_agg(jsonb_build_object('number',c.card_number,'status',c.status,
                'ciphertext',c.code_ciphertext,'email_state',m.state) ORDER BY c.card_number)
             FROM app.gift_cards c LEFT JOIN app.gift_card_mail m USING(order_id,card_number)
             WHERE c.order_id=o.id) AS delivery_cards,
            (SELECT state FROM app.gift_card_mail WHERE order_id=o.id AND card_number=0) AS buyer_email_state
            FROM app.gift_cards g JOIN app.orders o ON o.id=g.order_id
            WHERE g.card_number=1 AND g.order_id=%s AND g.buyer_user_id=%s AND o.user_id=g.buyer_user_id""",
            (order_id, user_id),
        )
    if not row:
        raise GiftCardError("not_found", 404)
    cards = []
    for item in row["delivery_cards"]:
        status = item["status"]
        code = None
        if status == "issued":
            if not row["payment_verified"] or row["order_status"] != "paid":
                status = "review"
            elif row["expires_at"] <= now_utc():
                status = "expired"
            else:
                try:
                    code = (
                        _cipher()
                        .decrypt(item["ciphertext"].encode("ascii"))
                        .decode("ascii")
                    )
                except (InvalidToken, ValueError, UnicodeError, TypeError):
                    raise GiftCardError("review") from None
        cards.append(
            dict(
                number=item["number"],
                status=status,
                code=code,
                email_state=item["email_state"],
            )
        )
    # Legacy clients can display one available code. Updated clients show each card.
    representative = next(
        (card for card in cards if card["status"] == "issued"), cards[0]
    )
    return GiftOrderResponse(
        order_id=order_id,
        status=representative["status"],
        cards=cards,
        buyer_email_state=row["buyer_email_state"],
        title=row["title"],
        amount_cents=row["amount_cents"],
        currency=row["currency"],
        included_membership_months=row["included_membership_months"],
        expires_at=row["expires_at"],
        code=representative["code"],
    )


async def list_orders(user_id, *, limit=50, before=None):
    await _require_storage()
    async with transaction() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                """SELECT g.order_id,g.title,CASE WHEN EXISTS (
                SELECT 1 FROM app.gift_cards c WHERE c.order_id=g.order_id AND c.status='issued')
                THEN 'issued' ELSE g.status END AS status,o.amount_cents,o.currency,g.expires_at
                FROM app.gift_cards g JOIN app.orders o ON o.id=g.order_id
                WHERE g.card_number=1 AND g.buyer_user_id=%s AND o.user_id=g.buyer_user_id
                AND (%s::uuid IS NULL OR (g.created_at,g.order_id) < (
                    SELECT prior.created_at,prior.order_id FROM app.gift_cards prior
                    WHERE prior.order_id=%s AND prior.card_number=1 AND prior.buyer_user_id=g.buyer_user_id))
                ORDER BY g.created_at DESC,g.order_id DESC LIMIT %s""",
                (user_id, before, before, limit),
            )
            rows = [dict(row) for row in await cur.fetchall()]
    for row in rows:
        if row["status"] == "issued" and row["expires_at"] <= now_utc():
            row["status"] = "expired"
    return {"orders": rows}


async def capture_early_refund(payload, context):
    """Persist a verified early-refund barrier before claiming its webhook.

    Provider reads precede the webhook event lock. Metadata is only a locator;
    the complete paid Checkout binding is still checked against the local order.
    """
    payment = reference(payload.get("payment_intent"))
    if not isinstance(payment, str) or not payment.startswith("pi_"):
        return
    if not await _storage_ready():
        return
    async with transaction() as conn:
        candidate = await _one(
            conn,
            "SELECT id FROM app.orders WHERE order_type::text='gift_card' AND status='pending' LIMIT 1",
        )
    if not candidate:
        return
    client = await asyncio.to_thread(EducationStripeClient, context)
    sessions = await asyncio.to_thread(client.checkouts_for_payment_intent, payment)
    for session in sessions:
        if not is_gift_session(session):
            continue
        order_id = (session.get("metadata") or {}).get("order_id")
        try:
            order_id = str(UUID(str(order_id)))
        except ValueError:
            raise ValueError("Gift refund order identity invalid") from None
        async with transaction() as conn:
            order = await _one(
                conn,
                "SELECT * FROM app.orders WHERE id=%s AND order_type::text='gift_card'",
                (order_id,),
            )
            gift = await _one(
                conn,
                "SELECT * FROM app.gift_cards WHERE order_id=%s AND card_number=1",
                (order_id,),
            )
        if not order or not gift:
            raise ValueError("Gift refund order missing")
        validate_session_binding(order, gift, session)
        if reference(session.get("payment_intent")) != payment:
            raise ValueError("Gift refund payment mismatch")
        snapshot = await asyncio.to_thread(client.refund_snapshot, payload["id"])
        from .education_package_refund_service import validate_original_charge_refunds

        refunds, _ = validate_original_charge_refunds(
            order,
            payload,
            snapshot,
            payment=payment,
            environment=order["provider_environment"],
        )
        if refunds:
            async with transaction() as conn:
                locked = await _one(
                    conn, "SELECT * FROM app.orders WHERE id=%s FOR UPDATE", (order_id,)
                )
                current = await _one(
                    conn,
                    "SELECT * FROM app.gift_cards WHERE order_id=%s AND card_number=1 FOR UPDATE",
                    (order_id,),
                )
                validate_session_binding(locked, current, session)
                if locked.get("stripe_payment_intent") not in (None, payment):
                    raise ValueError("Gift refund payment changed")
                await conn.execute(
                    """UPDATE app.orders SET stripe_payment_intent=%s,provider_payment_reference=%s,
                    stripe_checkout_id=%s,provider_checkout_id=%s,updated_at=clock_timestamp() WHERE id=%s""",
                    (payment, payment, session["id"], session["id"], order_id),
                )
                if current["status"] not in ("refunded", "review"):
                    await conn.execute(
                        "UPDATE app.gift_cards SET status='review',updated_at=clock_timestamp() WHERE order_id=%s",
                        (order_id,),
                    )
        return snapshot


async def redeem(code, user_id):
    digest = code_hash(code)
    await _require_storage()
    try:
        async with transaction() as conn:
            preview = await _one(
                conn,
                "SELECT course_ids FROM app.gift_cards WHERE code_hash=%s",
                (digest,),
            )
            if not preview:
                raise GiftCardError("invalid", 404)
            await course_achievements.prepare_mutation(
                conn=conn, subject_ids=[user_id], course_ids=preview["course_ids"]
            )
            await membership_support.lock_membership_subject(user_id, conn=conn)
            gift = await _one(
                conn,
                "SELECT * FROM app.lock_gift_card_for_redemption(%s,%s::uuid)",
                (digest, user_id),
            )
            if not gift:
                raise GiftCardError("invalid", 404)
            if gift["status"] == "redeemed":
                return _redeemed(gift)
            async with conn.cursor(row_factory=dict_row) as cur:
                await cur.execute(
                    "SELECT course_id,id FROM app.course_enrollments WHERE user_id=%s AND course_id=ANY(%s::uuid[])",
                    (user_id, gift["course_ids"]),
                )
                existing = {
                    str(row["course_id"]): row["id"] for row in await cur.fetchall()
                }
            if len(existing) == len(gift["course_ids"]):
                raise GiftCardError("already_owned")
            now = await membership_support.read_decision_clock(conn=conn)
            credit_id = None
            if gift["included_membership_months"]:
                credit_id = await _grant_membership(conn, gift, user_id, now)
            for course_id in gift["course_ids"]:
                old = existing.get(str(course_id))
                if old:
                    enrollment_id = old
                else:
                    enrollment = await _one(
                        conn,
                        """SELECT * FROM app.canonical_create_course_enrollment(
                        %s::uuid,%s::uuid,%s::uuid,'purchase'::app.course_enrollment_source,%s::timestamptz,
                        'explicit'::app.course_enrollment_origin)""",
                        (str(uuid4()), user_id, course_id, now),
                    )
                    enrollment_id = enrollment["id"]
                await conn.execute(
                    """INSERT INTO app.gift_card_course_grants
                    (order_id,card_number,recipient_user_id,course_id,enrollment_id,created) VALUES (%s,%s,%s,%s,%s,%s)""",
                    (
                        gift["order_id"],
                        gift["card_number"],
                        user_id,
                        course_id,
                        enrollment_id,
                        old is None,
                    ),
                )
            receipt = {
                "version": VERSION,
                "order_id": str(gift["order_id"]),
                "recipient_user_id": user_id,
                "course_ids": [str(x) for x in gift["course_ids"]],
                "membership_credit_id": credit_id,
                "redeemed_at": now.isoformat(),
            }
            await conn.execute(
                """UPDATE app.gift_cards SET status='redeemed',recipient_user_id=%s,redeemed_at=%s,
                membership_credit_id=%s,redemption_receipt=%s,updated_at=clock_timestamp() WHERE order_id=%s AND card_number=%s""",
                (
                    user_id,
                    now,
                    credit_id,
                    Jsonb(receipt),
                    gift["order_id"],
                    gift["card_number"],
                ),
            )
            return _redeemed(gift)
    except pg_errors.RaiseException as exc:
        # Never echo SQL diagnostics or submitted codes into client responses.
        reason = str(exc).splitlines()[0]
        aliases = {
            "gift_card_expired": "expired",
            "gift_card_already_redeemed": "already_redeemed",
        }
        raise GiftCardError(aliases.get(reason, "invalid")) from None


def _redeemed(gift):
    """What the recipient just received, so the client can say it exactly."""
    return GiftRedeemResponse(
        title=gift["title"],
        course_slug=gift["course_slug"],
        kind=gift["kind"],
        included_membership_months=gift["included_membership_months"],
    )


async def _grant_membership(conn, gift, user_id, now):
    from .education_billing_followup_service import (
        legacy_coverage_details,
        verify_local_owner,
    )
    from .education_membership_billing_service import BillingReview

    member = await memberships.get_membership(user_id, conn=conn)
    relation = await registry.open_for_user(conn, user_id)
    coverage, issues, _, _ = await legacy_coverage_details(conn, user_id, member)
    customer = (member or {}).get("provider_customer_id")
    if issues:
        raise GiftCardError("membership_review")
    if (member or {}).get("provider_subscription_id") and not relation:
        raise GiftCardError("membership_review")
    if relation:
        try:
            await verify_local_owner(
                conn,
                user_id=user_id,
                customer_id=relation["provider_customer_id"],
                relation=relation,
                member=member,
            )
        except BillingReview:
            raise GiftCardError("membership_review") from None
        if relation["state"] in ("pending", "unknown", "manual_review"):
            raise GiftCardError("membership_review")
    credit, created = await credits.grant(
        conn,
        user_id=user_id,
        order_id=gift["order_id"],
        months=gift["included_membership_months"],
        fulfilled_at=now,
        source_event_id=f"gift-redemption:{gift['order_id']}:{gift['card_number']}",
        gift_card_number=gift["card_number"] if gift["card_number"] > 1 else None,
        other_verified_coverage=coverage,
    )
    if not created:
        raise ValueError("Gift credit exists without atomic redemption")
    unlimited = bool(
        member
        and member.get("source") in ("coupon", "invitation", "teacher_manual_grant")
        and member.get("expires_at") is None
        and member.get("status") == "active"
    )
    if not unlimited:
        previous = member or {}
        canceled = bool(
            previous.get("status") == "canceled" or previous.get("canceled_at")
        )
        await memberships.upsert_membership_record(
            user_id,
            source=previous.get("source")
            if previous.get("provider_subscription_id")
            else "purchase",
            status="canceled" if canceled else "active",
            effective_at=min(previous.get("effective_at") or now, now),
            expires_at=credit.period.end,
            canceled_at=previous.get("canceled_at"),
            ended_at=None,
            provider=previous.get("provider"),
            provider_customer_id=customer,
            provider_subscription_id=previous.get("provider_subscription_id"),
            conn=conn,
        )
    if relation:
        await billing_operations.enqueue_credit_change(
            conn,
            relation=relation,
            user_id=user_id,
            credit_id=credit.id,
            entitlement_end=credit.period.end,
        )
    return credit.id


async def apply_refund(order, payload, snapshot, *, event_id, conn):
    from .education_package_refund_service import validate_original_charge_refunds

    refunds, environment = validate_original_charge_refunds(
        order,
        payload,
        snapshot,
        payment=order["stripe_payment_intent"],
        environment=order["provider_environment"],
    )
    if not refunds:
        return
    order = await _one(
        conn, "SELECT * FROM app.orders WHERE id=%s FOR UPDATE", (order["id"],)
    )
    for refund in refunds:
        await payments.record_verified_stripe_refund(
            conn,
            order=order,
            refund=refund,
            environment=environment,
            event_id=event_id,
            terms_version=VERSION,
            payment_intent=order["stripe_payment_intent"],
        )
    total = sum(r["amount"] for r in refunds)
    # Any proven refund blocks a bearer code. Already delivered rights require
    # source-specific review; never erase unrelated recipient enrollments.
    await conn.execute(
        """UPDATE app.gift_cards SET status=CASE
             WHEN %s AND NOT EXISTS (SELECT 1 FROM app.gift_cards c WHERE c.order_id=%s AND c.recipient_user_id IS NOT NULL) THEN 'refunded' ELSE 'review' END,
           updated_at=clock_timestamp() WHERE order_id=%s""",
        (total == order["amount_cents"], order["id"], order["id"]),
    )
    if total == order["amount_cents"]:
        await conn.execute(
            "UPDATE app.orders SET status='refunded',updated_at=clock_timestamp() WHERE id=%s",
            (order["id"],),
        )
