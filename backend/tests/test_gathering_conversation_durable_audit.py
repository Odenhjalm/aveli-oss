
from __future__ import annotations

import ast
from contextlib import contextmanager
import hashlib
import re
from pathlib import Path

import psycopg
import pytest

from app.repositories import gathering_conversations as conversation_repo
from app.schemas import gathering_conversations as schemas
from app.services import gathering_conversation_moderation_service as moderation
from app.services import gathering_conversation_service as conversation_service

from tests.test_gathering_conversation_identity_l4s1 import (  # noqa: E402
    _code_without_prose,
    _isolated_gathering_conversation_database,
    _open,
    _pinned_pools,
    _seed_shared_gathering,
    _seed_subject,
)


pytestmark = pytest.mark.anyio("asyncio")

ROOT_DIR = Path(__file__).resolve().parents[2]
GATHERING_REPO_PATH = (
    ROOT_DIR / "backend" / "app" / "repositories" / "gathering_conversations.py"
)
CLASSROOM_REPO_PATH = (
    ROOT_DIR / "backend" / "app" / "repositories" / "classroom_conversations.py"
)
GATHERING_SERVICE_PATH = (
    ROOT_DIR / "backend" / "app" / "services" / "gathering_conversation_service.py"
)
MODERATION_SERVICE_PATH = (
    ROOT_DIR
    / "backend"
    / "app"
    / "services"
    / "gathering_conversation_moderation_service.py"
)

OPEN_BROADCAST_WINDOW = conversation_service.BroadcastAuthoringWindow(
    is_open=True,
    authority_source="classroom_live_broadcast_authority",
)
CLOSED_BROADCAST_WINDOW = conversation_service.BroadcastAuthoringWindow(
    is_open=False,
    authority_source="classroom_live_broadcast_authority",
)

NO_REASON = schemas.GatheringConversationModerationRequest()

# The authority each act records, as the acting authority itself names it. Both
# are the shipped names of authorities that already existed before this ledger
# did: acceptance records §5.1's consumed eligibility, mirroring CONV-A's
# `evaluation.access.authority_source`, and a transition records §6.2's
# moderation authority.
LEARNER_ACCEPTANCE_AUTHORITY = (
    conversation_service.ELIGIBILITY_AUTHORITY_AUDIENCE_RESOLUTION
)
MODERATION_AUTHORITY = moderation.AUTHORITY_TEACHER_MODERATION


@pytest.fixture(scope="module")
def isolated_database():
    with _isolated_gathering_conversation_database() as database_conninfo:
        yield database_conninfo


@contextmanager
def _pinned(monkeypatch, conn):
    with _pinned_pools(monkeypatch, conn) as pinned_pool:
        monkeypatch.setattr(moderation, "pool", pinned_pool)
        yield pinned_pool


def _seed_extra_subject(database_conninfo: str, role: str) -> str:
    with psycopg.connect(database_conninfo, autocommit=True) as conn:
        return _seed_subject(conn, role)


async def _accept(conn, *, gathering_id: str, subject_id: str, body: str):
    return await conversation_service.accept_message(
        gathering_id=gathering_id,
        subject_id=subject_id,
        payload=schemas.GatheringConversationAcceptMessageRequest(message_body=body),
        broadcast_window=OPEN_BROADCAST_WINDOW,
        conn=conn,
    )


async def _events_for(conn, message_id: str) -> list[dict]:
    rows = await (
        await conn.execute(
            """
            select
                event_sequence,
                event_type,
                previous_lifecycle_status,
                next_lifecycle_status,
                actor_subject_id::text as actor_subject_id,
                conversation_id::text as conversation_id,
                authority_source,
                reason_code,
                content_hash
              from app.gathering_conversation_message_events
             where message_id = %s::uuid
             order by event_sequence
            """,
            (message_id,),
        )
    ).fetchall()
    return [dict(row) for row in rows]


async def _event_count(conn) -> int:
    row = await (
        await conn.execute(
            "select count(*) as total from app.gathering_conversation_message_events"
        )
    ).fetchone()
    return int(row["total"])


