
from __future__ import annotations

import json
import os
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from backend.bootstrap import baseline_v2

from ._scratch_database import drop_scratch_database


ROOT_DIR = Path(__file__).resolve().parents[2]
BASELINE_V2_LOCK_PATH = (
    ROOT_DIR / "backend" / "supabase" / "baseline_v2_slots.lock.json"
)


def _baseline_v2_slot_paths() -> list[Path]:
    lock = json.loads(BASELINE_V2_LOCK_PATH.read_text(encoding="utf-8"))
    return [ROOT_DIR / entry["path"] for entry in lock["slots"]]


def _admin_conninfo() -> str:
    if not os.getenv("DATABASE_URL"):
        pytest.skip("DATABASE_URL is required for isolated Baseline V2 contract tests")
    conninfo = conninfo_to_dict(os.environ["DATABASE_URL"])
    conninfo["dbname"] = "postgres"
    return make_conninfo(**conninfo)


def _db_conninfo(db_name: str) -> str:
    conninfo = conninfo_to_dict(os.environ["DATABASE_URL"])
    conninfo["dbname"] = db_name
    return make_conninfo(**conninfo)


@contextmanager
def _baseline_v2_connection():
    db_name = f"aveli_gathering_conversation_{uuid4().hex[:12]}"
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


def _scalar(conn: psycopg.Connection, query: str, params: tuple[object, ...] = ()):
    with conn.cursor() as cur:
        cur.execute(query, params)
        row = cur.fetchone()
    return row[0] if row else None


def _seed_subject(conn: psycopg.Connection, role: str = "learner") -> str:
    user_id = str(uuid4())
    with conn.cursor() as cur:
        cur.execute(
            "insert into auth.users (id, email) values (%s, %s)",
            (user_id, f"{user_id}@example.test"),
        )
        cur.execute(
            "insert into app.auth_subjects (user_id, role) values (%s, %s::app.auth_subject_role)",
            (user_id, role),
        )
    return user_id


def _seed_gathering(conn: psycopg.Connection, teacher_id: str) -> str:
    gathering_id = str(uuid4())
    with conn.cursor() as cur:
        cur.execute(
            """
            insert into app.gatherings (
              id, teacher_subject_id, title, scheduled_start_at, scheduled_end_at,
              request_id, request_fingerprint, created_by_subject_id
            )
            values (%s, %s, %s, now(), now() + interval '1 hour', %s, %s, %s)
            """,
            (
                gathering_id,
                teacher_id,
                "Gathering under test",
                uuid4().hex,
                "a" * 64,
                teacher_id,
            ),
        )
    return gathering_id


def _seed_conversation(conn: psycopg.Connection, gathering_id: str) -> str:
    return str(
        _scalar(
            conn,
            "insert into app.gathering_conversations (gathering_id) values (%s) returning id",
            (gathering_id,),
        )
    )


def _insert_message(
    conn: psycopg.Connection,
    conversation_id: str,
    author_id: str,
    sequence: int,
    body: str | None = "hej",
    visibility_state: str = "accepted",
) -> str:
    return str(
        _scalar(
            conn,
            """
            insert into app.gathering_conversation_messages (
              conversation_id, message_sequence, author_subject_id,
              message_body, visibility_state
            )
            values (%s, %s, %s, %s, %s)
            returning id
            """,
            (conversation_id, sequence, author_id, body, visibility_state),
        )
    )


def test_conversation_identity_is_gathering_keyed_and_exactly_one_per_gathering() -> None:
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)
        teacher_id = _seed_subject(conn, "teacher")
        gathering_id = _seed_gathering(conn, teacher_id)

        _seed_conversation(conn, gathering_id)

        with pytest.raises(psycopg.errors.UniqueViolation):
            _seed_conversation(conn, gathering_id)


def test_conversation_is_not_classroom_keyed_and_does_not_repoint_v2_0107() -> None:
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        gathering_columns = _scalar(
            conn,
            """
            select array_agg(column_name::text order by column_name)
              from information_schema.columns
             where table_schema = 'app'
               and table_name = 'gathering_conversations'
            """,
        )
        assert "gathering_id" in gathering_columns
        assert "classroom_id" not in gathering_columns

        # The shipped Classroom-keyed substrate is untouched and still Classroom-keyed.
        classroom_columns = _scalar(
            conn,
            """
            select array_agg(column_name::text order by column_name)
              from information_schema.columns
             where table_schema = 'app'
               and table_name = 'classroom_conversations'
            """,
        )
        assert "classroom_id" in classroom_columns
        assert "gathering_id" not in classroom_columns


def test_message_order_is_one_total_order_per_conversation() -> None:
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)
        teacher_id = _seed_subject(conn, "teacher")
        learner_id = _seed_subject(conn)
        conversation_id = _seed_conversation(conn, _seed_gathering(conn, teacher_id))

        _insert_message(conn, conversation_id, teacher_id, 1)
        _insert_message(conn, conversation_id, learner_id, 2)

        with pytest.raises(psycopg.errors.UniqueViolation):
            _insert_message(conn, conversation_id, learner_id, 2)

        with pytest.raises(psycopg.errors.CheckViolation):
            _insert_message(conn, conversation_id, learner_id, 0)


