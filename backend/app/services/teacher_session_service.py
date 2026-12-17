
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from ..repositories import practice_bookings as bookings
from ..repositories import pro as repo
from . import connect_provider_adapter as adapter
from . import seller_money_gate as gate
from . import session_categories as categories

TEACHER_SESSIONS_LIT = False
COMMERCE_AUTHORITY = "contracts/teacher_session_seller_amendment_contract.md"
PRO_COMMERCE_AUTHORITY = "contracts/pro_authority_contract.md"
SELLER_ORIGINS = ("teacher", "pro")
MAX_SLOTS = 20
MAX_HORIZON_HOURS = 1000  # the snapshot admits 1080 h; leave a margin for the 30 minute freeze
MIN_LEAD_MINUTES = 60
DUPLICATE_WINDOW_MINUTES = 10  # an identical offer within this window is the same submit, not a new session

TERMS_REFS_READER = None


async def _terms_refs(conn, seller):
    if TERMS_REFS_READER is not None:
        return await TERMS_REFS_READER(conn, seller)
    from . import terms_facts_service

    return await terms_facts_service.terms_refs_reader(conn, seller)


class SessionError(Exception):
    def __init__(self, code: str, status_code: int = 409, reason: str | None = None):
        super().__init__(code)
        self.code, self.status_code, self.reason = code, status_code, reason


def _iso(value):
    return value.isoformat() if isinstance(value, datetime) else value


async def _seller(conn, subject_id: str) -> dict:
    """An active account with a selling ground: the teaching role, a Pro family right (live or ended, so a
    seller keeps reading what was sold) or own Pro sessions. Anyone else is not a seller: ``not_found``.
    What may be published now is decided by ``_basis``."""
    row = await repo.subject(conn, str(subject_id))
    if not row or row["deletion_state"] != "active":
        raise SessionError("not_found", 404)
    if row["role"] != "teacher" and not await repo.one(
            conn, "select 1 from app.pro_family_rights where user_id=%s union all "
            "select 1 from app.dpp_practice_sessions where provider_subject_id=%s and origin='pro' limit 1",
            (str(subject_id), str(subject_id))):
        raise SessionError("not_found", 404)
    return row


async def _basis(conn, row, family_id, at) -> tuple[str, str | None]:
    """The selling ground for a new offer: the teaching role, or a live Pro right in ``family_id`` now."""
    if row["role"] == "teacher":
        if family_id is not None:
            raise SessionError("request_invalid", 422)
        return "teacher", None
    if family_id is None:
        raise SessionError("pro_right_missing", 409)
    try:
        family = str(UUID(str(family_id)))
    except (ValueError, TypeError):
        raise SessionError("request_invalid", 422)
    decision = await gate.pro_seller_right_gate(conn, str(row["user_id"]), family, at, "paid_booking")
    if decision["result"] != "allowed":
        raise SessionError("pro_right_missing", 409, reason=decision.get("reason"))
    return "pro", family


async def seller_families(conn, subject_id) -> dict:
    """Where the caller may publish now: ``teacher`` with no family, or ``pro`` with each family whose C4 gate allows."""
    row = await repo.subject(conn, str(subject_id))
    if not row or row["deletion_state"] != "active":
        raise SessionError("not_found", 404)
    if row["role"] == "teacher":
        return {"basis": "teacher", "families": []}
    now = await repo.now(conn)
    families = []
    for right in await repo.rights(conn, str(subject_id)):
        if right["ended_at"] is not None:
            continue
        decision = await gate.pro_seller_right_gate(conn, str(subject_id), str(right["course_family_id"]), now, "paid_booking")
        if decision["result"] == "allowed":
            families.append({"family_id": str(right["course_family_id"]), "title": right["family_title"]})
    return {"basis": "pro" if families else None, "families": families}


