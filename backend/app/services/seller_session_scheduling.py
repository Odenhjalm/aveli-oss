"""Seller-owned scheduling on the common immutable session and participant-time authority."""

from datetime import datetime, time, timedelta, timezone
import hashlib
import hmac
import json
from uuid import UUID, uuid4, uuid5

from ..config import settings
from ..repositories import practice_bookings as bookings
from ..repositories import pro as repo
from . import company_session_availability as clocks
from . import session_categories as categories
from . import teacher_session_service as sessions
from . import seller_money_gate as money_gate

STOCKHOLM = clocks.STOCKHOLM
CURRENT = "ov.withdrawn_at is null"
OFFER_SELECT = """
 select ov.id as version_id,ov.session_id,ov.notice_minutes,ov.withdrawn_at,
        s.provider_subject_id as seller,s.origin,s.family_id,s.teacher_category_id as category_id,
        f.name as family_title,cat.name as category_name,p.display_name
 from app.seller_session_offer_versions ov
 join app.dpp_practice_sessions s on s.id=ov.session_id
 left join app.course_families f on f.id=s.family_id
 left join app.teacher_session_categories cat on cat.id=s.teacher_category_id
 left join app.profiles p on p.user_id=s.provider_subject_id
"""


def refuse(code, status=409):
    raise sessions.SessionError(code, status)


def _body(data):
    return data.model_dump(mode="json", exclude={"request_id"})


def _binding(operation, target, data):
    key = settings.jwt_secret
    if not isinstance(key, str) or len(key.encode()) < 32 or key == "change-me":
        refuse("scheduling_unavailable", 503)
    payload = json.dumps(
        {"operation": operation, "target": str(target), "body": _body(data)},
        ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    ).encode()
    return hmac.new(key.encode(), b"dpp-seller-scheduling-v1\0" + payload, hashlib.sha256).digest()


async def _prior(conn, actor, operation, target, data):
    binding = _binding(operation, target, data)
    previous = await bookings.command(conn, actor, data.request_id)
    if previous and (
        previous["domain"] != "practice"
        or previous["operation"] != operation
        or str(previous["target_ref"]) != str(target)
        or not hmac.compare_digest(bytes(previous["protected_binding"] or b""), binding)
    ):
        refuse("command_conflict")
    return previous, binding


async def _record(conn, actor, operation, target, data, binding, result, family=None):
    await bookings.record_command(
        conn, actor, data.request_id, operation, family, target, binding, "recorded", result
    )


async def _active(conn, actor):
    subject = await repo.subject(conn, str(actor))
    if not subject or subject["deletion_state"] != "active":
        refuse("not_found", 404)
    return subject


async def _writable(conn, row):
    subject = await _active(conn, row["seller"])
    if row["origin"] == "teacher" and subject["role"] != "teacher":
        return False
    if not (await repo.one(
        conn, "select app.seller_session_seller_allowed(%s) as allowed", (row["session_id"],)
    ))["allowed"]:
        return False
    if row["origin"] == "pro":
        decision = await money_gate.pro_seller_right_gate(
            conn, str(row["seller"]), str(row["family_id"]), await repo.now(conn), "paid_booking"
        )
        return decision["result"] == "allowed"
    return row["origin"] == "teacher"


async def _owned(conn, actor, offer_id, *, expected=None, writable=True):
    row = await repo.one(
        conn, OFFER_SELECT + " where ov.session_id=%s and s.provider_subject_id=%s and " + CURRENT,
        (offer_id, actor),
    )
    if not row:
        refuse("not_found", 404)
    if expected is not None and str(expected) != str(row["version_id"]):
        refuse("offer_changed")
    if writable and not await _writable(conn, row):
        refuse("pro_right_missing")
    return row


async def _variants(conn, version):
    return await repo.many(
        conn, """select v.id as revision_id,v.title,v.duration_minutes,v.price_ore
          from app.seller_session_variants o join app.dpp_session_revisions v on v.id=o.revision_id
          where o.offer_version_id=%s order by v.duration_minutes""", (version,),
    )


