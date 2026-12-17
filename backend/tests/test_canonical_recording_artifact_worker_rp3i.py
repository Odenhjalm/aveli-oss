from __future__ import annotations

from dataclasses import replace
import inspect
import logging
from pathlib import Path
from typing import Any

import pytest

from app.repositories import gathering_recording_artifacts as artifact_repository
from app.repositories import gathering_recordings as recording_repository
from app.services import gathering_recording_artifact_service as artifact_authority
from app.services import gathering_recording_artifact_worker as worker
from app.services.gathering_recording_artifact_source_resolver import (
    OpaqueRecordingOutputDescriptor,
    ProtectedSourceFetchFailure,
)
from tests._symlinks import requires_symlinks


pytestmark = pytest.mark.anyio("asyncio")


class _FakeConn:
    def __init__(self) -> None:
        self.commits = 0
        self.rollbacks = 0

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        self.rollbacks += 1


class _ConnectionContext:
    def __init__(self, conn: _FakeConn) -> None:
        self.conn = conn

    async def __aenter__(self) -> _FakeConn:
        return self.conn

    async def __aexit__(self, exc_type, exc, tb) -> None:  # noqa: ANN001
        return None


class _FakePool:
    def __init__(self) -> None:
        self.connections: list[_FakeConn] = []

    def connection(self) -> _ConnectionContext:
        conn = _FakeConn()
        self.connections.append(conn)
        return _ConnectionContext(conn)


def _descriptor(**changes: Any) -> OpaqueRecordingOutputDescriptor:
    value = OpaqueRecordingOutputDescriptor(
        descriptor_id="descriptor-1",
        gathering_id="gathering-1",
        recording_id="recording-1",
        completed_recording_version=2,
        attempt_id="attempt-1",
        segment_id="segment-1",
        start_evidence_decision_id="start-decision-1",
        terminal_evidence_decision_id="terminal-decision-1",
        resolution_version=1,
        source_evidence_status="present",
    )
    return replace(value, **changes)


def _coordinates(**changes: Any) -> worker.ProtectedDescriptorCoordinates:
    values: dict[str, Any] = {
        "descriptor_id": "descriptor-1",
        "provider_name": "livekit",
        "provider_object_identity": "provider-object-1",
        "storage_namespace": "recordings",
        "storage_object_key": "source.mp4",
        "storage_object_version": "source-v1",
        "size_hint_bytes": None,
    }
    values.update(changes)
    return worker.ProtectedDescriptorCoordinates(**values)


async def _fetch_failure(
    fetcher: worker.ProtectedLocalArtifactSourceFetcher,
    *,
    descriptor: OpaqueRecordingOutputDescriptor | None = None,
) -> ProtectedSourceFetchFailure:
    with pytest.raises(ProtectedSourceFetchFailure) as raised:
        await fetcher.materialize(descriptor or _descriptor())
    return raised.value


async def test_protected_local_fetcher_resolves_only_regular_file_below_root(
    tmp_path: Path,
) -> None:
    source = tmp_path / "recordings" / "source.mp4"
    source.parent.mkdir()
    source.write_bytes(b"canonical-recording-source")
    fetcher = worker.ProtectedLocalArtifactSourceFetcher(
        root=tmp_path,
        coordinates=_coordinates(size_hint_bytes=source.stat().st_size),
    )

    material = await fetcher.materialize(_descriptor())
    observed = await fetcher.observe(_descriptor(), material)

    assert material.local_path == source
    assert material.authoritative_size_bytes == source.stat().st_size
    assert material.independently_trusted_sha256 is None
    assert observed.source_identity == material.source_identity
    assert observed.source_version == material.source_version
    assert "recordings/source.mp4" not in material.source_identity


async def test_protected_local_fetcher_classifies_missing_source_as_rejected(
    tmp_path: Path,
) -> None:
    (tmp_path / "recordings").mkdir()
    failure = await _fetch_failure(
        worker.ProtectedLocalArtifactSourceFetcher(
            root=tmp_path,
            coordinates=_coordinates(),
        )
    )

    assert failure.outcome == "rejected"
    assert failure.reason_code == "artifact_source_conclusively_absent"