async def _message_row(conn, message_id: str) -> dict | None:
    row = await (
        await conn.execute(
            "select visibility_state, message_body "
            "  from app.gathering_conversation_messages where id = %s::uuid",
            (message_id,),
        )
    ).fetchone()
    return dict(row) if row else None


def _sha256(body: str) -> str:
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


# --- Acceptance: the genesis row ---------------------------------------------


async def test_acceptance_writes_exactly_one_genesis_row(
    isolated_database, monkeypatch
) -> None:
    fixture = _seed_shared_gathering(isolated_database)
    learner_id = fixture.learner_ids[0]
    body = "En reflektion mitt i lektionen."
    conn = await _open(isolated_database)
    try:
        with _pinned(monkeypatch, conn):
            accepted = await _accept(
                conn,
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                body=body,
            )
            message_id = str(accepted.message.message_id)
            await conn.commit()

        events = await _events_for(conn, message_id)
        assert len(events) == 1
        genesis = events[0]
        assert genesis["event_sequence"] == conversation_repo.GENESIS_EVENT_SEQUENCE == 1
        assert genesis["event_type"] == "message_accepted"
        assert genesis["previous_lifecycle_status"] is None
        assert genesis["next_lifecycle_status"] == "accepted"
        # The actor is the author of the message, not a moderator: acceptance is
        # the author's act, exactly as CONV-A records it.
        assert genesis["actor_subject_id"] == learner_id
        assert genesis["authority_source"] == LEARNER_ACCEPTANCE_AUTHORITY
        assert genesis["reason_code"] is None
        # A content-minimized fingerprint, and never the body.
        assert genesis["content_hash"] == _sha256(body)
        assert body not in str(genesis)
        # The row is keyed to the conversation the message belongs to.
        message_conversation = await (
            await conn.execute(
                "select conversation_id::text as conversation_id "
                "  from app.gathering_conversation_messages where id = %s::uuid",
                (message_id,),
            )
        ).fetchone()
        assert genesis["conversation_id"] == message_conversation["conversation_id"]
    finally:
        await conn.close()


async def test_a_refused_acceptance_writes_no_row(isolated_database, monkeypatch) -> None:
    """§5.3 fail-closed — a refusal is not an act, so it is not evidence.

    The ephemeral amendment §2.2's authoring window is refused here; no message
    exists, and no ledger row does either.
    """
    fixture = _seed_shared_gathering(isolated_database)
    learner_id = fixture.learner_ids[0]
    conn = await _open(isolated_database)
    try:
        with _pinned(monkeypatch, conn):
            before = await _event_count(conn)
            with pytest.raises(conversation_service.GatheringConversationForbiddenError):
                await conversation_service.accept_message(
                    gathering_id=fixture.gathering_id,
                    subject_id=learner_id,
                    payload=schemas.GatheringConversationAcceptMessageRequest(
                        message_body="Utanför fönstret."
                    ),
                    broadcast_window=CLOSED_BROADCAST_WINDOW,
                    conn=conn,
                )
            # And an ineligible subject, refused before anything is written.
            outsider_id = _seed_extra_subject(isolated_database, "learner")
            with pytest.raises(conversation_service.GatheringConversationForbiddenError):
                await conversation_service.accept_message(
                    gathering_id=fixture.gathering_id,
                    subject_id=outsider_id,
                    payload=schemas.GatheringConversationAcceptMessageRequest(
                        message_body="Inte behörig."
                    ),
                    broadcast_window=OPEN_BROADCAST_WINDOW,
                    conn=conn,
                )
            assert await _event_count(conn) == before
            await conn.commit()
    finally:
        await conn.close()


# --- Moderation: one row per transition --------------------------------------


