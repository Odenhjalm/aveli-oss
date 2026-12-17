from __future__ import annotations

import json
import os
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.rows import dict_row

from backend.bootstrap import baseline_v2

from ._scratch_database import drop_scratch_database


BACKEND_DIR = Path(__file__).resolve().parents[1]
ROOT_DIR = BACKEND_DIR.parent
BASELINE_V2_LOCK_PATH = BACKEND_DIR / "supabase" / "baseline_v2_slots.lock.json"
EMPTY_DOCUMENT = {"schema_version": "lesson_document_v1", "blocks": []}


def _baseline_v2_slot_paths() -> list[Path]:
    lock = json.loads(BASELINE_V2_LOCK_PATH.read_text(encoding="utf-8"))
    return [ROOT_DIR / entry["path"] for entry in lock["slots"]]


def _admin_conninfo() -> str:
    if not os.getenv("DATABASE_URL"):
        pytest.skip("DATABASE_URL is required for isolated Baseline V2 substrate tests")
    conninfo = conninfo_to_dict(os.environ["DATABASE_URL"])
    conninfo["dbname"] = "postgres"
    return make_conninfo(**conninfo)


def _db_conninfo(db_name: str) -> str:
    conninfo = conninfo_to_dict(os.environ["DATABASE_URL"])
    conninfo["dbname"] = db_name
    return make_conninfo(**conninfo)


@contextmanager
def _baseline_v2_connection():
    db_name = f"aveli_nle_v2_{uuid4().hex[:12]}"
    admin_conninfo = _admin_conninfo()
    database_conninfo = _db_conninfo(db_name)

    with psycopg.connect(admin_conninfo, autocommit=True) as admin_conn:
        admin_conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(db_name)))

    try:
        with psycopg.connect(database_conninfo, autocommit=True) as conn:
            yield conn
    finally:
        drop_scratch_database(admin_conninfo, db_name)


def _apply_baseline_v2_slots(conn: psycopg.Connection) -> None:
    baseline_v2._ensure_local_substrate(conn)
    with conn.cursor() as cur:
        for path in _baseline_v2_slot_paths():
            cur.execute(path.read_text(encoding="utf-8"))


def _insert_auth_subject(conn: psycopg.Connection, user_id: str, *, role: str) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO app.auth_subjects (user_id, email, onboarding_state, role)
            VALUES (%s, %s, 'completed', %s)
            ON CONFLICT (user_id) DO NOTHING
            """,
            (user_id, f"{user_id}@example.test", role),
        )
        # V2_0147: the gate requires an active membership for intro sources.
        cur.execute(
            """
            INSERT INTO app.memberships
                (membership_id, user_id, status, source, effective_at, expires_at)
            VALUES
                (gen_random_uuid(), %s::uuid, 'active', 'invitation', now(),
                 now() + interval '365 days')
            ON CONFLICT DO NOTHING
            """,
            (user_id,),
        )


def _insert_course(conn: psycopg.Connection, *, course_id: str, slug: str) -> None:
    teacher_id = str(uuid4())
    _insert_auth_subject(conn, teacher_id, role="teacher")
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO app.courses (
              id,
              teacher_id,
              title,
              slug,
              course_group_id,
              group_position,
              required_enrollment_source,
              visibility,
              content_ready,
              price_amount_cents,
              stripe_product_id,
              active_stripe_price_id,
              sellable,
              drip_enabled,
              drip_interval_days,
              cover_media_id
            )
            VALUES (
              %s,
              %s,
              %s,
              %s,
              %s,
              0,
              'intro',
              'public',
              true,
              NULL,
              NULL,
              NULL,
              false,
              false,
              NULL,
              NULL
            )
            """,
            (course_id, teacher_id, f"title-{slug}", slug, str(uuid4())),
        )


def _insert_lesson(
    conn: psycopg.Connection,
    *,
    course_id: str,
    position: int,
    title: str | None = None,
) -> str:
    lesson_id = str(uuid4())
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO app.lessons (id, course_id, lesson_title, position)
            VALUES (%s, %s, %s, %s)
            """,
            (lesson_id, course_id, title or f"lesson-{position}", position),
        )
    return lesson_id


def _insert_exercise(
    conn: psycopg.Connection,
    *,
    lesson_id: str,
    position: int = 1,
    title: str = "Exercise",
    unlock_offset_days: int = 0,
    with_content: bool = True,
) -> str:
    exercise_id = str(uuid4())
    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO app.lesson_exercises (
                  id,
                  lesson_id,
                  exercise_title,
                  position
                )
                VALUES (%s, %s, %s, %s)
                """,
                (exercise_id, lesson_id, title, position),
            )
            if with_content:
                cur.execute(
                    """
                    INSERT INTO app.lesson_exercise_contents (exercise_id)
                    VALUES (%s)
                    """,
                    (exercise_id,),
                )
            cur.execute(
                """
                INSERT INTO app.lesson_exercise_drip_offsets (
                  exercise_id,
                  unlock_offset_days
                )
                VALUES (%s, %s)
                """,
                (exercise_id, unlock_offset_days),
            )
    return exercise_id


