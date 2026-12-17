from __future__ import annotations

import json
import os
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from backend.bootstrap import baseline_v2

from ._scratch_database import drop_scratch_database


ROOT_DIR = Path(__file__).resolve().parents[2]
BASELINE_V2_LOCK_PATH = (
    ROOT_DIR / "backend" / "supabase" / "baseline_v2_slots.lock.json"
)


@dataclass(frozen=True)
class MilestoneFixture:
    user_id: str
    course_id: str
    enrollment_id: str
    final_lesson_id: str
    final_lesson_position: int
    granted_at: datetime
    grant_source: str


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
    db_name = f"aveli_intro_transition_{uuid4().hex[:12]}"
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


def _scalar(
    conn: psycopg.Connection,
    query: str,
    params: tuple[object, ...] = (),
) -> object:
    with conn.cursor() as cur:
        cur.execute(query, params)
        row = cur.fetchone()
    return row[0] if row else None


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


def _insert_course(
    conn: psycopg.Connection,
    *,
    course_id: str,
    required_enrollment_source: str,
    sellable: bool,
) -> None:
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
              %s,
              'public',
              true,
              %s,
              %s,
              %s,
              %s,
              false,
              null,
              null
            )
            """,
            (
                course_id,
                teacher_id,
                f"course-{course_id}",
                f"intro-transition-{uuid4().hex[:12]}",
                str(uuid4()),
                required_enrollment_source,
                1000 if sellable else None,
                f"prod_{course_id}" if sellable else None,
                f"price_{course_id}" if sellable else None,
                sellable,
            ),
        )


def _insert_lessons(conn: psycopg.Connection, course_id: str, *, count: int) -> None:
    with conn.cursor() as cur:
        for position in range(1, count + 1):
            cur.execute(
                """
                INSERT INTO app.lessons (id, course_id, lesson_title, position)
                VALUES (%s, %s, %s, %s)
                """,
                (str(uuid4()), course_id, f"lesson-{position}", position),
            )


def _create_enrollment(
    conn: psycopg.Connection,
    *,
    enrollment_id: str,
    user_id: str,
    course_id: str,
    source: str,
    granted_at: datetime,
) -> None:
    _insert_auth_subject(conn, user_id, role="learner")
    with conn.cursor() as cur:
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
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT ce.id
            FROM app.canonical_create_course_enrollment(%s, %s, %s, %s, %s) AS ce
            """,
            (enrollment_id, user_id, course_id, source, granted_at),
        )


def _create_fixture(
    conn: psycopg.Connection,
    *,
    required_enrollment_source: str = "intro",
    source: str = "intro",
    sellable: bool = False,
) -> MilestoneFixture:
    user_id = str(uuid4())
    course_id = str(uuid4())
    enrollment_id = str(uuid4())
    granted_at = datetime(2026, 6, 7, 12, 0, tzinfo=timezone.utc)

    _insert_course(
        conn,
        course_id=course_id,
        required_enrollment_source=required_enrollment_source,
        sellable=sellable,
    )
    _insert_lessons(conn, course_id, count=3)
    _create_enrollment(
        conn,
        enrollment_id=enrollment_id,
        user_id=user_id,
        course_id=course_id,
        source=source,
        granted_at=granted_at,
    )

    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT l.id::text AS lesson_id,
                   l.position,
                   ela.granted_at,
                   ela.grant_source
              FROM app.lessons AS l
              JOIN app.enrollment_lesson_access AS ela
                ON ela.lesson_id = l.id
               AND ela.course_id = l.course_id
             WHERE l.course_id = %s
             ORDER BY l.position DESC
             LIMIT 1
            """,
            (course_id,),
        )
        row = cur.fetchone()

    assert row is not None
    return MilestoneFixture(
        user_id=user_id,
        course_id=course_id,
        enrollment_id=enrollment_id,
        final_lesson_id=str(row["lesson_id"]),
        final_lesson_position=int(row["position"]),
        granted_at=row["granted_at"],
        grant_source=str(row["grant_source"]),
    )


def _insert_milestone(
    conn: psycopg.Connection,
    fixture: MilestoneFixture,
    *,
    milestone_id: str | None = None,
    idempotency_key_hash: str = "a" * 64,
    user_id: str | None = None,
    intro_course_id: str | None = None,
    final_lesson_id: str | None = None,
    transition_window_ends_at: datetime | None = None,
    source_quality: str = "enrollment_initial_unlock",
    observed_at: datetime | None = None,
) -> str:
    milestone_id = milestone_id or str(uuid4())
    observed_at = observed_at or fixture.granted_at
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO app.intro_transition_milestones (
              id,
              user_id,
              intro_enrollment_id,
              intro_course_id,
              final_lesson_id,
              final_lesson_position,
              final_lesson_identity_snapshot,
              enrollment_time_required_lesson_snapshot,
              source_authority_version,
              grant_source,
              source_quality,
              observed_at,
              transition_window_started_at,
              transition_window_ends_at,
              idempotency_key_hash,
              source_evidence_snapshot
            )
            VALUES (
              %s,
              %s,
              %s,
              %s,
              %s,
              %s,
              %s,
              %s,
              'intro_transition_milestone:v1',
              %s,
              %s::app.intro_transition_milestone_source_quality,
              %s,
              %s,
              %s,
              %s,
              %s
            )
            """,
            (
                milestone_id,
                user_id or fixture.user_id,
                fixture.enrollment_id,
                intro_course_id or fixture.course_id,
                final_lesson_id or fixture.final_lesson_id,
                fixture.final_lesson_position,
                Jsonb(
                    {
                        "lesson_id": final_lesson_id or fixture.final_lesson_id,
                        "position": fixture.final_lesson_position,
                    }
                ),
                Jsonb(
                    [
                        {"position": 1},
                        {"position": 2},
                        {"position": fixture.final_lesson_position},
                    ]
                ),
                fixture.grant_source,
                source_quality,
                observed_at,
                observed_at,
                transition_window_ends_at or observed_at + timedelta(days=7),
                idempotency_key_hash,
                Jsonb(
                    {
                        "source_table": "app.enrollment_lesson_access",
                        "grant_source": fixture.grant_source,
                    }
                ),
            ),
        )
    return milestone_id


