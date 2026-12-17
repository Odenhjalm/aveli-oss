
from __future__ import annotations

from typing import Any, Mapping

from .. import schemas
from ..repositories import teacher_replay_preparation_read as preparation_read


# --------------------------------------------------------------------------
# The state sets, read from the owning services rather than restated.
#
# Importing them would couple this phase to two authorities' modules for no
# gain; they are enumerated here and a test proves the sets identical to
# `LEGAL_ARTIFACT_STATES` and `LEGAL_MEDIA_STATES`, so drift is caught by the
# suite rather than by a teacher.
# --------------------------------------------------------------------------

ARTIFACT_PENDING_STATES = frozenset(
    {
        "validation_pending",
        "review_pending",
        "moderation_pending",
        "retention_pending",
    }
)

# §4.2's last row, as APPENDIX P279C measured it against source.  `retained_only`
# was missing from the charter's own enumeration and is here: it is where all
# three `*_rejected` states go next, and its only exit is `deleted`.
ARTIFACT_DEAD_END_STATES = frozenset(
    {
        "validation_rejected",
        "review_rejected",
        "moderation_rejected",
        "retained_only",
        "reconciliation_required",
        "deleted",
    }
)

MEDIA_WORKING_STATES = frozenset({"ingesting", "processing", "validating"})

MEDIA_DEAD_END_STATES = frozenset({"failed", "reconciliation_required", "deleted"})


_SILENT_RECORDING_SPEAKS = "classroom.replay.preparation.recording_speaks"
_SILENT_REPLAY_EXISTS = "classroom.replay.preparation.replay_exists"
_PROCESSING = "classroom.replay.preparation.processing"
_PENDING = "classroom.replay.preparation.pending"
_FAILED = "classroom.replay.preparation.failed"
_FAILED_UNKNOWN = "classroom.replay.preparation.failed_unknown_state"


_WORDS: dict[str, tuple[str, str]] = {
    _PROCESSING: (
        "Återblicken förbereds",
        "Inspelningen är klar och klassrummet arbetar vidare med den. "
        "Det brukar ta en stund.",
    ),
    _PENDING: (
        "Återblicken är strax klar",
        "Materialet är färdigt. Klassrummet gör återblicken inom kort.",
    ),
    _FAILED: (
        "Återblicken kunde inte bli klar",
        "Inspelningen blev klar, men klassrummet kunde inte göra den till en "
        "återblick.",
    ),
    _FAILED_UNKNOWN: (
        "Återblicken kunde inte bli klar",
        "Inspelningen blev klar, men klassrummet kan inte följa den vidare.",
    ),
}


def _silent(reason_code: str) -> schemas.StudioTeacherReplayPreparationProjection:
    return schemas.StudioTeacherReplayPreparationProjection(
        state="silent", reason_code=reason_code
    )


def _speaking(
    state: str, reason_code: str
) -> schemas.StudioTeacherReplayPreparationProjection:
    label, detail = _WORDS[reason_code]
    return schemas.StudioTeacherReplayPreparationProjection(
        state=state,  # type: ignore[arg-type]
        reason_code=reason_code,
        label=label,
        detail=detail,
    )


def _text(value: Any) -> str:
    return str(value or "").strip()


def project_preparation(
    basis: Mapping[str, Any] | None,
) -> schemas.StudioTeacherReplayPreparationProjection:
    """§4.2's word table, total over every state the chain can hold.

    No row at all — an unknown Gathering, one without a Recording, or one
    belonging to another course family — is step 1's silence: this phase has
    nothing to say about a recording it cannot see.
    """

    if basis is None:
        return _silent(_SILENT_RECORDING_SPEAKS)

    recording_state = _text(basis.get("recording_state"))
    artifact_state = _text(basis.get("artifact_state"))
    media_state = _text(basis.get("media_state"))
    replay_exists = bool(basis.get("replay_exists"))

    if recording_state != "completed":
        return _silent(_SILENT_RECORDING_SPEAKS)

    # Step 5 — CG.11.3-T's words own the surface from here.  Ahead of the
    # failure row on purpose: a Replay that exists is the end of this phase's
    # stretch whatever happened along the way.
    if replay_exists:
        return _silent(_SILENT_REPLAY_EXISTS)

    # §4.2's last row, opened by APPENDIX P279C.  Ahead of steps 2-4 because a
    # rejected artifact is also "not promotion_ready", and answering
    # `processing` there is exactly the false calm this phase exists to end.
    if artifact_state in ARTIFACT_DEAD_END_STATES:
        return _speaking("preparation_failed", _FAILED)
    if media_state in MEDIA_DEAD_END_STATES:
        return _speaking("preparation_failed", _FAILED)

    # Step 2 — artifact absent, or still being decided.
    if not artifact_state or artifact_state in ARTIFACT_PENDING_STATES:
        return _speaking("processing", _PROCESSING)

    if artifact_state == "promotion_ready":
        # Step 3 — Media absent, or still working.
        if not media_state or media_state in MEDIA_WORKING_STATES:
            return _speaking("processing", _PROCESSING)
        if media_state == "ready":
            return _speaking("pending", _PENDING)

    # Unreachable over the enumerations above, and a test proves it.  If the
    # substrate ever grows a state this phase does not know, the fail-closed
    # answer is the one that does not claim progress: a preparation this phase
    # cannot follow is one it cannot promise will finish.
    return _speaking("preparation_failed", _FAILED_UNKNOWN)


async def read_preparation(
    *,
    origin_classroom_id: str,
    gathering_id: str,
    teacher_subject_id: str,
    conn: Any | None = None,
) -> schemas.StudioTeacherReplayPreparationResponse:
    """One read, one word.  Nothing is written on any path."""

    basis = await preparation_read.load_preparation_basis(
        origin_classroom_id=origin_classroom_id,
        gathering_id=gathering_id,
        teacher_subject_id=teacher_subject_id,
        conn=conn,
    )
    return schemas.StudioTeacherReplayPreparationResponse(
        preparation=project_preparation(basis)
    )


__all__ = [
    "ARTIFACT_DEAD_END_STATES",
    "ARTIFACT_PENDING_STATES",
    "MEDIA_DEAD_END_STATES",
    "MEDIA_WORKING_STATES",
    "project_preparation",
    "read_preparation",
]
