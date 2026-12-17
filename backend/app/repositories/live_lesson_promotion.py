
from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row


PromotionProvenanceRow = dict[str, Any]


async def append_promotion_provenance(
    *,
    message_id: str,
    source_gathering_id: str,
    source_message_id: str,
    conn: Any,
) -> PromotionProvenanceRow:
    query = """
        insert into app.classroom_conversation_message_promotions (
            message_id,
            source_gathering_id,
            source_message_id
        )
        values (%s::uuid, %s::uuid, %s::uuid)
        returning
            id::text as promotion_id,
            message_id::text as message_id,
            source_gathering_id::text as source_gathering_id,
            source_message_id::text as source_message_id,
            promoted_at
    """
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            query,
            (message_id, source_gathering_id, source_message_id),
        )
        row = await cur.fetchone()
    if row is None:
        raise RuntimeError("promotion provenance could not be recorded")
    return dict(row)


async def get_promotion_provenance_for_message(
    message_id: str,
    *,
    conn: Any | None = None,
) -> PromotionProvenanceRow | None:
    """Read one promoted message's provenance. Evidence, never authority."""
    query = """
        select
            id::text as promotion_id,
            message_id::text as message_id,
            source_gathering_id::text as source_gathering_id,
            source_message_id::text as source_message_id,
            promoted_at
          from app.classroom_conversation_message_promotions
         where message_id = %s::uuid
         limit 1
    """
    if conn is not None:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (message_id,))
            row = await cur.fetchone()
        return dict(row) if row else None

    from ..db import pool

    async with pool.connection() as pool_conn:  # type: ignore[attr-defined]
        async with pool_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (message_id,))
            row = await cur.fetchone()
    return dict(row) if row else None
