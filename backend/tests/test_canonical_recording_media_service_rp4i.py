from __future__ import annotations

from contextlib import asynccontextmanager
import hashlib
import json
from uuid import UUID, uuid4

import pytest

from app.services import gathering_recording_media_service as service


pytestmark = pytest.mark.anyio("asyncio")


def _fingerprint(value: dict[str, object]) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _basis(*, artifact_state: str = "promotion_ready") -> dict[str, object]:
    ids = {
        name: str(uuid4())
        for name in (
            "request",
            "artifact",
            "gathering",
            "recording",
            "descriptor",
            "validation_evidence",
            "readiness",
            "artifact_attempt",
            "segment",
            "start",
            "terminal",
        )
    }
    request_fingerprint = _fingerprint(
        {
            "artifact_id": ids["artifact"],
            "gathering_id": ids["gathering"],
            "recording_id": ids["recording"],
            "promotion_ready_version": 7,
            "output_descriptor_id": ids["descriptor"],
            "validation_evidence_id": ids["validation_evidence"],
            "readiness_decision_id": ids["readiness"],
        }
    )
    return {
        "intake_id": str(uuid4()),
        "promotion_request_id": ids["request"],
        "request_state": "processing",
        "request_fingerprint": request_fingerprint,
        "artifact_id": ids["artifact"],
        "gathering_id": ids["gathering"],
        "recording_id": ids["recording"],
        "artifact_state": artifact_state,
        "artifact_unresolved_conflict": False,
        "promotion_ready_version": 7,
        "artifact_promotion_ready_version": 7,
        "completed_recording_version": 3,
        "output_descriptor_id": ids["descriptor"],
        "descriptor_id": ids["descriptor"],
        "validation_evidence_id": ids["validation_evidence"],
        "promotion_readiness_decision_id": ids["readiness"],
        "validation_evidence_outcome": "accepted",
        "validation_decision_outcome": "accepted",
        "review_decision_outcome": "not_required",
        "moderation_decision_outcome": "not_required",
        "retention_decision_outcome": "retained_until_authorized_deletion",
        "promotion_readiness_decision_outcome": "promotion_ready",
        "resolution_version": 1,
        "resolution_policy_version": "recording_output_descriptor_resolution_v1",
        "accepted_source_identity_fingerprint": "1" * 64,
        "accepted_source_version_fingerprint": "2" * 64,
        "artifact_attempt_id": ids["artifact_attempt"],
        "segment_id": ids["segment"],
        "start_evidence_decision_id": ids["start"],
        "terminal_evidence_decision_id": ids["terminal"],
    }


class FakeRepository:
    def __init__(self, basis: dict[str, object]) -> None:
        self.basis = basis
        self.calls: list[tuple[str, dict[str, object]]] = []

    @asynccontextmanager
    async def transaction(self):
        yield object()

    async def load_promotion_intake_basis_for_update(self, **kwargs):
        self.calls.append(("load", kwargs))
        return self.basis

    async def _result(self, name: str, **kwargs):
        self.calls.append((name, kwargs))
        media_id = kwargs.get("media_id")
        intake_id = kwargs.get("intake_id")
        if name == "accepted":
            media_id = str(uuid4())
        if media_id is None:
            return {"disposition": name, "intake_id": intake_id}
        return {
            "disposition": name,
            "intake_id": intake_id,
            "media_id": media_id,
            "media": {
                "media_id": media_id,
                "intake_id": intake_id,
                "promotion_request_id": self.basis["promotion_request_id"],
                "artifact_id": self.basis["artifact_id"],
                "gathering_id": self.basis["gathering_id"],
                "recording_id": self.basis["recording_id"],
                "completed_recording_version": 3,
                "state": "ingesting",
                "authority_version": 1,
                "unresolved_conflict": False,
            },
        }

    async def reject_claimed_intake(self, **kwargs):
        return await self._result("intake_rejected", **kwargs)

    async def require_intake_reconciliation(self, **kwargs):
        return await self._result("reconciliation_required", **kwargs)

    async def resolve_intake_reconciliation(self, **kwargs):
        self.calls.append(("resolve_intake_reconciliation", kwargs))
        return {
            "intake_id": kwargs["intake_id"],
            "intake_state": "intake_requested",
            "intake_result": "pending",
        }

    async def accept_or_reuse_claimed_intake(self, **kwargs):
        return await self._result("accepted", **kwargs)

    async def schedule_media_retry(self, **kwargs):
        self.calls.append(("schedule_media_retry", kwargs))
        return {
            "disposition": kwargs["earliest_proven_safe_state"],
            "media_id": kwargs["media_asset_id"],
        }

    async def resolve_media_reconciliation(self, **kwargs):
        self.calls.append(("resolve_media_reconciliation", kwargs))
        return {
            "media_id": kwargs["media_asset_id"],
        }

    async def record_validation_accepted(self, **kwargs):
        self.calls.append(("record_validation_accepted", kwargs))
        return {
            "media_id": kwargs["media_asset_id"],
            "processing_attempt_id": kwargs["processing_attempt_id"],
            "validation_evidence_id": str(uuid4()),
        }

    async def record_delivery_and_mark_ready(self, **kwargs):
        self.calls.append(("record_delivery_and_mark_ready", kwargs))
        return {
            "media_id": kwargs["media_asset_id"],
            "processing_attempt_id": kwargs["processing_attempt_id"],
            "validation_evidence_id": kwargs["validation_evidence_id"],
            "delivery_evidence_id": str(uuid4()),
        }