async def _windows(conn, version):
    return await repo.many(
        conn, """select id,starts_at,ends_at,start_minutes from app.seller_session_availability
          where offer_version_id=%s and withdrawn_at is null and ends_at>clock_timestamp()
          order by starts_at,id""", (version,),
    )


async def _busy(conn, seller, first, last, buyer=None, *, include_breaks=True):
    subjects = [str(seller)] + ([str(buyer)] if buyer is not None else [])
    query = (
        """select c.starts_at,c.ends_at from app.dpp_participant_time_claims c
          where c.subject_id=any(%s::uuid[]) and c.active and c.starts_at<%s and c.ends_at>%s
          and not exists(select from app.dpp_reservations r where r.id=c.reservation_id and """
        + bookings.LAPSED_RESERVATION + """)
          union all select sn.start_at,sn.end_at
          from app.dpp_paid_booking b join app.dpp_price_snapshot sn using(reservation_id)
          where (sn.seller=any(%s::uuid[]) or sn.buyer=any(%s::uuid[]))
            and sn.start_at<%s and sn.end_at>%s and """ + bookings.paid_holds_time("b") + """
          union all select r.starts_at,r.ends_at from app.dpp_reservations r
          where (r.provider_subject_id=any(%s::uuid[]) or r.recipient_subject_id=any(%s::uuid[]))
            and r.starts_at<%s and r.ends_at>%s and app.company_session_holds_time(r.id)"""
    )
    params = [subjects, last, first, subjects, subjects, last, first, subjects, subjects, last, first]
    if include_breaks:
        query += """ union all select starts_at,ends_at from app.seller_session_breaks
          where seller_user_id=%s and withdrawn_at is null and starts_at<%s and ends_at>%s"""
        params.extend([seller, last, first])
    return await repo.many(conn, query, tuple(params))


def iter_starts(first, last, minutes, rule, busy, now, notice):
    """Read candidate starts lazily without creating a slot or another time authority."""
    # The same strict cutoff is used by the insert guard for every notice value.
    first = max(first, now + timedelta(minutes=notice, microseconds=1))
    last = min(last - timedelta(minutes=minutes), now + timedelta(hours=sessions.MAX_HORIZON_HOURS))
    length = timedelta(minutes=minutes)
    return (
        start for start, _ in clocks.offered_ranges(first, last, rule)
        if all(start >= block["ends_at"] or start + length <= block["starts_at"] for block in busy)
    )


def _starts(first, last, minutes, rule, busy, now, notice):
    return list(iter_starts(first, last, minutes, rule, busy, now, notice))


def _range(data, day):
    first = clocks.stockholm(day, data.from_time)
    last = clocks.stockholm(day, data.until_time)
    if first >= last:
        refuse("availability_invalid", 422)
    return first, last


async def _new_version(conn, actor, session, data, *, previous=None):
    version = uuid4()
    variants = sorted(data.variants, key=lambda variant: variant.duration_minutes)
    if len({v.duration_minutes for v in variants}) != len(variants):
        refuse("duplicate_duration", 422)
    await conn.execute(
        """insert into app.seller_session_offer_versions
           (id,session_id,replaces_version_id,notice_minutes,variant_count) values(%s,%s,%s,%s,%s)""",
        (version, session, previous, data.notice_minutes, len(variants)),
    )
    ordinal = (await repo.one(
        conn, "select coalesce(max(revision),0) as n from app.dpp_session_revisions where session_id=%s",
        (session,),
    ))["n"]
    origin = (await repo.one(conn, "select origin from app.dpp_practice_sessions where id=%s", (session,)))["origin"]
    for index, option in enumerate(variants, start=1):
        revision = uuid4()
        await conn.execute(
            """insert into app.dpp_session_revisions
             (id,session_id,revision,mode,title,method_version_id,duration_minutes,practice_price_minor,commerce_authority_ref,price_ore)
             values(%s,%s,%s,'pro',%s,null,%s,null,%s,%s)""",
            (revision, session, ordinal + index, data.title, option.duration_minutes,
             sessions.COMMERCE_AUTHORITY if origin == "teacher" else sessions.PRO_COMMERCE_AUTHORITY,
             option.price_ore),
        )
        await conn.execute(
            "insert into app.seller_session_variants(offer_version_id,revision_id) values(%s,%s)",
            (version, revision),
        )
    return version


