
from __future__ import annotations

import ast
import asyncio
from contextlib import contextmanager
import inspect
import io
import json
import os
from pathlib import Path
import tokenize
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.rows import dict_row

from app.repositories import audience_resolutions as audience_repo
from app.repositories import classroom_conversations as classroom_conversation_repo
from app.repositories import gathering_conversations as conversation_repo
from app.schemas import gathering_conversations as schemas
from app.services import classroom_conversation_service
from app.services import gathering_conversation_service as service
from backend.bootstrap import baseline_v2

from ._scratch_database import drop_scratch_database


pytestmark = pytest.mark.anyio("asyncio")

ROOT_DIR = Path(__file__).resolve().parents[2]
BASELINE_V2_LOCK_PATH = (
    ROOT_DIR / "backend" / "supabase" / "baseline_v2_slots.lock.json"
)
GATHERING_SUBSTRATE_SLOT = 134

REPO_SOURCE_PATH = (
    ROOT_DIR / "backend" / "app" / "repositories" / "gathering_conversations.py"
)
SERVICE_SOURCE_PATH = (
    ROOT_DIR / "backend" / "app" / "services" / "gathering_conversation_service.py"
)
SCHEMA_SOURCE_PATH = (
    ROOT_DIR / "backend" / "app" / "schemas" / "gathering_conversations.py"
)
CLASSROOM_REPO_SOURCE_PATH = (
    ROOT_DIR / "backend" / "app" / "repositories" / "classroom_conversations.py"
)
CLASSROOM_SERVICE_SOURCE_PATH = (
    ROOT_DIR / "backend" / "app" / "services" / "classroom_conversation_service.py"
)
CAPABILITY_REGISTRY_PATH = (
    ROOT_DIR / "backend" / "app" / "capability_route_registry.py"
)

OPEN_BROADCAST_WINDOW = service.BroadcastAuthoringWindow(
    is_open=True,
    # The window is decided by the authority that owns the Live Broadcast and is
    # consumed here; this test names that authority exactly as a caller would.
    authority_source="classroom_live_broadcast_authority",
)


# --- Isolated real-schema harness -------------------------------------------


def _admin_conninfo() -> str:
    if not os.getenv("DATABASE_URL"):
        pytest.skip("DATABASE_URL is required for isolated L4.S1 contract tests")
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
def _isolated_gathering_conversation_database():
    """A clean Baseline V2 replay, so the substrate under test is the shipped one."""
    database_name = f"aveli_l4s1_{uuid4().hex[:12]}"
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
    with _isolated_gathering_conversation_database() as database_conninfo:
        yield database_conninfo


class _PinnedConnectionContext:
    def __init__(self, conn) -> None:  # noqa: ANN001
        self._conn = conn

    async def __aenter__(self):
        return self._conn

    async def __aexit__(self, exc_type, exc, tb) -> None:  # noqa: ANN001
        return None


class _PinnedConnectionPool:
    """A pool that hands out one already-open connection to the isolated DB.

    The production code path is unchanged: every `conn=None` branch still goes
    through `pool.connection()`. Only the database it reaches is the isolated
    replay instead of the shared local one.
    """

    def __init__(self, conn) -> None:  # noqa: ANN001
        self._conn = conn

    def connection(self) -> _PinnedConnectionContext:
        return _PinnedConnectionContext(self._conn)


