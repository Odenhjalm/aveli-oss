
from __future__ import annotations

from contextlib import asynccontextmanager
from copy import deepcopy
from typing import Any

import pytest

from app.services import gathering_replay_service as service


pytestmark = pytest.mark.anyio("asyncio")

GATHERING_ID = "11111111-1111-1111-1111-111111111111"
RECORDING_ID = "22222222-2222-2222-2222-222222222222"
ARTIFACT_ID = "33333333-3333-3333-3333-333333333333"
MEDIA_ID = "44444444-4444-4444-4444-444444444444"
DESCRIPTOR_ID = "55555555-5555-5555-5555-555555555555"
REQUEST_ID = "66666666-6666-6666-6666-666666666666"
OTHER_REQUEST_ID = "77777777-7777-7777-7777-777777777777"


def valid_creation_basis(**changes: Any) -> dict[str, Any]:
    basis: dict[str, Any] = {
        "gathering_id": GATHERING_ID,
        "gathering_lifecycle_status": "completed",
        "recording_id": RECORDING_ID,
        "recording_state": "completed",
        "recording_authority_version": 7,
        "recording_artifact_id": ARTIFACT_ID,
        "artifact_state": "promotion_ready",
        "artifact_promotion_ready_version": 3,
        "artifact_unresolved_conflict": False,
        "media_id": MEDIA_ID,
        "media_state": "ready",
        "registration_artifact_id": ARTIFACT_ID,
        "registration_gathering_id": GATHERING_ID,
        "registration_recording_id": RECORDING_ID,
        "completed_recording_version": 7,
        "promotion_ready_version": 3,
        "output_descriptor_id": DESCRIPTOR_ID,
        "promotion_request_state": "receiver_accepted",
        "promotion_readiness_decision_outcome": "promotion_ready",
        "intake_result": "accepted",
        "intake_unresolved_conflict": False,
        "replay_identity_exists": False,
        "replay_tombstone_exists": False,
    }
    basis.update(changes)
    return basis