async def create_offer(conn, actor, data):
    actor = str(actor)
    await repo.lock(conn, [actor])
    subject = await _active(conn, actor)
    offer_id = uuid5(UUID(actor), "seller-offer/" + str(data.request_id))
    previous, binding = await _prior(conn, actor, "seller_offer_create", offer_id, data)
    if previous:
        return {"offer_id": str(offer_id), "revision_id": str(previous["result_ref"])}
    if data.expected_revision_id is not None:
        refuse("request_invalid", 422)
    origin, family = await sessions._basis(conn, subject, data.family_id, await repo.now(conn))
    if origin == "pro" and (data.category_id is not None or data.category_name is not None):
        refuse("request_invalid", 422)
    category = await categories.resolve(conn, actor, data.category_id, data.category_name)
    await conn.execute(
        """insert into app.dpp_practice_sessions(id,provider_subject_id,origin,family_id,teacher_category_id)
           values(%s,%s,%s,%s,%s)""", (offer_id, actor, origin, family, category),
    )
    version = await _new_version(conn, actor, offer_id, data)
    await _record(conn, actor, "seller_offer_create", offer_id, data, binding, version, family)
    return {"offer_id": str(offer_id), "revision_id": str(version)}


async def edit_offer(conn, actor, offer_id, data):
    actor = str(actor)
    await repo.lock(conn, [actor])
    await _active(conn, actor)
    previous, binding = await _prior(conn, actor, "seller_offer_edit", offer_id, data)
    if previous:
        return {"offer_id": str(offer_id), "revision_id": str(previous["result_ref"])}
    if data.expected_revision_id is None:
        refuse("offer_changed")
    offer = await _owned(conn, actor, offer_id, expected=data.expected_revision_id)
    if (str(data.family_id) if data.family_id else None) != (str(offer["family_id"]) if offer["family_id"] else None):
        refuse("offer_basis_immutable", 422)
    if data.category_name is not None or (
        (str(data.category_id) if data.category_id else None)
        != (str(offer["category_id"]) if offer["category_id"] else None)
    ):
        refuse("offer_basis_immutable", 422)
    old_windows = await _windows(conn, offer["version_id"])
    await conn.execute(
        "update app.seller_session_offer_versions set withdrawn_at=clock_timestamp() where id=%s",
        (offer["version_id"],),
    )
    version = await _new_version(conn, actor, offer_id, data, previous=offer["version_id"])
    now = await repo.now(conn)
    shortest = min(v.duration_minutes for v in data.variants)
    copied = 0
    for window in old_windows:
        if _starts(window["starts_at"], window["ends_at"], shortest, window["start_minutes"], [], now, data.notice_minutes):
            await conn.execute(
                """insert into app.seller_session_availability(id,offer_version_id,starts_at,ends_at,start_minutes)
                 values(%s,%s,%s,%s,%s)""",
                (uuid5(version, str(window["id"])), version, window["starts_at"], window["ends_at"], window["start_minutes"]),
            )
            copied += 1
    await _record(conn, actor, "seller_offer_edit", offer_id, data, binding, version, offer["family_id"])
    return {"offer_id": str(offer_id), "revision_id": str(version), "copied_windows": copied}


async def remove_offer(conn, actor, offer_id, data):
    actor = str(actor)
    await repo.lock(conn, [actor])
    await _active(conn, actor)
    previous, binding = await _prior(conn, actor, "seller_offer_remove", offer_id, data)
    if previous:
        return {"removed": True}
    offer = await _owned(conn, actor, offer_id, expected=data.expected_revision_id)
    await conn.execute(
        "update app.seller_session_offer_versions set withdrawn_at=clock_timestamp() where id=%s",
        (offer["version_id"],),
    )
    await _record(conn, actor, "seller_offer_remove", offer_id, data, binding, offer["version_id"], offer["family_id"])
    return {"removed": True}


