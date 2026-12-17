"""C6 seller cards and exact choices, derived without creating slots or payment facts.

Every request reads current membership, directory choice and seller grounds. This is
C5B S03y's DB-only offer qualification, never a cached or fresh provider-readiness
claim. Reservation and checkout retain their existing full financial gate.
"""

import base64
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
import heapq
import json
import secrets
from uuid import UUID

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from ..repositories import practice_bookings as bookings
from ..repositories import pro as repo
from ..utils.profile_media import resolve_profile_avatar_photo_url
from . import connect_provider_adapter as adapter
from . import seller_listing_choice_service as listing
from . import seller_listing_lifecycle as lifecycle
from . import seller_money_gate as money
from . import seller_session_scheduling as schedule
from . import teacher_session_service as sessions
from . import terms_facts_service as terms

PAGE_SIZE = 20
PREVIEW_SIZE = 3
HORIZON = timedelta(days=30)
CURSOR_AAD = b"dpp-seller-directory-cursor-v1"


@dataclass(frozen=True)
class Filters:
    family_ref: UUID | None = None
    max_price_sek: int | None = None
    duration_minutes: int | None = None
    from_date: date | None = None
    to_date: date | None = None
    channel: str = "phone"

    def __post_init__(self):
        if (self.channel != "phone"
            or self.max_price_sek is not None and (type(self.max_price_sek) is not int or not 1 <= self.max_price_sek <= 20000)
            or self.duration_minutes is not None and (type(self.duration_minutes) is not int or self.duration_minutes not in range(15, 181, 5))
            or self.from_date and self.to_date and self.from_date > self.to_date):
            listing.refuse("invalid", 422)

    def binding(self):
        return {
            "family_ref": str(self.family_ref) if self.family_ref else None,
            "max_price_sek": self.max_price_sek, "duration_minutes": self.duration_minutes,
            "from_date": self.from_date.isoformat() if self.from_date else None,
            "to_date": self.to_date.isoformat() if self.to_date else None, "channel": self.channel,
        }


def _cursor_context(actor, filters, scope):
    return {"actor": str(actor), "filters": filters.binding(), "scope": scope, "order": "start/title/ref-v1"}


def _cursor(context, after):
    nonce = secrets.token_bytes(12)
    raw = json.dumps({"context": context, "after": list(after)}, sort_keys=True, separators=(",", ":")).encode()
    encrypted = AESGCM(listing.secret(CURSOR_AAD)).encrypt(nonce, raw, CURSOR_AAD)
    return base64.urlsafe_b64encode(nonce + encrypted).decode().rstrip("=")


def _after(value, context):
    if value is None:
        return None
    try:
        if not isinstance(value, str) or not 24 <= len(value) <= 4096:
            raise ValueError()
        raw = base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)
        decoded = json.loads(AESGCM(listing.secret(CURSOR_AAD)).decrypt(raw[:12], raw[12:], CURSOR_AAD))
        after = decoded["after"]
        if decoded["context"] != context or not isinstance(after, list) or not all(isinstance(v, str) for v in after):
            raise ValueError()
        return tuple(after)
    except sessions.SessionError:
        raise
    except Exception:
        listing.refuse("invalid", 422)


def _midnight(day):
    return schedule.clocks.stockholm(day, time(0))


def _bounds(now, filters, day=None):
    first, last = now, now + HORIZON
    today = now.astimezone(schedule.STOCKHOLM).date()
    final_day = last.astimezone(schedule.STOCKHOLM).date()
    if filters.from_date and filters.from_date > today:
        first = last + timedelta(microseconds=1) if filters.from_date > final_day else _midnight(filters.from_date)
    if filters.to_date and filters.to_date < final_day:
        last = now - timedelta(microseconds=1) if filters.to_date < today else _midnight(filters.to_date + timedelta(days=1)) - timedelta(microseconds=1)
    if day is not None:
        if not now.astimezone(schedule.STOCKHOLM).date() <= day <= (now + HORIZON).astimezone(schedule.STOCKHOLM).date():
            listing.refuse("invalid", 422)
        first = max(first, _midnight(day))
        last = min(last, _midnight(day + timedelta(days=1)) - timedelta(microseconds=1))
    return first, last


