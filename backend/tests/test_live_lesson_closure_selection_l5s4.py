
from __future__ import annotations

import ast
from contextlib import contextmanager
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
from app.services import gathering_conversation_service
from app.services import live_lesson_closure_selection_service as service
from backend.bootstrap import baseline_v2

from ._scratch_database import drop_scratch_database


pytestmark = pytest.mark.anyio("asyncio")

ROOT_DIR = Path(__file__).resolve().parents[2]
BASELINE_V2_LOCK_PATH = (
    ROOT_DIR / "backend" / "supabase" / "baseline_v2_slots.lock.json"
)
SELECTION_SERVICE_SOURCE_PATH = (
    ROOT_DIR
    / "backend"
    / "app"
    / "services"
    / "live_lesson_closure_selection_service.py"
)

VISIBILITY_STATES_WITH_BODY = (
    ("submitted", "submitted body"),
    ("accepted", "accepted body"),
    ("rejected", None),
    ("hidden", "hidden body"),
    ("redacted", None),
    ("deleted", None),
    ("restored", "restored body"),
)

GATHERING_CONVERSATION_RELATIONS = (
    "app.gathering_conversations",
    "app.gathering_conversation_messages",
    "app.gathering_conversation_read_states",
    "app.gathering_conversation_message_events",
)


