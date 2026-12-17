from __future__ import annotations

import json
import os
from contextlib import contextmanager
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
import pytest
from fastapi.routing import APIRoute
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from backend.bootstrap import baseline_v2

from ._scratch_database import drop_scratch_database


ROOT = Path(__file__).resolve().parents[2]
DIRECT_SLOT = (
    ROOT
    / "backend"
    / "supabase"
    / "baseline_v2_slots"
    / "V2_0091_direct_access_grant_phase1.sql"
)
LOCK_PATH = ROOT / "backend" / "supabase" / "baseline_v2_slots.lock.json"


def _admin_conninfo() -> str:
    if not os.getenv("DATABASE_URL"):
        pytest.skip("DATABASE_URL is required for Direct Access Grant Phase 1 tests")
    conninfo = conninfo_to_dict(os.environ["DATABASE_URL"])
    conninfo["dbname"] = "postgres"
    return make_conninfo(**conninfo)


def _db_conninfo(db_name: str) -> str:
    conninfo = conninfo_to_dict(os.environ["DATABASE_URL"])
    conninfo["dbname"] = db_name
    return make_conninfo(**conninfo)


@contextmanager
def _baseline_v2_database():
    db_name = f"aveli_direct_grant_phase1_{uuid4().hex[:12]}"
    admin_conninfo = _admin_conninfo()
    database_conninfo = _db_conninfo(db_name)

    with psycopg.connect(admin_conninfo, autocommit=True) as admin_conn:
        admin_conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(db_name)))

    conn: psycopg.Connection | None = None
    try:
        conn = psycopg.connect(database_conninfo, autocommit=True)
        with conn.transaction():
            baseline_v2._ensure_local_substrate(conn)
            for path in baseline_v2._slot_paths():
                conn.execute(path.read_text(encoding="utf-8"))
        yield conn
    finally:
        if conn is not None:
            conn.close()
        drop_scratch_database(admin_conninfo, db_name)


def _insert_subject(
    conn: psycopg.Connection,
    user_id: UUID,
    *,
    role: str = "learner",
    email: str | None = None,
) -> None:
    conn.execute(
        """
        insert into app.auth_subjects (
          user_id,
          email,
          role,
          onboarding_state
        )
        values (
          %s::uuid,
          %s,
          %s::app.auth_subject_role,
          'completed'::app.onboarding_state
        )
        """,
        (user_id, email, role),
    )


def _insert_course(
    conn: psycopg.Connection,
    course_id: UUID,
    *,
    teacher_id: UUID,
    group_id: UUID,
    group_position: int,
    required_source: str,
    slug: str,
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
          required_enrollment_source
        )
        values (
          %s::uuid,
          %s::uuid,
          %s,
          %s,
          %s::uuid,
          %s,
          %s::app.course_enrollment_source
        )
        """,
        (
            course_id,
            teacher_id,
            f"Course {slug}",
            slug,
            group_id,
            group_position,
            required_source,
        ),
    )


def _insert_lesson(
    conn: psycopg.Connection,
    lesson_id: UUID,
    *,
    course_id: UUID,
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
        values (
          %s::uuid,
          %s::uuid,
          %s,
          %s
        )
        """,
        (lesson_id, course_id, f"Lesson {position}", position),
    )


def _scalar(conn: psycopg.Connection, query: str, params: tuple = ()) -> object:
    row = conn.execute(query, params).fetchone()
    assert row is not None
    return row[0]


def _authority_table_counts(conn: psycopg.Connection) -> dict[str, int]:
    tables = {
        "invitations": "app.invitations",
        "invitation_course_grants": "app.invitation_course_grants",
        "billing_logs": "app.billing_logs",
        "orders": "app.orders",
        "payments": "app.payments",
    }
    return {
        name: int(_scalar(conn, f"select count(*) from {table}"))
        for name, table in tables.items()
    }


def _expect_database_error(
    conn: psycopg.Connection,
    query: str,
    params: tuple,
    message: str,
) -> None:
    with pytest.raises(psycopg.Error) as exc_info:
        conn.execute(query, params)
    assert message in str(exc_info.value)


