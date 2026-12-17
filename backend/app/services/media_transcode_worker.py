from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import os
import re
import shutil
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from dataclasses import dataclass
from pathlib import Path
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

from ..config import settings
from ..observability import log_buffer
from ..repositories import media_assets as media_assets_repo
from ..repositories import media_pipeline_events as media_pipeline_events_repo
from ..services import storage_service
from ..utils import media_paths

logger = logging.getLogger(__name__)
_REPO_ROOT = Path(__file__).resolve().parents[3]
_DEFAULT_LOCAL_SOURCE_ROOT = (
    _REPO_ROOT / "canonical_projection_export_v2_clean" / "media"
)


class SourceNotReadyError(RuntimeError):
    """Raised when the source object is not yet available."""


class AudioProbeError(RuntimeError):
    """Raised when audio stream inspection cannot establish a valid contract."""


class UnsupportedAudioSourceError(RuntimeError):
    """Raised when an audio source fails deterministic preflight validation."""


class TeacherPresenceBackgroundTooSmallError(RuntimeError):
    """Raised when a teacher presence background source is below 1280x720."""


class SubprocessTimeoutError(RuntimeError):
    """Raised when a bounded media subprocess exceeds its safety timeout."""


class MediaTranscodeTimeoutError(RuntimeError):
    """Raised when media transcoding exceeds its bounded safety timeout."""


class FinalizeVerificationTransientError(RuntimeError):
    """Raised when finalize verification fails due to transient storage inspection."""


class SpecialOfferVideoTerminalError(RuntimeError):
    """A special offer video that must fail without retry (length, frames, moderation)."""

    def __init__(self, failure_reason: str, message: str | None = None) -> None:
        super().__init__(message or failure_reason)
        self.failure_reason = failure_reason


class SpecialOfferVideoModerationDeferredError(RuntimeError):
    """The moderation provider could not judge the frames; retry later, publish nothing."""


