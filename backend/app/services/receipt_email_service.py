
from __future__ import annotations

import logging
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Mapping

from psycopg.rows import dict_row

from ..config import settings
from . import email_service, notification_service
from .receipt_email_renderer import (
    ReceiptFacts,
    SellerIdentity,
    render_receipt_email,
    vat_breakdown,
)

logger = logging.getLogger(__name__)

RECEIPT_NOTIFICATION_TYPE = "purchase"
# The providers whose payment rows carry the order data a receipt needs.
RECEIPT_PROVIDERS: tuple[str, ...] = ("stripe",)
MAX_DELIVERY_ATTEMPTS = 5

REASON_PROVIDER_UNSUPPORTED = "receipt_provider_unsupported"
REASON_PAYMENT_MISSING = "receipt_payment_missing"
REASON_PAYMENT_IDENTITY_MISSING = "receipt_payment_identity_missing"
REASON_SELLER_IDENTITY_MISSING = "receipt_seller_identity_missing"
REASON_VAT_RATE_MISSING = "receipt_vat_rate_missing"
REASON_CONSENT_DENIED = "consent_denied"
REASON_ACCOUNT_INACTIVE = "account_inactive"
REASON_ADDRESS_MISSING = "recipient_email_missing"

_INTERVAL_WORDS = {"month": "månadsvis", "year": "årsvis"}


def receipt_dedup_key(payment_id: str) -> str:
    return f"purchase:payment:{payment_id}"


def seller_identity() -> SellerIdentity | None:
    """The configured seller block, or None while any legal fact is missing."""
    legal_name = str(settings.receipt_seller_legal_name or "").strip()
    org_number = str(settings.receipt_seller_org_number or "").strip()
    vat_number = str(settings.receipt_seller_vat_number or "").strip()
    if not (legal_name and org_number and vat_number):
        return None
    address = str(settings.receipt_seller_address or "")
    lines = tuple(part.strip() for part in address.split("|") if part.strip())
    return SellerIdentity(
        legal_name=legal_name,
        org_number=org_number,
        vat_number=vat_number,
        address_lines=lines,
    )


def vat_rate_percent() -> Decimal | None:
    rate = settings.receipt_vat_rate_percent
    if rate is None:
        return None
    return Decimal(rate)


def _occasion(raw_payload: Any) -> str:
    if isinstance(raw_payload, Mapping) and raw_payload.get("object") == "invoice":
        if raw_payload.get("billing_reason") == "subscription_cycle":
            return "renewal"
    return "purchase"


def _product_id(order: Mapping[str, Any]) -> str:
    for key in ("course_id", "bundle_id", "special_offer_id"):
        value = order.get(key)
        if value:
            return str(value)
    order_type = str(order.get("order_type") or "").strip()
    return "membership" if order_type == "subscription" else order_type


async def queue_receipt_for_payment(
    payment: Mapping[str, Any],
    *,
    conn: Any,
) -> notification_service.NotificationCreateResult | None:
    """Queue the receipt for one freshly written payment row, or None when
    the row is not a paid Stripe payment. Runs inside the caller's
    transaction: a settlement that rolls back takes its receipt with it."""
    if str(payment.get("status") or "") != "paid":
        return None
    if str(payment.get("provider") or "") not in RECEIPT_PROVIDERS:
        return None
    amount = int(payment.get("amount_cents") or 0)
    if amount <= 0:
        return None
    payment_id = str(payment.get("id") or "").strip()
    order_id = str(payment.get("order_id") or "").strip()
    if not payment_id or not order_id:
        raise ValueError("receipt requires the payment and order identity")
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            """
            select user_id::text as user_id,
                   course_id::text as course_id,
                   bundle_id::text as bundle_id,
                   special_offer_id::text as special_offer_id,
                   order_type::text as order_type
              from app.orders
             where id = %s::uuid
             limit 1
            """,
            (order_id,),
        )
        order = await cur.fetchone()
    if order is None:
        raise ValueError("receipt payment names an order that does not exist")
    if order["order_type"]=="own_session":
        # The immutable contractual receipt is issued with verified booking conversion.
        return None
    payload = {
        "product_id": _product_id(order),
        "amount": amount,
        "currency": str(payment.get("currency") or "sek").lower(),
        "order_id": order_id,
        "payment_id": payment_id,
        "occasion": _occasion(payment.get("raw_payload")),
    }
    return await notification_service.create_notification(
        str(order["user_id"]),
        RECEIPT_NOTIFICATION_TYPE,
        payload,
        receipt_dedup_key(payment_id),
        conn=conn,
    )


def _to_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return datetime.fromtimestamp(value, tz=timezone.utc)
    return None


