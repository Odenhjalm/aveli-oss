
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from ..repositories import pro as repo
from .session_stripe_receipts import reference

STOCKHOLM = ZoneInfo("Europe/Stockholm")


def _day(at: datetime):
    return at.astimezone(STOCKHOLM).date()


async def book_transfer_credits(conn, *, limit: int = 50) -> dict:
    done = {"credited": 0, "cancelled": 0, "dispute_refunds": 0}
    # A dispute lost on the whole price is the buyer's full refund, through the bank (slot 0216): booked as the refund
    # so that a reversal after it cancels the compensation like any other.
    lost = await repo.many(
        conn, """select b.id as booking_id, b.reservation_id, c.charge_ref, c.evidence_ref as payment_ref, s.gross_ore,
                        d.dispute_ref, o.closed_at
                   from app.dpp_session_disputes d join app.dpp_dispute_outcomes o using (dispute_ref)
                   join app.dpp_paid_booking b on b.id=d.booking_id
                   join app.dpp_price_snapshot s on s.reservation_id=b.reservation_id
                   join app.dpp_verified_charge c on c.reservation_id=b.reservation_id
                  where s.mode='test' and o.outcome='lost' and o.credited_ore >= s.gross_ore
                    and not exists(select from app.dpp_booking_adjustment j where j.booking_id=b.id and j.event_kind='refund')
                  limit %s""", (limit,))
    for r in lost:
        await conn.execute(
            """insert into app.dpp_booking_adjustment(evidence_ref,booking_id,reservation_id,mode,charge_ref,payment_evidence_ref,source_ref,
                 event_kind,parent_ref,booked_on,amount_ore)
               values(%s,%s,%s,'test',%s,%s,%s,'refund',%s,least(%s,(clock_timestamp() at time zone 'Europe/Stockholm')::date),%s)
               on conflict do nothing""",
            (reference("dispute", r["dispute_ref"]), r["booking_id"], r["reservation_id"], r["charge_ref"], r["payment_ref"],
             r["dispute_ref"], r["payment_ref"], _day(r["closed_at"]), r["gross_ore"]))
        done["dispute_refunds"] += 1
    credits = await repo.many(
        conn, """select b.id as booking_id, b.reservation_id, c.charge_ref, c.evidence_ref as payment_ref, s.seller_ore, s.platform_ore,
                        a.provider_ref, a.attempted_at
                   from app.dpp_seller_transfers t
                   join app.dpp_transfer_attempts a on a.booking_id=t.booking_id and a.outcome='created'
                   join app.dpp_paid_booking b on b.id=t.booking_id
                   join app.dpp_price_snapshot s on s.reservation_id=b.reservation_id
                   join app.dpp_verified_charge c on c.reservation_id=b.reservation_id
                  where s.mode='test'
                    and not exists(select from app.dpp_booking_adjustment j where j.booking_id=b.id and j.event_kind='credited')
                    and not exists(select from app.dpp_booking_adjustment j where j.booking_id=b.id and j.event_kind='refund')
                    and t.amount_ore = s.seller_ore
                  order by a.attempted_at limit %s""", (limit,))
    for r in credits:
        await conn.execute(
            """insert into app.dpp_booking_adjustment(evidence_ref,booking_id,reservation_id,mode,charge_ref,payment_evidence_ref,source_ref,
                 event_kind,parent_ref,booked_on,amount_ore,fee_ore,tax_ore)
               values(%s,%s,%s,'test',%s,%s,%s,'credited',%s,least(%s,(clock_timestamp() at time zone 'Europe/Stockholm')::date),%s,%s,0)
               on conflict do nothing""",
            (reference("credit", r["provider_ref"]), r["booking_id"], r["reservation_id"], r["charge_ref"], r["payment_ref"],
             r["provider_ref"], r["payment_ref"], _day(r["attempted_at"]), r["seller_ore"], r["platform_ore"]))
        done["credited"] += 1
    cancels = await repo.many(
        conn, """select b.id as booking_id, b.reservation_id, c.charge_ref, c.evidence_ref as payment_ref, j.evidence_ref as credit_ref,
                        j.booked_on as credit_day, j.amount_ore, j.fee_ore, j.tax_ore, f.booked_on as refund_day, a.provider_ref, a.attempted_at
                   from app.dpp_transfer_reversals v
                   join app.dpp_reversal_attempts a on a.booking_id=v.booking_id and a.outcome='created'
                   join app.dpp_paid_booking b on b.id=v.booking_id
                   join app.dpp_verified_charge c on c.reservation_id=b.reservation_id
                   join app.dpp_booking_adjustment j on j.booking_id=b.id and j.event_kind='credited'
                   join app.dpp_booking_adjustment f on f.booking_id=b.id and f.event_kind='refund'
                  where not exists(select from app.dpp_booking_adjustment x where x.booking_id=b.id and x.event_kind='entitlement_and_fee_cancelled')
                  order by a.attempted_at limit %s""", (limit,))
    for r in cancels:
        day = max(_day(r["attempted_at"]), r["credit_day"], r["refund_day"])
        await conn.execute(
            """insert into app.dpp_booking_adjustment(evidence_ref,booking_id,reservation_id,mode,charge_ref,payment_evidence_ref,source_ref,
                 event_kind,parent_ref,booked_on,amount_ore,fee_ore,tax_ore)
               values(%s,%s,%s,'test',%s,%s,%s,'entitlement_and_fee_cancelled',%s,
                      least(%s,(clock_timestamp() at time zone 'Europe/Stockholm')::date),%s,%s,%s)
               on conflict do nothing""",
            (reference("reversal", r["provider_ref"]), r["booking_id"], r["reservation_id"], r["charge_ref"], r["payment_ref"],
             r["provider_ref"], r["credit_ref"], day, r["amount_ore"], r["fee_ore"], r["tax_ore"]))
        done["cancelled"] += 1
    return done
