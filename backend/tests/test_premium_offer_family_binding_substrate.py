from __future__ import annotations

import json
import os
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.rows import dict_row

from backend.bootstrap import baseline_v2

from ._scratch_database import drop_scratch_database


ROOT_DIR = Path(__file__).resolve().parents[2]
BASELINE_V2_LOCK_PATH = (
    ROOT_DIR / "backend" / "supabase" / "baseline_v2_slots.lock.json"
)


@dataclass(frozen=True)
class BindingFixture:
    teacher_id: str
    actor_id: str
    family_id: str
    second_family_id: str
    third_family_id: str
    offer_id: str
    second_offer_id: str
    third_offer_id: str
    archived_offer_id: str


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
    db_name = f"aveli_pofb_{uuid4().hex[:12]}"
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
    conn.execute(
        """
        INSERT INTO app.auth_subjects (user_id, email, onboarding_state, role)
        VALUES (%s, %s, 'completed', %s)
        ON CONFLICT (user_id) DO NOTHING
        """,
        (user_id, f"{user_id}@example.test", role),
    )


def _insert_family(conn: psycopg.Connection, *, family_id: str, teacher_id: str) -> None:
    conn.execute(
        """
        INSERT INTO app.course_families (id, name, teacher_id)
        VALUES (%s, %s, %s)
        """,
        (family_id, f"family-{family_id}", teacher_id),
    )


def _insert_course(
    conn: psycopg.Connection,
    *,
    course_id: str,
    teacher_id: str,
    family_id: str,
    group_position: int,
) -> None:
    conn.execute(
        """
        INSERT INTO app.courses (
          id,
          teacher_id,
          title,
          slug,
          course_group_id,
          group_position,
          required_enrollment_source
        )
        VALUES (
          %s,
          %s,
          %s,
          %s,
          %s,
          %s,
          'purchase'
        )
        """,
        (
            course_id,
            teacher_id,
            f"premium-course-{course_id}",
            f"premium-course-{course_id}",
            family_id,
            group_position,
        ),
    )


def _insert_offer(
    conn: psycopg.Connection,
    *,
    offer_id: str,
    teacher_id: str,
    course_id: str,
    lifecycle_status: str = "active",
) -> None:
    with conn.transaction():
        conn.execute(
            """
            INSERT INTO app.special_offers (
              id,
              teacher_id,
              price_amount_cents,
              price_currency,
              product_title,
              product_description,
              product_tagline,
              lifecycle_status
            )
            VALUES (
              %s,
              %s,
              9900,
              'sek',
              'Premium family offer',
              NULL,
              NULL,
              %s
            )
            """,
            (offer_id, teacher_id, lifecycle_status),
        )
        conn.execute(
            """
            INSERT INTO app.special_offer_courses (
              special_offer_id,
              course_id,
              position
            )
            VALUES (%s, %s, 1)
            """,
            (offer_id, course_id),
        )


def _create_fixture(conn: psycopg.Connection) -> BindingFixture:
    teacher_id = str(uuid4())
    actor_id = str(uuid4())
    family_id = str(uuid4())
    second_family_id = str(uuid4())
    third_family_id = str(uuid4())
    offer_id = str(uuid4())
    second_offer_id = str(uuid4())
    third_offer_id = str(uuid4())
    archived_offer_id = str(uuid4())
    offer_course_id = str(uuid4())
    second_offer_course_id = str(uuid4())
    third_offer_course_id = str(uuid4())
    archived_offer_course_id = str(uuid4())

    _insert_auth_subject(conn, teacher_id, role="teacher")
    _insert_auth_subject(conn, actor_id, role="admin")
    for next_family_id in (family_id, second_family_id, third_family_id):
        _insert_family(conn, family_id=next_family_id, teacher_id=teacher_id)
    _insert_course(
        conn,
        course_id=offer_course_id,
        teacher_id=teacher_id,
        family_id=family_id,
        group_position=0,
    )
    _insert_course(
        conn,
        course_id=second_offer_course_id,
        teacher_id=teacher_id,
        family_id=second_family_id,
        group_position=0,
    )
    _insert_course(
        conn,
        course_id=third_offer_course_id,
        teacher_id=teacher_id,
        family_id=third_family_id,
        group_position=0,
    )
    _insert_course(
        conn,
        course_id=archived_offer_course_id,
        teacher_id=teacher_id,
        family_id=third_family_id,
        group_position=1,
    )
    _insert_offer(
        conn,
        offer_id=offer_id,
        teacher_id=teacher_id,
        course_id=offer_course_id,
    )
    _insert_offer(
        conn,
        offer_id=second_offer_id,
        teacher_id=teacher_id,
        course_id=second_offer_course_id,
    )
    _insert_offer(
        conn,
        offer_id=third_offer_id,
        teacher_id=teacher_id,
        course_id=third_offer_course_id,
    )
    _insert_offer(
        conn,
        offer_id=archived_offer_id,
        teacher_id=teacher_id,
        course_id=archived_offer_course_id,
        lifecycle_status="archived",
    )

    return BindingFixture(
        teacher_id=teacher_id,
        actor_id=actor_id,
        family_id=family_id,
        second_family_id=second_family_id,
        third_family_id=third_family_id,
        offer_id=offer_id,
        second_offer_id=second_offer_id,
        third_offer_id=third_offer_id,
        archived_offer_id=archived_offer_id,
    )