def test_phase1_slot_declares_isolated_schema_writers_and_no_runtime_surface() -> None:
    source = DIRECT_SLOT.read_text(encoding="utf-8").lower()
    lock = json.loads(LOCK_PATH.read_text(encoding="utf-8"))

    slot = next(entry for entry in lock["slots"] if entry["filename"] == DIRECT_SLOT.name)
    assert slot["slot"] == 91
    assert slot["post_counts"]["tables"] == 86
    assert slot["post_counts"]["functions"] == 100

    required_tokens = {
        "alter type app.membership_source add value if not exists 'teacher_manual_grant'",
        "alter type app.course_enrollment_source add value if not exists 'teacher_manual_grant'",
        "courses_required_enrollment_source_not_teacher_manual_grant_check",
        "memberships_teacher_manual_grant_expires_at_check",
        "create table if not exists app.direct_access_grant_audit_events",
        "create or replace function app.canonical_create_teacher_grant_membership",
        "create or replace function app.canonical_create_teacher_grant_course_enrollment",
        "'teacher_manual_grant'::app.membership_source",
        "'teacher_manual_grant'::app.course_enrollment_source",
        "'teacher_manual_grant_initial_unlock'",
        "perform app.canonical_grant_initial_enrollment_lesson_access",
        "revoke all on table app.direct_access_grant_audit_events",
        "from public, anon, authenticated",
        "grant select, insert on table app.direct_access_grant_audit_events",
        "to service_role",
    }
    missing = sorted(token for token in required_tokens if token not in source)
    assert missing == []

    forbidden_tokens = {
        "insert into app.invitations",
        "insert into app.invitation_course_grants",
        "insert into app.billing_logs",
        "insert into app.orders",
        "insert into app.payments",
        "create policy",
        "current_subject_has_enrollment_lesson_access",
    }
    present = sorted(token for token in forbidden_tokens if token in source)
    assert present == []


def test_phase3_exposes_only_ratified_backend_invocation_surface() -> None:
    app_dir = ROOT / "backend" / "app"
    writer_callers = [
        path.relative_to(app_dir).as_posix()
        for path in app_dir.rglob("*.py")
        if "canonical_create_teacher_grant" in path.read_text(
            encoding="utf-8"
        ).lower()
    ]
    from app.main import app

    mounted_routes = {
        (method, route.path)
        for route in app.routes
        if isinstance(route, APIRoute)
        for method in sorted((route.methods or set()) - {"HEAD", "OPTIONS"})
    }
    direct_repository_source = (
        ROOT / "backend" / "app" / "repositories" / "direct_access_grants.py"
    ).read_text(encoding="utf-8").lower()

    assert writer_callers == ["repositories/direct_access_grants.py"]
    assert ("POST", "/studio/direct-access-grants") in mounted_routes
    assert "insert into app.invitations" not in direct_repository_source
    assert "insert into app.invitation_course_grants" not in direct_repository_source
    assert "insert into app.billing_logs" not in direct_repository_source
    assert "insert into app.orders" not in direct_repository_source
    assert "insert into app.payments" not in direct_repository_source