async def preview(conn, actor, offer_id, data):
    actor = str(actor)
    await repo.lock(conn, [actor])
    offer = await _owned(conn, actor, offer_id, expected=data.expected_revision_id)
    if len(data.dates) != 1:
        refuse("preview_one_day", 422)
    first, last = _range(data, data.dates[0])
    now = await repo.now(conn)
    busy = await _busy(conn, actor, first, last)
    return {"options": [
        {"title": variant["title"], "duration_minutes": variant["duration_minutes"],
         "starts": [s.isoformat() for s in _starts(
             first, last, variant["duration_minutes"], data.start_minutes, busy, now, offer["notice_minutes"]
         )]}
        for variant in await _variants(conn, offer["version_id"])
    ]}


async def add_availability(conn, actor, offer_id, data):
    actor = str(actor)
    await repo.lock(conn, [actor])
    await _active(conn, actor)
    previous, binding = await _prior(conn, actor, "seller_availability_save", offer_id, data)
    if previous:
        return {"saved": True}
    offer = await _owned(conn, actor, offer_id, expected=data.expected_revision_id)
    original = None
    if data.replaces_window_id:
        original = await repo.one(
            conn, "select * from app.seller_session_availability where id=%s and offer_version_id=%s for update",
            (data.replaces_window_id, offer["version_id"]),
        )
        if (not original or original["withdrawn_at"] is not None
                or data.dates != [original["starts_at"].astimezone(STOCKHOLM).date()]):
            refuse("availability_changed")
    variants = await _variants(conn, offer["version_id"])
    shortest = min(v["duration_minutes"] for v in variants)
    now = await repo.now(conn)
    pending = []
    for day in sorted(data.dates):
        first, last = _range(data, day)
        if last - timedelta(minutes=shortest) > now + timedelta(hours=sessions.MAX_HORIZON_HOURS):
            refuse("slot_time_invalid", 422)
        if not _starts(first, last, shortest, data.start_minutes, [], now, offer["notice_minutes"]):
            refuse("availability_no_start", 422)
        clash = await repo.one(
            conn, """select id from app.seller_session_availability
             where offer_version_id=%s and withdrawn_at is null and id is distinct from %s::uuid
             and tstzrange(starts_at,ends_at,'[)') && tstzrange(%s,%s,'[)')""",
            (offer["version_id"], data.replaces_window_id, first, last),
        )
        if clash:
            refuse("availability_overlap")
        pending.append((uuid5(data.request_id, str(offer["version_id"]) + "/" + day.isoformat()), first, last))
    if original:
        await conn.execute(
            "update app.seller_session_availability set withdrawn_at=clock_timestamp() where id=%s",
            (original["id"],),
        )
    for window, first, last in pending:
        await conn.execute(
            """insert into app.seller_session_availability(id,offer_version_id,starts_at,ends_at,start_minutes)
             values(%s,%s,%s,%s,%s)""", (window, offer["version_id"], first, last, sorted(set(data.start_minutes))),
        )
    await _record(conn, actor, "seller_availability_save", offer_id, data, binding, data.request_id, offer["family_id"])
    return {"saved": True}


async def withdraw_availability(conn, actor, window_id, data):
    actor = str(actor)
    await repo.lock(conn, [actor])
    await _active(conn, actor)
    previous, binding = await _prior(conn, actor, "seller_availability_withdraw", window_id, data)
    if previous:
        return {"withdrawn": True}
    row = await repo.one(
        conn, """select w.*,ov.session_id,s.provider_subject_id,s.family_id from app.seller_session_availability w
         join app.seller_session_offer_versions ov on ov.id=w.offer_version_id
         join app.dpp_practice_sessions s on s.id=ov.session_id
         where w.id=%s and s.provider_subject_id=%s for update of w""", (window_id, actor),
    )
    if not row:
        refuse("not_found", 404)
    await _owned(conn, actor, row["session_id"], expected=row["offer_version_id"])
    if row["withdrawn_at"] is None:
        await conn.execute(
            "update app.seller_session_availability set withdrawn_at=clock_timestamp() where id=%s", (window_id,),
        )
    await _record(conn, actor, "seller_availability_withdraw", window_id, data, binding, window_id, row["family_id"])
    return {"withdrawn": True}


