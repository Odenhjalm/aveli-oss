"""CG.11.6 Part B read adapter — the learner surface's own two reads.

CG.11.5's port is consumed unchanged elsewhere; this adapter adds no member
to it (its exit gate pins the port by exact equality). Two reads and nothing
else: the published Replays whose CURRENT audience resolution names a
classroom, optionally narrowed to one exact Replay, and one Replay's media
presentation row. Only ``select``; no lock of any kind.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

_CANDIDATES_SQL = """
    select replay.id::text as replay_id,
           replay.gathering_id::text as gathering_id,
           replay.recording_artifact_id::text as recording_artifact_id,
           replay.media_id::text as media_id,
           gathering.title as gathering_title,
           coalesce(
             recording.active_at,
             recording.completed_at,
             gathering.scheduled_start_at
           ) as published_at
      from app.gathering_replays replay
      join app.gatherings gathering
        on gathering.id = replay.gathering_id
      -- REPRIS1: the join that carries the recording date. It adds no row and
      -- drops no row: `replay.recording_id` is `not null` and its foreign key
      -- `(recording_id, gathering_id)` targets the UNIQUE
      -- `gathering_recordings_id_gathering_key` under `on delete restrict`
      -- (`V2_0150:195-197`, `V2_0130:38`), so exactly one Recording matches
      -- every Replay.
      join app.gathering_recordings recording
        on recording.id = replay.recording_id
       and recording.gathering_id = replay.gathering_id
      join app.gathering_audience_resolutions res
        on res.gathering_id = replay.gathering_id
       and res.resolution_status = 'current'
      join app.gathering_audience_resolution_classrooms rc
        on rc.resolution_id = res.id
     where rc.classroom_id = %s::uuid
       and replay.entity_state = 'published'
       {replay_id_filter}

     -- the learner-visible date and the ordering. A lesson reaches learners
     -- dated by the time it was recorded, never by the time a replay row
     -- happened to be created — a recovered recording's row is created days
     -- after the gathering it remembers.
     --
     -- The chain is total and can never be null: `active_at` and
     -- `completed_at` are nullable on `app.gathering_recordings`, but
     -- `app.gatherings.scheduled_start_at` is `not null` (`V2_0114:14`), so
     -- the date pill always has a value and the item always renders.
     --
     -- P285's ordering property is preserved for the same reason it was
     -- stated: none of the three values is touched by any Replay state
     -- transition, so hide-and-republish still cannot reshuffle the
     -- classroom's memory. The ID tie-breaker makes the order total.
     order by coalesce(
                recording.active_at,
                recording.completed_at,
                gathering.scheduled_start_at
              ) desc,
              replay.id desc
"""

_CANDIDATE_COLUMNS = (
    "replay_id",
    "gathering_id",
    "recording_artifact_id",
    "media_id",
    "gathering_title",
    "published_at",
)

_MEDIA_SQL = """
    select media.state::text as media_state,
           media.media_type::text as media_type
      from app.media_assets media
     where media.id = %s::uuid
"""

_MEDIA_COLUMNS = ("media_state", "media_type")


def _as_mapping(row: Any, columns: tuple[str, ...]) -> dict[str, Any]:
    if isinstance(row, Mapping):
        return {key: row[key] for key in columns}
    return dict(zip(columns, row, strict=True))


async def _fetchall(query: str, params: tuple[Any, ...], conn: Any | None) -> list[Any]:
    if conn is not None:
        cursor = await conn.execute(query, params)
        return await cursor.fetchall()
    from ..db import pool

    async with pool.connection() as owned:
        cursor = await owned.execute(query, params)
        return await cursor.fetchall()


async def list_published_replays_for_classroom(
    *,
    classroom_id: str,
    replay_id: str | None = None,
    conn: Any | None = None,
) -> list[dict[str, Any]]:
    replay_id_filter = ""
    params: tuple[Any, ...] = (classroom_id,)
    if replay_id is not None:
        replay_id_filter = "and replay.id = %s::uuid"
        params = (classroom_id, replay_id)
    query = _CANDIDATES_SQL.format(replay_id_filter=replay_id_filter)
    rows = await _fetchall(query, params, conn)
    return [_as_mapping(row, _CANDIDATE_COLUMNS) for row in rows]


async def load_replay_media(
    *, media_id: str, conn: Any | None = None
) -> dict[str, Any] | None:
    rows = await _fetchall(_MEDIA_SQL, (media_id,), conn)
    if not rows:
        return None
    return _as_mapping(rows[0], _MEDIA_COLUMNS)


__all__ = ["list_published_replays_for_classroom", "load_replay_media"]
