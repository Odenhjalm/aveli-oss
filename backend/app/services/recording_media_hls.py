"""Canonical Recording-derived Media HLS processing primitives.

This module is deliberately independent of storage, routing, repositories, and
Media lifecycle transitions.  It produces and validates one attempt-scoped HLS
VOD family and returns protected evidence for a Media authority service to
accept or reject.  Exceptions expose only bounded reason codes; callers must
not log protected paths, commands, probes, hashes, or byte counts.
"""

from __future__ import annotations

import asyncio
import hashlib
import math
import re
import shutil
import stat
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Literal, NoReturn, Protocol, Sequence


HlsProcessingClass = Literal["copy_remux", "encode_transcode"]
HlsMemberKind = Literal["playlist", "segment"]
HlsPlaylistKind = Literal["master", "media"]

_SAFE_REASON_RE = re.compile(r"^[a-z][a-z0-9_]{2,127}$")
_SAFE_MEMBER_RE = re.compile(r"^[A-Za-z0-9._/-]+$")
_URI_ATTRIBUTE_RE = re.compile(r'(?:^|,)URI="([^"]+)"(?:,|$)')
_MAX_PLAYLIST_BYTES = 1024 * 1024
_MAX_PLAYLIST_LINES = 100_000
_MAX_FAMILY_MEMBERS = 10_000
_MAX_PLAYLIST_DEPTH = 16
_MAX_TOOL_TIMEOUT_SECONDS = 6 * 60 * 60
_MPEG_TS_PACKET_BYTES = 188
_MPEG_TS_SYNC_BYTE = 0x47


class RecordingMediaHlsFailure(RuntimeError):
    """Privacy-safe deterministic processing or validation failure."""

    def __init__(self, reason_code: str) -> None:
        if not _SAFE_REASON_RE.fullmatch(reason_code):
            reason_code = "recording_media_hls_failure_unclassified"
        super().__init__(reason_code)
        self.reason_code = reason_code


@dataclass(frozen=True, slots=True, repr=False)
class VideoStreamProbe:
    codec_name: str | None
    pixel_format: str | None
    display_rotation_degrees: float


@dataclass(frozen=True, slots=True, repr=False)
class AudioStreamProbe:
    codec_name: str | None


@dataclass(frozen=True, slots=True, repr=False)
class MediaTimestampEvidence:
    """Bounded result of independently inspecting decoded frame timestamps."""

    video_stream_count: int
    audio_stream_count: int
    video_timestamp_count: int
    audio_timestamp_count: int
    timestamps_finite: bool
    timestamps_monotonic: bool


@dataclass(frozen=True, slots=True, repr=False)
class MediaProbe:
    """Minimal, normalized probe evidence required by MP.1."""

    duration_seconds: float
    video_streams: tuple[VideoStreamProbe, ...]
    audio_streams: tuple[AudioStreamProbe, ...] = ()
    container_names: tuple[str, ...] = ()
    timestamp_evidence: MediaTimestampEvidence | None = None


class RecordingMediaToolRunner(Protocol):
    """Injected adapter for probing and bounded subprocess execution."""

    async def probe(  # noqa: E704
        self,
        target: Path,
        *,
        include_timestamp_evidence: bool = False,
    ) -> MediaProbe: ...  # noqa: E704

    async def run(  # noqa: E704
        self,
        command: Sequence[str],
        *,
        timeout_seconds: float,
    ) -> None: ...  # noqa: E704


@dataclass(frozen=True, slots=True)
class HlsAttemptFamily:
    """Protected local placement for exactly one Media processing attempt."""

    root: Path = field(repr=False)
    entry_playlist: Path = field(repr=False)
    segment_pattern: Path = field(repr=False)


@dataclass(frozen=True, slots=True)
class HlsCommandPlan:
    processing_class: HlsProcessingClass
    command: tuple[str, ...] = field(repr=False)


@dataclass(frozen=True, slots=True, repr=False)
class ParsedHlsPlaylist:
    relative_path: PurePosixPath
    kind: HlsPlaylistKind
    playlist_references: tuple[PurePosixPath, ...]
    segment_references: tuple[PurePosixPath, ...]
    timeline_duration_seconds: float | None


@dataclass(frozen=True, slots=True, repr=False)
class HlsFamilyInspection:
    entry_playlist: PurePosixPath
    playlists: tuple[ParsedHlsPlaylist, ...]
    segments: tuple[PurePosixPath, ...]
    media_timeline_durations_seconds: tuple[float, ...]


