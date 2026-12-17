"""Exempelbolag AB's offers on the shared 1:1 calendar. The caller owns the transaction."""

from datetime import timedelta, timezone
from hashlib import sha256
from pathlib import Path
from uuid import uuid4, uuid5

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from ..config import settings
from ..repositories import practice_bookings as bookings
from ..repositories import pro as repo
from ..schemas.company_sessions import normalize_preparation_answer
from . import booking_sms_transport
from . import teacher_session_service as shared
from . import session_categories as categories
from . import company_session_availability as availability
from . import company_session_mandate as mandate

AUTHORITY = "AVELI-OWN-SESSION-SALES-2026-12-01-v1"
PHONE = "Telefon"
TERMS = Path(__file__).with_name("company_session_terms.md").read_text()
DIGEST = sha256(TERMS.encode()).hexdigest()
VERSION = "AS-KV-1"


def refuse(message, status=409):
    raise HTTPException(status, message, headers={"Cache-Control": "private, no-store"})


async def active(conn, user):
    subject = await repo.subject(conn, user)
    if not subject or subject["deletion_state"] != "active":
        refuse("Du behöver ett aktivt konto.", 403)


async def performer(conn, user):
    return (
        await repo.one(
            conn, "select app.company_session_performer_allowed(%s) as allowed", (user,)
        )
    )["allowed"]


async def manage(conn, user):
    if not settings.company_session_admin_enabled:
        refuse("Administration av sessioner är stängd.", 403)
    await repo.lock(conn, [user])
    if not await performer(conn, user):
        refuse("Du saknar behörighet att publicera för Exempelbolag AB.", 403)


SLOTS = (
    """
 select sl.id as slot_id,v.id as revision_id,s.provider_subject_id as performer_id,
        cat.id as category_id,cat.name as category_name,v.title,v.company_description as description,v.delivery_method,v.duration_minutes,v.price_ore,
        v.company_preparation_question as preparation_question,
        sl.starts_at,sl.ends_at,sl.timezone_name,sl.withdrawn_at,sl.company_availability_id,
        availability.start_minutes,pub.published_at,"""
    + mandate.SALES_COLUMNS
    + """
 from app.dpp_practice_slots sl join app.dpp_session_revisions v on v.id=sl.session_revision_id
 join app.dpp_practice_sessions s on s.id=v.session_id
 left join app.company_session_availability availability on availability.id=sl.company_availability_id
 left join app.teacher_session_categories cat on cat.id=s.teacher_category_id
 left join app.company_session_publications pub on pub.revision_id=v.id
 """
    + mandate.SALES_JOIN
    + """ where s.origin='aveli_ab' and v.mode='aveli_ab'
"""
)
CURRENT_OFFER = " not exists(select from app.company_session_offer_changes ch where ch.revision_id=v.id)"
OPEN = (
    " and "
    + CURRENT_OFFER
    + """
 and sl.withdrawn_at is null and pub.revision_id is not null
 and sl.starts_at>clock_timestamp()+interval '60 minutes'
 and sl.starts_at>=clock_timestamp()+make_interval(mins=>v.company_notice_minutes)
 and (sl.company_availability_id is null or exists(select from app.company_session_availability w
      where w.id=sl.company_availability_id and w.withdrawn_at is null))
 and sl.starts_at<=clock_timestamp()+interval '1080 hours'
 and app.company_session_performer_allowed(s.provider_subject_id)
 and not exists(select from app.company_session_breaks b where b.performer_user_id=s.provider_subject_id
   and b.withdrawn_at is null and tstzrange(b.starts_at,b.ends_at,'[)') && tstzrange(sl.starts_at,sl.ends_at,'[)'))
 and not exists(select from app.dpp_participant_time_claims c where c.active
   and c.subject_id in (s.provider_subject_id,%s::uuid)
   and tstzrange(c.starts_at,c.ends_at,'[)') && tstzrange(sl.starts_at,sl.ends_at,'[)')
   and not exists(select from app.dpp_reservations r where r.id=c.reservation_id and
"""
    + bookings.LAPSED_RESERVATION
    + "))"
)


def offer_facts(row):
    return {
        **{
            k: row[k]
            for k in (
                "title",
                "description",
                "delivery_method",
                "duration_minutes",
                "price_ore",
                "timezone_name",
            )
        },
        "category_name": row["category_name"],
        "preparation_question": row.get("preparation_question"),
        "seller": "Exempelbolag AB",
        "performer": "Alex",
        "currency": "sek",
        "slot_id": str(row["slot_id"]),
        "revision_id": str(row["revision_id"]),
        "starts_at": row["starts_at"].isoformat(),
        "ends_at": row["ends_at"].isoformat(),
    }


