from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row

from ..db import pool


ConversationIdentityRow = dict[str, Any]
ConversationMessageRow = dict[str, Any]
ConversationPinRow = dict[str, Any]
ConversationReadStateRow = dict[str, Any]
ConversationEventRow = dict[str, Any]


async def get_conversation_identity_by_classroom_id(
    classroom_id: str,
    *,
    conn: Any | None = None,
) -> ConversationIdentityRow | None:
    query = """
        select
            conversation.id::text as conversation_id,
            conversation.classroom_id::text as classroom_id,
            conversation.lifecycle_status::text as lifecycle_status,
            root_thread.id::text as root_thread_id
        from app.classroom_conversations as conversation
        join app.classroom_conversation_threads as root_thread
          on root_thread.conversation_id = conversation.id
         and root_thread.thread_kind = 'root'
         and root_thread.thread_status = 'active'
        where conversation.classroom_id = %s::uuid
          and conversation.lifecycle_status = 'active'
        limit 1
    """
    if conn is not None:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (classroom_id,))
            row = await cur.fetchone()
        return dict(row) if row else None

    async with pool.connection() as pool_conn:  # type: ignore[attr-defined]
        async with pool_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (classroom_id,))
            row = await cur.fetchone()
    return dict(row) if row else None


async def ensure_classroom_conversation_identity(
    *,
    classroom_id: str,
    conn: Any,
) -> ConversationIdentityRow:
    insert_conversation_query = """
        insert into app.classroom_conversations (
            classroom_id,
            lifecycle_status
        )
        values (%s::uuid, 'active')
        on conflict (classroom_id) do nothing
        returning
            id::text as conversation_id,
            classroom_id::text as classroom_id,
            lifecycle_status::text as lifecycle_status
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(insert_conversation_query, (classroom_id,))
        conversation = await cur.fetchone()

    if conversation is None:
        select_conversation_query = """
            select
                id::text as conversation_id,
                classroom_id::text as classroom_id,
                lifecycle_status::text as lifecycle_status
            from app.classroom_conversations
            where classroom_id = %s::uuid
              and lifecycle_status = 'active'
            limit 1
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(select_conversation_query, (classroom_id,))
            conversation = await cur.fetchone()

    if conversation is None:
        raise RuntimeError("Classroom Conversation identity could not be created")

    conversation_id = str(conversation["conversation_id"])
    insert_thread_query = """
        insert into app.classroom_conversation_threads (
            conversation_id,
            thread_kind,
            thread_status
        )
        values (%s::uuid, 'root', 'active')
        on conflict (conversation_id, thread_kind) do nothing
        returning
            id::text as root_thread_id,
            conversation_id::text as conversation_id,
            thread_kind::text as thread_kind,
            thread_status::text as thread_status
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(insert_thread_query, (conversation_id,))
        root_thread = await cur.fetchone()

    if root_thread is None:
        select_thread_query = """
            select
                id::text as root_thread_id,
                conversation_id::text as conversation_id,
                thread_kind::text as thread_kind,
                thread_status::text as thread_status
            from app.classroom_conversation_threads
            where conversation_id = %s::uuid
              and thread_kind = 'root'
              and thread_status = 'active'
            limit 1
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(select_thread_query, (conversation_id,))
            root_thread = await cur.fetchone()

    if root_thread is None:
        raise RuntimeError("Classroom Conversation root thread could not be created")

    return {
        "conversation_id": conversation_id,
        "classroom_id": str(conversation["classroom_id"]),
        "lifecycle_status": str(conversation["lifecycle_status"]),
        "root_thread_id": str(root_thread["root_thread_id"]),
    }