def _expect_db_error(conn: psycopg.Connection, query: str, params: tuple[object, ...]) -> None:
    with pytest.raises(psycopg.Error):
        with conn.cursor() as cur:
            cur.execute(query, params)


def test_intro_transition_milestone_substrate_contract() -> None:
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        fixture = _create_fixture(conn)
        milestone_id = _insert_milestone(conn, fixture)

        assert _scalar(conn, "select count(*) from app.intro_transition_milestones") == 1

        duplicate_enrollment = _create_fixture(conn)
        duplicate_enrollment = MilestoneFixture(
            user_id=duplicate_enrollment.user_id,
            course_id=duplicate_enrollment.course_id,
            enrollment_id=fixture.enrollment_id,
            final_lesson_id=duplicate_enrollment.final_lesson_id,
            final_lesson_position=duplicate_enrollment.final_lesson_position,
            granted_at=duplicate_enrollment.granted_at,
            grant_source=duplicate_enrollment.grant_source,
        )
        with pytest.raises(psycopg.Error):
            _insert_milestone(
                conn,
                duplicate_enrollment,
                idempotency_key_hash="b" * 64,
            )

        duplicate_hash = _create_fixture(conn)
        with pytest.raises(psycopg.Error):
            _insert_milestone(conn, duplicate_hash, idempotency_key_hash="a" * 64)

        purchase_fixture = _create_fixture(
            conn,
            required_enrollment_source="purchase",
            source="purchase",
            sellable=True,
        )
        with pytest.raises(psycopg.Error):
            _insert_milestone(
                conn,
                purchase_fixture,
                idempotency_key_hash="c" * 64,
            )

        wrong_user_fixture = _create_fixture(conn)
        with pytest.raises(psycopg.Error):
            _insert_milestone(
                conn,
                wrong_user_fixture,
                user_id=fixture.user_id,
                idempotency_key_hash="d" * 64,
            )

        wrong_course_fixture = _create_fixture(conn)
        with pytest.raises(psycopg.Error):
            _insert_milestone(
                conn,
                wrong_course_fixture,
                intro_course_id=fixture.course_id,
                final_lesson_id=fixture.final_lesson_id,
                idempotency_key_hash="e" * 64,
            )

        bad_window_fixture = _create_fixture(conn)
        with pytest.raises(psycopg.Error):
            _insert_milestone(
                conn,
                bad_window_fixture,
                idempotency_key_hash="f" * 64,
                transition_window_ends_at=bad_window_fixture.granted_at
                + timedelta(days=6),
            )

        _expect_db_error(
            conn,
            """
            UPDATE app.intro_transition_milestones
               SET source_quality = 'runtime_grant'
             WHERE id = %s
            """,
            (milestone_id,),
        )
        _expect_db_error(
            conn,
            "DELETE FROM app.intro_transition_milestones WHERE id = %s",
            (milestone_id,),
        )

        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO app.intro_transition_milestone_events (
                  milestone_id,
                  event_type,
                  idempotency_key_hash,
                  event_metadata
                )
                VALUES (%s, 'created', %s, %s)
                RETURNING event_id
                """,
                (milestone_id, "1" * 64, Jsonb({"created_by": "test"})),
            )
            event_id = cur.fetchone()[0]

        _expect_db_error(
            conn,
            """
            UPDATE app.intro_transition_milestone_events
               SET event_metadata = %s
             WHERE event_id = %s
            """,
            (Jsonb({"changed": True}), event_id),
        )
        _expect_db_error(
            conn,
            "DELETE FROM app.intro_transition_milestone_events WHERE event_id = %s",
            (event_id,),
        )

        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT c.relname, c.relrowsecurity
                  FROM pg_class c
                  JOIN pg_namespace n ON n.oid = c.relnamespace
                 WHERE n.nspname = 'app'
                   AND c.relname IN (
                     'intro_transition_milestones',
                     'intro_transition_milestone_events'
                   )
                 ORDER BY c.relname
                """
            )
            rls_rows = cur.fetchall()

            cur.execute(
                """
                SELECT table_name, grantee, privilege_type
                  FROM information_schema.role_table_grants
                 WHERE table_schema = 'app'
                   AND table_name IN (
                     'intro_transition_milestones',
                     'intro_transition_milestone_events'
                   )
                   AND grantee IN ('PUBLIC', 'anon', 'authenticated')
                """
            )
            frontend_grants = cur.fetchall()

            cur.execute(
                """
                SELECT table_name, privilege_type
                  FROM information_schema.role_table_grants
                 WHERE table_schema = 'app'
                   AND table_name IN (
                     'intro_transition_milestones',
                     'intro_transition_milestone_events'
                   )
                   AND grantee = 'service_role'
                 ORDER BY table_name, privilege_type
                """
            )
            service_role_grants = {
                (str(row["table_name"]), str(row["privilege_type"]))
                for row in cur.fetchall()
            }

            cur.execute(
                """
                SELECT count(*)
                  FROM pg_policies
                 WHERE schemaname = 'app'
                   AND tablename IN (
                     'intro_transition_milestones',
                     'intro_transition_milestone_events'
                   )
                """
            )
            policy_count = cur.fetchone()["count"]

        assert {str(row["relname"]): bool(row["relrowsecurity"]) for row in rls_rows} == {
            "intro_transition_milestone_events": True,
            "intro_transition_milestones": True,
        }
        assert frontend_grants == []
        assert service_role_grants == {
            ("intro_transition_milestone_events", "INSERT"),
            ("intro_transition_milestone_events", "SELECT"),
            ("intro_transition_milestones", "INSERT"),
            ("intro_transition_milestones", "SELECT"),
        }
        assert policy_count == 0


