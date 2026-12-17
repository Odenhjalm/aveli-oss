
from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row


Row = dict[str, Any]

# The only resolution status that supports a positive answer.  The substrate
# constrains the column to `current | blocked | stale | unavailable`
# (`V2_0115:52`); the other three each fail closed under §4.3 and carry their
# own reason.
USABLE_RESOLUTION_STATUS = "current"

# The one Replay state that permits object visibility, per the contract's
# composition diagram (`:376-399`).  Restated here for type narrowing only; the
# substrate's own CHECK constraint is what enforces the vocabulary.
VISIBLE_REPLAY_STATE = "published"


_AUDIENCE_CONTEXT_SELECT = """
    select
      gathering.id::text as gathering_id,
      audience.id::text as audience_definition_id,
      audience.audience_type,
      audience.definition_status
    from app.gatherings as gathering
    join app.gathering_audience_definitions as audience
      on audience.gathering_id = gathering.id
     and audience.definition_status = 'active'
    where gathering.id = %s::uuid
    limit 1
"""

_CURRENT_RESOLUTION_SELECT = """
    select
      resolution.id::text as resolution_id,
      resolution.gathering_id::text as gathering_id,
      resolution.audience_definition_id::text as audience_definition_id,
      resolution.resolution_status,
      resolution.eligible_classroom_count,
      resolution.eligible_learner_count,
      resolution.failure_code,
      resolution.stale_at,
      resolution.resolved_at
    from app.gathering_audience_resolutions as resolution
    where resolution.audience_definition_id = %s::uuid
    limit 1
"""


_SUBJECT_ELIGIBILITY_SELECT = """
    select
      learner.learner_subject_id::text as learner_subject_id,
      learner.eligibility_state,
      learner.reason_code,
      learner.source_authority
    from app.gathering_audience_resolution_learners as learner
    where learner.resolution_id = %s::uuid
      and learner.learner_subject_id = %s::uuid
    limit 1
"""

# A point lookup on `unique (resolution_id, learner_subject_id)`
# (`V2_0115:163-164`).  Absence of a row is the determinate negative §4.4
# requires: both output relations CHECK `eligibility_state = 'eligible'`
# (`V2_0115:137`, `:187`), so an "ineligible" row cannot exist and absence is
# the only way the substrate expresses one.

_ELIGIBLE_CLASSROOMS_SELECT = """
    select
      classroom.classroom_id::text as classroom_id,
      classroom.eligibility_state,
      classroom.reason_code,
      classroom.source_authority
    from app.gathering_audience_resolution_classrooms as classroom
    where classroom.resolution_id = %s::uuid
    order by classroom.classroom_id asc
"""

_REPLAY_PROJECTION_FACTS_SELECT = """
    select
      replay.id::text as replay_id,
      replay.gathering_id::text as gathering_id,
      replay.entity_state,
      replay.authority_version
    from app.gathering_replays as replay
    where replay.gathering_id = %s::uuid
    limit 1
"""

# No `for update`.  `gathering_replays_gathering_key unique (gathering_id)`
# (`V2_0150:178`) makes this a point lookup, and a read that decides nothing has
# no business holding a write lock on Replay Authority's row.


async def _fetchone(conn: Any, query: str, params: tuple[Any, ...]) -> Row | None:
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, params)
        row = await cur.fetchone()
    return dict(row) if row is not None else None


async def _fetchall(conn: Any, query: str, params: tuple[Any, ...]) -> list[Row]:
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, params)
        return [dict(row) for row in await cur.fetchall()]


def _require_text(value: Any, reason: str) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise ValueError(reason)
    return normalized


# --------------------------------------------------------------------------
# The port members
# --------------------------------------------------------------------------


async def load_audience_context(
    *, gathering_id: str, conn: Any, **_: Any
) -> Row | None:
    """The Gathering's *active* audience definition, or ``None``.

    Kept separate from :func:`load_current_resolution` on requirement 4's
    demand.  A join of the two returns no row for both "no active definition"
    and "definition exists, no resolution", and requirement 4 needs those two to
    carry different reasons.  The separation is the requirement's, not a
    preference.
    """

    gathering_id = _require_text(gathering_id, "audience_read_gathering_identity_missing")
    return await _fetchone(conn, _AUDIENCE_CONTEXT_SELECT, (gathering_id,))


async def load_current_resolution(
    *, audience_definition_id: str, conn: Any, **_: Any
) -> Row | None:

    audience_definition_id = _require_text(
        audience_definition_id, "audience_read_definition_identity_missing"
    )
    return await _fetchone(
        conn, _CURRENT_RESOLUTION_SELECT, (audience_definition_id,)
    )


async def load_subject_eligibility(
    *, resolution_id: str, subject_id: str, conn: Any, **_: Any
) -> Row:
    """One subject's eligibility under one resolution, with its Classrooms.

    Returns a mapping with ``learner`` (the row, or ``None``) and
    ``eligible_classrooms`` (the list, possibly empty).  ``None`` for the
    learner is a determinate negative, not a missing input: the substrate
    cannot hold an "ineligible" row, so absence is how it says no.
    """

    resolution_id = _require_text(resolution_id, "audience_read_resolution_identity_missing")
    subject_id = _require_text(subject_id, "audience_read_subject_identity_missing")
    return {
        "learner": await _fetchone(
            conn, _SUBJECT_ELIGIBILITY_SELECT, (resolution_id, subject_id)
        ),
        "eligible_classrooms": await _fetchall(
            conn, _ELIGIBLE_CLASSROOMS_SELECT, (resolution_id,)
        ),
    }


async def load_replay_projection_facts(
    *, gathering_id: str, conn: Any, **_: Any
) -> Row | None:

    gathering_id = _require_text(gathering_id, "audience_read_gathering_identity_missing")
    return await _fetchone(conn, _REPLAY_PROJECTION_FACTS_SELECT, (gathering_id,))


class PostgresAudienceEligibilityReadRepository:

    def __getattr__(self, name: str) -> Any:
        try:
            return globals()[name]
        except KeyError as exc:  # pragma: no cover - defensive
            raise AttributeError(name) from exc


__all__ = [
    "PostgresAudienceEligibilityReadRepository",
    "USABLE_RESOLUTION_STATUS",
    "VISIBLE_REPLAY_STATE",
    "load_audience_context",
    "load_current_resolution",
    "load_replay_projection_facts",
    "load_subject_eligibility",
]