async def list_messages_for_conversation(
    *,
    conversation_id: str,
    include_teacher_only: bool,
) -> list[ConversationMessageRow]:
    teacher_visibility_clause = (
        ""
        if include_teacher_only
        else "and message.visibility <> 'teacher_only'"
    )
    query = f"""
        select
            message.id::text as message_id,
            message.conversation_id::text as conversation_id,
            message.thread_id::text as thread_id,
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
            message.lifecycle_status::text as lifecycle_status,
            message.visibility::text as visibility,
            message.created_at,
            message.updated_at,
            (pin.id is not null) as pinned
        from app.classroom_conversation_messages as message
        left join app.auth_subjects as subject
          on subject.user_id = message.author_subject_id
        left join app.profiles as author_profile
          on author_profile.user_id = message.author_subject_id
        left join app.classroom_conversation_pins as pin
          on pin.message_id = message.id
         and pin.pin_status = 'active'
        where message.conversation_id = %s::uuid
          and message.lifecycle_status <> 'rejected'
          {teacher_visibility_clause}
        order by
            message.message_sequence asc,
            message.id asc
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (conversation_id,))
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def get_read_state(
    *,
    conversation_id: str,
    subject_id: str,
) -> ConversationReadStateRow | None:
    query = """
        select
            conversation_id::text as conversation_id,
            subject_id::text as subject_id,
            last_read_message_sequence,
            read_at,
            updated_at
        from app.classroom_conversation_read_states
        where conversation_id = %s::uuid
          and subject_id = %s::uuid
        limit 1
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (conversation_id, subject_id))
            row = await cur.fetchone()
    return dict(row) if row else None


async def get_subject_deletion_state(subject_id: str) -> str | None:
    query = """
        select coalesce(to_jsonb(subject) ->> 'deletion_state', 'active') as deletion_state
        from app.auth_subjects as subject
        where subject.user_id = %s::uuid
        limit 1
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (subject_id,))
            row = await cur.fetchone()
    return str(row["deletion_state"]) if row else None


async def append_message(
    *,
    conversation_id: str,
    root_thread_id: str,
    author_subject_id: str,
    message_body: str,
    content_hash: str,
    authority_source: str,
    conn: Any,
) -> ConversationMessageRow:
    query = """
        with locked_conversation as (
            select id
              from app.classroom_conversations
             where id = %s::uuid
             for update
        ),
        next_message as (
            select coalesce(max(existing.message_sequence), 0) + 1 as message_sequence
              from locked_conversation
              left join app.classroom_conversation_messages as existing
                on existing.conversation_id = locked_conversation.id
        ),
        inserted_message as (
            insert into app.classroom_conversation_messages (
                conversation_id,
                thread_id,
                message_sequence,
                author_subject_id,
                message_body,
                content_hash,
                lifecycle_status,
                visibility
            )
            select
                locked_conversation.id,
                %s::uuid,
                next_message.message_sequence,
                %s::uuid,
                %s,
                %s,
                'accepted',
                'visible'
            from locked_conversation, next_message
            returning
                id,
                conversation_id,
                thread_id,
                message_sequence,
                author_subject_id,
                message_body,
                content_hash,
                lifecycle_status,
                visibility,
                created_at,
                updated_at
        ),
        inserted_event as (
            insert into app.classroom_conversation_message_events (
                conversation_id,
                thread_id,
                message_id,
                event_sequence,
                event_type,
                previous_lifecycle_status,
                next_lifecycle_status,
                actor_subject_id,
                authority_source,
                content_hash
            )
            select
                inserted_message.conversation_id,
                inserted_message.thread_id,
                inserted_message.id,
                1,
                'message_accepted',
                null,
                'accepted',
                inserted_message.author_subject_id,
                %s,
                inserted_message.content_hash
            from inserted_message
        )
        select
            inserted_message.id::text as message_id,
            inserted_message.conversation_id::text as conversation_id,
            inserted_message.thread_id::text as thread_id,
            inserted_message.message_sequence,
            inserted_message.author_subject_id::text as author_subject_id,
            'active'::text as author_state,
            inserted_message.message_body,
            inserted_message.lifecycle_status::text as lifecycle_status,
            inserted_message.visibility::text as visibility,
            inserted_message.created_at,
            inserted_message.updated_at,
            false as pinned
        from inserted_message
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                conversation_id,
                root_thread_id,
                author_subject_id,
                message_body,
                content_hash,
                authority_source,
            ),
        )
        row = await cur.fetchone()
    if row is None:
        raise RuntimeError("Conversation message append did not return a row")
    return dict(row)


