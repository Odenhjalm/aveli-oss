from __future__ import annotations

import hashlib
import errno
import os
import re
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from app.services import gathering_recording_artifact_validation_service as validation
from app.services.gathering_recording_artifact_service import SourceValidationEvidence
from app.services.gathering_recording_artifact_source_resolver import (
    OpaqueRecordingOutputDescriptor,
    ProtectedSourceFetchFailure,
    ProtectedSourceMaterial,
    ProtectedSourceObservation,
    RecordingArtifactSourceResolver,
    classify_protected_read_error,
    open_protected_regular_file,
    SourceResolutionFailure,
)
from tests._symlinks import requires_symlinks


pytestmark = pytest.mark.anyio("asyncio")


def _descriptor(**changes: Any) -> OpaqueRecordingOutputDescriptor:
    value = OpaqueRecordingOutputDescriptor(
        descriptor_id="descriptor-1",
        gathering_id="gathering-1",
        recording_id="recording-1",
        completed_recording_version=7,
        attempt_id="attempt-1",
        segment_id="segment-1",
        start_evidence_decision_id="start-decision-1",
        terminal_evidence_decision_id="terminal-decision-1",
        resolution_version=1,
        source_evidence_status="present",
    )
    return replace(value, **changes)


def _probe(
    *,
    container: str = "mov,mp4,m4a,3gp,3g2,mj2",
    video_codec: str = "h264",
    audio_codecs: tuple[str, ...] = ("aac",),
    format_duration: str | None = "10.0",
    video_duration: str | None = "10.0",
    extra_streams: tuple[dict[str, Any], ...] = (),
    major_brand: str = "isom",
) -> dict[str, Any]:
    video: dict[str, Any] = {
        "index": 0,
        "codec_type": "video",
        "codec_name": video_codec,
        "disposition": {"attached_pic": 0},
    }
    if video_duration is not None:
        video["duration"] = video_duration
    streams: list[dict[str, Any]] = [video]
    for offset, codec in enumerate(audio_codecs, start=1):
        streams.append(
            {
                "index": offset,
                "codec_type": "audio",
                "codec_name": codec,
            }
        )
    streams.extend(extra_streams)
    format_value: dict[str, Any] = {
        "format_name": container,
        "nb_streams": str(len(streams)),
        "tags": {"major_brand": major_brand},
    }
    if format_duration is not None:
        format_value["duration"] = format_duration
    return {"streams": streams, "format": format_value}


def _inspection(
    probe: dict[str, Any] | None = None,
    *,
    decoded_indexes: tuple[int, ...] | None = None,
    reached_eof: bool = True,
) -> validation.ArtifactInspectionEvidence:
    payload = probe or _probe()
    selected = validation._selected_decode_indexes(payload)
    return validation.ArtifactInspectionEvidence(
        probe_payload=payload,
        decoded_stream_indexes=(
            selected if decoded_indexes is None else decoded_indexes
        ),
        decode_reached_eof=reached_eof,
        ffmpeg_version="8.1.1",
        ffprobe_version="8.1.1",
        ffmpeg_configuration_sha256="a" * 64,
        ffprobe_configuration_sha256="a" * 64,
    )


class _Fetcher:
    def __init__(
        self,
        path: Path,
        *,
        authoritative_size: int | None = None,
        trusted_sha256: str | None = None,
        observations: list[ProtectedSourceObservation] | None = None,
        failure: Exception | None = None,
        release_failure: Exception | None = None,
    ) -> None:
        self.path = path
        self.authoritative_size = (
            path.stat().st_size if authoritative_size is None else authoritative_size
        )
        self.trusted_sha256 = trusted_sha256
        self.failure = failure
        self.release_failure = release_failure
        self.released = 0
        self.materialized = 0
        self._observations = observations or []

    async def materialize(
        self, descriptor: OpaqueRecordingOutputDescriptor
    ) -> ProtectedSourceMaterial:
        self.materialized += 1
        if self.failure is not None:
            raise self.failure
        return ProtectedSourceMaterial(
            descriptor_id=descriptor.descriptor_id,
            source_identity="protected-source-1",
            source_version="immutable-version-1",
            local_path=self.path,
            authoritative_size_bytes=self.authoritative_size,
            independently_trusted_sha256=self.trusted_sha256,
        )

    async def observe(
        self,
        descriptor: OpaqueRecordingOutputDescriptor,
        material: ProtectedSourceMaterial,
    ) -> ProtectedSourceObservation:
        del descriptor
        if self._observations:
            return self._observations.pop(0)
        return ProtectedSourceObservation(
            descriptor_id=material.descriptor_id,
            source_identity=material.source_identity,
            source_version=material.source_version,
            authoritative_size_bytes=material.authoritative_size_bytes,
        )

    async def release(self, material: ProtectedSourceMaterial) -> None:
        del material
        self.released += 1
        if self.release_failure is not None:
            raise self.release_failure


