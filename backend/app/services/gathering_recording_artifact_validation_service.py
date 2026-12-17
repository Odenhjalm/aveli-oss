
from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal, Mapping, Protocol, Sequence

from app.services.gathering_recording_artifact_source_resolver import (
    OpaqueRecordingOutputDescriptor,
    ProtectedSourceLease,
    ProtectedSourceMaterial,
    RecordingArtifactSourceResolver,
    SourceResolutionFailure,
    classify_protected_read_error,
    open_protected_regular_file,
)


ARTIFACT_POLICY_VERSION = "recording_artifact_operational_policy_v1"
SOURCE_CAPABILITY_VERSION = "recording_replay_video_source_capability_v1"

ValidationOutcome = Literal[
    "accepted",
    "retryable",
    "rejected",
    "reconciliation_required",
]
SourceCapability = Literal[
    "supported_direct",
    "supported_transcode",
    "unsupported",
    "unknown",
]


@dataclass(frozen=True, slots=True)
class PinnedFfmpegBuild:
    ffmpeg_executable: str
    ffprobe_executable: str
    expected_version: str
    expected_configuration_sha256: str
    probe_timeout_seconds: float = 90.0
    decode_timeout_seconds: float = 900.0
    version_timeout_seconds: float = 10.0

    def validate(self) -> None:
        if not self.expected_version.strip():
            raise ValueError("expected ffmpeg version is required")
        digest = self.expected_configuration_sha256.lower()
        if len(digest) != 64 or any(ch not in "0123456789abcdef" for ch in digest):
            raise ValueError("expected ffmpeg configuration SHA-256 is invalid")
        if min(
            self.probe_timeout_seconds,
            self.decode_timeout_seconds,
            self.version_timeout_seconds,
        ) <= 0:
            raise ValueError("ffmpeg timeouts must be positive")


@dataclass(frozen=True, slots=True)
class ArtifactInspectionEvidence:
    probe_payload: Mapping[str, Any]
    decoded_stream_indexes: tuple[int, ...]
    decode_reached_eof: bool
    ffmpeg_version: str
    ffprobe_version: str
    ffmpeg_configuration_sha256: str
    ffprobe_configuration_sha256: str


class ArtifactSourceInspector(Protocol):
    async def inspect(self, source_path: Path) -> ArtifactInspectionEvidence: ...  # noqa: E704


class InspectionFailure(RuntimeError):
    reason_code: str

    def __init__(self, reason_code: str) -> None:
        if re.fullmatch(r"[a-z][a-z0-9_]{2,127}", reason_code) is None:
            reason_code = "artifact_source_inspection_failure_unclassified"
        super().__init__(reason_code)
        self.reason_code = reason_code


class InspectionRetryable(InspectionFailure):
    pass


class InspectionRejected(InspectionFailure):
    pass


class InspectionUnknown(InspectionFailure):
    pass