async def create_offer(conn, teacher_id, *, title: str, duration_minutes: int, price_ore: int, starts: list[datetime],
                       family_id=None, category_id=None, category_name=None) -> dict:
    teacher_id = str(teacher_id)
    seller = await _seller(conn, teacher_id)
    title = (title or "").strip()
    if not title or len(title) > 120:
        raise SessionError("request_invalid", 422)
    if not (isinstance(duration_minutes, int) and 15 <= duration_minutes <= 180 and duration_minutes % 5 == 0):
        raise SessionError("request_invalid", 422)
    if not (isinstance(price_ore, int) and 20000 <= price_ore <= 2000000 and price_ore % 100 == 0):
        raise SessionError("request_invalid", 422)
    if not starts or len(starts) > MAX_SLOTS or any(s.tzinfo is None for s in starts):
        raise SessionError("request_invalid", 422)
    now = await repo.now(conn)
    ordered = sorted({s.astimezone(timezone.utc) for s in starts})
    if len(ordered) != len(starts):
        raise SessionError("request_invalid", 422)
    length = timedelta(minutes=duration_minutes)
    for first, second in zip(ordered, ordered[1:]):
        if second < first + length:
            raise SessionError("slots_overlap", 422)
    if ordered[0] < now + timedelta(minutes=MIN_LEAD_MINUTES) or ordered[-1] > now + timedelta(hours=MAX_HORIZON_HOURS):
        raise SessionError("slot_time_invalid", 422)
    origin, family = await _basis(conn, seller, family_id, now)
    await repo.lock(conn, [teacher_id])
    if origin == "pro" and (category_id is not None or category_name is not None):
        raise SessionError("request_invalid",422)
    category = await categories.resolve(conn, teacher_id, category_id, category_name)
    # A repeated submit (double click, client retry) of the very same offer returns the offer already made.
    same = await repo.one(
        conn,
        "select s.id from app.dpp_practice_sessions s join app.dpp_session_revisions v on v.session_id=s.id "
        "where s.origin=%s and s.family_id is not distinct from %s::uuid and s.provider_subject_id=%s and v.title=%s and v.duration_minutes=%s and v.price_ore=%s "
        "and (to_jsonb(s)->>'teacher_category_id') is not distinct from %s::text "
        "and s.opened_at > clock_timestamp() - make_interval(mins => %s) "
        "and array(select sl.starts_at from app.dpp_practice_slots sl where sl.session_revision_id=v.id order by sl.starts_at) = %s::timestamptz[] "
        "order by s.opened_at desc limit 1",
        (origin, family, teacher_id, title, duration_minutes, price_ore, str(category) if category else None, DUPLICATE_WINDOW_MINUTES, ordered),
    )
    if same:
        return await read_offer(conn, teacher_id, str(same["id"]))
    if category:
        session = await repo.one(conn, "insert into app.dpp_practice_sessions(provider_subject_id,origin,teacher_category_id) values(%s,%s,%s) returning id",(teacher_id,origin,category))
    else:
        session = await repo.one(conn, "insert into app.dpp_practice_sessions(provider_subject_id,origin,family_id) values(%s,%s,%s) returning id",
                             (teacher_id, origin, family))
    revision = await repo.one(
        conn,
        "insert into app.dpp_session_revisions(session_id,revision,mode,title,method_version_id,duration_minutes,practice_price_minor,commerce_authority_ref,price_ore) "
        "values(%s,1,'pro',%s,null,%s,null,%s,%s) returning id",
        (session["id"], title, duration_minutes, COMMERCE_AUTHORITY if origin == "teacher" else PRO_COMMERCE_AUTHORITY, price_ore),
    )
    for start in ordered:
        await repo.one(
            conn,
            "insert into app.dpp_practice_slots(session_revision_id,starts_at,ends_at,local_start,timezone_name,utc_offset_minutes) "
            "values(%s,%s,%s,%s at time zone 'Europe/Stockholm','Europe/Stockholm',"
            "(extract(epoch from ((%s at time zone 'Europe/Stockholm')-(%s at time zone 'UTC')))/60)::int) returning id",
            (revision["id"], start, start + length, start, start, start),
        )
    return await read_offer(conn, teacher_id, str(session["id"]))


_OFFER_SQL = """
select s.id as session_id, to_jsonb(s)->>'teacher_category_id' as category_id, s.origin, s.family_id, f.name as family_title, v.id as revision_id, v.title, v.duration_minutes, v.price_ore,
       sl.id as slot_id, sl.starts_at, sl.ends_at, sl.withdrawn_at,
       exists(select from app.dpp_reservations r where r.slot_id=sl.id and r.state='active' and r.expires_at>clock_timestamp()) as reserved,
       exists(select from app.dpp_reservations r join app.dpp_paid_booking b on b.reservation_id=r.id
              where r.slot_id=sl.id and {holds}) as booked
from app.dpp_practice_sessions s
join app.dpp_session_revisions v on v.session_id=s.id
join app.dpp_practice_slots sl on sl.session_revision_id=v.id
left join app.course_families f on f.id=s.family_id
where s.origin in ('teacher','pro') and s.provider_subject_id=%s
  and not exists(select from app.seller_session_offer_versions ov where ov.session_id=s.id) {extra}
order by sl.starts_at, sl.id
"""