def _create_enrollment(
    conn: psycopg.Connection,
    *,
    user_id: str,
    course_id: str,
) -> dict[str, object]:
    _insert_auth_subject(conn, user_id, role="learner")
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT ce.*
            FROM app.canonical_create_course_enrollment(%s, %s, %s, 'intro', %s) AS ce
            """,
            (
                str(uuid4()),
                user_id,
                course_id,
                datetime(2026, 1, 1, tzinfo=timezone.utc),
            ),
        )
        row = cur.fetchone()
    assert row is not None
    return dict(row)


def _set_exercise_append_context(
    cur,
    *,
    course_id: str,
    lesson_id: str,
    exercise_id: str,
) -> None:
    cur.execute(
        """
        SELECT
          pg_catalog.set_config(
            'app.lesson_exercise_append_authority',
            'phase_1c_safe_optional_additive_exercise_append',
            true
          ),
          pg_catalog.set_config(
            'app.lesson_exercise_append_course_id',
            %s,
            true
          ),
          pg_catalog.set_config(
            'app.lesson_exercise_append_lesson_id',
            %s,
            true
          ),
          pg_catalog.set_config(
            'app.lesson_exercise_append_exercise_id',
            %s,
            true
          )
        """,
        (course_id, lesson_id, exercise_id),
    )


def _insert_media_asset(
    conn: psycopg.Connection,
    *,
    purpose: str = "lesson_media",
    exercise_id: str | None = None,
) -> str:
    media_asset_id = str(uuid4())
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO app.media_assets (
              id,
              media_type,
              purpose,
              original_object_path,
              ingest_format,
              exercise_id
            )
            VALUES (%s, 'video', %s, %s, 'mp4', %s)
            """,
            (
                media_asset_id,
                purpose,
                f"exercise-media/{media_asset_id}.mp4",
                exercise_id,
            ),
        )
    return media_asset_id


