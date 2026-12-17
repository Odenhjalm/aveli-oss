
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

from app.repositories import classroom_conversations as classroom_conversation_repo
from app.repositories import gathering_conversations as conversation_repo
from app.repositories import live_lesson_closure as closure_repo
from app.repositories import live_lesson_closure_removal as removal_repo
from app.repositories import live_lesson_promotion as promotion_repo
from app.services import live_lesson_closure_act_service as act_service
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

GATHERING_CONVERSATION_RELATIONS = (
    "app.gathering_conversations",
    "app.gathering_conversation_messages",
    "app.gathering_conversation_read_states",
    "app.gathering_conversation_message_events",
)
CONV_A_RELATIONS = (
    "app.classroom_conversations",
    "app.classroom_conversation_threads",
    "app.classroom_conversation_messages",
    "app.classroom_conversation_pins",
)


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


def _lock() -> dict:
    return json.loads(BASELINE_V2_LOCK_PATH.read_text(encoding="utf-8"))


def _baseline_v2_slot_paths() -> list[Path]:
    return [ROOT_DIR / entry["path"] for entry in _lock()["slots"]]


@contextmanager
def _isolated_closure_act_database():
    """The certified terminal, plus the prepared slot, applied to neither."""
    database_name = f"aveli_l5s6_{uuid4().hex[:12]}"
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
    with _isolated_closure_act_database() as database_conninfo:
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
    monkeypatch.setattr(promotion_service, "pool", pinned)
    monkeypatch.setattr(act_service, "pool", pinned)
    # The pinned connection is shared, so a service `commit()` would end the
    # test's own transaction scope. Both services commit deliberately; the
    # pinned connection is autocommit, so the commit is a no-op rather than a
    # lie, and the writes are real.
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
    return classroom_id


def _seed_gathering(conn: psycopg.Connection, teacher_id: str) -> str:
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
              %s::uuid, %s::uuid, 'LCR-5 Gathering', now(), now() + interval '1 hour',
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


