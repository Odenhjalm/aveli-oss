from __future__ import annotations

from contextlib import asynccontextmanager
from copy import deepcopy
from typing import Any

import pytest

from app.services import gathering_recording_artifact_service as service
from app.services import gathering_recording_artifact_validation_service as validation
from app.repositories import gathering_recording_artifacts as artifact_repository


pytestmark = pytest.mark.anyio("asyncio")

HANDOFF_ID = "11111111-1111-1111-1111-111111111111"
GATHERING_ID = "22222222-2222-2222-2222-222222222222"
RECORDING_ID = "33333333-3333-3333-3333-333333333333"
ATTEMPT_ID = "44444444-4444-4444-4444-444444444444"
SEGMENT_ID = "55555555-5555-5555-5555-555555555555"
START_DECISION_ID = "66666666-6666-6666-6666-666666666666"
TERMINAL_DECISION_ID = "77777777-7777-7777-7777-777777777777"
DESCRIPTOR_ID = "88888888-8888-8888-8888-888888888888"
VALIDATION_CLAIM = {
    "work_obligation_id": "99999999-9999-9999-9999-999999999999",
    "work_claim_token": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
}


def valid_handoff_basis() -> dict[str, Any]:
    return {
        "handoff_id": HANDOFF_ID,
        "gathering_id": GATHERING_ID,
        "recording_id": RECORDING_ID,
        "completed_recording_version": 5,
        "recording_authority_version": 5,
        "recording_state": "completed",
        "attempt_id": ATTEMPT_ID,
        "segment_id": SEGMENT_ID,
        "start_evidence_decision_id": START_DECISION_ID,
        "terminal_evidence_decision_id": TERMINAL_DECISION_ID,
        "output_descriptor_id": DESCRIPTOR_ID,
        "handoff_payload_fingerprint": "a" * 64,
        "attempt_matches": True,
        "segment_matches": True,
        "descriptor_matches": True,
        "start_evidence_matches": True,
        "terminal_evidence_matches": True,
        "recording_handoff_matches": True,
    }


def accepted_validation(*, fingerprint: str = "b" * 64) -> dict[str, Any]:
    return {
        "evidence_fingerprint": fingerprint,
        "source_identity_hash": "1" * 64,
        "source_version_hash": "2" * 64,
        "resolution_policy_version": "recording_output_descriptor_resolution_v1",
        "capability_profile": "recording_replay_video_source_capability_v1",
        "resolution": "resolved",
        "object_exists": True,
        "readable": True,
        "byte_count": 1024,
        "source_stable": True,
        "checksum_algorithm": "sha256",
        "checksum_digest": "3" * 64,
        "integrity_method": "second_complete_read_match",
        "checksum_status": "verified",
        "tool_build_fingerprint": "4" * 64,
        "container_status": "detected",
        "container_name": "matroska",
        "primary_video_stream_count": 1,
        "primary_video_codec": "vp8",
        "audio_codecs": ["opus"],
        "audio_stream_count": 1,
        "streams_decodable": True,
        "duration_status": "valid",
        "container_duration_ms": 60000,
        "primary_video_duration_ms": 60000,
        "capability": "supported_transcode",
        "decode_complete": True,
        "execution_status": "complete",
    }


