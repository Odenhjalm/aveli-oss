"""Synthetic cases for the debt payment request and the stop of new paid bookings (slot 0214). Every fixture is rolled
back."""
import importlib.util
from pathlib import Path
from uuid import uuid4

import psycopg

_spec = importlib.util.spec_from_file_location("slot210_fixtures", Path(__file__).with_name("_slot_0210.py"))
_f = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_f)
subject, existing_rows, snapshot_rows, paid_booking, binding = (
    _f.subject, _f.existing_rows, _f.snapshot_rows, _f.paid_booking, _f.binding)


def run(conn):
    cases = []

    def proof(name):
        cases.append({"case": name, "status": "PASS"})

    def refused(call, message=None):
        try:
            with conn.transaction():
                call()
        except psycopg.Error as exc:
            if message:
                assert message in str(exc), (message, str(exc)[:200])
        else:
            raise AssertionError("expected refusal: " + str(message))

    def transferred(seller, buyer, b):
        p = paid_booking(conn, seller, buyer)
        conn.execute("insert into app.dpp_seller_transfers(booking_id,seller,binding_id,destination,amount_ore,currency,transfer_group,"
                     "source_transaction,release_ground,idempotency_key) values(%s,%s,%s,%s,%s,'sek',%s,%s,'timer',%s)",
                     (p["booking"], seller, b["id"], b["account"], p["share"], p["group"], p["charge"], "dpp-transfer-" + str(p["booking"])))
        p["tr"] = "tr_" + p["booking"].hex[:12]
        conn.execute("insert into app.dpp_transfer_attempts(booking_id,attempt_no,outcome,provider_ref) values(%s,1,'created',%s)",
                     (p["booking"], p["tr"]))
        return p

    def upheld(p, buyer, reviewer):
        conn.execute("insert into app.dpp_booking_money_events(booking_id,kind,actor,reason,command_id) values(%s,'objection_opened',%s,'other',%s)",
                     (p["booking"], buyer, uuid4()))
        ev = conn.execute("insert into app.dpp_booking_money_events(booking_id,kind,actor,command_id) values(%s,'objection_upheld',%s,%s) returning id",
                          (p["booking"], reviewer, uuid4())).fetchone()[0]
        conn.execute("insert into app.dpp_refund_requests(booking_id,basis,basis_event_id,amount_ore,idempotency_key) values(%s,'objection_upheld',%s,60000,%s)",
                     (p["booking"], ev, "dpp-refund-" + str(p["booking"])))
        conn.execute("insert into app.dpp_transfer_reversals(booking_id,transfer_ref,amount_ore,basis,idempotency_key) values(%s,%s,%s,'objection_upheld',%s)",
                     (p["booking"], p["tr"], p["share"], "dpp-reversal-" + str(p["booking"])))

    def attempt(p, no, outcome, ref=None):
        conn.execute("insert into app.dpp_reversal_attempts(booking_id,attempt_no,outcome,provider_ref) values(%s,%s,%s,%s)",
                     (p["booking"], no, outcome, ref))

    def write_off(p, actor, amount=None):
        conn.execute("insert into app.dpp_seller_debt_writeoffs(booking_id,amount_ore,actor,command_id,note) values(%s,%s,%s,%s,'obetalbar')",
                     (p["booking"], amount or p["share"], actor, uuid4()))

    def request(p, seller, *, ago="0 days", amount=None, due=None):
        conn.execute("insert into app.dpp_seller_debt_requests(booking_id,seller,amount_ore,requested_at,due_at) "
                     "values(%s,%s,%s,now()-%s::interval,coalesce(%s,now()-%s::interval+interval '30 days'))",
                     (p["booking"], seller, amount or p["share"], ago, due, ago))

    def snapshot(seller, buyer):
        rid, slot = uuid4(), uuid4()
        conn.execute("set local session_replication_role=replica")
        conn.execute("insert into app.dpp_reservations(id,slot_id,provider_subject_id,recipient_subject_id,starts_at,ends_at,reserved_at,expires_at) "
                     "values(%s,%s,%s,%s,now()+interval '2 days',now()+interval '2 days 1 hour',now(),now()+interval '30 minutes')",
                     (rid, slot, seller, buyer))
        conn.execute("set local session_replication_role=origin")
        conn.execute("insert into app.dpp_price_snapshot(reservation_id,mode,slot_id,seller,buyer,family_id,start_at,end_at,frozen_at,expires_at,gross_ore,currency,terms_ref,seller_status_ref,rounding_ref) "
                     "values(%s,'test',%s,%s,%s,null,now()+interval '2 days',now()+interval '2 days 1 hour',now(),now()+interval '30 minutes',60000,'SEK','t','s','C5B-Q01')",
                     (rid, slot, seller, buyer))

    with conn.transaction(force_rollback=True):
        seller, buyer, reviewer, owner = subject(conn, "teacher"), subject(conn), subject(conn, "teacher"), subject(conn, "admin")
        b = binding(conn, seller)
        p = transferred(seller, buyer, b)
        upheld(p, buyer, reviewer)
        refused(lambda: request(p, seller), "dpp_debt_request_no_open_debt")
        attempt(p, 1, "insufficient_funds")
        refused(lambda: request(p, buyer), "dpp_debt_request_basis_mismatch")
        refused(lambda: request(p, seller, amount=p["share"] - 1), "dpp_debt_request_basis_mismatch")
        refused(lambda: request(p, seller, due="infinity"))
        request(p, seller, ago="31 days")
        refused(lambda: request(p, seller))
        refused(lambda: conn.execute("update app.dpp_seller_debt_requests set due_at=due_at+interval '1 day' where booking_id=%s", (p["booking"],)))
        proof("one_request_per_open_debt_with_its_own_seller_amount_and_30_days")
        refused(lambda: snapshot(seller, buyer), "dpp_seller_debt_overdue")
        snapshot(reviewer, buyer)
        proof("an_overdue_open_debt_stops_new_paid_bookings_of_that_seller_only")
        seller2 = subject(conn, "teacher")
        b2 = binding(conn, seller2)
        q = transferred(seller2, buyer, b2)
        upheld(q, buyer, reviewer)
        attempt(q, 1, "insufficient_funds")
        request(q, seller2)
        snapshot(seller2, buyer)
        proof("a_debt_within_its_30_days_stops_nothing")
        write_off(p, owner)
        snapshot(seller, buyer)
        attempt(q, 2, "created", "trr_PAID")
        proof("a_written_off_or_recovered_debt_lifts_the_stop")
    return cases
