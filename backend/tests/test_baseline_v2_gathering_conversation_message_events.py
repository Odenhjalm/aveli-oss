
from __future__ import annotations

import psycopg
import pytest

from tests.test_baseline_v2_gathering_conversation_substrate import (  # noqa: E402
    _apply_baseline_v2_slots,
    _baseline_v2_connection,
    _insert_message,
    _scalar,
    _seed_conversation,
    _seed_gathering,
    _seed_subject,
)


CONTRACT_EVENT_TYPES = {
    "message_accepted",
    "message_hidden",
    "message_restored",
    "message_redacted",
    "message_deleted",
}

EXCLUDED_CONV_A_EVENT_TYPES = {
    "message_rejected",
    "message_pinned",
    "message_unpinned",
    "read_state_updated",
}


def _check_clause(conn: psycopg.Connection, constraint_name: str) -> str:
    return str(
        _scalar(
            conn,
            """
            select pg_get_constraintdef(constraint_row.oid)
              from pg_constraint as constraint_row
             where constraint_row.conname = %s
            """,
            (constraint_name,),
        )
    )


def _insert_event(
    conn: psycopg.Connection,
    *,
    conversation_id: str,
    message_id: str,
    actor_subject_id: str,
    event_sequence: int = 1,
    event_type: str = "message_hidden",
    previous_lifecycle_status: str | None = "accepted",
    next_lifecycle_status: str = "hidden",
    authority_source: str = "gathering_teacher_moderation",
    reason_code: str | None = "teacher_moderation_hide",
) -> str:
    return str(
        _scalar(
            conn,
            """
            insert into app.gathering_conversation_message_events (
              conversation_id, message_id, event_sequence, event_type,
              previous_lifecycle_status, next_lifecycle_status,
              actor_subject_id, authority_source, reason_code
            )
            values (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            returning id
            """,
            (
                conversation_id,
                message_id,
                event_sequence,
                event_type,
                previous_lifecycle_status,
                next_lifecycle_status,
                actor_subject_id,
                authority_source,
                reason_code,
            ),
        )
    )


def _seed_moderated_message(conn: psycopg.Connection) -> dict[str, str]:
    """One conversation, one learner's message, and a separate actor subject.

    The actor is deliberately neither the author nor the Gathering's teacher, so
    the `on delete restrict` assertion below observes the ledger's own foreign
    key rather than another table's.
    """
    teacher_id = _seed_subject(conn, "teacher")
    learner_id = _seed_subject(conn)
    actor_id = _seed_subject(conn, "teacher")
    gathering_id = _seed_gathering(conn, teacher_id)
    conversation_id = _seed_conversation(conn, gathering_id)
    message_id = _insert_message(conn, conversation_id, learner_id, 1)
    return {
        "teacher_id": teacher_id,
        "learner_id": learner_id,
        "actor_id": actor_id,
        "gathering_id": gathering_id,
        "conversation_id": conversation_id,
        "message_id": message_id,
    }


def test_the_ledger_mirrors_conv_as_ledger_column_for_column() -> None:
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        def _columns(table: str) -> set[str]:
            return set(
                _scalar(
                    conn,
                    """
                    select array_agg(column_name::text order by column_name)
                      from information_schema.columns
                     where table_schema = 'app' and table_name = %s
                    """,
                    (table,),
                )
            )

        conv_a = _columns("classroom_conversation_message_events")
        gathering = _columns("gathering_conversation_message_events")

        assert conv_a - gathering == {"thread_id", "notification_intent_status"}
        assert gathering - conv_a == set()
        assert gathering == {
            "id",
            "conversation_id",
            "message_id",
            "event_sequence",
            "event_type",
            "previous_lifecycle_status",
            "next_lifecycle_status",
            "actor_subject_id",
            "authority_source",
            "reason_code",
            "content_hash",
            "occurred_at",
        }