def _seed_session(
    conn: psycopg.Connection,
    *,
    gathering_id: str,
    classroom_id: str,
    lifecycle_status: str,
) -> None:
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
              null
            )
            """,
            (
                str(uuid4()),
                classroom_id,
                gathering_id,
                lifecycle_status,
                lifecycle_status,
                lifecycle_status,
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


def _seed_message(
    conn: psycopg.Connection,
    *,
    conversation_id: str,
    author_subject_id: str,
    message_sequence: int,
    visibility_state: str = "accepted",
    message_body: str | None = "kept words",
    with_event: bool = True,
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
        if with_event:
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
        cur.execute(
            """
            insert into app.gathering_conversation_read_states (
              conversation_id, subject_id, last_read_message_sequence
            ) values (%s::uuid, %s::uuid, %s)
            on conflict (conversation_id, subject_id)
              do update set last_read_message_sequence = excluded.last_read_message_sequence
            """,
            (conversation_id, author_subject_id, message_sequence),
        )
    return message_id


def _counts(conn: psycopg.Connection, relations, predicate: str = "") -> dict[str, int]:
    counts: dict[str, int] = {}
    with conn.cursor() as cur:
        for relation in relations:
            cur.execute(f"select count(*) from {relation} {predicate}")  # noqa: S608
            counts[relation] = int(cur.fetchone()[0])
    return counts


async def _open(database_conninfo: str):
    return await psycopg.AsyncConnection.connect(
        database_conninfo,
        row_factory=dict_row,
        autocommit=True,
    )


class _Lesson:
    def __init__(self, **kwargs) -> None:
        self.__dict__.update(kwargs)


def _seed_lesson(
    database_conninfo: str,
    *,
    lifecycle_status: str = "ended",
    message_count: int = 3,
) -> _Lesson:
    with psycopg.connect(database_conninfo, autocommit=True) as conn:
        teacher_id = _seed_subject(conn, "teacher")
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
        message_ids = [
            _seed_message(
                conn,
                conversation_id=conversation_id,
                author_subject_id=learner_id,
                message_sequence=index,
                message_body=f"kept words {index}",
            )
            for index in range(1, message_count + 1)
        ]
    return _Lesson(
        teacher_id=teacher_id,
        learner_id=learner_id,
        classroom_id=classroom_id,
        gathering_id=gathering_id,
        conversation_id=conversation_id,
        message_ids=message_ids,
    )


# --- The slot is replayed, not admitted --------------------------------------


def test_slot_0136_is_admitted_and_the_lock_terminal_is_coherent():
    lock = _lock()
    entries = lock["slots"]
    terminal = entries[-1]

    assert SLOT_0136_PATH.exists()

    # 1. Slot 0136 remains admitted, exactly as recorded.
    entry_0136 = next(entry for entry in entries if entry["slot"] == 136)
    assert entry_0136["filename"] == (
        "V2_0136_classroom_conversation_promotion_provenance.sql"
    )
    # 2. The protected range covers the terminal.
    assert lock["protected_max_slot"] == terminal["slot"]
    assert terminal["slot"] >= 136
    # 3 & 4. `schema_verification` agrees with the terminal entry —
    # `baseline_v2_cutover:483` raises if `expected_counts` differs.
    assert lock["schema_verification"]["expected_counts"] == terminal["post_counts"]
    assert len(lock["schema_verification"]["expected_schema_hash"]) == 64

    # The file hash is the lock's declared strategy, not a raw byte hash.
    assert lock["hash_strategy"] == "sha256_lf_normalized_utf8"

    # And the directory and the lock describe the same set.
    import os

    files = sorted(
        f
        for f in os.listdir(ROOT_DIR / "backend" / "supabase" / "baseline_v2_slots")
        if f.endswith(".sql")
    )
    assert files == sorted(entry["filename"] for entry in entries)




async def test_a_promoted_item_survives_the_sources_removal(
    isolated_database, monkeypatch
):
    """`LLCA` §4, proven rather than asserted — the whole point of the slice.

    The item is promoted, the entire Gathering Conversation it came from is then
    removed, and the promoted message is read back afterwards: same body, same
    author, still pinned, provenance intact. *"there is no ongoing dependency;
    the promoted message is independent and survives the source's removal."*
    """
    lesson = _seed_lesson(isolated_database)
    source_id = lesson.message_ids[0]

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            outcome = await promotion_service.promote_items(
                gathering_id=lesson.gathering_id,
                conversation_id=lesson.conversation_id,
                source_message_ids=[source_id],
                target_classroom_id=lesson.classroom_id,
                acting_subject_id=lesson.teacher_id,
            )
            assert outcome.promoted_count == 1
            promoted = outcome.promoted[0]

            # Now remove the source, entirely.
            await act_service.remove_conversation_contents(
                conversation_id=lesson.conversation_id
            )
    finally:
        await conn.close()

    with psycopg.connect(isolated_database, autocommit=True) as check_conn:
        with check_conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                "select id::text as id, message_body, author_subject_id::text as "
                "author_subject_id, lifecycle_status "
                "from app.classroom_conversation_messages where id = %s::uuid",
                (promoted.promoted_message_id,),
            )
            message = cur.fetchone()
            cur.execute(
                "select pin_status from app.classroom_conversation_pins "
                "where message_id = %s::uuid",
                (promoted.promoted_message_id,),
            )
            pin = cur.fetchone()
            cur.execute(
                "select source_message_id::text as source_message_id, "
                "source_gathering_id::text as source_gathering_id "
                "from app.classroom_conversation_message_promotions "
                "where message_id = %s::uuid",
                (promoted.promoted_message_id,),
            )
            provenance = cur.fetchone()
            cur.execute(
                "select count(*) from app.gathering_conversation_messages "
                "where id = %s::uuid",
                (source_id,),
            )
            source_remaining = cur.fetchone()["count"]

    # The source is gone.
    assert source_remaining == 0
    # The copy is not.
    assert message is not None
    assert message["message_body"] == "kept words 1"
    assert message["author_subject_id"] == lesson.learner_id
    assert message["lifecycle_status"] == "accepted"
    assert pin is not None and pin["pin_status"] == "active"
    # And its provenance still names a source that no longer exists, which is
    # exactly what "no ongoing dependency" means.
    assert provenance is not None
    assert provenance["source_message_id"] == source_id
    assert provenance["source_gathering_id"] == lesson.gathering_id


async def test_promotion_carries_the_original_author_and_makes_the_teacher_none(
    isolated_database, monkeypatch
):
    """`LLCA` §3.3 and `ADA` §3 — the teacher promotes and does not author."""
    lesson = _seed_lesson(isolated_database)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            outcome = await promotion_service.promote_items(
                gathering_id=lesson.gathering_id,
                conversation_id=lesson.conversation_id,
                source_message_ids=lesson.message_ids,
                target_classroom_id=lesson.classroom_id,
                acting_subject_id=lesson.teacher_id,
            )
    finally:
        await conn.close()

    assert outcome.promoted_count == 3
    for item in outcome.promoted:
        assert item.author_subject_id == lesson.learner_id
        assert item.author_subject_id != lesson.teacher_id

    with psycopg.connect(isolated_database, autocommit=True) as check_conn:
        with check_conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                "select pinned_by_subject_id::text as pinned_by "
                "from app.classroom_conversation_pins "
                "where message_id = %s::uuid",
                (outcome.promoted[0].promoted_message_id,),
            )
            pin = cur.fetchone()
    # The teacher is the pinner, which is CONV-A's own model, and nothing else.
    assert pin["pinned_by"] == lesson.teacher_id


async def test_an_item_whose_author_deleted_their_account_is_refused(
    isolated_database, monkeypatch
):
    lesson = _seed_lesson(isolated_database, message_count=1)

    with psycopg.connect(isolated_database, autocommit=True) as conn:
        conn.execute(
            """
            update app.auth_subjects
               set deletion_state = 'tombstoned',
                   deletion_requested_at = now(),
                   tombstoned_at = now()
             where user_id = %s::uuid
            """,
            (lesson.learner_id,),
        )
        before = _counts(conn, CONV_A_RELATIONS)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            outcome = await promotion_service.promote_items(
                gathering_id=lesson.gathering_id,
                conversation_id=lesson.conversation_id,
                source_message_ids=lesson.message_ids,
                target_classroom_id=lesson.classroom_id,
                acting_subject_id=lesson.teacher_id,
            )
    finally:
        await conn.close()

    assert outcome.promoted_count == 0
    assert len(outcome.refused) == 1
    assert outcome.refused[0].refused_reason == (
        promotion_service.REFUSED_NO_AUTHOR_ANCHOR
    )

    with psycopg.connect(isolated_database, autocommit=True) as check_conn:
        after = _counts(check_conn, CONV_A_RELATIONS)
    # Refusal leaves nothing behind — no message, no pin, no provenance.
    assert after["app.classroom_conversation_messages"] == (
        before["app.classroom_conversation_messages"]
    )
    assert after["app.classroom_conversation_pins"] == (
        before["app.classroom_conversation_pins"]
    )


@pytest.mark.parametrize(
    "visibility_state,body",
    (
        ("hidden", "hidden body"),
        ("redacted", None),
        ("deleted", None),
        ("submitted", "submitted body"),
    ),
)
async def test_only_accepted_and_restored_items_are_promotable(
    isolated_database, monkeypatch, visibility_state, body
):
    """`LLCA` §3.2 / `C2` §4 — moderated or removed items are not selectable."""
    lesson = _seed_lesson(isolated_database, message_count=0)

    with psycopg.connect(isolated_database, autocommit=True) as conn:
        message_id = _seed_message(
            conn,
            conversation_id=lesson.conversation_id,
            author_subject_id=lesson.learner_id,
            message_sequence=1,
            visibility_state=visibility_state,
            message_body=body,
            with_event=False,
        )

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            outcome = await promotion_service.promote_items(
                gathering_id=lesson.gathering_id,
                conversation_id=lesson.conversation_id,
                source_message_ids=[message_id],
                target_classroom_id=lesson.classroom_id,
                acting_subject_id=lesson.teacher_id,
            )
    finally:
        await conn.close()

    assert outcome.promoted_count == 0
    assert outcome.refused[0].refused_reason == (
        promotion_service.REFUSED_NOT_PROMOTABLE
    )


async def test_one_item_may_be_promoted_into_more_than_one_owned_classroom(
    isolated_database, monkeypatch
):
    lesson = _seed_lesson(isolated_database, message_count=1)
    source_id = lesson.message_ids[0]

    with psycopg.connect(isolated_database, autocommit=True) as conn:
        second_classroom = _seed_classroom(conn, lesson.teacher_id)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            first = await promotion_service.promote_items(
                gathering_id=lesson.gathering_id,
                conversation_id=lesson.conversation_id,
                source_message_ids=[source_id],
                target_classroom_id=lesson.classroom_id,
                acting_subject_id=lesson.teacher_id,
            )
            second = await promotion_service.promote_items(
                gathering_id=lesson.gathering_id,
                conversation_id=lesson.conversation_id,
                source_message_ids=[source_id],
                target_classroom_id=second_classroom,
                acting_subject_id=lesson.teacher_id,
            )
    finally:
        await conn.close()

    assert first.promoted_count == 1
    assert second.promoted_count == 1
    assert (
        first.promoted[0].promoted_message_id
        != second.promoted[0].promoted_message_id
    )
    assert (
        first.promoted[0].target_conversation_id
        != second.promoted[0].target_conversation_id
    )

    with psycopg.connect(isolated_database, autocommit=True) as check_conn:
        rows = check_conn.execute(
            "select count(*) from app.classroom_conversation_message_promotions "
            "where source_message_id = %s::uuid",
            (source_id,),
        ).fetchone()[0]
    assert rows == 2




async def test_removal_empties_the_contents_and_keeps_the_identity(
    isolated_database, monkeypatch
):
    lesson = _seed_lesson(isolated_database, message_count=3)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            counts = await act_service.remove_conversation_contents(
                conversation_id=lesson.conversation_id
            )
    finally:
        await conn.close()

    # Exactly the four relations, and no key the act does not own.
    assert set(counts) == {
        "gathering_conversation_message_events",
        "gathering_conversation_read_states",
        "gathering_conversation_messages",
        "gathering_conversations_marked_cleared",
    }
    assert counts["gathering_conversation_messages"] == 3
    assert counts["gathering_conversation_message_events"] == 3
    assert counts["gathering_conversation_read_states"] == 1
    assert counts["gathering_conversations_marked_cleared"] == 1

    predicate = (
        f"where conversation_id = '{lesson.conversation_id}'::uuid"  # noqa: S608
    )
    with psycopg.connect(isolated_database, autocommit=True) as check_conn:
        remaining = _counts(
            check_conn,
            (
                "app.gathering_conversation_messages",
                "app.gathering_conversation_read_states",
                "app.gathering_conversation_message_events",
            ),
            predicate,
        )
        identity = check_conn.execute(
            "select contents_cleared_at from app.gathering_conversations "
            "where id = %s::uuid",
            (lesson.conversation_id,),
        ).fetchone()

    assert all(count == 0 for count in remaining.values())
    # The identity survives and records that a removal occurred.
    assert identity is not None
    assert identity[0] is not None


async def test_removal_affects_no_permanent_classroom_conversation_content(
    isolated_database, monkeypatch
):
    lesson = _seed_lesson(isolated_database, message_count=2)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            await promotion_service.promote_items(
                gathering_id=lesson.gathering_id,
                conversation_id=lesson.conversation_id,
                source_message_ids=lesson.message_ids,
                target_classroom_id=lesson.classroom_id,
                acting_subject_id=lesson.teacher_id,
            )

            with psycopg.connect(isolated_database, autocommit=True) as before_conn:
                before = _counts(before_conn, CONV_A_RELATIONS)

            await act_service.remove_conversation_contents(
                conversation_id=lesson.conversation_id
            )
    finally:
        await conn.close()

    with psycopg.connect(isolated_database, autocommit=True) as check_conn:
        after = _counts(check_conn, CONV_A_RELATIONS)

    assert after == before


async def test_removal_touches_no_other_conversation(
    isolated_database, monkeypatch
):
    """One lesson's closure removes one lesson's contents."""
    first = _seed_lesson(isolated_database, message_count=2)
    second = _seed_lesson(isolated_database, message_count=2)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            await act_service.remove_conversation_contents(
                conversation_id=first.conversation_id
            )
    finally:
        await conn.close()

    with psycopg.connect(isolated_database, autocommit=True) as check_conn:
        surviving = check_conn.execute(
            "select count(*) from app.gathering_conversation_messages "
            "where conversation_id = %s::uuid",
            (second.conversation_id,),
        ).fetchone()[0]
        untouched = check_conn.execute(
            "select contents_cleared_at from app.gathering_conversations "
            "where id = %s::uuid",
            (second.conversation_id,),
        ).fetchone()[0]

    assert surviving == 2
    assert untouched is None




async def test_a_lesson_where_nothing_was_kept_completes_exactly_as_one_where_something_was(
    isolated_database, monkeypatch
):
    kept_lesson = _seed_lesson(isolated_database, message_count=3)
    bare_lesson = _seed_lesson(isolated_database, message_count=3)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            with_selection = await act_service.run_closure_sequence(
                gathering_id=kept_lesson.gathering_id,
                kept_message_ids=[kept_lesson.message_ids[0]],
                target_classroom_id=kept_lesson.classroom_id,
                acting_subject_id=kept_lesson.teacher_id,
            )
            # No kept set, no target, no acting subject — the teacher did
            # nothing at all, which is the whole point.
            without_selection = await act_service.run_closure_sequence(
                gathering_id=bare_lesson.gathering_id,
            )
    finally:
        await conn.close()

    # Both ran. Neither raised. Neither reports an error state.
    assert with_selection.ran is True
    assert without_selection.ran is True
    assert with_selection.did_not_run_reason is None
    assert without_selection.did_not_run_reason is None

    # The Gathering side ends identically.
    assert with_selection.removed == without_selection.removed

    # The only difference is the copies.
    assert with_selection.promoted_count == 1
    assert without_selection.promoted_count == 0
    assert without_selection.promotion is None

    with psycopg.connect(isolated_database, autocommit=True) as check_conn:
        for lesson in (kept_lesson, bare_lesson):
            remaining = check_conn.execute(
                "select count(*) from app.gathering_conversation_messages "
                "where conversation_id = %s::uuid",
                (lesson.conversation_id,),
            ).fetchone()[0]
            cleared = check_conn.execute(
                "select contents_cleared_at from app.gathering_conversations "
                "where id = %s::uuid",
                (lesson.conversation_id,),
            ).fetchone()[0]
            assert remaining == 0
            assert cleared is not None

        promoted_from_bare = check_conn.execute(
            "select count(*) from app.classroom_conversation_message_promotions "
            "where source_gathering_id = %s::uuid",
            (bare_lesson.gathering_id,),
        ).fetchone()[0]
    assert promoted_from_bare == 0


async def test_the_act_does_not_run_on_a_lesson_that_has_not_closed(
    isolated_database, monkeypatch
):
    lesson = _seed_lesson(isolated_database, lifecycle_status="live", message_count=2)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            outcome = await act_service.run_closure_sequence(
                gathering_id=lesson.gathering_id,
            )
    finally:
        await conn.close()

    assert outcome.ran is False
    assert outcome.did_not_run_reason == act_service.DID_NOT_RUN_NOT_CLOSED
    assert outcome.removed is None

    with psycopg.connect(isolated_database, autocommit=True) as check_conn:
        remaining = check_conn.execute(
            "select count(*) from app.gathering_conversation_messages "
            "where conversation_id = %s::uuid",
            (lesson.conversation_id,),
        ).fetchone()[0]
    assert remaining == 2


async def test_the_promotion_target_defaults_to_the_originating_classroom(
    isolated_database, monkeypatch
):
    lesson = _seed_lesson(isolated_database, message_count=2)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            outcome = await act_service.run_closure_sequence(
                gathering_id=lesson.gathering_id,
                kept_message_ids=[lesson.message_ids[0]],
                # No target passed. It is resolved, not guessed.
                acting_subject_id=lesson.teacher_id,
            )
    finally:
        await conn.close()

    assert outcome.ran is True
    assert outcome.promoted_count == 1
    assert outcome.promotion.promoted[0].target_classroom_id == lesson.classroom_id

    with psycopg.connect(isolated_database, autocommit=True) as check_conn:
        owner = check_conn.execute(
            "select owner_subject_id::text from app.classrooms where id = %s::uuid",
            (lesson.classroom_id,),
        ).fetchone()[0]
    # RP2: the default target is a Classroom the acting teacher is
    # teacher-eligible for. Asserted, not assumed.
    assert owner == lesson.teacher_id


async def test_a_save_set_with_no_acting_subject_refuses_rather_than_removing(
    isolated_database, monkeypatch
):
    lesson = _seed_lesson(isolated_database, message_count=2)

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            with pytest.raises(ValueError):
                await act_service.run_closure_sequence(
                    gathering_id=lesson.gathering_id,
                    kept_message_ids=[lesson.message_ids[0]],
                )
    finally:
        await conn.close()

    with psycopg.connect(isolated_database, autocommit=True) as check_conn:
        remaining = check_conn.execute(
            "select count(*) from app.gathering_conversation_messages "
            "where conversation_id = %s::uuid",
            (lesson.conversation_id,),
        ).fetchone()[0]
        cleared = check_conn.execute(
            "select contents_cleared_at from app.gathering_conversations "
            "where id = %s::uuid",
            (lesson.conversation_id,),
        ).fetchone()[0]

    assert remaining == 2
    assert cleared is None


async def test_promotion_runs_before_removal_within_the_act(
    isolated_database, monkeypatch
):
    """Order inside the act, proven by making promotion fail.

    If removal ran first, a promotion failure would already have destroyed the
    content it was going to copy. Here promotion raises and the contents are
    still there.
    """
    lesson = _seed_lesson(isolated_database, message_count=2)

    async def _explode(**_kwargs):
        raise RuntimeError("promotion failed")

    conn = await _open(isolated_database)
    try:
        with _pinned_pools(monkeypatch, conn):
            monkeypatch.setattr(
                live_lesson_promotion_service_module, "promote_items", _explode
            )
            with pytest.raises(RuntimeError):
                await act_service.run_closure_sequence(
                    gathering_id=lesson.gathering_id,
                    kept_message_ids=[lesson.message_ids[0]],
                    target_classroom_id=lesson.classroom_id,
                    acting_subject_id=lesson.teacher_id,
                )
    finally:
        await conn.close()

    with psycopg.connect(isolated_database, autocommit=True) as check_conn:
        remaining = check_conn.execute(
            "select count(*) from app.gathering_conversation_messages "
            "where conversation_id = %s::uuid",
            (lesson.conversation_id,),
        ).fetchone()[0]
        cleared = check_conn.execute(
            "select contents_cleared_at from app.gathering_conversations "
            "where id = %s::uuid",
            (lesson.conversation_id,),
        ).fetchone()[0]

    assert remaining == 2
    assert cleared is None


# The module object the act calls through, so the monkeypatch above replaces the
# function the act actually resolves rather than a local alias.
live_lesson_promotion_service_module = promotion_service


def test_the_removal_never_touches_an_auth_subject_row():
    """Closure removal and account deletion are different matrices (`ADA` §4).

    `gathering_conversation_message_events.actor_subject_id` is `on delete
    restrict`, which restricts deleting a *subject*. The removal deletes events,
    never subjects, and this asserts it over the module source so a later change
    that reaches for `app.auth_subjects` fails here.
    """
    source = Path(removal_repo.__file__).read_text(encoding="utf-8")
    assert "auth_subjects" not in source.split('"""')[2]
    assert "app.classroom_conversation" not in source.split('"""')[2]


