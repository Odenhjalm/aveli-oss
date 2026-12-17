
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.rows import dict_row

from app.repositories import audience_resolutions as audience_repo
from app.repositories import gathering_conversations as conversation_repo
from app.repositories import live_lesson_closure as closure_repo
from app.repositories import live_lesson_closure_offer as offer_repo
from app.services import gathering_conversation_service
from app.services import live_lesson_closure_service as closure_service
from app.services import live_lesson_closure_act_service as act_service
from app.services import live_lesson_closure_window_service as window_service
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
        pytest.skip("DATABASE_URL is required for isolated L5.S4 contract tests")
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
    name = f"aveli_l5s4w_{uuid4().hex[:12]}"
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
        offer_repo,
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
            ) values (%s::uuid, %s::uuid, 'L5.S4 window', %s, %s::uuid, 0,
                      'draft', false, false, false)
            """,
            (course_id, teacher_id, f"win-{course_id}", group_id),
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
            ) values (%s::uuid, %s::uuid, 'Window Gathering', now(),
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


def _seed_session(conn, *, gathering_id, classroom_id, lifecycle="ended") -> None:  # noqa: ANN001
    with conn.cursor() as cur:
        cur.execute(
            """
            insert into app.classroom_schedules (
              id, classroom_id, scheduled_start_at, scheduled_end_at, schedule_status
            ) values (%s::uuid, %s::uuid, now(), now() + interval '1 hour',
                      'scheduled')
            on conflict (id) do nothing
            """,
            (gathering_id, classroom_id),
        )
        cur.execute(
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
                gathering_id,
                lifecycle,
                lifecycle,
                lifecycle,
            ),
        )


def _seed_message(conn, *, conversation_id, author, seq, state="accepted", body="ord"):  # noqa: ANN001
    message_id = str(uuid4())
    with conn.cursor() as cur:
        cur.execute(
            """
            insert into app.gathering_conversation_messages (
              id, conversation_id, message_sequence, author_subject_id,
              message_body, visibility_state
            ) values (%s::uuid, %s::uuid, %s, %s::uuid, %s, %s)
            """,
            (message_id, conversation_id, seq, author, body, state),
        )
    return message_id


class _Lesson:
    def __init__(self, **kw) -> None:
        self.__dict__.update(kw)


def _seed_lesson(dsn: str, *, lifecycle: str = "ended", messages: int = 3) -> _Lesson:
    with psycopg.connect(dsn, autocommit=True) as conn:
        teacher = _seed_subject(conn, "teacher")
        other_teacher = _seed_subject(conn, "teacher")
        learner = _seed_subject(conn, "learner")
        classroom = _seed_classroom(conn, teacher)
        gathering = _seed_gathering(conn, teacher)
        _seed_session(
            conn,
            gathering_id=gathering,
            classroom_id=classroom,
            lifecycle=lifecycle,
        )
        conversation = str(uuid4())
        with conn.cursor() as cur:
            cur.execute(
                "insert into app.gathering_conversations (id, gathering_id) "
                "values (%s::uuid, %s::uuid)",
                (conversation, gathering),
            )
        ids = [
            _seed_message(
                conn,
                conversation_id=conversation,
                author=learner,
                seq=i,
                body=f"reflection {i}",
            )
            for i in range(1, messages + 1)
        ]
    return _Lesson(
        teacher=teacher,
        other_teacher=other_teacher,
        learner=learner,
        classroom=classroom,
        gathering=gathering,
        conversation=conversation,
        message_ids=ids,
    )


async def _open(dsn: str):
    return await psycopg.AsyncConnection.connect(
        dsn, row_factory=dict_row, autocommit=True
    )


def _gathering_rows(conn, conversation_id) -> int:  # noqa: ANN001
    return conn.execute(
        "select count(*) from app.gathering_conversation_messages "
        "where conversation_id = %s::uuid",
        (conversation_id,),
    ).fetchone()[0]


# --- The window's projection --------------------------------------------------


async def test_the_window_is_offered_to_the_owning_teacher_with_its_items(
    isolated_database, monkeypatch
):
    lesson = _seed_lesson(isolated_database)
    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            window = await window_service.read_closure_window(
                gathering_id=lesson.gathering, subject_id=lesson.teacher
            )
    finally:
        await conn.close()

    assert window.state == "offered"
    assert len(window.items) == 3
    assert all(item.promotable for item in window.items)
    # The destination is backend-resolved and projected, never client-computed.
    assert window.target_classroom_id == UUID(lesson.classroom)
    sequences = [item.message_sequence for item in window.items]
    assert sequences == sorted(sequences)


async def test_a_learner_and_a_non_owning_teacher_are_refused(
    isolated_database, monkeypatch
):
    """`LLCA` §5 — no learner participates in or observes selection."""
    lesson = _seed_lesson(isolated_database)
    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            for subject in (lesson.learner, lesson.other_teacher):
                with pytest.raises(window_service.ClosureWindowForbiddenError):
                    await window_service.read_closure_window(
                        gathering_id=lesson.gathering, subject_id=subject
                    )
    finally:
        await conn.close()


async def test_a_teacher_arriving_after_removal_is_told_so_plainly(
    isolated_database, monkeypatch
):
    lesson = _seed_lesson(isolated_database, messages=2)
    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            await act_service.remove_conversation_contents(
                conversation_id=lesson.conversation
            )
            window = await window_service.read_closure_window(
                gathering_id=lesson.gathering, subject_id=lesson.teacher
            )
    finally:
        await conn.close()

    assert window.state == "already_removed"
    assert window.items == []


async def test_a_tombstoned_authors_item_is_listed_but_marked_unpromotable(
    isolated_database, monkeypatch
):
    """Finding B, made visible before the choice instead of after it."""
    lesson = _seed_lesson(isolated_database, messages=1)
    with psycopg.connect(isolated_database, autocommit=True) as conn:
        conn.execute(
            """
            update app.auth_subjects
               set deletion_state = 'tombstoned',
                   deletion_requested_at = now(), tombstoned_at = now()
             where user_id = %s::uuid
            """,
            (lesson.learner,),
        )

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            window = await window_service.read_closure_window(
                gathering_id=lesson.gathering, subject_id=lesson.teacher
            )
    finally:
        await conn.close()

    assert window.state == "offered"
    assert len(window.items) == 1
    assert window.items[0].author_state == "tombstoned"
    assert window.items[0].promotable is False




async def test_an_empty_save_is_refused_and_removes_nothing(
    isolated_database, monkeypatch
):
    lesson = _seed_lesson(isolated_database, messages=3)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            with pytest.raises(window_service.ClosureWindowEmptySaveError):
                await window_service.save_closure_window(
                    gathering_id=lesson.gathering,
                    subject_id=lesson.teacher,
                    saved_message_ids=[],
                )
    finally:
        await conn.close()

    with psycopg.connect(isolated_database, autocommit=True) as check:
        # Refused means nothing happened: the contents stand and the window is
        # still open.
        assert _gathering_rows(check, lesson.conversation) == 3
        cleared = check.execute(
            "select contents_cleared_at from app.gathering_conversations "
            "where id = %s::uuid",
            (lesson.conversation,),
        ).fetchone()[0]
    assert cleared is None




async def test_saving_something_pins_it_and_removes_everything_else(
    isolated_database, monkeypatch
):
    """The window's whole promise, end to end through the caller that exists."""
    lesson = _seed_lesson(isolated_database, messages=3)
    saved = lesson.message_ids[:2]

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            result = await window_service.save_closure_window(
                gathering_id=lesson.gathering,
                subject_id=lesson.teacher,
                saved_message_ids=saved,
            )
    finally:
        await conn.close()

    assert result.saved_count == 2
    assert result.target_classroom_id == UUID(lesson.classroom)
    assert result.contents_removed is True

    with psycopg.connect(isolated_database, autocommit=True) as check:
        # Everything on the Gathering side is gone.
        assert _gathering_rows(check, lesson.conversation) == 0
        # Pin saved messages in the permanent conversation.
        rows = check.execute(
            """
            select m.message_body, p.pin_status
              from app.classroom_conversation_message_promotions pr
              join app.classroom_conversation_messages m on m.id = pr.message_id
              left join app.classroom_conversation_pins p
                on p.message_id = m.id and p.pin_status = 'active'
             where pr.source_gathering_id = %s::uuid
             order by m.message_sequence
            """,
            (lesson.gathering,),
        ).fetchall()

    assert len(rows) == 2
    assert [row[0] for row in rows] == ["reflection 1", "reflection 2"]
    assert all(row[1] == "active" for row in rows)