class FakeArtifactRepository:
    def __init__(self, basis: dict[str, Any] | None = None) -> None:
        self.basis = deepcopy(basis) if basis is not None else valid_handoff_basis()
        self.artifact: dict[str, Any] | None = None
        self.intake_fingerprint: str | None = None
        self.rejected_intakes: list[dict[str, Any]] = []
        self.validation_evidence: list[dict[str, Any]] = []
        self.lifecycle_events: list[dict[str, Any]] = []
        self.promotion_request: dict[str, Any] | None = None
        self.cleanup_obligation: dict[str, Any] | None = None
        self.created_artifact_count = 0
        self.created_promotion_count = 0
        self.created_cleanup_count = 0

    @asynccontextmanager
    async def transaction(self):
        yield self

    def snapshot(self) -> dict[str, Any]:
        assert self.artifact is not None
        return deepcopy(self.artifact)

    def _transition(self, expected_version: int, next_state: str) -> None:
        assert self.artifact is not None
        assert self.artifact["authority_version"] == expected_version
        prior = self.artifact["state"]
        self.artifact["authority_version"] += 1
        self.artifact["state"] = next_state
        self.lifecycle_events.append({"prior": prior, "next": next_state})

    async def load_handoff_intake_basis_for_update(
        self, **kwargs: Any
    ) -> dict[str, Any] | None:
        if kwargs["handoff_id"] != self.basis.get("handoff_id"):
            return None
        return deepcopy(self.basis)

    async def record_rejected_intake(self, **kwargs: Any) -> dict[str, Any]:
        self.rejected_intakes.append(dict(kwargs))
        return {"rejected": True}

    async def accept_or_reuse_intake(self, **kwargs: Any) -> dict[str, Any]:
        fingerprint = kwargs["request_fingerprint"]
        if self.artifact is not None:
            if self.intake_fingerprint == fingerprint:
                return {
                    "artifact": self.snapshot(),
                    "intake": {"intake_id": "intake-1"},
                    "inserted": False,
                    "idempotent": True,
                }
            if self.artifact["state"] in service.PENDING_ARTIFACT_STATES:
                self.artifact["last_proven_pending_state"] = self.artifact["state"]
                self.artifact["state"] = "reconciliation_required"
                self.artifact["authority_version"] += 1
            return {"artifact": self.snapshot(), "conflict": True}
        self.intake_fingerprint = fingerprint
        self.artifact = {
            "artifact_id": "artifact-1",
            "gathering_id": kwargs["gathering_id"],
            "recording_id": kwargs["recording_id"],
            "completed_recording_version": kwargs["completed_recording_version"],
            "handoff_id": kwargs["handoff_id"],
            "attempt_id": kwargs["attempt_id"],
            "segment_id": kwargs["segment_id"],
            "output_descriptor_id": kwargs["output_descriptor_id"],
            "state": "validation_pending",
            "authority_version": 1,
            "validation_decision": None,
            "validation_decision_fingerprint": None,
            "review_decision": None,
            "review_decision_fingerprint": None,
            "moderation_decision": None,
            "moderation_decision_fingerprint": None,
            "retention_disposition": None,
            "retention_decision_fingerprint": None,
            "last_proven_pending_state": None,
            "completed_version": None,
            "promotion_request_id": None,
            "deleted_at": None,
            "deletion_decision_fingerprint": None,
            "reconciliation_decision_outcome": None,
            "reconciliation_request_fingerprint": None,
            "reconciliation_evidence_fingerprint": None,
            "reconciliation_resulting_state": None,
        }
        self.created_artifact_count += 1
        return {
            "artifact": self.snapshot(),
            "intake": {"intake_id": "intake-1"},
            "inserted": True,
            "idempotent": False,
        }

    async def get_artifact_for_update(self, **kwargs: Any) -> dict[str, Any] | None:
        if self.artifact is None or kwargs["artifact_id"] != self.artifact["artifact_id"]:
            return None
        return self.snapshot()

    async def record_validation_result(self, **kwargs: Any) -> dict[str, Any]:
        assert self.artifact is not None
        self.validation_evidence.append(deepcopy(kwargs))
        self._transition(kwargs["expected_version"], kwargs["next_state"])
        if kwargs["outcome"] != "retryable":
            self.artifact["validation_decision"] = kwargs["outcome"]
            self.artifact["validation_decision_fingerprint"] = kwargs[
                "evidence_fingerprint"
            ]
        return {"artifact": self.snapshot(), "idempotent": False}

    async def record_policy_gate_result(self, **kwargs: Any) -> dict[str, Any]:
        assert self.artifact is not None
        self._transition(kwargs["expected_version"], kwargs["next_state"])
        self.artifact[f"{kwargs['gate']}_decision"] = kwargs["decision"]
        self.artifact[f"{kwargs['gate']}_decision_fingerprint"] = kwargs[
            "decision_fingerprint"
        ]
        return {"artifact": self.snapshot(), "idempotent": False}

    async def record_retention_result(self, **kwargs: Any) -> dict[str, Any]:
        assert self.artifact is not None
        self._transition(kwargs["expected_version"], kwargs["next_state"])
        self.artifact["retention_disposition"] = kwargs["disposition"]
        self.artifact["retention_decision_fingerprint"] = kwargs[
            "decision_fingerprint"
        ]
        result: dict[str, Any] = {"artifact": self.snapshot(), "idempotent": False}
        if kwargs["create_promotion_request"]:
            if self.promotion_request is None:
                self.promotion_request = {"promotion_request_id": "promotion-1"}
                self.created_promotion_count += 1
            self.artifact["promotion_request_id"] = "promotion-1"
            self.artifact["completed_version"] = self.artifact["authority_version"]
            result = {
                "artifact": self.snapshot(),
                "promotion_request": deepcopy(self.promotion_request),
                "idempotent": False,
            }
        return result

    async def require_reconciliation(self, **kwargs: Any) -> dict[str, Any]:
        assert self.artifact is not None
        self.artifact["last_proven_pending_state"] = kwargs[
            "last_proven_pending_state"
        ]
        self._transition(kwargs["expected_version"], "reconciliation_required")
        self.artifact["reconciliation_decision_outcome"] = (
            "reconciliation_required"
        )
        self.artifact["reconciliation_request_fingerprint"] = kwargs[
            "evidence_fingerprint"
        ]
        self.artifact["reconciliation_evidence_fingerprint"] = kwargs[
            "evidence_fingerprint"
        ]
        self.artifact["reconciliation_resulting_state"] = (
            "reconciliation_required"
        )
        return {"artifact": self.snapshot()}

    async def resolve_reconciliation(self, **kwargs: Any) -> dict[str, Any]:
        assert self.artifact is not None
        self._transition(kwargs["expected_version"], kwargs["target_state"])
        self.artifact["last_proven_pending_state"] = None
        self.artifact["reconciliation_decision_outcome"] = "accepted"
        self.artifact["reconciliation_evidence_fingerprint"] = kwargs[
            "evidence_fingerprint"
        ]
        self.artifact["reconciliation_resulting_state"] = kwargs["target_state"]
        return {"artifact": self.snapshot()}

    async def delete_artifact_with_cleanup(self, **kwargs: Any) -> dict[str, Any]:
        assert self.artifact is not None
        historical_completion = self.artifact["completed_version"]
        self._transition(kwargs["expected_version"], "deleted")
        self.artifact["deleted_at"] = "now"
        self.artifact["deletion_decision_fingerprint"] = kwargs[
            "decision_fingerprint"
        ]
        self.artifact["completed_version"] = historical_completion
        if self.cleanup_obligation is None:
            self.cleanup_obligation = {"cleanup_obligation_id": "cleanup-1"}
            self.created_cleanup_count += 1
        return {
            "artifact": self.snapshot(),
            "cleanup_obligation": deepcopy(self.cleanup_obligation),
        }


