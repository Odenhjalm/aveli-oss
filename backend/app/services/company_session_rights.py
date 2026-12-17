"""Contract rights and verified credits for Exempelbolag AB's own orders, independent of sales availability."""

import asyncio
import hashlib
import json
from calendar import monthrange
from datetime import date, timedelta
from uuid import UUID, uuid5
from zoneinfo import ZoneInfo

from .. import stripe_mode
from ..db import pool
from ..repositories import payments
from ..repositories import pro as repo
from . import company_session_checkout as checkout
from . import company_session_service as sessions
from .education_package_refund_service import validate_original_charge_refunds
from .education_stripe_client import reference

STOCKHOLM = ZoneInfo("Europe/Stockholm")
DAY = timedelta(days=1)
# Reviewed disclosure texts stay bound to the individual contract after a future terms revision.
DISCLOSED_TERMS = {"6be0d65351247279c7e79208c194797a72ece7e650310e3408185b3fb2d8479d"}


def easter_sunday(year):
    # Gregorian computus (Meeus/Jones/Butcher).
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    h = (19 * a + b - d - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    i, k = divmod(c, 4)
    weekday = (32 + 2 * e + 2 * i - h - k) % 7
    correction = (a + 11 * h + 22 * weekday) // 451
    month, day = divmod(h + weekday - 7 * correction + 114, 31)
    return date(year, month, day + 1)


def last_business_day(day):
    def excluded(d):
        easter = easter_sunday(d.year)
        return (
            d.weekday() >= 5
            or (d.month, d.day)
            in {(1, 1), (1, 6), (5, 1), (6, 6), (12, 24), (12, 25), (12, 26), (12, 31)}
            or d in (easter - 2 * DAY, easter + DAY, easter + 39 * DAY)
            or (d.month == 6 and d.weekday() == 4 and 19 <= d.day <= 25)
        )

    while excluded(day):
        day += DAY
    return day


def deadline(confirmed, information):
    start = confirmed.astimezone(STOCKHOLM).date()
    normal = start + 14 * DAY
    cap = normal.replace(
        year=normal.year + 1,
        day=min(normal.day, monthrange(normal.year + 1, normal.month)[1]),
    )
    if information:
        informed = information.astimezone(STOCKHOLM).date()
        if informed <= start:
            return last_business_day(normal)
        cap = min(cap, informed + 14 * DAY)
    return last_business_day(cap)


async def locked(conn, order_id, *, participant=None):
    row = await repo.one(
        conn,
        """select r.provider_subject_id,r.recipient_subject_id from app.company_session_purchases p
            join app.dpp_reservations r on r.id=p.reservation_id where order_id=%s""",
        (order_id,),
    )
    if not row or (
        participant is not None
        and str(participant)
        not in {str(row["provider_subject_id"]), str(row["recipient_subject_id"])}
    ):
        sessions.refuse("Bokningen finns inte.", 404)
    await repo.lock(conn, [row["provider_subject_id"], row["recipient_subject_id"]])
    return await repo.one(
        conn,
        """select p.*,o.user_id,o.amount_cents,o.status,o.stripe_payment_intent,o.provider_environment,
        r.provider_subject_id,r.starts_at,r.ends_at,r.state from app.company_session_purchases p
        join app.orders o on o.id=p.order_id join app.dpp_reservations r on r.id=p.reservation_id
        where p.order_id=%s for update of r,o,p""",
        (order_id,),
    )


async def document(conn, order, occasion, text):
    from .company_session_documents import write

    await write(conn, order, occasion, text)


async def already_allocated(conn, oid):
    return (
        await repo.one(
            conn,
            "select coalesce(sum(amount_ore),0) as allocated from app.company_session_adjustments where order_id=%s",
            (oid,),
        )
    )["allocated"]


async def request(conn, user, oid, data):
    received = await repo.now(conn) if data.action == "withdraw" else None
    o = await locked(conn, oid, participant=user)
    buyer = str(o["user_id"]) == str(user)
    providing = str(o["provider_subject_id"]) == str(user)
    if not o["confirmed_at"]:
        sessions.refuse("Bokningen är ännu inte bekräftad.")
    action = data.action
    if action in ("cancel", "withdraw", "complaint_request") and not buyer:
        sessions.refuse("Endast köparen kan göra detta.", 403)
    if action in (
        "performer_cancel",
        "performed",
        "payment_error",
        "complaint",
    ) and not (providing and await sessions.performer(conn, user)):
        sessions.refuse("Åtgärden kräver bolagets behöriga utförare.", 403)
    if (action in ("payment_error", "complaint")) != (data.amount_ore is not None) or (
        action == "performed"
    ) != (data.minutes is not None):
        sessions.refuse("Kontrollera beloppet och antalet utförda minuter.", 422)
    # A request identifier is scoped to one actor, order, action and exact quantity.
    cid = uuid5(oid, f"{user}/{data.request_id}")
    base = f"rattighet/{cid}/"
    occasion = base + f"{action}/{data.amount_ore or 0}/{data.minutes or 0}"
    old = await repo.one(
        conn,
        "select occasion,document_text from app.company_session_messages where order_id=%s and starts_with(occasion,%s)",
        (oid, base),
    )
    if (
        action == "withdraw"
        and old
        and old["occasion"] == occasion
        and all(
            value is None
            for value in (
                data.withdrawal_name,
                data.receipt_email,
                data.confirm_withdrawal,
            )
        )
    ):
        return {"message": old["document_text"], "case_id": str(cid)}
    if action == "withdraw":
        email = o["frozen_facts"].get("delivery_email")
        name = data.withdrawal_name
        if not (
            data.confirm_withdrawal is True
            and name
            and name.isprintable()
            and email
            and data.receipt_email == email
        ):
            sessions.refuse(
                "Ange ditt namn och bekräfta avtalet och e-postadressen för mottagningsbeviset.",
                422,
            )
        receipt_key = hashlib.sha256(
            json.dumps([name, email], ensure_ascii=False).encode()
        ).hexdigest()
        occasion += "/" + receipt_key
    if old:
        if old["occasion"] != occasion:
            sessions.refuse("Det här ärendet gäller en annan åtgärd.")
        return {"message": old["document_text"], "case_id": str(cid)}
    now = received or await repo.now(conn)
    duration = o["frozen_facts"]["offer"]["duration_minutes"]
    remaining = max(0, o["amount_cents"] - await already_allocated(conn, oid))
    early = o["frozen_facts"].get("early_start") is True
    amount = 0
    release = False
    basis = None
    note = ""
    if action == "performed":
        measured = data.minutes
        if (
            o["cancelled_at"]
            or not 1 <= measured <= duration
            or now < o["starts_at"] + timedelta(minutes=measured)
        ):
            sessions.refuse("Endast faktiskt utförda minuter kan bekräftas.")
        if measured == duration and not o["fulfilled_at"]:
            await conn.execute(
                "update app.company_session_purchases set fulfilled_at=clock_timestamp() where order_id=%s",
                (oid,),
            )
        note = (
            f"Alex har bekräftat att {measured} av {duration} minuter har genomförts."
        )
    elif action == "complaint_request":
        note = "Exempelbolag AB har tagit emot din reklamation. Kontakta support@example.invalid med ärendenumret för fortsatt handläggning."
    elif action in ("payment_error", "complaint"):
        if not 0 < data.amount_ore <= remaining:
            sessions.refuse("Beloppet överstiger vad som återstår att ersätta.")
        amount, basis = data.amount_ore, action
        note = "Bolaget har beslutat om en rättelse. Bokningens tid påverkas inte."
    elif action in ("cancel", "performer_cancel"):
        if o["cancelled_at"] or o["fulfilled_at"] or now >= o["starts_at"]:
            sessions.refuse(
                "Tiden kan inte avbokas. Du kan fortfarande reklamera tjänsten."
            )
        release = True
        if action == "performer_cancel" or o["starts_at"] - now > timedelta(hours=24):
            amount = remaining
        basis = (
            "performer_cancelled" if action == "performer_cancel" else "buyer_cancelled"
        )
        note = "Sessionen har avbokats."
        if not amount and remaining:
            note += " Det är högst 24 timmar kvar till start. Du kan begära ånger eller reklamera hos Exempelbolag AB."
    elif action == "withdraw":
        # Complete information supplied at purchase is frozen with the acceptance. Legacy or incomplete proof gets the extended period.
        informed = (
            o["accepted_at"]
            if o["terms_digest"] in DISCLOSED_TERMS
            and hashlib.sha256(o["frozen_facts"].get("terms", "").encode()).hexdigest()
            == o["terms_digest"]
            else None
        )
        if now.astimezone(STOCKHOLM).date() > deadline(o["confirmed_at"], informed):
            note = "Den registrerade ångerfristen har löpt ut. Kontakta support@example.invalid om du har andra uppgifter."
        elif early and o["fulfilled_at"]:
            note = "Hela tjänsten har bekräftats utförd efter ditt samtycke. Kontakta Aveli om du vill reklamera."
        else:
            performed = await repo.one(
                conn,
                """select coalesce(max(split_part(occasion,'/',5)::int),0) as minutes
                        from app.company_session_messages where order_id=%s and occasion like 'rattighet/%%/performed/%%'""",
                (oid,),
            )
            retained = (
                o["amount_cents"] * min(duration, performed["minutes"]) // duration
                if early and informed
                else 0
            )
            amount = max(0, remaining - retained)
            release = not o["fulfilled_at"] and not o["cancelled_at"]
            basis = "withdrawal"
            note = (
                "Exempelbolag AB har tagit emot din ånger. Ersättning för faktiskt utförd del är "
                + f"{retained/100:.2f}".replace(".", ",")
                + " kr."
                if retained
                else "Exempelbolag AB har tagit emot din ånger. Ingen ersättning för utförd del har räknats av."
            )
    if amount:
        await conn.execute(
            "insert into app.company_session_adjustments(id,order_id,basis,amount_ore) values(%s,%s,%s,%s)",
            (cid, oid, basis, amount),
        )
        note += (
            " Återbetalning begärd: " + f"{amount/100:.2f}".replace(".", ",") + " kr."
        )
    if release:
        await conn.execute(
            "update app.company_session_purchases set cancelled_at=clock_timestamp() where order_id=%s",
            (oid,),
        )
        await conn.execute(
            "update app.dpp_reservations set state='released',terminal_at=clock_timestamp() where id=%s and state='active'",
            (o["reservation_id"],),
        )
    if action == "withdraw":
        moment = now.astimezone(STOCKHOLM).isoformat(timespec="seconds")
        note = (
            f"Mottagningsbevis för ånger från Exempelbolag AB\nMottaget {moment} (svensk tid).\n"
            f"{name} har meddelat att köpet av {o['frozen_facts']['offer']['title']} frånträds.\n"
            f"Order {oid}. Mottagningsbevis via e-post till {email}.\n{note}"
        )
    note += f" Ärendenummer {cid}."
    await document(conn, o, occasion, note)
    return {"message": note, "case_id": str(cid)}


async def dispatch_one():
    """Run on a durable case. No external operation or financial settlement under the order lock."""
    async with pool.connection() as conn, conn.transaction():
        case = await repo.one(
            conn,
            """select a.*,o.stripe_payment_intent,o.provider_environment,p.frozen_facts,o.user_id
         from app.company_session_adjustments a join app.orders o on o.id=a.order_id join app.company_session_purchases p on p.order_id=o.id
         where coalesce(p.review_reason,'') not in ('open_dispute','dispute_reconciliation','refund_reconciliation') and not a.review_required and a.provider_ref is null and a.credited_payment_id is null and a.basis<>'dispute'
         order by a.requested_at limit 1 for update of a skip locked""",
        )
        if not case:
            return False
        # After the provider's idempotency window, an unknown attempt needs reconciliation, never a new charge or refund.
        marker = "aterbetalningsforsok/" + str(case["id"])
        first = await repo.one(
            conn,
            "select created_at from app.company_session_messages where order_id=%s and occasion=%s",
            (case["order_id"], marker),
        )
        if first and first["created_at"] + timedelta(hours=23) <= await repo.now(conn):
            await conn.execute(
                "update app.company_session_adjustments set review_required=true where id=%s",
                (case["id"],),
            )
            return True
        await document(
            conn,
            case,
            marker,
            "Din återbetalning behandlas hos betalningsleverantören.",
        )
    client, account = await asyncio.to_thread(
        checkout.platform, stripe_mode.resolve_stripe_context()
    )
    if (
        account != case["frozen_facts"]["account"]
        or client.environment != case["provider_environment"]
    ):
        raise ValueError("Refund scope mismatch")
    params = {
        "payment_intent": case["stripe_payment_intent"],
        "amount": case["amount_ore"],
        "metadata": {
            "checkout_type": "own_session",
            "order_id": str(case["order_id"]),
            "case_id": str(case["id"]),
        },
    }
    remote = await asyncio.to_thread(
        client.client.v1.refunds.create,
        params,
        options={"idempotency_key": "own-session-refund-" + str(case["id"])},
    )
    if (
        not str(remote["id"]).startswith("re_")
        or remote["amount"] != case["amount_ore"]
        or reference(remote["payment_intent"]) != case["stripe_payment_intent"]
    ):
        raise ValueError("Company refund identity mismatch")
    async with pool.connection() as conn, conn.transaction():
        await conn.execute(
            "update app.company_session_adjustments set provider_ref=%s where id=%s and (provider_ref is null or provider_ref=%s)",
            (remote["id"], case["id"], remote["id"]),
        )
    return True


async def verified_refunds(conn, order, payload, snapshot, event_id):
    oid = order["id"]
    o = await locked(conn, oid)
    if not snapshot or snapshot.get("company_account") != o["frozen_facts"]["account"]:
        raise ValueError("Company refund account mismatch")
    refunds, env = validate_original_charge_refunds(
        order,
        payload,
        snapshot,
        payment=o["stripe_payment_intent"],
        environment=o["provider_environment"],
    )
    for refund in refunds:
        meta = refund.get("metadata") or {}
        case = None
        if meta.get("case_id"):
            case = await repo.one(
                conn,
                "select * from app.company_session_adjustments where id=%s and order_id=%s for update",
                (UUID(meta["case_id"]), oid),
            )
            if (
                not case
                or case["amount_ore"] != refund["amount"]
                or meta.get("order_id") != str(oid)
                or case["provider_ref"] not in (None, refund["id"])
            ):
                raise ValueError("Refund does not match its company case")
        if not case:
            case = await repo.one(
                conn,
                "select * from app.company_session_adjustments where order_id=%s and provider_ref=%s",
                (oid, refund["id"]),
            )
        paid = await payments.record_verified_stripe_refund(
            conn,
            order=order,
            refund=refund,
            environment=env,
            event_id=event_id,
            terms_version=o["terms_version"],
            payment_intent=o["stripe_payment_intent"],
        )
        if case:
            await conn.execute(
                "update app.company_session_adjustments set provider_ref=%s,credited_payment_id=%s where id=%s",
                (refund["id"], paid["id"], case["id"]),
            )
        elif await already_allocated(conn, oid) + refund["amount"] <= o["amount_cents"]:
            await conn.execute(
                """insert into app.company_session_adjustments(id,order_id,basis,amount_ore,provider_ref,credited_payment_id)
                     values(%s,%s,'payment_error',%s,%s,%s)""",
                (
                    uuid5(oid, refund["id"]),
                    oid,
                    refund["amount"],
                    refund["id"],
                    paid["id"],
                ),
            )
        else:
            # Unknown external refund alongside reserved liability: stop outbound commands until matched by a human.
            await conn.execute(
                "update app.company_session_adjustments set review_required=true where order_id=%s and credited_payment_id is null",
                (oid,),
            )
            await conn.execute(
                "update app.company_session_purchases set review_reason='refund_reconciliation' where order_id=%s",
                (oid,),
            )
        from .company_session_documents import credit

        await credit(conn, o, refund)
    if sum(r["amount"] for r in refunds) == o["amount_cents"]:
        await conn.execute(
            "update app.orders set status='refunded' where id=%s", (oid,)
        )


async def prefetch_dispute(event, context):
    """Resolve the order locally before retrieving a dispute in its ordinary platform account."""
    from ..repositories import orders

    obj = event["data"]["object"]
    intent = reference(obj.get("payment_intent"))
    if not intent:
        return None
    order = await orders.get_order_by_payment_intent(intent)
    if not order or order.get("order_type") != "own_session":
        return None
    client, account = await asyncio.to_thread(checkout.platform, context)
    if event.get("account") not in (None, account) or event.get("livemode") is not (
        client.environment == "live"
    ):
        raise ValueError("Wrong dispute event scope")
    dispute = await asyncio.to_thread(client.client.v1.disputes.retrieve, obj["id"])
    inventory = await asyncio.to_thread(
        client.refund_snapshot, reference(dispute["charge"])
    )
    return order, dispute, inventory, account


async def dispute(conn, snapshot):
    order, obj, inventory, account = snapshot
    oid = UUID(str(order["id"]))
    o = await locked(conn, oid)
    ref = o["stripe_payment_intent"]
    if (
        account != o["frozen_facts"]["account"]
        or reference(obj["payment_intent"]) != ref
        or obj["currency"] != order["currency"]
        or not 0 < obj["amount"] <= order["amount_cents"]
    ):
        raise ValueError("Company dispute mismatch")
    validate_original_charge_refunds(
        order,
        {
            "id": reference(obj["charge"]),
            "payment_intent": ref,
            "livemode": obj["livemode"],
        },
        inventory,
        payment=ref,
        environment=o["provider_environment"],
    )
    if obj["status"] == "lost":
        existing = await repo.one(
            conn,
            "select * from app.company_session_adjustments where provider_ref=%s",
            (obj["id"],),
        )
        if existing and (
            existing["order_id"] != oid or existing["amount_ore"] != obj["amount"]
        ):
            raise ValueError("Dispute collision")
        if not existing:
            if await already_allocated(conn, oid) + obj["amount"] > o["amount_cents"]:
                await conn.execute(
                    "update app.company_session_purchases set review_reason='dispute_reconciliation' where order_id=%s",
                    (oid,),
                )
                await conn.execute(
                    "update app.company_session_adjustments set review_required=true where order_id=%s and credited_payment_id is null",
                    (oid,),
                )
                return
            await conn.execute(
                "insert into app.company_session_adjustments(id,order_id,basis,amount_ore,provider_ref) values(%s,%s,'dispute',%s,%s)",
                (uuid5(oid, obj["id"]), oid, obj["amount"], obj["id"]),
            )
        await document(
            conn,
            o,
            "tvist/" + obj["id"] + "/lost",
            "Betalningstvisten har avgjorts. Beloppet som tillgodoräknats dig är "
            + f"{obj['amount']/100:.2f}".replace(".", ",")
            + " kr.",
        )
    if obj["status"] in ("lost", "won", "warning_closed"):
        await conn.execute(
            "update app.company_session_purchases set review_reason=null where order_id=%s and review_reason='open_dispute'",
            (oid,),
        )
    else:
        await conn.execute(
            "update app.company_session_purchases set review_reason=coalesce(review_reason,'open_dispute') where order_id=%s",
            (oid,),
        )
        await document(
            conn,
            o,
            "tvist/" + obj["id"] + "/open",
            "En betalningstvist handläggs. Kontakta Aveli för frågor om din bokning.",
        )
