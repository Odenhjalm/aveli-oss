"""Synthetic cases for the seller transfer request and its attempts (slot 0210). Every fixture is rolled back."""
from uuid import uuid4

import psycopg


def subject(conn, role="learner"):
    uid = uuid4()
    conn.execute("insert into app.auth_subjects(user_id,email,role,onboarding_state) values(%s,%s,%s,'completed')",
                 (uid, f"{uid}@example.test", role))
    return uid


def existing_rows(conn):
    rid, a, b = uuid4(), subject(conn, "teacher"), subject(conn)
    conn.execute("set local session_replication_role=replica")
    conn.execute("insert into app.dpp_reservations(id,slot_id,provider_subject_id,recipient_subject_id,starts_at,ends_at,reserved_at,expires_at) "
                 "values(%s,%s,%s,%s,now()+interval '2 days',now()+interval '2 days 1 hour',now(),now()+interval '30 minutes')",
                 (rid, uuid4(), a, b))
    conn.execute("set local session_replication_role=origin")
    return (rid,)


def snapshot_rows(conn, ids):
    return [conn.execute("select id,slot_id,provider_subject_id,recipient_subject_id,state from app.dpp_reservations where id=%s", (i,)).fetchone() for i in ids]


def paid_booking(conn, seller, buyer, *, ended="5 days", gross=60000):
    """A test-mode paid booking whose planned end lies ``ended`` in the past, planted under replica role."""
    rid, slot, pid, booking = uuid4(), uuid4(), uuid4(), uuid4()
    conn.execute("set local session_replication_role=replica")
    conn.execute("insert into app.dpp_reservations(id,slot_id,provider_subject_id,recipient_subject_id,starts_at,ends_at,reserved_at,expires_at) "
                 "values(%s,%s,%s,%s,now()-%s::interval-interval '1 hour',now()-%s::interval,now()-interval '9 days',now()-interval '9 days'+interval '30 minutes')",
                 (rid, slot, seller, buyer, ended, ended))
    conn.execute("insert into app.dpp_price_snapshot(reservation_id,mode,slot_id,seller,buyer,family_id,start_at,end_at,frozen_at,expires_at,gross_ore,currency,terms_ref,seller_status_ref,rounding_ref) "
                 "values(%s,'test',%s,%s,%s,%s,now()-%s::interval-interval '1 hour',now()-%s::interval,now()-interval '9 days',now()-interval '9 days'+interval '30 minutes',%s,'SEK','t','s','C5B-Q01')",
                 (rid, slot, seller, buyer, uuid4(), ended, ended, gross))
    conn.execute("insert into app.dpp_session_payment(id,reservation_id,checkout_ref,intent_ref,transfer_group,idempotency_ref,mode) values(%s,%s,%s,%s,%s,%s,'test')",
                 (pid, rid, "cs_" + pid.hex, "pi_" + pid.hex, "dpp-session-" + str(rid), uuid4()))
    conn.execute("insert into app.dpp_verified_charge(payment_id,reservation_id,mode,evidence_ref,provider_event,charge_ref,gross_ore,currency,verified_at) "
                 "values(%s,%s,'test',%s,%s,%s,%s,'SEK',now()-interval '9 days')", (pid, rid, uuid4(), "evt_" + pid.hex, "ch_" + pid.hex, gross))
    conn.execute("insert into app.dpp_paid_booking(id,reservation_id,slot_id) values(%s,%s,%s)", (booking, rid, slot))
    conn.execute("set local session_replication_role=origin")
    return {"booking": booking, "group": "dpp-session-" + str(rid), "charge": "ch_" + pid.hex, "share": gross // 5 * 4}


def binding(conn, user, *, mode="test", closed=False):
    """An account binding of the seller, planted under replica role (its creation chain is C5A's)."""
    bid = uuid4()
    conn.execute("set local session_replication_role=replica")
    conn.execute("insert into app.connect_account_bindings(id,user_id,provider_account_id,mode,configuration_version,origin,creation_id) "
                 "values(%s,%s,%s,%s,'v','teacher_request',%s)", (bid, user, "acct_" + bid.hex[:16], mode, uuid4()))
    if closed:
        conn.execute("update app.connect_account_bindings set closed_at=clock_timestamp(), close_reason='closure_decision' where id=%s", (bid,))
    conn.execute("set local session_replication_role=origin")
    return {"id": bid, "account": "acct_" + bid.hex[:16]}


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

    def transfer(p, seller, b, **over):
        cols = {"booking_id": p["booking"], "seller": seller, "binding_id": b["id"], "destination": b["account"],
                "amount_ore": p["share"], "currency": "sek", "transfer_group": p["group"], "source_transaction": p["charge"],
                "release_ground": "timer", "idempotency_key": "dpp-transfer-" + str(p["booking"]), **over}
        names = ",".join(cols)
        conn.execute(f"insert into app.dpp_seller_transfers({names}) values({','.join(['%s'] * len(cols))})", tuple(cols.values()))

    def event(p, kind, actor, reason=None):
        return conn.execute("insert into app.dpp_booking_money_events(booking_id,kind,actor,reason,command_id) values(%s,%s,%s,%s,%s) returning id",
                            (p["booking"], kind, actor, reason, uuid4())).fetchone()[0]

    def attempt(p, no, outcome, ref=None):
        conn.execute("insert into app.dpp_transfer_attempts(booking_id,attempt_no,outcome,provider_ref) values(%s,%s,%s,%s)",
                     (p["booking"], no, outcome, ref))

    with conn.transaction(force_rollback=True):
        seller, buyer, other = subject(conn, "teacher"), subject(conn), subject(conn, "teacher")
        b = binding(conn, seller)
        p = paid_booking(conn, seller, buyer)
        refused(lambda: transfer(p, seller, b, amount_ore=p["share"] + 100), "dpp_seller_transfer_basis_mismatch")
        refused(lambda: transfer(p, seller, b, transfer_group="dpp-session-other"), "dpp_seller_transfer_basis_mismatch")
        refused(lambda: transfer(p, seller, b, source_transaction="ch_other"), "dpp_seller_transfer_basis_mismatch")
        refused(lambda: transfer(p, seller, b, idempotency_key="other"), "dpp_seller_transfers_check")
        refused(lambda: transfer(p, seller, b, currency="usd"))
        proof("the_amount_is_the_frozen_share_with_the_booking_own_group_charge_and_key")
        ob = binding(conn, other)
        refused(lambda: transfer(p, seller, ob))
        refused(lambda: transfer(p, seller, b, destination=ob["account"]), "dpp_seller_transfer_binding_not_open")
        seller2 = subject(conn, "teacher")
        closed = binding(conn, seller2, closed=True)
        p2 = paid_booking(conn, seller2, buyer)
        refused(lambda: transfer(p2, seller2, closed), "dpp_seller_transfer_binding_not_open")
        proof("only_the_seller_own_open_binding_is_a_destination")
        recent = paid_booking(conn, seller, buyer, ended="71 hours")
        refused(lambda: transfer(recent, seller, b), "dpp_seller_transfer_release_not_due")
        refused(lambda: transfer(recent, seller, b, release_ground="confirmation"), "dpp_seller_transfer_release_not_due")
        event(recent, "buyer_confirmed", buyer)
        transfer(recent, seller, b, release_ground="confirmation")
        proof("the_release_is_due_by_72h_after_the_end_or_the_buyer_confirmation")
        objected = paid_booking(conn, seller, buyer)
        event(objected, "objection_opened", buyer, "other")
        refused(lambda: transfer(objected, seller, b), "dpp_seller_transfer_case_open")
        event(objected, "objection_rejected", other)
        transfer(objected, seller, b)
        cancelled = paid_booking(conn, seller, buyer)
        ev = event(cancelled, "seller_not_held", seller)
        conn.execute("insert into app.dpp_refund_requests(booking_id,basis,basis_event_id,amount_ore,idempotency_key) values(%s,'seller_not_held',%s,60000,%s)",
                     (cancelled["booking"], ev, "dpp-refund-" + str(cancelled["booking"])))
        refused(lambda: transfer(cancelled, seller, b), "dpp_seller_transfer_refund_owed")
        proof("an_open_case_or_an_owed_refund_blocks_and_a_rejected_case_releases")
        transfer(p, seller, b)
        refused(lambda: transfer(p, seller, b), "dpp_seller_transfers_pkey")
        refused(lambda: event(p, "seller_not_held", seller), "dpp_booking_money_transfer_requested")
        refused(lambda: event(p, "buyer_withdrew", buyer), "dpp_booking_money_transfer_requested")
        refused(lambda: conn.execute("insert into app.dpp_refund_requests(booking_id,basis,basis_event_id,amount_ore,idempotency_key) values(%s,'seller_not_held',%s,60000,%s)",
                                     (p["booking"], ev, "dpp-refund-" + str(p["booking"]))), "dpp_booking_money_transfer_requested")
        proof("one_transfer_per_booking_and_nothing_needing_a_reversal_after_it")
        refused(lambda: attempt(p, 2, "unknown"), "dpp_transfer_attempt_out_of_order")
        attempt(p, 1, "unknown")
        refused(lambda: attempt(p, 2, "created"))
        refused(lambda: attempt(p, 2, "created", "re_x"))
        attempt(p, 2, "created", "tr_ABC")
        refused(lambda: attempt(p, 3, "failed"), "dpp_transfer_already_created")
        refused(lambda: conn.execute("update app.dpp_transfer_attempts set outcome='failed' where booking_id=%s", (p["booking"],)))
        refused(lambda: conn.execute("delete from app.dpp_seller_transfers where booking_id=%s", (p["booking"],)))
        proof("attempts_are_ordered_one_created_and_immutable")
    return cases
