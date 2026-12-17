"""Real PostgreSQL cases for DPP-C4-PRO-REVIEW-AUTHORITY-AMENDMENT-v1 (slot 0200).

Every fixture is synthetic and rolled back. The owning verifier supplies a disposable
database replayed through the candidate, never a live target.
"""

from pathlib import Path
import sys
from uuid import uuid4

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parent / "dpp_b02"))
from core_tests import seed_core  # noqa: E402

ADMISSION = ("insert into app.pro_review_admissions(reviewer_id,subject_id,authority_event_id,projection_kind,"
             "review_basis,basis_credential_id) values(%s,%s,%s,%s,%s,%s)")


def _learner(conn):
    subject = uuid4()
    conn.execute("insert into app.auth_subjects(user_id,email,role,onboarding_state) values(%s,%s,'learner','completed')",
                 (subject, f"{subject}@example.test"))
    return subject


def _attempt(conn, subject, version):
    conn.execute(
        "insert into app.assessment_attempts(id,user_id,version_id,served_question_ids,question_count,started_at) "
        "values(%s,%s,%s,%s,20,clock_timestamp())", (uuid4(), subject, version, [uuid4() for _ in range(20)]))


def _refused(conn, statement, params, reason):
    try:
        with conn.transaction():
            conn.execute(statement, params)
    except psycopg.Error as exc:
        assert reason in str(exc), str(exc)
    else:
        raise AssertionError("expected refusal: " + reason)


def run(conn):
    cases = []

    def proof(name, value):
        assert value, name
        cases.append({"case": name, "status": "PASS"})

    def basis(reviewer, subject, authority=None):
        return conn.execute("select app.dpp_pro_review_basis(%s,%s,%s)", (reviewer, subject, authority)).fetchone()[0]

    def shared(reviewer, subject):
        return conn.execute("select app.dpp_pro_shared_family_credential(%s,%s)", (reviewer, subject)).fetchone()[0]

    with conn.transaction(force_rollback=True):
        f = seed_core(conn)        # teacher owns the family; learner holds its diploma; recipient has no relation
        other = seed_core(conn)    # a second family with its own teacher and diploma holder
        applicant = _learner(conn)
        _attempt(conn, applicant, f["version"])  # belongs to the family through a final attempt, no diploma

        proof("basis.course_teacher_for_own_student", basis(f["teacher"], applicant) == "course_teacher")
        proof("basis.diploma_holder_in_same_family", basis(f["learner"], applicant) == "credential_holder"
              and shared(f["learner"], applicant) == f["credential"])
        proof("basis.member_without_diploma_has_none", basis(f["recipient"], applicant) is None)
        proof("basis.other_family_teacher_and_holder_have_none",
              basis(other["teacher"], applicant) is None and basis(other["learner"], applicant) is None)
        proof("basis.nobody_reviews_themselves", basis(applicant, applicant) is None and basis(f["teacher"], f["teacher"]) is None)
        proof("basis.admin_without_grant_has_none", basis(f["admin"], applicant) is None
              and basis(f["admin"], applicant, uuid4()) is None)
        proof("basis.applicant_without_family_relation_has_no_reviewer",
              basis(f["teacher"], f["recipient"]) is None and basis(f["learner"], f["recipient"]) is None)

        lost = _learner(conn)  # a retained repair identity without its enrollment proves no chosen relation
        conn.execute("insert into app.enrollment_repair_identities(enrollment_id,user_id,course_id) values(%s,%s,%s)",
                     (uuid4(), lost, f["course"]))
        proof("basis.unreadable_relation_gives_no_basis_and_does_not_raise", basis(f["teacher"], lost) is None)

        conn.execute(ADMISSION, (f["teacher"], applicant, None, "application_summary", "course_teacher", None))
        conn.execute(ADMISSION, (f["learner"], applicant, None, "application_detail", "credential_holder", f["credential"]))
        proof("admission.automatic_bases_admitted_without_grant_or_admin_role", conn.execute(
            "select count(*) from app.pro_review_admissions where subject_id=%s and authority_event_id is null", (applicant,)
        ).fetchone()[0] == 2)
        _refused(conn, ADMISSION, (f["recipient"], applicant, None, "application_summary", "course_teacher", None),
                 "pc_read_authority_required")
        _refused(conn, ADMISSION, (f["teacher"], applicant, None, "application_summary", "credential_holder", f["credential"]),
                 "pc_read_authority_required")
        _refused(conn, ADMISSION, (f["learner"], applicant, None, "application_summary", "credential_holder", other["credential"]),
                 "pc_read_authority_required")
        _refused(conn, ADMISSION, (other["teacher"], applicant, None, "application_summary", "course_teacher", None),
                 "pc_read_authority_required")
        proof("admission.claimed_basis_must_be_the_basis_that_holds", True)
        _refused(conn, ADMISSION, (f["teacher"], applicant, None, "status_summary", "course_teacher", None),
                 "pro_review_admissions_automatic_scope_check")
        proof("admission.automatic_basis_cannot_read_account_status", True)
        _refused(conn, ADMISSION, (f["teacher"], applicant, None, "application_summary", "special_grant", None),
                 "pc_read_authority_required")
        _refused(conn, ADMISSION, (f["admin"], applicant, uuid4(), "application_summary", "special_grant", None),
                 "pc_read_authority_required")
        proof("admission.special_grant_still_needs_its_grant", True)

        conn.execute("update app.credentials set status='revoked', revoked_at=clock_timestamp(), "
                     "revocation_reason='synthetic', revocation_actor=%s where id=%s", (f["admin"], f["credential"]))
        proof("basis.revoked_diploma_gives_no_basis", basis(f["learner"], applicant) is None and shared(f["learner"], applicant) is None)
        _refused(conn, ADMISSION, (f["learner"], applicant, None, "application_summary", "credential_holder", f["credential"]),
                 "pc_read_authority_required")
        proof("admission.revoked_diploma_refused_at_once", True)
    return cases