async def add_breaks(conn, actor, data, replacing=None):
    actor = str(actor)
    await repo.lock(conn, [actor])
    await _active(conn, actor)
    operation = "seller_break_edit" if replacing else "seller_break_create"
    target = replacing or UUID(actor)
    previous, binding = await _prior(conn, actor, operation, target, data)
    if previous:
        return {"saved": True}
    rights = await sessions.seller_families(conn, actor)
    if rights["basis"] is None:
        refuse("pro_right_missing")
    original = None
    if replacing:
        original = await repo.one(
            conn, "select * from app.seller_session_breaks where id=%s and seller_user_id=%s for update",
            (replacing, actor),
        )
        if (not original or original["withdrawn_at"] is not None
                or data.dates != [original["starts_at"].astimezone(STOCKHOLM).date()]):
            refuse("break_changed")
    now = await repo.now(conn)
    pending = []
    for day in sorted(data.dates):
        first, last = _range(data, day)
        if last <= now or first > now + timedelta(hours=sessions.MAX_HORIZON_HOURS):
            refuse("slot_time_invalid", 422)
        overlap = await repo.one(
            conn, """select id from app.seller_session_breaks where seller_user_id=%s
             and withdrawn_at is null and id is distinct from %s::uuid
             and tstzrange(starts_at,ends_at,'[)') && tstzrange(%s,%s,'[)')""",
            (actor, replacing, first, last),
        )
        if overlap:
            refuse("break_overlap")
        held = await _busy(conn, actor, first, last, include_breaks=False)
        if held:
            refuse("break_reserved")
        pending.append((uuid5(data.request_id, actor + "/" + day.isoformat()), first, last))
    if original:
        await conn.execute(
            "update app.seller_session_breaks set withdrawn_at=clock_timestamp() where id=%s", (replacing,),
        )
    for ref, first, last in pending:
        await conn.execute(
            "insert into app.seller_session_breaks(id,seller_user_id,starts_at,ends_at) values(%s,%s,%s,%s)",
            (ref, actor, first, last),
        )
    await _record(conn, actor, operation, target, data, binding, data.request_id)
    return {"saved": True}


async def withdraw_break(conn, actor, break_id, data):
    actor = str(actor)
    await repo.lock(conn, [actor])
    await _active(conn, actor)
    previous, binding = await _prior(conn, actor, "seller_break_withdraw", break_id, data)
    if previous:
        return {"withdrawn": True}
    if (await sessions.seller_families(conn, actor))["basis"] is None:
        refuse("pro_right_missing")
    row = await repo.one(
        conn, "select withdrawn_at from app.seller_session_breaks where id=%s and seller_user_id=%s for update",
        (break_id, actor),
    )
    if not row:
        refuse("not_found", 404)
    if row["withdrawn_at"] is None:
        await conn.execute("update app.seller_session_breaks set withdrawn_at=clock_timestamp() where id=%s", (break_id,))
    await _record(conn, actor, "seller_break_withdraw", break_id, data, binding, break_id)
    return {"withdrawn": True}


async def projection(conn, actor):
    actor = str(actor)
    await _active(conn, actor)
    rights = await sessions.seller_families(conn, actor)
    can_create = rights["basis"] is not None
    offers = []
    for row in await repo.many(
        conn, OFFER_SELECT + " where s.provider_subject_id=%s and " + CURRENT + " order by ov.created_at,ov.id",
        (actor,),
    ):
        options = await _variants(conn, row["version_id"])
        writable = await _writable(conn, row)
        windows = await _windows(conn, row["version_id"])
        offers.append({
            "offer_id": str(row["session_id"]), "session_id": str(row["session_id"]),
            "revision_id": str(row["version_id"]), "title": options[0]["title"],
            "basis": row["origin"], "family_id": str(row["family_id"]) if row["family_id"] else None,
            "family_title": row["family_title"], "category_id": str(row["category_id"]) if row["category_id"] else None,
            "category_name": row["category_name"], "notice_minutes": row["notice_minutes"],
            "variants": [{"revision_id": str(v["revision_id"]), "duration_minutes": v["duration_minutes"],
                          "price_ore": v["price_ore"]} for v in options],
            "windows": [{
                "id": str(w["id"]), "starts_at": w["starts_at"].isoformat(), "ends_at": w["ends_at"].isoformat(),
                "start_minutes": list(w["start_minutes"]), "actions": ["edit", "withdraw"] if writable else [],
            } for w in windows],
            "actions": ["edit", "remove", "add_availability", "preview_availability"] if writable else [],
        })
    pauses = await repo.many(
        conn, """select id,starts_at,ends_at from app.seller_session_breaks
           where seller_user_id=%s and withdrawn_at is null and ends_at>clock_timestamp() order by starts_at,id""",
        (actor,),
    )
    return {
        "stockholm_today": (await repo.now(conn)).astimezone(STOCKHOLM).date().isoformat(),
        "own_offers": offers,
        "own_breaks": [{
            "id": str(p["id"]), "starts_at": p["starts_at"].isoformat(), "ends_at": p["ends_at"].isoformat(),
            "actions": ["edit", "withdraw"] if can_create else [],
        } for p in pauses],
        "categories": await categories.owned(conn, actor) if rights["basis"] == "teacher" else [],
        "actions": ["create_offer", "add_break"] if can_create else [],
    }


