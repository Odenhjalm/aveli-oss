
from __future__ import annotations

from dataclasses import dataclass
import hashlib
from pathlib import Path
import shutil
from typing import AsyncIterator
from uuid import uuid4

from app.services.recording_source_object_storage import (
    ListedObject,
    ObjectBody,
    ObjectHead,
    RecordingSourceObjectStorageError,
    StoredObject,
)


# The real client's `_DOWNLOAD_CHUNK_BYTES`.  A double that streams in a
# different grain would not exercise the same loop the adapter runs.
_CHUNK_BYTES = 1024 * 1024


@dataclass
class _StoredBody:
    content: bytes
    content_type: str


class InMemoryRecordingMediaObjectStore:

    def __init__(self) -> None:
        self._objects: dict[str, _StoredBody] = {}
        self.put_order: list[str] = []
        self.put_calls = 0
        self.delete_calls = 0

    # -- test-side inspection -------------------------------------------------

    def keys(self) -> tuple[str, ...]:
        return tuple(sorted(self._objects))

    def content(self, object_key: str) -> bytes:
        return self._objects[object_key].content

    def overwrite(self, object_key: str, content: bytes) -> None:
        """Replace an object behind the adapter's back, as drift would."""

        stored = self._objects[object_key]
        self._objects[object_key] = _StoredBody(
            content=content, content_type=stored.content_type
        )

    # -- RecordingMediaObjectStore -------------------------------------------

    async def put_object(
        self,
        object_key: str,
        *,
        source_path: Path,
        content_type: str,
    ) -> StoredObject:
        content = source_path.read_bytes()
        if not content:
            raise RecordingSourceObjectStorageError(
                "rejected", "recording_media_object_storage_body_empty"
            )
        self._objects[object_key] = _StoredBody(
            content=content, content_type=content_type
        )
        self.put_order.append(object_key)
        self.put_calls += 1
        return StoredObject(
            object_key=object_key,
            sha256=hashlib.sha256(content).hexdigest(),
            byte_count=len(content),
        )

    async def get_object_bytes(
        self,
        object_key: str,
        *,
        byte_range: tuple[int, int] | None = None,
    ) -> ObjectBody:
        stored = self._require(object_key)
        total = len(stored.content)
        if byte_range is None:
            return ObjectBody(
                content=stored.content,
                total_byte_count=total,
                range_start=None,
                range_end_inclusive=None,
            )
        start, end = byte_range
        return ObjectBody(
            content=stored.content[start : end + 1],
            total_byte_count=total,
            range_start=start,
            range_end_inclusive=end,
        )

    async def iter_object(self, object_key: str) -> AsyncIterator[bytes]:
        """The same bytes the real client streams, in the same 1 MiB chunks."""

        content = self._require(object_key).content
        for start in range(0, len(content), _CHUNK_BYTES):
            yield content[start : start + _CHUNK_BYTES]

    async def head_object(self, object_key: str) -> ObjectHead:
        return ObjectHead(size_bytes=len(self._require(object_key).content))

    async def delete_object(self, object_key: str) -> None:
        self.delete_calls += 1
        self._objects.pop(object_key, None)

    async def list_prefix(self, prefix: str) -> tuple[ListedObject, ...]:
        return tuple(
            ListedObject(object_key=key, size_bytes=len(body.content))
            for key, body in sorted(self._objects.items())
            if key.startswith(prefix)
        )

    def _require(self, object_key: str) -> _StoredBody:
        stored = self._objects.get(object_key)
        if stored is None:
            raise RecordingSourceObjectStorageError(
                "rejected", "artifact_source_conclusively_absent"
            )
        return stored


class FileBackedRecordingMediaObjectStore:
    """Keys to files.  Nothing here ever holds a whole object.

    Written for the lesson-sized proof: a 1.3 GB object exists as one sparse
    file, is served one chunk at a time, and is hashed by ``file_digest`` on
    write, so the test process stays as small as the adapter it measures.
    """

    def __init__(self, root: Path) -> None:
        self._root = root
        self._root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._objects: dict[str, tuple[Path, str]] = {}
        self.put_calls = 0
        self.delete_calls = 0

    # -- test-side inspection -------------------------------------------------

    def seed(self, object_key: str, source_path: Path, content_type: str) -> Path:
        """Adopt an existing file as one object, without copying its bytes.

        The file stays where the caller built it.  A lesson-sized fixture is
        built once and adopted by each store that needs it; copying it would
        cost more than the thing being measured.
        """

        self._objects[object_key] = (source_path, content_type)
        return source_path

    def keys(self) -> tuple[str, ...]:
        return tuple(sorted(self._objects))

    def path(self, object_key: str) -> Path:
        return self._require(object_key)[0]

    # -- RecordingMediaObjectStore -------------------------------------------

    async def put_object(
        self,
        object_key: str,
        *,
        source_path: Path,
        content_type: str,
    ) -> StoredObject:
        if source_path.stat().st_size < 1:
            raise RecordingSourceObjectStorageError(
                "rejected", "recording_media_object_storage_body_empty"
            )
        target = self._root / uuid4().hex
        shutil.copyfile(source_path, target)
        self._objects[object_key] = (target, content_type)
        self.put_calls += 1
        with target.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        return StoredObject(
            object_key=object_key,
            sha256=digest,
            byte_count=target.stat().st_size,
        )

    async def get_object_bytes(
        self,
        object_key: str,
        *,
        byte_range: tuple[int, int] | None = None,
    ) -> ObjectBody:
        path, _ = self._require(object_key)
        total = path.stat().st_size
        with path.open("rb") as stream:
            if byte_range is None:
                return ObjectBody(
                    content=stream.read(),
                    total_byte_count=total,
                    range_start=None,
                    range_end_inclusive=None,
                )
            start, end = byte_range
            stream.seek(start)
            return ObjectBody(
                content=stream.read(end - start + 1),
                total_byte_count=total,
                range_start=start,
                range_end_inclusive=end,
            )

    async def iter_object(self, object_key: str) -> AsyncIterator[bytes]:
        path, _ = self._require(object_key)
        with path.open("rb") as stream:
            while True:
                chunk = stream.read(_CHUNK_BYTES)
                if not chunk:
                    break
                yield chunk

    async def head_object(self, object_key: str) -> ObjectHead:
        return ObjectHead(size_bytes=self._require(object_key)[0].stat().st_size)

    async def delete_object(self, object_key: str) -> None:
        self.delete_calls += 1
        entry = self._objects.pop(object_key, None)
        if entry is not None:
            entry[0].unlink(missing_ok=True)

    async def list_prefix(self, prefix: str) -> tuple[ListedObject, ...]:
        return tuple(
            ListedObject(object_key=key, size_bytes=path.stat().st_size)
            for key, (path, _) in sorted(self._objects.items())
            if key.startswith(prefix)
        )

    def _require(self, object_key: str) -> tuple[Path, str]:
        entry = self._objects.get(object_key)
        if entry is None:
            raise RecordingSourceObjectStorageError(
                "rejected", "artifact_source_conclusively_absent"
            )
        return entry


__all__ = [
    "FileBackedRecordingMediaObjectStore",
    "InMemoryRecordingMediaObjectStore",
]