async def get_message_for_update(
    *,
    conversation_id: str,
    message_id: str,
    conn: Any,
) -> ConversationMessageRow | None:
    query = """
        select
            message.id::text as message_id,
            message.conversation_id::text as conversation_id,
            message.thread_id::text as thread_id,
            message.message_sequence,
            message.author_subject_id::text as author_subject_id,
            'active'::text as author_state,
            message.message_body,
            message.content_hash,
            message.lifecycle_status::text as lifecycle_status,
            message.visibility::text as visibility,
            message.created_at,
            message.updated_at,
            (pin.id is not null) as pinned
        from app.classroom_conversation_messages as message
        left join app.classroom_conversation_pins as pin
          on pin.message_id = message.id
         and pin.pin_status = 'active'
        where message.conversation_id = %s::uuid
          and message.id = %s::uuid
        for update of message
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (conversation_id, message_id))
        row = await cur.fetchone()
    return dict(row) if row else None


async def get_message_by_id(
    *,
    conversation_id: str,
    message_id: str,
) -> ConversationMessageRow | None:
    query = """
        select
            message.id::text as message_id,
            message.conversation_id::text as conversation_id,
            message.thread_id::text as thread_id,
            message.message_sequence,
            message.author_subject_id::text as author_subject_id,
            'active'::text as author_state,
            message.message_body,
            message.lifecycle_status::text as lifecycle_status,
            message.visibility::text as visibility,
            message.created_at,
            message.updated_at,
            (pin.id is not null) as pinned
        from app.classroom_conversation_messages as message
        left join app.classroom_conversation_pins as pin
          on pin.message_id = message.id
         and pin.pin_status = 'active'
        where message.conversation_id = %s::uuid
          and message.id = %s::uuid
        limit 1
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (conversation_id, message_id))
            row = await cur.fetchone()
    return dict(row) if row else None


async def update_message_lifecycle(
    *,
    message_id: str,
    next_lifecycle_status: str,
    visibility: str,
    message_body: str | None,
    conn: Any,
) -> ConversationMessageRow:
    query = """
        update app.classroom_conversation_messages
           set lifecycle_status = %s,
               visibility = %s,
               message_body = %s,
               updated_at = now()
         where id = %s::uuid
         returning
            id::text as message_id,
            conversation_id::text as conversation_id,
            thread_id::text as thread_id,
            message_sequence,
            author_subject_id::text as author_subject_id,
            'active'::text as author_state,
            message_body,
            content_hash,
            lifecycle_status::text as lifecycle_status,
            visibility::text as visibility,
            created_at,
            updated_at,
            false as pinned
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                next_lifecycle_status,
                visibility,
                message_body,
                message_id,
            ),
        )
        row = await cur.fetchone()
    if row is None:
        raise RuntimeError("Conversation message lifecycle update returned no row")
    return dict(row)


async def append_message_event(
    *,
    message: ConversationMessageRow,
    event_type: str,
    previous_lifecycle_status: str | None,
    next_lifecycle_status: str,
    actor_subject_id: str,
    authority_source: str,
    reason_code: str | None,
    notification_intent_status: str = "suppressed_not_implemented",
    conn: Any,
) -> ConversationEventRow:
    query = """
        insert into app.classroom_conversation_message_events (
            conversation_id,
            thread_id,
            message_id,
            event_sequence,
            event_type,
            previous_lifecycle_status,
            next_lifecycle_status,
            actor_subject_id,
            authority_source,
            reason_code,
            content_hash,
            notification_intent_status
        )
        values (
            %s::uuid,
            %s::uuid,
            %s::uuid,
            (
                select coalesce(max(existing.event_sequence), 0) + 1
                  from app.classroom_conversation_message_events as existing
                 where existing.message_id = %s::uuid
            ),
            %s,
            %s,
            %s,
            %s::uuid,
            %s,
            %s,
            %s,
            %s
        )
        returning
            id::text as event_id,
            conversation_id::text as conversation_id,
            thread_id::text as thread_id,
            message_id::text as message_id,
            event_sequence,
            event_type::text as event_type,
            previous_lifecycle_status::text as previous_lifecycle_status,
            next_lifecycle_status::text as next_lifecycle_status,
            actor_subject_id::text as actor_subject_id,
            authority_source::text as authority_source,
            reason_code,
            notification_intent_status::text as notification_intent_status,
            occurred_at
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                message["conversation_id"],
                message["thread_id"],
                message["message_id"],
                message["message_id"],
                event_type,
                previous_lifecycle_status,
                next_lifecycle_status,
                actor_subject_id,
                authority_source,
                reason_code,
                message.get("content_hash"),
                notification_intent_status,
            ),
        )
        row = await cur.fetchone()
    if row is None:
        raise RuntimeError("Conversation event append did not return a row")
    return dict(row)