@dataclass(frozen=True, slots=True, repr=False)
class HlsMemberIntegrity:
    relative_path: PurePosixPath
    member_kind: HlsMemberKind
    sha256: str
    byte_count: int


@dataclass(frozen=True, slots=True)
class HlsSafeObservation:
    """The only result shape intended to be copied into logs or metrics."""

    processing_class: HlsProcessingClass
    playlist_count: int
    segment_count: int
    representation_result: Literal["passed"] = "passed"
    duration_result: Literal["passed"] = "passed"
    decode_result: Literal["passed"] = "passed"
    integrity_result: Literal["passed"] = "passed"


@dataclass(frozen=True, slots=True, repr=False)
class ValidatedHlsFamily:
    family: HlsAttemptFamily
    inspection: HlsFamilyInspection
    source_duration_seconds: float
    output_duration_seconds: float
    members: tuple[HlsMemberIntegrity, ...]
    output_probe: MediaProbe | None = None
    independently_probed_source_duration_seconds: float | None = None
    duration_coherent: bool = False
    timeline_coherent: bool = False


@dataclass(frozen=True, slots=True, repr=False)
class RecordingMediaHlsAttemptResult:
    processing_class: HlsProcessingClass
    validation: ValidatedHlsFamily

    def safe_observation(self) -> HlsSafeObservation:
        return HlsSafeObservation(
            processing_class=self.processing_class,
            playlist_count=len(self.validation.inspection.playlists),
            segment_count=len(self.validation.inspection.segments),
        )


def _fail(reason_code: str) -> NoReturn:
    raise RecordingMediaHlsFailure(reason_code) from None


def _normalized(value: str | None) -> str:
    return str(value or "").strip().lower()


def _finite_positive(value: float) -> bool:
    if isinstance(value, bool):
        return False
    try:
        return math.isfinite(value) and value > 0
    except TypeError:
        return False


def _display_orientation_is_normalized(rotation_degrees: float) -> bool:
    """Return true only when playback needs no display-matrix rotation."""

    if isinstance(rotation_degrees, bool):
        return False
    try:
        normalized = float(rotation_degrees) % 360.0
    except (TypeError, ValueError):
        return False
    return math.isfinite(normalized) and math.isclose(
        normalized,
        0.0,
        abs_tol=1e-6,
    )


def _validate_probe_cardinality(probe: MediaProbe, *, prefix: str) -> None:
    if len(probe.video_streams) != 1:
        _fail(f"{prefix}_video_stream_count_invalid")
    if len(probe.audio_streams) > 1:
        _fail(f"{prefix}_audio_stream_count_invalid")
    if not _finite_positive(probe.duration_seconds):
        _fail(f"{prefix}_duration_invalid")


def select_processing_class(source_probe: MediaProbe) -> HlsProcessingClass:
    """Select copy/remux only for the exact independently probed MP.1 envelope."""

    _validate_probe_cardinality(source_probe, prefix="source")
    video = source_probe.video_streams[0]
    audio_is_compatible = not source_probe.audio_streams or (
        _normalized(source_probe.audio_streams[0].codec_name) == "aac"
    )
    if (
        _normalized(video.codec_name) == "h264"
        and _normalized(video.pixel_format) == "yuv420p"
        and _display_orientation_is_normalized(video.display_rotation_degrees)
        and audio_is_compatible
    ):
        return "copy_remux"
    return "encode_transcode"


def _opaque_scope(kind: str, identity: str) -> str:
    if not identity.strip():
        _fail(f"{kind}_identity_invalid")
    return hashlib.sha256(f"{kind}\0{identity}".encode()).hexdigest()[:32]


def prepare_attempt_family(
    workspace_root: Path,
    *,
    media_identity: str,
    attempt_identity: str,
) -> HlsAttemptFamily:
    """Create a non-overwriting, identity-opaque placement for one attempt."""

    media_scope = _opaque_scope("media", media_identity)
    attempt_scope = _opaque_scope("attempt", attempt_identity)
    try:
        configured_base = workspace_root.expanduser()
        configured_base.mkdir(parents=True, exist_ok=True)
        if configured_base.is_symlink() or not configured_base.is_dir():
            _fail("attempt_workspace_invalid")
        base = configured_base.resolve(strict=True)
        family_root = base / "recording_media_hls" / media_scope / attempt_scope
        family_root.mkdir(parents=True, exist_ok=False)
    except RecordingMediaHlsFailure:
        raise
    except FileExistsError:
        _fail("attempt_family_already_exists")
    except OSError:
        _fail("attempt_family_create_failed")
    return HlsAttemptFamily(
        root=family_root,
        entry_playlist=family_root / "index.m3u8",
        segment_pattern=family_root / "segment_%05d.ts",
    )


