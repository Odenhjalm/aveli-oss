from __future__ import annotations

from typing import Any
from uuid import UUID

from ..db import pool


async def record_first_open(
    *,
    user_id: str | UUID,
    course_id: str | UUID,
    lesson_id: str | UUID,
    conn: Any | None = None,
) -> bool:
    """Record the first opening of a lesson. Idempotent; later opens are no-ops.

    Returns True when this call recorded the first open, False when one already
    existed. Never raises on the duplicate path — `on conflict do nothing` is
    the contract, so a lesson view is never broken by its own bookkeeping.
    """
    query = """
        insert into app.lesson_first_opens (user_id, course_id, lesson_id)
        values (%s::uuid, %s::uuid, %s::uuid)
        on conflict (user_id, lesson_id) do nothing
    """

    async def _execute(active_conn: Any) -> bool:
        async with active_conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (str(user_id), str(course_id), str(lesson_id)))
            return cur.rowcount > 0

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        inserted = await _execute(active_conn)
        await active_conn.commit()
        return inserted


__all__ = ["record_first_open"]
