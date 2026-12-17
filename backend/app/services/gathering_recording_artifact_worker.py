"""Bounded RP3-I worker for Recording handoff and Artifact policy work.

The worker transports obligations and invokes Artifact Authority.  It never
owns Artifact decisions, Media identity, Replay identity, or source delivery.
Protected source coordinates stay inside the resolver adapter and are never
logged or returned through product surfaces.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import hashlib
import json
import logging
import os
from pathlib import Path, PurePosixPath
import shutil
import stat
import tempfile
import time
from typing import Any, Callable, Mapping, Protocol

from ..config import settings
from ..db import pool
from . import gathering_recording_artifact_service as artifact_authority
from .gathering_recording_artifact_source_resolver import (
    OpaqueRecordingOutputDescriptor,
    ProtectedSourceFetcher,
    ProtectedSourceFetchFailure,
    ProtectedSourceMaterial,
    ProtectedSourceObservation,
    RecordingArtifactSourceResolver,
)
from .gathering_recording_artifact_validation_service import (
    PinnedFfmpegArtifactSourceInspector,
    PinnedFfmpegBuild,
    RecordingArtifactSourceValidationService,
)
from .recording_object_store_retry import (
    RetryingRecordingObjectStore,
    StorageSilence,
    storage_waits_end_at,
    store_answers,
    transient_retry_at,
)
from .recording_processors import heed_stop, processors, tell_to_stop
from .recording_source_object_storage import (
    RecordingSourceObjectStorageClient,
    RecordingSourceObjectStorageError,
    settings_from_config,
)


logger = logging.getLogger(__name__)

DEFAULT_BATCH_SIZE = 5
DEFAULT_POLL_INTERVAL_SECONDS = 5
MAX_RETRY_DELAY_SECONDS = 15 * 60
# Kept free at the end of a claim, so that a storage failure can still be
# recorded before another process may take the claim back.
CLAIM_CLOSING_SECONDS = 60.0
# The bucket is asked about this name only to see whether it answers.
_AVAILABILITY_KEY = "availability"
_REJECTED_ARTIFACT_STATES = frozenset(
    {"validation_rejected", "review_rejected", "moderation_rejected"}
)
_storage_silence = StorageSilence("artifact")

_worker_task: asyncio.Task[None] | None = None
_verification_mode = False
_worker_run_started_at: float | None = None
_last_failure_reason: str | None = None
_last_processed_count = 0
_last_run_completed_at: float | None = None


class RecordingArtifactWorkerError(RuntimeError):
    retryable = False

    def __init__(self, reason_code: str, *, retryable: bool = False) -> None:
        super().__init__(reason_code)
        self.reason_code = _safe_reason(
            reason_code, "recording_artifact_worker_processing_error"
        )
        self.retryable = retryable


@dataclass(frozen=True, slots=True)
class RecordingArtifactWorkerDecision:
    status: str
    reason_code: str
    work_kind: str | None = None


@dataclass(frozen=True, slots=True)
class ProtectedDescriptorCoordinates:
    descriptor_id: str
    provider_name: str
    provider_object_identity: str
    storage_namespace: str | None
    storage_object_key: str | None
    storage_object_version: str | None
    size_hint_bytes: int | None

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "ProtectedDescriptorCoordinates":
        size_value = value.get("size_hint_bytes")
        try:
            size_hint = int(size_value) if size_value is not None else None
        except (TypeError, ValueError) as exc:
            raise RecordingArtifactWorkerError(
                "artifact_source_size_hint_invalid"
            ) from exc
        return cls(
            descriptor_id=_required_text(
                value.get("descriptor_id"), "artifact_source_descriptor_missing"
            ),
            provider_name=_required_text(
                value.get("provider_name"), "artifact_source_provider_missing"
            ),
            provider_object_identity=_required_text(
                value.get("provider_object_identity"),
                "artifact_source_object_identity_missing",
            ),
            storage_namespace=_optional_text(value.get("storage_namespace")),
            storage_object_key=_optional_text(value.get("storage_object_key")),
            storage_object_version=_optional_text(
                value.get("storage_object_version")
            ),
            size_hint_bytes=size_hint,
        )


class ProtectedArtifactSourceFetcher(ProtectedSourceFetcher, Protocol):
    """The fetcher surface the Artifact worker actually depends on.

    ``ProtectedSourceFetcher`` covers what the resolver calls.  Source cleanup
    additionally calls ``delete_source()`` directly, so the worker states that
    obligation here rather than leaving it implicit.
    """

    async def delete_source(self) -> None: ...  # noqa: E704


class ProtectedLocalArtifactSourceFetcher:
    """Resolve one protected descriptor beneath an explicitly configured root."""

    def __init__(self, *, root: Path, coordinates: ProtectedDescriptorCoordinates):
        self._root = root.expanduser()
        self._coordinates = coordinates

    async def materialize(
        self, descriptor: OpaqueRecordingOutputDescriptor
    ) -> ProtectedSourceMaterial:
        if descriptor.descriptor_id != self._coordinates.descriptor_id:
            raise ProtectedSourceFetchFailure(
                "reconciliation_required",
                "artifact_source_descriptor_binding_conflict",
            )
        path = await asyncio.to_thread(self._protected_path, True)
        observed = await asyncio.to_thread(self._stat_source, path)
        if (
            self._coordinates.size_hint_bytes is not None
            and self._coordinates.size_hint_bytes != observed.st_size
        ):
            raise ProtectedSourceFetchFailure(
                "reconciliation_required",
                "artifact_source_provider_size_evidence_conflict",
            )
        return ProtectedSourceMaterial(
            descriptor_id=descriptor.descriptor_id,
            source_identity=self._source_identity(),
            source_version=self._source_version(observed),
            local_path=path,
            authoritative_size_bytes=observed.st_size,
            # Provider-reported checksums are subordinate evidence and are not
            # independently trusted for APA-v1 acceptance.
            independently_trusted_sha256=None,
        )

    async def observe(
        self,
        descriptor: OpaqueRecordingOutputDescriptor,
        material: ProtectedSourceMaterial,
    ) -> ProtectedSourceObservation:
        if descriptor.descriptor_id != self._coordinates.descriptor_id:
            raise ProtectedSourceFetchFailure(
                "reconciliation_required",
                "artifact_source_descriptor_binding_conflict",
            )
        path = await asyncio.to_thread(self._protected_path, True)
        if path != material.local_path:
            raise ProtectedSourceFetchFailure(
                "reconciliation_required",
                "artifact_source_protected_handle_conflict",
            )
        observed = await asyncio.to_thread(self._stat_source, path)
        return ProtectedSourceObservation(
            descriptor_id=descriptor.descriptor_id,
            source_identity=self._source_identity(),
            source_version=self._source_version(observed),
            authoritative_size_bytes=observed.st_size,
            exists=True,
        )

    async def release(self, material: ProtectedSourceMaterial) -> None:
        del material

    async def delete_source(self) -> None:
        try:
            path = await asyncio.to_thread(self._protected_path, False)
        except ProtectedSourceFetchFailure as exc:
            if exc.reason_code == "artifact_source_conclusively_absent":
                return
            raise
        try:
            await asyncio.to_thread(path.unlink)
        except FileNotFoundError:
            return
        except PermissionError as exc:
            raise ProtectedSourceFetchFailure(
                "rejected", "artifact_source_cleanup_not_authorized"
            ) from exc
        except OSError as exc:
            raise ProtectedSourceFetchFailure(
                "retryable", "artifact_source_cleanup_temporarily_unavailable"
            ) from exc

    def _protected_path(self, require_exists: bool) -> Path:
        try:
            root = self._root.resolve(strict=True)
        except (FileNotFoundError, NotADirectoryError) as exc:
            raise ProtectedSourceFetchFailure(
                "retryable", "artifact_source_root_temporarily_unavailable"
            ) from exc
        except OSError as exc:
            raise ProtectedSourceFetchFailure(
                "retryable", "artifact_source_root_temporarily_unavailable"
            ) from exc
        if not root.is_dir():
            raise ProtectedSourceFetchFailure(
                "reconciliation_required", "artifact_source_root_invalid"
            )

        raw_key = (
            self._coordinates.storage_object_key
            or self._coordinates.provider_object_identity
        )
        parts: list[str] = []
        for raw_part in (self._coordinates.storage_namespace, raw_key):
            if raw_part is None:
                continue
            normalized = PurePosixPath(raw_part)
            if (
                normalized.is_absolute()
                or ".." in normalized.parts
                or "\\" in raw_part
                or "\x00" in raw_part
            ):
                raise ProtectedSourceFetchFailure(
                    "reconciliation_required",
                    "artifact_source_coordinate_invalid",
                )
            parts.extend(part for part in normalized.parts if part not in {"", "."})
        if not parts:
            raise ProtectedSourceFetchFailure(
                "reconciliation_required", "artifact_source_coordinate_missing"
            )
        candidate = root.joinpath(*parts)
        try:
            current = root
            for part in parts:
                current = current / part
                try:
                    component = current.lstat()
                except FileNotFoundError:
                    if current == candidate:
                        raise ProtectedSourceFetchFailure(
                            "rejected", "artifact_source_conclusively_absent"
                        )
                    raise
                if stat.S_ISLNK(component.st_mode):
                    raise ProtectedSourceFetchFailure(
                        "rejected", "artifact_source_symlink_rejected"
                    )
            resolved = candidate.resolve(strict=require_exists)
        except ProtectedSourceFetchFailure:
            raise
        except FileNotFoundError as exc:
            raise ProtectedSourceFetchFailure(
                "rejected", "artifact_source_conclusively_absent"
            ) from exc
        except OSError as exc:
            raise ProtectedSourceFetchFailure(
                "retryable", "artifact_source_resolution_temporarily_unavailable"
            ) from exc
        try:
            common = os.path.commonpath((str(root), str(resolved)))
        except ValueError as exc:
            raise ProtectedSourceFetchFailure(
                "reconciliation_required", "artifact_source_coordinate_invalid"
            ) from exc
        if common != str(root):
            raise ProtectedSourceFetchFailure(
                "reconciliation_required", "artifact_source_coordinate_escape"
            )
        if not require_exists and not resolved.exists():
            raise ProtectedSourceFetchFailure(
                "rejected", "artifact_source_conclusively_absent"
            )
        return resolved

    @staticmethod
    def _stat_source(path: Path) -> os.stat_result:
        try:
            observed = path.stat()
        except FileNotFoundError as exc:
            raise ProtectedSourceFetchFailure(
                "rejected", "artifact_source_conclusively_absent"
            ) from exc
        except PermissionError as exc:
            raise ProtectedSourceFetchFailure(
                "rejected", "artifact_source_unreadable"
            ) from exc
        except OSError as exc:
            raise ProtectedSourceFetchFailure(
                "retryable", "artifact_source_observation_temporarily_unavailable"
            ) from exc
        if not stat.S_ISREG(observed.st_mode):
            raise ProtectedSourceFetchFailure(
                "rejected", "artifact_source_not_regular_file"
            )
        return observed

    def _source_identity(self) -> str:
        return json.dumps(
            {
                "provider": self._coordinates.provider_name,
                "descriptor": self._coordinates.descriptor_id,
                "object": self._coordinates.provider_object_identity,
                "namespace": self._coordinates.storage_namespace,
                "key": self._coordinates.storage_object_key,
            },
            sort_keys=True,
            separators=(",", ":"),
        )

    def _source_version(self, observed: os.stat_result) -> str:
        return json.dumps(
            {
                "declared": self._coordinates.storage_object_version,
                "device": observed.st_dev,
                "inode": observed.st_ino,
                "size": observed.st_size,
                "mtime_ns": observed.st_mtime_ns,
            },
            sort_keys=True,
            separators=(",", ":"),
        )


class ProtectedObjectStorageArtifactSourceFetcher:

    def __init__(
        self,
        *,
        client_factory: Callable[[], RecordingSourceObjectStorageClient],
        coordinates: ProtectedDescriptorCoordinates,
    ) -> None:
        self._client_factory = client_factory
        self._client: RecordingSourceObjectStorageClient | None = None
        self._coordinates = coordinates

    def _resolve_client(self) -> RecordingSourceObjectStorageClient:
        # Built on first use so a configuration fault is classified by the
        # resolver boundary instead of escaping as an untyped construction
        # error at the call site.
        if self._client is None:
            try:
                self._client = self._client_factory()
            except RecordingSourceObjectStorageError as exc:
                raise ProtectedSourceFetchFailure(
                    exc.outcome, exc.reason_code
                ) from exc
        return self._client

    async def materialize(
        self, descriptor: OpaqueRecordingOutputDescriptor
    ) -> ProtectedSourceMaterial:
        self._assert_descriptor(descriptor)
        client = self._resolve_client()
        object_key = self._object_key(client)
        directory = Path(
            await asyncio.to_thread(tempfile.mkdtemp, prefix="recording-source-")
        )
        path = (directory / "source").resolve()
        digest = hashlib.sha256()
        size = 0
        try:
            handle = await asyncio.to_thread(path.open, "wb")
            try:
                async for chunk in client.iter_object(object_key):
                    await asyncio.to_thread(handle.write, chunk)
                    digest.update(chunk)
                    size += len(chunk)
            finally:
                await asyncio.to_thread(handle.close)
        except RecordingSourceObjectStorageError as exc:
            await self._discard(directory)
            raise ProtectedSourceFetchFailure(exc.outcome, exc.reason_code) from exc
        except BaseException:
            await self._discard(directory)
            raise

        if (
            self._coordinates.size_hint_bytes is not None
            and self._coordinates.size_hint_bytes != size
        ):
            await self._discard(directory)
            raise ProtectedSourceFetchFailure(
                "reconciliation_required",
                "artifact_source_provider_size_evidence_conflict",
            )
        checksum = digest.hexdigest()
        return ProtectedSourceMaterial(
            descriptor_id=descriptor.descriptor_id,
            source_identity=self._source_identity(),
            # The digest is computed over the bytes actually received.  A
            # provider-reported ETag or checksum is never trusted here.
            source_version=self._source_version(checksum=checksum, size=size),
            local_path=path,
            authoritative_size_bytes=size,
            independently_trusted_sha256=checksum,
            is_private_copy=True,
        )

    async def observe(
        self,
        descriptor: OpaqueRecordingOutputDescriptor,
        material: ProtectedSourceMaterial,
    ) -> ProtectedSourceObservation:
        self._assert_descriptor(descriptor)
        checksum = material.independently_trusted_sha256
        if checksum is None:
            raise ProtectedSourceFetchFailure(
                "reconciliation_required",
                "artifact_source_trusted_checksum_missing",
            )
        client = self._resolve_client()
        object_key = self._object_key(client)
        try:
            head = await client.head_object(object_key)
        except RecordingSourceObjectStorageError as exc:
            raise ProtectedSourceFetchFailure(exc.outcome, exc.reason_code) from exc
        # Stability evidence: the object still exists and still has the byte
        # count that was hashed.  A same-size content swap is caught later,
        # when Media re-materializes and re-hashes the full object.
        return ProtectedSourceObservation(
            descriptor_id=descriptor.descriptor_id,
            source_identity=self._source_identity(),
            source_version=self._source_version(
                checksum=checksum, size=head.size_bytes
            ),
            authoritative_size_bytes=head.size_bytes,
            exists=True,
        )

    async def release(self, material: ProtectedSourceMaterial) -> None:
        await self._discard(material.local_path.parent)

    async def delete_source(self) -> None:
        client = self._resolve_client()
        object_key = self._object_key(client)
        try:
            await client.delete_object(object_key)
        except RecordingSourceObjectStorageError as exc:
            raise ProtectedSourceFetchFailure(exc.outcome, exc.reason_code) from exc

    def _assert_descriptor(
        self, descriptor: OpaqueRecordingOutputDescriptor
    ) -> None:
        if descriptor.descriptor_id != self._coordinates.descriptor_id:
            raise ProtectedSourceFetchFailure(
                "reconciliation_required",
                "artifact_source_descriptor_binding_conflict",
            )

    def _object_key(self, client: RecordingSourceObjectStorageClient) -> str:
        namespace = self._coordinates.storage_namespace
        if namespace is not None and namespace != client.bucket:
            # The descriptor records the bucket the object was written to.  A
            # later reconfiguration must not silently resolve a different one.
            raise ProtectedSourceFetchFailure(
                "reconciliation_required",
                "artifact_source_namespace_binding_conflict",
            )
        raw_key = (
            self._coordinates.storage_object_key
            or self._coordinates.provider_object_identity
        )
        normalized = PurePosixPath(raw_key)
        if (
            normalized.is_absolute()
            or ".." in normalized.parts
            or "\\" in raw_key
            or "\x00" in raw_key
        ):
            raise ProtectedSourceFetchFailure(
                "reconciliation_required",
                "artifact_source_coordinate_invalid",
            )
        parts = [part for part in normalized.parts if part not in {"", "."}]
        if not parts:
            raise ProtectedSourceFetchFailure(
                "reconciliation_required", "artifact_source_coordinate_missing"
            )
        return "/".join(parts)

    @staticmethod
    async def _discard(directory: Path) -> None:
        await asyncio.to_thread(shutil.rmtree, directory, True)

    def _source_identity(self) -> str:
        return json.dumps(
            {
                "provider": self._coordinates.provider_name,
                "descriptor": self._coordinates.descriptor_id,
                "object": self._coordinates.provider_object_identity,
                "namespace": self._coordinates.storage_namespace,
                "key": self._coordinates.storage_object_key,
            },
            sort_keys=True,
            separators=(",", ":"),
        )

    def _source_version(self, *, checksum: str, size: int) -> str:
        return json.dumps(
            {
                "declared": self._coordinates.storage_object_version,
                "digest": checksum,
                "size": size,
            },
            sort_keys=True,
            separators=(",", ":"),
        )


def _source_bucket() -> RecordingSourceObjectStorageClient:
    return RecordingSourceObjectStorageClient(settings_from_config(settings))


def build_protected_source_fetcher(
    *,
    coordinates: ProtectedDescriptorCoordinates,
    local_root: Path,
    wrap_client: Callable[[RecordingSourceObjectStorageClient], Any] | None = None,
) -> ProtectedArtifactSourceFetcher:

    if settings.recording_source_uses_object_storage:

        def client_factory() -> Any:
            client = _source_bucket()
            return client if wrap_client is None else wrap_client(client)

        return ProtectedObjectStorageArtifactSourceFetcher(
            client_factory=client_factory,
            coordinates=coordinates,
        )
    return ProtectedLocalArtifactSourceFetcher(
        root=local_root, coordinates=coordinates
    )


def _artifact_repository() -> Any:
    from ..repositories import gathering_recording_artifacts

    return gathering_recording_artifacts


def _recording_repository() -> Any:
    from ..repositories import gathering_recordings

    return gathering_recordings


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _required_text(value: Any, reason_code: str) -> str:
    resolved = str(value or "").strip()
    if not resolved:
        raise RecordingArtifactWorkerError(reason_code)
    return resolved


def _optional_text(value: Any) -> str | None:
    resolved = str(value or "").strip()
    return resolved or None


def _safe_reason(value: Any, default: str) -> str:
    candidate = str(value or "").strip().lower()
    if candidate and len(candidate) <= 128 and all(
        character.isalnum() or character in "_.:-" for character in candidate
    ):
        return candidate
    return default


def _exception_reason(exc: Exception) -> str:
    return _safe_reason(
        getattr(exc, "reason_code", str(exc)),
        "recording_artifact_worker_processing_error",
    )


def _retry_at(attempt_number: int) -> datetime:
    base = max(1, int(settings.recording_artifact_validation_retry_seconds))
    seconds = min(MAX_RETRY_DELAY_SECONDS, base * (2 ** max(0, attempt_number - 1)))
    return datetime.now(UTC) + timedelta(seconds=seconds)


def _next_try_at(attempt_number: int) -> datetime:
    """Ten minutes after the first failed try of a recording, then an hour.

    The waits of a handoff stay short: it moves one row and reads no recording.
    """

    return transient_retry_at(
        int(settings.recording_artifact_transient_retry_seconds),
        failures=attempt_number,
    )


def _reads_the_bucket(row: Mapping[str, Any]) -> bool:
    work_kind = row.get("work_kind")
    if work_kind == "retention_policy":
        return row.get("artifact_state") not in _REJECTED_ARTIFACT_STATES
    return work_kind in {"source_validation", "source_cleanup"}


async def _may_start(row: Mapping[str, Any], processors_free: bool) -> bool:
    """Whether a try of this work would meet what it needs."""

    if row.get("work_kind") == "source_validation" and not processors_free:
        return False
    return not _reads_the_bucket(row) or await _storage_answers()


async def _storage_answers() -> bool:
    """One bounded question, before a try is spent on a silent store."""

    if not settings.recording_source_uses_object_storage:
        return True
    try:
        bucket = _source_bucket()
    except RecordingSourceObjectStorageError:
        # A setting is missing.  The try itself says which, and says it once.
        return True
    answers = await store_answers(bucket, _AVAILABILITY_KEY)
    _storage_silence.observe(answers, now=time.monotonic())
    return answers


def _correlation_fingerprint(*values: str) -> str:
    payload = "\x1f".join(values).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _report_stop(
    *, row: Mapping[str, Any], status: str, stage: str, reason_code: str
) -> None:
    """Nothing starts a stopped lesson again by itself, so a person has to know."""

    subject = row.get("artifact_id") or row.get("id")
    logger.error(
        "CANONICAL_RECORDING_ARTIFACT_LESSON_STOPPED",
        extra={
            "canonical_recording_artifact_worker": {
                "status": status,
                "stage": stage,
                "reason_code": _safe_reason(
                    reason_code, "recording_artifact_worker_processing_error"
                ),
                # Tells two stopped lessons apart without naming either.
                "correlation": f"corr_v1_{_correlation_fingerprint(str(subject))}",
                "identifier_logged": False,
                "storage_coordinate_logged": False,
                "private_content_logged": False,
            }
        },
    )


def _emit_event(
    *, event_type: str, result: str, reason_code: str, work_kind: str | None = None
) -> None:
    logger.info(
        "canonical_recording_artifact_worker_%s",
        event_type,
        extra={
            "canonical_recording_artifact_worker": {
                "event_type": event_type,
                "result": result,
                "reason_code": _safe_reason(
                    reason_code, "recording_artifact_worker_event"
                ),
                "work_kind": work_kind,
                "identifier_logged": False,
                "provider_coordinate_logged": False,
                "storage_coordinate_logged": False,
                "checksum_logged": False,
                "probe_output_logged": False,
                "private_content_logged": False,
                "media_mutation": False,
                "replay_mutation": False,
                "frontend_mutation": False,
            }
        },
    )


def _opaque_descriptor(value: Mapping[str, Any]) -> OpaqueRecordingOutputDescriptor:
    completed_version = int(value.get("completed_recording_version") or 0)
    precompletion_version = int(value.get("precompletion_recording_version") or 0)
    # The delta is exactly two, never one. Completion takes two authority
    # versions, not one: `create_or_reuse_output_descriptor` records
    # `precompletion_recording_version` as the version it observed and then
    # bumps once for accepting the descriptor, and
    # `complete_recording_with_handoff` bumps once more for completion itself,
    # writing `completed_recording_version` on the far side of both. The two
    # run back to back inside the single transaction `_accept_terminal_success`
    # holds, and each has exactly one call site, so no partial sequence can
    # commit a different delta -- including the branch where the recording is
    # already `finalizing` and `accept_terminal_and_finalize` is skipped, which
    # shifts both numbers down together and still lands on two.
    if completed_version != precompletion_version + 2:
        raise RecordingArtifactWorkerError(
            "artifact_source_recording_version_conflict"
        )
    return OpaqueRecordingOutputDescriptor(
        descriptor_id=_required_text(
            value.get("descriptor_id"), "artifact_source_descriptor_missing"
        ),
        gathering_id=_required_text(
            value.get("gathering_id"), "artifact_source_gathering_missing"
        ),
        recording_id=_required_text(
            value.get("recording_id"), "artifact_source_recording_missing"
        ),
        completed_recording_version=completed_version,
        attempt_id=_required_text(
            value.get("attempt_id"), "artifact_source_attempt_missing"
        ),
        segment_id=_required_text(
            value.get("segment_id"), "artifact_source_segment_missing"
        ),
        start_evidence_decision_id=_required_text(
            value.get("start_evidence_decision_id"),
            "artifact_source_start_evidence_missing",
        ),
        terminal_evidence_decision_id=_required_text(
            value.get("terminal_evidence_decision_id"),
            "artifact_source_terminal_evidence_missing",
        ),
        resolution_version=int(value.get("resolution_version") or 0),
        resolution_policy_version=_required_text(
            value.get("resolution_policy_version"),
            "artifact_source_resolution_policy_missing",
        ),
        source_evidence_status=_required_text(
            value.get("source_evidence_status"),
            "artifact_source_evidence_status_missing",
        ),
    )


def _validation_runtime(
    value: Mapping[str, Any],
) -> tuple[
    RecordingArtifactSourceValidationService,
    OpaqueRecordingOutputDescriptor,
    ProtectedArtifactSourceFetcher,
]:
    descriptor = _opaque_descriptor(value)
    fetcher = build_protected_source_fetcher(
        coordinates=ProtectedDescriptorCoordinates.from_mapping(value),
        local_root=Path(settings.recording_artifact_source_root),
        wrap_client=RetryingRecordingObjectStore,
    )
    inspector = PinnedFfmpegArtifactSourceInspector(
        PinnedFfmpegBuild(
            ffmpeg_executable=settings.recording_artifact_ffmpeg_binary,
            ffprobe_executable=settings.recording_artifact_ffprobe_binary,
            expected_version=settings.recording_artifact_expected_tool_version,
            expected_configuration_sha256=(
                settings.recording_artifact_expected_tool_configuration_sha256
            ),
            decode_timeout_seconds=float(
                settings.recording_artifact_validation_timeout_seconds
            ),
        )
    )
    return (
        RecordingArtifactSourceValidationService(
            resolver=RecordingArtifactSourceResolver(fetcher),
            inspector=inspector,
        ),
        descriptor,
        fetcher,
    )


async def _mark_handoff(
    *,
    handoff_id: str,
    state: str,
    event_type: str,
    reason_code: str,
    next_attempt_at: datetime | None,
    repository: Any,
    connection_pool: Any,
) -> None:
    async with connection_pool.connection() as conn:
        await repository.append_artifact_handoff_event(
            handoff_id=handoff_id,
            event_type=event_type,
            reason_code=reason_code,
            delivery_state=state,
            next_attempt_at=next_attempt_at,
            conn=conn,
        )
        await conn.commit()


async def process_next_artifact_handoff(
    *,
    recording_repository: Any | None = None,
    authority: Any = artifact_authority,
    connection_pool: Any = pool,
) -> RecordingArtifactWorkerDecision:
    repository = recording_repository or _recording_repository()
    async with connection_pool.connection() as conn:
        claimed = await repository.claim_artifact_handoff(conn=conn)
        await conn.commit()
    if claimed is None:
        return RecordingArtifactWorkerDecision(
            status="idle", reason_code="recording_artifact_handoff_idle"
        )
    row = _mapping(claimed)
    handoff_id = _required_text(
        row.get("id"), "recording_artifact_handoff_identity_missing"
    )
    attempt_number = max(1, int(row.get("delivery_attempts") or 1))
    try:
        async with connection_pool.connection() as conn:
            try:
                await authority.accept_recording_handoff(
                    handoff_id=handoff_id,
                    request_id=f"handoff:{handoff_id}",
                    conn=conn,
                )
            except (
                artifact_authority.ArtifactIntakeRejectedError,
                artifact_authority.ArtifactConflictError,
            ) as exc:
                # The authority intentionally records rejection/conflict before
                # reporting failure; retain that evidence.
                await conn.commit()
                raise exc
            else:
                await conn.commit()
    except artifact_authority.ArtifactIntakeRejectedError as exc:
        reason = _exception_reason(exc)
        await _mark_handoff(
            handoff_id=handoff_id,
            state="receiver_rejected",
            event_type="receiver_rejected",
            reason_code=reason,
            next_attempt_at=None,
            repository=repository,
            connection_pool=connection_pool,
        )
        _report_stop(row=row, status="rejected", stage="handoff", reason_code=reason)
        return RecordingArtifactWorkerDecision("rejected", reason)
    except artifact_authority.ArtifactConflictError as exc:
        reason = _exception_reason(exc)
        await _mark_handoff(
            handoff_id=handoff_id,
            state="reconciliation_required",
            event_type="reconciliation_required",
            reason_code=reason,
            next_attempt_at=None,
            repository=repository,
            connection_pool=connection_pool,
        )
        _report_stop(
            row=row,
            status="reconciliation_required",
            stage="handoff",
            reason_code=reason,
        )
        return RecordingArtifactWorkerDecision("reconciliation_required", reason)
    except Exception as exc:
        reason = _exception_reason(exc)
        exhausted = attempt_number >= max(
            1, int(settings.recording_artifact_handoff_max_attempts)
        )
        state = "reconciliation_required" if exhausted else "retry_wait"
        await _mark_handoff(
            handoff_id=handoff_id,
            state=state,
            event_type=(
                "reconciliation_required" if exhausted else "retry_scheduled"
            ),
            reason_code=reason,
            next_attempt_at=None if exhausted else _retry_at(attempt_number),
            repository=repository,
            connection_pool=connection_pool,
        )
        if exhausted:
            _report_stop(row=row, status=state, stage="handoff", reason_code=reason)
        return RecordingArtifactWorkerDecision(state, reason)

    await _mark_handoff(
        handoff_id=handoff_id,
        state="delivered",
        event_type="delivered",
        reason_code="recording_artifact_handoff_delivered",
        next_attempt_at=None,
        repository=repository,
        connection_pool=connection_pool,
    )
    await _mark_handoff(
        handoff_id=handoff_id,
        state="receiver_accepted",
        event_type="receiver_accepted",
        reason_code="recording_artifact_handoff_receiver_accepted",
        next_attempt_at=None,
        repository=repository,
        connection_pool=connection_pool,
    )
    return RecordingArtifactWorkerDecision(
        "succeeded", "recording_artifact_handoff_receiver_accepted"
    )


async def _load_descriptor_basis(
    *, artifact_id: str, repository: Any, connection_pool: Any
) -> Mapping[str, Any]:
    async with connection_pool.connection() as conn:
        row = await repository.load_protected_output_descriptor(
            artifact_id=artifact_id, conn=conn
        )
        await conn.commit()
    if not isinstance(row, Mapping):
        raise RecordingArtifactWorkerError("artifact_source_descriptor_unresolved")
    # What follows is the whole recording, downloaded and read.
    heed_stop()
    return row


async def _assert_claim(
    *, row: Mapping[str, Any], repository: Any, conn: Any
) -> Mapping[str, Any]:
    claim = await repository.assert_artifact_work_claim(
        obligation_id=_required_text(
            row.get("obligation_id"), "artifact_work_obligation_identity_missing"
        ),
        claim_token=_required_text(
            row.get("claim_token"), "artifact_work_claim_token_missing"
        ),
        conn=conn,
    )
    if not isinstance(claim, Mapping):
        raise RecordingArtifactWorkerError("artifact_work_claim_stale")
    return claim


async def _process_source_validation(
    *, row: Mapping[str, Any], repository: Any, authority: Any, connection_pool: Any
) -> RecordingArtifactWorkerDecision:
    artifact_id = _required_text(
        row.get("artifact_id"), "artifact_work_artifact_identity_missing"
    )
    basis = await _load_descriptor_basis(
        artifact_id=artifact_id,
        repository=repository,
        connection_pool=connection_pool,
    )
    validator, descriptor, _fetcher = _validation_runtime(basis)
    attempt_number = max(1, int(row.get("attempt_number") or 1))
    maximum_attempts = min(
        max(1, int(row.get("max_attempts") or 1)),
        max(1, int(settings.recording_artifact_validation_max_attempts)),
    )
    result = await validator.validate(
        descriptor,
        attempt_number=min(attempt_number, maximum_attempts),
        maximum_attempts=maximum_attempts,
    )
    retry_at = _next_try_at(attempt_number) if result.outcome == "retryable" else None
    async with connection_pool.connection() as conn:
        try:
            await _assert_claim(row=row, repository=repository, conn=conn)
            recorded = await authority.record_source_validation(
                artifact_id=artifact_id,
                work_obligation_id=_required_text(
                    row.get("obligation_id"),
                    "artifact_work_obligation_identity_missing",
                ),
                work_claim_token=_required_text(
                    row.get("claim_token"), "artifact_work_claim_token_missing"
                ),
                evidence=result.to_source_validation_evidence_mapping(),
                reason_code=result.reason_code,
                retry_at=retry_at,
                conn=conn,
            )
        except Exception:
            await conn.rollback()
            raise
        await conn.commit()
    # The authority draws its own conclusion from the evidence, and what it
    # concluded is what stops a lesson.
    if recorded.artifact.state in {"validation_rejected", "reconciliation_required"}:
        _report_stop(
            row=row,
            status=recorded.artifact.state,
            stage="source_validation",
            reason_code=result.reason_code,
        )
    return RecordingArtifactWorkerDecision(
        result.outcome, result.reason_code, "source_validation"
    )


async def _process_policy_work(
    *, row: Mapping[str, Any], repository: Any, authority: Any, connection_pool: Any
) -> RecordingArtifactWorkerDecision:
    artifact_id = _required_text(
        row.get("artifact_id"), "artifact_work_artifact_identity_missing"
    )
    work_kind = _required_text(
        row.get("work_kind"), "artifact_work_kind_missing"
    )
    rejected_state = str(row.get("artifact_state")) in _REJECTED_ARTIFACT_STATES
    if work_kind == "retention_policy" and not rejected_state:
        await _confirm_retention_source(
            artifact_id=artifact_id,
            repository=repository,
            connection_pool=connection_pool,
        )
    async with connection_pool.connection() as conn:
        try:
            await _assert_claim(row=row, repository=repository, conn=conn)
            if work_kind == "review_policy":
                result = await authority.decide_review(
                    artifact_id=artifact_id, decision="not_required", conn=conn
                )
            elif work_kind == "moderation_policy":
                result = await authority.decide_moderation(
                    artifact_id=artifact_id, decision="not_required", conn=conn
                )
            elif work_kind == "retention_policy":
                if rejected_state:
                    result = await authority.retain_rejected_artifact(
                        artifact_id=artifact_id,
                        source_preservation_confirmed=True,
                        conn=conn,
                    )
                else:
                    result = await authority.decide_retention(
                        artifact_id=artifact_id,
                        source_preservation_confirmed=True,
                        hold_status_known=True,
                        active_hold_blocks=False,
                        deletion_pending=False,
                        source_conflict=False,
                        allow_promotion=True,
                        conn=conn,
                    )
            else:
                raise RecordingArtifactWorkerError("artifact_work_kind_unsupported")
            # Idempotent authority observation can leave a redundant fresh claim;
            # close it only when the same fencing token is still current.
            await repository.finish_claimed_artifact_work(
                obligation_id=_required_text(
                    row.get("obligation_id"),
                    "artifact_work_obligation_identity_missing",
                ),
                claim_token=_required_text(
                    row.get("claim_token"), "artifact_work_claim_token_missing"
                ),
                state="succeeded",
                reason_code="artifact_policy_work_idempotently_satisfied",
                event_type="succeeded",
                next_attempt_at=None,
                conn=conn,
            )
        except Exception:
            await conn.rollback()
            raise
        await conn.commit()
    return RecordingArtifactWorkerDecision(
        "succeeded", result.disposition, work_kind
    )


async def _confirm_retention_source(
    *, artifact_id: str, repository: Any, connection_pool: Any
) -> None:
    basis = await _load_descriptor_basis(
        artifact_id=artifact_id,
        repository=repository,
        connection_pool=connection_pool,
    )
    descriptor = _opaque_descriptor(basis)
    fetcher = build_protected_source_fetcher(
        coordinates=ProtectedDescriptorCoordinates.from_mapping(basis),
        local_root=Path(settings.recording_artifact_source_root),
        wrap_client=RetryingRecordingObjectStore,
    )
    resolver = RecordingArtifactSourceResolver(fetcher)
    expected_identity = _required_text(
        basis.get("accepted_source_identity_fingerprint"),
        "artifact_retention_source_identity_unproven",
    )
    expected_version = _required_text(
        basis.get("accepted_source_version_fingerprint"),
        "artifact_retention_source_version_unproven",
    )
    async with resolver.open(descriptor) as lease:
        actual_identity = hashlib.sha256(
            lease.material.source_identity.encode("utf-8")
        ).hexdigest()
        actual_version = hashlib.sha256(
            lease.material.source_version.encode("utf-8")
        ).hexdigest()
        if actual_identity != expected_identity or actual_version != expected_version:
            raise RecordingArtifactWorkerError(
                "artifact_retention_source_version_conflict"
            )
        await resolver.confirm_unchanged(lease)


async def _process_source_cleanup(
    *, row: Mapping[str, Any], repository: Any, connection_pool: Any
) -> RecordingArtifactWorkerDecision:
    artifact_id = _required_text(
        row.get("artifact_id"), "artifact_work_artifact_identity_missing"
    )
    basis = await _load_descriptor_basis(
        artifact_id=artifact_id,
        repository=repository,
        connection_pool=connection_pool,
    )
    fetcher = build_protected_source_fetcher(
        coordinates=ProtectedDescriptorCoordinates.from_mapping(basis),
        local_root=Path(settings.recording_artifact_source_root),
    )
    async with connection_pool.connection() as conn:
        try:
            await _assert_claim(row=row, repository=repository, conn=conn)
            await fetcher.delete_source()
            completed = await repository.finish_claimed_artifact_work(
                obligation_id=_required_text(
                    row.get("obligation_id"),
                    "artifact_work_obligation_identity_missing",
                ),
                claim_token=_required_text(
                    row.get("claim_token"), "artifact_work_claim_token_missing"
                ),
                state="succeeded",
                reason_code="artifact_source_cleanup_succeeded",
                event_type="succeeded",
                next_attempt_at=None,
                conn=conn,
            )
            if completed is None:
                raise RecordingArtifactWorkerError("artifact_work_claim_stale")
        except Exception:
            await conn.rollback()
            raise
        await conn.commit()
    return RecordingArtifactWorkerDecision(
        "succeeded", "artifact_source_cleanup_succeeded", "source_cleanup"
    )


async def _defer_claimed_work(
    *,
    row: Mapping[str, Any],
    reason_code: str,
    repository: Any,
    authority: Any,
    connection_pool: Any,
) -> RecordingArtifactWorkerDecision:
    attempt_number = max(1, int(row.get("attempt_number") or 1))
    maximum_attempts = min(
        max(1, int(row.get("max_attempts") or 1)),
        max(1, int(settings.recording_artifact_validation_max_attempts)),
    )
    exhausted = attempt_number >= maximum_attempts
    state = "reconciliation_required" if exhausted else "retry_wait"
    async with connection_pool.connection() as conn:
        try:
            updated = await repository.finish_claimed_artifact_work(
                obligation_id=_required_text(
                    row.get("obligation_id"),
                    "artifact_work_obligation_identity_missing",
                ),
                claim_token=_required_text(
                    row.get("claim_token"), "artifact_work_claim_token_missing"
                ),
                state=state,
                reason_code=reason_code,
                event_type=(
                    "reconciliation_required" if exhausted else "retry_scheduled"
                ),
                next_attempt_at=None if exhausted else _next_try_at(attempt_number),
                conn=conn,
            )
            if (
                updated is not None
                and exhausted
                and row.get("work_kind") != "source_cleanup"
            ):
                await authority.require_reconciliation(
                    artifact_id=_required_text(
                        row.get("artifact_id"),
                        "artifact_work_artifact_identity_missing",
                    ),
                    reason_code="artifact_work_retry_exhausted",
                    evidence_fingerprint=_correlation_fingerprint(
                        _required_text(
                            row.get("obligation_id"),
                            "artifact_work_obligation_identity_missing",
                        ),
                        reason_code,
                    ),
                    conn=conn,
                )
        except Exception:
            await conn.rollback()
            raise
        await conn.commit()
    resolved_state = (
        str(updated.get("obligation_state")) if updated is not None else "stale"
    )
    if (
        resolved_state == "reconciliation_required"
        and row.get("work_kind") != "source_cleanup"
    ):
        _report_stop(
            row=row,
            status=resolved_state,
            stage=str(row.get("work_kind") or "unknown"),
            reason_code=reason_code,
        )
    return RecordingArtifactWorkerDecision(
        resolved_state,
        reason_code,
        _optional_text(row.get("work_kind")),
    )


async def _hand_back_on_stop(
    *, row: Mapping[str, Any], repository: Any, connection_pool: Any
) -> None:
    """Return work that a stop interrupted, due at once and with its try unspent.

    Every release stops the worker.  Nothing of the work outlives its try: the
    tools only read a private copy, and they have ended.  When the claim cannot be
    returned the stop goes first, and recovery takes the claim back later.
    """

    try:
        async with connection_pool.connection() as conn:
            await repository.finish_claimed_artifact_work(
                obligation_id=_required_text(
                    row.get("obligation_id"),
                    "artifact_work_obligation_identity_missing",
                ),
                claim_token=_required_text(
                    row.get("claim_token"), "artifact_work_claim_token_missing"
                ),
                state="retry_wait",
                reason_code="recording_artifact_worker_stopped",
                event_type="retry_scheduled",
                next_attempt_at=datetime.now(UTC),
                try_spent=False,
                conn=conn,
            )
            await conn.commit()
    except Exception as exc:
        logger.error(
            "CANONICAL_RECORDING_ARTIFACT_NOT_HANDED_BACK",
            extra={
                "canonical_recording_artifact_worker": {
                    "stage": str(row.get("work_kind") or "unknown"),
                    "cause": type(exc).__name__,
                    "identifier_logged": False,
                    "private_content_logged": False,
                }
            },
        )


async def _process_claimed_work(
    *,
    row: Mapping[str, Any],
    work_kind: str | None,
    repository: Any,
    authority: Any,
    connection_pool: Any,
) -> RecordingArtifactWorkerDecision:
    if work_kind == "source_validation":
        return await _process_source_validation(
            row=row,
            repository=repository,
            authority=authority,
            connection_pool=connection_pool,
        )
    if work_kind in {"review_policy", "moderation_policy", "retention_policy"}:
        return await _process_policy_work(
            row=row,
            repository=repository,
            authority=authority,
            connection_pool=connection_pool,
        )
    if work_kind == "source_cleanup":
        return await _process_source_cleanup(
            row=row, repository=repository, connection_pool=connection_pool
        )
    raise RecordingArtifactWorkerError("artifact_work_kind_unsupported")


async def _settle_claimed_work(
    *,
    row: Mapping[str, Any],
    repository: Any,
    authority: Any,
    connection_pool: Any,
) -> RecordingArtifactWorkerDecision:
    work_kind = _optional_text(row.get("work_kind"))
    try:
        return await _process_claimed_work(
            row=row,
            work_kind=work_kind,
            repository=repository,
            authority=authority,
            connection_pool=connection_pool,
        )
    except Exception as exc:
        reason_code = _exception_reason(exc)
    if reason_code == "artifact_work_claim_stale":
        return RecordingArtifactWorkerDecision("stale", reason_code, work_kind)
    return await _defer_claimed_work(
        row=row,
        reason_code=reason_code,
        repository=repository,
        authority=authority,
        connection_pool=connection_pool,
    )


async def process_next_artifact_work(
    *,
    repository: Any | None = None,
    authority: Any = artifact_authority,
    connection_pool: Any = pool,
) -> RecordingArtifactWorkerDecision:
    with processors() as free:
        return await _take_next_artifact_work(
            repository=repository or _artifact_repository(),
            authority=authority,
            connection_pool=connection_pool,
            processors_free=free,
        )


async def _take_next_artifact_work(
    *, repository: Any, authority: Any, connection_pool: Any, processors_free: bool
) -> RecordingArtifactWorkerDecision:
    claim_ends_at = (
        time.monotonic()
        + float(settings.recording_artifact_stale_lock_seconds)
        - CLAIM_CLOSING_SECONDS
    )
    row: Mapping[str, Any] = {}
    heed_stop()
    try:
        async with connection_pool.connection() as conn:
            claimed = await repository.claim_next_artifact_work(conn=conn)
            if claimed is None:
                await conn.commit()
                return RecordingArtifactWorkerDecision(
                    "idle", "recording_artifact_work_idle"
                )
            if not await _may_start(claimed, processors_free):
                # Undone before it was committed: the try is unspent.
                await conn.rollback()
                return RecordingArtifactWorkerDecision(
                    "idle", "recording_artifact_work_not_startable"
                )
            # Known before the commit, because a stop may land on the commit itself.
            row = _mapping(claimed)
            await conn.commit()
        with storage_waits_end_at(claim_ends_at):
            decision = await _settle_claimed_work(
                row=row,
                repository=repository,
                authority=authority,
                connection_pool=connection_pool,
            )
    except asyncio.CancelledError:
        if row:
            await _hand_back_on_stop(
                row=row, repository=repository, connection_pool=connection_pool
            )
        raise
    _emit_event(
        event_type="work_processed",
        result=decision.status,
        reason_code=decision.reason_code,
        work_kind=decision.work_kind,
    )
    return decision


async def recover_stale_work(
    *,
    artifact_repository: Any | None = None,
    recording_repository: Any | None = None,
    authority: Any = artifact_authority,
    connection_pool: Any = pool,
    limit: int = DEFAULT_BATCH_SIZE,
) -> int:
    artifact_repo = artifact_repository or _artifact_repository()
    recording_repo = recording_repository or _recording_repository()
    now = datetime.now(UTC)
    stale_before = now - timedelta(
        seconds=max(1, int(settings.recording_artifact_stale_lock_seconds))
    )
    retry_at = now + timedelta(
        seconds=max(1, int(settings.recording_artifact_validation_retry_seconds))
    )
    async with connection_pool.connection() as conn:
        try:
            handoffs = await recording_repo.release_stale_artifact_handoffs(
                stale_before=stale_before, limit=limit, conn=conn
            )
            recovered = await artifact_repo.release_stale_artifact_work(
                stale_before=stale_before,
                next_attempt_at=retry_at,
                limit=limit,
                conn=conn,
            )
            for row in recovered:
                if (
                    row.get("obligation_state") != "reconciliation_required"
                    or row.get("work_kind") == "source_cleanup"
                ):
                    continue
                await authority.require_reconciliation(
                    artifact_id=_required_text(
                        row.get("artifact_id"),
                        "artifact_work_artifact_identity_missing",
                    ),
                    reason_code="artifact_work_stale_claim_exhausted",
                    evidence_fingerprint=_correlation_fingerprint(
                        _required_text(
                            row.get("obligation_id"),
                            "artifact_work_obligation_identity_missing",
                        ),
                        "stale_claim_exhausted",
                    ),
                    conn=conn,
                )
        except Exception:
            await conn.rollback()
            raise
        await conn.commit()
    for row in recovered:
        if (
            row.get("obligation_state") == "reconciliation_required"
            and row.get("work_kind") != "source_cleanup"
        ):
            _report_stop(
                row=row,
                status="reconciliation_required",
                stage=str(row.get("work_kind") or "unknown"),
                reason_code="artifact_work_stale_claim_exhausted",
            )
    return int(handoffs) + len(recovered)


async def run_once(
    *,
    limit: int = DEFAULT_BATCH_SIZE,
    artifact_repository: Any | None = None,
    recording_repository: Any | None = None,
    authority: Any = artifact_authority,
    connection_pool: Any = pool,
) -> int:
    global _last_processed_count, _last_run_completed_at
    bounded_limit = max(1, int(limit))
    await recover_stale_work(
        artifact_repository=artifact_repository,
        recording_repository=recording_repository,
        authority=authority,
        connection_pool=connection_pool,
        limit=bounded_limit,
    )
    processed = 0
    for _ in range(bounded_limit):
        handoff = await process_next_artifact_handoff(
            recording_repository=recording_repository,
            authority=authority,
            connection_pool=connection_pool,
        )
        if handoff.status != "idle":
            processed += 1
            if processed >= bounded_limit:
                break
        work = await process_next_artifact_work(
            repository=artifact_repository,
            authority=authority,
            connection_pool=connection_pool,
        )
        if work.status != "idle":
            processed += 1
        if handoff.status == "idle" and work.status == "idle":
            break
        if processed >= bounded_limit:
            break
    _last_processed_count = processed
    _last_run_completed_at = time.time()
    _emit_event(
        event_type="run_completed",
        result="completed",
        reason_code="recording_artifact_worker_run_completed",
    )
    return processed


async def _verification_idle_loop() -> None:
    while True:
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            break


async def _poll_loop(*, poll_interval_seconds: int, batch_size: int) -> None:
    global _last_failure_reason
    while True:
        try:
            await run_once(limit=batch_size)
            _last_failure_reason = None
        except asyncio.CancelledError:
            break
        except Exception as exc:
            _last_failure_reason = _exception_reason(exc)
            _emit_event(
                event_type="run_failed",
                result="failed_closed",
                reason_code=_last_failure_reason,
            )
            logger.error(
                "CANONICAL_RECORDING_ARTIFACT_WORKER_FAILED",
                extra={
                    "canonical_recording_artifact_worker": {
                        "reason_code": _last_failure_reason,
                        "cause": type(exc).__name__,
                        "private_content_logged": False,
                    }
                },
            )
        heed_stop()
        await asyncio.sleep(max(1, int(poll_interval_seconds)))


async def start_worker(
    *,
    enabled: bool = False,
    verification_mode: bool = False,
    poll_interval_seconds: int = DEFAULT_POLL_INTERVAL_SECONDS,
    batch_size: int = DEFAULT_BATCH_SIZE,
) -> None:
    global _worker_task, _verification_mode, _worker_run_started_at
    if not enabled:
        _emit_event(
            event_type="startup",
            result="disabled",
            reason_code="recording_artifact_worker_disabled",
        )
        return
    if _worker_task is not None and _worker_task.done():
        _worker_task = None
    if _worker_task is not None:
        return
    _verification_mode = verification_mode
    _worker_run_started_at = time.time()
    _worker_task = asyncio.create_task(
        _verification_idle_loop()
        if verification_mode
        else _poll_loop(
            poll_interval_seconds=max(1, int(poll_interval_seconds)),
            batch_size=max(1, int(batch_size)),
        )
    )
    _emit_event(
        event_type="startup",
        result="verification" if verification_mode else "started",
        reason_code="recording_artifact_worker_started",
    )


async def stop_worker() -> None:
    global _worker_task, _verification_mode, _worker_run_started_at
    if _worker_task is None:
        return
    tell_to_stop(_worker_task)
    try:
        await _worker_task
    except asyncio.CancelledError:
        pass
    _worker_task = None
    _verification_mode = False
    _worker_run_started_at = None
    _emit_event(
        event_type="shutdown",
        result="stopped",
        reason_code="recording_artifact_worker_stopped",
    )


def get_metrics() -> dict[str, Any]:
    running = _worker_task is not None and not _worker_task.done()
    return {
        "posture": "running" if running else "stopped",
        "worker_running": running,
        "verification_mode": _verification_mode,
        "write_suppressed": _verification_mode,
        "explicit_enablement_required": True,
        "last_failure_reason": _last_failure_reason,
        "last_processed_count": _last_processed_count,
        "last_run_completed_at": _last_run_completed_at,
        "worker_run_started_at": _worker_run_started_at,
        "artifact_authority_owned_by_worker": False,
        "provider_coordinate_exposed": False,
        "storage_coordinate_exposed": False,
        "media_mutation": False,
        "replay_mutation": False,
    }


__all__ = [
    "ProtectedDescriptorCoordinates",
    "ProtectedLocalArtifactSourceFetcher",
    "ProtectedObjectStorageArtifactSourceFetcher",
    "RecordingArtifactWorkerDecision",
    "RecordingArtifactWorkerError",
    "build_protected_source_fetcher",
    "get_metrics",
    "process_next_artifact_handoff",
    "process_next_artifact_work",
    "recover_stale_work",
    "run_once",
    "start_worker",
    "stop_worker",
]
