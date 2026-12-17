"""Read-only Replay creation basis for CG.11.1.

One query, keyed by ``gathering_id``, that assembles every fact the Replay
creation gate evaluates.  It reads Gathering, Recording, Artifact and Media
truth; it owns none of them and writes nothing.

The join is built here rather than by extending Media's ``_MEDIA_SELECT``
because Replay reading inside the Media repository would blur exactly the
ownership boundary the Replay and Media authority contracts hold apart.
"""

from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row


ReplayCreationBasisRow = dict[str, Any]


# Every column the creation gate evaluates, assembled from the four upstream
# owners.  Media and its source registration carry the Artifact/Recording
# lineage that Canonical Media Authority already accepted, so the promotion
# facts are read from the registration rather than re-derived.
_REPLAY_CREATION_BASIS_SELECT = """
    select
      gathering.id::text as gathering_id,
      gathering.lifecycle_status as gathering_lifecycle_status,

      recording.id::text as recording_id,
      recording.lifecycle_state as recording_state,
      recording.authority_version as recording_authority_version,

      artifact.id::text as recording_artifact_id,
      artifact.lifecycle_state as artifact_state,
      artifact.promotion_ready_version as artifact_promotion_ready_version,
      artifact.unresolved_conflict as artifact_unresolved_conflict,

      media.id::text as media_id,
      media.state::text as media_state,

      registration.artifact_id::text as registration_artifact_id,
      registration.gathering_id::text as registration_gathering_id,
      registration.recording_id::text as registration_recording_id,
      registration.completed_recording_version,
      registration.promotion_ready_version,
      registration.output_descriptor_id::text as output_descriptor_id,

      request.request_state as promotion_request_state,
      request.promotion_readiness_decision_outcome,

      intake.intake_result,
      intake.unresolved_conflict as intake_unresolved_conflict
    from app.gatherings gathering
    join app.gathering_recordings recording
      on recording.gathering_id = gathering.id
    join app.gathering_recording_artifacts artifact
      on artifact.gathering_id = gathering.id
     and artifact.recording_id = recording.id
    join app.gathering_recording_media_source_registrations registration
      on registration.artifact_id = artifact.id
     and registration.gathering_id = gathering.id
     and registration.recording_id = recording.id
    join app.media_assets media
      on media.id = registration.media_asset_id
    join app.gathering_recording_media_intakes intake
      on intake.id = registration.intake_id
     and intake.media_asset_id = media.id
    join app.gathering_recording_artifact_media_promotion_requests request
      on request.id = intake.promotion_request_id
    where gathering.id = %s::uuid
      and media.purpose::text = 'classroom_recording_artifact'
    -- CG.11.2 §8.4: "The `for update of` lock in `gathering_replays.py` takes
    -- `gathering, recording, artifact, media` but not `request, intake`. This
    -- becomes materially load-bearing at CG.11.2 ... the lock gap can still
    -- admit a basis read whose promotion-request or intake facts move
    -- underneath it. CG.11.2 should either extend the lock to those two
    -- relations or record ... why the unique constraint alone is sufficient."
    --

    -- `app.gathering_replays (gathering_id)` refuses a *second* identity; it
    -- cannot refuse a *wrong first* one.  Creation-gate point 4
    -- (`gathering_replay_service.py:272-278`) reads
    -- `promotion_request_state`, `promotion_readiness_decision_outcome` and
    -- `intake_result`, and those three came only from `request` and `intake` --
    -- the one gate point whose every input was unlocked.  A concurrent Media
    -- transaction could move `intake_result` away from `accepted` between this
    -- read and acceptance, and Replay would bind an immutable, permanent
    -- identity to a premise that no longer held.
    for update of gathering, recording, artifact, media, request, intake
    limit 1
"""


_REPLAY_IDENTITY_PRESENCE_SELECT = """
    select entity_state
    from app.gathering_replays
    where gathering_id = %s::uuid
"""


async def _replay_identity_presence(
    *, gathering_id: str, conn: Any
) -> dict[str, bool]:

    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(_REPLAY_IDENTITY_PRESENCE_SELECT, (gathering_id,))
        row = await cur.fetchone()
    if row is None:
        return {"replay_identity_exists": False, "replay_tombstone_exists": False}
    deleted = str(row["entity_state"]) == "deleted"
    return {
        "replay_identity_exists": not deleted,
        "replay_tombstone_exists": deleted,
    }


async def load_replay_creation_basis_for_update(
    *,
    gathering_id: str,
    conn: Any,
) -> ReplayCreationBasisRow | None:
    """Load every creation-gate fact for one Gathering, locked for update.

    Read-only with respect to domain truth: the row lock exists so the gate
    cannot be evaluated against facts that move underneath it, not to mutate
    anything here.
    """

    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(_REPLAY_CREATION_BASIS_SELECT, (gathering_id,))
        row = await cur.fetchone()
    if row is None:
        return None
    basis = dict(row)
    basis.update(
        await _replay_identity_presence(gathering_id=gathering_id, conn=conn)
    )
    return basis


__all__ = [
    "ReplayCreationBasisRow",
    "load_replay_creation_basis_for_update",
]
