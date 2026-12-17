
from __future__ import annotations

from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from . import live_lesson_closure_service


# The six canonical entity states.  Restated from neither the entry
# registration nor CG.11.1's re-export: this module needs the vocabulary for
# type narrowing only, and the substrate's CHECK constraint is what enforces it.
EntityState = Literal[
    "hidden",
    "published",
    "archived",
    "removed",
    "reconciliation_required",
    "deleted",
]

# The six accepted decisions the contract reserves to this authority alone
# (`replay_lifecycle_authority_contract.md:339-343`).
PublicationDecision = Literal[
    "publish", "hide", "archive", "remove", "restore", "delete"
]

REPLAY_PUBLICATION_POLICY_VERSION = "replay_lifecycle_authority_v1"

# The only Media state that supports governed delivery.  `ready` is the sole
# value the creation gate accepted and the sole one the publication gate
# accepts; every other value in the vocabulary — including
# `reconciliation_required` and `deleted`, the two a `ready` Media may still
# become — is a refusal.
DELIVERABLE_MEDIA_STATE = "ready"
RECORDING_MEDIA_PURPOSE = "classroom_recording_artifact"

ACCEPTED_REPLAY_PUBLICATION_POLICIES: tuple[str, ...] = ()

# The decisions whose exact duplicate returns the already accepted result
# (§11 requirement 9).  Two of the six are deliberately absent, each because a
# *different* §11 requirement already binds a passing test to the opposite
# answer.  Both exclusions are recorded in `_decide`, which is the only place
# the duplicate test runs.
IDEMPOTENT_REPEAT_DECISIONS: tuple[str, ...] = ("hide", "archive", "remove", "restore")


class GatheringReplayPublicationError(RuntimeError):
    pass


class ReplayPublicationRejectedError(GatheringReplayPublicationError):
    pass


class ReplayPublicationConflictError(GatheringReplayPublicationError):
    pass


class ReplayPublicationUnavailableError(GatheringReplayPublicationError):
    pass


