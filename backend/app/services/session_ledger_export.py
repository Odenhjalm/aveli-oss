
from __future__ import annotations

import re
from datetime import date

from ..repositories import pro as repo
from .teacher_session_service import SessionError

EVENTS = {
    "payment_verified": "Betalning verifierad (köparens totalpris)",
    "fee_retained": "Avelis förmedlingsavgift innehållen (20 %, inklusive moms)",
    "seller_share_held": "Säljarens andel hållen (80 %)",
    "transfer_verified": "Överföring till säljaren verifierad",
    "refund_verified": "Återbetalning till köparen bokförd",
    "reversal_verified": "Återtag från säljaren verifierat",
    "seller_debt_written_off": "Säljarskuld avskriven (Avelis kostnad)",
    "dispute_opened": "Betalningstvist öppnad (debiteras Avelis saldo)",
    "dispute_won": "Betalningstvist vunnen",
    "dispute_lost": "Betalningstvist förlorad (köparens kreditering)",
    "fee_invoice": "Faktura förmedlingsavgift",
    "fee_credit_note": "Kreditfaktura förmedlingsavgift",
}

_LOCAL = "({} at time zone 'Europe/Stockholm')::date"

_SQL = f"""
with b as (
  select k.id as booking_id, k.reservation_id, s.seller, s.gross_ore, s.platform_ore, s.seller_ore, c.charge_ref, c.verified_at
    from app.dpp_paid_booking k join app.dpp_price_snapshot s using (reservation_id)
    join app.dpp_verified_charge c on c.reservation_id = k.reservation_id
   where s.mode = 'test'
), unbooked as (
  select c.reservation_id,s.seller,c.gross_ore,c.charge_ref,c.verified_at
    from app.dpp_verified_charge c join app.dpp_price_snapshot s using(reservation_id,mode)
   where c.mode='test' and not exists(select from app.dpp_paid_booking k where k.reservation_id=c.reservation_id)
)
select * from (
  select {_LOCAL.format('b.verified_at')} as day, 'payment_verified' as event, b.reservation_id, b.seller, b.gross_ore as amount, null::bigint as vat, b.charge_ref as ref from b
  union all
  select {_LOCAL.format('u.verified_at')}, 'payment_verified', u.reservation_id, u.seller, u.gross_ore, null, u.charge_ref from unbooked u
  union all
  select j.booked_on, 'refund_verified', u.reservation_id, u.seller, j.amount_ore, null, j.source_ref
    from unbooked u join app.dpp_unbooked_refund_receipts j using(reservation_id)
  union all
  select {_LOCAL.format('b.verified_at')}, 'fee_retained', b.reservation_id, b.seller, b.platform_ore, null, b.charge_ref from b
  union all
  select {_LOCAL.format('b.verified_at')}, 'seller_share_held', b.reservation_id, b.seller, b.seller_ore, null, b.charge_ref from b
  union all
  select {_LOCAL.format('a.attempted_at')}, 'transfer_verified', b.reservation_id, b.seller, t.amount_ore, null, a.provider_ref
    from b join app.dpp_seller_transfers t on t.booking_id = b.booking_id
    join app.dpp_transfer_attempts a on a.booking_id = t.booking_id and a.outcome = 'created'
  union all
  select j.booked_on, 'refund_verified', b.reservation_id, b.seller, j.amount_ore, null, j.source_ref
    from b join app.dpp_booking_adjustment j on j.booking_id = b.booking_id and j.event_kind = 'refund'
  union all
  select {_LOCAL.format('a.attempted_at')}, 'reversal_verified', b.reservation_id, b.seller, v.amount_ore, null, a.provider_ref
    from b join app.dpp_transfer_reversals v on v.booking_id = b.booking_id
    join app.dpp_reversal_attempts a on a.booking_id = v.booking_id and a.outcome = 'created'
  union all
  select {_LOCAL.format('w.decided_at')}, 'seller_debt_written_off', b.reservation_id, b.seller, w.amount_ore, null, null
    from b join app.dpp_seller_debt_writeoffs w on w.booking_id = b.booking_id
  union all
  select {_LOCAL.format('d.opened_at')}, 'dispute_opened', b.reservation_id, b.seller, d.amount_ore, null, d.dispute_ref
    from b join app.dpp_session_disputes d on d.booking_id = b.booking_id
  union all
  select {_LOCAL.format('o.closed_at')}, 'dispute_' || o.outcome, b.reservation_id, b.seller, o.credited_ore, null, d.dispute_ref
    from b join app.dpp_session_disputes d on d.booking_id = b.booking_id join app.dpp_dispute_outcomes o using (dispute_ref)
  union all
  select i.issued_on, case i.kind when 'invoice' then 'fee_invoice' else 'fee_credit_note' end, b.reservation_id, b.seller,
         i.fee_ore, i.vat_ore, i.number::text
    from b join app.dpp_fee_invoices i on i.booking_id = b.booking_id
) rows
where day >= %s and day < %s
order by day, reservation_id, event
"""


def _month(month: str) -> tuple[date, date]:
    if not re.fullmatch(r"20[0-9]{2}-(0[1-9]|1[0-2])", month or ""):
        raise SessionError("request_invalid", 422)
    start = date.fromisoformat(month + "-01")
    return start, date(start.year + (start.month == 12), start.month % 12 + 1, 1)


def kronor(ore: int | None) -> str:
    if ore is None:
        return ""
    sign = "-" if ore < 0 else ""
    return f"{sign}{abs(ore) // 100},{abs(ore) % 100:02d}"


async def ledger_rows(conn, month: str) -> list[dict]:
    start, end = _month(month)
    rows = await repo.many(conn, _SQL, (start, end))
    return [{"day": r["day"].isoformat(), "event": r["event"], "reservation_id": str(r["reservation_id"]),
             "seller": str(r["seller"]), "amount_ore": int(r["amount"]), "vat_ore": None if r["vat"] is None else int(r["vat"]),
             "ref": r["ref"]} for r in rows]


def to_csv(rows: list[dict]) -> str:
    def cell(v: str) -> str:
        return '"' + v.replace('"', '""') + '"' if any(ch in v for ch in ';"\n') else v

    lines = ["datum;händelse;bokning;säljare;belopp;moms;referens"]
    for r in rows:
        lines.append(";".join(cell(x) for x in (r["day"], EVENTS[r["event"]], r["reservation_id"], r["seller"],
                                                 kronor(r["amount_ore"]), kronor(r["vat_ore"]), r["ref"] or "")))
    return "﻿" + "\r\n".join(lines) + "\r\n"


async def export(conn, actor_id, month: str) -> str:
    from . import booking_money_service as money

    if not await money.is_escalation_holder(conn, str(actor_id)):
        raise SessionError("decision_not_authorized", 403)
    return to_csv(await ledger_rows(conn, month))
