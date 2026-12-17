"""Pinned, privacy-safe ffmpeg/ffprobe adapter for Recording Media HLS.

The adapter reverifies both binaries before every media operation and never
logs or exposes a command, path, probe payload, stdout, or stderr. Raw process
output remains inside repr-suppressed private values and every public failure
is a bounded reason code.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Mapping, NoReturn, Sequence

from app.services.recording_media_hls import (
    AudioStreamProbe,
    MediaProbe,
    MediaTimestampEvidence,
    RecordingMediaToolRunner,
    VideoStreamProbe,
)


ToolLabel = Literal["ffmpeg", "ffprobe"]

_SAFE_REASON_RE = re.compile(r"^[a-z][a-z0-9_]{2,127}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_VERSION_PIN_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+~:-]{0,127}$")
_DEFAULT_MAX_OUTPUT_BYTES = 1024 * 1024
_DEFAULT_MAX_RUN_TIMEOUT_SECONDS = 6 * 60 * 60
_MAX_CONFIGURED_OUTPUT_BYTES = 8 * 1024 * 1024
_MAX_VERSION_TIMEOUT_SECONDS = 60.0
_MAX_PROBE_TIMEOUT_SECONDS = 15 * 60.0
_MAX_KILL_WAIT_SECONDS = 30.0
_MAX_TIMESTAMP_LINE_BYTES = 4096
_MIN_FRAME_PROBE_TIMEOUT_SECONDS = 90.0
_FRAME_PROBE_SECONDS_PER_MEDIA_SECOND = 0.10


class RecordingMediaToolFailure(RuntimeError):
    """A classified failure that contains no subprocess material."""

    def __init__(self, reason_code: str) -> None:
        if not _SAFE_REASON_RE.fullmatch(reason_code):
            reason_code = "recording_media_tool_failure_unclassified"
        super().__init__(reason_code)
        self.reason_code = reason_code


def _fail(reason_code: str) -> NoReturn:
    raise RecordingMediaToolFailure(reason_code) from None


def _consume_abort_task(task: asyncio.Future[object]) -> None:
    """Retrieve eventual subordinate failures without waiting beyond cleanup's cap."""

    if not task.cancelled():
        task.exception()


def _frame_probe_timeout_seconds(duration_seconds: float | None) -> float:
    """Bound the frame probe by the media's own duration, floored and capped."""

    if (
        duration_seconds is None
        or isinstance(duration_seconds, bool)
        or not isinstance(duration_seconds, (int, float))
        or not math.isfinite(duration_seconds)
        or duration_seconds <= 0
    ):
        return _MIN_FRAME_PROBE_TIMEOUT_SECONDS
    derived = float(duration_seconds) * _FRAME_PROBE_SECONDS_PER_MEDIA_SECOND
    if derived <= _MIN_FRAME_PROBE_TIMEOUT_SECONDS:
        return _MIN_FRAME_PROBE_TIMEOUT_SECONDS
    if derived > _MAX_PROBE_TIMEOUT_SECONDS:
        _fail("media_duration_exceeds_probe_budget")
    return derived


def configuration_line_sha256(configuration_line: str) -> str:
    """Hash one exact, stripped ``configuration:`` identity line."""

    if (
        not isinstance(configuration_line, str)
        or not configuration_line.startswith("configuration:")
        or configuration_line != configuration_line.strip()
        or "\n" in configuration_line
        or "\r" in configuration_line
    ):
        _fail("tool_configuration_line_invalid")
    return hashlib.sha256(configuration_line.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True, repr=False)
class MediaToolIdentityPin:
    expected_version: str
    expected_configuration_sha256: str

    def validate(self) -> None:
        if not isinstance(self.expected_version, str) or not _VERSION_PIN_RE.fullmatch(
            self.expected_version
        ):
            _fail("media_tool_version_pin_invalid")
        if not isinstance(
            self.expected_configuration_sha256,
            str,
        ) or not _SHA256_RE.fullmatch(self.expected_configuration_sha256.lower()):
            _fail("media_tool_configuration_pin_invalid")


