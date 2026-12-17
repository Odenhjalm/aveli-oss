
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass
import hashlib
from pathlib import Path, PurePosixPath
import shutil
from typing import AsyncIterator, Callable, Iterable, Protocol
from uuid import UUID, uuid4

from .recording_object_store_retry import store_answers
from .recording_source_object_storage import (
    ListedObject,
    ObjectBody,
    ObjectHead,
    RecordingSourceObjectStorageError,
    StoredObject,
)


DEFAULT_MEDIA_KEY_PREFIX = "recording-media"

# Never written: the question is whether the store answers, not what it holds.
_AVAILABILITY_LOCATOR = "availability"
_ENTRY_MANIFEST_LOGICAL_NAME = "index.m3u8"
_HASH_CHUNK_BYTES = 1024 * 1024
_STORAGE_VERSION_PREFIX = "rms2:"
_MAX_IN_MEMORY_OBJECT_BYTES = 64 * 1024 * 1024


class RecordingMediaStorageFailure(RuntimeError):
    def __init__(self, outcome: str, reason_code: str) -> None:
        super().__init__(reason_code)
        self.outcome = outcome
        self.reason_code = reason_code


@dataclass(frozen=True, slots=True)
class StoredRecordingMediaObject:
    logical_name: str
    storage_locator: str
    content_type: str
    sha256: str
    byte_count: int
    storage_version: str


@dataclass(frozen=True, slots=True)
class StoredRecordingMediaRead:
    content: bytes
    content_type: str
    status_code: int
    byte_count: int
    content_range: str | None
    accept_ranges: str = "bytes"


class RecordingMediaObjectStore(Protocol):
    """The object-store surface this adapter needs, and nothing more."""

    async def put_object(
        self,
        object_key: str,
        *,
        source_path: Path,
        content_type: str,
    ) -> StoredObject:
        ...

    async def get_object_bytes(
        self,
        object_key: str,
        *,
        byte_range: tuple[int, int] | None = None,
    ) -> ObjectBody:
        ...

    def iter_object(self, object_key: str) -> AsyncIterator[bytes]:
        ...

    async def head_object(self, object_key: str) -> ObjectHead:
        ...

    async def delete_object(self, object_key: str) -> None:
        ...

    async def list_prefix(self, prefix: str) -> tuple[ListedObject, ...]:
        ...