def _constraint_names(conn: psycopg.Connection, table_name: str) -> set[str]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT con.conname
            FROM pg_constraint AS con
            JOIN pg_class AS cls
              ON cls.oid = con.conrelid
            JOIN pg_namespace AS n
              ON n.oid = cls.relnamespace
            WHERE n.nspname = 'app'
              AND cls.relname = %s
            """,
            (table_name,),
        )
        return {str(row[0]) for row in cur.fetchall()}


def test_lesson_exercise_tables_and_constraints() -> None:
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        course_id = str(uuid4())
        _insert_course(conn, course_id=course_id, slug="exercise-constraints")
        lesson_id = _insert_lesson(conn, course_id=course_id, position=1)

        with pytest.raises(psycopg.Error, match="exercise_title_not_blank"):
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO app.lesson_exercises (
                      lesson_id,
                      exercise_title,
                      position
                    )
                    VALUES (%s, '   ', 1)
                    """,
                    (lesson_id,),
                )

        with pytest.raises(psycopg.Error, match="lesson_exercises_position_check"):
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO app.lesson_exercises (
                      lesson_id,
                      exercise_title,
                      position
                    )
                    VALUES (%s, 'Invalid', 0)
                    """,
                    (lesson_id,),
                )

        exercise_id = _insert_exercise(conn, lesson_id=lesson_id)

        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT content_document
                FROM app.lesson_exercise_contents
                WHERE exercise_id = %s
                """,
                (exercise_id,),
            )
            row = cur.fetchone()
        assert row is not None
        assert row["content_document"] == EMPTY_DOCUMENT

        with pytest.raises(psycopg.Error, match="lesson_exercises_lesson_id_position_key"):
            _insert_exercise(conn, lesson_id=lesson_id, position=1, title="Duplicate")

        with pytest.raises(
            psycopg.Error,
            match="lesson_exercise_drip_offsets_unlock_offset_days_check",
        ):
            _insert_exercise(
                conn,
                lesson_id=lesson_id,
                position=2,
                title="Negative offset",
                unlock_offset_days=-1,
            )

        with pytest.raises(psycopg.Error, match="lesson_exercise_contents_exercise_id_fkey"):
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO app.lesson_exercise_contents (exercise_id)
                    VALUES (%s)
                    """,
                    (str(uuid4()),),
                )

        assert {
            "lesson_exercise_media_pkey",
            "lesson_exercise_media_exercise_id_fkey",
            "lesson_exercise_media_media_asset_id_fkey",
            "lesson_exercise_media_exercise_id_position_key",
            "lesson_exercise_media_position_check",
        }.issubset(_constraint_names(conn, "lesson_exercise_media"))


def test_lesson_exercise_drip_offset_is_required_by_commit_time() -> None:
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        course_id = str(uuid4())
        _insert_course(conn, course_id=course_id, slug="exercise-drip-required")
        lesson_id = _insert_lesson(conn, course_id=course_id, position=1)

        _insert_exercise(conn, lesson_id=lesson_id, title="Complete")

        with pytest.raises(psycopg.Error, match="requires one drip offset row"):
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO app.lesson_exercises (
                          lesson_id,
                          exercise_title,
                          position
                        )
                        VALUES (%s, 'Incomplete', 2)
                        """,
                        (lesson_id,),
                    )

        exercise_id = _insert_exercise(conn, lesson_id=lesson_id, position=3, title="Delete offset")
        with pytest.raises(psycopg.Error, match="requires one drip offset row"):
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        DELETE FROM app.lesson_exercise_drip_offsets
                        WHERE exercise_id = %s
                        """,
                        (exercise_id,),
                    )


def test_schedule_affecting_lesson_exercise_changes_lock_after_enrollment() -> None:
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        course_id = str(uuid4())
        _insert_course(conn, course_id=course_id, slug="exercise-schedule-lock")
        lesson_id = _insert_lesson(conn, course_id=course_id, position=1)
        second_lesson_id = _insert_lesson(conn, course_id=course_id, position=2)
        exercise_id = _insert_exercise(conn, lesson_id=lesson_id, title="Before lock")

        _create_enrollment(conn, user_id=str(uuid4()), course_id=course_id)

        with pytest.raises(psycopg.Error, match="schedule-affecting edits are locked"):
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO app.lesson_exercises (
                      lesson_id,
                      exercise_title,
                      position
                    )
                    VALUES (%s, 'Too late', 2)
                    """,
                    (lesson_id,),
                )

        with pytest.raises(psycopg.Error, match="schedule-affecting edits are locked"):
            with conn.cursor() as cur:
                cur.execute(
                    "DELETE FROM app.lesson_exercises WHERE id = %s",
                    (exercise_id,),
                )

        with pytest.raises(psycopg.Error, match="schedule-affecting edits are locked"):
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE app.lesson_exercises
                       SET position = 2
                     WHERE id = %s
                    """,
                    (exercise_id,),
                )

        with pytest.raises(psycopg.Error, match="schedule-affecting edits are locked"):
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE app.lesson_exercises
                       SET lesson_id = %s
                     WHERE id = %s
                    """,
                    (second_lesson_id, exercise_id),
                )

        with pytest.raises(psycopg.Error, match="schedule-affecting edits are locked"):
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE app.lesson_exercise_drip_offsets
                       SET unlock_offset_days = 1
                     WHERE exercise_id = %s
                    """,
                    (exercise_id,),
                )

        with pytest.raises(psycopg.Error, match="schedule-affecting edits are locked"):
            with conn.cursor() as cur:
                cur.execute(
                    """
                    DELETE FROM app.lesson_exercise_drip_offsets
                    WHERE exercise_id = %s
                    """,
                    (exercise_id,),
                )

        with pytest.raises(psycopg.Error, match="schedule-affecting edits are locked"):
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO app.lesson_exercise_drip_offsets (
                      exercise_id,
                      unlock_offset_days
                    )
                    VALUES (%s, 0)
                    """,
                    (exercise_id,),
                )

        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE app.lesson_exercises
                   SET exercise_title = 'Title remains editable'
                 WHERE id = %s
                RETURNING exercise_title
                """,
                (exercise_id,),
            )
            assert cur.fetchone()[0] == "Title remains editable"

            document = {"schema_version": "lesson_document_v1", "blocks": [{"type": "paragraph"}]}
            cur.execute(
                """
                UPDATE app.lesson_exercise_contents
                   SET content_document = %s::jsonb
                 WHERE exercise_id = %s
                RETURNING content_document
                """,
                (json.dumps(document), exercise_id),
            )
            assert cur.fetchone()[0] == document


def test_active_course_authorized_lesson_exercise_tail_append_zero_offset_only() -> None:
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        course_id = str(uuid4())
        _insert_course(conn, course_id=course_id, slug="exercise-tail-append")
        lesson_id = _insert_lesson(conn, course_id=course_id, position=1)
        _insert_exercise(conn, lesson_id=lesson_id, title="Before lock")
        _create_enrollment(conn, user_id=str(uuid4()), course_id=course_id)

        exercise_id = str(uuid4())
        with conn.transaction():
            with conn.cursor() as cur:
                _set_exercise_append_context(
                    cur,
                    course_id=course_id,
                    lesson_id=lesson_id,
                    exercise_id=exercise_id,
                )
                cur.execute(
                    """
                    INSERT INTO app.lesson_exercises (
                      id,
                      lesson_id,
                      exercise_title,
                      position
                    )
                    VALUES (%s, %s, 'Authorized tail', 2)
                    """,
                    (exercise_id, lesson_id),
                )
                cur.execute(
                    """
                    INSERT INTO app.lesson_exercise_contents (exercise_id)
                    VALUES (%s)
                    """,
                    (exercise_id,),
                )
                cur.execute(
                    """
                    INSERT INTO app.lesson_exercise_drip_offsets (
                      exercise_id,
                      unlock_offset_days
                    )
                    VALUES (%s, 0)
                    """,
                    (exercise_id,),
                )

        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT e.position, offsets.unlock_offset_days
                FROM app.lesson_exercises AS e
                JOIN app.lesson_exercise_drip_offsets AS offsets
                  ON offsets.exercise_id = e.id
                WHERE e.id = %s
                """,
                (exercise_id,),
            )
            assert cur.fetchone() == (2, 0)