async def test_accept_claimed_intake_creates_distinct_backend_identities() -> None:
    basis = _basis()
    repo = FakeRepository(basis)

    result = await service.accept_claimed_intake(
        promotion_request_id=str(basis["promotion_request_id"]),
        claim_token=str(uuid4()),
        repository=repo,
    )

    assert result.disposition == "accepted"
    assert result.media is not None
    assert result.media.state == "ingesting"
    assert UUID(str(result.intake_id))
    assert UUID(str(result.media_id))
    assert result.intake_id != result.media_id
    accept = next(value for name, value in repo.calls if name == "accepted")
    assert accept["intake_id"] == basis["intake_id"]
    assert accept["max_attempts"] == 3
    assert "media_id" not in accept


async def test_deleted_artifact_rejects_intake_without_media_identity() -> None:
    basis = _basis(artifact_state="deleted")
    repo = FakeRepository(basis)

    result = await service.accept_claimed_intake(
        promotion_request_id=str(basis["promotion_request_id"]),
        claim_token=str(uuid4()),
        repository=repo,
    )

    assert result.disposition == "intake_rejected"
    assert result.media is None
    assert result.media_id is None
    assert not any(name == "accepted" for name, _ in repo.calls)


async def test_changed_semantic_request_requires_reconciliation() -> None:
    basis = _basis()
    basis["request_fingerprint"] = "f" * 64
    repo = FakeRepository(basis)

    result = await service.accept_claimed_intake(
        promotion_request_id=str(basis["promotion_request_id"]),
        claim_token=str(uuid4()),
        repository=repo,
    )

    assert result.disposition == "reconciliation_required"
    assert result.media_id is None


def _readiness() -> dict[str, object]:
    return {
        "media_id": str(uuid4()),
        "attempt_id": str(uuid4()),
        "intake_accepted": True,
        "immutable_lineage_registered": True,
        "ingest_succeeded": True,
        "attempt_closed_and_quiescent": True,
        "entry_manifest_present": True,
        "media_playlist_count": 1,
        "segment_count": 2,
        "all_members_non_empty": True,
        "membership_complete": True,
        "hls_syntax_valid": True,
        "terminal_vod": True,
        "video_stream_count": 1,
        "video_codec": "h264",
        "pixel_format": "yuv420p",
        "audio_stream_count": 0,
        "audio_codec": None,
        "segment_container": "mpegts",
        "orientation_coherent": True,
        "duration_coherent": True,
        "timeline_coherent": True,
        "integrity_complete": True,
        "full_terminal_decode": True,
        "delivery_resolver_ready": True,
        "authorization_abstraction_ready": True,
        "storage_hidden": True,
        "controlled_manifest_delivered": True,
        "controlled_segment_delivered": True,
        "fail_closed_delivery": True,
        "download_applicability": "not_required",
        "byte_range_playlist_applicability": "not_required",
        "ready_range_validation_applicability": "not_required",
        "unresolved_conflict": False,
    }


def test_readiness_predicate_accepts_exact_mp1_profile() -> None:
    evidence = service.RecordingMediaReadinessEvidence.from_mapping(_readiness())
    evidence.validate()
    assert len(evidence.fingerprint()) == 64