def build_hls_command(
    *,
    source_path: Path,
    family: HlsAttemptFamily,
    source_probe: MediaProbe,
    ffmpeg_executable: str = "ffmpeg",
    segment_seconds: int = 6,
) -> HlsCommandPlan:
    """Build a no-overwrite ffmpeg plan with explicit stream selection."""

    processing_class = select_processing_class(source_probe)
    if not ffmpeg_executable.strip():
        _fail("ffmpeg_executable_invalid")
    if segment_seconds < 1 or segment_seconds > 60:
        _fail("hls_segment_duration_invalid")

    command = [
        ffmpeg_executable,
        "-hide_banner",
        "-nostdin",
        "-n",
        "-i",
        str(source_path),
        "-map",
        "0:v:0",
    ]
    has_audio = bool(source_probe.audio_streams)
    if has_audio:
        command.extend(["-map", "0:a:0"])
    command.extend(["-sn", "-dn", "-map_metadata", "-1"])

    if processing_class == "copy_remux":
        command.extend(["-c:v", "copy"])
        command.extend(["-c:a", "copy"] if has_audio else ["-an"])
    else:
        command.extend(
            [
                "-c:v",
                "libx264",
                "-profile:v",
                "main",
                "-pix_fmt",
                "yuv420p",
            ]
        )
        command.extend(["-c:a", "aac", "-b:a", "128k"] if has_audio else ["-an"])

    command.extend(
        [
            "-f",
            "hls",
            "-hls_segment_type",
            "mpegts",
            "-hls_time",
            str(segment_seconds),
            "-hls_playlist_type",
            "vod",
            "-hls_flags",
            "independent_segments",
            "-hls_segment_filename",
            str(family.segment_pattern),
            str(family.entry_playlist),
        ]
    )
    return HlsCommandPlan(processing_class, tuple(command))


def _parse_positive_integer(raw: str, *, reason_code: str) -> int:
    try:
        value = int(raw)
    except (TypeError, ValueError):
        _fail(reason_code)
    if value < 0:
        _fail(reason_code)
    return value


def _normalize_member_reference(
    raw_reference: str,
    *,
    containing_playlist: PurePosixPath,
    expected_suffix: str,
) -> PurePosixPath:
    if (
        not raw_reference
        or raw_reference != raw_reference.strip()
        or not _SAFE_MEMBER_RE.fullmatch(raw_reference)
        or "\\" in raw_reference
        or ":" in raw_reference
        or "%" in raw_reference
        or "?" in raw_reference
        or "#" in raw_reference
    ):
        _fail("playlist_member_reference_invalid")
    reference = PurePosixPath(raw_reference)
    if reference.is_absolute() or any(
        part in {"", ".", ".."} for part in reference.parts
    ):
        _fail("playlist_member_reference_invalid")
    resolved = containing_playlist.parent / reference
    if any(part in {"", ".", ".."} for part in resolved.parts):
        _fail("playlist_member_reference_invalid")
    if resolved.suffix.lower() != expected_suffix:
        _fail("playlist_member_type_invalid")
    return resolved


def _uri_attribute(line: str) -> str:
    match = _URI_ATTRIBUTE_RE.search(line.partition(":")[2])
    if match is None:
        _fail("playlist_uri_attribute_invalid")
    return match.group(1)