async def test_a_non_owner_cannot_save_on_a_stale_projection(
    isolated_database, monkeypatch
):
    """Ownership is re-resolved at save, not trusted from the read."""
    lesson = _seed_lesson(isolated_database, messages=2)
    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            with pytest.raises(window_service.ClosureWindowForbiddenError):
                await window_service.save_closure_window(
                    gathering_id=lesson.gathering,
                    subject_id=lesson.other_teacher,
                    saved_message_ids=lesson.message_ids,
                )
    finally:
        await conn.close()

    with psycopg.connect(isolated_database, autocommit=True) as check:
        # A refused save removes nothing.
        assert _gathering_rows(check, lesson.conversation) == 2


async def test_promotion_runs_before_removal_through_the_window(
    isolated_database, monkeypatch
):
    """If removal ran first, a failed save would already have destroyed the content."""
    lesson = _seed_lesson(isolated_database, messages=2)

    async def _explode(**_kwargs):
        raise RuntimeError("promotion failed")

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            monkeypatch.setattr(promotion_service, "promote_items", _explode)
            with pytest.raises(RuntimeError):
                await window_service.save_closure_window(
                    gathering_id=lesson.gathering,
                    subject_id=lesson.teacher,
                    saved_message_ids=[lesson.message_ids[0]],
                )
    finally:
        await conn.close()

    with psycopg.connect(isolated_database, autocommit=True) as check:
        assert _gathering_rows(check, lesson.conversation) == 2
        cleared = check.execute(
            "select contents_cleared_at from app.gathering_conversations "
            "where id = %s::uuid",
            (lesson.conversation,),
        ).fetchone()[0]
    assert cleared is None


