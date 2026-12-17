from __future__ import annotations

import inspect
import os
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from app.repositories import learner_continue_learning_state
from app.services import continue_learning_service
from backend.bootstrap import baseline_v2

from ._scratch_database import drop_scratch_database


pytestmark = pytest.mark.anyio("asyncio")

ROOT = Path(__file__).resolve().parents[2]
FORBIDDEN_WRITE_TABLES = (
    "app.course_enrollments",
    "app.lesson_completions",
    "app.courses",
    "app.lessons",
    "app.media_assets",
    "app.lesson_media",
)


def _admin_conninfo() -> str:
    if not os.getenv("DATABASE_URL"):
        pytest.skip("DATABASE_URL is required for Continue Learning repository tests")
    conninfo = conninfo_to_dict(os.environ["DATABASE_URL"])
    conninfo["dbname"] = "postgres"
    return make_conninfo(**conninfo)


def _db_conninfo(db_name: str) -> str:
    conninfo = conninfo_to_dict(os.environ["DATABASE_URL"])
    conninfo["dbname"] = db_name
    return make_conninfo(**conninfo)


@contextmanager
def _isolated_database_conninfo():
    db_name = f"aveli_continue_learning_{uuid4().hex[:12]}"
    admin_conninfo = _admin_conninfo()
    database_conninfo = _db_conninfo(db_name)

    with psycopg.connect(admin_conninfo, autocommit=True) as admin_conn:
        admin_conn.execute(sql.SQL("create database {}").format(sql.Identifier(db_name)))

    try:
        yield database_conninfo
    finally:
        drop_scratch_database(admin_conninfo, db_name)


def _replay_baseline(conninfo: str) -> None:
    with psycopg.connect(conninfo, autocommit=True) as conn:
        with conn.transaction():
            baseline_v2._ensure_local_substrate(conn)
            for path in baseline_v2._slot_paths():
                conn.execute(path.read_text(encoding="utf-8"))


def _insert_auth_user_and_subject(
    conn: psycopg.Connection,
    *,
    user_id: str,
    email: str,
    role: str,
) -> None:
    conn.execute(
        """
        insert into auth.users (
            id,
            email,
            encrypted_password,
            created_at,
            updated_at
        )
        values (%s::uuid, %s, 'test-hash', now(), now())
        """,
        (user_id, email.strip().lower()),
    )
    conn.execute(
        """
        insert into app.auth_subjects (
            user_id,
            email,
            role,
            onboarding_state
        )
        values (%s::uuid, %s, %s, 'completed')
        """,
        (user_id, email.strip().lower(), role),
    )


def _insert_course(
    conn: psycopg.Connection,
    *,
    course_id: str,
    teacher_id: str,
) -> None:
    conn.execute(
        """
        insert into app.courses (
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
            sellable,
            drip_enabled,
            drip_interval_days
        )
        values (
            %s::uuid,
            %s::uuid,
            'Continue Learning Course',
            %s,
            %s::uuid,
            0,
            'purchase',
            'public',
            true,
            null,
            false,
            false,
            null
        )
        """,
        (course_id, teacher_id, f"continue-learning-{uuid4().hex[:8]}", str(uuid4())),
    )


def _insert_lesson(
    conn: psycopg.Connection,
    *,
    lesson_id: str,
    course_id: str,
    position: int,
) -> None:
    conn.execute(
        """
        insert into app.lessons (
            id,
            course_id,
            lesson_title,
            position
        )
        values (%s::uuid, %s::uuid, %s, %s)
        """,
        (lesson_id, course_id, f"Lesson {position}", position),
    )


def _seed_continue_learning_graph(conninfo: str) -> dict[str, str]:
    user_id = str(uuid4())
    teacher_id = str(uuid4())
    course_id = str(uuid4())
    lesson_one_id = str(uuid4())
    lesson_two_id = str(uuid4())

    with psycopg.connect(conninfo, autocommit=True) as conn:
        with conn.transaction():
            _insert_auth_user_and_subject(
                conn,
                user_id=user_id,
                email=f"continue_learning_user_{uuid4().hex[:8]}@example.com",
                role="learner",
            )
            _insert_auth_user_and_subject(
                conn,
                user_id=teacher_id,
                email=f"continue_learning_teacher_{uuid4().hex[:8]}@example.com",
                role="teacher",
            )
            _insert_course(conn, course_id=course_id, teacher_id=teacher_id)
            _insert_lesson(
                conn,
                lesson_id=lesson_one_id,
                course_id=course_id,
                position=1,
            )
            _insert_lesson(
                conn,
                lesson_id=lesson_two_id,
                course_id=course_id,
                position=2,
            )

    return {
        "user_id": user_id,
        "teacher_id": teacher_id,
        "course_id": course_id,
        "lesson_one_id": lesson_one_id,
        "lesson_two_id": lesson_two_id,
    }