async def test_each_transition_writes_its_own_row_in_sequence(
    isolated_database, monkeypatch
) -> None:
    """§6.1 — every transition is backend-owned and auditable, in order.

    `accepted -> hidden -> restored -> hidden -> redacted` is walked, and each
    step leaves exactly one row carrying the state it left, the state it
    reached, the acting teacher and the authority that answered. The sequence
    is monotone from the genesis: `1, 2, 3, 4, 5`.
    """
    fixture = _seed_shared_gathering(isolated_database)
    learner_id = fixture.learner_ids[0]
    body = "En reflektion att moderera."
    conn = await _open(isolated_database)
    try:
        with _pinned(monkeypatch, conn):
            accepted = await _accept(
                conn,
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                body=body,
            )
            message_id = str(accepted.message.message_id)

            for action in (
                moderation.hide_message,
                moderation.restore_message,
                moderation.hide_message,
                moderation.redact_message,
            ):
                await action(
                    fixture.gathering_id,
                    message_id,
                    NO_REASON,
                    teacher_id=fixture.teacher_id,
                    conn=conn,
                )
            await conn.commit()

        events = await _events_for(conn, message_id)
        assert [event["event_sequence"] for event in events] == [1, 2, 3, 4, 5]
        assert [event["event_type"] for event in events] == [
            "message_accepted",
            "message_hidden",
            "message_restored",
            "message_hidden",
            "message_redacted",
        ]
        assert [
            (event["previous_lifecycle_status"], event["next_lifecycle_status"])
            for event in events
        ] == [
            (None, "accepted"),
            ("accepted", "hidden"),
            ("hidden", "restored"),
            ("restored", "hidden"),
            ("hidden", "redacted"),
        ]
        # The author owns the genesis; §6.2's owning teacher owns every
        # transition after it.
        assert events[0]["actor_subject_id"] == learner_id
        assert {event["actor_subject_id"] for event in events[1:]} == {
            fixture.teacher_id
        }
        assert {event["authority_source"] for event in events[1:]} == {
            MODERATION_AUTHORITY
        }
        # The fingerprint is of the body as it stood *before* each transition —
        # the state the evidence is evidence about — and never the body itself.
        assert {event["content_hash"] for event in events} == {_sha256(body)}
        assert body not in str(events)
    finally:
        await conn.close()


async def test_a_delete_records_its_transition_and_a_stated_ground(
    isolated_database, monkeypatch
) -> None:
    """The fourth transition, and the ground the actor stated, preserved."""
    fixture = _seed_shared_gathering(isolated_database)
    learner_id = fixture.learner_ids[0]
    conn = await _open(isolated_database)
    try:
        with _pinned(monkeypatch, conn):
            accepted = await _accept(
                conn,
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                body="Ett inlägg att ta bort.",
            )
            message_id = str(accepted.message.message_id)
            await moderation.delete_message(
                fixture.gathering_id,
                message_id,
                schemas.GatheringConversationModerationRequest(
                    reason_code="teacher_moderation_delete"
                ),
                teacher_id=fixture.teacher_id,
                conn=conn,
            )
            await conn.commit()

        events = await _events_for(conn, message_id)
        assert [event["event_type"] for event in events] == [
            "message_accepted",
            "message_deleted",
        ]
        assert events[1]["next_lifecycle_status"] == "deleted"
        assert events[1]["reason_code"] == "teacher_moderation_delete"
        # The message kept its position and lost its content; the evidence
        # records the transition and stores no body either way.
        assert (await _message_row(conn, message_id))["message_body"] is None
    finally:
        await conn.close()


# --- The substrate's own guarantees, under this slice's writes ----------------


