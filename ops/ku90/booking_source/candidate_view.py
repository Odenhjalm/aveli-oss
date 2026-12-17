"""Render SQL for review only. This module never connects to a database."""

from pathlib import Path

from psycopg import sql


def projection(ledger, adjustments):
    body = Path(__file__).with_name("events.sql").read_text()
    return sql.SQL(body).format(ledger=ledger, adjustments=adjustments)


if __name__ == "__main__":
    # Proposed names only, subject to the final P01/P02/P05 field matrix.
    view = sql.Identifier("app", "dpp_booking_accounting_events")
    body = projection(
        sql.Identifier("app", "booking_ledger"),
        sql.Identifier("app", "booking_adjustment"),
    )
    print(
        sql.SQL("""begin;
create view {} with (security_invoker=true) as {};
revoke all on {} from public, anon, authenticated, service_role;
commit;""")
        .format(view, body, view)
        .as_string()
    )