def test_active_course_lesson_exercise_append_context_does_not_enable_unsafe_writes() -> None:
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        course_id = str(uuid4())
        _insert_course(conn, course_id=course_id, slug="exercise-unsafe-append")
        lesson_id = _insert_lesson(conn, course_id=course_id, position=1)
        first_exercise_id = _insert_exercise(
            conn,
            lesson_id=lesson_id,
            title="Before lock",
        )
        _create_enrollment(conn, user_id=str(uuid4()), course_id=course_id)

        wrong_context_exercise_id = str(uuid4())
        with pytest.raises(psycopg.Error, match="schedule-affecting edits are locked"):
            with conn.transaction():
                with conn.cursor() as cur:
                    _set_exercise_append_context(
                        cur,
                        course_id=course_id,
                        lesson_id=lesson_id,
                        exercise_id=str(uuid4()),
                    )
                    cur.execute(
                        """
                        INSERT INTO app.lesson_exercises (
                          id,
                          lesson_id,
                          exercise_title,
                          position
                        )
                        VALUES (%s, %s, 'Wrong context', 2)
                        """,
                        (wrong_context_exercise_id, lesson_id),
                    )

        insert_between_exercise_id = str(uuid4())
        with pytest.raises(psycopg.Error, match="schedule-affecting edits are locked"):
            with conn.transaction():
                with conn.cursor() as cur:
                    _set_exercise_append_context(
                        cur,
                        course_id=course_id,
                        lesson_id=lesson_id,
                        exercise_id=insert_between_exercise_id,
                    )
                    cur.execute(
                        """
                        INSERT INTO app.lesson_exercises (
                          id,
                          lesson_id,
                          exercise_title,
                          position
                        )
                        VALUES (%s, %s, 'Insert between', 1)
                        """,
                        (insert_between_exercise_id, lesson_id),
                    )

        nonzero_offset_exercise_id = str(uuid4())
        with pytest.raises(psycopg.Error, match="schedule-affecting edits are locked"):
            with conn.transaction():
                with conn.cursor() as cur:
                    _set_exercise_append_context(
                        cur,
                        course_id=course_id,
                        lesson_id=lesson_id,
                        exercise_id=nonzero_offset_exercise_id,
                    )
                    cur.execute(
                        """
                        INSERT INTO app.lesson_exercises (
                          id,
                          lesson_id,
                          exercise_title,
                          position
                        )
                        VALUES (%s, %s, 'Nonzero offset', 2)
                        """,
                        (nonzero_offset_exercise_id, lesson_id),
                    )
                    cur.execute(
                        """
                        INSERT INTO app.lesson_exercise_contents (exercise_id)
                        VALUES (%s)
                        """,
                        (nonzero_offset_exercise_id,),
                    )
                    cur.execute(
                        """
                        INSERT INTO app.lesson_exercise_drip_offsets (
                          exercise_id,
                          unlock_offset_days
                        )
                        VALUES (%s, 1)
                        """,
                        (nonzero_offset_exercise_id,),
                    )

        with pytest.raises(psycopg.Error, match="schedule-affecting edits are locked"):
            with conn.transaction():
                with conn.cursor() as cur:
                    _set_exercise_append_context(
                        cur,
                        course_id=course_id,
                        lesson_id=lesson_id,
                        exercise_id=first_exercise_id,
                    )
                    cur.execute(
                        """
                        INSERT INTO app.lesson_exercise_drip_offsets (
                          exercise_id,
                          unlock_offset_days
                        )
                        VALUES (%s, 0)
                        """,
                        (first_exercise_id,),
                    )