def test_the_ledger_is_single_threaded() -> None:
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        assert (
            _scalar(
                conn,
                """
                select count(*) from information_schema.columns
                 where table_schema = 'app'
                   and table_name = 'gathering_conversation_message_events'
                   and column_name = 'thread_id'
                """,
            )
            == 0
        )
        assert (
            _scalar(
                conn,
                """
                select count(*) from information_schema.tables
                 where table_schema = 'app'
                   and table_name like 'gathering_conversation%%thread%%'
                """,
            )
            == 0
        )
        # CONV-A's own threaded ledger is untouched and still threaded.
        assert (
            _scalar(
                conn,
                """
                select count(*) from information_schema.columns
                 where table_schema = 'app'
                   and table_name = 'classroom_conversation_message_events'
                   and column_name = 'thread_id'
                """,
            )
            == 1
        )


def test_the_ledger_carries_no_event_type_beyond_conv_as_set() -> None:
    """No event type is invented: the set is slot 0107's, bounded.

    Both check constraints are read off the replayed substrate and compared, so
    this asserts the shipped SQL rather than a transcription of it.
    """
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        conv_a_clause = _check_clause(
            conn, "classroom_conversation_message_events_event_type_check"
        )
        gathering_clause = _check_clause(
            conn, "gathering_conversation_message_events_event_type_check"
        )

        conv_a_values = {
            value
            for value in (
                "message_accepted",
                "message_rejected",
                "message_hidden",
                "message_restored",
                "message_redacted",
                "message_deleted",
                "message_pinned",
                "message_unpinned",
                "read_state_updated",
            )
            if f"'{value}'" in conv_a_clause
        }
        gathering_values = {
            value for value in conv_a_values if f"'{value}'" in gathering_clause
        }

        # Every value the Gathering ledger admits is one CONV-A already admits.
        assert gathering_values <= conv_a_values
        assert gathering_values == CONTRACT_EVENT_TYPES
        assert conv_a_values - gathering_values == EXCLUDED_CONV_A_EVENT_TYPES


def test_the_event_type_check_admits_the_set_and_refuses_everything_else() -> None:
    """The closed set, exercised against the substrate rather than read off it."""
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)
        seeded = _seed_moderated_message(conn)

        for index, event_type in enumerate(sorted(CONTRACT_EVENT_TYPES), start=1):
            _insert_event(
                conn,
                conversation_id=seeded["conversation_id"],
                message_id=seeded["message_id"],
                actor_subject_id=seeded["actor_id"],
                event_sequence=index,
                event_type=event_type,
                next_lifecycle_status="hidden",
            )

        for refused in sorted(EXCLUDED_CONV_A_EVENT_TYPES | {"message_promoted"}):
            with pytest.raises(psycopg.errors.CheckViolation):
                _insert_event(
                    conn,
                    conversation_id=seeded["conversation_id"],
                    message_id=seeded["message_id"],
                    actor_subject_id=seeded["actor_id"],
                    event_sequence=99,
                    event_type=refused,
                )


def test_the_resulting_state_is_slot_0134s_own_visibility_domain() -> None:
    """`next_lifecycle_status` is the state an accepted transition results in."""
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)
        seeded = _seed_moderated_message(conn)

        for index, state in enumerate(
            ("accepted", "hidden", "redacted", "deleted", "restored"), start=1
        ):
            _insert_event(
                conn,
                conversation_id=seeded["conversation_id"],
                message_id=seeded["message_id"],
                actor_subject_id=seeded["actor_id"],
                event_sequence=index,
                next_lifecycle_status=state,
            )

        for refused in ("submitted", "rejected", "pinned", ""):
            with pytest.raises(psycopg.errors.CheckViolation):
                _insert_event(
                    conn,
                    conversation_id=seeded["conversation_id"],
                    message_id=seeded["message_id"],
                    actor_subject_id=seeded["actor_id"],
                    event_sequence=98,
                    next_lifecycle_status=refused,
                )


