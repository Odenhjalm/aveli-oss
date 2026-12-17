"""Private offer preparation and buyer-selected starts in Stockholm availability windows."""

from datetime import datetime, timedelta, timezone
from uuid import uuid5
from zoneinfo import ZoneInfo

from psycopg import errors

from .. import stripe_mode
from ..repositories import practice_bookings as bookings
from ..repositories import pro as repo
from . import company_session_mandate as mandate
from . import company_session_service as sessions
from . import teacher_session_service as shared

STOCKHOLM = ZoneInfo("Europe/Stockholm")
# Product and price belong to the same immutable revision and ordinary Stripe environment.
HAS_PRICE = """exists(select from app.commerce_provider_product_mappings mp
    where mp.product_key='own_session:' || v.id::text and mp.provider='stripe'
      and mp.platform='web' and mp.provider_environment=%s and mp.active and mp.sellable
      and mp.currency='sek' and mp.amount_cents=v.price_ore and mp.provider_price_id is not null)"""

OFFER_COLUMNS = (
    """
 select v.id as revision_id,v.company_variant_root,coalesce(v.company_variant_root,v.id) as service_id,s.provider_subject_id as performer_id,profile.display_name as performer_name,cat.id as category_id,
        cat.name as category_name,v.title,v.company_description as description,v.delivery_method,
        v.duration_minutes,v.price_ore,v.company_notice_minutes,v.company_preparation_question as preparation_question,pub.published_at,"""
    + mandate.SALES_COLUMNS
)
OFFER_TABLES = (
    """
 from app.dpp_session_revisions v join app.dpp_practice_sessions s on s.id=v.session_id
 left join app.profiles profile on profile.user_id=s.provider_subject_id
 left join app.teacher_session_categories cat on cat.id=s.teacher_category_id
 left join app.company_session_publications pub on pub.revision_id=v.id
 """
    + mandate.SALES_JOIN
    + """ where s.origin='aveli_ab' and v.mode='aveli_ab'
"""
)
OFFERS = OFFER_COLUMNS + OFFER_TABLES


def stockholm(day, clock):
    if clock.tzinfo or clock.second or clock.microsecond:
        sessions.refuse("Ange timmar och minuter i svensk tid.", 422)
    wall = datetime.combine(day, clock)
    early = wall.replace(tzinfo=STOCKHOLM)
    if early.utcoffset() != early.replace(fold=1).utcoffset():
        sessions.refuse(
            "Välj ett entydigt klockslag vid omställningen till eller från sommartid.",
            422,
        )
    return early.astimezone(timezone.utc)


def offered_ranges(first, last, rule):
    if first.second or first.microsecond:
        first = first.replace(second=0, microsecond=0) + timedelta(minutes=1)
    if first > last:
        return
    # Step along the UTC timeline so repeated or missing local hours follow Stockholm time.
    hour = first.replace(minute=0, second=0, microsecond=0)
    minutes = sorted({m % 60 for m in rule}) if rule else [0]
    while hour <= last:
        for minute in minutes:
            t = hour + timedelta(minutes=minute)
            if first <= t <= last and allowed(t, rule):
                yield t, t
        hour += timedelta(hours=1)


def allowed(start, rule):
    local = start.astimezone(STOCKHOLM)
    # Old windows have NULL where newer hourly windows store an empty list.
    if local.second or local.microsecond:
        return False
    return local.hour * 60 + local.minute in rule if rule else local.minute == 0


