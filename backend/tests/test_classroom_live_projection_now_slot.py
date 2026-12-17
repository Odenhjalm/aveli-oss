
from __future__ import annotations

from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.rows import dict_row

from app.repositories import shared_gathering_broadcast as broadcast_repo
from backend.bootstrap import baseline_v2

from ._scratch_database import drop_scratch_database

pytestmark = pytest.mark.anyio("asyncio")

REPO_ROOT = Path(__file__).resolve().parents[2]
LOCK_PATH = REPO_ROOT / "backend" / "supabase" / "baseline_v2_slots.lock.json"
ADMIN = "postgresql://postgres:postgres@127.0.0.1:5432/postgres"


@contextmanager
def _lock_database():
    lock = json.loads(LOCK_PATH.read_text())
    name = f"aveli_nowslot_{uuid4().hex[:8]}"
    conninfo = f"postgresql://postgres:postgres@127.0.0.1:5432/{name}"
    with psycopg.connect(ADMIN, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    try:
        with psycopg.connect(conninfo, autocommit=True) as conn:
            baseline_v2._ensure_local_substrate(conn)
            for entry in lock["slots"]:
                conn.execute((REPO_ROOT / entry["path"]).read_text(encoding="utf-8"))
        yield conninfo
    finally:
        drop_scratch_database(ADMIN, name)


class _Pool:
    def __init__(self, connection):
        self._connection = connection

    @asynccontextmanager
    async def connection(self):
        yield self._connection


@pytest.fixture(scope="module")
def now_slot_database():
    with _lock_database() as conninfo:
        yield conninfo


@pytest.fixture
async def conn(now_slot_database):
    connection = await psycopg.AsyncConnection.connect(
        now_slot_database, row_factory=dict_row, autocommit=True
    )
    try:
        yield connection
    finally:
        await connection.close()


async def _seed_teacher(conn) -> str:
    user_id = str(uuid4())
    await conn.execute(
        "insert into auth.users (id, email) values (%s, %s)",
        (user_id, f"{user_id}@example.test"),
    )
    await conn.execute(
        "insert into app.auth_subjects (user_id, email, role) "
        "values (%s, %s, %s::app.auth_subject_role)",
        (user_id, f"{user_id}@example.test", "teacher"),
    )
    return user_id


async def _seed_classroom(conn, teacher_id: str) -> str:
    course_id, group_id, classroom_id = str(uuid4()), str(uuid4()), str(uuid4())
    await conn.execute(
        """
        insert into app.courses (
          id, teacher_id, title, slug, course_group_id, group_position,
          visibility, content_ready, sellable, drip_enabled
        ) values (%s::uuid, %s::uuid, 'now slot', %s, %s::uuid, 0,
                  'draft', false, false, false)
        """,
        (course_id, teacher_id, f"now-{course_id}", group_id),
    )
    await conn.execute(
        """
        insert into app.classrooms (
          id, course_id, course_group_id, owner_subject_id,
          created_by_subject_id, lifecycle_status
        ) values (%s::uuid, %s::uuid, %s::uuid, %s::uuid, %s::uuid, 'active')
        """,
        (classroom_id, course_id, group_id, teacher_id, teacher_id),
    )
    return classroom_id


async def _seed_schedule(
    conn,
    *,
    classroom_id: str,
    starts_at: datetime,
    ends_at: datetime,
    session_lifecycle: str | None,
    teacher_id: str | None = None,
    with_gathering: bool = True,
) -> str:
    schedule_id = str(uuid4())
    await conn.execute(
        """
        insert into app.classroom_schedules (
          id, classroom_id, scheduled_start_at, scheduled_end_at, schedule_status
        ) values (%s::uuid, %s::uuid, %s, %s, 'scheduled')
        """,
        (schedule_id, classroom_id, starts_at, ends_at),
    )
    if with_gathering:
        await conn.execute(
            """
            insert into app.gatherings (
              id, teacher_subject_id, title, scheduled_start_at,
              scheduled_end_at, lifecycle_status, visibility_status,
              request_id, request_fingerprint, created_by_subject_id
            ) values (%s::uuid, %s::uuid, %s, %s, %s,
                      'scheduled', 'visible', %s, %s, %s::uuid)
            """,
            (
                schedule_id,
                teacher_id,
                "Samling",
                starts_at,
                ends_at,
                f"seed:{schedule_id}",
                # `gatherings_request_fingerprint_check`: 64 lower-case hex.
                hashlib.sha256(schedule_id.encode("utf-8")).hexdigest(),
                teacher_id,
            ),
        )
    if session_lifecycle is not None:
        await conn.execute(
            """
            insert into app.classroom_sessions (
              id, classroom_id, schedule_id, lifecycle_status,
              started_at, ended_at, cancelled_at
            ) values (%s::uuid, %s::uuid, %s::uuid, %s,
                      case when %s in ('live','ended') then now() else null end,
                      case when %s = 'ended' then now() else null end, null)
            """,
            (
                str(uuid4()),
                classroom_id,
                schedule_id,
                session_lifecycle,
                session_lifecycle,
                session_lifecycle,
            ),
        )
    return schedule_id


async def test_a_finished_lesson_yields_the_now_slot_to_the_next_gathering(
    conn, monkeypatch
) -> None:
    monkeypatch.setattr(broadcast_repo, "pool", _Pool(conn))
    now = datetime.now(timezone.utc)
    teacher_id = await _seed_teacher(conn)
    classroom_id = await _seed_classroom(conn, teacher_id)

    # The measured shape: a held lesson whose booked window still spans now, a
    # gathering about to start, and yesterday's.
    held = await _seed_schedule(
        conn,
        classroom_id=classroom_id,
        teacher_id=teacher_id,
        starts_at=now - timedelta(minutes=30),
        ends_at=now + timedelta(minutes=30),
        session_lifecycle="ended",
    )
    upcoming = await _seed_schedule(
        conn,
        classroom_id=classroom_id,
        teacher_id=teacher_id,
        starts_at=now + timedelta(minutes=5),
        ends_at=now + timedelta(minutes=65),
        session_lifecycle="scheduled",
    )
    await _seed_schedule(
        conn,
        classroom_id=classroom_id,
        teacher_id=teacher_id,
        starts_at=now - timedelta(hours=22),
        ends_at=now - timedelta(hours=21),
        session_lifecycle="ended",
    )

    basis = await broadcast_repo.get_teacher_shared_broadcast_basis(
        classroom_id=classroom_id, as_of=now
    )

    assert basis is not None
    assert basis["gathering_id"] == upcoming, (
        "the finished lesson still holds the classroom's now-slot; the next "
        "gathering must win it"
    )
    assert basis["gathering_id"] != held


async def test_a_booked_window_with_no_session_keeps_the_now_slot(
    conn, monkeypatch
) -> None:
    """NULL is not `ended`.

    The clause reserves rank 1 for a session that has not ended.  A schedule
    with no session yields NULL for the lifecycle, and a booked meeting nobody
    has opened yet must keep its place rather than be read as finished.
    """

    monkeypatch.setattr(broadcast_repo, "pool", _Pool(conn))
    now = datetime.now(timezone.utc)
    teacher_id = await _seed_teacher(conn)
    classroom_id = await _seed_classroom(conn, teacher_id)

    booked = await _seed_schedule(
        conn,
        classroom_id=classroom_id,
        teacher_id=teacher_id,
        starts_at=now - timedelta(minutes=10),
        ends_at=now + timedelta(minutes=50),
        session_lifecycle=None,
    )
    await _seed_schedule(
        conn,
        classroom_id=classroom_id,
        teacher_id=teacher_id,
        starts_at=now + timedelta(hours=2),
        ends_at=now + timedelta(hours=3),
        session_lifecycle="scheduled",
    )

    basis = await broadcast_repo.get_teacher_shared_broadcast_basis(
        classroom_id=classroom_id, as_of=now
    )

    assert basis is not None
    assert basis["gathering_id"] == booked
    assert basis["session_lifecycle_status"] is None


async def test_a_classroom_with_no_gathering_row_has_a_standard_now(
    conn, monkeypatch
) -> None:

    monkeypatch.setattr(broadcast_repo, "pool", _Pool(conn))
    now = datetime.now(timezone.utc)
    teacher_id = await _seed_teacher(conn)
    classroom_id = await _seed_classroom(conn, teacher_id)

    await _seed_schedule(
        conn,
        classroom_id=classroom_id,
        teacher_id=teacher_id,
        starts_at=now - timedelta(minutes=10),
        ends_at=now + timedelta(minutes=50),
        session_lifecycle=None,
        with_gathering=False,
    )

    basis = await broadcast_repo.get_teacher_shared_broadcast_basis(
        classroom_id=classroom_id, as_of=now
    )

    assert basis is None, (
        "a schedule with no gathering row is not a broadcast candidate; the "
        "classroom's now is the standard mode, not a projection built from a "
        "half-existing gathering"
    )