class CommitTrackingArtifactRepository(FakeArtifactRepository):
    def __init__(self, basis: dict[str, Any] | None = None) -> None:
        super().__init__(basis)
        self.commits = 0
        self.rollbacks = 0

    @asynccontextmanager
    async def transaction(self):
        try:
            yield self
        except Exception:
            self.rollbacks += 1
            raise
        else:
            self.commits += 1


async def create_artifact(repo: FakeArtifactRepository) -> service.ArtifactSnapshot:
    result = await service.accept_recording_handoff(
        handoff_id=HANDOFF_ID,
        request_id="request-1",
        repository=repo,
    )
    assert result.artifact is not None
    return result.artifact


async def progress_to_retention(repo: FakeArtifactRepository) -> service.ArtifactSnapshot:
    artifact = await create_artifact(repo)
    result = await service.record_source_validation(
        artifact_id=artifact.artifact_id,
        **VALIDATION_CLAIM,
        evidence=accepted_validation(),
        repository=repo,
    )
    assert result.artifact is not None
    result = await service.decide_review(
        artifact_id=artifact.artifact_id, repository=repo
    )
    assert result.artifact is not None
    result = await service.decide_moderation(
        artifact_id=artifact.artifact_id, repository=repo
    )
    assert result.artifact is not None
    return result.artifact