def _insert_minimal_binding(
    conn: psycopg.Connection,
    fixture: BindingFixture,
    *,
    binding_id: str | None = None,
    family_id: str | None = None,
    offer_id: str | None = None,
    idempotency_key_hash: str = "a" * 64,
) -> str:
    binding_id = binding_id or str(uuid4())
    conn.execute(
        """
        INSERT INTO app.premium_offer_family_bindings (
          id,
          course_group_id,
          special_offer_id,
          idempotency_key_hash,
          created_by_subject_id,
          updated_by_subject_id
        )
        VALUES (%s, %s, %s, %s, %s, %s)
        """,
        (
            binding_id,
            family_id or fixture.family_id,
            offer_id or fixture.offer_id,
            idempotency_key_hash,
            fixture.actor_id,
            fixture.actor_id,
        ),
    )
    return binding_id


def _insert_binding(
    conn: psycopg.Connection,
    fixture: BindingFixture,
    *,
    binding_id: str | None = None,
    family_id: str | None = None,
    offer_id: str | None = None,
    package_id: str | None = None,
    campaign_id: str | None = None,
    binding_state: str = "inactive",
    rollout_state: str = "disabled",
    family_snapshot_hash: str | None = None,
    offer_snapshot_hash: str | None = None,
    idempotency_key_hash: str = "a" * 64,
    archived_at: str | None = None,
) -> str:
    binding_id = binding_id or str(uuid4())
    conn.execute(
        """
        INSERT INTO app.premium_offer_family_bindings (
          id,
          course_group_id,
          special_offer_id,
          package_id,
          campaign_id,
          binding_state,
          rollout_state,
          family_snapshot_hash,
          offer_snapshot_hash,
          idempotency_key_hash,
          created_by_subject_id,
          updated_by_subject_id,
          archived_at
        )
        VALUES (
          %s,
          %s,
          %s,
          %s,
          %s,
          %s::app.premium_offer_family_binding_state,
          %s::app.premium_offer_family_binding_rollout_state,
          %s,
          %s,
          %s,
          %s,
          %s,
          %s::timestamptz
        )
        """,
        (
            binding_id,
            family_id or fixture.family_id,
            offer_id or fixture.offer_id,
            package_id,
            campaign_id,
            binding_state,
            rollout_state,
            family_snapshot_hash,
            offer_snapshot_hash,
            idempotency_key_hash,
            fixture.actor_id,
            fixture.actor_id,
            archived_at,
        ),
    )
    return binding_id


def _expect_db_error(
    conn: psycopg.Connection,
    query: str,
    params: tuple[object, ...] = (),
) -> None:
    with pytest.raises(psycopg.Error):
        conn.execute(query, params)