async def test_the_sequence_is_unique_per_message_and_the_actor_is_preserved(
    isolated_database, monkeypatch
) -> None:
    """Slot `0135`'s `unique (message_id, event_sequence)` and its `restrict`.

    Both are the substrate's, and both are asserted here **under this slice's
    own writes**: the sequence this code assigns cannot collide, and a subject
    who acted cannot be removed while the evidence of it stands.
    """
    fixture = _seed_shared_gathering(isolated_database)
    learner_id = fixture.learner_ids[0]
    conn = await _open(isolated_database)
    try:
        with _pinned(monkeypatch, conn):
            accepted = await _accept(
                conn,
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                body="En reflektion.",
            )
            message_id = str(accepted.message.message_id)
            await moderation.hide_message(
                fixture.gathering_id,
                message_id,
                NO_REASON,
                teacher_id=fixture.teacher_id,
                conn=conn,
            )
            await conn.commit()

        events = await _events_for(conn, message_id)
        sequences = [event["event_sequence"] for event in events]
        assert sequences == [1, 2]
        assert len(set(sequences)) == len(sequences)

        # A second row claiming a sequence this ledger already assigned is
        # refused by the substrate, not by convention.
        await conn.execute("savepoint duplicate_probe")
        with pytest.raises(psycopg.errors.UniqueViolation):
            await conn.execute(
                """
                insert into app.gathering_conversation_message_events (
                    conversation_id, message_id, event_sequence, event_type,
                    previous_lifecycle_status, next_lifecycle_status,
                    actor_subject_id, authority_source
                ) values (
                    %s::uuid, %s::uuid, 2, 'message_restored',
                    'hidden', 'restored', %s::uuid, 'probe'
                )
                """,
                (events[0]["conversation_id"], message_id, fixture.teacher_id),
            )
        await conn.execute("rollback to savepoint duplicate_probe")

        # The actor is preserved for audit: the teacher who hid the message
        # cannot be removed while the row naming them stands.
        await conn.execute("savepoint actor_probe")
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            await conn.execute(
                "delete from app.auth_subjects where user_id = %s::uuid",
                (fixture.teacher_id,),
            )
        await conn.execute("rollback to savepoint actor_probe")
        await conn.commit()
    finally:
        await conn.close()


# --- Transactional integrity, in both directions ------------------------------


async def test_a_rolled_acceptance_leaves_no_orphan_event(
    isolated_database, monkeypatch
) -> None:
    """A failed audit append rolls the acceptance: no half-written truth.

    The append is forced to fail. The message it would have been evidence of
    must not exist either — the two are one transaction, so an accepted message
    with no genesis is unreachable.
    """
    fixture = _seed_shared_gathering(isolated_database)
    learner_id = fixture.learner_ids[0]
    conn = await _open(isolated_database)
    try:
        with _pinned(monkeypatch, conn):
            await conn.commit()
            events_before = await _event_count(conn)
            messages_before = await (
                await conn.execute(
                    "select count(*) as total from app.gathering_conversation_messages"
                )
            ).fetchone()

            real_append = conversation_repo.append_gathering_message_event

            async def _fail(**_kwargs):
                raise RuntimeError("forced audit append failure")

            monkeypatch.setattr(
                conversation_repo, "append_gathering_message_event", _fail
            )
            with pytest.raises(RuntimeError, match="forced audit append failure"):
                await conversation_service.accept_message(
                    gathering_id=fixture.gathering_id,
                    subject_id=learner_id,
                    payload=schemas.GatheringConversationAcceptMessageRequest(
                        message_body="Ska rullas tillbaka."
                    ),
                    broadcast_window=OPEN_BROADCAST_WINDOW,
                    # `conn=None` so the acceptance owns its own transaction and
                    # its own rollback, which is the production path.
                    conn=None,
                )

            assert await _event_count(conn) == events_before
            messages_after = await (
                await conn.execute(
                    "select count(*) as total from app.gathering_conversation_messages"
                )
            ).fetchone()
            assert messages_after["total"] == messages_before["total"]

            # The control arm, so the assertion above is not vacuous: the same
            # call with the append restored does create both rows.
            monkeypatch.setattr(
                conversation_repo, "append_gathering_message_event", real_append
            )
            await conversation_service.accept_message(
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                payload=schemas.GatheringConversationAcceptMessageRequest(
                    message_body="Ska stanna kvar."
                ),
                broadcast_window=OPEN_BROADCAST_WINDOW,
                conn=None,
            )
            assert await _event_count(conn) == events_before + 1
            messages_committed = await (
                await conn.execute(
                    "select count(*) as total from app.gathering_conversation_messages"
                )
            ).fetchone()
            assert messages_committed["total"] == messages_before["total"] + 1
    finally:
        await conn.close()


