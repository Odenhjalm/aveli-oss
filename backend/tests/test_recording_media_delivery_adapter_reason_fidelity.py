
from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

import pytest

from app.services.gathering_recording_media_delivery import (
    RecordingMediaDeliveryAdapterFailure,
)
from app.services.gathering_recording_media_delivery_adapters import (
    ProtectedLocalRecordingMediaDeliveryGateway,
)
from app.services.gathering_recording_media_storage import (
    ProtectedRecordingMediaStorage,
)
from tests._recording_media_object_store_support import (
    InMemoryRecordingMediaObjectStore,
)

pytestmark = pytest.mark.anyio("asyncio")


class _Pool:
    @asynccontextmanager
    async def connection(self):
        yield object()


class _Repository:
    def __init__(self, private: dict[str, dict[str, object]]):
        self.private = private

    async def load_delivery_member_storage(self, **kwargs):
        return self.private.get(kwargs["member_reference"])


async def _gateway(tmp_path: Path):
    tmp_path.mkdir(parents=True, exist_ok=True)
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
    store = InMemoryRecordingMediaObjectStore()
    storage = ProtectedRecordingMediaStorage(
        store=store, work_root=tmp_path / "work"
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
    _, segment = stored
    segment_ref = str(uuid4())
    private = {
        segment_ref: {
            "media_id": media_id,
            "processing_attempt_id": attempt_id,
            "output_family_id": family_id,
            "member_reference": segment_ref,
            "is_current": True,
            "storage_locator": segment.storage_locator,
            "logical_uri": "segment_000.ts",
            "content_type": segment.content_type,
            "sha256": segment.sha256,
            "byte_count": segment.byte_count,
            "storage_version": segment.storage_version,
        }
    }
    gateway = ProtectedLocalRecordingMediaDeliveryGateway(
        storage=storage,
        repository=_Repository(private),
        connection_pool=_Pool(),
    )
    return gateway, store, private, segment_ref, media_id, attempt_id, family_id


async def _reason_for(gateway, ids, member_reference: str) -> str:
    media_id, attempt_id, family_id = ids
    with pytest.raises(RecordingMediaDeliveryAdapterFailure) as error:
        await gateway.read_member(
            media_id=media_id,
            processing_attempt_id=attempt_id,
            output_family_id=family_id,
            member_reference=member_reference,
            byte_range=None,
        )
    return error.value.reason_code


async def test_three_storage_failures_reach_the_caller_as_three_reasons(
    tmp_path: Path,
) -> None:
    reasons: list[str] = []

    # 1 — the object is gone from the store.
    gateway, store, private, ref, *ids = await _gateway(tmp_path / "absent")
    for key in store.keys():
        await store.delete_object(key)
    reasons.append(await _reason_for(gateway, ids, ref))

    # 2 — the recorded content type is outside the governed vocabulary.
    gateway, _store, private, ref, *ids = await _gateway(tmp_path / "content_type")
    private[ref]["content_type"] = "text/plain"
    reasons.append(await _reason_for(gateway, ids, ref))

    # 3 — the recorded locator is not a safe relative key.
    gateway, _store, private, ref, *ids = await _gateway(tmp_path / "locator")
    private[ref]["storage_locator"] = "/absolute/not-a-relative-key"
    reasons.append(await _reason_for(gateway, ids, ref))

    assert len(set(reasons)) == 3, (
        "three different storage failures collapsed into fewer reason codes: "
        f"{sorted(set(reasons))}"
    )
    for reason in reasons:
        assert reason != "recording_media_delivery_storage_read_failed"


async def test_the_store_word_travels_beside_the_house_word(
    tmp_path: Path,
) -> None:

    gateway, store, _private, ref, *ids = await _gateway(tmp_path / "both_words")
    for key in store.keys():
        await store.delete_object(key)

    reason = await _reason_for(gateway, ids, ref)

    house, joiner, store_word = reason.partition("__")
    assert joiner == "__", f"the two reasons did not travel as a pair: {reason}"
    assert house == "recording_media_storage_object_unavailable"
    assert store_word == "artifact_source_conclusively_absent"