async def open_options(conn, actor, *, day=None, start=None, end=None, include_owner=False, owner_only=False, evaluate_actions=True):
    actor = str(actor)
    await _active(conn, actor)
    now = await repo.now(conn)
    today = now.astimezone(STOCKHOLM).date()
    last_day = (now + timedelta(hours=sessions.MAX_HORIZON_HOURS)).astimezone(STOCKHOLM).date()
    if start is None and end is None:
        day = day or today
        if day < today or day > last_day:
            refuse("slot_time_invalid", 422)
        start = clocks.stockholm(day, time(0))
        end = clocks.stockholm(day + timedelta(days=1), time(0))
    elif start is None or end is None or day is not None:
        refuse("request_invalid", 422)
    if start.tzinfo is None or end.tzinfo is None or end <= start or end - start > timedelta(days=62):
        refuse("request_invalid", 422)
    rows = await repo.many(
        conn, OFFER_SELECT + """ join app.auth_subjects a on a.user_id=s.provider_subject_id
          where """ + CURRENT + " and a.deletion_state='active' and " + sessions.LIVE_SELLER
        + (" and s.provider_subject_id=%s" if owner_only else "")
        + " order by s.id,ov.id",
        (actor,) if owner_only else (),
    )
    choices = []
    for row in rows:
        own = str(row["seller"]) == actor
        if own and not include_owner:
            continue
        if not await _writable(conn, row):
            continue
        actions = []
        # A dark financial capability has no provider-read side effect during a calendar read.
        if evaluate_actions and not own and money_gate.MONEY_DELIVERY_OPEN:
            decision = await money_gate.seller_money_gate(
                conn, str(row["seller"]), str(row["family_id"]) if row["family_id"] else None, now, "paid_booking"
            )
            if decision["result"] == "allowed" and sessions.adapter.server_mode() == "test":
                actions = ["reserve"]
        variants = await _variants(conn, row["version_id"])
        for window in await _windows(conn, row["version_id"]):
            first, last = window["starts_at"], window["ends_at"]
            if last <= start or first >= end:
                continue
            busy = await _busy(conn, row["seller"], first, last, None if own else actor)
            for variant in variants:
                for instant in _starts(
                    max(first, start), last, variant["duration_minutes"], window["start_minutes"],
                    busy, now, row["notice_minutes"],
                ):
                    if instant >= end:
                        continue
                    choices.append({
                        "offer_id": str(row["session_id"]), "session_id": str(row["session_id"]),
                        "revision_id": str(variant["revision_id"]), "window_id": str(window["id"]),
                        "starts_at": instant.isoformat(),
                        "ends_at": (instant + timedelta(minutes=variant["duration_minutes"])).isoformat(),
                        "teacher_id": str(row["seller"]), "display_name": row["display_name"],
                        "title": variant["title"], "basis": row["origin"],
                        "family_id": str(row["family_id"]) if row["family_id"] else None,
                        "family_title": row["family_title"],
                        "category_id": str(row["category_id"]) if row["category_id"] else None,
                        "category_name": row["category_name"], "duration_minutes": variant["duration_minutes"],
                        "price_ore": variant["price_ore"], "currency": "SEK", "actions": actions,
                    })
    choices.sort(key=lambda c: (c["starts_at"], c["offer_id"], c["duration_minutes"], c["revision_id"]))
    return {"options": choices, "stockholm_today": today.isoformat(),
            "selected_day": start.astimezone(STOCKHOLM).date().isoformat(), "last_day": last_day.isoformat()}


