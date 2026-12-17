"""Synthetic cases for the booking money journal and refund obligation (slot 0207). Every fixture is rolled back."""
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


def paid_booking(conn, seller, buyer, gross=60000):
    """A test-mode paid booking chain, planted under replica role so that only slot 0207's own guards are exercised."""
    rid, slot, pid, booking = uuid4(), uuid4(), uuid4(), uuid4()
    conn.execute("set local session_replication_role=replica")
    conn.execute("insert into app.dpp_reservations(id,slot_id,provider_subject_id,recipient_subject_id,starts_at,ends_at,reserved_at,expires_at) "
                 "values(%s,%s,%s,%s,now()+interval '2 days',now()+interval '2 days 1 hour',now(),now()+interval '30 minutes')",
                 (rid, slot, seller, buyer))
    conn.execute("insert into app.dpp_price_snapshot(reservation_id,mode,slot_id,seller,buyer,family_id,start_at,end_at,frozen_at,expires_at,gross_ore,currency,terms_ref,seller_status_ref,rounding_ref) "
                 "values(%s,'test',%s,%s,%s,%s,now()+interval '2 days',now()+interval '2 days 1 hour',now(),now()+interval '30 minutes',%s,'SEK','t','s','C5B-Q01')",
                 (rid, slot, seller, buyer, uuid4(), gross))
    conn.execute("insert into app.dpp_session_payment(id,reservation_id,checkout_ref,intent_ref,transfer_group,idempotency_ref,mode) values(%s,%s,%s,%s,%s,%s,'test')",
                 (pid, rid, "cs_" + pid.hex, "pi_" + pid.hex, "tg_" + pid.hex, uuid4()))
    conn.execute("insert into app.dpp_verified_charge(payment_id,reservation_id,mode,evidence_ref,provider_event,charge_ref,gross_ore,currency,verified_at) "
                 "values(%s,%s,'test',%s,%s,%s,%s,'SEK',now())", (pid, rid, uuid4(), "evt_" + pid.hex, "ch_" + pid.hex, gross))
    conn.execute("insert into app.dpp_paid_booking(id,reservation_id,slot_id) values(%s,%s,%s)", (booking, rid, slot))
    conn.execute("set local session_replication_role=origin")
    return booking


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

    def event(booking, kind, actor=None, reason=None):
        return conn.execute(
            "insert into app.dpp_booking_money_events(booking_id,kind,actor,reason,command_id) values(%s,%s,%s,%s,%s) returning id",
            (booking, kind, actor, reason, uuid4() if actor else None)).fetchone()[0]

    def owe(booking, basis, event_id, amount=60000, key=None):
        conn.execute("insert into app.dpp_refund_requests(booking_id,basis,basis_event_id,amount_ore,idempotency_key) values(%s,%s,%s,%s,%s)",
                     (booking, basis, event_id, amount, key or f"dpp-refund-{booking}"))

    with conn.transaction(force_rollback=True):
        seller, buyer, reviewer = subject(conn, "teacher"), subject(conn), subject(conn)
        b = paid_booking(conn, seller, buyer)
        refused(lambda: event(b, "buyer_confirmed", seller), "dpp_booking_money_not_the_buyer")
        refused(lambda: event(b, "seller_not_held", buyer), "dpp_booking_money_not_the_seller")
        refused(lambda: event(b, "buyer_confirmed"))
        proof("parties_act_only_on_their_own_side")
        refused(lambda: event(b, "objection_escalated"), "dpp_booking_money_no_open_case")
        refused(lambda: event(b, "objection_withdrawn", buyer), "dpp_booking_money_no_open_case")
        refused(lambda: event(b, "objection_opened", buyer))
        refused(lambda: event(b, "objection_opened", buyer, "unknown"))
        event(b, "objection_opened", buyer, "not_held")
        refused(lambda: event(b, "buyer_confirmed", buyer), "dpp_booking_money_case_open")
        refused(lambda: event(b, "objection_upheld", seller), "dpp_booking_money_party_cannot_decide")
        refused(lambda: event(b, "objection_rejected", buyer), "dpp_booking_money_party_cannot_decide")
        proof("a_case_needs_a_reason_and_parties_cannot_decide_it")
        event(b, "objection_escalated")
        event(b, "objection_rejected", reviewer)
        refused(lambda: event(b, "objection_withdrawn", buyer), "dpp_booking_money_no_open_case")
        refused(lambda: event(b, "objection_opened", buyer, "other"))
        proof("one_case_per_booking_and_a_closed_case_stays_closed")
        b2 = paid_booking(conn, seller, buyer)
        event(b2, "buyer_confirmed", buyer)
        refused(lambda: event(b2, "objection_opened", buyer, "other"), "dpp_booking_money_confirmation_is_final")
        refused(lambda: event(b2, "buyer_confirmed", buyer))
        proof("confirmation_is_final_and_once")
        b3 = paid_booking(conn, seller, buyer)
        cancelled = event(b3, "buyer_cancelled", buyer)
        refused(lambda: owe(b3, "buyer_cancelled", cancelled, amount=59900), "dpp_refund_request_basis_mismatch")
        refused(lambda: owe(b3, "seller_cancelled", cancelled), "dpp_refund_request_basis_mismatch")
        refused(lambda: owe(b3, "buyer_cancelled", cancelled, key="other-key"))
        owe(b3, "buyer_cancelled", cancelled)
        proof("refund_obligation_is_the_full_frozen_price_on_its_own_basis")
        refused(lambda: event(b3, "seller_cancelled", seller), "dpp_booking_money_refund_already_owed")
        refused(lambda: owe(b3, "buyer_cancelled", cancelled))
        proof("one_obligation_per_booking_and_no_event_after_it")
        conn.execute("insert into app.dpp_refund_attempts(booking_id,attempt_no,outcome) values(%s,1,'unknown')", (b3,))
        refused(lambda: conn.execute("insert into app.dpp_refund_attempts(booking_id,attempt_no,outcome) values(%s,2,'created')", (b3,)))
        refused(lambda: conn.execute("insert into app.dpp_refund_attempts(booking_id,attempt_no,outcome,provider_ref) values(%s,2,'failed','re_1')", (b3,)))
        refused(lambda: conn.execute("insert into app.dpp_refund_attempts(booking_id,attempt_no,outcome) values(%s,1,'failed')", (b3,)))
        conn.execute("insert into app.dpp_refund_attempts(booking_id,attempt_no,outcome,provider_ref) values(%s,2,'created','re_1A')", (b3,))
        proof("attempts_are_numbered_and_only_a_created_refund_carries_a_ref")
        for table in ("dpp_booking_money_events", "dpp_refund_requests", "dpp_refund_attempts"):
            refused(lambda t=table: conn.execute(f"update app.{t} set booking_id=booking_id"), "dpp_pc_immutable_evidence")
            refused(lambda t=table: conn.execute(f"delete from app.{t}"), "dpp_pc_immutable_evidence")
        proof("journal_obligation_and_attempts_are_immutable")
        b4 = paid_booking(conn, seller, buyer)
        conn.execute("insert into app.dpp_objection_notes(booking_id,body) values(%s,'kort anteckning')", (b4,))
        refused(lambda: conn.execute("update app.dpp_objection_notes set body='x' where booking_id=%s", (b4,)), "dpp_objection_note_immutable")
        refused(lambda: conn.execute("insert into app.dpp_objection_notes(booking_id,body) values(%s,%s)", (paid_booking(conn, seller, buyer), "x" * 501)))
        conn.execute("delete from app.dpp_objection_notes where booking_id=%s", (b4,))
        proof("a_note_is_bounded_and_can_only_be_erased")
        for table in ("dpp_booking_money_events", "dpp_objection_notes", "dpp_refund_requests", "dpp_refund_attempts"):
            acl = conn.execute("select relrowsecurity, coalesce(relacl::text,'') from pg_class where oid=%s::regclass", (f"app.{table}",)).fetchone()
            assert acl[0] is True and "authenticated" not in acl[1] and "anon" not in acl[1] and "service_role" not in acl[1], (table, acl)
        proof("row_security_on_and_no_client_role_grants")
    return cases
