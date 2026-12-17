
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol


# The only resolution status that supports a positive answer.  The substrate
# constrains the column to `current | blocked | stale | unavailable`
# (`V2_0115:52`).
USABLE_RESOLUTION_STATUS = "current"

# The one Replay state that permits object visibility (`contract:376-381`).
VISIBLE_REPLAY_STATE = "published"

# Every reason this composition can return, and each is distinct from every
# other.  Deliberately disjoint from the publication gate's six reason codes:
# §11 requirement 10 holds that gate to exactly six conditions, and reusing one
# of its codes here would make a reader think eligibility had entered it.
REASON_REPLAY_ABSENT = "replay_projection_replay_absent"
REASON_REPLAY_NOT_PUBLISHED = "replay_projection_replay_not_published"
REASON_NO_ACTIVE_AUDIENCE_DEFINITION = "replay_projection_no_active_audience_definition"
REASON_NO_RESOLUTION = "replay_projection_no_current_resolution"
REASON_RESOLUTION_NOT_CURRENT = "replay_projection_resolution_not_current"
REASON_SUBJECT_NOT_ELIGIBLE = "replay_projection_subject_not_in_eligible_set"
REASON_NO_ELIGIBLE_CLASSROOM = "replay_projection_no_eligible_classroom"
REASON_ELIGIBLE = "replay_projection_eligible"


class GatheringReplayAudienceCompositionError(RuntimeError):
    pass


class ReplayAudienceCompositionUnavailableError(
    GatheringReplayAudienceCompositionError
):
    pass


class ReplayAudienceCompositionConflictError(
    GatheringReplayAudienceCompositionError
):
    pass


