"""Real PostgreSQL cases for DPP-C4-PRO-REVIEW-TERMS-VERSION-AMENDMENT-v1 (slot 0202).

Every fixture is synthetic and rolled back. The owning verifier supplies a disposable
database replayed through the candidate, never a live target.
"""

from datetime import datetime, timezone
from pathlib import Path
import sys
from uuid import uuid4

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parent / "dpp_b02"))
from core_tests import _peer_credential, seed_core  # noqa: E402

V1 = "9b219dbf55faef9726a0ca0f2cea042deb58b39abb8b5312fa20cdbc07925747"
V2 = "55bba90ff0b749565d8b44205f92e2aab2e98b5ac7f362d8a71d63f80726f6e2"
ADMISSION = ("insert into app.pro_review_admissions(reviewer_id,subject_id,authority_event_id,application_id,"
             "projection_kind,review_basis,basis_credential_id) values(%s,%s,%s,%s,%s,%s,%s)")
DECISION = ("insert into app.pro_review_decisions(user_id,application_id,reviewer_id,authority_event_id,outcome,"
            "expected_revision,command_id,conflict_clear,conflict_checked_at,review_basis,basis_credential_id) "
            "values(%s,%s,%s,%s,'approve',1,%s,true,clock_timestamp(),%s,%s)")


def _subject(conn, role="learner"):
    subject = uuid4()
    conn.execute("insert into app.auth_subjects(user_id,email,role,onboarding_state) values(%s,%s,%s,'completed')",
                 (subject, f"{subject}@example.test", role))
    return subject


def _command(conn, actor, operation):
    command = uuid4()
    conn.execute("insert into app.pro_commands(id,actor_id,operation,request_hmac,hmac_key_id,result_ref) "
                 "values(%s,%s,%s,%s,'synthetic-k1',%s)", (command, actor, operation, b"x" * 32, uuid4()))
    return command


def _terms(conn, digest):
    terms_id = "synthetic-terms-" + str(uuid4())
    conn.execute("insert into app.pro_terms_versions(id,document_sha256,p10a_receipt_ref,approved_at) "
                 "values(%s,%s,'synthetic-p10a-receipt',clock_timestamp())", (terms_id, digest))
    return terms_id


def _accept(conn, user, application, digest):
    conn.execute("insert into app.pro_terms_acceptances(application_id,user_id,terms_id,document_sha256,command_id) "
                 "values(%s,%s,%s,%s,%s)", (application, user, _terms(conn, digest), digest, _command(conn, user, "submit")))


def _submitted(conn, f, digest):
    """A learner with a passed final and a diploma in the family, a Yes and a submitted application."""
    user = _subject(conn)
    credential, _ = _peer_credential(conn, f, user)
    attempt = conn.execute("select assessment_attempt_id from app.credentials where id=%s", (credential,)).fetchone()[0]
    presentation, yes, application = uuid4(), uuid4(), uuid4()
    conn.execute("insert into app.pro_presentations(id,user_id,attempt_id,automatic,context,command_id) "
                 "values(%s,%s,%s,true,'result',%s)", (presentation, user, attempt, _command(conn, user, "presentation")))
    conn.execute("insert into app.pro_choice_events(id,user_id,choice,source,presentation_id,command_id) "
                 "values(%s,%s,true,'result',%s,%s)", (yes, user, presentation, _command(conn, user, "choice")))
    now = datetime.now(timezone.utc)
    conn.execute("insert into app.pro_applications(id,user_id,yes_event_id,state,opened_at,submitted_at) "
                 "values(%s,%s,%s,'submitted',%s,%s)", (application, user, yes, now, now))
    if digest is not None:
        _accept(conn, user, application, digest)
    return user, application


def _grant(conn, recipient, registrar, action="grant", previous=None):
    event = uuid4()
    conn.execute(
        "insert into app.pro_review_authority_events(id,recipient_id,action,previous_event_id,decision_owner,statement_id,"
        "decision_document_ref,decision_document_bytes,document_sha256,statement_sha256,source_commit,"
        "signed_expected_previous,registration_proof_ref,registered_by) "
        "values(%s,%s,%s,%s,'person:owner',%s,'synthetic-proof',%s,%s,%s,%s,%s,%s,%s)",
        (event, recipient, action, previous, uuid4(), b"synthetic-signed-document", "c" * 64, "d" * 64, "e" * 40,
         previous, uuid4(), registrar))
    return event