async def test_a_rolled_transition_leaves_no_event_and_a_failed_event_rolls_the_act(
    isolated_database, monkeypatch
) -> None:
    """Both directions of the one transaction, over the real substrate.

    First the lifecycle mutation is forced to fail — the transition never
    happens, and no row claims it did. Then the audit append is forced to fail —
    the transition rolls back with it, so the message is still in the state the
    ledger's last row says it is in.
    """
    fixture = _seed_shared_gathering(isolated_database)
    learner_id = fixture.learner_ids[0]
    conn = await _open(isolated_database)
    try:
        with _pinned(monkeypatch, conn):
            accepted = await _accept(
                conn,
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                body="En reflektion.",
            )
            message_id = str(accepted.message.message_id)
            await conn.commit()
            assert len(await _events_for(conn, message_id)) == 1

            # 1. The act fails. No event row is written at all.
            real_update = conversation_repo.update_message_visibility

            async def _fail_update(**_kwargs):
                raise RuntimeError("forced lifecycle failure")

            monkeypatch.setattr(
                conversation_repo, "update_message_visibility", _fail_update
            )
            with pytest.raises(RuntimeError, match="forced lifecycle failure"):
                await moderation.hide_message(
                    fixture.gathering_id,
                    message_id,
                    NO_REASON,
                    teacher_id=fixture.teacher_id,
                    conn=None,
                )
            assert [
                event["event_sequence"] for event in await _events_for(conn, message_id)
            ] == [1]
            assert (await _message_row(conn, message_id))[
                "visibility_state"
            ] == "accepted"
            # Restored explicitly rather than through `monkeypatch.undo()`,
            # which would also unpin the pools this test runs against.
            monkeypatch.setattr(
                conversation_repo, "update_message_visibility", real_update
            )

            # 2. The evidence fails. The act rolls back with it.
            real_append = conversation_repo.append_gathering_message_event

            async def _fail_event(**_kwargs):
                raise RuntimeError("forced audit append failure")

            monkeypatch.setattr(
                conversation_repo, "append_gathering_message_event", _fail_event
            )
            with pytest.raises(RuntimeError, match="forced audit append failure"):
                await moderation.hide_message(
                    fixture.gathering_id,
                    message_id,
                    NO_REASON,
                    teacher_id=fixture.teacher_id,
                    conn=None,
                )
            assert [
                event["event_sequence"] for event in await _events_for(conn, message_id)
            ] == [1]
            assert (await _message_row(conn, message_id))[
                "visibility_state"
            ] == "accepted"

            # The control arm: with both restored, the same call commits the
            # transition **and** its evidence, so neither assertion above is a
            # statement about a call that could never have succeeded.
            monkeypatch.setattr(
                conversation_repo, "append_gathering_message_event", real_append
            )
            await moderation.hide_message(
                fixture.gathering_id,
                message_id,
                NO_REASON,
                teacher_id=fixture.teacher_id,
                conn=None,
            )
            assert [
                event["event_sequence"] for event in await _events_for(conn, message_id)
            ] == [1, 2]
            assert (await _message_row(conn, message_id))["visibility_state"] == "hidden"
    finally:
        await conn.close()


async def test_the_audit_append_refuses_a_connection_that_would_commit_on_its_own(
    isolated_database,
) -> None:
    """The repository's own guard: no ledger row outside an acting transaction."""
    conn = await psycopg.AsyncConnection.connect(isolated_database, autocommit=True)
    try:
        with pytest.raises(RuntimeError, match="transactional connection"):
            await conversation_repo.append_gathering_message_event(
                message={
                    "conversation_id": "00000000-0000-4000-8000-000000000000",
                    "message_id": "00000000-0000-4000-8000-000000000001",
                },
                event_type=conversation_repo.EVENT_MESSAGE_HIDDEN,
                previous_lifecycle_status="accepted",
                next_lifecycle_status="hidden",
                actor_subject_id="00000000-0000-4000-8000-000000000002",
                authority_source="probe",
                conn=conn,
            )
    finally:
        await conn.close()

    with pytest.raises(RuntimeError, match="acting transaction"):
        await conversation_repo.append_gathering_message_event(
            message={
                "conversation_id": "00000000-0000-4000-8000-000000000000",
                "message_id": "00000000-0000-4000-8000-000000000001",
            },
            event_type=conversation_repo.EVENT_MESSAGE_HIDDEN,
            previous_lifecycle_status="accepted",
            next_lifecycle_status="hidden",
            actor_subject_id="00000000-0000-4000-8000-000000000002",
            authority_source="probe",
            conn=None,
        )


