
from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
import re
from typing import Any
from uuid import uuid4

from psycopg.rows import dict_row

from ..db import pool
from ..gathering_replay_entry import CANONICAL_GATHERING_REPLAY_ENTRY
from . import gathering_replays


Row = dict[str, Any]

# Read from the frozen entry registration rather than restated here.  The
# registration is the contract layer's single source for both values, and a
# second copy is exactly what
# `test_allowed_entry_consumers_exist_and_read_the_frozen_registration` forbids.
CARDINALITY_KEY = CANONICAL_GATHERING_REPLAY_ENTRY.cardinality_key
IMMUTABLE_LINEAGE_FIELDS = CANONICAL_GATHERING_REPLAY_ENTRY.immutable_lineage_requirements

REPLAY_CREATION_POLICY_VERSION = "replay_lifecycle_authority_v1"
ACCEPTED_CREATION_ENTITY_STATE = "hidden"
INITIAL_REPLAY_AUTHORITY_VERSION = 1

# The substrate's own reason_code check is `^[a-z0-9_.:,-]+$`.  A caller-supplied
# code that does not match is replaced rather than allowed to abort the
# transaction that was recording why something was refused.
_REASON = re.compile(r"^[a-z0-9_.:,-]+$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")

_ENVELOPE_RETURNING = """
  id::text as envelope_id,
  gathering_id::text as gathering_id,
  request_id,
  request_fingerprint,
  envelope_state,
  envelope_version,
  reason_code,
  replay_id::text as replay_id
"""


# --------------------------------------------------------------------------
# Connection ownership
# --------------------------------------------------------------------------


@asynccontextmanager
async def _postgres_transaction() -> AsyncIterator[Any]:

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            yield conn
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------


async def _fetchone(conn: Any, query: str, params: Sequence[Any] = ()) -> Row | None:
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(query, tuple(params))
        row = await cur.fetchone()
    return dict(row) if row is not None else None


def _safe_reason(value: Any, fallback: str) -> str | None:
    normalized = str(value or "").strip().lower()
    if not normalized:
        return None
    return normalized if _REASON.fullmatch(normalized) else fallback


def _require_fingerprint(value: Any) -> str:
    normalized = str(value or "").strip().lower()
    if not _SHA256.fullmatch(normalized):
        raise ValueError("replay_creation_request_fingerprint_invalid")
    return normalized


def _require_text(value: Any, reason: str) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise ValueError(reason)
    return normalized


async def _next_sequence(
    conn: Any, *, table: str, owner_column: str, owner_id: str
) -> int:
    row = await _fetchone(
        conn,
        f"select coalesce(max(event_sequence), 0) + 1 as next_sequence "
        f"from app.{table} where {owner_column} = %s::uuid",
        (owner_id,),
    )
    return int(row["next_sequence"]) if row else 1


# --------------------------------------------------------------------------
# The envelope
# --------------------------------------------------------------------------


async def _upsert_envelope(
    conn: Any,
    *,
    gathering_id: str,
    request_id: str,
    request_fingerprint: str,
    envelope_state: str,
    reason_code: str | None,
    policy_version: str,
) -> Row:

    envelope_id = str(uuid4())
    decided_at = (
        None
        if envelope_state in {"creation_requested", "reconciliation_required"}
        else "now()"
    )
    row = await _fetchone(
        conn,
        f"""
        insert into app.gathering_replay_creation_envelopes (
          id, gathering_id, request_id, request_fingerprint,
          envelope_state, envelope_version, policy_version, reason_code,
          decided_at
        ) values (
          %s::uuid, %s::uuid, %s, %s, %s, 1, %s, %s,
          {'now()' if decided_at else 'null'}
        )
        on conflict (gathering_id, request_id) do update
        set envelope_version =
              app.gathering_replay_creation_envelopes.envelope_version + 1,
            envelope_state = case
              when app.gathering_replay_creation_envelopes.envelope_state
                   = 'accepted'
              then 'accepted' else excluded.envelope_state end,
            request_fingerprint = case
              when app.gathering_replay_creation_envelopes.envelope_state
                   = 'accepted'
              then app.gathering_replay_creation_envelopes.request_fingerprint
              else excluded.request_fingerprint end,
            reason_code = case
              when app.gathering_replay_creation_envelopes.envelope_state
                   = 'accepted'
              then app.gathering_replay_creation_envelopes.reason_code
              else excluded.reason_code end,
            decided_at = case
              when app.gathering_replay_creation_envelopes.envelope_state
                   = 'accepted'
              then app.gathering_replay_creation_envelopes.decided_at
              else {'now()' if decided_at else 'null'} end
        returning {_ENVELOPE_RETURNING}
        """,
        (
            envelope_id,
            gathering_id,
            request_id,
            request_fingerprint,
            envelope_state,
            policy_version,
            reason_code,
        ),
    )
    if row is None:  # pragma: no cover - upsert always returns a row
        raise RuntimeError("replay_creation_envelope_upsert_failed")
    return row