class BackendAudienceEligibilityReadPort(Protocol):

    async def load_audience_context(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def load_current_resolution(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def load_subject_eligibility(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def load_replay_projection_facts(self, **kwargs: Any) -> Any: ...  # noqa: E704


@dataclass(frozen=True, slots=True)
class ReplayAudienceProjection:
    """One composed answer for one subject and one Replay.

    ``eligible`` is the answer; ``reason_code`` says why, on both the positive
    and the negative path.  A negative carries no less information than a
    positive: requirement 2 turns on the returned reason distinguishing a
    subject's absence from the eligible set from a resolution that could not be
    used at all.
    """

    gathering_id: str
    subject_id: str
    eligible: bool
    reason_code: str
    replay_id: str | None = None
    replay_entity_state: str | None = None
    resolution_id: str | None = None
    resolution_status: str | None = None
    eligible_classroom_ids: tuple[str, ...] = field(default_factory=tuple)


def _port(
    repository: BackendAudienceEligibilityReadPort | None,
) -> BackendAudienceEligibilityReadPort:

    if repository is None:
        raise ReplayAudienceCompositionUnavailableError(
            "replay_audience_read_port_unbound"
        )
    return repository


def _required_text(value: Any, reason: str) -> str:
    result = str(value or "").strip()
    if not result:
        raise ReplayAudienceCompositionConflictError(reason)
    return result


def _refused(
    *,
    gathering_id: str,
    subject_id: str,
    reason_code: str,
    replay: Mapping[str, Any] | None = None,
    resolution: Mapping[str, Any] | None = None,
) -> ReplayAudienceProjection:
    """A closed answer, carrying whatever was proven before it closed."""

    return ReplayAudienceProjection(
        gathering_id=gathering_id,
        subject_id=subject_id,
        eligible=False,
        reason_code=reason_code,
        replay_id=str(replay["replay_id"]) if replay else None,
        replay_entity_state=str(replay["entity_state"]) if replay else None,
        resolution_id=str(resolution["resolution_id"]) if resolution else None,
        resolution_status=(
            str(resolution["resolution_status"]) if resolution else None
        ),
    )


async def compose_subject_replay_projection(
    *,
    gathering_id: str,
    subject_id: str,
    conn: Any,
    repository: BackendAudienceEligibilityReadPort | None = None,
) -> ReplayAudienceProjection:

    port = _port(repository)
    gathering_id = _required_text(
        gathering_id, "replay_audience_gathering_identity_missing"
    )
    subject_id = _required_text(
        subject_id, "replay_audience_subject_identity_missing"
    )

    # --- Replay Authority's facts, first and alone -------------------------
    replay = await port.load_replay_projection_facts(
        gathering_id=gathering_id, conn=conn
    )
    if not isinstance(replay, Mapping):
        return _refused(
            gathering_id=gathering_id,
            subject_id=subject_id,
            reason_code=REASON_REPLAY_ABSENT,
        )
    if str(replay.get("entity_state") or "") != VISIBLE_REPLAY_STATE:
        return _refused(
            gathering_id=gathering_id,
            subject_id=subject_id,
            reason_code=REASON_REPLAY_NOT_PUBLISHED,
            replay=replay,
        )

    # --- Audience Resolution's facts, reachable only past both checks ------
    context = await port.load_audience_context(
        gathering_id=gathering_id, conn=conn
    )
    if not isinstance(context, Mapping):
        # No *active* definition.  Distinct from "a definition exists but its
        # resolution is unusable", which requirement 4 requires be separable —
        # and separable only because the context read filters on
        # `definition_status = 'active'` rather than keying on `gathering_id`.
        return _refused(
            gathering_id=gathering_id,
            subject_id=subject_id,
            reason_code=REASON_NO_ACTIVE_AUDIENCE_DEFINITION,
            replay=replay,
        )

    resolution = await port.load_current_resolution(
        audience_definition_id=str(context["audience_definition_id"]), conn=conn
    )
    if not isinstance(resolution, Mapping):
        return _refused(
            gathering_id=gathering_id,
            subject_id=subject_id,
            reason_code=REASON_NO_RESOLUTION,
            replay=replay,
        )
    if str(resolution.get("resolution_status") or "") != USABLE_RESOLUTION_STATUS:
        # `blocked`, `stale` and `unavailable` each fail closed and each carries
        # its own status in the answer, per §4.3.
        return _refused(
            gathering_id=gathering_id,
            subject_id=subject_id,
            reason_code=REASON_RESOLUTION_NOT_CURRENT,
            replay=replay,
            resolution=resolution,
        )

    eligibility = await port.load_subject_eligibility(
        resolution_id=str(resolution["resolution_id"]),
        subject_id=subject_id,
        conn=conn,
    )
    if not isinstance(eligibility, Mapping):
        raise ReplayAudienceCompositionConflictError(
            "replay_audience_eligibility_read_invalid"
        )

    learner = eligibility.get("learner")
    if not isinstance(learner, Mapping):
        # Absence is the determinate negative, not a missing input.  Both
        # output relations CHECK `eligibility_state = 'eligible'`
        # (`V2_0115:137`, `:187`), so no "ineligible" row can exist and absence
        # is the only way the substrate expresses one.
        return _refused(
            gathering_id=gathering_id,
            subject_id=subject_id,
            reason_code=REASON_SUBJECT_NOT_ELIGIBLE,
            replay=replay,
            resolution=resolution,
        )

    classrooms = tuple(
        str(row["classroom_id"])
        for row in eligibility.get("eligible_classrooms") or ()
        if isinstance(row, Mapping)
    )
    if not classrooms:
        # A learner eligible through no Classroom is not eligible: the
        # contract's third availability fact requires Audience Resolution to
        # prove "subject **and** Classroom eligibility" (`:405`), and this is
        # the half the learner row alone does not carry.
        return _refused(
            gathering_id=gathering_id,
            subject_id=subject_id,
            reason_code=REASON_NO_ELIGIBLE_CLASSROOM,
            replay=replay,
            resolution=resolution,
        )

    return ReplayAudienceProjection(
        gathering_id=gathering_id,
        subject_id=subject_id,
        eligible=True,
        reason_code=REASON_ELIGIBLE,
        replay_id=str(replay["replay_id"]),
        replay_entity_state=str(replay["entity_state"]),
        resolution_id=str(resolution["resolution_id"]),
        resolution_status=str(resolution["resolution_status"]),
        eligible_classroom_ids=classrooms,
    )


__all__ = [
    "BackendAudienceEligibilityReadPort",
    "GatheringReplayAudienceCompositionError",
    "REASON_ELIGIBLE",
    "REASON_NO_ACTIVE_AUDIENCE_DEFINITION",
    "REASON_NO_ELIGIBLE_CLASSROOM",
    "REASON_NO_RESOLUTION",
    "REASON_REPLAY_ABSENT",
    "REASON_REPLAY_NOT_PUBLISHED",
    "REASON_RESOLUTION_NOT_CURRENT",
    "REASON_SUBJECT_NOT_ELIGIBLE",
    "ReplayAudienceCompositionConflictError",
    "ReplayAudienceCompositionUnavailableError",
    "ReplayAudienceProjection",
    "USABLE_RESOLUTION_STATUS",
    "VISIBLE_REPLAY_STATE",
    "compose_subject_replay_projection",
]
