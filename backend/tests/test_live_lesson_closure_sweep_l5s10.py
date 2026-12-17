
from __future__ import annotations

import asyncio
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.rows import dict_row

from app.repositories import audience_resolutions as audience_repo
from app.repositories import gathering_conversations as conversation_repo
from app.repositories import live_lesson_closure as closure_repo
from app.repositories import live_lesson_closure_sweep as sweep_repo
from app.services import gathering_conversation_service
from app.services import live_lesson_closure_act_service as act_service
from app.services import live_lesson_closure_bound as bound
from app.services import live_lesson_closure_sweep_worker as sweep_worker
from app.services import live_lesson_promotion_service as promotion_service
from backend.bootstrap import baseline_v2

from ._scratch_database import drop_scratch_database


pytestmark = pytest.mark.anyio("asyncio")

ROOT_DIR = Path(__file__).resolve().parents[2]
BASELINE_V2_LOCK_PATH = (
    ROOT_DIR / "backend" / "supabase" / "baseline_v2_slots.lock.json"
)
SLOT_0136_PATH = (
    ROOT_DIR
    / "backend"
    / "supabase"
    / "baseline_v2_slots"
    / "V2_0136_classroom_conversation_promotion_provenance.sql"
)


def _admin_conninfo() -> str:
    if not os.getenv("DATABASE_URL"):
        pytest.skip("DATABASE_URL is required for isolated L5.S10 contract tests")
    values = conninfo_to_dict(os.environ["DATABASE_URL"])
    values["dbname"] = "postgres"
    return make_conninfo(**values)


def _database_conninfo(name: str) -> str:
    values = conninfo_to_dict(os.environ["DATABASE_URL"])
    values["dbname"] = name
    return make_conninfo(**values)


def _slot_paths() -> list[Path]:
    lock = json.loads(BASELINE_V2_LOCK_PATH.read_text(encoding="utf-8"))
    return [ROOT_DIR / entry["path"] for entry in lock["slots"]]


@contextmanager
def _isolated_database_ctx():
    name = f"aveli_l5s10_{uuid4().hex[:12]}"
    admin = _admin_conninfo()
    dsn = _database_conninfo(name)
    with psycopg.connect(admin, autocommit=True) as admin_conn:
        admin_conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    try:
        with psycopg.connect(dsn, autocommit=True) as conn:
            baseline_v2._ensure_local_substrate(conn)
            with conn.cursor() as cur:
                for path in _slot_paths():
                    cur.execute(path.read_text(encoding="utf-8"))
        yield dsn
    finally:
        drop_scratch_database(admin, name)


@pytest.fixture(scope="module")
def isolated_database():
    with _isolated_database_ctx() as dsn:
        yield dsn


class _Ctx:
    def __init__(self, conn) -> None:  # noqa: ANN001
        self._conn = conn

    async def __aenter__(self):
        return self._conn

    async def __aexit__(self, *_args) -> None:  # noqa: ANN001
        return None


class _Pool:
    def __init__(self, conn) -> None:  # noqa: ANN001
        self._conn = conn

    def connection(self) -> _Ctx:
        return _Ctx(self._conn)


@contextmanager
def _pinned_pools(monkeypatch, conn) -> None:  # noqa: ANN001
    pinned = _Pool(conn)
    for module in (
        closure_repo,
        sweep_repo,
        conversation_repo,
        audience_repo,
        gathering_conversation_service,
        promotion_service,
        act_service,
    ):
        monkeypatch.setattr(module, "pool", pinned)
    yield pinned


# --- Seeding -----------------------------------------------------------------


def _seed_subject(conn: psycopg.Connection, role: str = "learner") -> str:
    user_id = str(uuid4())
    with conn.cursor() as cur:
        cur.execute(
            "insert into auth.users (id, email) values (%s, %s)",
            (user_id, f"{user_id}@example.test"),
        )
        cur.execute(
            "insert into app.auth_subjects (user_id, email, role) "
            "values (%s, %s, %s::app.auth_subject_role)",
            (user_id, f"{user_id}@example.test", role),
        )
    return user_id


