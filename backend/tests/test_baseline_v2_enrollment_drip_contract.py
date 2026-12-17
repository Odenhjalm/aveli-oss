from __future__ import annotations

import json
import os
from contextlib import contextmanager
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


pytestmark = pytest.mark.anyio("asyncio")


BACKEND_DIR = Path(__file__).resolve().parents[1]
ROOT_DIR = BACKEND_DIR.parent
BASELINE_V2_LOCK_PATH = BACKEND_DIR / "supabase" / "baseline_v2_slots.lock.json"


def _baseline_v2_slot_paths(*, max_slot: int | None = None) -> list[Path]:
    lock = json.loads(BASELINE_V2_LOCK_PATH.read_text(encoding="utf-8"))
    return [
        ROOT_DIR / entry["path"]
        for entry in lock["slots"]
        if max_slot is None or int(entry["slot"]) <= max_slot
    ]


def _phase_1_2_slot_path() -> Path:
    return (
        ROOT_DIR
        / "backend"
        / "supabase"
        / "baseline_v2_slots"
        / "V2_0084_enrollment_lesson_access_substrate.sql"
    )


def _phase_4_5_slot_path() -> Path:
    return (
        ROOT_DIR
        / "backend"
        / "supabase"
        / "baseline_v2_slots"
        / "V2_0086_enrollment_lesson_access_drip_dual_write.sql"
    )


def _catchup_reconciliation_slot_path() -> Path:
    return (
        ROOT_DIR
        / "backend"
        / "supabase"
        / "baseline_v2_slots"
        / "V2_0087_enrollment_lesson_access_catchup_reconciliation.sql"
    )


def _phase_6_rls_slot_path() -> Path:
    return (
        ROOT_DIR
        / "backend"
        / "supabase"
        / "baseline_v2_slots"
        / "V2_0088_identity_lesson_access_rls_cutover.sql"
    )


def _direct_access_runtime_alignment_slot_path() -> Path:
    return (
        ROOT_DIR
        / "backend"
        / "supabase"
        / "baseline_v2_slots"
        / "V2_0092_direct_access_grant_runtime_alignment.sql"
    )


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
    db_name = f"aveli_baseline_v2_{uuid4().hex[:12]}"
    admin_conninfo = _admin_conninfo()
    database_conninfo = _db_conninfo(db_name)

    with psycopg.connect(admin_conninfo, autocommit=True) as admin_conn:
        admin_conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(db_name)))

    try:
        with psycopg.connect(database_conninfo, autocommit=True) as conn:
            yield conn
    finally:
        drop_scratch_database(admin_conninfo, db_name)


def _apply_baseline_v2_slots(
    conn: psycopg.Connection,
    *,
    max_slot: int | None = None,
) -> None:
    baseline_v2._ensure_local_substrate(conn)
    with conn.cursor() as cur:
        for path in _baseline_v2_slot_paths(max_slot=max_slot):
            cur.execute(path.read_text(encoding="utf-8"))


def _apply_locked_historical_fixture_slots(
    conn: psycopg.Connection,
    *,
    min_slot: int = 1,
    max_slot: int | None = None,
) -> None:
    """Replay booked SQL around a debt fixture that must predate LC01.

    The fixture is created on 179; only 180 through the current locked terminal
    are then applied. No current access guard or enrollment cursor is bypassed.
    """
    lock = json.loads(BASELINE_V2_LOCK_PATH.read_text(encoding="utf-8"))
    terminal = int(lock["slots"][-1]["slot"]) if max_slot is None else max_slot
    assert 1 <= min_slot <= terminal
    entries = [
        entry for entry in lock["slots"]
        if min_slot <= int(entry["slot"]) <= terminal
    ]
    assert [int(entry["slot"]) for entry in entries] == list(range(min_slot, terminal + 1))
    paths = [ROOT_DIR / entry["path"] for entry in entries]
    for entry, path in zip(entries, paths, strict=True):
        assert baseline_v2._sha256_lf(path) == entry["sha256"], path
    if min_slot == 1:
        baseline_v2._ensure_local_substrate(conn)
    with conn.cursor() as cur:
        for path in paths:
            cur.execute(path.read_text(encoding="utf-8"))


def _apply_phase_1_2_slot(conn: psycopg.Connection) -> None:
    with conn.cursor() as cur:
        cur.execute(_phase_1_2_slot_path().read_text(encoding="utf-8"))


def _apply_phase_4_5_slot(conn: psycopg.Connection) -> None:
    with conn.cursor() as cur:
        cur.execute(_phase_4_5_slot_path().read_text(encoding="utf-8"))


def _apply_catchup_reconciliation_slot(conn: psycopg.Connection) -> None:
    with conn.cursor() as cur:
        cur.execute(_catchup_reconciliation_slot_path().read_text(encoding="utf-8"))


def _apply_phase_6_rls_slot(conn: psycopg.Connection) -> None:
    with conn.cursor() as cur:
        cur.execute(_phase_6_rls_slot_path().read_text(encoding="utf-8"))


def _apply_direct_access_runtime_alignment_slot(conn: psycopg.Connection) -> None:
    with conn.cursor() as cur:
        cur.execute(_direct_access_runtime_alignment_slot_path().read_text(encoding="utf-8"))


def _scalar(conn: psycopg.Connection, query: str, params: tuple[object, ...] = ()) -> object:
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
    slug: str,
    group_position: int,
    required_enrollment_source: str,
    drip_enabled: bool,
    drip_interval_days: int | None,
    sellable: bool,
    teacher_id: str | None = None,
) -> str:
    if teacher_id is None:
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
              %s,
              %s,
              'public',
              true,
              %s,
              %s,
              %s,
              %s,
              %s,
              %s,
              NULL
            )
            """,
            (
                course_id,
                teacher_id,
                f"title-{slug}",
                slug,
                str(uuid4()),
                group_position,
                required_enrollment_source,
                1000 if sellable else None,
                f"prod_{course_id}" if sellable else None,
                f"price_{course_id}" if sellable else None,
                sellable,
                drip_enabled,
                drip_interval_days,
            ),
        )
    return teacher_id


def _insert_lessons(conn: psycopg.Connection, course_id: str, count: int) -> None:
    with conn.cursor() as cur:
        for position in range(1, count + 1):
            cur.execute(
                """
                INSERT INTO app.lessons (id, course_id, lesson_title, position)
                VALUES (%s, %s, %s, %s)
                """,
                (str(uuid4()), course_id, f"lesson-{position}", position),
            )


def _insert_lesson_at_position(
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


def _insert_lesson_content_and_media(
    conn: psycopg.Connection,
    *,
    lesson_id: str,
    content_markdown: str,
) -> dict[str, str]:
    media_asset_id = str(uuid4())
    lesson_media_id = str(uuid4())
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO app.lesson_contents (lesson_id, content_markdown)
            VALUES (%s, %s)
            """,
            (lesson_id, content_markdown),
        )
        cur.execute(
            """
            INSERT INTO app.media_assets (
              id,
              media_type,
              purpose,
              original_object_path,
              ingest_format,
              playback_object_path,
              playback_format,
              state
            )
            VALUES (
              %s,
              'audio'::app.media_type,
              'lesson_media'::app.media_purpose,
              %s,
              'mp3',
              %s,
              'mp3',
              'ready'::app.media_state
            )
            """,
            (
                media_asset_id,
                f"media/{media_asset_id}/original.mp3",
                f"media/{media_asset_id}/playback.mp3",
            ),
        )
        cur.execute(
            """
            INSERT INTO app.lesson_media (
              id,
              lesson_id,
              media_asset_id,
              position
            )
            VALUES (%s, %s, %s, 1)
            """,
            (lesson_media_id, lesson_id, media_asset_id),
        )
    return {
        "lesson_media_id": lesson_media_id,
        "media_asset_id": media_asset_id,
    }


@contextmanager
def _authenticated_cursor(conn: psycopg.Connection, user_id: str):
    current_user = str(_scalar(conn, "select current_user"))
    already_member = bool(
        _scalar(conn, "select pg_has_role(current_user, 'authenticated', 'usage')")
    )
    if not already_member:
        with conn.cursor() as cur:
            cur.execute(
                sql.SQL("GRANT authenticated TO {}").format(
                    sql.Identifier(current_user)
                )
            )

    try:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute("SET LOCAL ROLE authenticated")
                cur.execute(
                    "SELECT set_config('request.jwt.claim.sub', %s, true)",
                    (user_id,),
                )
                cur.execute(
                    "SELECT set_config('request.jwt.claim.role', 'authenticated', true)"
                )
                yield cur
    finally:
        if not already_member:
            with conn.cursor() as cur:
                cur.execute(
                    sql.SQL("REVOKE authenticated FROM {}").format(
                        sql.Identifier(current_user)
                    )
                )


def _authenticated_count(
    conn: psycopg.Connection,
    *,
    user_id: str,
    query: str,
    params: tuple[object, ...],
) -> int:
    with _authenticated_cursor(conn, user_id) as cur:
        cur.execute(query, params)
        row = cur.fetchone()
    return int(row[0] if row else 0)


def _lesson_rows(conn: psycopg.Connection, course_id: str) -> list[dict[str, object]]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT id, position
            FROM app.lessons
            WHERE course_id = %s
            ORDER BY position, id
            """,
            (course_id,),
        )
        return [dict(row) for row in cur.fetchall()]


def _enrollment_lesson_access_rows(
    conn: psycopg.Connection,
    *,
    user_id: str,
    course_id: str,
) -> list[dict[str, object]]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            select
              ela.lesson_id,
              ela.granted_at,
              ela.grant_source,
              l.position
            from app.enrollment_lesson_access as ela
            join app.lessons as l
              on l.id = ela.lesson_id
             and l.course_id = ela.course_id
            where ela.user_id = %s
              and ela.course_id = %s
            order by l.position, ela.lesson_id
            """,
            (user_id, course_id),
        )
        return [dict(row) for row in cur.fetchall()]


def _missing_enrollment_lesson_access_rows(conn: psycopg.Connection) -> int:
    value = _scalar(
        conn,
        """
        select count(*) as missing_access_rows
        from (
          select ce.user_id, ce.course_id, l.id as lesson_id
          from app.course_enrollments ce
          join app.lessons l on l.course_id = ce.course_id
          where l.position <= ce.current_unlock_position
          except
          select user_id, course_id, lesson_id
          from app.enrollment_lesson_access
        ) missing
        """,
    )
    return int(value or 0)


def _table_count(conn: psycopg.Connection, table_name: str) -> int:
    value = _scalar(conn, f"select count(*) from {table_name}")
    return int(value or 0)


def _configure_custom_drip(
    conn: psycopg.Connection,
    *,
    course_id: str,
    offsets_by_position: dict[int, int],
) -> None:
    lessons = _lesson_rows(conn, course_id)
    lesson_positions = {int(lesson["position"]) for lesson in lessons}
    assert lesson_positions == set(offsets_by_position)

    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE app.courses
                   SET drip_enabled = false,
                       drip_interval_days = NULL
                 WHERE id = %s
                """,
                (course_id,),
            )
            cur.execute(
                """
                INSERT INTO app.course_custom_drip_configs (course_id)
                VALUES (%s)
                """,
                (course_id,),
            )
            for lesson in lessons:
                cur.execute(
                    """
                    INSERT INTO app.course_custom_drip_lesson_offsets (
                      course_id,
                      lesson_id,
                      unlock_offset_days
                    )
                    VALUES (%s, %s, %s)
                    """,
                    (
                        course_id,
                        str(lesson["id"]),
                        offsets_by_position[int(lesson["position"])],
                    ),
                )


def _create_enrollment(
    conn: psycopg.Connection,
    *,
    enrollment_id: str,
    user_id: str,
    course_id: str,
    source: str,
    granted_at: datetime,
) -> dict[str, object]:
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
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT ce.*
            FROM app.canonical_create_course_enrollment(%s, %s, %s, %s, %s) AS ce
            """,
            (enrollment_id, user_id, course_id, source, granted_at),
        )
        row = cur.fetchone()
    assert row is not None
    return dict(row)


def _insert_intro_transition_milestone(
    conn: psycopg.Connection,
    *,
    enrollment: dict[str, object],
    source_quality: str = "enrollment_initial_unlock",
    idempotency_key_hash: str | None = None,
    window_started_at: datetime | None = None,
    window_ends_at: datetime | None = None,
) -> str:
    user_id = str(enrollment["user_id"])
    course_id = str(enrollment["course_id"])
    enrollment_id = str(enrollment["id"])
    granted_at = enrollment["granted_at"]
    assert isinstance(granted_at, datetime)
    window_started_at = window_started_at or granted_at
    window_ends_at = window_ends_at or window_started_at + timedelta(days=7)
    lessons = _lesson_rows(conn, course_id)
    assert lessons
    final_lesson = lessons[-1]
    final_lesson_id = str(final_lesson["id"])
    final_lesson_position = int(final_lesson["position"])
    idempotency_key_hash = idempotency_key_hash or (uuid4().hex + uuid4().hex)

    with conn.cursor() as cur:
        cur.execute(
            """
            insert into app.intro_transition_milestones (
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
            values (
              %s,
              %s,
              %s,
              %s,
              %s,
              %s,
              %s,
              %s,
              'intro_transition_milestone:v1',
              'enrollment_initial_unlock_dual_write',
              %s::app.intro_transition_milestone_source_quality,
              %s,
              %s,
              %s,
              %s,
              %s
            )
            """,
            (
                str(uuid4()),
                user_id,
                enrollment_id,
                course_id,
                final_lesson_id,
                final_lesson_position,
                Jsonb(
                    {
                        "lesson_id": final_lesson_id,
                        "position": final_lesson_position,
                    }
                ),
                Jsonb(
                    [
                        {
                            "lesson_id": str(lesson["id"]),
                            "position": int(lesson["position"]),
                        }
                        for lesson in lessons
                    ]
                ),
                source_quality,
                granted_at,
                window_started_at,
                window_ends_at,
                idempotency_key_hash,
                Jsonb(
                    {
                        "source_authority": "intro_transition_milestone",
                        "intro_enrollment_id": enrollment_id,
                        "intro_course_id": course_id,
                    }
                ),
            ),
        )
    return idempotency_key_hash