async def test_invalid_handoff_is_rejected_without_artifact_identity() -> None:
    basis = valid_handoff_basis()
    basis["segment_matches"] = False
    repo = FakeArtifactRepository(basis)

    with pytest.raises(service.ArtifactIntakeRejectedError):
        await service.accept_recording_handoff(
            handoff_id=HANDOFF_ID,
            request_id="request-1",
            repository=repo,
        )

    assert repo.artifact is None
    assert repo.created_artifact_count == 0
    assert len(repo.rejected_intakes) == 1


async def test_owned_transaction_commits_rejection_before_raising() -> None:
    basis = valid_handoff_basis()
    basis["descriptor_matches"] = False
    repo = CommitTrackingArtifactRepository(basis)

    with pytest.raises(service.ArtifactIntakeRejectedError):
        await service.accept_recording_handoff(
            handoff_id=HANDOFF_ID,
            request_id="request-1",
            repository=repo,
        )

    assert repo.commits == 1
    assert repo.rollbacks == 0
    assert len(repo.rejected_intakes) == 1


async def test_missing_handoff_is_rejected_without_artifact_identity() -> None:
    repo = FakeArtifactRepository()

    with pytest.raises(service.ArtifactIntakeRejectedError):
        await service.accept_recording_handoff(
            handoff_id="00000000-0000-0000-0000-000000000000",
            request_id="request-1",
            repository=repo,
        )

    assert repo.artifact is None
    assert len(repo.rejected_intakes) == 1


async def test_first_valid_intake_creates_stable_artifact_and_exact_reuse() -> None:
    repo = FakeArtifactRepository()

    first = await service.accept_recording_handoff(
        handoff_id=HANDOFF_ID, request_id="request-1", repository=repo
    )
    second = await service.accept_recording_handoff(
        handoff_id=HANDOFF_ID, request_id="request-1", repository=repo
    )

    assert first.disposition == "artifact_created"
    assert first.artifact is not None
    assert first.artifact.state == "validation_pending"
    assert second.disposition == "artifact_reused"
    assert second.idempotent is True
    assert second.artifact == first.artifact
    assert repo.created_artifact_count == 1


async def test_conflicting_redelivery_fails_closed_and_does_not_replace_identity() -> None:
    repo = FakeArtifactRepository()
    artifact = await create_artifact(repo)
    repo.basis["completed_recording_version"] = 6
    repo.basis["recording_authority_version"] = 6

    with pytest.raises(service.ArtifactConflictError):
        await service.accept_recording_handoff(
            handoff_id=HANDOFF_ID,
            request_id="request-conflict",
            repository=repo,
        )

    assert repo.artifact is not None
    assert repo.artifact["artifact_id"] == artifact.artifact_id
    assert repo.artifact["state"] == "reconciliation_required"
    assert repo.created_artifact_count == 1


async def test_success_path_reaches_promotion_ready_with_one_request() -> None:
    repo = FakeArtifactRepository()
    artifact = await progress_to_retention(repo)

    assert artifact.state == "retention_pending"
    assert repo.artifact is not None
    assert repo.artifact["validation_decision"] == "accepted"
    assert repo.artifact["review_decision"] == "not_required"
    assert repo.artifact["moderation_decision"] == "not_required"

    completed = await service.decide_retention(
        artifact_id=artifact.artifact_id,
        source_preservation_confirmed=True,
        repository=repo,
    )
    replayed = await service.decide_retention(
        artifact_id=artifact.artifact_id,
        source_preservation_confirmed=True,
        repository=repo,
    )

    assert completed.artifact is not None
    assert completed.artifact.state == "promotion_ready"
    assert completed.artifact.completed_version == completed.artifact.authority_version
    assert completed.promotion_request_id == "promotion-1"
    assert replayed.idempotent is True
    assert replayed.promotion_request_id == "promotion-1"
    assert repo.created_promotion_count == 1