class ProtectedRecordingMediaStorage:
    """Object storage with strict confinement and immutable placement."""

    def __init__(
        self,
        *,
        store: RecordingMediaObjectStore,
        work_root: Path,
        prefix: str = DEFAULT_MEDIA_KEY_PREFIX,
        wrap_store: (
            Callable[[RecordingMediaObjectStore], RecordingMediaObjectStore] | None
        ) = None,
    ) -> None:
        # `wrap_store` lets the worker wait out a transient failure.  The plain
        # store is kept beside it for the one question that must not wait.
        self._plain_store = store
        self._store = store if wrap_store is None else wrap_store(store)
        self._work_root = work_root.expanduser()
        self._prefix = _prefix(prefix)

    async def ingest_source(
        self,
        *,
        media_id: str,
        source_path: Path,
        expected_sha256: str | None = None,
        expected_byte_count: int | None = None,
    ) -> StoredRecordingMediaObject:
        identity = _uuid(media_id, "recording_media_identity_invalid")
        locator = f"{identity}/source/original"
        # The filesystem runtime resolved the source before it looked at the
        # target, so a replay whose source had vanished was refused rather than
        # silently accepted.  Keeping that order keeps the refusal.
        await asyncio.to_thread(_regular_file, source_path)
        if await self._exists(locator):
            result = await self.inspect(
                storage_locator=locator,
                logical_name="source",
                content_type="application/octet-stream",
            )
            _assert_expected(result, expected_sha256, expected_byte_count)
            return result

        digest, size = await asyncio.to_thread(_hash_file, source_path)
        if size < 1:
            raise RecordingMediaStorageFailure(
                "failed", "recording_media_storage_source_empty"
            )
        if expected_sha256 is not None and digest != expected_sha256:
            raise RecordingMediaStorageFailure(
                "reconciliation_required",
                "recording_media_ingest_checksum_conflict",
            )
        if expected_byte_count is not None and size != expected_byte_count:
            raise RecordingMediaStorageFailure(
                "reconciliation_required",
                "recording_media_ingest_byte_count_conflict",
            )
        await self._put(locator, source_path, "application/octet-stream")
        observed = await self.inspect(
            storage_locator=locator,
            logical_name="source",
            content_type="application/octet-stream",
        )
        if observed.sha256 != digest or observed.byte_count != size:
            raise RecordingMediaStorageFailure(
                "reconciliation_required",
                "recording_media_ingest_placement_conflict",
            )
        return observed

    async def publish_hls_family(
        self,
        *,
        media_id: str,
        attempt_id: str,
        source_directory: Path,
        members: Iterable[tuple[str, str]],
    ) -> tuple[StoredRecordingMediaObject, ...]:
        member_values = tuple(members)
        if not member_values:
            raise RecordingMediaStorageFailure(
                "failed", "recording_media_hls_family_empty"
            )
        identity = _uuid(media_id, "recording_media_identity_invalid")
        attempt = _uuid(attempt_id, "recording_media_attempt_identity_invalid")
        family = f"{identity}/attempts/{attempt}/hls"
        normalized = _normalized_members(member_values)
        entry_locator = f"{family}/{_ENTRY_MANIFEST_LOGICAL_NAME}"
        if not any(name == _ENTRY_MANIFEST_LOGICAL_NAME for name, _ in normalized):
            raise RecordingMediaStorageFailure(
                "failed", "recording_media_hls_entry_member_missing"
            )

        if not await self._exists(entry_locator):
            source_root = await asyncio.to_thread(
                _staging_root, source_directory
            )
            staged = await asyncio.to_thread(
                _staged_members, source_root, normalized
            )
            # The entry manifest is written last: it is the family's only door,
            # so an interrupted publish leaves no addressable family behind.
            for name, content_type in normalized:
                if name == _ENTRY_MANIFEST_LOGICAL_NAME:
                    continue
                await self._put(f"{family}/{name}", staged[name], content_type)
            await self._put(
                entry_locator,
                staged[_ENTRY_MANIFEST_LOGICAL_NAME],
                dict(normalized)[_ENTRY_MANIFEST_LOGICAL_NAME],
            )

        results = tuple(
            [
                await self.inspect(
                    storage_locator=f"{family}/{name}",
                    logical_name=name,
                    content_type=content_type,
                )
                for name, content_type in normalized
            ]
        )
        if any(item.byte_count < 1 for item in results):
            raise RecordingMediaStorageFailure(
                "failed", "recording_media_hls_member_empty"
            )
        return results

    async def inspect(
        self, *, storage_locator: str, logical_name: str, content_type: str
    ) -> StoredRecordingMediaObject:
        locator = _locator(storage_locator)
        name = _logical_name(logical_name)
        media_type = _content_type(content_type)
        digest, size = await self._stream_digest(locator)
        return StoredRecordingMediaObject(
            logical_name=name,
            storage_locator=locator,
            content_type=media_type,
            sha256=digest,
            byte_count=size,
            storage_version=_storage_version(digest, size),
        )

    @asynccontextmanager
    async def open_protected_object(
        self,
        *,
        storage_locator: str,
        expected_storage_version: str | None = None,
        expected_sha256: str | None = None,
        expected_byte_count: int | None = None,
    ) -> AsyncIterator[Path]:
        """Lease one ingested object as a local file an external tool can open.

        Object storage hands out bytes, not paths, and the transcoder needs a
        path.  The bytes are materialised under the work root for the body's
        duration and removed afterwards; the local copy is re-hashed on the way
        out, so a tool that rewrote its own input is refused exactly as the
        filesystem runtime refused it.
        """

        lease_root = await asyncio.to_thread(self._lease_root)
        path = lease_root / "original"
        # One pass does what two whole-object reads did: the lease file is
        # written chunk by chunk and `before` is the identity of exactly the
        # bytes that were written, so the evidence check below reads the same
        # object the tool is about to open.
        try:
            before = await self._stream_to_path(_locator(storage_locator), path)
        except BaseException:
            await asyncio.to_thread(shutil.rmtree, lease_root, True)
            raise
        if (
            (
                expected_storage_version is not None
                and before.storage_version != expected_storage_version
            )
            or (expected_sha256 is not None and before.sha256 != expected_sha256)
            or (
                expected_byte_count is not None
                and before.byte_count != expected_byte_count
            )
        ):
            await asyncio.to_thread(shutil.rmtree, lease_root, True)
            raise RecordingMediaStorageFailure(
                "failed",
                "recording_media_storage_ingest_evidence_conflict",
            )
        stopped = False
        try:
            yield path
        except asyncio.CancelledError:
            # Work that was stopped has no result for the reads below to vouch
            # for, and they would fetch the whole recording once more.
            stopped = True
            raise
        finally:
            try:
                if not stopped:
                    digest, size = await asyncio.to_thread(_hash_file, path)
            finally:
                # Gigabytes, and the stop may also come while they are hashed.
                await asyncio.to_thread(shutil.rmtree, lease_root, True)
            if not stopped:
                # Two things can drift, and the filesystem runtime caught both
                # with one stat: the working copy a tool was handed, and the
                # stored object itself.  A local re-hash catches the first; only
                # a second read of the store catches the second, so both are done.
                after = await self.inspect(
                    storage_locator=before.storage_locator,
                    logical_name="source",
                    content_type="application/octet-stream",
                )
                if (
                    digest != before.sha256
                    or size != before.byte_count
                    or after != before
                ):
                    raise RecordingMediaStorageFailure(
                        "reconciliation_required",
                        "recording_media_storage_object_changed_during_use",
                    )

    @asynccontextmanager
    async def open_protected_hls_family(
        self, *, media_id: str, attempt_id: str
    ) -> AsyncIterator[Path]:
        """Lease one immutable published family by Media/attempt identity."""

        identity = _uuid(media_id, "recording_media_identity_invalid")
        attempt = _uuid(attempt_id, "recording_media_attempt_identity_invalid")
        family = f"{identity}/attempts/{attempt}/hls"
        listed = await self._list(family)
        if not listed:
            raise RecordingMediaStorageFailure(
                "failed", "recording_media_storage_family_unavailable"
            )
        lease_root = await asyncio.to_thread(self._lease_root)
        family_root = lease_root / "hls"
        try:
            await asyncio.to_thread(family_root.mkdir, 0o700, True, True)
            for member in sorted(listed):
                destination = await asyncio.to_thread(
                    _member_destination, family_root, member
                )
                await self._stream_to_path(f"{family}/{member}", destination)
            before = await asyncio.to_thread(_local_inventory, family_root)
        except BaseException:
            # A half-fetched lesson is gigabytes.  Each retried check would
            # otherwise leave another one on the worker's disk.
            await asyncio.to_thread(shutil.rmtree, lease_root, True)
            raise
        if not before:
            await asyncio.to_thread(shutil.rmtree, lease_root, True)
            raise RecordingMediaStorageFailure(
                "failed", "recording_media_storage_family_empty"
            )
        stopped = False
        try:
            yield family_root
        except asyncio.CancelledError:
            # As above: there is no result to vouch for.
            stopped = True
            raise
        finally:
            try:
                if not stopped:
                    after = await asyncio.to_thread(_local_inventory, family_root)
            finally:
                await asyncio.to_thread(shutil.rmtree, lease_root, True)
            if not stopped:
                stored = await self._family_inventory(family)
                if before != after or before != stored:
                    raise RecordingMediaStorageFailure(
                        "reconciliation_required",
                        "recording_media_storage_family_changed_during_use",
                    )

    async def answers(self) -> bool:
        """Whether the store responds at all, asked without the repeats."""

        return await store_answers(self._plain_store, self._key(_AVAILABILITY_LOCATOR))

    async def read(
        self,
        *,
        storage_locator: str,
        content_type: str,
        range_header: str | None = None,
    ) -> StoredRecordingMediaRead:
        locator = _locator(storage_locator)
        media_type = _content_type(content_type)
        total = await self._size(locator)
        if total < 1:
            raise RecordingMediaStorageFailure(
                "failed", "recording_media_delivery_member_empty"
            )
        bounds = _range_bounds(range_header, total)
        if bounds is None:
            content = await self._read_whole(locator, total=total)
            if len(content) != total:
                raise RecordingMediaStorageFailure(
                    "reconciliation_required",
                    "recording_media_delivery_range_read_incomplete",
                )
            return StoredRecordingMediaRead(
                content=content,
                content_type=media_type,
                status_code=200,
                byte_count=total,
                content_range=None,
            )
        start, end = bounds
        body = await self._get(locator, byte_range=(start, end))
        if len(body.content) != end - start + 1:
            raise RecordingMediaStorageFailure(
                "reconciliation_required",
                "recording_media_delivery_range_read_incomplete",
            )
        return StoredRecordingMediaRead(
            content=body.content,
            content_type=media_type,
            status_code=206,
            byte_count=len(body.content),
            content_range=f"bytes {start}-{end}/{total}",
        )

    async def delete_attempt(self, *, media_id: str, attempt_id: str) -> bool:
        identity = _uuid(media_id, "recording_media_identity_invalid")
        attempt = _uuid(attempt_id, "recording_media_attempt_identity_invalid")
        return await self._delete_prefix(f"{identity}/attempts/{attempt}")

    async def delete_media(self, *, media_id: str) -> bool:
        identity = _uuid(media_id, "recording_media_identity_invalid")
        return await self._delete_prefix(identity)

    async def _family_inventory(
        self, family: str
    ) -> tuple[tuple[str, str, int], ...]:
        """The family as the store holds it, in ``_local_inventory``'s shape."""

        inventory: list[tuple[str, str, int]] = []
        for member in sorted(await self._list(family)):
            digest, size = await self._stream_digest(f"{family}/{member}")
            inventory.append((member, digest, size))
        return tuple(inventory)

    # -- store access, every key confined before it leaves this class --------

    def _key(self, locator: str) -> str:
        candidate = f"{self._prefix}/{_locator(locator)}"
        _confined_key(candidate, self._prefix)
        return candidate

    def _prefix_key(self, locator: str) -> str:
        candidate = f"{self._prefix}/{_locator(locator)}/"
        _confined_key(candidate.rstrip("/"), self._prefix)
        return candidate

    def _lease_root(self) -> Path:
        root = self._work_root / "recording_media_leases" / uuid4().hex
        root.mkdir(mode=0o700, parents=True, exist_ok=False)
        return root

    async def _put(self, locator: str, source_path: Path, content_type: str) -> None:
        try:
            await self._store.put_object(
                self._key(locator),
                source_path=source_path,
                content_type=_content_type(content_type),
            )
        except RecordingSourceObjectStorageError as exc:
            # The filesystem runtime refused an empty body while copying it and
            # said so in its own vocabulary; the store refuses it in the store's.
            # Callers read the reason code, so the translation keeps the word.
            if exc.reason_code == "recording_media_object_storage_body_empty":
                raise RecordingMediaStorageFailure(
                    "failed", "recording_media_storage_source_empty"
                ) from exc
            raise _from_store(exc, "recording_media_storage_write_failed") from exc

    async def _get(
        self, locator: str, *, byte_range: tuple[int, int]
    ) -> ObjectBody:
        """One closed byte range, unchanged.

        ``byte_range`` is required: the whole-object form of this call is what
        the OOM killer found, and a required argument is the only way to keep
        it from coming back by accident.  Whole objects go through ``_iter``.
        """

        try:
            return await self._store.get_object_bytes(
                self._key(locator), byte_range=byte_range
            )
        except RecordingSourceObjectStorageError as exc:
            raise _from_store(
                exc, "recording_media_storage_object_unavailable"
            ) from exc

    async def _iter(self, locator: str) -> AsyncIterator[bytes]:
        """The object's bytes, one chunk at a time, never more than one held."""

        try:
            async for chunk in self._store.iter_object(self._key(locator)):
                yield chunk
        except RecordingSourceObjectStorageError as exc:
            raise _from_store(
                exc, "recording_media_storage_object_unavailable"
            ) from exc

    async def _stream_digest(self, locator: str) -> tuple[str, int]:
        """What the object is, learned without ever holding what the object is."""

        digest = hashlib.sha256()
        size = 0
        async for chunk in self._iter(locator):
            digest.update(chunk)
            size += len(chunk)
        return digest.hexdigest(), size

    async def _stream_to_path(
        self, locator: str, destination: Path
    ) -> StoredRecordingMediaObject:
        """Write the object to a local path and report exactly what was written.

        The return value is what ``inspect`` would have returned for the same
        locator, field for field, so a caller that needs both the file and the
        object's identity pays for one pass rather than three.
        """

        digest = hashlib.sha256()
        size = 0
        handle = await asyncio.to_thread(destination.open, "wb")
        try:
            async for chunk in self._iter(locator):
                digest.update(chunk)
                size += len(chunk)
                await asyncio.to_thread(handle.write, chunk)
        finally:
            await asyncio.to_thread(handle.close)
        checksum = digest.hexdigest()
        return StoredRecordingMediaObject(
            logical_name="source",
            storage_locator=locator,
            content_type="application/octet-stream",
            sha256=checksum,
            byte_count=size,
            storage_version=_storage_version(checksum, size),
        )

    async def _read_whole(self, locator: str, *, total: int) -> bytes:
        """The one place a whole object may still become bytes, under a ceiling.

        The delivery contract is bytes, and its objects are one manifest or one
        segment.  The size is known from the head before a byte is fetched, and
        the accumulated length is checked again while it accumulates, so a
        store that contradicts its own head is refused rather than accumulated.
        """

        if total > _MAX_IN_MEMORY_OBJECT_BYTES:
            raise RecordingMediaStorageFailure(
                "failed",
                "recording_media_delivery_object_exceeds_memory_ceiling",
            )
        buffer = bytearray()
        async for chunk in self._iter(locator):
            if len(buffer) + len(chunk) > _MAX_IN_MEMORY_OBJECT_BYTES:
                raise RecordingMediaStorageFailure(
                    "failed",
                    "recording_media_delivery_object_exceeds_memory_ceiling",
                )
            buffer.extend(chunk)
        return bytes(buffer)

    async def _size(self, locator: str) -> int:
        try:
            head = await self._store.head_object(self._key(locator))
        except RecordingSourceObjectStorageError as exc:
            raise _from_store(
                exc, "recording_media_storage_object_unavailable"
            ) from exc
        return head.size_bytes

    async def _exists(self, locator: str) -> bool:
        try:
            await self._store.head_object(self._key(locator))
        except RecordingSourceObjectStorageError as exc:
            if exc.outcome == "rejected":
                return False
            raise _from_store(
                exc, "recording_media_storage_object_unavailable"
            ) from exc
        return True

    async def _list(self, locator: str) -> tuple[str, ...]:
        prefix = self._prefix_key(locator)
        try:
            listed = await self._store.list_prefix(prefix)
        except RecordingSourceObjectStorageError as exc:
            raise _from_store(
                exc, "recording_media_storage_family_inventory_failed"
            ) from exc
        members: list[str] = []
        for entry in listed:
            if not entry.object_key.startswith(prefix):
                raise RecordingMediaStorageFailure(
                    "reconciliation_required",
                    "recording_media_storage_family_invalid",
                )
            members.append(_locator(entry.object_key[len(prefix) :]))
        return tuple(members)

    async def _delete_prefix(self, locator: str) -> bool:
        prefix = self._prefix_key(locator)
        try:
            listed = await self._store.list_prefix(prefix)
            for entry in listed:
                if not entry.object_key.startswith(prefix):
                    raise RecordingMediaStorageFailure(
                        "reconciliation_required",
                        "recording_media_storage_locator_invalid",
                    )
                await self._store.delete_object(entry.object_key)
        except RecordingSourceObjectStorageError as exc:
            raise _from_store(exc, "recording_media_storage_delete_failed") from exc
        return bool(listed)