async def preview(conn, user, rev, data):
    from .company_session_variants import members

    group = await members(conn, user, rev)
    offer = await repo.one(
        conn, OFFERS + " and v.id=%s and " + sessions.CURRENT_OFFER, (rev,)
    )
    if not offer:
        sessions.refuse("Öppna den aktuella sessionen.", 404)
    if len(data.dates) != 1:
        sessions.refuse("Välj en dag att förhandsvisa.", 422)
    day = data.dates[0]
    start, end = stockholm(day, data.from_time), stockholm(day, data.until_time)
    if start >= end:
        sessions.refuse("Sluttiden måste vara senare än starttiden.", 422)
    now = await repo.now(conn)
    blocks = await repo.many(
        conn,
        """select starts_at,ends_at from app.company_session_breaks
        where performer_user_id=%s and withdrawn_at is null and starts_at<%s and ends_at>%s
        union all select c.starts_at,c.ends_at from app.dpp_participant_time_claims c
        where c.subject_id=%s and c.active and c.starts_at<%s and c.ends_at>%s and not exists
        (select from app.dpp_reservations r where r.id=c.reservation_id and """
        + bookings.LAPSED_RESERVATION
        + ")",
        (user, end, start, user, end, start),
    )
    first = max(start, now + timedelta(minutes=offer["company_notice_minutes"]))
    choices = []
    for option in group:
        duration = timedelta(minutes=option["duration_minutes"])
        last = min(end - duration, now + timedelta(hours=shared.MAX_HORIZON_HOURS))
        starts = [
            t
            for t, _ in offered_ranges(first, last, data.start_minutes or [])
            if all(t >= b["ends_at"] or t + duration <= b["starts_at"] for b in blocks)
        ]
        choices.append(
            {"duration_minutes": option["duration_minutes"], "starts": starts}
        )
    return {"options": choices}


async def pass_offers(conn, user, ids):
    await sessions.manage(conn, user)
    offers = await repo.many(
        conn,
        OFFERS
        + " and "
        + sessions.CURRENT_OFFER
        + """ and s.provider_subject_id=%s and pub.published_at is not null and v.company_variant_root is null
            and v.id=any(%s::uuid[]) order by v.id""",
        (user, ids),
    )
    if len(offers) != len(set(ids)) or any(o["test_artifact"] for o in offers):
        sessions.refuse(
            "Utbudet har ändrats. Öppna kalendern och välj publicerade tjänster igen.",
            409,
        )
    return offers


async def preview_pass(conn, user, data):
    options = []
    for offer in await pass_offers(conn, user, data.revision_ids):
        group = await preview(conn, user, offer["revision_id"], data)
        options.extend(dict(o, title=offer["title"]) for o in group["options"])
    return {"options": options}


async def pass_windows(conn, user, ids):
    await sessions.manage(conn, user)
    rows = await repo.many(
        conn,
        """select w.*,v.company_variant_root from app.company_session_availability w
           join app.dpp_session_revisions v on v.id=w.revision_id
           join app.dpp_practice_sessions s on s.id=v.session_id
           join app.company_session_publications pub on pub.revision_id=v.id
           where w.id=any(%s::uuid[]) and s.provider_subject_id=%s and """
        + sessions.CURRENT_OFFER
        + " for update of w",
        (ids, user),
    )
    if len(rows) != len(set(ids)) or any(r["company_variant_root"] for r in rows):
        sessions.refuse("Passet finns inte längre i ditt utbud.", 404)
    if (
        len(
            {
                (
                    r["starts_at"],
                    r["ends_at"],
                    tuple(r["start_minutes"] or ()),
                )
                for r in rows
            }
        )
        != 1
    ):
        sessions.refuse("Välj ett pass åt gången.", 422)
    return rows


async def withdraw_pass(conn, user, ids):
    for row in await pass_windows(conn, user, ids):
        await withdraw(conn, user, row["id"])
    return {"withdrawn": True}


async def save_pass(conn, user, data):
    from .company_session_variants import members

    offers = await pass_offers(conn, user, data.revision_ids)
    rule = sorted(set(data.start_minutes))
    if data.previous_windows:
        previous = await pass_windows(conn, user, data.previous_windows)
        if data.dates != [previous[0]["starts_at"].astimezone(STOCKHOLM).date()]:
            sessions.refuse("Ändra ett befintligt pass på samma datum.", 422)
        if any(w["withdrawn_at"] is not None for w in previous):
            keys = [
                uuid5(rev, str(data.request_id) + "/" + data.dates[0].isoformat())
                for rev in data.revision_ids
            ]
            if not all(
                w["withdrawn_at"] is not None for w in previous
            ) or not await repo.one(
                conn,
                "select id from app.company_session_availability where id=any(%s::uuid[])",
                (keys,),
            ):
                sessions.refuse("Passet har redan ändrats. Öppna kalendern igen.")
        for row in previous:
            await withdraw(conn, user, row["id"])
    saved = set()
    for offer in offers:
        for member in await members(conn, user, offer["revision_id"]):
            saved.update(
                await _add_one(conn, user, member["id"], data, rule, optional=True)
            )
    missing = set(data.dates) - saved
    if missing:
        sessions.refuse(
            f"Ingen av de valda tjänsterna ryms den {min(missing):%Y-%m-%d}. Kontrollera starttider, längd och framförhållning.",
            422,
        )
    return {"saved": True}


