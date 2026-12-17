"""Slot 0173, the assessment substrate: one test per check constraint and per trigger.

Runs against a real replay of the lock through 0173 (DIPL-EXEC §4.1, ASMT01 as
amended by ACA01). Every test rolls its own work back; the replayed database is
shared read-only between tests.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import psycopg
import pytest
from psycopg import errors

from tests.test_baseline_v2_cutover_narration import _replayed_database

HASH = "a" * 64
FOUR = '["a", "b", "c", "d"]'
BLOCK = '{"lesson_id": "x", "block": 1}'
SOURCE = '{"model": "gpt-6-astra", "register_row": 6}'


@pytest.fixture(scope="module")
def substrate_conninfo():
    with _replayed_database(upto=173) as conninfo:
        yield conninfo


@pytest.fixture
def conn(substrate_conninfo):
    with psycopg.connect(substrate_conninfo) as connection:
        yield connection
        connection.rollback()


def _seed(conn) -> dict[str, str]:
    ids = {k: str(uuid4()) for k in ("subject", "family", "course", "lesson")}
    conn.execute(
        "insert into app.auth_subjects (user_id, email, onboarding_state, role) "
        "values (%s, %s, 'completed', 'teacher')",
        (ids["subject"], f"{ids['subject']}@example.test"),
    )
    conn.execute(
        "insert into app.course_families (id, name, teacher_id) values (%s, 'Fam', %s)",
        (ids["family"], ids["subject"]),
    )
    conn.execute(
        "insert into app.courses (id, teacher_id, title, slug, course_group_id, group_position) "
        "values (%s, %s, 'Kurs', %s, %s, 0)",
        (ids["course"], ids["subject"], f"kurs-{ids['course'][:8]}", ids["family"]),
    )
    conn.execute(
        "insert into app.lessons (id, course_id, lesson_title, position) values (%s, %s, 'L1', 1)",
        (ids["lesson"], ids["course"]),
    )
    return ids


def _assessment(conn, ids, *, scope="lesson", draw=5, title="Delprov", **over) -> str:
    aid = str(uuid4())
    course = over.get(
        "course_id", ids["course"] if scope in ("lesson", "course") else None
    )
    lesson = over.get("lesson_id", ids["lesson"] if scope == "lesson" else None)
    conn.execute(
        "insert into app.assessments (id, course_family_id, scope, course_id, lesson_id, title, "
        "served_question_count, created_by) values (%s, %s, %s, %s, %s, %s, %s, %s)",
        (aid, ids["family"], scope, course, lesson, title, draw, ids["subject"]),
    )
    return aid


def _version(
    conn, aid, *, version=1, published=False, subject=None, lesson=None, operator=None
) -> str:
    vid = str(uuid4())
    if published:
        conn.execute(
            "insert into app.assessment_versions (id, assessment_id, version, published_at, published_by, "
            "question_bank_hash, lesson_ids, operator_approved_by, operator_approved_at) "
            "values (%s, %s, %s, now(), %s, %s, %s, %s, case when %s::uuid is null then null else now() end)",
            (vid, aid, version, subject, HASH, [lesson], operator, operator),
        )
    else:
        conn.execute(
            "insert into app.assessment_versions (id, assessment_id, version) values (%s, %s, %s)",
            (vid, aid, version),
        )
    return vid


def _question(conn, vid, *, position=1, kind="single", options=FOUR) -> str:
    qid = str(uuid4())
    conn.execute(
        "insert into app.assessment_questions (id, version_id, position, kind, prompt, options, explanation, "
        "source_block_ref, authored_by_authority, source) values (%s, %s, %s, %s, 'Fråga?', %s::jsonb, "
        "'Därför.', %s::jsonb, 'teacher', %s::jsonb)",
        (qid, vid, position, kind, options, BLOCK, SOURCE),
    )
    return qid


def _refused(conn, exc, sql, params=()):
    with pytest.raises(exc):
        with conn.transaction():
            conn.execute(sql, params)


# ---------------------------------------------------------------- assessments


def test_assessments_title_not_blank(conn):
    ids = _seed(conn)
    _refused(
        conn,
        errors.CheckViolation,
        "insert into app.assessments (course_family_id, scope, course_id, lesson_id, title, "
        "served_question_count, created_by) "
        "values (%s, 'lesson', %s, %s, '  ', 5, %s)",
        (ids["family"], ids["course"], ids["lesson"], ids["subject"]),
    )


def test_assessments_scope_placement(conn):
    ids = _seed(conn)
    base = (
        "insert into app.assessments (course_family_id, scope, course_id, lesson_id, title, "
        "served_question_count, created_by) "
        "values (%s, %s, %s, %s, 'T', %s, %s)"
    )
    _refused(
        conn,
        errors.CheckViolation,
        base,
        (ids["family"], "lesson", ids["course"], None, 5, ids["subject"]),
    )
    _refused(
        conn,
        errors.CheckViolation,
        base,
        (ids["family"], "course", ids["course"], ids["lesson"], 5, ids["subject"]),
    )
    _refused(
        conn,
        errors.CheckViolation,
        base,
        (ids["family"], "family", ids["course"], None, 20, ids["subject"]),
    )
    _assessment(conn, ids, scope="lesson")
    _assessment(conn, ids, scope="course")
    _assessment(conn, ids, scope="family", draw=20)


def test_assessments_draw_size_is_law(conn):
    ids = _seed(conn)
    for scope, draw in (
        ("lesson", 4),
        ("lesson", 6),
        ("course", 20),
        ("family", 19),
        ("family", 26),
        ("family", 5),
    ):
        with pytest.raises(errors.CheckViolation):
            with conn.transaction():
                _assessment(conn, ids, scope=scope, draw=draw)
    _assessment(conn, ids, scope="family", draw=25)


def test_assessments_one_placement_per_target(conn):
    ids = _seed(conn)
    _assessment(conn, ids, scope="lesson")
    with pytest.raises(errors.UniqueViolation):
        with conn.transaction():
            _assessment(conn, ids, scope="lesson")
    _assessment(conn, ids, scope="course")
    with pytest.raises(errors.UniqueViolation):
        with conn.transaction():
            _assessment(conn, ids, scope="course")
    _assessment(conn, ids, scope="family", draw=20)
    with pytest.raises(errors.UniqueViolation):
        with conn.transaction():
            _assessment(conn, ids, scope="family", draw=20)


def test_assessments_lesson_reference_restricts_deletion(conn):
    ids = _seed(conn)
    _assessment(conn, ids, scope="lesson")
    _refused(
        conn,
        errors.ForeignKeyViolation,
        "delete from app.lessons where id = %s",
        (ids["lesson"],),
    )


# ---------------------------------------------------------- assessment_versions


def test_versions_check_constraints(conn):
    ids = _seed(conn)
    aid = _assessment(conn, ids)
    _refused(
        conn,
        errors.CheckViolation,
        "insert into app.assessment_versions (assessment_id, version) values (%s, 0)",
        (aid,),
    )
    _refused(
        conn,
        errors.CheckViolation,
        "insert into app.assessment_versions (assessment_id, version, published_at) values (%s, 1, now())",
        (aid,),
    )
    _refused(
        conn,
        errors.CheckViolation,
        "insert into app.assessment_versions (assessment_id, version, operator_approved_by) values (%s, 1, %s)",
        (aid, ids["subject"]),
    )
    _refused(
        conn,
        errors.CheckViolation,
        "insert into app.assessment_versions (assessment_id, version, question_bank_hash) values (%s, 1, 'nothex')",
        (aid,),
    )
    # published needs the bank hash and a non-empty lesson set
    _refused(
        conn,
        errors.CheckViolation,
        "insert into app.assessment_versions (assessment_id, version, published_at, "
        "published_by) values (%s, 1, now(), %s)",
        (aid, ids["subject"]),
    )
    _refused(
        conn,
        errors.CheckViolation,
        "insert into app.assessment_versions (assessment_id, version, published_at, published_by, question_bank_hash) "
        "values (%s, 1, now(), %s, %s)",
        (aid, ids["subject"], HASH),
    )
    _version(conn, aid, version=1)
    _refused(
        conn,
        errors.UniqueViolation,
        "insert into app.assessment_versions (assessment_id, version) values (%s, 1)",
        (aid,),
    )


def test_versions_frozen_when_published(conn):
    ids = _seed(conn)
    aid = _assessment(conn, ids)
    draft = _version(conn, aid, version=1)
    conn.execute(
        "update app.assessment_versions set lesson_ids = %s where id = %s",
        ([ids["lesson"]], draft),
    )
    conn.execute("delete from app.assessment_versions where id = %s", (draft,))
    published = _version(
        conn,
        aid,
        version=2,
        published=True,
        subject=ids["subject"],
        lesson=ids["lesson"],
    )
    _refused(
        conn,
        errors.RaiseException,
        "update app.assessment_versions set question_bank_hash = %s where id = %s",
        ("b" * 64, published),
    )
    _refused(
        conn,
        errors.RaiseException,
        "delete from app.assessment_versions where id = %s",
        (published,),
    )


def test_versions_family_publication_requires_operator_approval(conn):
    ids = _seed(conn)
    family = _assessment(conn, ids, scope="family", draw=20)
    with pytest.raises(errors.RaiseException):
        with conn.transaction():
            _version(
                conn,
                family,
                version=1,
                published=True,
                subject=ids["subject"],
                lesson=ids["lesson"],
            )
    _version(
        conn,
        family,
        version=1,
        published=True,
        subject=ids["subject"],
        lesson=ids["lesson"],
        operator=ids["subject"],
    )
    lesson_scoped = _assessment(conn, ids, scope="lesson")
    _version(
        conn,
        lesson_scoped,
        version=1,
        published=True,
        subject=ids["subject"],
        lesson=ids["lesson"],
    )


# ------------------------------------------------ assessment_version_retirements


def test_retirements_are_append_only_and_one_per_version(conn):
    ids = _seed(conn)
    aid = _assessment(conn, ids)
    vid = _version(
        conn,
        aid,
        version=1,
        published=True,
        subject=ids["subject"],
        lesson=ids["lesson"],
    )
    conn.execute(
        "insert into app.assessment_version_retirements (version_id, retired_lesson_id) values (%s, %s)",
        (vid, ids["lesson"]),
    )
    _refused(
        conn,
        errors.UniqueViolation,
        "insert into app.assessment_version_retirements (version_id, retired_lesson_id) values (%s, %s)",
        (vid, ids["lesson"]),
    )
    _refused(
        conn,
        errors.RaiseException,
        "update app.assessment_version_retirements set retired_at = now() where version_id = %s",
        (vid,),
    )
    _refused(
        conn,
        errors.RaiseException,
        "delete from app.assessment_version_retirements where version_id = %s",
        (vid,),
    )
    # the version row itself stayed untouched by the retirement
    assert conn.execute(
        "select published_at is not null from app.assessment_versions where id = %s",
        (vid,),
    ).fetchone()[0]


# --------------------------------------------------------- assessment_questions


def test_questions_check_constraints(conn):
    ids = _seed(conn)
    vid = _version(conn, _assessment(conn, ids), version=1)
    with pytest.raises(errors.CheckViolation):
        with conn.transaction():
            _question(conn, vid, position=0)
    _refused(
        conn,
        errors.CheckViolation,
        "insert into app.assessment_questions (version_id, position, kind, prompt, options, "
        "explanation, source_block_ref, "
        "authored_by_authority, source) values (%s, 1, 'single', ' ', %s::jsonb, 'x', %s::jsonb, 'teacher', %s::jsonb)",
        (vid, FOUR, BLOCK, SOURCE),
    )
    with pytest.raises(errors.CheckViolation):
        with conn.transaction():
            _question(conn, vid, options='["a", "b", "c"]')
    with pytest.raises(errors.CheckViolation):
        with conn.transaction():
            _question(conn, vid, kind="boolean", options=FOUR)
    _question(conn, vid, position=1, kind="boolean", options="[true, false]")
    _refused(
        conn,
        errors.CheckViolation,
        "insert into app.assessment_questions (version_id, position, kind, prompt, options, "
        "explanation, source_block_ref, "
        "authored_by_authority, source) values (%s, 2, 'single', 'p', %s::jsonb, 'x', "
        "'[]'::jsonb, 'teacher', %s::jsonb)",
        (vid, FOUR, SOURCE),
    )
    _refused(
        conn,
        errors.CheckViolation,
        "insert into app.assessment_questions (version_id, position, kind, prompt, options, "
        "explanation, source_block_ref, "
        "authored_by_authority, source) values (%s, 2, 'single', 'p', %s::jsonb, 'x', "
        "%s::jsonb, 'teacher', '\"s\"'::jsonb)",
        (vid, FOUR, BLOCK),
    )
    _refused(
        conn,
        errors.CheckViolation,
        "insert into app.assessment_questions (version_id, position, kind, prompt, options, "
        "explanation, source_block_ref, "
        "authored_by_authority, source, approved_by) values (%s, 2, 'single', 'p', %s::jsonb,"
        " 'x', %s::jsonb, 'teacher', "
        "%s::jsonb, %s)",
        (vid, FOUR, BLOCK, SOURCE, ids["subject"]),
    )
    with pytest.raises(errors.UniqueViolation):
        with conn.transaction():
            _question(conn, vid, position=1)


def test_questions_and_keys_frozen_with_published_version(conn):
    ids = _seed(conn)
    aid = _assessment(conn, ids)
    draft = _version(conn, aid, version=1)
    qid = _question(conn, draft)
    conn.execute(
        "insert into app.assessment_answer_keys (question_id, correct) values (%s, '[0]'::jsonb)",
        (qid,),
    )
    _refused(
        conn,
        errors.CheckViolation,
        "update app.assessment_answer_keys set correct = '{}'::jsonb where question_id = %s",
        (qid,),
    )
    conn.execute(
        "update app.assessment_questions set prompt = 'Ny fråga?' where id = %s", (qid,)
    )
    published = _version(
        conn,
        aid,
        version=2,
        published=True,
        subject=ids["subject"],
        lesson=ids["lesson"],
    )
    with pytest.raises(errors.RaiseException):
        with conn.transaction():
            _question(conn, published)
    # a question moved under a published version cannot be edited, deleted, or given a key
    conn.execute(
        "update app.assessment_versions set published_at = null, published_by = null where id = %s",
        (draft,),
    )
    conn.execute(
        "update app.assessment_versions set question_bank_hash = %s, lesson_ids = %s, published_at = now(), "
        "published_by = %s where id = %s",
        (HASH, [ids["lesson"]], ids["subject"], draft),
    )
    _refused(
        conn,
        errors.RaiseException,
        "update app.assessment_questions set prompt = 'x' where id = %s",
        (qid,),
    )
    _refused(
        conn,
        errors.RaiseException,
        "delete from app.assessment_questions where id = %s",
        (qid,),
    )
    _refused(
        conn,
        errors.RaiseException,
        "update app.assessment_answer_keys set correct = '[1]'::jsonb where question_id = %s",
        (qid,),
    )
    _refused(
        conn,
        errors.RaiseException,
        "delete from app.assessment_answer_keys where question_id = %s",
        (qid,),
    )


# ---------------------------------------------------------- assessment_attempts


def test_attempts_check_constraints(conn):
    ids = _seed(conn)
    vid = _version(
        conn,
        _assessment(conn, ids),
        version=1,
        published=True,
        subject=ids["subject"],
        lesson=ids["lesson"],
    )
    q = [str(uuid4()) for _ in range(5)]
    base = (
        "insert into app.assessment_attempts (user_id, version_id, served_question_ids, question_count, submitted_at, "
        "correct_count, passed, started_at) values (%s, %s, %s, %s, %s, %s, %s, %s)"
    )
    now = datetime.now(timezone.utc)
    _refused(
        conn,
        errors.CheckViolation,
        base,
        (ids["subject"], vid, [], 0, None, None, None, now),
    )
    _refused(
        conn,
        errors.CheckViolation,
        base,
        (ids["subject"], vid, q, 4, None, None, None, now),
    )
    _refused(
        conn,
        errors.CheckViolation,
        base,
        (ids["subject"], vid, q, 5, now, None, None, now),
    )
    _refused(
        conn,
        errors.CheckViolation,
        base,
        (ids["subject"], vid, q, 5, None, 3, None, now),
    )
    _refused(
        conn,
        errors.CheckViolation,
        base,
        (ids["subject"], vid, q, 5, now, 6, False, now),
    )
    _refused(
        conn,
        errors.CheckViolation,
        base,
        (ids["subject"], vid, q, 5, now - timedelta(minutes=1), 5, True, now),
    )
    _refused(
        conn,
        errors.CheckViolation,
        "insert into app.assessment_attempts (user_id, version_id, served_question_ids, question_count, answers) "
        "values (%s, %s, %s, 5, '[]'::jsonb)",
        (ids["subject"], vid, q),
    )
    conn.execute(base, (ids["subject"], vid, q, 5, now, 5, True, now))


def test_attempts_are_evidence(conn):
    ids = _seed(conn)
    vid = _version(
        conn,
        _assessment(conn, ids),
        version=1,
        published=True,
        subject=ids["subject"],
        lesson=ids["lesson"],
    )
    q = [str(uuid4()) for _ in range(5)]
    aid = str(uuid4())
    conn.execute(
        "insert into app.assessment_attempts (id, user_id, version_id, served_question_ids, question_count) "
        "values (%s, %s, %s, %s, 5)",
        (aid, ids["subject"], vid, q),
    )
    conn.execute(
        "update app.assessment_attempts set answers = '{\"1\": 0}'::jsonb where id = %s",
        (aid,),
    )
    conn.execute(
        "update app.assessment_attempts set submitted_at = now(), correct_count = 5, passed = true where id = %s",
        (aid,),
    )
    _refused(
        conn,
        errors.RaiseException,
        "update app.assessment_attempts set correct_count = 4 where id = %s",
        (aid,),
    )
    _refused(
        conn,
        errors.RaiseException,
        "delete from app.assessment_attempts where id = %s",
        (aid,),
    )


# --------------------------------------------------- assessment_generation_runs


def test_generation_runs_check_constraints(conn):
    ids = _seed(conn)
    base = (
        "insert into app.assessment_generation_runs (course_id, requested_by, model, register_row, status, "
        "input_lesson_count, output_question_count, error_code, completed_at) values (%s, %s,"
        " %s, %s, %s, %s, %s, %s, %s)"
    )
    ok = (ids["course"], ids["subject"], "gpt-6-astra", 6)
    _refused(
        conn,
        errors.CheckViolation,
        base,
        (ids["course"], ids["subject"], " ", 6, "requested", 0, 0, None, None),
    )
    _refused(
        conn,
        errors.CheckViolation,
        base,
        (
            ids["course"],
            ids["subject"],
            "gpt-6-astra",
            0,
            "requested",
            0,
            0,
            None,
            None,
        ),
    )
    _refused(conn, errors.CheckViolation, base, (*ok, "requested", -1, 0, None, None))
    _refused(conn, errors.CheckViolation, base, (*ok, "completed", 1, 1, None, None))
    _refused(
        conn,
        errors.CheckViolation,
        base,
        (*ok, "failed", 1, 0, None, datetime.now(timezone.utc)),
    )
    _refused(
        conn,
        errors.CheckViolation,
        base,
        (*ok, "requested", 0, 0, None, datetime.now(timezone.utc)),
    )
    conn.execute(base, (*ok, "requested", 0, 0, None, None))
    conn.execute(base, (*ok, "completed", 3, 40, None, datetime.now(timezone.utc)))
    conn.execute(
        base, (*ok, "failed", 3, 0, "provider_unavailable", datetime.now(timezone.utc))
    )


# ------------------------------------------------------ aveli_conduct_questions


def _aveli(
    conn,
    *,
    version=1,
    position=1,
    kind="single",
    options=FOUR,
    status="draft",
    approved=None,
) -> str:
    qid = str(uuid4())
    conn.execute(
        "insert into app.aveli_conduct_questions (id, version, position, kind, prompt, options, explanation, status, "
        "approved_by, approved_at) values (%s, %s, %s, %s, 'Får du lova bot?', %s::jsonb, 'Nej.', %s, %s, "
        "case when %s::uuid is null then null else now() end)",
        (qid, version, position, kind, options, status, approved, approved),
    )
    return qid


def test_aveli_questions_check_constraints(conn):
    ids = _seed(conn)
    for kwargs in (
        dict(version=0),
        dict(position=0),
        dict(kind="boolean", options="[true, false]"),
        dict(options='["a", "b", "c"]'),
        dict(status="published"),
    ):
        with pytest.raises(errors.CheckViolation):
            with conn.transaction():
                _aveli(conn, **kwargs)
    _refused(
        conn,
        errors.CheckViolation,
        "insert into app.aveli_conduct_questions (version, position, kind, prompt, options, explanation) "
        "values (1, 1, 'single', ' ', %s::jsonb, 'x')",
        (FOUR,),
    )
    _refused(
        conn,
        errors.CheckViolation,
        "insert into app.aveli_conduct_questions (version, position, kind, prompt, options, explanation, approved_by) "
        "values (1, 1, 'single', 'p', %s::jsonb, 'x', %s)",
        (FOUR, ids["subject"]),
    )
    _aveli(conn, version=1, position=1)
    with pytest.raises(errors.UniqueViolation):
        with conn.transaction():
            _aveli(conn, version=1, position=1)
    _aveli(conn, version=1, position=2, status="published", approved=ids["subject"])


def test_aveli_questions_and_keys_frozen_when_published(conn):
    ids = _seed(conn)
    draft = _aveli(conn, version=1, position=1)
    conn.execute(
        "insert into app.aveli_conduct_answer_keys (question_id, correct) values (%s, '[2]'::jsonb)",
        (draft,),
    )
    _refused(
        conn,
        errors.CheckViolation,
        "update app.aveli_conduct_answer_keys set correct = '{}'::jsonb where question_id = %s",
        (draft,),
    )
    conn.execute(
        "update app.aveli_conduct_questions set prompt = 'Omskriven?' where id = %s",
        (draft,),
    )
    conn.execute(
        "update app.aveli_conduct_questions set status = 'published', approved_by = %s, approved_at = now() "
        "where id = %s",
        (ids["subject"], draft),
    )
    _refused(
        conn,
        errors.RaiseException,
        "update app.aveli_conduct_questions set prompt = 'x' where id = %s",
        (draft,),
    )
    _refused(
        conn,
        errors.RaiseException,
        "delete from app.aveli_conduct_questions where id = %s",
        (draft,),
    )
    _refused(
        conn,
        errors.RaiseException,
        "update app.aveli_conduct_answer_keys set correct = '[0]'::jsonb where question_id = %s",
        (draft,),
    )
    _refused(
        conn,
        errors.RaiseException,
        "delete from app.aveli_conduct_answer_keys where question_id = %s",
        (draft,),
    )


# ------------------------------------------------------------------- posture


def test_every_substrate_relation_has_row_level_security(conn):
    rows = conn.execute(
        "select c.relname, c.relrowsecurity from pg_class c join pg_namespace n on n.oid = c.relnamespace "
        "where n.nspname = 'app' and c.relkind = 'r' and (c.relname like 'assessment%%' or "
        "c.relname like 'aveli_conduct%%') "
        "order by 1"
    ).fetchall()
    assert [r[0] for r in rows] == [
        "assessment_answer_keys",
        "assessment_attempts",
        "assessment_generation_runs",
        "assessment_questions",
        "assessment_version_retirements",
        "assessment_versions",
        "assessments",
        "aveli_conduct_answer_keys",
        "aveli_conduct_questions",
    ]
    assert all(r[1] for r in rows)