# --- §6.2: the guard is before the write --------------------------------------


async def test_a_non_owning_teacher_is_refused_before_any_row_exists(
    isolated_database, monkeypatch
) -> None:
    """§6.2 — a teacher who did not create the Gathering writes no evidence.

    The refusal happens before the conversation is even resolved, so the denied
    actor leaves no trace in the ledger: not a refused-transition row, not a
    partial one, nothing.
    """
    fixture = _seed_shared_gathering(isolated_database)
    learner_id = fixture.learner_ids[0]
    other_teacher_id = _seed_extra_subject(isolated_database, "teacher")
    conn = await _open(isolated_database)
    try:
        with _pinned(monkeypatch, conn):
            accepted = await _accept(
                conn,
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                body="En reflektion.",
            )
            message_id = str(accepted.message.message_id)
            await conn.commit()
            before = await _events_for(conn, message_id)

            for action in (
                moderation.hide_message,
                moderation.restore_message,
                moderation.redact_message,
                moderation.delete_message,
            ):
                with pytest.raises(moderation.GatheringModerationForbiddenError):
                    await action(
                        fixture.gathering_id,
                        message_id,
                        NO_REASON,
                        teacher_id=other_teacher_id,
                        conn=conn,
                    )

            assert await _events_for(conn, message_id) == before
            assert (await _message_row(conn, message_id))[
                "visibility_state"
            ] == "accepted"
            await conn.commit()
    finally:
        await conn.close()


async def test_a_transition_outside_the_closed_set_writes_no_row(
    isolated_database, monkeypatch
) -> None:
    """§6.1's closed set is applied before the write, not recorded and refused."""
    fixture = _seed_shared_gathering(isolated_database)
    learner_id = fixture.learner_ids[0]
    conn = await _open(isolated_database)
    try:
        with _pinned(monkeypatch, conn):
            accepted = await _accept(
                conn,
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                body="En reflektion.",
            )
            message_id = str(accepted.message.message_id)
            # `accepted -> restored` is not in the set.
            with pytest.raises(moderation.GatheringModerationConflictError):
                await moderation.restore_message(
                    fixture.gathering_id,
                    message_id,
                    NO_REASON,
                    teacher_id=fixture.teacher_id,
                    conn=conn,
                )
            assert [
                event["event_sequence"] for event in await _events_for(conn, message_id)
            ] == [1]

            # And a redacted message is terminal: no transition out of it, and
            # so no row out of it.
            await moderation.redact_message(
                fixture.gathering_id,
                message_id,
                NO_REASON,
                teacher_id=fixture.teacher_id,
                conn=conn,
            )
            for action in (
                moderation.hide_message,
                moderation.restore_message,
                moderation.delete_message,
            ):
                with pytest.raises(moderation.GatheringModerationConflictError):
                    await action(
                        fixture.gathering_id,
                        message_id,
                        NO_REASON,
                        teacher_id=fixture.teacher_id,
                        conn=conn,
                    )
            assert [
                event["event_type"] for event in await _events_for(conn, message_id)
            ] == ["message_accepted", "message_redacted"]
            await conn.commit()
    finally:
        await conn.close()


# --- Scope: what this ledger does not carry -----------------------------------


async def test_a_read_position_writes_no_event(isolated_database, monkeypatch) -> None:
    """§7.1's read position has no ledger here, so advancing it records nothing."""
    fixture = _seed_shared_gathering(isolated_database)
    learner_id = fixture.learner_ids[0]
    conn = await _open(isolated_database)
    try:
        with _pinned(monkeypatch, conn):
            accepted = await _accept(
                conn,
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                body="En reflektion.",
            )
            message_id = str(accepted.message.message_id)
            before = await _event_count(conn)
            await conversation_service.mark_read(
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                payload=schemas.GatheringConversationReadStateRequest(
                    through_message_id=accepted.message.message_id
                ),
                conn=conn,
            )
            assert await _event_count(conn) == before
            assert len(await _events_for(conn, message_id)) == 1
            await conn.commit()
    finally:
        await conn.close()


