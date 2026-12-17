"""Frozen contractual and accounting documents for the platform seller."""

from datetime import timedelta
from decimal import Decimal, InvalidOperation
import json
from zoneinfo import ZoneInfo

from ..config import settings
from ..db import pool
from ..repositories import pro as repo
from . import company_session_service as sessions
from .company_session_mandate import SALES_MANDATE
from . import email_service
from .receipt_email_renderer import vat_breakdown
from .receipt_email_service import seller_identity

STOCKHOLM = ZoneInfo("Europe/Stockholm")


def approved_tax_rate(decision):
    try:
        rate = Decimal(str(decision["rate_percent"]))
    except (InvalidOperation, KeyError, ValueError, TypeError):
        rate = None
    if rate_is_valid(rate) and str(decision.get("decision_ref") or "").strip():
        return rate
    return None


def sale_decision(offer):
    if offer["delivery_method"] != sessions.PHONE or offer.get("test_artifact"):
        return None
    if grant := offer.get("sales_grant_id"):
        if not offer["sales_grant_active"]:
            return None
        return {
            "decision_ref": SALES_MANDATE,
            "rate_percent": "25",
            "commerce_decision_ref": f"{SALES_MANDATE}/{grant}/{offer['revision_id']}",
        }
    matches = [
        key
        for key, decision in settings.company_session_tax_classes.items()
        if decision.get("approved_title", key) == offer["title"]
        and decision.get("approved_description") == offer["description"]
        and decision.get("approved_category") == offer["category_name"]
    ]
    if len(matches) != 1:
        return None
    key = matches[0]
    decision = settings.company_session_tax_classes[key]
    if (
        approved_tax_rate(decision) is None
        or not decision.get("commerce_decision_ref", "").strip()
    ):
        return None
    return decision


def accounting_facts(decision):
    seller = seller_identity()
    decision = decision or {}
    rate = approved_tax_rate(decision)
    if (
        not seller
        or seller.legal_name != "Exempelbolag AB"
        or not seller.address_lines
        or rate is None
        or not decision.get("commerce_decision_ref", "").strip()
    ):
        sessions.refuse(
            "Skatteunderlaget för den här sessionen behöver kontrolleras. Köpet är stängt.",
            503,
        )
    return dict(
        seller=seller.legal_name,
        org_number=seller.org_number,
        vat_number=seller.vat_number,
        address=list(seller.address_lines),
        tax_rate=str(rate),
        classification_ref=decision["decision_ref"],
        commerce_decision_ref=decision["commerce_decision_ref"],
    )


def rate_is_valid(rate):
    return rate is not None and rate.is_finite() and Decimal(0) <= rate <= Decimal(100)


def kronor(ore):
    return f"{Decimal(ore)/100:.2f} kr".replace(".", ",")


async def write(conn, order, occasion, body):
    email = order["frozen_facts"].get("delivery_email")
    if not email:
        sessions.refuse(
            "Kontaktuppgifterna för avtalsbekräftelsen behöver kontrolleras.", 503
        )
    await conn.execute(
        """insert into app.company_session_messages(order_id,occasion,document_text,recipient_email)
        values(%s,%s,%s,%s) on conflict(order_id,occasion) do nothing""",
        (order["order_id"], occasion, body, email),
    )


def financial_text(facts, gross, previous=0):
    rate = Decimal(facts["tax_rate"])
    old_net, old_tax = vat_breakdown(previous, rate)
    net, tax = vat_breakdown(previous + gross, rate)
    return (
        f"{facts['seller']}, org.nr {facts['org_number']}, momsregistreringsnummer {facts['vat_number']}.\n"
        + ", ".join(facts["address"])
        + f"\nTotalt {kronor(gross)}. Exklusive moms {kronor(net-old_net)}. "
        + f"Moms {str(rate).replace('.',',')} %: {kronor(tax-old_tax)}."
    )