def parse_hls_playlist(
    text: str,
    *,
    relative_path: PurePosixPath = PurePosixPath("index.m3u8"),
) -> ParsedHlsPlaylist:
    """Parse the bounded MP.1 HLS subset without touching the filesystem."""

    encoded_size = len(text.encode("utf-8"))
    if encoded_size <= 0 or encoded_size > _MAX_PLAYLIST_BYTES:
        _fail("playlist_size_invalid")
    lines = text.splitlines()
    if not lines or len(lines) > _MAX_PLAYLIST_LINES or lines[0] != "#EXTM3U":
        _fail("playlist_header_invalid")

    playlists: list[PurePosixPath] = []
    segments: list[PurePosixPath] = []
    durations: list[float] = []
    pending_uri: Literal["playlist", "segment"] | None = None
    endlist_index: int | None = None
    playlist_type: str | None = None
    target_duration: int | None = None
    singleton_tags: set[str] = set()

    for index, raw_line in enumerate(lines[1:], start=1):
        if not raw_line:
            continue
        if raw_line != raw_line.strip():
            _fail("playlist_whitespace_invalid")
        line = raw_line
        if pending_uri is not None and line.startswith("#"):
            _fail("playlist_uri_missing")

        if not line.startswith("#"):
            if pending_uri is None:
                _fail("playlist_uri_unbound")
            expected_suffix = ".m3u8" if pending_uri == "playlist" else ".ts"
            member = _normalize_member_reference(
                line,
                containing_playlist=relative_path,
                expected_suffix=expected_suffix,
            )
            (playlists if pending_uri == "playlist" else segments).append(member)
            pending_uri = None
            continue

        if line == "#EXTM3U":
            _fail("playlist_header_duplicate")
        if line.startswith("#EXTINF:"):
            if endlist_index is not None:
                _fail("playlist_endlist_not_terminal")
            raw_duration = line.removeprefix("#EXTINF:").partition(",")[0]
            try:
                duration = float(raw_duration)
            except ValueError:
                _fail("playlist_segment_duration_invalid")
            if not _finite_positive(duration):
                _fail("playlist_segment_duration_invalid")
            durations.append(duration)
            pending_uri = "segment"
            continue
        if line.startswith("#EXT-X-STREAM-INF:"):
            if endlist_index is not None:
                _fail("playlist_endlist_not_terminal")
            pending_uri = "playlist"
            continue
        if line.startswith("#EXT-X-MEDIA:"):
            reference = _normalize_member_reference(
                _uri_attribute(line),
                containing_playlist=relative_path,
                expected_suffix=".m3u8",
            )
            playlists.append(reference)
            continue
        if line == "#EXT-X-ENDLIST":
            if endlist_index is not None:
                _fail("playlist_endlist_duplicate")
            endlist_index = index
            continue
        if line.startswith("#EXT-X-PLAYLIST-TYPE:"):
            if "playlist_type" in singleton_tags:
                _fail("playlist_tag_duplicate")
            singleton_tags.add("playlist_type")
            playlist_type = line.partition(":")[2]
            continue
        if line.startswith("#EXT-X-TARGETDURATION:"):
            if "target_duration" in singleton_tags:
                _fail("playlist_tag_duplicate")
            singleton_tags.add("target_duration")
            target_duration = _parse_positive_integer(
                line.partition(":")[2],
                reason_code="playlist_target_duration_invalid",
            )
            if target_duration < 1:
                _fail("playlist_target_duration_invalid")
            continue
        if line.startswith("#EXT-X-MEDIA-SEQUENCE:"):
            if "media_sequence" in singleton_tags:
                _fail("playlist_tag_duplicate")
            singleton_tags.add("media_sequence")
            _parse_positive_integer(
                line.partition(":")[2],
                reason_code="playlist_media_sequence_invalid",
            )
            continue
        if line.startswith("#EXT-X-VERSION:"):
            if "version" in singleton_tags:
                _fail("playlist_tag_duplicate")
            singleton_tags.add("version")
            if (
                _parse_positive_integer(
                    line.partition(":")[2],
                    reason_code="playlist_version_invalid",
                )
                < 1
            ):
                _fail("playlist_version_invalid")
            continue
        if line == "#EXT-X-INDEPENDENT-SEGMENTS":
            if "independent_segments" in singleton_tags:
                _fail("playlist_tag_duplicate")
            singleton_tags.add("independent_segments")
            continue
        if line.startswith("#EXT-X-BYTERANGE"):
            _fail("playlist_byterange_forbidden")
        if "URI=" in line:
            _fail("playlist_uri_tag_unsupported")
        if line.startswith("#EXT"):
            _fail("playlist_tag_unsupported")
        # Ordinary comments are permitted and carry no representation meaning.

    if pending_uri is not None:
        _fail("playlist_uri_missing")
    if len(set(playlists)) != len(playlists) or len(set(segments)) != len(segments):
        _fail("playlist_member_duplicate")
    if playlists and segments:
        _fail("playlist_kind_mixed")
    if playlists:
        if (
            endlist_index is not None
            or playlist_type is not None
            or target_duration is not None
        ):
            _fail("master_playlist_media_tag_invalid")
        return ParsedHlsPlaylist(
            relative_path,
            "master",
            tuple(playlists),
            (),
            None,
        )
    if not segments:
        _fail("playlist_segments_missing")
    if endlist_index is None or any(
        line for line in lines[endlist_index + 1 :] if line
    ):
        _fail("playlist_endlist_not_terminal")
    if playlist_type != "VOD":
        _fail("playlist_vod_type_missing")
    if target_duration is None:
        _fail("playlist_target_duration_missing")
    # RFC 8216 4.3.3.1 and RFC 8216bis 4.4.3.1 both say it is the EXTINF
    # duration "when rounded to the nearest integer" that must not exceed the
    # Target Duration -- not its ceiling.  ffmpeg writes lrint(longest EXTINF)
    # and does so deliberately: its own ceiling math was patched out upstream
    # as a spec violation.  A ceiling check here therefore rejects a playlist
    # that is correct, and it does so for roughly every second real family --
    # every one whose longest segment has a fractional part below .5.  In
    # copy_remux the segment length is the source keyframe spacing, not
    # -hls_time, so that fraction is arbitrary and this is not a rare shape.
    # Compare against a half-second allowance instead of rounding here, so the
    # exact .5 tie -- where round-half-even and round-half-up disagree, and
    # where either answer satisfies "nearest" -- is accepted from any muxer.
    if max(durations) - target_duration > 0.5:
        _fail("playlist_target_duration_too_small")
    return ParsedHlsPlaylist(
        relative_path,
        "media",
        (),
        tuple(segments),
        math.fsum(durations),
    )


