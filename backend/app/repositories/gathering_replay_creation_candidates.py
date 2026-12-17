
from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from psycopg.rows import dict_row

from ..db import pool


CandidateRow = dict[str, Any]

RECORDING_MEDIA_PURPOSE = "classroom_recording_artifact"
READY_MEDIA_STATE = "ready"

REFUSED_ENVELOPE_STATES: tuple[str, ...] = ("rejected", "reconciliation_required")

DEFAULT_REJECTION_COOLDOWN_SECONDS = 3600


_CREATION_CANDIDATE_SELECT = """
    select
      registration.gathering_id::text as gathering_id,
      registration.recording_id::text as recording_id,
      registration.artifact_id::text as recording_artifact_id,
      media.id::text as media_id,
      media.state::text as media_state
    from app.gathering_recording_media_source_registrations registration
    join app.media_assets media
      on media.id = registration.media_asset_id
    left join app.gathering_replays replay
      on replay.gathering_id = registration.gathering_id
    where media.state::text = %s
      and media.purpose::text = %s
      -- The anti-join is the first selection rule: a Gathering that already
      -- carries an identity -- including a `deleted` tombstone, which is the
      -- same row -- is never a candidate again.
      and replay.id is null
      -- And the second: a Gathering whose most recent refusal is still inside
      -- the cooldown is not asked again yet.  The envelope is Replay
      -- Authority's own relation (`V2_0150:65`), the refusal was already
      -- committed there before the caller ever saw the error
      -- (`gathering_replay_service.py:436-442`), and both index orders exist --
      -- `unique (gathering_id, request_id)` (`:82-83`) and
      -- `(envelope_state, updated_at, id)` (`:920-921`).  Nothing is added here.
      --
      -- `now()` is transaction-start time while the envelope's `updated_at` is
      -- stamped `clock_timestamp()` by its guard (`:839`), so inside a long
      -- transaction this window errs slightly long.  That direction is the safe
      -- one: it delays a retry, it never admits one early.
      and not exists (
        select 1
        from app.gathering_replay_creation_envelopes envelope
        where envelope.gathering_id = registration.gathering_id
          and envelope.envelope_state = any(%s)
          and envelope.updated_at > now() - (%s::int * interval '1 second')
      )
    order by registration.gathering_id
    limit %s
"""


async def list_creation_candidates(
    *,
    limit: int,
    rejection_cooldown_seconds: int | None = None,
    conn: Any | None = None,
) -> list[CandidateRow]:
    """Gatherings whose Media is ready, which have no Replay identity, and whose
    most recent refusal has aged past the cooldown.

    ``rejection_cooldown_seconds`` defaults to
    ``DEFAULT_REJECTION_COOLDOWN_SECONDS``.  Zero disables the window and
    restores the unbounded re-selection this conjunct exists to bound; it is
    accepted so a caller can ask the question deliberately, not as a default.
    """

    bounded = max(1, int(limit))
    cooldown = (
        DEFAULT_REJECTION_COOLDOWN_SECONDS
        if rejection_cooldown_seconds is None
        else max(0, int(rejection_cooldown_seconds))
    )
    params: Sequence[Any] = (
        READY_MEDIA_STATE,
        RECORDING_MEDIA_PURPOSE,
        list(REFUSED_ENVELOPE_STATES),
        cooldown,
        bounded,
    )
    if conn is not None:
        return await _fetchall(conn, params)
    async with pool.connection() as owned:  # type: ignore[attr-defined]
        return await _fetchall(owned, params)


async def _fetchall(conn: Any, params: Sequence[Any]) -> list[CandidateRow]:
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(_CREATION_CANDIDATE_SELECT, tuple(params))
        return [dict(row) for row in await cur.fetchall()]


__all__ = [
    "DEFAULT_REJECTION_COOLDOWN_SECONDS",
    "REFUSED_ENVELOPE_STATES",
    "CandidateRow",
    "list_creation_candidates",
]