def _admin_conninfo() -> str:
    if not os.getenv("DATABASE_URL"):
        pytest.skip("DATABASE_URL is required for isolated L5.S4 contract tests")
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
def _isolated_selection_database():
    database_name = f"aveli_l5s4_{uuid4().hex[:12]}"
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
    with _isolated_selection_database() as database_conninfo:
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
    monkeypatch.setattr(audience_repo, "pool", pinned)
    monkeypatch.setattr(gathering_conversation_service, "pool", pinned)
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
              %s::uuid, %s::uuid, 'L5.S4 fixture', %s, %s::uuid, 0,
              'draft', false, false, false
            )
            """,
            (course_id, teacher_id, f"l5s4-{course_id}", course_group_id),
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
    """A canonical Gathering with the active audience definition §6.2 reads."""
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
              %s::uuid, %s::uuid, 'L5.S4 Gathering', now(), now() + interval '1 hour',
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
        cur.execute(
            """
            insert into app.gathering_audience_definitions (
              id, gathering_id, audience_type, criteria, criteria_fingerprint,
              definition_status, created_by_subject_id
            ) values (
              %s::uuid, %s::uuid, 'specific_classrooms', '{}'::jsonb, %s, 'active',
              %s::uuid
            )
            """,
            (str(uuid4()), gathering_id, fingerprint, teacher_id),
        )
    return gathering_id


def _seed_session(
    conn: psycopg.Connection,
    *,
    gathering_id: str,
    classroom_id: str,
    lifecycle_status: str,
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


def _seed_conversation(conn: psycopg.Connection, gathering_id: str) -> str:
    conversation_id = str(uuid4())
    with conn.cursor() as cur:
        cur.execute(
            "insert into app.gathering_conversations (id, gathering_id) "
            "values (%s::uuid, %s::uuid)",
            (conversation_id, gathering_id),
        )
    return conversation_id


def _seed_message(
    conn: psycopg.Connection,
    *,
    conversation_id: str,
    author_subject_id: str,
    message_sequence: int,
    visibility_state: str,
    message_body: str | None,
) -> str:
    message_id = str(uuid4())
    with conn.cursor() as cur:
        cur.execute(
            """
            insert into app.gathering_conversation_messages (
              id, conversation_id, message_sequence, author_subject_id,
              message_body, visibility_state
            ) values (%s::uuid, %s::uuid, %s, %s::uuid, %s, %s)
            """,
            (
                message_id,
                conversation_id,
                message_sequence,
                author_subject_id,
                message_body,
                visibility_state,
            ),
        )
    return message_id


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


class _Fixture:
    def __init__(
        self,
        *,
        teacher_id: str,
        learner_id: str,
        other_teacher_id: str,
        gathering_id: str,
        conversation_id: str,
        classroom_id: str,
    ) -> None:
        self.teacher_id = teacher_id
        self.learner_id = learner_id
        self.other_teacher_id = other_teacher_id
        self.gathering_id = gathering_id
        self.conversation_id = conversation_id
        self.classroom_id = classroom_id


def _seed_lesson(
    database_conninfo: str,
    *,
    lifecycle_status: str = "ended",
    seed_all_visibility_states: bool = True,
) -> _Fixture:
    with psycopg.connect(database_conninfo, autocommit=True) as conn:
        teacher_id = _seed_subject(conn, "teacher")
        other_teacher_id = _seed_subject(conn, "teacher")
        learner_id = _seed_subject(conn, "learner")
        classroom_id = _seed_classroom(conn, teacher_id)
        gathering_id = _seed_gathering(conn, teacher_id)
        _seed_session(
            conn,
            gathering_id=gathering_id,
            classroom_id=classroom_id,
            lifecycle_status=lifecycle_status,
        )
        conversation_id = _seed_conversation(conn, gathering_id)
        if seed_all_visibility_states:
            for index, (state, body) in enumerate(VISIBILITY_STATES_WITH_BODY, start=1):
                _seed_message(
                    conn,
                    conversation_id=conversation_id,
                    author_subject_id=learner_id,
                    message_sequence=index,
                    visibility_state=state,
                    message_body=body,
                )
    return _Fixture(
        teacher_id=teacher_id,
        learner_id=learner_id,
        other_teacher_id=other_teacher_id,
        gathering_id=gathering_id,
        conversation_id=conversation_id,
        classroom_id=classroom_id,
    )


# --- "exactly the items the backend projects as accepted/restored" ------------


async def test_exactly_accepted_and_restored_items_are_offered(
    isolated_database, monkeypatch
):
    """All seven states seeded; exactly two are selectable."""
    fixture = _seed_lesson(isolated_database)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            offer = await service.resolve_selection_offer(
                gathering_id=fixture.gathering_id,
                subject_id=fixture.teacher_id,
            )
    finally:
        await conn.close()

    assert offer.is_offered is True
    offered_states = {item.visibility_state for item in offer.items}
    assert offered_states == {"accepted", "restored"}
    assert offer.item_count == 2

    # The states LLCA §3.2 excludes, named so a regression says which one leaked.
    for excluded in ("submitted", "rejected", "hidden", "redacted", "deleted"):
        assert excluded not in offered_states


async def test_the_selectable_set_is_a_subset_of_the_substrate_visibility_model():
    substrate_states = {
        conversation_repo.VISIBILITY_SUBMITTED,
        conversation_repo.VISIBILITY_ACCEPTED,
        conversation_repo.VISIBILITY_REJECTED,
        conversation_repo.VISIBILITY_HIDDEN,
        conversation_repo.VISIBILITY_REDACTED,
        conversation_repo.VISIBILITY_DELETED,
        conversation_repo.VISIBILITY_RESTORED,
    }
    selectable = set(service.SELECTABLE_VISIBILITY_STATES)

    assert selectable < substrate_states
    assert selectable == {
        conversation_repo.VISIBILITY_ACCEPTED,
        conversation_repo.VISIBILITY_RESTORED,
    }
    # Seeded states and substrate states are the same set, so the exhaustiveness
    # of the test above is structural rather than asserted by the author.
    assert {state for state, _ in VISIBILITY_STATES_WITH_BODY} == substrate_states


async def test_offered_items_carry_the_canonical_order(
    isolated_database, monkeypatch
):
    fixture = _seed_lesson(isolated_database)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            offer = await service.resolve_selection_offer(
                gathering_id=fixture.gathering_id,
                subject_id=fixture.teacher_id,
            )
    finally:
        await conn.close()

    sequences = [item.message_sequence for item in offer.items]
    assert sequences == sorted(sequences)
    assert all(item.message_body is not None for item in offer.items)


# --- "no other subject is offered it" ----------------------------------------


async def test_only_the_owning_teacher_is_offered_selection(
    isolated_database, monkeypatch
):
    """A learner, a second teacher and a blank subject are all refused.

    LLCA §5: *"No learner participates in or observes selection."* The learner
    branch is the one that matters most and is asserted first.
    """
    fixture = _seed_lesson(isolated_database)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            learner_offer = await service.resolve_selection_offer(
                gathering_id=fixture.gathering_id,
                subject_id=fixture.learner_id,
            )
            other_teacher_offer = await service.resolve_selection_offer(
                gathering_id=fixture.gathering_id,
                subject_id=fixture.other_teacher_id,
            )
            blank_offer = await service.resolve_selection_offer(
                gathering_id=fixture.gathering_id,
                subject_id="   ",
            )
            owner_offer = await service.resolve_selection_offer(
                gathering_id=fixture.gathering_id,
                subject_id=fixture.teacher_id,
            )
    finally:
        await conn.close()

    for refused in (learner_offer, other_teacher_offer, blank_offer):
        assert refused.is_offered is False
        assert refused.items == ()
        assert refused.item_count == 0

    assert (
        learner_offer.not_offered_reason == service.NOT_OFFERED_NOT_GATHERING_OWNER
    )
    assert (
        other_teacher_offer.not_offered_reason
        == service.NOT_OFFERED_NOT_GATHERING_OWNER
    )
    assert owner_offer.is_offered is True


# --- "before removal runs" ----------------------------------------------------


async def test_the_offer_stands_before_removal_and_stops_after_it(
    isolated_database, monkeypatch
):
    """§3.2's bound is the removal, and `contents_cleared_at` is that bound."""
    fixture = _seed_lesson(isolated_database)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            before = await service.resolve_selection_offer(
                gathering_id=fixture.gathering_id,
                subject_id=fixture.teacher_id,
            )

            with psycopg.connect(isolated_database, autocommit=True) as owner_conn:
                owner_conn.execute(
                    "update app.gathering_conversations "
                    "set contents_cleared_at = now() where id = %s::uuid",
                    (fixture.conversation_id,),
                )

            after = await service.resolve_selection_offer(
                gathering_id=fixture.gathering_id,
                subject_id=fixture.teacher_id,
            )
    finally:
        await conn.close()

    assert before.is_offered is True
    assert before.item_count == 2

    assert after.is_offered is False
    assert after.items == ()
    assert after.not_offered_reason == service.NOT_OFFERED_ALREADY_REMOVED


