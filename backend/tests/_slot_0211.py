"""Synthetic cases for the released time of a cancelled paid booking (slot 0211). Every fixture is rolled back."""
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

    with conn.transaction(force_rollback=True):
        seller, buyer, other = subject(conn, "teacher"), subject(conn), subject(conn)
        sid, rev, slot, rid, pid, booking = uuid4(), uuid4(), uuid4(), uuid4(), uuid4(), uuid4()
        start = conn.execute("select date_trunc('hour', now()) + interval '3 days'").fetchone()[0]
        conn.execute("set local session_replication_role=replica")
        conn.execute("insert into app.dpp_practice_sessions(id,provider_subject_id,origin) values(%s,%s,'teacher')", (sid, seller))
        conn.execute("insert into app.dpp_session_revisions(id,session_id,revision,mode,title,duration_minutes,commerce_authority_ref,price_ore) "
                     "values(%s,%s,1,'pro','Samtal',60,'x',60000)", (rev, sid))
        conn.execute("insert into app.dpp_practice_slots(id,session_revision_id,starts_at,ends_at,local_start,timezone_name,utc_offset_minutes) "
                     "values(%s,%s,%s,%s+interval '1 hour',%s at time zone 'Europe/Stockholm','Europe/Stockholm',60)", (slot, rev, start, start, start))
        conn.execute("insert into app.dpp_reservations(id,slot_id,provider_subject_id,recipient_subject_id,starts_at,ends_at,reserved_at,expires_at,state,terminal_at) "
                     "values(%s,%s,%s,%s,%s,%s+interval '1 hour',now()-interval '1 day',now()-interval '1 day'+interval '30 minutes','released',now())",
                     (rid, slot, seller, buyer, start, start))
        conn.execute("insert into app.dpp_price_snapshot(reservation_id,mode,slot_id,seller,buyer,family_id,start_at,end_at,frozen_at,expires_at,gross_ore,currency,terms_ref,seller_status_ref,rounding_ref) "
                     "values(%s,'test',%s,%s,%s,null,%s,%s+interval '1 hour',now()-interval '1 day',now()-interval '1 day'+interval '30 minutes',60000,'SEK','t','s','C5B-Q01')",
                     (rid, slot, seller, buyer, start, start))
        conn.execute("insert into app.dpp_session_payment(id,reservation_id,checkout_ref,intent_ref,transfer_group,idempotency_ref,mode) values(%s,%s,%s,%s,%s,%s,'test')",
                     (pid, rid, "cs_" + pid.hex, "pi_" + pid.hex, "dpp-session-" + str(rid), uuid4()))
        conn.execute("insert into app.dpp_verified_charge(payment_id,reservation_id,mode,evidence_ref,provider_event,charge_ref,gross_ore,currency,verified_at) "
                     "values(%s,%s,'test',%s,%s,%s,60000,'SEK',now()-interval '1 day')", (pid, rid, uuid4(), "evt_" + pid.hex, "ch_" + pid.hex))
        conn.execute("insert into app.dpp_paid_booking(id,reservation_id,slot_id) values(%s,%s,%s)", (booking, rid, slot))
        conn.execute("set local session_replication_role=origin")

        def reserve():
            conn.execute("insert into app.dpp_reservations(slot_id,provider_subject_id,recipient_subject_id,starts_at,ends_at,reserved_at,expires_at) "
                         "values(%s,%s,%s,%s,%s+interval '1 hour',clock_timestamp(),clock_timestamp()+interval '30 minutes')",
                         (slot, seller, other, start, start))

        refused(reserve, "dpp_reservation_time_already_booked")
        proof("a_paid_booking_without_a_refund_obligation_holds_its_hour")
        event = conn.execute("insert into app.dpp_booking_money_events(booking_id,kind,actor,command_id) values(%s,'buyer_cancelled',%s,%s) returning id",
                             (booking, buyer, uuid4())).fetchone()[0]
        conn.execute("insert into app.dpp_refund_requests(booking_id,basis,basis_event_id,amount_ore,idempotency_key) values(%s,'buyer_cancelled',%s,60000,%s)",
                     (booking, event, "dpp-refund-" + str(booking)))
        reserve()
        proof("a_full_refund_obligation_frees_the_hour_at_once")
        body = conn.execute("select pg_get_functiondef('app.dpp_guard_reservation()'::regprocedure)").fetchone()[0]
        assert "app.dpp_refund_requests q where q.booking_id=b.id" in body and "a.event_kind='refund'" in body
        proof("the_booked_refund_still_frees_it_too")
    return cases