def _metadata(now):
    return {
        "stockholm_today": now.astimezone(schedule.STOCKHOLM).date().isoformat(),
        "last_day": (now + HORIZON).astimezone(schedule.STOCKHOLM).date().isoformat(),
        "horizon_ends_at": (now + HORIZON).isoformat(),
    }


_COMMON = """
 select s.provider_subject_id as seller,s.id as session_id,s.origin,s.family_id,
        f.name as family_title,cat.name as category_name,p.display_name,p.avatar_media_id,
        visible.id as choice_id,v.id as revision_id,v.title,v.duration_minutes,v.price_ore,
        (select cr.title from app.pro_family_rights fr join app.credentials cr on cr.id=fr.credential_id
          where fr.user_id=s.provider_subject_id and fr.course_family_id=s.family_id
            and fr.ended_at is null and cr.status='active' order by cr.issued_at desc,cr.id limit 1) as diploma_title,
"""
_JOINS = """
 join app.auth_subjects a on a.user_id=s.provider_subject_id and a.deletion_state='active'
   and app.marketplace_listing_subject_open(a.user_id)
 join app.profiles p on p.user_id=s.provider_subject_id and length(btrim(p.display_name))>0
 left join app.course_families f on f.id=s.family_id
 left join app.teacher_session_categories cat on cat.id=s.teacher_category_id
 join lateral (select id,choice,notice_version from app.marketplace_listing_choices
   where seller_user_id=s.provider_subject_id order by sequence desc limit 1) visible
   on visible.choice and visible.notice_version=%(notice)s
"""
_WHERE = """
 where s.origin in ('teacher','pro') and s.provider_subject_id<>%(actor)s
   and v.mode='pro' and v.price_ore between 20000 and 2000000 and length(btrim(v.title))>0
   and (%(seller)s::uuid is null or s.provider_subject_id=%(seller)s::uuid)
   and (%(session)s::uuid is null or s.id=%(session)s::uuid)
   and (%(family)s::uuid is null or s.family_id=%(family)s::uuid)
   and (%(price)s::integer is null or v.price_ore<=%(price)s::integer)
   and (%(duration)s::integer is null or v.duration_minutes=%(duration)s::integer)
   and """ + sessions.LIVE_SELLER


async def _rows(conn, actor, filters, first, last, seller=None, session=None):
    if first > last:
        return []
    params = {
        "notice": listing.NOTICE_VERSION, "actor": str(actor), "seller": seller, "session": session,
        "family": filters.family_ref, "price": filters.max_price_sek * 100 if filters.max_price_sek else None,
        "duration": filters.duration_minutes, "first": first, "last": last,
    }
    scheduled = _COMMON + """'scheduled'::text as source,w.id as window_id,null::uuid as slot_id,
        w.starts_at,w.ends_at,w.start_minutes,ov.notice_minutes
 from app.dpp_practice_sessions s
 join app.seller_session_offer_versions ov on ov.session_id=s.id and ov.withdrawn_at is null
 join app.seller_session_variants variant on variant.offer_version_id=ov.id
 join app.dpp_session_revisions v on v.id=variant.revision_id
 join app.seller_session_availability w on w.offer_version_id=ov.id and w.withdrawn_at is null
 """ + _JOINS + _WHERE + " and w.starts_at<=%(last)s and w.ends_at>%(first)s"
    fixed = _COMMON + """'fixed'::text as source,null::uuid as window_id,sl.id as slot_id,
        sl.starts_at,sl.ends_at,'{}'::smallint[] as start_minutes,60 as notice_minutes
 from app.dpp_practice_sessions s join app.dpp_session_revisions v on v.session_id=s.id
 join app.dpp_practice_slots sl on sl.session_revision_id=v.id
 """ + _JOINS + _WHERE + """ and sl.seller_availability_id is null and sl.withdrawn_at is null
 and sl.starts_at>=%(first)s and sl.starts_at<=%(last)s
 and not exists(select from app.seller_session_offer_versions owned where owned.session_id=s.id)"""
    return await repo.many(conn, scheduled + " union all " + fixed, params)