def test_acceptance_has_no_previous_state_and_a_transition_does() -> None:
    """`previous_lifecycle_status` is nullable because acceptance has none."""
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)
        seeded = _seed_moderated_message(conn)

        _insert_event(
            conn,
            conversation_id=seeded["conversation_id"],
            message_id=seeded["message_id"],
            actor_subject_id=seeded["actor_id"],
            event_sequence=1,
            event_type="message_accepted",
            previous_lifecycle_status=None,
            next_lifecycle_status="accepted",
        )
        _insert_event(
            conn,
            conversation_id=seeded["conversation_id"],
            message_id=seeded["message_id"],
            actor_subject_id=seeded["actor_id"],
            event_sequence=2,
            event_type="message_hidden",
            previous_lifecycle_status="accepted",
            next_lifecycle_status="hidden",
        )

        assert (
            _scalar(
                conn,
                """
                select count(*) from app.gathering_conversation_message_events
                 where message_id = %s and previous_lifecycle_status is null
                """,
                (seeded["message_id"],),
            )
            == 1
        )

        # `next_lifecycle_status` is not nullable: an event always names what it
        # resulted in.
        with pytest.raises(psycopg.errors.NotNullViolation):
            _insert_event(
                conn,
                conversation_id=seeded["conversation_id"],
                message_id=seeded["message_id"],
                actor_subject_id=seeded["actor_id"],
                event_sequence=3,
                next_lifecycle_status=None,  # type: ignore[arg-type]
            )


def test_the_sequence_is_append_only_and_unique_per_message() -> None:
    """One append-only sequence per message, mirroring slot 0107's."""
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)
        seeded = _seed_moderated_message(conn)
        other_message_id = _insert_message(
            conn, seeded["conversation_id"], seeded["learner_id"], 2
        )

        _insert_event(
            conn,
            conversation_id=seeded["conversation_id"],
            message_id=seeded["message_id"],
            actor_subject_id=seeded["actor_id"],
            event_sequence=1,
        )

        with pytest.raises(psycopg.errors.UniqueViolation):
            _insert_event(
                conn,
                conversation_id=seeded["conversation_id"],
                message_id=seeded["message_id"],
                actor_subject_id=seeded["actor_id"],
                event_sequence=1,
            )

        # The sequence is per message, not per conversation.
        _insert_event(
            conn,
            conversation_id=seeded["conversation_id"],
            message_id=other_message_id,
            actor_subject_id=seeded["actor_id"],
            event_sequence=1,
        )

        for refused_sequence in (0, -1):
            with pytest.raises(psycopg.errors.CheckViolation):
                _insert_event(
                    conn,
                    conversation_id=seeded["conversation_id"],
                    message_id=seeded["message_id"],
                    actor_subject_id=seeded["actor_id"],
                    event_sequence=refused_sequence,
                )


def test_the_reason_code_format_guard_mirrors_conv_as() -> None:
    """Slot 0107's reason-code format guard, carried across unchanged."""
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)
        seeded = _seed_moderated_message(conn)

        for index, reason_code in enumerate(
            (None, "teacher_moderation_hide", "gca-01:6.1"), start=1
        ):
            _insert_event(
                conn,
                conversation_id=seeded["conversation_id"],
                message_id=seeded["message_id"],
                actor_subject_id=seeded["actor_id"],
                event_sequence=index,
                reason_code=reason_code,
            )

        for refused in ("Teacher Moderation Hide", "reason with spaces", "UPPER"):
            with pytest.raises(psycopg.errors.CheckViolation):
                _insert_event(
                    conn,
                    conversation_id=seeded["conversation_id"],
                    message_id=seeded["message_id"],
                    actor_subject_id=seeded["actor_id"],
                    event_sequence=97,
                    reason_code=refused,
                )


def test_the_actor_is_preserved_for_audit_under_restrict() -> None:
    """The actor cannot be removed while the evidence of their act stands.

    Slot 0107 pins the actor the same way. It is removable once the evidence is
    gone — which happens when the contents it is evidence of are removed, never
    on its own.
    """
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)
        seeded = _seed_moderated_message(conn)
        _insert_event(
            conn,
            conversation_id=seeded["conversation_id"],
            message_id=seeded["message_id"],
            actor_subject_id=seeded["actor_id"],
        )

        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            with conn.cursor() as cur:
                cur.execute(
                    "delete from app.auth_subjects where user_id = %s",
                    (seeded["actor_id"],),
                )

        # Once the evidence is removed with the message it belongs to, the
        # subject is removable again.
        with conn.cursor() as cur:
            cur.execute(
                "delete from app.gathering_conversation_messages where id = %s",
                (seeded["message_id"],),
            )
            cur.execute(
                "delete from app.auth_subjects where user_id = %s",
                (seeded["actor_id"],),
            )
        assert (
            _scalar(
                conn,
                "select count(*) from app.auth_subjects where user_id = %s",
                (seeded["actor_id"],),
            )
            == 0
        )


