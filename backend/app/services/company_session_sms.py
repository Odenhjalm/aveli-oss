"""Two private, transactional notices for paid Aveli phone bookings."""

import logging
from datetime import timedelta
from uuid import uuid5
from zoneinfo import ZoneInfo

from ..db import pool
from ..repositories import pro as repo
from . import booking_sms_transport as transport
from .company_session_rights import locked

log = logging.getLogger(__name__)
SWEDEN = ZoneInfo("Europe/Stockholm")
REMINDER_LEAD = timedelta(hours=1)


async def schedule(conn, order_id):
    """The payment transaction creates both intents, only for a newly confirmed eligible order."""
    await conn.execute(
        """
        insert into app.company_session_sms(order_id,occasion,due_at)
        select p.order_id, sms.occasion, sms.due_at
        from app.company_session_purchases p
        join app.orders o on o.id=p.order_id
        join app.dpp_reservations r on r.id=p.reservation_id
        join app.company_session_contacts c on c.order_id=p.order_id
        cross join lateral (values ('confirmation',p.confirmed_at),
                                   ('reminder',r.starts_at-interval '1 hour')) as sms(occasion,due_at)
        where p.order_id=%s and p.confirmed_payment_id is not null and p.confirmed_at is not null
          and p.frozen_facts->'booking_sms'='true'::jsonb
          and o.provider_environment='live' and o.status='paid'
          and r.state='active' and p.cancelled_at is null and p.review_reason is null
          and r.starts_at>p.confirmed_at and c.purge_at>clock_timestamp()
          and (sms.occasion='confirmation' or sms.due_at>p.confirmed_at)
        on conflict (order_id,occasion) do nothing""",
        (order_id,),
    )


def message(occasion, starts_at):
    if occasion == "confirmation":
        local = starts_at.astimezone(SWEDEN)
        return (
            "Tack för din bokning hos Aveli! Alex ringer dig den "
            f"{local.day}/{local.month} kl. {local:%H.%M}."
        )
    return "Hej från Aveli! Om en timme ringer Alex dig."


async def dispatch_one():
    if not transport.enabled():
        return False
    async with pool.connection() as conn, conn.transaction():
        # A committed handoff cannot be repeated after an operator timeout or worker crash.
        row = await repo.one(
            conn,
            """
            with due as (select d.order_id, d.occasion from app.company_session_sms d
              where d.status='pending' and d.due_at<=clock_timestamp()
                and (d.occasion='confirmation' or not exists (
                    select 1 from app.company_session_sms c where c.order_id=d.order_id
                    and c.occasion='confirmation' and c.status in ('pending','dispatching')))
              order by d.due_at,d.order_id,d.occasion limit 1 for update of d skip locked)
            update app.company_session_sms s set status='dispatching',
              attempts=attempts+1, attempted_at=clock_timestamp()
            from due where (s.order_id,s.occasion)=(due.order_id,due.occasion)
            returning s.order_id,s.occasion,s.attempts""",
            (),
        )
    if not row:
        return False
    oid, occasion = row["order_id"], row["occasion"]
    async with pool.connection() as conn, conn.transaction():
        # The same booking lock guards cancellation, refunds and contact corrections.
        # Hold it through a bounded send so a completed cancellation or correction wins.
        order = await locked(conn, oid)
        contact = await repo.one(
            conn,
            """
            select c.callback_number,clock_timestamp() as observed,
              (select attempted_at from app.company_session_sms
               where order_id=c.order_id and occasion='confirmation' and status in ('accepted','uncertain')) as confirmation_at
            from app.company_session_contacts c join app.company_session_sms s using(order_id)
            where c.order_id=%s and s.occasion=%s and s.status='dispatching'
              and c.purge_at>clock_timestamp() for update of c,s""",
            (oid, occasion),
        )
        result = None
        if (
            order
            and contact
            and transport.swedish_mobile(contact["callback_number"])
            and order["provider_environment"] == "live"
            and order["status"] == "paid"
            and order["confirmed_payment_id"]
            and order["confirmed_at"]
            and order["state"] == "active"
            and not order["cancelled_at"]
            and not order["fulfilled_at"]
            and not order["review_reason"]
            and order["starts_at"] > contact["observed"]
        ):
            reminder_already_covered = (
                occasion == "reminder"
                and contact["confirmation_at"] is not None
                and contact["confirmation_at"] >= order["starts_at"] - REMINDER_LEAD
            )
            if not reminder_already_covered:
                result = await transport.send(
                    contact["callback_number"],
                    message(occasion, order["starts_at"]),
                    uuid5(oid, occasion),
                    order["starts_at"],
                )
        state = result.status if result else "skipped"
        if state == "retry":
            state = "pending" if row["attempts"] < 4 else "failed"
        await conn.execute(
            """update app.company_session_sms
            set status=%s,provider_reference=%s,
                due_at=case when %s='pending' then clock_timestamp()+make_interval(mins=>attempts) else due_at end
            where order_id=%s and occasion=%s and status='dispatching'""",
            (state, result.reference if result else None, state, oid, occasion),
        )
    if state in ("uncertain", "failed"):
        log.warning('Check booking SMS delivery. Outcome %s.', state)
    return True


async def run_batch(limit):
    if not transport.enabled():
        return
    async with pool.connection() as conn, conn.transaction():
        cur = await conn.execute("""update app.company_session_sms set status='uncertain'
            where status='dispatching' and attempted_at < clock_timestamp()-interval '10 minutes'""")
        if cur.rowcount:
            log.warning(
                'Check deliveries with an unknown outcome. Count %s.', cur.rowcount
            )
    for _ in range(limit):
        if not await dispatch_one():
            break