def _seed_classroom(conn: psycopg.Connection, teacher_id: str) -> str:
    course_id, group_id, classroom_id = str(uuid4()), str(uuid4()), str(uuid4())
    with conn.cursor() as cur:
        cur.execute(
            """
            insert into app.courses (
              id, teacher_id, title, slug, course_group_id, group_position,
              visibility, content_ready, sellable, drip_enabled
            ) values (%s::uuid, %s::uuid, 'L5.S10 sweep', %s, %s::uuid, 0,
                      'draft', false, false, false)
            """,
            (course_id, teacher_id, f"sweep-{course_id}", group_id),
        )
        cur.execute(
            """
            insert into app.classrooms (
              id, course_id, course_group_id, owner_subject_id,
              created_by_subject_id, lifecycle_status
            ) values (%s::uuid, %s::uuid, %s::uuid, %s::uuid, %s::uuid, 'active')
            """,
            (classroom_id, course_id, group_id, teacher_id, teacher_id),
        )
    return classroom_id


def _seed_gathering(conn: psycopg.Connection, teacher_id: str) -> str:
    gathering_id = str(uuid4())
    fp = "a" * 64
    with conn.cursor() as cur:
        cur.execute(
            """
            insert into app.gatherings (
              id, teacher_subject_id, title, scheduled_start_at, scheduled_end_at,
              lifecycle_status, visibility_status, request_id, request_fingerprint,
              created_by_subject_id
            ) values (%s::uuid, %s::uuid, 'Sweep Gathering', now(),
                      now() + interval '1 hour', 'scheduled', 'visible', %s, %s,
                      %s::uuid)
            """,
            (gathering_id, teacher_id, f"g-{gathering_id}", fp, teacher_id),
        )
        cur.execute(
            """
            insert into app.gathering_audience_definitions (
              id, gathering_id, audience_type, criteria, criteria_fingerprint,
              definition_status, created_by_subject_id
            ) values (%s::uuid, %s::uuid, 'specific_classrooms', '{}'::jsonb, %s,
                      'active', %s::uuid)
            """,
            (str(uuid4()), gathering_id, fp, teacher_id),
        )
    return gathering_id


def _seed_session(
    conn,  # noqa: ANN001
    *,
    gathering_id: str,
    classroom_id: str,
    lifecycle: str,
    ended_minutes_ago: int | None = None,
    make_schedule: bool = True,
) -> str:
    session_id = str(uuid4())
    with conn.cursor() as cur:
        if make_schedule:
            cur.execute(
                """
                insert into app.classroom_schedules (
                  id, classroom_id, scheduled_start_at, scheduled_end_at,
                  schedule_status
                ) values (%s::uuid, %s::uuid, now(), now() + interval '1 hour',
                          'scheduled')
                on conflict (id) do nothing
                """,
                (gathering_id, classroom_id),
            )
        ended_at = (
            f"now() - interval '{ended_minutes_ago} minutes'"
            if ended_minutes_ago is not None
            else "null"
        )
        # `classroom_sessions_lifecycle_timestamp_check` requires
        # `started_at <= ended_at`, so a lesson that closed long ago must have
        # started longer ago still.
        started_minutes = (ended_minutes_ago or 0) + 60
        started = (
            f"now() - interval '{started_minutes} minutes'"
            if lifecycle in ("live", "ended")
            else "null"
        )
        cancelled = "now()" if lifecycle == "cancelled" else "null"
        cur.execute(
            f"""
            insert into app.classroom_sessions (
              id, classroom_id, schedule_id, lifecycle_status,
              started_at, ended_at, cancelled_at
            ) values (%s::uuid, %s::uuid, %s::uuid, %s,
                      {started}, {ended_at if lifecycle == 'ended' else 'null'},
                      {cancelled})
            """,  # noqa: S608
            (session_id, classroom_id, gathering_id, lifecycle),
        )
    return session_id


def _seed_conversation(conn, gathering_id: str, *, messages: int = 2) -> str:  # noqa: ANN001
    conversation_id = str(uuid4())
    author = _seed_subject(conn, "learner")
    with conn.cursor() as cur:
        cur.execute(
            "insert into app.gathering_conversations (id, gathering_id) "
            "values (%s::uuid, %s::uuid)",
            (conversation_id, gathering_id),
        )
        for index in range(1, messages + 1):
            cur.execute(
                """
                insert into app.gathering_conversation_messages (
                  id, conversation_id, message_sequence, author_subject_id,
                  message_body, visibility_state
                ) values (%s::uuid, %s::uuid, %s, %s::uuid, %s, 'accepted')
                """,
                (str(uuid4()), conversation_id, index, author, f"ord {index}"),
            )
    return conversation_id


class _Lesson:
    def __init__(self, **kw) -> None:
        self.__dict__.update(kw)


