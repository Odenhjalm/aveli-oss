"""One service and its immutable, individually priced booking options."""

from uuid import UUID, uuid5

from ..repositories import pro as repo
from . import company_session_service as sessions
from . import company_session_offers as offers


async def members(conn, user, revision):
    await sessions.manage(conn, user)
    rows = await repo.many(
        conn,
        """select v.id,v.duration_minutes,v.price_ore,v.company_variant_root
           from app.dpp_session_revisions v join app.dpp_practice_sessions s on s.id=v.session_id
           where (v.id=%s or v.company_variant_root=%s) and s.provider_subject_id=%s and s.origin='aveli_ab'
           order by v.duration_minutes""",
        (revision, revision, user),
    )
    if not rows or rows[0]["company_variant_root"] is not None:
        sessions.refuse("Öppna tjänsten i Mina sessioner.", 404)
    return rows


def options(data):
    pairs = sorted((v.duration_minutes, v.price_ore) for v in data.additional_variants)
    lengths = [data.duration_minutes, *(m for m, _ in pairs)]
    if lengths != sorted(set(lengths)):
        sessions.refuse("Ange varje längd en gång med den kortaste först.", 422)
    if pairs and data.starts:
        sessions.refuse("Lägg till starttider i tjänstens kalender.", 422)
    return pairs


async def children(conn, user, revision, data, pairs, *, copy_windows):
    for minutes, price in pairs:
        child = data.model_copy(
            update=dict(
                request_id=uuid5(revision, f"duration:{minutes}"),
                duration_minutes=minutes,
                price_ore=price,
                starts=[],
                additional_variants=[],
            )
        )
        result = await sessions.create(conn, user, child, variant_root=revision)
        if copy_windows:
            await conn.execute(
                """insert into app.company_session_availability(id, revision_id, starts_at, ends_at, start_minutes)
                   select gen_random_uuid(),%s,starts_at,ends_at,start_minutes from app.company_session_availability
                   where revision_id=%s and withdrawn_at is null and
                     ends_at>=greatest(starts_at,now()+make_interval(mins=>%s))+make_interval(mins=>%s)""",
                (result["revision_id"], revision, data.company_notice_minutes, minutes),
            )


async def create(conn, user, data):
    pairs = options(data)
    await sessions.manage(conn, user)
    previous = await repo.one(
        conn,
        "select id from app.dpp_practice_sessions where provider_subject_id=%s and company_request_id=%s",
        (user, data.request_id),
    )
    result = await sessions.create(conn, user, data)
    revision = UUID(result["revision_id"])
    if previous:
        siblings = (await members(conn, user, revision))[1:]
        if pairs != [(v["duration_minutes"], v["price_ore"]) for v in siblings]:
            sessions.refuse("Det här försöket hör till andra längder eller priser.")
    else:
        await children(conn, user, revision, data, pairs, copy_windows=False)
    return result


async def edit(conn, user, revision, data):
    current = await members(conn, user, revision)
    if len(current) > 1 and "additional_variants" not in data.model_fields_set:
        sessions.refuse("Uppdatera appen för att ändra en tjänst med flera längder.")
    pairs = options(data)
    previous = await offers.owned(conn, user, revision)
    result = await offers.edit(conn, user, revision, data)
    if not previous:
        await children(
            conn, user, UUID(result["revision_id"]), data, pairs, copy_windows=True
        )
        for sibling in current[1:]:
            await offers.remove(conn, user, sibling["id"])
    return result


async def remove(conn, user, revision):
    for member in await members(conn, user, revision):
        await offers.remove(conn, user, member["id"])
    return {"removed": True}
