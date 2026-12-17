"""P05 synthetic session journal. No provider client, production DSN or HTTP route."""

import base64
import json
import sqlite3
from dataclasses import dataclass
from datetime import date
from uuid import UUID, uuid5
from app.ku90.accounting import index_settlement
from app.ku90.trades import index_evidence


@dataclass(frozen=True)
class Booking:
    id: UUID
    buyer: UUID
    seller: UUID
    subject: UUID
    gross: int
    checkout: str
    group: str


# Linked facts from separate owners: cash, entitlement, bank and cancellation.
PARENT = {
    "payment_verified": None,
    "credited": "payment_verified",
    "payout_verified": "credited",
    "refund_verified": "payment_verified",
    "entitlement_and_fee_cancelled": "credited",
}


class SyntheticLedger:
    def __init__(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
        pragma foreign_keys=on;
        create table booking (id text primary key,buyer text not null,seller text not null,
          subject text not null,gross integer not null,checkout text not null unique,
          grp text not null unique, currency text generated always as ('SEK') stored,
          seller_ore integer generated always as (gross*4/5) stored,
          platform_ore integer generated always as (gross-gross*4/5) stored);
        create table entry (source text primary key,booking text not null references booking,
          kind text not null,day text not null,amount integer not null,parent text references entry,
          charge text not null, fee integer, tax integer, unique(booking,kind));
        create view payment_ledger as
          select e.booking,e.source,e.kind,e.amount,e.charge,b.grp from entry e join booking b on e.booking=b.id where e.kind='payment_verified'
          union all select e.booking,e.source,'platform_share_retained',b.platform_ore,e.charge,b.grp from entry e join booking b on e.booking=b.id where e.kind='payment_verified'
          union all select e.booking,e.source,'seller_share_held',b.seller_ore,e.charge,b.grp from entry e join booking b on e.booking=b.id where e.kind='payment_verified';
        create unique index single_charge on entry(charge) where kind='payment_verified';
        """)
        for table in ("entry", "booking"):
            for verb in ("update", "delete"):
                self.db.execute(f"""create trigger no_{verb}_{table} before {verb} on {table}
                   begin select raise(abort,'immutable journal'); end""")

    def freeze(self, b):
        if (
            b.buyer == b.seller
            or type(b.gross) is not int
            or b.gross < 20000
            or b.gross % 100
            or not b.checkout
            or not b.group
        ):
            raise ValueError("invalid frozen price or parties")
        with self.db:
            self.db.execute(
                "insert into booking values (?,?,?,?,?,?,?)",
                (
                    str(b.id),
                    str(b.buyer),
                    str(b.seller),
                    str(b.subject),
                    b.gross,
                    b.checkout,
                    b.group,
                ),
            )

    def observe(
        self, booking, source, kind, day, amount, *, charge, parent, fee=None, tax=None
    ):
        if kind == "payment_verified":
            raise ValueError("use matched synthetic payment")
        self._append(
            booking,
            source,
            kind,
            day,
            amount,
            charge=charge,
            parent=parent,
            fee=fee,
            tax=tax,
        )

    def _append(
        self,
        booking,
        source,
        kind,
        day,
        amount,
        *,
        charge,
        parent=None,
        fee=None,
        tax=None,
    ):
        """Only receives already checked synthetic evidence. No real webhook ingress."""
        b = self.db.execute(
            "select * from booking where id=?", (str(booking),)
        ).fetchone()
        if not b or kind not in PARENT or not charge or type(amount) is not int:
            raise ValueError("invalid evidence")

        seller = b["gross"] * 4 // 5
        expected = (
            b["gross"] if kind in ("payment_verified", "refund_verified") else seller
        )
        if amount != expected:
            raise ValueError("amount disagrees with frozen terms")
        if kind in ("credited", "entitlement_and_fee_cancelled"):
            if (
                type(fee) is not int
                or fee != b["gross"] - seller
                or type(tax) is not int
                or tax != 0
            ):
                raise ValueError(
                    "expected documented commission and zero tax for this fixture"
                )
        elif fee is not None or tax is not None:
            raise ValueError("unexpected fiscal information")
        record = (
            str(UUID(str(source))),
            str(booking),
            kind,
            day.isoformat(),
            amount,
            str(parent) if parent else None,
            charge,
            fee,
            tax,
        )
        with self.db:
            previous = self.db.execute(
                "select * from entry where source=?", (record[0],)
            ).fetchone()
            if previous and tuple(previous) == record:
                return
            if previous:
                raise ValueError("conflicting replay")
            if PARENT[kind]:
                origin = self.db.execute(
                    "select * from entry where source=?", (record[5],)
                ).fetchone()
                if (
                    not origin
                    or (origin["booking"], origin["kind"], origin["charge"])
                    != (str(booking), PARENT[kind], charge)
                    or origin["day"] > record[3]
                ):
                    raise ValueError("unmatched original")
            elif parent:
                raise ValueError("unexpected parent")
            if (
                kind == "entitlement_and_fee_cancelled"
                and not self.db.execute(
                    "select 1 from entry where booking=? and kind='refund_verified' and day<=?",
                    (str(booking), record[3]),
                ).fetchone()
            ):
                raise ValueError("full refund not verified")
            if (
                kind == "credited"
                and self.db.execute(
                    "select 1 from entry where booking=? and kind='refund_verified'",
                    (str(booking),),
                ).fetchone()
            ):
                raise ValueError("refunded sale cannot earn a new entitlement")
            self.db.execute("insert into entry values (?,?,?,?,?,?,?,?,?)", record)

    def accept_payment(self, b, evidence):

        row = self.db.execute("select * from booking where id=?", (str(b),)).fetchone()
        if (
            not row
            or any(
                evidence.get(k) != v
                for k, v in {
                    "target": "DPP_personal_service",
                    "status": "succeeded",
                    "account": "platform",
                    "currency": "SEK",
                    "checkout": row["checkout"],
                    "transfer_group": row["grp"],
                    "amount": row["gross"],
                    "booking": str(b),
                }.items()
            )
            or evidence.get("livemode") is not False
        ):
            raise ValueError("unmatched synthetic settlement")
        self._append(
            b,
            evidence["source"],
            "payment_verified",
            evidence["day"],
            evidence["amount"],
            charge=evidence["charge"],
        )

    def copy_to_register(self, reg, *, finance, reporter):
        """One atomic import. Original, event, snapshots and both KU90 views travel together."""
        rows = self.db.execute("""select e.*,b.buyer,b.seller,b.subject,b.gross,b.checkout,b.grp,b.seller_ore,b.platform_ore,b.currency
          from entry e join booking b on b.id=e.booking order by e.rowid""").fetchall()
        with reg.db.transaction():
            for row in rows:
                e = dict(row)
                day = date.fromisoformat(e["day"])
                # Accounting cancellation corrects the credited quarter, not the refund quarter.
                effective = day
                if e["kind"] == "entitlement_and_fee_cancelled":
                    effective = date.fromisoformat(
                        self.db.execute(
                            "select day from entry where source=?", (e["parent"],)
                        ).fetchone()[0]
                    )
                year = effective.year
                for period in sorted({year, day.year}):
                    reg.lock_year(period)
                    reg.authorize(finance, period, "finance")
                    reg.authorize(reporter, period, "reporter")
                subject, booking, source = map(
                    UUID, (e["subject"], e["booking"], e["source"])
                )
                ref = uuid5(source, "p05:synthetic-original")
                raw = json.dumps(e, sort_keys=True).encode()
                old = reg.db.execute(
                    "select period,subject from ku90.record where id=%s", (ref,)
                ).fetchone()
                if old:
                    if (
                        old != (year, subject)
                        or reg.archived(reporter, year, ref) != raw
                    ):
                        raise ValueError("source identity collision")
                    index_settlement(reg, e, source, ref, max(day.year, year))
                    continue
                if reg.db.execute(
                    "select 1 from ku90.erasure where id=%s", (ref,)
                ).fetchone():
                    raise ValueError("source has been erased")
                fiscal = max(day.year, year)
                reg.store(
                    year,
                    subject,
                    "evidence",
                    {"data": base64.b64encode(raw).decode(), "parent": None},
                    ref=ref,
                    fiscal_end=fiscal,
                )
                reg.audit(reporter, year, ref, "archive")
                index_settlement(reg, e, source, ref, fiscal)
                if e["kind"] in ("payment_verified", "refund_verified"):
                    fact = dict(
                        event=str(source),
                        booking=str(booking),
                        buyer=e["buyer"],
                        seller=e["seller"],
                        date=day.isoformat(),
                        currency="SEK",
                        amount_ore=e["amount"],
                        kind="payment" if e["kind"] == "payment_verified" else "refund",
                    )
                    normalized = reg.document(
                        reporter, year, subject, "evidence", json.dumps(fact).encode()
                    )
                    index_evidence(
                        reg, finance, year, subject, normalized, fiscal_end=fiscal
                    )
                if e["kind"] in ("credited", "entitlement_and_fee_cancelled"):
                    fee = e["fee"]
                    if fee % 100 or e["amount"] % 100:
                        raise ValueError(
                            "quarter aggregation in öre required before export"
                        )
                    sign = 1 if e["kind"] == "credited" else -1
                    reg.finance(
                        finance,
                        year,
                        subject,
                        booking,
                        (effective.month - 1) // 3 + 1,
                        sign * (e["amount"] // 100),
                        sign,
                        sign * (fee // 100),
                        e["tax"],
                        ref,
                        fiscal_end=fiscal,
                        event=uuid5(source, "p05:ku90-ledger"),
                    )
