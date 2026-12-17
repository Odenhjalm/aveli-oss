from __future__ import annotations

import hashlib
import json
import os
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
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
class BasisFixture:
    user_id: str
    course_id: str
    enrollment_id: str
    enrollment_granted_at: datetime
    lessons: tuple[dict[str, object], ...]

    @property
    def final_lesson_id(self) -> str:
        return str(self.lessons[-1]["lesson_id"])

    @property
    def final_lesson_position(self) -> int:
        return int(self.lessons[-1]["position"])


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
    db_name = f"aveli_intro_basis_{uuid4().hex[:12]}"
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
                f"intro-basis-{uuid4().hex[:12]}",
                str(uuid4()),
                required_enrollment_source,
                1000 if sellable else None,
                f"prod_{course_id}" if sellable else None,
                f"price_{course_id}" if sellable else None,
                sellable,
            ),
        )


def _insert_lessons(
    conn: psycopg.Connection,
    course_id: str,
    *,
    count: int,
) -> tuple[dict[str, object], ...]:
    rows: list[dict[str, object]] = []
    with conn.cursor(row_factory=dict_row) as cur:
        for position in range(1, count + 1):
            cur.execute(
                """
                INSERT INTO app.lessons (id, course_id, lesson_title, position)
                VALUES (%s, %s, %s, %s)
                RETURNING id::text AS lesson_id,
                          lesson_title,
                          position,
                          created_at
                """,
                (str(uuid4()), course_id, f"lesson-{position}", position),
            )
            rows.append(dict(cur.fetchone() or {}))
    return tuple(rows)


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
) -> BasisFixture:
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
    lessons = _insert_lessons(conn, course_id, count=3)
    _create_enrollment(
        conn,
        enrollment_id=enrollment_id,
        user_id=user_id,
        course_id=course_id,
        source=source,
        granted_at=granted_at,
    )

    return BasisFixture(
        user_id=user_id,
        course_id=course_id,
        enrollment_id=enrollment_id,
        enrollment_granted_at=granted_at,
        lessons=lessons,
    )


