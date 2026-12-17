"""Synthetic cases for Pro sessions (slot 0209). Every fixture is rolled back."""
from datetime import datetime, timezone
from uuid import uuid4

import psycopg


def subject(conn, role="learner"):
    uid = uuid4()
    conn.execute("insert into app.auth_subjects(user_id,email,role,onboarding_state) values(%s,%s,%s,'completed')",
                 (uid, f"{uid}@example.test", role))
    return uid


def existing_rows(conn):
    sid, teacher = uuid4(), subject(conn, "teacher")
    conn.execute("set local session_replication_role=replica")
    conn.execute("insert into app.dpp_practice_sessions(id,provider_subject_id,origin) values(%s,%s,'teacher')", (sid, teacher))
    conn.execute("set local session_replication_role=origin")
    return (sid,)


def snapshot_rows(conn, ids):
    return [conn.execute("select id,provider_subject_id,family_id,round_id,pin_id,origin from app.dpp_practice_sessions where id=%s", (i,)).fetchone()
            for i in ids]


def family(conn, owner):
    fid = uuid4()
    conn.execute("set local session_replication_role=replica")
    conn.execute("insert into app.course_families(id,name,teacher_id) values(%s,%s,%s)", (fid, "Familj " + fid.hex[:6], owner))
    conn.execute("set local session_replication_role=origin")
    return fid


def credential(conn, user, fam, *, status="active"):
    cid = uuid4()
    conn.execute("set local session_replication_role=replica")
    conn.execute(
        "insert into app.credentials(id,user_id,course_family_id,title,examiner_signature_name,assessment_attempt_id,assessment_version_id,"
        "conduct_accepted_at,enrollment_source_provenance,credential_number,status,revoked_at,revocation_reason,revocation_actor) "
        "values(%s,%s,%s,'Diplom','Granskare',%s,%s,now(),'synthetic',%s,%s,%s,%s,%s)",
        (cid, user, fam, uuid4(), uuid4(), "AV-2026-%06d" % (uuid4().int % 1000000), status,
         None if status == "active" else datetime.now(timezone.utc), None if status == "active" else "synthetic", None if status == "active" else user))
    conn.execute("set local session_replication_role=origin")
    return cid


def right(conn, user, fam, cred, *, ended=False):
    rid = uuid4()
    conn.execute("set local session_replication_role=replica")
    conn.execute("insert into app.pro_family_rights(id,user_id,course_family_id,credential_id,status_event_id,saved_at,ended_at,end_reason) "
                 "values(%s,%s,%s,%s,%s,now()-interval '1 day',%s,%s)",
                 (rid, user, fam, cred, uuid4(), datetime.now(timezone.utc) if ended else None, "review_decision" if ended else None))
    conn.execute("set local session_replication_role=origin")
    return rid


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

    def pro_session(seller, fam, **extra):
        cols = {"provider_subject_id": seller, "origin": "pro", "family_id": fam, **extra}
        names = ",".join(cols)
        return conn.execute(f"insert into app.dpp_practice_sessions({names}) values({','.join(['%s'] * len(cols))}) returning id",
                            tuple(cols.values())).fetchone()[0]

    def revision(session, **extra):
        cols = {"session_id": session, "revision": 1, "mode": "pro", "title": "Samtal", "duration_minutes": 60,
                "commerce_authority_ref": "x", "price_ore": 60000, **extra}
        names = ",".join(cols)
        return conn.execute(f"insert into app.dpp_session_revisions({names}) values({','.join(['%s'] * len(cols))}) returning id",
                            tuple(cols.values())).fetchone()[0]

    with conn.transaction(force_rollback=True):
        teacher, member, other = subject(conn, "teacher"), subject(conn), subject(conn)
        fam, fam2 = family(conn, teacher), family(conn, teacher)
        right(conn, member, fam, credential(conn, member, fam))
        sid = pro_session(member, fam)
        proof("a_live_family_right_admits_a_pro_session")
        refused(lambda: pro_session(member, fam2), "dpp_pro_session_requires_live_family_right")
        refused(lambda: pro_session(other, fam), "dpp_pro_session_requires_live_family_right")
        proof("no_right_in_the_family_no_pro_session")
        ended_member = subject(conn)
        right(conn, ended_member, fam, credential(conn, ended_member, fam), ended=True)
        refused(lambda: pro_session(ended_member, fam), "dpp_pro_session_requires_live_family_right")
        revoked_member = subject(conn)
        right(conn, revoked_member, fam, credential(conn, revoked_member, fam, status="revoked"))
        refused(lambda: pro_session(revoked_member, fam), "dpp_pro_session_requires_live_family_right")
        proof("an_ended_right_or_revoked_diploma_admits_nothing")
        refused(lambda: pro_session(member, None), "dpp_pro_session_requires_live_family_right")
        refused(lambda: pro_session(member, fam, round_id=uuid4()), "dpp_practice_sessions_origin_chain")
        refused(lambda: pro_session(member, fam, origin="seller"), "dpp_practice_sessions_origin")
        proof("a_pro_session_has_a_family_and_no_round_or_pin")
        revision(sid)
        s2 = pro_session(member, fam)
        refused(lambda: revision(s2, price_ore=None), "dpp_teacher_session_revision_invalid")
        refused(lambda: revision(s2, mode="practice", practice_price_minor=0, commerce_authority_ref=None))
        proof("a_pro_revision_is_paid_with_its_own_price")
        tid = conn.execute("insert into app.dpp_practice_sessions(provider_subject_id,origin) values(%s,'teacher') returning id", (teacher,)).fetchone()[0]
        revision(tid)
        refused(lambda: conn.execute("insert into app.dpp_practice_sessions(provider_subject_id,origin) values(%s,'teacher')", (member,)),
                "dpp_teacher_session_requires_active_teacher")
        refused(lambda: conn.execute("insert into app.dpp_practice_sessions(provider_subject_id,origin,family_id) values(%s,'qualification',%s)", (member, fam)),
                "dpp_practice_sessions_origin_chain")
        proof("teacher_and_qualification_sessions_keep_their_rules")
        body = conn.execute("select pg_get_functiondef('app.dpp_check_snapshot()'::regprocedure)").fetchone()[0]
        assert "s.origin not in ('teacher','pro') or rev.price_ore=new.gross_ore" in body
        proof("a_live_pro_snapshot_must_equal_the_price")
    return cases