async def _append_creation_event(
    conn: Any,
    *,
    envelope: Row,
    event_type: str,
    reason_code: str | None,
    replay_id: str | None = None,
) -> None:

    sequence = await _next_sequence(
        conn,
        table="gathering_replay_creation_events",
        owner_column="envelope_id",
        owner_id=envelope["envelope_id"],
    )
    await _fetchone(
        conn,
        """
        insert into app.gathering_replay_creation_events (
          id, envelope_id, gathering_id, event_sequence, event_type,
          resulting_envelope_state, envelope_version, request_id,
          request_fingerprint, reason_code, replay_id
        ) values (
          gen_random_uuid(), %s::uuid, %s::uuid, %s, %s, %s, %s, %s, %s, %s,
          %s::uuid
        ) returning id::text as id
        """,
        (
            envelope["envelope_id"],
            envelope["gathering_id"],
            sequence,
            event_type,
            event_type,
            envelope["envelope_version"],
            envelope["request_id"],
            envelope["request_fingerprint"],
            reason_code,
            replay_id,
        ),
    )


async def _append_envelope_reconciliation_event(
    conn: Any, *, envelope: Row, event_type: str, reason_code: str | None
) -> None:

    sequence = await _next_sequence(
        conn,
        table="gathering_replay_lifecycle_events",
        owner_column="gathering_id",
        owner_id=envelope["gathering_id"],
    )
    await _fetchone(
        conn,
        """
        insert into app.gathering_replay_lifecycle_events (
          id, event_scope, envelope_id, replay_id, gathering_id,
          event_sequence, event_type, to_state, envelope_version, reason_code
        ) values (
          gen_random_uuid(), 'envelope', %s::uuid, null, %s::uuid,
          %s, %s, %s, %s, %s
        ) returning id::text as id
        """,
        (
            envelope["envelope_id"],
            envelope["gathering_id"],
            sequence,
            event_type,
            envelope["envelope_state"],
            envelope["envelope_version"],
            reason_code,
        ),
    )


# --------------------------------------------------------------------------
# The eight port members
# --------------------------------------------------------------------------


async def load_replay_creation_basis_for_update(
    *, conn: Any, **kwargs: Any
) -> Row | None:
    """Delegate to the read-only basis query CG.11.1 already wrote.

    That module owns the join across Gathering, Recording, Artifact and Media,
    and as of CG.11.2 its identity-presence check reads the real substrate
    instead of returning constants (§4.8).
    """

    gathering_id = _require_text(
        kwargs.get(CARDINALITY_KEY), "replay_creation_gathering_identity_missing"
    )
    return await gathering_replays.load_replay_creation_basis_for_update(
        gathering_id=gathering_id, conn=conn
    )


async def record_creation_requested(
    *,
    gathering_id: str,
    request_id: str,
    request_fingerprint: str,
    policy_version: str = REPLAY_CREATION_POLICY_VERSION,
    conn: Any,
    **_: Any,
) -> Row:
    """Open, or re-open, one evaluation envelope.  §4.7: result unused."""

    envelope = await _upsert_envelope(
        conn,
        gathering_id=_require_text(
            gathering_id, "replay_creation_gathering_identity_missing"
        ),
        request_id=_require_text(
            request_id, "replay_creation_request_identity_missing"
        ),
        request_fingerprint=_require_fingerprint(request_fingerprint),
        envelope_state="creation_requested",
        reason_code=None,
        policy_version=policy_version,
    )
    if envelope["envelope_state"] == "creation_requested":
        await _append_creation_event(
            conn,
            envelope=envelope,
            event_type="creation_requested",
            reason_code=None,
        )
    return envelope