async def calendar(conn, user):
    from .company_session_documents import sale_decision

    await active(conn, user)
    available = []
    admin = settings.company_session_admin_enabled and await performer(conn, user)
    if settings.company_session_calendar_enabled:
        rows = await repo.many(
            conn,
            SLOTS
            + OPEN
            + " and "
            + availability.HAS_PRICE
            + " and sl.company_availability_id is null and (s.provider_subject_id<>%s or %s) order by sl.starts_at,sl.id",
            (user, availability.stripe_mode.resolve_server_mode().value, user, admin),
        )
        available = [offer_facts(row) for row in rows if sale_decision(row)]
    own_slots = (
        await repo.many(
            conn,
            SLOTS
            + " and "
            + CURRENT_OFFER
            + " and sl.company_availability_id is null and s.provider_subject_id=%s and sl.ends_at>now() order by sl.starts_at",
            (user,),
        )
        if admin
        else []
    )
    return {
        "visible": settings.company_session_calendar_enabled,
        "checkout_open": settings.company_session_calendar_enabled
        and settings.company_session_checkout_enabled,
        "can_manage": admin,
        **(
            {"booking_sms_available": True}
            if booking_sms_transport.enabled()
            and availability.stripe_mode.resolve_server_mode().value == "live"
            else {}
        ),
        **(
            await availability.projection(
                conn,
                user,
                admin=admin,
                visible=settings.company_session_calendar_enabled,
            )
        ),
        "available": available,
        "own_slots": [
            {
                **offer_facts(row),
                "published": row["published_at"] is not None,
                "withdrawn": row["withdrawn_at"] is not None,
            }
            for row in own_slots
            if not row["test_artifact"]
        ],
        "terms": {"version": VERSION, "digest": DIGEST, "text": TERMS},
        "bookings": await history(conn, user),
    }


async def history(conn, user):
    rows = await repo.many(
        conn,
        """
        select o.id as order_id,p.terms_version,p.terms_digest,p.frozen_facts,p.confirmed_at,p.cancelled_at,p.fulfilled_at,p.review_reason,
               p.checkout_started_at,r.expires_at,r.state,r.starts_at,exists(select from app.company_session_contacts c where c.order_id=o.id and c.purge_at>clock_timestamp()) as has_contact,
               v.company_preparation_question is not null as has_question,
               nullif(btrim(profile.display_name),'') as buyer_display_name,
               app.company_session_performer_allowed(r.provider_subject_id) as grant_active,r.recipient_subject_id=%s as buyer,
               r.provider_subject_id=%s as providing, clock_timestamp() as observed_at,
               case when o.user_id=r.recipient_subject_id and o.user_id=%s then array(select m.document_text from app.company_session_messages m
                 where m.order_id=o.id and m.occasion not like 'leverans/%%' order by m.created_at) else array[]::text[] end as documents
        from app.company_session_purchases p join app.orders o on o.id=p.order_id
        join app.dpp_reservations r on r.id=p.reservation_id
        join app.dpp_practice_slots sl on sl.id=r.slot_id join app.dpp_session_revisions v on v.id=sl.session_revision_id
        left join app.profiles profile on profile.user_id=o.user_id
          and exists(select from app.auth_subjects a where a.user_id=profile.user_id and a.deletion_state='active')
        where o.user_id=%s or (r.provider_subject_id=%s and p.confirmed_at is not null
          and p.cancelled_at is null and (r.ends_at>clock_timestamp() or p.fulfilled_at is null)) order by r.starts_at,o.id""",
        (user, user, user, user, user),
    )
    items = []
    for row in rows:
        if row["cancelled_at"]:
            state = "cancelled"
        elif row["review_reason"]:
            state = "review"
        elif row["confirmed_at"]:
            state = "fulfilled" if row["fulfilled_at"] else "confirmed"
        elif row["state"] != "active" or row["expires_at"] <= row["observed_at"]:
            state = "expired"
        else:
            state = "reserved"
        facts = row["frozen_facts"]
        items.append(
            {
                "order_id": str(row["order_id"]),
                "documents": row["documents"],
                "state": state,
                "providing": row["providing"],
                "buyer_display_name": row["buyer_display_name"]
                if row["providing"] and row["grant_active"] else None,
                "has_preparation_question": row["has_question"],
                "contact_available": row["has_contact"]
                and (row["buyer"] or (state == "confirmed" and row["grant_active"])),
                "preparation_available": state == "confirmed"
                and row["has_contact"]
                and row["has_question"]
                and (row["buyer"] or row["grant_active"]),
                "withdrawal_email": facts.get("delivery_email")
                if row["buyer"] and row["confirmed_at"]
                else None,
                "expires_at": row["expires_at"],
                "offer": facts["offer"],
                "confirmed": row["confirmed_at"] is not None,
                "cancelled": row["cancelled_at"] is not None,
                "performed": row["fulfilled_at"] is not None,
                "resume": {
                    "request_id": facts["request_id"],
                    "terms_version": row["terms_version"],
                    "terms_digest": row["terms_digest"],
                    "early_start": facts["early_start"],
                }
                if row["buyer"] and state == "reserved" and "request_id" in facts
                else None,
            }
        )
    return items


