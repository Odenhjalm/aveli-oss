"""Synthetic substrate and money cases for teacher-sold sessions (slot 0205). Every fixture is rolled back."""
from uuid import uuid4
import psycopg


def subject(conn, role="teacher"):
    uid = uuid4()
    conn.execute("insert into app.auth_subjects(user_id,email,role,onboarding_state) values(%s,%s,%s,'completed')",
                 (uid, f"{uid}@example.test", role))
    return uid


def session(conn, teacher, origin="teacher", family=None):
    sid = uuid4()
    conn.execute("insert into app.dpp_practice_sessions(id,provider_subject_id,family_id,round_id,pin_id,origin) values(%s,%s,%s,%s,%s,%s)",
                 (sid, teacher, family, None, None, origin))
    return sid


def revision(conn, sid, *, mode="pro", price=60000, minutes=60, method=None, authority="TS01"):
    rid = uuid4()
    conn.execute("insert into app.dpp_session_revisions(id,session_id,revision,mode,title,method_version_id,duration_minutes,practice_price_minor,commerce_authority_ref,price_ore) "
                 "values(%s,%s,1,%s,'Samtal',%s,%s,%s,%s,%s)",
                 (rid, sid, mode, method, minutes, 0 if mode == "practice" else None, None if mode == "practice" else authority, price))
    return rid


def slot(conn, rid, hours=48, minutes=60):
    return conn.execute(
        "insert into app.dpp_practice_slots(session_revision_id,starts_at,ends_at,local_start,timezone_name,utc_offset_minutes) "
        "select %s,t,t+make_interval(mins=>%s),t at time zone 'Europe/Stockholm','Europe/Stockholm',"
        "(extract(epoch from ((t at time zone 'Europe/Stockholm')-(t at time zone 'UTC')))/60)::int "
        "from (select date_trunc('hour',now()+make_interval(hours=>%s)) t) x returning id,starts_at,ends_at",
        (rid, minutes, hours)).fetchone()


def reserve(conn, sl, teacher, buyer):
    now = conn.execute("select clock_timestamp()").fetchone()[0]
    rid = uuid4()
    conn.execute("insert into app.dpp_reservations(id,slot_id,provider_subject_id,recipient_subject_id,starts_at,ends_at,reserved_at,expires_at) "
                 "values(%s,%s,%s,%s,%s,%s,%s,%s::timestamptz+interval '30 minutes')", (rid, sl[0], teacher, buyer, sl[1], sl[2], now, now))
    return rid, now


def snapshot(conn, resv, now, sl, teacher, buyer, gross=60000, mode="live"):
    conn.execute("insert into app.dpp_price_snapshot(reservation_id,mode,slot_id,seller,buyer,family_id,start_at,end_at,frozen_at,expires_at,gross_ore,currency,terms_ref,seller_status_ref,rounding_ref) "
                 "values(%s,%s,%s,%s,%s,null,%s,%s,%s,%s::timestamptz+interval '30 minutes',%s,'SEK','terms-v1','seller-v1','C5B-Q01')",
                 (resv, mode, sl[0], teacher, buyer, sl[1], sl[2], now, now, gross))


def pay(conn, resv, gross=60000, mode="live"):
    pid = uuid4()
    conn.execute("insert into app.dpp_session_payment(id,reservation_id,checkout_ref,intent_ref,transfer_group,idempotency_ref,mode) values(%s,%s,%s,%s,%s,%s,%s)",
                 (pid, resv, "cs_" + uuid4().hex, "pi_" + uuid4().hex, "tg_" + uuid4().hex, uuid4(), mode))
    return pid


def charge(conn, pid, resv, gross=60000, mode="live"):
    ev, ch = uuid4(), "ch_" + uuid4().hex
    conn.execute("insert into app.dpp_verified_charge(payment_id,reservation_id,mode,evidence_ref,provider_event,charge_ref,gross_ore,currency,verified_at) "
                 "values(%s,%s,%s,%s,%s,%s,%s,'SEK',clock_timestamp())", (pid, resv, mode, ev, "evt_" + uuid4().hex, ch, gross))
    return ev, ch


def existing_rows(conn):
    sid, teacher = uuid4(), subject(conn)
    conn.execute("set local session_replication_role=replica")
    conn.execute("insert into app.dpp_practice_sessions(id,provider_subject_id,family_id,round_id,pin_id) values(%s,%s,%s,%s,%s)",
                 (sid, teacher, uuid4(), uuid4(), uuid4()))
    conn.execute("set local session_replication_role=origin")
    return (sid,)


