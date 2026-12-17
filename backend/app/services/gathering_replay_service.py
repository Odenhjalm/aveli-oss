
from __future__ import annotations

from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
import hashlib
import json
from typing import Any, Literal, Protocol

from ..gathering_replay_entry import CANONICAL_GATHERING_REPLAY_ENTRY


# The pre-identity envelope's own vocabulary.  Deliberately disjoint from the
# entity vocabulary: `creation_requested` is not an entity state and `created`
# is an event, not a state (`gathering_replay_entry.py:69-70`).
EnvelopeState = Literal[
    "creation_requested",
    "rejected",
    "cancelled",
    "reconciliation_required",
    "accepted",
]

# The only entity state CG.11.1 may write.  Read from the frozen entry rather
# than restated, so this module cannot drift from the registered vocabulary.
ACCEPTED_CREATION_ENTITY_STATE = "hidden"
INITIAL_REPLAY_AUTHORITY_VERSION = 1
REPLAY_CREATION_POLICY_VERSION = "replay_lifecycle_authority_v1"

CARDINALITY_KEY = CANONICAL_GATHERING_REPLAY_ENTRY.cardinality_key
IMMUTABLE_LINEAGE_FIELDS = CANONICAL_GATHERING_REPLAY_ENTRY.immutable_lineage_requirements
ENTITY_STATE_VOCABULARY = CANONICAL_GATHERING_REPLAY_ENTRY.entity_state_vocabulary

ACCEPTED_REPLAY_CREATION_POLICIES: tuple[str, ...] = ()


class GatheringReplayError(RuntimeError):
    pass


class ReplayCreationRejectedError(GatheringReplayError):
    pass


class ReplayCreationConflictError(GatheringReplayError):
    pass


class ReplayCreationCancelledError(GatheringReplayError):
    pass


class ReplayCreationUnavailableError(GatheringReplayError):
    pass


