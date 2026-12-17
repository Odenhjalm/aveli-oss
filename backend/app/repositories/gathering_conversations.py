
from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row

from ..db import pool


GatheringConversationIdentityRow = dict[str, Any]
GatheringConversationMessageRow = dict[str, Any]
GatheringConversationMessageEventRow = dict[str, Any]
GatheringConversationReadStateRow = dict[str, Any]
SubjectParticipationRow = dict[str, Any]


VISIBILITY_SUBMITTED = "submitted"
VISIBILITY_ACCEPTED = "accepted"
VISIBILITY_REJECTED = "rejected"
VISIBILITY_HIDDEN = "hidden"
VISIBILITY_REDACTED = "redacted"
VISIBILITY_DELETED = "deleted"
VISIBILITY_RESTORED = "restored"

ACCEPTANCE_VISIBILITY_STATE = VISIBILITY_ACCEPTED

# The order-preserving subsequence a subject observes (§4.3). `submitted` is
# internal intent and `rejected` is governed evidence — neither is projected to
# anyone. `hidden` is projected only under the moderation authority §6.2
# resolves to the teacher who owns the parent Gathering.
_SUBJECT_VISIBLE_STATES = (
    VISIBILITY_ACCEPTED,
    VISIBILITY_RESTORED,
    VISIBILITY_REDACTED,
    VISIBILITY_DELETED,
)
_MODERATOR_VISIBLE_STATES = (*_SUBJECT_VISIBLE_STATES, VISIBILITY_HIDDEN)


# The durable ledger's event types, exactly the five slot `0135`'s own check
# constraint admits — CONV-A's set, bounded to what this conversation can
# actually record. `message_pinned`, `message_unpinned` and `read_state_updated`
# are CONV-A event types with no substrate here (§7.2 has no pinned column, and
# §7.1's read position has no ledger), and `message_rejected` records an
# acceptance-time refusal that creates no message and therefore no event. None
# of them is named anywhere below, and no value outside these five exists.
EVENT_MESSAGE_ACCEPTED = "message_accepted"
EVENT_MESSAGE_HIDDEN = "message_hidden"
EVENT_MESSAGE_RESTORED = "message_restored"
EVENT_MESSAGE_REDACTED = "message_redacted"
EVENT_MESSAGE_DELETED = "message_deleted"

MESSAGE_EVENT_TYPES = (
    EVENT_MESSAGE_ACCEPTED,
    EVENT_MESSAGE_HIDDEN,
    EVENT_MESSAGE_RESTORED,
    EVENT_MESSAGE_REDACTED,
    EVENT_MESSAGE_DELETED,
)

# The genesis sequence CONV-A writes inline as the literal `1`
# (`classroom_conversations.append_message:300`). Here it is the value the
# `max + 1` below necessarily produces for a message that has no event yet; the
# constant exists so the acceptance point can assert it rather than assume it.
GENESIS_EVENT_SEQUENCE = 1


_IDENTITY_RETURNING = """
    id::text as conversation_id,
    gathering_id::text as gathering_id
"""


_MESSAGE_PROJECTION_COLUMNS = """
    message.id::text as message_id,
    message.conversation_id::text as conversation_id,
    message.message_sequence,
    case
        when coalesce(subject.deletion_state::text, 'active') = 'active'
        then message.author_subject_id::text
        else null
    end as author_subject_id,
    case
        when coalesce(subject.deletion_state::text, 'active') = 'active'
        then 'active'
        else 'tombstoned'
    end as author_state,
    case
        when coalesce(subject.deletion_state::text, 'active') = 'active'
        then nullif(btrim(author_profile.display_name), '')
        else null
    end as author_display_name,
    case
        when coalesce(subject.deletion_state::text, 'active') = 'active'
        then author_profile.avatar_media_id::text
        else null
    end as author_avatar_media_id,
    message.message_body,
    message.visibility_state::text as visibility_state,
    message.created_at,
    message.updated_at
"""