def test_message_carries_author_identity_for_later_promotion() -> None:
    """Supply the author reference for promotion to the permanent conversation."""
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)
        teacher_id = _seed_subject(conn, "teacher")
        learner_id = _seed_subject(conn)
        conversation_id = _seed_conversation(conn, _seed_gathering(conn, teacher_id))

        message_id = _insert_message(conn, conversation_id, learner_id, 1)

        assert (
            str(
                _scalar(
                    conn,
                    "select author_subject_id from app.gathering_conversation_messages where id = %s",
                    (message_id,),
                )
            )
            == learner_id
        )

        # The author is required — an anonymous message cannot exist.
        with pytest.raises(psycopg.errors.NotNullViolation):
            _insert_message(conn, conversation_id, None, 2)


def test_visibility_model_matches_conv_a_without_variation() -> None:
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)
        teacher_id = _seed_subject(conn, "teacher")
        conversation_id = _seed_conversation(conn, _seed_gathering(conn, teacher_id))

        for index, state in enumerate(
            ("submitted", "accepted", "hidden", "restored"), start=1
        ):
            _insert_message(conn, conversation_id, teacher_id, index, "hej", state)

        for index, state in enumerate(("rejected", "redacted", "deleted"), start=10):
            _insert_message(conn, conversation_id, teacher_id, index, None, state)

        with pytest.raises(psycopg.errors.CheckViolation):
            _insert_message(conn, conversation_id, teacher_id, 90, "hej", "invented")

        # Content-bearing states must carry a body; removed states must not.
        with pytest.raises(psycopg.errors.CheckViolation):
            _insert_message(conn, conversation_id, teacher_id, 91, None, "accepted")
        with pytest.raises(psycopg.errors.CheckViolation):
            _insert_message(conn, conversation_id, teacher_id, 92, "hej", "deleted")


def test_read_state_is_per_subject_over_the_shared_order() -> None:
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)
        teacher_id = _seed_subject(conn, "teacher")
        learner_id = _seed_subject(conn)
        conversation_id = _seed_conversation(conn, _seed_gathering(conn, teacher_id))

        with conn.cursor() as cur:
            cur.execute(
                """
                insert into app.gathering_conversation_read_states (
                  conversation_id, subject_id, last_read_message_sequence
                )
                values (%s, %s, %s)
                """,
                (conversation_id, learner_id, 3),
            )
            with pytest.raises(psycopg.errors.UniqueViolation):
                cur.execute(
                    """
                    insert into app.gathering_conversation_read_states (
                      conversation_id, subject_id, last_read_message_sequence
                    )
                    values (%s, %s, %s)
                    """,
                    (conversation_id, learner_id, 5),
                )


def test_contents_are_ephemeral_and_physically_removable() -> None:
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)
        teacher_id = _seed_subject(conn, "teacher")
        learner_id = _seed_subject(conn)
        gathering_id = _seed_gathering(conn, teacher_id)
        conversation_id = _seed_conversation(conn, gathering_id)

        _insert_message(conn, conversation_id, learner_id, 1)
        _insert_message(conn, conversation_id, teacher_id, 2)

        with conn.cursor() as cur:
            cur.execute(
                "delete from app.gathering_conversation_messages where conversation_id = %s",
                (conversation_id,),
            )
            cur.execute(
                "update app.gathering_conversations set contents_cleared_at = now() where id = %s",
                (conversation_id,),
            )

        assert (
            _scalar(
                conn,
                "select count(*) from app.gathering_conversation_messages where conversation_id = %s",
                (conversation_id,),
            )
            == 0
        )
        # The identity survives the clearing of its contents.
        assert (
            _scalar(
                conn,
                "select count(*) from app.gathering_conversations where id = %s",
                (conversation_id,),
            )
            == 1
        )
        assert (
            _scalar(
                conn,
                "select contents_cleared_at is not null from app.gathering_conversations where id = %s",
                (conversation_id,),
            )
            is True
        )


def test_conversation_contents_follow_the_gathering_when_it_is_removed() -> None:
    """The conversation is Gathering-scoped: no Gathering, no conversation."""
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)
        teacher_id = _seed_subject(conn, "teacher")
        gathering_id = _seed_gathering(conn, teacher_id)
        conversation_id = _seed_conversation(conn, gathering_id)
        _insert_message(conn, conversation_id, teacher_id, 1)

        with conn.cursor() as cur:
            cur.execute("delete from app.gatherings where id = %s", (gathering_id,))

        assert (
            _scalar(
                conn,
                "select count(*) from app.gathering_conversations where gathering_id = %s",
                (gathering_id,),
            )
            == 0
        )
        assert (
            _scalar(
                conn,
                "select count(*) from app.gathering_conversation_messages where conversation_id = %s",
                (conversation_id,),
            )
            == 0
        )


def test_substrate_carries_no_delivery_moderation_or_promotion_runtime() -> None:
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        gathering_conversation_tables = _scalar(
            conn,
            """
            select array_agg(table_name::text order by table_name)
              from information_schema.tables
             where table_schema = 'app'
               and table_name like 'gathering_conversation%%'
            """,
        )
        assert sorted(gathering_conversation_tables) == [
            # Slot 0135's durable audit ledger — the CONV-A message-event table
            # reused without variation, added by its own slot under its own
            # Baseline admission. It is substrate, not runtime, exactly as the
            # three tables below are, and it is asserted in that slot's own
            # contract tests.
            "gathering_conversation_message_events",
            "gathering_conversation_messages",
            "gathering_conversation_read_states",
            "gathering_conversations",
        ]

        # No trigger, socket registry, delivery, moderation or promotion runtime
        # is created by this slot.
        triggers = _scalar(
            conn,
            """
            select coalesce(array_agg(trigger_name::text order by trigger_name), '{}')
              from information_schema.triggers
             where trigger_schema = 'app'
               and event_object_table like 'gathering_conversation%%'
            """,
        )
        assert list(triggers) == []
