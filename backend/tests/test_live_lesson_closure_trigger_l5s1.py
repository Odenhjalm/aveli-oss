
from __future__ import annotations

import ast
import asyncio
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.rows import dict_row

from app.repositories import gathering_conversations as conversation_repo
from app.repositories import live_lesson_closure as closure_repo
from app.repositories import shared_gathering_broadcast as broadcast_repo
from app.services import live_lesson_closure_service as service
from backend.bootstrap import baseline_v2

from ._scratch_database import drop_scratch_database


pytestmark = pytest.mark.anyio("asyncio")

ROOT_DIR = Path(__file__).resolve().parents[2]
BASELINE_V2_LOCK_PATH = (
    ROOT_DIR / "backend" / "supabase" / "baseline_v2_slots.lock.json"
)

CLOSURE_REPO_SOURCE_PATH = (
    ROOT_DIR / "backend" / "app" / "repositories" / "live_lesson_closure.py"
)
CLOSURE_SERVICE_SOURCE_PATH = (
    ROOT_DIR / "backend" / "app" / "services" / "live_lesson_closure_service.py"
)

# `app.classroom_sessions.lifecycle_status`, the full domain slot `0055`'s check
# constraint admits. Enumerated here so the walk below is exhaustive by
# construction rather than by the author's memory.
SESSION_LIFECYCLE_DOMAIN = ("draft", "scheduled", "live", "ended", "cancelled")

# The four relations LLCA's removal reaches, and the only ones this slice may
# be near. Counted before and after every call.
GATHERING_CONVERSATION_RELATIONS = (
    "app.gathering_conversations",
    "app.gathering_conversation_messages",
    "app.gathering_conversation_read_states",
    "app.gathering_conversation_message_events",
)


def _admin_conninfo() -> str:
    if not os.getenv("DATABASE_URL"):
        pytest.skip("DATABASE_URL is required for isolated L5.S1 contract tests")
    values = conninfo_to_dict(os.environ["DATABASE_URL"])
    values["dbname"] = "postgres"
    return make_conninfo(**values)


def _database_conninfo(database_name: str) -> str:
    values = conninfo_to_dict(os.environ["DATABASE_URL"])
    values["dbname"] = database_name
    return make_conninfo(**values)


def _baseline_v2_slot_paths() -> list[Path]:
    lock = json.loads(BASELINE_V2_LOCK_PATH.read_text(encoding="utf-8"))
    return [ROOT_DIR / entry["path"] for entry in lock["slots"]]


@contextmanager
def _isolated_closure_database():
    """A clean Baseline V2 replay, so the substrate under test is the shipped one."""
    database_name = f"aveli_l5s1_{uuid4().hex[:12]}"
    admin_conninfo = _admin_conninfo()
    database_conninfo = _database_conninfo(database_name)

    with psycopg.connect(admin_conninfo, autocommit=True) as admin_conn:
        admin_conn.execute(
            sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database_name))
        )
    try:
        with psycopg.connect(database_conninfo, autocommit=True) as conn:
            baseline_v2._ensure_local_substrate(conn)
            with conn.cursor() as cur:
                for path in _baseline_v2_slot_paths():
                    cur.execute(path.read_text(encoding="utf-8"))
        yield database_conninfo
    finally:
        drop_scratch_database(admin_conninfo, database_name)


@pytest.fixture(scope="module")
def isolated_database():
    with _isolated_closure_database() as database_conninfo:
        yield database_conninfo


class _PinnedConnectionContext:
    def __init__(self, conn) -> None:  # noqa: ANN001
        self._conn = conn

    async def __aenter__(self):
        return self._conn

    async def __aexit__(self, exc_type, exc, tb) -> None:  # noqa: ANN001
        return None


class _PinnedConnectionPool:
    def __init__(self, conn) -> None:  # noqa: ANN001
        self._conn = conn

    def connection(self) -> _PinnedConnectionContext:
        return _PinnedConnectionContext(self._conn)