def test_lesson_exercise_media_is_enabled_under_purpose_scope_contract() -> None:
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        course_id = str(uuid4())
        _insert_course(conn, course_id=course_id, slug="exercise-media-enabled")
        lesson_id = _insert_lesson(conn, course_id=course_id, position=1)
        exercise_id = _insert_exercise(conn, lesson_id=lesson_id)
        media_asset_id = _insert_media_asset(
            conn,
            purpose="lesson_exercise_media",
            exercise_id=exercise_id,
        )

        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO app.lesson_exercise_media (
                  exercise_id,
                  media_asset_id,
                  position
                )
                VALUES (%s, %s, 1)
                RETURNING id
                """,
                (exercise_id, media_asset_id),
            )
            placement_id = cur.fetchone()[0]

        lesson_media_asset_id = _insert_media_asset(conn)

        with pytest.raises(
            psycopg.Error,
            match="lesson exercise media must have purpose lesson_exercise_media",
        ):
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO app.lesson_exercise_media (
                      exercise_id,
                      media_asset_id,
                      position
                    )
                    VALUES (%s, %s, 2)
                    """,
                    (exercise_id, lesson_media_asset_id),
                )

        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE app.lesson_exercise_media
                   SET position = 2
                 WHERE id = %s
                RETURNING position
                """,
                (placement_id,),
            )
            assert cur.fetchone()[0] == 2

            cur.execute(
                "DELETE FROM app.lesson_exercise_media WHERE id = %s",
                (placement_id,),
            )


def test_cascade_behavior_and_existing_course_compatibility() -> None:
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        empty_course_id = str(uuid4())
        _insert_course(conn, course_id=empty_course_id, slug="no-exercises-compatible")
        _insert_lesson(conn, course_id=empty_course_id, position=1)
        _insert_lesson(conn, course_id=empty_course_id, position=2)

        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT position
                FROM app.lessons
                WHERE course_id = %s
                ORDER BY position
                """,
                (empty_course_id,),
            )
            assert [row[0] for row in cur.fetchall()] == [1, 2]

            cur.execute(
                """
                SELECT column_name
                FROM information_schema.columns
                WHERE table_schema = 'app'
                  AND table_name = 'lessons'
                  AND column_name IN ('parent_lesson_id', 'lesson_type')
                """
            )
            assert cur.fetchall() == []

            cur.execute("SELECT count(*) FROM app.lesson_exercises")
            assert cur.fetchone()[0] == 0

        cascade_course_id = str(uuid4())
        _insert_course(conn, course_id=cascade_course_id, slug="exercise-cascade")
        cascade_lesson_id = _insert_lesson(conn, course_id=cascade_course_id, position=1)
        cascade_exercise_id = _insert_exercise(conn, lesson_id=cascade_lesson_id)
        media_asset_id = _insert_media_asset(
            conn,
            purpose="lesson_exercise_media",
            exercise_id=cascade_exercise_id,
        )

        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO app.lesson_exercise_media (
                  exercise_id,
                  media_asset_id,
                  position
                )
                VALUES (%s, %s, 1)
                """,
                (cascade_exercise_id, media_asset_id),
            )
            cur.execute(
                """
                DELETE FROM app.lessons
                WHERE id = %s
                """,
                (cascade_lesson_id,),
            )

            for table_name, id_column in (
                ("lesson_exercises", "id"),
                ("lesson_exercise_contents", "exercise_id"),
                ("lesson_exercise_drip_offsets", "exercise_id"),
                ("lesson_exercise_media", "exercise_id"),
            ):
                cur.execute(
                    sql.SQL("SELECT count(*) FROM app.{} WHERE {} = %s").format(
                        sql.Identifier(table_name),
                        sql.Identifier(id_column),
                    ),
                    (cascade_exercise_id,),
                )
                assert cur.fetchone()[0] == 0