async def test_protected_local_fetcher_fails_closed_on_provider_size_conflict(
    tmp_path: Path,
) -> None:
    source = tmp_path / "recordings" / "source.mp4"
    source.parent.mkdir()
    source.write_bytes(b"canonical-recording-source")
    failure = await _fetch_failure(
        worker.ProtectedLocalArtifactSourceFetcher(
            root=tmp_path,
            coordinates=_coordinates(size_hint_bytes=source.stat().st_size + 1),
        )
    )

    assert failure.outcome == "reconciliation_required"
    assert failure.reason_code == "artifact_source_provider_size_evidence_conflict"


@pytest.mark.parametrize(
    "coordinate",
    ("../outside.mp4", "/absolute/source.mp4", "folder\\source.mp4"),
)
async def test_protected_local_fetcher_rejects_traversal_and_non_posix_coordinates(
    tmp_path: Path,
    coordinate: str,
) -> None:
    failure = await _fetch_failure(
        worker.ProtectedLocalArtifactSourceFetcher(
            root=tmp_path,
            coordinates=_coordinates(
                storage_namespace=None,
                storage_object_key=coordinate,
            ),
        )
    )

    assert failure.outcome == "reconciliation_required"
    assert failure.reason_code == "artifact_source_coordinate_invalid"


@requires_symlinks
@pytest.mark.parametrize("symlink_position", ("parent", "final"))
async def test_protected_local_fetcher_rejects_parent_and_final_symlinks(
    tmp_path: Path,
    symlink_position: str,
) -> None:
    target_dir = tmp_path / "target"
    target_dir.mkdir()
    target = target_dir / "source.mp4"
    target.write_bytes(b"canonical-recording-source")
    if symlink_position == "parent":
        (tmp_path / "recordings").symlink_to(target_dir, target_is_directory=True)
    else:
        (tmp_path / "recordings").mkdir()
        (tmp_path / "recordings" / "source.mp4").symlink_to(target)
    failure = await _fetch_failure(
        worker.ProtectedLocalArtifactSourceFetcher(
            root=tmp_path,
            coordinates=_coordinates(),
        )
    )

    assert failure.outcome == "rejected"
    assert failure.reason_code == "artifact_source_symlink_rejected"


async def test_protected_source_delete_is_idempotent_and_never_escapes_root(
    tmp_path: Path,
) -> None:
    source = tmp_path / "recordings" / "source.mp4"
    source.parent.mkdir()
    source.write_bytes(b"canonical-recording-source")
    fetcher = worker.ProtectedLocalArtifactSourceFetcher(
        root=tmp_path,
        coordinates=_coordinates(),
    )

    await fetcher.delete_source()
    await fetcher.delete_source()

    assert not source.exists()
    assert source.parent.is_dir()


class _HandoffRepository:
    def __init__(self, claimed: dict[str, Any] | None) -> None:
        self.claimed = claimed
        self.events: list[dict[str, Any]] = []

    async def claim_artifact_handoff(self, **kwargs: Any) -> dict[str, Any] | None:
        kwargs.pop("conn")
        claimed, self.claimed = self.claimed, None
        return claimed

    async def append_artifact_handoff_event(self, **kwargs: Any) -> dict[str, Any]:
        kwargs.pop("conn")
        self.events.append(kwargs)
        return kwargs


class _HandoffAuthority:
    def __init__(self, failure: Exception | None = None) -> None:
        self.failure = failure
        self.calls: list[dict[str, Any]] = []

    async def accept_recording_handoff(self, **kwargs: Any) -> dict[str, Any]:
        kwargs.pop("conn")
        self.calls.append(kwargs)
        if self.failure is not None:
            raise self.failure
        return {"artifact_id": "ARTIFACT_PRIVATE_ID"}


def _handoff(*, attempts: int = 1) -> dict[str, Any]:
    return {
        "id": "handoff-1",
        "delivery_attempts": attempts,
        "recording_id": "recording-private",
        "gathering_id": "gathering-private",
        "output_descriptor_id": "descriptor-private",
    }


