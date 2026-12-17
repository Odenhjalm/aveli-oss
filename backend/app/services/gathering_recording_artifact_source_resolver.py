"""Protected resolution boundary for canonical Recording-derived Artifacts.

The public value accepted here is an opaque descriptor identity plus canonical
lineage.  Provider/storage coordinates remain behind ``ProtectedSourceFetcher``
and the returned local path is a short-lived backend lease.  Nothing in this
module creates Artifact truth or exposes a source to a frontend.
"""

from __future__ import annotations

import errno
import inspect
import os
import re
import stat
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import AsyncIterator, Awaitable, Callable, Literal, Protocol


SourceResolutionOutcome = Literal[
    "retryable",
    "rejected",
    "reconciliation_required",
]

_SAFE_REASON_RE = re.compile(r"^[a-z][a-z0-9_]{2,127}$")


@dataclass(frozen=True, slots=True)
class OpaqueRecordingOutputDescriptor:
    """Artifact-safe descriptor reference.

    Deliberately absent: provider object ids, buckets, object keys, storage
    paths, URLs, signed credentials, payloads, and provider-native evidence.
    """

    descriptor_id: str
    gathering_id: str
    recording_id: str
    completed_recording_version: int
    attempt_id: str
    segment_id: str
    start_evidence_decision_id: str
    terminal_evidence_decision_id: str
    resolution_version: int
    resolution_policy_version: str = "recording_output_descriptor_resolution_v1"
    source_evidence_status: str = "present"

    def validate(self) -> None:
        required = (
            self.descriptor_id,
            self.gathering_id,
            self.recording_id,
            self.attempt_id,
            self.segment_id,
            self.start_evidence_decision_id,
            self.terminal_evidence_decision_id,
            self.resolution_policy_version,
        )
        if any(not value.strip() for value in required):
            raise SourceResolutionFailure(
                "reconciliation_required",
                "artifact_source_descriptor_lineage_incomplete",
            )
        if self.completed_recording_version < 1 or self.resolution_version < 1:
            raise SourceResolutionFailure(
                "reconciliation_required",
                "artifact_source_descriptor_version_invalid",
            )
        if self.source_evidence_status not in {
            "present",
            "missing",
            "ambiguous",
            "expired",
            "deleted",
            "conflicting",
        }:
            raise SourceResolutionFailure(
                "reconciliation_required",
                "artifact_source_descriptor_status_unknown",
            )


@dataclass(frozen=True, slots=True)
class ProtectedSourceMaterial:
    """Short-lived, internal materialization returned by a protected fetcher."""

    descriptor_id: str
    source_identity: str
    source_version: str
    local_path: Path
    authoritative_size_bytes: int
    independently_trusted_sha256: str | None = None
    # The path is a copy on the worker's own disk, and the size and checksum above
    # are those of the bytes the store sent.
    is_private_copy: bool = False


@dataclass(frozen=True, slots=True)
class ProtectedSourceObservation:
    """A resolver-owned observation used to prove immutable source stability."""

    descriptor_id: str
    source_identity: str
    source_version: str
    authoritative_size_bytes: int
    exists: bool = True


class ProtectedSourceFetcher(Protocol):
    """Provider/storage adapter hidden behind the Artifact resolver boundary."""

    async def materialize(  # noqa: E704
        self, descriptor: OpaqueRecordingOutputDescriptor
    ) -> ProtectedSourceMaterial: ...  # noqa: E704

    async def observe(  # noqa: E704
        self,
        descriptor: OpaqueRecordingOutputDescriptor,
        material: ProtectedSourceMaterial,
    ) -> ProtectedSourceObservation: ...  # noqa: E704

    async def release(self, material: ProtectedSourceMaterial) -> None: ...  # noqa: E704


class SourceResolutionFailure(RuntimeError):
    """A classified, privacy-safe resolver result."""

    def __init__(
        self,
        outcome: SourceResolutionOutcome,
        reason_code: str,
    ) -> None:
        if not _SAFE_REASON_RE.fullmatch(reason_code):
            reason_code = "artifact_source_resolution_failure_unclassified"
        super().__init__(reason_code)
        self.outcome = outcome
        self.reason_code = reason_code


class ProtectedSourceFetchFailure(RuntimeError):
    """Typed adapter failure; adapters must never put coordinates in the reason."""

    def __init__(
        self,
        outcome: SourceResolutionOutcome,
        reason_code: str,
    ) -> None:
        if not _SAFE_REASON_RE.fullmatch(reason_code):
            reason_code = "artifact_source_fetch_failure_unclassified"
        super().__init__(reason_code)
        self.outcome = outcome
        self.reason_code = reason_code