async def _busy(conn, subjects, first, last):
    """Batch the existing canonical time predicates, without treating pauses as buyer holds."""
    ids = sorted(set(map(str, subjects)))
    params = {"ids": ids, "first": first, "last": last + timedelta(hours=3)}
    rows = await repo.many(conn, """
 select c.subject_id,c.starts_at,c.ends_at,false as pause from app.dpp_participant_time_claims c
 where c.subject_id=any(%(ids)s::uuid[]) and c.active and c.starts_at<%(last)s and c.ends_at>%(first)s
   and not exists(select from app.dpp_reservations r where r.id=c.reservation_id and """
        + bookings.LAPSED_RESERVATION + """)
 union all select participant.id,sn.start_at,sn.end_at,false
 from app.dpp_paid_booking b join app.dpp_price_snapshot sn using(reservation_id)
 cross join lateral (select sn.seller as id union select sn.buyer) participant
 where participant.id=any(%(ids)s::uuid[]) and sn.start_at<%(last)s and sn.end_at>%(first)s and """
        + bookings.paid_holds_time("b") + """
 union all select participant.id,r.starts_at,r.ends_at,false from app.dpp_reservations r
 cross join lateral (select r.provider_subject_id as id union select r.recipient_subject_id) participant
 where participant.id=any(%(ids)s::uuid[]) and r.starts_at<%(last)s and r.ends_at>%(first)s
   and app.company_session_holds_time(r.id)
 union all select seller_user_id,starts_at,ends_at,true from app.seller_session_breaks
 where seller_user_id=any(%(ids)s::uuid[]) and withdrawn_at is null
   and starts_at<%(last)s and ends_at>%(first)s""", params)
    result = {subject: {"holds": [], "pauses": []} for subject in ids}
    for row in rows:
        result[str(row["subject_id"])]["pauses" if row["pause"] else "holds"].append(row)
    return result


def _option(row, start):
    start = start.astimezone(timezone.utc)
    return {
        "source": row["source"], "seller_id": str(row["seller"]), "session_id": str(row["session_id"]),
        "revision_id": str(row["revision_id"]),
        "window_id": str(row["window_id"]) if row["window_id"] else None,
        "slot_id": str(row["slot_id"]) if row["slot_id"] else None,
        "starts_at": start.isoformat(), "ends_at": (start + timedelta(minutes=row["duration_minutes"])).isoformat(),
        "stockholm_day": start.astimezone(schedule.STOCKHOLM).date().isoformat(),
        "title": row["title"], "display_name": row["display_name"],
        "family_title": row["family_title"], "category_name": row["category_name"],
        "duration_minutes": row["duration_minutes"], "price_ore": row["price_ore"],
        "currency": "SEK", "channel": "phone", "actions": ["reserve"] if sessions.TEACHER_SESSIONS_LIT else [],
    }


def _option_key(option):
    return (option["starts_at"], str(option["duration_minutes"]).zfill(3), option["revision_id"],
            option["window_id"] or option["slot_id"])


def _options(row, blocks, first, last, now):
    if first > last:
        return
    length = timedelta(minutes=row["duration_minutes"])
    if row["source"] == "fixed":
        start = row["starts_at"]
        if (first <= start <= last and start > now + timedelta(minutes=row["notice_minutes"])
            and row["ends_at"] == start + length
            and all(start >= b["ends_at"] or start + length <= b["starts_at"] for b in blocks)):
            yield _option(row, start)
        return
    upper = min(row["ends_at"], last + length)
    for start in schedule.iter_starts(max(row["starts_at"], first), upper,
                                      row["duration_minutes"], row["start_minutes"], blocks, now, row["notice_minutes"]):
        yield _option(row, start)