class _Inspector:
    def __init__(
        self,
        evidence: validation.ArtifactInspectionEvidence | None = None,
        failure: Exception | None = None,
    ) -> None:
        self.evidence = evidence or _inspection()
        self.failure = failure
        self.calls: list[Path] = []

    async def inspect(self, source_path: Path) -> validation.ArtifactInspectionEvidence:
        self.calls.append(source_path)
        if self.failure is not None:
            raise self.failure
        return self.evidence


def _service(fetcher: _Fetcher, inspector: _Inspector) -> validation.RecordingArtifactSourceValidationService:
    return validation.RecordingArtifactSourceValidationService(
        resolver=RecordingArtifactSourceResolver(fetcher),
        inspector=inspector,
        read_chunk_bytes=4096,
    )


async def test_accepts_stable_direct_mp4_after_two_full_sha256_reads(
    tmp_path: Path,
) -> None:
    content = b"canonical-recording-source" * 500
    source = tmp_path / "protected-source.bin"
    source.write_bytes(content)
    digest = hashlib.sha256(content).hexdigest()
    fetcher = _Fetcher(source, trusted_sha256=digest)

    result = await _service(fetcher, _Inspector()).validate(_descriptor())

    assert result.outcome == "accepted"
    assert result.reason_code == "artifact_source_validation_accepted"
    assert result.capability == "supported_direct"
    assert result.sha256_digest == digest
    assert result.byte_count == len(content)
    assert result.source_identity_sha256 == hashlib.sha256(
        b"protected-source-1"
    ).hexdigest()
    assert result.source_version_sha256 == hashlib.sha256(
        b"immutable-version-1"
    ).hexdigest()
    assert result.checksum_algorithm == "sha256"
    assert result.checksum_verified is True
    assert result.stable_source_confirmed is True
    assert result.probe_evidence_sha256 is not None
    assert result.decoded_stream_indexes == (0, 1)
    assert result.decode_reached_eof is True
    assert result.decode_eof_result == "accepted"
    assert result.container_duration_seconds == 10.0
    assert result.primary_video_duration_seconds == 10.0
    assert result.primary_video_stream_count == 1
    assert result.audio_stream_count == 1
    assert result.canonical_lifecycle_state == "review_pending"
    assert result.toolchain_version == "8.1.1"
    lifecycle = result.to_source_validation_evidence_mapping()
    protected = result.to_protected_slot_fields()
    assert lifecycle["resolution_policy_version"] == (
        "recording_output_descriptor_resolution_v1"
    )
    assert lifecycle["container_duration_ms"] == 10_000
    assert lifecycle["primary_video_duration_ms"] == 10_000
    assert lifecycle["decode_eof_result"] == "accepted"
    assert len(lifecycle["evidence_fingerprint"]) == 64
    assert protected["descriptor_resolution_result"] == "accepted"
    assert protected["integrity_method"] == "trusted_sha256_match"
    assert protected["video_stream_count"] == 1
    assert protected["audio_stream_count"] == 1
    assert protected["decode_eof_result"] == "accepted"
    assert protected["validation_outcome"] == "accepted"
    for key in (
        "descriptor_resolution_result",
        "existence_result",
        "readability_result",
        "non_empty_result",
        "stability_result",
        "integrity_result",
        "container_result",
        "duration_result",
        "usability_result",
        "decode_eof_result",
        "audio_stream_count",
        "validation_outcome",
    ):
        assert lifecycle[key] == protected[key]
    lifecycle_evidence = SourceValidationEvidence.from_mapping(lifecycle)
    assert lifecycle_evidence.classify() == "accepted"
    assert fetcher.released == 1