# The delivery boundary accepts `[a-z0-9_]` in a reason and replaces anything
# else with one unclassified word, so the two reasons are joined by a doubled
# underscore rather than a richer separator: it survives that gate and a reader
# still splits the pair on it.  128 is that gate's own limit.
_REASON_ALPHABET = frozenset("abcdefghijklmnopqrstuvwxyz0123456789_")
_STORE_REASON_JOINER = "__"
_TRAVELLING_REASON_MAX_LENGTH = 128


def _with_store_reason(house_reason: str, store_reason: str) -> str:
    """Carry both words, or the house's alone when the store's cannot travel."""

    joined = f"{house_reason}{_STORE_REASON_JOINER}{store_reason}"
    if (
        store_reason
        and set(store_reason) <= _REASON_ALPHABET
        and len(joined) <= _TRAVELLING_REASON_MAX_LENGTH
    ):
        return joined
    return house_reason


def _from_store(
    exc: RecordingSourceObjectStorageError, reason_code: str
) -> RecordingMediaStorageFailure:

    reason = _with_store_reason(reason_code, exc.reason_code)
    if exc.outcome == "rejected":
        return RecordingMediaStorageFailure("failed", reason)
    if exc.outcome == "retryable":
        return RecordingMediaStorageFailure("retryable", reason)
    return RecordingMediaStorageFailure("reconciliation_required", reason)