def _safe_relative_entry(value: str | PurePosixPath) -> PurePosixPath:
    raw = str(value)
    return _normalize_member_reference(
        raw,
        containing_playlist=PurePosixPath("entry.m3u8"),
        expected_suffix=".m3u8",
    )


def _regular_member_path(root: Path, relative_path: PurePosixPath) -> Path:
    candidate = root.joinpath(*relative_path.parts)
    current = root
    try:
        for part in relative_path.parts:
            current = current / part
            metadata = current.lstat()
            if stat.S_ISLNK(metadata.st_mode):
                _fail("family_member_symlink_forbidden")
        metadata = candidate.stat()
    except RecordingMediaHlsFailure:
        raise
    except (FileNotFoundError, NotADirectoryError):
        _fail("family_member_missing")
    except OSError:
        _fail("family_member_unreadable")
    if not stat.S_ISREG(metadata.st_mode) or metadata.st_size <= 0:
        _fail("family_member_invalid")
    return candidate


def _read_playlist(root: Path, relative_path: PurePosixPath) -> str:
    path = _regular_member_path(root, relative_path)
    try:
        if path.stat().st_size > _MAX_PLAYLIST_BYTES:
            _fail("playlist_size_invalid")
        return path.read_text(encoding="utf-8")
    except RecordingMediaHlsFailure:
        raise
    except (OSError, UnicodeError):
        _fail("playlist_read_failed")


def _validate_mpeg_ts(path: Path) -> None:
    try:
        packet_count = 0
        with path.open("rb") as source:
            while packet := source.read(_MPEG_TS_PACKET_BYTES):
                if (
                    len(packet) != _MPEG_TS_PACKET_BYTES
                    or packet[0] != _MPEG_TS_SYNC_BYTE
                ):
                    _fail("segment_mpegts_invalid")
                packet_count += 1
    except OSError:
        _fail("segment_read_failed")
    if packet_count < 1:
        _fail("segment_mpegts_invalid")


