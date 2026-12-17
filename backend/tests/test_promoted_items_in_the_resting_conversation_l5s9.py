from __future__ import annotations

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

from app import schemas
from app.repositories import classroom_conversations as classroom_conversation_repo
from app.repositories import gathering_conversations as conversation_repo
from app.repositories import live_lesson_closure as closure_repo
from app.services import classroom_conversation_service
from app.services import classroom_projection_service
from app.services import live_lesson_closure_act_service as act_service
from app.services import live_lesson_promotion_service as promotion_service
from backend.bootstrap import baseline_v2

from ._scratch_database import drop_scratch_database


ROOT_DIR = Path(__file__).resolve().parents[2]
BASELINE_V2_LOCK_PATH = ROOT_DIR / "backend" / "supabase" / "baseline_v2_slots.lock.json"
BACKEND_APP_DIR = ROOT_DIR / "backend" / "app"
FRONTEND_LIB_DIR = ROOT_DIR / "frontend" / "lib"

PROMOTIONS_RELATION = "classroom_conversation_message_promotions"




def _admin_conninfo() -> str:
    if not os.getenv("DATABASE_URL"):
        pytest.skip("DATABASE_URL is required for isolated LCR-5 contract tests")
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
def _isolated_database():
    database_name = f"aveli_l5s9_{uuid4().hex[:12]}"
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
    with _isolated_database() as database_conninfo:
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
def _pinned_pools(monkeypatch, conn):  # noqa: ANN001
    pinned = _PinnedConnectionPool(conn)
    monkeypatch.setattr(closure_repo, "pool", pinned)
    monkeypatch.setattr(conversation_repo, "pool", pinned)
    monkeypatch.setattr(classroom_conversation_repo, "pool", pinned)
    monkeypatch.setattr(promotion_service, "pool", pinned)
    monkeypatch.setattr(act_service, "pool", pinned)
    yield pinned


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