@dataclass(frozen=True, slots=True)
class MediaToolLimits:
    version_timeout_seconds: float = 10.0
    probe_timeout_seconds: float = 90.0
    max_run_timeout_seconds: float = _DEFAULT_MAX_RUN_TIMEOUT_SECONDS
    max_stdout_bytes: int = _DEFAULT_MAX_OUTPUT_BYTES
    max_stderr_bytes: int = _DEFAULT_MAX_OUTPUT_BYTES
    kill_wait_seconds: float = 2.0

    def validate(self) -> None:
        timeouts = (
            self.version_timeout_seconds,
            self.probe_timeout_seconds,
            self.max_run_timeout_seconds,
            self.kill_wait_seconds,
        )
        try:
            timeout_invalid = any(
                isinstance(value, bool) or not math.isfinite(value) or value <= 0
                for value in timeouts
            )
        except TypeError:
            _fail("media_tool_limits_invalid")
        if timeout_invalid:
            _fail("media_tool_limits_invalid")
        if (
            self.version_timeout_seconds > _MAX_VERSION_TIMEOUT_SECONDS
            or self.probe_timeout_seconds > _MAX_PROBE_TIMEOUT_SECONDS
            or self.max_run_timeout_seconds > _DEFAULT_MAX_RUN_TIMEOUT_SECONDS
            or self.kill_wait_seconds > _MAX_KILL_WAIT_SECONDS
        ):
            _fail("media_tool_limits_invalid")
        if (
            isinstance(self.max_stdout_bytes, bool)
            or isinstance(self.max_stderr_bytes, bool)
            or not isinstance(self.max_stdout_bytes, int)
            or not isinstance(self.max_stderr_bytes, int)
            or self.max_stdout_bytes < 1
            or self.max_stderr_bytes < 1
            or self.max_stdout_bytes > _MAX_CONFIGURED_OUTPUT_BYTES
            or self.max_stderr_bytes > _MAX_CONFIGURED_OUTPUT_BYTES
        ):
            _fail("media_tool_limits_invalid")


@dataclass(frozen=True, slots=True, repr=False)
class VerifiedMediaToolchain:
    ffmpeg_version: str
    ffprobe_version: str
    ffmpeg_configuration_sha256: str
    ffprobe_configuration_sha256: str


@dataclass(frozen=True, slots=True, repr=False)
class _ExecutionResult:
    return_code: int
    stdout: bytes
    stderr: bytes


class _OutputLimitExceeded(Exception):
    def __init__(self, stream: Literal["stdout", "stderr"]) -> None:
        self.stream = stream


class _TimestampLineExceeded(Exception):
    pass


# ffprobe's compact writer does not emit one flat record per frame. A frame
# that carries side data continues on the same line with the nested section
# appended as further `|`-separated items, and every h264 stream x264 produces
# carries side data on its first frame: x264 writes its own version string as
# an unregistered SEI NAL. Against the real LiveKit source object this is line
# 11 of 3102, and it is the whole reason media processing never ran:
#
#   media_type=video|stream_index=1|pts_time=0.004667|
#   side_datum/h_26_45__user_data_unregistered_sei_message:side_data_type=H.26[45] User Data Unregistered SEI message
#
# The three requested frame fields are all there, well formed, and first. What
# follows belongs to a different section, and how that section is rendered is
# ffprobe's business, not ours: ffmpeg 8 folds the section path into the key,
# older compact writers emit a bare `|side_data` marker instead. So a record is
# read as the frame fields it opens with and reading stops at the first item
# that is not one -- rather than demanding the field set be exactly the three,
# which no frame carrying side data can ever satisfy. Do not "restore" the
# exact-set check; it rejects ffprobe's own normal output.
_FRAME_FIELD_NAME = re.compile(r"[a-z0-9_]+")
_REQUIRED_FRAME_FIELDS = frozenset({"media_type", "stream_index", "pts_time"})


