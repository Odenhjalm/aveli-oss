"""Retire an offer without changing a buyer's reservation or agreed terms."""

from hashlib import sha256
from uuid import UUID, uuid5

from ..repositories import pro as repo
from . import company_session_availability as availability
from . import company_session_service as sessions


async def owned(conn, user, revision):
    await sessions.manage(conn, user)
    offer = await repo.one(
        conn,
        availability.OFFERS + " and v.id=%s and s.provider_subject_id=%s",
        (revision, user),
    )
    if not offer or offer["test_artifact"]:
        sessions.refuse("Sessionen finns inte.", 404)
    return await repo.one(
        conn,
        "select replacement_id,command_digest from app.company_session_offer_changes where revision_id=%s",
        (revision,),
    )


async def remove(conn, user, revision):
    previous = await owned(conn, user, revision)
    if previous and previous["replacement_id"]:
        sessions.refuse("Sessionen har redan ändrats. Öppna den aktuella versionen.")
    if not previous:
        await conn.execute(
            "insert into app.company_session_offer_changes(revision_id) values (%s)",
            (revision,),
        )
    return {"removed": True}


async def edit(conn, user, revision, data):
    previous = await owned(conn, user, revision)
    if data.starts:
        sessions.refuse("Ändra tiderna i sessionens kalender.", 422)
    digest = sha256(
        data.model_dump_json(
            exclude=set() if data.additional_variants else {"additional_variants"}
        ).encode()
    ).hexdigest()
    if previous:
        if previous["replacement_id"] and previous["command_digest"] == digest:
            return {"revision_id": str(previous["replacement_id"])}
        sessions.refuse(
            "Sessionen har redan ändrats eller tagits bort. Öppna kalendern igen."
        )

    request_id = uuid5(revision, str(data.request_id))
    if await repo.one(
        conn,
        "select id from app.dpp_practice_sessions where provider_subject_id=%s and company_request_id=%s",
        (user, request_id),
    ):
        sessions.refuse("Försöket hör till en annan session.")
    result = await sessions.create(
        conn, user, data.model_copy(update={"request_id": request_id})
    )
    replacement = UUID(result["revision_id"])
    # Preserve the hours Alex offered. A longer service must still fit in full.
    await conn.execute(
        """insert into app.company_session_availability(id,revision_id,starts_at,ends_at,start_minutes)
           select gen_random_uuid(),%s,starts_at,ends_at,start_minutes from app.company_session_availability
           where revision_id=%s and withdrawn_at is null and
             ends_at >= greatest(starts_at,now()+make_interval(mins=>%s))+make_interval(mins=>%s)""",
        (replacement, revision, data.company_notice_minutes, data.duration_minutes),
    )
    for slot in await repo.many(
        conn,
        """select starts_at, starts_at+make_interval(mins=>%s) as new_end from app.dpp_practice_slots
           where session_revision_id=%s and company_availability_id is null and withdrawn_at is null
             and starts_at>=now()+make_interval(mins=>%s) and ends_at>=starts_at+make_interval(mins=>%s)""",
        (
            data.duration_minutes,
            revision,
            data.company_notice_minutes,
            data.duration_minutes,
        ),
    ):
        await sessions.insert_slot(
            conn, replacement, slot["starts_at"], slot["new_end"]
        )
    await conn.execute(
        """insert into app.company_session_offer_changes(revision_id,replacement_id,command_digest)
           values (%s,%s,%s)""",
        (revision, replacement, digest),
    )
    return result