def _seed_classroom(conn: psycopg.Connection, teacher_id: str) -> tuple[str, str, str]:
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
              %s::uuid, %s::uuid, 'LCR-5 fixture', %s, %s::uuid, 0,
              'draft', false, false, false
            )
            """,
            (course_id, teacher_id, f"lcr5-{course_id}", course_group_id),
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
    return classroom_id, course_id, course_group_id


def _seed_gathering(conn: psycopg.Connection, teacher_id: str) -> str:
    gathering_id = str(uuid4())
    with conn.cursor() as cur:
        cur.execute(
            """
            insert into app.gatherings (
              id, teacher_subject_id, title, scheduled_start_at, scheduled_end_at,
              lifecycle_status, visibility_status, request_id, request_fingerprint,
              created_by_subject_id
            ) values (
              %s::uuid, %s::uuid, 'LCR-5 Gathering', now(), now() + interval '1 hour',
              'scheduled', 'visible', %s, %s, %s::uuid
            )
            """,
            (gathering_id, teacher_id, f"gathering-{gathering_id}", "a" * 64, teacher_id),
        )
    return gathering_id


def _seed_session(conn: psycopg.Connection, *, gathering_id: str, classroom_id: str) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            insert into app.classroom_schedules (
              id, classroom_id, scheduled_start_at, scheduled_end_at, schedule_status
            ) values (%s::uuid, %s::uuid, now(), now() + interval '1 hour', 'scheduled')
            on conflict (id) do nothing
            """,
            (gathering_id, classroom_id),
        )
        cur.execute(
            """
            insert into app.classroom_sessions (
              id, classroom_id, schedule_id, lifecycle_status,
              started_at, ended_at, cancelled_at
            ) values (%s::uuid, %s::uuid, %s::uuid, 'ended', now(), now(), null)
            """,
            (str(uuid4()), classroom_id, gathering_id),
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


def _seed_message(
    conn: psycopg.Connection,
    *,
    conversation_id: str,
    author_subject_id: str,
    message_sequence: int,
    message_body: str,
) -> str:
    message_id = str(uuid4())
    with conn.cursor() as cur:
        cur.execute(
            """
            insert into app.gathering_conversation_messages (
              id, conversation_id, message_sequence, author_subject_id,
              message_body, visibility_state
            ) values (%s::uuid, %s::uuid, %s, %s::uuid, %s, 'accepted')
            """,
            (message_id, conversation_id, message_sequence, author_subject_id, message_body),
        )
        cur.execute(
            """
            insert into app.gathering_conversation_message_events (
              conversation_id, message_id, event_sequence, event_type,
              next_lifecycle_status, actor_subject_id, authority_source
            ) values (
              %s::uuid, %s::uuid, 1, 'message_accepted', 'accepted',
              %s::uuid, 'gathering_conversation_authority'
            )
            """,
            (conversation_id, message_id, author_subject_id),
        )
    return message_id


class _Lesson:
    def __init__(self, **kwargs) -> None:
        self.__dict__.update(kwargs)


def _seed_lesson(database_conninfo: str, *, message_count: int = 3) -> _Lesson:
    with psycopg.connect(database_conninfo, autocommit=True) as conn:
        teacher_id = _seed_subject(conn, "teacher")
        learner_id = _seed_subject(conn, "learner")
        classroom_id, course_id, course_group_id = _seed_classroom(conn, teacher_id)
        gathering_id = _seed_gathering(conn, teacher_id)
        _seed_session(conn, gathering_id=gathering_id, classroom_id=classroom_id)
        conversation_id = _seed_conversation(conn, gathering_id)
        message_ids = [
            _seed_message(
                conn,
                conversation_id=conversation_id,
                author_subject_id=learner_id,
                message_sequence=index,
                message_body=f"lesson words {index}",
            )
            for index in range(1, message_count + 1)
        ]
    return _Lesson(
        teacher_id=teacher_id,
        learner_id=learner_id,
        classroom_id=classroom_id,
        course_id=course_id,
        course_group_id=course_group_id,
        gathering_id=gathering_id,
        conversation_id=conversation_id,
        message_ids=message_ids,
    )


async def _open(database_conninfo: str):
    return await psycopg.AsyncConnection.connect(
        database_conninfo, row_factory=dict_row, autocommit=True
    )


def _grant_learner_access(monkeypatch, lesson: _Lesson) -> None:

    async def fake_read_classroom_access(
        classroom_id: str,
        *,
        user_id: str,
        subject_role: str | None,
        app_entry_allowed: bool,
    ):
        return classroom_projection_service.ClassroomAccessEvaluation(
            classroom={
                "id": lesson.classroom_id,
                "course_group_id": lesson.course_group_id,
                "course_id": lesson.course_id,
                "lesson_id": None,
                "lifecycle_status": "active",
            },
            access=schemas.ClassroomAccessDecision(
                allowed=True,
                role=subject_role or "learner",
                reason_code="learner_authorized_course",
                authority_source="course_access",
            ),
            authorized_courses=[],
        )

    monkeypatch.setattr(
        classroom_projection_service,
        "read_classroom_access",
        fake_read_classroom_access,
    )


# --- Nothing was added: the structural proofs --------------------------------


def test_the_provenance_relation_is_referenced_by_one_backend_module_and_no_read_path():
    referencing = sorted(
        path.relative_to(ROOT_DIR).as_posix()
        for path in BACKEND_APP_DIR.rglob("*.py")
        if PROMOTIONS_RELATION in path.read_text(encoding="utf-8")
    )

    assert referencing == ["backend/app/repositories/live_lesson_promotion.py"], (
        "the promotion provenance relation must be reachable only from the module "
        f"that writes it; found {referencing}"
    )


def test_no_frontend_source_names_promotion_provenance_or_live_lesson_origin():
    """No badge, no 'from the live lesson', no separate section.

    `C2` §6 — a promoted item is met *"as ordinary calm Conversation, not as
    leftover live chat"*. The frontend cannot render a distinction it has no
    symbol for.
    """
    forbidden = (
        PROMOTIONS_RELATION,
        "promotion_provenance",
        "promotedAt",
        "promotedFrom",
        "sourceGatheringId",
        "live_lesson_closure_promotion",
    )
    offenders: list[str] = []
    for path in FRONTEND_LIB_DIR.rglob("*.dart"):
        text = path.read_text(encoding="utf-8")
        for token in forbidden:
            if token in text:
                offenders.append(f"{path.relative_to(ROOT_DIR).as_posix()}: {token}")

    assert offenders == [], (
        "the frontend must carry no promotion-provenance symbol; found: " + str(offenders)
    )


def test_the_resting_message_projection_has_no_provenance_field():
    """The projection's field set is closed, and provenance is not in it.

    `extra="forbid"` is what makes this more than a snapshot: a provenance field
    could not be added to the payload by accident even if a read produced one.
    """
    projection = schemas.ClassroomConversationMessageProjection
    assert projection.model_config.get("extra") == "forbid"

    assert set(projection.model_fields) == {
        "message_id",
        "thread_id",
        "message_sequence",
        "author_subject_id",
        "author_state",
        "author_display",
        "lifecycle_status",
        "visibility",
        "message_body",
        "pinned",
        "created_at",
        "updated_at",
    }


def test_the_resting_read_projects_pinned_as_a_boolean_and_never_the_pin_reason():
    """`pinned` is the whole pinned signal the surface gets.

    Promotion writes `reason_code = 'live_lesson_closure_promotion'` on CONV-A's
    pin (`live_lesson_promotion_service.py:338`). If that reason ever reached the
    projection, a promoted message would be distinguishable from any other pin —
    so the read must select the boolean and nothing else.
    """
    source = (
        BACKEND_APP_DIR / "repositories" / "classroom_conversations.py"
    ).read_text(encoding="utf-8")
    start = source.index("async def list_messages_for_conversation")
    end = source.index("async def", start + 10)
    read_query = source[start:end]

    assert "(pin.id is not null) as pinned" in read_query
    assert "reason_code" not in read_query
    assert "message.message_sequence asc" in read_query


# --- The whole path, against a real replay -----------------------------------


async def test_a_learner_opening_the_classroom_afterwards_meets_an_ordinary_pin(
    isolated_database, monkeypatch
):
    """The end-to-end property, on the deployed schema.

    A lesson runs, the teacher keeps one message, closure promotes it and removes
    everything on the Gathering side, and the learner opens the Classroom. What
    they meet is one ordinary pinned message — not a lesson transcript, not a
    section, not a badge — and the source it was copied from is gone.
    """
    lesson = _seed_lesson(isolated_database, message_count=3)
    kept_message_id = lesson.message_ids[1]
    _grant_learner_access(monkeypatch, lesson)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            outcome = await act_service.run_closure_sequence(
                gathering_id=lesson.gathering_id,
                kept_message_ids=[kept_message_id],
                target_classroom_id=lesson.classroom_id,
                acting_subject_id=lesson.teacher_id,
            )
            assert outcome.ran is True
            assert outcome.promoted_count == 1

            projection = (
                await classroom_conversation_service.read_conversation_for_subject(
                    lesson.classroom_id,
                    user_id=lesson.learner_id,
                    subject_role="learner",
                )
            )
    finally:
        await conn.close()

    assert projection is not None

    # One message, and it is the kept one — nothing else from the lesson came
    # across. `LLCA` §3.5: preservation is opt-in, ephemerality is the default.
    assert len(projection.messages) == 1
    promoted = projection.messages[0]
    assert promoted.message_body == "lesson words 2"

    # An ordinary pinned message: pinned by CONV-A's own model, authored by the
    # original learner (`LLCA` §4's erasure anchor), carrying no other signal.
    assert promoted.pinned is True
    assert str(promoted.author_subject_id) == lesson.learner_id
    assert promoted.author_state == "active"
    assert promoted.message_sequence == 1
    # CONV-A's own substrate defaults, which `append_message` does not override
    # for a promotion any more than for anything else. A promoted message that
    # arrived in some other lifecycle or visibility would be distinguishable.
    assert promoted.lifecycle_status == "accepted"
    assert promoted.visibility == "visible"

    # Whatever the payload carries, it carries no provenance.
    assert "promotion" not in promoted.model_dump_json()
    assert "gathering" not in promoted.model_dump_json()

    with psycopg.connect(isolated_database, autocommit=True) as check:
        with check.cursor() as cur:
            cur.execute(
                "select count(*) from app.gathering_conversation_messages "
                "where conversation_id = %s::uuid",
                (lesson.conversation_id,),
            )
            assert cur.fetchone()[0] == 0

            # And the provenance row stands, unreferenced by anything the learner
            # can reach. `LLCA` §3.3's mark survives the source it names.
            cur.execute(
                "select source_message_id::text, source_gathering_id::text "
                "from app.classroom_conversation_message_promotions "
                "where message_id = %s::uuid",
                (str(promoted.message_id),),
            )
            provenance = cur.fetchone()
            assert provenance == (kept_message_id, lesson.gathering_id)


async def test_a_promoted_message_takes_no_ordering_exception(
    isolated_database, monkeypatch
):
    """It sorts by `message_sequence` like everything else in the room.

    Seeded with an ordinary Classroom message already present, so the promoted
    one has something to be ordered against. If promotion carried an ordering
    exception — newest-first, promoted-first, a separate region — this is where
    it would show.
    """
    lesson = _seed_lesson(isolated_database, message_count=2)
    kept_message_id = lesson.message_ids[0]
    _grant_learner_access(monkeypatch, lesson)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            identity = (
                await classroom_conversation_repo.ensure_classroom_conversation_identity(
                    classroom_id=lesson.classroom_id,
                    conn=conn,
                )
            )
            # An ordinary Classroom message, authored before the promotion.
            await classroom_conversation_repo.append_message(
                conversation_id=str(identity["conversation_id"]),
                root_thread_id=str(identity["root_thread_id"]),
                author_subject_id=lesson.teacher_id,
                message_body="an ordinary room message",
                content_hash="0" * 64,
                authority_source="teacher_rights_course_family_ownership",
                conn=conn,
            )

            await act_service.run_closure_sequence(
                gathering_id=lesson.gathering_id,
                kept_message_ids=[kept_message_id],
                target_classroom_id=lesson.classroom_id,
                acting_subject_id=lesson.teacher_id,
            )

            projection = (
                await classroom_conversation_service.read_conversation_for_subject(
                    lesson.classroom_id,
                    user_id=lesson.learner_id,
                    subject_role="learner",
                )
            )
    finally:
        await conn.close()

    assert projection is not None
    bodies = [message.message_body for message in projection.messages]
    sequences = [message.message_sequence for message in projection.messages]

    # Arrival order, by sequence. The promoted message is second because it was
    # written second — not because it is promoted.
    assert bodies == ["an ordinary room message", "lesson words 1"]
    assert sequences == sorted(sequences)

    pinned = [message.pinned for message in projection.messages]
    assert pinned == [False, True]