class FakeGatheringReplayRepository:
    """Minimal, honest stand-in for the substrate CG.11.2 will build."""

    def __init__(
        self,
        basis: dict[str, Any] | None = None,
        *,
        conflict_on_accept: bool = False,
    ) -> None:
        self.basis = deepcopy(basis) if basis is not None else valid_creation_basis()
        self.conflict_on_accept = conflict_on_accept
        self.replay: dict[str, Any] | None = None
        self.accepted_fingerprint: str | None = None
        self.envelopes: list[dict[str, Any]] = []
        self.requested: list[dict[str, Any]] = []
        self.rejected: list[dict[str, Any]] = []
        self.cancelled: list[dict[str, Any]] = []
        self.reconciliations: list[dict[str, Any]] = []
        self.resolutions: list[dict[str, Any]] = []
        self.created_replay_count = 0
        self.created_event_count = 0
        self._envelope_version = 0

    @asynccontextmanager
    async def transaction(self):
        yield self

    def _envelope(
        self, *, state: str, replay_id: str | None = None, **kwargs: Any
    ) -> dict[str, Any]:
        self._envelope_version += 1
        envelope = {
            "envelope_id": f"envelope-{self.basis.get('gathering_id')}",
            "gathering_id": kwargs.get("gathering_id"),
            "request_id": kwargs.get("request_id"),
            "request_fingerprint": kwargs.get("request_fingerprint"),
            "envelope_state": state,
            "envelope_version": self._envelope_version,
            "reason_code": kwargs.get("reason_code"),
            "replay_id": replay_id,
        }
        self.envelopes.append(deepcopy(envelope))
        return envelope

    async def load_replay_creation_basis_for_update(
        self, **kwargs: Any
    ) -> dict[str, Any] | None:
        if kwargs.get("gathering_id") != self.basis.get("gathering_id"):
            return None
        return deepcopy(self.basis)

    async def record_creation_requested(self, **kwargs: Any) -> dict[str, Any]:
        self.requested.append(dict(kwargs, conn=None))
        return self._envelope(state="creation_requested", **kwargs)

    async def record_rejected_creation(self, **kwargs: Any) -> dict[str, Any]:
        self.rejected.append(dict(kwargs, conn=None))
        return self._envelope(state="rejected", **kwargs)

    async def record_cancelled_creation(self, **kwargs: Any) -> dict[str, Any]:
        self.cancelled.append(dict(kwargs, conn=None))
        return self._envelope(state="cancelled", **kwargs)

    async def require_creation_reconciliation(self, **kwargs: Any) -> dict[str, Any]:
        self.reconciliations.append(dict(kwargs, conn=None))
        return self._envelope(state="reconciliation_required", **kwargs)

    async def resolve_creation_reconciliation(self, **kwargs: Any) -> dict[str, Any]:
        self.resolutions.append(dict(kwargs, conn=None))
        return self._envelope(state="creation_requested", **kwargs)

    async def accept_or_reuse_replay_creation(self, **kwargs: Any) -> dict[str, Any]:
        if self.conflict_on_accept:
            return {"conflict": True}
        fingerprint = kwargs["request_fingerprint"]
        if self.replay is not None:
            if self.accepted_fingerprint != fingerprint:
                # A materially different request against an existing identity
                # is inconclusive, never a second identity.
                return {"conflict": True}
            return {
                "envelope": self._envelope(
                    state="accepted",
                    replay_id=self.replay["replay_id"],
                    gathering_id=kwargs["gathering_id"],
                    request_id=kwargs["request_id"],
                    request_fingerprint=fingerprint,
                ),
                "entity_state": self.replay["entity_state"],
                "authority_version": self.replay["authority_version"],
                "inserted": False,
                "idempotent": True,
                "created_event_recorded": True,
            }
        self.created_replay_count += 1
        self.created_event_count += 1
        self.accepted_fingerprint = fingerprint
        self.replay = {
            "replay_id": f"replay-{kwargs['gathering_id']}",
            "entity_state": kwargs["entity_state"],
            "authority_version": kwargs["authority_version"],
            "lineage": {
                field: kwargs[field]
                for field in (
                    "gathering_id",
                    "recording_id",
                    "completed_recording_version",
                    "recording_artifact_id",
                    "media_id",
                )
            },
        }
        return {
            "envelope": self._envelope(
                state="accepted",
                replay_id=self.replay["replay_id"],
                gathering_id=kwargs["gathering_id"],
                request_id=kwargs["request_id"],
                request_fingerprint=fingerprint,
            ),
            "entity_state": self.replay["entity_state"],
            "authority_version": self.replay["authority_version"],
            "inserted": True,
            "idempotent": False,
            "created_event_recorded": True,
        }


# --------------------------------------------------------------------------
# 1 — the pre-identity envelope
# --------------------------------------------------------------------------


async def test_creation_request_records_envelope_without_replay_identity() -> None:
    repository = FakeGatheringReplayRepository(
        valid_creation_basis(media_state="validating")
    )

    with pytest.raises(service.ReplayCreationRejectedError):
        await service.request_replay_creation(
            gathering_id=GATHERING_ID,
            request_id=REQUEST_ID,
            repository=repository,
        )

    assert len(repository.requested) == 1
    requested = repository.requested[0]
    assert requested["gathering_id"] == GATHERING_ID
    assert requested["request_id"] == REQUEST_ID
    assert len(requested["request_fingerprint"]) == 64
    assert repository.envelopes[0]["envelope_state"] == "creation_requested"
    assert repository.envelopes[0]["replay_id"] is None
    assert repository.created_replay_count == 0


async def test_unbound_persistence_port_is_named_not_an_import_surprise() -> None:
    with pytest.raises(service.ReplayCreationUnavailableError) as raised:
        await service.request_replay_creation(
            gathering_id=GATHERING_ID, request_id=REQUEST_ID
        )
    assert str(raised.value) == "replay_creation_persistence_port_unbound"