async def record_rejected_creation(
    *,
    gathering_id: str,
    request_id: str,
    request_fingerprint: str,
    reason_code: str,
    policy_version: str = REPLAY_CREATION_POLICY_VERSION,
    conn: Any,
    **_: Any,
) -> Row:
    """Record deterministic rejection.  Replay stays absent."""

    safe = _safe_reason(reason_code, "replay_creation_rejected")
    envelope = await _upsert_envelope(
        conn,
        gathering_id=_require_text(
            gathering_id, "replay_creation_gathering_identity_missing"
        ),
        request_id=_require_text(
            request_id, "replay_creation_request_identity_missing"
        ),
        request_fingerprint=_require_fingerprint(request_fingerprint),
        envelope_state="rejected",
        reason_code=safe,
        policy_version=policy_version,
    )
    if envelope["envelope_state"] == "rejected":
        await _append_creation_event(
            conn, envelope=envelope, event_type="rejected", reason_code=safe
        )
    return envelope


async def record_cancelled_creation(
    *,
    gathering_id: str,
    request_id: str,
    request_fingerprint: str,
    reason_code: str,
    policy_version: str = REPLAY_CREATION_POLICY_VERSION,
    conn: Any,
    **_: Any,
) -> Row:
    """Record accepted pre-creation cancellation.  ``replay_id`` stays absent."""

    safe = _safe_reason(reason_code, "replay_creation_cancelled")
    envelope = await _upsert_envelope(
        conn,
        gathering_id=_require_text(
            gathering_id, "replay_creation_gathering_identity_missing"
        ),
        request_id=_require_text(
            request_id, "replay_creation_request_identity_missing"
        ),
        request_fingerprint=_require_fingerprint(request_fingerprint),
        envelope_state="cancelled",
        reason_code=safe,
        policy_version=policy_version,
    )
    if envelope["envelope_state"] == "cancelled":
        await _append_creation_event(
            conn, envelope=envelope, event_type="cancelled", reason_code=safe
        )
    return envelope


async def require_creation_reconciliation(
    *,
    gathering_id: str,
    request_id: str,
    request_fingerprint: str,
    reason_code: str,
    policy_version: str = REPLAY_CREATION_POLICY_VERSION,
    conn: Any,
    **_: Any,
) -> Row:
    """Record envelope-scoped ``reconciliation_required``.  Never a second identity."""

    safe = _safe_reason(reason_code, "replay_creation_reconciliation_required")
    envelope = await _upsert_envelope(
        conn,
        gathering_id=_require_text(
            gathering_id, "replay_creation_gathering_identity_missing"
        ),
        request_id=_require_text(
            request_id, "replay_creation_request_identity_missing"
        ),
        request_fingerprint=_require_fingerprint(request_fingerprint),
        envelope_state="reconciliation_required",
        reason_code=safe,
        policy_version=policy_version,
    )
    if envelope["envelope_state"] == "reconciliation_required":
        await _append_envelope_reconciliation_event(
            conn,
            envelope=envelope,
            event_type="reconciliation_required",
            reason_code=safe,
        )
    return envelope


