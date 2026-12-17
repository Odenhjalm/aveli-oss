"""Synthetic cases for compensation after a transfer, blocked cases and re-run signals (slot 0212). Every fixture is
rolled back."""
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

    def transfer(p, seller, b, created=True):
        conn.execute("insert into app.dpp_seller_transfers(booking_id,seller,binding_id,destination,amount_ore,currency,transfer_group,"
                     "source_transaction,release_ground,idempotency_key) values(%s,%s,%s,%s,%s,'sek',%s,%s,'timer',%s)",
                     (p["booking"], seller, b["id"], b["account"], p["share"], p["group"], p["charge"], "dpp-transfer-" + str(p["booking"])))
        if created:
            conn.execute("insert into app.dpp_transfer_attempts(booking_id,attempt_no,outcome,provider_ref) values(%s,1,'created',%s)",
                         (p["booking"], "tr_" + p["booking"].hex[:12]))
        return "tr_" + p["booking"].hex[:12]

    def event(p, kind, actor, reason=None, at=None):
        return conn.execute("insert into app.dpp_booking_money_events(booking_id,kind,actor,reason,command_id,recorded_at) "
                            "values(%s,%s,%s,%s,%s,coalesce(%s,clock_timestamp())) returning id",
                            (p["booking"], kind, actor, reason, uuid4() if actor else None, at)).fetchone()[0]

    def owe(p, basis, ev, amount=60000):
        conn.execute("insert into app.dpp_refund_requests(booking_id,basis,basis_event_id,amount_ore,idempotency_key) values(%s,%s,%s,%s,%s)",
                     (p["booking"], basis, ev, amount, "dpp-refund-" + str(p["booking"])))

    def reversal(p, ref, basis, amount=None):
        conn.execute("insert into app.dpp_transfer_reversals(booking_id,transfer_ref,amount_ore,basis,idempotency_key) values(%s,%s,%s,%s,%s)",
                     (p["booking"], ref, amount or p["share"], basis, "dpp-reversal-" + str(p["booking"])))

    with conn.transaction(force_rollback=True):
        seller, buyer, reviewer, owner = subject(conn, "teacher"), subject(conn), subject(conn, "teacher"), subject(conn, "admin")
        b = binding(conn, seller)

        # Cover objections raised after a verified transfer within the payment window.
        p = paid_booking(conn, seller, buyer)
        event(p, "buyer_confirmed", buyer)
        refused(lambda: event(p, "objection_opened", buyer, "other"), "dpp_booking_money_confirmation_is_final")
        transfer(p, seller, b, created=False)
        refused(lambda: event(p, "objection_opened", buyer, "other"), "dpp_booking_money_transfer_requested")
        conn.execute("insert into app.dpp_transfer_attempts(booking_id,attempt_no,outcome,provider_ref) values(%s,1,'created',%s)",
                     (p["booking"], "tr_" + p["booking"].hex[:12]))
        refused(lambda: event(p, "seller_not_held", seller), "dpp_booking_money_transfer_requested")
        refused(lambda: event(p, "objection_opened", buyer, "other", at="infinity"), "dpp_booking_money_objection_window_closed")
        event(p, "objection_opened", buyer, "cut_short")
        refused(lambda: event(p, "objection_opened", buyer, "other"))
        proof("after_a_verified_transfer_one_objection_case_opens_until_day_54_also_after_a_confirmation")
        refused(lambda: reversal(p, "tr_" + p["booking"].hex[:12], "objection_upheld"), "dpp_transfer_reversal_without_refund")
        up = event(p, "objection_upheld", reviewer)
        owe(p, "objection_upheld", up)
        refused(lambda: reversal(p, "tr_other", "objection_upheld"), "dpp_transfer_reversal_basis_mismatch")
        refused(lambda: reversal(p, "tr_" + p["booking"].hex[:12], "objection_upheld", p["share"] - 1), "dpp_transfer_reversal_basis_mismatch")
        refused(lambda: reversal(p, "tr_" + p["booking"].hex[:12], "buyer_withdrew"), "dpp_transfer_reversal_without_refund")
        reversal(p, "tr_" + p["booking"].hex[:12], "objection_upheld")
        proof("an_upheld_case_owes_the_whole_price_and_one_reversal_of_the_whole_transfer")
        refused(lambda: conn.execute("insert into app.dpp_reversal_attempts(booking_id,attempt_no,outcome) values(%s,2,'failed')", (p["booking"],)),
                "dpp_reversal_attempt_out_of_order")
        conn.execute("insert into app.dpp_reversal_attempts(booking_id,attempt_no,outcome) values(%s,1,'insufficient_funds')", (p["booking"],))
        refused(lambda: conn.execute("insert into app.dpp_reversal_attempts(booking_id,attempt_no,outcome,provider_ref) values(%s,2,'created','tr_x')", (p["booking"],)))
        conn.execute("insert into app.dpp_reversal_attempts(booking_id,attempt_no,outcome,provider_ref) values(%s,2,'created','trr_ABC')", (p["booking"],))
        refused(lambda: conn.execute("insert into app.dpp_reversal_attempts(booking_id,attempt_no,outcome) values(%s,3,'failed')", (p["booking"],)),
                "dpp_reversal_already_created")
        refused(lambda: conn.execute("delete from app.dpp_transfer_reversals where booking_id=%s", (p["booking"],)))
        proof("reversal_attempts_are_ordered_one_created_and_immutable")

        # Include requests to withdraw after a transfer.
        w = paid_booking(conn, seller, buyer)
        transfer(w, seller, b, created=False)
        ev = event(w, "buyer_withdrew", buyer)
        owe(w, "buyer_withdrew", ev)
        refused(lambda: reversal(w, "tr_" + w["booking"].hex[:12], "buyer_withdrew"), "dpp_transfer_reversal_basis_mismatch")
        proof("the_statutory_withdrawal_is_never_refused_by_a_transfer_and_reverses_only_a_verified_one")
        n = paid_booking(conn, seller, buyer)
        ref = transfer(n, seller, b)
        auto = paid_booking(conn, seller, buyer)
        transfer(auto, seller, b)
        event(auto, "objection_opened", buyer, "other")
        event(auto, "objection_escalated", None)
        aev = event(auto, "objection_auto_refund", None)
        owe(auto, "objection_auto_refund", aev)
        reversal(auto, "tr_" + auto["booking"].hex[:12], "objection_auto_refund")
        proof("the_day_21_refund_after_a_transfer_reverses_it_too")

        # Cover cases where release is blocked.
        k = paid_booking(conn, seller, buyer)
        case = conn.execute("insert into app.dpp_blocked_release_cases(booking_id,ground) values(%s,'blocked_release') returning id",
                            (k["booking"],)).fetchone()[0]
        refused(lambda: conn.execute("insert into app.dpp_blocked_release_cases(booking_id,ground) values(%s,'blocked_release')", (k["booking"],)),
                "dpp_blocked_case_already_open")
        refused(lambda: event(k, "blocked_case_decision", seller), "dpp_booking_money_party_cannot_decide")
        refused(lambda: conn.execute("insert into app.dpp_blocked_case_closures(case_id,kind,decision_event_id) values(%s,'decided',%s)",
                                     (case, up)), "dpp_blocked_case_decision_mismatch")
        dec = event(k, "blocked_case_decision", owner)
        conn.execute("insert into app.dpp_blocked_case_closures(case_id,kind,decision_event_id) values(%s,'decided',%s)", (case, dec))
        owe(k, "blocked_case_decision", dec)
        refused(lambda: conn.execute("insert into app.dpp_blocked_case_closures(case_id,kind) values(%s,'superseded')", (case,)))
        refused(lambda: conn.execute("insert into app.dpp_blocked_release_cases(booking_id,ground) values(%s,'blocked_release')", (k["booking"],)),
                "dpp_blocked_case_not_waiting")
        refused(lambda: transfer(k, seller, b), "dpp_seller_transfer_refund_owed")
        proof("one_open_blocked_case_decided_once_by_a_non_party_with_the_whole_price_back_and_no_transfer")
        s2 = paid_booking(conn, seller, buyer)
        c2 = conn.execute("insert into app.dpp_blocked_release_cases(booking_id,ground) values(%s,'blocked_release') returning id",
                          (s2["booking"],)).fetchone()[0]
        conn.execute("insert into app.dpp_blocked_case_closures(case_id,kind) values(%s,'superseded')", (c2,))
        refused(lambda: event(s2, "blocked_case_decision", owner), "dpp_blocked_case_not_open")
        conn.execute("insert into app.dpp_blocked_release_cases(booking_id,ground) values(%s,'blocked_release')", (s2["booking"],))
        refused(lambda: event(n, "blocked_case_decision", owner))
        proof("a_superseded_case_takes_no_decision_and_a_new_one_may_open_later")

        # Retry signals refer to an existing operation.
        refused(lambda: conn.execute("insert into app.dpp_money_rerun_signals(booking_id,operation,action_ref,actor,command_id) values(%s,'reversal','x',%s,%s)",
                                     (n["booking"], owner, uuid4())), "dpp_rerun_without_operation")
        refused(lambda: conn.execute("insert into app.dpp_money_rerun_signals(booking_id,operation,action_ref,actor,command_id) values(%s,'transfer',' ',%s,%s)",
                                     (n["booking"], owner, uuid4())))
        conn.execute("insert into app.dpp_money_rerun_signals(booking_id,operation,action_ref,actor,command_id) values(%s,'transfer','konto klart',%s,%s)",
                     (n["booking"], owner, uuid4()))
        proof("a_rerun_signal_names_the_booking_own_existing_operation")

        # Use the observed payout state for the seller's account.
        def observe(**over):
            cols = {"binding_id": b["id"], "seller": seller, "status": "paid", "payout_ref": "po_ABC", "amount_ore": 48000,
                    "arrived_on": "2026-11-30", **over}
            conn.execute(f"insert into app.dpp_seller_payout_observations({','.join(cols)}) values({','.join(['%s'] * len(cols))})",
                         tuple(cols.values()))
        observe()
        observe(status="none", payout_ref=None, amount_ore=None, arrived_on=None)
        refused(lambda: observe(seller=buyer))
        refused(lambda: observe(status="paid", payout_ref=None, amount_ore=None))
        refused(lambda: observe(status="unknown", payout_ref=None, amount_ore=None, arrived_on="2026-11-30"))
        refused(lambda: conn.execute("delete from app.dpp_seller_payout_observations where seller=%s", (seller,)))
        proof("a_payout_observation_is_the_seller_own_account_fact_and_immutable")
        assert ref.startswith("tr_")
    return cases