def test_the_evidence_is_removed_with_the_contents_it_is_evidence_of() -> None:
    """Ephemerality — both foreign keys cascade, at every level.

    A message, its conversation and the Gathering above it each carry the events
    away with them. The evidence does not outlive the Broadcast that scoped it,
    and nothing here performs or triggers the removal.
    """
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        def _event_count(message_id: str) -> int:
            return int(
                _scalar(
                    conn,
                    """
                    select count(*) from app.gathering_conversation_message_events
                     where message_id = %s
                    """,
                    (message_id,),
                )
            )

        # 1. Deleting the message.
        seeded = _seed_moderated_message(conn)
        _insert_event(
            conn,
            conversation_id=seeded["conversation_id"],
            message_id=seeded["message_id"],
            actor_subject_id=seeded["actor_id"],
        )
        assert _event_count(seeded["message_id"]) == 1
        with conn.cursor() as cur:
            cur.execute(
                "delete from app.gathering_conversation_messages where id = %s",
                (seeded["message_id"],),
            )
        assert _event_count(seeded["message_id"]) == 0

        # 2. Deleting the conversation.
        seeded = _seed_moderated_message(conn)
        _insert_event(
            conn,
            conversation_id=seeded["conversation_id"],
            message_id=seeded["message_id"],
            actor_subject_id=seeded["actor_id"],
        )
        with conn.cursor() as cur:
            cur.execute(
                "delete from app.gathering_conversations where id = %s",
                (seeded["conversation_id"],),
            )
        assert _event_count(seeded["message_id"]) == 0

        # 3. Deleting the Gathering, through the whole chain.
        seeded = _seed_moderated_message(conn)
        _insert_event(
            conn,
            conversation_id=seeded["conversation_id"],
            message_id=seeded["message_id"],
            actor_subject_id=seeded["actor_id"],
        )
        with conn.cursor() as cur:
            cur.execute(
                "delete from app.gatherings where id = %s", (seeded["gathering_id"],)
            )
        assert _event_count(seeded["message_id"]) == 0


def test_the_ledger_does_not_repoint_conv_as_and_carries_no_runtime() -> None:
    with _baseline_v2_connection() as conn:
        _apply_baseline_v2_slots(conn)

        # Both ledgers exist, each pointing at its own conversation table.
        referenced = _scalar(
            conn,
            """
            select array_agg(distinct target.relname::text order by target.relname::text)
              from pg_constraint as constraint_row
              join pg_class as source on source.oid = constraint_row.conrelid
              join pg_class as target on target.oid = constraint_row.confrelid
             where constraint_row.contype = 'f'
               and source.relname = 'gathering_conversation_message_events'
            """,
        )
        assert sorted(referenced) == [
            "auth_subjects",
            "gathering_conversation_messages",
            "gathering_conversations",
        ]
        assert (
            _scalar(
                conn,
                """
                select count(*) from information_schema.tables
                 where table_schema = 'app'
                   and table_name = 'classroom_conversation_message_events'
                """,
            )
            == 1
        )

        # No trigger and no function is created for this ledger.
        triggers = _scalar(
            conn,
            """
            select coalesce(array_agg(trigger_name::text order by trigger_name), '{}')
              from information_schema.triggers
             where trigger_schema = 'app'
               and event_object_table = 'gathering_conversation_message_events'
            """,
        )
        assert list(triggers) == []

        # And the ledger starts empty: this slot performs no backfill.
        assert (
            _scalar(
                conn,
                "select count(*) from app.gathering_conversation_message_events",
            )
            == 0
        )