def _insert_intro_course_fixture(
    conn: psycopg.Connection,
    *,
    slug: str,
    lesson_count: int = 2,
    drip_enabled: bool = False,
    drip_interval_days: int | None = None,
    teacher_id: str | None = None,
) -> str:
    course_id = str(uuid4())
    _insert_course(
        conn,
        course_id=course_id,
        slug=slug,
        group_position=0,
        required_enrollment_source="intro",
        drip_enabled=drip_enabled,
        drip_interval_days=drip_interval_days,
        sellable=False,
        teacher_id=teacher_id,
    )
    _insert_lessons(conn, course_id, count=lesson_count)
    return course_id


def _insert_enrollment_for_runtime_source_test(
    conn: psycopg.Connection,
    *,
    enrollment_id: str,
    user_id: str,
    course_id: str,
    source: str,
    granted_at: datetime,
    current_unlock_position: int,
) -> None:
    _insert_auth_subject(conn, user_id, role="learner")
    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute(
                "select set_config('app.canonical_enrollment_function_context', 'on', true)"
            )
            cur.execute(
                """
                insert into app.course_enrollments (
                  id,
                  user_id,
                  course_id,
                  source,
                  granted_at,
                  drip_started_at,
                  current_unlock_position
                )
                values (
                  %s,
                  %s,
                  %s,
                  %s::app.course_enrollment_source,
                  %s,
                  %s,
                  %s
                )
                """,
                (
                    enrollment_id,
                    user_id,
                    course_id,
                    source,
                    granted_at,
                    granted_at,
                    current_unlock_position,
                ),
            )
            cur.execute(
                "select set_config('app.canonical_enrollment_function_context', 'off', true)"
            )


def _insert_enrollment_lesson_access(
    conn: psycopg.Connection,
    *,
    user_id: str,
    course_id: str,
    lesson_id: str,
    granted_at: datetime,
    grant_source: str,
) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            insert into app.enrollment_lesson_access (
              user_id,
              course_id,
              lesson_id,
              granted_at,
              grant_source
            )
            values (%s, %s, %s, %s, %s)
            """,
            (user_id, course_id, lesson_id, granted_at, grant_source),
        )


def _insert_invitation_with_course_grant(
    conn: psycopg.Connection,
    *,
    invitation_id: str,
    teacher_id: str,
    course_id: str,
    recipient_email: str = "learner@example.test",
) -> None:
    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute(
                """
                insert into app.invitations (
                  id,
                  token_hash,
                  issuing_teacher_id,
                  recipient_email_normalized,
                  status,
                  token_expires_at
                )
                values (%s, %s, %s, %s, 'active', %s)
                """,
                (
                    invitation_id,
                    f"token-{invitation_id}",
                    teacher_id,
                    recipient_email,
                    datetime(2030, 1, 1, tzinfo=timezone.utc),
                ),
            )
            cur.execute(
                """
                insert into app.invitation_course_grants (invitation_id, course_id)
                values (%s, %s)
                """,
                (invitation_id, course_id),
            )


def _create_invitation_course_enrollment(
    conn: psycopg.Connection,
    *,
    enrollment_id: str,
    invitation_id: str,
    learner_id: str,
    course_id: str,
    granted_at: datetime,
) -> dict[str, object]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            select ce.*
            from app.canonical_create_invitation_course_enrollment(
              %s,
              %s,
              %s,
              %s,
              %s
            ) as ce
            """,
            (enrollment_id, invitation_id, learner_id, course_id, granted_at),
        )
        enrollment = cur.fetchone()
    assert enrollment is not None
    return dict(enrollment)


def _repair_initial_enrollment_lesson_access(
    conn: psycopg.Connection,
    *,
    enrollment_ids: list[str],
    execute: bool,
    repair_batch_id: str | None = None,
    operator_identifier: str = "pytest-repair-operator",
    reason: str = "pytest-historical-initial-access-repair",
    actor_subject_id: str | None = None,
) -> list[dict[str, object]]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            select *
            from app.canonical_repair_initial_enrollment_lesson_access(
              %s::uuid[],
              %s,
              %s::uuid,
              %s,
              %s,
              %s::uuid
            )
            order by enrollment_id
            """,
            (
                enrollment_ids,
                execute,
                repair_batch_id,
                operator_identifier,
                reason,
                actor_subject_id,
            ),
        )
        return [dict(row) for row in cur.fetchall()]


def _repair_no_drip_late_added_lesson_access(
    conn: psycopg.Connection,
    *,
    enrollment_ids: list[str],
    execute: bool,
    repair_batch_id: str | None = None,
    operator_identifier: str = "pytest-no-drip-late-added-repair-operator",
    reason: str = "pytest-historical-no-drip-late-added-repair",
    actor_subject_id: str | None = None,
    expected_preview_hashes: dict[str, str] | None = None,
) -> list[dict[str, object]]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            select *
            from app.canonical_repair_no_drip_late_added_lesson_access(
              %s::uuid[],
              %s,
              %s::uuid,
              %s,
              %s,
              %s::uuid,
              %s::jsonb
            )
            order by enrollment_id
            """,
            (
                enrollment_ids,
                execute,
                repair_batch_id,
                operator_identifier,
                reason,
                actor_subject_id,
                Jsonb(expected_preview_hashes)
                if expected_preview_hashes is not None
                else None,
            ),
        )
        return [dict(row) for row in cur.fetchall()]


def _delete_enrollment_lesson_access_for_positions(
    conn: psycopg.Connection,
    *,
    user_id: str,
    course_id: str,
    positions: list[int],
) -> list[str]:
    with conn.cursor() as cur:
        cur.execute(
            """
            select id::text
            from app.lessons
            where course_id = %s
              and position = any(%s::integer[])
            order by position, id
            """,
            (course_id, positions),
        )
        lesson_ids = [str(row[0]) for row in cur.fetchall()]
        assert len(lesson_ids) == len(positions)

        cur.execute(
            """
            delete from app.enrollment_lesson_access
            where user_id = %s
              and course_id = %s
              and lesson_id = any(%s::uuid[])
            """,
            (user_id, course_id, lesson_ids),
        )
    return lesson_ids


def _enrollment_lesson_access_repair_events(
    conn: psycopg.Connection,
) -> list[dict[str, object]]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            select *
            from app.enrollment_lesson_access_repair_events
            order by created_at, id
            """
        )
        return [dict(row) for row in cur.fetchall()]


def _no_drip_late_added_lesson_access_repair_events(
    conn: psycopg.Connection,
) -> list[dict[str, object]]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            select *
            from app.no_drip_late_added_lesson_access_repair_events
            order by created_at, id
            """
        )
        return [dict(row) for row in cur.fetchall()]


def _current_unlock_position(conn: psycopg.Connection, *, enrollment_id: str) -> int:
    value = _scalar(
        conn,
        """
        select current_unlock_position
        from app.course_enrollments
        where id = %s
        """,
        (enrollment_id,),
    )
    assert value is not None
    return int(value)


def _advance_enrollment(
    conn: psycopg.Connection,
    *,
    enrollment_id: str,
    evaluated_at: datetime,
) -> dict[str, object]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT *
            FROM app.canonical_worker_advance_course_enrollment_drip(%s, %s)
            """,
            (enrollment_id, evaluated_at),
        )
        row = cur.fetchone()
    assert row is not None
    return dict(row)


def _grant_due_lesson_access_rows(
    conn: psycopg.Connection,
    *,
    enrollment_id: str,
    evaluated_at: datetime,
) -> list[dict[str, object]]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT *
            FROM app.canonical_worker_grant_due_enrollment_lesson_access(%s, %s)
            ORDER BY due_at ASC, lesson_position ASC, lesson_id ASC
            """,
            (enrollment_id, evaluated_at),
        )
        return [dict(row) for row in cur.fetchall()]