@dataclass(frozen=True, slots=True)
class ArtifactSourceValidationResult:
    outcome: ValidationOutcome
    reason_code: str
    policy_version: str = ARTIFACT_POLICY_VERSION
    capability_policy_version: str = SOURCE_CAPABILITY_VERSION
    resolution_policy_version: str | None = None
    descriptor_id: str | None = None
    source_identity_sha256: str | None = None
    source_version_sha256: str | None = None
    checksum_algorithm: str | None = None
    sha256_digest: str | None = None
    byte_count: int | None = None
    checksum_verified: bool = False
    stable_source_confirmed: bool = False
    capability: SourceCapability | None = None
    container_format: str | None = None
    primary_video_codec: str | None = None
    audio_codecs: tuple[str, ...] = ()
    duration_seconds: float | None = None
    container_duration_seconds: float | None = None
    primary_video_duration_seconds: float | None = None
    primary_video_stream_count: int | None = None
    audio_stream_count: int | None = None
    integrity_method: str | None = None
    toolchain_version: str | None = None
    toolchain_configuration_sha256: str | None = None
    probe_evidence_sha256: str | None = None
    decoded_stream_indexes: tuple[int, ...] = ()
    decode_reached_eof: bool = False

    @property
    def canonical_lifecycle_state(self) -> str:
        """The exact RP.3 consequence; the repository still owns the write."""

        return artifact_validation_lifecycle_state(self.outcome)

    @property
    def decode_eof_result(self) -> str:
        if self.decode_reached_eof:
            return "accepted"
        if self.reason_code in {
            "artifact_source_decode_rejected",
            "artifact_source_decode_incomplete",
        }:
            return "rejected"
        if self.outcome == "retryable":
            return "retryable"
        return "reconciliation_required"

    def to_source_validation_evidence_mapping(self) -> dict[str, Any]:
        """Map protected validator evidence to the lifecycle service vocabulary.

        The mapping is internal-only.  It contains hashes and technical source
        evidence that must never be copied to observability or frontend DTOs.
        """

        checks = _protected_check_results(self)
        tool_build = _tool_build_fingerprint(self)
        mapping: dict[str, Any] = {
            "source_identity_hash": self.source_identity_sha256,
            "source_version_hash": self.source_version_sha256,
            "resolution_policy_version": self.resolution_policy_version,
            "capability_profile": self.capability_policy_version,
            "resolution": checks["resolution"],
            "object_exists": checks["object_exists"],
            "readable": checks["readable"],
            "byte_count": self.byte_count,
            "source_stable": checks["source_stable"],
            "checksum_algorithm": self.checksum_algorithm or "unknown",
            "checksum_digest": self.sha256_digest or "",
            "integrity_method": self.integrity_method or "unknown",
            "checksum_status": checks["checksum_status"],
            "tool_build_fingerprint": tool_build,
            "container_status": checks["container_status"],
            "container_name": self.container_format or "unknown",
            "primary_video_stream_count": self.primary_video_stream_count,
            "primary_video_codec": self.primary_video_codec or "unknown",
            "audio_codecs": self.audio_codecs,
            "audio_stream_count": self.audio_stream_count,
            "streams_decodable": checks["streams_decodable"],
            "duration_status": checks["duration_status"],
            "container_duration_ms": _seconds_to_ms(
                self.container_duration_seconds
            ),
            "primary_video_duration_ms": _seconds_to_ms(
                self.primary_video_duration_seconds
            ),
            "capability": self.capability or "unknown",
            "decode_complete": checks["decode_complete"],
            "decode_eof_result": self.decode_eof_result,
            "descriptor_resolution_result": checks["descriptor_resolution_result"],
            "existence_result": checks["existence_result"],
            "readability_result": checks["readability_result"],
            "non_empty_result": checks["non_empty_result"],
            "stability_result": checks["stability_result"],
            "integrity_result": checks["integrity_result"],
            "container_result": checks["container_result"],
            "duration_result": checks["duration_result"],
            "usability_result": checks["usability_result"],
            "execution_status": checks["execution_status"],
            "policy_version": self.policy_version,
            "validation_outcome": self.outcome,
            "reason_code": self.reason_code,
        }
        mapping["evidence_fingerprint"] = _protected_evidence_fingerprint(mapping)
        return mapping

    def to_protected_slot_fields(self) -> dict[str, Any]:
        """Return exact protected V2_0131 validation-evidence field meanings."""

        lifecycle = self.to_source_validation_evidence_mapping()
        checks = _protected_check_results(self)
        return {
            "policy_version": self.policy_version,
            "resolution_policy_version": self.resolution_policy_version,
            "capability_profile": self.capability_policy_version,
            "toolchain_version": lifecycle["tool_build_fingerprint"],
            "source_identity_fingerprint": self.source_identity_sha256,
            "source_version_fingerprint": self.source_version_sha256,
            "descriptor_resolution_result": checks["descriptor_resolution_result"],
            "existence_result": checks["existence_result"],
            "readability_result": checks["readability_result"],
            "non_empty_result": checks["non_empty_result"],
            "stability_result": checks["stability_result"],
            "integrity_result": checks["integrity_result"],
            "integrity_method": self.integrity_method,
            "checksum_algorithm": self.checksum_algorithm,
            "sha256_digest": self.sha256_digest,
            "byte_count": self.byte_count,
            "container_result": checks["container_result"],
            "container_name": self.container_format,
            "primary_video_codec": self.primary_video_codec,
            "video_stream_count": self.primary_video_stream_count,
            "audio_stream_count": self.audio_stream_count,
            "audio_codecs": list(self.audio_codecs),
            "duration_result": checks["duration_result"],
            "container_duration_ms": lifecycle["container_duration_ms"],
            "primary_video_duration_ms": lifecycle["primary_video_duration_ms"],
            "duration_ms": _seconds_to_ms(self.duration_seconds),
            "capability_result": self.capability or "unknown",
            "decode_eof_result": self.decode_eof_result,
            "usability_result": checks["usability_result"],
            "validation_outcome": self.outcome,
            "evidence_fingerprint": lifecycle["evidence_fingerprint"],
            "reason_code": self.reason_code,
        }


@dataclass(frozen=True, slots=True)
class _ReadEvidence:
    digest: str
    byte_count: int
    device: int
    inode: int
    size: int
    mtime_ns: int


@dataclass(frozen=True, slots=True)
class _ProbeDecision:
    capability: SourceCapability
    container_format: str
    primary_video_codec: str
    audio_codecs: tuple[str, ...]
    duration_seconds: float
    container_duration_seconds: float | None
    primary_video_duration_seconds: float | None
    primary_video_stream_count: int
    audio_stream_count: int
    required_decode_indexes: tuple[int, ...]


