"""Slot 0175, the credential substrate: one test per check constraint and per trigger.

Runs against a real replay of the lock through 0175 (DIPL-EXEC §4.2, CRED01, ADA).
Every test rolls its own work back. Deferred constraint triggers are forced immediate
inside the savepoint so that the "no issuance without an event" rule fires where the
test can see it.
"""

from __future__ import annotations

from uuid import uuid4

import psycopg
import pytest
from psycopg import errors

from tests.test_baseline_v2_cutover_narration import _replayed_database

HASH = "a" * 64
RELATIONS = [
    "credential_definitions",
    "credential_events",
    "credential_visibility",
    "credential_visibility_consents",
    "credentials",
]


@pytest.fixture(scope="module")
def substrate_conninfo():
    with _replayed_database(upto=175) as conninfo:
        yield conninfo


@pytest.fixture
def conn(substrate_conninfo):
    with psycopg.connect(substrate_conninfo) as connection:
        yield connection
        connection.rollback()


def _seed(conn) -> dict[str, str]:
    """A teacher, a learner, a family with a course and a lesson, a published family test and a passed attempt."""
    ids = {
        k: str(uuid4())
        for k in ("teacher", "learner", "family", "course", "lesson", "assessment", "version", "attempt")
    }
    for who in ("teacher", "learner"):
        conn.execute(
            (
                "insert into app.auth_subjects (user_id, email, onboarding_state, role) values (%s, %s,"
                " 'completed', 'teacher')"
            ),
            (ids[who], f"{ids[who]}@example.test"),
        )
    conn.execute(
        "insert into app.course_families (id, name, teacher_id) values (%s, 'Fam', %s)", (ids["family"], ids["teacher"])
    )
    conn.execute(
        (
            "insert into app.courses (id, teacher_id, title, slug, course_group_id, "
            "group_position) values (%s, %s, 'Kurs', %s, %s, 0)"
        ),
        (ids["course"], ids["teacher"], f"kurs-{ids['course'][:8]}", ids["family"]),
    )
    conn.execute(
        "insert into app.lessons (id, course_id, lesson_title, position) values (%s, %s, 'L1', 1)",
        (ids["lesson"], ids["course"]),
    )
    conn.execute(
        "insert into app.assessments (id, course_family_id, scope, title, served_question_count, author_user_id) "
        "values (%s, %s, 'family', 'Diplomprov', 20, %s)",
        (ids["assessment"], ids["family"], ids["teacher"]),
    )
    conn.execute(
        (
            "insert into app.assessment_versions (id, assessment_id, version, published_at, "
            "published_by, question_bank_hash, lesson_ids, operator_approved_by, "
            "operator_approved_at) values (%s, %s, 1, now(), %s, %s, %s, %s, now())"
        ),
        (ids["version"], ids["assessment"], ids["teacher"], HASH, [ids["lesson"]], ids["teacher"]),
    )
    conn.execute(
        (
            "insert into app.assessment_attempts (id, user_id, version_id, served_question_ids, "
            "question_count, submitted_at, correct_count, passed, conduct_accepted_at) values (%s, "
            "%s, %s, %s, 20, now(), 20, true, now())"
        ),
        (ids["attempt"], ids["learner"], ids["version"], [str(uuid4()) for _ in range(20)]),
    )
    return ids


def _attempt(conn, ids) -> str:
    aid = str(uuid4())
    conn.execute(
        (
            "insert into app.assessment_attempts (id, user_id, version_id, served_question_ids, "
            "question_count, submitted_at, correct_count, passed, conduct_accepted_at) values (%s, "
            "%s, %s, %s, 20, now(), 20, true, now())"
        ),
        (aid, ids["learner"], ids["version"], [str(uuid4()) for _ in range(20)]),
    )
    return aid


def _issue(conn, ids, *, number="AV-2026-000001", attempt=None, with_event=True) -> str:
    cid = str(uuid4())
    conn.execute(
        (
            "insert into app.credentials (id, user_id, course_family_id, title, "
            "examiner_signature_name, assessment_attempt_id, assessment_version_id, "
            "conduct_accepted_at, enrollment_source_provenance, credential_number) values (%s, %s, "
            "%s, 'Diplomerad Spirituell Coach', 'Alex L', %s, %s, now(), 'purchase', %s)"
        ),
        (cid, ids["learner"], ids["family"], attempt or ids["attempt"], ids["version"], number),
    )
    if with_event:
        conn.execute("insert into app.credential_events (credential_id, event) values (%s, 'issued')", (cid,))
    return cid


def _refused(conn, exc, sql, params=(), *, immediate=False):
    with pytest.raises(exc):
        with conn.transaction():
            if immediate:
                conn.execute("set constraints all immediate")
            conn.execute(sql, params)


# ------------------------------------------------------- credential_definitions


