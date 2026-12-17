from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

import pytest

from app.services.gathering_recording_media_delivery import (
    RecordingMediaDeliveryFailure,
    RecordingMediaDeliveryRequest,
    RecordingMediaDeliveryService,
    ResolvedMediaByteRange,
)
from app.services.gathering_recording_media_delivery_adapters import (
    InternalRecordingMediaReadinessAuthorizer,
    ProtectedLocalRecordingMediaDeliveryGateway,
    RepositoryRecordingMediaOutputFamilyResolver,
)
from app.services.gathering_recording_media_storage import (
    ProtectedRecordingMediaStorage,
)
from tests._recording_media_object_store_support import (
    InMemoryRecordingMediaObjectStore,
)


pytestmark = pytest.mark.anyio("asyncio")


class Pool:
    @asynccontextmanager
    async def connection(self):
        yield object()


class Repository:
    def __init__(
        self, family: dict[str, object], private: dict[str, dict[str, object]]
    ):
        self.family = family
        self.private = private
        self.family_calls = 0
        self.member_calls = 0

    async def load_delivery_family(self, **kwargs):
        self.family_calls += 1
        assert kwargs["media_id"] == self.family["media_id"]
        return self.family

    async def load_delivery_member_storage(self, **kwargs):
        self.member_calls += 1
        return self.private.get(kwargs["member_reference"])


async def _runtime(tmp_path: Path):
    media_id = str(uuid4())
    attempt_id = str(uuid4())
    family_id = str(uuid4())
    staged = tmp_path / "staged"
    staged.mkdir()
    (staged / "index.m3u8").write_text(
        "#EXTM3U\n#EXT-X-PLAYLIST-TYPE:VOD\n#EXT-X-TARGETDURATION:1\n"
        "#EXTINF:1,\nsegment_000.ts\n#EXT-X-ENDLIST\n"
    )
    (staged / "segment_000.ts").write_bytes(b"governed-segment")
    storage = ProtectedRecordingMediaStorage(
        store=InMemoryRecordingMediaObjectStore(),
        work_root=tmp_path / "work",
    )
    stored = await storage.publish_hls_family(
        media_id=media_id,
        attempt_id=attempt_id,
        source_directory=staged,
        members=(
            ("index.m3u8", "application/vnd.apple.mpegurl"),
            ("segment_000.ts", "video/mp2t"),
        ),
    )
    entry, segment = stored
    entry_ref = str(uuid4())
    segment_ref = str(uuid4())
    members = (
        {
            "member_reference": entry_ref,
            "member_kind": "entry_manifest",
            "logical_uri": None,
            "content_type": entry.content_type,
            "byte_count": entry.byte_count,
            "sha256": entry.sha256,
        },
        {
            "member_reference": segment_ref,
            "member_kind": "segment",
            "logical_uri": "segment_000.ts",
            "content_type": segment.content_type,
            "byte_count": segment.byte_count,
            "sha256": segment.sha256,
        },
    )
    family = {
        "media_id": media_id,
        "processing_attempt_id": attempt_id,
        "output_family_id": family_id,
        "lifecycle_state": "validating",
        "is_current": True,
        "entry_member_reference": entry_ref,
        "members": members,
        "policy_version": "recording_media_operational_policy_v1",
        "playback_profile": "recording_replay_hls_v1",
    }
    private = {
        entry_ref: {
            **members[0],
            "media_id": media_id,
            "processing_attempt_id": attempt_id,
            "output_family_id": family_id,
            "is_current": True,
            "storage_locator": entry.storage_locator,
            "storage_version": entry.storage_version,
            "logical_name": entry.logical_name,
        },
        segment_ref: {
            **members[1],
            "media_id": media_id,
            "processing_attempt_id": attempt_id,
            "output_family_id": family_id,
            "is_current": True,
            "storage_locator": segment.storage_locator,
            "storage_version": segment.storage_version,
            "logical_name": segment.logical_name,
        },
    }
    repository = Repository(family, private)
    authorizer = InternalRecordingMediaReadinessAuthorizer()
    service = RecordingMediaDeliveryService(
        authorizer=authorizer,
        resolver=RepositoryRecordingMediaOutputFamilyResolver(
            repository=repository, connection_pool=Pool()
        ),
        storage_gateway=ProtectedLocalRecordingMediaDeliveryGateway(
            storage=storage,
            repository=repository,
            connection_pool=Pool(),
        ),
    )
    capability = authorizer.issue(
        media_id=media_id,
        processing_attempt_id=attempt_id,
        output_family_id=family_id,
    )
    request = RecordingMediaDeliveryRequest(
        media_id,
        attempt_id,
        family_id,
        "readiness_probe",
        capability,
    )
    return service, request, repository, storage, private, segment_ref


async def test_internal_capability_drives_complete_controlled_probe(
    tmp_path: Path,
) -> None:
    service, request, repository, *_ = await _runtime(tmp_path)

    evidence = await service.controlled_readiness_probe(request)

    assert evidence.outcome == "accepted"
    assert evidence.range_readiness_applicability == "not_required"
    assert repository.family_calls == 1
    assert repository.member_calls == 2


async def test_readiness_capability_is_single_use(tmp_path: Path) -> None:
    service, request, *_ = await _runtime(tmp_path)
    await service.controlled_readiness_probe(request)

    with pytest.raises(RecordingMediaDeliveryFailure) as error:
        await service.controlled_readiness_probe(request)
    assert error.value.outcome == "rejected"


async def test_authorization_precedes_repository_resolution(tmp_path: Path) -> None:
    service, request, repository, *_ = await _runtime(tmp_path)
    unauthorized = RecordingMediaDeliveryRequest(
        request.media_id,
        request.processing_attempt_id,
        request.output_family_id,
        "readiness_probe",
        object(),
    )

    with pytest.raises(RecordingMediaDeliveryFailure):
        await service.controlled_readiness_probe(unauthorized)
    assert repository.family_calls == 0
    assert repository.member_calls == 0


async def test_gateway_rechecks_full_integrity_before_range_read(
    tmp_path: Path,
) -> None:
    _, request, repository, storage, _, segment_ref = await _runtime(tmp_path)
    gateway = ProtectedLocalRecordingMediaDeliveryGateway(
        storage=storage,
        repository=repository,
        connection_pool=Pool(),
    )
    protected = await gateway.read_member(
        media_id=request.media_id,
        processing_attempt_id=request.processing_attempt_id,
        output_family_id=request.output_family_id,
        member_reference=segment_ref,
        byte_range=ResolvedMediaByteRange(2, 6),
    )
    assert protected.range_start == 2
    assert protected.range_end_inclusive == 6
    assert len(protected.body) == 5


async def test_gateway_detects_repository_storage_version_conflict(
    tmp_path: Path,
) -> None:
    _, request, repository, storage, private, segment_ref = await _runtime(tmp_path)
    private[segment_ref]["storage_version"] = "f" * 64
    gateway = ProtectedLocalRecordingMediaDeliveryGateway(
        storage=storage,
        repository=repository,
        connection_pool=Pool(),
    )

    with pytest.raises(Exception) as error:
        await gateway.read_member(
            media_id=request.media_id,
            processing_attempt_id=request.processing_attempt_id,
            output_family_id=request.output_family_id,
            member_reference=segment_ref,
            byte_range=None,
        )
    assert "stored_integrity_conflict" in str(error.value)