def _seed_lesson(
    dsn: str,
    *,
    lifecycle: str = "ended",
    ended_minutes_ago: int | None = 30,
    messages: int = 2,
    opened_minutes_ago: int | None = None,
) -> _Lesson:
    with psycopg.connect(dsn, autocommit=True) as conn:
        teacher = _seed_subject(conn, "teacher")
        classroom = _seed_classroom(conn, teacher)
        gathering = _seed_gathering(conn, teacher)
        _seed_session(
            conn,
            gathering_id=gathering,
            classroom_id=classroom,
            lifecycle=lifecycle,
            ended_minutes_ago=ended_minutes_ago,
        )
        conversation = _seed_conversation(conn, gathering, messages=messages)
        if opened_minutes_ago is not None:
            conn.execute(
                "update app.gathering_conversations "
                f"set offer_opened_at = now() - interval '{opened_minutes_ago} minutes' "  # noqa: S608
                "where id = %s::uuid",
                (conversation,),
            )
    return _Lesson(
        teacher=teacher,
        classroom=classroom,
        gathering=gathering,
        conversation=conversation,
    )


async def _open(dsn: str):
    return await psycopg.AsyncConnection.connect(
        dsn, row_factory=dict_row, autocommit=True
    )


def _rows(conn, conversation_id) -> int:  # noqa: ANN001
    return conn.execute(
        "select count(*) from app.gathering_conversation_messages "
        "where conversation_id = %s::uuid",
        (conversation_id,),
    ).fetchone()[0]


async def _due(conn, *, minutes_from_now: int = 0) -> list[dict]:  # noqa: ANN001
    return await sweep_repo.list_due_closures(
        as_of=datetime.now(timezone.utc) + timedelta(minutes=minutes_from_now),
        patience_bound=bound.CLOSURE_PATIENCE_BOUND,
        ceiling=bound.CLOSURE_CEILING,
        limit=50,
        conn=conn,
    )


# --- The durations are the amendment's ---------------------------------------


def test_the_sweep_defines_no_duration_of_its_own():
    worker = Path(sweep_worker.__file__).read_text(encoding="utf-8")
    selection = Path(sweep_repo.__file__).read_text(encoding="utf-8")

    # No duration is constructed in either module.
    assert "timedelta(" not in worker
    assert "timedelta(" not in selection

    assert bound.CLOSURE_PATIENCE_BOUND == timedelta(minutes=10)
    assert bound.CLOSURE_CEILING == timedelta(hours=1)
    assert bound.BOUND_AUTHORITY_ID == (
        "LLCA-CLOSURE-WINDOW-BOUND-AMENDMENT-2026-08-07-v1"
    )


def test_the_sweep_does_not_touch_d_graces_worker():
    """A second pass inside D-GRACE's instrument is what the Boundary forbids."""
    worker = Path(sweep_worker.__file__).read_text(encoding="utf-8")
    body = worker.split('"""', 2)[2]
    assert "classroom_overtime_closure_worker" not in body
    assert "studio_classroom_service" not in body


# --- "once the patience bound has elapsed AND NOT BEFORE" ---------------------


async def test_a_lesson_inside_its_patience_bound_is_left_alone(
    isolated_database, monkeypatch
):
    """The half a naive implementation fails.

    Nine minutes after closure, with the bound at ten, the lesson is not due and
    a sweep running now must not touch it.
    """
    lesson = _seed_lesson(isolated_database, ended_minutes_ago=9)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            due = await _due(conn)
            resolved = await sweep_worker.run_once()
    finally:
        await conn.close()

    assert lesson.gathering not in [row["gathering_id"] for row in due]
    assert resolved >= 0
    with psycopg.connect(isolated_database, autocommit=True) as check:
        assert _rows(check, lesson.conversation) == 2
        cleared = check.execute(
            "select contents_cleared_at from app.gathering_conversations "
            "where id = %s::uuid",
            (lesson.conversation,),
        ).fetchone()[0]
    assert cleared is None