async def test_zero_audio_is_valid_direct_source(tmp_path: Path) -> None:
    source = tmp_path / "silent.bin"
    source.write_bytes(b"video" * 1000)
    inspector = _Inspector(_inspection(_probe(audio_codecs=())))

    result = await _service(_Fetcher(source), inspector).validate(_descriptor())

    assert result.outcome == "accepted"
    assert result.capability == "supported_direct"
    assert result.audio_codecs == ()


async def test_decodable_non_mp4_input_is_valid_transcodable_source(
    tmp_path: Path,
) -> None:
    source = tmp_path / "transcodable.bin"
    source.write_bytes(b"matroska-video" * 1000)
    evidence = _inspection(
        _probe(
            container="matroska,webm",
            video_codec="vp9",
            audio_codecs=("opus",),
            major_brand="",
        )
    )

    result = await _service(_Fetcher(source), _Inspector(evidence)).validate(
        _descriptor()
    )

    assert result.outcome == "accepted"
    assert result.capability == "supported_transcode"
    assert result.primary_video_codec == "vp9"
    assert result.audio_codecs == ("opus",)


async def test_attached_picture_is_not_a_second_primary_video(tmp_path: Path) -> None:
    source = tmp_path / "cover.bin"
    source.write_bytes(b"video-with-cover" * 1000)
    cover = {
        "index": 1,
        "codec_type": "video",
        "codec_name": "mjpeg",
        "disposition": {"attached_pic": 1},
    }
    evidence = _inspection(_probe(audio_codecs=(), extra_streams=(cover,)))

    result = await _service(_Fetcher(source), _Inspector(evidence)).validate(
        _descriptor()
    )

    assert result.outcome == "accepted"
    assert result.capability == "supported_direct"


async def test_two_non_attached_video_streams_are_rejected(tmp_path: Path) -> None:
    source = tmp_path / "two-video.bin"
    source.write_bytes(b"two-video" * 1000)
    second_video = {
        "index": 1,
        "codec_type": "video",
        "codec_name": "h264",
        "disposition": {"attached_pic": 0},
    }
    evidence = _inspection(_probe(audio_codecs=(), extra_streams=(second_video,)))

    result = await _service(_Fetcher(source), _Inspector(evidence)).validate(
        _descriptor()
    )

    assert result.outcome == "rejected"
    assert result.reason_code == "artifact_source_primary_video_count_invalid"


async def test_empty_and_authoritative_size_mismatch_are_rejected(
    tmp_path: Path,
) -> None:
    empty = tmp_path / "empty.bin"
    empty.write_bytes(b"")
    empty_inspector = _Inspector()
    empty_result = await _service(_Fetcher(empty), empty_inspector).validate(
        _descriptor()
    )
    assert empty_result.outcome == "rejected"
    assert empty_result.reason_code == "artifact_source_empty"
    assert empty_inspector.calls == []

    source = tmp_path / "size.bin"
    source.write_bytes(b"12345")
    size_result = await _service(
        _Fetcher(source, authoritative_size=6),
        _Inspector(),
    ).validate(_descriptor())
    assert size_result.outcome == "rejected"
    assert size_result.reason_code == "artifact_source_size_mismatch"


async def test_independently_trusted_checksum_mismatch_is_rejected(
    tmp_path: Path,
) -> None:
    source = tmp_path / "checksum.bin"
    source.write_bytes(b"source-content")

    result = await _service(
        _Fetcher(source, trusted_sha256="f" * 64),
        _Inspector(),
    ).validate(_descriptor())

    assert result.outcome == "rejected"
    assert result.reason_code == "artifact_source_checksum_mismatch"


async def test_changed_source_between_complete_reads_requires_reconciliation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "mutable.bin"
    source.write_bytes(b"first-stable-value")
    fetcher = _Fetcher(source)
    original_read = validation._complete_sha256_read
    reads = 0

    def mutate_after_first(path: Path, chunk_bytes: int) -> Any:
        nonlocal reads
        evidence = original_read(path, chunk_bytes)
        reads += 1
        if reads == 1:
            path.write_bytes(b"changed-value-same?")
        return evidence

    monkeypatch.setattr(validation, "_complete_sha256_read", mutate_after_first)

    result = await _service(fetcher, _Inspector()).validate(_descriptor())

    assert result.outcome == "reconciliation_required"
    assert result.reason_code == "artifact_source_changed_during_full_read"


