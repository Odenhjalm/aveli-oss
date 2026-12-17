"""DPP-KU90: the booking source reads any income year from the accounting events; only the XML file is per schema."""
from datetime import date
from uuid import uuid4

import pytest
from psycopg import sql

from app.ku90 import annual, booking_source


class FakeDb:
    def __init__(self, rows):
        self.rows, self.args = rows, None

    def execute(self, query, args):
        self.args = args
        return iter(self.rows)


def test_income_year_2027_is_read_as_2026_is():
    seller, buyer, booking = uuid4(), uuid4(), uuid4()
    rows = [(booking, seller, buyer, date(2027, 3, 1), "payment", 60000, None, None, "SEK", uuid4()),
            (booking, seller, buyer, date(2027, 3, 5), "credited", 48000, 12000, 0, "SEK", uuid4())]
    db = FakeDb(rows)
    out = list(booking_source.entries(db, seller, 2027, True, relation=sql.Identifier("app", "dpp_booking_accounting_events"), mode="test"))
    assert db.args == ("test", date(2027, 1, 1), date(2028, 1, 1))
    assert [e["kind"] for _, e in out] == ["payment", "credited"]
    assert out[1][1]["amount_ore"] == 48000 and out[1][1]["fee"] == 12000 and out[1][1]["tax"] == 0


def test_the_annual_xml_waits_for_the_2027_schema():
    with pytest.raises(ValueError, match="unsupported year"):
        annual.annual_xml(2027, {}, [object()], None)
