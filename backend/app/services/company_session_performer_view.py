"""The same private, current booking view for its performer and notice worker."""

from ..repositories import pro as repo
from ..schemas.company_sessions import PerformerDetails
from . import company_session_service as sessions
from .company_session_rights import locked


async def read(conn, user, order_id):
    """The caller owns the transaction; canonical participant locks stay held."""
    order = await locked(conn, order_id, participant=user)
    await sessions.active(conn, user)
    buyer = await repo.subject(conn, order["user_id"])
    if (
        not buyer
        or buyer["deletion_state"] != "active"
        or str(order["provider_subject_id"]) != str(user)
        or not await sessions.performer(conn, user)
        or not order["confirmed_at"]
        or order["cancelled_at"]
        or order["fulfilled_at"]
        or order["review_reason"]
        or order["state"] != "active"
    ):
        sessions.refuse("Bokningen finns inte.", 404)

    row = await repo.one(
        conn,
        """
        select nullif(btrim(profile.display_name),'') as buyer_display_name,
               c.order_id is not null as contact_available,
               c.callback_number as telephone,
               v.company_preparation_question as question,
               c.preparation_answer as answer
        from app.company_session_purchases p
        join app.orders o on o.id=p.order_id
        join app.dpp_reservations r on r.id=p.reservation_id
        join app.dpp_practice_slots sl on sl.id=r.slot_id
        join app.dpp_session_revisions v on v.id=sl.session_revision_id
        left join app.profiles profile on profile.user_id=o.user_id
          and exists(select from app.auth_subjects a
                     where a.user_id=profile.user_id and a.deletion_state='active')
        left join app.company_session_contacts c on c.order_id=p.order_id
          and c.purge_at>clock_timestamp()
        where p.order_id=%s
        """,
        (order_id,),
    )
    if not row:
        sessions.refuse("Bokningen finns inte.", 404)
    if row["question"] is None:
        preparation_state = "not_configured"
    elif not row["contact_available"]:
        preparation_state = "unavailable"
    elif row["answer"] is None:
        preparation_state = "unanswered"
    else:
        preparation_state = "answered"
    return PerformerDetails(
        order_id=order_id,
        buyer_display_name=row["buyer_display_name"],
        telephone=row["telephone"],
        question=row["question"],
        answer=row["answer"] if preparation_state == "answered" else None,
        preparation_state=preparation_state,
        contact_available=row["contact_available"],
    ).model_dump(mode="json")