def _next_unlock_at(
    conn: psycopg.Connection,
    *,
    user_id: str,
    course_id: str,
    drip_started_at: datetime,
    window_start_at: datetime,
) -> datetime | None:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT app.compute_enrollment_next_lesson_unlock_at(%s, %s, %s, %s)
            """,
            (user_id, course_id, drip_started_at, window_start_at),
        )
        row = cur.fetchone()
    assert row is not None
    return row[0]


def _identity_true_ordinal_false_rows(conn: psycopg.Connection) -> int:
    value = _scalar(
        conn,
        """
        select count(*)
        from app.enrollment_lesson_access ela
        join app.lessons l
          on l.id = ela.lesson_id
         and l.course_id = ela.course_id
        join app.course_enrollments ce
          on ce.user_id = ela.user_id
         and ce.course_id = ela.course_id
        where l.position > ce.current_unlock_position
        """,
    )
    return int(value or 0)


async def test_enrollment_lesson_access_substrate_schema_exists():
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        assert _scalar(
            conn, "select to_regclass('app.enrollment_lesson_access')::text"
        ) in {"enrollment_lesson_access", "app.enrollment_lesson_access"}

        with conn.cursor() as cur:
            cur.execute(
                """
                select column_name, is_nullable, data_type
                from information_schema.columns
                where table_schema = 'app'
                  and table_name = 'enrollment_lesson_access'
                order by ordinal_position
                """
            )
            columns = cur.fetchall()
            cur.execute(
                """
                select conname, contype, pg_get_constraintdef(oid, true)
                from pg_constraint
                where conrelid = 'app.enrollment_lesson_access'::regclass
                order by conname
                """
            )
            constraints = {row[0]: (row[1], row[2]) for row in cur.fetchall()}
            cur.execute(
                """
                select indexname, indexdef
                from pg_indexes
                where schemaname = 'app'
                  and tablename = 'enrollment_lesson_access'
                order by indexname
                """
            )
            indexes = {row[0]: row[1] for row in cur.fetchall()}

        assert columns == [
            ("user_id", "NO", "uuid"),
            ("course_id", "NO", "uuid"),
            ("lesson_id", "NO", "uuid"),
            ("granted_at", "NO", "timestamp with time zone"),
            ("grant_source", "NO", "text"),
        ]
        assert constraints["enrollment_lesson_access_pkey"] == (
            "p",
            "PRIMARY KEY (user_id, course_id, lesson_id)",
        )
        assert constraints["enrollment_lesson_access_enrollment_fkey"] == (
            "f",
            "FOREIGN KEY (user_id, course_id) REFERENCES app.course_enrollments(user_id, course_id) ON DELETE CASCADE",
        )
        assert constraints["enrollment_lesson_access_lesson_course_fkey"] == (
            "f",
            "FOREIGN KEY (lesson_id, course_id) REFERENCES app.lessons(id, course_id) ON DELETE CASCADE",
        )
        assert constraints["enrollment_lesson_access_grant_source_not_blank_check"] == (
            "c",
            "CHECK (btrim(grant_source) <> ''::text)",
        )
        assert "lesson_id, user_id" in indexes[
            "enrollment_lesson_access_lesson_user_idx"
        ]
        assert "user_id, course_id, granted_at" in indexes[
            "enrollment_lesson_access_user_course_granted_idx"
        ]


async def test_enrollment_lesson_access_backfill_is_idempotent_and_preserves_history():
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn, max_slot=83)

        user_id = str(uuid4())
        granted_at = datetime(2026, 1, 1, tzinfo=timezone.utc)

        drip_course_id = str(uuid4())
        full_course_id = str(uuid4())

        _insert_course(
            conn,
            course_id=drip_course_id,
            slug="identity-access-drip",
            group_position=0,
            required_enrollment_source="intro",
            drip_enabled=True,
            drip_interval_days=7,
            sellable=False,
        )
        _insert_lessons(conn, drip_course_id, count=3)

        _insert_course(
            conn,
            course_id=full_course_id,
            slug="identity-access-full",
            group_position=0,
            required_enrollment_source="purchase",
            drip_enabled=False,
            drip_interval_days=None,
            sellable=True,
        )
        _insert_lessons(conn, full_course_id, count=2)

        drip_enrollment = _create_enrollment(
            conn,
            enrollment_id=str(uuid4()),
            user_id=user_id,
            course_id=drip_course_id,
            source="intro",
            granted_at=granted_at,
        )
        full_enrollment = _create_enrollment(
            conn,
            enrollment_id=str(uuid4()),
            user_id=user_id,
            course_id=full_course_id,
            source="purchase",
            granted_at=granted_at,
        )
        assert drip_enrollment["current_unlock_position"] == 1
        assert full_enrollment["current_unlock_position"] == 2

        drip_lesson_id = str(_lesson_rows(conn, drip_course_id)[0]["id"])
        full_lesson_id = str(_lesson_rows(conn, full_course_id)[0]["id"])

        with conn.cursor() as cur:
            cur.execute(
                """
                insert into app.lesson_completions (
                  user_id,
                  course_id,
                  lesson_id,
                  completion_source
                )
                values (%s, %s, %s, 'manual')
                """,
                (user_id, drip_course_id, drip_lesson_id),
            )
            cur.execute(
                """
                insert into app.learner_continue_learning_state (
                  user_id,
                  course_id,
                  lesson_id
                )
                values (%s, %s, %s)
                """,
                (user_id, full_course_id, full_lesson_id),
            )

        assert (
            _scalar(conn, "select to_regclass('app.enrollment_lesson_access')::text")
            is None
        )
        assert _table_count(conn, "app.lesson_completions") == 1
        assert _table_count(conn, "app.learner_continue_learning_state") == 1

        _apply_phase_1_2_slot(conn)

        assert _table_count(conn, "app.enrollment_lesson_access") == 3
        assert _missing_enrollment_lesson_access_rows(conn) == 0
        assert _table_count(conn, "app.lesson_completions") == 1
        assert _table_count(conn, "app.learner_continue_learning_state") == 1

        with conn.cursor() as cur:
            cur.execute(
                """
                select count(*)
                from app.enrollment_lesson_access
                where grant_source = 'legacy_current_unlock_position_backfill'
                  and granted_at = %s
                """,
                (granted_at,),
            )
            assert cur.fetchone()[0] == 3

        _apply_phase_1_2_slot(conn)

        assert _table_count(conn, "app.enrollment_lesson_access") == 3
        assert _missing_enrollment_lesson_access_rows(conn) == 0
        assert _table_count(conn, "app.lesson_completions") == 1
        assert _table_count(conn, "app.learner_continue_learning_state") == 1


async def test_enrollment_lesson_access_catchup_reconciles_pre_drip_dual_write_drift():
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn, max_slot=85)

        course_id = str(uuid4())
        user_id = str(uuid4())
        granted_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
        evaluated_at = granted_at + timedelta(days=10)
        _insert_course(
            conn,
            course_id=course_id,
            slug="drip-catchup-reconciliation",
            group_position=0,
            required_enrollment_source="purchase",
            drip_enabled=True,
            drip_interval_days=2,
            sellable=True,
        )
        _insert_lessons(conn, course_id, count=4)

        enrollment = _create_enrollment(
            conn,
            enrollment_id=str(uuid4()),
            user_id=user_id,
            course_id=course_id,
            source="purchase",
            granted_at=granted_at,
        )
        assert enrollment["current_unlock_position"] == 1

        access_before = _enrollment_lesson_access_rows(
            conn,
            user_id=user_id,
            course_id=course_id,
        )
        assert [int(row["position"]) for row in access_before] == [1]
        assert access_before[0]["grant_source"] == "enrollment_initial_unlock_dual_write"
        assert access_before[0]["granted_at"] == granted_at

        drifted = _advance_enrollment(
            conn,
            enrollment_id=str(enrollment["id"]),
            evaluated_at=evaluated_at,
        )
        assert drifted["current_unlock_position"] == 4
        assert [
            int(row["position"])
            for row in _enrollment_lesson_access_rows(
                conn,
                user_id=user_id,
                course_id=course_id,
            )
        ] == [1]
        assert _missing_enrollment_lesson_access_rows(conn) == 3

        _apply_phase_4_5_slot(conn)
        assert _missing_enrollment_lesson_access_rows(conn) == 3

        _apply_catchup_reconciliation_slot(conn)

        access_after = _enrollment_lesson_access_rows(
            conn,
            user_id=user_id,
            course_id=course_id,
        )
        assert [int(row["position"]) for row in access_after] == [1, 2, 3, 4]
        assert access_after[0] == access_before[0]
        assert [row["grant_source"] for row in access_after[1:]] == [
            "current_unlock_position_catchup_reconciliation",
            "current_unlock_position_catchup_reconciliation",
            "current_unlock_position_catchup_reconciliation",
        ]
        assert _missing_enrollment_lesson_access_rows(conn) == 0

        _apply_catchup_reconciliation_slot(conn)

        assert _enrollment_lesson_access_rows(
            conn,
            user_id=user_id,
            course_id=course_id,
        ) == access_after
        assert _missing_enrollment_lesson_access_rows(conn) == 0


async def test_identity_lesson_access_rls_controls_protected_content_and_media():
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn, max_slot=87)
        _apply_phase_6_rls_slot(conn)

        course_id = str(uuid4())
        learner_id = str(uuid4())
        other_learner_id = str(uuid4())
        granted_at = datetime(2026, 1, 1, tzinfo=timezone.utc)

        _insert_course(
            conn,
            course_id=course_id,
            slug="identity-rls-cutover",
            group_position=0,
            required_enrollment_source="purchase",
            drip_enabled=True,
            drip_interval_days=7,
            sellable=True,
        )
        _insert_lessons(conn, course_id, count=2)
        lessons = _lesson_rows(conn, course_id)
        lesson_1_id = str(lessons[0]["id"])
        lesson_2_id = str(lessons[1]["id"])
        lesson_1_media = _insert_lesson_content_and_media(
            conn,
            lesson_id=lesson_1_id,
            content_markdown="lesson one",
        )
        lesson_2_media = _insert_lesson_content_and_media(
            conn,
            lesson_id=lesson_2_id,
            content_markdown="lesson two",
        )

        enrollment = _create_enrollment(
            conn,
            enrollment_id=str(uuid4()),
            user_id=learner_id,
            course_id=course_id,
            source="purchase",
            granted_at=granted_at,
        )
        _insert_auth_subject(conn, other_learner_id, role="learner")

        assert enrollment["current_unlock_position"] == 1
        assert [
            int(row["position"])
            for row in _enrollment_lesson_access_rows(
                conn,
                user_id=learner_id,
                course_id=course_id,
            )
        ] == [1]

        content_query = (
            "SELECT count(*) FROM app.lesson_contents WHERE lesson_id = %s"
        )
        media_query = "SELECT count(*) FROM app.lesson_media WHERE lesson_id = %s"
        asset_query = "SELECT count(*) FROM app.media_assets WHERE id = %s"

        assert (
            _authenticated_count(
                conn,
                user_id=learner_id,
                query=content_query,
                params=(lesson_1_id,),
            )
            == 1
        )
        assert (
            _authenticated_count(
                conn,
                user_id=learner_id,
                query=media_query,
                params=(lesson_1_id,),
            )
            == 1
        )
        assert (
            _authenticated_count(
                conn,
                user_id=learner_id,
                query=asset_query,
                params=(lesson_1_media["media_asset_id"],),
            )
            == 1
        )

        assert (
            _authenticated_count(
                conn,
                user_id=learner_id,
                query=content_query,
                params=(lesson_2_id,),
            )
            == 0
        )
        assert (
            _authenticated_count(
                conn,
                user_id=learner_id,
                query=media_query,
                params=(lesson_2_id,),
            )
            == 0
        )
        assert (
            _authenticated_count(
                conn,
                user_id=learner_id,
                query=asset_query,
                params=(lesson_2_media["media_asset_id"],),
            )
            == 0
        )

        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO app.enrollment_lesson_access (
                  user_id,
                  course_id,
                  lesson_id,
                  granted_at,
                  grant_source
                )
                VALUES (
                  %s,
                  %s,
                  %s,
                  %s,
                  'synthetic_identity_true_ordinal_false_rls_test'
                )
                """,
                (learner_id, course_id, lesson_2_id, granted_at),
            )

        assert (
            _authenticated_count(
                conn,
                user_id=learner_id,
                query=content_query,
                params=(lesson_2_id,),
            )
            == 1
        )
        assert (
            _authenticated_count(
                conn,
                user_id=learner_id,
                query=media_query,
                params=(lesson_2_id,),
            )
            == 1
        )
        assert (
            _authenticated_count(
                conn,
                user_id=learner_id,
                query=asset_query,
                params=(lesson_2_media["media_asset_id"],),
            )
            == 1
        )

        with conn.cursor() as cur:
            cur.execute(
                """
                DELETE FROM app.enrollment_lesson_access
                WHERE user_id = %s
                  AND course_id = %s
                  AND lesson_id = %s
                """,
                (learner_id, course_id, lesson_1_id),
            )

        assert (
            _authenticated_count(
                conn,
                user_id=learner_id,
                query=content_query,
                params=(lesson_1_id,),
            )
            == 0
        )
        assert (
            _authenticated_count(
                conn,
                user_id=learner_id,
                query=media_query,
                params=(lesson_1_id,),
            )
            == 0
        )
        assert (
            _authenticated_count(
                conn,
                user_id=learner_id,
                query=asset_query,
                params=(lesson_1_media["media_asset_id"],),
            )
            == 0
        )

        with _authenticated_cursor(conn, other_learner_id) as cur:
            cur.execute(
                "SELECT app.current_subject_has_enrollment_lesson_access(%s)",
                (lesson_2_id,),
            )
            assert cur.fetchone()[0] is False

        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            with _authenticated_cursor(conn, learner_id) as cur:
                cur.execute("SELECT count(*) FROM app.enrollment_lesson_access")


async def test_direct_access_grant_runtime_alignment_allows_teacher_manual_purchase_only():
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn, max_slot=91)
        _apply_direct_access_runtime_alignment_slot(conn)

        learner_id = str(uuid4())
        granted_at = datetime(2026, 1, 1, tzinfo=timezone.utc)

        purchase_course_id = str(uuid4())
        intro_course_id = str(uuid4())
        _insert_course(
            conn,
            course_id=purchase_course_id,
            slug="teacher-manual-purchase-rls",
            group_position=0,
            required_enrollment_source="purchase",
            drip_enabled=False,
            drip_interval_days=None,
            sellable=True,
        )
        _insert_course(
            conn,
            course_id=intro_course_id,
            slug="teacher-manual-intro-rls",
            group_position=0,
            required_enrollment_source="intro",
            drip_enabled=False,
            drip_interval_days=None,
            sellable=False,
        )
        _insert_lessons(conn, purchase_course_id, count=1)
        _insert_lessons(conn, intro_course_id, count=1)
        purchase_lesson_id = str(_lesson_rows(conn, purchase_course_id)[0]["id"])
        intro_lesson_id = str(_lesson_rows(conn, intro_course_id)[0]["id"])
        purchase_media = _insert_lesson_content_and_media(
            conn,
            lesson_id=purchase_lesson_id,
            content_markdown="teacher manual purchase",
        )
        intro_media = _insert_lesson_content_and_media(
            conn,
            lesson_id=intro_lesson_id,
            content_markdown="teacher manual intro",
        )

        _insert_enrollment_for_runtime_source_test(
            conn,
            enrollment_id=str(uuid4()),
            user_id=learner_id,
            course_id=purchase_course_id,
            source="teacher_manual_grant",
            granted_at=granted_at,
            current_unlock_position=1,
        )
        _insert_enrollment_lesson_access(
            conn,
            user_id=learner_id,
            course_id=purchase_course_id,
            lesson_id=purchase_lesson_id,
            granted_at=granted_at,
            grant_source="teacher_manual_grant_initial_unlock",
        )
        _insert_enrollment_for_runtime_source_test(
            conn,
            enrollment_id=str(uuid4()),
            user_id=learner_id,
            course_id=intro_course_id,
            source="teacher_manual_grant",
            granted_at=granted_at,
            current_unlock_position=1,
        )
        _insert_enrollment_lesson_access(
            conn,
            user_id=learner_id,
            course_id=intro_course_id,
            lesson_id=intro_lesson_id,
            granted_at=granted_at,
            grant_source="teacher_manual_grant_initial_unlock",
        )

        content_query = "select count(*) from app.lesson_contents where lesson_id = %s"
        media_query = "select count(*) from app.lesson_media where lesson_id = %s"
        asset_query = "select count(*) from app.media_assets where id = %s"

        assert (
            _authenticated_count(
                conn,
                user_id=learner_id,
                query=content_query,
                params=(purchase_lesson_id,),
            )
            == 1
        )
        assert (
            _authenticated_count(
                conn,
                user_id=learner_id,
                query=media_query,
                params=(purchase_lesson_id,),
            )
            == 1
        )
        assert (
            _authenticated_count(
                conn,
                user_id=learner_id,
                query=asset_query,
                params=(purchase_media["media_asset_id"],),
            )
            == 1
        )

        assert (
            _authenticated_count(
                conn,
                user_id=learner_id,
                query=content_query,
                params=(intro_lesson_id,),
            )
            == 0
        )
        assert (
            _authenticated_count(
                conn,
                user_id=learner_id,
                query=media_query,
                params=(intro_lesson_id,),
            )
            == 0
        )
        assert (
            _authenticated_count(
                conn,
                user_id=learner_id,
                query=asset_query,
                params=(intro_media["media_asset_id"],),
            )
            == 0
        )

        with _authenticated_cursor(conn, learner_id) as cur:
            cur.execute(
                "select app.current_subject_has_enrollment_lesson_access(%s)",
                (intro_lesson_id,),
            )
            assert cur.fetchone()[0] is False