def inspect_hls_vod_family(
    family_root: Path,
    *,
    entry_playlist: str | PurePosixPath = "index.m3u8",
) -> HlsFamilyInspection:
    """Recursively inspect a closed, entirely local HLS VOD family."""

    entry = _safe_relative_entry(entry_playlist)
    try:
        root = family_root.resolve(strict=True)
    except OSError:
        _fail("family_root_missing")
    if not root.is_dir() or family_root.is_symlink():
        _fail("family_root_invalid")

    playlists: dict[PurePosixPath, ParsedHlsPlaylist] = {}
    referenced: set[PurePosixPath] = {entry}
    segments: list[PurePosixPath] = []

    def visit(relative_path: PurePosixPath, *, depth: int) -> None:
        if depth > _MAX_PLAYLIST_DEPTH:
            _fail("playlist_recursion_limit_exceeded")
        playlist = parse_hls_playlist(
            _read_playlist(root, relative_path),
            relative_path=relative_path,
        )
        playlists[relative_path] = playlist
        for child in playlist.playlist_references:
            if child in referenced:
                _fail("family_member_duplicate")
            referenced.add(child)
            if len(referenced) > _MAX_FAMILY_MEMBERS:
                _fail("family_member_limit_exceeded")
            visit(child, depth=depth + 1)
        for segment in playlist.segment_references:
            if segment in referenced:
                _fail("family_member_duplicate")
            referenced.add(segment)
            if len(referenced) > _MAX_FAMILY_MEMBERS:
                _fail("family_member_limit_exceeded")
            segment_path = _regular_member_path(root, segment)
            _validate_mpeg_ts(segment_path)
            segments.append(segment)

    visit(entry, depth=0)
    if not segments:
        _fail("family_segments_missing")

    actual_members: set[PurePosixPath] = set()
    try:
        for path in root.rglob("*"):
            metadata = path.lstat()
            if stat.S_ISLNK(metadata.st_mode):
                _fail("family_member_symlink_forbidden")
            if stat.S_ISREG(metadata.st_mode):
                actual_members.add(PurePosixPath(path.relative_to(root).as_posix()))
            elif not stat.S_ISDIR(metadata.st_mode):
                _fail("family_member_invalid")
    except RecordingMediaHlsFailure:
        raise
    except OSError:
        _fail("family_inventory_failed")
    if actual_members != referenced:
        _fail("family_membership_incomplete")

    ordered_playlists = tuple(playlists[path] for path in sorted(playlists))
    durations = tuple(
        playlist.timeline_duration_seconds
        for playlist in ordered_playlists
        if playlist.kind == "media" and playlist.timeline_duration_seconds is not None
    )
    if not durations:
        _fail("family_media_playlist_missing")
    return HlsFamilyInspection(
        entry,
        ordered_playlists,
        tuple(sorted(segments)),
        durations,
    )


def duration_tolerance_seconds(
    first_duration_seconds: float,
    second_duration_seconds: float,
) -> float:
    """Return MP.1's greater-of-two-seconds-or-two-percent tolerance."""

    if not _finite_positive(first_duration_seconds) or not _finite_positive(
        second_duration_seconds
    ):
        _fail("duration_comparison_invalid")
    return max(
        2.0,
        max(first_duration_seconds, second_duration_seconds) * 0.02,
    )


def validate_independent_source_duration(
    *,
    accepted_source_duration_seconds: float,
    independently_probed_source_duration_seconds: float,
) -> Literal[True]:
    """Reject a fresh source probe that conflicts with APA-accepted duration."""

    tolerance = duration_tolerance_seconds(
        accepted_source_duration_seconds,
        independently_probed_source_duration_seconds,
    )
    if (
        abs(
            independently_probed_source_duration_seconds
            - accepted_source_duration_seconds
        )
        > tolerance
    ):
        _fail("source_duration_conflict")
    return True


def validate_timeline_durations(
    inspection: HlsFamilyInspection,
    *,
    accepted_source_duration_seconds: float,
    output_duration_seconds: float,
) -> Literal[True]:
    """Accept only timelines inside the greater-of-two-seconds-or-two-percent gate."""

    tolerance = duration_tolerance_seconds(
        accepted_source_duration_seconds,
        output_duration_seconds,
    )
    if abs(output_duration_seconds - accepted_source_duration_seconds) > tolerance:
        _fail("output_duration_mismatch")
    for timeline_duration in inspection.media_timeline_durations_seconds:
        if not _finite_positive(timeline_duration):
            _fail("playlist_timeline_duration_invalid")
        if abs(timeline_duration - accepted_source_duration_seconds) > tolerance:
            _fail("playlist_timeline_duration_mismatch")
        if abs(timeline_duration - output_duration_seconds) > tolerance:
            _fail("playlist_output_duration_mismatch")
    return True


def validate_output_timestamp_evidence(output_probe: MediaProbe) -> Literal[True]:
    """Require independently parsed, complete finite/monotonic frame evidence."""

    evidence = output_probe.timestamp_evidence
    if evidence is None:
        _fail("output_timestamp_evidence_missing")
    integer_counts = (
        evidence.video_stream_count,
        evidence.audio_stream_count,
        evidence.video_timestamp_count,
        evidence.audio_timestamp_count,
    )
    if any(
        isinstance(value, bool) or not isinstance(value, int) or value < 0
        for value in integer_counts
    ):
        _fail("output_timestamp_evidence_invalid")
    if evidence.video_stream_count != len(output_probe.video_streams) or (
        evidence.audio_stream_count != len(output_probe.audio_streams)
    ):
        _fail("output_timestamp_stream_count_mismatch")
    if evidence.video_timestamp_count < evidence.video_stream_count or (
        evidence.audio_timestamp_count < evidence.audio_stream_count
    ):
        _fail("output_timestamp_evidence_incomplete")
    if evidence.timestamps_finite is not True:
        _fail("output_timestamp_not_finite")
    if evidence.timestamps_monotonic is not True:
        _fail("output_timestamp_not_monotonic")
    return True