# The one join that resolves the author display, written once so the projection
# read and the single-message read cannot drift apart.
_MESSAGE_AUTHOR_JOINS = """
    left join app.auth_subjects as subject
      on subject.user_id = message.author_subject_id
    left join app.profiles as author_profile
      on author_profile.user_id = message.author_subject_id
"""


async def _fetch_one(
    query: str,
    params: tuple[Any, ...],
    *,
    conn: Any | None,
) -> dict[str, Any] | None:
    if conn is not None:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            row = await cur.fetchone()
        return dict(row) if row else None

    async with pool.connection() as pool_conn:  # type: ignore[attr-defined]
        async with pool_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            row = await cur.fetchone()
    return dict(row) if row else None


async def _fetch_all(
    query: str,
    params: tuple[Any, ...],
    *,
    conn: Any | None,
) -> list[dict[str, Any]]:
    if conn is not None:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            rows = await cur.fetchall()
        return [dict(row) for row in rows]

    async with pool.connection() as pool_conn:  # type: ignore[attr-defined]
        async with pool_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def get_conversation_identity_by_gathering_id(
    gathering_id: str,
    *,
    conn: Any | None = None,
) -> GatheringConversationIdentityRow | None:
    query = f"""
        select {_IDENTITY_RETURNING}
          from app.gathering_conversations
         where gathering_id = %s::uuid
         limit 1
    """
    return await _fetch_one(query, (gathering_id,), conn=conn)


async def ensure_gathering_conversation_identity(
    *,
    gathering_id: str,
    conn: Any | None = None,
) -> GatheringConversationIdentityRow:
    """Materialize the identity for a canonical Gathering, exactly once.

    The `gathering_id` unique constraint in slot `0134` is what makes §3.1's
    cardinality true; the conflict arm below simply reads back the row that
    constraint preserved. Racing callers converge on one conversation.
    """
    insert_query = f"""
        insert into app.gathering_conversations (gathering_id)
        values (%s::uuid)
        on conflict (gathering_id) do nothing
        returning {_IDENTITY_RETURNING}
    """
    identity = await _fetch_one(insert_query, (gathering_id,), conn=conn)
    if identity is None:
        identity = await get_conversation_identity_by_gathering_id(
            gathering_id,
            conn=conn,
        )
    if identity is None:
        raise RuntimeError("Gathering Conversation identity could not be created")
    return identity


async def list_messages_for_conversation(
    *,
    conversation_id: str,
    include_moderator_visibility: bool = False,
    conn: Any | None = None,
) -> list[GatheringConversationMessageRow]:
    """The canonical order, as the order-preserving subsequence §4.3 defines.

    One order per conversation — never one per Classroom, per subject or per
    surface. The ordering is the backend-assigned `message_sequence`; no client
    timestamp, provider ordering or delivery order takes part (§4.2).
    """
    visible_states = (
        _MODERATOR_VISIBLE_STATES
        if include_moderator_visibility
        else _SUBJECT_VISIBLE_STATES
    )
    query = f"""
        select {_MESSAGE_PROJECTION_COLUMNS}
          from app.gathering_conversation_messages as message
          {_MESSAGE_AUTHOR_JOINS}
         where message.conversation_id = %s::uuid
           and message.visibility_state = any(%s)
         order by
            message.message_sequence asc,
            message.id asc
    """
    return await _fetch_all(
        query,
        (conversation_id, list(visible_states)),
        conn=conn,
    )