async def test_the_window_is_not_offered_before_the_lesson_closes(
    isolated_database, monkeypatch
):
    """No selection control exists during the lesson — the form's whole point.

    The offer's bound is "before removal", so the *selection service* answers
    for a live lesson too; what makes the window a closure surface is that it
    mounts at `'ended'`. This asserts the closure act itself refuses to run
    while the lesson is live, so a save submitted early cannot remove anything.
    """
    lesson = _seed_lesson(isolated_database, lifecycle="live", messages=2)
    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            # A real save set: the point is that the act refuses while the
            # lesson is live, not that an empty submission is refused.
            result = await window_service.save_closure_window(
                gathering_id=lesson.gathering,
                subject_id=lesson.teacher,
                saved_message_ids=[lesson.message_ids[0]],
            )
    finally:
        await conn.close()

    assert result.contents_removed is False
    with psycopg.connect(isolated_database, autocommit=True) as check:
        assert _gathering_rows(check, lesson.conversation) == 2




def test_the_bound_measures_patience_and_the_opening_pauses_it():
    """The whole rule, asserted in one place because it lives in one place.

    Removal is due at `ended_at + patience`, unless the window was opened, in
    which case it is due at `ended_at + ceiling`.
    """
    ended = datetime(2026, 8, 7, 12, 0, tzinfo=timezone.utc)
    patience = timedelta(minutes=10)
    ceiling = timedelta(hours=6)

    # Nobody came. The teacher-absent case, which is the design driver.
    absent = closure_service.removal_due_at(
        ended_at=ended,
        offer_opened_at=None,
        patience_bound=patience,
        ceiling=ceiling,
    )
    assert absent.due_at == ended + patience
    assert absent.basis == closure_service.REMOVAL_BASIS_PATIENCE

    # A teacher began. The patience bound stops governing.
    began = closure_service.removal_due_at(
        ended_at=ended,
        offer_opened_at=ended + timedelta(minutes=3),
        patience_bound=patience,
        ceiling=ceiling,
    )
    assert began.due_at == ended + ceiling
    assert began.basis == closure_service.REMOVAL_BASIS_CEILING
    # And a teacher who opened at minute 9 is not removed at minute 10.
    assert began.due_at > ended + patience