def test_no_event_type_beyond_the_substrates_five_is_written() -> None:
    """Slot `0135`'s set, neither extended nor renamed.

    `message_pinned`, `message_unpinned` and `read_state_updated` are CONV-A
    event types with no substrate here (§7.2 has no pinned column, §7.1's read
    position has no ledger), and `message_rejected` records an acceptance-time
    refusal that creates no message. None is written, and none is named as a
    value anywhere in the writing modules.
    """
    assert set(conversation_repo.MESSAGE_EVENT_TYPES) == {
        "message_accepted",
        "message_hidden",
        "message_restored",
        "message_redacted",
        "message_deleted",
    }

    sources = "\n".join(
        path.read_text(encoding="utf-8")
        for path in (GATHERING_REPO_PATH, GATHERING_SERVICE_PATH)
    )
    for forbidden in (
        '"message_pinned"',
        '"message_unpinned"',
        '"read_state_updated"',
        '"message_rejected"',
    ):
        assert forbidden not in sources, forbidden

    # Every value the moderation service can write is one of the five, and the
    # mapping is total over §6.1's own resulting states — no transition can
    # resolve to a state with no event type.
    assert set(moderation._EVENT_TYPE_BY_RESULTING_STATE.values()) <= set(
        conversation_repo.MESSAGE_EVENT_TYPES
    )
    assert set(moderation._EVENT_TYPE_BY_RESULTING_STATE) == set(
        moderation._AUTHORIZED_TRANSITIONS.values()
    )


def test_no_non_lifecycle_visibility_state_can_reach_the_ledger() -> None:
    """`submitted` and `rejected` are slot `0134`'s and not slot `0135`'s.

    The translation from `visibility_state` to `lifecycle_status` is explicit
    and total only over the five states the ledger's own check admits. The two
    acceptance-time states have no entry, so neither can be passed through as a
    lifecycle status — the substrate would refuse them, and this refuses them
    first.
    """
    assert set(moderation._LIFECYCLE_STATUS_BY_VISIBILITY_STATE) == {
        conversation_repo.VISIBILITY_ACCEPTED,
        conversation_repo.VISIBILITY_HIDDEN,
        conversation_repo.VISIBILITY_REDACTED,
        conversation_repo.VISIBILITY_DELETED,
        conversation_repo.VISIBILITY_RESTORED,
    }
    for state in (
        conversation_repo.VISIBILITY_SUBMITTED,
        conversation_repo.VISIBILITY_REJECTED,
    ):
        assert state not in moderation._LIFECYCLE_STATUS_BY_VISIBILITY_STATE
        with pytest.raises(RuntimeError):
            moderation._lifecycle_status(state)

    # Every state a transition can begin or end in does translate, so the guard
    # above is a boundary and not a hole.
    for (previous, _action), resulting in moderation._AUTHORIZED_TRANSITIONS.items():
        assert moderation._lifecycle_status(previous)
        assert moderation._lifecycle_status(resulting)


# --- Mirrored on CONV-A, without variation ------------------------------------


def _function_source(path: Path, name: str) -> str:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if (
            isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name == name
        ):
            return ast.get_source_segment(path.read_text(encoding="utf-8"), node) or ""
    raise AssertionError(f"{name} not found in {path.name}")


def _inserted_columns(source: str, table: str) -> list[str]:
    match = re.search(
        rf"insert into {re.escape(table)} \((?P<columns>[^)]*)\)", source
    )
    assert match, table
    return [
        column.strip()
        for column in match.group("columns").split(",")
        if column.strip()
    ]


def test_the_ledger_append_mirrors_conv_as_column_for_column() -> None:
    """§6.1 — CONV-A's moderation model reused **without variation**.

    The Gathering-keyed append writes CONV-A's columns, minus exactly the two
    slot `0135` does not carry: `thread_id` (§3.4 — one root flow, so there is
    nothing for a thread reference to point at) and `notification_intent_status`
    (no notification substrate here). Nothing is added, renamed, or reordered.
    """
    classroom = _inserted_columns(
        _function_source(CLASSROOM_REPO_PATH, "append_message_event"),
        "app.classroom_conversation_message_events",
    )
    gathering = _inserted_columns(
        _function_source(GATHERING_REPO_PATH, "append_gathering_message_event"),
        "app.gathering_conversation_message_events",
    )

    assert set(classroom) - set(gathering) == {
        "thread_id",
        "notification_intent_status",
    }
    assert set(gathering) - set(classroom) == set()
    # Same columns, same relative order.
    assert gathering == [
        column
        for column in classroom
        if column not in {"thread_id", "notification_intent_status"}
    ]


