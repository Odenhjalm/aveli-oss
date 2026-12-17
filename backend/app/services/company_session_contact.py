"""Erasable delivery contact, never copied to the order, provider or public projection."""

from ..db import pool
from ..repositories import pro as repo
from . import company_session_service as sessions
from .company_session_rights import locked


async def access(conn, user, order_id, replacement=None):
    order = await locked(conn, order_id, participant=user)
    await sessions.active(conn, user)
    buyer = str(order["user_id"]) == str(user)
    providing = (
        str(order["provider_subject_id"]) == str(user)
        and order["confirmed_at"]
        and replacement is None
        and await sessions.performer(conn, user)
    )
    if (
        not (buyer or providing)
        or order["cancelled_at"]
        or order["fulfilled_at"]
        or order["state"] != "active"
    ):
        sessions.refuse(
            "Ingen telefonkontakt är tillgänglig för den här bokningen.", 404
        )
    if replacement is None:
        sql = "select callback_number from app.company_session_contacts where order_id=%s and purge_at>clock_timestamp()"
        params = (order_id,)
    else:
        sql = "update app.company_session_contacts set callback_number=%s where order_id=%s and purge_at>clock_timestamp() returning callback_number"
        params = (replacement, order_id)
    row = await repo.one(conn, sql, params)
    if not row:
        sessions.refuse(
            "Ingen telefonkontakt är tillgänglig för den här bokningen.", 404
        )
    return {"telephone": row["callback_number"]}


async def purge(conn):
    # The purchase lock serializes expiry against a concurrently verified payment.
    cur = await conn.execute("""
        with expired as (select p.order_id from app.company_session_contacts c
          join app.company_session_purchases p using(order_id) where c.purge_at<=clock_timestamp()
          and not app.company_session_contact_retained(c.order_id)
          order by c.purge_at limit 500 for update of p skip locked)
        delete from app.company_session_contacts c using expired e
         where c.order_id=e.order_id and c.purge_at<=clock_timestamp()
           and not app.company_session_contact_retained(c.order_id)""")
    return cur.rowcount


async def purge_due():
    async with pool.connection() as conn, conn.transaction():
        if (
            await repo.one(
                conn, "select to_regclass('app.company_session_contacts') as rel"
            )
        )["rel"]:
            await purge(conn)


async def preparation(conn, user, order_id, replacement=None):
    """Only participants in the paid booking may access its erasable answer."""
    order = await locked(conn, order_id, participant=user)
    await sessions.active(conn, user)
    buyer = str(order["user_id"]) == str(user)
    providing = str(order["provider_subject_id"]) == str(user)
    if not (buyer or (providing and await sessions.performer(conn, user))):
        sessions.refuse("Bokningen finns inte.", 404)
    if (
        not order["confirmed_at"]
        or order["cancelled_at"]
        or order["fulfilled_at"]
        or order["review_reason"]
        or order["state"] != "active"
    ):
        sessions.refuse("Frågan är tillgänglig för en bekräftad bokning.", 404)
    row = await repo.one(
        conn,
        """
        select v.company_preparation_question as question, c.preparation_answer as answer,
               r.starts_at > clock_timestamp() as before_start
        from app.company_session_contacts c join app.company_session_purchases p using(order_id)
        join app.dpp_reservations r on r.id=p.reservation_id
        join app.dpp_practice_slots sl on sl.id=r.slot_id
        join app.dpp_session_revisions v on v.id=sl.session_revision_id
        where c.order_id=%s and c.purge_at>clock_timestamp() and v.company_preparation_question is not null
        for update of c""",
        (order_id,),
    )
    if not row:
        sessions.refuse("Det finns ingen fråga för den här bokningen.", 404)
    can_edit = buyer and row["before_start"]
    answer = row["answer"]
    if replacement is not None:
        if not can_edit:
            sessions.refuse("Bara köparen kan ändra svaret före sessionens start.", 403)
        answer = replacement.strip() or None
        await conn.execute(
            "update app.company_session_contacts set preparation_answer=%s where order_id=%s",
            (answer, order_id),
        )
    return {"question": row["question"], "answer": answer, "can_edit": can_edit}