async def confirmation(conn, order_id):
    order = await repo.one(
        conn,
        """select p.*,o.stripe_payment_intent,o.amount_cents,e.provider_paid_at
            from app.company_session_purchases p
            join app.orders o on o.id=p.order_id
            left join app.company_session_payment_evidence e on e.order_id=p.order_id
            where p.order_id=%s and p.confirmed_at is not null""",
        (order_id,),
    )
    facts = order["frozen_facts"]
    offer = facts["offer"]
    paid_at = order["provider_paid_at"] or order["confirmed_at"]
    moment = paid_at.astimezone(STOCKHOLM).strftime("%Y-%m-%d kl. %H.%M")
    from datetime import datetime

    start = (
        datetime.fromisoformat(offer["starts_at"])
        .astimezone(STOCKHOLM)
        .strftime("%Y-%m-%d kl. %H.%M")
    )
    doc = (
        f"Avtalsbekräftelse och kvitto från Exempelbolag AB\nOrder {order_id}\nBetalningsreferens {order['stripe_payment_intent']}\n"
        f"Betalt {moment} (svensk tid).\n{offer['title']} – {offer['description']}\nUtförare: Alex. "
        f"Genomförande: {offer['delivery_method']}. Start {start} (svensk tid), {offer['duration_minutes']} minuter.\n"
        + financial_text(facts["accounting"], order["amount_cents"])
        + "\n"
        + (
            "Du begärde och godkände tidig start och godtog att ångerrätten upphör vid fullgjord tjänst."
            if facts["early_start"]
            else "Du begärde inte tidig start."
        )
        + f"\n\nVillkorsversion {order['terms_version']}\n"
        + facts["terms"]
    )
    await write(conn, order, "avtalsbekraftelse", doc)


async def credit(conn, order, refund):
    key = "kredit/" + refund["id"]
    if await repo.one(
        conn,
        "select 1 from app.company_session_messages where order_id=%s and occasion=%s",
        (order["order_id"], key),
    ):
        return
    total = await repo.one(
        conn,
        """select coalesce(sum(amount_cents),0) as previous from app.payments
        where order_id=%s and provider='stripe' and status='refunded' and provider_reference<>%s""",
        (order["order_id"], refund["id"]),
    )
    doc = (
        f"Kreditunderlag från Exempelbolag AB\nUrsprunglig order {order['order_id']}\nBetalningsreferens {order['stripe_payment_intent']}\n"
        f"Återbetalningsreferens {refund['id']}\nVerifierad återbetalning till ditt ursprungliga betalningssätt.\n"
        + financial_text(
            order["frozen_facts"]["accounting"], refund["amount"], total["previous"]
        )
    )
    await write(conn, order, key, doc)


async def dispatch_one():
    """Commit a frozen envelope before provider I/O and reuse its key within the provider retry window."""
    async with pool.connection() as conn, conn.transaction():
        if not settings.email_from:
            return False
        msg = await repo.one(
            conn,
            """select m.*,h.created_at as handoff_at,h.document_text as envelope
         from app.company_session_messages m left join app.company_session_messages h on h.order_id=m.order_id
         and h.occasion='leverans/'||m.id::text
         where m.delivered_at is null and m.occasion not like 'leverans/%%'
         and (h.created_at is null or h.created_at>clock_timestamp()-interval '23 hours')
         order by (h.created_at is null) desc,(split_part(m.occasion,'/',3)='withdraw') desc,m.created_at,m.id
         limit 1 for update of m skip locked""",
        )
        if not msg:
            return False
        name = (
            "Avtalsbekräftelse och kvitto från Exempelbolag AB"
            if msg["occasion"] == "avtalsbekraftelse"
            else "Besked om din bokning hos Exempelbolag AB"
        )
        if msg["occasion"].split("/")[2:3] == ["withdraw"]:
            name = "Mottagningsbevis för ånger från Exempelbolag AB"
        envelope = (
            json.loads(msg["envelope"])
            if msg["envelope"]
            else {
                "from": settings.email_from,
                "to": [msg["recipient_email"]],
                "subject": name,
                "text": msg["document_text"],
            }
        )
        handoff = msg["handoff_at"]
        if not handoff:
            rec = await repo.one(
                conn,
                """insert into app.company_session_messages(order_id,occasion,document_text,recipient_email)
                values(%s,%s,%s,%s) returning created_at""",
                (
                    msg["order_id"],
                    "leverans/" + str(msg["id"]),
                    json.dumps(envelope, ensure_ascii=False),
                    msg["recipient_email"],
                ),
            )
            handoff = rec["created_at"]
        now = await repo.now(conn)
    outcome = await email_service.send_frozen_notification_email(
        purpose="company_session_document",
        envelope=envelope,
        idempotency_key="company-contract/" + str(msg["id"]),
        claim_until=now + timedelta(seconds=45),
        retry_until=handoff + timedelta(hours=23),
    )
    if outcome.outcome != "accepted":
        return False
    async with pool.connection() as conn, conn.transaction():
        await conn.execute(
            "update app.company_session_messages set delivered_at=clock_timestamp() where id=%s and delivered_at is null",
            (msg["id"],),
        )
    return True