@pytest.mark.parametrize("lifecycle_status", ("live", "ended"))
async def test_the_offer_is_not_gated_on_the_closure_state(
    isolated_database, monkeypatch, lifecycle_status
):
    """Both `C2` §4 surface forms stay open, because neither is foreclosed here.

    An offer gated on `is_closed` would admit only the modal-at-close form. The
    bound LLCA §3.2 actually states is the removal, so the offer stands while
    the lesson is live too, and the closure state rides along for a surface to
    use if the form chosen wants it.
    """
    fixture = _seed_lesson(isolated_database, lifecycle_status=lifecycle_status)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            offer = await service.resolve_selection_offer(
                gathering_id=fixture.gathering_id,
                subject_id=fixture.teacher_id,
            )
    finally:
        await conn.close()

    assert offer.is_offered is True
    assert offer.item_count == 2
    assert offer.is_closed is (lifecycle_status == "ended")


# --- No dead end --------------------------------------------------------------


async def test_an_offer_with_no_selectable_items_is_still_an_offer(
    isolated_database, monkeypatch
):
    fixture = _seed_lesson(isolated_database, seed_all_visibility_states=False)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            offer = await service.resolve_selection_offer(
                gathering_id=fixture.gathering_id,
                subject_id=fixture.teacher_id,
            )
    finally:
        await conn.close()

    assert offer.is_offered is True
    assert offer.items == ()
    assert offer.not_offered_reason is None


async def test_a_lesson_nobody_wrote_in_offers_nothing_and_is_not_an_error(
    isolated_database, monkeypatch
):
    with psycopg.connect(isolated_database, autocommit=True) as conn:
        teacher_id = _seed_subject(conn, "teacher")
        classroom_id = _seed_classroom(conn, teacher_id)
        gathering_id = _seed_gathering(conn, teacher_id)
        _seed_session(
            conn,
            gathering_id=gathering_id,
            classroom_id=classroom_id,
            lifecycle_status="ended",
        )

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            offer = await service.resolve_selection_offer(
                gathering_id=gathering_id,
                subject_id=teacher_id,
            )
    finally:
        await conn.close()

    assert offer.is_offered is False
    assert offer.not_offered_reason == service.NOT_OFFERED_NO_CONVERSATION
    assert offer.conversation_id is None


