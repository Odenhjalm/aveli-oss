
from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Mapping

from psycopg.rows import dict_row

from ..config import settings
from ..db import pool
from ..repositories import membership_support
from ..repositories import payments as payments_repo
from . import email_service, notification_service
from .email_renderer import RenderedEmail, render_membership_payment_failed_email
from .swedish_time import format_swedish_date_with_year
from .text_catalog_service import resolve_membership_payment_failed_email_text

logger = logging.getLogger(__name__)

PAYMENT_FAILED_EMAIL_STEP = "membership_payment_failed_email"
PAYMENT_FAILED_EMAIL_KIND_FIRST = "first"
LOG_EVENT_SENT = "MEMBERSHIP_PAYMENT_FAILED_EMAIL_SENT"
LOG_EVENT_SKIPPED = "MEMBERSHIP_PAYMENT_FAILED_EMAIL_SKIPPED"
LOG_EVENT_NO_RECIPIENT = "MEMBERSHIP_PAYMENT_FAILED_EMAIL_NO_RECIPIENT"
LOG_EVENT_FAILED = "MEMBERSHIP_PAYMENT_FAILED_EMAIL_FAILED"

_NOTIFIED_STATUS = "past_due"

_RECIPIENT_QUERY = """
    select m.user_id::text as user_id,
           m.status::text as status,
           m.source::text as source,
           m.expires_at,
           u.email as email,
           p.display_name as display_name
      from app.memberships as m
      left join auth.users as u
        on u.id = m.user_id
      left join app.profiles as p
        on p.user_id = m.user_id
     where m.provider_subscription_id = %s
     limit 2
"""

_ALREADY_SENT_QUERY = """
    select 1
      from app.billing_logs
     where user_id = %s::uuid
       and step = %s
       and info ->> 'invoice_id' = %s
       and info ->> 'kind' = %s
     limit 1
"""


def invoice_lock_key(invoice_id: str) -> int:
    """Serialize concurrent webhooks for the same invoice."""
    return int.from_bytes(
        hashlib.blake2b(
            invoice_id.encode("utf-8"), digest_size=8, person=b"aveli-payfail"
        ).digest(),
        byteorder="big",
        signed=True,
    )


def _text(value: Any) -> str | None:
    normalized = str(value or "").strip()
    return normalized or None


def invoice_subscription_id(invoice: Mapping[str, Any]) -> str | None:
    """Read the subscription from either the current parent.subscription_details or the legacy subscription field."""
    parent = invoice.get("parent")
    if isinstance(parent, Mapping):
        details = parent.get("subscription_details")
        if isinstance(details, Mapping):
            subscription = details.get("subscription")
            if isinstance(subscription, Mapping):
                subscription = subscription.get("id")
            if _text(subscription):
                return _text(subscription)
    subscription = invoice.get("subscription")
    if isinstance(subscription, Mapping):
        subscription = subscription.get("id")
    return _text(subscription)