async def create(conn, user, data, *, variant_root=None):
    await manage(conn, user)
    now = await repo.now(conn)
    starts = data.starts
    if any(t.tzinfo is None for t in starts):
        refuse("Ange tider med tidszon.", 422)
    starts = sorted(t.astimezone(timezone.utc) for t in starts)
    duration = timedelta(minutes=data.duration_minutes)
    if (
        data.duration_minutes % 5
        or data.price_ore % 100
        or any(b < a + duration for a, b in zip(starts, starts[1:]))
    ):
        refuse("Kontrollera längd, pris och överlappande tider.", 422)
    category = await categories.resolve(
        conn, user, data.category_id, data.category_name
    )
    old = await repo.one(
        conn,
        "select id from app.dpp_practice_sessions where provider_subject_id=%s and company_request_id=%s",
        (user, data.request_id),
    )
    if old:
        offer = await repo.one(conn, availability.OFFERS + " and s.id=%s", (old["id"],))
        rows = await repo.many(
            conn,
            SLOTS
            + " and s.id=%s and sl.company_availability_id is null order by sl.starts_at",
            (old["id"],),
        )
        if (
            not offer
            or variant_root != offer["company_variant_root"]
            or category != offer["category_id"]
            or [r["starts_at"] for r in rows] != starts
            or any(
                offer[k] != getattr(data, k)
                for k in (
                    "title",
                    "description",
                    "delivery_method",
                    "price_ore",
                    "duration_minutes",
                    "company_notice_minutes",
                    "preparation_question",
                )
            )
        ):
            refuse("Det här försöket hör till ett annat erbjudande.")
        return {"revision_id": str(offer["revision_id"])}
    if data.delivery_method != PHONE:
        refuse("Bolagets sessioner genomförs per telefon.", 422)
    if starts and (
        starts[0] < now + timedelta(minutes=data.company_notice_minutes)
        or starts[-1] > now + timedelta(hours=shared.MAX_HORIZON_HOURS)
    ):
        refuse("Välj tider mellan en timme och 1 000 timmar framåt.", 422)
    session = await repo.one(
        conn,
        "insert into app.dpp_practice_sessions(provider_subject_id,origin,company_request_id,teacher_category_id) values(%s,'aveli_ab',%s,%s) returning id",
        (user, data.request_id, category),
    )
    revision = await repo.one(
        conn,
        """insert into app.dpp_session_revisions(session_id,revision,mode,title,duration_minutes,
          commerce_authority_ref,price_ore,company_description,delivery_method,company_notice_minutes,company_preparation_question,company_variant_root)
          values(%s,1,'aveli_ab',%s,%s,%s,%s,%s,%s,%s,%s,%s) returning id""",
        (
            session["id"],
            data.title,
            data.duration_minutes,
            AUTHORITY,
            data.price_ore,
            data.description,
            data.delivery_method,
            data.company_notice_minutes,
            data.preparation_question,
            variant_root,
        ),
    )
    for start in starts:
        await insert_slot(conn, revision["id"], start, start + duration)
    return {"revision_id": str(revision["id"])}


async def insert_slot(conn, revision, start, end, *, slot_id=None, window=None):
    await conn.execute(
        """insert into app.dpp_practice_slots(id,session_revision_id,starts_at,ends_at,local_start,timezone_name,utc_offset_minutes,company_availability_id)
        values(%s,%s,%s,%s,%s::timestamptz at time zone 'Europe/Stockholm','Europe/Stockholm',
        extract(epoch from ((%s::timestamptz at time zone 'Europe/Stockholm')-(%s::timestamptz at time zone 'UTC')))/60,%s)""",
        (slot_id or uuid4(), revision, start, end, start, start, start, window),
    )


