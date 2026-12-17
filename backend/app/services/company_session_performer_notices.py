from __future__ import annotations

import json
from datetime import timedelta
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from ..config import settings
from ..db import pool
from ..repositories import pro as repo
from . import booking_sms_transport, email_service
from . import company_session_performer_view as performer_view
from . import company_session_service as sessions
from .company_session_rights import locked

SWEDEN = ZoneInfo("Europe/Stockholm")
AUTHORITY = "AVELI-OWN-SESSION-PERFORMER-NOTICES-2026-12-10-v1"
TERMINAL = frozenset({"accepted", "failed", "skipped", "uncertain"})


async def register_recipient(conn, performer_user_id, email, sms_number, authority_ref):
    """Private operator entry; never returns or logs either destination."""
    performer = UUID(str(performer_user_id))
    if authority_ref != AUTHORITY:
        raise ValueError("company_performer_recipient_authority")
    address = str(email).strip()
    number = str(sms_number).strip()
    await repo.lock(conn, [performer])
    if not await sessions.performer(conn, performer):
        raise ValueError("company_performer_recipient_permission")
    account = await repo.one(
        conn, "select email,email_confirmed_at from auth.users where id=%s for share",
        (performer,),
    )
    if (
        not account or not account["email_confirmed_at"]
        or address.lower() != str(account["email"] or "").strip().lower()
        or not booking_sms_transport.swedish_mobile(number)
    ):
        raise ValueError("company_performer_recipient_unverified")
    row = await repo.one(
        conn,
        """insert into app.company_session_performer_recipients as configured
           (performer_subject_id,email,sms_number,enabled,authority_ref)
           values(%s,%s,%s,true,%s)
           on conflict(performer_subject_id) do update
             set email=excluded.email,sms_number=excluded.sms_number,
                 enabled=true,authority_ref=excluded.authority_ref
           where (configured.email,configured.sms_number,configured.enabled,configured.authority_ref)
             is distinct from (excluded.email,excluded.sms_number,true,excluded.authority_ref)
           returning performer_subject_id,revision,enabled""",
        (performer, address, number, authority_ref),
    )
    if row is None:
        row = await repo.one(
            conn,
            "select performer_subject_id,revision,enabled from app.company_session_performer_recipients where performer_subject_id=%s",
            (performer,),
        )
    return dict(row)


async def schedule(conn, order_id):
    """Caller owns the confirmation transaction and canonical booking locks."""
    result = await conn.execute(
        """insert into app.company_session_performer_notices
           (order_id,performer_subject_id,channel,occasion,due_at)
           select p.order_id,r.provider_subject_id,n.channel,n.occasion,n.due_at
           from app.company_session_purchases p
           join app.orders o on o.id=p.order_id
           join app.dpp_reservations r on r.id=p.reservation_id
           cross join lateral (values
             ('email','booking_confirmed',p.confirmed_at),
             ('sms','reminder',r.starts_at-interval '1 hour')
           ) n(channel,occasion,due_at)
           where p.order_id=%s and p.confirmed_at is not null
             and p.confirmed_payment_id is not null and p.cancelled_at is null
             and p.fulfilled_at is null and p.review_reason is null
             and o.provider_environment='live' and o.status::text in ('paid','refunded')
             and r.state='active' and r.starts_at>clock_timestamp()
             and app.company_session_performer_allowed(r.provider_subject_id)
             and app.dpp_subject_active(r.recipient_subject_id)
           on conflict(order_id,performer_subject_id,channel,occasion) do nothing""",
        (order_id,),
    )
    return result.rowcount


