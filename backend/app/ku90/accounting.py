"""Yearly bookkeeping extracts from indexed DPP sales and their verified events."""

import csv
import io
import json
from contextlib import nullcontext
from datetime import date
from uuid import UUID, uuid5

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response

ZERO = UUID(int=0)
EVENT_NAMES = {
    "payment": "Betalning",
    "refund": "Återbetalning",
    "credited": "Tillgodoräknad ersättning",
    "payout_verified": "Utbetalning",
    "entitlement_and_fee_cancelled": "Återgång av ersättning och avgift",
}


def index_settlement(reg, entry, source, original, fiscal_end):
    # Payment/refund already have one trade_sale per seller in the trade index.
    if entry["kind"] not in (
        "credited",
        "payout_verified",
        "entitlement_and_fee_cancelled",
    ):
        return
    year = date.fromisoformat(entry["day"]).year
    owner = UUID(entry["seller"])
    ref = uuid5(source, "accounting_settlement")
    if reg.db.execute(
        "select 1 from ku90.record where id=%s union all select 1 from ku90.erasure where id=%s",
        (ref, ref),
    ).fetchone():
        return
    reg.store(
        year,
        owner,
        "accounting_settlement",
        dict(
            booking=entry["booking"],
            date=entry["day"],
            kind=entry["kind"],
            amount_ore=entry["amount"],
            currency=entry["currency"],
            buyer=entry["buyer"],
            source=str(original),
            fee=entry["fee"],
            tax=entry["tax"],
        ),
        ref=ref,
        fiscal_end=fiscal_end,
    )


def finance_mandate(reg, actor, year):
    return bool(
        reg.db.execute(
            "select 1 from ku90.current_mandate where actor=%s and subject=%s and period=%s and duty='finance'",
            (actor, actor, year),
        ).fetchone()
    )


def kronor(ore):
    if ore is None:
        return ""
    return f"{'-' if ore < 0 else ''}{abs(ore)//100},{abs(ore)%100:02d}"


def _register_rows(reg, actor, year, company):
    where = "" if company else " and subject=%s"
    rows = reg.db.execute(
        "select id,subject,kind,body from ku90.record where period=%s and kind in ('trade_sale','accounting_settlement')"
        + where
        + " order by seq",
        (year,) if company else (year, actor),
    )
    for ref, seller, kind, body in rows:
        yield seller, json.loads(reg.decrypt(body, f"{year}/{seller}/{kind}/{ref}"))


def export_csv(reg, actor, year, company, *, source=None):
    buf = io.StringIO(newline="")
    writer = csv.writer(buf, delimiter=";")
    header = [
        "Datum",
        "Bokning",
        "Händelse",
        "Betalning",
        "Säljarersättning",
        "Avgift",
        "Innehållen skatt",
        "Utbetalning",
        "Valuta",
        "Verifikationsreferens",
    ]
    writer.writerow(header + (["Säljare", "Köpare"] if company else []))
    with reg.db.transaction():
        if company:
            reg.authorize(actor, year, "finance")
        with (
            source(actor, year, company)
            if source
            else nullcontext(_register_rows(reg, actor, year, company))
        ) as rows:
            for seller, row in rows:
                event = row["kind"]
                sign = -1 if event in ("refund", "entitlement_and_fee_cancelled") else 1
                amount = sign * row["amount_ore"]
                settled = event in ("credited", "entitlement_and_fee_cancelled")
                writer.writerow(
                    [
                        date.fromisoformat(row["date"]).isoformat(),
                        UUID(row["booking"]),
                        EVENT_NAMES[event],
                        kronor(amount if event in ("payment", "refund") else None),
                        kronor(amount if settled else None),
                        kronor(sign * row["fee"] if settled else None),
                        kronor(sign * row["tax"] if settled else None),
                        kronor(amount if event == "payout_verified" else None),
                        "SEK",
                        UUID(row["source"]),
                    ]
                    + ([seller, UUID(row["buyer"])] if company else [])
                )
        reg.audit(
            actor,
            year,
            ZERO,
            "accounting_company_export" if company else "accounting_own_export",
        )
    return buf.getvalue().encode("utf-8-sig")


def downloads(register, identity, *, source=None, test_source=None, test_access=None):
    router = APIRouter()

    @router.get("/{year}/accounting")
    def options(year: int, current=Depends(identity), reg=Depends(register)):
        result = {"company": finance_mandate(reg, current["id"], year)}
        if test_access and test_access(current["id"]):
            result["test_available"] = True
        return result

    @router.get("/{year}/accounting.csv")
    def download(
        year: int,
        company: bool = Query(False),
        synthetic: bool = Query(False),
        current=Depends(identity),
        reg=Depends(register),
    ):
        kind = "bolaget" if company else "min-forsaljning"
        if synthetic and test_source is None:
            raise PermissionError("KU90 access denied")
        if synthetic:
            kind = "prov-" + kind
        return Response(
            export_csv(
                reg,
                current["id"],
                year,
                company,
                source=test_source if synthetic else source,
            ),
            media_type="text/csv",
            headers={
                "Content-Disposition": f'attachment; filename="aveli-{kind}-{year}.csv"'
            },
        )

    return router