def _install_forbidden_table_write_guards(conninfo: str) -> None:
    trigger_function = """
        create or replace function public.continue_learning_forbidden_write_guard()
        returns trigger
        language plpgsql
        as $$
        begin
          raise exception 'continue learning touched forbidden table %.%',
            tg_table_schema,
            tg_table_name;
        end;
        $$;
    """
    with psycopg.connect(conninfo, autocommit=True) as conn:
        with conn.transaction():
            conn.execute(trigger_function)
            for relation in FORBIDDEN_WRITE_TABLES:
                schema_name, table_name = relation.split(".", 1)
                trigger_name = f"zz_continue_learning_forbid_{table_name}"
                conn.execute(
                    sql.SQL(
                        """
                        create trigger {}
                        before insert or update or delete on {}.{}
                        for each statement
                        execute function public.continue_learning_forbidden_write_guard()
                        """
                    ).format(
                        sql.Identifier(trigger_name),
                        sql.Identifier(schema_name),
                        sql.Identifier(table_name),
                    )
                )


def _table_count(conninfo: str, relation: str) -> int:
    schema_name, table_name = relation.split(".", 1)
    with psycopg.connect(conninfo) as conn:
        with conn.cursor() as cur:
            cur.execute(
                sql.SQL("select count(*) from {}.{}").format(
                    sql.Identifier(schema_name),
                    sql.Identifier(table_name),
                )
            )
            row = cur.fetchone()
    return int(row[0]) if row else 0


def _forbidden_table_counts(conninfo: str) -> dict[str, int]:
    return {
        relation: _table_count(conninfo, relation)
        for relation in FORBIDDEN_WRITE_TABLES
    }


def _utc(value: datetime) -> datetime:
    return value.astimezone(timezone.utc)


async def test_continue_learning_state_upserts_one_current_pointer_and_reads_raw_state() -> None:
    with _isolated_database_conninfo() as conninfo:
        _replay_baseline(conninfo)
        graph = _seed_continue_learning_graph(conninfo)
        _install_forbidden_table_write_guards(conninfo)
        forbidden_counts_before = _forbidden_table_counts(conninfo)

        before_write = datetime.now(timezone.utc) - timedelta(seconds=5)
        async with await psycopg.AsyncConnection.connect(conninfo) as conn:
            first = await continue_learning_service.record_successful_lesson_view_open(
                user_id=graph["user_id"],
                course_id=graph["course_id"],
                lesson_id=graph["lesson_one_id"],
                conn=conn,
            )
            await conn.commit()
            await conn.execute("select pg_sleep(0.01)")
            second = await continue_learning_service.record_successful_lesson_view_open(
                user_id=graph["user_id"],
                course_id=graph["course_id"],
                lesson_id=graph["lesson_two_id"],
                conn=conn,
            )
            await conn.commit()
            service_read = (
                await continue_learning_service.read_current_continue_learning_pointer(
                    user_id=graph["user_id"],
                    conn=conn,
                )
            )
            repository_read = (
                await learner_continue_learning_state.get_learner_continue_learning_state(
                    user_id=graph["user_id"],
                    conn=conn,
                )
            )
        after_write = datetime.now(timezone.utc) + timedelta(seconds=5)

        assert str(first["user_id"]) == graph["user_id"]
        assert str(first["course_id"]) == graph["course_id"]
        assert str(first["lesson_id"]) == graph["lesson_one_id"]
        assert first["update_source"] == "lesson_view_open"
        assert isinstance(first["last_opened_at"], datetime)
        assert isinstance(first["updated_at"], datetime)
        assert before_write <= _utc(first["last_opened_at"]) <= after_write
        assert before_write <= _utc(first["updated_at"]) <= after_write

        assert str(second["user_id"]) == graph["user_id"]
        assert str(second["course_id"]) == graph["course_id"]
        assert str(second["lesson_id"]) == graph["lesson_two_id"]
        assert second["update_source"] == "lesson_view_open"
        assert _utc(second["last_opened_at"]) >= _utc(first["last_opened_at"])
        assert _utc(second["updated_at"]) >= _utc(first["updated_at"])
        assert second["created_at"] == first["created_at"]

        assert service_read == repository_read == second
        assert _table_count(conninfo, "app.learner_continue_learning_state") == 1
        assert _forbidden_table_counts(conninfo) == forbidden_counts_before


def test_continue_learning_write_path_exposes_no_client_authority_parameters() -> None:
    signature = inspect.signature(
        continue_learning_service.record_successful_lesson_view_open
    )
    assert set(signature.parameters) == {
        "user_id",
        "course_id",
        "lesson_id",
        "conn",
    }

    source = "\n".join(
        [
            (
                ROOT
                / "backend"
                / "app"
                / "repositories"
                / "learner_continue_learning_state.py"
            ).read_text(encoding="utf-8"),
            (
                ROOT
                / "backend"
                / "app"
                / "services"
                / "continue_learning_service.py"
            ).read_text(encoding="utf-8"),
        ]
    ).lower()

    assert "client_timestamp" not in source
    assert "client timestamp" not in source
    assert "route_history" not in source
    assert "localstorage" not in source
    assert "current_unlock_position" not in source
    assert "lesson.position" not in source
    assert "completion_source" not in source
    assert "media_resume" not in source

    for relation in FORBIDDEN_WRITE_TABLES:
        assert f"insert into {relation}" not in source
        assert f"update {relation}" not in source
        assert f"delete from {relation}" not in source

    assert "insert into app.learner_continue_learning_state" in source
    assert "on conflict (user_id) do update" in source
    assert "clock_timestamp()" in source
    assert "'lesson_view_open'" in source