@dataclass(frozen=True, slots=True)
class ProtectedSourceLease:
    descriptor: OpaqueRecordingOutputDescriptor
    material: ProtectedSourceMaterial
    initial_observation: ProtectedSourceObservation


class RecordingArtifactSourceResolver:
    """Resolves exactly one opaque descriptor to one protected local lease."""

    def __init__(self, fetcher: ProtectedSourceFetcher) -> None:
        self._fetcher = fetcher

    @asynccontextmanager
    async def open(
        self, descriptor: OpaqueRecordingOutputDescriptor
    ) -> AsyncIterator[ProtectedSourceLease]:
        descriptor.validate()
        self._preflight_status(descriptor.source_evidence_status)
        material: ProtectedSourceMaterial | None = None
        try:
            try:
                material = await self._fetcher.materialize(descriptor)
            except ProtectedSourceFetchFailure as exc:
                raise SourceResolutionFailure(exc.outcome, exc.reason_code) from exc
            except (TimeoutError, ConnectionError, OSError) as exc:
                raise SourceResolutionFailure(
                    "retryable",
                    "artifact_source_materialization_temporarily_unavailable",
                ) from exc
            except Exception as exc:
                raise SourceResolutionFailure(
                    "reconciliation_required",
                    "artifact_source_materialization_result_unknown",
                ) from exc

            self._validate_material(descriptor, material)
            try:
                observation = await self._fetcher.observe(descriptor, material)
            except ProtectedSourceFetchFailure as exc:
                raise SourceResolutionFailure(exc.outcome, exc.reason_code) from exc
            except (TimeoutError, ConnectionError, OSError) as exc:
                raise SourceResolutionFailure(
                    "retryable",
                    "artifact_source_observation_temporarily_unavailable",
                ) from exc
            except Exception as exc:
                raise SourceResolutionFailure(
                    "reconciliation_required",
                    "artifact_source_observation_result_unknown",
                ) from exc
            self._validate_observation(material, observation)
            yield ProtectedSourceLease(descriptor, material, observation)
        finally:
            if material is not None:
                await _release_protected_material(self._fetcher.release, material)

    async def confirm_unchanged(self, lease: ProtectedSourceLease) -> None:
        try:
            current = await self._fetcher.observe(lease.descriptor, lease.material)
        except ProtectedSourceFetchFailure as exc:
            raise SourceResolutionFailure(exc.outcome, exc.reason_code) from exc
        except (TimeoutError, ConnectionError, OSError) as exc:
            raise SourceResolutionFailure(
                "retryable",
                "artifact_source_stability_check_temporarily_unavailable",
            ) from exc
        except Exception as exc:
            raise SourceResolutionFailure(
                "reconciliation_required",
                "artifact_source_stability_result_unknown",
            ) from exc

        self._validate_observation(lease.material, current)
        if current != lease.initial_observation:
            raise SourceResolutionFailure(
                "reconciliation_required",
                "artifact_source_changed_during_validation",
            )

    @staticmethod
    def _preflight_status(status: str) -> None:
        if status in {"missing", "deleted"}:
            raise SourceResolutionFailure(
                "rejected",
                "artifact_source_conclusively_absent",
            )
        if status in {"ambiguous", "conflicting"}:
            raise SourceResolutionFailure(
                "reconciliation_required",
                "artifact_source_descriptor_conflicting",
            )
        # ``expired`` is intentionally resolved.  The descriptor contains no
        # signed URL, so a protected fetcher may issue a fresh internal lease.

    @staticmethod
    def _validate_material(
        descriptor: OpaqueRecordingOutputDescriptor,
        material: ProtectedSourceMaterial,
    ) -> None:
        if material.descriptor_id != descriptor.descriptor_id:
            raise SourceResolutionFailure(
                "reconciliation_required",
                "artifact_source_descriptor_binding_conflict",
            )
        if not material.source_identity.strip() or not material.source_version.strip():
            raise SourceResolutionFailure(
                "reconciliation_required",
                "artifact_source_immutable_identity_unresolved",
            )
        if material.authoritative_size_bytes < 0:
            raise SourceResolutionFailure(
                "reconciliation_required",
                "artifact_source_authoritative_size_invalid",
            )
        if not material.local_path.is_absolute():
            raise SourceResolutionFailure(
                "reconciliation_required",
                "artifact_source_handle_not_protected",
            )
        if material.independently_trusted_sha256 is not None:
            digest = material.independently_trusted_sha256.lower()
            if len(digest) != 64 or any(ch not in "0123456789abcdef" for ch in digest):
                raise SourceResolutionFailure(
                    "reconciliation_required",
                    "artifact_source_trusted_checksum_invalid",
                )

    @staticmethod
    def _validate_observation(
        material: ProtectedSourceMaterial,
        observation: ProtectedSourceObservation,
    ) -> None:
        if not observation.exists:
            raise SourceResolutionFailure(
                "rejected",
                "artifact_source_conclusively_absent",
            )
        expected = (
            material.descriptor_id,
            material.source_identity,
            material.source_version,
            material.authoritative_size_bytes,
        )
        actual = (
            observation.descriptor_id,
            observation.source_identity,
            observation.source_version,
            observation.authoritative_size_bytes,
        )
        if actual != expected:
            raise SourceResolutionFailure(
                "reconciliation_required",
                "artifact_source_immutable_binding_conflict",
            )