async def add(conn, user, rev, data):
    from .company_session_variants import members

    group = await members(conn, user, rev)
    rule = sorted(set(getattr(data, "start_minutes", None) or []))
    replace = getattr(data, "replaces_window_id", None)
    if replace:
        prior = await repo.one(
            conn,
            "select revision_id,starts_at,withdrawn_at from app.company_session_availability where id=%s",
            (replace,),
        )
        if (
            not prior
            or prior["revision_id"] != rev
            or data.dates != [prior["starts_at"].astimezone(STOCKHOLM).date()]
        ):
            sessions.refuse("Välj intervallet du vill ändra.", 422)
        if prior["withdrawn_at"] is not None:
            key = uuid5(rev, str(data.request_id) + "/" + data.dates[0].isoformat())
            if not await repo.one(
                conn,
                "select id from app.company_session_availability where id=%s and revision_id=%s",
                (key, rev),
            ):
                sessions.refuse(
                    "Intervallet har redan ändrats. Öppna den aktuella tiden."
                )
        await withdraw(conn, user, replace)
    for member in group:
        await _add_one(
            conn,
            user,
            member["id"],
            data,
            rule,
            optional=member["id"] != group[0]["id"],
        )
    return {"saved": True}


async def _add_one(conn, user, rev, data, rule, *, optional):
    await sessions.manage(conn, user)
    offer = await repo.one(
        conn,
        OFFERS
        + " and "
        + sessions.CURRENT_OFFER
        + " and v.id=%s and s.provider_subject_id=%s",
        (rev, user),
    )
    if not offer:
        sessions.refuse("Erbjudandet finns inte.", 404)
    if offer["test_artifact"]:
        sessions.refuse("Det här är ett testutkast. Skapa ett nytt erbjudande.")
    now = await repo.now(conn)
    duration = timedelta(minutes=offer["duration_minutes"])
    saved = set()
    for day in sorted(set(data.dates)):
        start, end = stockholm(day, data.from_time), stockholm(day, data.until_time)
        key = uuid5(rev, str(data.request_id) + "/" + day.isoformat())
        prior = await repo.one(
            conn,
            "select starts_at,ends_at,start_minutes from app.company_session_availability where id=%s",
            (key,),
        )
        if prior:
            if (prior["starts_at"], prior["ends_at"], prior["start_minutes"] or []) != (
                start,
                end,
                rule,
            ):
                sessions.refuse("Försöket hör till ett annat tidsintervall.")
            saved.add(day)
            continue
        existing = (
            await repo.one(
                conn,
                """select id,starts_at,ends_at,start_minutes from app.company_session_availability
            where revision_id=%s and withdrawn_at is null and tstzrange(starts_at,ends_at,'[)') && tstzrange(%s,%s,'[)')
            order by starts_at limit 1""",
                (rev, start, end),
            )
            if end > start
            else None
        )
        if existing:
            if (
                existing["starts_at"],
                existing["ends_at"],
                existing["start_minutes"] or [],
            ) == (start, end, rule):
                saved.add(day)
                continue
            sessions.refuse(
                "Intervallet överlappar en befintlig tillgänglighet för erbjudandet."
            )
        first = max(start, now + timedelta(minutes=offer["company_notice_minutes"]))
        if optional and next(offered_ranges(first, end - duration, rule), None) is None:
            continue
        if end - start < duration:
            sessions.refuse(
                f"Intervallet den {day:%Y-%m-%d} måste vara minst {offer['duration_minutes']} minuter.",
                422,
            )
        if end - duration < now + timedelta(minutes=offer["company_notice_minutes"]):
            sessions.refuse(
                f"Den {day:%Y-%m-%d} är för nära i tid. Välj ett senare intervall som rymmer hela sessionen efter {offer['company_notice_minutes']} minuters framförhållning.",
                422,
            )
        if next(offered_ranges(first, end - duration, rule), None) is None:
            sessions.refuse(
                "Ingen vald starttid rymmer sessionen med den framförhållningen.", 422
            )
        if end - duration > now + timedelta(hours=shared.MAX_HORIZON_HOURS):
            sessions.refuse("Intervallet ligger för långt fram i kalendern.", 422)
        await conn.execute(
            "insert into app.company_session_availability(id,revision_id,starts_at,ends_at,start_minutes) values(%s,%s,%s,%s,%s)",
            (key, rev, start, end, rule),
        )
        saved.add(day)
    return saved


