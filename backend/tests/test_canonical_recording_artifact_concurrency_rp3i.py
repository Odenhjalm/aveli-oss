from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

import pytest

from app.services import gathering_recording_artifact_service as service
from tests.test_canonical_recording_artifact_lifecycle_rp3i import (
    HANDOFF_ID,
    VALIDATION_CLAIM,
    FakeArtifactRepository,
    accepted_validation,
    progress_to_retention,
)


pytestmark = pytest.mark.anyio("asyncio")


class SerializedArtifactRepository(FakeArtifactRepository):
    def __init__(self) -> None:
        super().__init__()
        self.lock = asyncio.Lock()

    @asynccontextmanager
    async def transaction(self):
        async with self.lock:
            yield self


async def test_concurrent_exact_intake_converges_on_one_artifact_identity() -> None:
    repo = SerializedArtifactRepository()

    first, second = await asyncio.gather(
        service.accept_recording_handoff(
            handoff_id=HANDOFF_ID, request_id="request-1", repository=repo
        ),
        service.accept_recording_handoff(
            handoff_id=HANDOFF_ID, request_id="request-1", repository=repo
        ),
    )

    assert first.artifact is not None
    assert second.artifact is not None
    assert first.artifact.artifact_id == second.artifact.artifact_id
    assert {first.idempotent, second.idempotent} == {False, True}
    assert repo.created_artifact_count == 1


async def test_concurrent_retention_completion_creates_one_promotion_request() -> None:
    repo = SerializedArtifactRepository()
    artifact = await progress_to_retention(repo)

    first, second = await asyncio.gather(
        service.decide_retention(
            artifact_id=artifact.artifact_id,
            source_preservation_confirmed=True,
            repository=repo,
        ),
        service.decide_retention(
            artifact_id=artifact.artifact_id,
            source_preservation_confirmed=True,
            repository=repo,
        ),
    )

    assert first.artifact is not None
    assert second.artifact is not None
    assert first.artifact.state == "promotion_ready"
    assert second.artifact.state == "promotion_ready"
    assert first.promotion_request_id == second.promotion_request_id == "promotion-1"
    assert repo.created_promotion_count == 1


async def test_concurrent_conflicting_validation_fails_closed() -> None:
    repo = SerializedArtifactRepository()
    created = await service.accept_recording_handoff(
        handoff_id=HANDOFF_ID, request_id="request-1", repository=repo
    )
    assert created.artifact is not None
    accepted = accepted_validation(fingerprint="a" * 64)
    rejected = accepted_validation(fingerprint="b" * 64)
    rejected["checksum_status"] = "mismatch"

    results = await asyncio.gather(
        service.record_source_validation(
            artifact_id=created.artifact.artifact_id,
            **VALIDATION_CLAIM,
            evidence=accepted,
            repository=repo,
        ),
        service.record_source_validation(
            artifact_id=created.artifact.artifact_id,
            **VALIDATION_CLAIM,
            evidence=rejected,
            repository=repo,
        ),
        return_exceptions=True,
    )

    assert sum(isinstance(item, service.ArtifactTransitionError) for item in results) == 1
    assert repo.created_artifact_count == 1
    assert repo.created_promotion_count == 0