_worker_task: asyncio.Task[None] | None = None
_logged_missing_source_assets: set[str] = set()
_verification_mode: bool = False
_worker_run_started_at: float | None = None
_DOWNLOAD_CHUNK_TIMEOUT_SECONDS = 5.0
_FFMPEG_TIMEOUT_SECONDS = 180.0
_FFMPEG_HLS_MIN_TIMEOUT_SECONDS = 300.0
_FFMPEG_HLS_MAX_TIMEOUT_SECONDS = 1800.0
_FFMPEG_HLS_FALLBACK_TIMEOUT_SECONDS = 900.0
_FFMPEG_HLS_DURATION_TIMEOUT_FACTOR = 0.5
_FFMPEG_HLS_ENCODE_SECONDS_PER_SOURCE_SECOND = 4.0
_FFMPEG_HLS_REFERENCE_PIXEL_COUNT = 1280 * 720
_FFMPEG_HLS_SHARED_CPU_FACTOR = 1.5
_FFPROBE_TIMEOUT_SECONDS = 30.0
_TEACHER_PRESENCE_BACKGROUND_MIN_WIDTH = 1280
_TEACHER_PRESENCE_BACKGROUND_MIN_HEIGHT = 720
_TEACHER_PRESENCE_BACKGROUND_FILTER = (
    "crop='min(iw,ih*16/9)':'min(ih,iw*9/16)',scale=1920:1080"
)
_STARTUP_DB_TIMEOUT_SECONDS = 15.0
_READ_CHUNK_SIZE = 1024 * 1024
_FINALIZE_VERIFY_INSPECTION_MAX_ATTEMPTS = 3
_FINALIZE_VERIFY_INSPECTION_BACKOFF_SECONDS = (0.25, 0.5)
_SUPPORTED_PCM_AUDIO_SOURCE_CODECS = frozenset({"pcm_s16le"})
_SUPPORTED_AUDIO_SOURCE_CODECS = frozenset(
    {"aac", "alac", "mp3"} | _SUPPORTED_PCM_AUDIO_SOURCE_CODECS
)
_AUDIO_OUTPUT_SAMPLE_RATE = 44100
_AUDIO_OUTPUT_CHANNELS = 2
_AUDIO_OUTPUT_BITRATE = "192k"
_AUDIO_OUTPUT_BITRATE_BITS_PER_SECOND = 192_000
_AUDIO_SOURCE_MIN_DURATION_SECONDS = 0.05
_AUDIO_SOURCE_MAX_DURATION_SECONDS = 8 * 60 * 60
_AUDIO_SOURCE_MIN_SAMPLE_RATE = 8_000
_AUDIO_SOURCE_MAX_SAMPLE_RATE = 192_000
_PCM_AUDIO_SOURCE_MAX_SAMPLE_RATE = 96_000
_AUDIO_SOURCE_MAX_CHANNELS = 8
_PCM_AUDIO_SOURCE_MAX_CHANNELS = 2
_AUDIO_TRANSCODE_MIN_TEMP_FREE_BYTES = 256 * 1024 * 1024
_AUDIO_TRANSCODE_TEMP_FREE_MULTIPLIER = 2
_FFMPEG_AUDIO_MIN_TIMEOUT_SECONDS = _FFMPEG_TIMEOUT_SECONDS
_FFMPEG_AUDIO_MAX_TIMEOUT_SECONDS = 1800.0
_FFMPEG_AUDIO_DURATION_TIMEOUT_FACTOR = 0.10
_HLS_PLAYLIST_CONTENT_TYPE = "application/vnd.apple.mpegurl"
_HLS_SEGMENT_CONTENT_TYPE = "video/mp2t"
_DURATION_RE = re.compile(
    r"Duration:\s*(?P<hours>\d+):(?P<minutes>\d+):(?P<seconds>\d+(?:\.\d+)?)"
)
_FFMPEG_VIDEO_STREAM_RE = re.compile(
    r"Stream\s+#\S+:\s+Video:\s+(?P<codec>[^,\s]+).*?,\s+"
    r"(?P<pix_fmt>[a-z0-9_]+)(?:\([^)]*\))?.*?,\s+"
    r"(?P<width>\d+)x(?P<height>\d+)",
    re.IGNORECASE,
)
_FFMPEG_AUDIO_STREAM_RE = re.compile(
    r"Stream\s+#\S+:\s+Audio:\s+(?P<codec>[^,\s]+)",
    re.IGNORECASE,
)
_FFMPEG_ROTATION_RE = re.compile(
    r"rotation\s+of\s+(?P<rotation>-?\d+(?:\.\d+)?)\s+degrees",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class AudioProbeInfo:
    codec: str
    duration_seconds: float
    sample_rate: int
    channels: int
    audio_stream_count: int
    video_stream_count: int
    cover_art_video_stream_count: int


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _pipeline_event_metadata(asset: dict, **extra: Any) -> dict[str, Any]:
    metadata: dict[str, Any] = {
        "media_type": str(asset.get("media_type") or "").strip().lower(),
        "purpose": str(asset.get("purpose") or "").strip().lower(),
        "ingest_format": str(asset.get("ingest_format") or "").strip().lower(),
    }
    metadata.update(
        {
            key: value
            for key, value in extra.items()
            if value is not None
        }
    )
    return metadata


def _media_latency_trace(asset: dict, boundary: str, **fields: Any) -> None:
    media_id = str(asset.get("id") or "").strip()
    if not media_id:
        return
    logger.info(
        "MEDIA_LATENCY_TRACE boundary=%s media_asset_id=%s lesson_media_id=%s upload_session_id=%s",
        boundary,
        media_id,
        fields.get("lesson_media_id"),
        media_id,
        extra={
            "event": "MEDIA_LATENCY_TRACE",
            "boundary": boundary,
            "media_asset_id": media_id,
            "upload_session_id": media_id,
            "media_type": str(asset.get("media_type") or "").strip().lower(),
            "purpose": str(asset.get("purpose") or "").strip().lower(),
            "asset_state": str(asset.get("state") or "").strip().lower(),
            "processing_attempts": int(asset.get("processing_attempts") or 0),
            **fields,
        },
    )


def _video_hls_contract_failure_kwargs(
    asset: dict,
    exc: BaseException,
) -> dict[str, str] | None:
    media_type = str(asset.get("media_type") or "").strip().lower()
    purpose = str(asset.get("purpose") or "").strip().lower()
    if (
        purpose
        not in {"lesson_media", "lesson_exercise_media", "teacher_identity_media"}
        or media_type != "video"
    ):
        return None
    message = str(exc).strip().lower()
    if not any(
        marker in message
        for marker in (
            "hls",
            "segment",
            "unsupported lesson video source format",
            "video requires hls playback",
        )
    ):
        return None
    return {
        "error_message": media_assets_repo.VIDEO_UNSUPPORTED_MEDIA_CONTRACT_DETAIL,
        "failure_reason": media_assets_repo.VIDEO_UNSUPPORTED_MEDIA_CONTRACT_REASON,
    }


async def _record_pipeline_event(
    asset: dict,
    *,
    event_type: str,
    pipeline_stage: str,
    asset_state: str | None = None,
    attempt_number: int | None = None,
    next_retry_at: datetime | None = None,
    failure_reason: str | None = None,
    emitted_by: str = "worker",
    severity: str = "info",
    metadata: dict[str, Any] | None = None,
) -> None:
    media_id = str(asset.get("id") or "").strip()
    if not media_id:
        return
    resolved_attempt = (
        attempt_number
        if attempt_number is not None
        else int(asset.get("processing_attempts") or 0)
    )
    await media_pipeline_events_repo.record_media_pipeline_event_safely(
        media_asset_id=media_id,
        event_type=event_type,
        pipeline_stage=pipeline_stage,
        asset_state=asset_state
        or str(asset.get("state") or "").strip().lower()
        or None,
        attempt_number=resolved_attempt,
        next_retry_at=next_retry_at,
        failure_reason=failure_reason,
        emitted_by=emitted_by,
        severity=severity,
        metadata=metadata or _pipeline_event_metadata(asset),
    )


def _enabled() -> bool:
    return settings.mcp_workers_enabled


def _env_worker_enabled() -> bool:
    return os.environ.get("RUN_MEDIA_WORKER", "").strip().lower() in {
        "1",
        "true",
        "yes",
        "y",
        "on",
    }


def _enablement_state() -> dict[str, bool]:
    enabled_by_mcp_mode = _enabled()
    enabled_by_env = _env_worker_enabled()
    return {
        "enabled_by_mcp_mode": enabled_by_mcp_mode,
        "enabled_by_env": enabled_by_env,
        "enabled_by_config": enabled_by_mcp_mode,
        "final_state": enabled_by_mcp_mode or enabled_by_env,
    }


def _truncate(message: str, limit: int = 500) -> str:
    if len(message) <= limit:
        return message
    return message[: limit - 3] + "..."


def _configured_local_source_root() -> Path | None:
    raw = os.environ.get("MEDIA_LOCAL_SOURCE_ROOT")
    if raw:
        root = Path(raw).expanduser().resolve(strict=False)
        return root if root.is_dir() else None
    if (
        str(settings.mcp_mode).strip().lower() == "local"
        and _DEFAULT_LOCAL_SOURCE_ROOT.is_dir()
    ):
        return _DEFAULT_LOCAL_SOURCE_ROOT
    return None


def _hash_file(path: Path) -> tuple[int, str]:
    hasher = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(_READ_CHUNK_SIZE)
            if not chunk:
                break
            size += len(chunk)
            hasher.update(chunk)
    return size, hasher.hexdigest()


def _resolve_local_projection_source_file(asset: dict) -> Path | None:
    root = _configured_local_source_root()
    if root is None:
        return None

    media_id = str(asset.get("id") or "").strip()
    ingest_format = str(asset.get("ingest_format") or "").strip().lower().lstrip(".")
    if not media_id or not ingest_format:
        return None

    candidate = (root / f"{media_id}.{ingest_format}").resolve(strict=False)
    try:
        common = os.path.commonpath(
            [
                os.path.normcase(str(root)),
                os.path.normcase(str(candidate)),
            ]
        )
    except ValueError:
        return None
    if common != os.path.normcase(str(root)) or not candidate.is_file():
        return None

    expected_size = asset.get("file_size")
    expected_hash = str(asset.get("content_hash") or "").strip().lower()
    expected_algorithm = str(asset.get("content_hash_algorithm") or "").strip().lower()
    if expected_size is None and not expected_hash:
        logger.warning(
            "Local projection source found without DB identity fields media_id=%s path=%s",
            media_id,
            candidate,
        )
        return candidate

    actual_size, actual_hash = _hash_file(candidate)
    if expected_size is not None and actual_size != int(expected_size):
        raise storage_service.StorageServiceError(
            f"Local projection source size mismatch for media {media_id}"
        )
    if expected_hash:
        if expected_algorithm != "sha256":
            raise storage_service.StorageServiceError(
                f"Local projection source hash algorithm is not sha256 for media {media_id}"
            )
        if actual_hash != expected_hash:
            raise storage_service.StorageServiceError(
                f"Local projection source hash mismatch for media {media_id}"
            )
    return candidate


async def _copy_local_source_to_file(source: Path, destination: Path) -> None:
    logger.info(
        "Local source copy started source=%s destination=%s", source, destination
    )
    bytes_written = 0
    with source.open("rb") as source_handle, destination.open(
        "wb"
    ) as destination_handle:
        while True:
            chunk = await asyncio.to_thread(source_handle.read, _READ_CHUNK_SIZE)
            if not chunk:
                break
            bytes_written += len(chunk)
            await asyncio.to_thread(destination_handle.write, chunk)
            logger.info(
                "Local source copy chunk source=%s destination=%s bytes_received=%s total_bytes=%s",
                source,
                destination,
                len(chunk),
                bytes_written,
            )

    if not destination.exists() or destination.stat().st_size <= 0:
        raise storage_service.StorageServiceError(
            f"Local source copy produced no readable bytes: {destination}"
        )
    logger.info(
        "Local source copy completed source=%s destination=%s bytes=%s",
        source,
        destination,
        destination.stat().st_size,
    )


def _local_storage_enabled() -> bool:
    return str(settings.mcp_mode).strip().lower() == "local"


def _local_storage_object_path(bucket: str | None, object_path: str) -> Path:
    normalized_path = str(object_path or "").strip().lstrip("/\\")
    if not normalized_path:
        raise storage_service.StorageServiceError("Local storage object path is empty")

    normalized_bucket = str(bucket or "").strip().strip("/\\")
    root = Path(settings.media_root).expanduser().resolve(strict=False)
    candidate = (
        root / normalized_bucket / Path(normalized_path)
        if normalized_bucket
        else root / Path(normalized_path)
    ).resolve(strict=False)
    try:
        common = os.path.commonpath(
            [
                os.path.normcase(str(root)),
                os.path.normcase(str(candidate)),
            ]
        )
    except ValueError as exc:
        raise storage_service.StorageServiceError(
            "Local storage object path escapes media root"
        ) from exc
    if common != os.path.normcase(str(root)):
        raise storage_service.StorageServiceError(
            "Local storage object path escapes media root"
        )
    return candidate


def _local_storage_object_exists(bucket: str | None, object_path: str) -> bool:
    if not _local_storage_enabled():
        return False
    try:
        candidate = _local_storage_object_path(bucket, object_path)
    except storage_service.StorageServiceError:
        return False
    return candidate.is_file() and candidate.stat().st_size > 0


async def _write_local_storage_object(
    *,
    bucket: str | None,
    object_path: str,
    source: Path,
    upsert: bool,
) -> None:
    if not _local_storage_enabled():
        raise storage_service.StorageServiceError(
            "Local derived storage fallback is unavailable outside local mode"
        )
    if not source.is_file() or source.stat().st_size <= 0:
        raise storage_service.StorageServiceError(
            f"Local derived storage source is missing or empty: {source}"
        )

    target = _local_storage_object_path(bucket, object_path)
    source_size, source_hash = await asyncio.to_thread(_hash_file, source)
    if target.exists():
        target_size, target_hash = await asyncio.to_thread(_hash_file, target)
        if target_size == source_size and target_hash == source_hash:
            logger.info(
                "Local derived object already present bucket=%s path=%s file=%s bytes=%s",
                bucket,
                object_path,
                target,
                target_size,
            )
            return
        if not upsert:
            raise storage_service.StorageServiceError(
                f"Local derived object already exists with different bytes: {target}"
            )

    target.parent.mkdir(parents=True, exist_ok=True)
    temp_file: Path | None = None
    bytes_written = 0
    try:
        with tempfile.NamedTemporaryFile(
            "wb",
            dir=target.parent,
            prefix=f".{target.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temp_file = Path(handle.name)
            with source.open("rb") as source_handle:
                while True:
                    chunk = await asyncio.to_thread(
                        source_handle.read, _READ_CHUNK_SIZE
                    )
                    if not chunk:
                        break
                    bytes_written += len(chunk)
                    await asyncio.to_thread(handle.write, chunk)
                    logger.info(
                        "Local derived object write chunk bucket=%s path=%s bytes_received=%s total_bytes=%s",
                        bucket,
                        object_path,
                        len(chunk),
                        bytes_written,
                    )
            await asyncio.to_thread(handle.flush)

        os.replace(temp_file, target)
        temp_file = None
    finally:
        if temp_file is not None and temp_file.exists():
            temp_file.unlink(missing_ok=True)

    if not target.is_file() or target.stat().st_size != source_size:
        raise storage_service.StorageServiceError(
            f"Local derived object write verification failed: {target}"
        )
    _, target_hash = await asyncio.to_thread(_hash_file, target)
    if target_hash != source_hash:
        raise storage_service.StorageServiceError(
            f"Local derived object hash verification failed: {target}"
        )
    logger.info(
        "Local derived object write completed bucket=%s path=%s file=%s bytes=%s",
        bucket,
        object_path,
        target,
        target.stat().st_size,
    )


async def _upload_derived_file(
    *,
    asset: dict | None = None,
    storage: storage_service.StorageService,
    object_path: str,
    source: Path,
    content_type: str,
    upsert: bool,
    cache_seconds: int | None,
) -> None:
    started_at = time.monotonic()
    if asset is not None:
        _media_latency_trace(
            asset,
            "worker_derived_upload_start",
            storage_bucket=storage.bucket,
            content_type=content_type,
            bytes=source.stat().st_size if source.exists() else None,
        )
    try:
        upload = await storage.create_upload_url(
            object_path,
            content_type=content_type,
            upsert=upsert,
            cache_seconds=cache_seconds,
        )
        await _upload_file(upload.url, source, upload.headers)
        if asset is not None:
            _media_latency_trace(
                asset,
                "worker_derived_upload_end",
                storage_bucket=storage.bucket,
                content_type=content_type,
                elapsed_ms=int((time.monotonic() - started_at) * 1000),
                bytes=source.stat().st_size if source.exists() else None,
            )
        return
    except storage_service.StorageServiceError as exc:
        if not _local_storage_enabled():
            raise
        logger.warning(
            "Supabase derived upload failed; writing local derived object bucket=%s path=%s source=%s error=%s",
            storage.bucket,
            object_path,
            source,
            exc,
        )
        await _write_local_storage_object(
            bucket=storage.bucket,
            object_path=object_path,
            source=source,
            upsert=upsert,
        )
        if asset is not None:
            _media_latency_trace(
                asset,
                "worker_derived_upload_end",
                storage_bucket=storage.bucket,
                content_type=content_type,
                elapsed_ms=int((time.monotonic() - started_at) * 1000),
                bytes=source.stat().st_size if source.exists() else None,
                fallback="local_storage",
            )


async def _materialize_source_file(
    *,
    asset: dict,
    source_storage: storage_service.StorageService,
    source_path: str,
    destination: Path,
) -> None:
    started_at = time.monotonic()
    _media_latency_trace(
        asset,
        "worker_source_materialization_start",
        storage_bucket=source_storage.bucket,
    )
    local_source = _resolve_local_projection_source_file(asset)
    try:
        signed = await source_storage.get_presigned_url(
            source_path,
            ttl=settings.media_playback_url_ttl_seconds,
            download=False,
        )
    except storage_service.StorageObjectNotFoundError as exc:
        if local_source is None:
            raise SourceNotReadyError(str(exc)) from exc
        logger.warning(
            "Supabase source object missing; using verified local projection source media_id=%s path=%s",
            asset.get("id"),
            local_source,
        )
        await _copy_local_source_to_file(local_source, destination)
        _media_latency_trace(
            asset,
            "worker_source_materialization_end",
            storage_bucket=source_storage.bucket,
            source_kind="local_projection",
            elapsed_ms=int((time.monotonic() - started_at) * 1000),
            bytes=destination.stat().st_size if destination.exists() else None,
        )
        return
    except storage_service.StorageServiceError as exc:
        if local_source is None:
            raise
        logger.warning(
            "Supabase source signing failed; using verified local projection source media_id=%s path=%s error=%s",
            asset.get("id"),
            local_source,
            exc,
        )
        await _copy_local_source_to_file(local_source, destination)
        _media_latency_trace(
            asset,
            "worker_source_materialization_end",
            storage_bucket=source_storage.bucket,
            source_kind="local_projection",
            elapsed_ms=int((time.monotonic() - started_at) * 1000),
            bytes=destination.stat().st_size if destination.exists() else None,
        )
        return

    await _download_to_file(signed.url, destination)
    _media_latency_trace(
        asset,
        "worker_source_materialization_end",
        storage_bucket=source_storage.bucket,
        source_kind="storage_download",
        elapsed_ms=int((time.monotonic() - started_at) * 1000),
        bytes=destination.stat().st_size if destination.exists() else None,
    )


def _derive_audio_output_path(source_path: str, ext: str) -> str:
    normalized = source_path.lstrip("/")
    prefix = "media/source/audio/"
    if normalized.startswith(prefix):
        normalized = "media/derived/audio/" + normalized[len(prefix) :]
    else:
        normalized = "media/derived/audio/" + normalized
    return Path(normalized).with_suffix(f".{ext}").as_posix()


def _derive_cover_output_path(source_path: str, ext: str) -> str:
    normalized = source_path.lstrip("/")
    prefix = "media/source/cover/"
    if normalized.startswith(prefix):
        normalized = "media/derived/cover/" + normalized[len(prefix) :]
    else:
        normalized = "media/derived/cover/" + normalized
    return Path(normalized).with_suffix(f".{ext}").as_posix()


def _derive_profile_media_output_path(source_path: str, ext: str) -> str:
    normalized = source_path.lstrip("/")
    for source_prefix, derived_prefix in (
        ("media/source/profile-avatar/", "media/derived/profile-avatar/"),
        ("media/source/profile-media/", "media/derived/profile-media/"),
        ("media/source/profile/", "media/derived/profile/"),
    ):
        if normalized.startswith(source_prefix):
            normalized = derived_prefix + normalized[len(source_prefix) :]
            break
    else:
        normalized = "media/derived/profile-media/" + normalized
    return Path(normalized).with_suffix(f".{ext}").as_posix()


def _derive_lesson_media_output_path(
    source_path: str, media_type: str, ext: str
) -> str:
    normalized = source_path.lstrip("/")
    normalized_media_type = str(media_type or "").strip().lower() or "media"
    derived = f"media/derived/lesson-media/{normalized_media_type}/{normalized}"
    return Path(derived).with_suffix(f".{ext}").as_posix()


def _asset_text(asset: dict, key: str) -> str | None:
    value = str(asset.get(key) or "").strip()
    return value or None


def _canonical_source_object_path(asset: dict) -> str | None:
    media_id = _asset_text(asset, "id")
    if media_id is None:
        return None
    try:
        return media_paths.build_media_asset_source_object_path(media_id)
    except ValueError:
        return None


def _canonical_playback_object_path(asset: dict, *, ext: str) -> str | None:
    media_id = _asset_text(asset, "id")
    if media_id is None:
        return None
    try:
        return media_paths.build_media_asset_playback_object_path(media_id, ext=ext)
    except ValueError:
        return None


def _local_runtime_write_path(path: str | Path) -> str:
    return media_paths.localize_new_upload_object_path(path)


def _uses_media_asset_id_storage_family(asset: dict) -> bool:
    source_path = _asset_text(asset, "original_object_path")
    canonical_source_path = _canonical_source_object_path(asset)
    if source_path is None or canonical_source_path is None:
        return False
    return media_paths.is_canonical_media_asset_source_for_id(
        source_path,
        _asset_text(asset, "id"),
    )


def _asset_output_leaf(asset: dict, *, ext: str, fallback: str = "media") -> str:
    filename = media_paths.normalize_media_filename(
        _asset_text(asset, "original_filename")
        or Path(str(asset.get("original_object_path") or "")).name,
        fallback=fallback,
    ) or fallback
    return Path(filename).with_suffix(f".{ext}").name


def _resolved_audio_output_path(asset: dict, *, ext: str) -> str:
    canonical_output_path = _canonical_playback_object_path(asset, ext=ext)
    if canonical_output_path is not None and _uses_media_asset_id_storage_family(asset):
        return _local_runtime_write_path(canonical_output_path)

    purpose = str(asset.get("purpose") or "").strip().lower()
    lesson_id = _asset_text(asset, "lesson_id")
    course_id = _asset_text(asset, "course_id")
    owner_user_id = _asset_text(asset, "owner_user_id")
    leaf = _asset_output_leaf(asset, ext=ext)

    if purpose == "lesson_media" and lesson_id and course_id:
        return _local_runtime_write_path(
            Path("media")
            / "derived"
            / "audio"
            / "courses"
            / course_id
            / "lessons"
            / lesson_id
            / leaf
        )
    if purpose == "home_player_audio" and owner_user_id:
        return _local_runtime_write_path(
            Path("media")
            / "derived"
            / "audio"
            / "home-player"
            / owner_user_id
            / leaf
        )
    fallback_path = _derive_audio_output_path(
        str(asset.get("original_object_path") or ""),
        ext,
    )
    return _local_runtime_write_path(fallback_path)


def _resolved_cover_output_path(asset: dict, *, ext: str) -> str:
    canonical_output_path = _canonical_playback_object_path(asset, ext=ext)
    if canonical_output_path is not None and _uses_media_asset_id_storage_family(asset):
        return _local_runtime_write_path(canonical_output_path)

    course_id = _asset_text(asset, "course_id")
    if course_id:
        return _local_runtime_write_path(
            Path("media")
            / "derived"
            / "cover"
            / "courses"
            / course_id
            / _asset_output_leaf(asset, ext=ext, fallback="cover")
        )
    fallback_path = _derive_cover_output_path(
        str(asset.get("original_object_path") or ""),
        ext,
    )
    return _local_runtime_write_path(fallback_path)


def _resolved_profile_media_output_path(asset: dict, *, ext: str) -> str:
    canonical_output_path = _canonical_playback_object_path(asset, ext=ext)
    if canonical_output_path is not None and _uses_media_asset_id_storage_family(asset):
        return _local_runtime_write_path(canonical_output_path)

    owner_user_id = _asset_text(asset, "owner_user_id")
    if owner_user_id:
        return _local_runtime_write_path(
            Path("media")
            / "derived"
            / "profile-avatar"
            / owner_user_id
            / _asset_output_leaf(asset, ext=ext, fallback="avatar")
        )
    fallback_path = _derive_profile_media_output_path(
        str(asset.get("original_object_path") or ""),
        ext,
    )
    return _local_runtime_write_path(fallback_path)


def _resolved_teacher_presence_asset_output_path(asset: dict, *, ext: str) -> str:
    canonical_output_path = _canonical_playback_object_path(asset, ext=ext)
    if canonical_output_path is not None and _uses_media_asset_id_storage_family(asset):
        return _local_runtime_write_path(canonical_output_path)

    owner_user_id = _asset_text(asset, "owner_user_id")
    if owner_user_id:
        return _local_runtime_write_path(
            Path("media")
            / "derived"
            / "teacher-presence-assets"
            / owner_user_id
            / _asset_output_leaf(asset, ext=ext, fallback="presence")
        )
    fallback_path = _derive_profile_media_output_path(
        str(asset.get("original_object_path") or ""),
        ext,
    )
    return _local_runtime_write_path(fallback_path)


def _resolved_lesson_media_output_path(asset: dict, *, media_type: str, ext: str) -> str:
    canonical_output_path = _canonical_playback_object_path(asset, ext=ext)
    if canonical_output_path is not None and _uses_media_asset_id_storage_family(asset):
        return _local_runtime_write_path(canonical_output_path)

    lesson_id = _asset_text(asset, "lesson_id")
    course_id = _asset_text(asset, "course_id")
    leaf = _asset_output_leaf(asset, ext=ext)

    if media_type == "image" and lesson_id:
        return _local_runtime_write_path(
            Path("media")
            / "derived"
            / "lesson-media"
            / "image"
            / "lessons"
            / lesson_id
            / "images"
            / leaf
        )
    if media_type in {"video", "document"} and lesson_id and course_id:
        folder = "documents" if media_type == "document" else media_type
        return _local_runtime_write_path(
            Path("media")
            / "derived"
            / "lesson-media"
            / media_type
            / "courses"
            / course_id
            / "lessons"
            / lesson_id
            / folder
            / leaf
        )
    fallback_path = _derive_lesson_media_output_path(
        str(asset.get("original_object_path") or ""),
        media_type,
        ext,
    )
    return _local_runtime_write_path(fallback_path)


def _audio_source_suffix(asset: dict) -> str:
    for raw in (
        asset.get("original_filename"),
        asset.get("original_object_path"),
    ):
        suffix = Path(str(raw or "")).suffix.lower()
        if suffix:
            return suffix
    ingest_format = str(asset.get("ingest_format") or "").strip().lower()
    if ingest_format:
        return f".{ingest_format}"
    return ".wav"


def _video_source_suffix(asset: dict) -> str:
    for raw in (
        asset.get("original_filename"),
        asset.get("original_object_path"),
    ):
        suffix = Path(str(raw or "")).suffix.lower()
        if suffix:
            return suffix
    ingest_format = str(asset.get("ingest_format") or "").strip().lower()
    if ingest_format:
        return f".{ingest_format}"
    return ".mp4"


def _normalized_media_kind(asset: dict) -> str | None:
    media_type = str(asset.get("media_type") or "").strip().lower()
    if media_type in {"audio", "video", "image", "document"}:
        return media_type
    return None


def _media_kind_requires_preview(kind: str) -> bool:
    return kind in {"image", "video"}


def _normalized_content_type(value: str | None) -> str | None:
    content_type = str(value or "").strip().lower()
    if not content_type:
        return None
    return content_type.split(";", 1)[0].strip() or None


def _local_storage_object_metadata(
    bucket: str | None,
    object_path: str,
) -> storage_service.StorageObjectMetadata | None:
    if not _local_storage_enabled():
        return None
    try:
        candidate = _local_storage_object_path(bucket, object_path)
    except storage_service.StorageServiceError:
        return None
    if not candidate.is_file() or candidate.stat().st_size <= 0:
        return None
    suffix = candidate.suffix.lower()
    content_type = {
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".webp": "image/webp",
        ".svg": "image/svg+xml",
        ".m3u8": _HLS_PLAYLIST_CONTENT_TYPE,
        ".ts": _HLS_SEGMENT_CONTENT_TYPE,
        ".mp3": "audio/mpeg",
        ".mp4": "video/mp4",
        ".pdf": "application/pdf",
    }.get(suffix)
    return storage_service.StorageObjectMetadata(
        path=object_path,
        content_type=content_type,
        size_bytes=candidate.stat().st_size,
    )


async def _inspect_storage_object(
    *,
    storage: storage_service.StorageService,
    object_path: str,
) -> storage_service.StorageObjectMetadata | None:
    normalized_path = str(object_path or "").strip().lstrip("/")
    if not normalized_path:
        return None
    local_metadata = _local_storage_object_metadata(storage.bucket, normalized_path)
    if local_metadata is not None:
        return local_metadata
    inspect_object = getattr(storage, "inspect_object", None)
    if not callable(inspect_object):
        raise storage_service.StorageServiceError(
            "Storage object inspection is unavailable"
        )
    try:
        return await inspect_object(
            normalized_path,
            ttl=settings.media_playback_url_ttl_seconds,
        )
    except storage_service.StorageObjectNotFoundError:
        return None


async def _storage_object_exists(
    *,
    storage: storage_service.StorageService,
    object_path: str,
    transient_retry: bool = False,
) -> bool:
    inspector: Callable[
        ..., Awaitable[storage_service.StorageObjectMetadata | None]
    ] = (
        _inspect_storage_object_for_finalize_verification
        if transient_retry
        else _inspect_storage_object
    )
    return (
        await inspector(storage=storage, object_path=object_path)
    ) is not None


async def _hash_storage_object(
    *,
    storage: storage_service.StorageService,
    object_path: str,
    destination: Path,
) -> tuple[int, str]:
    if _local_storage_enabled():
        try:
            local_path = _local_storage_object_path(storage.bucket, object_path)
        except storage_service.StorageServiceError:
            local_path = None
        if local_path is not None and local_path.is_file():
            return _hash_file(local_path)

    signed = await storage.get_presigned_url(
        object_path,
        ttl=settings.media_playback_url_ttl_seconds,
        download=False,
    )
    await _download_to_file(signed.url, destination)
    return _hash_file(destination)


async def _audio_derived_lineage_matches(
    *,
    asset: dict,
    source_sha256: str,
    derived_sha256: str,
) -> bool:
    media_id = str(asset.get("id") or "").strip()
    if not media_id:
        return False
    events = await media_pipeline_events_repo.list_media_pipeline_events_for_asset(
        media_id,
        limit=200,
    )
    for event in reversed(events):
        if event.get("event_type") != "derived_upload_completed":
            continue
        metadata = event.get("metadata") or {}
        if not isinstance(metadata, dict):
            continue
        if (
            str(metadata.get("source_sha256") or "").strip().lower()
            == source_sha256
            and str(metadata.get("derived_sha256") or "").strip().lower()
            == derived_sha256
            and str(metadata.get("playback_format") or "").strip().lower() == "mp3"
        ):
            return True
    return False


async def _store_audio_playback_mp3(
    *,
    asset: dict,
    storage: storage_service.StorageService,
    object_path: str,
    source: Path,
    source_sha256: str,
    derived_sha256: str,
    temp_root: Path,
) -> bool:
    existing_metadata = await _inspect_storage_object(
        storage=storage,
        object_path=object_path,
    )
    if existing_metadata is None:
        await _upload_derived_file(
            asset=asset,
            storage=storage,
            object_path=object_path,
            source=source,
            content_type="audio/mpeg",
            upsert=False,
            cache_seconds=settings.media_public_cache_seconds,
        )
        return False

    if existing_metadata.size_bytes is not None and existing_metadata.size_bytes <= 0:
        raise RuntimeError("Audio playback object collision is empty")
    if _normalized_content_type(existing_metadata.content_type) != "audio/mpeg":
        raise RuntimeError("Audio playback object collision has invalid content type")

    _, existing_hash = await _hash_storage_object(
        storage=storage,
        object_path=object_path,
        destination=temp_root / "existing_playback.mp3",
    )
    if existing_hash != derived_sha256:
        raise RuntimeError("Audio playback object collision hash mismatch")
    if not await _audio_derived_lineage_matches(
        asset=asset,
        source_sha256=source_sha256,
        derived_sha256=derived_sha256,
    ):
        raise RuntimeError("Audio playback object collision lacks matching lineage")
    logger.info(
        "Audio playback object already exists with matching lineage media_id=%s",
        asset.get("id"),
    )
    return True


def _is_transient_storage_inspection_error(exc: BaseException) -> bool:
    if not isinstance(exc, storage_service.StorageServiceError):
        return False

    status_code = (
        int(exc.upstream_status_code)
        if exc.upstream_status_code is not None
        else (
            int(exc.status_code)
            if exc.status_code is not None
            else None
        )
    )
    if status_code is not None:
        return status_code in {401, 403, 408, 425, 429, 500, 502, 503, 504}

    cause = exc.__cause__
    if isinstance(cause, httpx.TransportError):
        return True

    message = str(exc).strip().lower()
    return message == "failed to inspect storage object"


def _finalize_inspection_retry_delay_seconds(attempt_number: int) -> float:
    if attempt_number <= 0:
        return 0.0
    index = min(
        attempt_number - 1,
        len(_FINALIZE_VERIFY_INSPECTION_BACKOFF_SECONDS) - 1,
    )
    return float(_FINALIZE_VERIFY_INSPECTION_BACKOFF_SECONDS[index])


async def _inspect_storage_object_for_finalize_verification(
    *,
    storage: storage_service.StorageService,
    object_path: str,
) -> storage_service.StorageObjectMetadata | None:
    normalized_path = str(object_path or "").strip().lstrip("/")
    if not normalized_path:
        return None

    transient_failures = 0
    while True:
        try:
            return await _inspect_storage_object(
                storage=storage,
                object_path=normalized_path,
            )
        except storage_service.StorageServiceError as exc:
            if not _is_transient_storage_inspection_error(exc):
                raise

            transient_failures += 1
            if transient_failures >= _FINALIZE_VERIFY_INSPECTION_MAX_ATTEMPTS:
                raise FinalizeVerificationTransientError(
                    "Transient finalize verification failure: "
                    f"storage inspection exhausted for {normalized_path}"
                ) from exc

            delay_seconds = _finalize_inspection_retry_delay_seconds(
                transient_failures,
            )
            logger.warning(
                "Transient finalize verification storage inspection failure "
                "bucket=%s path=%s attempt=%s/%s delay_seconds=%.2f error=%s",
                storage.bucket,
                normalized_path,
                transient_failures,
                _FINALIZE_VERIFY_INSPECTION_MAX_ATTEMPTS,
                delay_seconds,
                exc,
            )
            await asyncio.sleep(delay_seconds)


async def _verify_storage_ready_object(
    *,
    storage: storage_service.StorageService,
    object_path: str,
    expected_content_type: str | None,
    transient_retry: bool = False,
) -> None:
    inspector: Callable[
        ..., Awaitable[storage_service.StorageObjectMetadata | None]
    ] = (
        _inspect_storage_object_for_finalize_verification
        if transient_retry
        else _inspect_storage_object
    )
    metadata = await inspector(storage=storage, object_path=object_path)
    if metadata is None:
        raise RuntimeError("Ready verification failed: playback object is missing")
    if metadata.size_bytes is not None and metadata.size_bytes <= 0:
        raise RuntimeError("Ready verification failed: playback object is empty")
    expected = _normalized_content_type(expected_content_type)
    actual = _normalized_content_type(metadata.content_type)
    if expected is not None and actual != expected:
        raise RuntimeError("Ready verification failed: playback content_type mismatch")


async def _verify_ready_contract(
    *,
    asset: dict,
    playback_storage: storage_service.StorageService,
    playback_object_path: str,
    playback_format: str,
    playback_content_type: str | None,
    duration_seconds: int | None,
    preview_storage: storage_service.StorageService | None = None,
    preview_object_path: str | None = None,
    transient_retry: bool = False,
) -> None:
    kind = _normalized_media_kind(asset)
    if kind is None:
        raise RuntimeError("Ready verification failed: kind metadata is missing")

    if not str(playback_content_type or "").strip():
        raise RuntimeError(
            "Ready verification failed: content_type metadata is missing"
        )

    if not str(playback_format or "").strip():
        raise RuntimeError("Ready verification failed: playback_format is missing")

    if kind in {"audio", "video"} and duration_seconds is None:
        raise RuntimeError("Ready verification failed: duration metadata is missing")

    verification_started_at = time.monotonic()
    _media_latency_trace(
        asset,
        "worker_derived_verification_start",
        playback_format=playback_format,
        content_type=playback_content_type,
    )
    await _verify_storage_ready_object(
        storage=playback_storage,
        object_path=playback_object_path,
        expected_content_type=playback_content_type,
        transient_retry=transient_retry,
    )

    resolved_preview_storage = preview_storage or playback_storage
    resolved_preview_path = preview_object_path or playback_object_path
    if _media_kind_requires_preview(kind):
        if (
            resolved_preview_storage.bucket != playback_storage.bucket
            or resolved_preview_path != playback_object_path
        ):
            await _verify_storage_ready_object(
                storage=resolved_preview_storage,
                object_path=resolved_preview_path,
                expected_content_type=playback_content_type,
                transient_retry=transient_retry,
            )
        elif not await _storage_object_exists(
            storage=resolved_preview_storage,
            object_path=resolved_preview_path,
            transient_retry=transient_retry,
        ):
            raise RuntimeError("Ready verification failed: preview object is missing")
    _media_latency_trace(
        asset,
        "worker_derived_verification_end",
        playback_format=playback_format,
        content_type=playback_content_type,
        elapsed_ms=int((time.monotonic() - verification_started_at) * 1000),
    )


def _lesson_video_hls_source_contract(
    *,
    source_metadata: storage_service.StorageObjectMetadata,
) -> None:
    content_type = _normalized_content_type(source_metadata.content_type)
    if content_type is None or not content_type.startswith("video/"):
        raise RuntimeError("Unsupported lesson video source format")
    if source_metadata.size_bytes is not None and source_metadata.size_bytes <= 0:
        raise RuntimeError("Source verification failed: source object is empty")


def _hls_segment_outputs_from_playlist(
    *,
    media_asset_id: str,
    playlist_file: Path,
) -> list[tuple[Path, str]]:
    if not playlist_file.is_file() or playlist_file.stat().st_size <= 0:
        raise RuntimeError("HLS playlist output is missing")

    segment_outputs: list[tuple[Path, str]] = []
    seen_segments: set[str] = set()
    for raw_line in playlist_file.read_text(encoding="utf-8").splitlines():
        segment_uri = raw_line.strip()
        if not segment_uri or segment_uri.startswith("#"):
            continue
        if "://" in segment_uri or segment_uri.startswith("/"):
            raise RuntimeError("HLS playlist references invalid segment")
        try:
            segment_object_path = media_paths.build_media_asset_hls_segment_object_path(
                media_asset_id,
                segment_uri,
            )
            segment_object_path = media_paths.localize_new_upload_object_path(
                segment_object_path
            )
        except ValueError as exc:
            raise RuntimeError("HLS playlist references invalid segment") from exc
        if segment_object_path in seen_segments:
            continue
        local_segment = playlist_file.parent / segment_uri
        if not local_segment.is_file() or local_segment.stat().st_size <= 0:
            raise RuntimeError("HLS playlist referenced segment output is missing")
        seen_segments.add(segment_object_path)
        segment_outputs.append((local_segment, segment_object_path))

    if not segment_outputs:
        raise RuntimeError("HLS playlist references no segments")
    return segment_outputs


async def _verify_hls_ready_contract(
    *,
    asset: dict,
    playback_storage: storage_service.StorageService,
    playlist_object_path: str,
    segment_object_paths: list[str],
    duration_seconds: int | None,
) -> None:
    media_id = _asset_text(asset, "id")
    if media_id is None:
        raise RuntimeError("Ready verification failed: media_id is missing")
    if not media_paths.is_canonical_media_asset_hls_playlist_for_id(
        playlist_object_path,
        media_id,
    ):
        raise RuntimeError("Ready verification failed: HLS playlist path is invalid")
    if not segment_object_paths:
        raise RuntimeError("Ready verification failed: HLS segments are missing")

    verification_started_at = time.monotonic()
    _media_latency_trace(
        asset,
        "worker_hls_derived_verification_start",
        playback_format="hls",
        segment_count=len(segment_object_paths),
    )
    await _verify_ready_contract(
        asset=asset,
        playback_storage=playback_storage,
        playback_object_path=playlist_object_path,
        playback_format="hls",
        playback_content_type=_HLS_PLAYLIST_CONTENT_TYPE,
        duration_seconds=duration_seconds,
        transient_retry=True,
    )
    for segment_object_path in segment_object_paths:
        media_paths.validate_media_asset_hls_segment_membership(
            media_asset_id=media_id,
            segment_path=segment_object_path,
        )
        await _verify_storage_ready_object(
            storage=playback_storage,
            object_path=segment_object_path,
            expected_content_type=_HLS_SEGMENT_CONTENT_TYPE,
            transient_retry=True,
        )
    _media_latency_trace(
        asset,
        "worker_hls_derived_verification_end",
        playback_format="hls",
        segment_count=len(segment_object_paths),
        elapsed_ms=int((time.monotonic() - verification_started_at) * 1000),
    )


def _assert_hls_ready_transition_result(
    *,
    media_id: str,
    updated: dict,
    playlist_object_path: str,
) -> None:
    state = str(updated.get("state") or "").strip().lower()
    playback_object_path = str(updated.get("playback_object_path") or "").strip()
    playback_format = str(updated.get("playback_format") or "").strip().lower()
    processing_locked_at = updated.get("processing_locked_at")
    next_retry_at = updated.get("next_retry_at")

    if (
        state != "ready"
        or playback_object_path != playlist_object_path
        or playback_format != "hls"
        or processing_locked_at is not None
        or next_retry_at is not None
    ):
        raise RuntimeError(
            "Ready transition did not restore canonical HLS playback state "
            f"for media asset {media_id}"
        )


def _lesson_passthrough_ready_contract(
    *,
    asset: dict,
    source_metadata: storage_service.StorageObjectMetadata,
) -> tuple[str, str, str]:
    media_type = str(asset.get("media_type") or "").strip().lower()
    content_type = _normalized_content_type(source_metadata.content_type)
    if content_type is None:
        raise RuntimeError("Source verification failed: content_type is missing")
    if source_metadata.size_bytes is not None and source_metadata.size_bytes <= 0:
        raise RuntimeError("Source verification failed: source object is empty")

    if media_type == "image":
        if content_type == "image/jpeg":
            return "jpg", "image/jpeg", "jpeg"
        if content_type == "image/png":
            return "png", "image/png", "png"
        raise RuntimeError("Unsupported lesson image passthrough format")

    if media_type == "document":
        if content_type != "application/pdf":
            raise RuntimeError("Unsupported lesson document passthrough format")
        return "pdf", "application/pdf", "pdf"

    raise RuntimeError(f"Unsupported lesson media passthrough type: {media_type}")


async def _copy_passthrough_source_to_output(source: Path, destination: Path) -> None:
    await asyncio.to_thread(shutil.copyfile, source, destination)
    if not destination.exists() or destination.stat().st_size <= 0:
        raise RuntimeError("Lesson media passthrough produced an empty output")


async def _verification_idle_loop() -> None:
    while True:
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            break


async def start_worker(*, verification_mode: bool = False) -> None:
    global _worker_task, _verification_mode, _worker_run_started_at
    enablement = _enablement_state()
    logger.info(
        "MEDIA_TRANSCODE_WORKER_START",
        extra={**enablement, "verification_mode": verification_mode},
    )
    if not enablement["final_state"]:
        logger.info("Media transcode worker disabled", extra=enablement)
        return
    if _worker_task is not None:
        return
    _verification_mode = verification_mode
    _worker_run_started_at = time.time()
    if verification_mode:
        _worker_task = asyncio.create_task(_verification_idle_loop())
        logger.info(
            "Media transcode worker started in no-write verification mode",
            extra={**enablement, "verification_mode": True, "write_suppressed": True},
        )
        return
    queue_contract_supported = await asyncio.wait_for(
        media_assets_repo.media_processing_queue_supported(),
        timeout=_STARTUP_DB_TIMEOUT_SECONDS,
    )
    if not queue_contract_supported:
        logger.info(
            "Media transcode worker unavailable for current local baseline",
            extra={**enablement, "queue_contract_supported": False},
        )
        return
    released = await asyncio.wait_for(
        media_assets_repo.release_processing_media_assets(
            stale_after_seconds=settings.media_transcode_stale_lock_seconds
        ),
        timeout=_STARTUP_DB_TIMEOUT_SECONDS,
    )
    if released:
        logger.info("Released %s stale media transcode locks", released)
    _worker_task = asyncio.create_task(_poll_loop())
    logger.info("Media transcode worker started", extra=enablement)


async def stop_worker() -> None:
    global _worker_task, _verification_mode, _worker_run_started_at
    if _worker_task is None:
        return
    _worker_task.cancel()
    try:
        await _worker_task
    except asyncio.CancelledError:
        pass
    _worker_task = None
    _verification_mode = False
    _worker_run_started_at = None
    logger.info("Media transcode worker stopped")


async def retry_media_processing(media_asset_id: str) -> dict[str, Any] | None:
    return await media_assets_repo.retry_media_processing(media_asset_id)


async def get_metrics() -> dict[str, Any]:
    enablement = _enablement_state()
    queue_contract_supported = (
        await media_assets_repo.media_processing_queue_supported()
    )
    summary = await media_assets_repo.get_media_processing_worker_summary(
        stale_after_seconds=settings.media_transcode_stale_lock_seconds
    )
    if _worker_run_started_at is None:
        last_error = None
    else:
        last_error = next(
            iter(
                log_buffer.list_events(
                    limit=1,
                    min_level="ERROR",
                    logger_names={__name__},
                    since_epoch_seconds=_worker_run_started_at,
                )
            ),
            None,
        )
    return {
        "worker_running": _worker_task is not None and not _worker_task.done(),
        **(
            enablement
            | {
                "final_state": bool(
                    enablement["final_state"]
                    if _verification_mode
                    else enablement["final_state"] and queue_contract_supported
                )
            }
        ),
        "queue_contract_supported": queue_contract_supported,
        "poll_interval_seconds": settings.media_transcode_poll_interval_seconds,
        "batch_size": settings.media_transcode_batch_size,
        "max_attempts": settings.media_transcode_max_attempts,
        "queue_summary": summary,
        "last_error": last_error,
        "verification_mode": _verification_mode,
        "write_suppressed": _verification_mode,
    }


async def _poll_loop() -> None:
    while True:
        try:
            await _log_skipped_missing_source_assets()
            batch = await media_assets_repo.fetch_and_lock_pending_media_assets(
                limit=settings.media_transcode_batch_size,
                max_attempts=settings.media_transcode_max_attempts,
            )
            if not batch:
                await asyncio.sleep(settings.media_transcode_poll_interval_seconds)
                continue
            for index, asset in enumerate(batch):
                try:
                    await _process_asset(asset)
                except asyncio.CancelledError:
                    _uncancel_current_task()
                    await _reschedule_cancelled_assets(batch[index:])
                    raise
        except asyncio.CancelledError:
            break
        except Exception as exc:  # pragma: no cover - defensive logging
            logger.exception("Media transcode poller error: %s", exc)
            await asyncio.sleep(settings.media_transcode_poll_interval_seconds)


async def _log_skipped_missing_source_assets() -> None:
    missing_assets = await media_assets_repo.list_pending_media_assets_missing_source(
        limit=settings.media_transcode_batch_size,
        max_attempts=settings.media_transcode_max_attempts,
    )
    for asset in missing_assets:
        media_id = str(asset.get("id") or "").strip()
        if not media_id or media_id in _logged_missing_source_assets:
            continue
        _logged_missing_source_assets.add(media_id)
        logger.warning(
            "Media transcode skipped asset because source object is missing "
            "media_id=%s purpose=%s media_type=%s bucket=%s path=%s state=%s attempts=%s",
            media_id,
            str(asset.get("purpose") or "").strip() or "<missing>",
            str(asset.get("media_type") or "").strip() or "<missing>",
            str(asset.get("storage_bucket") or "").strip() or "<missing>",
            str(asset.get("original_object_path") or "").strip() or "<missing>",
            str(asset.get("state") or "").strip() or "<missing>",
            int(asset.get("processing_attempts") or 0),
        )


def _uncancel_current_task() -> None:
    task = asyncio.current_task()
    if task is None:
        return
    uncancel = getattr(task, "uncancel", None)
    if callable(uncancel):
        uncancel()


async def _reschedule_cancelled_assets(batch: list[dict]) -> None:
    for asset in batch:
        media_id = asset.get("id")
        if not media_id:
            continue
        try:
            await media_assets_repo.defer_media_asset_processing(media_id=str(media_id))
        except Exception as exc:  # pragma: no cover - best-effort cleanup
            logger.warning(
                "Failed to reschedule cancelled media asset %s: %s",
                media_id,
                exc,
            )


async def _process_asset(asset: dict) -> None:
    media_id = str(asset.get("id"))
    attempts = int(asset.get("processing_attempts") or 0)
    _media_latency_trace(
        asset,
        "worker_processing_start",
        attempt_number=attempts,
    )
    await _record_pipeline_event(
        asset,
        event_type="processing_started",
        pipeline_stage="processing",
        asset_state="processing",
        attempt_number=attempts,
        metadata=_pipeline_event_metadata(asset),
    )
    if attempts >= settings.media_transcode_max_attempts:
        await media_assets_repo.mark_media_asset_failed(
            media_id=media_id,
            error_message="Max transcode attempts reached",
        )
        return

    attempt_consumed = False

    async def _consume_attempt() -> None:
        nonlocal attempt_consumed, attempts
        if attempt_consumed:
            return
        await media_assets_repo.increment_processing_attempts(media_id=media_id)
        attempt_consumed = True
        attempts += 1
        await _record_pipeline_event(
            asset,
            event_type="attempt_started",
            pipeline_stage="attempting",
            asset_state="processing",
            attempt_number=attempts,
            metadata=_pipeline_event_metadata(asset),
        )

    try:
        await _transcode_asset(asset, _consume_attempt)
    except SourceNotReadyError as exc:
        await media_assets_repo.mark_media_asset_failed(
            media_id=media_id,
            failure_reason=_truncate(str(exc)),
        )
        logger.warning("Media transcode source unavailable for %s: %s", media_id, exc)
    except UnsupportedAudioSourceError as exc:
        if not attempt_consumed:
            await _consume_attempt()
        await media_assets_repo.mark_media_asset_failed(
            media_id=media_id,
            error_message=_truncate(str(exc)),
            failure_reason="unsupported_audio_source",
        )
        logger.warning(
            "Audio source failed deterministic preflight for %s: %s",
            media_id,
            exc,
        )
    except TeacherPresenceBackgroundTooSmallError as exc:
        if not attempt_consumed:
            await _consume_attempt()
        await media_assets_repo.mark_media_asset_failed(
            media_id=media_id,
            error_message=_truncate(str(exc)),
            failure_reason=media_assets_repo.TEACHER_PRESENCE_BACKGROUND_TOO_SMALL_REASON,
        )
        logger.warning(
            "Teacher presence background source below minimum for %s: %s",
            media_id,
            exc,
        )
    except SpecialOfferVideoTerminalError as exc:
        if not attempt_consumed:
            await _consume_attempt()
        await media_assets_repo.mark_media_asset_failed(
            media_id=media_id,
            error_message=_truncate(str(exc)),
            failure_reason=exc.failure_reason,
        )
        logger.warning(
            "Special offer video failed without retry for %s: %s",
            media_id,
            exc.failure_reason,
        )
    except SpecialOfferVideoModerationDeferredError as exc:
        if not attempt_consumed:
            await _consume_attempt()
        delay = media_assets_repo.compute_backoff(
            attempts,
            max_seconds=settings.media_transcode_max_retry_seconds,
        )
        next_retry = _now() + delay
        await media_assets_repo.defer_media_asset_processing(
            media_id=media_id,
            next_retry_at=next_retry,
        )
        logger.warning(
            "Special offer video moderation deferred for %s: %s (next_retry_at=%s)",
            media_id,
            exc,
            next_retry.isoformat(),
        )
    except FinalizeVerificationTransientError as exc:
        if not attempt_consumed:
            await _consume_attempt()
        delay = media_assets_repo.compute_backoff(
            attempts,
            max_seconds=settings.media_transcode_max_retry_seconds,
        )
        next_retry = _now() + delay
        await media_assets_repo.defer_media_asset_processing(
            media_id=media_id,
            next_retry_at=next_retry,
        )
        logger.warning(
            "Media transcode finalize verification deferred for %s: %s "
            "(next_retry_at=%s)",
            media_id,
            exc,
            next_retry.isoformat(),
        )
    except MediaTranscodeTimeoutError as exc:
        if not attempt_consumed:
            await _consume_attempt()
        await media_assets_repo.mark_media_asset_failed(
            media_id=media_id,
            error_message=str(exc),
        )
        logger.warning("Media transcode timed out for %s: %s", media_id, exc)
    except Exception as exc:  # pragma: no cover - logged and recorded
        if not attempt_consumed:
            await _consume_attempt()
        video_contract_failure = _video_hls_contract_failure_kwargs(asset, exc)
        if video_contract_failure is not None:
            await media_assets_repo.mark_media_asset_failed(
                media_id=media_id,
                **video_contract_failure,
            )
            logger.warning(
                "Lesson video failed unsupported media contract for %s: %s",
                media_id,
                exc,
            )
            return
        delay = media_assets_repo.compute_backoff(
            attempts,
            max_seconds=settings.media_transcode_max_retry_seconds,
        )
        next_retry = _now() + delay
        await media_assets_repo.mark_media_asset_failed(
            media_id=media_id,
            error_message=_truncate(str(exc)),
            next_retry_at=next_retry,
        )
        logger.exception("Media transcode failed for %s: %s", media_id, exc)


ConsumeAttemptFn = Callable[[], Awaitable[None]]


async def _transcode_asset(asset: dict, consume_attempt: ConsumeAttemptFn) -> None:
    media_type = (asset.get("media_type") or "").lower()
    purpose = (asset.get("purpose") or "").lower()
    if media_type == "audio":
        await _transcode_audio_asset(asset, consume_attempt)
        return
    if media_type == "image" and purpose == "course_cover":
        await _transcode_cover_asset(asset, consume_attempt)
        return
    if media_type == "image" and purpose == "profile_media":
        await _transcode_profile_media_image_asset(asset, consume_attempt)
        return
    if media_type == "image" and purpose == "teacher_presence_asset":
        await _transcode_teacher_presence_asset_image(asset, consume_attempt)
        return
    if purpose == "special_offer_video" and media_type == "video":
        await _process_special_offer_video_hls(asset, consume_attempt)
        return
    if (
        purpose in {"lesson_media", "lesson_exercise_media", "teacher_identity_media"}
        and media_type == "video"
    ):
        await _transcode_lesson_video_hls_asset(asset, consume_attempt)
        return
    if purpose == "practice_material" and media_type == "document":
        await _transcode_lesson_passthrough_asset(asset, consume_attempt)
        return
    if purpose in {
        "lesson_media",
        "lesson_exercise_media",
        "teacher_identity_media",
    } and media_type in {
        "image",
        "document",
    }:
        await _transcode_lesson_passthrough_asset(asset, consume_attempt)
        return
    raise RuntimeError(f"Unsupported media asset type: {media_type}/{purpose}")


async def _transcode_lesson_passthrough_asset(
    asset: dict, consume_attempt: ConsumeAttemptFn
) -> None:
    source_path = asset.get("original_object_path")
    if not source_path:
        raise RuntimeError("Missing source object path")

    media_type = str(asset.get("media_type") or "").strip().lower()
    purpose = str(asset.get("purpose") or "").strip().lower()
    if not (
        purpose in {"lesson_media", "lesson_exercise_media", "teacher_identity_media"}
        and media_type in {"image", "document"}
        or purpose == "practice_material" and media_type == "document"
    ):
        raise RuntimeError(
            f"Unsupported lesson passthrough asset: {media_type}/{purpose}"
        )

    source_bucket = asset.get(
        "storage_bucket"
    ) or storage_service.canonical_upload_bucket_for_media_asset(asset)
    playback_bucket = storage_service.canonical_source_bucket_for_media_asset(asset)
    source_storage = storage_service.get_storage_service(source_bucket)
    playback_storage = storage_service.get_storage_service(playback_bucket)

    practice_content = None
    if purpose == "practice_material":
        from .practice_material_media import _read_storage_bytes, verified_pdf_identity
        practice_content = await _read_storage_bytes(asset, str(source_path))
        digest = verified_pdf_identity(practice_content)
        if (digest != asset.get("content_hash")
                or len(practice_content) != asset.get("file_size")
                or asset.get("content_hash_algorithm") != "sha256"):
            raise ValueError("practice_material_identity_invalid")
        source_metadata = storage_service.StorageObjectMetadata(
            path=str(source_path), content_type="application/pdf", size_bytes=len(practice_content)
        )
    else:
        source_metadata = await _inspect_storage_object(
            storage=source_storage,
            object_path=str(source_path),
        )
    if source_metadata is None:
        raise SourceNotReadyError("Source object is missing")
    playback_format, playback_content_type, codec = _lesson_passthrough_ready_contract(
        asset=asset,
        source_metadata=source_metadata,
    )
    output_path = _resolved_lesson_media_output_path(
        asset,
        media_type=media_type,
        ext=playback_format,
    )
    duration: int | None = None

    with tempfile.TemporaryDirectory(prefix="aveli_lesson_media_") as temp_dir:
        temp_root = Path(temp_dir)
        input_file = temp_root / f"source.{playback_format}"
        output_file = temp_root / f"output.{playback_format}"

        if practice_content is not None:
            input_file.write_bytes(practice_content)
        else:
            await _materialize_source_file(
                asset=asset,
                source_storage=source_storage,
                source_path=str(source_path),
                destination=input_file,
            )
        if media_type == "document":
            _media_latency_trace(
                asset,
                "worker_transcode_skipped",
                reason="document_passthrough",
                target_format=playback_format,
            )
            logger.info(
                "DOCUMENT_MEDIA_TRANSCODE_SKIPPED media_id=%s purpose=%s source_path=%s playback_format=%s",
                asset.get("id"),
                purpose,
                source_path,
                playback_format,
                extra={
                    "event": "DOCUMENT_MEDIA_TRANSCODE_SKIPPED",
                    "media_asset_id": str(asset.get("id") or ""),
                    "media_type": media_type,
                    "purpose": purpose,
                    "source_path": str(source_path),
                    "playback_format": playback_format,
                },
            )
        await consume_attempt()
        await _copy_passthrough_source_to_output(input_file, output_file)
        if purpose == "practice_material":
            from .practice_material_media import _write_source
            await _write_source({**asset, "original_object_path": output_path}, output_file.read_bytes())
        else:
            await _upload_derived_file(
                asset=asset,
                storage=playback_storage,
                object_path=output_path,
                source=output_file,
                content_type=playback_content_type,
                upsert=True,
                cache_seconds=settings.media_public_cache_seconds,
            )

    await _verify_ready_contract(
        asset=asset,
        playback_storage=playback_storage,
        playback_object_path=output_path,
        playback_format=playback_format,
        playback_content_type=playback_content_type,
        duration_seconds=duration,
    )

    updated = await media_assets_repo.mark_media_asset_ready_from_worker(
        media_id=str(asset["id"]),
        playback_object_path=output_path,
        playback_format=playback_format,
        duration_seconds=duration,
        codec=codec,
        playback_storage_bucket=playback_storage.bucket,
    )
    if not updated:
        try:
            await playback_storage.delete_object(output_path)
        except storage_service.StorageServiceError as exc:
            logger.warning(
                "Failed to cleanup derived lesson media after missing media asset %s (%s): %s",
                asset.get("id"),
                output_path,
                exc,
            )
        logger.info(
            "Media asset missing after lesson media processing; cleaned up derived output media_id=%s output=%s",
            asset.get("id"),
            output_path,
        )
        return
    logger.info(
        "Lesson media ready media_id=%s media_type=%s output=%s",
        asset["id"],
        media_type,
        output_path,
    )


_SPECIAL_OFFER_VIDEO_FRAME_COUNT = 8


async def _extract_special_offer_video_frames(
    input_file: Path,
    *,
    duration_seconds: int,
    output_dir: Path,
) -> list[bytes]:
    """Extract up to eight evenly spaced JPEG frames for moderation."""
    count = max(1, min(_SPECIAL_OFFER_VIDEO_FRAME_COUNT, int(duration_seconds)))
    output_dir.mkdir(parents=True, exist_ok=True)
    frames: list[bytes] = []
    for index in range(count):
        at_seconds = max(0.0, float(duration_seconds) * (index + 0.5) / count)
        frame_file = output_dir / f"frame_{index:02d}.jpg"
        command = [
            _ffmpeg_executable(),
            "-hide_banner",
            "-nostdin",
            "-loglevel",
            "error",
            "-ss",
            f"{at_seconds:.3f}",
            "-i",
            str(input_file),
            "-frames:v",
            "1",
            "-vf",
            "scale='min(768,iw)':-2",
            "-q:v",
            "4",
            "-y",
            str(frame_file),
        ]
        await _run_subprocess(
            command,
            label="ffmpeg special offer video frame",
            timeout_seconds=_FFPROBE_TIMEOUT_SECONDS,
            allow_nonzero=True,
        )
        if frame_file.is_file() and frame_file.stat().st_size > 0:
            frames.append(frame_file.read_bytes())
    return frames


async def _process_special_offer_video_hls(
    asset: dict, consume_attempt: ConsumeAttemptFn
) -> None:
    from . import special_offer_video_service as video_service

    source_path = asset.get("original_object_path")
    if not source_path:
        raise RuntimeError("Missing source object path")
    media_id = _asset_text(asset, "id")
    if media_id is None:
        raise RuntimeError("Missing media asset id")
    media_type = str(asset.get("media_type") or "").strip().lower()
    purpose = str(asset.get("purpose") or "").strip().lower()
    if purpose != "special_offer_video" or media_type != "video":
        raise RuntimeError(f"Unsupported special offer video asset: {media_type}/{purpose}")

    source_bucket = asset.get(
        "storage_bucket"
    ) or storage_service.canonical_upload_bucket_for_media_asset(asset)
    playback_bucket = storage_service.canonical_source_bucket_for_media_asset(asset)
    source_storage = storage_service.get_storage_service(source_bucket)
    playback_storage = storage_service.get_storage_service(playback_bucket)

    source_metadata = await _inspect_storage_object(
        storage=source_storage,
        object_path=str(source_path),
    )
    if source_metadata is None:
        raise SourceNotReadyError("Source object is missing")
    _lesson_video_hls_source_contract(source_metadata=source_metadata)

    playlist_object_path = media_paths.localize_new_upload_object_path(
        media_paths.build_media_asset_hls_playlist_object_path(media_id)
    )
    with tempfile.TemporaryDirectory(prefix="aveli_special_offer_video_") as temp_dir:
        temp_root = Path(temp_dir)
        hls_dir = temp_root / "hls"
        hls_dir.mkdir(parents=True, exist_ok=True)
        playlist_file = hls_dir / "index.m3u8"
        input_file = temp_root / f"source{_video_source_suffix(asset)}"

        await _materialize_source_file(
            asset=asset,
            source_storage=source_storage,
            source_path=str(source_path),
            destination=input_file,
        )
        await consume_attempt()
        await _record_pipeline_event(
            asset,
            event_type="source_materialized",
            pipeline_stage="source_materialized",
            asset_state="processing",
            metadata=_pipeline_event_metadata(asset, special_offer_video_stage="source_materialized"),
        )

        probe = await _probe_hls_media_info(input_file)
        duration = probe["duration_seconds"]
        stream_info = probe["stream_info"]
        if duration is None or int(duration) <= 0:
            raise SpecialOfferVideoTerminalError(video_service.DURATION_UNAVAILABLE)
        if int(duration) > int(settings.special_offer_video_max_duration_seconds):
            raise SpecialOfferVideoTerminalError(video_service.TOO_LONG)

        frames = await _extract_special_offer_video_frames(
            input_file,
            duration_seconds=int(duration),
            output_dir=temp_root / "frames",
        )
        if not frames:
            raise SpecialOfferVideoTerminalError(video_service.FRAMES_UNAVAILABLE)
        moderation_service = video_service.build_video_moderation_service()
        moderation = await asyncio.to_thread(
            moderation_service.moderate_video_frames,
            frames=frames,
            subject_ref=media_id,
        )
        if moderation.moderation_status == "rejected":
            await video_service.record_moderation(_worker_db_pool(), media_asset_id=media_id, result=moderation)
            raise SpecialOfferVideoTerminalError(
                video_service.MODERATION_REJECTED,
                f"{video_service.MODERATION_REJECTED}: {moderation.reason_code}",
            )
        if not moderation.approved:
            await video_service.record_moderation(_worker_db_pool(), media_asset_id=media_id, result=moderation)
            raise SpecialOfferVideoModerationDeferredError(
                str(moderation.reason_code or "special_offer_video_moderation_error")
            )

        await _record_pipeline_event(
            asset,
            event_type="transcode_started",
            pipeline_stage="transcoding",
            asset_state="processing",
            metadata=_pipeline_event_metadata(asset, target_format="hls", duration_seconds=int(duration)),
        )
        await _run_ffmpeg_hls(
            input_file,
            playlist_file,
            duration_seconds=duration,
            stream_info=stream_info,
            input_label=str(input_file),
        )
        segment_outputs = _hls_segment_outputs_from_playlist(
            media_asset_id=media_id,
            playlist_file=playlist_file,
        )
        await _validate_local_hls_output(
            playlist_file=playlist_file,
            segment_outputs=segment_outputs,
            source_stream_info=stream_info,
            duration_seconds=duration,
        )
        await _record_pipeline_event(
            asset,
            event_type="transcode_completed",
            pipeline_stage="transcoded",
            asset_state="processing",
            metadata=_pipeline_event_metadata(asset, target_format="hls", segment_count=len(segment_outputs)),
        )
        for local_segment, segment_object_path in segment_outputs:
            await _upload_derived_file(
                asset=asset,
                storage=playback_storage,
                object_path=segment_object_path,
                source=local_segment,
                content_type=_HLS_SEGMENT_CONTENT_TYPE,
                upsert=True,
                cache_seconds=settings.media_public_cache_seconds,
            )
        await _upload_derived_file(
            asset=asset,
            storage=playback_storage,
            object_path=playlist_object_path,
            source=playlist_file,
            content_type=_HLS_PLAYLIST_CONTENT_TYPE,
            upsert=True,
            cache_seconds=settings.media_public_cache_seconds,
        )
        await _record_pipeline_event(
            asset,
            event_type="derived_upload_completed",
            pipeline_stage="derived_uploaded",
            asset_state="processing",
            metadata=_pipeline_event_metadata(asset, segment_count=len(segment_outputs)),
        )

    segment_object_paths = [object_path for _, object_path in segment_outputs]
    await _verify_hls_ready_contract(
        asset=asset,
        playback_storage=playback_storage,
        playlist_object_path=playlist_object_path,
        segment_object_paths=segment_object_paths,
        duration_seconds=duration,
    )
    updated = await media_assets_repo.mark_media_asset_ready_from_worker(
        media_id=media_id,
        playback_object_path=playlist_object_path,
        playback_format="hls",
        duration_seconds=duration,
        codec="hls",
        playback_storage_bucket=playback_storage.bucket,
        hls_segment_object_paths=segment_object_paths,
    )
    if not updated:
        logger.warning("SPECIAL_OFFER_VIDEO_READY_SKIPPED media_id=%s reason=media_asset_missing", media_id)
        return
    _assert_hls_ready_transition_result(
        media_id=media_id,
        updated=updated,
        playlist_object_path=playlist_object_path,
    )
    binding = await video_service.bind_after_ready(_worker_db_pool(), media_asset_id=media_id, result=moderation)
    logger.info(
        "SPECIAL_OFFER_VIDEO_BOUND media_id=%s special_offer_id=%s superseded=%s segments=%s",
        media_id,
        binding["special_offer_id"],
        binding["superseded_media_asset_id"],
        len(segment_object_paths),
    )


def _worker_db_pool() -> Any:
    from ..db import pool

    return pool


async def _transcode_lesson_video_hls_asset(
    asset: dict, consume_attempt: ConsumeAttemptFn
) -> None:
    source_path = asset.get("original_object_path")
    if not source_path:
        raise RuntimeError("Missing source object path")

    media_id = _asset_text(asset, "id")
    if media_id is None:
        raise RuntimeError("Missing media asset id")

    media_type = str(asset.get("media_type") or "").strip().lower()
    purpose = str(asset.get("purpose") or "").strip().lower()
    if (
        purpose
        not in {"lesson_media", "lesson_exercise_media", "teacher_identity_media"}
        or media_type != "video"
    ):
        raise RuntimeError(
            f"Unsupported lesson video HLS asset: {media_type}/{purpose}"
        )

    source_bucket = asset.get(
        "storage_bucket"
    ) or storage_service.canonical_upload_bucket_for_media_asset(asset)
    playback_bucket = storage_service.canonical_source_bucket_for_media_asset(asset)
    source_storage = storage_service.get_storage_service(source_bucket)
    playback_storage = storage_service.get_storage_service(playback_bucket)

    source_metadata = await _inspect_storage_object(
        storage=source_storage,
        object_path=str(source_path),
    )
    if source_metadata is None:
        raise SourceNotReadyError("Source object is missing")
    _lesson_video_hls_source_contract(source_metadata=source_metadata)

    playlist_object_path = media_paths.localize_new_upload_object_path(
        media_paths.build_media_asset_hls_playlist_object_path(media_id)
    )
    segment_outputs: list[tuple[Path, str]]
    duration: int | None = None

    with tempfile.TemporaryDirectory(prefix="aveli_lesson_video_hls_") as temp_dir:
        temp_root = Path(temp_dir)
        hls_dir = temp_root / "hls"
        hls_dir.mkdir(parents=True, exist_ok=True)
        playlist_file = hls_dir / "index.m3u8"
        input_file = temp_root / f"source{_video_source_suffix(asset)}"

        logger.info(
            "LESSON_VIDEO_HLS_SOURCE_MATERIALIZATION_STARTED media_id=%s source_path=%s destination=%s"
            " ffmpeg_input_kind=local",
            media_id,
            source_path,
            input_file,
        )
        await _materialize_source_file(
            asset=asset,
            source_storage=source_storage,
            source_path=str(source_path),
            destination=input_file,
        )
        input_bytes = input_file.stat().st_size if input_file.exists() else None
        logger.info(
            "LESSON_VIDEO_HLS_SOURCE_MATERIALIZED media_id=%s path=%s bytes=%s ffmpeg_input_kind=local"
            " ffmpeg_input_is_remote=false",
            media_id,
            input_file,
            input_bytes,
        )
        await consume_attempt()
        probe = await _probe_hls_media_info(input_file)
        duration = probe["duration_seconds"]
        stream_info = probe["stream_info"]
        source_output_dimensions = _hls_expected_output_dimensions_from_source(
            stream_info
        )
        source_output_orientation = _display_orientation_from_dimensions(
            source_output_dimensions
        )
        transcode_started_at = time.monotonic()
        _media_latency_trace(
            asset,
            "worker_transcode_start",
            target_format="hls",
            duration_seconds=duration,
            source_output_orientation=source_output_orientation,
            source_output_width=source_output_dimensions[0],
            source_output_height=source_output_dimensions[1],
        )
        await _run_ffmpeg_hls(
            input_file,
            playlist_file,
            duration_seconds=duration,
            stream_info=stream_info,
            input_label=str(input_file),
        )
        _media_latency_trace(
            asset,
            "worker_transcode_end",
            target_format="hls",
            duration_seconds=duration,
            elapsed_ms=int((time.monotonic() - transcode_started_at) * 1000),
            bytes=playlist_file.stat().st_size if playlist_file.exists() else None,
        )
        try:
            segment_outputs = _hls_segment_outputs_from_playlist(
                media_asset_id=media_id,
                playlist_file=playlist_file,
            )
            await _validate_local_hls_output(
                playlist_file=playlist_file,
                segment_outputs=segment_outputs,
                source_stream_info=stream_info,
                duration_seconds=duration,
            )
        except Exception as exc:
            logger.exception(
                "LESSON_VIDEO_READY_FINALIZE_FAILED media_id=%s stage=local_hls_validation playlist=%s bucket=%s"
                " error=%s",
                media_id,
                playlist_file,
                playback_storage.bucket,
                exc,
            )
            raise
        logger.info(
            "LESSON_VIDEO_HLS_OUTPUT_VALIDATED media_id=%s playlist=%s segments=%s bucket=%s",
            media_id,
            playlist_file,
            len(segment_outputs),
            playback_storage.bucket,
        )

        uploaded_object_paths: list[str] = []
        try:
            for local_segment, segment_object_path in segment_outputs:
                await _upload_derived_file(
                    asset=asset,
                    storage=playback_storage,
                    object_path=segment_object_path,
                    source=local_segment,
                    content_type=_HLS_SEGMENT_CONTENT_TYPE,
                    upsert=True,
                    cache_seconds=settings.media_public_cache_seconds,
                )
                uploaded_object_paths.append(segment_object_path)
            await _upload_derived_file(
                asset=asset,
                storage=playback_storage,
                object_path=playlist_object_path,
                source=playlist_file,
                content_type=_HLS_PLAYLIST_CONTENT_TYPE,
                upsert=True,
                cache_seconds=settings.media_public_cache_seconds,
            )
            uploaded_object_paths.append(playlist_object_path)
        except Exception as exc:
            logger.exception(
                "LESSON_VIDEO_READY_FINALIZE_FAILED media_id=%s stage=hls_upload playlist=%s segments=%s bucket=%s"
                " uploaded=%s error=%s",
                media_id,
                playlist_object_path,
                len(segment_outputs),
                playback_storage.bucket,
                len(uploaded_object_paths),
                exc,
            )
            raise
        logger.info(
            "LESSON_VIDEO_HLS_UPLOAD_COMPLETED media_id=%s playlist=%s segments=%s bucket=%s uploaded=%s",
            media_id,
            playlist_object_path,
            len(segment_outputs),
            playback_storage.bucket,
            len(uploaded_object_paths),
        )

    segment_object_paths = [object_path for _, object_path in segment_outputs]
    try:
        await _verify_hls_ready_contract(
            asset=asset,
            playback_storage=playback_storage,
            playlist_object_path=playlist_object_path,
            segment_object_paths=segment_object_paths,
            duration_seconds=duration,
        )
    except Exception as exc:
        logger.exception(
            "LESSON_VIDEO_READY_FINALIZE_FAILED media_id=%s stage=ready_contract_verification playlist=%s segments=%s"
            " bucket=%s error=%s",
            media_id,
            playlist_object_path,
            len(segment_object_paths),
            playback_storage.bucket,
            exc,
        )
        raise
    logger.info(
        "LESSON_VIDEO_READY_CONTRACT_VERIFIED media_id=%s playlist=%s segments=%s bucket=%s",
        media_id,
        playlist_object_path,
        len(segment_object_paths),
        playback_storage.bucket,
    )

    cleanup_object_paths = [playlist_object_path, *segment_object_paths]

    async def cleanup_hls_outputs() -> None:
        for object_path in cleanup_object_paths:
            try:
                await playback_storage.delete_object(object_path)
            except storage_service.StorageServiceError as exc:
                logger.warning(
                    "Failed to cleanup derived HLS object after missing media asset %s (%s): %s",
                    asset.get("id"),
                    object_path,
                    exc,
                )

    try:
        logger.info(
            "LESSON_VIDEO_READY_STATE_RESTORE_STARTED media_id=%s playlist=%s playback_format=hls bucket=%s"
            " segments=%s",
            media_id,
            playlist_object_path,
            playback_storage.bucket,
            len(segment_object_paths),
        )
        updated = await media_assets_repo.mark_media_asset_ready_from_worker(
            media_id=media_id,
            playback_object_path=playlist_object_path,
            playback_format="hls",
            duration_seconds=duration,
            codec="hls",
            playback_storage_bucket=playback_storage.bucket,
            hls_segment_object_paths=segment_object_paths,
        )
        if updated:
            _assert_hls_ready_transition_result(
                media_id=media_id,
                updated=updated,
                playlist_object_path=playlist_object_path,
            )
    except Exception as exc:
        logger.exception(
            "LESSON_VIDEO_READY_FINALIZE_FAILED media_id=%s stage=db_ready_transition playlist=%s segments=%s bucket=%s"
            " error=%s",
            media_id,
            playlist_object_path,
            len(segment_object_paths),
            playback_storage.bucket,
            exc,
        )
        await cleanup_hls_outputs()
        raise

    if not updated:
        await cleanup_hls_outputs()
        logger.warning(
            "LESSON_VIDEO_READY_FINALIZE_FAILED media_id=%s stage=media_asset_missing playlist=%s segments=%s"
            " bucket=%s",
            asset.get("id"),
            playlist_object_path,
            len(segment_object_paths),
            playback_storage.bucket,
        )
        return

    logger.info(
        "LESSON_VIDEO_READY_STATE_RESTORED media_id=%s playlist=%s playback_format=%s state=%s processing_locked_at=%s"
        " next_retry_at=%s segments=%s bucket=%s",
        asset["id"],
        updated.get("playback_object_path"),
        updated.get("playback_format"),
        updated.get("state"),
        updated.get("processing_locked_at"),
        updated.get("next_retry_at"),
        len(segment_object_paths),
        playback_storage.bucket,
    )


async def _transcode_audio_asset(
    asset: dict, consume_attempt: ConsumeAttemptFn
) -> None:
    source_path = asset.get("original_object_path")
    if not source_path:
        raise RuntimeError("Missing source object path")

    source_bucket = asset.get(
        "storage_bucket"
    ) or storage_service.canonical_source_bucket_for_media_asset(asset)
    source_storage = storage_service.get_storage_service(source_bucket)
    output_path = _resolved_audio_output_path(asset, ext="mp3")
    duration: int | None = None
    reused_existing_playback = False

    with tempfile.TemporaryDirectory(prefix="aveli_media_") as temp_dir:
        temp_root = Path(temp_dir)
        input_file = temp_root / f"source{_audio_source_suffix(asset)}"
        output_file = temp_root / "output.mp3"

        logger.info(
            "Audio source materialization starting media_id=%s", asset.get("id")
        )
        await _materialize_source_file(
            asset=asset,
            source_storage=source_storage,
            source_path=source_path,
            destination=input_file,
        )
        logger.info(
            "Audio source materialized media_id=%s path=%s bytes=%s",
            asset.get("id"),
            input_file,
            input_file.stat().st_size,
        )
        source_size, source_sha256 = _hash_file(input_file)
        await _record_pipeline_event(
            asset,
            event_type="source_materialized",
            pipeline_stage="source_materialized",
            asset_state="processing",
            metadata=_pipeline_event_metadata(
                asset,
                source_format=_audio_source_suffix(asset).lstrip("."),
                source_size_bytes=source_size,
                source_sha256=source_sha256,
            ),
        )
        try:
            source_probe = await _probe_audio_info(input_file, label="source")
            _validate_audio_source_probe(
                source_probe,
                source_size_bytes=source_size,
            )
        except AudioProbeError as exc:
            raise UnsupportedAudioSourceError(str(exc)) from exc
        if _audio_source_suffix(asset) == ".mp3" and source_probe.codec != "mp3":
            raise UnsupportedAudioSourceError(
                f"MP3 source extension contains unsupported codec: {source_probe.codec}"
            )
        await consume_attempt()
        await _record_pipeline_event(
            asset,
            event_type="transcode_started",
            pipeline_stage="transcoding",
            asset_state="processing",
            metadata=_pipeline_event_metadata(
                asset,
                source_format=_audio_source_suffix(asset).lstrip("."),
                source_sha256=source_sha256,
                source_codec=source_probe.codec,
                source_sample_rate=source_probe.sample_rate,
                source_channels=source_probe.channels,
                duration_seconds=source_probe.duration_seconds,
                preflight_status="passed",
                target_format="mp3",
            ),
        )
        transcode_started_at = time.monotonic()
        _media_latency_trace(
            asset,
            "worker_transcode_start",
            source_format=_audio_source_suffix(asset).lstrip("."),
            target_format="mp3",
        )
        if _audio_source_suffix(asset) == ".mp3":
            logger.info(
                "Audio source already mp3; skipping transcode media_id=%s input=%s",
                asset.get("id"),
                input_file,
            )
            output_file = input_file
            output_probe = source_probe
        else:
            _ensure_audio_transcode_temp_space(
                temp_root,
                source_probe=source_probe,
            )
            logger.info(
                "Audio ffmpeg transcode starting media_id=%s input=%s output=%s",
                asset.get("id"),
                input_file,
                output_file,
            )
            await _run_ffmpeg_audio(
                input_file,
                output_file,
                duration_seconds=source_probe.duration_seconds,
            )
            logger.info(
                "Audio ffmpeg transcode completed media_id=%s output=%s bytes=%s",
                asset.get("id"),
                output_file,
                output_file.stat().st_size if output_file.exists() else 0,
            )
            try:
                output_probe = await _probe_audio_info(output_file, label="output")
            except AudioProbeError as exc:
                raise RuntimeError("Audio output validation failed: probe failed") from exc
            _validate_transcoded_audio_output(
                source_probe=source_probe,
                output_probe=output_probe,
            )
        _media_latency_trace(
            asset,
            "worker_transcode_end",
            source_format=_audio_source_suffix(asset).lstrip("."),
            target_format="mp3",
            elapsed_ms=int((time.monotonic() - transcode_started_at) * 1000),
            bytes=output_file.stat().st_size if output_file.exists() else None,
        )
        duration = _audio_ready_duration_seconds(output_probe)
        output_size, derived_sha256 = _hash_file(output_file)
        await _record_pipeline_event(
            asset,
            event_type="transcode_completed",
            pipeline_stage="transcoded",
            asset_state="processing",
            metadata=_pipeline_event_metadata(
                asset,
                target_format="mp3",
                source_sha256=source_sha256,
                derived_sha256=derived_sha256,
                source_codec=source_probe.codec,
                source_sample_rate=source_probe.sample_rate,
                source_channels=source_probe.channels,
                output_size_bytes=output_size,
                output_sample_rate=output_probe.sample_rate,
                output_channels=output_probe.channels,
                duration_seconds=duration,
            ),
        )

        reused_existing_playback = await _store_audio_playback_mp3(
            asset=asset,
            storage=source_storage,
            object_path=output_path,
            source=output_file,
            source_sha256=source_sha256,
            derived_sha256=derived_sha256,
            temp_root=temp_root,
        )
        await _record_pipeline_event(
            asset,
            event_type="derived_upload_completed",
            pipeline_stage="derived_uploaded",
            asset_state="processing",
            metadata=_pipeline_event_metadata(
                asset,
                playback_format="mp3",
                content_type="audio/mpeg",
                source_sha256=source_sha256,
                derived_sha256=derived_sha256,
                output_size_bytes=output_size,
                output_sample_rate=output_probe.sample_rate,
                output_channels=output_probe.channels,
                duration_seconds=duration,
                preflight_status="passed",
                reused_existing=reused_existing_playback,
            ),
        )

    await _verify_ready_contract(
        asset=asset,
        playback_storage=source_storage,
        playback_object_path=output_path,
        playback_format="mp3",
        playback_content_type="audio/mpeg",
        duration_seconds=duration,
    )

    updated = await media_assets_repo.mark_media_asset_ready_from_worker(
        media_id=str(asset["id"]),
        playback_object_path=output_path,
        playback_format="mp3",
        duration_seconds=duration,
        codec="mp3",
        playback_storage_bucket=source_storage.bucket,
    )
    if not updated:
        if not reused_existing_playback:
            try:
                await source_storage.delete_object(output_path)
            except storage_service.StorageServiceError as exc:
                logger.warning(
                    "Failed to cleanup derived audio after missing media asset %s (%s): %s",
                    asset.get("id"),
                    output_path,
                    exc,
                )
        logger.info(
            "Media asset missing after audio transcode; derived output finalized media_id=%s output=%s"
            " reused_existing=%s",
            asset.get("id"),
            output_path,
            reused_existing_playback,
        )
        return
    logger.info("Media transcode ready media_id=%s output=%s", asset["id"], output_path)


async def _transcode_cover_asset(
    asset: dict, consume_attempt: ConsumeAttemptFn
) -> None:
    source_path = asset.get("original_object_path")
    if not source_path:
        raise RuntimeError("Missing source object path")

    source_bucket = asset.get(
        "storage_bucket"
    ) or storage_service.canonical_source_bucket_for_media_asset(asset)
    source_storage = storage_service.get_storage_service(source_bucket)
    output_path = _resolved_cover_output_path(asset, ext="jpg")

    with tempfile.TemporaryDirectory(prefix="aveli_cover_") as temp_dir:
        temp_root = Path(temp_dir)
        input_file = temp_root / "cover_source"
        output_file = temp_root / "cover.jpg"

        await _materialize_source_file(
            asset=asset,
            source_storage=source_storage,
            source_path=source_path,
            destination=input_file,
        )
        await consume_attempt()
        await _run_ffmpeg_cover(input_file, output_file)

        public_storage = storage_service.get_storage_service(
            settings.media_public_bucket
        )
        await _upload_derived_file(
            asset=asset,
            storage=public_storage,
            object_path=output_path,
            source=output_file,
            content_type="image/jpeg",
            upsert=True,
            cache_seconds=settings.media_public_cache_seconds,
        )
    await _verify_ready_contract(
        asset=asset,
        playback_storage=public_storage,
        playback_object_path=output_path,
        playback_format="jpg",
        playback_content_type="image/jpeg",
        duration_seconds=None,
        preview_storage=public_storage,
        preview_object_path=output_path,
    )

    result = await media_assets_repo.mark_course_cover_ready_from_worker(
        media_id=str(asset["id"]),
        playback_object_path=output_path,
        playback_storage_bucket=public_storage.bucket,
        playback_format="jpg",
        codec="jpeg",
    )
    if not result.get("updated"):
        try:
            await public_storage.delete_object(output_path)
        except storage_service.StorageServiceError as exc:
            logger.warning(
                "Failed to cleanup derived cover after missing media asset %s (%s): %s",
                asset.get("id"),
                output_path,
                exc,
            )
        logger.info(
            "Media asset missing after cover transcode; cleaned up derived output media_id=%s output=%s",
            asset.get("id"),
            output_path,
        )
        return

    logger.info(
        "Course cover ready media_id=%s output=%s",
        asset["id"],
        output_path,
    )


async def _transcode_profile_media_image_asset(
    asset: dict, consume_attempt: ConsumeAttemptFn
) -> None:
    source_path = asset.get("original_object_path")
    if not source_path:
        raise RuntimeError("Missing source object path")

    source_bucket = asset.get(
        "storage_bucket"
    ) or storage_service.canonical_source_bucket_for_media_asset(asset)
    source_storage = storage_service.get_storage_service(source_bucket)
    output_path = _resolved_profile_media_output_path(asset, ext="jpg")

    with tempfile.TemporaryDirectory(prefix="aveli_profile_media_") as temp_dir:
        temp_root = Path(temp_dir)
        input_file = temp_root / "profile_media_source"
        output_file = temp_root / "profile_media.jpg"

        await _materialize_source_file(
            asset=asset,
            source_storage=source_storage,
            source_path=source_path,
            destination=input_file,
        )
        await consume_attempt()
        await _run_ffmpeg_cover(input_file, output_file)

        public_storage = storage_service.get_storage_service(
            settings.media_public_bucket
        )
        await _upload_derived_file(
            asset=asset,
            storage=public_storage,
            object_path=output_path,
            source=output_file,
            content_type="image/jpeg",
            upsert=True,
            cache_seconds=settings.media_public_cache_seconds,
        )

    await _verify_ready_contract(
        asset=asset,
        playback_storage=public_storage,
        playback_object_path=output_path,
        playback_format="jpg",
        playback_content_type="image/jpeg",
        duration_seconds=None,
        preview_storage=public_storage,
        preview_object_path=output_path,
    )

    updated = await media_assets_repo.mark_media_asset_ready_from_worker(
        media_id=str(asset["id"]),
        playback_object_path=output_path,
        playback_storage_bucket=public_storage.bucket,
        playback_format="jpg",
        codec="jpeg",
    )
    if not updated:
        try:
            await public_storage.delete_object(output_path)
        except storage_service.StorageServiceError as exc:
            logger.warning(
                "Failed to cleanup derived profile media after missing media asset %s (%s): %s",
                asset.get("id"),
                output_path,
                exc,
            )
        logger.info(
            "Media asset missing after profile media transcode; cleaned up derived output media_id=%s output=%s",
            asset.get("id"),
            output_path,
        )
        return

    logger.info(
        "Profile media image ready media_id=%s output=%s",
        asset["id"],
        output_path,
    )


async def _transcode_teacher_presence_asset_image(
    asset: dict, consume_attempt: ConsumeAttemptFn
) -> None:
    source_path = asset.get("original_object_path")
    if not source_path:
        raise RuntimeError("Missing source object path")

    source_bucket = asset.get(
        "storage_bucket"
    ) or storage_service.canonical_upload_bucket_for_media_asset(asset)
    source_storage = storage_service.get_storage_service(source_bucket)
    output_path = _resolved_teacher_presence_asset_output_path(asset, ext="jpg")

    with tempfile.TemporaryDirectory(prefix="aveli_teacher_presence_asset_") as temp_dir:
        temp_root = Path(temp_dir)
        input_file = temp_root / "teacher_presence_asset_source"
        output_file = temp_root / "teacher_presence_asset.jpg"

        await _materialize_source_file(
            asset=asset,
            source_storage=source_storage,
            source_path=source_path,
            destination=input_file,
        )
        await consume_attempt()
        await _run_ffmpeg_teacher_presence_background(input_file, output_file)

        public_storage = storage_service.get_storage_service(
            settings.media_public_bucket
        )
        await _upload_derived_file(
            asset=asset,
            storage=public_storage,
            object_path=output_path,
            source=output_file,
            content_type="image/jpeg",
            upsert=True,
            cache_seconds=settings.media_public_cache_seconds,
        )

    await _verify_ready_contract(
        asset=asset,
        playback_storage=public_storage,
        playback_object_path=output_path,
        playback_format="jpg",
        playback_content_type="image/jpeg",
        duration_seconds=None,
        preview_storage=public_storage,
        preview_object_path=output_path,
    )

    updated = await media_assets_repo.mark_media_asset_ready_from_worker(
        media_id=str(asset["id"]),
        playback_object_path=output_path,
        playback_storage_bucket=public_storage.bucket,
        playback_format="jpg",
        codec="jpeg",
    )
    if not updated:
        try:
            await public_storage.delete_object(output_path)
        except storage_service.StorageServiceError as exc:
            logger.warning(
                "Failed to cleanup derived teacher presence asset after missing media asset %s (%s): %s",
                asset.get("id"),
                output_path,
                exc,
            )
        logger.info(
            "Media asset missing after teacher presence asset transcode; cleaned up derived output media_id=%s"
            " output=%s",
            asset.get("id"),
            output_path,
        )
        return

    logger.info(
        "Teacher Presence Asset image ready media_id=%s output=%s",
        asset["id"],
        output_path,
    )


async def _download_to_file(url: str, destination: Path) -> None:
    timeout = httpx.Timeout(connect=5.0, read=5.0, write=5.0, pool=5.0)
    logger.info(
        "Storage download request started url=%s destination=%s",
        storage_service.redact_http_url(url),
        destination,
    )
    bytes_written = 0
    try:
        async with httpx.AsyncClient(
            timeout=timeout,
            limits=storage_service.storage_http_limits(),
        ) as client:
            async with client.stream("GET", url) as response:
                logger.info(
                    "Storage download response received url=%s status=%s",
                    storage_service.redact_http_url(url),
                    response.status_code,
                )
                if response.status_code == 404:
                    raise SourceNotReadyError("Source object not yet available")
                response.raise_for_status()
                with destination.open("wb") as handle:
                    chunks = response.aiter_bytes(chunk_size=1024 * 1024).__aiter__()
                    while True:
                        try:
                            chunk = await asyncio.wait_for(
                                chunks.__anext__(),
                                timeout=_DOWNLOAD_CHUNK_TIMEOUT_SECONDS,
                            )
                        except StopAsyncIteration:
                            break
                        except TimeoutError as exc:
                            logger.warning(
                                "Storage download stalled url=%s destination=%s timeout_seconds=%s bytes_received=%s",
                                storage_service.redact_http_url(url),
                                destination,
                                _DOWNLOAD_CHUNK_TIMEOUT_SECONDS,
                                bytes_written,
                            )
                            raise storage_service.StorageServiceError(
                                "Timed out waiting for storage download bytes"
                            ) from exc
                        if not chunk:
                            continue
                        bytes_written += len(chunk)
                        logger.info(
                            "Storage download chunk received url=%s destination=%s bytes_received=%s total_bytes=%s",
                            storage_service.redact_http_url(url),
                            destination,
                            len(chunk),
                            bytes_written,
                        )
                        handle.write(chunk)
    except httpx.HTTPError as exc:
        logger.warning(
            "Storage download request failed url=%s destination=%s error=%s",
            storage_service.redact_http_url(url),
            destination,
            exc,
        )
        raise storage_service.StorageServiceError(
            "Failed to download storage object"
        ) from exc

    if not destination.exists():
        raise storage_service.StorageServiceError(
            f"Storage download did not create file: {destination}"
        )
    final_size = destination.stat().st_size
    if final_size <= 0:
        raise storage_service.StorageServiceError(
            f"Storage download produced empty file: {destination}"
        )
    logger.info(
        "Storage download completed destination=%s bytes=%s streamed_bytes=%s",
        destination,
        final_size,
        bytes_written,
    )


async def _upload_file(url: str, source: Path, headers: dict[str, str] | None) -> None:
    upload_headers = dict(headers or {})
    if not source.exists():
        raise storage_service.StorageServiceError(
            f"Upload source file missing: {source}"
        )
    source_size = source.stat().st_size
    if source_size <= 0:
        raise storage_service.StorageServiceError(f"Upload source file empty: {source}")

    async def _file_stream(path: Path, chunk_size: int = 1024 * 1024):
        with path.open("rb") as handle:
            while True:
                chunk = await asyncio.to_thread(handle.read, chunk_size)
                if not chunk:
                    break
                yield chunk

    logger.info(
        "Storage upload request started url=%s source=%s bytes=%s",
        storage_service.redact_http_url(url),
        source,
        source_size,
    )
    try:
        async with httpx.AsyncClient(
            timeout=storage_service.storage_http_timeout(),
            limits=storage_service.storage_http_limits(),
        ) as client:
            response = await client.put(
                url, headers=upload_headers, content=_file_stream(source)
            )
    except httpx.HTTPError as exc:
        logger.warning(
            "Storage upload request failed url=%s source=%s error=%s",
            storage_service.redact_http_url(url),
            source,
            exc,
        )
        raise storage_service.StorageServiceError(
            "Failed to upload storage object"
        ) from exc
    logger.info(
        "Storage upload request completed url=%s source=%s status=%s",
        storage_service.redact_http_url(url),
        source,
        response.status_code,
    )
    if response.status_code >= 400:
        raise storage_service.StorageServiceError(
            f"Upload failed with status {response.status_code}",
            status_code=response.status_code,
        )


def _ffmpeg_executable() -> str:
    configured = os.environ.get("FFMPEG_BINARY")
    if configured:
        return configured
    discovered = shutil.which("ffmpeg")
    if discovered:
        return discovered
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return "ffmpeg"


def _ffprobe_executable() -> str | None:
    configured = os.environ.get("FFPROBE_BINARY")
    if configured:
        return configured
    return shutil.which("ffprobe")


def _redact_subprocess_command(command: list[str]) -> list[str]:
    return [
        storage_service.redact_http_url(item)
        if item.startswith(("http://", "https://"))
        else item
        for item in command
    ]


async def _run_subprocess(
    command: list[str],
    *,
    label: str,
    timeout_seconds: float,
    allow_nonzero: bool = False,
) -> tuple[int, str, str]:
    logger.info(
        "%s subprocess starting command=%s",
        label,
        _redact_subprocess_command(command),
    )
    started_at = time.monotonic()

    def _run() -> subprocess.CompletedProcess[bytes]:
        return subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
            timeout=timeout_seconds,
        )

    try:
        result = await asyncio.to_thread(_run)
    except FileNotFoundError as exc:
        raise RuntimeError(f"{label} binary not found: {command[0]}") from exc
    except subprocess.TimeoutExpired as exc:
        elapsed_seconds = time.monotonic() - started_at
        logger.warning(
            "%s subprocess timed out timeout_seconds=%s elapsed_seconds=%.3f",
            label,
            timeout_seconds,
            elapsed_seconds,
        )
        raise SubprocessTimeoutError(
            f"{label} timed out after {timeout_seconds:g}s"
        ) from exc

    elapsed_seconds = time.monotonic() - started_at
    stdout = result.stdout.decode("utf-8", errors="ignore")
    stderr = result.stderr.decode("utf-8", errors="ignore")
    logger.info(
        "%s subprocess completed returncode=%s elapsed_seconds=%.3f stdout=%s stderr=%s",
        label,
        result.returncode,
        elapsed_seconds,
        _truncate(stdout or "<empty>"),
        _truncate(stderr or "<empty>"),
    )
    if result.returncode != 0 and not allow_nonzero:
        raise RuntimeError(_truncate(stderr or stdout or f"{label} failed"))
    return int(result.returncode or 0), stdout, stderr


async def _run_ffmpeg_audio(
    input_path: Path,
    output_path: Path,
    *,
    duration_seconds: int | float | None = None,
) -> None:
    if not input_path.exists() or input_path.stat().st_size <= 0:
        raise RuntimeError(f"ffmpeg audio input missing or empty: {input_path}")
    timeout_seconds = _ffmpeg_audio_timeout_seconds(duration_seconds)
    logger.info(
        "Running ffmpeg audio input=%s input_bytes=%s output=%s timeout_seconds=%.3f",
        input_path,
        input_path.stat().st_size,
        output_path,
        timeout_seconds,
    )
    command = [
        _ffmpeg_executable(),
        "-hide_banner",
        "-nostdin",
        "-y",
        "-i",
        str(input_path),
        "-map_metadata",
        "-1",
        "-vn",
        "-c:a",
        "libmp3lame",
        "-b:a",
        _AUDIO_OUTPUT_BITRATE,
        "-ar",
        str(_AUDIO_OUTPUT_SAMPLE_RATE),
        "-ac",
        str(_AUDIO_OUTPUT_CHANNELS),
        str(output_path),
    ]
    try:
        await _run_subprocess(
            command,
            label="ffmpeg audio",
            timeout_seconds=timeout_seconds,
        )
    except SubprocessTimeoutError as exc:
        raise MediaTranscodeTimeoutError("transcode timeout") from exc
    if not output_path.exists() or output_path.stat().st_size <= 0:
        raise RuntimeError(f"ffmpeg audio output missing or empty: {output_path}")


async def _run_ffmpeg_cover(input_path: Path, output_path: Path) -> None:
    if not input_path.exists() or input_path.stat().st_size <= 0:
        raise RuntimeError(f"ffmpeg cover input missing or empty: {input_path}")
    logger.info(
        "Running ffmpeg cover input=%s input_bytes=%s output=%s",
        input_path,
        input_path.stat().st_size,
        output_path,
    )
    command = [
        _ffmpeg_executable(),
        "-hide_banner",
        "-nostdin",
        "-y",
        "-i",
        str(input_path),
        "-map_metadata",
        "-1",
        "-vf",
        "scale='min(1920,iw)':-2",
        "-q:v",
        "3",
        "-frames:v",
        "1",
        "-update",
        "1",
        str(output_path),
    ]
    await _run_subprocess(
        command,
        label="ffmpeg cover",
        timeout_seconds=_FFMPEG_TIMEOUT_SECONDS,
    )
    if not output_path.exists() or output_path.stat().st_size <= 0:
        raise RuntimeError(f"ffmpeg cover output missing or empty: {output_path}")


async def _probe_teacher_presence_background_dimensions(
    input_path: Path,
) -> tuple[int, int]:
    ffprobe = _ffprobe_executable()
    if ffprobe is None:
        raise RuntimeError("teacher presence background probe requires ffprobe")
    command = [
        ffprobe,
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=width,height",
        "-of",
        "json",
        str(input_path),
    ]
    _, stdout, _ = await _run_subprocess(
        command,
        label="ffprobe teacher presence background",
        timeout_seconds=_FFPROBE_TIMEOUT_SECONDS,
    )
    try:
        payload = json.loads(stdout or "{}")
    except json.JSONDecodeError as exc:
        raise RuntimeError("teacher presence background probe returned invalid json") from exc
    streams = payload.get("streams") if isinstance(payload, dict) else None
    stream = streams[0] if isinstance(streams, list) and streams else None
    try:
        width = int((stream or {}).get("width") or 0)
        height = int((stream or {}).get("height") or 0)
    except (TypeError, ValueError):
        width, height = 0, 0
    if width <= 0 or height <= 0:
        raise RuntimeError("teacher presence background probe found no image dimensions")
    return width, height


async def _run_ffmpeg_teacher_presence_background(
    input_path: Path, output_path: Path
) -> None:
    if not input_path.exists() or input_path.stat().st_size <= 0:
        raise RuntimeError(
            f"ffmpeg teacher presence background input missing or empty: {input_path}"
        )
    width, height = await _probe_teacher_presence_background_dimensions(input_path)
    if (
        width < _TEACHER_PRESENCE_BACKGROUND_MIN_WIDTH
        or height < _TEACHER_PRESENCE_BACKGROUND_MIN_HEIGHT
    ):
        raise TeacherPresenceBackgroundTooSmallError(
            f"Teacher presence background source {width}x{height} is below the "
            f"{_TEACHER_PRESENCE_BACKGROUND_MIN_WIDTH}x"
            f"{_TEACHER_PRESENCE_BACKGROUND_MIN_HEIGHT} minimum"
        )
    logger.info(
        "Running ffmpeg teacher presence background input=%s input_bytes=%s "
        "source=%sx%s output=%s",
        input_path,
        input_path.stat().st_size,
        width,
        height,
        output_path,
    )
    command = [
        _ffmpeg_executable(),
        "-hide_banner",
        "-nostdin",
        "-y",
        "-i",
        str(input_path),
        "-map_metadata",
        "-1",
        "-vf",
        _TEACHER_PRESENCE_BACKGROUND_FILTER,
        "-q:v",
        "3",
        "-frames:v",
        "1",
        "-update",
        "1",
        str(output_path),
    ]
    await _run_subprocess(
        command,
        label="ffmpeg teacher presence background",
        timeout_seconds=_FFMPEG_TIMEOUT_SECONDS,
    )
    if not output_path.exists() or output_path.stat().st_size <= 0:
        raise RuntimeError(
            f"ffmpeg teacher presence background output missing or empty: {output_path}"
        )


def _hls_video_pixel_count(stream_info: dict[str, Any] | None) -> int | None:
    if not stream_info:
        return None
    try:
        width = int(stream_info.get("width") or 0)
        height = int(stream_info.get("height") or 0)
    except (TypeError, ValueError):
        return None
    if width <= 0 or height <= 0:
        return None
    return width * height


def _hls_filter_count(video_filter: str | None) -> int:
    if not video_filter:
        return 0
    return len([item for item in video_filter.split(",") if item.strip()])


def _hls_transpose_count(video_filter: str | None) -> int:
    if not video_filter:
        return 0
    return sum(
        1
        for item in video_filter.split(",")
        if item.strip().lower().startswith("transpose=")
    )


def _ffmpeg_audio_timeout_seconds(duration_seconds: int | float | None) -> float:
    if duration_seconds is None:
        return _FFMPEG_AUDIO_MIN_TIMEOUT_SECONDS
    try:
        duration = float(duration_seconds)
    except (TypeError, ValueError):
        return _FFMPEG_AUDIO_MIN_TIMEOUT_SECONDS
    if not math.isfinite(duration) or duration <= 0:
        return _FFMPEG_AUDIO_MIN_TIMEOUT_SECONDS
    return min(
        _FFMPEG_AUDIO_MAX_TIMEOUT_SECONDS,
        max(
            _FFMPEG_AUDIO_MIN_TIMEOUT_SECONDS,
            duration * _FFMPEG_AUDIO_DURATION_TIMEOUT_FACTOR,
        ),
    )


def _ffmpeg_hls_base_timeout_seconds(duration_seconds: int | float | None) -> float:
    if duration_seconds is None:
        return _FFMPEG_HLS_FALLBACK_TIMEOUT_SECONDS
    duration = max(float(duration_seconds), 0.0)
    return max(
        _FFMPEG_HLS_MIN_TIMEOUT_SECONDS,
        min(
            duration * _FFMPEG_HLS_DURATION_TIMEOUT_FACTOR,
            _FFMPEG_HLS_MAX_TIMEOUT_SECONDS,
        ),
    )


def _ffmpeg_hls_timeout_seconds(
    duration_seconds: int | float | None,
    *,
    stream_info: dict[str, Any] | None = None,
    processing_mode: str = "copy",
    video_filter: str | None = None,
) -> float:
    base_timeout = _ffmpeg_hls_base_timeout_seconds(duration_seconds)
    if str(processing_mode or "").strip().lower() == "copy":
        return base_timeout

    duration = (
        float(duration_seconds)
        if duration_seconds is not None and float(duration_seconds) > 0
        else 0.0
    )
    pixel_count = _hls_video_pixel_count(stream_info)
    pixel_factor = (
        min(max(pixel_count / _FFMPEG_HLS_REFERENCE_PIXEL_COUNT, 0.5), 4.0)
        if pixel_count is not None
        else 1.0
    )
    filter_count = _hls_filter_count(video_filter)
    transpose_count = _hls_transpose_count(video_filter)
    filter_factor = 1.0 + (0.2 * filter_count) + (0.15 * transpose_count)
    encode_estimate = (
        max(duration, 60.0)
        * _FFMPEG_HLS_ENCODE_SECONDS_PER_SOURCE_SECOND
        * pixel_factor
        * filter_factor
        * _FFMPEG_HLS_SHARED_CPU_FACTOR
    )
    return min(
        _FFMPEG_HLS_MAX_TIMEOUT_SECONDS,
        max(base_timeout, encode_estimate),
    )


def _normalize_codec(value: Any) -> str:
    return str(value or "").strip().lower()


def _normalize_rotation_degrees(value: Any) -> int:
    if value is None:
        return 0
    try:
        return int(round(float(value))) % 360
    except (TypeError, ValueError):
        return 0


def _stream_rotation_degrees(video_stream: dict[str, Any]) -> int:
    tags = video_stream.get("tags")
    if isinstance(tags, dict):
        rotation = _normalize_rotation_degrees(tags.get("rotate"))
        if rotation:
            return rotation
    side_data_list = video_stream.get("side_data_list")
    if isinstance(side_data_list, list):
        for side_data in side_data_list:
            if not isinstance(side_data, dict):
                continue
            rotation = _normalize_rotation_degrees(side_data.get("rotation"))
            if rotation:
                return rotation
    return 0


def _display_dimensions_from_stream_info(
    stream_info: dict[str, Any],
) -> tuple[int, int] | None:
    try:
        width = int(stream_info.get("width") or 0)
        height = int(stream_info.get("height") or 0)
    except (TypeError, ValueError):
        return None
    if width <= 0 or height <= 0:
        return None
    rotation = _normalize_rotation_degrees(stream_info.get("rotation_degrees"))
    if rotation in {90, 270}:
        return height, width
    return width, height


def _display_orientation_from_dimensions(
    dimensions: tuple[int, int] | None,
) -> str | None:
    if dimensions is None:
        return None
    width, height = dimensions
    if width == height:
        return None
    return "portrait" if height > width else "landscape"


def _hls_orientation_normalization_filter(
    stream_info: dict[str, Any],
) -> str | None:
    filters = _hls_rotation_metadata_normalization_filters(stream_info)
    if not filters:
        return None
    return ",".join(filters)


def _hls_rotation_metadata_normalization_filters(
    stream_info: dict[str, Any],
) -> list[str]:
    rotation = _normalize_rotation_degrees(stream_info.get("rotation_degrees"))
    if rotation == 90:
        return ["transpose=cclock"]
    if rotation == 180:
        return ["transpose=clock", "transpose=clock"]
    if rotation == 270:
        return ["transpose=clock"]
    return []


def _hls_requires_pixel_normalization(
    stream_info: dict[str, Any],
) -> bool:
    return _normalize_rotation_degrees(stream_info.get("rotation_degrees")) != 0


def _hls_copy_mode_compatible(stream_info: dict[str, Any]) -> bool:
    return (
        _normalize_codec(stream_info.get("video_codec")) == "h264"
        and _normalize_codec(stream_info.get("pixel_format")) == "yuv420p"
        and _normalize_codec(stream_info.get("audio_codec")) == "aac"
    )


def _hls_processing_mode(
    stream_info: dict[str, Any],
) -> str:
    if _hls_requires_pixel_normalization(stream_info):
        return "encode"
    return "copy" if _hls_copy_mode_compatible(stream_info) else "encode"


def _hls_expected_output_dimensions_from_source(
    stream_info: dict[str, Any],
) -> tuple[int, int]:
    dimensions = _display_dimensions_from_stream_info(stream_info)
    if dimensions is None:
        raise RuntimeError(
            "HLS output validation failed: source dimensions unavailable"
        )
    return dimensions


def _physical_dimensions_from_stream_info(
    stream_info: dict[str, Any],
) -> tuple[int, int] | None:
    try:
        width = int(stream_info.get("width") or 0)
        height = int(stream_info.get("height") or 0)
    except (TypeError, ValueError):
        return None
    if width <= 0 or height <= 0:
        return None
    return width, height


def _hls_stream_info_from_ffprobe_payload(payload: dict[str, Any]) -> dict[str, Any]:
    streams = payload.get("streams")
    if not isinstance(streams, list):
        streams = []
    video_stream = next(
        (
            stream
            for stream in streams
            if isinstance(stream, dict) and stream.get("codec_type") == "video"
        ),
        {},
    )
    audio_stream = next(
        (
            stream
            for stream in streams
            if isinstance(stream, dict) and stream.get("codec_type") == "audio"
        ),
        {},
    )
    return {
        "video_codec": video_stream.get("codec_name"),
        "pixel_format": video_stream.get("pix_fmt"),
        "audio_codec": audio_stream.get("codec_name"),
        "width": video_stream.get("width"),
        "height": video_stream.get("height"),
        "rotation_degrees": _stream_rotation_degrees(video_stream),
        "video_bitrate": video_stream.get("bit_rate"),
        "audio_bitrate": audio_stream.get("bit_rate"),
        "container_bitrate": (
            payload.get("format", {}).get("bit_rate")
            if isinstance(payload.get("format"), dict)
            else None
        ),
    }


def _duration_from_ffprobe_payload(payload: dict[str, Any]) -> int | None:
    raw_duration = (
        payload.get("format", {}).get("duration")
        if isinstance(payload.get("format"), dict)
        else None
    )
    if raw_duration is None:
        return None
    try:
        return int(float(raw_duration))
    except (TypeError, ValueError):
        return None


def _duration_float_from_ffprobe_payload(payload: dict[str, Any]) -> float | None:
    raw_duration = (
        payload.get("format", {}).get("duration")
        if isinstance(payload.get("format"), dict)
        else None
    )
    candidates = [raw_duration]
    streams = payload.get("streams")
    if isinstance(streams, list):
        candidates.extend(
            stream.get("duration")
            for stream in streams
            if isinstance(stream, dict) and stream.get("codec_type") == "audio"
        )
    for candidate in candidates:
        if candidate is None:
            continue
        try:
            duration = float(candidate)
        except (TypeError, ValueError):
            continue
        if duration > 0:
            return duration
    return None


def _parse_positive_int(value: Any) -> int | None:
    try:
        parsed = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


def _audio_probe_info_from_ffprobe_payload(
    payload: dict[str, Any],
    *,
    label: str,
) -> AudioProbeInfo:
    streams = payload.get("streams")
    if not isinstance(streams, list):
        raise AudioProbeError(f"{label} audio probe did not return streams")

    audio_streams = [
        stream
        for stream in streams
        if isinstance(stream, dict) and stream.get("codec_type") == "audio"
    ]
    video_streams = [
        stream
        for stream in streams
        if isinstance(stream, dict) and stream.get("codec_type") == "video"
    ]
    if not audio_streams:
        raise AudioProbeError(f"{label} has no audio stream")

    cover_art_streams = []
    for stream in video_streams:
        disposition = stream.get("disposition")
        attached_pic = (
            disposition.get("attached_pic")
            if isinstance(disposition, dict)
            else None
        )
        if str(attached_pic or "").strip().lower() in {"1", "true"}:
            cover_art_streams.append(stream)
    if len(video_streams) != len(cover_art_streams):
        raise AudioProbeError(f"{label} contains a non-cover-art video stream")

    audio_stream = audio_streams[0]
    codec = str(audio_stream.get("codec_name") or "").strip().lower()
    if not codec:
        raise AudioProbeError(f"{label} audio codec is missing")

    sample_rate = _parse_positive_int(audio_stream.get("sample_rate"))
    if sample_rate is None:
        raise AudioProbeError(f"{label} audio sample rate is missing")

    channels = _parse_positive_int(audio_stream.get("channels"))
    if channels is None:
        raise AudioProbeError(f"{label} audio channel count is missing")

    duration = _duration_float_from_ffprobe_payload(payload)
    if duration is None:
        raise AudioProbeError(f"{label} duration is missing or zero")

    return AudioProbeInfo(
        codec=codec,
        duration_seconds=duration,
        sample_rate=sample_rate,
        channels=channels,
        audio_stream_count=len(audio_streams),
        video_stream_count=len(video_streams),
        cover_art_video_stream_count=len(cover_art_streams),
    )


async def _probe_audio_info(path: Path, *, label: str) -> AudioProbeInfo:
    if not path.exists() or path.stat().st_size <= 0:
        raise AudioProbeError(f"{label} audio probe input missing or empty")

    ffprobe = _ffprobe_executable()
    if ffprobe is None:
        raise AudioProbeError(f"{label} audio probe requires ffprobe")

    command = [
        ffprobe,
        "-v",
        "error",
        "-show_format",
        "-show_streams",
        "-of",
        "json",
        str(path),
    ]
    try:
        _, stdout, _ = await _run_subprocess(
            command,
            label=f"ffprobe {label} audio info",
            timeout_seconds=_FFPROBE_TIMEOUT_SECONDS,
        )
        payload = json.loads(stdout or "{}")
    except (RuntimeError, json.JSONDecodeError) as exc:
        raise AudioProbeError(f"{label} audio probe failed") from exc
    return _audio_probe_info_from_ffprobe_payload(payload, label=label)


def _configured_max_audio_source_bytes() -> int:
    return max(1, int(settings.media_upload_max_audio_bytes))


def _validate_audio_source_probe(
    probe: AudioProbeInfo,
    *,
    source_size_bytes: int | None = None,
) -> None:
    if probe.codec not in _SUPPORTED_AUDIO_SOURCE_CODECS:
        raise UnsupportedAudioSourceError(
            f"Unsupported audio source codec: {probe.codec}"
        )
    if source_size_bytes is not None:
        if source_size_bytes <= 0:
            raise UnsupportedAudioSourceError("Audio source file is empty")
        if source_size_bytes > _configured_max_audio_source_bytes():
            raise UnsupportedAudioSourceError(
                "Audio source exceeds configured max audio upload size"
            )
    if (
        not math.isfinite(probe.duration_seconds)
        or probe.duration_seconds < _AUDIO_SOURCE_MIN_DURATION_SECONDS
        or probe.duration_seconds > _AUDIO_SOURCE_MAX_DURATION_SECONDS
    ):
        raise UnsupportedAudioSourceError(
            f"Unsupported audio source duration: {probe.duration_seconds}"
        )
    if (
        probe.sample_rate < _AUDIO_SOURCE_MIN_SAMPLE_RATE
        or probe.sample_rate > _AUDIO_SOURCE_MAX_SAMPLE_RATE
    ):
        raise UnsupportedAudioSourceError(
            f"Unsupported audio source sample rate: {probe.sample_rate}"
        )
    if probe.channels < 1 or probe.channels > _AUDIO_SOURCE_MAX_CHANNELS:
        raise UnsupportedAudioSourceError(
            f"Unsupported audio source channel count: {probe.channels}"
        )
    if probe.codec in _SUPPORTED_PCM_AUDIO_SOURCE_CODECS:
        if probe.sample_rate > _PCM_AUDIO_SOURCE_MAX_SAMPLE_RATE:
            raise UnsupportedAudioSourceError(
                f"Unsupported PCM WAV source sample rate: {probe.sample_rate}"
            )
        if probe.channels > _PCM_AUDIO_SOURCE_MAX_CHANNELS:
            raise UnsupportedAudioSourceError(
                f"Unsupported PCM WAV source channel count: {probe.channels}"
            )


def _estimated_audio_output_bytes(probe: AudioProbeInfo) -> int:
    return max(
        1,
        int(
            math.ceil(
                probe.duration_seconds
                * (_AUDIO_OUTPUT_BITRATE_BITS_PER_SECOND / 8)
            )
        ),
    )


def _required_audio_transcode_free_bytes(probe: AudioProbeInfo) -> int:
    return max(
        _AUDIO_TRANSCODE_MIN_TEMP_FREE_BYTES,
        _estimated_audio_output_bytes(probe) * _AUDIO_TRANSCODE_TEMP_FREE_MULTIPLIER,
    )


def _ensure_audio_transcode_temp_space(
    temp_root: Path,
    *,
    source_probe: AudioProbeInfo,
) -> None:
    required_bytes = _required_audio_transcode_free_bytes(source_probe)
    free_bytes = shutil.disk_usage(temp_root).free
    if free_bytes < required_bytes:
        raise UnsupportedAudioSourceError(
            "Insufficient temp disk space for audio transcode"
        )


def _validate_transcoded_audio_output(
    *,
    source_probe: AudioProbeInfo,
    output_probe: AudioProbeInfo,
) -> None:
    if output_probe.codec != "mp3":
        raise RuntimeError("Audio output validation failed: codec is not mp3")
    if output_probe.sample_rate != _AUDIO_OUTPUT_SAMPLE_RATE:
        raise RuntimeError(
            "Audio output validation failed: sample rate is not 44100"
        )
    if output_probe.channels != _AUDIO_OUTPUT_CHANNELS:
        raise RuntimeError("Audio output validation failed: channel count is not 2")
    if output_probe.video_stream_count:
        raise RuntimeError("Audio output validation failed: output contains video")
    tolerance = max(2.0, source_probe.duration_seconds * 0.02)
    if abs(output_probe.duration_seconds - source_probe.duration_seconds) > tolerance:
        raise RuntimeError("Audio output validation failed: duration drift exceeded")


def _audio_ready_duration_seconds(probe: AudioProbeInfo) -> int:
    return max(1, int(round(probe.duration_seconds)))


def _hls_stream_info_from_ffmpeg_output(output: str) -> dict[str, Any]:
    video_match = _FFMPEG_VIDEO_STREAM_RE.search(output)
    audio_match = _FFMPEG_AUDIO_STREAM_RE.search(output)
    rotation_match = _FFMPEG_ROTATION_RE.search(output)
    return {
        "video_codec": video_match.group("codec") if video_match else None,
        "pixel_format": video_match.group("pix_fmt") if video_match else None,
        "audio_codec": audio_match.group("codec") if audio_match else None,
        "width": int(video_match.group("width")) if video_match else None,
        "height": int(video_match.group("height")) if video_match else None,
        "rotation_degrees": _normalize_rotation_degrees(
            rotation_match.group("rotation") if rotation_match else None
        ),
        "video_bitrate": None,
        "audio_bitrate": None,
        "container_bitrate": None,
    }


def _local_ffmpeg_input_path(input_source: str | Path) -> Path | None:
    if isinstance(input_source, Path):
        return input_source
    normalized = str(input_source).strip()
    if normalized.startswith(("http://", "https://")):
        return None
    return Path(normalized)


def _ffmpeg_input_display(
    input_source: str | Path,
    input_label: str | None = None,
) -> str:
    if input_label:
        return input_label
    raw = str(input_source)
    if raw.startswith(("http://", "https://")):
        return storage_service.redact_http_url(raw)
    return raw


def _ensure_ffmpeg_input_readable(input_source: str | Path, *, context: str) -> None:
    if not str(input_source).strip():
        raise RuntimeError(f"{context} input is missing")
    local_path = _local_ffmpeg_input_path(input_source)
    if local_path is not None and (
        not local_path.exists() or local_path.stat().st_size <= 0
    ):
        raise RuntimeError(f"{context} input missing or empty: {local_path}")


def _ffmpeg_input_bytes(input_source: str | Path) -> int | None:
    local_path = _local_ffmpeg_input_path(input_source)
    if local_path is None:
        return None
    return local_path.stat().st_size


async def _probe_hls_media_info(input_source: str | Path) -> dict[str, Any]:
    _ensure_ffmpeg_input_readable(input_source, context="HLS media probe")

    ffprobe = _ffprobe_executable()
    if ffprobe is not None:
        command = [
            ffprobe,
            "-v",
            "error",
            "-show_format",
            "-show_streams",
            "-of",
            "json",
            str(input_source),
        ]
        try:
            _, stdout, _ = await _run_subprocess(
                command,
                label="ffprobe HLS media info",
                timeout_seconds=_FFPROBE_TIMEOUT_SECONDS,
            )
            payload = json.loads(stdout or "{}")
            return {
                "duration_seconds": _duration_from_ffprobe_payload(payload),
                "stream_info": _hls_stream_info_from_ffprobe_payload(payload),
            }
        except (RuntimeError, json.JSONDecodeError) as exc:
            logger.warning(
                "ffprobe HLS media info failed input=%s error=%s",
                _ffmpeg_input_display(input_source),
                exc,
            )

    command = [
        _ffmpeg_executable(),
        "-hide_banner",
        "-nostdin",
        "-i",
        str(input_source),
    ]
    _, stdout, stderr = await _run_subprocess(
        command,
        label="ffmpeg HLS media info",
        timeout_seconds=_FFPROBE_TIMEOUT_SECONDS,
        allow_nonzero=True,
    )
    output = stderr or stdout
    return {
        "duration_seconds": _parse_duration_seconds(output),
        "stream_info": _hls_stream_info_from_ffmpeg_output(output),
    }


async def _probe_hls_stream_info(path: Path) -> dict[str, Any]:
    return (await _probe_hls_media_info(path))["stream_info"]


async def _run_ffmpeg_hls(
    input_source: str | Path,
    playlist_path: Path,
    *,
    duration_seconds: int | None = None,
    stream_info: dict[str, Any] | None = None,
    input_label: str | None = None,
) -> None:
    _ensure_ffmpeg_input_readable(input_source, context="ffmpeg HLS")
    playlist_path.parent.mkdir(parents=True, exist_ok=True)
    segment_pattern = playlist_path.parent / "segment_%05d.ts"
    resolved_stream_info = (
        stream_info or (await _probe_hls_media_info(input_source))["stream_info"]
    )
    processing_mode = _hls_processing_mode(
        resolved_stream_info,
    )
    video_filter = _hls_orientation_normalization_filter(
        resolved_stream_info,
    )
    timeout_seconds = _ffmpeg_hls_timeout_seconds(
        duration_seconds,
        stream_info=resolved_stream_info,
        processing_mode=processing_mode,
        video_filter=video_filter,
    )
    pixel_count = _hls_video_pixel_count(resolved_stream_info)
    filter_count = _hls_filter_count(video_filter)
    transpose_count = _hls_transpose_count(video_filter)
    input_is_remote = _local_ffmpeg_input_path(input_source) is None
    input_kind = "remote" if input_is_remote else "local"
    logger.info(
        "LESSON_VIDEO_HLS_ADAPTIVE_TIMEOUT duration_seconds=%s processing_mode=%s width=%s height=%s pixel_count=%s"
        " video_filter=%s filter_count=%s transpose_count=%s shared_cpu_factor=%s input_kind=%s timeout_seconds=%s",
        duration_seconds,
        processing_mode,
        resolved_stream_info.get("width"),
        resolved_stream_info.get("height"),
        pixel_count,
        video_filter,
        filter_count,
        transpose_count,
        _FFMPEG_HLS_SHARED_CPU_FACTOR,
        input_kind,
        timeout_seconds,
    )
    logger.info(
        "Running ffmpeg HLS input=%s input_bytes=%s input_kind=%s playlist=%s duration_seconds=%s timeout_seconds=%s"
        " mode=%s video_filter=%s stream_info=%s",
        _ffmpeg_input_display(input_source, input_label),
        _ffmpeg_input_bytes(input_source),
        input_kind,
        playlist_path,
        duration_seconds,
        timeout_seconds,
        processing_mode,
        video_filter,
        resolved_stream_info,
    )
    command = [
        _ffmpeg_executable(),
        "-hide_banner",
        "-nostdin",
        "-y",
        "-threads",
        "0",
        "-noautorotate",
        "-i",
        str(input_source),
        "-map_metadata",
        "-1",
    ]
    if video_filter is not None:
        command.extend(["-vf", video_filter])
    if processing_mode == "copy":
        command.extend(
            [
                "-c:v",
                "copy",
                "-c:a",
                "copy",
            ]
        )
    else:
        command.extend(
            [
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-profile:v",
                "main",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-b:a",
                "128k",
            ]
        )
    command.extend(
        [
            "-f",
            "hls",
            "-hls_time",
            "6",
            "-hls_playlist_type",
            "vod",
            "-hls_flags",
            "independent_segments",
            "-hls_segment_filename",
            str(segment_pattern),
            str(playlist_path),
        ]
    )
    try:
        await _run_subprocess(
            command,
            label="ffmpeg HLS",
            timeout_seconds=timeout_seconds,
        )
    except SubprocessTimeoutError as exc:
        raise MediaTranscodeTimeoutError("transcode timeout") from exc
    if not playlist_path.exists() or playlist_path.stat().st_size <= 0:
        raise RuntimeError(f"ffmpeg HLS playlist missing or empty: {playlist_path}")


async def _validate_local_hls_output(
    *,
    playlist_file: Path,
    segment_outputs: list[tuple[Path, str]],
    source_stream_info: dict[str, Any],
    duration_seconds: int | None,
) -> None:
    if not segment_outputs:
        raise RuntimeError("HLS output validation failed: segments are missing")

    expected_dimensions = _hls_expected_output_dimensions_from_source(
        source_stream_info
    )
    try:
        probe = await _probe_hls_media_info(playlist_file)
    except Exception as exc:
        raise RuntimeError("HLS output validation failed: ffprobe failed") from exc

    output_stream_info = probe["stream_info"]
    output_rotation = _normalize_rotation_degrees(
        output_stream_info.get("rotation_degrees")
    )
    if output_rotation != 0:
        raise RuntimeError(
            "HLS output validation failed: output rotation metadata remains"
        )

    output_dimensions = _physical_dimensions_from_stream_info(output_stream_info)
    if output_dimensions is None:
        raise RuntimeError(
            "HLS output validation failed: output dimensions unavailable"
        )
    if output_dimensions != expected_dimensions:
        raise RuntimeError(
            "HLS output validation failed: output dimensions mismatch "
            f"expected={expected_dimensions[0]}x{expected_dimensions[1]} "
            f"actual={output_dimensions[0]}x{output_dimensions[1]}"
        )

    timeout_seconds = _ffmpeg_hls_timeout_seconds(
        duration_seconds,
        stream_info=output_stream_info,
        processing_mode="encode",
        video_filter=None,
    )
    command = [
        _ffmpeg_executable(),
        "-hide_banner",
        "-nostdin",
        "-v",
        "error",
        "-xerror",
        "-err_detect",
        "explode",
        "-i",
        str(playlist_file),
        "-f",
        "null",
        "-",
    ]
    try:
        await _run_subprocess(
            command,
            label="ffmpeg HLS validation decode",
            timeout_seconds=timeout_seconds,
        )
    except Exception as exc:
        raise RuntimeError(
            "HLS output validation failed: generated playlist is not decodable"
        ) from exc


def _parse_duration_seconds(output: str) -> int | None:
    match = _DURATION_RE.search(output)
    if not match:
        return None
    hours = int(match.group("hours"))
    minutes = int(match.group("minutes"))
    seconds = float(match.group("seconds"))
    return int((hours * 3600) + (minutes * 60) + seconds)


async def _probe_duration(path: Path) -> int | None:
    if not path.exists() or path.stat().st_size <= 0:
        raise RuntimeError(f"duration probe input missing or empty: {path}")

    ffprobe = _ffprobe_executable()
    if ffprobe is not None:
        command = [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ]
        try:
            _, stdout, _ = await _run_subprocess(
                command,
                label="ffprobe duration",
                timeout_seconds=_FFPROBE_TIMEOUT_SECONDS,
            )
        except RuntimeError as exc:
            logger.warning("ffprobe duration failed path=%s error=%s", path, exc)
        else:
            raw = stdout.strip()
            if raw:
                try:
                    return int(float(raw))
                except ValueError:
                    logger.warning(
                        "ffprobe duration was not numeric path=%s raw=%s", path, raw
                    )

    command = [
        _ffmpeg_executable(),
        "-hide_banner",
        "-i",
        str(path),
    ]
    _, stdout, stderr = await _run_subprocess(
        command,
        label="ffmpeg duration",
        timeout_seconds=_FFPROBE_TIMEOUT_SECONDS,
        allow_nonzero=True,
    )
    return _parse_duration_seconds(stderr or stdout)


async def _run_worker_forever() -> None:
    from ..db import pool

    await pool.open(wait=True)
    try:
        await start_worker()
        while True:
            await asyncio.sleep(3600)
    finally:
        await stop_worker()
        await pool.close()


if __name__ == "__main__":
    from ..logging_utils import setup_logging

    setup_logging()
    enablement = _enablement_state()
    if not enablement["final_state"]:
        logger.info("Media transcode worker disabled", extra=enablement)
        raise SystemExit(0)
    try:
        asyncio.run(_run_worker_forever())
    except KeyboardInterrupt:
        logger.info("Media transcode worker stopped")