async def backfill(conn, performer_user_id, *, limit=500):
    """Explicit, bounded activation for one performer; no payment/event replay."""
    performer = UUID(str(performer_user_id))
    if not 1 <= limit <= 500:
        raise ValueError("company_performer_backfill_limit")
    # Read a bounded identity set first, then acquire every participant in the
    # canonical global order before revalidating any booking or configuration.
    rows = await repo.many(
        conn,
        """select p.order_id,o.user_id,r.provider_subject_id from app.company_session_purchases p
           join app.dpp_reservations r on r.id=p.reservation_id
           join app.orders o on o.id=p.order_id
           where r.provider_subject_id=%s and r.starts_at>clock_timestamp()
             and r.state='active' and p.confirmed_at is not null
             and p.cancelled_at is null and p.fulfilled_at is null and p.review_reason is null
             and o.provider_environment='live' and o.status::text in ('paid','refunded')
             and (select count(*) from app.company_session_performer_notices n
                  where n.order_id=p.order_id and n.performer_subject_id=r.provider_subject_id)<2
           order by r.starts_at,p.order_id limit %s""",
        (performer, limit),
    )
    participants = {performer}
    for row in rows:
        participants.update((row["user_id"], row["provider_subject_id"]))
    await repo.lock(conn, participants)
    if not await sessions.performer(conn, performer):
        raise ValueError("company_performer_backfill_permission")
    count = 0
    for row in rows:
        await locked(conn, row["order_id"], participant=performer)
        count += await schedule(conn, row["order_id"])
    return count


