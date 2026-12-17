"""DPP-TVIST (slot 0215): the receipt path journals a dispute on the booking's own charge and its won or lost outcome."""
from uuid import uuid4

import pytest

from app.services import session_stripe_receipts as rc


class Rows:
    def __init__(self, row=None):
        self.row = row

    def fetchone(self):
        return self.row


class FakeDb:
    def __init__(self):
        self.disputes, self.outcomes = {}, {}

    def execute(self, sql, params=()):
        if "insert into app.dpp_session_disputes" in sql:
            ref, book, charge, amount, opened, event = params
            self.disputes.setdefault(ref, {"booking_id": book, "amount_ore": amount})
            return Rows()
        if "from app.dpp_session_disputes" in sql:
            return Rows(self.disputes.get(params[0]))
        if "insert into app.dpp_dispute_outcomes" in sql:
            ref, outcome, credited, closed, event = params
            self.outcomes.setdefault(ref, {"outcome": outcome, "credited_ore": credited})
            return Rows()
        if "from app.dpp_dispute_outcomes" in sql:
            return Rows(self.outcomes.get(params[0]))
        raise AssertionError(sql)


class FakeApi:
    def __init__(self, dispute):
        self.disputes = self
        self.dispute = dispute

    def retrieve(self, ref):
        return self.dispute


def dispute(**over):
    return {"id": "dp_ABC", "object": "dispute", "livemode": False, "charge": "ch_X", "currency": "sek", "amount": 60000,
            "created": 1796000000, "status": "needs_response", **over}


def run(kind, d, db=None, created=1796000500):
    db = db or FakeDb()
    out = rc._dispute(db, FakeApi(d), {"id": "evt_" + uuid4().hex[:10], "type": kind, "created": created},
                      {"id": d["id"]}, {"id": "ch_X"}, {"gross_ore": 60000}, "booking-1")
    return out, db


def test_an_opened_dispute_is_journaled_once_on_the_booking_charge():
    out, db = run("charge.dispute.created", dispute())
    assert out == "dispute_opened" and db.disputes["dp_ABC"] == {"booking_id": "booking-1", "amount_ore": 60000}
    assert run("charge.dispute.created", dispute(), db)[0] == "dispute_opened" and len(db.disputes) == 1


@pytest.mark.parametrize("bad", [{"charge": "ch_other"}, {"currency": "usd"}, {"amount": 60001}, {"livemode": True}, {"amount": 0}])
def test_a_dispute_that_is_not_the_booking_own_is_refused(bad):
    with pytest.raises(rc.Review):
        run("charge.dispute.created", dispute(**bad))


def test_lost_credits_the_disputed_amount_won_credits_nothing_and_other_closings_record_nothing():
    out, db = run("charge.dispute.closed", dispute(status="lost", amount=30000))
    assert out == "dispute_lost" and db.outcomes["dp_ABC"] == {"outcome": "lost", "credited_ore": 30000}
    out, db = run("charge.dispute.closed", dispute(id="dp_W", status="won"))
    assert out == "dispute_won" and db.outcomes["dp_W"] == {"outcome": "won", "credited_ore": 0}
    out, db = run("charge.dispute.closed", dispute(id="dp_O", status="warning_closed"))
    assert out == "dispute_closed_other" and db.outcomes == {}


def test_a_replayed_outcome_must_match_the_journaled_one():
    db = FakeDb()
    run("charge.dispute.closed", dispute(status="lost"), db)
    with pytest.raises(rc.Review):
        run("charge.dispute.closed", dispute(status="won"), db)
