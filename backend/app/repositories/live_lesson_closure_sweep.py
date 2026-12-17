
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from psycopg.rows import dict_row

from ..db import pool
from .live_lesson_closure import _SESSION_SELECTION


DueClosureRow = dict[str, Any]


async def list_due_closures(
    *,
    as_of: datetime,
    patience_bound: timedelta,
    ceiling: timedelta,
    limit: int,
    conn: Any | None = None,
) -> list[DueClosureRow]:
    query = f"""
        select
            gathering.id::text as gathering_id,
            conversation.id::text as conversation_id,
            session_row.ended_at as session_ended_at,
            conversation.offer_opened_at as offer_opened_at
          from app.gathering_conversations as conversation
          join app.gatherings as gathering
            on gathering.id = conversation.gathering_id
          {_SESSION_SELECTION}
         where conversation.contents_cleared_at is null
           and session_row.lifecycle_status = 'ended'
           and session_row.ended_at is not null
           and %s::timestamptz >= session_row.ended_at + (
                 case
                     when conversation.offer_opened_at is null then %s::interval
                     else %s::interval
                 end
               )
         order by session_row.ended_at asc, conversation.id asc
         limit %s
    """
    params = (as_of, patience_bound, ceiling, limit)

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