def test_operator_accepted_historical_fresh_window_contract() -> None:
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        activation_delay = timedelta(days=53)

        initial_unlock_fixture = _create_fixture(conn)
        with pytest.raises(
            psycopg.Error,
            match="observed_at must match final lesson access granted_at",
        ):
            _insert_milestone(
                conn,
                initial_unlock_fixture,
                idempotency_key_hash="2" * 64,
                observed_at=initial_unlock_fixture.granted_at + activation_delay,
            )

        runtime_grant_fixture = _create_fixture(conn)
        with pytest.raises(
            psycopg.Error,
            match="observed_at must match final lesson access granted_at",
        ):
            _insert_milestone(
                conn,
                runtime_grant_fixture,
                idempotency_key_hash="3" * 64,
                source_quality="runtime_grant",
                observed_at=runtime_grant_fixture.granted_at + activation_delay,
            )

        historical_fixture = _create_fixture(conn)
        milestone_id = _insert_milestone(
            conn,
            historical_fixture,
            idempotency_key_hash="4" * 64,
            source_quality="operator_accepted_historical",
            observed_at=historical_fixture.granted_at + activation_delay,
        )

        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT observed_at,
                       transition_window_started_at,
                       transition_window_ends_at
                  FROM app.intro_transition_milestones
                 WHERE id = %s
                """,
                (milestone_id,),
            )
            row = cur.fetchone()

        assert row is not None
        assert (
            row["observed_at"]
            == historical_fixture.granted_at + activation_delay
        )
        assert row["transition_window_started_at"] == row["observed_at"]
        assert (
            row["transition_window_ends_at"]
            == row["observed_at"] + timedelta(days=7)
        )

        backdated_fixture = _create_fixture(conn)
        with pytest.raises(
            psycopg.Error,
            match="must not predate final lesson access granted_at",
        ):
            _insert_milestone(
                conn,
                backdated_fixture,
                idempotency_key_hash="5" * 64,
                source_quality="operator_accepted_historical",
                observed_at=backdated_fixture.granted_at - timedelta(seconds=1),
            )