def _storage_version(sha256_digest: str, byte_count: int) -> str:

    return _STORAGE_VERSION_PREFIX + hashlib.sha256(
        f"{byte_count}:{sha256_digest}".encode("utf-8")
    ).hexdigest()


def _hash_file(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    try:
        with path.open("rb") as handle:
            while True:
                chunk = handle.read(_HASH_CHUNK_BYTES)
                if not chunk:
                    break
                digest.update(chunk)
                size += len(chunk)
    except OSError as exc:
        raise RecordingMediaStorageFailure(
            "failed", "recording_media_storage_object_unavailable"
        ) from exc
    return digest.hexdigest(), size


def _staging_root(source_directory: Path) -> Path:
    try:
        resolved = source_directory.resolve(strict=True)
    except OSError as exc:
        raise RecordingMediaStorageFailure(
            "failed", "recording_media_hls_staging_invalid"
        ) from exc
    if not resolved.is_dir():
        raise RecordingMediaStorageFailure(
            "failed", "recording_media_hls_staging_invalid"
        )
    return resolved


def _normalized_members(
    members: tuple[tuple[str, str], ...],
) -> tuple[tuple[str, str], ...]:
    seen: set[str] = set()
    normalized: list[tuple[str, str]] = []
    for raw_name, raw_content_type in members:
        name = _logical_name(raw_name)
        if name in seen:
            raise RecordingMediaStorageFailure(
                "failed", "recording_media_hls_member_duplicate"
            )
        seen.add(name)
        normalized.append((name, _content_type(raw_content_type)))
    return tuple(normalized)


def _staged_members(
    source_root: Path, members: tuple[tuple[str, str], ...]
) -> dict[str, Path]:

    staged: dict[str, Path] = {}
    for name, _ in members:
        source = _regular_file(source_root / PurePosixPath(name))
        try:
            source.relative_to(source_root)
        except ValueError as exc:
            raise RecordingMediaStorageFailure(
                "failed", "recording_media_hls_member_outside_staging"
            ) from exc
        staged[name] = source
    return staged


def _member_destination(family_root: Path, member: str) -> Path:
    """Resolve and prepare one member's local path; the bytes arrive streamed."""

    destination = family_root / PurePosixPath(member)
    _confined_path(destination, family_root)
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    return destination


def _local_inventory(family_root: Path) -> tuple[tuple[str, str, int], ...]:
    inventory: list[tuple[str, str, int]] = []
    for path in sorted(family_root.rglob("*")):
        if path.is_dir():
            continue
        digest, size = _hash_file(path)
        if size < 1:
            raise RecordingMediaStorageFailure(
                "failed", "recording_media_storage_family_member_empty"
            )
        inventory.append((path.relative_to(family_root).as_posix(), digest, size))
    return tuple(inventory)


def _regular_file(path: Path) -> Path:
    try:
        resolved = path.resolve(strict=True)
    except OSError as exc:
        raise RecordingMediaStorageFailure(
            "failed", "recording_media_storage_object_unavailable"
        ) from exc
    if not resolved.is_file():
        raise RecordingMediaStorageFailure(
            "reconciliation_required",
            "recording_media_storage_object_invalid",
        )
    return resolved


def _confined_path(path: Path, root: Path) -> None:
    try:
        path.resolve(strict=False).relative_to(root.resolve(strict=False))
    except ValueError as exc:
        raise RecordingMediaStorageFailure(
            "reconciliation_required", "recording_media_storage_locator_invalid"
        ) from exc


def _confined_key(key: str, prefix: str) -> None:
    """The object-storage counterpart of the old path confinement.

    Unconditional, and applied to the composed key rather than to the caller's
    locator, so no combination of prefix and locator can address an object the
    adapter does not own.
    """

    pure = PurePosixPath(key)
    if (
        not key.startswith(f"{prefix}/")
        or pure.is_absolute()
        or key != pure.as_posix()
        or any(part in {"", ".", ".."} for part in pure.parts)
    ):
        raise RecordingMediaStorageFailure(
            "reconciliation_required", "recording_media_storage_locator_invalid"
        )


def _prefix(value: str) -> str:
    candidate = str(value or "").strip().strip("/")
    pure = PurePosixPath(candidate)
    if (
        not candidate
        or candidate != pure.as_posix()
        or any(part in {"", ".", ".."} for part in pure.parts)
    ):
        raise RecordingMediaStorageFailure(
            "reconciliation_required", "recording_media_storage_root_invalid"
        )
    return candidate


def _locator(value: str) -> str:
    candidate = str(value or "").strip().replace("\\", "/")
    pure = PurePosixPath(candidate)
    if (
        not candidate
        or pure.is_absolute()
        or candidate != pure.as_posix()
        or any(part in {"", ".", ".."} for part in pure.parts)
    ):
        raise RecordingMediaStorageFailure(
            "reconciliation_required", "recording_media_storage_locator_invalid"
        )
    return candidate


def _logical_name(value: str) -> str:
    candidate = _locator(value)
    if candidate.startswith("."):
        raise RecordingMediaStorageFailure(
            "failed", "recording_media_hls_member_name_invalid"
        )
    return candidate


def _content_type(value: str) -> str:
    candidate = str(value or "").strip().lower()
    if candidate not in {
        "application/vnd.apple.mpegurl",
        "application/x-mpegurl",
        "video/mp2t",
        "application/octet-stream",
    }:
        raise RecordingMediaStorageFailure(
            "failed", "recording_media_storage_content_type_invalid"
        )
    return candidate


def _uuid(value: str, reason_code: str) -> str:
    try:
        return str(UUID(str(value)))
    except (TypeError, ValueError, AttributeError) as exc:
        raise RecordingMediaStorageFailure(
            "reconciliation_required", reason_code
        ) from exc


def _assert_expected(
    observed: StoredRecordingMediaObject,
    expected_sha256: str | None,
    expected_byte_count: int | None,
) -> None:
    if expected_sha256 is not None and observed.sha256 != expected_sha256:
        raise RecordingMediaStorageFailure(
            "reconciliation_required", "recording_media_storage_replay_conflict"
        )
    if expected_byte_count is not None and observed.byte_count != expected_byte_count:
        raise RecordingMediaStorageFailure(
            "reconciliation_required", "recording_media_storage_replay_conflict"
        )


def _range_bounds(value: str | None, total: int) -> tuple[int, int] | None:
    if value is None or not str(value).strip():
        return None
    candidate = str(value).strip()
    if not candidate.startswith("bytes=") or "," in candidate:
        raise RecordingMediaStorageFailure(
            "rejected", "recording_media_delivery_range_invalid"
        )
    raw_start, separator, raw_end = candidate[6:].partition("-")
    if separator != "-" or (not raw_start and not raw_end):
        raise RecordingMediaStorageFailure(
            "rejected", "recording_media_delivery_range_invalid"
        )
    try:
        if not raw_start:
            suffix = int(raw_end)
            if suffix <= 0:
                raise ValueError
            start = max(0, total - suffix)
            end = total - 1
        else:
            start = int(raw_start)
            end = int(raw_end) if raw_end else total - 1
    except ValueError as exc:
        raise RecordingMediaStorageFailure(
            "rejected", "recording_media_delivery_range_invalid"
        ) from exc
    if start < 0 or start >= total or end < start:
        raise RecordingMediaStorageFailure(
            "rejected", "recording_media_delivery_range_unsatisfiable"
        )
    return start, min(end, total - 1)


__all__ = [
    "DEFAULT_MEDIA_KEY_PREFIX",
    "ProtectedRecordingMediaStorage",
    "RecordingMediaObjectStore",
    "RecordingMediaStorageFailure",
    "StoredRecordingMediaObject",
    "StoredRecordingMediaRead",
]
