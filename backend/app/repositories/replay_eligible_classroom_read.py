
from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row

from ..db import pool


Row = dict[str, Any]


_REPLAY_IDENTITY_SELECT = """
    select
      replay.id::text           as replay_id,
      replay.gathering_id::text as gathering_id,
      replay.entity_state       as entity_state
    from app.gathering_replays as replay
    where replay.id = %s::uuid
"""

_ACTIVE_DEFINITION_AND_RESOLUTION_SELECT = """
    select
      definition.id::text          as audience_definition_id,
      definition.definition_status as definition_status,
      resolution.id::text          as resolution_id,
      resolution.resolution_status as resolution_status
    from app.gathering_audience_definitions as definition
    left join app.gathering_audience_resolutions as resolution
      on resolution.audience_definition_id = definition.id
    where definition.gathering_id = %s::uuid
      and definition.definition_status = 'active'
    limit 1
"""

# `unique (gathering_id)` on the definitions relation makes `limit 1` the
# key speaking rather than an arbitrary pick, and `unique
# (audience_definition_id)` on the resolutions relation means the left join
# yields at most one row.

_ELIGIBLE_LEARNER_SET_SELECT = """
    select
      learner.learner_subject_id::text as learner_subject_id
    from app.gathering_audience_resolution_learners as learner
    where learner.resolution_id = %s::uuid
      and learner.eligibility_state = 'eligible'
    order by learner.learner_subject_id
"""

_ELIGIBLE_CLASSROOM_SET_SELECT = """
    select
      classroom.classroom_id::text as classroom_id
    from app.gathering_audience_resolution_classrooms as classroom
    where classroom.resolution_id = %s::uuid
      and classroom.eligibility_state = 'eligible'
    order by classroom.classroom_id
"""


async def _fetchall(conn: Any, query: str, params: tuple[Any, ...]) -> list[Row]:
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, params)
        return [dict(row) for row in await cur.fetchall()]


async def _fetchone(conn: Any, query: str, params: tuple[Any, ...]) -> Row | None:
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, params)
        row = await cur.fetchone()
    return dict(row) if row is not None else None


async def _one(query: str, params: tuple[Any, ...], conn: Any | None) -> Row | None:
    if conn is not None:
        return await _fetchone(conn, query, params)
    async with pool.connection() as owned:  # type: ignore[attr-defined]
        return await _fetchone(owned, query, params)


async def _all(query: str, params: tuple[Any, ...], conn: Any | None) -> list[Row]:
    if conn is not None:
        return await _fetchall(conn, query, params)
    async with pool.connection() as owned:  # type: ignore[attr-defined]
        return await _fetchall(owned, query, params)


class PostgresReplayEligibleClassroomReadRepository:
    """The port's four members, and nothing else."""

    async def load_replay_identity(
        self, *, replay_id: str, conn: Any | None = None
    ) -> Row | None:
        return await _one(_REPLAY_IDENTITY_SELECT, (replay_id,), conn)

    async def load_active_definition_and_resolution(
        self, *, gathering_id: str, conn: Any | None = None
    ) -> Row | None:
        return await _one(
            _ACTIVE_DEFINITION_AND_RESOLUTION_SELECT, (gathering_id,), conn
        )

    async def load_eligible_learner_set(
        self, *, resolution_id: str, conn: Any | None = None
    ) -> list[Row]:
        return await _all(_ELIGIBLE_LEARNER_SET_SELECT, (resolution_id,), conn)

    async def load_eligible_classroom_set(
        self, *, resolution_id: str, conn: Any | None = None
    ) -> list[Row]:
        return await _all(_ELIGIBLE_CLASSROOM_SET_SELECT, (resolution_id,), conn)


__all__ = [
    "PostgresReplayEligibleClassroomReadRepository",
    "Row",
]
