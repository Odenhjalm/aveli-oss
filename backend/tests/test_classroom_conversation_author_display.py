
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
from app.repositories import classroom_conversations as conversation_repo
from app.services import classroom_conversation_service as service
from app.services import classroom_projection_service
from backend.bootstrap import baseline_v2

from ._scratch_database import drop_scratch_database


pytestmark = pytest.mark.anyio("asyncio")

ROOT_DIR = Path(__file__).resolve().parents[2]
BASELINE_V2_LOCK_PATH = (
    ROOT_DIR / "backend" / "supabase" / "baseline_v2_slots.lock.json"
)
REPO_SOURCE_PATH = (
    ROOT_DIR / "backend" / "app" / "repositories" / "classroom_conversations.py"
)

RESOLVED_AVATAR_URL = "https://media.aveli.test/profile/rut.jpg"




def _admin_conninfo() -> str:
    if not os.getenv("DATABASE_URL"):
        pytest.skip("DATABASE_URL is required for isolated P254 contract tests")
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
    database_name = f"aveli_p254_{uuid4().hex[:12]}"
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
    monkeypatch.setattr(conversation_repo, "pool", pinned)
    monkeypatch.setattr(service, "pool", pinned)
    yield pinned


# --- Seeding, exactly as the app writes its own rows -------------------------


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
              %s::uuid, %s::uuid, 'P254 fixture', %s, %s::uuid, 0,
              'draft', false, false, false
            )
            """,
            (course_id, teacher_id, f"p254-{course_id}", course_group_id),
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


def _seed_conversation_identity(
    conn: psycopg.Connection, classroom_id: str
) -> tuple[str, str]:
    """The conversation identity the substrate already guarantees.

    Slot `0107` creates the conversation and its root thread from the
    classroom insert itself (`ensure_classroom_conversation_identity`), so
    seeding reads the identity the shipped trigger wrote rather than writing a
    second one; the inserts below are a fallback only for a substrate without
    the trigger.
    """
    with conn.cursor() as cur:
        cur.execute(
            "select id::text from app.classroom_conversations "
            "where classroom_id = %s::uuid and lifecycle_status = 'active' "
            "limit 1",
            (classroom_id,),
        )
        row = cur.fetchone()
        if row is None:
            cur.execute(
                "insert into app.classroom_conversations "
                "(classroom_id, lifecycle_status) "
                "values (%s::uuid, 'active') returning id::text",
                (classroom_id,),
            )
            row = cur.fetchone()
        conversation_id = row[0]
        cur.execute(
            "select id::text from app.classroom_conversation_threads "
            "where conversation_id = %s::uuid and thread_kind = 'root' "
            "and thread_status = 'active' limit 1",
            (conversation_id,),
        )
        row = cur.fetchone()
        if row is None:
            cur.execute(
                "insert into app.classroom_conversation_threads "
                "(conversation_id, thread_kind, thread_status) "
                "values (%s::uuid, 'root', 'active') returning id::text",
                (conversation_id,),
            )
            row = cur.fetchone()
        thread_id = row[0]
    return conversation_id, thread_id


class _Room:
    def __init__(self, **kwargs) -> None:
        self.__dict__.update(kwargs)


def _seed_room(database_conninfo: str) -> _Room:
    with psycopg.connect(database_conninfo, autocommit=True) as conn:
        teacher_id = _seed_subject(conn, "teacher")
        learner_id = _seed_subject(conn, "learner")
        classroom_id, course_id, course_group_id = _seed_classroom(conn, teacher_id)
        conversation_id, thread_id = _seed_conversation_identity(conn, classroom_id)
    return _Room(
        teacher_id=teacher_id,
        learner_id=learner_id,
        classroom_id=classroom_id,
        course_id=course_id,
        course_group_id=course_group_id,
        conversation_id=conversation_id,
        thread_id=thread_id,
    )


def _seed_profile(
    database_conninfo: str,
    *,
    subject_id: str,
    display_name: str | None,
    with_avatar: bool = False,
) -> str | None:
    """A profile row exactly as the app already writes one.

    When an avatar is asked for, the published placement the shipped
    `profiles_avatar_projection_contract` trigger requires is seeded too, so the
    avatar under test is one the app itself would accept.
    """
    media_asset_id: str | None = None
    with psycopg.connect(database_conninfo, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "insert into app.profiles (user_id, display_name) values "
                "(%s::uuid, %s)",
                (subject_id, display_name),
            )
            if not with_avatar:
                return None

            media_asset_id = str(uuid4())
            cur.execute(
                """
                insert into app.media_assets (
                  id, media_type, purpose, original_object_path, ingest_format,
                  playback_object_path, playback_format, state
                ) values (
                  %s::uuid, 'image'::app.media_type,
                  'profile_media'::app.media_purpose,
                  %s, 'jpg', %s, 'jpg', 'ready'::app.media_state
                )
                """,
                (
                    media_asset_id,
                    f"profile/{media_asset_id}/original.jpg",
                    f"profile/{media_asset_id}/playback.jpg",
                ),
            )
            cur.execute(
                """
                insert into app.profile_media_placements (
                  subject_user_id, media_asset_id, visibility
                ) values (
                  %s::uuid, %s::uuid,
                  'published'::app.profile_media_visibility
                )
                """,
                (subject_id, media_asset_id),
            )
            cur.execute(
                "update app.profiles set avatar_media_id = %s::uuid "
                "where user_id = %s::uuid",
                (media_asset_id, subject_id),
            )
    return media_asset_id


def _tombstone_subject(database_conninfo: str, *, subject_id: str) -> None:
    """Account deletion's own end state, as its executor leaves it."""
    with psycopg.connect(database_conninfo, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                update app.auth_subjects
                   set deletion_state = 'tombstoned'::app.auth_subject_deletion_state,
                       deletion_requested_at = now(),
                       tombstoned_at = now()
                 where user_id = %s::uuid
                """,
                (subject_id,),
            )
            cur.execute(
                """
                update app.profiles
                   set avatar_media_id = null,
                       display_name = 'Borttaget konto',
                       deletion_state = 'anonymized'::app.profile_deletion_state,
                       anonymized_at = now(),
                       anonymized_display_name = 'Borttaget konto'
                 where user_id = %s::uuid
                """,
                (subject_id,),
            )


def _grant_access(monkeypatch, room: _Room) -> None:

    async def fake_read_classroom_access(
        classroom_id: str,
        *,
        user_id: str,
        subject_role: str | None,
        app_entry_allowed: bool,
    ):
        role = subject_role or "learner"
        return classroom_projection_service.ClassroomAccessEvaluation(
            classroom={
                "id": room.classroom_id,
                "course_group_id": room.course_group_id,
                "course_id": room.course_id,
                "lesson_id": None,
                "lifecycle_status": "active",
            },
            access=schemas.ClassroomAccessDecision(
                allowed=True,
                role=role,
                reason_code=(
                    "teacher_course_family_owner"
                    if role == "teacher"
                    else "learner_authorized_course"
                ),
                authority_source=(
                    "teacher_rights_course_family_ownership"
                    if role == "teacher"
                    else "course_access"
                ),
            ),
            authorized_courses=[],
        )

    monkeypatch.setattr(
        classroom_projection_service,
        "read_classroom_access",
        fake_read_classroom_access,
    )


def _stub_avatar_resolution(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Record which media ids reach the shipped avatar resolver, and answer one.

    The resolver itself is the app's one media path and is not under test here;
    what is under test is *what it is asked about* — which must be the media id
    the profile projection carries and nothing else — and that its answer is
    what the projection renders, unaltered.
    """
    asked: list[str] = []

    async def _resolve(media_asset_id):  # noqa: ANN001
        asked.append(str(media_asset_id))
        return RESOLVED_AVATAR_URL

    monkeypatch.setattr(
        service.profile_media,
        "resolve_profile_avatar_photo_url",
        _resolve,
    )
    return asked


async def _open(database_conninfo: str):
    return await psycopg.AsyncConnection.connect(
        database_conninfo, row_factory=dict_row, autocommit=True
    )


async def _post(
    *, classroom_id: str, subject_id: str, subject_role: str, body: str
):
    return await service.post_message(
        classroom_id,
        schemas.ClassroomConversationPostMessageRequest(message_body=body),
        user_id=subject_id,
        subject_role=subject_role,
    )


# --- The display is projected, never invented -------------------------------


async def test_the_projection_carries_the_authors_name_and_avatar(
    isolated_database, monkeypatch
) -> None:
    service.reset_poll_access_memo()
    room = _seed_room(isolated_database)
    media_asset_id = _seed_profile(
        isolated_database,
        subject_id=room.learner_id,
        display_name="Rut Elev",
        with_avatar=True,
    )
    asked = _stub_avatar_resolution(monkeypatch)
    _grant_access(monkeypatch, room)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            response = await _post(
                classroom_id=room.classroom_id,
                subject_id=room.learner_id,
                subject_role="learner",
                body="Kan du ta det igen?",
            )

        display = response.message.author_display
        assert str(response.message.author_subject_id) == room.learner_id
        assert response.message.author_state == "active"
        serialized = response.message.model_dump(mode="json")
        assert serialized["author_subject_id"] == room.learner_id
        assert serialized["author_state"] == "active"
        assert display.display_name == "Rut Elev"
        assert display.avatar_url == RESOLVED_AVATAR_URL
        # The avatar the projection carries is the one the *profile* points at:
        # the resolver was asked about that media asset and no other.
        assert asked == [media_asset_id]
    finally:
        await conn.close()


async def test_an_unnamed_author_falls_back_to_backend_owned_text(
    isolated_database, monkeypatch
) -> None:
    """The fallback is the register's own, imported — never a third wording."""
    service.reset_poll_access_memo()
    room = _seed_room(isolated_database)
    _seed_profile(
        isolated_database, subject_id=room.learner_id, display_name=None
    )
    asked = _stub_avatar_resolution(monkeypatch)
    _grant_access(monkeypatch, room)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            response = await _post(
                classroom_id=room.classroom_id,
                subject_id=room.learner_id,
                subject_role="learner",
                body="Tack.",
            )

        display = response.message.author_display
        assert display.display_name == service.AUTHOR_DISPLAY_NAME_FALLBACK
        assert display.display_name == "Deltagare"
        assert display.avatar_url is None
        # No avatar to resolve is not an avatar to invent: nothing was asked.
        assert asked == []
    finally:
        await conn.close()


async def test_an_author_without_a_profile_row_still_reaches_the_surface(
    isolated_database, monkeypatch
) -> None:
    # A subject with no profile projection at all is the same case as an
    # unnamed one, and it must not produce a message with no author to show.
    service.reset_poll_access_memo()
    room = _seed_room(isolated_database)
    _stub_avatar_resolution(monkeypatch)
    _grant_access(monkeypatch, room)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            response = await _post(
                classroom_id=room.classroom_id,
                subject_id=room.teacher_id,
                subject_role="teacher",
                body="Vi börjar.",
            )

        assert response.message.author_display.display_name == "Deltagare"
        assert response.message.author_display.avatar_url is None
    finally:
        await conn.close()


# --- A deleted account never comes back -------------------------------------


async def test_a_tombstoned_author_is_rendered_anonymized(
    isolated_database, monkeypatch
) -> None:
    """No original name, no original avatar, no anchor.

    The message stays in the order — nothing silently disappears — but the
    person is gone, and the projection says so with account deletion's own
    anonymized display name.
    """
    service.reset_poll_access_memo()
    room = _seed_room(isolated_database)
    _seed_profile(
        isolated_database,
        subject_id=room.learner_id,
        display_name="Rut Elev",
        with_avatar=True,
    )
    _stub_avatar_resolution(monkeypatch)
    _grant_access(monkeypatch, room)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            response = await _post(
                classroom_id=room.classroom_id,
                subject_id=room.learner_id,
                subject_role="learner",
                body="Jag lämnar snart.",
            )
            assert response.message.author_display.display_name == "Rut Elev"

        _tombstone_subject(isolated_database, subject_id=room.learner_id)
        asked = _stub_avatar_resolution(monkeypatch)
        service.reset_poll_access_memo()

        with _pinned_pools(monkeypatch, conn):
            projection = await service.read_conversation_for_subject(
                room.classroom_id,
                user_id=room.teacher_id,
                subject_role="teacher",
            )

        assert projection is not None
        message = projection.messages[0]
        assert message.author_state == "tombstoned"
        assert message.author_subject_id is None
        assert message.model_dump(mode="json")["author_subject_id"] is None
        assert message.author_display.display_name == "Borttaget konto"
        assert message.author_display.display_name == (
            service.TOMBSTONED_AUTHOR_DISPLAY_NAME
        )
        assert message.author_display.avatar_url is None
        # The original name is nowhere in what a surface receives.
        assert "Rut Elev" not in projection.model_dump_json()
        # And the deleted account's avatar was never even looked up.
        assert asked == []
        # The message itself is still there, in its own position.
        assert message.message_sequence == 1
        assert message.message_body == "Jag lämnar snart."
    finally:
        await conn.close()


def test_the_author_display_read_is_gated_on_the_same_tombstone_condition() -> None:
    # Both display columns are selected under the same active-subject test as
    # the author anchor, so a deleted account's name and avatar are never read
    # in the first place. Asserted on the SQL because it is the layer that
    # decides what leaves the database.
    source = REPO_SOURCE_PATH.read_text(encoding="utf-8")
    start = source.index("async def list_messages_for_conversation")
    end = source.index("async def", start + 10)
    read_query = source[start:end]

    gate = "coalesce(subject.deletion_state::text, 'active') = 'active'"
    for anchor in (
        "author_subject_id",
        "author_state",
        "author_display_name",
        "author_avatar_media_id",
    ):
        assert f"end as {anchor}" in read_query

    # Four gated cases: the anchor, the state, the name and the avatar.
    assert read_query.count(gate) == 4
    assert "author_profile.display_name" in read_query
    assert "author_profile.avatar_media_id" in read_query
    # And the write receipts still select no display: the projection is the
    # only reader of the profile join.
    receipts = source[end:]
    assert "author_profile" not in receipts


# --- Bounded enrichment ------------------------------------------------------


async def test_one_author_is_resolved_once_however_many_messages(
    isolated_database, monkeypatch
) -> None:
    # The enrichment reads per distinct avatar, not per message, so a talkative
    # author costs one resolution and a projection compose stays bounded.
    service.reset_poll_access_memo()
    room = _seed_room(isolated_database)
    media_asset_id = _seed_profile(
        isolated_database,
        subject_id=room.learner_id,
        display_name="Rut Elev",
        with_avatar=True,
    )
    _grant_access(monkeypatch, room)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            for index in range(1, 31):
                await conversation_repo.append_message(
                    conversation_id=room.conversation_id,
                    root_thread_id=room.thread_id,
                    author_subject_id=room.learner_id,
                    message_body=f"Reflektion {index}",
                    content_hash=f"{index:064d}",
                    authority_source="course_access",
                    conn=conn,
                )
            asked = _stub_avatar_resolution(monkeypatch)
            projection = await service.read_conversation_for_subject(
                room.classroom_id,
                user_id=room.learner_id,
                subject_role="learner",
            )

        assert projection is not None
        assert len(projection.messages) == 30
        assert asked == [media_asset_id]
        assert all(
            message.author_display.display_name == "Rut Elev"
            for message in projection.messages
        )
    finally:
        await conn.close()