def _invoice_period(raw_payload: Any) -> tuple[datetime | None, datetime | None]:
    if not isinstance(raw_payload, Mapping) or raw_payload.get("object") != "invoice":
        return None, None
    lines = raw_payload.get("lines")
    data = lines.get("data") if isinstance(lines, Mapping) else None
    if not isinstance(data, list) or not data or not isinstance(data[0], Mapping):
        return None, None
    period = data[0].get("period") or {}
    if not isinstance(period, Mapping):
        return None, None
    return _to_datetime(period.get("start")), _to_datetime(period.get("end"))


def _payment_method(raw_payload: Any) -> str:
    if isinstance(raw_payload, Mapping):
        types = raw_payload.get("payment_method_types")
        if isinstance(types, list) and types == ["card"]:
            return "Kort via Stripe"
    return "Stripe"


async def _product_lines(cur: Any, order: Mapping[str, Any]) -> tuple[str, tuple[str, ...]]:
    """`(title, detail lines)` for what the order names — read, never guessed."""
    order_type = str(order.get("order_type") or "")
    if order.get("course_id"):
        await cur.execute(
            "select title from app.courses where id = %s::uuid", (order["course_id"],)
        )
        row = await cur.fetchone()
        return (str(row["title"]) if row else "Kurs", ())
    if order.get("bundle_id"):
        await cur.execute(
            "select title from app.course_bundles where id = %s::uuid",
            (order["bundle_id"],),
        )
        bundle = await cur.fetchone()
        await cur.execute(
            """
            select c.title
              from app.course_bundle_courses as bc
              join app.courses as c on c.id = bc.course_id
             where bc.bundle_id = %s::uuid
             order by c.title
            """,
            (order["bundle_id"],),
        )
        courses = tuple(str(row["title"]) for row in await cur.fetchall())
        return (str(bundle["title"]) if bundle else "Kurspaket", courses)
    if order.get("special_offer_id"):
        await cur.execute(
            "select product_title from app.special_offers where id = %s::uuid",
            (order["special_offer_id"],),
        )
        row = await cur.fetchone()
        title = str((row or {}).get("product_title") or "").strip() or "Paket"
        return (title, ())
    if order_type == "subscription":
        metadata = order.get("metadata") or {}
        interval = str(metadata.get("interval") or "").strip() if isinstance(metadata, Mapping) else ""
        word = _INTERVAL_WORDS.get(interval)
        return (f"Medlemskap i Aveli, {word}" if word else "Medlemskap i Aveli", ())
    return (order_type or "Köp", ())


async def _membership_period(
    cur: Any, *, user_id: str, subscription_id: str | None
) -> tuple[datetime | None, datetime | None]:
    if not subscription_id:
        return None, None
    await cur.execute(
        """
        select effective_at, expires_at
          from app.memberships
         where user_id = %s::uuid and provider_subscription_id = %s
         limit 1
        """,
        (user_id, subscription_id),
    )
    row = await cur.fetchone()
    if not row:
        return None, None
    return _to_datetime(row.get("effective_at")), _to_datetime(row.get("expires_at"))


async def load_receipt_facts(
    cur: Any,
    *,
    payment_id: str,
    user_id: str,
    seller: SellerIdentity,
    rate: Decimal,
) -> ReceiptFacts | tuple[str, str]:
    """The letter's facts from the rows, or `(status, reason)` when they are
    not there. `cur` is a `dict_row` cursor."""
    await cur.execute(
        """
        select p.id::text as payment_id,
               p.provider,
               p.provider_reference,
               p.status::text as status,
               p.amount_cents,
               p.currency,
               p.raw_payload,
               p.created_at,
               o.id::text as order_id,
               o.user_id::text as user_id,
               o.course_id::text as course_id,
               o.bundle_id::text as bundle_id,
               o.special_offer_id::text as special_offer_id,
               o.order_type::text as order_type,
               o.stripe_subscription_id,
               o.metadata,
               u.email,
               pr.display_name
          from app.payments as p
          join app.orders as o on o.id = p.order_id
          join auth.users as u on u.id = o.user_id
          left join app.profiles as pr on pr.user_id = o.user_id
         where p.id = %s::uuid
         limit 1
        """,
        (payment_id,),
    )
    row = await cur.fetchone()
    if row is None or str(row["user_id"]) != user_id:
        return "suppressed", REASON_PAYMENT_MISSING
    if row["status"] != "paid":
        return "suppressed", REASON_PAYMENT_MISSING
    if str(row["provider"]) not in RECEIPT_PROVIDERS:
        return "suppressed", REASON_PROVIDER_UNSUPPORTED
    address = str(row.get("email") or "").strip()
    if not address:
        return "failed", REASON_ADDRESS_MISSING
    total = int(row["amount_cents"])
    net, vat = vat_breakdown(total, rate)
    title, lines = await _product_lines(cur, row)
    raw_payload = row.get("raw_payload")
    period_start, period_end = _invoice_period(raw_payload)
    if period_start is None and row["order_type"] == "subscription":
        period_start, period_end = await _membership_period(
            cur, user_id=user_id, subscription_id=row.get("stripe_subscription_id")
        )
    paid_at = _to_datetime(row.get("created_at")) or datetime.now(timezone.utc)
    return ReceiptFacts(
        receipt_number=str(row["payment_id"]),
        paid_at=paid_at,
        buyer_name=row.get("display_name"),
        buyer_email=address,
        product_title=title,
        product_lines=lines,
        occasion=_occasion(raw_payload),
        period_start=period_start,
        period_end=period_end,
        payment_method=_payment_method(raw_payload),
        payment_reference=str(row.get("provider_reference") or row["payment_id"]),
        total_cents=total,
        currency=str(row["currency"]),
        vat_rate_percent=rate,
        vat_cents=vat,
        net_cents=net,
        seller=seller,
    )