async def test_resolver_rejects_absence_and_reconciles_ambiguous_binding(
    tmp_path: Path,
) -> None:
    source = tmp_path / "unused.bin"
    source.write_bytes(b"unused")
    missing_fetcher = _Fetcher(source)

    missing = await _service(missing_fetcher, _Inspector()).validate(
        _descriptor(source_evidence_status="deleted")
    )
    ambiguous = await _service(_Fetcher(source), _Inspector()).validate(
        _descriptor(source_evidence_status="ambiguous")
    )

    assert missing.outcome == "rejected"
    assert missing.reason_code == "artifact_source_conclusively_absent"
    assert missing.descriptor_id == "descriptor-1"
    assert missing.resolution_policy_version == (
        "recording_output_descriptor_resolution_v1"
    )
    assert missing_fetcher.materialized == 0
    assert ambiguous.outcome == "reconciliation_required"
    assert ambiguous.reason_code == "artifact_source_descriptor_conflicting"
    assert ambiguous.descriptor_id == "descriptor-1"
    assert ambiguous.resolution_policy_version == (
        "recording_output_descriptor_resolution_v1"
    )
    ambiguous_mapping = ambiguous.to_source_validation_evidence_mapping()
    assert ambiguous_mapping["decode_complete"] is None
    assert ambiguous_mapping["streams_decodable"] is None
    assert ambiguous_mapping["object_exists"] is None
    assert SourceValidationEvidence.from_mapping(ambiguous_mapping).classify() == (
        "reconciliation_required"
    )


async def test_expired_descriptor_can_receive_fresh_protected_lease(
    tmp_path: Path,
) -> None:
    source = tmp_path / "refreshed.bin"
    source.write_bytes(b"fresh-internal-lease" * 500)

    result = await _service(_Fetcher(source), _Inspector()).validate(
        _descriptor(source_evidence_status="expired")
    )

    assert result.outcome == "accepted"


async def test_retryable_resolution_is_bounded_and_never_becomes_rejection(
    tmp_path: Path,
) -> None:
    source = tmp_path / "unavailable.bin"
    source.write_bytes(b"unavailable")
    failure = ProtectedSourceFetchFailure(
        "retryable",
        "artifact_source_fetch_temporarily_unavailable",
    )

    retryable = await _service(
        _Fetcher(source, failure=failure),
        _Inspector(),
    ).validate(_descriptor(), attempt_number=1, maximum_attempts=2)
    exhausted = await _service(
        _Fetcher(source, failure=failure),
        _Inspector(),
    ).validate(_descriptor(), attempt_number=2, maximum_attempts=2)

    assert retryable.outcome == "retryable"
    assert exhausted.outcome == "reconciliation_required"
    assert exhausted.reason_code == "artifact_source_resolution_retry_exhausted"
    retryable_mapping = retryable.to_source_validation_evidence_mapping()
    exhausted_mapping = exhausted.to_source_validation_evidence_mapping()
    assert retryable_mapping["decode_complete"] is None
    assert retryable_mapping["streams_decodable"] is None
    assert retryable_mapping["object_exists"] is None
    assert exhausted_mapping["decode_complete"] is None
    assert SourceValidationEvidence.from_mapping(retryable_mapping).classify() == (
        "retryable"
    )
    assert SourceValidationEvidence.from_mapping(exhausted_mapping).classify() == (
        "reconciliation_required"
    )
    retryable_slot = retryable.to_protected_slot_fields()
    exhausted_slot = exhausted.to_protected_slot_fields()
    assert retryable_slot["decode_eof_result"] == "retryable"
    assert exhausted_slot["decode_eof_result"] == (
        "reconciliation_required"
    )
    for slot in (retryable_slot, exhausted_slot):
        assert slot["source_identity_fingerprint"] is None
        assert slot["source_version_fingerprint"] is None
        assert slot["video_stream_count"] is None
        assert slot["audio_stream_count"] is None
        assert slot["container_name"] is None
        assert slot["primary_video_codec"] is None
        assert slot["container_duration_ms"] is None
        assert slot["primary_video_duration_ms"] is None
    for mapping, slot in (
        (retryable_mapping, retryable_slot),
        (exhausted_mapping, exhausted_slot),
    ):
        for key in (
            "descriptor_resolution_result",
            "existence_result",
            "readability_result",
            "non_empty_result",
            "stability_result",
            "integrity_result",
            "container_result",
            "duration_result",
            "usability_result",
            "decode_eof_result",
            "audio_stream_count",
            "validation_outcome",
        ):
            assert mapping[key] == slot[key]