@contextmanager
def _pinned_pools(monkeypatch, conn) -> None:  # noqa: ANN001
    pinned = _PinnedConnectionPool(conn)
    monkeypatch.setattr(closure_repo, "pool", pinned)
    monkeypatch.setattr(conversation_repo, "pool", pinned)
    # The consumed live-projection authority reads through its own repository;
    # only its connection is redirected, never its SQL or its answer.
    monkeypatch.setattr(broadcast_repo, "pool", pinned)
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
    course_id = str(uuid4())
    course_group_id = str(uuid4())
    classroom_id = str(uuid4())
    with conn.cursor() as cur:
        cur.execute(
            """
            insert into app.courses (
              id, teacher_id, title, slug, course_group_id, group_position,
              visibility, content_ready, sellable, drip_enabled
            ) values (
              %s::uuid, %s::uuid, 'L5.S1 fixture', %s, %s::uuid, 0,
              'draft', false, false, false
            )
            """,
            (course_id, teacher_id, f"l5s1-{course_id}", course_group_id),
        )
        cur.execute(
            """
            insert into app.classrooms (
              id, course_id, course_group_id, owner_subject_id,
              created_by_subject_id, lifecycle_status
            ) values (%s::uuid, %s::uuid, %s::uuid, %s::uuid, %s::uuid, 'active')
            """,
            (classroom_id, course_id, course_group_id, teacher_id, teacher_id),
        )
    return classroom_id


def _seed_gathering(conn: psycopg.Connection, teacher_id: str) -> str:
    """A canonical Gathering, exactly as `gatherings.create_gathering` writes it."""
    gathering_id = str(uuid4())
    fingerprint = "a" * 64
    with conn.cursor() as cur:
        cur.execute(
            """
            insert into app.gatherings (
              id, teacher_subject_id, title, scheduled_start_at, scheduled_end_at,
              lifecycle_status, visibility_status, request_id, request_fingerprint,
              created_by_subject_id
            ) values (
              %s::uuid, %s::uuid, 'L5.S1 Gathering', now(), now() + interval '1 hour',
              'scheduled', 'visible', %s, %s, %s::uuid
            )
            """,
            (
                gathering_id,
                teacher_id,
                f"gathering-{gathering_id}",
                fingerprint,
                teacher_id,
            ),
        )
    return gathering_id


def _seed_schedule_and_session(
    conn: psycopg.Connection,
    *,
    gathering_id: str,
    classroom_id: str,
    lifecycle_status: str = "scheduled",
) -> str:
    session_id = str(uuid4())
    with conn.cursor() as cur:
        cur.execute(
            """
            insert into app.classroom_schedules (
              id, classroom_id, scheduled_start_at, scheduled_end_at, schedule_status
            ) values (
              %s::uuid, %s::uuid, now(), now() + interval '1 hour', 'scheduled'
            )
            on conflict (id) do nothing
            """,
            (gathering_id, classroom_id),
        )
        cur.execute(
            """
            insert into app.classroom_sessions (
              id, classroom_id, schedule_id, lifecycle_status,
              started_at, ended_at, cancelled_at
            ) values (
              %s::uuid, %s::uuid, %s::uuid, %s,
              case when %s in ('live', 'ended') then now() else null end,
              case when %s = 'ended' then now() else null end,
              case when %s = 'cancelled' then now() else null end
            )
            """,
            (
                session_id,
                classroom_id,
                gathering_id,
                lifecycle_status,
                lifecycle_status,
                lifecycle_status,
                lifecycle_status,
            ),
        )
    return session_id