class BackendGatheringReplayPublicationRepository(Protocol):
    """The persistence port CG.11.3's adapter implements.

    Separate from CG.11.1's port by necessity, not preference: that port's
    membership is pinned to exactly eight names by a certified test, so a
    lifecycle member cannot be added to it.
    """

    def transaction(self) -> Any: ...  # noqa: E704

    async def load_publication_basis_for_update(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def load_last_publication_decision(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def apply_publication_decision(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def require_entity_reconciliation(self, **kwargs: Any) -> Any: ...  # noqa: E704

    async def resolve_entity_reconciliation(self, **kwargs: Any) -> Any: ...  # noqa: E704


@asynccontextmanager
async def _transaction_scope(
    repository: BackendGatheringReplayPublicationRepository,
    conn: Any | None,
) -> AsyncIterator[Any]:
    if conn is not None:
        yield conn
        return
    async with repository.transaction() as owned_conn:
        yield owned_conn


@dataclass(frozen=True, slots=True)
class ReplayPublicationResult:

    decision: str
    replay_id: str
    gathering_id: str
    from_state: str | None
    entity_state: str
    authority_version: int


def _repository(
    repository: BackendGatheringReplayPublicationRepository | None,
) -> BackendGatheringReplayPublicationRepository:

    if repository is None:
        raise ReplayPublicationUnavailableError(
            "replay_publication_persistence_port_unbound"
        )
    return repository


def _validated_publication_basis(
    basis: Mapping[str, Any], *, closure_is_closed: bool, closure_reason: str | None
) -> None:
    """The six-condition publication gate as a pure function.

    No I/O.  One typed rejection per condition, each with its own reason code,
    so a caller can record exactly which proof was missing.  The Live-closure
    fact is passed in rather than fetched: see ``publish_replay`` on why it is
    read before the transaction opens.
    """

    # 1 — Replay identity and immutable source bindings are coherent.
    # Coherence is structural: the identity row carries the five lineage fields
    # under a six-column candidate key and five inline `on delete restrict`
    # foreign keys, and the guard trigger refuses any rewrite of them.  What the gate
    # proves here is that the row exists and is in the one state publication may
    # depart from.
    if str(basis.get("entity_state") or "") != "hidden":
        raise ReplayPublicationRejectedError("replay_publication_not_hidden")

    if str(basis.get("source_binding_event_type") or "") != "created":
        raise ReplayPublicationRejectedError("replay_publication_source_binding_missing")
    for bound_field, identity_field in (
        ("bound_recording_id", "recording_id"),
        ("bound_recording_artifact_id", "recording_artifact_id"),
        ("bound_media_id", "media_id"),
    ):
        if basis.get(bound_field) != basis.get(identity_field):
            raise ReplayPublicationRejectedError(
                "replay_publication_source_binding_conflict"
            )
    if basis.get("bound_completed_recording_version") != basis.get(
        "completed_recording_version"
    ):
        raise ReplayPublicationRejectedError(
            "replay_publication_source_binding_conflict"
        )

    # 3 — current Media truth supports governed delivery rather than an unknown,
    # deleted, or non-ready result.
    if str(basis.get("media_purpose") or "") != RECORDING_MEDIA_PURPOSE:
        raise ReplayPublicationRejectedError("replay_publication_media_purpose_conflict")
    if str(basis.get("media_state") or "") != DELIVERABLE_MEDIA_STATE:
        raise ReplayPublicationRejectedError("replay_publication_media_not_ready")

    # 4 — every separately accepted publication, moderation, privacy, legal,
    # retention and safety gate permits.  The tuple is empty today, so this
    # consults nothing and permits; see its definition.
    refused = [
        policy
        for policy in ACCEPTED_REPLAY_PUBLICATION_POLICIES
        if basis.get(f"policy_{policy}_result") != "permitted"
    ]
    if refused:
        raise ReplayPublicationRejectedError(
            f"replay_publication_policy_not_permitted:{','.join(sorted(refused))}"
        )

    # 5 — the associated Live Broadcast is authoritatively no longer active.
    if not closure_is_closed:
        raise ReplayPublicationRejectedError(
            f"replay_publication_live_not_closed:{closure_reason or 'unresolved'}"
        )

    # 6 — no unresolved Replay transition or lifecycle conflict exists.
    if bool(basis.get("unresolved_reconciliation")):
        raise ReplayPublicationRejectedError(
            "replay_publication_unresolved_reconciliation"
        )


async def publish_replay(
    *,
    gathering_id: str,
    repository: BackendGatheringReplayPublicationRepository | None = None,
    conn: Any | None = None,
) -> ReplayPublicationResult:

    repo = _repository(repository)
    gathering_id = _required_text(
        gathering_id, "replay_publication_gathering_identity_missing"
    )

    closure = await live_lesson_closure_service.resolve_lesson_closure(
        gathering_id=gathering_id
    )

    async with _transaction_scope(repo, conn) as active_conn:
        basis = await repo.load_publication_basis_for_update(
            gathering_id=gathering_id, conn=active_conn
        )
        if not isinstance(basis, Mapping):
            raise ReplayPublicationRejectedError("replay_publication_basis_not_found")

        _validated_publication_basis(
            basis,
            closure_is_closed=bool(closure.is_closed),
            closure_reason=closure.unresolved_reason,
        )

        return await _apply(
            repo,
            basis=basis,
            decision="publish",
            reason_code="replay_publication_accepted",
            conn=active_conn,
        )


async def hide_replay(
    *,
    gathering_id: str,
    reason_code: str = "replay_publication_hidden",
    repository: BackendGatheringReplayPublicationRepository | None = None,
    conn: Any | None = None,
) -> ReplayPublicationResult:

    return await _decide(
        gathering_id=gathering_id,
        decision="hide",
        reason_code=reason_code,
        repository=repository,
        conn=conn,
    )


async def archive_replay(
    *,
    gathering_id: str,
    reason_code: str = "replay_publication_archived",
    repository: BackendGatheringReplayPublicationRepository | None = None,
    conn: Any | None = None,
) -> ReplayPublicationResult:
    """Accepted archive from `hidden` or `published`."""

    return await _decide(
        gathering_id=gathering_id,
        decision="archive",
        reason_code=reason_code,
        repository=repository,
        conn=conn,
    )


async def remove_replay(
    *,
    gathering_id: str,
    reason_code: str = "replay_publication_removed",
    repository: BackendGatheringReplayPublicationRepository | None = None,
    conn: Any | None = None,
) -> ReplayPublicationResult:
    """Accepted removal from `hidden` or `archived`."""

    return await _decide(
        gathering_id=gathering_id,
        decision="remove",
        reason_code=reason_code,
        repository=repository,
        conn=conn,
    )


async def restore_replay(
    *,
    gathering_id: str,
    reason_code: str = "replay_publication_restored",
    repository: BackendGatheringReplayPublicationRepository | None = None,
    conn: Any | None = None,
) -> ReplayPublicationResult:

    return await _decide(
        gathering_id=gathering_id,
        decision="restore",
        reason_code=reason_code,
        repository=repository,
        conn=conn,
    )


async def delete_replay(
    *,
    gathering_id: str,
    reason_code: str = "replay_publication_deleted",
    repository: BackendGatheringReplayPublicationRepository | None = None,
    conn: Any | None = None,
) -> ReplayPublicationResult:

    return await _decide(
        gathering_id=gathering_id,
        decision="delete",
        reason_code=reason_code,
        repository=repository,
        conn=conn,
    )


async def require_entity_reconciliation(
    *,
    gathering_id: str,
    reason_code: str,
    repository: BackendGatheringReplayPublicationRepository | None = None,
    conn: Any | None = None,
) -> ReplayPublicationResult:
    """Record entity-scoped `reconciliation_required` on one identity."""

    repo = _repository(repository)
    gathering_id = _required_text(
        gathering_id, "replay_publication_gathering_identity_missing"
    )
    reason_code = _required_text(reason_code, "replay_publication_reason_code_missing")
    async with _transaction_scope(repo, conn) as active_conn:
        basis = await repo.load_publication_basis_for_update(
            gathering_id=gathering_id, conn=active_conn
        )
        if not isinstance(basis, Mapping):
            raise ReplayPublicationRejectedError("replay_publication_basis_not_found")
        result = await repo.require_entity_reconciliation(
            replay_id=str(basis["replay_id"]),
            gathering_id=gathering_id,
            reason_code=reason_code,
            conn=active_conn,
        )
        if not isinstance(result, Mapping):
            raise ReplayPublicationRejectedError(
                "replay_publication_reconciliation_refused"
            )
        return _result("reconciliation_required", gathering_id, result)


async def resolve_entity_reconciliation(
    *,
    gathering_id: str,
    reason_code: str,
    repository: BackendGatheringReplayPublicationRepository | None = None,
    conn: Any | None = None,
) -> ReplayPublicationResult:
    """Exit reconciliation to the last proven safe state, and only to it.

    The destination is never named here.  RP.5 permits exit "only to the last
    proven safe meaning", and the adapter's statement assigns the substrate's
    own `last_proven_entity_state` column rather than a value this service
    chose — so this phase cannot assert what was proven, only that it resolved.
    """

    repo = _repository(repository)
    gathering_id = _required_text(
        gathering_id, "replay_publication_gathering_identity_missing"
    )
    reason_code = _required_text(reason_code, "replay_publication_reason_code_missing")
    async with _transaction_scope(repo, conn) as active_conn:
        basis = await repo.load_publication_basis_for_update(
            gathering_id=gathering_id, conn=active_conn
        )
        if not isinstance(basis, Mapping):
            raise ReplayPublicationRejectedError("replay_publication_basis_not_found")
        result = await repo.resolve_entity_reconciliation(
            replay_id=str(basis["replay_id"]),
            gathering_id=gathering_id,
            reason_code=reason_code,
            conn=active_conn,
        )
        if not isinstance(result, Mapping):
            raise ReplayPublicationRejectedError(
                "replay_publication_reconciliation_not_resolvable"
            )
        return _result("reconciliation_resolved", gathering_id, result)


async def _already_accepted(
    repository: BackendGatheringReplayPublicationRepository,
    *,
    basis: Mapping[str, Any],
    decision: str,
    conn: Any,
) -> Mapping[str, Any] | None:

    last = await repository.load_last_publication_decision(
        replay_id=str(basis["replay_id"]), conn=conn
    )
    if not isinstance(last, Mapping):
        return None
    if str(last.get("event_type") or "") != decision:
        return None
    if str(last.get("to_state") or "") != str(basis.get("entity_state") or ""):
        return None
    if int(last["authority_version"]) != int(basis["authority_version"]):
        return None
    return last


async def _decide(
    *,
    gathering_id: str,
    decision: str,
    reason_code: str,
    repository: BackendGatheringReplayPublicationRepository | None,
    conn: Any | None,
) -> ReplayPublicationResult:

    repo = _repository(repository)
    gathering_id = _required_text(
        gathering_id, "replay_publication_gathering_identity_missing"
    )
    async with _transaction_scope(repo, conn) as active_conn:
        basis = await repo.load_publication_basis_for_update(
            gathering_id=gathering_id, conn=active_conn
        )
        if not isinstance(basis, Mapping):
            raise ReplayPublicationRejectedError("replay_publication_basis_not_found")
        if bool(basis.get("unresolved_reconciliation")):
            raise ReplayPublicationRejectedError(
                "replay_publication_unresolved_reconciliation"
            )
        try:
            return await _apply(
                repo,
                basis=basis,
                decision=decision,
                reason_code=reason_code,
                conn=active_conn,
            )
        except ReplayPublicationRejectedError:
            if decision not in IDEMPOTENT_REPEAT_DECISIONS:
                raise
            accepted = await _already_accepted(
                repo, basis=basis, decision=decision, conn=active_conn
            )
            if accepted is None:
                raise
            recorded_from = accepted.get("from_state")
            return ReplayPublicationResult(
                decision=decision,
                replay_id=str(basis["replay_id"]),
                gathering_id=gathering_id,
                from_state=str(recorded_from) if recorded_from else None,
                entity_state=str(basis["entity_state"]),
                authority_version=int(basis["authority_version"]),
            )


async def _apply(
    repository: BackendGatheringReplayPublicationRepository,
    *,
    basis: Mapping[str, Any],
    decision: str,
    reason_code: str,
    conn: Any,
) -> ReplayPublicationResult:
    gathering_id = str(basis["gathering_id"])
    result = await repository.apply_publication_decision(
        replay_id=str(basis["replay_id"]),
        gathering_id=gathering_id,
        decision=decision,
        reason_code=reason_code,
        conn=conn,
    )
    if not isinstance(result, Mapping):
        # A matched-zero-rows transition is a refusal, never a silent success.
        raise ReplayPublicationRejectedError(
            f"replay_publication_transition_refused:{decision}"
        )
    return _result(decision, gathering_id, result)


def _result(
    decision: str, gathering_id: str, row: Mapping[str, Any]
) -> ReplayPublicationResult:
    entity_state = str(row.get("entity_state") or "")
    if not entity_state:
        raise ReplayPublicationConflictError("replay_publication_result_invalid")
    try:
        authority_version = int(row["authority_version"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ReplayPublicationConflictError(
            "replay_publication_authority_version_invalid"
        ) from exc
    from_state = row.get("from_state")
    return ReplayPublicationResult(
        decision=decision,
        replay_id=str(row["replay_id"]),
        gathering_id=gathering_id,
        from_state=str(from_state) if from_state else None,
        entity_state=entity_state,
        authority_version=authority_version,
    )


def _required_text(value: Any, reason: str) -> str:
    result = str(value or "").strip()
    if not result:
        raise ReplayPublicationConflictError(reason)
    return result


__all__ = [
    "ACCEPTED_REPLAY_PUBLICATION_POLICIES",
    "IDEMPOTENT_REPEAT_DECISIONS",
    "BackendGatheringReplayPublicationRepository",
    "DELIVERABLE_MEDIA_STATE",
    "GatheringReplayPublicationError",
    "REPLAY_PUBLICATION_POLICY_VERSION",
    "ReplayPublicationConflictError",
    "ReplayPublicationRejectedError",
    "ReplayPublicationResult",
    "ReplayPublicationUnavailableError",
    "archive_replay",
    "delete_replay",
    "hide_replay",
    "publish_replay",
    "remove_replay",
    "require_entity_reconciliation",
    "resolve_entity_reconciliation",
    "restore_replay",
]