# --------------------------------------------------------------------------
# 2 — the eight-point creation gate
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("changes", "reason_code"),
    [
        ({"replay_identity_exists": True}, "replay_creation_identity_already_exists"),
        ({"replay_tombstone_exists": True}, "replay_creation_identity_already_exists"),
        ({"recording_state": "finalizing"}, "replay_creation_recording_not_completed"),
        (
            {"recording_authority_version": 8},
            "replay_creation_recording_version_conflict",
        ),
        (
            {"artifact_state": "retention_pending"},
            "replay_creation_artifact_not_promotion_ready",
        ),
        (
            {"artifact_promotion_ready_version": 4},
            "replay_creation_promotion_version_conflict",
        ),
        ({"promotion_request_state": "pending"}, "replay_creation_promotion_not_accepted"),
        (
            {"promotion_readiness_decision_outcome": "reconciliation_required"},
            "replay_creation_promotion_not_accepted",
        ),
        ({"intake_result": "pending"}, "replay_creation_promotion_not_accepted"),
        ({"media_state": "validating"}, "replay_creation_media_not_ready"),
    ],
)
async def test_each_gate_point_rejects_with_its_own_reason_code(
    changes: dict[str, Any], reason_code: str
) -> None:
    repository = FakeGatheringReplayRepository(valid_creation_basis(**changes))

    with pytest.raises(service.ReplayCreationRejectedError) as raised:
        await service.request_replay_creation(
            gathering_id=GATHERING_ID,
            request_id=REQUEST_ID,
            repository=repository,
        )

    assert str(raised.value) == reason_code
    assert repository.created_replay_count == 0
    assert repository.rejected[0]["reason_code"] == reason_code


@pytest.mark.parametrize(
    "changes",
    [
        {"registration_artifact_id": "other-artifact"},
        {"registration_gathering_id": "other-gathering"},
        {"registration_recording_id": "other-recording"},
        {"artifact_unresolved_conflict": True},
        {"intake_unresolved_conflict": True},
    ],
)
async def test_conflicting_source_binding_rejects_as_lineage_conflict(
    changes: dict[str, Any],
) -> None:
    repository = FakeGatheringReplayRepository(valid_creation_basis(**changes))

    with pytest.raises(service.ReplayCreationRejectedError) as raised:
        await service.request_replay_creation(
            gathering_id=GATHERING_ID,
            request_id=REQUEST_ID,
            repository=repository,
        )

    assert str(raised.value).startswith("replay_creation_lineage_conflict:")
    assert repository.created_replay_count == 0


async def test_empty_creation_policy_set_permits_and_is_actually_consulted() -> None:
    assert service.ACCEPTED_REPLAY_CREATION_POLICIES == ()

    repository = FakeGatheringReplayRepository()
    result = await service.request_replay_creation(
        gathering_id=GATHERING_ID, request_id=REQUEST_ID, repository=repository
    )
    assert result.disposition == "replay_created"


# --------------------------------------------------------------------------
# 3 — deterministic rejection and accepted pre-creation cancellation
# --------------------------------------------------------------------------


async def test_rejection_is_recorded_before_the_error_is_raised() -> None:
    repository = FakeGatheringReplayRepository(
        valid_creation_basis(media_state="failed")
    )

    with pytest.raises(service.ReplayCreationRejectedError):
        await service.request_replay_creation(
            gathering_id=GATHERING_ID,
            request_id=REQUEST_ID,
            repository=repository,
        )

    assert repository.rejected, "rejection evidence must exist before the raise"
    assert repository.rejected[0]["reason_code"] == "replay_creation_media_not_ready"
    assert repository.envelopes[-1]["envelope_state"] == "rejected"
    assert repository.replay is None