def _slot_state(row, now):
    if row["withdrawn_at"] is not None:
        return "withdrawn"
    if row["booked"]:
        return "booked"
    if row["reserved"]:
        return "reserved"
    return "past" if row["starts_at"] <= now else "open"


async def _offers(conn, teacher_id: str, only_session: str | None = None) -> list[dict]:
    extra, params = "", [teacher_id]
    if only_session:
        extra, params = "and s.id=%s", [teacher_id, only_session]
    rows = await repo.many(conn, _OFFER_SQL.format(extra=extra, holds=bookings.paid_holds_time("b")), tuple(params))
    now = await repo.now(conn)
    offers: dict[str, dict] = {}
    for row in rows:
        offer = offers.setdefault(str(row["session_id"]), {
            "session_id": str(row["session_id"]), "title": row["title"], "duration_minutes": row["duration_minutes"],
            "price_ore": row["price_ore"], "currency": "SEK", "slots": [], "basis": row["origin"],
            "category_id": row["category_id"], "family_id": str(row["family_id"]) if row["family_id"] else None, "family_title": row["family_title"],
        })
        offer["slots"].append({"slot_id": str(row["slot_id"]), "starts_at": _iso(row["starts_at"]), "ends_at": _iso(row["ends_at"]),
                               "state": _slot_state(row, now)})
    items = list(offers.values())
    await categories.add_names(conn, items)
    return items


async def read_offer(conn, teacher_id, session_id: str) -> dict:
    offers = await _offers(conn, str(teacher_id), session_id)
    if not offers:
        raise SessionError("not_found", 404)
    return offers[0]


async def list_mine(conn, teacher_id) -> dict:
    await _seller(conn, str(teacher_id))
    return {"offers": await _offers(conn, str(teacher_id))}


async def withdraw_slot(conn, teacher_id, slot_id) -> dict:
    teacher_id = str(teacher_id)
    await _seller(conn, teacher_id)
    await repo.lock(conn, [teacher_id])
    row = await repo.one(
        conn,
        "select sl.id, sl.withdrawn_at from app.dpp_practice_slots sl join app.dpp_session_revisions v on v.id=sl.session_revision_id "
        "join app.dpp_practice_sessions s on s.id=v.session_id where sl.id=%s and s.origin in ('teacher','pro') and s.provider_subject_id=%s for update of sl",
        (str(slot_id), teacher_id),
    )
    if not row:
        raise SessionError("not_found", 404)
    if row["withdrawn_at"] is not None:
        return {"slot_id": str(slot_id), "state": "withdrawn"}
    busy = await repo.one(
        conn,
        "select 1 from app.dpp_reservations r left join app.dpp_paid_booking b on b.reservation_id=r.id "
        "where r.slot_id=%s and ((r.state='active' and r.expires_at>clock_timestamp()) or (b.id is not null and "
        + bookings.paid_holds_time("b") + ")) limit 1",
        (str(slot_id),),
    )
    if busy:
        raise SessionError("slot_in_use", 409)
    await conn.execute("update app.dpp_practice_slots set withdrawn_at=clock_timestamp() where id=%s", (str(slot_id),))
    return {"slot_id": str(slot_id), "state": "withdrawn"}


# A time is offered only while its seller still has the ground it was published on: the teaching role, or
# a live Pro family right with an active diploma in the session's family. The full gate decides at reservation.
# A seller whose requested debt is overdue and still open shows no free times (SV 12.3, slot 0214).
LIVE_SELLER = """(((s.origin='teacher' and a.role='teacher')
     or (s.origin='pro' and exists(select from app.pro_family_rights fr join app.credentials cr on cr.id=fr.credential_id
          where fr.user_id=s.provider_subject_id and fr.course_family_id=s.family_id and fr.ended_at is null and cr.status='active')))
     and not """ + bookings.seller_debt_stopped("s.provider_subject_id") + ")"