class BackendGatheringReplayRepository(Protocol):
    """The persistence port CG.11.2 later implements against real substrate.

    Reconciliation here is envelope-scoped only.  RP.5 permits recording it "at
    the envelope or entity scope that the evidence supports"
    (`replay_lifecycle_authority_contract.md:222-224`); under option A no entity
    exists to scope it to, so the entity-scoped reading is deliberately deferred
    to CG.11.2 rather than stubbed.
    """

    def transaction(self) -> Any: ...  # noqa: E704

    async def load_replay_creation_basis_for_update(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def record_creation_requested(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def record_rejected_creation(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def record_cancelled_creation(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def require_creation_reconciliation(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def resolve_creation_reconciliation(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def accept_or_reuse_replay_creation(self, **kwargs: Any) -> Any: ...  # noqa: E704


@asynccontextmanager
async def _transaction_scope(
    repository: BackendGatheringReplayRepository,
    conn: Any | None,
) -> AsyncIterator[Any]:
    if conn is not None:
        yield conn
        return
    async with repository.transaction() as owned_conn:
        yield owned_conn


@dataclass(frozen=True, slots=True)
class ReplayCreationLineage:
    """The five immutable bindings, exactly as the entry registration names them."""

    gathering_id: str
    recording_id: str
    completed_recording_version: int
    recording_artifact_id: str
    media_id: str

    def as_mapping(self) -> dict[str, Any]:
        return {
            "gathering_id": self.gathering_id,
            "recording_id": self.recording_id,
            "completed_recording_version": self.completed_recording_version,
            "recording_artifact_id": self.recording_artifact_id,
            "media_id": self.media_id,
        }


@dataclass(frozen=True, slots=True)
class ReplayCreationEnvelope:
    """One Replay-owned evaluation identity and its evolving result.

    Never a Replay identity.  ``replay_id`` stays ``None`` until accepted
    creation, and its presence is the only thing that distinguishes an accepted
    envelope from every other outcome.
    """

    envelope_id: str
    gathering_id: str
    request_id: str
    request_fingerprint: str
    envelope_state: EnvelopeState
    envelope_version: int
    reason_code: str | None = None
    replay_id: str | None = None

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "ReplayCreationEnvelope":
        state = str(value.get("envelope_state") or "").strip()
        if state not in {
            "creation_requested",
            "rejected",
            "cancelled",
            "reconciliation_required",
            "accepted",
        }:
            raise ReplayCreationConflictError("replay_creation_envelope_state_unknown")
        version = _required_int(
            value.get("envelope_version"),
            ReplayCreationConflictError,
            "replay_creation_envelope_version_invalid",
        )
        if version < 1:
            raise ReplayCreationConflictError(
                "replay_creation_envelope_version_invalid"
            )
        return cls(
            envelope_id=_required_text(
                value.get("envelope_id"), "replay_creation_envelope_identity_missing"
            ),
            gathering_id=_required_text(
                value.get("gathering_id"), "replay_creation_gathering_identity_missing"
            ),
            request_id=_required_text(
                value.get("request_id"), "replay_creation_request_identity_missing"
            ),
            request_fingerprint=_required_fingerprint(
                value.get("request_fingerprint"),
                "replay_creation_request_fingerprint_invalid",
            ),
            envelope_state=state,  # type: ignore[arg-type]
            envelope_version=version,
            reason_code=_optional_text(value.get("reason_code")),
            replay_id=_optional_text(value.get("replay_id")),
        )


@dataclass(frozen=True, slots=True)
class ReplayCreationResult:
    disposition: str
    envelope: ReplayCreationEnvelope
    lineage: ReplayCreationLineage | None = None
    idempotent: bool = False
    entity_state: str | None = None
    authority_version: int | None = None


def _validated_creation_lineage(basis: Mapping[str, Any]) -> dict[str, Any]:
    """The eight-point creation gate as a pure function.

    No I/O.  One typed rejection per gate point, each with its own reason code,
    so the caller can record exactly why creation was refused.
    """

    # 1 — one immutable parent Gathering, and no Replay identity or tombstone.
    gathering_id = _required_text(
        basis.get("gathering_id"), "replay_creation_gathering_identity_missing"
    )
    if bool(basis.get("replay_identity_exists")) or bool(
        basis.get("replay_tombstone_exists")
    ):
        raise ReplayCreationRejectedError("replay_creation_identity_already_exists")

    # 2 — the canonical completed Recording version.
    recording_id = _required_text(
        basis.get("recording_id"), "replay_creation_recording_identity_missing"
    )
    if basis.get("recording_state") != "completed":
        raise ReplayCreationRejectedError("replay_creation_recording_not_completed")
    completed_version = _required_int(
        basis.get("completed_recording_version"),
        ReplayCreationRejectedError,
        "replay_creation_recording_version_invalid",
    )
    recording_version = _required_int(
        basis.get("recording_authority_version"),
        ReplayCreationRejectedError,
        "replay_creation_recording_version_invalid",
    )
    if completed_version < 1 or recording_version != completed_version:
        raise ReplayCreationRejectedError("replay_creation_recording_version_conflict")

    # 3 — the exact Artifact at `promotion_ready`, not deleted before acceptance.
    artifact_id = _required_text(
        basis.get("recording_artifact_id"), "replay_creation_artifact_identity_missing"
    )
    if basis.get("artifact_state") != "promotion_ready":
        raise ReplayCreationRejectedError(
            "replay_creation_artifact_not_promotion_ready"
        )
    artifact_promotion_version = _required_int(
        basis.get("artifact_promotion_ready_version"),
        ReplayCreationRejectedError,
        "replay_creation_promotion_version_invalid",
    )
    registered_promotion_version = _required_int(
        basis.get("promotion_ready_version"),
        ReplayCreationRejectedError,
        "replay_creation_promotion_version_invalid",
    )
    if artifact_promotion_version != registered_promotion_version:
        raise ReplayCreationRejectedError("replay_creation_promotion_version_conflict")

    # 4 — Canonical Media Authority accepted that exact Artifact's promotion.
    if basis.get("promotion_request_state") != "receiver_accepted":
        raise ReplayCreationRejectedError("replay_creation_promotion_not_accepted")
    if basis.get("promotion_readiness_decision_outcome") != "promotion_ready":
        raise ReplayCreationRejectedError("replay_creation_promotion_not_accepted")
    if basis.get("intake_result") != "accepted":
        raise ReplayCreationRejectedError("replay_creation_promotion_not_accepted")

    # 5 — the exact resulting Media identity is currently `ready`.
    media_id = _required_text(
        basis.get("media_id"), "replay_creation_media_identity_missing"
    )
    if basis.get("media_state") != "ready":
        raise ReplayCreationRejectedError("replay_creation_media_not_ready")

    # 6 — coherent correlations, no conflicting source binding.
    coherence_checks = {
        "artifact": basis.get("registration_artifact_id") == artifact_id,
        "gathering": basis.get("registration_gathering_id") == gathering_id,
        "recording": basis.get("registration_recording_id") == recording_id,
        "artifact_conflict": not bool(basis.get("artifact_unresolved_conflict")),
        "intake_conflict": not bool(basis.get("intake_unresolved_conflict")),
    }
    failed = [name for name, accepted in coherence_checks.items() if not accepted]
    if failed:
        raise ReplayCreationRejectedError(
            f"replay_creation_lineage_conflict:{','.join(sorted(failed))}"
        )

    # 7 — every separately accepted Replay-creation policy permits.  The tuple
    # is empty today, so this consults nothing and permits; see its definition.
    refused = [
        policy
        for policy in ACCEPTED_REPLAY_CREATION_POLICIES
        if basis.get(f"policy_{policy}_result") != "permitted"
    ]
    if refused:
        raise ReplayCreationRejectedError(
            f"replay_creation_policy_not_permitted:{','.join(sorted(refused))}"
        )

    return ReplayCreationLineage(
        gathering_id=gathering_id,
        recording_id=recording_id,
        completed_recording_version=completed_version,
        recording_artifact_id=artifact_id,
        media_id=media_id,
    ).as_mapping()


def _repository(
    repository: BackendGatheringReplayRepository | None,
) -> BackendGatheringReplayRepository:
    """Resolve the injected persistence port.

    The precedent services fall back to a Postgres adapter here.  CG.11.1 has
    none: the substrate is CG.11.2's and this authority forbids allocating it.
    An unbound port is therefore a named, testable condition rather than an
    import-time surprise.
    """

    if repository is None:
        raise ReplayCreationUnavailableError(
            "replay_creation_persistence_port_unbound"
        )
    return repository


async def request_replay_creation(
    *,
    gathering_id: str,
    request_id: str,
    repository: BackendGatheringReplayRepository | None = None,
    conn: Any | None = None,
) -> ReplayCreationResult:
    """Evaluate one semantic creation request and, if the gate passes, accept it.

    Exact redelivery and exact concurrency converge on one evaluation identity
    and one result.  Deterministic rejection and accepted cancellation leave
    Replay absent.  Accepted creation is one indivisible port call.
    """

    repo = _repository(repository)
    gathering_id = _required_text(
        gathering_id, "replay_creation_gathering_identity_missing"
    )
    request_id = _required_text(
        request_id, "replay_creation_request_identity_missing"
    )
    deferred_error: GatheringReplayError | None = None
    operation_result: ReplayCreationResult | None = None

    async with _transaction_scope(repo, conn) as active_conn:
        basis = await repo.load_replay_creation_basis_for_update(
            **{CARDINALITY_KEY: gathering_id}, conn=active_conn
        )
        if not isinstance(basis, Mapping):
            await _record_envelope(
                repo,
                method="record_rejected_creation",
                gathering_id=gathering_id,
                request_id=request_id,
                request_fingerprint=_fingerprint({"gathering_id": gathering_id}),
                reason_code="replay_creation_basis_not_found",
                conn=active_conn,
            )
            deferred_error = ReplayCreationRejectedError(
                "replay_creation_basis_not_found"
            )
        else:
            request_fingerprint = _fingerprint(_safe_basis(basis))
            await repo.record_creation_requested(
                gathering_id=gathering_id,
                request_id=request_id,
                request_fingerprint=request_fingerprint,
                policy_version=REPLAY_CREATION_POLICY_VERSION,
                conn=active_conn,
            )
            try:
                lineage = _validated_creation_lineage(basis)
            except ReplayCreationRejectedError as exc:
                await _record_envelope(
                    repo,
                    method="record_rejected_creation",
                    gathering_id=gathering_id,
                    request_id=request_id,
                    request_fingerprint=request_fingerprint,
                    reason_code=str(exc),
                    conn=active_conn,
                )
                deferred_error = exc
            else:
                result = await repo.accept_or_reuse_replay_creation(
                    **lineage,
                    request_id=request_id,
                    request_fingerprint=request_fingerprint,
                    entity_state=ACCEPTED_CREATION_ENTITY_STATE,
                    authority_version=INITIAL_REPLAY_AUTHORITY_VERSION,
                    policy_version=REPLAY_CREATION_POLICY_VERSION,
                    conn=active_conn,
                )
                if not isinstance(result, Mapping):
                    raise ReplayCreationConflictError(
                        "replay_creation_result_invalid"
                    )
                if bool(result.get("conflict")):
                    # A port-reported conflict is envelope-scoped
                    # `reconciliation_required`, never a sixth envelope state
                    # and never a second identity.
                    await _record_envelope(
                        repo,
                        method="require_creation_reconciliation",
                        gathering_id=gathering_id,
                        request_id=request_id,
                        request_fingerprint=request_fingerprint,
                        reason_code="replay_creation_commit_evidence_inconclusive",
                        conn=active_conn,
                    )
                    deferred_error = ReplayCreationConflictError(
                        "replay_creation_commit_evidence_inconclusive"
                    )
                else:
                    operation_result = _accepted_result(result, lineage)

    # Owned transactions commit the durable rejection/reconciliation evidence
    # before the caller observes failure.  With a supplied connection, the
    # caller owns commit/rollback and must catch the authority error if that
    # evidence is to be retained.
    if deferred_error is not None:
        raise deferred_error
    if operation_result is None:
        raise ReplayCreationConflictError("replay_creation_result_missing")
    return operation_result


async def cancel_replay_creation(
    *,
    gathering_id: str,
    request_id: str,
    reason_code: str,
    repository: BackendGatheringReplayRepository | None = None,
    conn: Any | None = None,
) -> ReplayCreationEnvelope:
    """Accept a pre-creation cancellation, leaving Replay absent."""

    repo = _repository(repository)
    gathering_id = _required_text(
        gathering_id, "replay_creation_gathering_identity_missing"
    )
    request_id = _required_text(
        request_id, "replay_creation_request_identity_missing"
    )
    reason_code = _required_text(reason_code, "replay_creation_reason_code_missing")
    async with _transaction_scope(repo, conn) as active_conn:
        envelope = await _record_envelope(
            repo,
            method="record_cancelled_creation",
            gathering_id=gathering_id,
            request_id=request_id,
            request_fingerprint=_fingerprint({"gathering_id": gathering_id}),
            reason_code=reason_code,
            conn=active_conn,
        )
    if envelope.replay_id is not None:
        raise ReplayCreationConflictError("replay_creation_cancelled_with_identity")
    return envelope


async def resolve_replay_creation_reconciliation(
    *,
    gathering_id: str,
    request_id: str,
    reason_code: str,
    repository: BackendGatheringReplayRepository | None = None,
    conn: Any | None = None,
) -> ReplayCreationEnvelope:
    """Resolve one envelope-scoped reconciliation without creating an identity."""

    repo = _repository(repository)
    async with _transaction_scope(repo, conn) as active_conn:
        return await _record_envelope(
            repo,
            method="resolve_creation_reconciliation",
            gathering_id=_required_text(
                gathering_id, "replay_creation_gathering_identity_missing"
            ),
            request_id=_required_text(
                request_id, "replay_creation_request_identity_missing"
            ),
            request_fingerprint=_fingerprint({"gathering_id": gathering_id}),
            reason_code=_required_text(
                reason_code, "replay_creation_reason_code_missing"
            ),
            conn=active_conn,
        )


async def _record_envelope(
    repository: BackendGatheringReplayRepository,
    *,
    method: str,
    conn: Any,
    **kwargs: Any,
) -> ReplayCreationEnvelope:
    result = await getattr(repository, method)(conn=conn, **kwargs)
    if not isinstance(result, Mapping):
        raise ReplayCreationConflictError("replay_creation_envelope_result_invalid")
    return ReplayCreationEnvelope.from_mapping(result)


def _accepted_result(
    result: Mapping[str, Any], lineage: Mapping[str, Any]
) -> ReplayCreationResult:
    envelope_value = result.get("envelope")
    if not isinstance(envelope_value, Mapping):
        raise ReplayCreationConflictError("replay_creation_envelope_result_invalid")
    envelope = ReplayCreationEnvelope.from_mapping(envelope_value)
    if envelope.envelope_state != "accepted" or envelope.replay_id is None:
        raise ReplayCreationConflictError("replay_creation_acceptance_incomplete")
    entity_state = str(result.get("entity_state") or "")
    if entity_state != ACCEPTED_CREATION_ENTITY_STATE:
        raise ReplayCreationConflictError("replay_creation_entity_state_conflict")
    authority_version = _required_int(
        result.get("authority_version"),
        ReplayCreationConflictError,
        "replay_creation_authority_version_invalid",
    )
    inserted = bool(result.get("inserted"))
    if inserted and authority_version != INITIAL_REPLAY_AUTHORITY_VERSION:
        raise ReplayCreationConflictError("replay_creation_authority_version_conflict")
    if inserted and not bool(result.get("created_event_recorded")):
        raise ReplayCreationConflictError("replay_creation_created_event_missing")
    return ReplayCreationResult(
        disposition="replay_created" if inserted else "replay_reused",
        envelope=envelope,
        lineage=ReplayCreationLineage(**dict(lineage)),
        idempotent=not inserted,
        entity_state=entity_state,
        authority_version=authority_version,
    )


def _safe_basis(basis: Mapping[str, Any]) -> dict[str, Any]:
    """The fingerprinted view of the basis: lineage and states, nothing else."""

    fields = (
        "gathering_id",
        "recording_id",
        "recording_state",
        "recording_authority_version",
        "recording_artifact_id",
        "artifact_state",
        "artifact_promotion_ready_version",
        "completed_recording_version",
        "promotion_ready_version",
        "output_descriptor_id",
        "promotion_request_state",
        "promotion_readiness_decision_outcome",
        "intake_result",
        "media_id",
        "media_state",
    )
    return {field: basis.get(field) for field in fields}


def _fingerprint(value: Mapping[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode(
            "utf-8"
        )
    ).hexdigest()


def _required_int(value: Any, error: type[GatheringReplayError], reason: str) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise error(reason) from exc


def _required_text(value: Any, reason: str) -> str:
    result = str(value or "").strip()
    if not result:
        raise ReplayCreationConflictError(reason)
    return result


def _optional_text(value: Any) -> str | None:
    result = str(value or "").strip()
    return result or None


def _required_fingerprint(value: Any, reason: str) -> str:
    result = str(value or "").strip().lower()
    if len(result) != 64 or any(
        character not in "0123456789abcdef" for character in result
    ):
        raise ReplayCreationConflictError(reason)
    return result


__all__ = [
    "ACCEPTED_CREATION_ENTITY_STATE",
    "ACCEPTED_REPLAY_CREATION_POLICIES",
    "BackendGatheringReplayRepository",
    "GatheringReplayError",
    "INITIAL_REPLAY_AUTHORITY_VERSION",
    "ReplayCreationCancelledError",
    "ReplayCreationConflictError",
    "ReplayCreationEnvelope",
    "ReplayCreationLineage",
    "ReplayCreationRejectedError",
    "ReplayCreationResult",
    "ReplayCreationUnavailableError",
    "cancel_replay_creation",
    "request_replay_creation",
    "resolve_replay_creation_reconciliation",
]
