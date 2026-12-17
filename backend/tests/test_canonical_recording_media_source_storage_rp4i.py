from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from uuid import uuid4

import pytest

from app.services.gathering_recording_media_source_resolver import (
    RecordingMediaSourceFailure,
    RecordingMediaSourceRegistration,
    RecordingMediaSourceResolver,
)
from app.services.gathering_recording_media_storage import (
    ProtectedRecordingMediaStorage,
    RecordingMediaStorageFailure,
)
from tests._recording_media_object_store_support import (
    InMemoryRecordingMediaObjectStore,
)


pytestmark = pytest.mark.anyio("asyncio")


def _storage(tmp_path: Path) -> ProtectedRecordingMediaStorage:
    """Layer 2 on an in-process object store, with a local work root.

    The work root is real because it must be: leases materialise objects as
    files for ffmpeg, and that is the one thing object storage cannot do.
    """

    return ProtectedRecordingMediaStorage(
        store=InMemoryRecordingMediaObjectStore(),
        work_root=tmp_path / "work",
    )


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _registration(root: Path, source: Path) -> RecordingMediaSourceRegistration:
    descriptor_id = str(uuid4())
    provider_object_identity = "opaque-provider-object"
    namespace = "recordings"
    key = source.relative_to(root).as_posix().removeprefix(f"{namespace}/")
    observed = source.stat()
    source_identity = json.dumps(
        {
            "provider": "protected_local",
            "descriptor": descriptor_id,
            "object": provider_object_identity,
            "namespace": namespace,
            "key": key,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    source_version = json.dumps(
        {
            "declared": "immutable-v1",
            "device": observed.st_dev,
            "inode": observed.st_ino,
            "size": observed.st_size,
            "mtime_ns": observed.st_mtime_ns,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return RecordingMediaSourceRegistration(
        media_id=str(uuid4()),
        artifact_id=str(uuid4()),
        gathering_id=str(uuid4()),
        recording_id=str(uuid4()),
        completed_recording_version=1,
        artifact_attempt_id=str(uuid4()),
        segment_id=str(uuid4()),
        start_evidence_decision_id=str(uuid4()),
        terminal_evidence_decision_id=str(uuid4()),
        descriptor_id=descriptor_id,
        resolution_version=1,
        resolution_policy_version="recording_output_descriptor_resolution_v1",
        source_evidence_status="present",
        accepted_source_identity_fingerprint=_hash(source_identity),
        accepted_source_version_fingerprint=_hash(source_version),
        accepted_source_sha256_digest=hashlib.sha256(source.read_bytes()).hexdigest(),
        accepted_source_byte_count=observed.st_size,
        accepted_source_duration_ms=1000,
        provider_name="protected_local",
        provider_object_identity=provider_object_identity,
        storage_namespace=namespace,
        storage_object_key=key,
        storage_object_version="immutable-v1",
        size_hint_bytes=observed.st_size,
    )


async def test_media_source_resolver_reproves_exact_accepted_source(
    tmp_path: Path,
) -> None:
    root = tmp_path / "source"
    source = root / "recordings" / "capture.mp4"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"immutable recording source")
    registration = _registration(root, source)

    resolver = RecordingMediaSourceResolver(source_root=root)
    async with resolver.open(registration) as lease:
        assert lease.local_path == source
        assert lease.authoritative_size_bytes == len(b"immutable recording source")


async def test_media_source_resolver_detects_change_during_use(tmp_path: Path) -> None:
    root = tmp_path / "source"
    source = root / "recordings" / "capture.mp4"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"first immutable version")
    registration = _registration(root, source)
    accepted_mtime_ns = source.stat().st_mtime_ns

    resolver = RecordingMediaSourceResolver(source_root=root)
    with pytest.raises(RecordingMediaSourceFailure) as error:
        async with resolver.open(registration):
            source.write_bytes(b"changed while ingesting")
            # Both writes are 23 bytes into the same inode, so only mtime can
            # tell them apart, and a coarse filesystem clock can give both the
            # same tick. The change is made explicit instead of left to it.
            changed_mtime_ns = accepted_mtime_ns + 1_000_000_000
            os.utime(source, ns=(changed_mtime_ns, changed_mtime_ns))
            assert source.stat().st_mtime_ns != accepted_mtime_ns

    assert error.value.outcome == "reconciliation_required"
    assert error.value.reason_code == (
        "recording_media_source_immutable_binding_conflict"
    )


async def test_source_registration_rejects_invalid_fingerprint() -> None:
    with pytest.raises(RecordingMediaSourceFailure):
        RecordingMediaSourceRegistration.from_mapping(
            {
                "media_id": str(uuid4()),
                "artifact_id": str(uuid4()),
                "gathering_id": str(uuid4()),
                "recording_id": str(uuid4()),
                "completed_recording_version": 1,
                "artifact_attempt_id": str(uuid4()),
                "segment_id": str(uuid4()),
                "start_evidence_decision_id": str(uuid4()),
                "terminal_evidence_decision_id": str(uuid4()),
                "descriptor_id": str(uuid4()),
                "resolution_version": 1,
                "resolution_policy_version": "v1",
                "source_evidence_status": "present",
                "accepted_source_identity_fingerprint": "invalid",
                "accepted_source_version_fingerprint": "a" * 64,
                "accepted_source_sha256_digest": "b" * 64,
                "accepted_source_byte_count": 1,
                "accepted_source_duration_ms": 1000,
                "provider_name": "protected_local",
                "provider_object_identity": "opaque",
            }
        )


async def test_storage_ingest_is_immutable_and_exactly_replayable(
    tmp_path: Path,
) -> None:
    source = tmp_path / "source.bin"
    source.write_bytes(b"canonical source bytes")
    media_id = str(uuid4())
    storage = _storage(tmp_path)
    digest = hashlib.sha256(source.read_bytes()).hexdigest()

    first = await storage.ingest_source(
        media_id=media_id,
        source_path=source,
        expected_sha256=digest,
        expected_byte_count=source.stat().st_size,
    )
    second = await storage.ingest_source(
        media_id=media_id,
        source_path=source,
        expected_sha256=digest,
        expected_byte_count=source.stat().st_size,
    )

    assert first == second
    assert first.storage_locator == f"{media_id}/source/original"
    assert first.sha256 == digest


async def test_storage_ingest_replay_conflict_fails_closed(tmp_path: Path) -> None:
    source = tmp_path / "source.bin"
    source.write_bytes(b"first")
    media_id = str(uuid4())
    storage = _storage(tmp_path)
    await storage.ingest_source(media_id=media_id, source_path=source)

    with pytest.raises(RecordingMediaStorageFailure) as error:
        await storage.ingest_source(
            media_id=media_id,
            source_path=source,
            expected_sha256="f" * 64,
        )
    assert error.value.outcome == "reconciliation_required"


async def test_storage_ingest_refuses_changed_bytes_behind_preserved_metadata(
    tmp_path: Path,
) -> None:
    # The use-time resolver compares metadata only. When the bytes change but
    # device, inode, size and mtime all survive, ingest's digest is the check.
    source = tmp_path / "source.bin"
    source.write_bytes(b"first immutable version")
    accepted = source.stat()
    accepted_sha256 = hashlib.sha256(source.read_bytes()).hexdigest()
    source.write_bytes(b"changed while ingesting")
    os.utime(source, ns=(accepted.st_atime_ns, accepted.st_mtime_ns))
    changed = source.stat()
    assert (changed.st_dev, changed.st_ino, changed.st_size, changed.st_mtime_ns) == (
        accepted.st_dev,
        accepted.st_ino,
        accepted.st_size,
        accepted.st_mtime_ns,
    )
    store = InMemoryRecordingMediaObjectStore()
    storage = ProtectedRecordingMediaStorage(store=store, work_root=tmp_path / "work")

    with pytest.raises(RecordingMediaStorageFailure) as error:
        await storage.ingest_source(
            media_id=str(uuid4()),
            source_path=source,
            expected_sha256=accepted_sha256,
            expected_byte_count=accepted.st_size,
        )

    assert error.value.outcome == "reconciliation_required"
    assert error.value.reason_code == "recording_media_ingest_checksum_conflict"
    assert store.keys() == ()
    assert store.put_calls == 0


async def test_protected_ingested_source_detects_change_during_processing(
    tmp_path: Path,
) -> None:
    source = tmp_path / "source.bin"
    source.write_bytes(b"stable")
    media_id = str(uuid4())
    storage = _storage(tmp_path)
    stored = await storage.ingest_source(media_id=media_id, source_path=source)

    with pytest.raises(RecordingMediaStorageFailure) as error:
        async with storage.open_protected_object(
            storage_locator=stored.storage_locator
        ) as protected:
            protected.write_bytes(b"mutated")
    assert error.value.reason_code == (
        "recording_media_storage_object_changed_during_use"
    )


async def test_protected_ingest_requires_exact_accepted_evidence(
    tmp_path: Path,
) -> None:
    source = tmp_path / "source.bin"
    source.write_bytes(b"accepted media ingest")
    storage = _storage(tmp_path)
    stored = await storage.ingest_source(
        media_id=str(uuid4()),
        source_path=source,
    )

    async with storage.open_protected_object(
        storage_locator=stored.storage_locator,
        expected_storage_version=stored.storage_version,
        expected_sha256=stored.sha256,
        expected_byte_count=stored.byte_count,
    ) as protected:
        assert protected.read_bytes() == source.read_bytes()

    with pytest.raises(RecordingMediaStorageFailure) as error:
        async with storage.open_protected_object(
            storage_locator=stored.storage_locator,
            expected_storage_version=stored.storage_version,
            expected_sha256="f" * 64,
            expected_byte_count=stored.byte_count,
        ):
            raise AssertionError("conflicting ingest must not be opened")
    assert error.value.outcome == "failed"
    assert error.value.reason_code == "recording_media_storage_ingest_evidence_conflict"


async def test_attempt_family_publish_integrity_range_and_cleanup(
    tmp_path: Path,
) -> None:
    media_id = str(uuid4())
    attempt_id = str(uuid4())
    staged = tmp_path / "staged"
    (staged / "variant").mkdir(parents=True)
    (staged / "index.m3u8").write_text(
        "#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1\nvariant/media.m3u8\n"
    )
    (staged / "variant" / "media.m3u8").write_text(
        "#EXTM3U\n#EXTINF:1,\nsegment_000.ts\n#EXT-X-ENDLIST\n"
    )
    segment = b"segment-payload"
    (staged / "variant" / "segment_000.ts").write_bytes(segment)
    storage = _storage(tmp_path)

    published = await storage.publish_hls_family(
        media_id=media_id,
        attempt_id=attempt_id,
        source_directory=staged,
        members=(
            ("index.m3u8", "application/vnd.apple.mpegurl"),
            ("variant/media.m3u8", "application/vnd.apple.mpegurl"),
            ("variant/segment_000.ts", "video/mp2t"),
        ),
    )

    assert len(published) == 3
    stored_segment = next(
        item for item in published if item.content_type == "video/mp2t"
    )
    observed = await storage.inspect(
        storage_locator=stored_segment.storage_locator,
        logical_name=stored_segment.logical_name,
        content_type=stored_segment.content_type,
    )
    assert observed == stored_segment

    partial = await storage.read(
        storage_locator=stored_segment.storage_locator,
        content_type=stored_segment.content_type,
        range_header="bytes=2-6",
    )
    assert partial.status_code == 206
    assert partial.content == segment[2:7]
    assert partial.content_range == f"bytes 2-6/{len(segment)}"

    with pytest.raises(RecordingMediaStorageFailure) as error:
        await storage.read(
            storage_locator=stored_segment.storage_locator,
            content_type=stored_segment.content_type,
            range_header="bytes=999-1000",
        )
    assert error.value.reason_code == "recording_media_delivery_range_unsatisfiable"
    assert await storage.delete_attempt(media_id=media_id, attempt_id=attempt_id)
    assert not await storage.delete_attempt(media_id=media_id, attempt_id=attempt_id)


async def test_storage_locator_traversal_is_rejected(tmp_path: Path) -> None:
    storage = _storage(tmp_path)
    with pytest.raises(RecordingMediaStorageFailure):
        await storage.read(
            storage_locator="../outside",
            content_type="video/mp2t",
        )


async def test_published_hls_family_lease_detects_mutation(tmp_path: Path) -> None:
    media_id = str(uuid4())
    attempt_id = str(uuid4())
    staged = tmp_path / "staged-family"
    staged.mkdir()
    (staged / "index.m3u8").write_text(
        "#EXTM3U\n#EXT-X-PLAYLIST-TYPE:VOD\n#EXTINF:1,\n"
        "segment_000.ts\n#EXT-X-ENDLIST\n"
    )
    (staged / "segment_000.ts").write_bytes(b"published-segment")
    storage = _storage(tmp_path)
    await storage.publish_hls_family(
        media_id=media_id,
        attempt_id=attempt_id,
        source_directory=staged,
        members=(
            ("index.m3u8", "application/vnd.apple.mpegurl"),
            ("segment_000.ts", "video/mp2t"),
        ),
    )

    with pytest.raises(RecordingMediaStorageFailure) as error:
        async with storage.open_protected_hls_family(
            media_id=media_id,
            attempt_id=attempt_id,
        ) as family_root:
            (family_root / "segment_000.ts").write_bytes(b"changed")

    assert error.value.reason_code == (
        "recording_media_storage_family_changed_during_use"
    )


async def test_storage_version_follows_content_not_placement(tmp_path: Path) -> None:

    payload = b"identical governed bytes"
    first_source = tmp_path / "first.bin"
    second_source = tmp_path / "second.bin"
    first_source.write_bytes(payload)
    second_source.write_bytes(payload)

    storage = _storage(tmp_path)
    first = await storage.ingest_source(
        media_id=str(uuid4()), source_path=first_source
    )
    second = await storage.ingest_source(
        media_id=str(uuid4()), source_path=second_source
    )

    assert first.storage_locator != second.storage_locator
    assert first.storage_version == second.storage_version
    assert first.storage_version.startswith("rms2:")

    changed_source = tmp_path / "changed.bin"
    changed_source.write_bytes(payload + b"!")
    changed = await storage.ingest_source(
        media_id=str(uuid4()), source_path=changed_source
    )
    assert changed.storage_version != first.storage_version


async def test_family_is_invisible_until_the_entry_manifest_lands(
    tmp_path: Path,
) -> None:
    """Publication is atomic in the only sense object storage can offer.

    A directory rename used to make a whole family appear at once.  Here the
    entry manifest is written last and is the family's only door, so a publish
    that dies partway leaves members no one can reach rather than a family that
    plays half a lesson.
    """

    store = InMemoryRecordingMediaObjectStore()
    storage = ProtectedRecordingMediaStorage(
        store=store, work_root=tmp_path / "work"
    )
    media_id = str(uuid4())
    attempt_id = str(uuid4())
    staged = tmp_path / "staged-order"
    staged.mkdir()
    (staged / "index.m3u8").write_text(
        "#EXTM3U\n#EXT-X-PLAYLIST-TYPE:VOD\n#EXTINF:1,\n"
        "segment_000.ts\n#EXT-X-ENDLIST\n"
    )
    (staged / "segment_000.ts").write_bytes(b"ordered-segment")

    await storage.publish_hls_family(
        media_id=media_id,
        attempt_id=attempt_id,
        source_directory=staged,
        members=(
            ("index.m3u8", "application/vnd.apple.mpegurl"),
            ("segment_000.ts", "video/mp2t"),
        ),
    )

    assert store.put_calls == 2
    assert store.put_order[-1].endswith("/index.m3u8")
    assert store.put_order[0].endswith("/segment_000.ts")

    # Republishing the same family writes nothing: the entry manifest already
    # standing is the whole idempotency check.
    await storage.publish_hls_family(
        media_id=media_id,
        attempt_id=attempt_id,
        source_directory=staged,
        members=(
            ("index.m3u8", "application/vnd.apple.mpegurl"),
            ("segment_000.ts", "video/mp2t"),
        ),
    )
    assert store.put_calls == 2


async def test_delete_media_removes_every_object_beneath_its_prefix(
    tmp_path: Path,
) -> None:
    store = InMemoryRecordingMediaObjectStore()
    storage = ProtectedRecordingMediaStorage(
        store=store, work_root=tmp_path / "work"
    )
    media_id = str(uuid4())
    source = tmp_path / "source.bin"
    source.write_bytes(b"deletable source")
    await storage.ingest_source(media_id=media_id, source_path=source)
    staged = tmp_path / "staged-delete"
    staged.mkdir()
    (staged / "index.m3u8").write_text(
        "#EXTM3U\n#EXTINF:1,\nsegment_000.ts\n#EXT-X-ENDLIST\n"
    )
    (staged / "segment_000.ts").write_bytes(b"deletable segment")
    await storage.publish_hls_family(
        media_id=media_id,
        attempt_id=str(uuid4()),
        source_directory=staged,
        members=(
            ("index.m3u8", "application/vnd.apple.mpegurl"),
            ("segment_000.ts", "video/mp2t"),
        ),
    )

    assert store.keys()
    assert await storage.delete_media(media_id=media_id)
    assert store.keys() == ()
    assert not await storage.delete_media(media_id=media_id)


async def test_a_key_outside_the_prefix_is_never_reached(tmp_path: Path) -> None:
    """The object-world counterpart of the old path confinement.

    Every locator is composed onto this adapter's prefix and the composed key
    is checked unconditionally, so no locator can address an object the adapter
    does not own — the check runs before the store is touched at all.
    """

    store = InMemoryRecordingMediaObjectStore()
    storage = ProtectedRecordingMediaStorage(
        store=store, work_root=tmp_path / "work"
    )

    for escape in ("../outside", "/absolute", "a/../../outside", "."):
        with pytest.raises(RecordingMediaStorageFailure) as error:
            await storage.read(storage_locator=escape, content_type="video/mp2t")
        assert error.value.reason_code == "recording_media_storage_locator_invalid"
    assert store.keys() == ()


async def test_lease_detects_a_change_made_behind_it_in_the_store(
    tmp_path: Path,
) -> None:
    """A lease guards the stored object, not only the copy it handed out.

    The filesystem runtime stat'd the real file on the way out, so an overwrite
    by anyone else during processing was caught.  A materialised local copy
    cannot see that overwrite on its own, so the lease reads the store a second
    time as well — otherwise the move would have quietly traded a guarantee for
    a temp file.
    """

    store = InMemoryRecordingMediaObjectStore()
    storage = ProtectedRecordingMediaStorage(
        store=store, work_root=tmp_path / "work"
    )
    source = tmp_path / "source.bin"
    source.write_bytes(b"stable-under-lease")
    stored = await storage.ingest_source(
        media_id=str(uuid4()), source_path=source
    )
    object_key = next(key for key in store.keys() if key.endswith("/original"))

    with pytest.raises(RecordingMediaStorageFailure) as error:
        async with storage.open_protected_object(
            storage_locator=stored.storage_locator
        ):
            store.overwrite(object_key, b"rewritten-behind-the-lease")
    assert error.value.reason_code == (
        "recording_media_storage_object_changed_during_use"
    )


class _CountingStore(InMemoryRecordingMediaObjectStore):
    """The same store, but it remembers every whole-object read it was asked for.

    MINNET1's rule is structural, not statistical: after the repair no read of
    a whole object goes through ``get_object_bytes``.  A counter is how a test
    can hold a structural rule.
    """

    def __init__(self) -> None:
        super().__init__()
        self.whole_object_reads = 0
        self.ranged_reads = 0

    async def get_object_bytes(self, object_key, *, byte_range=None):
        if byte_range is None:
            self.whole_object_reads += 1
        else:
            self.ranged_reads += 1
        return await super().get_object_bytes(object_key, byte_range=byte_range)


async def test_the_ingest_chain_never_reads_a_whole_object(tmp_path: Path) -> None:
    """MINNET1: what killed the worker was a read, so the read is what is counted.

    Ingest inspects three times and the lease inspects twice more; before this
    act each of those was one whole object in memory, and at 1.3 GB on a 4 GB
    machine the third one was the last thing the process did.  Not one of them
    may reach ``get_object_bytes`` now.
    """

    store = _CountingStore()
    storage = ProtectedRecordingMediaStorage(store=store, work_root=tmp_path / "work")
    source = tmp_path / "source.bin"
    source.write_bytes(b"streamed-end-to-end" * 64)

    stored = await storage.ingest_source(media_id=str(uuid4()), source_path=source)
    async with storage.open_protected_object(
        storage_locator=stored.storage_locator,
        expected_storage_version=stored.storage_version,
        expected_sha256=stored.sha256,
        expected_byte_count=stored.byte_count,
    ) as leased:
        assert leased.read_bytes() == source.read_bytes()

    assert store.whole_object_reads == 0


async def test_the_published_family_lease_never_reads_a_whole_object(
    tmp_path: Path,
) -> None:
    """Segments are media objects too, and a family lease reads every one."""

    store = _CountingStore()
    storage = ProtectedRecordingMediaStorage(store=store, work_root=tmp_path / "work")
    family_root = tmp_path / "family"
    family_root.mkdir()
    (family_root / "index.m3u8").write_bytes(b"#EXTM3U\n#EXT-X-ENDLIST\n")
    (family_root / "segment0.ts").write_bytes(b"\x47" * 4096)
    media_id = str(uuid4())
    attempt_id = str(uuid4())
    await storage.publish_hls_family(
        media_id=media_id,
        attempt_id=attempt_id,
        source_directory=family_root,
        members=(
            ("index.m3u8", "application/vnd.apple.mpegurl"),
            ("segment0.ts", "video/mp2t"),
        ),
    )

    async with storage.open_protected_hls_family(
        media_id=media_id, attempt_id=attempt_id
    ) as leased:
        assert (leased / "segment0.ts").stat().st_size == 4096

    assert store.whole_object_reads == 0


async def test_delivery_still_reads_a_range_through_the_ranged_call(
    tmp_path: Path,
) -> None:
    """The byte-range read is untouched; only the whole-object form is gone."""

    store = _CountingStore()
    storage = ProtectedRecordingMediaStorage(store=store, work_root=tmp_path / "work")
    source = tmp_path / "segment.ts"
    source.write_bytes(bytes(range(256)) * 8)
    stored = await storage.ingest_source(media_id=str(uuid4()), source_path=source)

    ranged = await storage.read(
        storage_locator=stored.storage_locator,
        content_type="video/mp2t",
        range_header="bytes=0-9",
    )
    assert ranged.status_code == 206
    assert ranged.content == source.read_bytes()[:10]
    assert store.ranged_reads == 1
    assert store.whole_object_reads == 0

    whole = await storage.read(
        storage_locator=stored.storage_locator, content_type="video/mp2t"
    )
    assert whole.status_code == 200
    assert whole.content == source.read_bytes()
    # Even the one materialisation the delivery contract still needs is streamed.
    assert store.whole_object_reads == 0


async def test_delivery_refuses_an_object_above_the_memory_ceiling(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The ceiling is loud: this class of failure never returns silently.

    The bound is lowered rather than a gigabyte allocated, because the point of
    the ceiling is the refusal, and the refusal is the same at any bound.
    """

    from app.services import gathering_recording_media_storage as module

    store = InMemoryRecordingMediaObjectStore()
    storage = ProtectedRecordingMediaStorage(store=store, work_root=tmp_path / "work")
    source = tmp_path / "big.ts"
    source.write_bytes(b"x" * 4096)
    stored = await storage.ingest_source(media_id=str(uuid4()), source_path=source)

    monkeypatch.setattr(module, "_MAX_IN_MEMORY_OBJECT_BYTES", 1024)
    with pytest.raises(RecordingMediaStorageFailure) as error:
        await storage.read(
            storage_locator=stored.storage_locator, content_type="video/mp2t"
        )
    assert error.value.outcome == "failed"
    assert error.value.reason_code == (
        "recording_media_delivery_object_exceeds_memory_ceiling"
    )
    # A range inside the ceiling is unaffected by it.
    ranged = await storage.read(
        storage_locator=stored.storage_locator,
        content_type="video/mp2t",
        range_header="bytes=0-15",
    )
    assert ranged.status_code == 206 and len(ranged.content) == 16


async def test_the_whole_object_store_call_cannot_be_made_by_accident() -> None:
    """``_get`` requires a byte range, so the killed call cannot come back."""

    import inspect as inspect_module

    from app.services.gathering_recording_media_storage import (
        ProtectedRecordingMediaStorage as Adapter,
    )

    signature = inspect_module.signature(Adapter._get)
    byte_range = signature.parameters["byte_range"]
    assert byte_range.kind is inspect_module.Parameter.KEYWORD_ONLY
    assert byte_range.default is inspect_module.Parameter.empty