# --- "no client-side rule widens or narrows the offered set" ------------------


def _non_docstring_strings(source_path: Path) -> list[str]:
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


def test_the_selection_slice_writes_nothing():
    """Selection is an offer, not an act. It has no write to make."""
    found = []
    for value in _non_docstring_strings(SELECTION_SERVICE_SOURCE_PATH):
        lowered = value.lower()
        for verb in ("insert into", "update ", "delete from", "truncate"):
            if verb in lowered:
                found.append(verb)
    assert found == []


def test_the_selection_slice_offers_no_targets_and_authors_no_copy():
    source = SELECTION_SERVICE_SOURCE_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    identifiers = {
        node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)
    } | {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}

    # No target composition, under any of the names RPX and C2 give it.
    for forbidden in (
        "teacher_course_family_operational_index",
        "classroom_access",
        "eligible_classrooms",
        "target_classrooms",
    ):
        assert forbidden not in identifiers

    # No user-facing copy. Every Swedish string in the app carries at least one
    # of these characters; the offer carries data and states only.
    for value in _non_docstring_strings(SELECTION_SERVICE_SOURCE_PATH):
        assert not any(char in value for char in "åäöÅÄÖ")


async def test_resolving_an_offer_mutates_no_gathering_conversation_relation(
    isolated_database, monkeypatch
):
    fixture = _seed_lesson(isolated_database)

    with psycopg.connect(isolated_database, autocommit=True) as conn:
        before = _relation_counts(conn)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            for subject_id in (
                fixture.teacher_id,
                fixture.learner_id,
                fixture.other_teacher_id,
            ):
                await service.resolve_selection_offer(
                    gathering_id=fixture.gathering_id,
                    subject_id=subject_id,
                )
    finally:
        await conn.close()

    with psycopg.connect(isolated_database, autocommit=True) as check_conn:
        after = _relation_counts(check_conn)
        # Scoped to this fixture's conversation: the module-scoped database is
        # shared, and an earlier test in this file sets `contents_cleared_at` on
        # its own conversation deliberately. The claim here is that resolving an
        # offer did not set it on this one.
        cleared_at = check_conn.execute(
            "select contents_cleared_at from app.gathering_conversations "
            "where id = %s::uuid",
            (fixture.conversation_id,),
        ).fetchone()[0]

    assert after == before
    assert cleared_at is None




async def test_a_tombstoned_authors_item_is_selectable_with_no_anchor(
    isolated_database, monkeypatch
):
    fixture = _seed_lesson(isolated_database, seed_all_visibility_states=False)

    with psycopg.connect(isolated_database, autocommit=True) as conn:
        author_id = _seed_subject(conn, "learner")
        _seed_message(
            conn,
            conversation_id=fixture.conversation_id,
            author_subject_id=author_id,
            message_sequence=1,
            visibility_state="accepted",
            message_body="written before the account was deleted",
        )
        # The tombstone as account deletion writes it: slot `0063`'s
        # `auth_subjects_deletion_requested_at_check` and
        # `auth_subjects_tombstone_state_check` both have to hold, so the
        # fixture cannot fake the state with the enum alone.
        conn.execute(
            """
            update app.auth_subjects
               set deletion_state = 'tombstoned',
                   deletion_requested_at = now(),
                   tombstoned_at = now()
             where user_id = %s::uuid
            """,
            (author_id,),
        )

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            offer = await service.resolve_selection_offer(
                gathering_id=fixture.gathering_id,
                subject_id=fixture.teacher_id,
            )
    finally:
        await conn.close()

    assert offer.is_offered is True
    assert offer.item_count == 1
    item = offer.items[0]
    assert item.visibility_state == "accepted"
    assert item.author_state == "tombstoned"
    assert item.author_subject_id is None