def test_definitions_check_constraints_and_readiness(conn):
    ids = _seed(conn)
    base = (
        "insert into app.credential_definitions (course_family_id, title, title_status, "
        "title_approved_by, title_approved_at, examiner_user_id, examiner_signature_name, "
        "family_assessment_id, quality_assurance_confirmed_by, quality_assurance_confirmed_at, "
        "active) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
    )
    t = ids["teacher"]
    _refused(
        conn,
        errors.CheckViolation,
        base,
        (ids["family"], " ", "proposed", None, None, t, "Alex", None, None, None, False),
    )
    _refused(
        conn, errors.CheckViolation, base, (ids["family"], "T", "proposed", None, None, t, " ", None, None, None, False)
    )
    _refused(
        conn, errors.CheckViolation, base, (ids["family"], "T", "proposed", t, None, t, "Alex", None, None, None, False)
    )
    _refused(
        conn,
        errors.CheckViolation,
        base,
        (ids["family"], "T", "approved", None, None, t, "Alex", None, None, None, False),
    )
    _refused(
        conn, errors.CheckViolation, base, (ids["family"], "T", "proposed", None, None, t, "Alex", None, t, None, False)
    )
    # active demands approved title, confirmed quality assurance and a bound family test
    _refused(
        conn,
        errors.CheckViolation,
        base,
        (ids["family"], "T", "proposed", None, None, t, "Alex", None, None, None, True),
    )
    conn.execute("set constraints all immediate")
    conn.execute(base, (ids["family"], "T", "approved", t, "now()", t, "Alex", ids["assessment"], t, "now()", True))


def test_definitions_family_assessment_guard(conn):
    ids = _seed(conn)
    lesson_scoped = str(uuid4())
    conn.execute(
        (
            "insert into app.assessments (id, course_family_id, scope, course_id, lesson_id, title,"
            " served_question_count, author_user_id) values (%s, %s, 'lesson', %s, %s, 'Delprov', "
            "5, %s)"
        ),
        (lesson_scoped, ids["family"], ids["course"], ids["lesson"], ids["teacher"]),
    )
    base = (
        "insert into app.credential_definitions (course_family_id, title, examiner_user_id, examiner_signature_name, "
        "family_assessment_id) values (%s, 'T', %s, 'Alex', %s)"
    )
    _refused(conn, errors.RaiseException, base, (ids["family"], ids["teacher"], lesson_scoped))
    other_family = str(uuid4())
    conn.execute(
        "insert into app.course_families (id, name, teacher_id) values (%s, 'Annan', %s)",
        (other_family, ids["teacher"]),
    )
    _refused(conn, errors.RaiseException, base, (other_family, ids["teacher"], ids["assessment"]))
    conn.execute(base, (ids["family"], ids["teacher"], ids["assessment"]))


# ------------------------------------------------------------------ credentials


def test_credentials_number_format_and_uniqueness(conn):
    ids = _seed(conn)
    with pytest.raises(errors.CheckViolation):
        with conn.transaction():
            _issue(conn, ids, number="AV-26-1")
    _issue(conn, ids)
    second_attempt = _attempt(conn, ids)
    with pytest.raises(errors.UniqueViolation):
        with conn.transaction():
            _issue(conn, ids, number="AV-2026-000001", attempt=second_attempt)


def test_credentials_issuance_requires_the_issued_event(conn):
    """The check is deferred to commit; forcing it immediate afterwards fires it retroactively."""
    ids = _seed(conn)
    with pytest.raises(errors.RaiseException, match="issuance without a issued event"):
        with conn.transaction():
            _issue(conn, ids, with_event=False)
            conn.execute("set constraints all immediate")
    with conn.transaction():
        _issue(conn, ids)
        conn.execute("set constraints all immediate")


def test_credentials_one_attempt_one_credential(conn):
    ids = _seed(conn)
    _issue(conn, ids)
    with pytest.raises(errors.UniqueViolation):
        with conn.transaction():
            _issue(conn, ids, number="AV-2026-000002")


def test_credentials_one_active_per_family(conn):
    ids = _seed(conn)
    first = _issue(conn, ids)
    second_attempt = _attempt(conn, ids)
    with pytest.raises(errors.UniqueViolation):
        with conn.transaction():
            _issue(conn, ids, number="AV-2026-000002", attempt=second_attempt)
    conn.execute(
        "insert into app.credential_events (credential_id, event, actor, reason) values (%s, 'revoked', %s, 'test')",
        (first, ids["teacher"]),
    )
    conn.execute(
        "update app.credentials set status = 'revoked', revoked_at = now(), revocation_reason = 'test', "
        "revocation_actor = %s where id = %s",
        (ids["teacher"], first),
    )
    _issue(conn, ids, number="AV-2026-000002", attempt=second_attempt)


def test_credentials_are_pinned_and_never_deleted(conn):
    ids = _seed(conn)
    cid = _issue(conn, ids)
    _refused(conn, errors.RaiseException, "delete from app.credentials where id = %s", (cid,))
    _refused(conn, errors.RaiseException, "update app.credentials set title = 'x' where id = %s", (cid,))
    _refused(
        conn,
        errors.RaiseException,
        "update app.credentials set credential_number = 'AV-2026-000009' where id = %s",
        (cid,),
    )
    _refused(conn, errors.RaiseException, "update app.credentials set issued_at = now() where id = %s", (cid,))
    # a "change" that changes nothing is still active -> active and therefore refused
    _refused(conn, errors.RaiseException, "update app.credentials set status = 'active' where id = %s", (cid,))


