"""Synthetic cases for error recovery, partial disputes, the free hour and the early start (slot 0216). Every fixture
is rolled back."""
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

    def event(p, kind, actor, reason=None, at=None):
        return conn.execute("insert into app.dpp_booking_money_events(booking_id,kind,actor,reason,command_id,recorded_at) "
                            "values(%s,%s,%s,%s,%s,coalesce(%s,clock_timestamp())) returning id",
                            (p["booking"], kind, actor, reason, uuid4() if actor else None, at)).fetchone()[0]

    def owe(p, basis, ev):
        conn.execute("insert into app.dpp_refund_requests(booking_id,basis,basis_event_id,amount_ore,idempotency_key) values(%s,%s,%s,60000,%s)",
                     (p["booking"], basis, ev, "dpp-refund-" + str(p["booking"])))

    def transfer_amount(p, seller, b, amount):
        conn.execute("insert into app.dpp_seller_transfers(booking_id,seller,binding_id,destination,amount_ore,currency,transfer_group,"
                     "source_transaction,release_ground,idempotency_key) values(%s,%s,%s,%s,%s,'sek',%s,%s,'timer',%s)",
                     (p["booking"], seller, b["id"], b["account"], amount, p["group"], p["charge"], "dpp-transfer-" + str(p["booking"])))

    def reversal_amount(p, basis, amount):
        conn.execute("insert into app.dpp_transfer_reversals(booking_id,transfer_ref,amount_ore,basis,idempotency_key) values(%s,%s,%s,%s,%s)",
                     (p["booking"], p["tr"], amount, basis, "dpp-reversal-" + str(p["booking"])))

    with conn.transaction(force_rollback=True):
        seller, buyer, reviewer = subject(conn, "teacher"), subject(conn), subject(conn, "teacher")
        b = binding(conn, seller)

        # Error recovery.
        p = paid_booking(conn, seller, buyer)
        refused(lambda: event(p, "error_recovery", seller), "dpp_booking_money_party_cannot_decide")
        ev = event(p, "error_recovery", reviewer)
        refused(lambda: conn.execute("insert into app.dpp_error_recoveries(booking_id,event_id,reason) values(%s,%s,'bad')", (p["booking"], ev)))
        refused(lambda: conn.execute("insert into app.dpp_error_recoveries(booking_id,event_id,reason) values(%s,%s,'wrong_amount')",
                                     (p["booking"], uuid4())))
        conn.execute("insert into app.dpp_error_recoveries(booking_id,event_id,reason) values(%s,%s,'wrong_amount')", (p["booking"], ev))
        owe(p, "error_recovery", ev)
        t = transferred(seller, buyer, b)
        tev = event(t, "error_recovery", reviewer)
        owe(t, "error_recovery", tev)
        reversal(t, "error_recovery")
        proof("an_error_recovery_by_a_non_party_owes_the_price_and_reverses_a_transfer")

        # The early start (KV 5.3).
        e = paid_booking(conn, seller, buyer)
        refused(lambda: event(e, "early_start_requested", buyer, at="infinity"), "dpp_booking_money_early_start_too_late")
        refused(lambda: event(e, "early_start_requested", seller))
        event(e, "early_start_requested", buyer, at="-infinity")
        refused(lambda: event(e, "buyer_withdrew", buyer), "dpp_booking_money_withdrawal_ended_by_early_start")
        w = paid_booking(conn, seller, buyer)
        event(w, "buyer_withdrew", buyer)
        proof("an_early_start_requested_before_the_start_ends_the_withdrawal_after_the_session")

        # A dispute lost on part of the price.
        q = paid_booking(conn, seller, buyer)
        outcome(dispute(q, amount=30000), "lost", 30000)
        refused(lambda: transfer_amount(q, seller, b, q["share"]), "dpp_seller_transfer_basis_mismatch")
        transfer_amount(q, seller, b, q["share"] - 24000)
        r = paid_booking(conn, seller, buyer)
        outcome(dispute(r, amount=100), "lost", 100)
        refused(lambda: owe(r, "seller_cancelled", event(r, "seller_cancelled", seller)), "dpp_refund_after_lost_dispute")
        a = transferred(seller, buyer, b)
        outcome(dispute(a, amount=10001), "lost", 10001)
        refused(lambda: reversal_amount(a, "dispute_lost", 8001), "dpp_transfer_reversal_without_lost_dispute")
        reversal_amount(a, "dispute_lost", 8000)
        proof("a_partial_loss_reduces_the_transfer_or_reverses_floor_of_80_percent_and_closes_further_refunds")
        f = transferred(seller, buyer, b)
        outcome(dispute(f), "lost", 60000)
        refused(lambda: reversal_amount(f, "dispute_lost", f["share"] - 1), "dpp_transfer_reversal_without_lost_dispute")
        reversal_amount(f, "dispute_lost", f["share"])
        proof("a_whole_loss_reverses_the_whole_transfer")
    return cases
