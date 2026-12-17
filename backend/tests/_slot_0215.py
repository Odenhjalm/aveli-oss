"""Synthetic cases for session disputes (slot 0215). Every fixture is rolled back."""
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

    def dispute(p, ref=None, amount=60000, charge=None):
        ref = ref or "dp_" + uuid4().hex[:12]
        conn.execute("insert into app.dpp_session_disputes(dispute_ref,booking_id,charge_ref,amount_ore,currency,opened_at,evidence_event) "
                     "values(%s,%s,%s,%s,'sek',now(),%s)", (ref, p["booking"], charge or p["charge"], amount, "evt_" + uuid4().hex[:12]))
        return ref

    def outcome(ref, kind, credited):
        conn.execute("insert into app.dpp_dispute_outcomes(dispute_ref,outcome,credited_ore,closed_at,evidence_event) "
                     "values(%s,%s,%s,now(),%s)", (ref, kind, credited, "evt_" + uuid4().hex[:12]))

    def plain_transfer(p, seller, b):
        conn.execute("insert into app.dpp_seller_transfers(booking_id,seller,binding_id,destination,amount_ore,currency,transfer_group,"
                     "source_transaction,release_ground,idempotency_key) values(%s,%s,%s,%s,%s,'sek',%s,%s,'timer',%s)",
                     (p["booking"], seller, b["id"], b["account"], p["share"], p["group"], p["charge"], "dpp-transfer-" + str(p["booking"])))

    def reversal(p, basis):
        conn.execute("insert into app.dpp_transfer_reversals(booking_id,transfer_ref,amount_ore,basis,idempotency_key) values(%s,%s,%s,%s,%s)",
                     (p["booking"], p["tr"], p["share"], basis, "dpp-reversal-" + str(p["booking"])))

    with conn.transaction(force_rollback=True):
        seller, buyer = subject(conn, "teacher"), subject(conn)
        b = binding(conn, seller)
        p = paid_booking(conn, seller, buyer)
        refused(lambda: dispute(p, charge="ch_other"), "dpp_session_dispute_basis_mismatch")
        refused(lambda: dispute(p, amount=60001), "dpp_session_dispute_basis_mismatch")
        refused(lambda: dispute(p, ref="xx_1"))
        d = dispute(p)
        refused(lambda: dispute(p))
        proof("one_dispute_per_booking_on_its_own_charge_for_at_most_its_price")
        refused(lambda: plain_transfer(p, seller, b), "dpp_seller_transfer_dispute")
        refused(lambda: conn.execute("insert into app.dpp_booking_money_events(booking_id,kind,actor,reason,command_id) values(%s,'objection_opened',%s,'other',%s)",
                                     (p["booking"], buyer, uuid4())), "dpp_booking_money_dispute_open")
        proof("an_open_dispute_blocks_the_transfer_and_a_new_objection")
        refused(lambda: outcome(d, "lost", 60001), "dpp_dispute_outcome_mismatch")
        refused(lambda: outcome(d, "won", 100))
        outcome(d, "won", 0)
        refused(lambda: outcome(d, "lost", 60000))
        plain_transfer(p, seller, b)
        proof("a_won_dispute_closes_once_and_releases_the_transfer")
        q = paid_booking(conn, seller, buyer)
        dq = dispute(q)
        outcome(dq, "lost", 60000)
        refused(lambda: plain_transfer(q, seller, b), "dpp_seller_transfer_dispute")
        proof("a_lost_dispute_never_lets_a_transfer_through")
        t = transferred(seller, buyer, b)
        refused(lambda: reversal(t, "dispute_lost"), "dpp_transfer_reversal_without_lost_dispute")
        dt = dispute(t)
        outcome(dt, "lost", 30000)
        refused(lambda: reversal(t, "dispute_lost"), "dpp_transfer_reversal_without_lost_dispute")
        t2 = transferred(seller, buyer, b)
        outcome(dispute(t2), "lost", 60000)
        reversal(t2, "dispute_lost")
        refused(lambda: reversal(t, "objection_upheld"), "dpp_transfer_reversal_without_refund")
        refused(lambda: conn.execute("delete from app.dpp_dispute_outcomes where dispute_ref=%s", (dt,)))
        proof("a_transfer_is_reversed_on_a_dispute_lost_on_the_whole_price_only")
        r = paid_booking(conn, seller, buyer)
        conn.execute("insert into app.dpp_booking_money_events(booking_id,kind,actor,reason,command_id) values(%s,'objection_opened',%s,'other',%s)",
                     (r["booking"], buyer, uuid4()))
        dr = dispute(r)
        conn.execute("insert into app.dpp_booking_money_events(booking_id,kind) values(%s,'objection_superseded')", (r["booking"],))
        outcome(dr, "won", 0)
        plain_transfer(r, seller, b)
        proof("a_case_superseded_by_a_dispute_that_is_won_no_longer_holds_the_transfer")
    return cases