async def withdraw(conn, user, window):
    await sessions.manage(conn, user)
    row = await repo.one(
        conn,
        """select w.withdrawn_at,w.starts_at,w.ends_at,w.revision_id,v.company_variant_root from app.company_session_availability w
        join app.dpp_session_revisions v on v.id=w.revision_id join app.dpp_practice_sessions s on s.id=v.session_id
        where w.id=%s and s.provider_subject_id=%s for update of w""",
        (window, user),
    )
    if not row:
        sessions.refuse("Tillgängligheten finns inte.", 404)
    if row["company_variant_root"] is not None:
        sessions.refuse("Välj intervallet under tjänsten.", 422)
    if row["withdrawn_at"] is None:
        await conn.execute(
            """update app.company_session_availability w set withdrawn_at=clock_timestamp() from app.dpp_session_revisions v
               where w.revision_id=v.id and (v.id=%s or v.company_variant_root=%s) and
               w.starts_at=%s and w.ends_at=%s and w.withdrawn_at is null""",
            (row["revision_id"], row["revision_id"], row["starts_at"], row["ends_at"]),
        )
    return {"withdrawn": True}


async def add_breaks(conn, user, data, replacing=None):
    await sessions.manage(conn, user)
    now = await repo.now(conn)
    if replacing is not None:
        original = await repo.one(
            conn,
            """select starts_at, withdrawn_at from app.company_session_breaks
               where id=%s and performer_user_id=%s for update""",
            (replacing, user),
        )
        if not original:
            sessions.refuse("Pausen finns inte.", 404)
        if data.dates != [original["starts_at"].astimezone(STOCKHOLM).date()]:
            sessions.refuse("Ändra en paus i taget på samma datum.", 422)
    for day in sorted(set(data.dates)):
        start, end = stockholm(day, data.from_time), stockholm(day, data.until_time)
        key = uuid5(data.request_id, f"{user}/{day.isoformat()}")
        if replacing is not None:
            key = uuid5(key, f"edit/{replacing}")
        previous = await repo.one(
            conn,
            "select starts_at,ends_at from app.company_session_breaks where id=%s and performer_user_id=%s",
            (key, user),
        )
        if previous:
            if (previous["starts_at"], previous["ends_at"]) != (start, end):
                sessions.refuse("Försöket hör till en annan paus.")
            continue
        if (
            start >= end
            or end <= now
            or start > now + timedelta(hours=shared.MAX_HORIZON_HOURS)
        ):
            sessions.refuse(
                "Välj en paus med en senare sluttid inom bokningsperioden.", 422
            )
        if replacing is not None:
            if original["withdrawn_at"] is not None:
                sessions.refuse("Pausen har redan ändrats. Öppna den igen i kalendern.")
            # Both changes run under the performer lock in the same transaction.
            await remove_break(conn, user, replacing)
        if await repo.one(
            conn,
            """select id from app.company_session_breaks where performer_user_id=%s and withdrawn_at is null
               and starts_at=%s and ends_at=%s""",
            (user, start, end),
        ):
            if replacing is not None:
                sessions.refuse("Det finns redan en paus vid den tiden.")
            continue
        try:
            await conn.execute(
                "insert into app.company_session_breaks(id,performer_user_id,starts_at,ends_at) values(%s,%s,%s,%s)",
                (key, user, start, end),
            )
        except errors.ExclusionViolation as exc:
            if exc.diag.message_primary == "company_break_reserved":
                sessions.refuse(
                    f"Det finns redan en reservation eller bokning den {day:%Y-%m-%d} under pausen."
                )
            sessions.refuse(f"Pausen överlappar en annan paus den {day:%Y-%m-%d}.")
    return {"saved": True}


async def remove_break(conn, user, break_id):
    await sessions.manage(conn, user)
    row = await repo.one(
        conn,
        "select withdrawn_at from app.company_session_breaks where id=%s and performer_user_id=%s for update",
        (break_id, user),
    )
    if not row:
        sessions.refuse("Pausen finns inte.", 404)
    if row["withdrawn_at"] is None:
        await conn.execute(
            "update app.company_session_breaks set withdrawn_at=clock_timestamp() where id=%s",
            (break_id,),
        )
    return {"withdrawn": True}