async def test_tool_absence_is_retryable_then_reconciliation(tmp_path: Path) -> None:
    source = tmp_path / "tool.bin"
    source.write_bytes(b"tool-source" * 1000)
    inspector = _Inspector(
        failure=validation.InspectionUnknown(
            "artifact_validation_toolchain_unavailable"
        )
    )

    retryable = await _service(_Fetcher(source), inspector).validate(
        _descriptor(),
        attempt_number=1,
        maximum_attempts=2,
    )
    exhausted = await _service(_Fetcher(source), inspector).validate(
        _descriptor(),
        attempt_number=2,
        maximum_attempts=2,
    )

    assert retryable.outcome == "retryable"
    assert exhausted.outcome == "reconciliation_required"
    assert exhausted.reason_code == "artifact_source_inspection_retry_exhausted"
    retryable_mapping = retryable.to_source_validation_evidence_mapping()
    exhausted_mapping = exhausted.to_source_validation_evidence_mapping()
    assert retryable_mapping["object_exists"] is True
    assert retryable_mapping["readable"] is True
    assert retryable_mapping["decode_complete"] is None
    assert retryable_mapping["streams_decodable"] is None
    assert retryable_mapping["container_status"] == "unknown"
    assert SourceValidationEvidence.from_mapping(retryable_mapping).classify() == (
        "retryable"
    )
    assert SourceValidationEvidence.from_mapping(exhausted_mapping).classify() == (
        "reconciliation_required"
    )


@pytest.mark.parametrize(
    ("format_duration", "video_duration", "expected"),
    [
        ("100", "102", "accepted"),
        ("100", "102.05", "rejected"),
        ("200", "204", "accepted"),
        ("200", "204.1", "rejected"),
    ],
)
async def test_duration_tolerance_is_greater_of_two_seconds_or_two_percent(
    tmp_path: Path,
    format_duration: str,
    video_duration: str,
    expected: str,
) -> None:
    source = tmp_path / f"duration-{format_duration}-{video_duration}.bin"
    source.write_bytes(b"duration-source" * 1000)
    inspector = _Inspector(
        _inspection(
            _probe(
                format_duration=format_duration,
                video_duration=video_duration,
            )
        )
    )

    result = await _service(_Fetcher(source), inspector).validate(_descriptor())

    assert result.outcome == expected
    if expected == "rejected":
        assert result.reason_code == "artifact_source_duration_conflict"


async def test_full_decode_must_cover_every_video_and_audio_stream_to_eof(
    tmp_path: Path,
) -> None:
    source = tmp_path / "decode.bin"
    source.write_bytes(b"decode-source" * 1000)

    missing_audio = await _service(
        _Fetcher(source),
        _Inspector(_inspection(decoded_indexes=(0,))),
    ).validate(_descriptor())
    premature_eof = await _service(
        _Fetcher(source),
        _Inspector(_inspection(reached_eof=False)),
    ).validate(_descriptor())

    assert missing_audio.outcome == "rejected"
    assert missing_audio.reason_code == "artifact_source_decode_incomplete"
    assert premature_eof.outcome == "rejected"
    assert premature_eof.reason_code == "artifact_source_decode_incomplete"


async def test_encrypted_source_is_rejected(tmp_path: Path) -> None:
    source = tmp_path / "encrypted.bin"
    source.write_bytes(b"encrypted-source" * 1000)
    probe = _probe()
    probe["streams"][0]["codec_tag_string"] = "encv"

    result = await _service(
        _Fetcher(source),
        _Inspector(_inspection(probe)),
    ).validate(_descriptor())

    assert result.outcome == "rejected"
    assert result.reason_code == "artifact_source_encrypted"