async def test_handoff_acceptance_records_delivery_and_receiver_acceptance() -> None:
    repository = _HandoffRepository(_handoff())
    authority = _HandoffAuthority()
    pool = _FakePool()

    decision = await worker.process_next_artifact_handoff(
        recording_repository=repository,
        authority=authority,
        connection_pool=pool,
    )

    assert decision.status == "succeeded"
    assert authority.calls == [
        {"handoff_id": "handoff-1", "request_id": "handoff:handoff-1"}
    ]
    assert [item["delivery_state"] for item in repository.events] == [
        "delivered",
        "receiver_accepted",
    ]
    assert all(connection.commits == 1 for connection in pool.connections)


@pytest.mark.parametrize(
    ("failure", "status", "delivery_state"),
    (
        (
            artifact_authority.ArtifactIntakeRejectedError(
                "artifact_intake_lineage_rejected"
            ),
            "rejected",
            "receiver_rejected",
        ),
        (
            artifact_authority.ArtifactConflictError(
                "artifact_intake_redelivery_conflict"
            ),
            "reconciliation_required",
            "reconciliation_required",
        ),
    ),
)
async def test_handoff_authority_rejection_and_conflict_are_terminally_classified(
    failure: Exception,
    status: str,
    delivery_state: str,
) -> None:
    repository = _HandoffRepository(_handoff())
    pool = _FakePool()

    decision = await worker.process_next_artifact_handoff(
        recording_repository=repository,
        authority=_HandoffAuthority(failure),
        connection_pool=pool,
    )

    assert decision.status == status
    assert repository.events[-1]["delivery_state"] == delivery_state
    assert repository.events[-1]["next_attempt_at"] is None
    # Intake rejection/conflict evidence is committed before transport state.
    assert pool.connections[1].commits == 1


@pytest.mark.parametrize(
    ("attempts", "expected_state", "has_retry_at"),
    ((1, "retry_wait", True), (1_000_000, "reconciliation_required", False)),
)
async def test_handoff_unknown_result_retries_then_requires_reconciliation(
    attempts: int,
    expected_state: str,
    has_retry_at: bool,
) -> None:
    repository = _HandoffRepository(_handoff(attempts=attempts))

    decision = await worker.process_next_artifact_handoff(
        recording_repository=repository,
        authority=_HandoffAuthority(RuntimeError("PRIVATE/path?token=secret")),
        connection_pool=_FakePool(),
    )

    assert decision.status == expected_state
    assert decision.reason_code == "recording_artifact_worker_processing_error"
    assert repository.events[-1]["delivery_state"] == expected_state
    assert (repository.events[-1]["next_attempt_at"] is not None) is has_retry_at


class _StaleClaimRepository:
    def __init__(self) -> None:
        self.finish_calls: list[dict[str, Any]] = []

    async def claim_next_artifact_work(self, **kwargs: Any) -> dict[str, Any]:
        kwargs.pop("conn")
        return {
            "obligation_id": "OBLIGATION_PRIVATE_ID",
            "artifact_id": "ARTIFACT_PRIVATE_ID",
            "work_kind": "review_policy",
            "artifact_state": "review_pending",
            "claim_token": "CLAIM_PRIVATE_TOKEN",
            "attempt_number": 1,
            "max_attempts": 3,
        }

    async def assert_artifact_work_claim(self, **kwargs: Any) -> None:
        kwargs.pop("conn")
        return None

    async def finish_claimed_artifact_work(self, **kwargs: Any) -> dict[str, Any]:
        kwargs.pop("conn")
        self.finish_calls.append(kwargs)
        return kwargs


class _NeverCalledAuthority:
    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"authority must not be called after stale claim: {name}")


async def test_stale_work_claim_is_fenced_before_artifact_decision() -> None:
    repository = _StaleClaimRepository()

    decision = await worker.process_next_artifact_work(
        repository=repository,
        authority=_NeverCalledAuthority(),
        connection_pool=_FakePool(),
    )

    assert decision.status == "stale"
    assert decision.reason_code == "artifact_work_claim_stale"
    assert repository.finish_calls == []


class _RecoveryArtifactRepository:
    async def release_stale_artifact_work(self, **kwargs: Any) -> list[dict[str, Any]]:
        kwargs.pop("conn")
        return [
            {
                "obligation_id": "retry-obligation",
                "artifact_id": "retry-artifact",
                "work_kind": "source_validation",
                "obligation_state": "retry_wait",
            },
            {
                "obligation_id": "reconcile-obligation",
                "artifact_id": "reconcile-artifact",
                "work_kind": "source_validation",
                "obligation_state": "reconciliation_required",
            },
            {
                "obligation_id": "cleanup-obligation",
                "artifact_id": "cleanup-artifact",
                "work_kind": "source_cleanup",
                "obligation_state": "reconciliation_required",
            },
        ]