async def resolve_creation_reconciliation(
    *,
    gathering_id: str,
    request_id: str,
    request_fingerprint: str,
    reason_code: str,
    policy_version: str = REPLAY_CREATION_POLICY_VERSION,
    conn: Any,
    **_: Any,
) -> Row:
    """Resolve one envelope-scoped reconciliation without creating an identity.

    RP.5 permits exit "only to the last proven safe pre-identity/entity state"
    (``replay_lifecycle_authority_contract.md:281``).  Before acceptance the last
    proven safe pre-identity meaning is ``creation_requested``, which is what
    CG.11.1's own test asserts this returns
    (``test_canonical_gathering_replay_creation_cg11_1.py:396``).
    """

    safe = _safe_reason(reason_code, "replay_creation_reconciliation_resolved")
    envelope = await _upsert_envelope(
        conn,
        gathering_id=_require_text(
            gathering_id, "replay_creation_gathering_identity_missing"
        ),
        request_id=_require_text(
            request_id, "replay_creation_request_identity_missing"
        ),
        request_fingerprint=_require_fingerprint(request_fingerprint),
        envelope_state="creation_requested",
        reason_code=safe,
        policy_version=policy_version,
    )
    if envelope["envelope_state"] == "creation_requested":
        await _append_envelope_reconciliation_event(
            conn,
            envelope=envelope,
            event_type="reconciliation_resolved",
            reason_code=safe,
        )
    return envelope


async def accept_or_reuse_replay_creation(
    *,
    request_id: str,
    request_fingerprint: str,
    entity_state: str = ACCEPTED_CREATION_ENTITY_STATE,
    authority_version: int = INITIAL_REPLAY_AUTHORITY_VERSION,
    policy_version: str = REPLAY_CREATION_POLICY_VERSION,
    conn: Any,
    **lineage: Any,
) -> Row:

    values = {field: lineage.get(field) for field in IMMUTABLE_LINEAGE_FIELDS}
    gathering_id = _require_text(
        values.get(CARDINALITY_KEY), "replay_creation_gathering_identity_missing"
    )
    fingerprint = _require_fingerprint(request_fingerprint)
    request_id = _require_text(
        request_id, "replay_creation_request_identity_missing"
    )
    if entity_state != ACCEPTED_CREATION_ENTITY_STATE:
        raise ValueError("replay_creation_entity_state_conflict")
    if int(authority_version) != INITIAL_REPLAY_AUTHORITY_VERSION:
        raise ValueError("replay_creation_authority_version_conflict")

    envelope = await _upsert_envelope(
        conn,
        gathering_id=gathering_id,
        request_id=request_id,
        request_fingerprint=fingerprint,
        envelope_state="creation_requested",
        reason_code=None,
        policy_version=policy_version,
    )

    replay_id = str(uuid4())
    created_event_id = str(uuid4())
    inserted = await _fetchone(
        conn,
        """
        insert into app.gathering_replays (
          id, gathering_id, recording_id, completed_recording_version,
          recording_artifact_id, media_id, entity_state,
          last_proven_entity_state, authority_version, creation_envelope_id,
          created_event_id, request_id, request_fingerprint, policy_version
        ) values (
          %s::uuid, %s::uuid, %s::uuid, %s, %s::uuid, %s::uuid, %s, %s, %s,
          %s::uuid, %s::uuid, %s, %s, %s
        )
        on conflict (gathering_id) do nothing
        returning id::text as replay_id, entity_state,
          authority_version
        """,
        (
            replay_id,
            gathering_id,
            values["recording_id"],
            values["completed_recording_version"],
            values["recording_artifact_id"],
            values["media_id"],
            ACCEPTED_CREATION_ENTITY_STATE,
            ACCEPTED_CREATION_ENTITY_STATE,
            INITIAL_REPLAY_AUTHORITY_VERSION,
            envelope["envelope_id"],
            created_event_id,
            request_id,
            fingerprint,
            policy_version,
        ),
    )

    if inserted is None:
        return await _reuse_existing_replay(
            conn,
            gathering_id=gathering_id,
            fingerprint=fingerprint,
            envelope=envelope,
        )

    await _fetchone(
        conn,
        """
        insert into app.gathering_replay_source_binding_events (
          id, replay_id, envelope_id, gathering_id, recording_id,
          completed_recording_version, recording_artifact_id, media_id,
          event_type, authority_version, request_id, request_fingerprint,
          policy_version
        ) values (
          %s::uuid, %s::uuid, %s::uuid, %s::uuid, %s::uuid, %s, %s::uuid,
          %s::uuid, 'created', %s, %s, %s, %s
        ) returning id::text as id
        """,
        (
            created_event_id,
            replay_id,
            envelope["envelope_id"],
            gathering_id,
            values["recording_id"],
            values["completed_recording_version"],
            values["recording_artifact_id"],
            values["media_id"],
            INITIAL_REPLAY_AUTHORITY_VERSION,
            request_id,
            fingerprint,
            policy_version,
        ),
    )

    accepted = await _accept_envelope(
        conn, envelope=envelope, replay_id=replay_id
    )
    return {
        "envelope": accepted,
        "entity_state": inserted["entity_state"],
        "authority_version": int(inserted["authority_version"]),
        "inserted": True,
        "idempotent": False,
        "created_event_recorded": True,
        "conflict": False,
    }