async def category_choices(conn, user, offers):
    from . import session_categories

    choices = await session_categories.owned(conn, user)
    test_only = {
        row["category_id"]
        for row in offers
        if row["test_artifact"] and row["category_id"]
    }
    test_only.difference_update(
        row["category_id"] for row in offers if not row["test_artifact"]
    )
    if not test_only:
        return choices
    # A category reused by the teacher outside the company catalogue is still theirs.
    shared = await repo.many(
        conn,
        """select distinct teacher_category_id from app.dpp_practice_sessions
           where provider_subject_id=%s and origin<>'aveli_ab' and teacher_category_id=any(%s::uuid[])""",
        (user, list(test_only)),
    )
    hidden = {
        str(key)
        for key in test_only.difference(row["teacher_category_id"] for row in shared)
    }
    return [choice for choice in choices if choice["id"] not in hidden]


async def projection(conn, user, *, admin, visible):
    from .company_session_documents import sale_decision

    mine = (
        await repo.many(
            conn,
            OFFER_COLUMNS
            + ","
            + HAS_PRICE
            + " as price_bound"
            + OFFER_TABLES
            + " and "
            + sessions.CURRENT_OFFER
            + " and s.provider_subject_id=%s order by v.created_at,v.id",
            (stripe_mode.resolve_server_mode().value, user),
        )
        if admin
        else []
    )
    by_id = {
        o["revision_id"]: dict(o, windows=[], sale_approved=bool(sale_decision(o)))
        for o in mine
        if not o["test_artifact"]
    }
    if by_id:
        for w in await repo.many(
            conn,
            """select id,revision_id,starts_at,ends_at,coalesce(start_minutes,'{}') as start_minutes from app.company_session_availability
            where revision_id=any(%s::uuid[]) and ends_at>now() and withdrawn_at is null order by starts_at""",
            (list(by_id),),
        ):
            by_id[w["revision_id"]]["windows"].append(w)
    available, occupied = [], []
    if visible:
        # Project only the intersections with published availability. A busy range
        # carries no reservation ID, buyer, contact details or reason for the block.
        query = (
            "with offers as ("
            + OFFERS
            + " and "
            + sessions.CURRENT_OFFER
            + " and "
            + HAS_PRICE
            + """ and pub.published_at is not null and (s.provider_subject_id<>%s or %s)
            and app.company_session_performer_allowed(s.provider_subject_id)),
          windows as (
            select w.id,w.revision_id,w.starts_at,w.ends_at,w.start_minutes,false as fixed from app.company_session_availability w
            where w.withdrawn_at is null and w.ends_at>now()
            union all
            select sl.id,sl.session_revision_id,sl.starts_at,sl.ends_at,null::smallint[],true from app.dpp_practice_slots sl
            where sl.company_availability_id is null and sl.withdrawn_at is null and sl.ends_at>now())
          select o.*,w.id as window_id,w.start_minutes,lower(segment) as free_from,upper(segment) as free_until,occupied
          from offers o join windows w on w.revision_id=o.revision_id
          cross join lateral (select tstzmultirange(tstzrange(w.starts_at,w.ends_at,'[)')) as span) win
          cross join lateral (select coalesce(range_agg(busy_span),'{}'::tstzmultirange) busy from (
             select tstzrange(c.starts_at,c.ends_at,'[)') as busy_span
             from app.dpp_participant_time_claims c where c.active and c.subject_id in (o.performer_id,%s::uuid)
             and tstzrange(c.starts_at,c.ends_at,'[)') && tstzrange(w.starts_at,w.ends_at,'[)')
             and not exists(select from app.dpp_reservations r where r.id=c.reservation_id and """
            + bookings.LAPSED_RESERVATION
            + """)
             union all select tstzrange(b.starts_at,b.ends_at,'[)') from app.company_session_breaks b
             where b.performer_user_id=o.performer_id and b.withdrawn_at is null
               and tstzrange(b.starts_at,b.ends_at,'[)') && tstzrange(w.starts_at,w.ends_at,'[)')
           ) spans) claims
          cross join lateral (
            select unnest(win.span-claims.busy) as segment,false as occupied where not w.fixed
            union all select unnest(win.span*claims.busy),true
          ) parts where upper(segment)>now() order by lower(segment),w.id"""
        )
        now = await repo.now(conn)
        for row in await repo.many(
            conn, query, (stripe_mode.resolve_server_mode().value, user, admin, user)
        ):
            if not sale_decision(row):
                continue
            if row["occupied"]:
                occupied.append(
                    {
                        "title": row["title"],
                        "performer": row["performer_name"],
                        "starts_at": row["free_from"],
                        "ends_at": row["free_until"],
                    }
                )
                continue
            first = max(
                row["free_from"], now + timedelta(minutes=row["company_notice_minutes"])
            )
            if first.second or first.microsecond:
                first = first.replace(second=0, microsecond=0) + timedelta(minutes=1)
            last = min(
                row["free_until"] - timedelta(minutes=row["duration_minutes"]),
                now + timedelta(hours=1080),
            )
            for begin, finish in offered_ranges(first, last, row["start_minutes"]):
                available.append(
                    {
                        k: row[k]
                        for k in (
                            "service_id",
                            "revision_id",
                            "window_id",
                            "category_name",
                            "title",
                            "description",
                            "duration_minutes",
                            "price_ore",
                            "delivery_method",
                            "preparation_question",
                        )
                    }
                    | {
                        "scheduled_start": True,
                        "first_start": begin,
                        "last_start": finish,
                        "performer": row["performer_name"],
                    }
                )
    roots = [o for o in by_id.values() if o["company_variant_root"] is None]
    for root in roots:
        root["variants"] = sorted(
            [
                {k: v[k] for k in ("revision_id", "duration_minutes", "price_ore")}
                for v in by_id.values()
                if v["service_id"] == root["revision_id"]
            ],
            key=lambda v: v["duration_minutes"],
        )
    return {
        "stockholm_today": (await repo.now(conn))
        .astimezone(STOCKHOLM)
        .date()
        .isoformat(),
        "own_offers": roots,
        "categories": await category_choices(conn, user, mine) if admin else [],
        "own_breaks": await repo.many(
            conn,
            """select id, starts_at, ends_at, to_char(starts_at at time zone 'Europe/Stockholm','YYYY-MM-DD') as day,
               to_char(starts_at at time zone 'Europe/Stockholm','HH24:MI') as from_time,
               to_char(ends_at at time zone 'Europe/Stockholm','HH24:MI') as until_time
               from app.company_session_breaks where performer_user_id=%s
               and withdrawn_at is null and ends_at>now() order by starts_at""",
            (user,),
        )
        if admin
        else [],
        "available_windows": available,
        "occupied_times": occupied,
    }


