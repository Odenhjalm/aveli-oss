"""Personal calendar projection over practice and paid sessions.

Open paid offers belong to the viewer. Discovery of other sellers is owned by
the current-choice C6 directory; participant reservations/sales/practice retain
their existing access rule. This read reserves nothing and moves no money.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from uuid import UUID, uuid5

from ..repositories import practice_bookings as bookings
from ..repositories import pro as repo
from .teacher_session_service import LIVE_SELLER, SessionError, booking_state

MARKETPLACE_CALENDAR_LIT = True
MAX_WINDOW_DAYS = 62
REQUIREMENT_PAID = "payment_required"          # paid: open to every member; money gate decides at reservation
REQUIREMENT_PRACTICE = "invitation_required"   # practice: a peer's invitation and a qualifying round


def _iso(value):
    return value.isoformat() if isinstance(value, datetime) else value


_OVERLAP = """exists(select from app.dpp_participant_time_claims c where c.subject_id=%(me)s and c.active
                       and tstzrange(c.starts_at,c.ends_at,'[)') && tstzrange({s},{e},'[)'))"""


async def calendar(conn, viewer_id, *, start: datetime, end: datetime) -> dict:
    viewer = str(viewer_id)
    row = await repo.subject(conn, viewer)
    if not row or row["deletion_state"] != "active":
        raise SessionError("not_found", 404)
    if start.tzinfo is None or end.tzinfo is None or end <= start or end - start > timedelta(days=MAX_WINDOW_DAYS):
        raise SessionError("request_invalid", 422)
    p = {"me": viewer, "start": start, "end": end}
    entries: list[dict] = []

    # The viewer's own fixed paid offers; other sellers are discovered only through C6.
    for r in await repo.many(conn, f"""
        select sl.id as slot_id, sl.starts_at, sl.ends_at, v.title, v.duration_minutes, v.price_ore,
               s.provider_subject_id as teacher, pr.display_name,
               {_OVERLAP.format(s='sl.starts_at', e='sl.ends_at')} as conflicts
        from app.dpp_practice_sessions s
        join app.dpp_session_revisions v on v.session_id=s.id
        join app.dpp_practice_slots sl on sl.session_revision_id=v.id
        join app.auth_subjects a on a.user_id=s.provider_subject_id and a.deletion_state='active'
        left join app.profiles pr on pr.user_id=s.provider_subject_id
        where {LIVE_SELLER} and sl.seller_availability_id is null
          and s.provider_subject_id=%(me)s
          and sl.withdrawn_at is null and sl.starts_at>clock_timestamp()+interval '1 hour'
          and not exists(select from app.seller_session_breaks pause where pause.seller_user_id=s.provider_subject_id
            and pause.withdrawn_at is null and tstzrange(pause.starts_at,pause.ends_at,'[)') && tstzrange(sl.starts_at,sl.ends_at,'[)'))
          and sl.starts_at>=%(start)s and sl.starts_at<%(end)s
          and not {bookings.company_time_conflict("s.provider_subject_id")}
          and not exists(select from app.dpp_reservations x where x.slot_id=sl.id and x.state='active' and x.expires_at>clock_timestamp())
          and not exists(select from app.dpp_reservations x join app.dpp_paid_booking b on b.reservation_id=x.id
                         where x.slot_id=sl.id and {bookings.paid_holds_time("b")})
        """, p):
        own = str(r["teacher"]) == viewer
        entries.append({
            "kind": "paid", "role": "own_offer" if own else "open", "state": "open", "ref": str(r["slot_id"]), "title": r["title"],
            "starts_at": _iso(r["starts_at"]), "ends_at": _iso(r["ends_at"]), "duration_minutes": r["duration_minutes"],
            "price_ore": r["price_ore"], "currency": "SEK", "provider_name": r["display_name"],
            "requirement": REQUIREMENT_PAID, "conflicts": bool(r["conflicts"]) and not own,
        })

    # The same seller-owned interval projection used by the booking tab; no eager slots
    # or second calendar authority. Existing materialized slots were excluded above.
    from . import seller_session_scheduling

    scheduled = await seller_session_scheduling.open_options(
        conn, viewer, start=start, end=end, include_owner=True, owner_only=True, evaluate_actions=False,
    )
    for choice in scheduled["options"]:
        own = choice["teacher_id"] == viewer
        reference = uuid5(UUID(choice["window_id"]), choice["revision_id"] + "/" + choice["starts_at"])
        entries.append({
            "kind": "paid", "role": "own_offer" if own else "open", "state": "open",
            "ref": str(reference), "title": choice["title"], "starts_at": choice["starts_at"],
            "ends_at": choice["ends_at"], "duration_minutes": choice["duration_minutes"],
            "price_ore": choice["price_ore"], "currency": "SEK", "provider_name": choice["display_name"],
            "requirement": REQUIREMENT_PAID, "conflicts": False,
        })

    # Paid, the viewer's own reservations and sales that still matter for scheduling.
    now = await repo.now(conn)
    for r in await repo.many(conn, """
        select r.id as reservation_id, r.state as reservation_state, r.expires_at, r.starts_at, r.ends_at,
               r.provider_subject_id as seller, v.title, v.duration_minutes, sn.gross_ore, c.verified_at,
               b.id as booking_id, a.amount_ore as refunded_ore
        from app.dpp_reservations r
        join app.dpp_practice_slots sl on sl.id=r.slot_id
        join app.dpp_session_revisions v on v.id=sl.session_revision_id
        join app.dpp_practice_sessions s on s.id=v.session_id and s.origin in ('teacher','pro')
        left join app.dpp_price_snapshot sn on sn.reservation_id=r.id
        left join app.dpp_verified_charge c on c.reservation_id=r.id
        left join app.dpp_paid_booking b on b.reservation_id=r.id
        left join app.dpp_booking_adjustment a on a.booking_id=b.id and a.event_kind='refund'
        where (r.recipient_subject_id=%(me)s or r.provider_subject_id=%(me)s) and r.starts_at>=%(start)s and r.starts_at<%(end)s
        """, p):
        state = booking_state(r, now)
        if state not in ("waiting_payment", "payment_verified", "booked"):
            continue
        entries.append({
            "kind": "paid", "role": "sold" if str(r["seller"]) == viewer else "my_booking", "state": state, "ref": str(r["reservation_id"]),
            "title": r["title"], "starts_at": _iso(r["starts_at"]), "ends_at": _iso(r["ends_at"]), "duration_minutes": r["duration_minutes"],
            "price_ore": r["gross_ore"], "currency": "SEK", "provider_name": None, "requirement": REQUIREMENT_PAID, "conflicts": False,
        })

    # Free practice: only what the viewer published or holds. Providers see their slot (booked or open);
    # the other participant sees the accepted booking.
    for r in await repo.many(conn, f"""
        select sl.id as slot_id, sl.starts_at, sl.ends_at, v.title, v.duration_minutes,
               exists(select from app.dpp_practice_bookings b where b.slot_id=sl.id and b.status='accepted') as booked,
               {_OVERLAP.format(s='sl.starts_at', e='sl.ends_at')} as conflicts
        from app.dpp_practice_sessions s
        join app.dpp_session_revisions v on v.session_id=s.id and v.mode='practice'
        join app.dpp_practice_slots sl on sl.session_revision_id=v.id
        where s.origin='qualification' and s.provider_subject_id=%(me)s and sl.withdrawn_at is null
          and sl.starts_at>=%(start)s and sl.starts_at<%(end)s
        """, p):
        entries.append({
            "kind": "practice", "role": "own_offer", "state": "booked" if r["booked"] else "open", "ref": str(r["slot_id"]), "title": r["title"],
            "starts_at": _iso(r["starts_at"]), "ends_at": _iso(r["ends_at"]), "duration_minutes": r["duration_minutes"],
            "price_ore": None, "currency": None, "provider_name": None, "requirement": REQUIREMENT_PRACTICE,
            "conflicts": bool(r["conflicts"]) and not r["booked"],
        })
    for r in await repo.many(conn, """
        select b.id as booking_id, b.starts_at, b.ends_at, v.title, v.duration_minutes
        from app.dpp_practice_bookings b
        join app.dpp_session_revisions v on v.id=b.session_revision_id
        where b.status='accepted' and b.recipient_subject_id=%(me)s and b.starts_at>=%(start)s and b.starts_at<%(end)s
        """, p):
        entries.append({
            "kind": "practice", "role": "my_booking", "state": "booked", "ref": str(r["booking_id"]), "title": r["title"],
            "starts_at": _iso(r["starts_at"]), "ends_at": _iso(r["ends_at"]), "duration_minutes": r["duration_minutes"],
            "price_ore": None, "currency": None, "provider_name": None, "requirement": REQUIREMENT_PRACTICE, "conflicts": False,
        })
    entries.sort(key=lambda e: (e["starts_at"], e["kind"], e["ref"]))
    return {"from": _iso(start), "to": _iso(end), "entries": entries}