async def test_validation_is_accepted_before_delivery_readiness() -> None:
    raw = _readiness()
    repo = FakeRepository(_basis())
    media_id = str(raw["media_id"])
    attempt_id = str(raw["attempt_id"])

    validation = await service.accept_validation(
        media_id=media_id,
        attempt_id=attempt_id,
        validation_claim_token=str(uuid4()),
        toolchain_version="recording_media_toolchain_v1:" + "a" * 64,
        evidence=raw,
        repository=repo,
    )
    assert validation.validation_evidence_id is not None

    ready = await service.accept_ready(
        media_id=media_id,
        attempt_id=attempt_id,
        validation_evidence_id=validation.validation_evidence_id,
        validation_claim_token=str(uuid4()),
        evidence=raw,
        repository=repo,
    )
    assert ready.delivery_evidence_id is not None
    assert [name for name, _ in repo.calls[-2:]] == [
        "record_validation_accepted",
        "record_delivery_and_mark_ready",
    ]
    delivery = repo.calls[-1][1]["delivery"]
    assert delivery["manifest_delivery_result"] == "accepted"
    assert delivery["segment_traversal_result"] == "accepted"
    assert delivery["source_fallback_absent_result"] == "accepted"
    assert delivery["authorization_result"] == "accepted"
    assert delivery["family_membership_result"] == "accepted"
    assert delivery["storage_resolution_result"] == "accepted"
    assert delivery["byte_integrity_result"] == "accepted"
    assert delivery["storage_coordinates_hidden_result"] == "accepted"
    assert delivery["fail_closed_result"] == "enforced"
    assert delivery["segment_delivery_traversal_result"] == "accepted"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("full_terminal_decode", False),
        ("media_playlist_count", 0),
        ("video_codec", "hevc"),
        ("pixel_format", "yuv444p"),
        ("audio_stream_count", 2),
        ("segment_container", "mp4"),
        ("download_applicability", "required"),
        ("unresolved_conflict", True),
    ],
)
def test_readiness_predicate_rejects_any_missing_or_forbidden_gate(
    field: str, value: object
) -> None:
    raw = _readiness()
    raw[field] = value
    evidence = service.RecordingMediaReadinessEvidence.from_mapping(raw)
    with pytest.raises(service.RecordingMediaReadinessRejected):
        evidence.validate()


async def test_retry_requires_authoritative_quiescence() -> None:
    with pytest.raises(service.RecordingMediaConflict):
        await service.schedule_retry(
            media_id=str(uuid4()),
            previous_attempt_id=str(uuid4()),
            earliest_proven_safe_state="processing",
            prior_attempt_quiescent=False,
            evidence_fingerprint="a" * 64,
            repository=FakeRepository(_basis()),
        )


async def test_reconciliation_has_explicit_evidence_based_resolution_paths() -> None:
    repo = FakeRepository(_basis())
    intake_id = str(uuid4())
    media_id = str(uuid4())

    intake = await service.resolve_intake_reconciliation(
        intake_id=intake_id,
        reason_code="recording_media_intake_reconciliation_resolved",
        evidence_fingerprint="a" * 64,
        repository=repo,
    )
    media = await service.resolve_reconciliation(
        media_id=media_id,
        attempt_id=None,
        reason_code="recording_media_reconciliation_resolved_to_failed",
        evidence_fingerprint="b" * 64,
        repository=repo,
    )

    assert intake.disposition == "intake_requested"
    assert media.disposition == "failed"
    assert [name for name, _ in repo.calls[-2:]] == [
        "resolve_intake_reconciliation",
        "resolve_media_reconciliation",
    ]


async def test_retry_can_resume_at_earliest_proven_ingest_boundary() -> None:
    repo = FakeRepository(_basis())

    result = await service.schedule_retry(
        media_id=str(uuid4()),
        previous_attempt_id=str(uuid4()),
        earliest_proven_safe_state="ingesting",
        prior_attempt_quiescent=True,
        evidence_fingerprint="a" * 64,
        repository=repo,
    )

    assert result.disposition == "ingesting"
    retry = next(value for name, value in repo.calls if name == "schedule_media_retry")
    assert retry["earliest_proven_safe_state"] == "ingesting"


async def test_deletion_requires_every_guard() -> None:
    with pytest.raises(service.RecordingMediaDeletionBlocked):
        await service.delete_media(
            media_id=str(uuid4()),
            retention_allows_deletion=True,
            references_clear=False,
            active_work_absent=True,
            lineage_coherent=True,
            reason_code="recording_media_deletion_authorized",
            decision_fingerprint="b" * 64,
            repository=FakeRepository(_basis()),
        )


def test_lifecycle_matrix_is_exact_and_deleted_is_terminal() -> None:
    assert service.LEGAL_MEDIA_STATES == {
        "ingesting",
        "processing",
        "validating",
        "ready",
        "failed",
        "reconciliation_required",
        "deleted",
    }
    assert service.LEGAL_MEDIA_TRANSITIONS["deleted"] == frozenset()
    assert service.LEGAL_MEDIA_TRANSITIONS["failed"] == {
        "ingesting",
        "processing",
        "validating",
        "reconciliation_required",
        "deleted",
    }
    assert "ready" not in service.LEGAL_MEDIA_TRANSITIONS["processing"]