async def test_enrollment_initialization_uses_required_source_authority():
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        user_id = str(uuid4())
        granted_at = datetime(2026, 1, 1, tzinfo=timezone.utc)

        intro_course_id = str(uuid4())
        paid_course_id = str(uuid4())

        _insert_course(
            conn,
            course_id=intro_course_id,
            slug="intro-drip",
            group_position=0,
            required_enrollment_source="intro",
            drip_enabled=True,
            drip_interval_days=7,
            sellable=False,
        )
        _insert_lessons(conn, intro_course_id, count=3)

        _insert_course(
            conn,
            course_id=paid_course_id,
            slug="paid-full-unlock",
            group_position=0,
            required_enrollment_source="purchase",
            drip_enabled=False,
            drip_interval_days=None,
            sellable=True,
        )
        _insert_lessons(conn, paid_course_id, count=4)

        intro = _create_enrollment(
            conn,
            enrollment_id=str(uuid4()),
            user_id=user_id,
            course_id=intro_course_id,
            source="intro",
            granted_at=granted_at,
        )
        paid = _create_enrollment(
            conn,
            enrollment_id=str(uuid4()),
            user_id=user_id,
            course_id=paid_course_id,
            source="purchase",
            granted_at=granted_at,
        )

        assert intro["current_unlock_position"] == 1
        assert paid["current_unlock_position"] == 4

        intro_access = _enrollment_lesson_access_rows(
            conn,
            user_id=user_id,
            course_id=intro_course_id,
        )
        paid_access = _enrollment_lesson_access_rows(
            conn,
            user_id=user_id,
            course_id=paid_course_id,
        )

        assert [row["position"] for row in intro_access] == [1]
        assert [row["position"] for row in paid_access] == [1, 2, 3, 4]
        assert {row["grant_source"] for row in intro_access + paid_access} == {
            "enrollment_initial_unlock_dual_write"
        }
        assert {row["granted_at"] for row in intro_access + paid_access} == {
            granted_at
        }
        assert _missing_enrollment_lesson_access_rows(conn) == 0

        duplicate_paid = _create_enrollment(
            conn,
            enrollment_id=str(uuid4()),
            user_id=user_id,
            course_id=paid_course_id,
            source="purchase",
            granted_at=granted_at + timedelta(days=1),
        )

        assert duplicate_paid["id"] == paid["id"]
        assert duplicate_paid["current_unlock_position"] == 4
        assert _enrollment_lesson_access_rows(
            conn,
            user_id=user_id,
            course_id=paid_course_id,
        ) == paid_access
        assert _missing_enrollment_lesson_access_rows(conn) == 0
        assert _table_count(conn, "app.lesson_completions") == 0
        assert _table_count(conn, "app.learner_continue_learning_state") == 0


async def test_intro_reselection_active_transition_window_appends_without_completion_rows():
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        user_id = str(uuid4())
        granted_at = datetime(2026, 6, 1, tzinfo=timezone.utc)
        first_course_id = _insert_intro_course_fixture(
            conn,
            slug="transition-window-active-one",
        )
        second_course_id = _insert_intro_course_fixture(
            conn,
            slug="transition-window-active-two",
        )

        first_enrollment = _create_enrollment(
            conn,
            enrollment_id=str(uuid4()),
            user_id=user_id,
            course_id=first_course_id,
            source="intro",
            granted_at=granted_at,
        )
        first_access_before = _enrollment_lesson_access_rows(
            conn,
            user_id=user_id,
            course_id=first_course_id,
        )
        _insert_intro_transition_milestone(conn, enrollment=first_enrollment)

        second_enrollment = _create_enrollment(
            conn,
            enrollment_id=str(uuid4()),
            user_id=user_id,
            course_id=second_course_id,
            source="intro",
            granted_at=granted_at + timedelta(days=1),
        )

        assert str(second_enrollment["course_id"]) == second_course_id
        assert _table_count(conn, "app.lesson_completions") == 0
        assert _table_count(conn, "app.course_enrollments") == 2
        assert (
            _scalar(
                conn,
                """
                select count(*)
                from app.course_enrollments
                where id = %s::uuid
                  and user_id = %s::uuid
                  and course_id = %s::uuid
                  and source = 'intro'::app.course_enrollment_source
                """,
                (str(first_enrollment["id"]), user_id, first_course_id),
            )
            == 1
        )
        assert (
            _enrollment_lesson_access_rows(
                conn,
                user_id=user_id,
                course_id=first_course_id,
            )
            == first_access_before
        )
        assert len(
            _enrollment_lesson_access_rows(
                conn,
                user_id=user_id,
                course_id=second_course_id,
            )
        ) == len(_lesson_rows(conn, second_course_id))


async def test_intro_reselection_uses_any_active_retained_intro_transition_window():
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        user_id = str(uuid4())
        first_granted_at = datetime(2026, 6, 1, tzinfo=timezone.utc)
        second_granted_at = first_granted_at + timedelta(days=6)
        third_granted_at = first_granted_at + timedelta(days=8)
        first_course_id = _insert_intro_course_fixture(
            conn,
            slug="transition-window-retained-old-one",
        )
        second_course_id = _insert_intro_course_fixture(
            conn,
            slug="transition-window-retained-current-two",
        )
        third_course_id = _insert_intro_course_fixture(
            conn,
            slug="transition-window-retained-next-three",
        )

        first_enrollment = _create_enrollment(
            conn,
            enrollment_id=str(uuid4()),
            user_id=user_id,
            course_id=first_course_id,
            source="intro",
            granted_at=first_granted_at,
        )
        _insert_intro_transition_milestone(conn, enrollment=first_enrollment)
        first_access_before = _enrollment_lesson_access_rows(
            conn,
            user_id=user_id,
            course_id=first_course_id,
        )

        second_enrollment = _create_enrollment(
            conn,
            enrollment_id=str(uuid4()),
            user_id=user_id,
            course_id=second_course_id,
            source="intro",
            granted_at=second_granted_at,
        )
        _insert_intro_transition_milestone(conn, enrollment=second_enrollment)

        third_enrollment = _create_enrollment(
            conn,
            enrollment_id=str(uuid4()),
            user_id=user_id,
            course_id=third_course_id,
            source="intro",
            granted_at=third_granted_at,
        )

        assert str(third_enrollment["course_id"]) == third_course_id
        assert _table_count(conn, "app.course_enrollments") == 3
        assert _table_count(conn, "app.lesson_completions") == 0
        assert (
            _enrollment_lesson_access_rows(
                conn,
                user_id=user_id,
                course_id=first_course_id,
            )
            == first_access_before
        )


async def test_intro_reselection_no_longer_consults_the_transition_window():
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        user_id = str(uuid4())
        granted_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
        first_course_id = _insert_intro_course_fixture(
            conn,
            slug="reselect-no-window-first",
            lesson_count=2,
            drip_enabled=True,
            drip_interval_days=1,
        )
        second_course_id = _insert_intro_course_fixture(
            conn,
            slug="reselect-no-window-second",
        )

        first_enrollment_id = str(uuid4())
        _create_enrollment(
            conn,
            enrollment_id=first_enrollment_id,
            user_id=user_id,
            course_id=first_course_id,
            source="intro",
            granted_at=granted_at,
        )
        with conn.cursor() as cur:
            cur.execute(
                """
                select count(*)
                from app.canonical_worker_grant_due_enrollment_lesson_access(%s, %s)
                """,
                (first_enrollment_id, granted_at + timedelta(days=60)),
            )
            cur.fetchone()
            cur.execute(
                """
                select count(*) from app.intro_transition_milestones
                where intro_enrollment_id = %s
                """,
                (first_enrollment_id,),
            )
            assert cur.fetchone()[0] == 0, "seed must carry no window at all"

        # A year later, with no milestone and therefore no window.
        _create_enrollment(
            conn,
            enrollment_id=str(uuid4()),
            user_id=user_id,
            course_id=second_course_id,
            source="intro",
            granted_at=granted_at + timedelta(days=365),
        )
        assert _table_count(conn, "app.course_enrollments") == 2


async def test_intro_reselection_preserves_pre_final_drip_lock():
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        user_id = str(uuid4())
        granted_at = datetime(2026, 6, 1, tzinfo=timezone.utc)
        teacher_id = str(uuid4())
        _insert_auth_subject(conn, teacher_id, role="teacher")
        drip_course_id = _insert_intro_course_fixture(
            conn,
            slug="transition-window-drip-locked",
            lesson_count=3,
            drip_enabled=True,
            drip_interval_days=7,
            teacher_id=teacher_id,
        )
        second_course_id = _insert_intro_course_fixture(
            conn,
            slug="transition-window-drip-second",
            teacher_id=teacher_id,
        )

        _create_enrollment(
            conn,
            enrollment_id=str(uuid4()),
            user_id=user_id,
            course_id=drip_course_id,
            source="intro",
            granted_at=granted_at,
        )

        with pytest.raises(psycopg.Error) as excinfo:
            _create_enrollment(
                conn,
                enrollment_id=str(uuid4()),
                user_id=user_id,
                course_id=second_course_id,
                source="intro",
                granted_at=granted_at + timedelta(days=1),
            )

        assert "incomplete drip" in str(excinfo.value)
        assert _table_count(conn, "app.course_enrollments") == 1


async def test_intro_reselection_preserves_duplicate_same_course_block():
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        user_id = str(uuid4())
        granted_at = datetime(2026, 6, 1, tzinfo=timezone.utc)
        course_id = _insert_intro_course_fixture(
            conn,
            slug="transition-window-duplicate",
        )

        _create_enrollment(
            conn,
            enrollment_id=str(uuid4()),
            user_id=user_id,
            course_id=course_id,
            source="intro",
            granted_at=granted_at,
        )

        with pytest.raises(psycopg.Error) as excinfo:
            _create_enrollment(
                conn,
                enrollment_id=str(uuid4()),
                user_id=user_id,
                course_id=course_id,
                source="intro",
                granted_at=granted_at + timedelta(days=1),
            )

        assert "already has an intro enrollment" in str(excinfo.value)
        assert _table_count(conn, "app.course_enrollments") == 1


async def test_invitation_enrollment_writer_definition_calls_initial_access_helper():
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn, max_slot=100)

        slot_100_function_definition = str(
            _scalar(
                conn,
                """
                select pg_get_functiondef(p.oid)
                from pg_proc as p
                join pg_namespace as n
                  on n.oid = p.pronamespace
                where n.nspname = 'app'
                  and p.proname = 'canonical_create_invitation_course_enrollment'
                """,
            )
            or ""
        )

        assert "perform app.canonical_grant_initial_enrollment_lesson_access" not in (
            slot_100_function_definition
        )

        with conn.cursor() as cur:
            for path in _baseline_v2_slot_paths()[100:]:
                cur.execute(path.read_text(encoding="utf-8"))

        function_definition = str(
            _scalar(
                conn,
                """
                select pg_get_functiondef(p.oid)
                from pg_proc as p
                join pg_namespace as n
                  on n.oid = p.pronamespace
                where n.nspname = 'app'
                  and p.proname = 'canonical_create_invitation_course_enrollment'
                """,
            )
            or ""
        )

        assert "perform app.canonical_grant_initial_enrollment_lesson_access" in (
            function_definition
        )
        assert "'enrollment_initial_unlock_dual_write'" in function_definition


async def test_invitation_no_drip_enrollment_dual_writes_all_initial_lesson_access_rows():
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        invitation_id = str(uuid4())
        learner_id = str(uuid4())
        course_id = str(uuid4())
        enrollment_id = str(uuid4())
        granted_at = datetime(2026, 1, 1, tzinfo=timezone.utc)

        teacher_id = _insert_course(
            conn,
            course_id=course_id,
            slug="invitation-dual-write",
            group_position=0,
            required_enrollment_source="purchase",
            drip_enabled=False,
            drip_interval_days=None,
            sellable=True,
        )
        _insert_lessons(conn, course_id, count=18)
        _insert_auth_subject(conn, learner_id, role="learner")
        _insert_invitation_with_course_grant(
            conn,
            invitation_id=invitation_id,
            teacher_id=teacher_id,
            course_id=course_id,
        )

        enrollment = _create_invitation_course_enrollment(
            conn,
            enrollment_id=enrollment_id,
            invitation_id=invitation_id,
            learner_id=learner_id,
            course_id=course_id,
            granted_at=granted_at,
        )

        assert str(enrollment["id"]) == enrollment_id
        assert enrollment["source"] == "invitation"
        assert enrollment["current_unlock_position"] == 18
        assert _table_count(conn, "app.course_enrollments") == 1

        access = _enrollment_lesson_access_rows(
            conn,
            user_id=learner_id,
            course_id=course_id,
        )
        assert [row["position"] for row in access] == list(range(1, 19))
        assert {row["grant_source"] for row in access} == {
            "enrollment_initial_unlock_dual_write"
        }
        assert {row["granted_at"] for row in access} == {granted_at}
        assert _missing_enrollment_lesson_access_rows(conn) == 0

        duplicate = _create_invitation_course_enrollment(
            conn,
            enrollment_id=str(uuid4()),
            invitation_id=invitation_id,
            learner_id=learner_id,
            course_id=course_id,
            granted_at=granted_at + timedelta(days=1),
        )

        assert duplicate is not None
        assert str(duplicate["id"]) == enrollment_id
        assert _table_count(conn, "app.course_enrollments") == 1
        assert _enrollment_lesson_access_rows(
            conn,
            user_id=learner_id,
            course_id=course_id,
        ) == access
        assert _missing_enrollment_lesson_access_rows(conn) == 0