async def test_source_version_change_requires_reconciliation(tmp_path: Path) -> None:
    source = tmp_path / "version.bin"
    source.write_bytes(b"version-source" * 1000)
    initial = ProtectedSourceObservation(
        descriptor_id="descriptor-1",
        source_identity="protected-source-1",
        source_version="immutable-version-1",
        authoritative_size_bytes=source.stat().st_size,
    )
    changed = replace(initial, source_version="immutable-version-2")
    fetcher = _Fetcher(source, observations=[initial, changed])

    result = await _service(fetcher, _Inspector()).validate(_descriptor())

    assert result.outcome == "reconciliation_required"
    assert result.reason_code == "artifact_source_immutable_binding_conflict"
    mapping = result.to_source_validation_evidence_mapping()
    assert mapping["source_stable"] is False
    assert mapping["decode_complete"] is None
    assert mapping["streams_decodable"] is None
    assert SourceValidationEvidence.from_mapping(mapping).classify() == (
        "reconciliation_required"
    )


@requires_symlinks
async def test_symlink_is_not_accepted_as_protected_local_handle(
    tmp_path: Path,
) -> None:
    target = tmp_path / "target.bin"
    target.write_bytes(b"target-source")
    symlink = tmp_path / "source-link.bin"
    os.symlink(target, symlink)

    result = await _service(_Fetcher(symlink), _Inspector()).validate(_descriptor())

    assert result.outcome == "rejected"
    assert result.reason_code == "artifact_source_unreadable"


def test_protected_local_handle_preserves_binary_bytes(tmp_path: Path) -> None:
    """REGRESSION GUARD: Windows text translation cannot alter artifact bytes."""
    source = tmp_path / "binary-source.bin"
    content = b"start\r\n\x1a\x00\xffend"
    source.write_bytes(content)
    descriptor = open_protected_regular_file(source)
    try:
        assert os.get_inheritable(descriptor) is False
        assert os.read(descriptor, len(content) + 1) == content
    finally:
        os.close(descriptor)


@requires_symlinks
def test_dangling_symlink_is_rejected_without_opening_a_target(tmp_path: Path) -> None:
    """FALSIFICATION TEST: a nonexistent link target cannot bypass no-follow."""
    link = tmp_path / "dangling-link.bin"
    os.symlink(tmp_path / "absent.bin", link)
    with pytest.raises(SourceResolutionFailure) as error:
        open_protected_regular_file(link)
    assert error.value.outcome == "rejected"
    assert error.value.reason_code == "artifact_source_unreadable"


def test_directory_is_not_a_protected_regular_file(tmp_path: Path) -> None:
    """REGRESSION GUARD: opening directories for native inspection grants no read."""
    with pytest.raises(SourceResolutionFailure) as error:
        open_protected_regular_file(tmp_path)
    assert error.value.outcome == "rejected"
    assert error.value.reason_code == "artifact_source_not_regular_file"


async def test_adapter_cannot_leak_url_in_reason_code(tmp_path: Path) -> None:
    source = tmp_path / "privacy.bin"
    source.write_bytes(b"privacy-source")
    failure = ProtectedSourceFetchFailure(
        "retryable",
        "https://storage.example/private?signature=secret",
    )

    result = await _service(
        _Fetcher(source, failure=failure),
        _Inspector(),
    ).validate(_descriptor())

    assert result.reason_code == "artifact_source_fetch_failure_unclassified"
    assert "storage" not in result.reason_code
    assert "secret" not in result.reason_code


async def test_inspector_cannot_leak_protected_path_in_reason_code(
    tmp_path: Path,
) -> None:
    source = tmp_path / "inspection-privacy.bin"
    source.write_bytes(b"privacy-source" * 500)
    inspector = _Inspector(
        failure=validation.InspectionUnknown(str(source) + "?token=secret")
    )

    result = await _service(_Fetcher(source), inspector).validate(_descriptor())

    assert result.reason_code == "artifact_source_inspection_failure_unclassified"
    assert str(source) not in result.reason_code


def test_protected_read_error_classification_is_fail_closed_and_bounded() -> None:
    assert classify_protected_read_error(OSError(errno.EACCES, "denied")) == (
        "rejected",
        "artifact_source_unreadable",
    )
    assert classify_protected_read_error(OSError(errno.ENOENT, "gone")) == (
        "reconciliation_required",
        "artifact_source_handle_disappeared",
    )
    assert classify_protected_read_error(OSError(errno.EIO, "temporary")) == (
        "retryable",
        "artifact_source_read_temporarily_unavailable",
    )