async def deliver_email_for_notification(
    cur: Any,
    delivery: Mapping[str, Any],
) -> tuple[str, str | None]:
    """Compose and hand off one receipt; the dispatcher's status vocabulary."""
    payload = delivery.get("payload_json")
    payload = payload if isinstance(payload, Mapping) else {}
    payment_id = str(payload.get("payment_id") or "").strip()
    if not payment_id:
        # A `purchase` notification from before receipts existed, or a
        # membership activated without a charge: there is no payment to
        # receipt, and the letter is never invented.
        return "suppressed", REASON_PAYMENT_IDENTITY_MISSING
    user_id = str(delivery["user_id"])
    await cur.execute(
        "select deletion_state::text as deletion_state from app.auth_subjects where user_id = %s::uuid",
        (user_id,),
    )
    subject = await cur.fetchone()
    if not subject or subject["deletion_state"] != "active":
        return "suppressed", REASON_ACCOUNT_INACTIVE
    channels = await notification_service.resolve_notification_channels(
        RECEIPT_NOTIFICATION_TYPE, user_id, conn=cur.connection,
    )
    if "email" not in channels:
        return "suppressed", REASON_CONSENT_DENIED
    seller = seller_identity()
    if seller is None:
        logger.error(
            "RECEIPT_EMAIL_SELLER_IDENTITY_MISSING",
            extra={"delivery_id": str(delivery.get("delivery_id"))},
        )
        return "composition_refused", REASON_SELLER_IDENTITY_MISSING
    rate = vat_rate_percent()
    if rate is None:
        logger.error(
            "RECEIPT_EMAIL_VAT_RATE_MISSING",
            extra={"delivery_id": str(delivery.get("delivery_id"))},
        )
        return "composition_refused", REASON_VAT_RATE_MISSING
    facts = await load_receipt_facts(
        cur, payment_id=payment_id, user_id=user_id, seller=seller, rate=rate,
    )
    if not isinstance(facts, ReceiptFacts):
        return facts
    rendered = render_receipt_email(
        facts, logo_url=email_service.resolve_email_logo_url(),
    )
    try:
        result = await email_service.send_email(
            conn=getattr(cur, "connection", None),
            to_email=facts.buyer_email,
            subject=rendered.subject,
            text_body=rendered.text_body,
            html_body=rendered.html_body,
            required=True,
            idempotency_key=f"notification-delivery:{delivery['delivery_id']}",
        )
    except email_service.EmailRecipientOptedOut as exc:
        return "suppressed", exc.code
    except email_service.EmailServiceError as exc:
        status = (
            "failed"
            if int(delivery.get("attempts") or 0) + 1 >= MAX_DELIVERY_ATTEMPTS
            else "pending"
        )
        return status, exc.code
    if result.mode != "sent":
        return "failed", "receipt_email_not_sent"
    logger.info(
        "RECEIPT_EMAIL_SENT",
        extra={
            "delivery_id": str(delivery["delivery_id"]),
            "payment_id": payment_id,
            "provider_message_id": result.provider_message_id,
        },
    )
    return "sent", None


__all__ = [
    "MAX_DELIVERY_ATTEMPTS",
    "RECEIPT_NOTIFICATION_TYPE",
    "RECEIPT_PROVIDERS",
    "deliver_email_for_notification",
    "load_receipt_facts",
    "queue_receipt_for_payment",
    "receipt_dedup_key",
    "seller_identity",
    "vat_breakdown",
    "vat_rate_percent",
]