async def test_invitation_legacy_drip_enrollment_dual_writes_first_lesson_access_row():
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        invitation_id = str(uuid4())
        learner_id = str(uuid4())
        course_id = str(uuid4())
        enrollment_id = str(uuid4())
        granted_at = datetime(2026, 1, 1, tzinfo=timezone.utc)

        teacher_id = _insert_course(
            conn,
            course_id=course_id,
            slug="invitation-legacy-drip-dual-write",
            group_position=0,
            required_enrollment_source="purchase",
            drip_enabled=True,
            drip_interval_days=7,
            sellable=True,
        )
        _insert_lessons(conn, course_id, count=18)
        _insert_auth_subject(conn, learner_id, role="learner")
        _insert_invitation_with_course_grant(
            conn,
            invitation_id=invitation_id,
            teacher_id=teacher_id,
            course_id=course_id,
        )

        enrollment = _create_invitation_course_enrollment(
            conn,
            enrollment_id=enrollment_id,
            invitation_id=invitation_id,
            learner_id=learner_id,
            course_id=course_id,
            granted_at=granted_at,
        )

        assert str(enrollment["id"]) == enrollment_id
        assert enrollment["source"] == "invitation"
        assert enrollment["current_unlock_position"] == 1
        assert _table_count(conn, "app.course_enrollments") == 1

        access = _enrollment_lesson_access_rows(
            conn,
            user_id=learner_id,
            course_id=course_id,
        )
        assert [row["position"] for row in access] == [1]
        assert {row["grant_source"] for row in access} == {
            "enrollment_initial_unlock_dual_write"
        }
        assert {row["granted_at"] for row in access} == {granted_at}
        assert _missing_enrollment_lesson_access_rows(conn) == 0


async def test_invitation_existing_enrollment_reinvocation_restores_missing_initial_access_rows():
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        invitation_id = str(uuid4())
        learner_id = str(uuid4())
        course_id = str(uuid4())
        enrollment_id = str(uuid4())
        granted_at = datetime(2026, 1, 1, tzinfo=timezone.utc)

        teacher_id = _insert_course(
            conn,
            course_id=course_id,
            slug="invitation-existing-reinvoke-restores-access",
            group_position=0,
            required_enrollment_source="purchase",
            drip_enabled=False,
            drip_interval_days=None,
            sellable=True,
        )
        _insert_lessons(conn, course_id, count=4)
        _insert_auth_subject(conn, learner_id, role="learner")
        _insert_invitation_with_course_grant(
            conn,
            invitation_id=invitation_id,
            teacher_id=teacher_id,
            course_id=course_id,
        )

        enrollment = _create_invitation_course_enrollment(
            conn,
            enrollment_id=enrollment_id,
            invitation_id=invitation_id,
            learner_id=learner_id,
            course_id=course_id,
            granted_at=granted_at,
        )
        assert enrollment["current_unlock_position"] == 4
        assert len(
            _enrollment_lesson_access_rows(
                conn,
                user_id=learner_id,
                course_id=course_id,
            )
        ) == 4

        with conn.cursor() as cur:
            cur.execute(
                """
                delete from app.enrollment_lesson_access
                where user_id = %s
                  and course_id = %s
                """,
                (learner_id, course_id),
            )

        assert _table_count(conn, "app.course_enrollments") == 1
        assert (
            _enrollment_lesson_access_rows(
                conn,
                user_id=learner_id,
                course_id=course_id,
            )
            == []
        )
        assert _missing_enrollment_lesson_access_rows(conn) == 4

        restored = _create_invitation_course_enrollment(
            conn,
            enrollment_id=str(uuid4()),
            invitation_id=invitation_id,
            learner_id=learner_id,
            course_id=course_id,
            granted_at=granted_at + timedelta(days=1),
        )

        assert str(restored["id"]) == enrollment_id
        assert _table_count(conn, "app.course_enrollments") == 1
        restored_access = _enrollment_lesson_access_rows(
            conn,
            user_id=learner_id,
            course_id=course_id,
        )
        assert [row["position"] for row in restored_access] == [1, 2, 3, 4]
        assert {row["grant_source"] for row in restored_access} == {
            "enrollment_initial_unlock_dual_write"
        }
        assert {row["granted_at"] for row in restored_access} == {granted_at}
        assert _missing_enrollment_lesson_access_rows(conn) == 0


async def test_initial_lesson_access_repair_preview_one_missing_lesson_proposes_one_insert():
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        course_id = str(uuid4())
        user_id = str(uuid4())
        enrollment_id = str(uuid4())
        granted_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
        _insert_course(
            conn,
            course_id=course_id,
            slug="repair-preview-one-missing",
            group_position=0,
            required_enrollment_source="purchase",
            drip_enabled=False,
            drip_interval_days=None,
            sellable=True,
        )
        _insert_lessons(conn, course_id, count=3)
        enrollment = _create_enrollment(
            conn,
            enrollment_id=enrollment_id,
            user_id=user_id,
            course_id=course_id,
            source="purchase",
            granted_at=granted_at,
        )
        assert enrollment["current_unlock_position"] == 3
        deleted_lesson_ids = _delete_enrollment_lesson_access_for_positions(
            conn,
            user_id=user_id,
            course_id=course_id,
            positions=[3],
        )

        preview = _repair_initial_enrollment_lesson_access(
            conn,
            enrollment_ids=[enrollment_id],
            execute=False,
        )

        assert len(preview) == 1
        row = preview[0]
        assert row["mode"] == "preview"
        assert row["executed"] is False
        assert row["audit_event_id"] is None
        assert row["expected_access_count"] == 3
        assert row["access_count_before"] == 2
        assert row["missing_access_count_before"] == 1
        assert row["expected_insert_count"] == 1
        assert row["inserted_access_count"] == 0
        assert row["access_count_after"] == 3
        assert row["missing_access_count_after"] == 0
        assert [str(value) for value in row["proposed_lesson_ids"]] == deleted_lesson_ids
        assert row["audit_payload"]["mode"] == "preview"
        assert row["audit_payload"]["expected_insert_count"] == 1

        assert _table_count(conn, "app.enrollment_lesson_access_repair_events") == 0
        assert [
            access_row["position"]
            for access_row in _enrollment_lesson_access_rows(
                conn,
                user_id=user_id,
                course_id=course_id,
            )
        ] == [1, 2]
        assert _missing_enrollment_lesson_access_rows(conn) == 1


async def test_initial_lesson_access_repair_preview_all_missing_rows_proposes_all_inserts():
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        course_id = str(uuid4())
        user_id = str(uuid4())
        enrollment_id = str(uuid4())
        granted_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
        _insert_course(
            conn,
            course_id=course_id,
            slug="repair-preview-all-missing",
            group_position=0,
            required_enrollment_source="purchase",
            drip_enabled=False,
            drip_interval_days=None,
            sellable=True,
        )
        _insert_lessons(conn, course_id, count=4)
        _create_enrollment(
            conn,
            enrollment_id=enrollment_id,
            user_id=user_id,
            course_id=course_id,
            source="purchase",
            granted_at=granted_at,
        )
        deleted_lesson_ids = _delete_enrollment_lesson_access_for_positions(
            conn,
            user_id=user_id,
            course_id=course_id,
            positions=[1, 2, 3, 4],
        )

        preview = _repair_initial_enrollment_lesson_access(
            conn,
            enrollment_ids=[enrollment_id],
            execute=False,
        )

        assert len(preview) == 1
        row = preview[0]
        assert row["mode"] == "preview"
        assert row["expected_access_count"] == 4
        assert row["access_count_before"] == 0
        assert row["missing_access_count_before"] == 4
        assert row["expected_insert_count"] == 4
        assert row["inserted_access_count"] == 0
        assert row["access_count_after"] == 4
        assert row["missing_access_count_after"] == 0
        assert [str(value) for value in row["proposed_lesson_ids"]] == deleted_lesson_ids

        assert _enrollment_lesson_access_rows(
            conn,
            user_id=user_id,
            course_id=course_id,
        ) == []
        assert _table_count(conn, "app.enrollment_lesson_access_repair_events") == 0
        assert _missing_enrollment_lesson_access_rows(conn) == 4


async def test_initial_lesson_access_repair_execute_repairs_and_records_matching_audit():
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        course_id = str(uuid4())
        user_id = str(uuid4())
        enrollment_id = str(uuid4())
        other_course_id = str(uuid4())
        other_user_id = str(uuid4())
        other_enrollment_id = str(uuid4())
        repair_batch_id = str(uuid4())
        granted_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
        _insert_course(
            conn,
            course_id=course_id,
            slug="repair-execute-target",
            group_position=0,
            required_enrollment_source="purchase",
            drip_enabled=False,
            drip_interval_days=None,
            sellable=True,
        )
        _insert_lessons(conn, course_id, count=3)
        _insert_course(
            conn,
            course_id=other_course_id,
            slug="repair-execute-unrelated",
            group_position=0,
            required_enrollment_source="purchase",
            drip_enabled=False,
            drip_interval_days=None,
            sellable=True,
        )
        _insert_lessons(conn, other_course_id, count=2)
        _create_enrollment(
            conn,
            enrollment_id=enrollment_id,
            user_id=user_id,
            course_id=course_id,
            source="purchase",
            granted_at=granted_at,
        )
        _create_enrollment(
            conn,
            enrollment_id=other_enrollment_id,
            user_id=other_user_id,
            course_id=other_course_id,
            source="purchase",
            granted_at=granted_at,
        )
        deleted_lesson_ids = _delete_enrollment_lesson_access_for_positions(
            conn,
            user_id=user_id,
            course_id=course_id,
            positions=[2],
        )
        unrelated_before = _enrollment_lesson_access_rows(
            conn,
            user_id=other_user_id,
            course_id=other_course_id,
        )

        repaired = _repair_initial_enrollment_lesson_access(
            conn,
            enrollment_ids=[enrollment_id],
            execute=True,
            repair_batch_id=repair_batch_id,
        )

        assert len(repaired) == 1
        row = repaired[0]
        assert row["mode"] == "execute"
        assert row["executed"] is True
        assert str(row["repair_batch_id"]) == repair_batch_id
        assert str(row["enrollment_id"]) == enrollment_id
        assert row["expected_access_count"] == 3
        assert row["access_count_before"] == 2
        assert row["missing_access_count_before"] == 1
        assert row["expected_insert_count"] == 1
        assert row["inserted_access_count"] == 1
        assert row["access_count_after"] == 3
        assert row["missing_access_count_after"] == 0
        assert [str(value) for value in row["proposed_lesson_ids"]] == deleted_lesson_ids
        assert row["audit_event_id"] is not None

        target_access = _enrollment_lesson_access_rows(
            conn,
            user_id=user_id,
            course_id=course_id,
        )
        assert [access_row["position"] for access_row in target_access] == [1, 2, 3]
        repaired_row = next(
            access_row for access_row in target_access if access_row["position"] == 2
        )
        assert repaired_row["grant_source"] == "historical_initial_lesson_access_repair"
        assert repaired_row["granted_at"] == granted_at

        assert (
            _enrollment_lesson_access_rows(
                conn,
                user_id=other_user_id,
                course_id=other_course_id,
            )
            == unrelated_before
        )

        events = _enrollment_lesson_access_repair_events(conn)
        assert len(events) == 1
        event = events[0]
        assert event["id"] == row["audit_event_id"]
        assert str(event["repair_batch_id"]) == repair_batch_id
        assert str(event["enrollment_id"]) == enrollment_id
        assert event["preview_hash"] == row["preview_hash"]
        assert event["inserted_access_count"] == row["inserted_access_count"]
        assert event["missing_access_count_before"] == row["missing_access_count_before"]
        assert [str(value) for value in event["proposed_lesson_ids"]] == deleted_lesson_ids
        assert event["payload"] == row["audit_payload"]
        assert event["payload"]["preview_hash"] == row["preview_hash"]
        assert event["payload"]["inserted_access_count"] == 1
        assert _missing_enrollment_lesson_access_rows(conn) == 0


async def test_initial_lesson_access_repair_execute_is_idempotent_and_never_duplicates():
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        course_id = str(uuid4())
        user_id = str(uuid4())
        enrollment_id = str(uuid4())
        first_batch_id = str(uuid4())
        second_batch_id = str(uuid4())
        granted_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
        _insert_course(
            conn,
            course_id=course_id,
            slug="repair-execute-idempotent",
            group_position=0,
            required_enrollment_source="purchase",
            drip_enabled=False,
            drip_interval_days=None,
            sellable=True,
        )
        _insert_lessons(conn, course_id, count=2)
        _create_enrollment(
            conn,
            enrollment_id=enrollment_id,
            user_id=user_id,
            course_id=course_id,
            source="purchase",
            granted_at=granted_at,
        )
        _delete_enrollment_lesson_access_for_positions(
            conn,
            user_id=user_id,
            course_id=course_id,
            positions=[1, 2],
        )

        first_execute = _repair_initial_enrollment_lesson_access(
            conn,
            enrollment_ids=[enrollment_id],
            execute=True,
            repair_batch_id=first_batch_id,
        )
        assert len(first_execute) == 1
        assert first_execute[0]["inserted_access_count"] == 2
        assert first_execute[0]["missing_access_count_after"] == 0
        assert _table_count(conn, "app.enrollment_lesson_access_repair_events") == 1

        same_batch_execute = _repair_initial_enrollment_lesson_access(
            conn,
            enrollment_ids=[enrollment_id],
            execute=True,
            repair_batch_id=first_batch_id,
        )
        assert len(same_batch_execute) == 1
        assert same_batch_execute[0]["audit_event_id"] == first_execute[0]["audit_event_id"]
        assert same_batch_execute[0]["inserted_access_count"] == 2
        assert _table_count(conn, "app.enrollment_lesson_access_repair_events") == 1

        second_execute = _repair_initial_enrollment_lesson_access(
            conn,
            enrollment_ids=[enrollment_id],
            execute=True,
            repair_batch_id=second_batch_id,
        )
        assert len(second_execute) == 1
        assert second_execute[0]["expected_insert_count"] == 0
        assert second_execute[0]["inserted_access_count"] == 0
        assert second_execute[0]["proposed_lesson_ids"] == []
        assert _table_count(conn, "app.enrollment_lesson_access_repair_events") == 2

        access = _enrollment_lesson_access_rows(
            conn,
            user_id=user_id,
            course_id=course_id,
        )
        assert [access_row["position"] for access_row in access] == [1, 2]
        with conn.cursor() as cur:
            cur.execute(
                """
                select count(*), count(distinct lesson_id)
                from app.enrollment_lesson_access
                where user_id = %s
                  and course_id = %s
                """,
                (user_id, course_id),
            )
            row = cur.fetchone()
        assert row == (2, 2)
        assert _missing_enrollment_lesson_access_rows(conn) == 0