@pytest.mark.parametrize(
    ("change", "outcome", "state"),
    [
        ({"execution_status": "transient_failure"}, "retryable", "validation_pending"),
        ({"resolution": "missing"}, "rejected", "validation_rejected"),
        ({"checksum_status": "mismatch"}, "rejected", "validation_rejected"),
        ({"source_stable": False}, "reconciliation_required", "reconciliation_required"),
        ({"capability": "unknown"}, "reconciliation_required", "reconciliation_required"),
        ({"primary_video_stream_count": 2}, "rejected", "validation_rejected"),
    ],
)
async def test_validation_outcomes_are_deterministic(
    change: dict[str, Any], outcome: str, state: str
) -> None:
    repo = FakeArtifactRepository()
    artifact = await create_artifact(repo)
    evidence = accepted_validation()
    evidence.update(change)

    result = await service.record_source_validation(
        artifact_id=artifact.artifact_id,
        **VALIDATION_CLAIM,
        evidence=evidence,
        repository=repo,
    )

    assert result.disposition == f"validation_{outcome}"
    assert result.artifact is not None
    assert result.artifact.state == state
    assert repo.created_promotion_count == 0


async def test_retryable_validation_records_evidence_without_gate_decision() -> None:
    repo = FakeArtifactRepository()
    artifact = await create_artifact(repo)
    evidence = accepted_validation()
    evidence["execution_status"] = "transient_failure"

    result = await service.record_source_validation(
        artifact_id=artifact.artifact_id,
        **VALIDATION_CLAIM,
        evidence=evidence,
        repository=repo,
    )

    assert result.artifact is not None
    assert result.artifact.state == "validation_pending"
    assert result.artifact.validation_decision is None
    assert len(repo.validation_evidence) == 1


async def test_artifact_authority_recomputes_validation_evidence_fingerprint() -> None:
    first_repo = FakeArtifactRepository()
    first = await create_artifact(first_repo)
    supplied = accepted_validation(fingerprint="f" * 64)
    await service.record_source_validation(
        artifact_id=first.artifact_id,
        **VALIDATION_CLAIM,
        evidence=supplied,
        repository=first_repo,
    )
    first_fingerprint = first_repo.validation_evidence[0]["evidence_fingerprint"]
    assert first_fingerprint != supplied["evidence_fingerprint"]

    second_repo = FakeArtifactRepository()
    second = await create_artifact(second_repo)
    changed = accepted_validation(fingerprint="f" * 64)
    changed["byte_count"] = 2048
    await service.record_source_validation(
        artifact_id=second.artifact_id,
        **VALIDATION_CLAIM,
        evidence=changed,
        repository=second_repo,
    )
    assert second_repo.validation_evidence[0]["evidence_fingerprint"] != (
        first_fingerprint
    )


async def test_exact_accepted_validation_replay_reuses_authority_decision() -> None:
    repo = FakeArtifactRepository()
    artifact = await create_artifact(repo)
    evidence = accepted_validation(fingerprint="f" * 64)

    first = await service.record_source_validation(
        artifact_id=artifact.artifact_id,
        **VALIDATION_CLAIM,
        evidence=evidence,
        repository=repo,
    )
    replay = await service.record_source_validation(
        artifact_id=artifact.artifact_id,
        **VALIDATION_CLAIM,
        evidence=evidence,
        repository=repo,
    )

    assert first.artifact is not None
    assert first.artifact.state == "review_pending"
    assert replay.disposition == "validation_accepted_reused"
    assert replay.idempotent is True
    assert replay.artifact == first.artifact
    assert len(repo.validation_evidence) == 1


@pytest.mark.parametrize(
    "change",
    [
        {"resolution": "missing", "execution_status": "complete"},
        {"execution_status": "transient_failure"},
        {"resolution": "ambiguous", "execution_status": "complete"},
    ],
)
async def test_pre_resolution_outcomes_allow_absent_source_hashes(
    change: dict[str, Any],
) -> None:
    repo = FakeArtifactRepository()
    artifact = await create_artifact(repo)
    evidence = accepted_validation()
    evidence.update(change)
    evidence["source_identity_hash"] = None
    evidence["source_version_hash"] = None
    evidence["decode_complete"] = False
    evidence["decode_eof_result"] = (
        "retryable"
        if evidence["execution_status"] == "transient_failure"
        else "reconciliation_required"
    )

    result = await service.record_source_validation(
        artifact_id=artifact.artifact_id,
        **VALIDATION_CLAIM,
        evidence=evidence,
        repository=repo,
    )

    assert result.artifact is not None
    assert result.artifact.state in {
        "validation_pending",
        "validation_rejected",
        "reconciliation_required",
    }
    protected = repo.validation_evidence[0]["protected_evidence"]
    assert protected["source_identity_fingerprint"] is None
    assert protected["source_version_fingerprint"] is None