async def list_open(conn, limit: int = 100) -> dict:
    rows = await repo.many(
        conn,
        f"""
        select s.provider_subject_id as teacher_id, p.display_name, v.title, v.duration_minutes, v.price_ore,
               sl.id as slot_id, sl.starts_at, sl.ends_at, s.origin as basis, f.name as family_title, to_jsonb(s)->>'teacher_category_id' as category_id
        from app.dpp_practice_sessions s
        join app.dpp_session_revisions v on v.session_id=s.id
        join app.dpp_practice_slots sl on sl.session_revision_id=v.id
        join app.auth_subjects a on a.user_id=s.provider_subject_id and a.deletion_state='active'
        left join app.profiles p on p.user_id=s.provider_subject_id
        left join app.course_families f on f.id=s.family_id
        where {LIVE_SELLER} and sl.seller_availability_id is null
          and sl.withdrawn_at is null and sl.starts_at>clock_timestamp()+interval '1 hour'
          and not exists(select from app.seller_session_breaks pause where pause.seller_user_id=s.provider_subject_id
            and pause.withdrawn_at is null and tstzrange(pause.starts_at,pause.ends_at,'[)') && tstzrange(sl.starts_at,sl.ends_at,'[)'))
          and not {bookings.company_time_conflict('s.provider_subject_id')}
          and not exists(select from app.dpp_reservations r where r.slot_id=sl.id and r.state='active' and r.expires_at>clock_timestamp())
          and not exists(select from app.dpp_reservations r join app.dpp_paid_booking b on b.reservation_id=r.id
                         where r.slot_id=sl.id and {bookings.paid_holds_time("b")})
        order by sl.starts_at, sl.id limit %s
        """,
        (max(1, min(int(limit), 200)),),
    )
    slots = [{**{k: _iso(v) for k, v in dict(r).items() if k not in ("teacher_id", "slot_id")},
                       "teacher_id": str(r["teacher_id"]), "slot_id": str(r["slot_id"]), "currency": "SEK"} for r in rows]
    await categories.add_names(conn,slots)
    return {"slots": slots}


async def _end_lapsed_reservations(conn, seller: str, buyer: str) -> None:
    pair = [seller, buyer]
    lapsed = await repo.many(
        conn,
        f"select r.provider_subject_id, r.recipient_subject_id from app.dpp_reservations r where {bookings.LAPSED_RESERVATION} "
        "and (r.provider_subject_id=any(%s::uuid[]) or r.recipient_subject_id=any(%s::uuid[]))",
        (pair, pair),
    )
    subjects = sorted({seller, buyer} | {str(row[key]) for row in lapsed for key in ("provider_subject_id", "recipient_subject_id")})
    await repo.lock(conn, subjects)
    if lapsed:
        await bookings.expire_reservations(conn, subjects)


async def reserve(conn, buyer_id, slot_id, *, at: datetime | None = None) -> dict:
    """Discover the seller, lock the common participant closure, then reread every fact."""
    row = await repo.one(
        conn,
        "select s.provider_subject_id from app.dpp_practice_slots sl "
        "join app.dpp_session_revisions v on v.id=sl.session_revision_id "
        "join app.dpp_practice_sessions s on s.id=v.session_id "
        "where sl.id=%s and s.origin in ('teacher','pro')",
        (str(slot_id),),
    )
    if not row:
        raise SessionError("not_found", 404)
    await _end_lapsed_reservations(conn, str(row["provider_subject_id"]), str(buyer_id))
    return await _reserve_locked(conn, buyer_id, slot_id, at=at)