def test_teacher_grant_membership_writer_isolated_behaviors() -> None:
    teacher_id = UUID("11111111-1111-4111-8111-111111111111")
    target_id = UUID("22222222-2222-4222-8222-222222222222")
    active_target_id = UUID("22222222-2222-4222-8222-222222222223")
    active_provider_target_id = UUID("22222222-2222-4222-8222-222222222224")
    expired_provider_target_id = UUID("22222222-2222-4222-8222-222222222225")
    expired_target_id = UUID("22222222-2222-4222-8222-222222222226")
    created_membership_id = UUID("33333333-3333-4333-8333-333333333331")
    active_membership_id = UUID("33333333-3333-4333-8333-333333333332")
    active_provider_membership_id = UUID("33333333-3333-4333-8333-333333333333")
    expired_provider_membership_id = UUID("33333333-3333-4333-8333-333333333334")
    expired_membership_id = UUID("33333333-3333-4333-8333-333333333335")
    effective_at = "2026-06-04 10:00:00+00"

    with _baseline_v2_database() as conn:
        for user_id, role in (
            (teacher_id, "teacher"),
            (target_id, "learner"),
            (active_target_id, "learner"),
            (active_provider_target_id, "learner"),
            (expired_provider_target_id, "learner"),
            (expired_target_id, "learner"),
        ):
            _insert_subject(conn, user_id, role=role)

        before_counts = _authority_table_counts(conn)

        created = conn.execute(
            """
            select
              membership_id,
              user_id,
              status::text,
              source::text,
              effective_at,
              expires_at,
              provider,
              provider_customer_id,
              provider_subscription_id
            from app.canonical_create_teacher_grant_membership(
              %s::uuid,
              %s::uuid,
              %s::uuid,
              30,
              %s::timestamptz
            )
            """,
            (created_membership_id, teacher_id, target_id, effective_at),
        ).fetchone()
        assert created is not None
        assert created[0] == created_membership_id
        assert created[1] == target_id
        assert created[2] == "active"
        assert created[3] == "teacher_manual_grant"
        assert created[6:] == (None, None, None)

        conn.execute(
            """
            insert into app.memberships (
              membership_id,
              user_id,
              status,
              source,
              effective_at,
              expires_at
            )
            values (
              %s::uuid,
              %s::uuid,
              'active'::app.membership_status,
              'coupon'::app.membership_source,
              %s::timestamptz,
              %s::timestamptz + interval '20 days'
            )
            """,
            (active_membership_id, active_target_id, effective_at, effective_at),
        )
        active_noop = conn.execute(
            """
            select membership_id, source::text, expires_at
            from app.canonical_create_teacher_grant_membership(
              gen_random_uuid(),
              %s::uuid,
              %s::uuid,
              90,
              %s::timestamptz
            )
            """,
            (teacher_id, active_target_id, effective_at),
        ).fetchone()
        assert active_noop is not None
        assert active_noop[0] == active_membership_id
        assert active_noop[1] == "coupon"

        conn.execute(
            """
            insert into app.memberships (
              membership_id,
              user_id,
              status,
              source,
              effective_at,
              expires_at,
              provider,
              provider_customer_id,
              provider_subscription_id
            )
            values (
              %s::uuid,
              %s::uuid,
              'active'::app.membership_status,
              'purchase'::app.membership_source,
              %s::timestamptz,
              %s::timestamptz + interval '20 days',
              'stripe',
              'cus_active',
              'sub_active'
            )
            """,
            (
                active_provider_membership_id,
                active_provider_target_id,
                effective_at,
                effective_at,
            ),
        )
        active_provider_noop = conn.execute(
            """
            select membership_id, source::text, provider, provider_subscription_id
            from app.canonical_create_teacher_grant_membership(
              gen_random_uuid(),
              %s::uuid,
              %s::uuid,
              90,
              %s::timestamptz
            )
            """,
            (teacher_id, active_provider_target_id, effective_at),
        ).fetchone()
        assert active_provider_noop == (
            active_provider_membership_id,
            "purchase",
            "stripe",
            "sub_active",
        )

        conn.execute(
            """
            insert into app.memberships (
              membership_id,
              user_id,
              status,
              source,
              effective_at,
              expires_at,
              provider,
              provider_customer_id,
              provider_subscription_id
            )
            values (
              %s::uuid,
              %s::uuid,
              'expired'::app.membership_status,
              'purchase'::app.membership_source,
              %s::timestamptz - interval '60 days',
              %s::timestamptz - interval '30 days',
              'stripe',
              'cus_expired',
              'sub_expired'
            )
            """,
            (
                expired_provider_membership_id,
                expired_provider_target_id,
                effective_at,
                effective_at,
            ),
        )
        _expect_database_error(
            conn,
            """
            select *
            from app.canonical_create_teacher_grant_membership(
              gen_random_uuid(),
              %s::uuid,
              %s::uuid,
              30,
              %s::timestamptz
            )
            """,
            (teacher_id, expired_provider_target_id, effective_at),
            "expired provider-backed membership cannot be overwritten",
        )

        conn.execute(
            """
            insert into app.memberships (
              membership_id,
              user_id,
              status,
              source,
              effective_at,
              expires_at
            )
            values (
              %s::uuid,
              %s::uuid,
              'expired'::app.membership_status,
              'coupon'::app.membership_source,
              %s::timestamptz - interval '60 days',
              %s::timestamptz - interval '30 days'
            )
            """,
            (expired_membership_id, expired_target_id, effective_at, effective_at),
        )
        reactivated = conn.execute(
            """
            select
              membership_id,
              status::text,
              source::text,
              provider,
              provider_customer_id,
              provider_subscription_id
            from app.canonical_create_teacher_grant_membership(
              gen_random_uuid(),
              %s::uuid,
              %s::uuid,
              45,
              %s::timestamptz
            )
            """,
            (teacher_id, expired_target_id, effective_at),
        ).fetchone()
        assert reactivated == (
            expired_membership_id,
            "active",
            "teacher_manual_grant",
            None,
            None,
            None,
        )

        _expect_database_error(
            conn,
            """
            select *
            from app.canonical_create_teacher_grant_membership(
              gen_random_uuid(),
              %s::uuid,
              gen_random_uuid(),
              30,
              %s::timestamptz
            )
            """,
            (teacher_id, effective_at),
            "requires existing target user",
        )

        assert _authority_table_counts(conn) == before_counts