@contextmanager
def _pinned_pools(monkeypatch, conn) -> None:  # noqa: ANN001
    pinned = _PinnedConnectionPool(conn)
    monkeypatch.setattr(conversation_repo, "pool", pinned)
    monkeypatch.setattr(service, "pool", pinned)
    # The consumed authority reads its own output through its own repository;
    # only its connection is redirected, never its SQL or its answer.
    monkeypatch.setattr(audience_repo, "pool", pinned)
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
              %s::uuid, %s::uuid, 'L4.S1 fixture', %s, %s::uuid, 0,
              'draft', false, false, false
            )
            """,
            (course_id, teacher_id, f"l4s1-{course_id}", course_group_id),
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


def _seed_gathering(conn: psycopg.Connection, teacher_id: str) -> tuple[str, str]:
    gathering_id = str(uuid4())
    audience_definition_id = str(uuid4())
    fingerprint = "a" * 64
    with conn.cursor() as cur:
        cur.execute(
            """
            insert into app.gatherings (
              id, teacher_subject_id, title, scheduled_start_at, scheduled_end_at,
              lifecycle_status, visibility_status, request_id, request_fingerprint,
              created_by_subject_id
            ) values (
              %s::uuid, %s::uuid, 'L4.S1 Gathering', now(), now() + interval '1 hour',
              'scheduled', 'visible', %s, %s, %s::uuid
            )
            """,
            (gathering_id, teacher_id, f"gathering-{gathering_id}", fingerprint, teacher_id),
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
            (audience_definition_id, gathering_id, fingerprint, teacher_id),
        )
    return gathering_id, audience_definition_id


def _seed_audience_resolution(
    conn: psycopg.Connection,
    *,
    gathering_id: str,
    audience_definition_id: str,
    teacher_id: str,
    classroom_ids: list[str],
    learner_ids: list[str],
) -> str:
    resolution_id = str(uuid4())
    fingerprint = "a" * 64
    with conn.cursor() as cur:
        cur.execute(
            """
            insert into app.gathering_audience_resolutions (
              id, gathering_id, audience_definition_id, resolution_status,
              audience_type, criteria_fingerprint, input_fingerprint, request_id,
              request_fingerprint, eligible_classroom_count, eligible_learner_count,
              resolved_by_subject_id
            ) values (
              %s::uuid, %s::uuid, %s::uuid, 'current', 'specific_classrooms',
              %s, %s, %s, %s, %s, %s, %s::uuid
            )
            """,
            (
                resolution_id,
                gathering_id,
                audience_definition_id,
                fingerprint,
                fingerprint,
                f"resolution-{resolution_id}",
                fingerprint,
                len(classroom_ids),
                len(learner_ids),
                teacher_id,
            ),
        )
        for classroom_id in classroom_ids:
            cur.execute(
                """
                insert into app.gathering_audience_resolution_classrooms (
                  resolution_id, gathering_id, audience_definition_id, classroom_id,
                  eligibility_state, reason_code, source_authority
                ) values (
                  %s::uuid, %s::uuid, %s::uuid, %s::uuid, 'eligible',
                  'specific_classroom_selected', 'audience_resolution_authority'
                )
                """,
                (resolution_id, gathering_id, audience_definition_id, classroom_id),
            )
        for learner_id in learner_ids:
            cur.execute(
                """
                insert into app.gathering_audience_resolution_learners (
                  resolution_id, gathering_id, audience_definition_id,
                  learner_subject_id, eligibility_state, reason_code, source_authority
                ) values (
                  %s::uuid, %s::uuid, %s::uuid, %s::uuid, 'eligible',
                  'classroom_membership', 'audience_resolution_authority'
                )
                """,
                (resolution_id, gathering_id, audience_definition_id, learner_id),
            )
    return resolution_id


class _Fixture:
    def __init__(
        self,
        *,
        teacher_id: str,
        gathering_id: str,
        classroom_ids: list[str],
        learner_ids: list[str],
    ) -> None:
        self.teacher_id = teacher_id
        self.gathering_id = gathering_id
        self.classroom_ids = classroom_ids
        self.learner_ids = learner_ids


def _seed_shared_gathering(
    database_conninfo: str,
    *,
    classroom_count: int = 2,
    learner_count: int = 1,
) -> _Fixture:
    with psycopg.connect(database_conninfo, autocommit=True) as conn:
        teacher_id = _seed_subject(conn, "teacher")
        classroom_ids = [
            _seed_classroom(conn, teacher_id) for _ in range(classroom_count)
        ]
        learner_ids = [_seed_subject(conn, "learner") for _ in range(learner_count)]
        gathering_id, audience_definition_id = _seed_gathering(conn, teacher_id)
        _seed_audience_resolution(
            conn,
            gathering_id=gathering_id,
            audience_definition_id=audience_definition_id,
            teacher_id=teacher_id,
            classroom_ids=classroom_ids,
            learner_ids=learner_ids,
        )
    return _Fixture(
        teacher_id=teacher_id,
        gathering_id=gathering_id,
        classroom_ids=classroom_ids,
        learner_ids=learner_ids,
    )


async def _open(database_conninfo: str):
    return await psycopg.AsyncConnection.connect(
        database_conninfo,
        row_factory=dict_row,
    )


# --- The acceptance property -------------------------------------------------


async def test_one_gathering_has_exactly_one_conversation(
    isolated_database, monkeypatch
) -> None:
    fixture = _seed_shared_gathering(isolated_database)
    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            first = await service.resolve_conversation_identity(fixture.gathering_id)
            second = await service.resolve_conversation_identity(fixture.gathering_id)
            await conn.commit()

        assert first["conversation_id"] == second["conversation_id"]
        assert first["gathering_id"] == fixture.gathering_id

        row = await (
            await conn.execute(
                "select count(*) as total from app.gathering_conversations "
                "where gathering_id = %s::uuid",
                (fixture.gathering_id,),
            )
        ).fetchone()
        assert row["total"] == 1
    finally:
        await conn.close()


async def test_subject_eligible_through_two_classrooms_gets_one_conversation(
    isolated_database, monkeypatch
) -> None:
    fixture = _seed_shared_gathering(isolated_database, classroom_count=2)
    learner_id = fixture.learner_ids[0]
    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            # Both roles author; both writes land in the one shared order.
            await service.accept_message(
                gathering_id=fixture.gathering_id,
                subject_id=fixture.teacher_id,
                payload=schemas.GatheringConversationAcceptMessageRequest(
                    message_body="Välkomna till lektionen."
                ),
                broadcast_window=OPEN_BROADCAST_WINDOW,
            )
            await service.accept_message(
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                payload=schemas.GatheringConversationAcceptMessageRequest(
                    message_body="Tack!"
                ),
                broadcast_window=OPEN_BROADCAST_WINDOW,
            )

            learner_projection = await service.read_conversation_for_subject(
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
            )
            teacher_projection = await service.read_conversation_for_subject(
                gathering_id=fixture.gathering_id,
                subject_id=fixture.teacher_id,
            )

            # Read intent arriving twice — the product's two Classroom contexts
            # for the same subject — advances one position, not two.
            await service.mark_read(
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                payload=schemas.GatheringConversationReadStateRequest(),
            )
            second_read = await service.mark_read(
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                payload=schemas.GatheringConversationReadStateRequest(),
            )
            await conn.commit()

        # One conversation, seen once, in one order.
        assert (
            learner_projection.summary.conversation_id
            == teacher_projection.summary.conversation_id
        )
        assert [message.message_sequence for message in learner_projection.messages] == [
            1,
            2,
        ]
        assert [
            str(message.message_id) for message in learner_projection.messages
        ] == [str(message.message_id) for message in teacher_projection.messages]
        assert len({message.message_id for message in learner_projection.messages}) == 2

        # One read position.
        assert second_read.last_read_message_sequence == 2
        assert second_read.conversation.summary.unread_count == 0
        row = await (
            await conn.execute(
                "select count(*) as total from app.gathering_conversation_read_states "
                "where subject_id = %s::uuid",
                (learner_id,),
            )
        ).fetchone()
        assert row["total"] == 1

        # And exactly one message row per accepted message — no per-Classroom copy.
        row = await (
            await conn.execute(
                "select count(*) as total from app.gathering_conversation_messages "
                "where conversation_id = %s::uuid",
                (str(learner_projection.summary.conversation_id),),
            )
        ).fetchone()
        assert row["total"] == 2
    finally:
        await conn.close()


async def test_projection_carries_no_classroom_and_admits_no_divergence(
    isolated_database, monkeypatch
) -> None:
    fixture = _seed_shared_gathering(
        isolated_database, classroom_count=2, learner_count=2
    )
    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            for learner_id in fixture.learner_ids:
                await service.accept_message(
                    gathering_id=fixture.gathering_id,
                    subject_id=learner_id,
                    payload=schemas.GatheringConversationAcceptMessageRequest(
                        message_body=f"Hej från {learner_id[:8]}"
                    ),
                    broadcast_window=OPEN_BROADCAST_WINDOW,
                )
            projections = [
                await service.read_conversation_for_subject(
                    gathering_id=fixture.gathering_id,
                    subject_id=learner_id,
                )
                for learner_id in fixture.learner_ids
            ]
            await conn.commit()

        first, second = projections
        assert [m.message_sequence for m in first.messages] == [1, 2]
        assert [str(m.message_id) for m in first.messages] == [
            str(m.message_id) for m in second.messages
        ]
        assert [m.visibility_state for m in first.messages] == [
            m.visibility_state for m in second.messages
        ]
        assert first.summary.conversation_id == second.summary.conversation_id

        payload = json.dumps(first.model_dump(mode="json"))
        assert "classroom" not in payload
        for classroom_id in fixture.classroom_ids:
            assert classroom_id not in payload

        # No entry point can even be told which Classroom the subject came from.
        for entry_point in (
            service.read_conversation_for_subject,
            service.accept_message,
            service.mark_read,
            service.resolve_conversation_identity,
            service.resolve_eligibility,
            conversation_repo.get_conversation_identity_by_gathering_id,
            conversation_repo.append_message,
            conversation_repo.upsert_read_state,
        ):
            parameters = inspect.signature(entry_point).parameters
            assert not any("classroom" in name for name in parameters)
    finally:
        await conn.close()


async def test_ordered_append_assigns_canonical_sequence_under_the_lock(
    isolated_database, monkeypatch
) -> None:
    fixture = _seed_shared_gathering(isolated_database)
    setup_conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, setup_conn):
            identity = await service.resolve_conversation_identity(fixture.gathering_id)
            await setup_conn.commit()
        conversation_id = identity["conversation_id"]
    finally:
        await setup_conn.close()

    async def _append(index: int) -> int:
        conn = await _open(isolated_database)
        try:
            row = await conversation_repo.append_message(
                conversation_id=conversation_id,
                author_subject_id=fixture.teacher_id,
                message_body=f"samtidig {index}",
                conn=conn,
            )
            await conn.commit()
            return int(row["message_sequence"])
        finally:
            await conn.close()

    writer_count = 8
    sequences = await asyncio.gather(*(_append(index) for index in range(writer_count)))

    assert sorted(sequences) == list(range(1, writer_count + 1))

    conn = await _open(isolated_database)
    try:
        rows = await (
            await conn.execute(
                "select message_sequence from app.gathering_conversation_messages "
                "where conversation_id = %s::uuid order by message_sequence",
                (conversation_id,),
            )
        ).fetchall()
        stored = [int(row["message_sequence"]) for row in rows]
        assert stored == list(range(1, writer_count + 1))
    finally:
        await conn.close()


async def test_identity_requires_a_canonical_gathering(
    isolated_database, monkeypatch
) -> None:
    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            with pytest.raises(service.GatheringConversationNotFoundError) as missing:
                await service.resolve_conversation_identity(str(uuid4()))
            assert service.REASON_GATHERING_NOT_FOUND in str(missing.value)
            await conn.rollback()
    finally:
        await conn.close()


async def test_append_refuses_a_connection_that_cannot_hold_the_lock(
    isolated_database, monkeypatch
) -> None:
    """§4.1 — the position is assigned under the lock, or it is not assigned.

    An autocommit connection releases the conversation row lock when the locking
    statement ends, which would leave the next position unserialized. The append
    refuses rather than assign a position it cannot serialize.
    """
    fixture = _seed_shared_gathering(isolated_database)
    setup_conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, setup_conn):
            identity = await service.resolve_conversation_identity(
                fixture.gathering_id
            )
            await setup_conn.commit()
    finally:
        await setup_conn.close()

    autocommit_conn = await psycopg.AsyncConnection.connect(
        isolated_database,
        autocommit=True,
        row_factory=dict_row,
    )
    try:
        with pytest.raises(RuntimeError, match="transactional connection"):
            await conversation_repo.append_message(
                conversation_id=identity["conversation_id"],
                author_subject_id=fixture.teacher_id,
                message_body="utan lås",
                conn=autocommit_conn,
            )
    finally:
        await autocommit_conn.close()


async def test_author_identity_is_carried_on_every_accepted_message(
    isolated_database, monkeypatch
) -> None:
    """Supply the author reference for promotion to the permanent conversation."""
    fixture = _seed_shared_gathering(isolated_database)
    learner_id = fixture.learner_ids[0]
    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            accepted = await service.accept_message(
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                payload=schemas.GatheringConversationAcceptMessageRequest(
                    message_body="En fråga."
                ),
                broadcast_window=OPEN_BROADCAST_WINDOW,
            )
            await conn.commit()

        assert str(accepted.message.author_subject_id) == learner_id
        assert accepted.message.author_state == "active"

        rows = await (
            await conn.execute(
                "select author_subject_id from app.gathering_conversation_messages "
                "where conversation_id = %s::uuid",
                (str(accepted.conversation.summary.conversation_id),),
            )
        ).fetchall()
        assert [str(row["author_subject_id"]) for row in rows] == [learner_id]
    finally:
        await conn.close()


async def test_read_position_only_advances_and_is_keyed_by_subject(
    isolated_database, monkeypatch
) -> None:
    fixture = _seed_shared_gathering(isolated_database)
    learner_id = fixture.learner_ids[0]
    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            first = await service.accept_message(
                gathering_id=fixture.gathering_id,
                subject_id=fixture.teacher_id,
                payload=schemas.GatheringConversationAcceptMessageRequest(
                    message_body="Ett"
                ),
                broadcast_window=OPEN_BROADCAST_WINDOW,
            )
            await service.accept_message(
                gathering_id=fixture.gathering_id,
                subject_id=fixture.teacher_id,
                payload=schemas.GatheringConversationAcceptMessageRequest(
                    message_body="Två"
                ),
                broadcast_window=OPEN_BROADCAST_WINDOW,
            )

            latest = await service.mark_read(
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                payload=schemas.GatheringConversationReadStateRequest(),
            )
            rewound = await service.mark_read(
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                payload=schemas.GatheringConversationReadStateRequest(
                    through_message_id=first.message.message_id
                ),
            )
            await conn.commit()

        assert latest.last_read_message_sequence == 2
        assert rewound.last_read_message_sequence == 2
        assert rewound.conversation.summary.unread_count == 0
    finally:
        await conn.close()


# --- Fail-closed acceptance --------------------------------------------------


async def test_eligibility_is_consumed_and_fails_closed(
    isolated_database, monkeypatch
) -> None:
    fixture = _seed_shared_gathering(isolated_database)
    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            # A subject Audience Resolution does not report is refused.
            stranger = await asyncio.to_thread(_seed_stranger, isolated_database)
            with pytest.raises(service.GatheringConversationForbiddenError) as refused:
                await service.read_conversation_for_subject(
                    gathering_id=fixture.gathering_id,
                    subject_id=stranger,
                )
            assert service.REASON_NOT_ELIGIBLE in str(refused.value)

            # The owning teacher reads under §5.2 teacher authority and holds
            # §6.2's moderation authority.
            eligibility = await service.resolve_eligibility(
                gathering_id=fixture.gathering_id,
                subject_id=fixture.teacher_id,
            )
            assert (
                eligibility.authority_source
                == service.ELIGIBILITY_AUTHORITY_GATHERING_TEACHER
            )
            assert eligibility.moderation_authority is True

            learner_eligibility = await service.resolve_eligibility(
                gathering_id=fixture.gathering_id,
                subject_id=fixture.learner_ids[0],
            )
            assert (
                learner_eligibility.authority_source
                == service.ELIGIBILITY_AUTHORITY_AUDIENCE_RESOLUTION
            )
            assert learner_eligibility.moderation_authority is False

            # A Gathering with no audience context proves nothing, so nothing
            # is granted.
            with pytest.raises(service.GatheringConversationForbiddenError) as unproven:
                await service.resolve_eligibility(
                    gathering_id=str(uuid4()),
                    subject_id=fixture.learner_ids[0],
                )
            assert service.REASON_AUDIENCE_CONTEXT_UNAVAILABLE in str(unproven.value)
            await conn.commit()
    finally:
        await conn.close()


def _seed_stranger(database_conninfo: str) -> str:
    with psycopg.connect(database_conninfo, autocommit=True) as conn:
        return _seed_subject(conn, "learner")


async def test_authoring_requires_the_consumed_broadcast_window(
    isolated_database, monkeypatch
) -> None:
    fixture = _seed_shared_gathering(isolated_database)
    learner_id = fixture.learner_ids[0]
    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            for window in (
                service.BroadcastAuthoringWindow(
                    is_open=False,
                    authority_source="classroom_live_broadcast_authority",
                ),
                service.BroadcastAuthoringWindow(is_open=True, authority_source=""),
            ):
                with pytest.raises(
                    service.GatheringConversationForbiddenError
                ) as refused:
                    await service.accept_message(
                        gathering_id=fixture.gathering_id,
                        subject_id=learner_id,
                        payload=schemas.GatheringConversationAcceptMessageRequest(
                            message_body="Utanför sändningen"
                        ),
                        broadcast_window=window,
                    )
                assert service.REASON_AUTHORING_WINDOW_CLOSED in str(refused.value)
            identity = await service.resolve_conversation_identity(
                fixture.gathering_id
            )
            await conn.commit()

        row = await (
            await conn.execute(
                "select count(*) as total from app.gathering_conversation_messages "
                "where conversation_id = %s::uuid",
                (identity["conversation_id"],),
            )
        ).fetchone()
        assert row["total"] == 0
    finally:
        await conn.close()


async def test_account_deletion_state_blocks_authoring(
    isolated_database, monkeypatch
) -> None:
    fixture = _seed_shared_gathering(isolated_database)
    learner_id = fixture.learner_ids[0]
    with psycopg.connect(isolated_database, autocommit=True) as seed_conn:
        seed_conn.execute(
            "update app.auth_subjects "
            "   set deletion_state = 'deletion_requested', "
            "       deletion_requested_at = now() "
            " where user_id = %s::uuid",
            (learner_id,),
        )

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            with pytest.raises(service.GatheringConversationForbiddenError) as refused:
                await service.accept_message(
                    gathering_id=fixture.gathering_id,
                    subject_id=learner_id,
                    payload=schemas.GatheringConversationAcceptMessageRequest(
                        message_body="Efter radering"
                    ),
                    broadcast_window=OPEN_BROADCAST_WINDOW,
                )
            assert service.REASON_DELETION_STATE_BLOCKS in str(refused.value)
            await conn.commit()
    finally:
        await conn.close()


async def test_submitted_and_rejected_never_reach_a_projection(
    isolated_database, monkeypatch
) -> None:
    fixture = _seed_shared_gathering(isolated_database)
    learner_id = fixture.learner_ids[0]
    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            identity = await service.resolve_conversation_identity(
                fixture.gathering_id
            )
            await conn.commit()
        conversation_id = identity["conversation_id"]

        for sequence, state in enumerate(
            ("submitted", "accepted", "hidden"), start=1
        ):
            await conn.execute(
                """
                insert into app.gathering_conversation_messages (
                  conversation_id, message_sequence, author_subject_id,
                  message_body, visibility_state
                ) values (%s::uuid, %s, %s::uuid, 'text', %s)
                """,
                (conversation_id, sequence, fixture.teacher_id, state),
            )
        await conn.execute(
            """
            insert into app.gathering_conversation_messages (
              conversation_id, message_sequence, author_subject_id,
              message_body, visibility_state
            ) values (%s::uuid, 4, %s::uuid, null, 'rejected')
            """,
            (conversation_id, fixture.teacher_id),
        )
        await conn.commit()

        with _pinned_pools(monkeypatch, conn):
            learner_view = await service.read_conversation_for_subject(
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
            )
            teacher_view = await service.read_conversation_for_subject(
                gathering_id=fixture.gathering_id,
                subject_id=fixture.teacher_id,
            )
            await conn.commit()

        assert [m.visibility_state for m in learner_view.messages] == ["accepted"]
        assert [m.visibility_state for m in teacher_view.messages] == [
            "accepted",
            "hidden",
        ]
    finally:
        await conn.close()


# --- Boundary: what this slice must not have built ---------------------------


def _code_without_prose(path: Path) -> str:
    """The module's code and SQL, with docstrings and comments removed.

    The boundary assertions below are about what these modules *do*, not about
    what their prose is allowed to name. A docstring that cites
    `app.classroom_conversations` to record that it is not re-pointed must not
    read as a re-pointing.
    """
    source = path.read_text(encoding="utf-8")
    docstring_positions: set[tuple[int, int]] = set()
    for node in ast.walk(ast.parse(source)):
        if not isinstance(
            node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
        ):
            continue
        body = getattr(node, "body", None)
        if (
            body
            and isinstance(body[0], ast.Expr)
            and isinstance(body[0].value, ast.Constant)
            and isinstance(body[0].value.value, str)
        ):
            docstring_positions.add(
                (body[0].value.lineno, body[0].value.col_offset)
            )

    pieces: list[str] = []
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type == tokenize.COMMENT:
            continue
        if token.type == tokenize.STRING and token.start in docstring_positions:
            continue
        pieces.append(token.string)
    return "\n".join(pieces)


def _module_sources() -> str:
    return "\n".join(
        _code_without_prose(path)
        for path in (REPO_SOURCE_PATH, SERVICE_SOURCE_PATH, SCHEMA_SOURCE_PATH)
    )


def _reached_module_names(*paths: Path) -> set[str]:
    names: set[str] = set()
    for path in paths:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    names.add(node.module)
                names.update(alias.name for alias in node.names)
    return names


def test_the_classroom_keyed_substrate_is_not_repointed() -> None:
    sources = _module_sources()

    for forbidden in (
        "app.classroom_conversations",
        "app.classroom_conversation_messages",
        "app.classroom_conversation_threads",
        "app.classroom_conversation_read_states",
        "app.classroom_conversation_pins",
        "app.classroom_conversation_message_events",
    ):
        assert forbidden not in sources

    reached = _reached_module_names(REPO_SOURCE_PATH, SERVICE_SOURCE_PATH)
    assert "classroom_conversations" not in reached
    assert "classroom_conversation_service" not in reached

    # And the shipped Classroom-keyed surfaces still resolve identity by
    # Classroom and still assign order under their own lock.
    classroom_repo_source = CLASSROOM_REPO_SOURCE_PATH.read_text(encoding="utf-8")
    assert "async def get_conversation_identity_by_classroom_id" in classroom_repo_source
    assert "from app.classroom_conversations" in classroom_repo_source
    assert "for update" in classroom_repo_source
    assert "get_conversation_identity_by_classroom_id" in inspect.getsource(
        classroom_conversation_service
    )
    assert hasattr(
        classroom_conversation_repo, "get_conversation_identity_by_classroom_id"
    )


def test_the_two_conversations_stay_separate() -> None:
    classroom_sources = "\n".join(
        path.read_text(encoding="utf-8")
        for path in (CLASSROOM_REPO_SOURCE_PATH, CLASSROOM_SERVICE_SOURCE_PATH)
    )
    assert "gathering_conversation" not in classroom_sources
    assert "gathering_conversations" not in _reached_module_names(
        CLASSROOM_REPO_SOURCE_PATH, CLASSROOM_SERVICE_SOURCE_PATH
    )


def test_this_slice_defines_no_substrate() -> None:
    sources = _module_sources().lower()

    for forbidden in (
        "create table",
        "alter table",
        "create index",
        "create schema",
        "drop table",
        "baseline_v2",
        "migration",
    ):
        assert forbidden not in sources

    lock = json.loads(BASELINE_V2_LOCK_PATH.read_text(encoding="utf-8"))
    slot_entry = next(
        entry for entry in lock["slots"] if entry["slot"] == GATHERING_SUBSTRATE_SLOT
    )
    assert slot_entry["filename"] == "V2_0134_gathering_conversation_substrate.sql"

    # The slot this slice consumes is 0134's, admitted before it and unchanged
    # by it. Slots above it are separate Baseline acts under their own
    # admission, and this slice authored none: the lock and the directory agree,
    # and no module here names a slot file at all.
    slot_files = sorted(
        (ROOT_DIR / "backend" / "supabase" / "baseline_v2_slots").glob("V2_*.sql")
    )
    assert len(slot_files) == len(lock["slots"])
    for slot_file in slot_files:
        if slot_file.name == slot_entry["filename"]:
            continue
        assert slot_file.stem.lower() not in sources

    repo_source = REPO_SOURCE_PATH.read_text(encoding="utf-8")
    for consumed in (
        "app.gathering_conversations",
        "app.gathering_conversation_messages",
        "app.gathering_conversation_read_states",
    ):
        assert consumed in repo_source


def test_this_slice_writes_no_closure_or_lifecycle_truth() -> None:
    sources = _module_sources()

    # `contents_cleared_at` is written only by the Live Lesson Closure Authority.
    assert "contents_cleared_at" not in sources

    # No Gathering, session, schedule, or broadcast row is read as conversation
    # truth. Eligibility is consumed from the Audience Resolution authority's
    # own surface, never re-derived from those tables here.
    for forbidden in (
        "app.gatherings",
        "app.classroom_sessions",
        "app.classroom_schedules",
        "app.gathering_audience_resolutions",
        "app.gathering_audience_resolution_learners",
        "app.gathering_audience_resolution_classrooms",
        "app.gathering_audience_definitions",
    ):
        assert forbidden not in sources


def test_eligibility_is_consumed_never_created() -> None:
    service_tree = ast.parse(SERVICE_SOURCE_PATH.read_text(encoding="utf-8"))
    consumed: set[str] = set()
    for node in ast.walk(service_tree):
        if (
            isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id == "audience_repo"
        ):
            consumed.add(node.attr)

    # Read surfaces only. No resolution is written, recomputed, or repaired.
    assert consumed == {
        "get_audience_context",
        "get_current_resolution",
        "list_resolution_learners",
    }

    sources = _module_sources()
    for forbidden in (
        "upsert_resolution",
        "resolve_audience",
        "insert_learner_outputs",
        "insert_classroom_outputs",
        "audience_resolution_service",
    ):
        assert forbidden not in sources


def test_this_slice_builds_no_delivery_intake_reconnect_register_or_moderation() -> None:
    reached = _reached_module_names(REPO_SOURCE_PATH, SERVICE_SOURCE_PATH)
    for forbidden in (
        "live_conversation_socket_service",
        "fastapi",
        "starlette",
        "APIRouter",
        "WebSocket",
        "livekit",
    ):
        assert forbidden not in reached

    sources = _module_sources()
    for forbidden in ("WebSocket", "send_json", "send_text", "broadcast_to", "APIRouter"):
        assert forbidden not in sources

    public = {name for name in dir(service) if not name.startswith("_")}
    repository_public = {
        name for name in dir(conversation_repo) if not name.startswith("_")
    }
    for forbidden in (
        "hide_message",
        "restore_message",
        "redact_message",
        "delete_message",
        "pin_message",
        "unpin_message",
        "update_message_visibility",
    ):
        assert forbidden not in public
    for forbidden in (
        "hide_message",
        "restore_message",
        "redact_message",
        "delete_message",
        "pin_message",
        "unpin_message",
    ):
        assert forbidden not in repository_public
    pin_tokens = ("pin_", "_pin", "pinned", "unpin")
    for name in repository_public | public:
        assert not any(token in name.lower() for token in pin_tokens), name

    # And the substrate itself carries no pinned column to write, which is the
    # ground the boundary rests on rather than a naming convention.
    substrate_source = (
        ROOT_DIR
        / "backend"
        / "supabase"
        / "baseline_v2_slots"
        / "V2_0134_gathering_conversation_substrate.sql"
    ).read_text(encoding="utf-8")
    assert "pinned" not in substrate_source.lower()


def test_no_new_route_or_capability_classification_is_introduced() -> None:
    from app.capability_route_registry import iter_capability_route_classifications

    registry_source = CAPABILITY_REGISTRY_PATH.read_text(encoding="utf-8")
    assert "gathering-conversation" not in registry_source

    moderation_route_group = "gathering_conversation_moderation"
    moderation_records = []
    for record in iter_capability_route_classifications():
        if record.route_group == moderation_route_group:
            moderation_records.append(record)
            continue
        assert "gathering_conversation" not in record.route_template
        assert "gathering_conversation" not in record.route_group
        assert not any(
            "gathering_conversation" in capability
            for capability in record.capabilities
        )

    # The one classified Gathering Conversation surface is moderation's, keyed
    # by Gathering and not by Classroom (§3.2/§6.2: one conversation, one
    # moderation surface, no per-Classroom view), and it carries no read,
    # acceptance, delivery or pin capability that would make it this slice's.
    assert {record.route_template for record in moderation_records} == {
        "/studio/gatherings/{gathering_id}/conversation/messages/{message_id}/hide",
        "/studio/gatherings/{gathering_id}/conversation/messages/{message_id}/restore",
        "/studio/gatherings/{gathering_id}/conversation/messages/{message_id}/redact",
        "/studio/gatherings/{gathering_id}/conversation/messages/{message_id}/delete",
    }
    for record in moderation_records:
        assert "{classroom_id}" not in record.route_template
        assert not any(
            token in capability
            for record_capabilities in (record.capabilities,)
            for capability in record_capabilities
            for token in ("pin", "delivery", "socket", "read_state")
        )

    routes_dir = ROOT_DIR / "backend" / "app" / "routes"
    assert not list(routes_dir.glob("*gathering_conversation*"))

    main_source = (ROOT_DIR / "backend" / "app" / "main.py").read_text(encoding="utf-8")
    assert "gathering_conversation" not in main_source


def test_no_concurrency_mechanism_is_asserted_as_governance() -> None:
    repo_source = REPO_SOURCE_PATH.read_text(encoding="utf-8")

    # The shipped pattern, mirrored: the conversation row is taken `for update`
    # and the sequence is `max + 1` inside that lock.
    assert "for update" in repo_source
    assert "coalesce(max(existing.message_sequence), 0) + 1" in repo_source
    assert 'is not a decision' in repo_source

    # No new serialization infrastructure is introduced beside it.
    sources = _module_sources()
    for forbidden in (
        "pg_advisory_lock",
        "pg_advisory_xact_lock",
        "asyncio.Lock",
        "Semaphore",
        "serializable",
        "lock_timeout",
    ):
        assert forbidden not in sources


def test_acceptance_assigns_visibility_in_one_named_place() -> None:
    assert conversation_repo.ACCEPTANCE_VISIBILITY_STATE == "accepted"
    assert (
        inspect.signature(conversation_repo.append_message)
        .parameters["visibility_state"]
        .default
        == conversation_repo.ACCEPTANCE_VISIBILITY_STATE
    )

    for node in ast.walk(ast.parse(SERVICE_SOURCE_PATH.read_text(encoding="utf-8"))):
        if not isinstance(node, ast.Call):
            continue
        target = node.func
        if isinstance(target, ast.Attribute) and target.attr == "append_message":
            assert not any(
                keyword.arg == "visibility_state" for keyword in node.keywords
            )