async def _eligible(conn, row):
    if not await schedule._writable(conn, row):
        return False
    if row["origin"] == "teacher":
        # Paid initiation also applies an existing persisting suspension to teachers.
        # This is the same pure DB gate, not the provider-reading money gate.
        decision = await money.pro_seller_right_gate(
            conn, str(row["seller"]), None, await repo.now(conn), "paid_booking")
        return decision["result"] == "allowed"
    return True


async def _qualify(conn, actor, filters, now, seller=None, session=None):
    await listing.require_member(conn, actor, now=now)
    first, last = _bounds(now, filters)
    if not money.MONEY_DELIVERY_OPEN or not money.SELLER_TERMS_RATIFIED or first > last:
        return {}, {}
    try:
        mode = adapter.server_mode()
        if mode != "test" or await terms.current_version(conn, "buyer", now) is None:
            return {}, {}
    except (terms.TermsError, ValueError):
        return {}, {}
    candidates = await _rows(conn, actor, filters, first, last, seller, session)
    if not candidates:
        return {}, {}
    busy = await _busy(conn, [actor] + [r["seller"] for r in candidates], first, last)
    seller_terms, rights, services = {}, {}, {}
    for row in candidates:
        owner, service_id = str(row["seller"]), str(row["session_id"])
        if owner not in seller_terms:
            try:
                state, acceptance = await terms.seller_terms_term(conn, owner, mode, now)
                if state != "accepted":
                    seller_terms[owner] = None
                else:
                    terms._identity(acceptance["status_declaration"], acceptance["trader_identity"])
                    seller_terms[owner] = acceptance["status_declaration"]
            except terms.TermsError:
                seller_terms[owner] = None
        if seller_terms[owner] is None:
            continue
        if service_id not in rights:
            try:
                rights[service_id] = await _eligible(conn, row)
            except sessions.SessionError:
                rights[service_id] = False
        if not rights[service_id] or row["origin"] == "pro" and (not row["family_title"] or not row["diploma_title"]):
            continue
        blocks = busy[owner]["holds"] + busy[owner]["pauses"] + busy[str(actor)]["holds"]
        next_choice = next(_options(row, blocks, first, last, now), None)
        if next_choice is None:
            continue
        if service_id not in services:
            services[service_id] = {
                "row": row, "rows": [], "blocks": blocks, "seller_kind": seller_terms[owner],
                "dto": {"session_ref": service_id, "title": row["title"], "basis": row["origin"],
                        "family_ref": str(row["family_id"]) if row["family_id"] else None,
                        "family_title": row["family_title"], "diploma_title": row["diploma_title"] if row["origin"] == "pro" else None,
                        "category_name": row["category_name"], "variants": [], "next": next_choice, "actions": ["open_times"]},
            }
        service = services[service_id]
        service["rows"].append(row)
        variant = {"revision_id": str(row["revision_id"]), "duration_minutes": row["duration_minutes"], "price_ore": row["price_ore"]}
        if variant not in service["dto"]["variants"]:
            service["dto"]["variants"].append(variant)
        if _option_key(next_choice) < _option_key(service["dto"]["next"]):
            service["dto"]["next"] = next_choice
    valid = await repo.many(conn, """select a.user_id,c.id from app.auth_subjects a
      join lateral(select id,choice,notice_version from app.marketplace_listing_choices where seller_user_id=a.user_id
        order by sequence desc limit 1)c on c.choice and c.notice_version=%s
      where a.user_id=any(%s::uuid[]) and a.deletion_state='active'
        and app.marketplace_listing_subject_open(a.user_id)""",
      (listing.NOTICE_VERSION, list(seller_terms)))
    heads = {str(r["user_id"]): str(r["id"]) for r in valid}
    groups = {}
    for service in services.values():
        row = service["row"]
        if heads.get(str(row["seller"])) != str(row["choice_id"]):
            continue
        service["dto"]["variants"].sort(key=lambda v: (v["duration_minutes"], v["revision_id"]))
        groups.setdefault(str(row["seller"]), []).append(service)
    for group in groups.values():
        group.sort(key=_service_key)
    await listing.require_member(conn, actor)
    return groups, services


