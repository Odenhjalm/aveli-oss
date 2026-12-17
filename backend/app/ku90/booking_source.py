"""Read the verified DPP booking journal. Never fall back to an empty tax register."""

from contextlib import contextmanager
from datetime import date
from uuid import UUID

import psycopg
from fastapi import HTTPException
from psycopg import sql


def entries(db, actor, year, company, *, relation, mode):
    """The composition root owns relation and mode; neither is an HTTP parameter."""
    if not 2000 <= year <= 9998:
        raise ValueError("invalid income year")
    scope = sql.SQL("") if company else sql.SQL(" and seller=%s")
    query = sql.SQL("""
        select booking_id,seller,buyer,booked_on,event_kind,amount_ore,
               fee_ore,tax_ore,currency,evidence_ref
          from {} where mode=%s and booked_on>=%s and booked_on<%s {}
         order by booked_on,booking_id,evidence_ref
    """).format(relation, scope)
    args = (mode, date(year, 1, 1), date(year + 1, 1, 1))
    if not company:
        args += (actor,)
    seen = set()
    for (
        booking,
        seller,
        buyer,
        day,
        kind,
        amount,
        fee,
        tax,
        currency,
        ref,
    ) in db.execute(query, args):
        settled = kind in ("credited", "entitlement_and_fee_cancelled")
        if (
            ref in seen
            or currency != "SEK"
            or kind
            not in (
                "payment",
                "refund",
                "payout_verified",
                "credited",
                "entitlement_and_fee_cancelled",
            )
            or type(amount) is not int
            or amount < 0
            or (
                amount == 0
                and not (
                    mode == "test"
                    and kind == "entitlement_and_fee_cancelled"
                    and type(fee) is int
                    and fee > 0
                )
            )
            or buyer == seller
            or not all(isinstance(id_, UUID) for id_ in (booking, seller, buyer, ref))
            or (not company and str(seller) != str(actor))
            or (settled and not all(type(x) is int and x >= 0 for x in (fee, tax)))
            or (not settled and (fee is not None or tax is not None))
        ):
            raise ValueError("incomplete booking journal")
        seen.add(ref)
        yield (
            seller,
            dict(
                booking=str(booking),
                buyer=str(buyer),
                date=day.isoformat(),
                kind=kind,
                amount_ore=amount,
                fee=fee,
                tax=tax,
                source=str(ref),
            ),
        )


def test_access(source, actor):
    return source.execute(
        "select exists(select from app.dpp_accounting_test_access where actor=%s and valid_until>clock_timestamp())",
        (actor,),
    ).fetchone()[0]


def has_test_access(actor):
    with source_connection() as db:
        return test_access(db, actor)


def source_connection():
    from ..config import settings

    return psycopg.connect(
        settings.database_url.unicode_string(),
        connect_timeout=5,
        options="-c default_transaction_read_only=on -c statement_timeout=15000",
    )


@contextmanager
def booking_entries(actor, year, company, mode):
    try:
        with source_connection() as source:
            if mode == "test" and not test_access(source, actor):
                raise PermissionError("KU90 access denied")
            yield entries(
                source,
                actor,
                year,
                company,
                relation=sql.Identifier("app", "dpp_booking_accounting_events"),
                mode=mode,
            )
    except (
        psycopg.OperationalError,
        psycopg.errors.UndefinedTable,
        psycopg.errors.UndefinedColumn,
        psycopg.errors.InsufficientPrivilege,
    ) as exc:
        raise HTTPException(503, "Booking journal unavailable") from exc


def live_entries(actor, year, company):
    return booking_entries(actor, year, company, "live")


def test_entries(actor, year, company):
    return booking_entries(actor, year, company, "test")
