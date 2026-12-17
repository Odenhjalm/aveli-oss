
from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row

from ..db import pool


LiveLessonClosureBasisRow = dict[str, Any]


# The session selection, character-for-character the ordering
# `shared_gathering_broadcast._SESSION_LATERAL` uses. It is duplicated rather
# than imported because that module's lateral is embedded in a `with candidates`
# CTE whose columns this read does not want, and because reaching into another
# repository's private constant would couple two reads that must stay
# independently readable. The duplication is load-bearing and is asserted: a
# test seeds a Gathering with several sessions and requires this read and the
# shared-broadcast basis to select the same one, so the closure act and the live
# projection cannot disagree about which session is the lesson's.
_SESSION_SELECTION = """
    left join lateral (
        select
            selected_session.id,
            selected_session.classroom_id,
            selected_session.lifecycle_status,
            selected_session.ended_at,
            selected_session.updated_at
        from app.classroom_sessions as selected_session
        where selected_session.schedule_id = gathering.id
        order by
            case selected_session.lifecycle_status
                when 'live' then 0
                when 'scheduled' then 1
                when 'draft' then 2
                when 'ended' then 3
                when 'cancelled' then 4
                else 5
            end,
            selected_session.updated_at desc,
            selected_session.id desc
        limit 1
    ) as session_row on true
"""


async def get_closure_basis_by_gathering_id(
    gathering_id: str,
    *,
    conn: Any | None = None,
) -> LiveLessonClosureBasisRow | None:
    query = f"""
        select
            gathering.id::text as gathering_id,
            session_row.id::text as session_id,
            session_row.classroom_id::text as originating_classroom_id,
            session_row.lifecycle_status::text as session_lifecycle_status,
            session_row.ended_at as session_ended_at
          from app.gatherings as gathering
          {_SESSION_SELECTION}
         where gathering.id = %s::uuid
         limit 1
    """
    return await _fetch_one(query, (gathering_id,), conn=conn)


async def get_removal_state_by_gathering_id(
    gathering_id: str,
    *,
    conn: Any | None = None,
) -> LiveLessonClosureBasisRow | None:
    query = """
        select
            conversation.id::text as conversation_id,
            conversation.gathering_id::text as gathering_id,
            conversation.contents_cleared_at as contents_cleared_at
          from app.gathering_conversations as conversation
         where conversation.gathering_id = %s::uuid
         limit 1
    """
    return await _fetch_one(query, (gathering_id,), conn=conn)


async def _fetch_one(
    query: str,
    params: tuple[Any, ...],
    *,
    conn: Any | None,
) -> LiveLessonClosureBasisRow | None:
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