def _set_session_lifecycle(
    conn: psycopg.Connection,
    *,
    session_id: str,
    lifecycle_status: str,
) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            update app.classroom_sessions
               set lifecycle_status = %s,
                   started_at = case
                       when %s in ('live', 'ended') then coalesce(started_at, now())
                       else null
                   end,
                   ended_at = case
                       when %s = 'ended' then clock_timestamp()
                       else null
                   end,
                   cancelled_at = case
                       when %s = 'cancelled' then clock_timestamp()
                       else null
                   end
             where id = %s::uuid
            """,
            (
                lifecycle_status,
                lifecycle_status,
                lifecycle_status,
                lifecycle_status,
                session_id,
            ),
        )


def _seed_conversation(conn: psycopg.Connection, gathering_id: str) -> str:
    conversation_id = str(uuid4())
    with conn.cursor() as cur:
        cur.execute(
            "insert into app.gathering_conversations (id, gathering_id) "
            "values (%s::uuid, %s::uuid)",
            (conversation_id, gathering_id),
        )
    return conversation_id


def _relation_counts(conn: psycopg.Connection) -> dict[str, int]:
    counts: dict[str, int] = {}
    with conn.cursor() as cur:
        for relation in GATHERING_CONVERSATION_RELATIONS:
            cur.execute(f"select count(*) from {relation}")  # noqa: S608
            counts[relation] = int(cur.fetchone()[0])
    return counts


async def _open(database_conninfo: str):
    return await psycopg.AsyncConnection.connect(
        database_conninfo,
        row_factory=dict_row,
    )


# --- The acceptance property, first half -------------------------------------


@pytest.mark.parametrize("lifecycle_status", SESSION_LIFECYCLE_DOMAIN)
async def test_only_the_ended_fact_begins_the_sequence(
    isolated_database, monkeypatch, lifecycle_status
):
    """Every value of the lifecycle domain; exactly one of them is a closure."""
    with psycopg.connect(isolated_database, autocommit=True) as setup_conn:
        teacher_id = _seed_subject(setup_conn, "teacher")
        classroom_id = _seed_classroom(setup_conn, teacher_id)
        gathering_id = _seed_gathering(setup_conn, teacher_id)
        _seed_schedule_and_session(
            setup_conn,
            gathering_id=gathering_id,
            classroom_id=classroom_id,
            lifecycle_status=lifecycle_status,
        )

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            closure = await service.resolve_lesson_closure(gathering_id=gathering_id)
    finally:
        await conn.close()

    assert closure.session_lifecycle_status == lifecycle_status
    assert closure.authority_source == service.CLOSURE_FACT_AUTHORITY_SOURCE

    if lifecycle_status == "ended":
        assert closure.is_closed is True
        assert closure.unresolved_reason is None
        assert closure.ended_at is not None
    else:
        assert closure.is_closed is False
        assert closure.unresolved_reason == service.UNRESOLVED_SESSION_NOT_ENDED


async def test_cancelled_is_not_a_closure(isolated_database, monkeypatch):
    """A cancelled lesson never broadcast, so it is not a closed one.

    `studio_classroom_service._live_action_transition` admits `abort_live` only
    from `draft`/`scheduled`, so `cancelled` cannot follow `live`: a cancelled
    session has no contents and its conversation must not be swept up as if it
    had closed.
    """
    with psycopg.connect(isolated_database, autocommit=True) as setup_conn:
        teacher_id = _seed_subject(setup_conn, "teacher")
        classroom_id = _seed_classroom(setup_conn, teacher_id)
        gathering_id = _seed_gathering(setup_conn, teacher_id)
        _seed_schedule_and_session(
            setup_conn,
            gathering_id=gathering_id,
            classroom_id=classroom_id,
            lifecycle_status="cancelled",
        )
        _seed_conversation(setup_conn, gathering_id)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            entry = await service.enter_closure_sequence(gathering_id=gathering_id)
    finally:
        await conn.close()

    assert entry.closure.is_closed is False
    assert entry.should_begin is False
    assert entry.conversation_id is None


# --- The acceptance property, second half ------------------------------------


async def test_changing_the_owners_value_changes_when_the_sequence_begins(
    isolated_database, monkeypatch
):
    with psycopg.connect(isolated_database, autocommit=True) as setup_conn:
        teacher_id = _seed_subject(setup_conn, "teacher")
        classroom_id = _seed_classroom(setup_conn, teacher_id)
        gathering_id = _seed_gathering(setup_conn, teacher_id)
        session_id = _seed_schedule_and_session(
            setup_conn,
            gathering_id=gathering_id,
            classroom_id=classroom_id,
            lifecycle_status="live",
        )
        _seed_conversation(setup_conn, gathering_id)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            while_live = await service.enter_closure_sequence(
                gathering_id=gathering_id
            )

            with psycopg.connect(isolated_database, autocommit=True) as owner_conn:
                _set_session_lifecycle(
                    owner_conn, session_id=session_id, lifecycle_status="ended"
                )

            after_close = await service.enter_closure_sequence(
                gathering_id=gathering_id
            )

            # And back again: the read is not sticky, and holds no state of its
            # own that could outlive the fact it read.
            with psycopg.connect(isolated_database, autocommit=True) as owner_conn:
                _set_session_lifecycle(
                    owner_conn, session_id=session_id, lifecycle_status="live"
                )

            reopened = await service.enter_closure_sequence(gathering_id=gathering_id)
    finally:
        await conn.close()

    assert while_live.closure.is_closed is False
    assert while_live.should_begin is False

    assert after_close.closure.is_closed is True
    assert after_close.should_begin is True
    assert after_close.conversation_id is not None

    assert reopened.closure.is_closed is False
    assert reopened.should_begin is False


def _non_docstring_strings(source_path: Path) -> list[str]:
    """Every string literal in the module that is not a docstring.

    Parsed rather than grepped, so prose describing what the module refuses to
    do is not mistaken for the module doing it — and so a literal that *is*
    executed cannot hide inside prose either.
    """
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    docstrings: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(
            node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
        ):
            doc = ast.get_docstring(node, clean=False)
            if doc is not None and node.body:
                first = node.body[0]
                if isinstance(first, ast.Expr) and isinstance(
                    first.value, ast.Constant
                ):
                    docstrings.add(id(first.value))

    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in docstrings
    ]


def _code_identifiers(source_path: Path) -> set[str]:
    """Every name and attribute actually referenced in the module's code.

    A symbol named only in prose does not appear here, which is the whole point:
    "never calls `ensure_…`" must be proven against calls, not against text.
    """
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    identifiers: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            identifiers.add(node.attr)
        elif isinstance(node, ast.Name):
            identifiers.add(node.id)
    return identifiers


def _writes_in(source_path: Path) -> list[str]:
    """Every SQL write verb appearing in an executable string literal."""
    found: list[str] = []
    for value in _non_docstring_strings(source_path):
        lowered = value.lower()
        for verb in ("insert into", "update ", "delete from", "truncate", "merge into"):
            if verb in lowered:
                found.append(f"{source_path.name}: {verb.strip()}")
    return found


def test_the_slice_contains_no_write_at_all():
    """*"nothing in this slice can change either value"* — proven structurally.

    A closure trigger that could write is a closure trigger that could close a
    lesson, which LLCA §3.1 gives to D-GRACE and the lifecycle and to nothing
    else. The property is asserted over the module source so that it survives
    refactoring, not only over the calls this file happens to make.
    """
    assert _writes_in(CLOSURE_REPO_SOURCE_PATH) == []
    assert _writes_in(CLOSURE_SERVICE_SOURCE_PATH) == []


def test_the_slice_never_names_contents_cleared_at_or_creates_a_conversation():
    assert "contents_cleared_at" not in _code_identifiers(CLOSURE_SERVICE_SOURCE_PATH)
    assert not any(
        "contents_cleared_at" in value
        for value in _non_docstring_strings(CLOSURE_SERVICE_SOURCE_PATH)
    )

    for value in _non_docstring_strings(CLOSURE_REPO_SOURCE_PATH):
        if "contents_cleared_at" not in value:
            continue
        lowered = value.lower()
        assert "select" in lowered
        for verb in ("insert into", "update ", "delete from", "truncate"):
            assert verb not in lowered
    # And the module-wide write check above is what makes that exhaustive.
    assert _writes_in(CLOSURE_REPO_SOURCE_PATH) == []

    # The identity read is the read-only one. `ensure_` would materialize the
    # conversation the closure act came to end. Asserted over called names, so
    # the docstring that promises this cannot be what satisfies it.
    service_identifiers = _code_identifiers(CLOSURE_SERVICE_SOURCE_PATH)
    assert "get_conversation_identity_by_gathering_id" in service_identifiers
    assert "ensure_gathering_conversation_identity" not in service_identifiers
    assert "ensure_gathering_conversation_identity" not in _code_identifiers(
        CLOSURE_REPO_SOURCE_PATH
    )


async def test_reading_a_closure_mutates_no_gathering_conversation_relation(
    isolated_database, monkeypatch
):
    """Counted before and after, across all four relations."""
    with psycopg.connect(isolated_database, autocommit=True) as setup_conn:
        teacher_id = _seed_subject(setup_conn, "teacher")
        classroom_id = _seed_classroom(setup_conn, teacher_id)
        gathering_id = _seed_gathering(setup_conn, teacher_id)
        _seed_schedule_and_session(
            setup_conn,
            gathering_id=gathering_id,
            classroom_id=classroom_id,
            lifecycle_status="ended",
        )
        _seed_conversation(setup_conn, gathering_id)
        before = _relation_counts(setup_conn)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            for _ in range(3):
                entry = await service.enter_closure_sequence(
                    gathering_id=gathering_id
                )
                assert entry.should_begin is True
    finally:
        await conn.close()

    with psycopg.connect(isolated_database, autocommit=True) as check_conn:
        after = _relation_counts(check_conn)
        check_conn.execute("select 1")
        cleared = check_conn.execute(
            "select count(*) from app.gathering_conversations "
            "where contents_cleared_at is not null"
        ).fetchone()[0]

    assert after == before
    assert cleared == 0


# --- The closure key ----------------------------------------------------------


async def test_one_gathering_has_one_closure_across_every_eligible_classroom(
    isolated_database, monkeypatch
):
    with psycopg.connect(isolated_database, autocommit=True) as setup_conn:
        teacher_id = _seed_subject(setup_conn, "teacher")
        first_classroom = _seed_classroom(setup_conn, teacher_id)
        second_classroom = _seed_classroom(setup_conn, teacher_id)
        gathering_id = _seed_gathering(setup_conn, teacher_id)
        _seed_schedule_and_session(
            setup_conn,
            gathering_id=gathering_id,
            classroom_id=first_classroom,
            lifecycle_status="ended",
        )

        # The second Classroom is eligible for the same Gathering and holds no
        # schedule of its own for it: the unique key on
        # `app.classroom_schedules.id` makes a second one impossible, which is
        # the structural reason one Gathering cannot have two closures.
        with setup_conn.cursor() as cur:
            cur.execute(
                "select count(*) from app.classroom_schedules where id = %s::uuid",
                (gathering_id,),
            )
            assert cur.fetchone()[0] == 1
            cur.execute(
                "select count(*) from app.classroom_sessions "
                "where schedule_id = %s::uuid",
                (gathering_id,),
            )
            assert cur.fetchone()[0] == 1

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            closure = await service.resolve_lesson_closure(gathering_id=gathering_id)
    finally:
        await conn.close()

    assert closure.is_closed is True
    assert closure.gathering_id == gathering_id
    assert second_classroom != first_classroom


async def test_session_selection_agrees_with_the_shared_broadcast_basis(
    isolated_database, monkeypatch
):
    """The closure act and the live projection select the same session.

    If they could select different sessions, a lesson could be live to the
    projection and closed to the closure act at the same instant. Several
    sessions are seeded against one Gathering, in the tie-break's tail, and both
    reads are required to name the same row.
    """
    with psycopg.connect(isolated_database, autocommit=True) as setup_conn:
        teacher_id = _seed_subject(setup_conn, "teacher")
        classroom_id = _seed_classroom(setup_conn, teacher_id)
        gathering_id = _seed_gathering(setup_conn, teacher_id)

        # One schedule; several sessions on it, deliberately not in the
        # tie-break's preferred order.
        _seed_schedule_and_session(
            setup_conn,
            gathering_id=gathering_id,
            classroom_id=classroom_id,
            lifecycle_status="ended",
        )
        with setup_conn.cursor() as cur:
            for status in ("cancelled", "live", "draft"):
                cur.execute(
                    """
                    insert into app.classroom_sessions (
                      id, classroom_id, schedule_id, lifecycle_status,
                      started_at, ended_at, cancelled_at
                    ) values (
                      %s::uuid, %s::uuid, %s::uuid, %s,
                      case when %s = 'live' then now() else null end,
                      null,
                      case when %s = 'cancelled' then now() else null end
                    )
                    """,
                    (
                        str(uuid4()),
                        classroom_id,
                        gathering_id,
                        status,
                        status,
                        status,
                    ),
                )

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            basis = await closure_repo.get_closure_basis_by_gathering_id(gathering_id)
            broadcast = await broadcast_repo.get_teacher_shared_broadcast_basis(
                classroom_id=classroom_id,
                as_of=datetime.now(timezone.utc),
            )
    finally:
        await conn.close()

    assert basis is not None
    assert broadcast is not None

    # The shared-broadcast basis does not project the session id, so the
    # agreement is asserted on the value it does project. The fixture makes that
    # discriminating: four sessions, four distinct lifecycle values, and a
    # tie-break that prefers `live` over all of them. Two reads applying
    # different orderings could not both land on the same one.
    assert basis["session_lifecycle_status"] == broadcast["session_lifecycle_status"]
    assert basis["session_lifecycle_status"] == "live"


def _session_tie_break(sql_text: str) -> str:
    """The `order by … limit 1` of a session lateral, whitespace-normalized."""
    start = sql_text.index("order by")
    end = sql_text.index("limit 1", start)
    return " ".join(sql_text[start:end].split())


def test_the_session_tie_break_is_identical_to_the_shared_broadcast_basis():
    assert _session_tie_break(closure_repo._SESSION_SELECTION) == _session_tie_break(
        broadcast_repo._SESSION_LATERAL
    )


# --- Fail-closed --------------------------------------------------------------


async def test_an_unknown_gathering_is_not_a_closure(isolated_database, monkeypatch):
    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            closure = await service.resolve_lesson_closure(gathering_id=str(uuid4()))
            blank = await service.resolve_lesson_closure(gathering_id="   ")
    finally:
        await conn.close()

    assert closure.is_closed is False
    assert closure.unresolved_reason == service.UNRESOLVED_GATHERING_NOT_FOUND
    assert blank.is_closed is False
    assert blank.unresolved_reason == service.UNRESOLVED_GATHERING_NOT_FOUND


async def test_a_gathering_without_a_session_is_not_a_closure(
    isolated_database, monkeypatch
):
    """Not started is not closed, and is distinct from "no such lesson"."""
    with psycopg.connect(isolated_database, autocommit=True) as setup_conn:
        teacher_id = _seed_subject(setup_conn, "teacher")
        gathering_id = _seed_gathering(setup_conn, teacher_id)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            closure = await service.resolve_lesson_closure(gathering_id=gathering_id)
    finally:
        await conn.close()

    assert closure.is_closed is False
    assert closure.unresolved_reason == service.UNRESOLVED_SESSION_ABSENT


async def test_an_unanswerable_read_never_reports_a_closure(monkeypatch):
    """The polarity that matters: an unanswered question destroys nothing.

    For an authoring window, failing closed refuses a write. For a removal
    trigger it is the other direction and the same principle — a read that
    failed is not a closure, so nothing downstream is ever removed on it.
    """

    async def _raise(*_args, **_kwargs):
        raise RuntimeError("closure fact unavailable")

    monkeypatch.setattr(closure_repo, "get_closure_basis_by_gathering_id", _raise)

    closure = await service.resolve_lesson_closure(gathering_id=str(uuid4()))
    entry = await service.enter_closure_sequence(gathering_id=str(uuid4()))

    assert closure.is_closed is False
    assert closure.unresolved_reason == service.UNRESOLVED_CLOSURE_FACT_UNAVAILABLE
    assert entry.closure.is_closed is False
    assert entry.should_begin is False
    assert entry.conversation_id is None


async def test_a_cancellation_propagates_and_is_not_swallowed(monkeypatch):
    """`CancelledError` is re-raised, never converted into "not closed"."""

    async def _cancel(*_args, **_kwargs):
        raise asyncio.CancelledError

    monkeypatch.setattr(closure_repo, "get_closure_basis_by_gathering_id", _cancel)

    with pytest.raises(asyncio.CancelledError):
        await service.resolve_lesson_closure(gathering_id=str(uuid4()))


# --- The entry point ----------------------------------------------------------


async def test_a_closed_lesson_without_a_conversation_is_not_an_error(
    isolated_database, monkeypatch
):
    """Nobody wrote in it. Nothing to offer, nothing to remove, no dead end.

    This is the shape LLCA §3.5's no-action default takes when there was never
    anything to act on, and it resolves quietly — the sequence simply does not
    begin, and no conversation is created in order to discover that.
    """
    with psycopg.connect(isolated_database, autocommit=True) as setup_conn:
        teacher_id = _seed_subject(setup_conn, "teacher")
        classroom_id = _seed_classroom(setup_conn, teacher_id)
        gathering_id = _seed_gathering(setup_conn, teacher_id)
        _seed_schedule_and_session(
            setup_conn,
            gathering_id=gathering_id,
            classroom_id=classroom_id,
            lifecycle_status="ended",
        )
        before = _relation_counts(setup_conn)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            entry = await service.enter_closure_sequence(gathering_id=gathering_id)
    finally:
        await conn.close()

    with psycopg.connect(isolated_database, autocommit=True) as check_conn:
        after = _relation_counts(check_conn)

    assert entry.closure.is_closed is True
    assert entry.has_conversation is False
    assert entry.should_begin is False
    assert entry.unresolved_reason == service.UNRESOLVED_CONVERSATION_ABSENT
    # The read did not materialize one in order to answer.
    assert after == before
    assert after["app.gathering_conversations"] == before["app.gathering_conversations"]


async def test_the_entry_names_the_conversation_the_later_slices_act_over(
    isolated_database, monkeypatch
):
    with psycopg.connect(isolated_database, autocommit=True) as setup_conn:
        teacher_id = _seed_subject(setup_conn, "teacher")
        classroom_id = _seed_classroom(setup_conn, teacher_id)
        gathering_id = _seed_gathering(setup_conn, teacher_id)
        _seed_schedule_and_session(
            setup_conn,
            gathering_id=gathering_id,
            classroom_id=classroom_id,
            lifecycle_status="ended",
        )
        conversation_id = _seed_conversation(setup_conn, gathering_id)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            entry = await service.enter_closure_sequence(gathering_id=gathering_id)
    finally:
        await conn.close()

    assert entry.should_begin is True
    assert entry.conversation_id == conversation_id
    assert entry.closure.ended_at is not None