def _service_key(service):
    dto = service["dto"]
    return dto["next"]["starts_at"], dto["title"], dto["session_ref"]


def _seller_key(item):
    owner, group = item
    next_service = group[0]["dto"]
    return next_service["next"]["starts_at"], next_service["title"], owner


async def _card(owner, all_services, selected):
    row = all_services[0]["row"]
    return {
        "seller_ref": owner, "profile_user_id": owner, "display_name": row["display_name"],
        "photo_url": await resolve_profile_avatar_photo_url(row["avatar_media_id"]),
        "services": [s["dto"] for s in selected], "has_more_services": len(all_services) > len(selected),
        "next": all_services[0]["dto"]["next"], "actions": ["open_seller"],
    }


def _available(groups):
    families, durations = {}, set()
    for group in groups.values():
        for service in group:
            dto = service["dto"]
            if dto["family_ref"] is not None:
                families[dto["family_ref"]] = dto["family_title"]
            durations.update(v["duration_minutes"] for v in dto["variants"])
    return {"families": [{"ref": k, "label": v} for k, v in sorted(families.items(), key=lambda p: (p[1], p[0]))],
            "durations_minutes": sorted(durations), "channels": ["phone"], "dates": {"zone": "Europe/Stockholm"}}


async def _publication_guard(conn, actor, groups):
    """Recheck after awaited media work; an old yes/profile is not publication authority."""
    eligible = {}
    if money.MONEY_DELIVERY_OPEN and money.SELLER_TERMS_RATIFIED:
        for owner, group in groups.items():
            try:
                state, acceptance = await terms.seller_terms_term(conn, owner, adapter.server_mode())
                if state != "accepted" or acceptance["status_declaration"] != group[0]["seller_kind"]:
                    continue
                valid = True
                for service in group:
                    if not await _eligible(conn, service["row"]):
                        valid = False
                        break
                    for row in service["rows"]:
                        if row["source"] == "scheduled":
                            current = await repo.one(conn, """select 1 from app.seller_session_availability w
                              join app.seller_session_offer_versions ov on ov.id=w.offer_version_id
                              join app.seller_session_variants v on v.offer_version_id=ov.id
                              where w.id=%s and v.revision_id=%s and w.withdrawn_at is null and ov.withdrawn_at is null""",
                              (row["window_id"], row["revision_id"]))
                        else:
                            current = await repo.one(conn, "select 1 from app.dpp_practice_slots where id=%s and withdrawn_at is null",
                                                     (row["slot_id"],))
                        if current is None:
                            valid = False
                            break
                    if not valid:
                        break
                if valid:
                    eligible[owner] = group
            except (sessions.SessionError, terms.TermsError, ValueError):
                continue
    rows = await repo.many(conn, """select a.user_id,p.display_name,p.avatar_media_id,c.id from app.auth_subjects a
      join app.profiles p on p.user_id=a.user_id and length(btrim(p.display_name))>0
      join lateral(select id,choice,notice_version from app.marketplace_listing_choices where seller_user_id=a.user_id
        order by sequence desc limit 1)c on c.choice and c.notice_version=%s
      where a.user_id=any(%s::uuid[]) and a.deletion_state='active'
        and app.marketplace_listing_subject_open(a.user_id)""",
      (listing.NOTICE_VERSION, list(eligible)))
    allowed = set()
    for row in rows:
        owner = str(row["user_id"])
        original = eligible[owner][0]["row"]
        if (str(row["id"]) == str(original["choice_id"]) and row["display_name"] == original["display_name"]
                and row["avatar_media_id"] == original["avatar_media_id"]):
            allowed.add(owner)
    await lifecycle.require_runtime_ready(conn)
    await listing.require_member(conn, actor)
    return allowed