async def test_no_drip_late_added_repair_preview_johanna_shape_proposes_lesson_18():
    with _baseline_v2_connection() as conn:
        _apply_locked_historical_fixture_slots(conn, max_slot=179)

        course_id = str(uuid4())
        user_id = str(uuid4())
        enrollment_id = str(uuid4())
        granted_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
        _insert_course(
            conn,
            course_id=course_id,
            slug="no-drip-late-added-preview",
            group_position=0,
            required_enrollment_source="purchase",
            drip_enabled=False,
            drip_interval_days=None,
            sellable=True,
        )
        _insert_lessons(conn, course_id, count=17)
        enrollment = _create_enrollment(
            conn,
            enrollment_id=enrollment_id,
            user_id=user_id,
            course_id=course_id,
            source="purchase",
            granted_at=granted_at,
        )
        assert enrollment["current_unlock_position"] == 17
        late_lesson_id = _insert_lesson_at_position(
            conn,
            course_id=course_id,
            position=18,
            title="Kommunicera med din guide",
        )
        _apply_locked_historical_fixture_slots(conn, min_slot=180)

        preview = _repair_no_drip_late_added_lesson_access(
            conn,
            enrollment_ids=[enrollment_id],
            execute=False,
        )

        assert len(preview) == 1
        row = preview[0]
        assert row["mode"] == "preview"
        assert row["executed"] is False
        assert row["audit_event_id"] is None
        assert row["drip_mode"] == "no_drip_immediate_access"
        assert row["current_unlock_position"] == 17
        assert row["target_position"] == 18
        assert row["unlock_delta"] == 1
        assert row["access_count_before"] == 17
        assert row["expected_access_count_after"] == 18
        assert row["expected_insert_count"] == 1
        assert [str(value) for value in row["proposed_lesson_ids"]] == [late_lesson_id]
        assert row["projected_after_counts"] == {
            "access_count": 18,
            "current_unlock_position": 18,
            "missing_access_count": 0,
        }
        assert (
            row["grant_source"]
            == "historical_no_drip_late_added_lesson_access_repair"
        )
        assert row["inserted_access_count"] == 0
        assert row["access_count_after"] == 18
        assert row["missing_access_count_after"] == 0
        assert row["audit_payload"]["mode"] == "preview"
        assert row["audit_payload"]["expected_insert_count"] == 1

        assert (
            _table_count(
                conn,
                "app.no_drip_late_added_lesson_access_repair_events",
            )
            == 0
        )
        assert _current_unlock_position(conn, enrollment_id=enrollment_id) == 17
        assert [
            access_row["position"]
            for access_row in _enrollment_lesson_access_rows(
                conn,
                user_id=user_id,
                course_id=course_id,
            )
        ] == list(range(1, 18))
        assert _missing_enrollment_lesson_access_rows(conn) == 0


async def test_no_drip_late_added_repair_execute_updates_cursor_access_and_audit():
    with _baseline_v2_connection() as conn:
        _apply_locked_historical_fixture_slots(conn, max_slot=179)

        course_id = str(uuid4())
        user_id = str(uuid4())
        enrollment_id = str(uuid4())
        other_user_id = str(uuid4())
        other_enrollment_id = str(uuid4())
        repair_batch_id = str(uuid4())
        granted_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
        _insert_course(
            conn,
            course_id=course_id,
            slug="no-drip-late-added-execute",
            group_position=0,
            required_enrollment_source="purchase",
            drip_enabled=False,
            drip_interval_days=None,
            sellable=True,
        )
        _insert_lessons(conn, course_id, count=17)
        _create_enrollment(
            conn,
            enrollment_id=enrollment_id,
            user_id=user_id,
            course_id=course_id,
            source="purchase",
            granted_at=granted_at,
        )
        _create_enrollment(
            conn,
            enrollment_id=other_enrollment_id,
            user_id=other_user_id,
            course_id=course_id,
            source="purchase",
            granted_at=granted_at,
        )
        late_lesson_id = _insert_lesson_at_position(
            conn,
            course_id=course_id,
            position=18,
        )
        unrelated_before = _enrollment_lesson_access_rows(
            conn,
            user_id=other_user_id,
            course_id=course_id,
        )
        _apply_locked_historical_fixture_slots(conn, min_slot=180)
        preview = _repair_no_drip_late_added_lesson_access(
            conn,
            enrollment_ids=[enrollment_id],
            execute=False,
        )

        repaired = _repair_no_drip_late_added_lesson_access(
            conn,
            enrollment_ids=[enrollment_id],
            execute=True,
            repair_batch_id=repair_batch_id,
            expected_preview_hashes={enrollment_id: str(preview[0]["preview_hash"])},
        )

        assert len(repaired) == 1
        row = repaired[0]
        assert row["mode"] == "execute"
        assert row["executed"] is True
        assert str(row["repair_batch_id"]) == repair_batch_id
        assert str(row["enrollment_id"]) == enrollment_id
        assert row["current_unlock_position"] == 17
        assert row["target_position"] == 18
        assert row["unlock_delta"] == 1
        assert row["access_count_before"] == 17
        assert row["expected_access_count_after"] == 18
        assert row["expected_insert_count"] == 1
        assert row["inserted_access_count"] == 1
        assert row["access_count_after"] == 18
        assert row["missing_access_count_after"] == 0
        assert [str(value) for value in row["proposed_lesson_ids"]] == [late_lesson_id]
        assert row["audit_event_id"] is not None
        assert row["preview_hash"] == preview[0]["preview_hash"]

        assert _current_unlock_position(conn, enrollment_id=enrollment_id) == 18
        target_access = _enrollment_lesson_access_rows(
            conn,
            user_id=user_id,
            course_id=course_id,
        )
        assert [access_row["position"] for access_row in target_access] == list(
            range(1, 19)
        )
        late_access = next(
            access_row for access_row in target_access if access_row["position"] == 18
        )
        assert (
            late_access["grant_source"]
            == "historical_no_drip_late_added_lesson_access_repair"
        )

        assert _current_unlock_position(conn, enrollment_id=other_enrollment_id) == 17
        assert (
            _enrollment_lesson_access_rows(
                conn,
                user_id=other_user_id,
                course_id=course_id,
            )
            == unrelated_before
        )

        events = _no_drip_late_added_lesson_access_repair_events(conn)
        assert len(events) == 1
        event = events[0]
        assert event["id"] == row["audit_event_id"]
        assert str(event["repair_batch_id"]) == repair_batch_id
        assert str(event["enrollment_id"]) == enrollment_id
        assert event["preview_hash"] == row["preview_hash"]
        assert event["drip_mode"] == "no_drip_immediate_access"
        assert event["current_unlock_position_before"] == 17
        assert event["target_position"] == 18
        assert event["unlock_delta"] == 1
        assert event["inserted_access_count"] == 1
        assert event["payload"] == row["audit_payload"]
        assert event["payload"]["preview_hash"] == row["preview_hash"]
        assert event["payload"]["projected_after_counts"] == {
            "access_count": 18,
            "current_unlock_position": 18,
            "missing_access_count": 0,
        }
        assert _missing_enrollment_lesson_access_rows(conn) == 0


async def test_no_drip_late_added_repair_same_batch_is_idempotent_and_never_duplicates():
    with _baseline_v2_connection() as conn:
        _apply_locked_historical_fixture_slots(conn, max_slot=179)

        course_id = str(uuid4())
        user_id = str(uuid4())
        enrollment_id = str(uuid4())
        repair_batch_id = str(uuid4())
        granted_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
        _insert_course(
            conn,
            course_id=course_id,
            slug="no-drip-late-added-idempotent",
            group_position=0,
            required_enrollment_source="purchase",
            drip_enabled=False,
            drip_interval_days=None,
            sellable=True,
        )
        _insert_lessons(conn, course_id, count=2)
        _create_enrollment(
            conn,
            enrollment_id=enrollment_id,
            user_id=user_id,
            course_id=course_id,
            source="purchase",
            granted_at=granted_at,
        )
        _insert_lesson_at_position(conn, course_id=course_id, position=3)
        _apply_locked_historical_fixture_slots(conn, min_slot=180)

        first_execute = _repair_no_drip_late_added_lesson_access(
            conn,
            enrollment_ids=[enrollment_id],
            execute=True,
            repair_batch_id=repair_batch_id,
        )
        assert len(first_execute) == 1
        assert first_execute[0]["inserted_access_count"] == 1
        assert first_execute[0]["missing_access_count_after"] == 0
        assert (
            _table_count(
                conn,
                "app.no_drip_late_added_lesson_access_repair_events",
            )
            == 1
        )

        same_batch_execute = _repair_no_drip_late_added_lesson_access(
            conn,
            enrollment_ids=[enrollment_id],
            execute=True,
            repair_batch_id=repair_batch_id,
        )
        assert len(same_batch_execute) == 1
        assert (
            same_batch_execute[0]["audit_event_id"]
            == first_execute[0]["audit_event_id"]
        )
        assert same_batch_execute[0]["inserted_access_count"] == 1
        assert (
            _table_count(
                conn,
                "app.no_drip_late_added_lesson_access_repair_events",
            )
            == 1
        )

        with conn.cursor() as cur:
            cur.execute(
                """
                select count(*), count(distinct lesson_id)
                from app.enrollment_lesson_access
                where user_id = %s
                  and course_id = %s
                """,
                (user_id, course_id),
            )
            row = cur.fetchone()
        assert row == (3, 3)
        assert _current_unlock_position(conn, enrollment_id=enrollment_id) == 3
        assert _missing_enrollment_lesson_access_rows(conn) == 0


async def test_no_drip_late_added_repair_rejects_legacy_and_custom_drip():
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        granted_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
        legacy_course_id = str(uuid4())
        legacy_user_id = str(uuid4())
        legacy_enrollment_id = str(uuid4())
        _insert_course(
            conn,
            course_id=legacy_course_id,
            slug="late-added-legacy-rejected",
            group_position=0,
            required_enrollment_source="purchase",
            drip_enabled=True,
            drip_interval_days=7,
            sellable=True,
        )
        _insert_lessons(conn, legacy_course_id, count=2)
        _create_enrollment(
            conn,
            enrollment_id=legacy_enrollment_id,
            user_id=legacy_user_id,
            course_id=legacy_course_id,
            source="purchase",
            granted_at=granted_at,
        )

        with pytest.raises(psycopg.Error, match="does not own drip mode"):
            _repair_no_drip_late_added_lesson_access(
                conn,
                enrollment_ids=[legacy_enrollment_id],
                execute=False,
            )
        conn.rollback()

        custom_course_id = str(uuid4())
        custom_user_id = str(uuid4())
        custom_enrollment_id = str(uuid4())
        _insert_course(
            conn,
            course_id=custom_course_id,
            slug="late-added-custom-rejected",
            group_position=0,
            required_enrollment_source="purchase",
            drip_enabled=False,
            drip_interval_days=None,
            sellable=True,
        )
        _insert_lessons(conn, custom_course_id, count=2)
        _configure_custom_drip(
            conn,
            course_id=custom_course_id,
            offsets_by_position={1: 0, 2: 7},
        )
        _create_enrollment(
            conn,
            enrollment_id=custom_enrollment_id,
            user_id=custom_user_id,
            course_id=custom_course_id,
            source="purchase",
            granted_at=granted_at,
        )

        with pytest.raises(psycopg.Error, match="does not own drip mode"):
            _repair_no_drip_late_added_lesson_access(
                conn,
                enrollment_ids=[custom_enrollment_id],
                execute=False,
            )


async def test_no_drip_late_added_repair_does_not_own_already_at_max_initial_gaps():
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        course_id = str(uuid4())
        user_id = str(uuid4())
        enrollment_id = str(uuid4())
        granted_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
        _insert_course(
            conn,
            course_id=course_id,
            slug="late-added-at-max-initial-gap",
            group_position=0,
            required_enrollment_source="purchase",
            drip_enabled=False,
            drip_interval_days=None,
            sellable=True,
        )
        _insert_lessons(conn, course_id, count=2)
        _create_enrollment(
            conn,
            enrollment_id=enrollment_id,
            user_id=user_id,
            course_id=course_id,
            source="purchase",
            granted_at=granted_at,
        )
        deleted_lesson_ids = _delete_enrollment_lesson_access_for_positions(
            conn,
            user_id=user_id,
            course_id=course_id,
            positions=[2],
        )

        with pytest.raises(psycopg.Error, match="requires stale current_unlock_position"):
            _repair_no_drip_late_added_lesson_access(
                conn,
                enrollment_ids=[enrollment_id],
                execute=False,
            )
        conn.rollback()

        v2_0103_preview = _repair_initial_enrollment_lesson_access(
            conn,
            enrollment_ids=[enrollment_id],
            execute=False,
        )
        assert len(v2_0103_preview) == 1
        assert v2_0103_preview[0]["expected_insert_count"] == 1
        assert [
            str(value) for value in v2_0103_preview[0]["proposed_lesson_ids"]
        ] == deleted_lesson_ids
        assert _current_unlock_position(conn, enrollment_id=enrollment_id) == 2


