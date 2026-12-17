"""Read models for documented SEK booking events. Does not book or move money."""

import base64
import json
from datetime import date
from uuid import UUID, uuid5


async def current_connect_account(conn, actor):
    cursor = await conn.execute(
        """select 1 from app.connect_account_bindings where user_id=%s
           and mode='live' and origin='ja_fact' and closed_at is null limit 1""",
        (actor,),
    )
    return await cursor.fetchone() is not None


def index_evidence(reg, actor, year, seller_subject, source, *, fiscal_end):
    """Custodian import of a normalized, archived event; no public write route."""
    with reg.db.transaction():
        reg.lock_year(year)
        reg.authorize(actor, year, "finance")
        row = reg.db.execute(
            """select body from ku90.record where id=%s and period=%s
               and subject=%s and kind='evidence' for share""",
            (source, year, seller_subject),
        ).fetchone()
        if not row or fiscal_end < year:
            raise ValueError("missing trade evidence")
        archived = json.loads(
            reg.decrypt(row[0], f"{year}/{seller_subject}/evidence/{source}")
        )
        fact = json.loads(base64.b64decode(archived["data"]))
        if not isinstance(fact, dict) or set(fact) != {
            "event",
            "booking",
            "buyer",
            "seller",
            "date",
            "kind",
            "amount_ore",
            "currency",
        }:
            raise ValueError("incomplete trade evidence")
        event, booking, buyer, seller = (
            UUID(fact[k]) for k in ("event", "booking", "buyer", "seller")
        )
        when = date.fromisoformat(fact["date"])
        if (
            buyer == seller
            or when.year != year
            or fact["kind"] not in ("payment", "refund")
            or fact["currency"] != "SEK"
            or type(fact["amount_ore"]) is not int
            or fact["amount_ore"] <= 0
        ):
            raise ValueError("invalid trade evidence")
        summary = dict(
            booking=str(booking),
            date=when.isoformat(),
            kind=fact["kind"],
            amount_ore=fact["amount_ore"],
            currency="SEK",
        )
        for kind, owner, value in (
            ("trade_sale", seller, dict(summary, buyer=str(buyer), source=str(source))),
            ("trade_purchase", buyer, summary),
        ):
            # Unique across years and owners. Duplicate import rolls back both writes.
            reg.store(
                year, owner, kind, value, ref=uuid5(event, kind), fiscal_end=fiscal_end
            )
        reg.db.execute(
            "update ku90.record set delete_on=greatest(delete_on,%s) where id=%s",
            (date(fiscal_end + 8, 1, 1), source),
        )
        reg.audit(actor, year, source, "trade_index")


def read_page(reg, actor, year, *, finance, after, limit):
    # For the self route actor has already passed the current Connect binding check.
    with reg.db.transaction():
        if finance:
            reg.authorize(actor, year, "finance")
        where, params = (
            ("kind='trade_sale'", ())
            if finance
            else ("subject=%s and kind in ('trade_sale','trade_purchase')", (actor,))
        )
        rows = reg.db.execute(
            f"""select seq,id,subject,kind,body from ku90.record
                where period=%s and {where} and seq>%s order by seq limit %s""",
            (year, *params, after, limit + 1),
        ).fetchall()
        items = []
        for _, ref, owner, kind, body in rows[:limit]:
            value = json.loads(reg.decrypt(body, f"{year}/{owner}/{kind}/{ref}"))
            item = {
                k: value[k]
                for k in ("booking", "date", "kind", "amount_ore", "currency")
            }
            if finance:
                item.update(
                    seller=str(owner), buyer=value["buyer"], source=value["source"]
                )
            else:
                item["side"] = "sale" if kind == "trade_sale" else "purchase"
            items.append(item)
        reg.audit(
            actor,
            year,
            UUID(int=0),
            "trade_finance_read" if finance else "trade_self_read",
        )
        return {
            "items": items,
            "next": rows[limit - 1][0] if len(rows) > limit else None,
        }