class _RecoveryRecordingRepository:
    async def release_stale_artifact_handoffs(self, **kwargs: Any) -> int:
        kwargs.pop("conn")
        return 2


class _RecoveryAuthority:
    def __init__(self) -> None:
        self.reconciliations: list[dict[str, Any]] = []

    async def require_reconciliation(self, **kwargs: Any) -> dict[str, Any]:
        kwargs.pop("conn")
        self.reconciliations.append(kwargs)
        return kwargs


async def test_stale_recovery_retries_or_reconciles_without_cleanup_escalation() -> None:
    authority = _RecoveryAuthority()
    pool = _FakePool()

    recovered = await worker.recover_stale_work(
        artifact_repository=_RecoveryArtifactRepository(),
        recording_repository=_RecoveryRecordingRepository(),
        authority=authority,
        connection_pool=pool,
        limit=5,
    )

    assert recovered == 5
    assert [item["artifact_id"] for item in authority.reconciliations] == [
        "reconcile-artifact"
    ]
    assert pool.connections[0].commits == 1


class _DeferredWorkRepository:
    def __init__(self) -> None:
        self.claimed = False

    async def claim_next_artifact_work(self, **kwargs: Any) -> dict[str, Any] | None:
        kwargs.pop("conn")
        if self.claimed:
            return None
        self.claimed = True
        return {
            "obligation_id": "OBLIGATION_PRIVATE_IDENTIFIER",
            "artifact_id": "ARTIFACT_PRIVATE_IDENTIFIER",
            "recording_id": "RECORDING_PRIVATE_IDENTIFIER",
            "gathering_id": "GATHERING_PRIVATE_IDENTIFIER",
            "claim_token": "CLAIM_PRIVATE_IDENTIFIER",
            "work_kind": "unsupported_policy",
            "attempt_number": 1,
            "max_attempts": 3,
        }

    async def finish_claimed_artifact_work(self, **kwargs: Any) -> dict[str, Any]:
        kwargs.pop("conn")
        return {**kwargs, "obligation_state": kwargs["state"]}


async def test_worker_logs_and_metrics_are_privacy_safe_and_cross_authority_free(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.INFO, logger=worker.__name__):
        decision = await worker.process_next_artifact_work(
            repository=_DeferredWorkRepository(),
            authority=_NeverCalledAuthority(),
            connection_pool=_FakePool(),
        )

    assert decision.status == "retry_wait"
    rendered = "\n".join(
        record.getMessage() + str(record.__dict__) for record in caplog.records
    )
    for forbidden in (
        "OBLIGATION_PRIVATE_IDENTIFIER",
        "ARTIFACT_PRIVATE_IDENTIFIER",
        "RECORDING_PRIVATE_IDENTIFIER",
        "GATHERING_PRIVATE_IDENTIFIER",
        "CLAIM_PRIVATE_IDENTIFIER",
    ):
        assert forbidden not in rendered
    structured = caplog.records[-1].canonical_recording_artifact_worker
    assert structured["identifier_logged"] is False
    assert structured["provider_coordinate_logged"] is False
    assert structured["storage_coordinate_logged"] is False
    assert structured["checksum_logged"] is False
    assert structured["probe_output_logged"] is False
    assert structured["private_content_logged"] is False
    assert structured["media_mutation"] is False
    assert structured["replay_mutation"] is False
    metrics = worker.get_metrics()
    assert metrics["artifact_authority_owned_by_worker"] is False
    assert metrics["provider_coordinate_exposed"] is False
    assert metrics["storage_coordinate_exposed"] is False
    assert metrics["media_mutation"] is False
    assert metrics["replay_mutation"] is False


