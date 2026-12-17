
from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row

from ..db import pool


Row = dict[str, Any]


_PREPARATION_SELECT = """
    select
      recording.lifecycle_state          as recording_state,
      artifact.lifecycle_state           as artifact_state,
      media.state::text                  as media_state,
      (replay.id is not null)            as replay_exists
    from app.classroom_schedules as schedule
    join app.classrooms as classroom
      on classroom.id = schedule.classroom_id
    join app.course_families as family
      on family.id = classroom.course_group_id
    join app.gatherings as gathering
      on gathering.id = schedule.id
    join app.gathering_recordings as recording
      on recording.gathering_id = gathering.id
    left join app.gathering_recording_artifacts as artifact
      on artifact.recording_id = recording.id
    left join app.gathering_recording_media_source_registrations as registration
      on registration.recording_id = recording.id
    left join app.media_assets as media
      on media.id = registration.media_asset_id
    left join app.gathering_replays as replay
      on replay.gathering_id = gathering.id
    where schedule.classroom_id = %s::uuid
      and gathering.id = %s::uuid
      and family.teacher_id = %s::uuid
"""

# `family.teacher_id` is in the predicate even though the caller has already
# passed the teacher access gate.  The two answer different questions: the gate
# decides *access* to the Classroom, this decides *which rows belong* to it and
# to that teacher.  A teacher of another course family therefore reads no row —
# and reads no other family's Artifact, registration or Media on any path,
# because the join order reaches them only through this predicate.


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


async def load_preparation_basis(
    *,
    origin_classroom_id: str,
    gathering_id: str,
    teacher_subject_id: str,
    conn: Any | None = None,
) -> Row | None:
    """The four facts the word table reads, for one Gathering of one teacher.

    ``None`` is the answer for an unknown Gathering, for one with no Recording,
    and for one belonging to another course family — deliberately the same
    answer, because telling a teacher which of those it was would report the
    existence of a lesson they may not read.
    """

    origin_classroom_id = _require_text(
        origin_classroom_id, "replay_preparation_origin_classroom_missing"
    )
    gathering_id = _require_text(
        gathering_id, "replay_preparation_gathering_missing"
    )
    teacher_subject_id = _require_text(
        teacher_subject_id, "replay_preparation_teacher_identity_missing"
    )
    params = (origin_classroom_id, gathering_id, teacher_subject_id)
    if conn is not None:
        return await _fetchone(conn, _PREPARATION_SELECT, params)
    async with pool.connection() as owned:  # type: ignore[attr-defined]
        return await _fetchone(owned, _PREPARATION_SELECT, params)


__all__ = ["Row", "load_preparation_basis"]