def test_premium_offer_family_binding_substrate_contract() -> None:
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)
        fixture = _create_fixture(conn)

        binding_id = _insert_minimal_binding(conn, fixture)
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT binding_state::text AS binding_state,
                       rollout_state::text AS rollout_state
                  FROM app.premium_offer_family_bindings
                 WHERE id = %s
                """,
                (binding_id,),
            )
            default_row = cur.fetchone()

        assert default_row == {
            "binding_state": "inactive",
            "rollout_state": "disabled",
        }

        _expect_db_error(
            conn,
            """
            INSERT INTO app.premium_offer_family_bindings (
              course_group_id,
              special_offer_id,
              binding_state,
              rollout_state,
              idempotency_key_hash
            )
            VALUES (
              %s,
              %s,
              'inactive',
              'dry_run',
              %s
            )
            """,
            (fixture.second_family_id, fixture.second_offer_id, "b" * 64),
        )

        _expect_db_error(
            conn,
            """
            INSERT INTO app.premium_offer_family_bindings (
              course_group_id,
              special_offer_id,
              binding_state,
              rollout_state,
              idempotency_key_hash
            )
            VALUES (
              %s,
              %s,
              'archived',
              'disabled',
              %s
            )
            """,
            (fixture.second_family_id, fixture.second_offer_id, "c" * 64),
        )

        _expect_db_error(
            conn,
            """
            INSERT INTO app.premium_offer_family_bindings (
              course_group_id,
              special_offer_id,
              binding_state,
              rollout_state,
              archived_at,
              idempotency_key_hash
            )
            VALUES (
              %s,
              %s,
              'inactive',
              'disabled',
              now(),
              %s
            )
            """,
            (fixture.second_family_id, fixture.second_offer_id, "d" * 64),
        )

        _expect_db_error(
            conn,
            """
            INSERT INTO app.premium_offer_family_bindings (
              course_group_id,
              special_offer_id,
              campaign_id,
              idempotency_key_hash
            )
            VALUES (%s, %s, %s, %s)
            """,
            (fixture.second_family_id, fixture.second_offer_id, "bad campaign!", "e" * 64),
        )

        _expect_db_error(
            conn,
            """
            INSERT INTO app.premium_offer_family_bindings (
              course_group_id,
              special_offer_id,
              family_snapshot_hash,
              idempotency_key_hash
            )
            VALUES (%s, %s, %s, %s)
            """,
            (fixture.second_family_id, fixture.second_offer_id, "A" * 64, "f" * 64),
        )

        _expect_db_error(
            conn,
            """
            INSERT INTO app.premium_offer_family_bindings (
              course_group_id,
              special_offer_id,
              package_id,
              idempotency_key_hash
            )
            VALUES (%s, %s, %s, %s)
            """,
            (
                fixture.second_family_id,
                fixture.second_offer_id,
                fixture.offer_id,
                "1" * 64,
            ),
        )

        _expect_db_error(
            conn,
            """
            INSERT INTO app.premium_offer_family_bindings (
              course_group_id,
              special_offer_id,
              idempotency_key_hash
            )
            VALUES (%s, %s, %s)
            """,
            (fixture.second_family_id, fixture.second_offer_id, "a" * 64),
        )

        _expect_db_error(
            conn,
            """
            INSERT INTO app.premium_offer_family_bindings (
              course_group_id,
              special_offer_id,
              binding_state,
              rollout_state,
              idempotency_key_hash
            )
            VALUES (
              %s,
              %s,
              'active',
              'disabled',
              %s
            )
            """,
            (fixture.second_family_id, fixture.archived_offer_id, "2" * 64),
        )


def test_premium_offer_family_binding_active_uniqueness_guards() -> None:
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)
        fixture = _create_fixture(conn)

        _insert_binding(
            conn,
            fixture,
            binding_state="active",
            rollout_state="dry_run",
            idempotency_key_hash="a" * 64,
        )

        _expect_db_error(
            conn,
            """
            INSERT INTO app.premium_offer_family_bindings (
              course_group_id,
              special_offer_id,
              binding_state,
              rollout_state,
              idempotency_key_hash
            )
            VALUES (%s, %s, 'active', 'dry_run', %s)
            """,
            (fixture.family_id, fixture.second_offer_id, "b" * 64),
        )

        _expect_db_error(
            conn,
            """
            INSERT INTO app.premium_offer_family_bindings (
              course_group_id,
              special_offer_id,
              binding_state,
              rollout_state,
              idempotency_key_hash
            )
            VALUES (%s, %s, 'active', 'dry_run', %s)
            """,
            (fixture.second_family_id, fixture.offer_id, "c" * 64),
        )

        inactive_same_family = _insert_binding(
            conn,
            fixture,
            family_id=fixture.family_id,
            offer_id=fixture.third_offer_id,
            binding_state="inactive",
            rollout_state="disabled",
            idempotency_key_hash="d" * 64,
        )
        assert inactive_same_family


def test_premium_offer_family_binding_events_are_append_only() -> None:
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)
        fixture = _create_fixture(conn)
        binding_id = _insert_minimal_binding(conn, fixture)

        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO app.premium_offer_family_binding_events (
                  binding_id,
                  event_type,
                  actor_subject_id,
                  idempotency_key_hash,
                  event_metadata
                )
                VALUES (%s, 'created', %s, %s, '{"created_by":"test"}'::jsonb)
                RETURNING event_id
                """,
                (binding_id, fixture.actor_id, "a" * 64),
            )
            event_id = cur.fetchone()[0]

        _expect_db_error(
            conn,
            """
            UPDATE app.premium_offer_family_binding_events
               SET event_metadata = '{"changed": true}'::jsonb
             WHERE event_id = %s
            """,
            (event_id,),
        )
        _expect_db_error(
            conn,
            """
            DELETE FROM app.premium_offer_family_binding_events
             WHERE event_id = %s
            """,
            (event_id,),
        )