async def append_message(
    *,
    conversation_id: str,
    author_subject_id: str,
    message_body: str,
    visibility_state: str = ACCEPTANCE_VISIBILITY_STATE,
    conn: Any,
) -> GatheringConversationMessageRow:
    if getattr(conn, "autocommit", False):
        # An autocommit connection releases the row lock at the end of the
        # locking statement, which would leave the position unserialized.
        raise RuntimeError(
            "Gathering Conversation append requires a transactional connection"
        )

    lock_query = """
        select id::text as conversation_id
          from app.gathering_conversations
         where id = %s::uuid
         for update
    """
    locked = await _fetch_one(lock_query, (conversation_id,), conn=conn)
    if locked is None:
        raise LookupError("Gathering Conversation identity not found for append")

    insert_query = """
        insert into app.gathering_conversation_messages (
            conversation_id,
            message_sequence,
            author_subject_id,
            message_body,
            visibility_state
        )
        select
            %s::uuid,
            coalesce(max(existing.message_sequence), 0) + 1,
            %s::uuid,
            %s,
            %s
          from app.gathering_conversation_messages as existing
         where existing.conversation_id = %s::uuid
        returning
            id::text as message_id,
            conversation_id::text as conversation_id,
            message_sequence,
            author_subject_id::text as author_subject_id,
            'active'::text as author_state,
            message_body,
            visibility_state::text as visibility_state,
            created_at,
            updated_at
    """
    row = await _fetch_one(
        insert_query,
        (
            conversation_id,
            author_subject_id,
            message_body,
            visibility_state,
            conversation_id,
        ),
        conn=conn,
    )
    if row is None:
        raise RuntimeError("Gathering Conversation message append did not return a row")
    return row


async def get_message_by_id(
    *,
    conversation_id: str,
    message_id: str,
    conn: Any | None = None,
) -> GatheringConversationMessageRow | None:
    query = f"""
        select {_MESSAGE_PROJECTION_COLUMNS}
          from app.gathering_conversation_messages as message
          {_MESSAGE_AUTHOR_JOINS}
         where message.conversation_id = %s::uuid
           and message.id = %s::uuid
         limit 1
    """
    return await _fetch_one(query, (conversation_id, message_id), conn=conn)


async def get_message_for_update(
    *,
    conversation_id: str,
    message_id: str,
    conn: Any,
) -> GatheringConversationMessageRow | None:
    if getattr(conn, "autocommit", False):
        # An autocommit connection releases the row lock at the end of this
        # statement, which would leave the transition computed from a state
        # another writer may already have moved on from. The append point
        # refuses the same thing for the same reason.
        raise RuntimeError(
            "Gathering Conversation moderation requires a transactional connection"
        )

    query = """
        select
            message.id::text as message_id,
            message.conversation_id::text as conversation_id,
            message.message_sequence,
            message.author_subject_id::text as author_subject_id,
            message.message_body,
            message.visibility_state::text as visibility_state,
            message.created_at,
            message.updated_at
          from app.gathering_conversation_messages as message
         where message.conversation_id = %s::uuid
           and message.id = %s::uuid
         for update of message
    """
    return await _fetch_one(query, (conversation_id, message_id), conn=conn)


async def update_message_visibility(
    *,
    message_id: str,
    next_visibility_state: str,
    message_body: str | None,
    conn: Any,
) -> GatheringConversationMessageRow:
    query = """
        update app.gathering_conversation_messages
           set visibility_state = %s,
               message_body = %s,
               updated_at = now()
         where id = %s::uuid
         returning
            id::text as message_id,
            conversation_id::text as conversation_id,
            message_sequence,
            author_subject_id::text as author_subject_id,
            message_body,
            visibility_state::text as visibility_state,
            created_at,
            updated_at
    """
    row = await _fetch_one(
        query,
        (next_visibility_state, message_body, message_id),
        conn=conn,
    )
    if row is None:
        raise RuntimeError("Gathering Conversation moderation update returned no row")
    return row