class PinnedFfmpegArtifactSourceInspector:
    """Subordinate ffprobe/ffmpeg evidence adapter with an exact build pin."""

    _VERSION_RE = re.compile(r"^(?:ffmpeg|ffprobe) version ([^\s]+)")

    def __init__(self, build: PinnedFfmpegBuild) -> None:
        build.validate()
        self._build = build

    async def inspect(self, source_path: Path) -> ArtifactInspectionEvidence:
        ffmpeg_identity, ffprobe_identity = await asyncio.gather(
            self._tool_identity(
                self._build.ffmpeg_executable,
                "ffmpeg",
            ),
            self._tool_identity(
                self._build.ffprobe_executable,
                "ffprobe",
            ),
        )
        expected = (
            self._build.expected_version,
            self._build.expected_configuration_sha256.lower(),
        )
        if ffmpeg_identity != expected or ffprobe_identity != expected:
            raise InspectionUnknown("artifact_validation_toolchain_unpinned")

        probe_process = await self._spawn(
            self._build.ffprobe_executable,
            "-v",
            "error",
            "-show_error",
            "-show_format",
            "-show_streams",
            "-of",
            "json",
            str(source_path),
        )
        probe_stdout, _ = await self._communicate(
            probe_process,
            self._build.probe_timeout_seconds,
            "artifact_validation_probe_timeout",
        )
        if probe_process.returncode != 0:
            if _ffprobe_error(probe_stdout) != _INVALID_DATA:
                raise InspectionRetryable("artifact_validation_tool_interrupted")
            raise InspectionRejected("artifact_source_probe_rejected")
        if len(probe_stdout) > 8 * 1024 * 1024:
            raise InspectionUnknown("artifact_source_probe_result_too_large")
        try:
            probe_payload = json.loads(probe_stdout)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise InspectionUnknown("artifact_source_probe_result_unknown") from exc
        if not isinstance(probe_payload, Mapping):
            raise InspectionUnknown("artifact_source_probe_result_unknown")

        selected_indexes = _selected_decode_indexes(probe_payload)
        if not selected_indexes:
            # Structural classification produces the authoritative no-video
            # rejection.  Avoid invoking ffmpeg with an empty map.
            return ArtifactInspectionEvidence(
                probe_payload=probe_payload,
                decoded_stream_indexes=(),
                decode_reached_eof=False,
                ffmpeg_version=ffmpeg_identity[0],
                ffprobe_version=ffprobe_identity[0],
                ffmpeg_configuration_sha256=ffmpeg_identity[1],
                ffprobe_configuration_sha256=ffprobe_identity[1],
            )

        command = [
            self._build.ffmpeg_executable,
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-i",
            str(source_path),
        ]
        for index in selected_indexes:
            command.extend(("-map", f"0:{index}"))
        command.extend(("-f", "null", "-"))
        decode_process = await self._spawn(*command)
        await self._communicate(
            decode_process,
            self._build.decode_timeout_seconds,
            "artifact_validation_decode_timeout",
        )
        if decode_process.returncode != 0:
            if decode_process.returncode not in _FFMPEG_VERDICTS:
                raise InspectionRetryable("artifact_validation_tool_interrupted")
            raise InspectionRejected("artifact_source_decode_rejected")
        return ArtifactInspectionEvidence(
            probe_payload=probe_payload,
            decoded_stream_indexes=selected_indexes,
            decode_reached_eof=True,
            ffmpeg_version=ffmpeg_identity[0],
            ffprobe_version=ffprobe_identity[0],
            ffmpeg_configuration_sha256=ffmpeg_identity[1],
            ffprobe_configuration_sha256=ffprobe_identity[1],
        )

    async def _tool_identity(self, executable: str, label: str) -> tuple[str, str]:
        process = await self._spawn(executable, "-version")
        stdout, _ = await self._communicate(
            process,
            self._build.version_timeout_seconds,
            f"artifact_validation_{label}_version_timeout",
        )
        if process.returncode != 0:
            raise InspectionUnknown(f"artifact_validation_{label}_unavailable")
        try:
            lines = stdout.decode("utf-8", errors="strict").splitlines()
        except UnicodeDecodeError as exc:
            raise InspectionUnknown(
                f"artifact_validation_{label}_identity_unknown"
            ) from exc
        if not lines:
            raise InspectionUnknown(f"artifact_validation_{label}_identity_unknown")
        match = self._VERSION_RE.match(lines[0])
        configuration = next(
            (line for line in lines if line.startswith("configuration:")),
            None,
        )
        if match is None or configuration is None:
            raise InspectionUnknown(f"artifact_validation_{label}_identity_unknown")
        configuration_hash = hashlib.sha256(configuration.encode("utf-8")).hexdigest()
        return match.group(1), configuration_hash

    @staticmethod
    async def _spawn(*command: str) -> asyncio.subprocess.Process:
        try:
            return await asyncio.create_subprocess_exec(
                *command,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except FileNotFoundError as exc:
            raise InspectionUnknown("artifact_validation_toolchain_unavailable") from exc
        except OSError as exc:
            raise InspectionRetryable(
                "artifact_validation_toolchain_temporarily_unavailable"
            ) from exc

    @staticmethod
    async def _communicate(
        process: asyncio.subprocess.Process,
        timeout_seconds: float,
        timeout_reason: str,
    ) -> tuple[bytes, bytes]:
        try:
            return await asyncio.wait_for(
                process.communicate(),
                timeout=timeout_seconds,
            )
        except TimeoutError as exc:
            process.kill()
            await process.wait()
            raise InspectionRetryable(timeout_reason) from exc
        except asyncio.CancelledError:
            process.kill()
            await process.wait()
            raise


# A rejection is for ever, so only these answers from a tool may lead to one.
# FFmpeg's "invalid data found when processing input" is about the file, and so is
# giving up after too many decoding errors.  Every other code is about the
# machine: a signal, memory that was refused, a thread that could not start, or a
# working copy that is gone.  ffmpeg ends with the low byte of its error, and
# ffprobe ends with 1 and puts the error in its answer.
_INVALID_DATA = -1094995529
_FFMPEG_VERDICTS = frozenset({_INVALID_DATA & 0xFF, 69})


def _ffprobe_error(answer: bytes) -> int | None:
    try:
        error = json.loads(answer)["error"]["code"]
    except (UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError):
        return None
    return error if isinstance(error, int) else None


class RecordingArtifactSourceValidationService:

    def __init__(
        self,
        *,
        resolver: RecordingArtifactSourceResolver,
        inspector: ArtifactSourceInspector,
        read_chunk_bytes: int = 1024 * 1024,
    ) -> None:
        if read_chunk_bytes < 4096:
            raise ValueError("read chunk size is too small")
        self._resolver = resolver
        self._inspector = inspector
        self._read_chunk_bytes = read_chunk_bytes

    async def validate(
        self,
        descriptor: OpaqueRecordingOutputDescriptor,
        *,
        attempt_number: int = 1,
        maximum_attempts: int = 3,
    ) -> ArtifactSourceValidationResult:
        if attempt_number < 1 or maximum_attempts < 1 or attempt_number > maximum_attempts:
            raise ValueError("invalid bounded validation attempt")
        try:
            async with self._resolver.open(descriptor) as lease:
                result = await self._validate_lease(
                    lease,
                    attempt_number=attempt_number,
                    maximum_attempts=maximum_attempts,
                )
                return _bind_descriptor_context(result, descriptor)
        except SourceResolutionFailure as exc:
            proven = _what_the_store_proved(exc, descriptor)
            outcome = _bounded_outcome(
                proven.outcome,
                attempt_number=attempt_number,
                maximum_attempts=maximum_attempts,
            )
            reason_code = proven.reason_code
            if proven is exc and outcome != exc.outcome:
                reason_code = "artifact_source_resolution_retry_exhausted"
            return ArtifactSourceValidationResult(
                outcome=outcome,
                reason_code=reason_code,
                descriptor_id=descriptor.descriptor_id,
                resolution_policy_version=descriptor.resolution_policy_version,
            )
        except InspectionRejected as exc:
            return ArtifactSourceValidationResult(
                outcome="rejected",
                reason_code=exc.reason_code,
                descriptor_id=descriptor.descriptor_id,
                resolution_policy_version=descriptor.resolution_policy_version,
            )
        except (InspectionRetryable, InspectionUnknown) as exc:
            return ArtifactSourceValidationResult(
                outcome=_bounded_outcome(
                    "retryable",
                    attempt_number=attempt_number,
                    maximum_attempts=maximum_attempts,
                ),
                reason_code=(
                    exc.reason_code
                    if attempt_number < maximum_attempts
                    else "artifact_source_inspection_retry_exhausted"
                ),
                descriptor_id=descriptor.descriptor_id,
                resolution_policy_version=descriptor.resolution_policy_version,
            )
        except Exception:
            return ArtifactSourceValidationResult(
                outcome="reconciliation_required",
                reason_code="artifact_source_validation_result_unknown",
                descriptor_id=descriptor.descriptor_id,
                resolution_policy_version=descriptor.resolution_policy_version,
            )

    async def _reject(
        self, lease: ProtectedSourceLease, reason_code: str, judged: _ReadEvidence
    ) -> ArtifactSourceValidationResult:
        """Reject for ever, once it is certain that the recording was judged."""

        await self._resolver.confirm_unchanged(lease)
        await self._require_whole_copy(lease.material)
        return _rejected_with_source(
            lease,
            reason_code,
            digest=judged.digest,
            byte_count=judged.byte_count,
        )

    async def _read(self, material: ProtectedSourceMaterial) -> _ReadEvidence:
        try:
            return await asyncio.to_thread(
                _complete_sha256_read, material.local_path, self._read_chunk_bytes
            )
        except SourceResolutionFailure as exc:
            if material.is_private_copy:
                raise _damaged_copy() from exc
            raise

    async def _require_whole_copy(self, material: ProtectedSourceMaterial) -> None:
        """Raise when our own copy is not, byte for byte, what the store sent."""

        if not material.is_private_copy:
            return
        copy = await self._read(material)
        if (copy.byte_count, copy.digest) != (
            material.authoritative_size_bytes,
            material.independently_trusted_sha256,
        ):
            raise _damaged_copy()

    async def _validate_lease(
        self,
        lease: ProtectedSourceLease,
        *,
        attempt_number: int,
        maximum_attempts: int,
    ) -> ArtifactSourceValidationResult:
        material = lease.material
        first = await self._read(material)
        second = await self._read(material)
        if _file_identity(first) != _file_identity(second):
            return _changed_while_held(
                lease,
                "artifact_source_changed_during_full_read",
            )
        if first.digest != second.digest or first.byte_count != second.byte_count:
            return _changed_while_held(
                lease,
                "artifact_source_changed_during_checksum",
            )
        if first.byte_count == 0 or material.authoritative_size_bytes == 0:
            return await self._reject(lease, "artifact_source_empty", first)
        if first.byte_count != material.authoritative_size_bytes:
            return await self._reject(lease, "artifact_source_size_mismatch", first)
        if (
            material.independently_trusted_sha256 is not None
            and first.digest != material.independently_trusted_sha256.lower()
        ):
            return await self._reject(lease, "artifact_source_checksum_mismatch", first)

        try:
            inspection = await self._inspector.inspect(material.local_path)
        except InspectionRejected as exc:
            return await self._reject(lease, exc.reason_code, first)
        except (InspectionRetryable, InspectionUnknown) as exc:
            await self._resolver.confirm_unchanged(lease)
            return ArtifactSourceValidationResult(
                outcome=_bounded_outcome(
                    "retryable",
                    attempt_number=attempt_number,
                    maximum_attempts=maximum_attempts,
                ),
                reason_code=(
                    exc.reason_code
                    if attempt_number < maximum_attempts
                    else "artifact_source_inspection_retry_exhausted"
                ),
                **_protected_source_evidence(
                    lease,
                    digest=first.digest,
                    byte_count=first.byte_count,
                ),
            )
        try:
            probe = _classify_probe(inspection)
        except InspectionRejected as exc:
            return await self._reject(lease, exc.reason_code, first)
        except InspectionUnknown as exc:
            await self._resolver.confirm_unchanged(lease)
            return ArtifactSourceValidationResult(
                outcome=_bounded_outcome(
                    "retryable",
                    attempt_number=attempt_number,
                    maximum_attempts=maximum_attempts,
                ),
                reason_code=(
                    exc.reason_code
                    if attempt_number < maximum_attempts
                    else "artifact_source_probe_retry_exhausted"
                ),
                capability="unknown",
                **_protected_source_evidence(
                    lease,
                    digest=first.digest,
                    byte_count=first.byte_count,
                ),
            )

        # The inspector reopens the protected path. Bind its probe/decode
        # evidence back to the exact bytes that were checksummed, even if a
        # hostile or faulty source substrate attempts a same-path replacement.
        post_inspection = await self._read(material)
        if (
            _file_identity(post_inspection) != _file_identity(first)
            or post_inspection.digest != first.digest
            or post_inspection.byte_count != first.byte_count
        ):
            return _changed_while_held(
                lease,
                "artifact_source_changed_during_inspection",
            )

        try:
            await self._resolver.confirm_unchanged(lease)
        except SourceResolutionFailure as exc:
            if _what_the_store_proved(exc, lease.descriptor) is not exc:
                raise
            outcome = _bounded_outcome(
                exc.outcome,
                attempt_number=attempt_number,
                maximum_attempts=maximum_attempts,
            )
            return ArtifactSourceValidationResult(
                outcome=outcome,
                reason_code=(
                    exc.reason_code
                    if outcome != "reconciliation_required" or exc.outcome != "retryable"
                    else "artifact_source_stability_retry_exhausted"
                ),
                capability=probe.capability,
                **_protected_source_evidence(
                    lease,
                    digest=first.digest,
                    byte_count=first.byte_count,
                ),
            )

        return ArtifactSourceValidationResult(
            outcome="accepted",
            reason_code="artifact_source_validation_accepted",
            capability=probe.capability,
            container_format=probe.container_format,
            primary_video_codec=probe.primary_video_codec,
            audio_codecs=probe.audio_codecs,
            duration_seconds=probe.duration_seconds,
            container_duration_seconds=probe.container_duration_seconds,
            primary_video_duration_seconds=probe.primary_video_duration_seconds,
            primary_video_stream_count=probe.primary_video_stream_count,
            audio_stream_count=probe.audio_stream_count,
            integrity_method=(
                "trusted_sha256_match"
                if material.independently_trusted_sha256 is not None
                else "second_complete_read_match"
            ),
            toolchain_version=inspection.ffmpeg_version,
            toolchain_configuration_sha256=(
                inspection.ffmpeg_configuration_sha256
            ),
            probe_evidence_sha256=_canonical_probe_hash(inspection.probe_payload),
            decoded_stream_indexes=inspection.decoded_stream_indexes,
            decode_reached_eof=inspection.decode_reached_eof,
            checksum_verified=True,
            stable_source_confirmed=True,
            **_protected_source_evidence(
                lease,
                digest=first.digest,
                byte_count=first.byte_count,
            ),
        )


# ffprobe reports `format_name` as a comma-separated list of every demuxer that
# claims the file, never as a single name: an mp4 always probes as
# "mov,mp4,m4a,3gp,3g2,mj2", and mkv and webm alike as "matroska,webm". The
# evidence column this value reaches cannot hold that list. `container_name` is
# one column of the composite
# `gathering_recording_media_source_regs_validation_fkey`, and its counterpart
# `source_container_name` carries a single-token CHECK, so the two must be both
# byte-identical and one token. That is why the candidate list is reduced here,
# at the write site, and not on the Media side, where any rewrite would only
# trade a rejected value for a foreign-key violation.
_CONTAINER_NAME_SHAPE = re.compile(r"[a-z0-9][a-z0-9_.+-]{0,31}")

# Most specific first, so a candidate list resolves to the name that actually
# describes the file: "mov,mp4,m4a,3gp,3g2,mj2" is an mp4 and not a mov, and
# "matroska,webm" cannot be told apart, so it is a matroska. A list naming no
# container we enumerate falls back to its first well-formed token rather than
# rejecting: an unfamiliar container is still evidence, and refusing it here
# would recreate the dead end this replaces.
_CANONICAL_CONTAINER_NAMES: tuple[str, ...] = (
    "mp4",
    "matroska",
    "webm",
    "mov",
    "mpegts",
    "ogg",
    "flv",
    "avi",
    "wav",
)


def _canonical_container_name(tokens: Sequence[str]) -> str:
    candidates = tuple(
        token for token in tokens if _CONTAINER_NAME_SHAPE.fullmatch(token)
    )
    if not candidates:
        raise InspectionRejected("artifact_source_container_unknown")
    for canonical in _CANONICAL_CONTAINER_NAMES:
        if canonical in candidates:
            return canonical
    return candidates[0]


def _classify_probe(inspection: ArtifactInspectionEvidence) -> _ProbeDecision:
    if (
        inspection.ffmpeg_version != inspection.ffprobe_version
        or not inspection.ffmpeg_version.strip()
        or inspection.ffmpeg_configuration_sha256
        != inspection.ffprobe_configuration_sha256
        or len(inspection.ffmpeg_configuration_sha256) != 64
        or any(
            character not in "0123456789abcdef"
            for character in inspection.ffmpeg_configuration_sha256.lower()
        )
    ):
        raise InspectionUnknown("artifact_validation_toolchain_unpinned")

    payload = inspection.probe_payload
    raw_streams = payload.get("streams")
    raw_format = payload.get("format")
    if not isinstance(raw_streams, Sequence) or isinstance(raw_streams, (str, bytes)):
        raise InspectionUnknown("artifact_source_probe_streams_unknown")
    if not isinstance(raw_format, Mapping):
        raise InspectionUnknown("artifact_source_probe_container_unknown")
    streams: list[Mapping[str, Any]] = []
    indexes: set[int] = set()
    for raw_stream in raw_streams:
        if not isinstance(raw_stream, Mapping):
            raise InspectionRejected("artifact_source_stream_malformed")
        index = raw_stream.get("index")
        codec_type = _normalized_text(raw_stream.get("codec_type"))
        codec_name = _normalized_text(raw_stream.get("codec_name"))
        if not isinstance(index, int) or index < 0 or index in indexes:
            raise InspectionRejected("artifact_source_stream_malformed")
        if codec_type not in {
            "video",
            "audio",
            "subtitle",
            "data",
            "attachment",
        }:
            raise InspectionRejected("artifact_source_stream_type_unknown")
        if not codec_name or codec_name in {"unknown", "none"}:
            raise InspectionRejected("artifact_source_stream_codec_unknown")
        if _stream_is_encrypted(raw_stream):
            raise InspectionRejected("artifact_source_encrypted")
        indexes.add(index)
        streams.append(raw_stream)

    declared_streams = raw_format.get("nb_streams")
    if declared_streams not in {None, ""}:
        try:
            if int(declared_streams) != len(streams):
                raise InspectionRejected("artifact_source_stream_count_conflict")
        except (TypeError, ValueError) as exc:
            raise InspectionRejected("artifact_source_stream_count_malformed") from exc

    primary_video = [
        stream
        for stream in streams
        if _normalized_text(stream.get("codec_type")) == "video"
        and not _attached_picture(stream)
    ]
    if len(primary_video) != 1:
        raise InspectionRejected("artifact_source_primary_video_count_invalid")
    audio_streams = [
        stream
        for stream in streams
        if _normalized_text(stream.get("codec_type")) == "audio"
    ]

    container_format = _normalized_text(raw_format.get("format_name"))
    if not container_format:
        raise InspectionRejected("artifact_source_container_unknown")
    if _mapping_is_encrypted(raw_format):
        raise InspectionRejected("artifact_source_encrypted")

    format_duration = _optional_positive_duration(raw_format, "duration")
    video_duration = _optional_positive_duration(primary_video[0], "duration")
    if format_duration is None and video_duration is None:
        raise InspectionRejected("artifact_source_duration_missing")
    if format_duration is not None and video_duration is not None:
        longer = max(format_duration, video_duration)
        if abs(format_duration - video_duration) > max(2.0, 0.02 * longer):
            raise InspectionRejected("artifact_source_duration_conflict")
    duration = format_duration if format_duration is not None else video_duration
    assert duration is not None

    required_decode_indexes = tuple(
        int(stream["index"])
        for stream in streams
        if _normalized_text(stream.get("codec_type")) in {"video", "audio"}
    )
    if (
        not inspection.decode_reached_eof
        or tuple(inspection.decoded_stream_indexes) != required_decode_indexes
    ):
        raise InspectionRejected("artifact_source_decode_incomplete")

    video_codec = _normalized_text(primary_video[0].get("codec_name"))
    audio_codecs = tuple(
        _normalized_text(stream.get("codec_name")) for stream in audio_streams
    )
    format_tokens = tuple(
        part.strip() for part in container_format.split(",") if part.strip()
    )
    major_brand = _normalized_text(
        (raw_format.get("tags") or {}).get("major_brand")
        if isinstance(raw_format.get("tags"), Mapping)
        else None
    )
    direct_stream_types = {
        _normalized_text(stream.get("codec_type")) for stream in streams
    } <= {"video", "audio"}
    is_direct_mp4 = (
        "mp4" in format_tokens
        and not major_brand.startswith("qt")
        and video_codec in {"h264", "avc"}
        and all(codec == "aac" for codec in audio_codecs)
        and direct_stream_types
    )
    capability: SourceCapability = (
        "supported_direct" if is_direct_mp4 else "supported_transcode"
    )
    return _ProbeDecision(
        capability=capability,
        container_format=_canonical_container_name(format_tokens),
        primary_video_codec=video_codec,
        audio_codecs=audio_codecs,
        duration_seconds=duration,
        container_duration_seconds=format_duration,
        primary_video_duration_seconds=video_duration,
        primary_video_stream_count=len(primary_video),
        audio_stream_count=len(audio_streams),
        required_decode_indexes=required_decode_indexes,
    )


def _selected_decode_indexes(payload: Mapping[str, Any]) -> tuple[int, ...]:
    streams = payload.get("streams")
    if not isinstance(streams, Sequence) or isinstance(streams, (str, bytes)):
        return ()
    selected: list[int] = []
    for stream in streams:
        if not isinstance(stream, Mapping):
            continue
        if _normalized_text(stream.get("codec_type")) not in {"video", "audio"}:
            continue
        index = stream.get("index")
        if isinstance(index, int) and index >= 0:
            selected.append(index)
    return tuple(selected)


def _complete_sha256_read(path: Path, chunk_bytes: int) -> _ReadEvidence:
    descriptor = open_protected_regular_file(path)
    try:
        before = os.fstat(descriptor)
        digest = hashlib.sha256()
        byte_count = 0
        while True:
            chunk = os.read(descriptor, chunk_bytes)
            if not chunk:
                break
            digest.update(chunk)
            byte_count += len(chunk)
        after = os.fstat(descriptor)
    except OSError as exc:
        outcome, reason_code = classify_protected_read_error(exc)
        raise SourceResolutionFailure(outcome, reason_code) from exc
    finally:
        os.close(descriptor)
    before_identity = (
        before.st_dev,
        before.st_ino,
        before.st_size,
        before.st_mtime_ns,
    )
    after_identity = (
        after.st_dev,
        after.st_ino,
        after.st_size,
        after.st_mtime_ns,
    )
    if before_identity != after_identity:
        raise SourceResolutionFailure(
            "reconciliation_required",
            "artifact_source_changed_during_full_read",
        )
    return _ReadEvidence(
        digest=digest.hexdigest(),
        byte_count=byte_count,
        device=after.st_dev,
        inode=after.st_ino,
        size=after.st_size,
        mtime_ns=after.st_mtime_ns,
    )


def _optional_positive_duration(
    value: Mapping[str, Any],
    key: str,
) -> float | None:
    raw = value.get(key)
    if raw in {None, "", "N/A"}:
        return None
    try:
        duration = float(raw)
    except (TypeError, ValueError) as exc:
        raise InspectionRejected("artifact_source_duration_malformed") from exc
    if not math.isfinite(duration) or duration <= 0:
        raise InspectionRejected("artifact_source_duration_invalid")
    return duration


def _stream_is_encrypted(stream: Mapping[str, Any]) -> bool:
    codec_tag = _normalized_text(stream.get("codec_tag_string"))
    return codec_tag in {"encv", "enca"} or _mapping_is_encrypted(stream)


def _mapping_is_encrypted(value: Mapping[str, Any]) -> bool:
    raw = value.get("is_encrypted")
    if raw in {True, 1, "1", "true", "yes"}:
        return True
    tags = value.get("tags")
    if not isinstance(tags, Mapping):
        return False
    return any(
        "encrypt" in str(key).lower() or "drm" in str(key).lower()
        for key in tags
    )


def _attached_picture(stream: Mapping[str, Any]) -> bool:
    disposition = stream.get("disposition")
    if not isinstance(disposition, Mapping):
        return False
    return disposition.get("attached_pic") in {True, 1, "1"}


def _normalized_text(value: Any) -> str:
    return str(value or "").strip().lower()


def _file_identity(value: _ReadEvidence) -> tuple[int, int, int, int]:
    return value.device, value.inode, value.size, value.mtime_ns


# What one answer from the store says about the recording, when it says nothing
# that can be held against it.  A refusal is about our access.  An absence
# contradicts the provider's own evidence that the file was delivered, and a
# store in trouble can give that answer about a file it still holds.  Rejecting
# is for ever, so neither may lead there.
_UNPROVEN_BY_THE_STORE = {
    "artifact_source_object_storage_not_authorized": "artifact_source_access_refused",
    "artifact_source_conclusively_absent": "artifact_source_absent_though_delivered",
}


def _what_the_store_proved(
    failure: SourceResolutionFailure, descriptor: OpaqueRecordingOutputDescriptor
) -> SourceResolutionFailure:
    """The failure itself, or the same one as something another try may settle."""

    reason = _UNPROVEN_BY_THE_STORE.get(failure.reason_code)
    if reason is None or descriptor.source_evidence_status in {"missing", "deleted"}:
        return failure
    return SourceResolutionFailure("retryable", reason)


def _bounded_outcome(
    outcome: Literal["retryable", "rejected", "reconciliation_required"],
    *,
    attempt_number: int,
    maximum_attempts: int,
) -> ValidationOutcome:
    if outcome == "retryable" and attempt_number >= maximum_attempts:
        return "reconciliation_required"
    return outcome


def artifact_validation_lifecycle_state(outcome: ValidationOutcome) -> str:
    """Map a bounded validation result to its only canonical RP.3 state."""

    return {
        "accepted": "review_pending",
        "retryable": "validation_pending",
        "rejected": "validation_rejected",
        "reconciliation_required": "reconciliation_required",
    }[outcome]


def _bind_descriptor_context(
    result: ArtifactSourceValidationResult,
    descriptor: OpaqueRecordingOutputDescriptor,
) -> ArtifactSourceValidationResult:
    """Enforce non-optional descriptor policy evidence at the public boundary."""

    return replace(
        result,
        descriptor_id=descriptor.descriptor_id,
        resolution_policy_version=descriptor.resolution_policy_version,
    )


def _rejected_with_source(
    lease: ProtectedSourceLease,
    reason_code: str,
    *,
    digest: str | None = None,
    byte_count: int | None = None,
) -> ArtifactSourceValidationResult:
    return ArtifactSourceValidationResult(
        outcome="rejected",
        reason_code=reason_code,
        capability=_rejected_capability(reason_code),
        **_protected_source_evidence(
            lease,
            digest=digest,
            byte_count=byte_count,
        ),
    )


def _damaged_copy() -> SourceResolutionFailure:
    """The worker's disk is at fault, and another try gets another copy."""

    return SourceResolutionFailure("retryable", "artifact_source_private_copy_damaged")


def _changed_while_held(
    lease: ProtectedSourceLease, reason_code: str
) -> ArtifactSourceValidationResult:
    if lease.material.is_private_copy:
        raise _damaged_copy()
    return _reconciliation_with_source(lease, reason_code)


def _reconciliation_with_source(
    lease: ProtectedSourceLease,
    reason_code: str,
) -> ArtifactSourceValidationResult:
    return ArtifactSourceValidationResult(
        outcome="reconciliation_required",
        reason_code=reason_code,
        capability="unknown",
        **_protected_source_evidence(lease),
    )


def _protected_source_evidence(
    lease: ProtectedSourceLease,
    *,
    digest: str | None = None,
    byte_count: int | None = None,
) -> dict[str, Any]:
    material = lease.material
    return {
        "descriptor_id": lease.descriptor.descriptor_id,
        "resolution_policy_version": lease.descriptor.resolution_policy_version,
        "source_identity_sha256": hashlib.sha256(
            material.source_identity.encode("utf-8")
        ).hexdigest(),
        "source_version_sha256": hashlib.sha256(
            material.source_version.encode("utf-8")
        ).hexdigest(),
        "checksum_algorithm": "sha256" if digest is not None else None,
        "sha256_digest": digest,
        "byte_count": byte_count,
    }


def _canonical_probe_hash(payload: Mapping[str, Any]) -> str:
    try:
        encoded = json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise InspectionUnknown("artifact_source_probe_result_unknown") from exc
    return hashlib.sha256(encoded).hexdigest()


def _protected_check_results(result: ArtifactSourceValidationResult) -> dict[str, Any]:
    """Derive only evidence meanings already proven by this validation run."""

    if result.outcome == "accepted":
        return {
            "resolution": "resolved",
            "object_exists": True,
            "readable": True,
            "source_stable": True,
            "checksum_status": "verified",
            "container_status": "detected",
            "streams_decodable": True,
            "decode_complete": True,
            "duration_status": "valid",
            "execution_status": "complete",
            "descriptor_resolution_result": "accepted",
            "existence_result": "accepted",
            "readability_result": "accepted",
            "non_empty_result": "accepted",
            "stability_result": "accepted",
            "integrity_result": "accepted",
            "container_result": "accepted",
            "duration_result": "accepted",
            "usability_result": "accepted",
        }

    unresolved = (
        "retryable" if result.outcome == "retryable" else "reconciliation_required"
    )
    checks: dict[str, Any] = {
        "resolution": "unknown",
        "object_exists": None,
        "readable": None,
        "source_stable": None,
        "checksum_status": "unknown",
        "container_status": "unknown",
        "streams_decodable": None,
        "decode_complete": None,
        "duration_status": "unknown",
        "execution_status": (
            "retryable" if result.outcome == "retryable" else "unknown"
        ),
        "descriptor_resolution_result": unresolved,
        "existence_result": unresolved,
        "readability_result": unresolved,
        "non_empty_result": unresolved,
        "stability_result": unresolved,
        "integrity_result": unresolved,
        "container_result": unresolved,
        "duration_result": unresolved,
        "usability_result": unresolved,
    }
    reason = result.reason_code
    has_resolution = result.source_identity_sha256 is not None
    if has_resolution:
        checks.update(
            {
                "resolution": "resolved",
                "object_exists": True,
                "descriptor_resolution_result": "accepted",
                "existence_result": "accepted",
            }
        )
    if result.sha256_digest is not None:
        checks.update(
            {
                "readable": True,
                "readability_result": "accepted",
                "non_empty_result": (
                    "accepted"
                    if result.byte_count is not None and result.byte_count > 0
                    else "rejected"
                ),
            }
        )

    if reason == "artifact_source_conclusively_absent":
        checks.update(
            {
                "resolution": "deleted",
                "object_exists": False,
                "descriptor_resolution_result": "rejected",
                "existence_result": "rejected",
            }
        )
    elif reason in {
        "artifact_source_unreadable",
        "artifact_source_not_regular_file",
    }:
        checks.update(
            {
                "resolution": "resolved",
                "object_exists": True,
                "descriptor_resolution_result": "accepted",
                "existence_result": "accepted",
                "readable": False,
                "readability_result": "rejected",
            }
        )
    elif reason == "artifact_source_empty":
        checks["non_empty_result"] = "rejected"
    elif reason in {
        "artifact_source_size_mismatch",
        "artifact_source_checksum_mismatch",
    }:
        checks["integrity_result"] = "rejected"
        if reason == "artifact_source_checksum_mismatch":
            checks["checksum_status"] = "mismatch"
    elif "changed" in reason or "binding_conflict" in reason:
        checks.update(
            {
                "source_stable": False,
                "stability_result": "reconciliation_required",
            }
        )
    elif reason.startswith("artifact_source_duration_"):
        checks.update(
            {
                "duration_status": "invalid",
                "duration_result": "rejected",
            }
        )
    elif reason in {
        "artifact_source_decode_rejected",
        "artifact_source_decode_incomplete",
    }:
        checks.update(
            {
                "streams_decodable": False,
                "decode_complete": False,
                "container_status": "detected",
                "container_result": "accepted",
                "usability_result": "rejected",
            }
        )
    elif reason in {
        "artifact_source_probe_rejected",
        "artifact_source_probe_streams_unknown",
        "artifact_source_probe_container_unknown",
        "artifact_source_stream_malformed",
        "artifact_source_stream_type_unknown",
        "artifact_source_stream_codec_unknown",
        "artifact_source_stream_count_conflict",
        "artifact_source_stream_count_malformed",
        "artifact_source_primary_video_count_invalid",
        "artifact_source_container_unknown",
        "artifact_source_encrypted",
    }:
        checks.update(
            {
                "container_status": (
                    "encrypted" if reason == "artifact_source_encrypted" else "malformed"
                ),
                "container_result": "rejected",
                "usability_result": "rejected",
            }
        )

    if result.outcome == "rejected":
        checks["execution_status"] = "complete"
    return checks


def _rejected_capability(reason_code: str) -> SourceCapability | None:
    if reason_code in {
        "artifact_source_encrypted",
        "artifact_source_primary_video_count_invalid",
        "artifact_source_stream_type_unknown",
        "artifact_source_stream_codec_unknown",
        "artifact_source_decode_rejected",
        "artifact_source_decode_incomplete",
    }:
        return "unsupported"
    return None


def _tool_build_fingerprint(result: ArtifactSourceValidationResult) -> str:
    if result.toolchain_version and result.toolchain_configuration_sha256:
        return (
            f"ffmpeg:{result.toolchain_version}:"
            f"{result.toolchain_configuration_sha256}"
        )
    return "unresolved"


def _seconds_to_ms(value: float | None) -> int | None:
    if value is None:
        return None
    return int(round(value * 1000.0))


def _protected_evidence_fingerprint(value: Mapping[str, Any]) -> str:
    encoded = json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()