class _TimestampEvidenceAccumulator:
    """Constant-memory accumulator over ffprobe compact frame records."""

    def __init__(self) -> None:
        self._streams: dict[str, set[int]] = {"video": set(), "audio": set()}
        self._timestamp_counts: dict[str, int] = {"video": 0, "audio": 0}
        self._previous: dict[tuple[str, int], float] = {}
        self._finite = True
        self._monotonic = True

    def add_line(self, raw_line: bytes) -> None:
        try:
            line = raw_line.decode("utf-8", errors="strict")
        except UnicodeDecodeError:
            _fail("ffprobe_timestamp_payload_invalid")
        if not line or line != line.strip():
            _fail("ffprobe_timestamp_payload_invalid")
        fields: dict[str, str] = {}
        for item in line.split("|"):
            key, separator, value = item.partition("=")
            if not separator:
                # A bare marker: the frame's own fields have ended and a
                # nested section has begun.
                break
            if not key:
                _fail("ffprobe_timestamp_payload_invalid")
            if not _FRAME_FIELD_NAME.fullmatch(key):
                # A section-path key, for the same reason.
                break
            if not value or key in fields:
                _fail("ffprobe_timestamp_payload_invalid")
            fields[key] = value
        if not _REQUIRED_FRAME_FIELDS.issubset(fields):
            _fail("ffprobe_timestamp_payload_invalid")

        media_type = fields["media_type"]
        if media_type not in self._streams:
            return
        try:
            stream_index = int(fields["stream_index"])
        except ValueError:
            _fail("ffprobe_timestamp_payload_invalid")
        if stream_index < 0:
            _fail("ffprobe_timestamp_payload_invalid")

        self._streams[media_type].add(stream_index)
        self._timestamp_counts[media_type] += 1
        try:
            timestamp = float(fields["pts_time"])
        except ValueError:
            self._finite = False
            self._monotonic = False
            return
        if not math.isfinite(timestamp):
            self._finite = False
            self._monotonic = False
            return
        stream_key = (media_type, stream_index)
        previous = self._previous.get(stream_key)
        if previous is not None and timestamp < previous:
            self._monotonic = False
        self._previous[stream_key] = timestamp

    def result(self) -> MediaTimestampEvidence:
        return MediaTimestampEvidence(
            video_stream_count=len(self._streams["video"]),
            audio_stream_count=len(self._streams["audio"]),
            video_timestamp_count=self._timestamp_counts["video"],
            audio_timestamp_count=self._timestamp_counts["audio"],
            timestamps_finite=self._finite,
            timestamps_monotonic=self._monotonic,
        )


async def _read_bounded(
    stream: asyncio.StreamReader | None,
    *,
    maximum_bytes: int,
    label: Literal["stdout", "stderr"],
) -> bytes:
    if stream is None:
        _fail("media_tool_pipe_unavailable")
    chunks: list[bytes] = []
    total = 0
    while chunk := await stream.read(min(64 * 1024, maximum_bytes + 1)):
        total += len(chunk)
        if total > maximum_bytes:
            raise _OutputLimitExceeded(label)
        chunks.append(chunk)
    return b"".join(chunks)


async def _read_timestamp_evidence(
    stream: asyncio.StreamReader | None,
) -> MediaTimestampEvidence:
    if stream is None:
        _fail("media_tool_pipe_unavailable")
    accumulator = _TimestampEvidenceAccumulator()
    pending = b""
    while chunk := await stream.read(64 * 1024):
        pending += chunk
        lines = pending.split(b"\n")
        pending = lines.pop()
        for raw_line in lines:
            if raw_line.endswith(b"\r"):
                raw_line = raw_line[:-1]
            if len(raw_line) > _MAX_TIMESTAMP_LINE_BYTES:
                raise _TimestampLineExceeded
            if raw_line:
                accumulator.add_line(raw_line)
        if len(pending) > _MAX_TIMESTAMP_LINE_BYTES:
            raise _TimestampLineExceeded
    if pending:
        if pending.endswith(b"\r"):
            pending = pending[:-1]
        if len(pending) > _MAX_TIMESTAMP_LINE_BYTES:
            raise _TimestampLineExceeded
        if pending:
            accumulator.add_line(pending)
    return accumulator.result()