async def test_not_required_requires_artifact_policy_evaluator() -> None:
    repo = FakeArtifactRepository()
    artifact = await create_artifact(repo)
    await service.record_source_validation(
        artifact_id=artifact.artifact_id,
        **VALIDATION_CLAIM,
        evidence=accepted_validation(),
        repository=repo,
    )

    with pytest.raises(service.ArtifactPolicyError):
        await service.decide_review(
            artifact_id=artifact.artifact_id,
            decision="not_required",
            actor_class="teacher",
            repository=repo,
        )

    assert repo.artifact is not None
    assert repo.artifact["state"] == "review_pending"


async def test_unregistered_review_and_moderation_profiles_fail_closed() -> None:
    repo = FakeArtifactRepository()
    artifact = await create_artifact(repo)
    await service.record_source_validation(
        artifact_id=artifact.artifact_id,
        **VALIDATION_CLAIM,
        evidence=accepted_validation(),
        repository=repo,
    )
    with pytest.raises(service.ArtifactPolicyError, match="profile_not_registered"):
        await service.decide_review(
            artifact_id=artifact.artifact_id,
            decision="rejected",
            policy_evidence_ref="unratified_review_profile",
            repository=repo,
        )
    await service.decide_review(
        artifact_id=artifact.artifact_id, repository=repo
    )
    with pytest.raises(service.ArtifactPolicyError, match="profile_not_registered"):
        await service.decide_moderation(
            artifact_id=artifact.artifact_id,
            decision="rejected",
            policy_evidence_ref="unratified_moderation_profile",
            repository=repo,
        )
    assert repo.created_promotion_count == 0


async def test_rejected_validation_is_retained_without_promotion() -> None:
    repo = FakeArtifactRepository()
    artifact = await create_artifact(repo)
    evidence = accepted_validation()
    evidence["checksum_status"] = "mismatch"
    rejected = await service.record_source_validation(
        artifact_id=artifact.artifact_id,
        **VALIDATION_CLAIM,
        evidence=evidence,
        repository=repo,
    )
    assert rejected.artifact is not None
    assert rejected.artifact.state == "validation_rejected"
    retained = await service.retain_rejected_artifact(
        artifact_id=artifact.artifact_id,
        source_preservation_confirmed=True,
        repository=repo,
    )
    assert retained.artifact is not None
    assert retained.artifact.state == "retained_only"
    assert repo.created_promotion_count == 0


async def test_reconciliation_returns_only_to_last_proven_pending_stage() -> None:
    repo = FakeArtifactRepository()
    artifact = await create_artifact(repo)

    required = await service.require_reconciliation(
        artifact_id=artifact.artifact_id,
        reason_code="artifact_source_ambiguous",
        evidence_fingerprint="c" * 64,
        repository=repo,
    )
    resolved = await service.resolve_reconciliation(
        artifact_id=artifact.artifact_id,
        evidence_fingerprint="d" * 64,
        repository=repo,
    )

    assert required.artifact is not None
    assert required.artifact.state == "reconciliation_required"
    assert resolved.artifact is not None
    assert resolved.artifact.state == "validation_pending"


async def test_reconciliation_exact_replay_is_idempotent_and_conflict_fails_closed() -> None:
    repo = FakeArtifactRepository()
    artifact = await create_artifact(repo)
    evidence = "c" * 64
    await service.require_reconciliation(
        artifact_id=artifact.artifact_id,
        reason_code="artifact_source_ambiguous",
        evidence_fingerprint=evidence,
        repository=repo,
    )
    replay = await service.require_reconciliation(
        artifact_id=artifact.artifact_id,
        reason_code="artifact_source_ambiguous",
        evidence_fingerprint=evidence,
        repository=repo,
    )
    assert replay.idempotent is True
    with pytest.raises(service.ArtifactConflictError):
        await service.require_reconciliation(
            artifact_id=artifact.artifact_id,
            reason_code="artifact_source_conflicting",
            evidence_fingerprint="d" * 64,
            repository=repo,
        )

    await service.resolve_reconciliation(
        artifact_id=artifact.artifact_id,
        evidence_fingerprint=evidence,
        repository=repo,
    )
    resolved_replay = await service.resolve_reconciliation(
        artifact_id=artifact.artifact_id,
        evidence_fingerprint=evidence,
        repository=repo,
    )
    assert resolved_replay.idempotent is True