async def _reservation_replay(conn, actor, reservation_id):
    # The command identity is immutable, while the result state reflects current payment truth.
    row = await repo.one(
        conn, """select r.slot_id from app.dpp_reservations r
          where r.id=%s and r.recipient_subject_id=%s""", (reservation_id, actor),
    )
    if not row:
        refuse("not_found", 404)
    history = await sessions.my_bookings(conn, actor)
    booking = next((b for b in history["bookings"] if b["reservation_id"] == str(reservation_id)), None)
    if not booking:
        refuse("scheduling_unavailable", 503)
    return {**booking, "slot_id": str(row["slot_id"])}


async def reserve(conn, actor, data):
    actor = str(actor)
    await _active(conn, actor)
    # This first read discovers the complete lock scope; it is not authorization.
    selected = await repo.one(
        conn, OFFER_SELECT + """ join app.seller_session_variants variant on variant.offer_version_id=ov.id
          where variant.revision_id=%s""", (data.revision_id,),
    )
    if not selected:
        refuse("not_found", 404)
    seller = str(selected["seller"])
    if seller == actor:
        refuse("own_session")
    # Must precede any seller, buyer, row, window or command lock. The shared discovery
    # includes every participant in a lapsed reservation before canonical sorted locks.
    await sessions._end_lapsed_reservations(conn, seller, actor)
    previous, binding = await _prior(conn, actor, "seller_schedule_reserve", data.revision_id, data)
    if previous:
        return await _reservation_replay(conn, actor, previous["result_ref"])
    selected = await _owned(conn, seller, selected["session_id"], expected=selected["version_id"])
    window = await repo.one(
        conn, """select * from app.seller_session_availability
          where id=%s and offer_version_id=%s and withdrawn_at is null for share""",
        (data.window_id, selected["version_id"]),
    )
    variant = next((v for v in await _variants(conn, selected["version_id"])
                    if str(v["revision_id"]) == str(data.revision_id)), None)
    if not window or not variant:
        refuse("slot_unavailable")
    instant = data.starts_at.astimezone(timezone.utc)
    now = await repo.now(conn)
    finish = instant + timedelta(minutes=variant["duration_minutes"])
    if (instant < window["starts_at"] or finish > window["ends_at"]
            or instant <= now + timedelta(minutes=60)
            or instant <= now + timedelta(minutes=selected["notice_minutes"])
            or instant > now + timedelta(hours=sessions.MAX_HORIZON_HOURS)
            or not clocks.allowed(instant, window["start_minutes"])):
        refuse("slot_unavailable")
    busy = await _busy(conn, seller, instant, finish, actor)
    if busy:
        refuse("slot_unavailable")
    slot_id = uuid5(data.window_id, str(data.revision_id) + "/" + instant.isoformat())
    existing = await repo.one(conn, "select id,withdrawn_at from app.dpp_practice_slots where id=%s", (slot_id,))
    if existing and existing["withdrawn_at"] is not None:
        refuse("slot_unavailable")
    if existing is None:
        local = instant.astimezone(STOCKHOLM)
        await conn.execute(
            """insert into app.dpp_practice_slots
             (id,session_revision_id,starts_at,ends_at,local_start,timezone_name,utc_offset_minutes,seller_availability_id)
             values(%s,%s,%s,%s,%s,'Europe/Stockholm',%s,%s)""",
            (slot_id, data.revision_id, instant, finish, local.replace(tzinfo=None),
             int(local.utcoffset().total_seconds() // 60), data.window_id),
        )
    result = await sessions._reserve_locked(conn, actor, slot_id)
    await _record(
        conn, actor, "seller_schedule_reserve", data.revision_id, data, binding,
        result["reservation_id"], selected["family_id"],
    )
    return result