def _refused(conn, statement, params, reason):
    try:
        with conn.transaction():
            conn.execute(statement, params)
    except psycopg.Error as exc:
        assert reason in str(exc), str(exc)
    else:
        raise AssertionError("expected refusal: " + reason)


def existing_rows(conn):
    f = seed_core(conn)
    user, application = _submitted(conn, f, V2)
    conn.execute(ADMISSION, (f["teacher"], user, None, application, "application_detail", "course_teacher", None))
    conn.execute(DECISION, (user, application, f["teacher"], None, _command(conn, f["teacher"], "review"), "course_teacher", None))
    return application


def snapshot(conn, application):
    return conn.execute(
        "select (select jsonb_agg(to_jsonb(t) order by t.id) from app.pro_terms_acceptances t where t.application_id=%(a)s),"
        " (select jsonb_agg(to_jsonb(d) order by d.id) from app.pro_review_decisions d where d.application_id=%(a)s),"
        " (select jsonb_agg(to_jsonb(r) order by r.id) from app.pro_review_admissions r where r.application_id=%(a)s)",
        {"a": application}).fetchone()


def run(conn):
    cases = []

    def proof(name, value):
        assert value, name
        cases.append({"case": name, "status": "PASS"})

    def basis(reviewer, application, authority=None):
        return conn.execute("select app.dpp_pro_application_review_basis(%s,%s,%s)",
                            (reviewer, application, authority)).fetchone()[0]

    with conn.transaction(force_rollback=True):
        f = seed_core(conn)
        holder = _subject(conn)
        holder_credential, _ = _peer_credential(conn, f, holder)
        admin = _subject(conn, "admin")
        grant = _grant(conn, admin, f["admin"])
        v1_user, v1 = _submitted(conn, f, V1)
        v2_user, v2 = _submitted(conn, f, V2)
        unknown_user, unknown = _submitted(conn, f, V2)  # a later acceptance below carries an unknown hash
        missing_user, missing = _submitted(conn, f, None)

        proof("order.closed_table", conn.execute(
            "select app.dpp_pro_terms_review_order(%s), app.dpp_pro_terms_review_order(%s), app.dpp_pro_terms_review_order(%s)",
            (V1, V2, "e" * 64)).fetchone() == ("terms_v1_special_grant_only", "terms_v2_three_bases", None))

        # (A) Version 1: an admin with a live grant outside the course-teacher circle reads and decides.
        proof("A.v1_special_grant_reads_and_decides", basis(admin, v1, grant) == "special_grant")
        conn.execute(ADMISSION, (admin, v1_user, grant, v1, "application_detail", "special_grant", None))
        conn.execute(DECISION, (v1_user, v1, admin, grant, _command(conn, admin, "review"), "special_grant", None))
        # (B) Nobody reviews their own application.
        proof("B.v1_own_application_has_no_basis", basis(v1_user, v1) is None and basis(v1_user, v1, grant) is None)
        # (D) Version 1 has no automatic bases.
        proof("D.v1_course_teacher_and_holder_without_grant_have_none",
              basis(f["teacher"], v1) is None and basis(holder, v1) is None)
        _refused(conn, ADMISSION, (f["teacher"], v1_user, None, v1, "application_summary", "course_teacher", None),
                 "pc_read_authority_required")
        _refused(conn, ADMISSION, (holder, v1_user, None, v1, "application_summary", "credential_holder", holder_credential),
                 "pc_read_authority_required")
        _refused(conn, DECISION, (v1_user, v1, f["teacher"], None, _command(conn, f["teacher"], "review"), "course_teacher", None),
                 "pro_review_not_authorized")
        proof("D.v1_guards_refuse_automatic_bases", True)

        # (E) Version 2 keeps the three bases of slot 0200.
        proof("E.v2_course_teacher", basis(f["teacher"], v2) == "course_teacher")
        proof("E.v2_diploma_holder", basis(holder, v2) == "credential_holder")
        proof("E.v2_special_grant", basis(admin, v2, grant) == "special_grant")
        conn.execute(ADMISSION, (f["teacher"], v2_user, None, v2, "application_summary", "course_teacher", None))
        conn.execute(ADMISSION, (holder, v2_user, None, v2, "application_detail", "credential_holder", holder_credential))
        proof("E.v2_guards_admit_automatic_bases", True)
        # (F) Version 2: own application.
        proof("F.v2_own_application_has_no_basis", basis(v2_user, v2) is None)

        # (H) Missing acceptance and an unknown document hash give no basis anywhere.
        unknown_terms = _terms(conn, "e" * 64)
        conn.execute("insert into app.pro_terms_acceptances(application_id,user_id,terms_id,document_sha256,command_id) "
                     "values(%s,%s,%s,%s,%s)", (unknown, unknown_user, unknown_terms, "e" * 64, _command(conn, unknown_user, "submit")))
        proof("H.latest_acceptance_with_unknown_hash_gives_no_basis",
              all(basis(r, unknown, a) is None for r, a in ((f["teacher"], None), (holder, None), (admin, grant))))
        proof("H.missing_acceptance_gives_no_basis",
              all(basis(r, missing, a) is None for r, a in ((f["teacher"], None), (holder, None), (admin, grant))))
        for application, user in ((unknown, unknown_user), (missing, missing_user)):
            _refused(conn, ADMISSION, (admin, user, grant, application, "application_summary", "special_grant", None),
                     "pc_read_authority_required")
            _refused(conn, ADMISSION, (f["teacher"], user, None, application, "application_summary", "course_teacher", None),
                     "pc_read_authority_required")
            _refused(conn, DECISION, (user, application, admin, grant, _command(conn, admin, "review"), "special_grant", None),
                     "pro_review_not_authorized")
        proof("H.guards_refuse_unknown_and_missing_versions", True)
        _refused(conn, ADMISSION, (f["teacher"], v2_user, None, None, "application_summary", "course_teacher", None),
                 "pc_read_authority_required")
        _refused(conn, "insert into app.pro_review_decisions(user_id,application_id,reviewer_id,authority_event_id,outcome,"
                       "expected_revision,command_id,conflict_clear,conflict_checked_at,review_basis,basis_credential_id) "
                       "values(%s,null,%s,null,'approve',1,%s,true,clock_timestamp(),'course_teacher',null)",
                 (v2_user, f["teacher"], _command(conn, f["teacher"], "review")), "pro_review_not_authorized")
        proof("H.application_read_or_decision_without_application_refused", True)

        # (C) Version 1: a specially granted admin who is the applicant's course teacher is refused.
        # The family teacher is given the admin role, so the diploma relation puts them in the circle.
        teacher_admin = f["teacher"]
        conn.execute("update app.auth_subjects set role='admin' where user_id=%s", (teacher_admin,))
        teacher_grant = _grant(conn, teacher_admin, f["admin"])
        proof("C.v1_granted_course_teacher_has_no_basis", basis(teacher_admin, v1, teacher_grant) is None)
        _refused(conn, ADMISSION, (teacher_admin, v1_user, teacher_grant, v1, "application_summary", "special_grant", None),
                 "pc_read_authority_required")
        _refused(conn, DECISION, (v1_user, v1, teacher_admin, teacher_grant, _command(conn, teacher_admin, "review"),
                                  "special_grant", None), "pro_review_not_authorized")
        proof("C.v1_guards_refuse_granted_course_teacher", True)
        proof("C.v2_granted_course_teacher_keeps_special_grant", basis(teacher_admin, v2, teacher_grant) == "special_grant")

        # (G) A revoked grant and a revoked diploma end the basis at once.
        _grant(conn, admin, f["admin"], "revoke", grant)
        proof("G.revoked_grant_gives_no_basis", basis(admin, v1, grant) is None and basis(admin, v2, grant) is None)
        _refused(conn, DECISION, (v2_user, v2, admin, grant, _command(conn, admin, "review"), "special_grant", None),
                 "pro_review_not_authorized")
        conn.execute("update app.credentials set status='revoked', revoked_at=clock_timestamp(), "
                     "revocation_reason='synthetic', revocation_actor=%s where id=%s", (f["admin"], holder_credential))
        proof("G.revoked_diploma_gives_no_basis", basis(holder, v2) is None)
        _refused(conn, ADMISSION, (holder, v2_user, None, v2, "application_detail", "credential_holder", holder_credential),
                 "pc_read_authority_required")
        proof("G.guards_refuse_revoked_bases", True)

        # A re-submission on another version follows the latest acceptance.
        _accept(conn, v1_user, v1, V2)
        proof("order.latest_acceptance_decides", basis(f["teacher"], v1) == "course_teacher")
    return cases