def validate_output_probe(output_probe: MediaProbe) -> Literal[True]:
    _validate_probe_cardinality(output_probe, prefix="output")
    video = output_probe.video_streams[0]
    if _normalized(video.codec_name) != "h264":
        _fail("output_video_codec_invalid")
    if _normalized(video.pixel_format) != "yuv420p":
        _fail("output_pixel_format_invalid")
    if not _display_orientation_is_normalized(video.display_rotation_degrees):
        _fail("output_orientation_invalid")
    if output_probe.audio_streams and (
        _normalized(output_probe.audio_streams[0].codec_name) != "aac"
    ):
        _fail("output_audio_codec_invalid")
    containers = {_normalized(value) for value in output_probe.container_names}
    if not containers.intersection({"hls", "applehttp"}):
        _fail("output_container_invalid")
    return validate_output_timestamp_evidence(output_probe)


def measure_family_integrity(
    family_root: Path,
    inspection: HlsFamilyInspection,
) -> tuple[HlsMemberIntegrity, ...]:

    playlist_paths = {playlist.relative_path for playlist in inspection.playlists}
    members: list[HlsMemberIntegrity] = []
    for relative_path in sorted((*playlist_paths, *inspection.segments)):
        path = _regular_member_path(family_root, relative_path)
        digest = hashlib.sha256()
        byte_count = 0
        try:
            with path.open("rb") as source:
                while chunk := source.read(1024 * 1024):
                    byte_count += len(chunk)
                    digest.update(chunk)
        except OSError:
            _fail("family_integrity_read_failed")
        if byte_count <= 0:
            _fail("family_member_invalid")
        members.append(
            HlsMemberIntegrity(
                relative_path,
                "playlist" if relative_path in playlist_paths else "segment",
                digest.hexdigest(),
                byte_count,
            )
        )
    return tuple(members)


def _validate_timeout(timeout_seconds: float) -> None:
    if (
        not _finite_positive(timeout_seconds)
        or timeout_seconds > _MAX_TOOL_TIMEOUT_SECONDS
    ):
        _fail("media_tool_timeout_invalid")


def _decode_command(entry_playlist: Path, *, ffmpeg_executable: str) -> tuple[str, ...]:
    return (
        ffmpeg_executable,
        "-hide_banner",
        "-nostdin",
        "-v",
        "error",
        "-xerror",
        "-err_detect",
        "explode",
        "-i",
        str(entry_playlist),
        "-map",
        "0:v:0",
        "-map",
        "0:a:0?",
        "-f",
        "null",
        "-",
    )


def _tool_failure(exc: Exception, *, fallback: str) -> RecordingMediaHlsFailure:
    reason = getattr(exc, "reason_code", None)
    if isinstance(reason, str) and reason in {
        "media_duration_exceeds_probe_budget",
        "media_tool_abort_unconfirmed",
        "media_tool_timeout",
    }:
        return RecordingMediaHlsFailure(reason)
    return RecordingMediaHlsFailure(fallback)