def test_the_promotion_provenance_carries_no_foreign_key_to_the_gathering_side():
    """`LLCA` §4: "there is no ongoing dependency". Asserted on the slot itself."""
    slot = SLOT_0136_PATH.read_text(encoding="utf-8")
    # The create-table statement alone. Slicing to the terminating `);` keeps the
    # prose that explains the design out of the count — the earlier version of
    # this assertion counted the comments and was wrong for it.
    start = slot.index("create table")
    statement = slot[start : slot.index("\n);", start)]

    # One foreign key only: to the promoted CONV-A message.
    assert statement.count("foreign key") == 1
    assert "references app.classroom_conversation_messages" in statement
    assert "references app.gathering" not in statement
    # And nowhere in the file — not in an index, not in a later statement.
    assert "references app.gatherings" not in slot


def test_the_slot_carries_one_relation_and_one_column_and_no_fifth_relation():
    slot = SLOT_0136_PATH.read_text(encoding="utf-8")

    # Exactly one new relation.
    assert slot.count("create table") == 1
    assert "app.classroom_conversation_message_promotions" in slot
    # And no resurrection of the keep-mark relation.
    assert "gathering_conversation_keeps" not in slot

    # One column, on the identity row that already survives the removal.
    assert "add column if not exists offer_opened_at" in slot
    # The only altered table is that one: CONV-A and slot 0135 are untouched.
    altered = [
        line.strip()
        for line in slot.splitlines()
        if line.strip().startswith("alter table")
    ]
    assert altered == ["alter table app.gathering_conversations"]


def test_promotion_provenance_repository_is_reachable():
    """Guards the import surface the act depends on."""
    assert hasattr(promotion_repo, "append_promotion_provenance")
    assert hasattr(promotion_repo, "get_promotion_provenance_for_message")
    assert hasattr(classroom_conversation_repo, "append_message")
    assert hasattr(classroom_conversation_repo, "append_active_pin")
