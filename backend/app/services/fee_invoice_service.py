
from __future__ import annotations

import json
import re
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

from ..repositories import pro as repo
from .teacher_session_service import SessionError

STOCKHOLM = ZoneInfo("Europe/Stockholm")


def vat_inside(fee_ore: int, rate_bp: int) -> int:
    """Calculate included VAT, rounding half up to whole minor units."""
    return int((Decimal(fee_ore) * rate_bp / (10000 + rate_bp)).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def _day(at: datetime) -> date:
    return at.astimezone(STOCKHOLM).date()


async def _basis_on(conn, day: date):
    return await repo.one(conn, "select * from app.dpp_fee_vat_basis where valid_from <= %s order by valid_from desc limit 1", (day,))


async def record_vat_basis(conn, actor_id, *, valid_from: str, rate_bp: int, issuer_name: str, issuer_org_no: str,
                           issuer_address: str, vat_number: str, decision_ref: str) -> dict:
    from . import booking_money_service as money

    actor = str(actor_id)
    if not await money.is_escalation_holder(conn, actor):
        raise SessionError("decision_not_authorized", 403)
    try:
        day = date.fromisoformat(valid_from)
    except (TypeError, ValueError):
        raise SessionError("request_invalid", 422)
    fields = {"rate_bp": rate_bp, "issuer_name": (issuer_name or "").strip(), "issuer_org_no": (issuer_org_no or "").strip(),
              "issuer_address": (issuer_address or "").strip(), "vat_number": (vat_number or "").strip(),
              "decision_ref": (decision_ref or "").strip()}
    if (type(rate_bp) is not int or not 0 <= rate_bp <= 2500 or not re.fullmatch(r"SE[0-9]{12}", fields["vat_number"])
            or not re.fullmatch(r"[0-9]{6}-[0-9]{4}", fields["issuer_org_no"])
            or not all(fields[k] for k in ("issuer_name", "issuer_address", "decision_ref"))):
        raise SessionError("request_invalid", 422)
    prior = await repo.one(conn, "select * from app.dpp_fee_vat_basis where valid_from=%s", (day,))
    if prior is None:
        prior = await repo.one(
            conn, """insert into app.dpp_fee_vat_basis(valid_from,rate_bp,issuer_name,issuer_org_no,issuer_address,vat_number,
                     decided_by,decision_ref) values(%s,%s,%s,%s,%s,%s,%s,%s) returning *""",
            (day, rate_bp, fields["issuer_name"], fields["issuer_org_no"], fields["issuer_address"], fields["vat_number"],
             actor, fields["decision_ref"]))
    elif any(prior[k] != v for k, v in fields.items()):
        raise SessionError("command_conflict", 409)
    return _basis_view(prior)


def _basis_view(b) -> dict:
    return {"valid_from": b["valid_from"].isoformat(), "rate_bp": b["rate_bp"], "issuer_name": b["issuer_name"],
            "issuer_org_no": b["issuer_org_no"], "issuer_address": b["issuer_address"], "vat_number": b["vat_number"]}


async def _next_number(conn) -> int:
    await conn.execute("lock table app.dpp_fee_invoices in share row exclusive mode")
    row = await repo.one(conn, "select coalesce(max(number),0)+1 as n from app.dpp_fee_invoices")
    return int(row["n"])


async def issue_fee_invoices(conn, *, at=None, limit: int = 20) -> dict:
    """Issue the invoice of each earned fee and the credit note of each invoiced fee whose full refund is booked."""
    now = at or await repo.now(conn)
    day = _day(now)
    done = {"invoices": 0, "credit_notes": 0, "waiting_for_vat_basis": 0}
    earned = await repo.many(
        conn, """select b.id as booking_id, s.seller, s.platform_ore, a.trader_identity
                   from app.dpp_paid_booking b join app.dpp_price_snapshot s using (reservation_id)
                   left join app.dpp_seller_terms_acceptances a on a.id::text = s.terms_ref and a.seller = s.seller
                  where s.mode='test'
                    and exists(select from app.dpp_transfer_attempts t where t.booking_id=b.id and t.outcome='created')
                    and not exists(select from app.dpp_fee_invoices i where i.booking_id=b.id and i.kind='invoice')
                  order by b.id limit %s""", (limit,))
    if earned:
        basis = await _basis_on(conn, day)
        if basis is None:
            done["waiting_for_vat_basis"] = len(earned)
        else:
            for row in earned:
                vat = vat_inside(row["platform_ore"], basis["rate_bp"])
                identity = row["trader_identity"]
                await conn.execute(
                    """insert into app.dpp_fee_invoices(number,kind,booking_id,seller,vat_basis_id,issued_on,fee_ore,rate_bp,vat_ore,
                         net_ore,seller_identity,issued_at) values(%s,'invoice',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (await _next_number(conn), row["booking_id"], row["seller"], basis["id"], day, row["platform_ore"],
                     basis["rate_bp"], vat, row["platform_ore"] - vat, json.dumps(identity) if identity is not None else None, now))
                done["invoices"] += 1
    refunded = await repo.many(
        conn, """select i.* from app.dpp_fee_invoices i
                  where i.kind='invoice'
                    and exists(select from app.dpp_booking_adjustment j where j.booking_id=i.booking_id and j.event_kind='refund')
                    and not exists(select from app.dpp_fee_invoices c where c.credits=i.id)
                  order by i.number limit %s""", (limit,))
    for inv in refunded:
        await conn.execute(
            """insert into app.dpp_fee_invoices(number,kind,booking_id,credits,seller,vat_basis_id,issued_on,fee_ore,rate_bp,vat_ore,
                 net_ore,seller_identity,issued_at) values(%s,'credit_note',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (await _next_number(conn), inv["booking_id"], inv["id"], inv["seller"], inv["vat_basis_id"], max(day, inv["issued_on"]),
             inv["fee_ore"], inv["rate_bp"], inv["vat_ore"], inv["net_ore"],
             json.dumps(inv["seller_identity"]) if inv["seller_identity"] is not None else None, now))
        done["credit_notes"] += 1
    return done


_INVOICE_SQL = """select i.*, v.issuer_name, v.issuer_org_no, v.issuer_address, v.vat_number, c.number as credits_number,
                         s.start_at, s.gross_ore, b.reservation_id
                    from app.dpp_fee_invoices i join app.dpp_fee_vat_basis v on v.id=i.vat_basis_id
                    join app.dpp_paid_booking b on b.id=i.booking_id join app.dpp_price_snapshot s on s.reservation_id=b.reservation_id
                    left join app.dpp_fee_invoices c on c.id=i.credits"""


def _invoice_view(r) -> dict:
    return {"invoice_id": str(r["id"]), "number": r["number"], "kind": r["kind"], "issued_on": r["issued_on"].isoformat(),
            "credits_number": r["credits_number"], "reservation_id": str(r["reservation_id"]),
            "session_starts_at": r["start_at"].isoformat(), "session_price_ore": r["gross_ore"],
            "fee_ore": r["fee_ore"], "net_ore": r["net_ore"], "vat_ore": r["vat_ore"], "rate_bp": r["rate_bp"],
            "issuer": {"name": r["issuer_name"], "org_no": r["issuer_org_no"], "address": r["issuer_address"],
                       "vat_number": r["vat_number"]},
            "recipient": r["seller_identity"]}


async def seller_invoices(conn, seller_id) -> dict:
    rows = await repo.many(conn, _INVOICE_SQL + " where i.seller=%s order by i.number desc", (str(seller_id),))
    return {"invoices": [_invoice_view(r) for r in rows]}


async def seller_invoice(conn, seller_id, invoice_id) -> dict:
    try:
        iid = str(UUID(str(invoice_id)))
    except (TypeError, ValueError):
        raise SessionError("not_found", 404)
    row = await repo.one(conn, _INVOICE_SQL + " where i.id=%s and i.seller=%s", (iid, str(seller_id)))
    if row is None:
        raise SessionError("not_found", 404)
    return _invoice_view(row)


async def statement(conn, seller_id, month: str) -> dict:
    """Summarize sales, fees, refunds, transfers and reversals by Stockholm calendar month."""
    if not re.fullmatch(r"20[0-9]{2}-(0[1-9]|1[0-2])", month or ""):
        raise SessionError("request_invalid", 422)
    start = date.fromisoformat(month + "-01")
    end = date(start.year + (start.month == 12), start.month % 12 + 1, 1)
    seller = str(seller_id)
    local = "(%s at time zone 'Europe/Stockholm')::date"

    async def one(sql, params):
        row = await repo.one(conn, sql, params)
        return {k: int(v or 0) for k, v in row.items()}

    sales = await one(f"""select count(*) as count, sum(s.gross_ore) as gross_ore, sum(s.seller_ore) as seller_share_ore
                           from app.dpp_paid_booking b join app.dpp_price_snapshot s using (reservation_id)
                           join app.dpp_verified_charge c using (reservation_id)
                          where s.seller=%s and s.mode='test' and {local % 'c.verified_at'} >= %s and {local % 'c.verified_at'} < %s""",
                      (seller, start, end))
    refunds = await one("""select count(*) as count, sum(j.amount_ore) as amount_ore
                             from app.dpp_booking_adjustment j join app.dpp_paid_booking b on b.id=j.booking_id
                             join app.dpp_price_snapshot s on s.reservation_id=b.reservation_id
                            where s.seller=%s and j.event_kind='refund' and j.booked_on >= %s and j.booked_on < %s""",
                        (seller, start, end))
    transfers = await one(f"""select count(*) as count, sum(t.amount_ore) as amount_ore
                               from app.dpp_seller_transfers t join app.dpp_transfer_attempts a on a.booking_id=t.booking_id and a.outcome='created'
                              where t.seller=%s and {local % 'a.attempted_at'} >= %s and {local % 'a.attempted_at'} < %s""",
                          (seller, start, end))
    reversals = await one(f"""select count(*) as count, sum(v.amount_ore) as amount_ore
                               from app.dpp_transfer_reversals v join app.dpp_seller_transfers t on t.booking_id=v.booking_id
                               join app.dpp_reversal_attempts a on a.booking_id=v.booking_id and a.outcome='created'
                              where t.seller=%s and {local % 'a.attempted_at'} >= %s and {local % 'a.attempted_at'} < %s""",
                          (seller, start, end))
    fees = await one("""select count(*) filter (where kind='invoice') as invoices, count(*) filter (where kind='credit_note') as credit_notes,
                               sum(case when kind='invoice' then fee_ore else -fee_ore end) as fee_ore,
                               sum(case when kind='invoice' then vat_ore else -vat_ore end) as vat_ore
                          from app.dpp_fee_invoices where seller=%s and issued_on >= %s and issued_on < %s""", (seller, start, end))
    from . import booking_money_service as money

    return {"month": month, "sales": sales, "refunds": refunds, "transfers": transfers, "reversals": reversals, "fees": fees,
            # SV 12.2/12.3: open debts are shown whatever the month, with their due dates.
            "debts": await money.seller_debts(conn, seller)}