async def test_no_drip_late_added_repair_event_table_is_append_only():
    with _baseline_v2_connection() as conn:
        _apply_locked_historical_fixture_slots(conn, max_slot=179)

        course_id = str(uuid4())
        user_id = str(uuid4())
        enrollment_id = str(uuid4())
        repair_batch_id = str(uuid4())
        granted_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
        _insert_course(
            conn,
            course_id=course_id,
            slug="late-added-audit-append-only",
            group_position=0,
            required_enrollment_source="purchase",
            drip_enabled=False,
            drip_interval_days=None,
            sellable=True,
        )
        _insert_lessons(conn, course_id, count=1)
        _create_enrollment(
            conn,
            enrollment_id=enrollment_id,
            user_id=user_id,
            course_id=course_id,
            source="purchase",
            granted_at=granted_at,
        )
        _insert_lesson_at_position(conn, course_id=course_id, position=2)
        _apply_locked_historical_fixture_slots(conn, min_slot=180)
        _repair_no_drip_late_added_lesson_access(
            conn,
            enrollment_ids=[enrollment_id],
            execute=True,
            repair_batch_id=repair_batch_id,
        )
        event = _no_drip_late_added_lesson_access_repair_events(conn)[0]

        with pytest.raises(psycopg.Error, match="rows are append-only"):
            with conn.cursor() as cur:
                cur.execute(
                    """
                    update app.no_drip_late_added_lesson_access_repair_events
                       set reason = reason
                     where id = %s
                    """,
                    (event["id"],),
                )
        conn.rollback()

        with pytest.raises(psycopg.Error, match="rows are append-only"):
            with conn.cursor() as cur:
                cur.execute(
                    """
                    delete from app.no_drip_late_added_lesson_access_repair_events
                    where id = %s
                    """,
                    (event["id"],),
                )
        conn.rollback()


async def test_enrollment_creation_enforces_canonical_boundary_and_source_alignment():
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        course_id = str(uuid4())
        user_id = str(uuid4())
        granted_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
        _insert_auth_subject(conn, user_id, role="learner")
        _insert_course(
            conn,
            course_id=course_id,
            slug="intro-source-check",
            group_position=0,
            required_enrollment_source="intro",
            drip_enabled=True,
            drip_interval_days=7,
            sellable=False,
        )
        _insert_lessons(conn, course_id, count=1)

        with pytest.raises(
            psycopg.Error,
            match="course_enrollments rows may be inserted only through the canonical enrollment function",
        ):
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO app.course_enrollments (
                      id,
                      user_id,
                      course_id,
                      source,
                      granted_at,
                      drip_started_at,
                      current_unlock_position
                    )
                    VALUES (%s, %s, %s, 'intro', %s, %s, 1)
                    """,
                    (str(uuid4()), user_id, course_id, granted_at, granted_at),
                )

        with pytest.raises(
            psycopg.Error,
            match="requires enrollment source intro",
        ):
            _create_enrollment(
                conn,
                enrollment_id=str(uuid4()),
                user_id=user_id,
                course_id=course_id,
                source="purchase",
                granted_at=granted_at,
            )


async def test_worker_advances_existing_drip_enrollment_only():
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        course_id = str(uuid4())
        user_id = str(uuid4())
        granted_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
        _insert_course(
            conn,
            course_id=course_id,
            slug="paid-drip-course",
            group_position=0,
            required_enrollment_source="purchase",
            drip_enabled=True,
            drip_interval_days=2,
            sellable=True,
        )
        _insert_lessons(conn, course_id, count=3)

        enrollment = _create_enrollment(
            conn,
            enrollment_id=str(uuid4()),
            user_id=user_id,
            course_id=course_id,
            source="purchase",
            granted_at=granted_at,
        )
        assert enrollment["current_unlock_position"] == 1

        advanced = _advance_enrollment(
            conn,
            enrollment_id=str(enrollment["id"]),
            evaluated_at=granted_at + timedelta(days=10),
        )

        assert advanced["id"] == enrollment["id"]
        assert advanced["current_unlock_position"] == 3


async def test_worker_drip_advancement_dual_writes_identity_access_rows():
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        course_id = str(uuid4())
        user_id = str(uuid4())
        granted_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
        evaluated_at = granted_at + timedelta(days=10)
        _insert_course(
            conn,
            course_id=course_id,
            slug="paid-drip-identity-dual-write",
            group_position=0,
            required_enrollment_source="purchase",
            drip_enabled=True,
            drip_interval_days=2,
            sellable=True,
        )
        _insert_lessons(conn, course_id, count=4)

        enrollment = _create_enrollment(
            conn,
            enrollment_id=str(uuid4()),
            user_id=user_id,
            course_id=course_id,
            source="purchase",
            granted_at=granted_at,
        )
        assert enrollment["current_unlock_position"] == 1
        assert [
            int(row["position"])
            for row in _enrollment_lesson_access_rows(
                conn,
                user_id=user_id,
                course_id=course_id,
            )
        ] == [1]

        advanced = _advance_enrollment(
            conn,
            enrollment_id=str(enrollment["id"]),
            evaluated_at=evaluated_at,
        )

        assert advanced["current_unlock_position"] == 4
        access_rows = _enrollment_lesson_access_rows(
            conn,
            user_id=user_id,
            course_id=course_id,
        )
        assert [int(row["position"]) for row in access_rows] == [1, 2, 3, 4]
        assert [row["grant_source"] for row in access_rows] == [
            "enrollment_initial_unlock_dual_write",
            "legacy_uniform_drip_identity_grant",
            "legacy_uniform_drip_identity_grant",
            "legacy_uniform_drip_identity_grant",
        ]
        assert access_rows[1]["granted_at"] == evaluated_at
        assert _missing_enrollment_lesson_access_rows(conn) == 0

        duplicate = _advance_enrollment(
            conn,
            enrollment_id=str(enrollment["id"]),
            evaluated_at=evaluated_at,
        )

        assert duplicate["current_unlock_position"] == 4
        assert _enrollment_lesson_access_rows(
            conn,
            user_id=user_id,
            course_id=course_id,
        ) == access_rows


async def test_legacy_drip_grants_missing_identity_before_legacy_cursor():
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        course_id = str(uuid4())
        user_id = str(uuid4())
        granted_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
        evaluated_at = granted_at + timedelta(days=10)
        _insert_course(
            conn,
            course_id=course_id,
            slug="legacy-drip-missing-before-cursor",
            group_position=0,
            required_enrollment_source="purchase",
            drip_enabled=True,
            drip_interval_days=2,
            sellable=True,
        )
        _insert_lessons(conn, course_id, count=4)

        enrollment = _create_enrollment(
            conn,
            enrollment_id=str(uuid4()),
            user_id=user_id,
            course_id=course_id,
            source="purchase",
            granted_at=granted_at,
        )
        _advance_enrollment(
            conn,
            enrollment_id=str(enrollment["id"]),
            evaluated_at=evaluated_at,
        )

        lessons = _lesson_rows(conn, course_id)
        with conn.cursor() as cur:
            cur.execute(
                """
                delete from app.enrollment_lesson_access
                where user_id = %s
                  and course_id = %s
                  and lesson_id = %s
                """,
                (user_id, course_id, str(lessons[1]["id"])),
            )

        assert _missing_enrollment_lesson_access_rows(conn) == 1

        granted_rows = _grant_due_lesson_access_rows(
            conn,
            enrollment_id=str(enrollment["id"]),
            evaluated_at=evaluated_at + timedelta(minutes=1),
        )

        assert [int(row["lesson_position"]) for row in granted_rows] == [2]
        assert granted_rows[0]["grant_source"] == "legacy_uniform_drip_identity_grant"
        assert granted_rows[0]["previous_current_unlock_position"] == 4
        assert granted_rows[0]["current_unlock_position"] == 4
        assert [
            int(row["position"])
            for row in _enrollment_lesson_access_rows(
                conn,
                user_id=user_id,
                course_id=course_id,
            )
        ] == [1, 2, 3, 4]
        assert _missing_enrollment_lesson_access_rows(conn) == 0


async def test_custom_drip_substrate_rejects_incomplete_schedule_commits():
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        course_id = str(uuid4())
        _insert_course(
            conn,
            course_id=course_id,
            slug="custom-incomplete-schedule",
            group_position=0,
            required_enrollment_source="intro",
            drip_enabled=False,
            drip_interval_days=None,
            sellable=False,
        )
        _insert_lessons(conn, course_id, count=2)
        lessons = _lesson_rows(conn, course_id)

        with pytest.raises(
            psycopg.Error,
            match="custom drip requires one offset row per active lesson",
        ):
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO app.course_custom_drip_configs (course_id)
                        VALUES (%s)
                        """,
                        (course_id,),
                    )
                    cur.execute(
                        """
                        INSERT INTO app.course_custom_drip_lesson_offsets (
                          course_id,
                          lesson_id,
                          unlock_offset_days
                        )
                        VALUES (%s, %s, %s)
                        """,
                        (course_id, str(lessons[0]["id"]), 0),
                    )


async def test_custom_drip_substrate_rejects_negative_offsets_and_mismatched_lessons():
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        course_id = str(uuid4())
        other_course_id = str(uuid4())
        _insert_course(
            conn,
            course_id=course_id,
            slug="custom-negative-offset",
            group_position=0,
            required_enrollment_source="intro",
            drip_enabled=False,
            drip_interval_days=None,
            sellable=False,
        )
        _insert_course(
            conn,
            course_id=other_course_id,
            slug="custom-mismatched-lesson",
            group_position=0,
            required_enrollment_source="intro",
            drip_enabled=False,
            drip_interval_days=None,
            sellable=False,
        )
        _insert_lessons(conn, course_id, count=1)
        _insert_lessons(conn, other_course_id, count=1)
        course_lesson = _lesson_rows(conn, course_id)[0]
        other_course_lesson = _lesson_rows(conn, other_course_id)[0]

        with pytest.raises(
            psycopg.Error,
            match="unlock_offset_days_check",
        ):
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO app.course_custom_drip_configs (course_id)
                        VALUES (%s)
                        """,
                        (course_id,),
                    )
                    cur.execute(
                        """
                        INSERT INTO app.course_custom_drip_lesson_offsets (
                          course_id,
                          lesson_id,
                          unlock_offset_days
                        )
                        VALUES (%s, %s, %s)
                        """,
                        (course_id, str(course_lesson["id"]), -1),
                    )

        with pytest.raises(
            psycopg.Error,
            match="must belong to course",
        ):
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO app.course_custom_drip_configs (course_id)
                        VALUES (%s)
                        """,
                        (course_id,),
                    )
                    cur.execute(
                        """
                        INSERT INTO app.course_custom_drip_lesson_offsets (
                          course_id,
                          lesson_id,
                          unlock_offset_days
                        )
                        VALUES (%s, %s, %s)
                        """,
                        (course_id, str(other_course_lesson["id"]), 0),
                    )