async def select_slot(conn, user, data):
    if (
        data.starts_at.tzinfo is None
        or data.starts_at.second
        or data.starts_at.microsecond
    ):
        sessions.refuse("Välj en starttid med timmar, minuter och tidszon.", 422)
    start = data.starts_at.astimezone(timezone.utc)
    slot_id = uuid5(data.window_id, start.isoformat())
    row = await repo.one(conn, OFFERS + " and v.id=%s", (data.revision_id,))
    if not row or str(row["performer_id"]) == str(user):
        sessions.refuse("Tiden kan inte bokas.")
    await shared._end_lapsed_reservations(conn, str(row["performer_id"]), str(user))
    exists = await repo.one(
        conn, "select id from app.dpp_practice_slots where id=%s", (slot_id,)
    )
    if exists:
        return slot_id
    from .company_session_documents import sale_decision

    if not row["published_at"] or not sale_decision(row):
        sessions.refuse("Erbjudandet är stängt för nya köp.")
    end = start + timedelta(minutes=row["duration_minutes"])
    window = await repo.one(
        conn,
        """select id,start_minutes from app.company_session_availability where id=%s and revision_id=%s
        and withdrawn_at is null and starts_at<=%s and ends_at>=%s for share""",
        (data.window_id, data.revision_id, start, end),
    )
    if not window:
        sessions.refuse("Sessionen ryms inte i en ledig tid.")
    if not allowed(start, window["start_minutes"]):
        sessions.refuse("Välj en av de erbjudna starttiderna.", 422)
    await sessions.insert_slot(
        conn, data.revision_id, start, end, slot_id=slot_id, window=data.window_id
    )
    return slot_id