def open_protected_regular_file(path: Path) -> int:
    """Open a protected local handle without following a final symlink."""

    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = (
            _open_windows_without_reparse(path)
            if os.name == "nt"
            else os.open(path, flags)
        )
    except OSError as exc:
        outcome, reason_code = classify_protected_read_error(exc)
        raise SourceResolutionFailure(outcome, reason_code) from exc
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise SourceResolutionFailure(
                "rejected",
                "artifact_source_not_regular_file",
            )
    except Exception:
        os.close(descriptor)
        raise
    return descriptor


def _open_windows_without_reparse(path: Path) -> int:
    """Windows equivalent of O_NOFOLLOW, checked on the opened handle.

    A pathname lstat check followed by os.open would leave a replacement race.
    FILE_FLAG_OPEN_REPARSE_POINT opens the final link itself, never its target.
    """
    import ctypes
    from ctypes import wintypes
    import msvcrt

    class FileAttributeTagInfo(ctypes.Structure):
        _fields_ = [("attributes", wintypes.DWORD), ("reparse_tag", wintypes.DWORD)]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    create_file = kernel32.CreateFileW
    create_file.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
        wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
    ]
    create_file.restype = wintypes.HANDLE
    get_info = kernel32.GetFileInformationByHandleEx
    get_info.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    get_info.restype = wintypes.BOOL
    close_handle = kernel32.CloseHandle
    close_handle.argtypes = [wintypes.HANDLE]
    close_handle.restype = wintypes.BOOL

    handle = create_file(
        os.fspath(path),
        0x80000000,  # GENERIC_READ
        0x00000007,  # FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE
        None,
        3,  # OPEN_EXISTING: this reader never creates or truncates a file.
        0x00200000 | 0x02000000,  # OPEN_REPARSE_POINT | BACKUP_SEMANTICS
        None,
    )
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        info = FileAttributeTagInfo()
        if not get_info(handle, 9, ctypes.byref(info), ctypes.sizeof(info)):
            raise ctypes.WinError(ctypes.get_last_error())
        if info.attributes & 0x00000400:  # FILE_ATTRIBUTE_REPARSE_POINT
            raise SourceResolutionFailure("rejected", "artifact_source_unreadable")
        # The CRT descriptor takes ownership; os.close closes its native handle.
        return msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY | os.O_NOINHERIT)
    except BaseException:
        close_handle(handle)
        raise


def classify_protected_read_error(
    error: OSError,
) -> tuple[SourceResolutionOutcome, str]:
    """Separate stable unreadability from transient or contradictory I/O."""

    if error.errno in {errno.EACCES, errno.EPERM, errno.EISDIR, errno.ELOOP}:
        return "rejected", "artifact_source_unreadable"
    if error.errno in {errno.ENOENT, getattr(errno, "ESTALE", -1)}:
        return "reconciliation_required", "artifact_source_handle_disappeared"
    return "retryable", "artifact_source_read_temporarily_unavailable"


async def _release_protected_material(
    release: Callable[[ProtectedSourceMaterial], Awaitable[None] | None],
    material: ProtectedSourceMaterial,
) -> None:
    try:
        result = release(material)
        if inspect.isawaitable(result):
            await result
    except ProtectedSourceFetchFailure as exc:
        raise SourceResolutionFailure(exc.outcome, exc.reason_code) from exc
    except OSError as exc:
        raise SourceResolutionFailure(
            "retryable",
            "artifact_source_protected_handle_cleanup_temporarily_unavailable",
        ) from exc
    except Exception as exc:
        raise SourceResolutionFailure(
            "reconciliation_required",
            "artifact_source_protected_handle_cleanup_result_unknown",
        ) from exc