def test_neither_duration_is_defaulted_in_code():
    """The ceiling is undecided, so nothing may supply one by looking constant.

    `removal_due_at` takes both durations as required keyword arguments. A
    module-level default would let an undecided number reach runtime dressed as
    a constant — which is how the last two passes' bad readings travelled.
    """
    import inspect

    signature = inspect.signature(closure_service.removal_due_at)
    for name in ("patience_bound", "ceiling"):
        parameter = signature.parameters[name]
        assert parameter.default is inspect.Parameter.empty

    # And the module constructs no duration of its own — `timedelta` appears
    # only as a parameter type, never as a value. A constructed duration here
    # would be a number this authority was not given.
    source = Path(closure_service.__file__).read_text(encoding="utf-8")
    assert "timedelta(" not in source


# --- Opening is not reading ---------------------------------------------------


async def test_reading_the_offer_does_not_pause_the_bound(
    isolated_database, monkeypatch
):
    """Any page load reads. Reading must not start the ceiling."""
    lesson = _seed_lesson(isolated_database, messages=2)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            await window_service.read_closure_window(
                gathering_id=lesson.gathering, subject_id=lesson.teacher
            )
    finally:
        await conn.close()

    with psycopg.connect(isolated_database, autocommit=True) as check:
        opened = check.execute(
            "select offer_opened_at from app.gathering_conversations "
            "where id = %s::uuid",
            (lesson.conversation,),
        ).fetchone()[0]
    assert opened is None


async def test_opening_the_window_records_it_once(isolated_database, monkeypatch):
    """Opening pauses the bound, and reopening does not restart the ceiling."""
    lesson = _seed_lesson(isolated_database, messages=2)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            first = await window_service.open_closure_window(
                gathering_id=lesson.gathering, subject_id=lesson.teacher
            )
            with psycopg.connect(isolated_database, autocommit=True) as probe:
                after_first = probe.execute(
                    "select offer_opened_at from app.gathering_conversations "
                    "where id = %s::uuid",
                    (lesson.conversation,),
                ).fetchone()[0]

            await window_service.open_closure_window(
                gathering_id=lesson.gathering, subject_id=lesson.teacher
            )
    finally:
        await conn.close()

    with psycopg.connect(isolated_database, autocommit=True) as check:
        after_second = check.execute(
            "select offer_opened_at from app.gathering_conversations "
            "where id = %s::uuid",
            (lesson.conversation,),
        ).fetchone()[0]

    assert first.state == "offered"
    assert after_first is not None
    # The pause began when the teacher first arrived, not on the latest reopen.
    assert after_second == after_first


async def test_opening_records_nothing_when_no_window_is_shown(
    isolated_database, monkeypatch
):
    """A window that never opened must not pause a bound on the teacher's behalf."""
    lesson = _seed_lesson(isolated_database, messages=1)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            # Contents already gone: nothing is shown, so nothing is recorded.
            await act_service.remove_conversation_contents(
                conversation_id=lesson.conversation
            )
            window = await window_service.open_closure_window(
                gathering_id=lesson.gathering, subject_id=lesson.teacher
            )
    finally:
        await conn.close()

    assert window.state == "already_removed"
    with psycopg.connect(isolated_database, autocommit=True) as check:
        opened = check.execute(
            "select offer_opened_at from app.gathering_conversations "
            "where id = %s::uuid",
            (lesson.conversation,),
        ).fetchone()[0]
    assert opened is None


async def test_the_removal_leaves_the_opening_record_standing(
    isolated_database, monkeypatch
):
    lesson = _seed_lesson(isolated_database, messages=2)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            await window_service.open_closure_window(
                gathering_id=lesson.gathering, subject_id=lesson.teacher
            )
            await window_service.save_closure_window(
                gathering_id=lesson.gathering,
                subject_id=lesson.teacher,
                saved_message_ids=[lesson.message_ids[0]],
            )
    finally:
        await conn.close()

    with psycopg.connect(isolated_database, autocommit=True) as check:
        row = check.execute(
            "select offer_opened_at, contents_cleared_at "
            "from app.gathering_conversations where id = %s::uuid",
            (lesson.conversation,),
        ).fetchone()

    assert row[1] is not None, 'the removal ran'
    assert row[0] is not None, 'and the opening record survived it'