async def publishable(conn, user, rev):
    from .company_session_documents import sale_decision

    await manage(conn, user)
    offer = await repo.one(
        conn,
        availability.OFFERS
        + " and "
        + CURRENT_OFFER
        + " and v.id=%s and s.provider_subject_id=%s",
        (rev, user),
    )
    if not offer:
        refuse("Erbjudandet finns inte.", 404)
    if offer["test_artifact"]:
        refuse("Det här är ett testutkast. Skapa ett nytt erbjudande.")
    if not sale_decision(offer):
        refuse("Erbjudandet väntar på bolagets godkännande för försäljning.")
    if offer["published_at"] is None:
        now = await repo.now(conn)
        rows = await repo.many(
            conn,
            SLOTS
            + " and v.id=%s and sl.company_availability_id is null and sl.withdrawn_at is null",
            (rev,),
        )
        if any(
            not now + timedelta(minutes=offer["company_notice_minutes"])
            <= r["starts_at"]
            <= now + timedelta(hours=1000)
            for r in rows
        ):
            refuse("Kontrollera tiderna före publiceringen.")
        if (
            not rows
            and offer["company_variant_root"] is None
            and not await repo.one(
                conn,
                """select id from app.company_session_availability where revision_id=%s and withdrawn_at is null
            and ends_at >= clock_timestamp()+make_interval(mins=>%s) limit 1""",
                (rev, offer["company_notice_minutes"] + offer["duration_minutes"]),
            )
        ):
            refuse("Lägg till tillgänglighet före publiceringen.")
    return offer


async def publish(conn, user, rev, environment, account, price):
    from . import company_session_catalog as catalog

    offer = await publishable(conn, user, rev)
    if offer["published_at"] is None:
        await conn.execute(
            "insert into app.company_session_publications(revision_id) values(%s)",
            (rev,),
        )
        await conn.execute(
            "insert into app.commerce_products(product_key,product_type,target_kind,target_id) values(%s,'own_session','session_revision',%s)",
            ("own_session:" + str(rev), rev),
        )
    await catalog.bind(conn, offer, environment, account, price)
    return {"published": True}


async def withdraw_slot(conn, user, slot):
    await manage(conn, user)
    owned = await repo.one(
        conn,
        SLOTS + " and sl.id=%s and s.provider_subject_id=%s for update of sl",
        (slot, user),
    )
    if not owned:
        refuse("Tiden finns inte.", 404)
    busy = await repo.one(
        conn,
        "select 1 from app.dpp_reservations r where r.slot_id=%s and (app.company_session_holds_time(r.id) or (r.state='active' and r.expires_at>now()))",
        (slot,),
    )
    if busy:
        refuse("Tiden har redan reserverats eller bokats.")
    await conn.execute(
        "update app.dpp_practice_slots set withdrawn_at=coalesce(withdrawn_at,clock_timestamp()) where id=%s",
        (slot,),
    )
    return {"withdrawn": True}


