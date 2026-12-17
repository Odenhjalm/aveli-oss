
from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row

from ..db import pool


Row = dict[str, Any]


PUBLISHED_EVENT_TYPE = "publish"


_TEACHER_REPLAY_LIST_SELECT = """
    select
      replay.id::text                    as replay_id,
      replay.gathering_id::text          as gathering_id,
      replay.recording_artifact_id::text as recording_artifact_id,
      replay.entity_state,
      replay.authority_version,
      gathering.title                    as gathering_title,
      gathering.scheduled_start_at       as scheduled_start_at,
      metadata.safe_metadata             as replay_display_metadata,
      published.occurred_at              as published_at,
      -- REPRIS2: the two facts the amended surface needs and the old one did
      -- not. `accepted_source_duration_ms` says whether the auto-publication
      -- guard is what is holding this Replay back, and `replay.published_at`
      -- distinguishes "never published" from "was published and is not now".
      registration.accepted_source_duration_ms as accepted_source_duration_ms,
      replay.published_at                as first_published_at
    from app.classroom_schedules as schedule
    join app.classrooms as classroom
      on classroom.id = schedule.classroom_id
    join app.course_families as family
      on family.id = classroom.course_group_id
    join app.gatherings as gathering
      on gathering.id = schedule.id
    join app.gathering_replays as replay
      on replay.gathering_id = gathering.id
    -- LEFT, deliberately: a Replay whose Media carries no registration row is
    -- not silently dropped from the teacher's list. Its duration reads NULL
    -- and the surface treats it as not guard-held, which is the direction that
    -- shows the teacher something rather than nothing.
    left join app.gathering_recording_media_source_registrations as registration
      on registration.media_asset_id = replay.media_id
    left join lateral (
      select event.safe_metadata
      from app.gathering_replay_metadata_events as event
      where event.replay_id = replay.id
      order by event.event_sequence desc
      limit 1
    ) as metadata on true
    left join lateral (
      select event.occurred_at
      from app.gathering_replay_publication_events as event
      where event.replay_id = replay.id
        and event.event_type = %s
      order by event.event_sequence desc
      limit 1
    ) as published on true
    where schedule.classroom_id = %s::uuid
      and family.teacher_id = %s::uuid
      -- REPRIS2 (decision D3): the list is what learners see, plus the
      -- Replays the guard is holding back so the teacher can release them.
      -- Archived, removed and deleted Replays are not returned: the archive
      -- presentation is withdrawn and there is nothing on this surface for a
      -- teacher to do with them.
      --
      -- `reconciliation_required` IS returned, and that is not an exception to
      -- D3 but a debt to an earlier signed act. CG.11.6 Part A's gate binds
      -- that a parked Replay reaches the teacher's eyes, "so that a
      -- permanently deleted recording becomes the teacher's decision, never a
      -- silent park" (Beslut 6). Dropping it here would revoke that row
      -- without an act saying so.
      and (
        replay.entity_state in ('published', 'reconciliation_required')
        or (
          replay.entity_state = 'hidden'
          and replay.published_at is null
          and registration.accepted_source_duration_ms < %s
        )
      )
    order by gathering.scheduled_start_at desc, replay.id
"""



_GATHERING_ID_FOR_REPLAY_SELECT = """
    select
      replay.gathering_id::text as gathering_id,
      replay.id::text           as replay_id
    from app.gathering_replays as replay
    join app.gatherings as gathering
      on gathering.id = replay.gathering_id
    join app.classroom_schedules as schedule
      on schedule.id = gathering.id
    where replay.id = %s::uuid
      and schedule.classroom_id = %s::uuid
    limit 1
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


def _require_text(value: Any, reason: str) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise ValueError(reason)
    return normalized


# --------------------------------------------------------------------------
# The two read members
# --------------------------------------------------------------------------


async def list_teacher_replays(
    *,
    origin_classroom_id: str,
    teacher_subject_id: str,
    minimum_auto_publish_duration_ms: int,
    conn: Any | None = None,
) -> list[Row]:

    origin_classroom_id = _require_text(
        origin_classroom_id, "teacher_replay_origin_classroom_missing"
    )
    teacher_subject_id = _require_text(
        teacher_subject_id, "teacher_replay_teacher_identity_missing"
    )
    params = (
        PUBLISHED_EVENT_TYPE,
        origin_classroom_id,
        teacher_subject_id,
        int(minimum_auto_publish_duration_ms),
    )
    if conn is not None:
        return await _fetchall(conn, _TEACHER_REPLAY_LIST_SELECT, params)
    async with pool.connection() as owned:  # type: ignore[attr-defined]
        return await _fetchall(owned, _TEACHER_REPLAY_LIST_SELECT, params)


async def load_gathering_id_for_replay(
    *, replay_id: str, origin_classroom_id: str, conn: Any | None = None
) -> Row | None:
    """The Gathering one Replay belongs to, if it originates in this Classroom.

    ``None`` is the answer for an unknown Replay and for one whose Gathering
    originates elsewhere, and the two are deliberately the same answer: telling
    a teacher which of those it was would report the existence of a Replay in a
    Classroom they may not act on.
    """

    replay_id = _require_text(replay_id, "teacher_replay_identity_missing")
    origin_classroom_id = _require_text(
        origin_classroom_id, "teacher_replay_origin_classroom_missing"
    )
    params = (replay_id, origin_classroom_id)
    if conn is not None:
        return await _fetchone(conn, _GATHERING_ID_FOR_REPLAY_SELECT, params)
    async with pool.connection() as owned:  # type: ignore[attr-defined]
        return await _fetchone(owned, _GATHERING_ID_FOR_REPLAY_SELECT, params)


__all__ = [
    "PUBLISHED_EVENT_TYPE",
    "Row",
    "list_teacher_replays",
    "load_gathering_id_for_replay",
]