async def _reserve_locked(conn, buyer_id, slot_id, *, at: datetime | None = None) -> dict:
    """Freeze a 30 minute reservation and its price only when the composed gate allows it now."""
    buyer_id = str(buyer_id)
    buyer = await repo.subject(conn, buyer_id)
    if not buyer or buyer["deletion_state"] != "active":
        raise SessionError("not_found", 404)
    slot = await repo.one(
        conn,
        "select sl.id, sl.starts_at, sl.ends_at, sl.withdrawn_at, s.provider_subject_id as seller, s.family_id, v.price_ore "
        "from app.dpp_practice_slots sl join app.dpp_session_revisions v on v.id=sl.session_revision_id "
        "join app.dpp_practice_sessions s on s.id=v.session_id where sl.id=%s and s.origin in ('teacher','pro')",
        (str(slot_id),),
    )
    if not slot or slot["withdrawn_at"] is not None:
        raise SessionError("not_found", 404)
    seller = str(slot["seller"])
    if seller == buyer_id:
        raise SessionError("own_session", 409)
    instant = at or await repo.now(conn)
    family = str(slot["family_id"]) if slot["family_id"] else None  # a Pro session's family; None for a teacher's
    decision = await gate.seller_money_gate(conn, seller, family, instant, "paid_booking")
    if decision["result"] != "allowed":
        raise SessionError("money_not_open", 409, reason=decision.get("reason"))
    if adapter.server_mode() != "test":
        raise SessionError("live_not_commissioned", 409)
    if (await repo.one(conn, f"select {bookings.seller_debt_stopped('%s::uuid')} as stopped", (seller,)))["stopped"]:
        raise SessionError("seller_debt_overdue", 409)  # SV 12.3: no new paid booking while an overdue debt is unpaid
    try:
        terms_ref, status_ref = await _terms_refs(conn, seller)
    except Exception:
        terms_ref = status_ref = None
    if not terms_ref or not status_ref:
        raise SessionError("seller_terms_unavailable", 409)
    reserved_at = await repo.now(conn)
    expires_at = reserved_at + timedelta(minutes=30)
    reservation_id = uuid4()
    try:
        await conn.execute(
            "insert into app.dpp_reservations(id,slot_id,provider_subject_id,recipient_subject_id,starts_at,ends_at,reserved_at,expires_at) values(%s,%s,%s,%s,%s,%s,%s,%s)",
            (reservation_id, slot["id"], seller, buyer_id, slot["starts_at"], slot["ends_at"], reserved_at, expires_at),
        )
        await conn.execute(
            "insert into app.dpp_price_snapshot(reservation_id,mode,slot_id,seller,buyer,family_id,start_at,end_at,frozen_at,expires_at,gross_ore,currency,terms_ref,seller_status_ref,rounding_ref) "
            "values(%s,'test',%s,%s,%s,%s,%s,%s,%s,%s,%s,'SEK',%s,%s,'C5B-Q01')",
            (reservation_id, slot["id"], seller, buyer_id, family, slot["starts_at"], slot["ends_at"], reserved_at, expires_at, slot["price_ore"], terms_ref, status_ref),
        )
    except Exception as exc:  # the substrate's guards decide: overlap, time already booked, slot gone
        raise SessionError("slot_unavailable", 409) from exc
    return {"reservation_id": str(reservation_id), "slot_id": str(slot["id"]), "expires_at": _iso(expires_at),
            "price_ore": slot["price_ore"], "currency": "SEK", "state": "waiting_payment"}


async def release_reservation(conn, buyer_id, reservation_id) -> dict:
    """Cancel before payment: only a reservation without a verified charge can be released."""
    buyer_id = str(buyer_id)
    reservation_sql = (
        "select r.id, r.state, exists(select from app.dpp_verified_charge c where c.reservation_id=r.id) as paid "
        "from app.dpp_reservations r join app.dpp_price_snapshot sn on sn.reservation_id=r.id "
        "where r.id=%s and r.recipient_subject_id=%s "
        "and not exists(select from app.company_session_purchases p where p.reservation_id=r.id)"
    )
    params = (str(reservation_id), buyer_id)
    if not await repo.one(conn, reservation_sql, params):
        raise SessionError("not_found", 404)
    await conn.execute("select app.dpp_lock_paid_reservation(%s)", (str(reservation_id),))
    # Re-read after the common subject -> slot -> reservation -> money locks.
    # A capture that won the lock first must prevent an unpaid release.
    row = await repo.one(conn, reservation_sql + " for update of r", params)
    if not row:
        raise SessionError("not_found", 404)
    if row["paid"]:
        raise SessionError("payment_verified", 409)
    if row["state"] == "active":
        await conn.execute("update app.dpp_reservations set state='released', terminal_at=clock_timestamp() where id=%s", (str(reservation_id),))
    from . import teacher_checkout_service as checkout  # late import: the checkout service imports this module
    checkout_state = await checkout.expire_after_release(conn, reservation_id)
    return {"reservation_id": str(reservation_id), "state": "released", "checkout": checkout_state}