def _basis_shape_hash(fixture: BasisFixture) -> str:
    payload = [
        {
            "lesson_id": str(row["lesson_id"]),
            "position": int(row["position"]),
            "lesson_title": str(row["lesson_title"]),
        }
        for row in fixture.lessons
    ]
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _insert_basis(
    conn: psycopg.Connection,
    fixture: BasisFixture,
    *,
    basis_id: str | None = None,
    idempotency_key_hash: str = "a" * 64,
    course_shape_hash: str | None = None,
    user_id: str | None = None,
    intro_course_id: str | None = None,
    ordered_required_lesson_ids: list[str] | None = None,
    final_lesson_id: str | None = None,
    final_lesson_position: int | None = None,
    required_lesson_snapshot: list[dict[str, object]] | None = None,
) -> str:
    basis_id = basis_id or str(uuid4())
    final_lesson_id = final_lesson_id or fixture.final_lesson_id
    final_lesson_position = final_lesson_position or fixture.final_lesson_position
    ordered_required_lesson_ids = ordered_required_lesson_ids or [
        str(row["lesson_id"]) for row in fixture.lessons
    ]
    required_lesson_snapshot = required_lesson_snapshot or [
        {
            "lesson_id": str(row["lesson_id"]),
            "position": int(row["position"]),
            "lesson_title": str(row["lesson_title"]),
        }
        for row in fixture.lessons
    ]

    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO app.intro_enrollment_lesson_basis (
              id,
              user_id,
              intro_enrollment_id,
              intro_course_id,
              enrollment_granted_at,
              ordered_required_lesson_ids,
              final_lesson_id,
              final_lesson_position,
              final_lesson_identity_snapshot,
              required_lesson_snapshot,
              course_shape_hash,
              source_authority_version,
              basis_quality,
              idempotency_key_hash,
              source_evidence_snapshot
            )
            VALUES (
              %s,
              %s,
              %s,
              %s,
              %s,
              %s::uuid[],
              %s,
              %s,
              %s,
              %s,
              %s,
              'intro_enrollment_lesson_basis:v1',
              'runtime_enrollment',
              %s,
              %s
            )
            """,
            (
                basis_id,
                user_id or fixture.user_id,
                fixture.enrollment_id,
                intro_course_id or fixture.course_id,
                fixture.enrollment_granted_at,
                ordered_required_lesson_ids,
                final_lesson_id,
                final_lesson_position,
                Jsonb(
                    {
                        "lesson_id": final_lesson_id,
                        "position": final_lesson_position,
                    }
                ),
                Jsonb(required_lesson_snapshot),
                course_shape_hash or _basis_shape_hash(fixture),
                idempotency_key_hash,
                Jsonb({"source_table": "app.course_enrollments"}),
            ),
        )
    return basis_id


def _expect_db_error(
    conn: psycopg.Connection,
    query: str,
    params: tuple[object, ...],
) -> None:
    with pytest.raises(psycopg.Error):
        with conn.cursor() as cur:
            cur.execute(query, params)


def test_intro_enrollment_lesson_basis_substrate_contract() -> None:
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        fixture = _create_fixture(conn)
        basis_id = _insert_basis(conn, fixture)

        assert _scalar(conn, "select count(*) from app.intro_enrollment_lesson_basis") == 1

        with pytest.raises(psycopg.Error):
            _insert_basis(
                conn,
                fixture,
                idempotency_key_hash="b" * 64,
            )

        duplicate_hash = _create_fixture(conn)
        with pytest.raises(psycopg.Error):
            _insert_basis(conn, duplicate_hash, idempotency_key_hash="a" * 64)

        purchase_fixture = _create_fixture(
            conn,
            required_enrollment_source="purchase",
            source="purchase",
            sellable=True,
        )
        with pytest.raises(psycopg.Error):
            _insert_basis(
                conn,
                purchase_fixture,
                idempotency_key_hash="c" * 64,
            )

        wrong_user_fixture = _create_fixture(conn)
        with pytest.raises(psycopg.Error):
            _insert_basis(
                conn,
                wrong_user_fixture,
                user_id=fixture.user_id,
                idempotency_key_hash="d" * 64,
            )

        wrong_course_fixture = _create_fixture(conn)
        with pytest.raises(psycopg.Error):
            _insert_basis(
                conn,
                wrong_course_fixture,
                intro_course_id=fixture.course_id,
                final_lesson_id=fixture.final_lesson_id,
                final_lesson_position=fixture.final_lesson_position,
                ordered_required_lesson_ids=[
                    str(row["lesson_id"]) for row in fixture.lessons
                ],
                required_lesson_snapshot=[
                    {
                        "lesson_id": str(row["lesson_id"]),
                        "position": int(row["position"]),
                    }
                    for row in fixture.lessons
                ],
                idempotency_key_hash="e" * 64,
            )

        missing_final_fixture = _create_fixture(conn)
        with pytest.raises(psycopg.Error):
            _insert_basis(
                conn,
                missing_final_fixture,
                ordered_required_lesson_ids=[
                    str(row["lesson_id"]) for row in missing_final_fixture.lessons[:-1]
                ],
                required_lesson_snapshot=[
                    {
                        "lesson_id": str(row["lesson_id"]),
                        "position": int(row["position"]),
                    }
                    for row in missing_final_fixture.lessons[:-1]
                ],
                idempotency_key_hash="f" * 64,
            )

        bad_shape_hash_fixture = _create_fixture(conn)
        with pytest.raises(psycopg.Error):
            _insert_basis(
                conn,
                bad_shape_hash_fixture,
                course_shape_hash="bad",
                idempotency_key_hash="1" * 64,
            )

        bad_idempotency_fixture = _create_fixture(conn)
        with pytest.raises(psycopg.Error):
            _insert_basis(
                conn,
                bad_idempotency_fixture,
                idempotency_key_hash="bad",
            )

        _expect_db_error(
            conn,
            """
            UPDATE app.intro_enrollment_lesson_basis
               SET basis_quality = 'unknown'
             WHERE id = %s
            """,
            (basis_id,),
        )
        _expect_db_error(
            conn,
            "DELETE FROM app.intro_enrollment_lesson_basis WHERE id = %s",
            (basis_id,),
        )

        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO app.intro_enrollment_lesson_basis_events (
                  basis_id,
                  event_type,
                  idempotency_key_hash,
                  event_metadata
                )
                VALUES (%s, 'created', %s, %s)
                RETURNING event_id
                """,
                (basis_id, "2" * 64, Jsonb({"created_by": "test"})),
            )
            event_id = cur.fetchone()[0]

        _expect_db_error(
            conn,
            """
            UPDATE app.intro_enrollment_lesson_basis_events
               SET event_metadata = %s
             WHERE event_id = %s
            """,
            (Jsonb({"changed": True}), event_id),
        )
        _expect_db_error(
            conn,
            "DELETE FROM app.intro_enrollment_lesson_basis_events WHERE event_id = %s",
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
                     'intro_enrollment_lesson_basis',
                     'intro_enrollment_lesson_basis_events'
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
                     'intro_enrollment_lesson_basis',
                     'intro_enrollment_lesson_basis_events'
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
                     'intro_enrollment_lesson_basis',
                     'intro_enrollment_lesson_basis_events'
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
                     'intro_enrollment_lesson_basis',
                     'intro_enrollment_lesson_basis_events'
                   )
                """
            )
            policy_count = cur.fetchone()["count"]

        assert {str(row["relname"]): bool(row["relrowsecurity"]) for row in rls_rows} == {
            "intro_enrollment_lesson_basis": True,
            "intro_enrollment_lesson_basis_events": True,
        }
        assert frontend_grants == []
        assert service_role_grants == {
            ("intro_enrollment_lesson_basis", "INSERT"),
            ("intro_enrollment_lesson_basis", "SELECT"),
            ("intro_enrollment_lesson_basis_events", "INSERT"),
            ("intro_enrollment_lesson_basis_events", "SELECT"),
        }
        assert policy_count == 0