async def test_worker_is_disabled_by_default_and_verification_mode_suppresses_writes(
    caplog: pytest.LogCaptureFixture,
) -> None:
    await worker.stop_worker()
    with caplog.at_level(logging.INFO, logger=worker.__name__):
        await worker.start_worker(enabled=False)
    assert worker.get_metrics()["worker_running"] is False
    assert caplog.records[-1].canonical_recording_artifact_worker["result"] == (
        "disabled"
    )

    await worker.start_worker(enabled=True, verification_mode=True)
    try:
        metrics = worker.get_metrics()
        assert metrics["worker_running"] is True
        assert metrics["verification_mode"] is True
        assert metrics["write_suppressed"] is True
    finally:
        await worker.stop_worker()


async def test_repository_claim_apis_are_skip_locked_versioned_and_token_fenced() -> None:
    claim_source = inspect.getsource(artifact_repository.claim_next_artifact_work).lower()
    finish_source = inspect.getsource(
        artifact_repository.finish_claimed_artifact_work
    ).lower()
    stale_source = inspect.getsource(
        artifact_repository.release_stale_artifact_work
    ).lower()
    handoff_source = inspect.getsource(
        recording_repository.claim_artifact_handoff
    ).lower()
    stale_handoff_source = inspect.getsource(
        recording_repository.release_stale_artifact_handoffs
    ).lower()

    assert "for update of obligation skip locked" in claim_source
    assert "authority_version=authority_version+1" in claim_source
    assert "claim_token" in claim_source
    assert "claim_token=%s::uuid" in finish_source
    assert "authority_version=%s" in finish_source
    assert "obligation_state='claimed'" in finish_source
    assert "for update skip locked" in stale_source
    assert "reconciliation_required" in stale_source
    assert "for update skip locked" in handoff_source
    assert "delivery_state='processing'" in handoff_source
    assert "delivery_state = 'processing'" in stale_handoff_source
    assert "recording_artifact_handoff_stale_lease_recovered" in stale_handoff_source


async def test_worker_has_no_media_or_replay_identity_or_delivery_surface() -> None:
    source = inspect.getsource(worker).lower()

    assert "media_id" not in source
    assert "replay_id" not in source
    assert "signed_url" not in source
    assert "authorization_header" not in source
    assert set(worker.RecordingArtifactWorkerDecision.__dataclass_fields__) == {
        "status",
        "reason_code",
        "work_kind",
    }




def _descriptor_basis(**changes: Any) -> dict[str, Any]:
    """One row as `_load_descriptor_basis` hands it to `_opaque_descriptor`."""

    value: dict[str, Any] = {
        "descriptor_id": "descriptor-1",
        "gathering_id": "gathering-1",
        "recording_id": "recording-1",
        "precompletion_recording_version": 5,
        "completed_recording_version": 7,
        "attempt_id": "attempt-1",
        "segment_id": "segment-1",
        "start_evidence_decision_id": "start-decision-1",
        "terminal_evidence_decision_id": "terminal-decision-1",
        "resolution_version": 1,
        "resolution_policy_version": "recording_output_descriptor_resolution_v1",
        "source_evidence_status": "present",
    }
    value.update(changes)
    return value


def test_descriptor_accepts_the_two_version_completion_delta() -> None:
    descriptor = worker._opaque_descriptor(_descriptor_basis())

    assert descriptor.completed_recording_version == 7
    assert descriptor.descriptor_id == "descriptor-1"
    assert descriptor.source_evidence_status == "present"


@pytest.mark.parametrize("delta", [0, 1, 3, 4])
def test_descriptor_rejects_every_delta_other_than_two(delta: int) -> None:
    basis = _descriptor_basis(completed_recording_version=5 + delta)

    with pytest.raises(worker.RecordingArtifactWorkerError) as raised:
        worker._opaque_descriptor(basis)

    assert raised.value.reason_code == "artifact_source_recording_version_conflict"


def test_descriptor_delta_holds_away_from_the_production_numbers() -> None:

    for precompletion in (0, 1, 4, 5, 99, 1_000):
        accepted = worker._opaque_descriptor(
            _descriptor_basis(
                precompletion_recording_version=precompletion,
                completed_recording_version=precompletion + 2,
            )
        )
        assert accepted.completed_recording_version == precompletion + 2

        with pytest.raises(worker.RecordingArtifactWorkerError):
            worker._opaque_descriptor(
                _descriptor_basis(
                    precompletion_recording_version=precompletion,
                    completed_recording_version=precompletion + 1,
                )
            )