async def append_gathering_message_event(
    *,
    message: GatheringConversationMessageRow,
    event_type: str,
    previous_lifecycle_status: str | None,
    next_lifecycle_status: str,
    actor_subject_id: str,
    authority_source: str,
    reason_code: str | None = None,
    content_hash: str | None = None,
    conn: Any,
) -> GatheringConversationMessageEventRow:
    if conn is None:
        raise RuntimeError(
            "Gathering Conversation event append requires the acting transaction"
        )
    if getattr(conn, "autocommit", False):
        # An autocommit connection commits the evidence on its own, which is the
        # one thing this append must not be able to do. The acceptance point and
        # the moderation point refuse the same connection for the same reason.
        raise RuntimeError(
            "Gathering Conversation event append requires a transactional connection"
        )

    query = """
        insert into app.gathering_conversation_message_events (
            conversation_id,
            message_id,
            event_sequence,
            event_type,
            previous_lifecycle_status,
            next_lifecycle_status,
            actor_subject_id,
            authority_source,
            reason_code,
            content_hash
        )
        values (
            %s::uuid,
            %s::uuid,
            (
                select coalesce(max(existing.event_sequence), 0) + 1
                  from app.gathering_conversation_message_events as existing
                 where existing.message_id = %s::uuid
            ),
            %s,
            %s,
            %s,
            %s::uuid,
            %s,
            %s,
            %s
        )
        returning
            id::text as event_id,
            conversation_id::text as conversation_id,
            message_id::text as message_id,
            event_sequence,
            event_type::text as event_type,
            previous_lifecycle_status::text as previous_lifecycle_status,
            next_lifecycle_status::text as next_lifecycle_status,
            actor_subject_id::text as actor_subject_id,
            authority_source::text as authority_source,
            reason_code,
            content_hash,
            occurred_at
    """
    row = await _fetch_one(
        query,
        (
            message["conversation_id"],
            message["message_id"],
            message["message_id"],
            event_type,
            previous_lifecycle_status,
            next_lifecycle_status,
            actor_subject_id,
            authority_source,
            reason_code,
            content_hash,
        ),
        conn=conn,
    )
    if row is None:
        raise RuntimeError("Gathering Conversation event append did not return a row")
    return row


async def get_read_state(
    *,
    conversation_id: str,
    subject_id: str,
    conn: Any | None = None,
) -> GatheringConversationReadStateRow | None:
    """One read position per subject over the single shared order (§7.1)."""
    query = """
        select
            conversation_id::text as conversation_id,
            subject_id::text as subject_id,
            last_read_message_sequence,
            read_at,
            updated_at
          from app.gathering_conversation_read_states
         where conversation_id = %s::uuid
           and subject_id = %s::uuid
         limit 1
    """
    return await _fetch_one(query, (conversation_id, subject_id), conn=conn)


async def upsert_read_state(
    *,
    conversation_id: str,
    subject_id: str,
    last_read_message_sequence: int,
    conn: Any,
) -> GatheringConversationReadStateRow:
    """Advance the subject's single read position.

    Keyed `(conversation_id, subject_id)` — the Classroom the read intent
    arrived through is not part of the key and is not recorded, so a subject
    eligible through two Classrooms cannot acquire a second position (§7.1).
    The position only advances, mirroring the shipped Classroom-keyed upsert.
    """
    query = """
        insert into app.gathering_conversation_read_states (
            conversation_id,
            subject_id,
            last_read_message_sequence
        )
        values (%s::uuid, %s::uuid, %s)
        on conflict (conversation_id, subject_id) do update
           set last_read_message_sequence = greatest(
                   app.gathering_conversation_read_states.last_read_message_sequence,
                   excluded.last_read_message_sequence
               ),
               read_at = now(),
               updated_at = now()
        returning
            conversation_id::text as conversation_id,
            subject_id::text as subject_id,
            last_read_message_sequence,
            read_at,
            updated_at
    """
    row = await _fetch_one(
        query,
        (conversation_id, subject_id, last_read_message_sequence),
        conn=conn,
    )
    if row is None:
        raise RuntimeError("Gathering Conversation read-state update returned no row")
    return row


async def get_subject_participation_state(
    subject_id: str,
    *,
    conn: Any | None = None,
) -> SubjectParticipationRow | None:
    query = """
        select
            subject.user_id::text as subject_id,
            subject.role::text as subject_role,
            coalesce(
                to_jsonb(subject) ->> 'deletion_state',
                'active'
            ) as deletion_state
          from app.auth_subjects as subject
         where subject.user_id = %s::uuid
         limit 1
    """
    return await _fetch_one(query, (subject_id,), conn=conn)