async def test_retention_unknown_or_hold_fails_closed_to_reconciliation() -> None:
    repo = FakeArtifactRepository()
    artifact = await progress_to_retention(repo)

    result = await service.decide_retention(
        artifact_id=artifact.artifact_id,
        source_preservation_confirmed=True,
        hold_status_known=False,
        repository=repo,
    )

    assert result.artifact is not None
    assert result.artifact.state == "reconciliation_required"
    assert repo.created_promotion_count == 0


async def test_guarded_deletion_creates_cleanup_without_cascading_owners() -> None:
    repo = FakeArtifactRepository()
    artifact = await progress_to_retention(repo)
    completed = await service.decide_retention(
        artifact_id=artifact.artifact_id,
        source_preservation_confirmed=True,
        repository=repo,
    )
    assert completed.artifact is not None
    historical_completion = completed.artifact.completed_version

    deleted = await service.delete_artifact(
        artifact_id=artifact.artifact_id,
        authority_evidence_ref="privacy_authority_decision_1",
        requester_class="system",
        requester_authority_proven=True,
        hold_status_known=True,
        active_hold_blocks=False,
        source_conflict=False,
        media_dependency_status="accepted_dependency_closed",
        protected_references_resolved=True,
        cleanup_target_ref="opaque-source-association-1",
        repository=repo,
    )
    replayed = await service.delete_artifact(
        artifact_id=artifact.artifact_id,
        authority_evidence_ref="privacy_authority_decision_1",
        requester_class="system",
        requester_authority_proven=True,
        hold_status_known=True,
        active_hold_blocks=False,
        source_conflict=False,
        media_dependency_status="accepted_dependency_closed",
        protected_references_resolved=True,
        cleanup_target_ref="opaque-source-association-1",
        repository=repo,
    )

    assert deleted.artifact is not None
    assert deleted.artifact.state == "deleted"
    assert deleted.artifact.completed_version == historical_completion
    assert deleted.cleanup_obligation_id == "cleanup-1"
    assert replayed.idempotent is True
    assert repo.created_cleanup_count == 1
    assert repo.created_artifact_count == 1
    assert repo.created_promotion_count == 1


@pytest.mark.parametrize(
    "blocked",
    [
        {"requester_authority_proven": False},
        {"hold_status_known": False},
        {"active_hold_blocks": True},
        {"source_conflict": True},
        {"media_dependency_status": "accepted_dependency_open"},
        {"media_dependency_status": "unknown"},
        {"protected_references_resolved": False},
    ],
)
async def test_deletion_guards_fail_closed(blocked: dict[str, Any]) -> None:
    repo = FakeArtifactRepository()
    artifact = await create_artifact(repo)
    arguments: dict[str, Any] = {
        "artifact_id": artifact.artifact_id,
        "authority_evidence_ref": "privacy_authority_decision_1",
        "requester_class": "system",
        "requester_authority_proven": True,
        "hold_status_known": True,
        "active_hold_blocks": False,
        "source_conflict": False,
        "media_dependency_status": "not_accepted",
        "protected_references_resolved": True,
        "cleanup_target_ref": "opaque-source-association-1",
        "repository": repo,
    }
    arguments.update(blocked)

    with pytest.raises(service.ArtifactDeletionBlockedError):
        await service.delete_artifact(**arguments)

    assert repo.artifact is not None
    assert repo.artifact["state"] == "validation_pending"
    assert repo.created_cleanup_count == 0