def test_teacher_grant_course_enrollment_writer_isolated_behaviors() -> None:
    teacher_id = UUID("11111111-1111-4111-8111-111111111121")
    other_teacher_id = UUID("11111111-1111-4111-8111-111111111122")
    target_id = UUID("22222222-2222-4222-8222-222222222231")
    existing_target_id = UUID("22222222-2222-4222-8222-222222222232")
    purchase_course_id = UUID("44444444-4444-4444-8444-444444444441")
    intro_course_id = UUID("44444444-4444-4444-8444-444444444442")
    other_course_id = UUID("44444444-4444-4444-8444-444444444443")
    group_id = UUID("55555555-5555-4555-8555-555555555551")
    other_group_id = UUID("55555555-5555-4555-8555-555555555552")
    enrollment_id = UUID("66666666-6666-4666-8666-666666666661")
    existing_purchase_enrollment_id = UUID("66666666-6666-4666-8666-666666666662")
    granted_at = "2026-06-04 12:00:00+00"
    lessons = [
        UUID("77777777-7777-4777-8777-777777777771"),
        UUID("77777777-7777-4777-8777-777777777772"),
        UUID("77777777-7777-4777-8777-777777777773"),
    ]

    with _baseline_v2_database() as conn:
        for user_id, role in (
            (teacher_id, "teacher"),
            (other_teacher_id, "teacher"),
            (target_id, "learner"),
            (existing_target_id, "learner"),
        ):
            _insert_subject(conn, user_id, role=role)

        _insert_course(
            conn,
            purchase_course_id,
            teacher_id=teacher_id,
            group_id=group_id,
            group_position=0,
            required_source="purchase",
            slug="direct-phase1-purchase",
        )
        _insert_course(
            conn,
            intro_course_id,
            teacher_id=teacher_id,
            group_id=group_id,
            group_position=1,
            required_source="intro",
            slug="direct-phase1-intro",
        )
        _insert_course(
            conn,
            other_course_id,
            teacher_id=other_teacher_id,
            group_id=other_group_id,
            group_position=0,
            required_source="purchase",
            slug="direct-phase1-other",
        )
        for position, lesson_id in enumerate(lessons, start=1):
            _insert_lesson(conn, lesson_id, course_id=purchase_course_id, position=position)

        before_counts = _authority_table_counts(conn)

        created = conn.execute(
            """
            select
              id,
              user_id,
              course_id,
              source::text,
              current_unlock_position
            from app.canonical_create_teacher_grant_course_enrollment(
              %s::uuid,
              %s::uuid,
              %s::uuid,
              %s::uuid,
              %s::timestamptz
            )
            """,
            (enrollment_id, teacher_id, target_id, purchase_course_id, granted_at),
        ).fetchone()
        assert created == (
            enrollment_id,
            target_id,
            purchase_course_id,
            "teacher_manual_grant",
            3,
        )
        assert (
            _scalar(
                conn,
                """
                select count(*)
                from app.enrollment_lesson_access
                where user_id = %s::uuid
                  and course_id = %s::uuid
                  and grant_source = 'teacher_manual_grant_initial_unlock'
                """,
                (target_id, purchase_course_id),
            )
            == 3
        )

        existing_noop = conn.execute(
            """
            select id, source::text
            from app.canonical_create_teacher_grant_course_enrollment(
              gen_random_uuid(),
              %s::uuid,
              %s::uuid,
              %s::uuid,
              %s::timestamptz
            )
            """,
            (teacher_id, target_id, purchase_course_id, granted_at),
        ).fetchone()
        assert existing_noop == (enrollment_id, "teacher_manual_grant")
        assert (
            _scalar(
                conn,
                """
                select count(*)
                from app.course_enrollments
                where user_id = %s::uuid
                  and course_id = %s::uuid
                """,
                (target_id, purchase_course_id),
            )
            == 1
        )

        conn.execute(
            """
            select *
            from app.canonical_create_course_enrollment(
              %s::uuid,
              %s::uuid,
              %s::uuid,
              'purchase'::app.course_enrollment_source,
              %s::timestamptz
            )
            """,
            (
                existing_purchase_enrollment_id,
                existing_target_id,
                purchase_course_id,
                granted_at,
            ),
        )
        purchase_existing_noop = conn.execute(
            """
            select id, source::text
            from app.canonical_create_teacher_grant_course_enrollment(
              gen_random_uuid(),
              %s::uuid,
              %s::uuid,
              %s::uuid,
              %s::timestamptz
            )
            """,
            (teacher_id, existing_target_id, purchase_course_id, granted_at),
        ).fetchone()
        assert purchase_existing_noop == (existing_purchase_enrollment_id, "purchase")
        assert (
            _scalar(
                conn,
                """
                select count(*)
                from app.enrollment_lesson_access
                where user_id = %s::uuid
                  and course_id = %s::uuid
                  and grant_source = 'teacher_manual_grant_initial_unlock'
                """,
                (existing_target_id, purchase_course_id),
            )
            == 0
        )

        _expect_database_error(
            conn,
            """
            select *
            from app.canonical_create_teacher_grant_course_enrollment(
              gen_random_uuid(),
              %s::uuid,
              %s::uuid,
              %s::uuid,
              %s::timestamptz
            )
            """,
            (teacher_id, target_id, other_course_id, granted_at),
            "requires teacher-owned course",
        )
        _expect_database_error(
            conn,
            """
            select *
            from app.canonical_create_teacher_grant_course_enrollment(
              gen_random_uuid(),
              %s::uuid,
              %s::uuid,
              %s::uuid,
              %s::timestamptz
            )
            """,
            (teacher_id, target_id, intro_course_id, granted_at),
            "require purchase-classified courses",
        )

        assert _authority_table_counts(conn) == before_counts