def test_credentials_revocation_is_audited(conn):
    ids = _seed(conn)
    cid = _issue(conn, ids)
    # shape: revoked needs all three fields
    _refused(conn, errors.CheckViolation, "update app.credentials set status = 'revoked' where id = %s", (cid,))
    # a revocation without its event is refused at constraint time
    _refused(
        conn,
        errors.RaiseException,
        (
            "update app.credentials set status = 'revoked', revoked_at = now(), revocation_reason "
            "= 'r', revocation_actor = %s where id = %s"
        ),
        (ids["teacher"], cid),
        immediate=True,
    )
    conn.execute(
        "insert into app.credential_events (credential_id, event, actor, reason) values (%s, 'revoked', %s, 'r')",
        (cid, ids["teacher"]),
    )
    conn.execute("set constraints all immediate")
    conn.execute(
        "update app.credentials set status = 'revoked', revoked_at = now(), revocation_reason = 'r', "
        "revocation_actor = %s where id = %s",
        (ids["teacher"], cid),
    )
    _refused(
        conn, errors.RaiseException, "update app.credentials set revocation_reason = 'other' where id = %s", (cid,)
    )


# ------------------------------------------------------------ credential_events


def test_events_are_audited_and_append_only(conn):
    ids = _seed(conn)
    cid = _issue(conn, ids)
    _refused(
        conn,
        errors.CheckViolation,
        "insert into app.credential_events (credential_id, event) values (%s, 'revoked')",
        (cid,),
    )
    _refused(
        conn,
        errors.CheckViolation,
        "insert into app.credential_events (credential_id, event, actor, reason) values (%s, 'revoked', %s, ' ')",
        (cid, ids["teacher"]),
    )
    eid = conn.execute("select id from app.credential_events where credential_id = %s", (cid,)).fetchone()[0]
    _refused(conn, errors.RaiseException, "update app.credential_events set reason = 'x' where id = %s", (eid,))
    _refused(conn, errors.RaiseException, "delete from app.credential_events where id = %s", (eid,))
    conn.execute("insert into app.credential_events (credential_id, event) values (%s, 'anonymized')", (cid,))


# ------------------------------------------------ credential_visibility + consents


def test_visibility_is_opt_in_and_consent_is_a_ledger(conn):
    ids = _seed(conn)
    u = ids["learner"]
    conn.execute("insert into app.credential_visibility (user_id) values (%s)", (u,))
    assert (
        conn.execute("select show_badges from app.credential_visibility where user_id = %s", (u,)).fetchone()[0]
        is False
    )
    _refused(
        conn, errors.RaiseException, "update app.credential_visibility set show_badges = true where user_id = %s", (u,)
    )
    _refused(
        conn,
        errors.CheckViolation,
        (
            "insert into app.credential_visibility_consents (user_id, decision, "
            "consent_text_version) values (%s, 'shown', 0)"
        ),
        (u,),
    )
    conn.execute(
        (
            "insert into app.credential_visibility_consents (user_id, decision, "
            "consent_text_version) values (%s, 'shown', 1)"
        ),
        (u,),
    )
    conn.execute("update app.credential_visibility set show_badges = true where user_id = %s", (u,))
    conn.execute(
        "insert into app.credential_visibility_consents (user_id, decision, consent_text_version, decided_at) "
        "values (%s, 'hidden', 1, now() + interval '1 second')",
        (u,),
    )
    conn.execute("update app.credential_visibility set show_badges = false where user_id = %s", (u,))
    _refused(
        conn, errors.RaiseException, "update app.credential_visibility set show_badges = true where user_id = %s", (u,)
    )
    row = conn.execute(
        "select id from app.credential_visibility_consents where user_id = %s order by id limit 1", (u,)
    ).fetchone()[0]
    _refused(
        conn,
        errors.RaiseException,
        "update app.credential_visibility_consents set decision = 'hidden' where id = %s",
        (row,),
    )
    _refused(conn, errors.RaiseException, "delete from app.credential_visibility_consents where id = %s", (row,))
    # the flag itself is hard-delete-safe: no trigger stands in the deletion path's way
    conn.execute("delete from app.credential_visibility where user_id = %s", (u,))


# ------------------------------------------------------------------- posture


def test_every_credential_relation_has_row_level_security(conn):
    rows = conn.execute(
        "select c.relname, c.relrowsecurity from pg_class c join pg_namespace n on n.oid = c.relnamespace "
        "where n.nspname = 'app' and c.relkind = 'r' and c.relname like 'credential%%' order by 1"
    ).fetchall()
    assert [r[0] for r in rows] == RELATIONS
    assert all(r[1] for r in rows)