def format_amount(amount_minor: int, currency: str | None) -> str:
    """Format SEK with a decimal comma for fractional amounts."""
    value = (Decimal(int(amount_minor)) / Decimal(100)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    if value == value.to_integral_value():
        number = f"{int(value):,}".replace(",", " ")
    else:
        whole, fraction = f"{value:.2f}".split(".")
        number = f"{int(whole):,}".replace(",", " ") + f",{fraction}"
    normalized_currency = str(currency or "sek").strip().lower()
    unit = "kr" if normalized_currency == "sek" else normalized_currency.upper()
    return f"{number} {unit}"


def _portal_login_url() -> str | None:
    value = _text(settings.stripe_customer_portal_login_url)
    if value is None or not value.startswith("https://"):
        return None
    return value


def render_letter(
    *,
    learner_name: str | None,
    amount_due: int,
    currency: str | None,
    access_until: datetime,
    invoice_url: str,
    portal_login_url: str | None,
) -> RenderedEmail:

    def _resolve(text_id: str, **args: str) -> str:
        return resolve_membership_payment_failed_email_text(
            text_id=f"membership_payment_failed_email.{text_id}",
            message_args=args,
        )

    portal_url = _text(portal_login_url)
    return render_membership_payment_failed_email(
        subject=_resolve("subject"),
        heading=_resolve("heading", namn=str(learner_name or "").strip()),
        paragraph_primary=_resolve(
            "paragraph_primary",
            belopp=format_amount(amount_due, currency),
            datum=format_swedish_date_with_year(access_until),
        ),
        paragraph_secondary=_resolve("paragraph_secondary"),
        cta_label=_resolve("cta_label"),
        invoice_url=invoice_url,
        support_line=_resolve("support_line"),
        footer_signature=_resolve("footer_signature"),
        logo_url=email_service.resolve_email_logo_url(),
        portal_line=_resolve("portal_line") if portal_url else None,
        portal_link_label=_resolve("portal_link_label") if portal_url else None,
        portal_url=portal_url,
    )


def _as_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    return None


def _skip(reason: str, invoice_id: str | None) -> str:
    logger.info(
        LOG_EVENT_SKIPPED,
        extra={"reason": reason, "invoice_id": invoice_id},
    )
    return reason


async def notify_invoice_payment_failed(
    invoice: Mapping[str, Any],
    *,
    now: datetime | None = None,
) -> str:
    """Send a declined renewal email at most once per invoice and return the outcome."""
    invoice_id = _text(invoice.get("id"))
    if not settings.membership_payment_failed_email_enabled:
        return "disabled"
    if invoice_id is None:
        return _skip("invoice_without_id", None)
    if _text(invoice.get("billing_reason")) != "subscription_cycle":
        return _skip("not_a_renewal", invoice_id)
    amount_due = invoice.get("amount_due")
    if isinstance(amount_due, bool) or not isinstance(amount_due, int) or amount_due <= 0:
        return _skip("nothing_due", invoice_id)
    if _text(invoice.get("status")) not in (None, "open"):
        return _skip("invoice_not_open", invoice_id)
    if invoice.get("next_payment_attempt") in (None, ""):
        return _skip("no_further_attempt", invoice_id)
    subscription_id = invoice_subscription_id(invoice)
    if subscription_id is None:
        return _skip("invoice_without_subscription", invoice_id)
    invoice_url = _text(invoice.get("hosted_invoice_url"))
    if invoice_url is None or not invoice_url.startswith("https://"):
        logger.error(
            LOG_EVENT_FAILED,
            extra={"reason": "invoice_without_hosted_url", "invoice_id": invoice_id},
        )
        return "invoice_without_hosted_url"

    moment = now or datetime.now(timezone.utc)
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.transaction():
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    "SELECT pg_advisory_xact_lock(%s::bigint)",
                    (invoice_lock_key(invoice_id),),
                )
                await cur.execute(_RECIPIENT_QUERY, (subscription_id,))
                rows = await cur.fetchall()
                if len(rows) != 1:
                    return _skip(
                        "no_membership_for_subscription"
                        if not rows
                        else "subscription_on_several_memberships",
                        invoice_id,
                    )
                row = dict(rows[0])
                if str(row.get("source") or "") != "purchase":
                    return _skip("not_a_purchase_membership", invoice_id)
                if str(row.get("status") or "") != _NOTIFIED_STATUS:
                    return _skip("membership_not_renewing", invoice_id)
                access_until = _as_datetime(row.get("expires_at"))
                if access_until is None or access_until <= moment:
                    return _skip("no_access_period_left", invoice_id)
                email = _text(row.get("email"))
                if email is None:
                    logger.error(
                        LOG_EVENT_NO_RECIPIENT,
                        extra={
                            "invoice_id": invoice_id,
                            "subscription_id": subscription_id,
                        },
                    )
                    return "no_recipient"
                user_id = str(row["user_id"])
                if (
                    await payments_repo.get_payment_by_provider_invoice(
                        "stripe", invoice_id, status="paid", conn=conn
                    )
                    is not None
                ):
                    return _skip("invoice_already_paid", invoice_id)
                if "email" not in await notification_service.resolve_notification_channels(
                    "purchase", user_id, conn=conn
                ):
                    return _skip("email_consent_denied", invoice_id)
                await cur.execute(
                    _ALREADY_SENT_QUERY,
                    (
                        user_id,
                        PAYMENT_FAILED_EMAIL_STEP,
                        invoice_id,
                        PAYMENT_FAILED_EMAIL_KIND_FIRST,
                    ),
                )
                if await cur.fetchone() is not None:
                    return _skip("already_sent", invoice_id)

            rendered = render_letter(
                learner_name=_text(row.get("display_name")),
                amount_due=amount_due,
                currency=_text(invoice.get("currency")),
                access_until=access_until,
                invoice_url=invoice_url,
                portal_login_url=_portal_login_url(),
            )
            try:
                delivery = await email_service.send_email(
                    email,
                    rendered.subject,
                    text_body=rendered.text_body,
                    html_body=rendered.html_body,
                    required=True,
                    conn=conn,
                    idempotency_key=(
                        f"membership-payment-failed:{PAYMENT_FAILED_EMAIL_KIND_FIRST}:"
                        f"{invoice_id}"
                    ),
                )
            except email_service.EmailRecipientOptedOut:
                return _skip("email_consent_denied", invoice_id)
            await membership_support.insert_billing_log(
                user_id=user_id,
                step=PAYMENT_FAILED_EMAIL_STEP,
                info={
                    "invoice_id": invoice_id,
                    "kind": PAYMENT_FAILED_EMAIL_KIND_FIRST,
                    "subscription_id": subscription_id,
                    "access_until": access_until.isoformat(),
                    "provider_message_id": delivery.provider_message_id,
                    "delivery_mode": delivery.mode,
                },
                conn=conn,
            )
    logger.info(
        LOG_EVENT_SENT,
        extra={"invoice_id": invoice_id, "subscription_id": subscription_id},
    )
    return "sent"


async def notify_invoice_payment_failed_safely(invoice: Mapping[str, Any]) -> str:
    """Handle email failures without failing the payment webhook."""
    try:
        return await notify_invoice_payment_failed(invoice)
    except Exception:
        logger.exception(
            LOG_EVENT_FAILED,
            extra={"reason": "exception", "invoice_id": _text(invoice.get("id"))},
        )
        return "error"


__all__ = [
    "LOG_EVENT_FAILED",
    "LOG_EVENT_NO_RECIPIENT",
    "LOG_EVENT_SENT",
    "LOG_EVENT_SKIPPED",
    "PAYMENT_FAILED_EMAIL_KIND_FIRST",
    "PAYMENT_FAILED_EMAIL_STEP",
    "format_amount",
    "invoice_subscription_id",
    "notify_invoice_payment_failed",
    "notify_invoice_payment_failed_safely",
    "render_letter",
]