def test_premium_offer_family_binding_access_is_fail_closed() -> None:
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT c.relname, c.relrowsecurity
                  FROM pg_class c
                  JOIN pg_namespace n ON n.oid = c.relnamespace
                 WHERE n.nspname = 'app'
                   AND c.relname IN (
                     'premium_offer_family_bindings',
                     'premium_offer_family_binding_events'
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
                     'premium_offer_family_bindings',
                     'premium_offer_family_binding_events'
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
                     'premium_offer_family_bindings',
                     'premium_offer_family_binding_events'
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
                     'premium_offer_family_bindings',
                     'premium_offer_family_binding_events'
                   )
                """
            )
            policy_count = cur.fetchone()["count"]

            cur.execute(
                """
                SELECT role_name,
                       table_name,
                       privilege_name,
                       has_table_privilege(
                         role_name,
                         'app.' || table_name,
                         privilege_name
                       ) AS allowed
                  FROM unnest(ARRAY[
                         'anon',
                         'authenticated',
                         'service_role'
                       ]) AS role_name
                 CROSS JOIN unnest(ARRAY[
                         'premium_offer_family_bindings',
                         'premium_offer_family_binding_events'
                       ]) AS table_name
                 CROSS JOIN unnest(ARRAY[
                         'SELECT',
                         'INSERT',
                         'UPDATE',
                         'DELETE'
                       ]) AS privilege_name
                 ORDER BY role_name, table_name, privilege_name
                """
            )
            privilege_matrix = {
                (
                    str(row["role_name"]),
                    str(row["table_name"]),
                    str(row["privilege_name"]),
                ): bool(row["allowed"])
                for row in cur.fetchall()
            }

        assert {str(row["relname"]): bool(row["relrowsecurity"]) for row in rls_rows} == {
            "premium_offer_family_binding_events": True,
            "premium_offer_family_bindings": True,
        }
        assert frontend_grants == []
        assert service_role_grants == {
            ("premium_offer_family_binding_events", "INSERT"),
            ("premium_offer_family_binding_events", "SELECT"),
            ("premium_offer_family_bindings", "INSERT"),
            ("premium_offer_family_bindings", "SELECT"),
            ("premium_offer_family_bindings", "UPDATE"),
        }
        assert policy_count == 0
        for role in ("anon", "authenticated"):
            for table_name in (
                "premium_offer_family_bindings",
                "premium_offer_family_binding_events",
            ):
                for privilege_name in ("SELECT", "INSERT", "UPDATE", "DELETE"):
                    assert (
                        privilege_matrix[(role, table_name, privilege_name)] is False
                    )
        assert privilege_matrix[
            ("service_role", "premium_offer_family_bindings", "SELECT")
        ]
        assert privilege_matrix[
            ("service_role", "premium_offer_family_bindings", "INSERT")
        ]
        assert privilege_matrix[
            ("service_role", "premium_offer_family_bindings", "UPDATE")
        ]
        assert not privilege_matrix[
            ("service_role", "premium_offer_family_bindings", "DELETE")
        ]
        assert privilege_matrix[
            ("service_role", "premium_offer_family_binding_events", "SELECT")
        ]
        assert privilege_matrix[
            ("service_role", "premium_offer_family_binding_events", "INSERT")
        ]
        assert not privilege_matrix[
            ("service_role", "premium_offer_family_binding_events", "UPDATE")
        ]
        assert not privilege_matrix[
            ("service_role", "premium_offer_family_binding_events", "DELETE")
        ]


def test_premium_offer_family_binding_slot_has_no_runtime_side_effect_surface() -> None:
    source = (
        ROOT_DIR
        / "backend"
        / "supabase"
        / "baseline_v2_slots"
        / "V2_0096_premium_offer_family_binding.sql"
    ).read_text(encoding="utf-8").lower()

    forbidden_tokens = {
        "insert into app.premium_offer_family_bindings",
        "insert into app.intro_completion_special_offer_eligibilities",
        "insert into app.intro_completion_special_offer_eligibility_events",
        "insert into app.home",
        "insert into app.orders",
        "insert into app.payments",
        "insert into app.memberships",
        "create policy",
    }
    present = sorted(token for token in forbidden_tokens if token in source)

    assert present == []