def test_transition_matrix_preserves_completion_and_terminal_deletion() -> None:
    service.validate_artifact_transition("validation_pending", "review_pending")
    service.validate_artifact_transition("retention_pending", "promotion_ready")
    service.validate_artifact_transition("promotion_ready", "deleted")

    with pytest.raises(service.ArtifactTransitionError):
        service.validate_artifact_transition("promotion_ready", "retention_pending")
    with pytest.raises(service.ArtifactTransitionError):
        service.validate_artifact_transition("deleted", "validation_pending")
    with pytest.raises(service.ArtifactTransitionError):
        service.validate_artifact_transition("review_rejected", "review_pending")


def test_validation_safe_summary_excludes_protected_evidence_values() -> None:
    evidence = service.SourceValidationEvidence.from_mapping(accepted_validation())
    rendered = repr(evidence.safe_summary()).lower()

    for forbidden in (
        "signed_url",
        "storage_path",
        "provider_object_id",
        "checksum_value",
        "checksum_digest",
        "source_identity_hash",
        "source_version_hash",
        "tool_build_fingerprint",
        "byte_count",
        "duration_ms",
        "raw_probe",
        "video_bytes",
    ):
        assert forbidden not in rendered


@pytest.mark.parametrize(
    ("result", "expected"),
    [
        (
            validation.ArtifactSourceValidationResult(
                outcome="retryable",
                reason_code="artifact_source_resolution_retryable",
                resolution_policy_version="recording_output_descriptor_resolution_v1",
            ),
            "retryable",
        ),
        (
            validation.ArtifactSourceValidationResult(
                outcome="reconciliation_required",
                reason_code="artifact_source_resolution_ambiguous",
                resolution_policy_version="recording_output_descriptor_resolution_v1",
            ),
            "reconciliation_required",
        ),
        (
            validation.ArtifactSourceValidationResult(
                outcome="rejected",
                reason_code="artifact_source_conclusively_absent",
                resolution_policy_version="recording_output_descriptor_resolution_v1",
            ),
            "rejected",
        ),
    ],
)
def test_validator_pre_resolution_mapping_preserves_nonaccepted_outcome(
    result: validation.ArtifactSourceValidationResult,
    expected: str,
) -> None:
    mapped = result.to_source_validation_evidence_mapping()
    evidence = service.SourceValidationEvidence.from_mapping(mapped)

    assert evidence.classify() == expected
    stored = artifact_repository._validation_storage_values(  # noqa: SLF001
        evidence.protected_evidence()
    )
    assert stored["source_identity_fingerprint"] is None
    assert stored["source_version_fingerprint"] is None
    assert stored["checksum_algorithm"] is None
    assert stored["checksum_digest"] is None
    assert stored["integrity_method"] is None
    assert stored["decode_eof_result"] in {
        "retryable",
        "reconciliation_required",
    }


def test_validator_accepted_mapping_satisfies_full_slot_evidence_shape() -> None:
    result = validation.ArtifactSourceValidationResult(
        outcome="accepted",
        reason_code="artifact_source_validation_accepted",
        resolution_policy_version="recording_output_descriptor_resolution_v1",
        source_identity_sha256="1" * 64,
        source_version_sha256="2" * 64,
        checksum_algorithm="sha256",
        sha256_digest="3" * 64,
        byte_count=2048,
        checksum_verified=True,
        stable_source_confirmed=True,
        capability="supported_transcode",
        container_format="matroska",
        primary_video_codec="vp8",
        audio_codecs=("opus",),
        duration_seconds=60.0,
        container_duration_seconds=60.0,
        primary_video_duration_seconds=60.0,
        primary_video_stream_count=1,
        audio_stream_count=1,
        integrity_method="second_complete_read_match",
        toolchain_version="ffmpeg-7.1",
        toolchain_configuration_sha256="4" * 64,
        decoded_stream_indexes=(0, 1),
        decode_reached_eof=True,
    )
    evidence = service.SourceValidationEvidence.from_mapping(
        result.to_source_validation_evidence_mapping()
    )

    assert evidence.classify() == "accepted"
    stored = artifact_repository._validation_storage_values(  # noqa: SLF001
        evidence.protected_evidence()
    )
    assert stored["checksum_algorithm"] == "sha256"
    assert stored["checksum_digest"] == "3" * 64
    assert stored["decode_eof_result"] == "accepted"
    assert stored["duration_ms"] == 60000