async def test_the_teacher_absent_lesson_is_removed_once_the_bound_elapses(
    isolated_database, monkeypatch
):
    """The ordinary case: nobody came, ten minutes passed, everything goes.

    `LLCA` §3.5's no-action default, reached by the bound expiring — which is
    what the amendment §2.1 requires and what has never happened before this
    slice, because the act had no unattended caller.
    """
    lesson = _seed_lesson(isolated_database, ended_minutes_ago=11)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            due = await _due(conn)
            resolved = await sweep_worker.run_once()
    finally:
        await conn.close()

    assert lesson.gathering in [row["gathering_id"] for row in due]
    assert resolved >= 1
    with psycopg.connect(isolated_database, autocommit=True) as check:
        assert _rows(check, lesson.conversation) == 0
        cleared = check.execute(
            "select contents_cleared_at from app.gathering_conversations "
            "where id = %s::uuid",
            (lesson.conversation,),
        ).fetchone()[0]
        # Nothing was promoted: the sweep passes no save set.
        promoted = check.execute(
            "select count(*) from app.classroom_conversation_message_promotions "
            "where source_gathering_id = %s::uuid",
            (lesson.gathering,),
        ).fetchone()[0]
    assert cleared is not None
    assert promoted == 0


# --- "a lesson whose closure window was opened is not removed until the ceiling"


async def test_an_opened_window_holds_the_lesson_past_the_patience_bound(
    isolated_database, monkeypatch
):
    """Opened at minute 5, now minute 30: past ten minutes, inside the hour."""
    lesson = _seed_lesson(
        isolated_database, ended_minutes_ago=30, opened_minutes_ago=25
    )

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            due = await _due(conn)
    finally:
        await conn.close()

    assert lesson.gathering not in [row["gathering_id"] for row in due]


async def test_an_opened_window_is_removed_at_the_ceiling(
    isolated_database, monkeypatch
):
    """Sixty-one minutes after closure, the ceiling has passed regardless."""
    lesson = _seed_lesson(
        isolated_database, ended_minutes_ago=61, opened_minutes_ago=55
    )

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            due = await _due(conn)
            resolved = await sweep_worker.run_once()
    finally:
        await conn.close()

    assert lesson.gathering in [row["gathering_id"] for row in due]
    assert resolved >= 1
    with psycopg.connect(isolated_database, autocommit=True) as check:
        assert _rows(check, lesson.conversation) == 0


async def test_opened_then_dismissed_still_resolves_at_the_ceiling(
    isolated_database, monkeypatch
):
    """Dismissal writes nothing, so the ceiling still governs.

    Pass 9 pinned that a teacher who dismisses and returns is offered the window
    again, precisely because dismissal writes nothing. The sweep must not
    quietly contradict it by treating a dismissed window as unopened and
    removing at ten minutes.
    """
    lesson = _seed_lesson(
        isolated_database, ended_minutes_ago=20, opened_minutes_ago=18
    )
    # A dismissal: no write of any kind. Nothing to simulate but the absence.

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            inside = await _due(conn)
            past_ceiling = await _due(conn, minutes_from_now=45)
    finally:
        await conn.close()

    assert lesson.gathering not in [row["gathering_id"] for row in inside]
    assert lesson.gathering in [row["gathering_id"] for row in past_ceiling]


# --- "no lesson is removed twice" --------------------------------------------


async def test_a_lesson_is_never_removed_twice(isolated_database, monkeypatch):
    lesson = _seed_lesson(isolated_database, ended_minutes_ago=11)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            await sweep_worker.run_once()
            second_due = await _due(conn)
            second = await sweep_worker.run_once()
    finally:
        await conn.close()

    # Once `contents_cleared_at` is set the lesson leaves the selection, so the
    # second sweep cannot reach it again.
    assert lesson.gathering not in [row["gathering_id"] for row in second_due]
    assert second == 0
    with psycopg.connect(isolated_database, autocommit=True) as check:
        assert _rows(check, lesson.conversation) == 0


# --- "a removal that fails is retried on a later sweep" ----------------------