async def validate_hls_vod_family(
    *,
    family: HlsAttemptFamily,
    source_probe: MediaProbe,
    accepted_source_duration_seconds: float,
    runner: RecordingMediaToolRunner,
    ffmpeg_executable: str = "ffmpeg",
    timeout_seconds: float = 3600,
) -> ValidatedHlsFamily:
    """Validate exact output, timeline, terminal decode, and stable integrity."""

    _validate_probe_cardinality(source_probe, prefix="source")
    source_duration_coherent = validate_independent_source_duration(
        accepted_source_duration_seconds=accepted_source_duration_seconds,
        independently_probed_source_duration_seconds=source_probe.duration_seconds,
    )
    _validate_timeout(timeout_seconds)
    inspection_before = inspect_hls_vod_family(family.root)
    try:
        output_probe = await runner.probe(
            family.entry_playlist,
            include_timestamp_evidence=True,
        )
    except Exception as exc:
        raise _tool_failure(exc, fallback="output_probe_failed") from None
    if not isinstance(output_probe, MediaProbe):
        _fail("output_probe_invalid")
    timestamp_profile_before = validate_output_probe(output_probe)
    timeline_duration_before = validate_timeline_durations(
        inspection_before,
        accepted_source_duration_seconds=accepted_source_duration_seconds,
        output_duration_seconds=output_probe.duration_seconds,
    )
    integrity_before = measure_family_integrity(family.root, inspection_before)
    try:
        await runner.run(
            _decode_command(
                family.entry_playlist,
                ffmpeg_executable=ffmpeg_executable,
            ),
            timeout_seconds=timeout_seconds,
        )
    except Exception as exc:
        raise _tool_failure(exc, fallback="full_terminal_decode_failed") from None

    try:
        output_probe_after = await runner.probe(
            family.entry_playlist,
            include_timestamp_evidence=True,
        )
    except Exception as exc:
        raise _tool_failure(exc, fallback="output_probe_failed") from None
    if not isinstance(output_probe_after, MediaProbe):
        _fail("output_probe_invalid")
    timestamp_profile_after = validate_output_probe(output_probe_after)
    inspection_after = inspect_hls_vod_family(family.root)
    timeline_duration_after = validate_timeline_durations(
        inspection_after,
        accepted_source_duration_seconds=accepted_source_duration_seconds,
        output_duration_seconds=output_probe_after.duration_seconds,
    )
    integrity_after = measure_family_integrity(family.root, inspection_after)
    if (
        output_probe != output_probe_after
        or inspection_before != inspection_after
        or integrity_before != integrity_after
    ):
        _fail("family_mutated_during_validation")
    return ValidatedHlsFamily(
        family=family,
        inspection=inspection_after,
        source_duration_seconds=accepted_source_duration_seconds,
        output_duration_seconds=output_probe_after.duration_seconds,
        members=integrity_after,
        output_probe=output_probe_after,
        independently_probed_source_duration_seconds=source_probe.duration_seconds,
        duration_coherent=(
            source_duration_coherent
            and timeline_duration_before
            and timeline_duration_after
        ),
        timeline_coherent=(timestamp_profile_before and timestamp_profile_after),
    )


async def process_recording_media_hls_attempt(
    *,
    source_path: Path,
    workspace_root: Path,
    media_identity: str,
    attempt_identity: str,
    accepted_source_duration_seconds: float,
    runner: RecordingMediaToolRunner,
    ffmpeg_executable: str = "ffmpeg",
    segment_seconds: int = 6,
    timeout_seconds: float = 3600,
) -> RecordingMediaHlsAttemptResult:
    """Produce and validate one immutable Recording Media HLS attempt family."""

    _validate_timeout(timeout_seconds)
    try:
        source_metadata = source_path.lstat()
    except OSError:
        _fail("source_material_unavailable")
    if not stat.S_ISREG(source_metadata.st_mode) or stat.S_ISLNK(
        source_metadata.st_mode
    ):
        _fail("source_material_invalid")
    try:
        source_probe = await runner.probe(
            source_path,
            include_timestamp_evidence=False,
        )
    except Exception as exc:
        raise _tool_failure(exc, fallback="source_probe_failed") from None
    if not isinstance(source_probe, MediaProbe):
        _fail("source_probe_invalid")
    validate_independent_source_duration(
        accepted_source_duration_seconds=accepted_source_duration_seconds,
        independently_probed_source_duration_seconds=source_probe.duration_seconds,
    )

    family = prepare_attempt_family(
        workspace_root,
        media_identity=media_identity,
        attempt_identity=attempt_identity,
    )
    plan = build_hls_command(
        source_path=source_path,
        family=family,
        source_probe=source_probe,
        ffmpeg_executable=ffmpeg_executable,
        segment_seconds=segment_seconds,
    )
    try:
        try:
            await runner.run(plan.command, timeout_seconds=timeout_seconds)
        except Exception as exc:
            raise _tool_failure(exc, fallback="hls_processing_execution_failed") from None
        validation = await validate_hls_vod_family(
            family=family,
            source_probe=source_probe,
            accepted_source_duration_seconds=accepted_source_duration_seconds,
            runner=runner,
            ffmpeg_executable=ffmpeg_executable,
            timeout_seconds=timeout_seconds,
        )
        return RecordingMediaHlsAttemptResult(plan.processing_class, validation)
    except BaseException:
        await asyncio.to_thread(shutil.rmtree, family.root, ignore_errors=True)
        raise