def snapshot_rows(conn, ids):
    return [conn.execute("select id,provider_subject_id,family_id,round_id,pin_id from app.dpp_practice_sessions where id=%s", (i,)).fetchone() for i in ids]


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
        teacher, buyer, other = subject(conn), subject(conn, "learner"), subject(conn, "learner")
        sid = session(conn, teacher)
        proof("teacher_session_without_family_round_or_pin")
        refused(lambda: session(conn, buyer), "dpp_teacher_session_requires_active_teacher")
        proof("learner_cannot_open_teacher_session")
        refused(lambda: session(conn, teacher, family=uuid4()), "dpp_practice_sessions_origin_chain")
        refused(lambda: session(conn, teacher, origin="qualification"), "dpp_practice_sessions_origin_chain")
        proof("session_origin_shapes_are_closed")
        refused(lambda: revision(conn, sid, mode="practice", price=None))
        refused(lambda: revision(conn, sid, price=None), "dpp_teacher_session_revision_invalid")
        refused(lambda: revision(conn, sid, price=19900))
        refused(lambda: revision(conn, sid, price=60050))
        refused(lambda: revision(conn, sid, price=2000100))
        proof("teacher_revision_requires_pro_and_a_valid_price")
        rev = revision(conn, sid)
        sl = slot(conn, rev)
        proof("teacher_revision_and_slot")
        r1, t1 = reserve(conn, sl, teacher, buyer)
        refused(lambda: reserve(conn, sl, teacher, other))
        proof("second_active_reservation_for_same_time_refused")
        refused(lambda: snapshot(conn, r1, t1, sl, teacher, buyer, gross=50000), "reservation_snapshot_mismatch")
        proof("snapshot_must_equal_the_teachers_price")
        snapshot(conn, r1, t1, sl, teacher, buyer)
        proof("live_snapshot_without_family")
        pid = pay(conn, r1)
        ev, ch = charge(conn, pid, r1)
        proof("verified_charge_from_provider_original")
        refused(lambda: conn.execute("insert into app.dpp_paid_booking(id,reservation_id,slot_id) values(%s,%s,%s)", (uuid4(), uuid4(), sl[0])))
        proof("no_booking_without_a_verified_charge")
        booking = uuid4()
        conn.execute("insert into app.dpp_paid_booking(id,reservation_id,slot_id) values(%s,%s,%s)", (booking, r1, sl[0]))
        proof("paid_booking_from_verified_charge")
        legs = dict(conn.execute("select kind,amount_ore from app.dpp_booking_ledger where reservation_id=%s", (r1,)).fetchall())
        assert legs == {"payment_verified": 60000, "platform_share_retained": 12000, "seller_share_held": 48000}, legs
        assert conn.execute("select family_id from app.dpp_booking_ledger where reservation_id=%s limit 1", (r1,)).fetchone()[0] is None
        proof("ledger_legs_80_20_and_no_family")
        refused(lambda: conn.execute("insert into app.dpp_paid_booking(id,reservation_id,slot_id) values(%s,%s,%s)", (uuid4(), r1, sl[0])))
        refused(lambda: conn.execute("update app.dpp_paid_booking set slot_id=slot_id where id=%s", (booking,)), "immutable_session_money_fact")
        proof("booking_retry_and_mutation_refused")
        refused(lambda: charge(conn, pid, r1))
        proof("second_charge_for_the_same_reservation_refused")
        # the 30 minute reservation lapses in time; a paid booking still holds its time
        conn.execute("set constraints all immediate")
        refused(lambda: reserve(conn, slot(conn, rev, hours=48), teacher, other), "dpp_reservation_time_already_booked")
        refused(lambda: reserve(conn, slot(conn, revision(conn, session(conn, teacher), price=70000), hours=48), teacher, other), "dpp_reservation_time_already_booked")
        proof("paid_time_cannot_be_double_booked")
        day = conn.execute("select (clock_timestamp() at time zone 'Europe/Stockholm')::date").fetchone()[0]
        refund = uuid4()
        conn.execute("insert into app.dpp_booking_adjustment(evidence_ref,booking_id,reservation_id,mode,charge_ref,payment_evidence_ref,source_ref,event_kind,parent_ref,booked_on,amount_ore) "
                     "values(%s,%s,%s,'live',%s,%s,%s,'refund',%s,%s,60000)", (refund, booking, r1, ch, ev, "re_" + uuid4().hex, ev, day))
        proof("full_refund_recorded_against_the_charge")
        refused(lambda: conn.execute("insert into app.dpp_booking_adjustment(evidence_ref,booking_id,reservation_id,mode,charge_ref,payment_evidence_ref,source_ref,event_kind,parent_ref,booked_on,amount_ore) "
                                     "values(%s,%s,%s,'live',%s,%s,%s,'refund',%s,%s,60000)", (uuid4(), booking, r1, ch, ev, "re_" + uuid4().hex, ev, day)))
        proof("second_refund_refused")
        ledger = conn.execute("select event_kind,amount_ore from app.dpp_booking_accounting_events where booking_id=%s order by event_kind", (booking,)).fetchall()
        assert ledger == [("payment", 60000), ("refund", 60000)], ledger
        proof("accounting_events_show_payment_then_refund")
        rev_q = None
        refused(lambda: conn.execute("insert into app.dpp_session_revisions(session_id,revision,mode,title,method_version_id,duration_minutes,practice_price_minor,commerce_authority_ref,price_ore) "
                                     "select %s,1,'pro','x',null,60,null,'a',60000", (sid,)), None)
        proof("revision_numbers_are_unique_per_session")
    return cases