async def test_protected_handle_cleanup_failure_blocks_acceptance(tmp_path: Path) -> None:
    source = tmp_path / "cleanup.bin"
    source.write_bytes(b"cleanup-source" * 500)
    fetcher = _Fetcher(
        source,
        release_failure=OSError(errno.EBUSY, "busy"),
    )

    result = await _service(fetcher, _Inspector()).validate(
        _descriptor(),
        attempt_number=1,
        maximum_attempts=2,
    )

    assert result.outcome == "retryable"
    assert result.reason_code == (
        "artifact_source_protected_handle_cleanup_temporarily_unavailable"
    )


@pytest.mark.parametrize(
    ("failure", "expected_outcome", "expected_reason"),
    [
        (
            validation.InspectionRejected("artifact_source_outer_rejected"),
            "rejected",
            "artifact_source_outer_rejected",
        ),
        (
            validation.InspectionRetryable("artifact_source_outer_retryable"),
            "retryable",
            "artifact_source_outer_retryable",
        ),
        (
            validation.InspectionUnknown("artifact_source_outer_unknown"),
            "retryable",
            "artifact_source_outer_unknown",
        ),
        (
            validation.InspectionFailure("artifact_source_outer_base_failure"),
            "reconciliation_required",
            "artifact_source_validation_result_unknown",
        ),
        (
            RuntimeError("private path must not escape"),
            "reconciliation_required",
            "artifact_source_validation_result_unknown",
        ),
    ],
)
async def test_every_outer_failure_result_retains_descriptor_policy_evidence(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure: Exception,
    expected_outcome: str,
    expected_reason: str,
) -> None:
    source = tmp_path / "outer-failure.bin"
    source.write_bytes(b"outer-failure-source" * 500)
    service = _service(_Fetcher(source), _Inspector())

    async def fail_after_resolution(*args: Any, **kwargs: Any) -> Any:
        del args, kwargs
        raise failure

    monkeypatch.setattr(service, "_validate_lease", fail_after_resolution)

    result = await service.validate(
        _descriptor(),
        attempt_number=1,
        maximum_attempts=2,
    )

    assert result.outcome == expected_outcome
    assert result.reason_code == expected_reason
    assert result.descriptor_id == "descriptor-1"
    assert result.resolution_policy_version == (
        "recording_output_descriptor_resolution_v1"
    )
    assert result.to_protected_slot_fields()["resolution_policy_version"] == (
        "recording_output_descriptor_resolution_v1"
    )
    if expected_outcome in {"retryable", "reconciliation_required"}:
        mapping = result.to_source_validation_evidence_mapping()
        assert mapping["decode_complete"] is None
        assert mapping["streams_decodable"] is None
        assert SourceValidationEvidence.from_mapping(mapping).classify() == (
            expected_outcome
        )


