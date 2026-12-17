from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row

from ..db import pool


_CONTINUE_LEARNING_COLUMNS = """
    user_id,
    course_id,
    lesson_id,
    last_opened_at,
    update_source,
    created_at,
    updated_at
"""


async def upsert_learner_continue_learning_state(
    *,
    user_id: str,
    course_id: str,
    lesson_id: str,
    conn: Any | None = None,
) -> dict[str, Any]:
    query = f"""
        with server_time as (
            select clock_timestamp() as authored_at
        )
        insert into app.learner_continue_learning_state (
            user_id,
            course_id,
            lesson_id,
            last_opened_at,
            update_source,
            updated_at
        )
        select
            %s::uuid,
            %s::uuid,
            %s::uuid,
            server_time.authored_at,
            'lesson_view_open',
            server_time.authored_at
        from server_time
        on conflict (user_id) do update
        set
            course_id = excluded.course_id,
            lesson_id = excluded.lesson_id,
            last_opened_at = excluded.last_opened_at,
            update_source = excluded.update_source,
            updated_at = excluded.updated_at
        returning
            {_CONTINUE_LEARNING_COLUMNS}
    """

    async def _execute(active_conn: Any) -> dict[str, Any]:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (user_id, course_id, lesson_id))
            row = await cur.fetchone()
        if row is None:
            raise RuntimeError("continue learning state upsert did not return a row")
        return dict(row)

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        row = await _execute(active_conn)
        await active_conn.commit()
        return row


async def get_learner_continue_learning_state(
    *,
    user_id: str,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    query = f"""
        select
            {_CONTINUE_LEARNING_COLUMNS}
        from app.learner_continue_learning_state
        where user_id = %s::uuid
        limit 1
    """

    async def _execute(active_conn: Any) -> dict[str, Any] | None:
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (user_id,))
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    if conn is not None:
        return await _execute(conn)

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        return await _execute(active_conn)


__all__ = [
    "get_learner_continue_learning_state",
    "upsert_learner_continue_learning_state",
]