async def reserve(conn, user, data, *, customer, environment, account):
    from .company_session_documents import accounting_facts, sale_decision

    await active(conn, user)
    if not (
        settings.company_session_calendar_enabled
        and settings.company_session_checkout_enabled
    ):
        refuse("Nya bokningar är stängda.", 403)
    if (
        data.window_id is not None
        and data.starts_at is not None
        and data.slot_id is None
    ):
        slot_id = await availability.select_slot(conn, user, data)
    elif data.slot_id is not None and data.window_id is None and data.starts_at is None:
        slot_id = data.slot_id
    else:
        refuse("Välj en ledig starttid.", 422)
    order_id = uuid5(data.request_id, str(user))
    selected = await repo.one(conn, SLOTS + " and sl.id=%s", (slot_id,))
    if not selected or str(selected["performer_id"]) == str(user):
        refuse("Tiden kan inte bokas.")
    try:
        preparation_answer = normalize_preparation_answer(data.preparation_answer)
    except ValueError as error:
        refuse(str(error), 422)
    if preparation_answer is not None and not selected["preparation_question"]:
        refuse("Det finns ingen fråga att besvara för den här bokningen.", 422)
    if data.window_id is None:
        await shared._end_lapsed_reservations(
            conn, str(selected["performer_id"]), str(user)
        )
    old = await repo.one(
        conn,
        "select p.*,o.user_id from app.company_session_purchases p join app.orders o on o.id=p.order_id where order_id=%s",
        (order_id,),
    )
    if old:
        facts = old["frozen_facts"]
        if (
            str(old["user_id"]) != str(user)
            or facts["offer"]["slot_id"] != str(slot_id)
            or facts["offer"]["revision_id"] != str(data.revision_id)
            or facts["offer"]["price_ore"] != data.price_ore
            or (old["terms_digest"], old["terms_version"])
            != (data.terms_digest, data.terms_version)
            or facts["early_start"] != data.early_start
            or (
                data.booking_sms is not None
                and facts.get("booking_sms", False) != data.booking_sms
            )
        ):
            refuse("Det här köpförsöket hör till en annan beställning.")
        if not old["confirmed_at"] and not sale_decision(selected):
            refuse("Erbjudandet är stängt för nya köp.")
        return order_id
    if (data.terms_digest, data.terms_version) != (DIGEST, VERSION):
        refuse("Villkoren har ändrats. Läs dem igen innan du beställer.")
    row = await repo.one(
        conn, SLOTS + OPEN + " and sl.id=%s for update of sl", (user, slot_id)
    )
    decision = sale_decision(row) if row else None
    if not decision:
        refuse("Tiden är inte längre ledig.")
    if row["company_availability_id"] is not None and not availability.allowed(
        row["starts_at"], row["start_minutes"]
    ):
        refuse("Välj en av de erbjudna starttiderna.", 422)
    if (
        str(row["revision_id"]) != str(data.revision_id)
        or row["price_ore"] != data.price_ore
    ):
        refuse("Erbjudandet har ändrats. Kontrollera priset och tiden igen.")
    if (
        row["starts_at"] < await repo.now(conn) + timedelta(days=14)
        and not data.early_start
    ):
        refuse("För den här tiden behöver du uttryckligen begära tidig start.")
    if data.booking_sms and (
        environment != "live" or not booking_sms_transport.enabled()
    ):
        refuse(
            "Sms är inte tillgängligt just nu. Öppna bokningen igen för att fortsätta."
        )
    if data.booking_sms and not booking_sms_transport.swedish_mobile(data.telephone):
        refuse("För boknings-sms behöver du ange ett svenskt mobilnummer.", 422)
    if not data.telephone:
        refuse("Ange telefonnumret som Alex ska ringa, med landskod.", 422)
    from . import company_session_catalog as catalog

    mapping = await catalog.mapping(conn, row["revision_id"], environment)
    if not catalog.valid(
        mapping, row["revision_id"], row["price_ore"], account, offer=row
    ):
        refuse("Erbjudandets Stripe-pris behöver kontrolleras.")
    participants = await repo.many(
        conn,
        """select user_id from app.auth_subjects where user_id=any(%s::uuid[]) and deletion_state='active'
           order by user_id for share""",
        ([str(user), str(row["performer_id"])],),
    )
    if len(participants) != 2:
        refuse("Den här bokningen är inte längre tillgänglig.")
    res = await repo.one(
        conn,
        """with n as (select clock_timestamp() as t)
      insert into app.dpp_reservations(slot_id,provider_subject_id,recipient_subject_id,starts_at,ends_at,reserved_at,expires_at)
      select %s,%s,%s,%s,%s,t,t+interval '30 minutes' from n returning id""",
        (slot_id, row["performer_id"], user, row["starts_at"], row["ends_at"]),
    )
    await conn.execute(
        """insert into app.orders(id,user_id,order_type,session_reservation_id,product_key,amount_cents,currency,
        provider,provider_environment,stripe_customer_id,provider_customer_id) values(%s,%s,'own_session',%s,%s,%s,'sek','stripe',%s,%s,%s)""",
        (
            order_id,
            user,
            res["id"],
            "own_session:" + str(row["revision_id"]),
            row["price_ore"],
            environment,
            customer,
            customer,
        ),
    )
    buyer = await repo.one(conn, "select email from auth.users where id=%s", (user,))
    if not buyer or not buyer["email"]:
        refuse("Din e-postadress behövs för avtalsbekräftelsen.", 422)
    # The version owns the question; personal preparation stays erasable.
    frozen_offer = offer_facts(row)
    frozen_offer.pop("preparation_question", None)
    facts = {
        "offer": frozen_offer,
        "accounting": accounting_facts(decision),
        **({"booking_sms": True} if data.booking_sms else {}),
        "stripe_price_id": mapping["provider_price_id"],
        "delivery_email": buyer["email"],
        "request_id": str(data.request_id),
        "account": account,
        "early_start": data.early_start,
        "terms": TERMS,
    }
    await conn.execute(
        """insert into app.company_session_purchases(order_id,reservation_id,terms_version,terms_digest,frozen_facts)
        values(%s,%s,%s,%s,%s)""",
        (order_id, res["id"], VERSION, DIGEST, Jsonb(facts)),
    )
    await conn.execute(
        """insert into app.company_session_contacts(order_id,callback_number,purge_at,preparation_answer)
        select %s,%s,expires_at,%s from app.dpp_reservations where id=%s""",
        (order_id, data.telephone, preparation_answer, res["id"]),
    )
    return order_id
