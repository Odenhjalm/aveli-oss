
from __future__ import annotations

from datetime import datetime
from typing import Any

from psycopg.rows import dict_row

from ..db import pool


async def mark_offer_opened(
    *,
    gathering_id: str,
    conn: Any | None = None,
) -> datetime | None:
    """Record the first opening of this conversation's closure window.

    Returns the recorded instant — the existing one when the window had already
    been opened, so the caller always learns when the pause actually began
    rather than when this call happened.
    """
    query = """
        update app.gathering_conversations
           set offer_opened_at = coalesce(offer_opened_at, clock_timestamp()),
               updated_at = now()
         where gathering_id = %s::uuid
        returning offer_opened_at
    """
    if conn is not None:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (gathering_id,))
            row = await cur.fetchone()
        return row["offer_opened_at"] if row else None

    async with pool.connection() as pool_conn:  # type: ignore[attr-defined]
        async with pool_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (gathering_id,))
            row = await cur.fetchone()
        await pool_conn.commit()
    return row["offer_opened_at"] if row else None