async def test_public_validate_boundary_binds_descriptor_context_to_inner_result(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "inner-result.bin"
    source.write_bytes(b"inner-result-source")
    service = _service(_Fetcher(source), _Inspector())

    async def unbound_result(*args: Any, **kwargs: Any) -> Any:
        del args, kwargs
        return validation.ArtifactSourceValidationResult(
            outcome="reconciliation_required",
            reason_code="artifact_source_inner_result_unbound",
        )

    monkeypatch.setattr(service, "_validate_lease", unbound_result)

    result = await service.validate(_descriptor())

    assert result.descriptor_id == "descriptor-1"
    assert result.resolution_policy_version == (
        "recording_output_descriptor_resolution_v1"
    )


def test_validation_modules_have_no_logging_or_media_mutation_surface() -> None:
    backend_dir = Path(__file__).resolve().parents[1]
    resolver_source = (
        backend_dir / "app/services/gathering_recording_artifact_source_resolver.py"
    ).read_text(encoding="utf-8")
    validation_source = (
        backend_dir / "app/services/gathering_recording_artifact_validation_service.py"
    ).read_text(encoding="utf-8")
    combined = resolver_source + validation_source

    assert "import logging" not in combined
    assert "logger." not in combined
    assert "shell=True" not in combined
    assert "signed_url" not in combined
    assert "create_media" not in combined
    assert "promotion_ready" not in combined
    assert "def publish" not in combined.lower()
    assert ".publish(" not in combined.lower()


def test_validation_outcome_has_one_bounded_artifact_lifecycle_consequence() -> None:
    assert validation.artifact_validation_lifecycle_state("accepted") == "review_pending"
    assert (
        validation.artifact_validation_lifecycle_state("retryable")
        == "validation_pending"
    )
    assert (
        validation.artifact_validation_lifecycle_state("rejected")
        == "validation_rejected"
    )
    assert (
        validation.artifact_validation_lifecycle_state("reconciliation_required")
        == "reconciliation_required"
    )


# The shape the Media source registration's CHECK constraint accepts; the
# corresponding assertion against the slot SQL itself lives in
# test_canonical_recording_media_repository_rp4i.py.
_SCHEMA_CONTAINER_SHAPE = re.compile(r"^[a-z0-9][a-z0-9_.+-]{0,31}$")


@pytest.mark.parametrize(
    ("format_name", "canonical"),
    (
        # Exactly what ffprobe reports for every mp4 LiveKit egresses.
        ("mov,mp4,m4a,3gp,3g2,mj2", "mp4"),
        # Exactly what ffprobe reports for mkv and webm alike.
        ("matroska,webm", "matroska"),
        # Real single-name probe outputs keep working unchanged.
        ("mp4", "mp4"),
        ("mpegts", "mpegts"),
        ("mov", "mov"),
        ("wav", "wav"),
        # A candidate list naming nothing we enumerate still resolves, rather
        # than refusing evidence we did collect.
        ("nut,ivf", "nut"),
    ),
)
def test_canonical_container_name_reduces_real_ffprobe_format_names(
    format_name: str, canonical: str
) -> None:
    tokens = tuple(part.strip() for part in format_name.split(",") if part.strip())

    resolved = validation._canonical_container_name(tokens)

    assert resolved == canonical
    assert _SCHEMA_CONTAINER_SHAPE.fullmatch(resolved)


@pytest.mark.parametrize(
    "format_name",
    (
        "",
        "   ",
        ",",
        ",,,",
        "a" * 33,
        "-mp4",
        "mp4;drop",
        "mp4/mov",
        "media container",
        "/etc/passwd",
    ),
)
def test_canonical_container_name_still_refuses_unusable_probe_output(
    format_name: str,
) -> None:
    tokens = tuple(part.strip() for part in format_name.split(",") if part.strip())

    with pytest.raises(
        validation.InspectionRejected, match="artifact_source_container_unknown"
    ):
        validation._canonical_container_name(tokens)


async def test_accepted_evidence_records_one_canonical_container_name(
    tmp_path: Path,
) -> None:
    # The evidence column is one column of the composite foreign key that the
    # Media source registration carries back, and that counterpart is
    # shape-checked to a single token.  ffprobe's comma-separated candidate
    # list therefore has to be reduced before it is written, not afterwards.
    content = b"canonical-recording-source" * 500
    source = tmp_path / "protected-source.bin"
    source.write_bytes(content)
    fetcher = _Fetcher(source, trusted_sha256=hashlib.sha256(content).hexdigest())

    result = await _service(fetcher, _Inspector()).validate(_descriptor())

    assert result.outcome == "accepted"
    assert result.capability == "supported_direct"
    assert result.container_format == "mp4"
    assert result.to_protected_slot_fields()["container_name"] == "mp4"
    assert result.to_source_validation_evidence_mapping()["container_name"] == "mp4"
    assert _SCHEMA_CONTAINER_SHAPE.fullmatch(
        result.to_protected_slot_fields()["container_name"]
    )


async def test_accepted_matroska_evidence_records_one_canonical_container_name(
    tmp_path: Path,
) -> None:
    content = b"canonical-recording-source" * 500
    source = tmp_path / "protected-source.bin"
    source.write_bytes(content)
    fetcher = _Fetcher(source, trusted_sha256=hashlib.sha256(content).hexdigest())
    inspector = _Inspector(
        _inspection(
            _probe(
                container="matroska,webm",
                video_codec="vp8",
                audio_codecs=("opus",),
            )
        )
    )

    result = await _service(fetcher, inspector).validate(_descriptor())

    assert result.outcome == "accepted"
    assert result.capability == "supported_transcode"
    assert result.container_format == "matroska"
    assert result.to_protected_slot_fields()["container_name"] == "matroska"
