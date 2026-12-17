
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from ..gathering_replay_entry import CANONICAL_GATHERING_REPLAY_ENTRY


# ---------------------------------------------------------------------------
# Reason codes.  This phase's own prefix; no string is shared with CG.11.4's
# `replay_projection_`-prefixed set, and requirement 8 pins the disjunction.
# ---------------------------------------------------------------------------

REASON_PROJECTED = "replay_eligible_classroom_projected"
REASON_DISABLED = "replay_eligible_classroom_projection_disabled"
REASON_REPLAY_ABSENT = "replay_eligible_classroom_replay_absent"
REASON_REPLAY_NOT_PUBLISHED = "replay_eligible_classroom_replay_not_published"
REASON_NO_ACTIVE_DEFINITION = "replay_eligible_classroom_no_active_definition"
REASON_RESOLUTION_MISSING = "replay_eligible_classroom_resolution_missing"
REASON_RESOLUTION_BLOCKED = "replay_eligible_classroom_resolution_blocked"
REASON_RESOLUTION_STALE = "replay_eligible_classroom_resolution_stale"
REASON_RESOLUTION_UNAVAILABLE = "replay_eligible_classroom_resolution_unavailable"

_NON_CURRENT_RESOLUTION_REASONS: dict[str, str] = {
    "blocked": REASON_RESOLUTION_BLOCKED,
    "stale": REASON_RESOLUTION_STALE,
    "unavailable": REASON_RESOLUTION_UNAVAILABLE,
}

ALL_REASON_CODES: tuple[str, ...] = (
    REASON_PROJECTED,
    REASON_DISABLED,
    REASON_REPLAY_ABSENT,
    REASON_REPLAY_NOT_PUBLISHED,
    REASON_NO_ACTIVE_DEFINITION,
    REASON_RESOLUTION_MISSING,
    REASON_RESOLUTION_BLOCKED,
    REASON_RESOLUTION_STALE,
    REASON_RESOLUTION_UNAVAILABLE,
)


class ReplayEligibleClassroomReadPortUnboundError(RuntimeError):
    """No read port was supplied.  Named rather than defaulted, per §4.1."""

    def __init__(self) -> None:
        super().__init__("replay_eligible_classroom_read_port_unbound")


# ---------------------------------------------------------------------------
# The answer type.  One Replay identity, no Media field, never stored.
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ReplayEligibleLearner:
    """One learner's single answer for one Replay — §4.3 limb 1.

    ``eligible_classroom_ids`` is the resolution's eligible Classroom set,
    carried as metadata: the substrate keys learners on
    ``(resolution_id, learner_subject_id)`` with no Classroom in the key, and
    no attribution is invented here.
    """

    learner_subject_id: str
    eligible_classroom_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ReplayEligibleClassroomProjection:
    """The unstored answer.  Exactly one Replay identity; nothing deliverable.

    Deliberately not the Classroom product schema: §9.4 records that that
    schema has no language for eligibility without delivery, and §8.4 assigns
    the surface to the phase that owns delivery.
    """

    replay_id: str
    gathering_id: str | None
    projected: bool
    reason_code: str
    eligible_learners: tuple[ReplayEligibleLearner, ...]


def _refusal(replay_id: str, gathering_id: str | None, reason: str) -> ReplayEligibleClassroomProjection:
    return ReplayEligibleClassroomProjection(
        replay_id=replay_id,
        gathering_id=gathering_id,
        projected=False,
        reason_code=reason,
        eligible_learners=(),
    )


# ---------------------------------------------------------------------------
# The read port.  Reading members only; the adapter lives in
# `replay_eligible_classroom_read` and is never imported here.
# ---------------------------------------------------------------------------


class BackendReplayEligibleClassroomReadPort(Protocol):
    async def load_replay_identity(
        self, *, replay_id: str, conn: Any | None = None
    ) -> dict[str, Any] | None: ...

    async def load_active_definition_and_resolution(
        self, *, gathering_id: str, conn: Any | None = None
    ) -> dict[str, Any] | None: ...

    async def load_eligible_learner_set(
        self, *, resolution_id: str, conn: Any | None = None
    ) -> list[dict[str, Any]]: ...

    async def load_eligible_classroom_set(
        self, *, resolution_id: str, conn: Any | None = None
    ) -> list[dict[str, Any]]: ...


def _projection_enabled() -> bool:
    return bool(CANONICAL_GATHERING_REPLAY_ENTRY.projection_enabled)


# ---------------------------------------------------------------------------
# The composition.  Replay conditions first, as control flow: every Audience
# read sits below the early returns, so none is reachable until they pass.
# ---------------------------------------------------------------------------


async def compose_replay_eligible_classroom_projection(
    *,
    replay_id: str,
    read: BackendReplayEligibleClassroomReadPort | None = None,
    conn: Any | None = None,
) -> ReplayEligibleClassroomProjection:
    """One Replay in, one unstored answer out, nothing written on any path."""

    if not _projection_enabled():
        return _refusal(replay_id, None, REASON_DISABLED)

    if read is None:
        raise ReplayEligibleClassroomReadPortUnboundError()

    identity = await read.load_replay_identity(replay_id=replay_id, conn=conn)
    if identity is None:
        return _refusal(replay_id, None, REASON_REPLAY_ABSENT)
    gathering_id = str(identity["gathering_id"])
    if str(identity["entity_state"]) != "published":
        return _refusal(replay_id, gathering_id, REASON_REPLAY_NOT_PUBLISHED)

    audience = await read.load_active_definition_and_resolution(
        gathering_id=gathering_id, conn=conn
    )
    if audience is None:
        return _refusal(replay_id, gathering_id, REASON_NO_ACTIVE_DEFINITION)
    resolution_id = audience.get("resolution_id")
    if resolution_id is None:
        return _refusal(replay_id, gathering_id, REASON_RESOLUTION_MISSING)
    resolution_status = str(audience.get("resolution_status") or "")
    if resolution_status != "current":
        reason = _NON_CURRENT_RESOLUTION_REASONS.get(
            resolution_status, REASON_RESOLUTION_MISSING
        )
        return _refusal(replay_id, gathering_id, reason)

    classrooms = await read.load_eligible_classroom_set(
        resolution_id=str(resolution_id), conn=conn
    )
    classroom_ids = tuple(str(row["classroom_id"]) for row in classrooms)

    learners = await read.load_eligible_learner_set(
        resolution_id=str(resolution_id), conn=conn
    )
    deduplicated: dict[str, ReplayEligibleLearner] = {}
    for row in learners:
        subject = str(row["learner_subject_id"])
        if subject not in deduplicated:
            deduplicated[subject] = ReplayEligibleLearner(
                learner_subject_id=subject,
                eligible_classroom_ids=classroom_ids,
            )

    return ReplayEligibleClassroomProjection(
        replay_id=replay_id,
        gathering_id=gathering_id,
        projected=True,
        reason_code=REASON_PROJECTED,
        eligible_learners=tuple(deduplicated.values()),
    )


__all__ = [
    "ALL_REASON_CODES",
    "BackendReplayEligibleClassroomReadPort",
    "ReplayEligibleClassroomProjection",
    "ReplayEligibleClassroomReadPortUnboundError",
    "ReplayEligibleLearner",
    "compose_replay_eligible_classroom_projection",
]