async def test_missing_basis_is_rejected_without_replay_identity() -> None:
    repository = FakeGatheringReplayRepository()

    with pytest.raises(service.ReplayCreationRejectedError) as raised:
        await service.request_replay_creation(
            gathering_id="99999999-9999-9999-9999-999999999999",
            request_id=REQUEST_ID,
            repository=repository,
        )

    assert str(raised.value) == "replay_creation_basis_not_found"
    assert repository.created_replay_count == 0
    assert repository.requested == []


async def test_accepted_pre_creation_cancellation_leaves_replay_absent() -> None:
    repository = FakeGatheringReplayRepository()

    envelope = await service.cancel_replay_creation(
        gathering_id=GATHERING_ID,
        request_id=REQUEST_ID,
        reason_code="replay_creation_cancelled_by_requester",
        repository=repository,
    )

    assert envelope.envelope_state == "cancelled"
    assert envelope.replay_id is None
    assert repository.replay is None
    assert repository.created_replay_count == 0


# --------------------------------------------------------------------------
# 4 — envelope-scoped reconciliation
# --------------------------------------------------------------------------


async def test_ambiguous_commit_evidence_requires_reconciliation_and_creates_no_second_identity() -> None:  # noqa: E501
    repository = FakeGatheringReplayRepository(conflict_on_accept=True)

    with pytest.raises(service.ReplayCreationConflictError) as raised:
        await service.request_replay_creation(
            gathering_id=GATHERING_ID,
            request_id=REQUEST_ID,
            repository=repository,
        )

    assert str(raised.value) == "replay_creation_commit_evidence_inconclusive"
    assert len(repository.reconciliations) == 1
    assert repository.envelopes[-1]["envelope_state"] == "reconciliation_required"
    assert repository.created_replay_count == 0


async def test_reconciliation_resolves_without_creating_an_identity() -> None:
    repository = FakeGatheringReplayRepository()

    envelope = await service.resolve_replay_creation_reconciliation(
        gathering_id=GATHERING_ID,
        request_id=REQUEST_ID,
        reason_code="replay_creation_reconciliation_resolved",
        repository=repository,
    )

    assert envelope.envelope_state == "creation_requested"
    assert envelope.replay_id is None
    assert repository.created_replay_count == 0


# --------------------------------------------------------------------------
# 5 — idempotency and concurrency convergence
# --------------------------------------------------------------------------


async def test_exact_redelivery_reuses_one_identity_and_result() -> None:
    repository = FakeGatheringReplayRepository()

    first = await service.request_replay_creation(
        gathering_id=GATHERING_ID, request_id=REQUEST_ID, repository=repository
    )
    second = await service.request_replay_creation(
        gathering_id=GATHERING_ID, request_id=REQUEST_ID, repository=repository
    )

    assert first.disposition == "replay_created"
    assert first.idempotent is False
    assert second.disposition == "replay_reused"
    assert second.idempotent is True
    assert first.envelope.replay_id == second.envelope.replay_id
    assert repository.created_replay_count == 1
    assert repository.created_event_count == 1


async def test_conflicting_redelivery_fails_closed_and_does_not_replace_identity() -> None:
    repository = FakeGatheringReplayRepository()

    await service.request_replay_creation(
        gathering_id=GATHERING_ID, request_id=REQUEST_ID, repository=repository
    )
    original = deepcopy(repository.replay)
    repository.basis["output_descriptor_id"] = "a-different-descriptor"

    with pytest.raises(service.ReplayCreationConflictError):
        await service.request_replay_creation(
            gathering_id=GATHERING_ID,
            request_id=OTHER_REQUEST_ID,
            repository=repository,
        )

    assert repository.replay == original
    assert repository.created_replay_count == 1


# --------------------------------------------------------------------------
# 6 — atomic accepted creation and cardinality
# --------------------------------------------------------------------------