async def remove_active_pin_for_message(
    *,
    message_id: str,
    reason_code: str | None,
    conn: Any,
) -> int:
    query = """
        update app.classroom_conversation_pins
           set pin_status = 'removed',
               unpinned_at = now(),
               reason_code = coalesce(%s, reason_code)
         where message_id = %s::uuid
           and pin_status = 'active'
    """
    async with conn.cursor() as cur:  # type: ignore[attr-defined]
        await cur.execute(query, (reason_code, message_id))
        return int(cur.rowcount or 0)


async def append_active_pin(
    *,
    conversation_id: str,
    message_id: str,
    pinned_by_subject_id: str,
    reason_code: str | None,
    conn: Any,
) -> ConversationPinRow:
    existing_query = """
        select
            id::text as pin_id,
            conversation_id::text as conversation_id,
            message_id::text as message_id,
            pinned_by_subject_id::text as pinned_by_subject_id,
            pin_status::text as pin_status,
            pinned_at,
            unpinned_at,
            reason_code
        from app.classroom_conversation_pins
        where message_id = %s::uuid
          and pin_status = 'active'
        limit 1
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(existing_query, (message_id,))
        existing = await cur.fetchone()
    if existing is not None:
        return dict(existing)

    insert_query = """
        insert into app.classroom_conversation_pins (
            conversation_id,
            message_id,
            pinned_by_subject_id,
            reason_code
        )
        values (
            %s::uuid,
            %s::uuid,
            %s::uuid,
            %s
        )
        returning
            id::text as pin_id,
            conversation_id::text as conversation_id,
            message_id::text as message_id,
            pinned_by_subject_id::text as pinned_by_subject_id,
            pin_status::text as pin_status,
            pinned_at,
            unpinned_at,
            reason_code
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            insert_query,
            (
                conversation_id,
                message_id,
                pinned_by_subject_id,
                reason_code,
            ),
        )
        row = await cur.fetchone()
    if row is None:
        raise RuntimeError("Conversation pin append did not return a row")
    return dict(row)


async def upsert_read_state(
    *,
    conversation_id: str,
    subject_id: str,
    last_read_message_sequence: int,
    conn: Any,
) -> ConversationReadStateRow:
    query = """
        insert into app.classroom_conversation_read_states (
            conversation_id,
            subject_id,
            last_read_message_sequence
        )
        values (
            %s::uuid,
            %s::uuid,
            %s
        )
        on conflict (conversation_id, subject_id) do update
           set last_read_message_sequence = greatest(
                   app.classroom_conversation_read_states.last_read_message_sequence,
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
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (
                conversation_id,
                subject_id,
                last_read_message_sequence,
            ),
        )
        row = await cur.fetchone()
    if row is None:
        raise RuntimeError("Conversation read-state update did not return a row")
    return dict(row)