def test_direct_access_grant_audit_table_is_append_only_and_evidence_only() -> None:
    teacher_id = UUID("11111111-1111-4111-8111-111111111131")
    target_id = UUID("22222222-2222-4222-8222-222222222241")
    request_id = UUID("88888888-8888-4888-8888-888888888881")
    event_id = UUID("99999999-9999-4999-8999-999999999991")
    course_id = UUID("44444444-4444-4444-8444-444444444451")
    family_id = UUID("55555555-5555-4555-8555-555555555561")

    with _baseline_v2_database() as conn:
        _insert_subject(
            conn,
            teacher_id,
            role="teacher",
            email="teacher.phase1@example.test",
        )
        _insert_subject(
            conn,
            target_id,
            role="learner",
            email="learner.phase1@example.test",
        )

        before_counts = _authority_table_counts(conn)

        inserted = conn.execute(
            """
            insert into app.direct_access_grant_audit_events (
              event_id,
              request_id,
              actor_teacher_user_id,
              target_user_id,
              requested_email,
              requested_course_ids,
              requested_course_family_ids,
              expanded_course_ids,
              membership_duration_days,
              reason,
              note,
              membership_result,
              course_result,
              outcome
            )
            values (
              %s::uuid,
              %s::uuid,
              %s::uuid,
              %s::uuid,
              'learner.phase1@example.test',
              array[%s::uuid],
              array[%s::uuid],
              array[%s::uuid],
              30,
              'manual support correction',
              'phase 1 audit substrate test',
              '{"action":"created"}'::jsonb,
              '{"created_course_ids":["44444444-4444-4444-8444-444444444451"]}'::jsonb,
              'succeeded'
            )
            returning
              event_id,
              request_id,
              actor_teacher_user_id,
              target_user_id,
              requested_course_ids,
              requested_course_family_ids,
              expanded_course_ids,
              membership_duration_days,
              reason,
              outcome
            """,
            (
                event_id,
                request_id,
                teacher_id,
                target_id,
                course_id,
                family_id,
                course_id,
            ),
        ).fetchone()
        assert inserted == (
            event_id,
            request_id,
            teacher_id,
            target_id,
            [course_id],
            [family_id],
            [course_id],
            30,
            "manual support correction",
            "succeeded",
        )

        _expect_database_error(
            conn,
            """
            update app.direct_access_grant_audit_events
            set reason = 'changed'
            where event_id = %s::uuid
            """,
            (event_id,),
            "append-only audit evidence",
        )
        _expect_database_error(
            conn,
            """
            delete from app.direct_access_grant_audit_events
            where event_id = %s::uuid
            """,
            (event_id,),
            "append-only audit evidence",
        )

        assert _authority_table_counts(conn) == before_counts
