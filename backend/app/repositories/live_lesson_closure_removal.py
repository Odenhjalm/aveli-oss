
from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row


ClosureRemovalCounts = dict[str, int]


async def remove_conversation_contents(
    *,
    conversation_id: str,
    conn: Any,
) -> ClosureRemovalCounts:
    """Empty one Gathering Conversation's contents and record that it happened.

    Takes a connection and never opens its own: the four statements are one
    transaction, so a conversation can never be half-removed and
    `contents_cleared_at` can never claim a removal that did not complete.
    """
    counts: ClosureRemovalCounts = {}

    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        # 1. The durable moderation ledger. Child of both messages and the
        #    conversation; nothing references it.
        await cur.execute(
            "delete from app.gathering_conversation_message_events "
            "where conversation_id = %s::uuid",
            (conversation_id,),
        )
        counts["gathering_conversation_message_events"] = cur.rowcount

        await cur.execute(
            "delete from app.gathering_conversation_read_states "
            "where conversation_id = %s::uuid",
            (conversation_id,),
        )
        counts["gathering_conversation_read_states"] = cur.rowcount

        # 3. The contents themselves.
        await cur.execute(
            "delete from app.gathering_conversation_messages "
            "where conversation_id = %s::uuid",
            (conversation_id,),
        )
        counts["gathering_conversation_messages"] = cur.rowcount

        await cur.execute(
            "update app.gathering_conversations "
            "set contents_cleared_at = clock_timestamp(), updated_at = now() "
            "where id = %s::uuid and contents_cleared_at is null",
            (conversation_id,),
        )
        counts["gathering_conversations_marked_cleared"] = cur.rowcount

    return counts