async def directory(conn, actor, filters=None, *, cursor=None):
    await lifecycle.require_runtime_ready(conn)
    actor, filters = str(actor), filters or Filters()
    context = _cursor_context(actor, filters, ["sellers"])
    after = _after(cursor, context)
    now = await repo.now(conn)
    groups, _ = await _qualify(conn, actor, filters, now)
    ordered = [item for item in sorted(groups.items(), key=_seller_key) if after is None or _seller_key(item) > after]
    page = ordered[:PAGE_SIZE]
    cards = [await _card(owner, group, group[:PREVIEW_SIZE]) for owner, group in page]
    allowed = await _publication_guard(conn, actor, groups)
    cards = [card for card in cards if card["seller_ref"] in allowed]
    return {**_metadata(now), "items": cards, "available_filters": _available({k: v for k, v in groups.items() if k in allowed}),
            "next_cursor": _cursor(context, _seller_key(page[-1])) if len(ordered) > PAGE_SIZE else None}


async def seller_detail(conn, actor, seller_ref, filters=None, *, cursor=None):
    await lifecycle.require_runtime_ready(conn)
    actor, owner, filters = str(actor), str(seller_ref), filters or Filters()
    context = _cursor_context(actor, filters, ["seller", owner])
    after = _after(cursor, context)
    now = await repo.now(conn)
    groups, _ = await _qualify(conn, actor, filters, now, seller=owner)
    group = groups.get(owner)
    if not group:
        listing.refuse("not_available", 404)
    ordered = [s for s in group if after is None or _service_key(s) > after]
    page = ordered[:PAGE_SIZE]
    card = await _card(owner, group, page)
    if owner not in await _publication_guard(conn, actor, {owner: group}):
        listing.refuse("not_available", 404)
    return {**_metadata(now), "seller": card, "seller_kind": group[0]["seller_kind"],
            "next_cursor": _cursor(context, _service_key(page[-1])) if len(ordered) > PAGE_SIZE else None}


async def session_options(conn, actor, seller_ref, session_ref, day, filters=None, *, cursor=None):
    await lifecycle.require_runtime_ready(conn)
    actor, owner, service_id, filters = str(actor), str(seller_ref), str(session_ref), filters or Filters()
    context = _cursor_context(actor, filters, ["options", owner, service_id, day.isoformat()])
    after = _after(cursor, context)
    now = await repo.now(conn)
    first, last = _bounds(now, filters, day)
    groups, _ = await _qualify(conn, actor, filters, now, seller=owner, session=service_id)
    group = groups.get(owner)
    if not group:
        listing.refuse("not_available", 404)
    service = next((s for s in group if s["dto"]["session_ref"] == service_id), None)
    if service is None:
        listing.refuse("not_available", 404)
    streams = [_options(row, service["blocks"], first, last, now) for row in service["rows"]]
    choices = heapq.merge(*streams, key=_option_key)
    page = []
    previous_key = None
    for option in choices:
        key = _option_key(option)
        if key == previous_key or after is not None and key <= after:
            continue
        previous_key = key
        page.append(option)
        if len(page) == PAGE_SIZE + 1:
            break
    if owner not in await _publication_guard(conn, actor, {owner: group}):
        listing.refuse("not_available", 404)
    return {**_metadata(now), "seller_ref": owner, "session_ref": service_id, "selected_day": day.isoformat(),
            "options": page[:PAGE_SIZE], "next_cursor": _cursor(context, _option_key(page[PAGE_SIZE-1])) if len(page)>PAGE_SIZE else None}