_BOOKINGS_SQL = """
select r.id as reservation_id, r.state as reservation_state, r.expires_at, r.starts_at, r.ends_at,
       r.provider_subject_id as seller, r.recipient_subject_id as buyer, v.title, v.duration_minutes,
       sn.gross_ore, sn.mode, c.verified_at, b.id as booking_id,
       coalesce(a.amount_ore,ur.amount_ore) as refunded_ore, coalesce(a.booked_on,ur.booked_on) as refund_date,
       uq.reservation_id as unbooked_request_id, ur.reservation_id as unbooked_refund_id,
       exists(select from app.dpp_unbooked_refund_attempts ua where ua.reservation_id=r.id and ua.phase='intent') as unbooked_intent,
       (select ua.outcome from app.dpp_unbooked_refund_attempts ua where ua.reservation_id=r.id and ua.phase='result'
        order by ua.attempt_no desc limit 1) as unbooked_outcome,
       exists(select from app.dpp_money_event_receipt er where er.reservation_id=r.id and er.outcome='accepted'
          and (er.event_type in ('charge.dispute.created','charge.dispute.funds_withdrawn','charge.dispute.closed')
            or (er.event_type in ('charge.refunded','refund.updated') and er.work_status='review'))) as unbooked_review,
       pr.display_name as seller_name, ta.status_declaration as seller_status, ba.version_ref as buyer_terms_version
from app.dpp_reservations r
join app.dpp_practice_slots sl on sl.id=r.slot_id
join app.dpp_session_revisions v on v.id=sl.session_revision_id
join app.dpp_practice_sessions s on s.id=v.session_id and s.origin in ('teacher','pro')
left join app.dpp_price_snapshot sn on sn.reservation_id=r.id
left join app.dpp_verified_charge c on c.reservation_id=r.id
left join app.dpp_paid_booking b on b.reservation_id=r.id
left join app.dpp_booking_adjustment a on a.booking_id=b.id and a.event_kind='refund'
left join app.dpp_unbooked_refund_requests uq on uq.reservation_id=r.id
left join app.dpp_unbooked_refund_receipts ur on ur.reservation_id=r.id
left join app.profiles pr on pr.user_id=r.provider_subject_id
left join app.dpp_seller_terms_acceptances ta on ta.id::text=sn.terms_ref and ta.seller=r.provider_subject_id
left join app.dpp_buyer_terms_acceptances ba on ba.reservation_id=r.id
where {who}=%s
order by r.starts_at desc, r.id
"""


def booking_state(row, now) -> str:
    if row.get("unbooked_refund_id") is not None:
        return "refund_completed"  # only the signed, exactly matched refund receipt
    if row.get("unbooked_request_id") is not None:
        if row.get("unbooked_review") or (row.get("unbooked_intent") and row.get("unbooked_outcome") != "created"):
            return "refund_reconciling"
        return "refund_pending"
    if row["refunded_ore"] is not None:
        return "refunded"
    if row["booking_id"] is not None:
        return "booked"
    if row["verified_at"] is not None:
        return "payment_processing"
    if row["reservation_state"] == "released":
        return "cancelled"
    if row["reservation_state"] == "active" and row["expires_at"] > now:
        return "waiting_payment"
    return "expired"


async def my_bookings(conn, subject_id, *, as_seller: bool = False) -> dict:
    subject_id = str(subject_id)
    if as_seller:
        await _seller(conn, subject_id)
    else:
        row = await repo.subject(conn, subject_id)
        if not row or row["deletion_state"] != "active":
            raise SessionError("not_found", 404)
    rows = await repo.many(conn, _BOOKINGS_SQL.format(who="r.provider_subject_id" if as_seller else "r.recipient_subject_id"), (subject_id,))
    now = await repo.now(conn)
    return {"bookings": [{
        "reservation_id": str(r["reservation_id"]), "state": booking_state(r, now), "title": r["title"],
        "starts_at": _iso(r["starts_at"]), "ends_at": _iso(r["ends_at"]), "duration_minutes": r["duration_minutes"],
        "price_ore": r["gross_ore"], "currency": "SEK", "mode": r["mode"],
        "expires_at": _iso(r["expires_at"]) if booking_state(r, now) == "waiting_payment" else None,
        "refunded_ore": r["refunded_ore"],
        # S03y: who sells and as what, frozen on the reservation; and the buyer terms bound to it, if any.
        "seller_name": r["seller_name"], "seller_status": r["seller_status"], "buyer_terms_version": r["buyer_terms_version"],
    } for r in rows]}