async def test_custom_drip_substrate_rejects_duplicate_lesson_rows():
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        course_id = str(uuid4())
        _insert_course(
            conn,
            course_id=course_id,
            slug="custom-duplicate-row",
            group_position=0,
            required_enrollment_source="intro",
            drip_enabled=False,
            drip_interval_days=None,
            sellable=False,
        )
        _insert_lessons(conn, course_id, count=1)
        lesson = _lesson_rows(conn, course_id)[0]

        with pytest.raises(
            psycopg.Error,
            match="course_custom_drip_lesson_offsets_pkey",
        ):
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO app.course_custom_drip_configs (course_id)
                        VALUES (%s)
                        """,
                        (course_id,),
                    )
                    cur.execute(
                        """
                        INSERT INTO app.course_custom_drip_lesson_offsets (
                          course_id,
                          lesson_id,
                          unlock_offset_days
                        )
                        VALUES (%s, %s, %s)
                        """,
                        (course_id, str(lesson["id"]), 0),
                    )
                    cur.execute(
                        """
                        INSERT INTO app.course_custom_drip_lesson_offsets (
                          course_id,
                          lesson_id,
                          unlock_offset_days
                        )
                        VALUES (%s, %s, %s)
                        """,
                        (course_id, str(lesson["id"]), 0),
                    )


async def test_custom_drip_enrollment_initialization_and_worker_advancement():
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        course_id = str(uuid4())
        user_id = str(uuid4())
        granted_at = datetime(2026, 1, 1, tzinfo=timezone.utc)

        _insert_course(
            conn,
            course_id=course_id,
            slug="custom-drip-advancement",
            group_position=0,
            required_enrollment_source="intro",
            drip_enabled=False,
            drip_interval_days=None,
            sellable=False,
        )
        _insert_lessons(conn, course_id, count=4)
        _configure_custom_drip(
            conn,
            course_id=course_id,
            offsets_by_position={1: 0, 2: 2, 3: 7, 4: 14},
        )

        enrollment = _create_enrollment(
            conn,
            enrollment_id=str(uuid4()),
            user_id=user_id,
            course_id=course_id,
            source="intro",
            granted_at=granted_at,
        )
        assert enrollment["current_unlock_position"] == 1

        unchanged = _advance_enrollment(
            conn,
            enrollment_id=str(enrollment["id"]),
            evaluated_at=granted_at + timedelta(days=1),
        )
        assert unchanged["current_unlock_position"] == 1

        day_2 = _advance_enrollment(
            conn,
            enrollment_id=str(enrollment["id"]),
            evaluated_at=granted_at + timedelta(days=2),
        )
        assert day_2["current_unlock_position"] == 2

        day_10 = _advance_enrollment(
            conn,
            enrollment_id=str(enrollment["id"]),
            evaluated_at=granted_at + timedelta(days=10),
        )
        assert day_10["current_unlock_position"] == 3

        day_20 = _advance_enrollment(
            conn,
            enrollment_id=str(enrollment["id"]),
            evaluated_at=granted_at + timedelta(days=20),
        )
        assert day_20["current_unlock_position"] == 4


async def test_custom_drip_advancement_dual_writes_identity_access_rows():
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        course_id = str(uuid4())
        user_id = str(uuid4())
        granted_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
        _insert_course(
            conn,
            course_id=course_id,
            slug="custom-drip-identity-dual-write",
            group_position=0,
            required_enrollment_source="intro",
            drip_enabled=False,
            drip_interval_days=None,
            sellable=False,
        )
        _insert_lessons(conn, course_id, count=4)
        _configure_custom_drip(
            conn,
            course_id=course_id,
            offsets_by_position={1: 0, 2: 2, 3: 7, 4: 14},
        )

        enrollment = _create_enrollment(
            conn,
            enrollment_id=str(uuid4()),
            user_id=user_id,
            course_id=course_id,
            source="intro",
            granted_at=granted_at,
        )
        assert enrollment["current_unlock_position"] == 1

        day_10 = _advance_enrollment(
            conn,
            enrollment_id=str(enrollment["id"]),
            evaluated_at=granted_at + timedelta(days=10),
        )

        assert day_10["current_unlock_position"] == 3
        access_rows = _enrollment_lesson_access_rows(
            conn,
            user_id=user_id,
            course_id=course_id,
        )
        assert [int(row["position"]) for row in access_rows] == [1, 2, 3]
        assert [row["grant_source"] for row in access_rows] == [
            "enrollment_initial_unlock_dual_write",
            "custom_drip_identity_grant",
            "custom_drip_identity_grant",
        ]
        assert _missing_enrollment_lesson_access_rows(conn) == 0

        day_20 = _advance_enrollment(
            conn,
            enrollment_id=str(enrollment["id"]),
            evaluated_at=granted_at + timedelta(days=20),
        )

        assert day_20["current_unlock_position"] == 4
        assert [
            int(row["position"])
            for row in _enrollment_lesson_access_rows(
                conn,
                user_id=user_id,
                course_id=course_id,
            )
        ] == [1, 2, 3, 4]
        assert _missing_enrollment_lesson_access_rows(conn) == 0


async def test_custom_drip_runtime_uses_lesson_identity_offsets_after_reorder():
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        course_id = str(uuid4())
        user_id = str(uuid4())
        granted_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
        _insert_course(
            conn,
            course_id=course_id,
            slug="custom-drip-identity-offsets-after-reorder",
            group_position=0,
            required_enrollment_source="intro",
            drip_enabled=False,
            drip_interval_days=None,
            sellable=False,
        )
        _insert_lessons(conn, course_id, count=4)
        _configure_custom_drip(
            conn,
            course_id=course_id,
            offsets_by_position={1: 0, 2: 14, 3: 2, 4: 7},
        )

        enrollment = _create_enrollment(
            conn,
            enrollment_id=str(uuid4()),
            user_id=user_id,
            course_id=course_id,
            source="intro",
            granted_at=granted_at,
        )
        assert enrollment["current_unlock_position"] == 1
        assert [
            int(row["position"])
            for row in _enrollment_lesson_access_rows(
                conn,
                user_id=user_id,
                course_id=course_id,
            )
        ] == [1]

        day_3_grants = _grant_due_lesson_access_rows(
            conn,
            enrollment_id=str(enrollment["id"]),
            evaluated_at=granted_at + timedelta(days=3),
        )

        assert [int(row["lesson_position"]) for row in day_3_grants] == [3]
        assert day_3_grants[0]["grant_source"] == "custom_drip_identity_grant"
        assert day_3_grants[0]["previous_current_unlock_position"] == 1
        assert day_3_grants[0]["current_unlock_position"] == 1
        assert [
            int(row["position"])
            for row in _enrollment_lesson_access_rows(
                conn,
                user_id=user_id,
                course_id=course_id,
            )
        ] == [1, 3]
        assert _identity_true_ordinal_false_rows(conn) == 1
        assert _missing_enrollment_lesson_access_rows(conn) == 0

        day_20_grants = _grant_due_lesson_access_rows(
            conn,
            enrollment_id=str(enrollment["id"]),
            evaluated_at=granted_at + timedelta(days=20),
        )

        assert [int(row["lesson_position"]) for row in day_20_grants] == [4, 2]
        assert {
            row["grant_source"] for row in day_20_grants
        } == {"custom_drip_identity_grant"}
        assert day_20_grants[-1]["current_unlock_position"] == 4
        assert [
            int(row["position"])
            for row in _enrollment_lesson_access_rows(
                conn,
                user_id=user_id,
                course_id=course_id,
            )
        ] == [1, 2, 3, 4]
        assert _identity_true_ordinal_false_rows(conn) == 0
        assert _missing_enrollment_lesson_access_rows(conn) == 0


async def test_custom_drip_initialization_unlocks_all_zero_offset_lessons():
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        course_id = str(uuid4())
        user_id = str(uuid4())
        granted_at = datetime(2026, 1, 1, tzinfo=timezone.utc)

        _insert_course(
            conn,
            course_id=course_id,
            slug="custom-drip-zero-offset-range",
            group_position=0,
            required_enrollment_source="intro",
            drip_enabled=False,
            drip_interval_days=None,
            sellable=False,
        )
        _insert_lessons(conn, course_id, count=3)
        _configure_custom_drip(
            conn,
            course_id=course_id,
            offsets_by_position={1: 0, 2: 0, 3: 5},
        )

        enrollment = _create_enrollment(
            conn,
            enrollment_id=str(uuid4()),
            user_id=user_id,
            course_id=course_id,
            source="intro",
            granted_at=granted_at,
        )

        assert enrollment["current_unlock_position"] == 2
        assert [
            int(row["position"])
            for row in _enrollment_lesson_access_rows(
                conn,
                user_id=user_id,
                course_id=course_id,
            )
        ] == [1, 2]


async def test_legacy_drip_next_unlock_projection_matches_worker_schedule():
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        course_id = str(uuid4())
        user_id = str(uuid4())
        granted_at = datetime(2026, 1, 1, 9, 30, tzinfo=timezone.utc)

        _insert_course(
            conn,
            course_id=course_id,
            slug="legacy-next-unlock",
            group_position=0,
            required_enrollment_source="intro",
            drip_enabled=True,
            drip_interval_days=7,
            sellable=False,
        )
        _insert_lessons(conn, course_id, count=4)

        enrollment = _create_enrollment(
            conn,
            enrollment_id=str(uuid4()),
            user_id=user_id,
            course_id=course_id,
            source="intro",
            granted_at=granted_at,
        )

        assert enrollment["current_unlock_position"] == 1
        assert _next_unlock_at(
            conn,
            user_id=user_id,
            course_id=course_id,
            drip_started_at=enrollment["drip_started_at"],
            window_start_at=granted_at,
        ) == granted_at + timedelta(days=7)

        advanced = _advance_enrollment(
            conn,
            enrollment_id=str(enrollment["id"]),
            evaluated_at=granted_at + timedelta(days=8),
        )

        assert advanced["current_unlock_position"] == 2
        assert _next_unlock_at(
            conn,
            user_id=user_id,
            course_id=course_id,
            drip_started_at=advanced["drip_started_at"],
            window_start_at=granted_at + timedelta(days=8),
        ) == granted_at + timedelta(days=14)


async def test_custom_drip_next_unlock_projection_matches_canonical_offsets():
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        course_id = str(uuid4())
        user_id = str(uuid4())
        granted_at = datetime(2026, 1, 1, 9, 30, tzinfo=timezone.utc)

        _insert_course(
            conn,
            course_id=course_id,
            slug="custom-next-unlock",
            group_position=0,
            required_enrollment_source="intro",
            drip_enabled=False,
            drip_interval_days=None,
            sellable=False,
        )
        _insert_lessons(conn, course_id, count=4)
        _configure_custom_drip(
            conn,
            course_id=course_id,
            offsets_by_position={1: 0, 2: 2, 3: 7, 4: 14},
        )

        enrollment = _create_enrollment(
            conn,
            enrollment_id=str(uuid4()),
            user_id=user_id,
            course_id=course_id,
            source="intro",
            granted_at=granted_at,
        )

        assert enrollment["current_unlock_position"] == 1
        assert _next_unlock_at(
            conn,
            user_id=user_id,
            course_id=course_id,
            drip_started_at=enrollment["drip_started_at"],
            window_start_at=granted_at,
        ) == granted_at + timedelta(days=2)

        advanced = _advance_enrollment(
            conn,
            enrollment_id=str(enrollment["id"]),
            evaluated_at=granted_at + timedelta(days=2),
        )

        assert advanced["current_unlock_position"] == 2
        assert _next_unlock_at(
            conn,
            user_id=user_id,
            course_id=course_id,
            drip_started_at=advanced["drip_started_at"],
            window_start_at=granted_at + timedelta(days=2),
        ) == granted_at + timedelta(days=7)


async def test_no_drip_next_unlock_projection_returns_null():
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        course_id = str(uuid4())
        user_id = str(uuid4())
        granted_at = datetime(2026, 1, 1, 9, 30, tzinfo=timezone.utc)

        _insert_course(
            conn,
            course_id=course_id,
            slug="no-drip-next-unlock",
            group_position=0,
            required_enrollment_source="intro",
            drip_enabled=False,
            drip_interval_days=None,
            sellable=False,
        )
        _insert_lessons(conn, course_id, count=3)

        enrollment = _create_enrollment(
            conn,
            enrollment_id=str(uuid4()),
            user_id=user_id,
            course_id=course_id,
            source="intro",
            granted_at=granted_at,
        )

        assert enrollment["current_unlock_position"] == 3
        assert (
            _next_unlock_at(
                conn,
                user_id=user_id,
                course_id=course_id,
                drip_started_at=enrollment["drip_started_at"],
                window_start_at=granted_at,
            )
            is None
        )


async def test_custom_drip_schedule_locks_after_first_enrollment():
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        course_id = str(uuid4())
        user_id = str(uuid4())
        granted_at = datetime(2026, 1, 1, tzinfo=timezone.utc)

        _insert_course(
            conn,
            course_id=course_id,
            slug="custom-drip-locks",
            group_position=0,
            required_enrollment_source="intro",
            drip_enabled=False,
            drip_interval_days=None,
            sellable=False,
        )
        _insert_lessons(conn, course_id, count=2)
        _configure_custom_drip(
            conn,
            course_id=course_id,
            offsets_by_position={1: 0, 2: 3},
        )

        lessons = _lesson_rows(conn, course_id)
        _create_enrollment(
            conn,
            enrollment_id=str(uuid4()),
            user_id=user_id,
            course_id=course_id,
            source="intro",
            granted_at=granted_at,
        )

        with pytest.raises(
            psycopg.Error,
            match="schedule-affecting edits are locked after first enrollment",
        ):
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE app.course_custom_drip_lesson_offsets
                       SET unlock_offset_days = 4
                     WHERE course_id = %s
                       AND lesson_id = %s
                    """,
                    (course_id, str(lessons[1]["id"])),
                )
        conn.rollback()

        with pytest.raises(
            psycopg.Error,
            match="schedule-affecting edits are locked after first enrollment",
        ):
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO app.lessons (id, course_id, lesson_title, position)
                    VALUES (%s, %s, %s, %s)
                    """,
                    (str(uuid4()), course_id, "locked-new-lesson", 3),
                )
        conn.rollback()


async def test_invalid_custom_drip_state_fails_closed_without_fallback():
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        course_id = str(uuid4())
        user_id = str(uuid4())
        granted_at = datetime(2026, 1, 1, tzinfo=timezone.utc)

        _insert_course(
            conn,
            course_id=course_id,
            slug="custom-drip-fail-closed",
            group_position=0,
            required_enrollment_source="intro",
            drip_enabled=False,
            drip_interval_days=None,
            sellable=False,
        )
        _insert_lessons(conn, course_id, count=2)
        _configure_custom_drip(
            conn,
            course_id=course_id,
            offsets_by_position={1: 0, 2: 3},
        )

        lesson_to_remove = _lesson_rows(conn, course_id)[1]
        with conn.cursor() as cur:
            cur.execute(
                """
                ALTER TABLE app.course_custom_drip_lesson_offsets
                DISABLE TRIGGER course_custom_drip_lesson_offsets_schedule_consistency
                """
            )
            cur.execute(
                """
                DELETE FROM app.course_custom_drip_lesson_offsets
                 WHERE course_id = %s
                   AND lesson_id = %s
                """,
                (course_id, str(lesson_to_remove["id"])),
            )
            cur.execute(
                """
                ALTER TABLE app.course_custom_drip_lesson_offsets
                ENABLE TRIGGER course_custom_drip_lesson_offsets_schedule_consistency
                """
            )

        with pytest.raises(
            psycopg.Error,
            match="custom drip requires one offset row per active lesson",
        ):
            _create_enrollment(
                conn,
                enrollment_id=str(uuid4()),
                user_id=user_id,
                course_id=course_id,
                source="intro",
                granted_at=granted_at,
            )