def test_the_sequence_rule_is_conv_as_own() -> None:
    """`max + 1` per message, computed in the inserting statement, as CONV-A does."""
    classroom = _function_source(CLASSROOM_REPO_PATH, "append_message_event")
    gathering = _function_source(
        GATHERING_REPO_PATH, "append_gathering_message_event"
    )

    def _rule(source: str, table: str) -> str:
        match = re.search(
            r"select coalesce\(max\(existing\.event_sequence\), 0\) \+ 1\s+"
            rf"from {re.escape(table)} as existing\s+"
            r"where existing\.message_id = %s::uuid",
            source,
        )
        assert match, table
        return re.sub(r"\s+", " ", match.group(0))

    assert _rule(
        classroom, "app.classroom_conversation_message_events"
    ).replace("classroom_conversation", "CONVERSATION") == _rule(
        gathering, "app.gathering_conversation_message_events"
    ).replace(
        "gathering_conversation", "CONVERSATION"
    )


def test_the_writes_are_in_the_acting_transaction() -> None:
    """Both call sites hand the append the connection the act is running on.

    Asserted structurally: neither writer opens a connection for the audit row,
    and both pass the `write_conn` their act is already using.
    """
    def _append_call(source: str) -> str:
        start = source.index("append_gathering_message_event(")
        end = source.index("\n        )", start)
        return source[start:end]

    accept = _function_source(GATHERING_SERVICE_PATH, "accept_message")
    assert "conn=write_conn" in _append_call(accept)
    assert "pool.connection()" not in accept
    # The append is inside the same `_write_connection` block as the insert.
    assert accept.index("_write_connection") < accept.index("append_message(")
    assert accept.index("append_message(") < accept.index(
        "append_gathering_message_event("
    )

    transition = _function_source(
        MODERATION_SERVICE_PATH, "_apply_moderation_transition"
    )
    assert "conn=write_conn" in _append_call(transition)
    assert "pool.connection()" not in transition
    # §6.2's guard, then the closed set, then the mutation, then the evidence.
    assert transition.index("_require_moderating_teacher(") < transition.index(
        "require_transition("
    )
    assert transition.index("require_transition(") < transition.index(
        "update_message_visibility("
    )
    assert transition.index("update_message_visibility(") < transition.index(
        "append_gathering_message_event("
    )


def test_this_slice_defines_no_substrate_and_touches_no_conv_a_table() -> None:
    for path in (GATHERING_REPO_PATH, GATHERING_SERVICE_PATH, MODERATION_SERVICE_PATH):
        source = _code_without_prose(path).lower()
        for forbidden in (
            "create table",
            "alter table",
            "create index",
            "add column",
            "drop table",
        ):
            assert forbidden not in source, (path.name, forbidden)
        for forbidden in (
            "app.classroom_conversation_message_events",
            "app.classroom_conversation_messages",
            "app.classroom_conversations",
        ):
            assert forbidden not in source, (path.name, forbidden)

    # And no slot file is named by any of them: slot `0135` was admitted as its
    # own Baseline act and is neither authored nor edited here.
    slots_dir = ROOT_DIR / "backend" / "supabase" / "baseline_v2_slots"
    for path in (GATHERING_REPO_PATH, GATHERING_SERVICE_PATH, MODERATION_SERVICE_PATH):
        raw = path.read_text(encoding="utf-8").lower()
        for slot_file in sorted(slots_dir.glob("V2_*.sql")):
            if slot_file.stem == "V2_0134_gathering_conversation_substrate":
                continue
            assert slot_file.stem.lower() not in raw, (path.name, slot_file.name)