async def _accept_envelope(conn: Any, *, envelope: Row, replay_id: str) -> Row:
    """Move one envelope to ``accepted`` and bind it to the identity it accepted."""

    row = await _fetchone(
        conn,
        f"""
        update app.gathering_replay_creation_envelopes
        set envelope_state = 'accepted',
            envelope_version = envelope_version + 1,
            replay_id = %s::uuid,
            reason_code = null,
            decided_at = coalesce(decided_at, now())
        where id = %s::uuid
        returning {_ENVELOPE_RETURNING}
        """,
        (replay_id, envelope["envelope_id"]),
    )
    if row is None:  # pragma: no cover - the envelope was read in this transaction
        raise RuntimeError("replay_creation_envelope_acceptance_failed")
    await _append_creation_event(
        conn,
        envelope=row,
        event_type="accepted",
        reason_code=None,
        replay_id=replay_id,
    )
    return row


async def _reuse_existing_replay(
    conn: Any, *, gathering_id: str, fingerprint: str, envelope: Row
) -> Row:
    """Converge on the identity that already exists, or report inconclusive.

    Reached when the ``on conflict do nothing`` insert above found a row already
    there.  Under a real substrate that is the concurrency path: a sequential
    second request is refused earlier, by creation-gate point 1, because
    ``_replay_identity_presence`` now reports the identity
    (``gathering_replay_service.py:227-230``).
    """

    existing = await _fetchone(
        conn,
        """
        select id::text as replay_id, entity_state, authority_version,
          request_fingerprint, creation_envelope_id::text as creation_envelope_id
        from app.gathering_replays
        where gathering_id = %s::uuid
        for update
        """,
        (gathering_id,),
    )
    if existing is None:  # pragma: no cover - the conflict proved it exists
        raise RuntimeError("replay_creation_identity_disappeared")

    if existing["request_fingerprint"] != fingerprint:
        # Materially different evidence against an existing identity is
        # inconclusive, never a replacement and never a second identity.
        return {"conflict": True}

    if envelope["envelope_state"] == "accepted":
        accepted = envelope
    else:
        accepted = await _accept_envelope(
            conn, envelope=envelope, replay_id=existing["replay_id"]
        )
    return {
        "envelope": accepted,
        "entity_state": existing["entity_state"],
        "authority_version": int(existing["authority_version"]),
        "inserted": False,
        "idempotent": True,
        "created_event_recorded": True,
        "conflict": False,
    }


# --------------------------------------------------------------------------
# The adapter
# --------------------------------------------------------------------------


class PostgresBackendGatheringReplayRepository:
    """Satisfies ``BackendGatheringReplayRepository`` (``:88-112``).

    ``__getattr__`` delegation to this module's own functions, after
    ``PostgresCanonicalRecordingMediaRepository``
    (``gathering_recording_media_service.py:162-171``).  The port is a
    ``Protocol``, so nothing needs to be inherited for this to satisfy it.
    """

    def transaction(self) -> Any:
        return _postgres_transaction()

    def __getattr__(self, name: str) -> Any:
        try:
            return globals()[name]
        except KeyError as exc:  # pragma: no cover - defensive
            raise AttributeError(name) from exc


__all__ = [
    "PostgresBackendGatheringReplayRepository",
    "accept_or_reuse_replay_creation",
    "load_replay_creation_basis_for_update",
    "record_cancelled_creation",
    "record_creation_requested",
    "record_rejected_creation",
    "require_creation_reconciliation",
    "resolve_creation_reconciliation",
]