def _email_body(order, detail, now):
    start = order["starts_at"].astimezone(SWEDEN)
    end = order["ends_at"].astimezone(SWEDEN)
    offer = order["frozen_facts"]["offer"]
    telephone = detail["telephone"] or "Telefonnummer är inte tillgängligt."
    buyer = detail["buyer_display_name"] or "Kundens namn är inte tillgängligt."
    method = str(offer.get("delivery_method") or "")
    delivery = {"telephone": "Telefon", "phone": "Telefon", "video": "Videosamtal",
                "online": "Digital session", "in_person": "På plats"}.get(method.lower(), method)
    duration = int((order["ends_at"] - order["starts_at"]).total_seconds() // 60)
    booking_url = str(settings.frontend_base_url or "").rstrip("/") + "/booking?vy=bolag"
    state = detail["preparation_state"]
    if state == "not_configured":
        preparation = "Ingen förberedelsefråga är kopplad till den här bokningen."
    else:
        answer = {
            "unanswered": "Kunden har ännu inte lämnat något svar.",
            "unavailable": "Svaret är inte tillgängligt.",
        }.get(state, detail["answer"] or "Kunden har ännu inte lämnat något svar.")
        preparation = f"Förberedelsefråga: {detail['question']}\nSvar: {answer}"
    return (
        "Ny kundbokning hos Aveli\n"
        f"Bokningsreferens: {order['order_id']}\n"
        f"Session: {offer['title']}\n"
        f"Datum: {start:%Y-%m-%d}\n"
        f"Tid: {start:%H.%M}–{end:%H.%M} (svensk tid)\n"
        f"Längd: {duration} minuter\n"
        f"Genomförande: {delivery}\n"
        "Status: Bekräftad\n"
        f"Kund: {buyer}\nTelefon: {telephone}\n\n"
        f"{preparation}\n\n"
        f"Uppgifterna hämtades {now.astimezone(SWEDEN):%Y-%m-%d kl. %H.%M} (svensk tid). "
        f"Senare ändringar finns i Mina kundbokningar i appen: {booking_url}"
    )


def _sms_body(order, detail):
    local = order["starts_at"].astimezone(SWEDEN)
    buyer = detail["buyer_display_name"] or "en kund"
    return (
        f"Påminnelse från Aveli: du har en bokning med {buyer} "
        f"den {local.day}/{local.month} kl. {local:%H.%M}. "
        "Öppna Mina kundbokningar för aktuella uppgifter."
    )


def _transport_available(channel):
    if channel == "sms":
        return booking_sms_transport.enabled()
    return bool(settings.resend_api_key and settings.email_from)


async def _recipient(conn, performer):
    return await repo.one(
        conn,
        """select p.*,u.email as current_email,u.email_confirmed_at
           from app.company_session_performer_recipients p
           join auth.users u on u.id=p.performer_subject_id
           where p.performer_subject_id=%s for share of p,u""",
        (performer,),
    )


def _recipient_matches(recipient, revision=None):
    return bool(
        recipient and recipient["enabled"] and recipient["email_confirmed_at"]
        and str(recipient["current_email"] or "").strip().lower() == recipient["email"].lower()
        and (revision is None or revision == recipient["revision"])
        and booking_sms_transport.swedish_mobile(recipient["sms_number"])
    )


async def _current(conn, candidate):
    order = await locked(conn, candidate["order_id"], participant=candidate["performer_subject_id"])
    await sessions.active(conn, order["user_id"])
    detail = await performer_view.read(conn, candidate["performer_subject_id"], candidate["order_id"])
    now = await repo.now(conn)
    if (
        order["provider_subject_id"] != candidate["performer_subject_id"]
        or order["provider_environment"] != "live"
        or order["status"] not in ("paid", "refunded")
        or not order["confirmed_payment_id"] or not order["confirmed_at"]
        or order["cancelled_at"] or order["fulfilled_at"] or order["review_reason"]
        or order["state"] != "active" or order["starts_at"] <= now
    ):
        raise HTTPException(409, "Bokningen kan inte aviseras.")
    return order, detail, now


async def _finish(conn, notice, status, reason, *, reference=None, retry_at=None):
    await conn.execute(
        """update app.company_session_performer_notices
           set status=%s,provider_reference=%s,reason_code=%s,next_attempt_at=%s
           where id=%s and status=%s and claim_token is not distinct from %s""",
        (status, reference, reason, retry_at, notice["id"], notice["status"], notice["claim_token"]),
    )


async def _prepare(notice_id):
    async with pool.connection() as conn, conn.transaction():
        candidate = await repo.one(
            conn, "select * from app.company_session_performer_notices where id=%s",
            (notice_id,),
        )
        if not candidate or candidate["status"] != "pending":
            return None, False
        try:
            order, detail, now = await _current(conn, candidate)
        except HTTPException:
            row = await repo.one(conn,
                "select * from app.company_session_performer_notices where id=%s for update",
                (notice_id,))
            if row["status"] == "pending":
                await _finish(conn, row, "uncertain" if row["attempts"] else "skipped", "booking_unavailable")
                return None, True
            return None, False
        recipient = await _recipient(conn, candidate["performer_subject_id"])
        row = await repo.one(conn,
            "select * from app.company_session_performer_notices where id=%s for update",
            (notice_id,))
        if (
            row["status"] != "pending" or row["due_at"] > now
            or (row["next_attempt_at"] and row["next_attempt_at"] > now)
        ):
            return None, False
        if not _recipient_matches(recipient, row["recipient_revision"]):
            if row["attempts"]:
                await _finish(conn, row, "uncertain", "recipient_changed")
                return None, True
            return None, False
        if not _transport_available(row["channel"]):
            return None, False
        envelope = await repo.one(conn,
            "select envelope,purge_at from app.company_session_performer_notice_envelopes where notice_id=%s",
            (notice_id,))
        if row["first_handoff_at"] and (
            not envelope or envelope["purge_at"] <= now
            or row["attempts"] >= (4 if row["channel"] == "sms" else 5)
            or row["retry_until"] <= now + timedelta(
                seconds=7 if row["channel"] == "sms" else email_service.FROZEN_EMAIL_BUDGET_SECONDS
            )
        ):
            await _finish(conn, row, "uncertain", "retry_window_closed")
            return None, True
        token = uuid4()
        claimed = await repo.one(
            conn,
            """update app.company_session_performer_notices
               set status='dispatching',claim_token=%s,recipient_revision=%s,reason_code=null
               where id=%s and status='pending' returning *""",
            (token, recipient["revision"], notice_id),
        )
        if not envelope:
            if row["channel"] == "email":
                body = {"from": settings.email_from, "to": [recipient["email"]],
                        "subject": "Ny kundbokning hos Aveli",
                        "text": _email_body(order, detail, now)}
            else:
                body = {"number": recipient["sms_number"], "message": _sms_body(order, detail),
                        "reference": str(notice_id)}
            frozen = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            await conn.execute(
                "insert into app.company_session_performer_notice_envelopes(notice_id,envelope) values(%s,%s)",
                (notice_id, frozen),
            )
        return dict(claimed), True


async def _record_outcome(conn, notice, outcome):
    """Only closed provider evidence crosses this boundary; no raw payload log."""
    now = await repo.now(conn)
    maximum = 4 if notice["channel"] == "sms" else 5
    status, reference, retry_at = "uncertain", None, None
    if notice["channel"] == "sms":
        result = outcome.status
        reason = "provider_" + result
        if result == "accepted":
            status, reference = "accepted", outcome.reference
        elif result == "failed":
            status = "failed"
        elif result == "retry":
            retry_at = now + timedelta(minutes=notice["attempts"])
            if notice["attempts"] < maximum and retry_at < notice["retry_until"]:
                status = "pending"
            else:
                status, retry_at = "failed", None
    else:
        reason = outcome.reason_code or "provider_unknown"
        if outcome.outcome == "accepted":
            status, reference = "accepted", outcome.provider_message_id
        else:
            retryable = (
                outcome.outcome == "uncertain" or outcome.http_status == 429
                or (outcome.http_status == 409 and outcome.provider_code == "concurrent_idempotent_requests")
            )
            if retryable:
                seconds = max(60 * notice["attempts"], outcome.retry_after_seconds or 0)
                retry_at = now + timedelta(seconds=seconds)
                if notice["attempts"] < maximum and retry_at + timedelta(seconds=30) < notice["retry_until"]:
                    status = "pending"
                else:
                    status, retry_at = ("failed" if outcome.outcome == "rejected" else "uncertain"), None
            else:
                status = "failed"
    await _finish(conn, notice, status, reason, reference=reference, retry_at=retry_at)


async def _handoff(prepared):
    # The first transaction already committed the frozen handoff. This separate,
    # bounded company-booking fence serializes cancellation and recipient changes
    # against transport. It never keeps the handoff transaction open across I/O.
    async with pool.connection() as conn, conn.transaction():
        invalid = None
        try:
            order, _, now = await _current(conn, prepared)
        except HTTPException:
            invalid = "booking_unavailable"
            now = await repo.now(conn)
        recipient = await _recipient(conn, prepared["performer_subject_id"])
        notice = await repo.one(conn,
            "select * from app.company_session_performer_notices where id=%s for update",
            (prepared["id"],))
        if notice["status"] != "dispatching" or notice["claim_token"] != prepared["claim_token"]:
            return
        if not _recipient_matches(recipient, notice["recipient_revision"]):
            invalid = invalid or "recipient_changed"
        envelope = await repo.one(conn,
            "select envelope,purge_at from app.company_session_performer_notice_envelopes where notice_id=%s for share",
            (notice["id"],))
        # A lock wait may consume the entire transport budget. Re-read the
        # database clock only after the final lock, immediately before handoff.
        now = await repo.now(conn)
        budget = timedelta(seconds=7 if notice["channel"] == "sms"
                           else email_service.FROZEN_EMAIL_BUDGET_SECONDS)
        if not envelope or envelope["purge_at"] <= now + budget:
            invalid = invalid or "private_envelope_missing"
        if not invalid and order["starts_at"] <= now + budget:
            invalid = "booking_window_closed"
        if not invalid and notice["claim_until"] <= now + budget:
            # This invocation has not called either provider. A fresh claim can
            # safely reuse the same frozen bytes, even for SMS, while there is
            # still time and attempt budget for the actual handoff.
            retry_at = now + timedelta(seconds=5)
            if (notice["attempts"] < (4 if notice["channel"] == "sms" else 5)
                and retry_at + budget < min(notice["retry_until"], order["starts_at"])):
                await _finish(conn, notice, "pending", "handoff_budget", retry_at=retry_at)
                return
            invalid = "claim_expired"
        if invalid:
            await _finish(conn, notice, "uncertain" if notice["attempts"] > 1 else "skipped", invalid)
            return
        body = json.loads(envelope["envelope"])
        if notice["channel"] == "sms":
            outcome = await booking_sms_transport.send(
                body["number"], body["message"], UUID(body["reference"]), order["starts_at"])
        else:
            outcome = await email_service.send_frozen_notification_email(
                purpose="company_session_performer_notice",
                envelope=body, idempotency_key="company-performer/" + str(notice["id"]),
                claim_until=notice["claim_until"], retry_until=notice["retry_until"])
        await _record_outcome(conn, notice, outcome)


async def dispatch_one():
    channels = [channel for channel in ("email", "sms") if _transport_available(channel)]
    if not channels:
        return False
    async with pool.connection() as conn:
        candidate = await repo.one(
            conn,
            """select n.id from app.company_session_performer_notices n
               join app.company_session_performer_recipients r on r.performer_subject_id=n.performer_subject_id
               where n.status='pending' and n.channel=any(%s) and r.enabled
                 and app.company_performer_recipient_current(r.performer_subject_id,r.revision)
                 and n.due_at<=clock_timestamp()
                 and (n.next_attempt_at is null or n.next_attempt_at<=clock_timestamp())
               order by n.due_at,n.id limit 1""",
            (channels,),
        )
    if not candidate:
        return False
    prepared, processed = await _prepare(candidate["id"])
    if prepared:
        await _handoff(prepared)
    return processed


async def maintain(limit=500):
    """Close expired windows/claims and erase private payload without replaying SMS."""
    async with pool.connection() as conn, conn.transaction():
        rows = await repo.many(
            conn,
            """select n.*,r.starts_at,clock_timestamp() as observed
               from app.company_session_performer_notices n
               join app.company_session_purchases p on p.order_id=n.order_id
               join app.dpp_reservations r on r.id=p.reservation_id
               where (n.status='dispatching' and n.claim_until<=clock_timestamp())
                  or (n.status='pending' and (r.starts_at<=clock_timestamp()
                      or p.cancelled_at is not null or p.fulfilled_at is not null))
               order by n.due_at,n.id limit %s for update of n skip locked""",
            (limit,),
        )
        for row in rows:
            now = row["observed"]
            if row["status"] == "dispatching":
                envelope = await repo.one(conn,
                    "select 1 from app.company_session_performer_notice_envelopes where notice_id=%s and purge_at>%s",
                    (row["id"], now + timedelta(seconds=30)))
                if row["channel"] == "email" and envelope and row["attempts"] < 5 and row["starts_at"] > now:
                    await _finish(conn, row, "pending", "claim_expired", retry_at=now)
                else:
                    await _finish(conn, row, "uncertain", "claim_expired")
            else:
                await _finish(conn, row, "uncertain" if row["attempts"] else "skipped", "booking_window_closed")
        await conn.execute(
            """with expired as (
                 select n.id from app.company_session_performer_notices n
                 join app.company_session_performer_notice_envelopes e on e.notice_id=n.id
                 where e.purge_at<=clock_timestamp() limit %s for update of n skip locked)
               delete from app.company_session_performer_notice_envelopes e
               using expired x where e.notice_id=x.id""",
            (limit,),
        )


async def run_batch(limit=50):
    await maintain()
    for _ in range(limit):
        if not await dispatch_one():
            break