async def test_a_failed_removal_is_retried_and_never_skipped(
    isolated_database, monkeypatch
):
    """Fail-closed per lesson, and the lesson stays selectable."""
    lesson = _seed_lesson(isolated_database, ended_minutes_ago=11)

    calls = {"n": 0}
    real = act_service.run_closure_sequence

    async def _flaky(**kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("transient")
        return await real(**kwargs)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            monkeypatch.setattr(act_service, "run_closure_sequence", _flaky)
            first = await sweep_worker.run_once()

            # Still selectable: nothing was set, so it is due again.
            still_due = await _due(conn)

            second = await sweep_worker.run_once()
    finally:
        await conn.close()

    assert first == 0
    assert [row["gathering_id"] for row in still_due] == [lesson.gathering]
    assert second == 1
    with psycopg.connect(isolated_database, autocommit=True) as check:
        assert _rows(check, lesson.conversation) == 0


async def test_one_stuck_lesson_does_not_block_the_others(
    isolated_database, monkeypatch
):
    stuck = _seed_lesson(isolated_database, ended_minutes_ago=40)
    healthy = _seed_lesson(isolated_database, ended_minutes_ago=20)

    real = act_service.run_closure_sequence

    async def _selective(**kwargs):
        if kwargs.get("gathering_id") == stuck.gathering:
            raise RuntimeError("stuck")
        return await real(**kwargs)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            monkeypatch.setattr(act_service, "run_closure_sequence", _selective)
            resolved = await sweep_worker.run_once()
    finally:
        await conn.close()

    assert resolved == 1
    with psycopg.connect(isolated_database, autocommit=True) as check:
        assert _rows(check, stuck.conversation) == 2
        assert _rows(check, healthy.conversation) == 0


# --- The predicate, attacked --------------------------------------------------


async def test_a_gathering_with_a_live_session_is_never_selected(
    isolated_database, monkeypatch
):
    lesson = _seed_lesson(isolated_database, ended_minutes_ago=90)

    with psycopg.connect(isolated_database, autocommit=True) as conn:
        # A second session on the same Gathering, currently live.
        _seed_session(
            conn,
            gathering_id=lesson.gathering,
            classroom_id=lesson.classroom,
            lifecycle="live",
            make_schedule=False,
        )

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            due = await _due(conn)
            resolved = await sweep_worker.run_once()
    finally:
        await conn.close()

    assert lesson.gathering not in [row["gathering_id"] for row in due]
    assert resolved >= 0
    with psycopg.connect(isolated_database, autocommit=True) as check:
        assert _rows(check, lesson.conversation) == 2


@pytest.mark.parametrize("lifecycle", ("draft", "scheduled", "live", "cancelled"))
async def test_only_an_ended_lesson_is_selected(
    isolated_database, monkeypatch, lifecycle
):
    """`cancelled` is not a closure: it never broadcast and has no contents."""
    lesson = _seed_lesson(
        isolated_database, lifecycle=lifecycle, ended_minutes_ago=None
    )

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            due = await _due(conn, minutes_from_now=180)
    finally:
        await conn.close()

    assert lesson.gathering not in [row["gathering_id"] for row in due]


async def test_a_gathering_with_no_conversation_is_not_selected(
    isolated_database, monkeypatch
):
    """Nothing to remove, so nothing to select. Not an error."""
    with psycopg.connect(isolated_database, autocommit=True) as conn:
        teacher = _seed_subject(conn, "teacher")
        classroom = _seed_classroom(conn, teacher)
        gathering = _seed_gathering(conn, teacher)
        _seed_session(
            conn,
            gathering_id=gathering,
            classroom_id=classroom,
            lifecycle="ended",
            ended_minutes_ago=120,
        )

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            due = await _due(conn)
    finally:
        await conn.close()

    assert gathering not in [row["gathering_id"] for row in due]


async def test_the_batch_is_bounded_and_drains_oldest_first(
    isolated_database, monkeypatch
):
    older = _seed_lesson(isolated_database, ended_minutes_ago=200)
    newer = _seed_lesson(isolated_database, ended_minutes_ago=20)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            unbounded = await _due(conn)
            bounded = await sweep_repo.list_due_closures(
                as_of=datetime.now(timezone.utc),
                patience_bound=bound.CLOSURE_PATIENCE_BOUND,
                ceiling=bound.CLOSURE_CEILING,
                limit=1,
                conn=conn,
            )
    finally:
        await conn.close()

    ids = [row["gathering_id"] for row in unbounded]
    assert ids.index(older.gathering) < ids.index(newer.gathering)
    # And the limit is honoured.
    assert len(bounded) == 1


# --- Nothing in the sweep changes closure or the bound ------------------------


async def test_the_sweep_changes_no_session_lifecycle(
    isolated_database, monkeypatch
):
    """*"nothing in the sweep can change when a lesson closes"*."""
    lesson = _seed_lesson(isolated_database, ended_minutes_ago=11)

    with psycopg.connect(isolated_database, autocommit=True) as conn:
        before = conn.execute(
            "select lifecycle_status, started_at, ended_at from "
            "app.classroom_sessions where schedule_id = %s::uuid",
            (lesson.gathering,),
        ).fetchall()

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            await sweep_worker.run_once()
    finally:
        await conn.close()

    with psycopg.connect(isolated_database, autocommit=True) as check:
        after = check.execute(
            "select lifecycle_status, started_at, ended_at from "
            "app.classroom_sessions where schedule_id = %s::uuid",
            (lesson.gathering,),
        ).fetchall()

    assert after == before


async def test_the_sweep_leaves_the_opening_record_standing(
    isolated_database, monkeypatch
):
    lesson = _seed_lesson(
        isolated_database, ended_minutes_ago=61, opened_minutes_ago=55
    )

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            await sweep_worker.run_once()
    finally:
        await conn.close()

    with psycopg.connect(isolated_database, autocommit=True) as check:
        row = check.execute(
            "select offer_opened_at, contents_cleared_at from "
            "app.gathering_conversations where id = %s::uuid",
            (lesson.conversation,),
        ).fetchone()

    assert row[1] is not None, "the removal ran"
    assert row[0] is not None, "and the opening record survived it"


# --- The property that makes on-by-default safe ------------------------------


@contextmanager
def _database_without_slot_0136():
    name = f"aveli_l5s10_no136_{uuid4().hex[:12]}"
    admin = _admin_conninfo()
    dsn = _database_conninfo(name)
    with psycopg.connect(admin, autocommit=True) as admin_conn:
        admin_conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    try:
        with psycopg.connect(dsn, autocommit=True) as conn:
            baseline_v2._ensure_local_substrate(conn)
            with conn.cursor() as cur:
                lock = json.loads(
                    BASELINE_V2_LOCK_PATH.read_text(encoding="utf-8")
                )
                for entry in lock["slots"]:
                    if int(entry["slot"]) >= 136:
                        continue
                    cur.execute(
                        (ROOT_DIR / entry["path"]).read_text(encoding="utf-8")
                    )
        yield dsn
    finally:
        drop_scratch_database(admin, name)


async def test_a_database_without_slot_0136_removes_nothing_and_fails_loudly(
    monkeypatch,
):
    with _database_without_slot_0136() as dsn:
        # A lesson well past its bound: the only reason it is not swept is the
        # missing column.
        with psycopg.connect(dsn, autocommit=True) as conn:
            teacher = _seed_subject(conn, "teacher")
            classroom = _seed_classroom(conn, teacher)
            gathering = _seed_gathering(conn, teacher)
            _seed_session(
                conn,
                gathering_id=gathering,
                classroom_id=classroom,
                lifecycle="ended",
                ended_minutes_ago=120,
            )
            conversation = _seed_conversation(conn, gathering, messages=3)
            # The column really is absent.
            missing = conn.execute(
                "select count(*) from information_schema.columns "
                "where table_schema = 'app' "
                "and table_name = 'gathering_conversations' "
                "and column_name = 'offer_opened_at'"
            ).fetchone()[0]
        assert missing == 0

        conn = await _open(dsn)
        try:
            with _pinned_pools(monkeypatch, conn):
                # The selection fails rather than returning an empty set: an
                # undefined column is an error, and the sweep must not mistake
                # it for "nothing is due".
                with pytest.raises(psycopg.errors.UndefinedColumn):
                    await _due(conn)

                # And the cycle survives it: `run_once` propagates, the poll
                # loop logs and keeps going. What matters is what it did not do.
                with pytest.raises(psycopg.errors.UndefinedColumn):
                    await sweep_worker.run_once()
        finally:
            await conn.close()

        with psycopg.connect(dsn, autocommit=True) as check:
            # Nothing removed. Not one message, and no removal recorded.
            assert _rows(check, conversation) == 3
            cleared = check.execute(
                "select contents_cleared_at from app.gathering_conversations "
                "where id = %s::uuid",
                (conversation,),
            ).fetchone()[0]
        assert cleared is None


async def test_the_poll_loop_survives_a_failing_cycle(monkeypatch):
    """Every cycle logs and the loop keeps running — it does not die silently."""
    calls = {"n": 0}

    async def _always_fails(**_kwargs):
        calls["n"] += 1
        raise psycopg.errors.UndefinedColumn("offer_opened_at does not exist")

    monkeypatch.setattr(sweep_worker, "run_once", _always_fails)

    task = asyncio.create_task(
        sweep_worker._poll_loop(poll_interval_seconds=0, batch_size=1)
    )
    await asyncio.sleep(0.05)
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass

    # It kept cycling rather than dying on the first failure.
    assert calls["n"] > 1