async def test_accepted_creation_binds_five_lineage_fields_created_event_version_one_and_hidden() -> None:  # noqa: E501
    repository = FakeGatheringReplayRepository()

    result = await service.request_replay_creation(
        gathering_id=GATHERING_ID, request_id=REQUEST_ID, repository=repository
    )

    assert result.disposition == "replay_created"
    assert result.entity_state == "hidden"
    assert result.authority_version == 1
    assert result.envelope.envelope_state == "accepted"
    assert result.envelope.replay_id is not None
    assert repository.created_event_count == 1

    assert result.lineage is not None
    assert result.lineage == service.ReplayCreationLineage(
        gathering_id=GATHERING_ID,
        recording_id=RECORDING_ID,
        completed_recording_version=7,
        recording_artifact_id=ARTIFACT_ID,
        media_id=MEDIA_ID,
    )
    # Exactly the five fields the frozen entry registration names.
    assert set(result.lineage.as_mapping()) == {
        "gathering_id",
        "recording_id",
        "completed_recording_version",
        "recording_artifact_id",
        "media_id",
    }
    assert service.IMMUTABLE_LINEAGE_FIELDS == (
        "gathering_id",
        "recording_id",
        "completed_recording_version",
        "recording_artifact_id",
        "media_id",
    )
    assert service.ACCEPTED_CREATION_ENTITY_STATE in service.ENTITY_STATE_VOCABULARY


async def test_second_request_after_identity_or_tombstone_never_creates_another() -> None:
    repository = FakeGatheringReplayRepository()

    await service.request_replay_creation(
        gathering_id=GATHERING_ID, request_id=REQUEST_ID, repository=repository
    )
    # The basis now reports what a real substrate would after acceptance.
    repository.basis["replay_identity_exists"] = True

    with pytest.raises(service.ReplayCreationRejectedError) as raised:
        await service.request_replay_creation(
            gathering_id=GATHERING_ID,
            request_id=OTHER_REQUEST_ID,
            repository=repository,
        )

    assert str(raised.value) == "replay_creation_identity_already_exists"
    assert repository.created_replay_count == 1

    repository.basis["replay_identity_exists"] = False
    repository.basis["replay_tombstone_exists"] = True
    with pytest.raises(service.ReplayCreationRejectedError):
        await service.request_replay_creation(
            gathering_id=GATHERING_ID,
            request_id=OTHER_REQUEST_ID,
            repository=repository,
        )
    assert repository.created_replay_count == 1


# --------------------------------------------------------------------------
# 7 — the Artifact deletion / creation race
# --------------------------------------------------------------------------


async def test_artifact_deletion_before_acceptance_rejects_creation() -> None:
    repository = FakeGatheringReplayRepository(
        valid_creation_basis(artifact_state="deleted")
    )

    with pytest.raises(service.ReplayCreationRejectedError) as raised:
        await service.request_replay_creation(
            gathering_id=GATHERING_ID,
            request_id=REQUEST_ID,
            repository=repository,
        )

    assert str(raised.value) == "replay_creation_artifact_not_promotion_ready"
    assert repository.replay is None
    assert repository.created_replay_count == 0


async def test_artifact_deletion_after_acceptance_cannot_mutate_the_identity() -> None:
    repository = FakeGatheringReplayRepository()

    await service.request_replay_creation(
        gathering_id=GATHERING_ID, request_id=REQUEST_ID, repository=repository
    )
    accepted = deepcopy(repository.replay)
    repository.basis["artifact_state"] = "deleted"

    with pytest.raises(service.ReplayCreationRejectedError):
        await service.request_replay_creation(
            gathering_id=GATHERING_ID,
            request_id=OTHER_REQUEST_ID,
            repository=repository,
        )

    assert repository.replay == accepted
    assert repository.created_replay_count == 1


# --------------------------------------------------------------------------
# Boundary: this phase builds a service and nothing that reaches a learner.
# --------------------------------------------------------------------------


def test_service_declares_no_route_worker_or_projection_surface() -> None:
    from pathlib import Path

    source = Path(service.__file__).read_text(encoding="utf-8")
    for forbidden in (
        "apirouter",
        "backgroundtask",
        "add_route",
        "insert into",
        "update app.",
        "delete from",
    ):
        assert forbidden not in source.lower()