class PinnedRecordingMediaToolRunner(RecordingMediaToolRunner):
    """Concrete ffmpeg/ffprobe runner with exact executable build pins."""

    def __init__(
        self,
        *,
        ffmpeg_executable: str,
        ffprobe_executable: str,
        ffmpeg_pin: MediaToolIdentityPin,
        ffprobe_pin: MediaToolIdentityPin,
        limits: MediaToolLimits | None = None,
    ) -> None:
        if (
            not isinstance(ffmpeg_executable, str)
            or not ffmpeg_executable.strip()
            or ffmpeg_executable != ffmpeg_executable.strip()
            or "\x00" in ffmpeg_executable
            or "\n" in ffmpeg_executable
            or "\r" in ffmpeg_executable
        ):
            _fail("ffmpeg_executable_invalid")
        if (
            not isinstance(ffprobe_executable, str)
            or not ffprobe_executable.strip()
            or ffprobe_executable != ffprobe_executable.strip()
            or "\x00" in ffprobe_executable
            or "\n" in ffprobe_executable
            or "\r" in ffprobe_executable
        ):
            _fail("ffprobe_executable_invalid")
        ffmpeg_pin.validate()
        ffprobe_pin.validate()
        resolved_limits = limits or MediaToolLimits()
        resolved_limits.validate()
        self._ffmpeg_executable = ffmpeg_executable
        self._ffprobe_executable = ffprobe_executable
        self._ffmpeg_pin = ffmpeg_pin
        self._ffprobe_pin = ffprobe_pin
        self._limits = resolved_limits
        self._verification_lock = asyncio.Lock()

    @property
    def ffmpeg_executable(self) -> str:
        return self._ffmpeg_executable

    @property
    def ffprobe_executable(self) -> str:
        return self._ffprobe_executable

    async def verify_toolchain(self) -> VerifiedMediaToolchain:
        """Reverify both exact tool identities before each media operation."""

        async with self._verification_lock:
            ffmpeg_identity = await self._verify_identity(
                "ffmpeg",
                self._ffmpeg_executable,
                self._ffmpeg_pin,
            )
            ffprobe_identity = await self._verify_identity(
                "ffprobe",
                self._ffprobe_executable,
                self._ffprobe_pin,
            )
            return VerifiedMediaToolchain(
                ffmpeg_version=ffmpeg_identity[0],
                ffprobe_version=ffprobe_identity[0],
                ffmpeg_configuration_sha256=ffmpeg_identity[1],
                ffprobe_configuration_sha256=ffprobe_identity[1],
            )

    async def probe(
        self,
        target: Path,
        *,
        include_timestamp_evidence: bool = False,
    ) -> MediaProbe:
        await self.verify_toolchain()
        result = await self._execute(
            (
                self._ffprobe_executable,
                "-v",
                "error",
                "-show_entries",
                (
                    "format=duration,format_name:"
                    "stream=codec_type,codec_name,pix_fmt:"
                    "stream_tags=rotate:stream_side_data=rotation"
                ),
                "-of",
                "json",
                str(target),
            ),
            timeout_seconds=self._limits.probe_timeout_seconds,
        )
        if result.return_code != 0:
            _fail("ffprobe_probe_failed")
        media_probe = self._parse_probe(result.stdout)
        timestamp_evidence: MediaTimestampEvidence | None = None
        if include_timestamp_evidence:
            timestamp_evidence = await self._probe_timestamps(
                target,
                timeout_seconds=_frame_probe_timeout_seconds(
                    media_probe.duration_seconds
                ),
            )
        return MediaProbe(
            duration_seconds=media_probe.duration_seconds,
            video_streams=media_probe.video_streams,
            audio_streams=media_probe.audio_streams,
            container_names=media_probe.container_names,
            timestamp_evidence=timestamp_evidence,
        )

    async def run(
        self,
        command: Sequence[str],
        *,
        timeout_seconds: float,
    ) -> None:
        normalized_command = self._validate_ffmpeg_command(command)
        self._validate_run_timeout(timeout_seconds)
        await self.verify_toolchain()
        result = await self._execute(
            normalized_command,
            timeout_seconds=timeout_seconds,
        )
        if result.return_code != 0:
            _fail("ffmpeg_command_failed")

    async def _probe_timestamps(
        self,
        target: Path,
        *,
        timeout_seconds: float,
    ) -> MediaTimestampEvidence:
        return await self._execute_timestamp_probe(
            (
                self._ffprobe_executable,
                "-v",
                "error",
                "-threads:v",
                "2",
                "-show_frames",
                "-show_entries",
                "frame=media_type,stream_index,pts_time",
                "-of",
                "compact=p=0:nk=0",
                str(target),
            ),
            timeout_seconds=timeout_seconds,
        )

    async def _verify_identity(
        self,
        label: ToolLabel,
        executable: str,
        pin: MediaToolIdentityPin,
    ) -> tuple[str, str]:
        result = await self._execute(
            (executable, "-version"),
            timeout_seconds=self._limits.version_timeout_seconds,
        )
        if result.return_code != 0:
            _fail(f"{label}_verification_failed")
        try:
            combined_output = b"\n".join(
                part for part in (result.stdout, result.stderr) if part
            )
            output = combined_output.decode(
                "utf-8",
                errors="strict",
            )
        except UnicodeDecodeError:
            _fail(f"{label}_identity_invalid")
        lines = output.splitlines()
        version_pattern = re.compile(rf"^{label} version ([^\s]+)(?:\s|$)")
        version_match = version_pattern.match(lines[0]) if lines else None
        configuration_lines = [
            line for line in lines if line.startswith("configuration:")
        ]
        if version_match is None or len(configuration_lines) != 1:
            _fail(f"{label}_identity_invalid")
        version = version_match.group(1)
        configuration_hash = configuration_line_sha256(configuration_lines[0])
        if not hmac.compare_digest(version, pin.expected_version):
            _fail(f"{label}_version_mismatch")
        if not hmac.compare_digest(
            configuration_hash,
            pin.expected_configuration_sha256.lower(),
        ):
            _fail(f"{label}_configuration_mismatch")
        return version, configuration_hash

    async def _execute(
        self,
        command: tuple[str, ...],
        *,
        timeout_seconds: float,
    ) -> _ExecutionResult:
        try:
            process = await asyncio.create_subprocess_exec(
                *command,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except FileNotFoundError:
            _fail("media_tool_executable_unavailable")
        except (OSError, ValueError):
            _fail("media_tool_spawn_failed")

        stdout_task = asyncio.create_task(
            _read_bounded(
                process.stdout,
                maximum_bytes=self._limits.max_stdout_bytes,
                label="stdout",
            )
        )
        stderr_task = asyncio.create_task(
            _read_bounded(
                process.stderr,
                maximum_bytes=self._limits.max_stderr_bytes,
                label="stderr",
            )
        )
        wait_task = asyncio.create_task(process.wait())
        tasks = (stdout_task, stderr_task, wait_task)
        communication = asyncio.gather(*tasks)
        communication.add_done_callback(_consume_abort_task)
        try:
            stdout, stderr, return_code = await asyncio.wait_for(
                communication,
                timeout=timeout_seconds,
            )
        except asyncio.CancelledError as cancellation:
            try:
                await self._abort(process, tasks)
            except RecordingMediaToolFailure as abort_failure:
                # Preserve cancellation so worker shutdown cannot resume polling.
                # A claim timeout still classifies this as reconciliation.
                raise cancellation from abort_failure
            await asyncio.gather(communication, return_exceptions=True)
            raise
        except TimeoutError:
            await self._abort(process, tasks)
            _fail("media_tool_timeout")
        except _OutputLimitExceeded as exc:
            await self._abort(process, tasks)
            _fail(f"media_tool_{exc.stream}_limit_exceeded")
        except RecordingMediaToolFailure:
            await self._abort(process, tasks)
            raise
        except Exception:
            await self._abort(process, tasks)
            _fail("media_tool_communication_failed")
        return _ExecutionResult(int(return_code), stdout, stderr)

    async def _execute_timestamp_probe(
        self,
        command: tuple[str, ...],
        *,
        timeout_seconds: float,
    ) -> MediaTimestampEvidence:
        try:
            process = await asyncio.create_subprocess_exec(
                *command,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except FileNotFoundError:
            _fail("media_tool_executable_unavailable")
        except (OSError, ValueError):
            _fail("media_tool_spawn_failed")

        stdout_task = asyncio.create_task(_read_timestamp_evidence(process.stdout))
        stderr_task = asyncio.create_task(
            _read_bounded(
                process.stderr,
                maximum_bytes=self._limits.max_stderr_bytes,
                label="stderr",
            )
        )
        wait_task = asyncio.create_task(process.wait())
        tasks = (stdout_task, stderr_task, wait_task)
        communication = asyncio.gather(*tasks)
        communication.add_done_callback(_consume_abort_task)
        try:
            evidence, _, return_code = await asyncio.wait_for(
                communication,
                timeout=timeout_seconds,
            )
        except asyncio.CancelledError as cancellation:
            try:
                await self._abort(process, tasks)
            except RecordingMediaToolFailure as abort_failure:
                raise cancellation from abort_failure
            await asyncio.gather(communication, return_exceptions=True)
            raise
        except TimeoutError:
            await self._abort(process, tasks)
            _fail("media_tool_timeout")
        except _OutputLimitExceeded as exc:
            await self._abort(process, tasks)
            _fail(f"media_tool_{exc.stream}_limit_exceeded")
        except _TimestampLineExceeded:
            await self._abort(process, tasks)
            _fail("ffprobe_timestamp_payload_invalid")
        except RecordingMediaToolFailure:
            await self._abort(process, tasks)
            raise
        except Exception:
            await self._abort(process, tasks)
            _fail("media_tool_communication_failed")
        if int(return_code) != 0:
            _fail("ffprobe_timestamp_probe_failed")
        if not isinstance(evidence, MediaTimestampEvidence):
            _fail("ffprobe_timestamp_payload_invalid")
        return evidence

    async def _abort(
        self,
        process: asyncio.subprocess.Process,
        tasks: Sequence[asyncio.Task[object]],
    ) -> None:
        loop = asyncio.get_running_loop()
        cleanup_deadline = loop.time() + self._limits.kill_wait_seconds
        cleanup_tasks = list(tasks)
        try:
            if process.returncode is None:
                try:
                    process.kill()
                except (ProcessLookupError, OSError):
                    pass
                reaper = asyncio.create_task(process.wait())
                cleanup_tasks.append(reaper)
                # wait_for also waits for cancellation acknowledgement. A stuck
                # waiter must not turn the existing kill budget into no bound.
                await asyncio.wait(
                    (reaper,), timeout=max(0.0, cleanup_deadline - loop.time())
                )
            for task in tasks:
                if not task.done():
                    task.cancel()
            if tasks:
                await asyncio.wait(
                    tasks, timeout=max(0.0, cleanup_deadline - loop.time())
                )
            if process.returncode is None or any(
                not task.done() for task in cleanup_tasks
            ):
                _fail("media_tool_abort_unconfirmed")
        finally:
            for task in cleanup_tasks:
                if not task.done():
                    task.cancel()
                task.add_done_callback(_consume_abort_task)

    def _validate_ffmpeg_command(self, command: Sequence[str]) -> tuple[str, ...]:
        if (
            isinstance(command, (str, bytes))
            or not command
            or any(
                not isinstance(argument, str)
                or not argument
                or "\x00" in argument
                or "\n" in argument
                or "\r" in argument
                for argument in command
            )
        ):
            _fail("ffmpeg_command_invalid")
        normalized = tuple(command)
        if normalized[0] != self._ffmpeg_executable:
            _fail("ffmpeg_command_unpinned")
        return normalized

    def _validate_run_timeout(self, timeout_seconds: float) -> None:
        try:
            invalid = (
                isinstance(timeout_seconds, bool)
                or not math.isfinite(timeout_seconds)
                or timeout_seconds <= 0
                or timeout_seconds > self._limits.max_run_timeout_seconds
            )
        except TypeError:
            _fail("media_tool_timeout_invalid")
        if invalid:
            _fail("media_tool_timeout_invalid")

    @staticmethod
    def _parse_probe(raw_output: bytes) -> MediaProbe:
        try:
            payload = json.loads(raw_output.decode("utf-8", errors="strict"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            _fail("ffprobe_payload_invalid")
        if not isinstance(payload, Mapping):
            _fail("ffprobe_payload_invalid")
        raw_format = payload.get("format")
        raw_streams = payload.get("streams")
        if not isinstance(raw_format, Mapping) or not isinstance(raw_streams, list):
            _fail("ffprobe_payload_invalid")
        raw_duration = raw_format.get("duration")
        if isinstance(raw_duration, bool):
            _fail("ffprobe_payload_invalid")
        try:
            duration_seconds = float(raw_duration)
        except (TypeError, ValueError):
            _fail("ffprobe_payload_invalid")
        if not math.isfinite(duration_seconds) or duration_seconds <= 0:
            _fail("ffprobe_payload_invalid")

        raw_container_names = raw_format.get("format_name")
        if not isinstance(raw_container_names, str) or not raw_container_names.strip():
            _fail("ffprobe_payload_invalid")
        container_names = tuple(
            name.strip() for name in raw_container_names.split(",") if name.strip()
        )
        if not container_names:
            _fail("ffprobe_payload_invalid")

        video_streams: list[VideoStreamProbe] = []
        audio_streams: list[AudioStreamProbe] = []
        for raw_stream in raw_streams:
            if not isinstance(raw_stream, Mapping):
                _fail("ffprobe_payload_invalid")
            codec_type = raw_stream.get("codec_type")
            codec_name = raw_stream.get("codec_name")
            if codec_name is not None and not isinstance(codec_name, str):
                _fail("ffprobe_payload_invalid")
            if codec_type == "video":
                pixel_format = raw_stream.get("pix_fmt")
                if pixel_format is not None and not isinstance(pixel_format, str):
                    _fail("ffprobe_payload_invalid")
                video_streams.append(
                    VideoStreamProbe(
                        codec_name,
                        pixel_format,
                        PinnedRecordingMediaToolRunner._parse_display_rotation(
                            raw_stream
                        ),
                    )
                )
            elif codec_type == "audio":
                audio_streams.append(AudioStreamProbe(codec_name))
            elif not isinstance(codec_type, str):
                _fail("ffprobe_payload_invalid")

        return MediaProbe(
            duration_seconds=duration_seconds,
            video_streams=tuple(video_streams),
            audio_streams=tuple(audio_streams),
            container_names=container_names,
        )

    @staticmethod
    def _parse_display_rotation(raw_stream: Mapping[object, object]) -> float:
        rotations: list[float] = []
        raw_side_data = raw_stream.get("side_data_list")
        if raw_side_data is not None:
            if not isinstance(raw_side_data, list):
                _fail("ffprobe_payload_invalid")
            for raw_side_datum in raw_side_data:
                if not isinstance(raw_side_datum, Mapping):
                    _fail("ffprobe_payload_invalid")
                if "rotation" in raw_side_datum:
                    rotations.append(
                        PinnedRecordingMediaToolRunner._normalize_rotation(
                            raw_side_datum["rotation"]
                        )
                    )
        if rotations:
            if any(rotation != rotations[0] for rotation in rotations[1:]):
                _fail("ffprobe_payload_invalid")
            return rotations[0]

        raw_tags = raw_stream.get("tags")
        if raw_tags is None:
            return 0.0
        if not isinstance(raw_tags, Mapping):
            _fail("ffprobe_payload_invalid")
        if "rotate" not in raw_tags:
            return 0.0
        return PinnedRecordingMediaToolRunner._normalize_rotation(raw_tags["rotate"])

    @staticmethod
    def _normalize_rotation(raw_rotation: object) -> float:
        if isinstance(raw_rotation, bool):
            _fail("ffprobe_payload_invalid")
        try:
            rotation = float(raw_rotation)
        except (TypeError, ValueError):
            _fail("ffprobe_payload_invalid")
        if not math.isfinite(rotation):
            _fail("ffprobe_payload_invalid")
        normalized = rotation % 360.0
        return 0.0 if math.isclose(normalized, 0.0, abs_tol=1e-6) else normalized
