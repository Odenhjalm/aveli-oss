import asyncio
import logging
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from app.media_control_plane.services.media_resolver_service import (
    MediaResolverService,
    RuntimeMediaPlaybackMode,
    RuntimeMediaResolutionReason,
)
from app.services import media_transcode_worker as worker


@pytest.fixture(autouse=True)
def _isolate_local_storage_namespace_env(monkeypatch):
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.delenv("MCP_MODE", raising=False)
    monkeypatch.delenv("AVELI_LOCAL_STORAGE_WRITE_NAMESPACE", raising=False)
    monkeypatch.delenv("AVELI_LOCAL_STORAGE_DEVELOPER_ID", raising=False)


@pytest.mark.anyio("asyncio")
async def test_worker_fails_when_presign_object_missing(
    monkeypatch,
):
    calls: dict[str, object] = {}

    async def defer_media_asset_processing(*args, **kwargs) -> None:
        raise AssertionError("source failures must not be deferred")

    async def increment_processing_attempts(*, media_id: str) -> None:
        raise AssertionError(
            "processing_attempts must not be consumed while source is missing"
        )

    async def mark_media_asset_failed(**kwargs) -> None:
        calls.update(kwargs)

    class DummyStorage:
        bucket = "course-media"

        async def get_presigned_url(self, *args, **kwargs):
            raise worker.storage_service.StorageObjectNotFoundError(
                "Supabase Storage object not found",
                status_code=400,
                error="not_found",
            )

    monkeypatch.setattr(
        worker.media_assets_repo,
        "defer_media_asset_processing",
        defer_media_asset_processing,
    )
    monkeypatch.setattr(
        worker.media_assets_repo,
        "increment_processing_attempts",
        increment_processing_attempts,
    )
    monkeypatch.setattr(
        worker.media_assets_repo, "mark_media_asset_failed", mark_media_asset_failed
    )
    monkeypatch.setattr(
        worker.storage_service, "get_storage_service", lambda bucket: DummyStorage()
    )

    await worker._process_asset(
        {
            "id": "media-1",
            "processing_attempts": 0,
            "media_type": "audio",
            "purpose": "lesson_audio",
            "original_object_path": "media/source/audio/lesson/foo.wav",
            "storage_bucket": "course-media",
        }
    )

    assert calls["media_id"] == "media-1"
    assert calls["failure_reason"] == "Supabase Storage object not found"


@pytest.mark.anyio("asyncio")
async def test_worker_fails_when_download_returns_404(
    monkeypatch,
):
    calls: dict[str, object] = {}

    async def defer_media_asset_processing(*args, **kwargs) -> None:
        raise AssertionError("source failures must not be deferred")

    async def increment_processing_attempts(*, media_id: str) -> None:
        raise AssertionError(
            "processing_attempts must not be consumed while source is missing"
        )

    async def mark_media_asset_failed(**kwargs) -> None:
        calls.update(kwargs)

    class DummySigned:
        url = "https://example.invalid/signed"

    class DummyStorage:
        bucket = "course-media"

        async def get_presigned_url(self, *args, **kwargs):
            return DummySigned()

    async def download_to_file(url, destination):
        raise worker.SourceNotReadyError("Source object not yet available")

    monkeypatch.setattr(
        worker.media_assets_repo,
        "defer_media_asset_processing",
        defer_media_asset_processing,
    )
    monkeypatch.setattr(
        worker.media_assets_repo,
        "increment_processing_attempts",
        increment_processing_attempts,
    )
    monkeypatch.setattr(
        worker.media_assets_repo, "mark_media_asset_failed", mark_media_asset_failed
    )
    monkeypatch.setattr(
        worker.storage_service, "get_storage_service", lambda bucket: DummyStorage()
    )
    monkeypatch.setattr(worker, "_download_to_file", download_to_file)

    await worker._process_asset(
        {
            "id": "media-2",
            "processing_attempts": 0,
            "media_type": "audio",
            "purpose": "lesson_audio",
            "original_object_path": "media/source/audio/lesson/foo.wav",
            "storage_bucket": "course-media",
        }
    )

    assert calls == {
        "media_id": "media-2",
        "failure_reason": "Source object not yet available",
    }


@pytest.mark.anyio("asyncio")
async def test_download_to_file_wraps_http_errors_and_uses_fail_fast_client(
    monkeypatch,
    tmp_path,
):
    captured: dict[str, object] = {}

    class FailingStream:
        async def __aenter__(self):
            raise httpx.ReadTimeout("read timed out")

        async def __aexit__(self, exc_type, exc, tb):
            return False

    class DummyAsyncClient:
        def __init__(self, *args, **kwargs):
            captured["init"] = {"args": args, "kwargs": kwargs}

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        def stream(self, method, url):
            captured["request"] = {"method": method, "url": url}
            return FailingStream()

    monkeypatch.setattr(worker.httpx, "AsyncClient", DummyAsyncClient)

    destination = tmp_path / "source.wav"
    with pytest.raises(worker.storage_service.StorageServiceError) as exc_info:
        await worker._download_to_file(
            "https://example.invalid/source.wav?token=secret",
            destination,
        )

    assert isinstance(exc_info.value.__cause__, httpx.ReadTimeout)
    assert not destination.exists()
    assert captured["request"] == {
        "method": "GET",
        "url": "https://example.invalid/source.wav?token=secret",
    }
    timeout = captured["init"]["kwargs"]["timeout"]
    limits = captured["init"]["kwargs"]["limits"]
    assert isinstance(timeout, httpx.Timeout)
    assert timeout.connect == 5.0
    assert timeout.read == 5.0
    assert timeout.write == 5.0
    assert timeout.pool == 5.0
    assert isinstance(limits, httpx.Limits)
    assert limits.max_keepalive_connections == 0


@pytest.mark.anyio("asyncio")
async def test_download_to_file_fails_when_stream_stalls(monkeypatch, tmp_path):
    class HangingResponse:
        status_code = 200

        def raise_for_status(self):
            return None

        async def aiter_bytes(self, *, chunk_size):
            await asyncio.sleep(3600)
            yield b"never"

    class HangingStream:
        async def __aenter__(self):
            return HangingResponse()

        async def __aexit__(self, exc_type, exc, tb):
            return False

    class DummyAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        def stream(self, method, url):
            return HangingStream()

    monkeypatch.setattr(worker.httpx, "AsyncClient", DummyAsyncClient)
    monkeypatch.setattr(worker, "_DOWNLOAD_CHUNK_TIMEOUT_SECONDS", 0.01)

    with pytest.raises(worker.storage_service.StorageServiceError) as exc_info:
        await worker._download_to_file(
            "https://example.invalid/source.wav?token=secret",
            tmp_path / "source.wav",
        )

    assert "Timed out waiting for storage download bytes" in str(exc_info.value)
    assert isinstance(exc_info.value.__cause__, TimeoutError)


@pytest.mark.anyio("asyncio")
async def test_download_to_file_writes_non_empty_payload(monkeypatch, tmp_path):
    captured: dict[str, object] = {}

    class DummyResponse:
        status_code = 200

        def raise_for_status(self):
            return None

        async def aiter_bytes(self, *, chunk_size):
            captured["chunk_size"] = chunk_size
            yield b"abc"
            yield b"def"

    class DummyStream:
        async def __aenter__(self):
            return DummyResponse()

        async def __aexit__(self, exc_type, exc, tb):
            return False

    class DummyAsyncClient:
        def __init__(self, *args, **kwargs):
            captured["init"] = {"args": args, "kwargs": kwargs}

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        def stream(self, method, url):
            captured["request"] = {"method": method, "url": url}
            return DummyStream()

    monkeypatch.setattr(worker.httpx, "AsyncClient", DummyAsyncClient)

    destination = tmp_path / "source.wav"
    await worker._download_to_file(
        "https://example.invalid/source.wav?token=secret",
        destination,
    )

    assert destination.read_bytes() == b"abcdef"
    assert captured["chunk_size"] == 1024 * 1024


@pytest.mark.anyio("asyncio")
async def test_worker_records_download_timeout_without_crashing(monkeypatch):
    fixed_now = datetime(2026, 1, 25, tzinfo=timezone.utc)
    monkeypatch.setattr(worker, "_now", lambda: fixed_now)

    calls: dict[str, object] = {}

    class DummySigned:
        url = "https://example.invalid/source.wav?token=secret"

    class DummyStorage:
        bucket = "course-media"

        async def get_presigned_url(self, *args, **kwargs):
            return DummySigned()

    async def fake_download_to_file(url, destination):
        raise worker.storage_service.StorageServiceError(
            "Timed out waiting for storage download bytes"
        )

    async def increment_processing_attempts(*, media_id: str) -> None:
        calls["increment"] = media_id

    async def mark_media_asset_failed(**kwargs) -> None:
        calls["failed"] = kwargs

    async def defer_media_asset_processing(*args, **kwargs) -> None:
        raise AssertionError("download errors must not use source-not-ready deferral")

    monkeypatch.setattr(
        worker.storage_service, "get_storage_service", lambda bucket: DummyStorage()
    )
    monkeypatch.setattr(worker, "_download_to_file", fake_download_to_file)
    monkeypatch.setattr(
        worker.media_assets_repo,
        "increment_processing_attempts",
        increment_processing_attempts,
    )
    monkeypatch.setattr(
        worker.media_assets_repo, "mark_media_asset_failed", mark_media_asset_failed
    )
    monkeypatch.setattr(
        worker.media_assets_repo,
        "defer_media_asset_processing",
        defer_media_asset_processing,
    )
    monkeypatch.setattr(
        worker.media_assets_repo,
        "compute_backoff",
        lambda attempts, max_seconds: timedelta(seconds=30),
    )

    await worker._process_asset(
        {
            "id": "media-timeout",
            "processing_attempts": 0,
            "media_type": "audio",
            "purpose": "lesson_audio",
            "original_object_path": "media/source/audio/lesson/foo.wav",
            "storage_bucket": "course-media",
        }
    )

    assert calls["increment"] == "media-timeout"
    assert calls["failed"] == {
        "media_id": "media-timeout",
        "error_message": "Timed out waiting for storage download bytes",
        "next_retry_at": fixed_now + timedelta(seconds=30),
    }


@pytest.mark.anyio("asyncio")
async def test_transcode_audio_asset_handles_m4a_input_and_generates_mp3(monkeypatch):
    calls: dict[str, object] = {}

    class DummySigned:
        url = "https://example.invalid/source"

    class DummyUpload:
        url = "https://example.invalid/upload"
        headers = {"content-type": "audio/mpeg"}

    class DummyStorage:
        bucket = "course-media"

        async def get_presigned_url(self, *args, **kwargs):
            calls["presign_args"] = args
            calls["presign_kwargs"] = kwargs
            return DummySigned()

        async def create_upload_url(self, path, *, content_type, upsert, cache_seconds):
            calls["derived_path"] = path
            calls["derived_content_type"] = content_type
            calls["derived_upsert"] = upsert
            calls["derived_cache_seconds"] = cache_seconds
            return DummyUpload()

        async def inspect_object(self, path, *, ttl):
            calls["inspect_path"] = path
            calls["inspect_ttl"] = ttl
            expected_output = (
                "media/derived/audio/courses/course-1/lessons/lesson-1/demo.mp3"
            )
            if path == expected_output and not calls.get("playback_uploaded"):
                raise worker.storage_service.StorageObjectNotFoundError("missing")
            return worker.storage_service.StorageObjectMetadata(
                path=path,
                content_type="audio/mpeg",
                size_bytes=9,
            )

    async def fake_download_to_file(url, destination):
        calls["download_url"] = url
        calls["download_destination"] = destination
        destination.write_bytes(b"m4a-bytes")

    async def fake_consume_attempt():
        calls["attempt_consumed"] = True

    async def fake_run_ffmpeg_audio(input_path, output_path, *, duration_seconds=None):
        calls["ffmpeg_input"] = input_path
        calls["ffmpeg_output"] = output_path
        calls["ffmpeg_duration"] = duration_seconds
        output_path.write_bytes(b"mp3-bytes")

    async def fake_probe_audio_info(path, *, label):
        calls.setdefault("probe_audio", []).append((path, label))
        if label == "source":
            return worker.AudioProbeInfo(
                codec="aac",
                duration_seconds=42.0,
                sample_rate=48000,
                channels=1,
                audio_stream_count=1,
                video_stream_count=0,
                cover_art_video_stream_count=0,
            )
        return worker.AudioProbeInfo(
            codec="mp3",
            duration_seconds=42.0,
            sample_rate=44100,
            channels=2,
            audio_stream_count=1,
            video_stream_count=0,
            cover_art_video_stream_count=0,
        )

    async def fake_upload_file(url, source, headers):
        calls["upload_url"] = url
        calls["upload_source"] = source
        calls["upload_headers"] = headers
        calls["playback_uploaded"] = True

    async def fake_mark_media_asset_ready_from_worker(**kwargs):
        calls["mark_ready"] = kwargs
        return True

    monkeypatch.setattr(
        worker.storage_service, "get_storage_service", lambda bucket: DummyStorage()
    )
    monkeypatch.setattr(worker, "_download_to_file", fake_download_to_file)
    monkeypatch.setattr(worker, "_run_ffmpeg_audio", fake_run_ffmpeg_audio)
    monkeypatch.setattr(worker, "_probe_audio_info", fake_probe_audio_info)
    monkeypatch.setattr(worker, "_upload_file", fake_upload_file)
    monkeypatch.setattr(
        worker.media_assets_repo,
        "mark_media_asset_ready_from_worker",
        fake_mark_media_asset_ready_from_worker,
    )

    asset = {
        "id": "media-m4a",
        "media_type": "audio",
        "purpose": "lesson_audio",
        "ingest_format": "m4a",
        "original_filename": "demo.m4a",
        "original_object_path": "media/source/audio/courses/course-1/lessons/lesson-1/demo.m4a",
        "storage_bucket": "course-media",
    }

    await worker._transcode_audio_asset(asset, fake_consume_attempt)

    assert calls["attempt_consumed"] is True
    assert calls["download_destination"].suffix == ".m4a"
    assert calls["ffmpeg_input"].suffix == ".m4a"
    assert calls["ffmpeg_output"].suffix == ".mp3"
    assert calls["ffmpeg_duration"] == 42.0
    assert (
        calls["derived_path"]
        == "media/derived/audio/courses/course-1/lessons/lesson-1/demo.mp3"
    )
    assert calls["derived_content_type"] == "audio/mpeg"
    assert calls["derived_upsert"] is False
    assert calls["upload_source"] == calls["ffmpeg_output"]
    assert calls["probe_audio"] == [
        (calls["download_destination"], "source"),
        (calls["ffmpeg_output"], "output"),
    ]
    assert calls["mark_ready"] == {
        "media_id": "media-m4a",
        "playback_object_path": "media/derived/audio/courses/course-1/lessons/lesson-1/demo.mp3",
        "playback_format": "mp3",
        "duration_seconds": 42,
        "codec": "mp3",
        "playback_storage_bucket": "course-media",
    }


@pytest.mark.anyio("asyncio")
async def test_transcode_audio_asset_uses_media_asset_id_playback_path_for_new_family(
    monkeypatch,
):
    calls: dict[str, object] = {}

    class DummySigned:
        url = "https://example.invalid/source"

    class DummyUpload:
        url = "https://example.invalid/upload"
        headers = {"content-type": "audio/mpeg"}

    class DummyStorage:
        bucket = "course-media"

        async def get_presigned_url(self, *args, **kwargs):
            return DummySigned()

        async def create_upload_url(self, path, *, content_type, upsert, cache_seconds):
            calls["derived_path"] = path
            calls["derived_content_type"] = content_type
            calls["derived_upsert"] = upsert
            return DummyUpload()

        async def inspect_object(self, path, *, ttl):
            calls["inspect_path"] = path
            if path == "media/media-new-audio/playback.mp3" and not calls.get(
                "playback_uploaded"
            ):
                raise worker.storage_service.StorageObjectNotFoundError("missing")
            return worker.storage_service.StorageObjectMetadata(
                path=path,
                content_type="audio/mpeg",
                size_bytes=9,
            )

    async def fake_download_to_file(url, destination):
        destination.write_bytes(b"m4a-bytes")

    async def fake_consume_attempt():
        calls["attempt_consumed"] = True

    async def fake_run_ffmpeg_audio(input_path, output_path, *, duration_seconds=None):
        calls["ffmpeg_duration"] = duration_seconds
        output_path.write_bytes(b"mp3-bytes")

    async def fake_probe_audio_info(path, *, label):
        if label == "source":
            return worker.AudioProbeInfo(
                codec="alac",
                duration_seconds=42.0,
                sample_rate=48000,
                channels=1,
                audio_stream_count=1,
                video_stream_count=1,
                cover_art_video_stream_count=1,
            )
        return worker.AudioProbeInfo(
            codec="mp3",
            duration_seconds=42.0,
            sample_rate=44100,
            channels=2,
            audio_stream_count=1,
            video_stream_count=0,
            cover_art_video_stream_count=0,
        )

    async def fake_upload_file(url, source, headers):
        calls["upload_source"] = source
        calls["playback_uploaded"] = True

    async def fake_mark_media_asset_ready_from_worker(**kwargs):
        calls["mark_ready"] = kwargs
        return True

    monkeypatch.setattr(
        worker.storage_service, "get_storage_service", lambda bucket: DummyStorage()
    )
    monkeypatch.setattr(worker, "_download_to_file", fake_download_to_file)
    monkeypatch.setattr(worker, "_run_ffmpeg_audio", fake_run_ffmpeg_audio)
    monkeypatch.setattr(worker, "_probe_audio_info", fake_probe_audio_info)
    monkeypatch.setattr(worker, "_upload_file", fake_upload_file)
    monkeypatch.setattr(
        worker.media_assets_repo,
        "mark_media_asset_ready_from_worker",
        fake_mark_media_asset_ready_from_worker,
    )

    asset = {
        "id": "media-new-audio",
        "media_type": "audio",
        "purpose": "home_player_audio",
        "owner_user_id": "teacher-1",
        "ingest_format": "m4a",
        "original_filename": "focus mix #?.m4a",
        "original_object_path": "media/media-new-audio/source",
        "storage_bucket": "course-media",
    }

    await worker._transcode_audio_asset(asset, fake_consume_attempt)

    assert calls["attempt_consumed"] is True
    assert calls["ffmpeg_duration"] == 42.0
    assert calls["derived_path"] == "media/media-new-audio/playback.mp3"
    assert calls["derived_content_type"] == "audio/mpeg"
    assert calls["derived_upsert"] is False
    assert calls["mark_ready"] == {
        "media_id": "media-new-audio",
        "playback_object_path": "media/media-new-audio/playback.mp3",
        "playback_format": "mp3",
        "duration_seconds": 42,
        "codec": "mp3",
        "playback_storage_bucket": "course-media",
    }


@pytest.mark.anyio("asyncio")
async def test_transcode_audio_asset_handles_pcm_wav_input_and_generates_mp3(
    monkeypatch,
):
    calls: dict[str, object] = {}

    class DummySigned:
        url = "https://example.invalid/source"

    class DummyUpload:
        url = "https://example.invalid/upload"
        headers = {"content-type": "audio/mpeg"}

    class DummyStorage:
        bucket = "course-media"

        async def get_presigned_url(self, *args, **kwargs):
            return DummySigned()

        async def create_upload_url(self, path, *, content_type, upsert, cache_seconds):
            calls["derived_path"] = path
            calls["derived_content_type"] = content_type
            calls["derived_upsert"] = upsert
            return DummyUpload()

        async def inspect_object(self, path, *, ttl):
            if path == "media/media-wav-audio/playback.mp3" and not calls.get(
                "playback_uploaded"
            ):
                raise worker.storage_service.StorageObjectNotFoundError("missing")
            return worker.storage_service.StorageObjectMetadata(
                path=path,
                content_type="audio/mpeg",
                size_bytes=9,
            )

    async def fake_download_to_file(url, destination):
        calls["download_destination"] = destination
        destination.write_bytes(b"wav-bytes")

    async def fake_consume_attempt():
        calls["attempt_consumed"] = True

    async def fake_run_ffmpeg_audio(input_path, output_path, *, duration_seconds=None):
        calls["ffmpeg_input"] = input_path
        calls["ffmpeg_output"] = output_path
        calls["ffmpeg_duration"] = duration_seconds
        output_path.write_bytes(b"mp3-bytes")

    async def fake_probe_audio_info(path, *, label):
        calls.setdefault("probe_audio", []).append((path, label))
        if label == "source":
            return worker.AudioProbeInfo(
                codec="pcm_s16le",
                duration_seconds=600.0,
                sample_rate=48000,
                channels=2,
                audio_stream_count=1,
                video_stream_count=0,
                cover_art_video_stream_count=0,
            )
        return worker.AudioProbeInfo(
            codec="mp3",
            duration_seconds=600.0,
            sample_rate=44100,
            channels=2,
            audio_stream_count=1,
            video_stream_count=0,
            cover_art_video_stream_count=0,
        )

    def fake_ensure_audio_transcode_temp_space(temp_root, *, source_probe):
        calls["temp_space_probe"] = source_probe

    async def fake_upload_file(url, source, headers):
        calls["upload_source"] = source
        calls["upload_headers"] = headers
        calls["playback_uploaded"] = True

    async def fake_mark_media_asset_ready_from_worker(**kwargs):
        calls["mark_ready"] = kwargs
        return True

    monkeypatch.setattr(
        worker.storage_service, "get_storage_service", lambda bucket: DummyStorage()
    )
    monkeypatch.setattr(worker, "_download_to_file", fake_download_to_file)
    monkeypatch.setattr(worker, "_run_ffmpeg_audio", fake_run_ffmpeg_audio)
    monkeypatch.setattr(worker, "_probe_audio_info", fake_probe_audio_info)
    monkeypatch.setattr(
        worker,
        "_ensure_audio_transcode_temp_space",
        fake_ensure_audio_transcode_temp_space,
    )
    monkeypatch.setattr(worker, "_upload_file", fake_upload_file)
    monkeypatch.setattr(
        worker.media_assets_repo,
        "mark_media_asset_ready_from_worker",
        fake_mark_media_asset_ready_from_worker,
    )

    asset = {
        "id": "media-wav-audio",
        "media_type": "audio",
        "purpose": "home_player_audio",
        "owner_user_id": "teacher-1",
        "ingest_format": "wav",
        "original_filename": "focus.wav",
        "original_object_path": "media/media-wav-audio/source",
        "storage_bucket": "course-media",
    }

    await worker._transcode_audio_asset(asset, fake_consume_attempt)

    assert calls["attempt_consumed"] is True
    assert calls["download_destination"].suffix == ".wav"
    assert calls["ffmpeg_input"].suffix == ".wav"
    assert calls["ffmpeg_output"].suffix == ".mp3"
    assert calls["ffmpeg_duration"] == 600.0
    assert calls["temp_space_probe"].codec == "pcm_s16le"
    assert calls["derived_path"] == "media/media-wav-audio/playback.mp3"
    assert calls["derived_content_type"] == "audio/mpeg"
    assert calls["derived_upsert"] is False
    assert calls["upload_source"] == calls["ffmpeg_output"]
    assert calls["upload_headers"] == {"content-type": "audio/mpeg"}
    assert calls["mark_ready"] == {
        "media_id": "media-wav-audio",
        "playback_object_path": "media/media-wav-audio/playback.mp3",
        "playback_format": "mp3",
        "duration_seconds": 600,
        "codec": "mp3",
        "playback_storage_bucket": "course-media",
    }
    assert ".wav" not in calls["mark_ready"]["playback_object_path"]


def test_audio_probe_accepts_m4a_audio_with_cover_art() -> None:
    probe = worker._audio_probe_info_from_ffprobe_payload(
        {
            "format": {"duration": "42.5"},
            "streams": [
                {
                    "codec_type": "audio",
                    "codec_name": "aac",
                    "sample_rate": "48000",
                    "channels": 1,
                },
                {
                    "codec_type": "video",
                    "codec_name": "mjpeg",
                    "disposition": {"attached_pic": 1},
                },
            ],
        },
        label="source",
    )

    assert probe.codec == "aac"
    assert probe.duration_seconds == 42.5
    assert probe.sample_rate == 48000
    assert probe.channels == 1
    assert probe.cover_art_video_stream_count == 1


def test_audio_source_validation_accepts_pcm_s16le_wav_probe() -> None:
    probe = worker._audio_probe_info_from_ffprobe_payload(
        {
            "format": {"duration": "2580.0"},
            "streams": [
                {
                    "codec_type": "audio",
                    "codec_name": "pcm_s16le",
                    "sample_rate": "48000",
                    "channels": 2,
                }
            ],
        },
        label="source",
    )

    worker._validate_audio_source_probe(
        probe,
        source_size_bytes=494 * 1024 * 1024,
    )

    assert probe.codec == "pcm_s16le"
    assert probe.sample_rate == 48000
    assert probe.channels == 2


def test_audio_source_validation_rejects_unsupported_codec() -> None:
    probe = worker.AudioProbeInfo("opus", 30.0, 48000, 2, 1, 0, 0)

    with pytest.raises(
        worker.UnsupportedAudioSourceError,
        match="Unsupported audio source codec: opus",
    ):
        worker._validate_audio_source_probe(probe, source_size_bytes=1024)


@pytest.mark.anyio("asyncio")
async def test_process_asset_marks_unsupported_audio_codec_failure_reason(
    monkeypatch,
) -> None:
    calls: dict[str, object] = {}

    async def fake_transcode_asset(asset, consume_attempt):
        raise worker.UnsupportedAudioSourceError("Unsupported audio source codec: opus")

    async def fake_increment_processing_attempts(*, media_id):
        calls["incremented"] = media_id

    async def fake_mark_media_asset_failed(**kwargs):
        calls["failed"] = kwargs

    async def fake_record_pipeline_event(*args, **kwargs):
        return None

    monkeypatch.setattr(worker, "_transcode_asset", fake_transcode_asset)
    monkeypatch.setattr(worker, "_record_pipeline_event", fake_record_pipeline_event)
    monkeypatch.setattr(
        worker.media_assets_repo,
        "increment_processing_attempts",
        fake_increment_processing_attempts,
    )
    monkeypatch.setattr(
        worker.media_assets_repo,
        "mark_media_asset_failed",
        fake_mark_media_asset_failed,
    )

    await worker._process_asset(
        {
            "id": "media-opus",
            "processing_attempts": 0,
            "media_type": "audio",
            "purpose": "home_player_audio",
            "original_object_path": "media/media-opus/source",
            "storage_bucket": "course-media",
        }
    )

    assert calls["incremented"] == "media-opus"
    assert calls["failed"] == {
        "media_id": "media-opus",
        "error_message": "Unsupported audio source codec: opus",
        "failure_reason": "unsupported_audio_source",
    }


@pytest.mark.parametrize(
    ("probe", "message"),
    [
        (
            worker.AudioProbeInfo("pcm_s16le", float("inf"), 48000, 2, 1, 0, 0),
            "duration",
        ),
        (
            worker.AudioProbeInfo("pcm_s16le", 30.0, 192000, 2, 1, 0, 0),
            "PCM WAV source sample rate",
        ),
        (
            worker.AudioProbeInfo("pcm_s16le", 30.0, 48000, 3, 1, 0, 0),
            "PCM WAV source channel count",
        ),
    ],
)
def test_audio_source_validation_rejects_invalid_pcm_metadata(
    probe,
    message,
) -> None:
    with pytest.raises(worker.UnsupportedAudioSourceError, match=message):
        worker._validate_audio_source_probe(probe, source_size_bytes=1024)


def test_audio_source_validation_enforces_configured_size_limit() -> None:
    probe = worker.AudioProbeInfo("pcm_s16le", 30.0, 48000, 2, 1, 0, 0)

    with pytest.raises(
        worker.UnsupportedAudioSourceError,
        match="configured max audio upload size",
    ):
        worker._validate_audio_source_probe(
            probe,
            source_size_bytes=worker.settings.media_upload_max_audio_bytes + 1,
        )


@pytest.mark.parametrize(
    "payload",
    [
        {"format": {"duration": "42"}, "streams": []},
        {
            "format": {"duration": "42"},
            "streams": [
                {
                    "codec_type": "audio",
                    "codec_name": "aac",
                    "sample_rate": "44100",
                    "channels": 2,
                },
                {"codec_type": "video", "codec_name": "h264"},
            ],
        },
        {
            "format": {"duration": "0"},
            "streams": [
                {
                    "codec_type": "audio",
                    "codec_name": "aac",
                    "sample_rate": "44100",
                    "channels": 2,
                }
            ],
        },
    ],
)
def test_audio_probe_rejects_invalid_sources(payload) -> None:
    with pytest.raises(worker.AudioProbeError):
        worker._audio_probe_info_from_ffprobe_payload(payload, label="source")


def test_audio_output_validation_enforces_deterministic_mp3() -> None:
    source = worker.AudioProbeInfo("aac", 100.0, 48000, 1, 1, 0, 0)
    valid_output = worker.AudioProbeInfo("mp3", 100.5, 44100, 2, 1, 0, 0)
    worker._validate_transcoded_audio_output(
        source_probe=source,
        output_probe=valid_output,
    )

    invalid_output = worker.AudioProbeInfo("mp3", 100.0, 48000, 2, 1, 0, 0)
    with pytest.raises(RuntimeError, match="sample rate"):
        worker._validate_transcoded_audio_output(
            source_probe=source,
            output_probe=invalid_output,
        )


@pytest.mark.anyio("asyncio")
async def test_run_ffmpeg_audio_uses_deterministic_mp3_policy(monkeypatch, tmp_path):
    calls: dict[str, object] = {}
    input_path = tmp_path / "source.m4a"
    output_path = tmp_path / "output.mp3"
    input_path.write_bytes(b"m4a-bytes")

    async def fake_run_subprocess(command, **kwargs):
        calls["command"] = command
        calls["label"] = kwargs["label"]
        calls["timeout_seconds"] = kwargs["timeout_seconds"]
        Path(command[-1]).write_bytes(b"mp3-bytes")
        return 0, "", ""

    monkeypatch.setattr(worker, "_run_subprocess", fake_run_subprocess)

    await worker._run_ffmpeg_audio(input_path, output_path)

    assert calls["command"] == [
        worker._ffmpeg_executable(),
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
        "192k",
        "-ar",
        "44100",
        "-ac",
        "2",
        str(output_path),
    ]
    assert calls["label"] == "ffmpeg audio"
    assert calls["timeout_seconds"] == worker._FFMPEG_AUDIO_MIN_TIMEOUT_SECONDS


@pytest.mark.anyio("asyncio")
async def test_run_ffmpeg_cover_forces_single_still_image(monkeypatch, tmp_path):
    captured_command: list[str] = []
    captured_label = ""
    captured_timeout_seconds = 0.0
    input_path = tmp_path / "source.jpg"
    output_path = tmp_path / "profile_media.jpg"
    input_path.write_bytes(b"jpeg-bytes")

    async def fake_run_subprocess(command, **kwargs):
        nonlocal captured_command, captured_label, captured_timeout_seconds
        captured_command = list(command)
        captured_label = kwargs["label"]
        captured_timeout_seconds = kwargs["timeout_seconds"]
        Path(command[-1]).write_bytes(b"jpg-bytes")
        return 0, "", ""

    monkeypatch.setattr(worker, "_run_subprocess", fake_run_subprocess)

    await worker._run_ffmpeg_cover(input_path, output_path)

    assert captured_command == [
        worker._ffmpeg_executable(),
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
    assert captured_command[-1] == str(output_path)
    assert captured_label == "ffmpeg cover"
    assert captured_timeout_seconds == worker._FFMPEG_TIMEOUT_SECONDS


@pytest.mark.anyio("asyncio")
async def test_run_ffmpeg_audio_timeout_is_deterministic(monkeypatch, tmp_path):
    input_path = tmp_path / "source.wav"
    output_path = tmp_path / "output.mp3"
    input_path.write_bytes(b"wav-bytes")

    async def fake_run_subprocess(command, **kwargs):
        raise worker.SubprocessTimeoutError("ffmpeg audio timed out after 180s")

    monkeypatch.setattr(worker, "_run_subprocess", fake_run_subprocess)

    with pytest.raises(worker.MediaTranscodeTimeoutError, match="transcode timeout"):
        await worker._run_ffmpeg_audio(
            input_path,
            output_path,
            duration_seconds=600.0,
        )


def test_ffmpeg_audio_timeout_is_bounded() -> None:
    assert (
        worker._ffmpeg_audio_timeout_seconds(None)
        == worker._FFMPEG_AUDIO_MIN_TIMEOUT_SECONDS
    )
    assert (
        worker._ffmpeg_audio_timeout_seconds(1.0)
        == worker._FFMPEG_AUDIO_MIN_TIMEOUT_SECONDS
    )
    assert worker._ffmpeg_audio_timeout_seconds(3600.0) == 360.0
    assert (
        worker._ffmpeg_audio_timeout_seconds(10**9)
        == worker._FFMPEG_AUDIO_MAX_TIMEOUT_SECONDS
    )


def test_audio_transcode_temp_space_guard_is_bounded(monkeypatch, tmp_path) -> None:
    class DummyDiskUsage:
        free = 1024

    probe = worker.AudioProbeInfo("pcm_s16le", 600.0, 48000, 2, 1, 0, 0)
    monkeypatch.setattr(worker.shutil, "disk_usage", lambda path: DummyDiskUsage())

    with pytest.raises(
        worker.UnsupportedAudioSourceError,
        match="Insufficient temp disk space",
    ):
        worker._ensure_audio_transcode_temp_space(
            tmp_path,
            source_probe=probe,
        )


@pytest.mark.anyio("asyncio")
async def test_audio_playback_storage_guard_reuses_matching_lineage(
    monkeypatch,
    tmp_path,
):
    source = tmp_path / "output.mp3"
    source.write_bytes(b"mp3-bytes")
    _, derived_sha256 = worker._hash_file(source)
    source_sha256 = "a" * 64
    calls: dict[str, object] = {}

    class DummySigned:
        url = "https://example.invalid/existing"

    class DummyStorage:
        bucket = "course-media"

        async def inspect_object(self, path, *, ttl):
            return worker.storage_service.StorageObjectMetadata(
                path=path,
                content_type="audio/mpeg",
                size_bytes=9,
            )

        async def get_presigned_url(self, *args, **kwargs):
            return DummySigned()

        async def create_upload_url(self, *args, **kwargs):
            raise AssertionError("matching lineage must reuse the existing object")

    async def fake_download_to_file(url, destination):
        calls["download_url"] = url
        destination.write_bytes(b"mp3-bytes")

    async def fake_list_events(media_asset_id, *, limit):
        return [
            {
                "event_type": "derived_upload_completed",
                "metadata": {
                    "playback_format": "mp3",
                    "source_sha256": source_sha256,
                    "derived_sha256": derived_sha256,
                },
            }
        ]

    monkeypatch.setattr(worker, "_download_to_file", fake_download_to_file)
    monkeypatch.setattr(
        worker.media_pipeline_events_repo,
        "list_media_pipeline_events_for_asset",
        fake_list_events,
    )

    reused = await worker._store_audio_playback_mp3(
        asset={"id": "media-1"},
        storage=DummyStorage(),
        object_path="media/media-1/playback.mp3",
        source=source,
        source_sha256=source_sha256,
        derived_sha256=derived_sha256,
        temp_root=tmp_path,
    )

    assert reused is True
    assert calls["download_url"] == "https://example.invalid/existing"


@pytest.mark.anyio("asyncio")
async def test_audio_playback_storage_guard_blocks_hash_mismatch(
    monkeypatch,
    tmp_path,
):
    source = tmp_path / "output.mp3"
    source.write_bytes(b"mp3-bytes")
    _, derived_sha256 = worker._hash_file(source)

    class DummySigned:
        url = "https://example.invalid/existing"

    class DummyStorage:
        bucket = "course-media"

        async def inspect_object(self, path, *, ttl):
            return worker.storage_service.StorageObjectMetadata(
                path=path,
                content_type="audio/mpeg",
                size_bytes=9,
            )

        async def get_presigned_url(self, *args, **kwargs):
            return DummySigned()

        async def create_upload_url(self, *args, **kwargs):
            raise AssertionError("collisions must not upload")

    async def fake_download_to_file(url, destination):
        destination.write_bytes(b"different-bytes")

    monkeypatch.setattr(worker, "_download_to_file", fake_download_to_file)

    with pytest.raises(RuntimeError, match="hash mismatch"):
        await worker._store_audio_playback_mp3(
            asset={"id": "media-1"},
            storage=DummyStorage(),
            object_path="media/media-1/playback.mp3",
            source=source,
            source_sha256="a" * 64,
            derived_sha256=derived_sha256,
            temp_root=tmp_path,
        )


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize(
    (
        "media_type",
        "source_path",
        "source_content_type",
        "expected_source_bucket",
        "expected_output_path",
        "expected_format",
        "expected_codec",
        "expected_duration",
    ),
    [
        (
            "image",
            "lessons/lesson-1/images/demo.jpeg",
            "image/jpeg",
            "public-media",
            "media/derived/lesson-media/image/lessons/lesson-1/images/demo.jpg",
            "jpg",
            "jpeg",
            None,
        ),
        (
            "document",
            "courses/course-1/lessons/lesson-1/documents/guide.pdf",
            "application/pdf",
            "course-media",
            "media/derived/lesson-media/document/courses/course-1/lessons/lesson-1/documents/guide.pdf",
            "pdf",
            "pdf",
            None,
        ),
    ],
)
async def test_lesson_media_passthrough_marks_scoped_types_ready(
    monkeypatch,
    media_type,
    source_path,
    source_content_type,
    expected_source_bucket,
    expected_output_path,
    expected_format,
    expected_codec,
    expected_duration,
):
    calls: dict[str, object] = {}

    class DummySigned:
        url = "https://example.invalid/source"

    class DummyUpload:
        url = "https://example.invalid/upload"
        headers = {"content-type": source_content_type}

    class DummyStorage:
        def __init__(self, bucket: str):
            self.bucket = bucket

        async def get_presigned_url(self, path, **kwargs):
            calls.setdefault("presigned", []).append((self.bucket, path, kwargs))
            return DummySigned()

        async def create_upload_url(self, path, *, content_type, upsert, cache_seconds):
            calls["upload_path"] = path
            calls["upload_bucket"] = self.bucket
            calls["upload_content_type"] = content_type
            calls["upload_upsert"] = upsert
            calls["upload_cache_seconds"] = cache_seconds
            return DummyUpload()

        async def inspect_object(self, path, *, ttl):
            calls.setdefault("inspected", []).append((self.bucket, path, ttl))
            if self.bucket == expected_source_bucket and path == source_path:
                return worker.storage_service.StorageObjectMetadata(
                    path=path,
                    content_type=source_content_type,
                    size_bytes=12,
                )
            if self.bucket == "course-media" and path == expected_output_path:
                return worker.storage_service.StorageObjectMetadata(
                    path=path,
                    content_type=source_content_type,
                    size_bytes=12,
                )
            raise worker.storage_service.StorageObjectNotFoundError("missing")

        async def delete_object(self, path):
            calls["deleted_path"] = path

    def fake_get_storage_service(bucket):
        calls.setdefault("storage_buckets", []).append(bucket)
        return DummyStorage(bucket)

    async def fake_download_to_file(url, destination):
        calls["download_url"] = url
        calls["download_destination"] = destination
        destination.write_bytes(b"source-bytes")

    async def fake_upload_file(url, source, headers):
        calls["uploaded_url"] = url
        calls["uploaded_source"] = source
        calls["uploaded_headers"] = headers

    async def fake_probe_duration(path):
        calls["probe_path"] = path
        return expected_duration

    async def fake_mark_media_asset_ready_from_worker(**kwargs):
        calls["mark_ready"] = kwargs
        return {"id": kwargs["media_id"], "state": "ready"}

    async def fake_consume_attempt():
        calls["attempt_consumed"] = True

    monkeypatch.setattr(
        worker.storage_service,
        "get_storage_service",
        fake_get_storage_service,
    )
    monkeypatch.setattr(worker, "_download_to_file", fake_download_to_file)
    monkeypatch.setattr(worker, "_upload_file", fake_upload_file)
    monkeypatch.setattr(worker, "_probe_duration", fake_probe_duration)
    monkeypatch.setattr(
        worker.media_assets_repo,
        "mark_media_asset_ready_from_worker",
        fake_mark_media_asset_ready_from_worker,
    )

    await worker._transcode_lesson_passthrough_asset(
        {
            "id": f"{media_type}-asset-1",
            "media_type": media_type,
            "purpose": "lesson_media",
            "original_object_path": source_path,
        },
        fake_consume_attempt,
    )

    assert calls["storage_buckets"] == [expected_source_bucket, "course-media"]
    assert calls["attempt_consumed"] is True
    assert calls["upload_bucket"] == "course-media"
    assert calls["upload_path"] == expected_output_path
    assert calls["upload_content_type"] == source_content_type
    assert calls["upload_upsert"] is True
    assert calls["uploaded_source"].name == f"output.{expected_format}"
    assert "probe_path" not in calls
    assert calls["mark_ready"] == {
        "media_id": f"{media_type}-asset-1",
        "playback_object_path": expected_output_path,
        "playback_format": expected_format,
        "duration_seconds": expected_duration,
        "codec": expected_codec,
        "playback_storage_bucket": "course-media",
    }


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize(
    ("media_type", "expected_handler"),
    [
        ("image", "passthrough"),
        ("document", "passthrough"),
        ("video", "hls"),
    ],
)
async def test_transcode_asset_dispatches_lesson_exercise_media(
    monkeypatch,
    media_type,
    expected_handler,
) -> None:
    calls: dict[str, object] = {}

    async def fake_passthrough_asset(asset, consume_attempt):
        calls["handler"] = "passthrough"
        calls["asset"] = asset
        calls["consume_attempt"] = consume_attempt

    async def fake_hls_asset(asset, consume_attempt):
        calls["handler"] = "hls"
        calls["asset"] = asset
        calls["consume_attempt"] = consume_attempt

    async def fake_consume_attempt():
        calls["attempt_consumed"] = True

    monkeypatch.setattr(
        worker,
        "_transcode_lesson_passthrough_asset",
        fake_passthrough_asset,
    )
    monkeypatch.setattr(
        worker,
        "_transcode_lesson_video_hls_asset",
        fake_hls_asset,
    )

    asset = {
        "id": f"exercise-{media_type}-asset-1",
        "media_type": media_type,
        "purpose": "lesson_exercise_media",
        "original_object_path": "media/exercise-media/source",
    }

    await worker._transcode_asset(asset, fake_consume_attempt)

    assert calls["handler"] == expected_handler
    assert calls["asset"] == asset
    assert calls["consume_attempt"] == fake_consume_attempt
    assert "attempt_consumed" not in calls


@pytest.mark.anyio("asyncio")
async def test_lesson_exercise_document_passthrough_skips_transcode_and_marks_ready(
    monkeypatch,
    caplog,
) -> None:
    media_id = "11111111-1111-4111-8111-111111111111"
    source_path = worker.media_paths.build_media_asset_source_object_path(media_id)
    expected_output_path = worker.media_paths.build_media_asset_playback_object_path(
        media_id,
        ext="pdf",
    )
    calls: dict[str, object] = {}

    class DummySigned:
        url = "https://example.invalid/source"

    class DummyUpload:
        url = "https://example.invalid/upload"
        headers = {"content-type": "application/pdf"}

    class DummyStorage:
        def __init__(self, bucket: str):
            self.bucket = bucket

        async def inspect_object(self, path, *, ttl):
            calls.setdefault("inspected", []).append((self.bucket, path, ttl))
            if self.bucket == "course-media" and path == source_path:
                return worker.storage_service.StorageObjectMetadata(
                    path=path,
                    content_type="application/pdf",
                    size_bytes=12,
                )
            if self.bucket == "course-media" and path == expected_output_path:
                return worker.storage_service.StorageObjectMetadata(
                    path=path,
                    content_type="application/pdf",
                    size_bytes=12,
                )
            raise worker.storage_service.StorageObjectNotFoundError("missing")

        async def get_presigned_url(self, path, **kwargs):
            calls["presigned"] = (self.bucket, path, kwargs)
            return DummySigned()

        async def create_upload_url(self, path, *, content_type, upsert, cache_seconds):
            calls["upload"] = {
                "bucket": self.bucket,
                "path": path,
                "content_type": content_type,
                "upsert": upsert,
                "cache_seconds": cache_seconds,
            }
            return DummyUpload()

        async def delete_object(self, path):
            calls["deleted_path"] = path

    def fake_get_storage_service(bucket):
        calls.setdefault("storage_buckets", []).append(bucket)
        return DummyStorage(bucket)

    async def fake_download_to_file(url, destination):
        calls["download"] = (url, destination)
        destination.write_bytes(b"%PDF-1.7\n")

    async def fake_upload_file(url, source, headers):
        calls["uploaded"] = (url, source, headers)

    async def fake_mark_media_asset_ready_from_worker(**kwargs):
        calls["mark_ready"] = kwargs
        return {"id": kwargs["media_id"], "state": "ready"}

    async def fake_consume_attempt():
        calls["attempt_consumed"] = True

    monkeypatch.setattr(
        worker.storage_service,
        "canonical_source_bucket_for_media_asset",
        lambda asset: "course-media",
    )
    monkeypatch.setattr(
        worker.storage_service,
        "get_storage_service",
        fake_get_storage_service,
    )
    monkeypatch.setattr(worker, "_download_to_file", fake_download_to_file)
    monkeypatch.setattr(worker, "_upload_file", fake_upload_file)
    monkeypatch.setattr(
        worker.media_assets_repo,
        "mark_media_asset_ready_from_worker",
        fake_mark_media_asset_ready_from_worker,
    )

    caplog.set_level(logging.INFO, logger=worker.__name__)
    await worker._transcode_asset(
        {
            "id": media_id,
            "media_type": "document",
            "purpose": "lesson_exercise_media",
            "original_object_path": source_path,
            "storage_bucket": "course-media",
            "lesson_id": "lesson-1",
            "exercise_id": "exercise-1",
            "course_id": "course-1",
        },
        fake_consume_attempt,
    )

    assert calls["storage_buckets"] == ["course-media", "course-media"]
    assert calls["attempt_consumed"] is True
    assert calls["upload"] == {
        "bucket": "course-media",
        "path": expected_output_path,
        "content_type": "application/pdf",
        "upsert": True,
        "cache_seconds": worker.settings.media_public_cache_seconds,
    }
    assert calls["mark_ready"] == {
        "media_id": media_id,
        "playback_object_path": expected_output_path,
        "playback_format": "pdf",
        "duration_seconds": None,
        "codec": "pdf",
        "playback_storage_bucket": "course-media",
    }
    log_messages = [record.getMessage() for record in caplog.records]
    assert any("DOCUMENT_MEDIA_TRANSCODE_SKIPPED" in item for item in log_messages)
    assert any("worker_transcode_skipped" in item for item in log_messages)


@pytest.mark.anyio("asyncio")
async def test_lesson_video_transcode_outputs_hls_playlist_and_segments(
    monkeypatch,
    caplog,
):
    media_id = "video-asset-1"
    source_path = "courses/course-1/lessons/lesson-1/video/demo.mp4"
    playlist_path = worker.media_paths.build_media_asset_hls_playlist_object_path(
        media_id
    )
    segment_paths = [
        worker.media_paths.build_media_asset_hls_segment_object_path(
            media_id,
            "segment_00000.ts",
        ),
        worker.media_paths.build_media_asset_hls_segment_object_path(
            media_id,
            "segment_00001.ts",
        ),
    ]
    calls: dict[str, object] = {}
    caplog.set_level(logging.INFO, logger=worker.logger.name)

    class DummySigned:
        url = "https://example.invalid/source"

    class DummyUpload:
        def __init__(self, path: str, content_type: str):
            self.url = f"https://example.invalid/upload/{path}"
            self.headers = {"content-type": content_type}

    class DummyStorage:
        bucket = "course-media"

        async def get_presigned_url(self, path, **kwargs):
            calls["source_presign"] = (path, kwargs)
            return DummySigned()

        async def create_upload_url(self, path, *, content_type, upsert, cache_seconds):
            calls.setdefault("uploads", []).append(
                {
                    "path": path,
                    "content_type": content_type,
                    "upsert": upsert,
                    "cache_seconds": cache_seconds,
                }
            )
            return DummyUpload(path, content_type)

        async def inspect_object(self, path, *, ttl):
            calls.setdefault("inspected", []).append((path, ttl))
            if path == source_path:
                return worker.storage_service.StorageObjectMetadata(
                    path=path,
                    content_type="video/mp4",
                    size_bytes=12,
                )
            if path == playlist_path:
                return worker.storage_service.StorageObjectMetadata(
                    path=path,
                    content_type="application/vnd.apple.mpegurl",
                    size_bytes=120,
                )
            if path in segment_paths:
                return worker.storage_service.StorageObjectMetadata(
                    path=path,
                    content_type="video/mp2t",
                    size_bytes=120,
                )
            raise worker.storage_service.StorageObjectNotFoundError("missing")

    async def fake_download_to_file(url, destination):
        calls["download_url"] = url
        calls["download_destination"] = destination
        destination.write_bytes(b"local-video-source")

    stream_info = {
        "video_codec": "h264",
        "pixel_format": "yuv420p",
        "audio_codec": "aac",
        "width": 1920,
        "height": 1080,
        "rotation_degrees": 270,
    }

    async def fake_run_ffmpeg_hls(
        input_source,
        playlist_file,
        *,
        duration_seconds,
        stream_info,
        input_label=None,
    ):
        calls["hls_input"] = input_source
        calls["hls_input_label"] = input_label
        calls["hls_input_exists_during_run"] = input_source.exists()
        calls["hls_playlist"] = playlist_file
        calls["hls_duration_seconds"] = duration_seconds
        calls["hls_stream_info"] = stream_info
        (playlist_file.parent / "segment_00000.ts").write_bytes(b"segment-0")
        (playlist_file.parent / "segment_00001.ts").write_bytes(b"segment-1")
        playlist_file.write_text(
            "\n".join(
                [
                    "#EXTM3U",
                    "#EXT-X-TARGETDURATION:6",
                    "segment_00000.ts",
                    "segment_00001.ts",
                    "#EXT-X-ENDLIST",
                ]
            ),
            encoding="utf-8",
        )

    async def fake_probe_hls_media_info(input_source):
        calls["media_probe_input"] = input_source
        calls["media_probe_input_exists"] = input_source.exists()
        return {
            "duration_seconds": 33,
            "stream_info": stream_info,
        }

    async def fake_upload_file(url, source, headers):
        calls.setdefault("finalization_sequence", []).append(("upload", source.name))
        calls.setdefault("uploaded_files", []).append(
            {
                "url": url,
                "source_name": source.name,
                "headers": headers,
            }
        )

    async def fake_validate_local_hls_output(
        *,
        playlist_file,
        segment_outputs,
        source_stream_info,
        duration_seconds,
    ):
        calls.setdefault("finalization_sequence", []).append(
            ("local_validation", playlist_file.name)
        )
        calls["local_validation"] = {
            "playlist": playlist_file,
            "segments": segment_outputs,
            "source_stream_info": source_stream_info,
            "duration_seconds": duration_seconds,
        }

    async def fake_mark_media_asset_ready_from_worker(**kwargs):
        calls.setdefault("finalization_sequence", []).append(
            ("ready", kwargs["playback_object_path"])
        )
        calls["mark_ready"] = kwargs
        return {
            "id": kwargs["media_id"],
            "state": "ready",
            "playback_object_path": kwargs["playback_object_path"],
            "playback_format": kwargs["playback_format"],
            "processing_locked_at": None,
            "next_retry_at": None,
        }

    async def fake_consume_attempt():
        calls["attempt_consumed"] = True

    async def fail_copy_passthrough(*args, **kwargs):
        raise AssertionError("lesson video must not use MP4 passthrough")

    monkeypatch.setattr(
        worker.storage_service,
        "get_storage_service",
        lambda bucket: DummyStorage(),
    )
    monkeypatch.setattr(worker, "_download_to_file", fake_download_to_file)
    monkeypatch.setattr(worker, "_run_ffmpeg_hls", fake_run_ffmpeg_hls)
    monkeypatch.setattr(worker, "_probe_hls_media_info", fake_probe_hls_media_info)
    monkeypatch.setattr(
        worker,
        "_validate_local_hls_output",
        fake_validate_local_hls_output,
    )
    monkeypatch.setattr(worker, "_upload_file", fake_upload_file)
    monkeypatch.setattr(
        worker,
        "_copy_passthrough_source_to_output",
        fail_copy_passthrough,
    )
    monkeypatch.setattr(
        worker.media_assets_repo,
        "mark_media_asset_ready_from_worker",
        fake_mark_media_asset_ready_from_worker,
    )

    await worker._transcode_asset(
        {
            "id": media_id,
            "media_type": "video",
            "purpose": "lesson_media",
            "original_object_path": source_path,
            "storage_bucket": "course-media",
            "display_orientation": "landscape",
        },
        fake_consume_attempt,
    )

    assert calls["attempt_consumed"] is True
    assert calls["source_presign"][0] == source_path
    assert calls["download_url"] == "https://example.invalid/source"
    assert calls["media_probe_input"] == calls["download_destination"]
    assert calls["hls_input"] == calls["download_destination"]
    assert calls["hls_input_label"] == str(calls["download_destination"])
    assert calls["media_probe_input_exists"] is True
    assert calls["hls_input_exists_during_run"] is True
    assert calls["hls_playlist"].name == "index.m3u8"
    assert not calls["download_destination"].exists()
    assert not calls["hls_playlist"].parent.exists()
    assert calls["hls_duration_seconds"] == 33
    assert calls["hls_stream_info"] == stream_info
    assert calls["local_validation"] == {
        "playlist": calls["hls_playlist"],
        "segments": [
            (calls["hls_playlist"].parent / "segment_00000.ts", segment_paths[0]),
            (calls["hls_playlist"].parent / "segment_00001.ts", segment_paths[1]),
        ],
        "source_stream_info": stream_info,
        "duration_seconds": 33,
    }
    assert [item["path"] for item in calls["uploads"]] == [
        *segment_paths,
        playlist_path,
    ]
    assert [item["content_type"] for item in calls["uploads"]] == [
        "video/mp2t",
        "video/mp2t",
        "application/vnd.apple.mpegurl",
    ]
    assert [item["source_name"] for item in calls["uploaded_files"]] == [
        "segment_00000.ts",
        "segment_00001.ts",
        "index.m3u8",
    ]
    assert calls["finalization_sequence"] == [
        ("local_validation", "index.m3u8"),
        ("upload", "segment_00000.ts"),
        ("upload", "segment_00001.ts"),
        ("upload", "index.m3u8"),
        ("ready", playlist_path),
    ]
    inspected_paths = [item[0] for item in calls["inspected"]]
    assert inspected_paths[0] == source_path
    assert playlist_path in inspected_paths[1:]
    assert inspected_paths[-2:] == segment_paths
    assert calls["mark_ready"] == {
        "media_id": media_id,
        "playback_object_path": playlist_path,
        "playback_format": "hls",
        "duration_seconds": 33,
        "codec": "hls",
        "playback_storage_bucket": "course-media",
        "hls_segment_object_paths": segment_paths,
    }
    log_messages = [record.getMessage() for record in caplog.records]
    assert any(
        "LESSON_VIDEO_HLS_SOURCE_MATERIALIZATION_STARTED" in item
        for item in log_messages
    )
    assert any("LESSON_VIDEO_HLS_SOURCE_MATERIALIZED" in item for item in log_messages)
    assert any("LESSON_VIDEO_HLS_OUTPUT_VALIDATED" in item for item in log_messages)
    assert any("LESSON_VIDEO_HLS_UPLOAD_COMPLETED" in item for item in log_messages)
    assert any("LESSON_VIDEO_READY_CONTRACT_VERIFIED" in item for item in log_messages)
    assert any("LESSON_VIDEO_READY_STATE_RESTORED" in item for item in log_messages)


@pytest.mark.anyio("asyncio")
async def test_lesson_video_hls_finalize_failure_after_upload_logs_and_marks_failed(
    monkeypatch,
    caplog,
):
    media_id = "video-asset-finalize-failure"
    source_path = "courses/course-1/lessons/lesson-1/video/demo.mp4"
    playlist_path = worker.media_paths.build_media_asset_hls_playlist_object_path(
        media_id
    )
    segment_path = worker.media_paths.build_media_asset_hls_segment_object_path(
        media_id,
        "segment_00000.ts",
    )
    fixed_now = datetime(2026, 5, 11, 12, 0, tzinfo=timezone.utc)
    calls: dict[str, object] = {}
    caplog.set_level(logging.INFO, logger=worker.logger.name)

    class DummySigned:
        url = "https://example.invalid/source"

    class DummyUpload:
        def __init__(self, path: str, content_type: str):
            self.url = f"https://example.invalid/upload/{path}"
            self.headers = {"content-type": content_type}

    class DummyStorage:
        bucket = "course-media"

        async def get_presigned_url(self, path, **kwargs):
            calls["source_presign"] = (path, kwargs)
            return DummySigned()

        async def create_upload_url(self, path, *, content_type, upsert, cache_seconds):
            calls.setdefault("uploads", []).append(
                {
                    "path": path,
                    "content_type": content_type,
                    "upsert": upsert,
                    "cache_seconds": cache_seconds,
                }
            )
            return DummyUpload(path, content_type)

        async def inspect_object(self, path, *, ttl):
            calls.setdefault("inspected", []).append((path, ttl))
            if path == source_path:
                return worker.storage_service.StorageObjectMetadata(
                    path=path,
                    content_type="video/quicktime",
                    size_bytes=12,
                )
            if path == playlist_path:
                return worker.storage_service.StorageObjectMetadata(
                    path=path,
                    content_type="application/vnd.apple.mpegurl",
                    size_bytes=120,
                )
            if path == segment_path:
                return worker.storage_service.StorageObjectMetadata(
                    path=path,
                    content_type="video/mp2t",
                    size_bytes=120,
                )
            raise worker.storage_service.StorageObjectNotFoundError("missing")

        async def delete_object(self, path):
            calls.setdefault("cleanup", []).append(path)

    async def fake_run_ffmpeg_hls(
        input_source,
        playlist_file,
        *,
        duration_seconds,
        stream_info,
        input_label=None,
    ):
        calls["hls_input"] = input_source
        (playlist_file.parent / "segment_00000.ts").write_bytes(b"segment-0")
        playlist_file.write_text(
            "\n".join(["#EXTM3U", "segment_00000.ts", "#EXT-X-ENDLIST"]),
            encoding="utf-8",
        )

    async def fake_probe_hls_media_info(input_source):
        calls["media_probe_input"] = input_source
        return {
            "duration_seconds": 33,
            "stream_info": {
                "video_codec": "h264",
                "pixel_format": "yuv420p",
                "audio_codec": "aac",
                "width": 1920,
                "height": 1080,
                "rotation_degrees": 0,
            },
        }

    async def fake_upload_file(url, source, headers):
        calls.setdefault("uploaded_files", []).append(source.name)

    async def fake_download_to_file(url, destination):
        calls["download_url"] = url
        calls["download_destination"] = destination
        destination.write_bytes(b"local-video-source")

    async def fake_increment_processing_attempts(*, media_id):
        calls["increment"] = media_id

    async def fail_mark_ready(**kwargs):
        calls["mark_ready"] = kwargs
        raise RuntimeError("database ready transition failed")

    async def fake_mark_media_asset_failed(**kwargs):
        calls["failed"] = kwargs

    async def fake_validate_local_hls_output(
        *,
        playlist_file,
        segment_outputs,
        source_stream_info,
        duration_seconds,
    ):
        calls["local_validation"] = {
            "playlist": playlist_file,
            "segments": segment_outputs,
            "source_stream_info": source_stream_info,
            "duration_seconds": duration_seconds,
        }

    monkeypatch.setattr(worker, "_now", lambda: fixed_now)
    monkeypatch.setattr(
        worker.media_assets_repo,
        "compute_backoff",
        lambda attempts, max_seconds: timedelta(seconds=30),
    )
    monkeypatch.setattr(
        worker.storage_service,
        "get_storage_service",
        lambda bucket: DummyStorage(),
    )
    monkeypatch.setattr(worker, "_run_ffmpeg_hls", fake_run_ffmpeg_hls)
    monkeypatch.setattr(worker, "_probe_hls_media_info", fake_probe_hls_media_info)
    monkeypatch.setattr(worker, "_download_to_file", fake_download_to_file)
    monkeypatch.setattr(worker, "_upload_file", fake_upload_file)
    monkeypatch.setattr(
        worker,
        "_validate_local_hls_output",
        fake_validate_local_hls_output,
    )
    monkeypatch.setattr(
        worker.media_assets_repo,
        "increment_processing_attempts",
        fake_increment_processing_attempts,
    )
    monkeypatch.setattr(
        worker.media_assets_repo,
        "mark_media_asset_ready_from_worker",
        fail_mark_ready,
    )
    monkeypatch.setattr(
        worker.media_assets_repo,
        "mark_media_asset_failed",
        fake_mark_media_asset_failed,
    )

    await worker._process_asset(
        {
            "id": media_id,
            "processing_attempts": 0,
            "media_type": "video",
            "purpose": "lesson_media",
            "original_object_path": source_path,
            "storage_bucket": "course-media",
        }
    )

    assert calls["increment"] == media_id
    assert calls["uploaded_files"] == ["segment_00000.ts", "index.m3u8"]
    assert calls["mark_ready"]["playback_object_path"] == playlist_path
    assert calls["mark_ready"]["playback_format"] == "hls"
    assert calls["failed"] == {
        "media_id": media_id,
        "error_message": "database ready transition failed",
        "next_retry_at": fixed_now + timedelta(seconds=30),
    }
    assert calls["cleanup"] == [playlist_path, segment_path]
    log_messages = [record.getMessage() for record in caplog.records]
    assert any("LESSON_VIDEO_HLS_UPLOAD_COMPLETED" in item for item in log_messages)
    assert any("LESSON_VIDEO_READY_CONTRACT_VERIFIED" in item for item in log_messages)
    assert any(
        "LESSON_VIDEO_READY_FINALIZE_FAILED" in item
        and "stage=db_ready_transition" in item
        for item in log_messages
    )


@pytest.mark.anyio("asyncio")
async def test_lesson_video_ready_hls_fields_are_runtime_media_playable():
    media_id = "video-asset-runtime-ready"
    playlist_path = worker.media_paths.build_media_asset_hls_playlist_object_path(
        media_id
    )

    result = await MediaResolverService()._resolve_row(
        {
            "runtime_media_id": "lesson-media-runtime-ready",
            "lesson_media_id": "lesson-media-runtime-ready",
            "lesson_id": "lesson-runtime-ready",
            "course_id": "course-runtime-ready",
            "media_asset_id": media_id,
            "media_type": "video",
            "media_state": "ready",
            "storage_bucket": "course-media",
            "playback_object_path": playlist_path,
            "playback_format": "hls",
        }
    )

    assert result.is_playable is True
    assert result.playback_mode == RuntimeMediaPlaybackMode.PIPELINE_ASSET
    assert result.failure_reason == RuntimeMediaResolutionReason.OK_READY_ASSET
    assert result.storage_path == playlist_path
    assert result.content_type == "application/vnd.apple.mpegurl"


@pytest.mark.anyio("asyncio")
async def test_lesson_video_hls_finalize_retries_transient_inspection_then_marks_ready(
    monkeypatch,
):
    media_id = "video-asset-transient-finalize-retry"
    source_path = "courses/course-1/lessons/lesson-1/video/demo.mp4"
    playlist_path = worker.media_paths.build_media_asset_hls_playlist_object_path(
        media_id
    )
    segment_path = worker.media_paths.build_media_asset_hls_segment_object_path(
        media_id,
        "segment_00000.ts",
    )
    calls: dict[str, object] = {
        "playlist_inspection_attempts": 0,
        "ready_calls": 0,
        "sleep_delays": [],
    }

    class DummySigned:
        url = "https://example.invalid/source"

    class DummyUpload:
        def __init__(self, path: str, content_type: str):
            self.url = f"https://example.invalid/upload/{path}"
            self.headers = {"content-type": content_type}

    class DummyStorage:
        bucket = "course-media"

        async def get_presigned_url(self, path, **kwargs):
            return DummySigned()

        async def create_upload_url(self, path, *, content_type, upsert, cache_seconds):
            return DummyUpload(path, content_type)

        async def inspect_object(self, path, *, ttl):
            if path == source_path:
                return worker.storage_service.StorageObjectMetadata(
                    path=path,
                    content_type="video/mp4",
                    size_bytes=12,
                )
            if path == playlist_path:
                calls["playlist_inspection_attempts"] += 1
                if calls["playlist_inspection_attempts"] == 1:
                    try:
                        raise httpx.ReadTimeout("read timed out")
                    except httpx.ReadTimeout as exc:
                        raise worker.storage_service.StorageServiceError(
                            "Failed to inspect storage object"
                        ) from exc
                return worker.storage_service.StorageObjectMetadata(
                    path=path,
                    content_type="application/vnd.apple.mpegurl",
                    size_bytes=120,
                )
            if path == segment_path:
                return worker.storage_service.StorageObjectMetadata(
                    path=path,
                    content_type="video/mp2t",
                    size_bytes=120,
                )
            raise worker.storage_service.StorageObjectNotFoundError("missing")

    async def fake_download_to_file(url, destination):
        destination.write_bytes(b"local-video-source")

    async def fake_probe_hls_media_info(input_source):
        return {
            "duration_seconds": 33,
            "stream_info": {
                "video_codec": "h264",
                "pixel_format": "yuv420p",
                "audio_codec": "aac",
                "width": 1920,
                "height": 1080,
                "rotation_degrees": 0,
            },
        }

    async def fake_run_ffmpeg_hls(
        input_source,
        playlist_file,
        *,
        duration_seconds,
        stream_info,
        input_label=None,
    ):
        del input_source, duration_seconds, stream_info, input_label
        (playlist_file.parent / "segment_00000.ts").write_bytes(b"segment-0")
        playlist_file.write_text(
            "\n".join(["#EXTM3U", "segment_00000.ts", "#EXT-X-ENDLIST"]),
            encoding="utf-8",
        )

    async def fake_upload_file(url, source, headers):
        del url, source, headers

    async def fake_validate_local_hls_output(
        *,
        playlist_file,
        segment_outputs,
        source_stream_info,
        duration_seconds,
    ):
        del playlist_file, segment_outputs, source_stream_info, duration_seconds

    async def fake_mark_media_asset_ready_from_worker(**kwargs):
        calls["ready_calls"] += 1
        return {
            "id": kwargs["media_id"],
            "state": "ready",
            "playback_object_path": kwargs["playback_object_path"],
            "playback_format": kwargs["playback_format"],
            "processing_locked_at": None,
            "next_retry_at": None,
        }

    async def fake_sleep(seconds):
        calls["sleep_delays"].append(seconds)

    async def fake_consume_attempt():
        calls["attempt_consumed"] = True

    monkeypatch.setattr(
        worker.storage_service,
        "get_storage_service",
        lambda bucket: DummyStorage(),
    )
    monkeypatch.setattr(worker, "_download_to_file", fake_download_to_file)
    monkeypatch.setattr(worker, "_probe_hls_media_info", fake_probe_hls_media_info)
    monkeypatch.setattr(worker, "_run_ffmpeg_hls", fake_run_ffmpeg_hls)
    monkeypatch.setattr(worker, "_upload_file", fake_upload_file)
    monkeypatch.setattr(
        worker,
        "_validate_local_hls_output",
        fake_validate_local_hls_output,
    )
    monkeypatch.setattr(worker.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(
        worker.media_assets_repo,
        "mark_media_asset_ready_from_worker",
        fake_mark_media_asset_ready_from_worker,
    )

    await worker._transcode_asset(
        {
            "id": media_id,
            "media_type": "video",
            "purpose": "lesson_media",
            "original_object_path": source_path,
            "storage_bucket": "course-media",
        },
        fake_consume_attempt,
    )

    assert calls["attempt_consumed"] is True
    assert calls["playlist_inspection_attempts"] >= 2
    assert calls["ready_calls"] == 1
    assert calls["sleep_delays"] == [
        worker._FINALIZE_VERIFY_INSPECTION_BACKOFF_SECONDS[0]
    ]


@pytest.mark.anyio("asyncio")
async def test_hls_finalize_transient_inspection_retry_is_bounded(monkeypatch):
    media_id = "video-asset-transient-finalize-exhausted"
    playlist_path = worker.media_paths.build_media_asset_hls_playlist_object_path(
        media_id
    )
    segment_path = worker.media_paths.build_media_asset_hls_segment_object_path(
        media_id,
        "segment_00000.ts",
    )
    calls = {"inspect_attempts": 0, "sleep_delays": []}

    class DummyStorage:
        bucket = "course-media"

        async def inspect_object(self, path, *, ttl):
            calls["inspect_attempts"] += 1
            try:
                raise httpx.ReadTimeout("read timed out")
            except httpx.ReadTimeout as exc:
                raise worker.storage_service.StorageServiceError(
                    "Failed to inspect storage object"
                ) from exc

    async def fake_sleep(seconds):
        calls["sleep_delays"].append(seconds)

    monkeypatch.setattr(worker.asyncio, "sleep", fake_sleep)

    with pytest.raises(
        worker.FinalizeVerificationTransientError,
        match="Transient finalize verification failure",
    ):
        await worker._verify_hls_ready_contract(
            asset={
                "id": media_id,
                "media_type": "video",
                "purpose": "lesson_media",
            },
            playback_storage=DummyStorage(),
            playlist_object_path=playlist_path,
            segment_object_paths=[segment_path],
            duration_seconds=33,
        )

    assert calls["inspect_attempts"] == worker._FINALIZE_VERIFY_INSPECTION_MAX_ATTEMPTS
    assert len(calls["sleep_delays"]) == (
        worker._FINALIZE_VERIFY_INSPECTION_MAX_ATTEMPTS - 1
    )


@pytest.mark.anyio("asyncio")
async def test_finalize_transient_verification_defers_instead_of_terminal_failure(
    monkeypatch,
):
    fixed_now = datetime(2026, 5, 13, 0, 0, tzinfo=timezone.utc)
    calls: dict[str, object] = {"increments": 0, "defer_calls": 0}

    async def fake_increment_processing_attempts(*, media_id: str):
        calls["increments"] += 1
        calls["increment_media_id"] = media_id

    async def fake_transcode_asset(asset, consume_attempt):
        await consume_attempt()
        raise worker.FinalizeVerificationTransientError(
            "Transient finalize verification failure: storage inspection exhausted"
        )

    async def fake_defer_media_asset_processing(*, media_id: str, next_retry_at=None):
        calls["defer_calls"] += 1
        calls["defer_media_id"] = media_id
        calls["defer_next_retry_at"] = next_retry_at

    async def fake_mark_media_asset_failed(**kwargs):
        calls["failed"] = kwargs

    monkeypatch.setattr(worker, "_now", lambda: fixed_now)
    monkeypatch.setattr(
        worker.media_assets_repo,
        "compute_backoff",
        lambda attempts, max_seconds: timedelta(seconds=30),
    )
    monkeypatch.setattr(
        worker.media_assets_repo,
        "increment_processing_attempts",
        fake_increment_processing_attempts,
    )
    monkeypatch.setattr(worker, "_transcode_asset", fake_transcode_asset)
    monkeypatch.setattr(
        worker.media_assets_repo,
        "defer_media_asset_processing",
        fake_defer_media_asset_processing,
    )
    monkeypatch.setattr(
        worker.media_assets_repo,
        "mark_media_asset_failed",
        fake_mark_media_asset_failed,
    )

    await worker._process_asset(
        {
            "id": "video-transient-finalize-defer",
            "processing_attempts": 0,
            "media_type": "video",
            "purpose": "lesson_media",
            "original_object_path": "courses/course-1/lessons/lesson-1/video/demo.mp4",
        }
    )

    assert calls["increment_media_id"] == "video-transient-finalize-defer"
    assert calls["increments"] == 1
    assert calls["defer_calls"] == 1
    assert calls["defer_media_id"] == "video-transient-finalize-defer"
    assert calls["defer_next_retry_at"] == fixed_now + timedelta(seconds=30)
    assert "failed" not in calls


@pytest.mark.anyio("asyncio")
async def test_lesson_video_hls_fails_closed_when_playlist_missing(
    monkeypatch,
):
    calls: dict[str, object] = {}

    class DummySigned:
        url = "https://example.invalid/source"

    class DummyStorage:
        bucket = "course-media"

        async def get_presigned_url(self, *args, **kwargs):
            return DummySigned()

        async def inspect_object(self, path, *, ttl):
            if path == "courses/course-1/lessons/lesson-1/video/demo.mp4":
                return worker.storage_service.StorageObjectMetadata(
                    path=path,
                    content_type="video/mp4",
                    size_bytes=12,
                )
            raise worker.storage_service.StorageObjectNotFoundError("missing")

        async def create_upload_url(self, *args, **kwargs):
            raise AssertionError("missing playlist must not upload HLS output")

    async def fake_download_to_file(url, destination):
        calls["download_url"] = url
        calls["download_destination"] = destination
        destination.write_bytes(b"local-video-source")

    async def fake_probe_hls_media_info(input_source):
        calls["media_probe_input"] = input_source
        return {
            "duration_seconds": 33,
            "stream_info": {
                "video_codec": "h264",
                "pixel_format": "yuv420p",
                "audio_codec": "aac",
                "width": 1920,
                "height": 1080,
                "rotation_degrees": 0,
            },
        }

    async def fake_run_ffmpeg_hls(
        input_source,
        playlist_file,
        *,
        duration_seconds,
        stream_info,
        input_label=None,
    ):
        calls["hls_attempted"] = True
        calls["hls_input"] = input_source
        calls["hls_duration_seconds"] = duration_seconds
        calls["hls_stream_info"] = stream_info

    async def fake_mark_ready(**kwargs):
        raise AssertionError("missing playlist must not mark ready")

    async def fake_consume_attempt():
        calls["attempt_consumed"] = True

    monkeypatch.setattr(
        worker.storage_service,
        "get_storage_service",
        lambda bucket: DummyStorage(),
    )
    monkeypatch.setattr(worker, "_download_to_file", fake_download_to_file)
    monkeypatch.setattr(worker, "_probe_hls_media_info", fake_probe_hls_media_info)
    monkeypatch.setattr(worker, "_run_ffmpeg_hls", fake_run_ffmpeg_hls)
    monkeypatch.setattr(
        worker.media_assets_repo,
        "mark_media_asset_ready_from_worker",
        fake_mark_ready,
    )

    with pytest.raises(RuntimeError, match="HLS playlist output is missing"):
        await worker._transcode_lesson_video_hls_asset(
            {
                "id": "video-asset-missing-playlist",
                "media_type": "video",
                "purpose": "lesson_media",
                "original_object_path": "courses/course-1/lessons/lesson-1/video/demo.mp4",
                "storage_bucket": "course-media",
            },
            fake_consume_attempt,
        )

    assert calls == {
        "attempt_consumed": True,
        "download_url": "https://example.invalid/source",
        "download_destination": calls["download_destination"],
        "media_probe_input": calls["download_destination"],
        "hls_attempted": True,
        "hls_input": calls["download_destination"],
        "hls_duration_seconds": 33,
        "hls_stream_info": {
            "video_codec": "h264",
            "pixel_format": "yuv420p",
            "audio_codec": "aac",
            "width": 1920,
            "height": 1080,
            "rotation_degrees": 0,
        },
    }
    assert not calls["download_destination"].exists()


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize(
    ("playlist_line", "segment_filename", "expected_error"),
    [
        (
            "segment_00000.ts",
            None,
            "HLS playlist referenced segment output is missing",
        ),
        (
            "../segment_00000.ts",
            "segment_00000.ts",
            "HLS playlist references invalid segment",
        ),
    ],
)
async def test_lesson_video_hls_fails_closed_for_missing_or_non_member_segment(
    monkeypatch,
    playlist_line,
    segment_filename,
    expected_error,
):
    calls: dict[str, object] = {}

    class DummySigned:
        url = "https://example.invalid/source"

    class DummyStorage:
        bucket = "course-media"

        async def get_presigned_url(self, *args, **kwargs):
            return DummySigned()

        async def inspect_object(self, path, *, ttl):
            if path == "courses/course-1/lessons/lesson-1/video/demo.mp4":
                return worker.storage_service.StorageObjectMetadata(
                    path=path,
                    content_type="video/mp4",
                    size_bytes=12,
                )
            raise worker.storage_service.StorageObjectNotFoundError("missing")

        async def create_upload_url(self, *args, **kwargs):
            raise AssertionError("invalid HLS playlist must not upload output")

    async def fake_download_to_file(url, destination):
        calls["download_url"] = url
        calls["download_destination"] = destination
        destination.write_bytes(b"local-video-source")

    async def fake_probe_hls_media_info(input_source):
        calls["media_probe_input"] = input_source
        return {
            "duration_seconds": 33,
            "stream_info": {
                "video_codec": "h264",
                "pixel_format": "yuv420p",
                "audio_codec": "aac",
                "width": 1920,
                "height": 1080,
                "rotation_degrees": 0,
            },
        }

    async def fake_run_ffmpeg_hls(
        input_source,
        playlist_file,
        *,
        duration_seconds,
        stream_info,
        input_label=None,
    ):
        calls["hls_input"] = input_source
        calls["hls_duration_seconds"] = duration_seconds
        calls["hls_stream_info"] = stream_info
        if segment_filename is not None:
            (playlist_file.parent / segment_filename).write_bytes(b"segment")
        playlist_file.write_text(
            "\n".join(["#EXTM3U", playlist_line, "#EXT-X-ENDLIST"]),
            encoding="utf-8",
        )

    async def fake_mark_ready(**kwargs):
        raise AssertionError("invalid HLS playlist must not mark ready")

    async def fake_consume_attempt():
        calls["attempt_consumed"] = True

    monkeypatch.setattr(
        worker.storage_service,
        "get_storage_service",
        lambda bucket: DummyStorage(),
    )
    monkeypatch.setattr(worker, "_download_to_file", fake_download_to_file)
    monkeypatch.setattr(worker, "_probe_hls_media_info", fake_probe_hls_media_info)
    monkeypatch.setattr(worker, "_run_ffmpeg_hls", fake_run_ffmpeg_hls)
    monkeypatch.setattr(
        worker.media_assets_repo,
        "mark_media_asset_ready_from_worker",
        fake_mark_ready,
    )

    with pytest.raises(RuntimeError, match=expected_error):
        await worker._transcode_lesson_video_hls_asset(
            {
                "id": "video-asset-invalid-segment",
                "media_type": "video",
                "purpose": "lesson_media",
                "original_object_path": "courses/course-1/lessons/lesson-1/video/demo.mp4",
                "storage_bucket": "course-media",
            },
            fake_consume_attempt,
        )

    assert calls["attempt_consumed"] is True
    assert calls["download_url"] == "https://example.invalid/source"
    assert calls["media_probe_input"] == calls["download_destination"]
    assert calls["hls_input"] == calls["download_destination"]
    assert not calls["download_destination"].exists()
    assert calls["hls_duration_seconds"] == 33
    assert calls["hls_stream_info"] == {
        "video_codec": "h264",
        "pixel_format": "yuv420p",
        "audio_codec": "aac",
        "width": 1920,
        "height": 1080,
        "rotation_degrees": 0,
    }


def test_lesson_video_hls_timeout_strategy_scales_with_duration() -> None:
    assert worker._ffmpeg_hls_timeout_seconds(33) == 300.0
    assert worker._ffmpeg_hls_timeout_seconds(20 * 60) == 600.0
    assert worker._ffmpeg_hls_timeout_seconds(60 * 60) == 1800.0
    assert worker._ffmpeg_hls_timeout_seconds(2 * 60 * 60) == 1800.0
    assert worker._ffmpeg_hls_timeout_seconds(None) == 900.0


def test_lesson_video_hls_timeout_expands_for_1080p_filtered_encode() -> None:
    timeout = worker._ffmpeg_hls_timeout_seconds(
        47,
        stream_info={
            "video_codec": "h264",
            "pixel_format": "yuv420p",
            "audio_codec": "aac",
            "width": 1920,
            "height": 1080,
            "rotation_degrees": 270,
        },
        processing_mode="encode",
        video_filter="transpose=clock,transpose=clock",
    )

    assert timeout > 300.0
    assert timeout <= 1800.0


def test_lesson_video_hls_timeout_does_not_blindly_expand_copy_paths() -> None:
    assert (
        worker._ffmpeg_hls_timeout_seconds(
            47,
            stream_info={
                "video_codec": "h264",
                "pixel_format": "yuv420p",
                "audio_codec": "aac",
                "width": 1920,
                "height": 1080,
                "rotation_degrees": 0,
            },
            processing_mode="copy",
            video_filter=None,
        )
        == 300.0
    )


def test_lesson_video_hls_compatibility_detection() -> None:
    compatible = {
        "video_codec": "h264",
        "pixel_format": "yuv420p",
        "audio_codec": "aac",
    }
    incompatible = {
        "video_codec": "hevc",
        "pixel_format": "yuv420p",
        "audio_codec": "aac",
    }

    assert worker._hls_processing_mode(compatible) == "copy"
    assert worker._hls_processing_mode(incompatible) == "encode"


def test_lesson_video_hls_rotation_metadata_forces_pixel_encode() -> None:
    stream_info = {
        "video_codec": "h264",
        "pixel_format": "yuv420p",
        "audio_codec": "aac",
        "width": 1920,
        "height": 1080,
        "rotation_degrees": 90,
    }

    assert worker._hls_processing_mode(stream_info) == "encode"
    assert (
        worker._hls_orientation_normalization_filter(stream_info) == "transpose=cclock"
    )


def test_lesson_video_hls_mov_rotation_270_portrait_normalizes_once() -> None:
    stream_info = {
        "video_codec": "h264",
        "pixel_format": "yuv420p",
        "audio_codec": "aac",
        "width": 1920,
        "height": 1080,
        "rotation_degrees": 270,
    }

    assert (
        worker._hls_orientation_normalization_filter(stream_info) == "transpose=clock"
    )
    assert worker._hls_processing_mode(stream_info) == "encode"
    assert worker._hls_expected_output_dimensions_from_source(stream_info) == (
        1080,
        1920,
    )


def test_lesson_video_hls_mov_rotation_270_does_not_chase_landscape_layout() -> None:
    stream_info = {
        "video_codec": "h264",
        "pixel_format": "yuv420p",
        "audio_codec": "aac",
        "width": 1920,
        "height": 1080,
        "rotation_degrees": 270,
    }

    assert (
        worker._hls_orientation_normalization_filter(stream_info) == "transpose=clock"
    )
    assert worker._hls_processing_mode(stream_info) == "encode"
    assert worker._hls_expected_output_dimensions_from_source(stream_info) == (
        1080,
        1920,
    )


def test_lesson_video_hls_source_orientation_does_not_use_layout_target() -> None:
    stream_info = {
        "video_codec": "h264",
        "pixel_format": "yuv420p",
        "audio_codec": "aac",
        "width": 1920,
        "height": 1080,
        "rotation_degrees": 0,
    }

    assert worker._hls_orientation_normalization_filter(stream_info) is None
    assert worker._hls_processing_mode(stream_info) == "copy"
    assert worker._hls_expected_output_dimensions_from_source(stream_info) == (
        1920,
        1080,
    )


def test_lesson_video_hls_landscape_orientation_keeps_landscape_pixels() -> None:
    stream_info = {
        "video_codec": "h264",
        "pixel_format": "yuv420p",
        "audio_codec": "aac",
        "width": 1920,
        "height": 1080,
        "rotation_degrees": 0,
    }

    assert worker._hls_orientation_normalization_filter(stream_info) is None
    assert worker._hls_processing_mode(stream_info) == "copy"


def test_lesson_video_hls_ffprobe_rotation_metadata_parses_display_matrix() -> None:
    stream_info = worker._hls_stream_info_from_ffprobe_payload(
        {
            "streams": [
                {
                    "codec_type": "video",
                    "codec_name": "h264",
                    "pix_fmt": "yuv420p",
                    "width": 1920,
                    "height": 1080,
                    "side_data_list": [
                        {
                            "side_data_type": "Display Matrix",
                            "rotation": -90,
                        }
                    ],
                },
                {"codec_type": "audio", "codec_name": "aac"},
            ],
            "format": {},
        }
    )

    assert stream_info["rotation_degrees"] == 270
    assert worker._display_dimensions_from_stream_info(stream_info) == (1080, 1920)


def test_lesson_video_hls_ffmpeg_stream_inspection_parses_compatible_input() -> None:
    output = """
Input #0, mov,mp4,m4a,3gp,3g2,mj2, from 'demo.mp4':
  Duration: 00:25:32.10, start: 0.000000, bitrate: 205 kb/s
  Stream #0:0[0x1](eng): Video: h264 (Main), yuv420p(tv, progressive), 1078x720, 76 kb/s, 30 fps
  Stream #0:1[0x2](eng): Audio: aac (LC), 44100 Hz, stereo, fltp, 125 kb/s
"""

    stream_info = worker._hls_stream_info_from_ffmpeg_output(output)

    assert stream_info == {
        "video_codec": "h264",
        "pixel_format": "yuv420p",
        "audio_codec": "aac",
        "width": 1078,
        "height": 720,
        "rotation_degrees": 0,
        "video_bitrate": None,
        "audio_bitrate": None,
        "container_bitrate": None,
    }
    assert worker._hls_processing_mode(stream_info) == "copy"


def test_lesson_video_hls_ffmpeg_stream_inspection_parses_rotation() -> None:
    output = """
Input #0, mov,mp4,m4a,3gp,3g2,mj2, from 'phone.mov':
  Duration: 00:00:12.00, start: 0.000000, bitrate: 1200 kb/s
  Stream #0:0[0x1](und): Video: h264 (Main), yuv420p(tv, progressive), 1920x1080, 30 fps
    Side data:
      displaymatrix: rotation of -90.00 degrees
  Stream #0:1[0x2](und): Audio: aac (LC), 44100 Hz, stereo, fltp
"""

    stream_info = worker._hls_stream_info_from_ffmpeg_output(output)

    assert stream_info["rotation_degrees"] == 270
    assert worker._display_dimensions_from_stream_info(stream_info) == (1080, 1920)


@pytest.mark.anyio("asyncio")
async def test_lesson_video_hls_media_probe_combines_duration_and_stream_info(
    monkeypatch,
    tmp_path,
) -> None:
    calls: dict[str, object] = {}
    input_path = tmp_path / "source.mp4"
    input_path.write_bytes(b"mp4-bytes")

    monkeypatch.setattr(worker, "_ffprobe_executable", lambda: None)

    async def fake_run_subprocess(
        command, *, label, timeout_seconds, allow_nonzero=False
    ):
        calls["command"] = command
        calls["label"] = label
        return (
            1,
            "",
            """
Input #0, mov,mp4,m4a,3gp,3g2,mj2, from 'source.mp4':
  Duration: 00:25:32.10, start: 0.000000, bitrate: 205 kb/s
  Stream #0:0[0x1](eng): Video: h264 (Main), yuv420p(tv, progressive), 1078x720, 76 kb/s, 30 fps
  Stream #0:1[0x2](eng): Audio: aac (LC), 44100 Hz, stereo, fltp, 125 kb/s
""",
        )

    monkeypatch.setattr(worker, "_run_subprocess", fake_run_subprocess)

    result = await worker._probe_hls_media_info(input_path)

    assert calls["label"] == "ffmpeg HLS media info"
    assert result["duration_seconds"] == 1532
    assert result["stream_info"]["video_codec"] == "h264"
    assert result["stream_info"]["pixel_format"] == "yuv420p"
    assert result["stream_info"]["audio_codec"] == "aac"


@pytest.mark.anyio("asyncio")
async def test_lesson_video_hls_uses_long_video_timeout(monkeypatch, tmp_path):
    calls: dict[str, object] = {}
    input_path = tmp_path / "source.mp4"
    playlist_path = tmp_path / "hls" / "index.m3u8"
    input_path.write_bytes(b"mp4-bytes")

    async def fake_run_subprocess(
        command, *, label, timeout_seconds, allow_nonzero=False
    ):
        calls["label"] = label
        calls["timeout_seconds"] = timeout_seconds
        playlist_path.write_text(
            "#EXTM3U\nsegment_00000.ts\n#EXT-X-ENDLIST",
            encoding="utf-8",
        )
        return 0, "", ""

    monkeypatch.setattr(worker, "_run_subprocess", fake_run_subprocess)

    await worker._run_ffmpeg_hls(
        input_path,
        playlist_path,
        duration_seconds=60 * 60,
        stream_info={
            "video_codec": "h264",
            "pixel_format": "yuv420p",
            "audio_codec": "aac",
        },
    )

    assert calls == {
        "label": "ffmpeg HLS",
        "timeout_seconds": 1800.0,
    }


@pytest.mark.anyio("asyncio")
async def test_lesson_video_hls_compatible_input_uses_copy_mode(
    monkeypatch,
    tmp_path,
):
    calls: dict[str, object] = {}
    input_path = tmp_path / "source.mp4"
    playlist_path = tmp_path / "hls" / "index.m3u8"
    input_path.write_bytes(b"mp4-bytes")

    async def fake_run_subprocess(
        command, *, label, timeout_seconds, allow_nonzero=False
    ):
        calls["command"] = command
        calls["timeout_seconds"] = timeout_seconds
        playlist_path.write_text(
            "#EXTM3U\nsegment_00000.ts\n#EXT-X-ENDLIST",
            encoding="utf-8",
        )
        return 0, "", ""

    async def fail_media_probe(input_source):
        raise AssertionError("HLS stream info must be reused after the first probe")

    monkeypatch.setattr(worker, "_run_subprocess", fake_run_subprocess)
    monkeypatch.setattr(worker, "_probe_hls_media_info", fail_media_probe)

    await worker._run_ffmpeg_hls(
        input_path,
        playlist_path,
        duration_seconds=33,
        stream_info={
            "video_codec": "h264",
            "pixel_format": "yuv420p",
            "audio_codec": "aac",
        },
    )

    command = calls["command"]
    assert command[command.index("-c:v") + 1] == "copy"
    assert command[command.index("-c:a") + 1] == "copy"
    assert "libx264" not in command
    assert "-preset" not in command
    assert command[command.index("-threads") + 1] == "0"
    assert command[command.index("-hls_flags") + 1] == "independent_segments"
    assert calls["timeout_seconds"] == 300.0


@pytest.mark.anyio("asyncio")
async def test_lesson_video_hls_noncompatible_input_uses_full_encode(
    monkeypatch,
    tmp_path,
):
    calls: dict[str, object] = {}
    input_path = tmp_path / "source.mp4"
    playlist_path = tmp_path / "hls" / "index.m3u8"
    input_path.write_bytes(b"mp4-bytes")

    async def fake_run_subprocess(
        command, *, label, timeout_seconds, allow_nonzero=False
    ):
        calls["command"] = command
        playlist_path.write_text(
            "#EXTM3U\nsegment_00000.ts\n#EXT-X-ENDLIST",
            encoding="utf-8",
        )
        return 0, "", ""

    monkeypatch.setattr(worker, "_run_subprocess", fake_run_subprocess)

    await worker._run_ffmpeg_hls(
        input_path,
        playlist_path,
        duration_seconds=33,
        stream_info={
            "video_codec": "hevc",
            "pixel_format": "yuv420p",
            "audio_codec": "aac",
        },
    )

    command = calls["command"]
    assert command[command.index("-c:v") + 1] == "libx264"
    assert command[command.index("-preset") + 1] == "veryfast"
    assert command[command.index("-pix_fmt") + 1] == "yuv420p"
    assert command[command.index("-threads") + 1] == "0"
    assert command[command.index("-hls_flags") + 1] == "independent_segments"


@pytest.mark.anyio("asyncio")
async def test_lesson_video_hls_source_landscape_without_rotation_uses_copy_mode(
    monkeypatch,
    tmp_path,
):
    calls: dict[str, object] = {}
    input_path = tmp_path / "source.mp4"
    playlist_path = tmp_path / "hls" / "index.m3u8"
    input_path.write_bytes(b"mp4-bytes")

    async def fake_run_subprocess(
        command, *, label, timeout_seconds, allow_nonzero=False
    ):
        calls["command"] = command
        playlist_path.write_text(
            "#EXTM3U\nsegment_00000.ts\n#EXT-X-ENDLIST",
            encoding="utf-8",
        )
        return 0, "", ""

    monkeypatch.setattr(worker, "_run_subprocess", fake_run_subprocess)

    await worker._run_ffmpeg_hls(
        input_path,
        playlist_path,
        duration_seconds=33,
        stream_info={
            "video_codec": "h264",
            "pixel_format": "yuv420p",
            "audio_codec": "aac",
            "width": 1920,
            "height": 1080,
            "rotation_degrees": 0,
        },
    )

    command = calls["command"]
    assert command.index("-noautorotate") < command.index("-i")
    assert "-vf" not in command
    assert command[command.index("-c:v") + 1] == "copy"


@pytest.mark.anyio("asyncio")
async def test_lesson_video_hls_mov_rotation_270_command_disables_autorotate(
    monkeypatch,
    tmp_path,
):
    calls: dict[str, object] = {}
    input_path = tmp_path / "source.mov"
    playlist_path = tmp_path / "hls" / "index.m3u8"
    input_path.write_bytes(b"mov-bytes")

    async def fake_run_subprocess(
        command, *, label, timeout_seconds, allow_nonzero=False
    ):
        calls["command"] = command
        playlist_path.write_text(
            "#EXTM3U\nsegment_00000.ts\n#EXT-X-ENDLIST",
            encoding="utf-8",
        )
        return 0, "", ""

    monkeypatch.setattr(worker, "_run_subprocess", fake_run_subprocess)

    await worker._run_ffmpeg_hls(
        input_path,
        playlist_path,
        duration_seconds=33,
        stream_info={
            "video_codec": "h264",
            "pixel_format": "yuv420p",
            "audio_codec": "aac",
            "width": 1920,
            "height": 1080,
            "rotation_degrees": 270,
        },
    )

    command = calls["command"]
    assert command.index("-noautorotate") < command.index("-i")
    assert command[command.index("-vf") + 1] == "transpose=clock"
    assert command[command.index("-map_metadata") + 1] == "-1"
    assert command[command.index("-c:v") + 1] == "libx264"


@pytest.mark.anyio("asyncio")
async def test_lesson_video_hls_mov_rotation_270_command_normalizes_once(
    monkeypatch,
    tmp_path,
):
    calls: dict[str, object] = {}
    input_path = tmp_path / "source.mov"
    playlist_path = tmp_path / "hls" / "index.m3u8"
    input_path.write_bytes(b"mov-bytes")

    async def fake_run_subprocess(
        command, *, label, timeout_seconds, allow_nonzero=False
    ):
        calls["command"] = command
        playlist_path.write_text(
            "#EXTM3U\nsegment_00000.ts\n#EXT-X-ENDLIST",
            encoding="utf-8",
        )
        return 0, "", ""

    monkeypatch.setattr(worker, "_run_subprocess", fake_run_subprocess)

    await worker._run_ffmpeg_hls(
        input_path,
        playlist_path,
        duration_seconds=33,
        stream_info={
            "video_codec": "h264",
            "pixel_format": "yuv420p",
            "audio_codec": "aac",
            "width": 1920,
            "height": 1080,
            "rotation_degrees": 270,
        },
    )

    command = calls["command"]
    assert command.index("-noautorotate") < command.index("-i")
    assert command[command.index("-vf") + 1] == "transpose=clock"
    assert command[command.index("-c:v") + 1] == "libx264"


@pytest.mark.anyio("asyncio")
async def test_lesson_video_hls_local_validation_accepts_portrait_mov_output(
    monkeypatch,
    tmp_path,
):
    calls: dict[str, object] = {}
    playlist_path = tmp_path / "hls" / "index.m3u8"
    segment_path = tmp_path / "hls" / "segment_00000.ts"
    playlist_path.parent.mkdir()
    segment_path.write_bytes(b"media-segment")
    playlist_path.write_text(
        "#EXTM3U\nsegment_00000.ts\n#EXT-X-ENDLIST",
        encoding="utf-8",
    )

    async def fake_probe_hls_media_info(input_source):
        calls["probe_input"] = input_source
        return {
            "duration_seconds": 33,
            "stream_info": {
                "video_codec": "h264",
                "pixel_format": "yuv420p",
                "audio_codec": "aac",
                "width": 1080,
                "height": 1920,
                "rotation_degrees": 0,
            },
        }

    async def fake_run_subprocess(
        command, *, label, timeout_seconds, allow_nonzero=False
    ):
        calls["decode_command"] = command
        calls["decode_label"] = label
        calls["decode_timeout_seconds"] = timeout_seconds
        return 0, "", ""

    monkeypatch.setattr(worker, "_probe_hls_media_info", fake_probe_hls_media_info)
    monkeypatch.setattr(worker, "_run_subprocess", fake_run_subprocess)

    await worker._validate_local_hls_output(
        playlist_file=playlist_path,
        segment_outputs=[
            (segment_path, "media/video-asset/playback/hls/segment_00000.ts")
        ],
        source_stream_info={
            "video_codec": "h264",
            "pixel_format": "yuv420p",
            "audio_codec": "aac",
            "width": 1920,
            "height": 1080,
            "rotation_degrees": 270,
        },
        duration_seconds=33,
    )

    assert calls["probe_input"] == playlist_path
    assert calls["decode_label"] == "ffmpeg HLS validation decode"
    assert "-xerror" in calls["decode_command"]
    assert calls["decode_timeout_seconds"] >= 300.0


@pytest.mark.anyio("asyncio")
async def test_lesson_video_hls_local_validation_rejects_wrong_dimensions(
    monkeypatch,
    tmp_path,
):
    playlist_path = tmp_path / "hls" / "index.m3u8"
    segment_path = tmp_path / "hls" / "segment_00000.ts"
    playlist_path.parent.mkdir()
    segment_path.write_bytes(b"media-segment")
    playlist_path.write_text(
        "#EXTM3U\nsegment_00000.ts\n#EXT-X-ENDLIST",
        encoding="utf-8",
    )

    async def fake_probe_hls_media_info(input_source):
        return {
            "duration_seconds": 33,
            "stream_info": {
                "video_codec": "h264",
                "pixel_format": "yuv420p",
                "audio_codec": "aac",
                "width": 1920,
                "height": 1080,
                "rotation_degrees": 0,
            },
        }

    async def fail_run_subprocess(*args, **kwargs):
        raise AssertionError("wrong dimensions must fail before decode")

    monkeypatch.setattr(worker, "_probe_hls_media_info", fake_probe_hls_media_info)
    monkeypatch.setattr(worker, "_run_subprocess", fail_run_subprocess)

    with pytest.raises(RuntimeError, match="output dimensions mismatch"):
        await worker._validate_local_hls_output(
            playlist_file=playlist_path,
            segment_outputs=[
                (segment_path, "media/video-asset/playback/hls/segment_00000.ts")
            ],
            source_stream_info={
                "video_codec": "h264",
                "pixel_format": "yuv420p",
                "audio_codec": "aac",
                "width": 1920,
                "height": 1080,
                "rotation_degrees": 270,
            },
            duration_seconds=33,
        )


@pytest.mark.anyio("asyncio")
async def test_lesson_video_hls_local_validation_rejects_remaining_rotation_metadata(
    monkeypatch,
    tmp_path,
):
    playlist_path = tmp_path / "hls" / "index.m3u8"
    segment_path = tmp_path / "hls" / "segment_00000.ts"
    playlist_path.parent.mkdir()
    segment_path.write_bytes(b"media-segment")
    playlist_path.write_text(
        "#EXTM3U\nsegment_00000.ts\n#EXT-X-ENDLIST",
        encoding="utf-8",
    )

    async def fake_probe_hls_media_info(input_source):
        return {
            "duration_seconds": 33,
            "stream_info": {
                "video_codec": "h264",
                "pixel_format": "yuv420p",
                "audio_codec": "aac",
                "width": 1080,
                "height": 1920,
                "rotation_degrees": 270,
            },
        }

    async def fail_run_subprocess(*args, **kwargs):
        raise AssertionError("remaining rotation metadata must fail before decode")

    monkeypatch.setattr(worker, "_probe_hls_media_info", fake_probe_hls_media_info)
    monkeypatch.setattr(worker, "_run_subprocess", fail_run_subprocess)

    with pytest.raises(RuntimeError, match="output rotation metadata remains"):
        await worker._validate_local_hls_output(
            playlist_file=playlist_path,
            segment_outputs=[
                (segment_path, "media/video-asset/playback/hls/segment_00000.ts")
            ],
            source_stream_info={
                "video_codec": "h264",
                "pixel_format": "yuv420p",
                "audio_codec": "aac",
                "width": 1920,
                "height": 1080,
                "rotation_degrees": 270,
            },
            duration_seconds=33,
        )


@pytest.mark.anyio("asyncio")
async def test_lesson_video_hls_invalid_local_decode_fails_before_upload_or_ready(
    monkeypatch,
):
    calls: dict[str, object] = {}
    media_id = "video-asset-invalid-local-decode"
    source_path = "courses/course-1/lessons/lesson-1/video/demo.mov"

    class DummySigned:
        url = "https://example.invalid/source"

    class DummyStorage:
        bucket = "course-media"

        async def get_presigned_url(self, *args, **kwargs):
            return DummySigned()

        async def inspect_object(self, path, *, ttl):
            if path == source_path:
                return worker.storage_service.StorageObjectMetadata(
                    path=path,
                    content_type="video/quicktime",
                    size_bytes=12,
                )
            raise worker.storage_service.StorageObjectNotFoundError("missing")

        async def create_upload_url(self, *args, **kwargs):
            raise AssertionError("invalid local HLS output must not upload")

    async def fake_download_to_file(url, destination):
        calls["download_destination"] = destination
        destination.write_bytes(b"local-video-source")

    async def fake_probe_hls_media_info(input_source):
        calls.setdefault("probe_inputs", []).append(input_source)
        if Path(input_source).name == "index.m3u8":
            return {
                "duration_seconds": 33,
                "stream_info": {
                    "video_codec": "h264",
                    "pixel_format": "yuv420p",
                    "audio_codec": "aac",
                    "width": 1080,
                    "height": 1920,
                    "rotation_degrees": 0,
                },
            }
        return {
            "duration_seconds": 33,
            "stream_info": {
                "video_codec": "h264",
                "pixel_format": "yuv420p",
                "audio_codec": "aac",
                "width": 1920,
                "height": 1080,
                "rotation_degrees": 270,
            },
        }

    async def fake_run_ffmpeg_hls(
        input_source,
        playlist_file,
        *,
        duration_seconds,
        stream_info,
        input_label=None,
    ):
        calls["hls_input"] = input_source
        (playlist_file.parent / "segment_00000.ts").write_bytes(b"x")
        playlist_file.write_text(
            "#EXTM3U\nsegment_00000.ts\n#EXT-X-ENDLIST",
            encoding="utf-8",
        )

    async def fake_run_subprocess(
        command, *, label, timeout_seconds, allow_nonzero=False
    ):
        calls["decode_label"] = label
        raise RuntimeError("invalid data found when processing input")

    async def fake_mark_ready(**kwargs):
        raise AssertionError("invalid local HLS output must not mark ready")

    async def fake_consume_attempt():
        calls["attempt_consumed"] = True

    monkeypatch.setattr(
        worker.storage_service,
        "get_storage_service",
        lambda bucket: DummyStorage(),
    )
    monkeypatch.setattr(worker, "_download_to_file", fake_download_to_file)
    monkeypatch.setattr(worker, "_probe_hls_media_info", fake_probe_hls_media_info)
    monkeypatch.setattr(worker, "_run_ffmpeg_hls", fake_run_ffmpeg_hls)
    monkeypatch.setattr(worker, "_run_subprocess", fake_run_subprocess)
    monkeypatch.setattr(
        worker.media_assets_repo,
        "mark_media_asset_ready_from_worker",
        fake_mark_ready,
    )

    with pytest.raises(RuntimeError, match="generated playlist is not decodable"):
        await worker._transcode_lesson_video_hls_asset(
            {
                "id": media_id,
                "media_type": "video",
                "purpose": "lesson_media",
                "original_object_path": source_path,
                "storage_bucket": "course-media",
                "display_orientation": "landscape",
            },
            fake_consume_attempt,
        )

    assert calls["attempt_consumed"] is True
    assert calls["decode_label"] == "ffmpeg HLS validation decode"
    assert len(calls["probe_inputs"]) == 2


@pytest.mark.anyio("asyncio")
async def test_lesson_video_hls_subprocess_timeout_uses_contract_message(
    monkeypatch,
    tmp_path,
):
    input_path = tmp_path / "source.mp4"
    playlist_path = tmp_path / "hls" / "index.m3u8"
    input_path.write_bytes(b"mp4-bytes")

    async def fake_run_subprocess(
        command, *, label, timeout_seconds, allow_nonzero=False
    ):
        raise worker.SubprocessTimeoutError("ffmpeg HLS timed out after 300s")

    monkeypatch.setattr(worker, "_run_subprocess", fake_run_subprocess)

    with pytest.raises(worker.MediaTranscodeTimeoutError, match="transcode timeout"):
        await worker._run_ffmpeg_hls(
            input_path,
            playlist_path,
            duration_seconds=33,
            stream_info={
                "video_codec": "h264",
                "pixel_format": "yuv420p",
                "audio_codec": "aac",
            },
        )


@pytest.mark.anyio("asyncio")
async def test_run_subprocess_captures_stderr_heavy_output_without_deadlock():
    stderr_chars = 1024 * 1024
    code = (
        "import sys; " f"sys.stderr.write('x' * {stderr_chars}); " "sys.stderr.flush()"
    )

    returncode, stdout, stderr = await worker._run_subprocess(
        [sys.executable, "-c", code],
        label="stderr heavy fixture",
        timeout_seconds=10,
    )

    assert returncode == 0
    assert stdout == ""
    assert len(stderr) == stderr_chars


@pytest.mark.anyio("asyncio")
async def test_lesson_video_hls_timeout_marks_failed_without_retry(monkeypatch):
    calls: dict[str, object] = {}

    async def fake_increment_processing_attempts(*, media_id: str):
        calls["increment"] = media_id

    async def fake_mark_media_asset_failed(**kwargs):
        calls["failed"] = kwargs

    async def fake_transcode_asset(asset, consume_attempt):
        await consume_attempt()
        raise worker.MediaTranscodeTimeoutError("transcode timeout")

    monkeypatch.setattr(
        worker.media_assets_repo,
        "compute_backoff",
        lambda *args, **kwargs: timedelta(seconds=30),
    )
    monkeypatch.setattr(
        worker.media_assets_repo,
        "increment_processing_attempts",
        fake_increment_processing_attempts,
    )
    monkeypatch.setattr(
        worker.media_assets_repo,
        "mark_media_asset_failed",
        fake_mark_media_asset_failed,
    )
    monkeypatch.setattr(worker, "_transcode_asset", fake_transcode_asset)

    await worker._process_asset(
        {
            "id": "video-timeout",
            "processing_attempts": 0,
            "media_type": "video",
            "purpose": "lesson_media",
            "original_object_path": "courses/course-1/lessons/lesson-1/video/demo.mp4",
        }
    )

    assert calls["increment"] == "video-timeout"
    assert calls["failed"] == {
        "media_id": "video-timeout",
        "error_message": "transcode timeout",
    }


@pytest.mark.anyio("asyncio")
async def test_broken_lesson_video_ffmpeg_failure_still_fails_with_backoff(monkeypatch):
    fixed_now = datetime(2026, 1, 25, tzinfo=timezone.utc)
    calls: dict[str, object] = {}

    async def fake_increment_processing_attempts(*, media_id: str):
        calls["increment"] = media_id

    async def fake_mark_media_asset_failed(**kwargs):
        calls["failed"] = kwargs

    async def fake_transcode_asset(asset, consume_attempt):
        await consume_attempt()
        raise RuntimeError("Invalid data found when processing input")

    monkeypatch.setattr(worker, "_now", lambda: fixed_now)
    monkeypatch.setattr(
        worker.media_assets_repo,
        "compute_backoff",
        lambda attempts, max_seconds: timedelta(seconds=30),
    )
    monkeypatch.setattr(
        worker.media_assets_repo,
        "increment_processing_attempts",
        fake_increment_processing_attempts,
    )
    monkeypatch.setattr(
        worker.media_assets_repo,
        "mark_media_asset_failed",
        fake_mark_media_asset_failed,
    )
    monkeypatch.setattr(worker, "_transcode_asset", fake_transcode_asset)

    await worker._process_asset(
        {
            "id": "video-broken",
            "processing_attempts": 0,
            "media_type": "video",
            "purpose": "lesson_media",
            "original_object_path": "courses/course-1/lessons/lesson-1/video/broken.mp4",
        }
    )

    assert calls["increment"] == "video-broken"
    assert calls["failed"] == {
        "media_id": "video-broken",
        "error_message": "Invalid data found when processing input",
        "next_retry_at": fixed_now + timedelta(seconds=30),
    }


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize(
    ("purpose", "media_type", "source_path", "source_content_type", "expected_error"),
    [
        (
            "lesson_media",
            "image",
            "lessons/lesson-1/images/demo.webp",
            "image/webp",
            "Unsupported lesson image passthrough format",
        ),
        (
            "lesson_media",
            "video",
            "courses/course-1/lessons/lesson-1/video/demo.bin",
            "application/octet-stream",
            "Unsupported lesson video source format",
        ),
        (
            "lesson_media",
            "document",
            "courses/course-1/lessons/lesson-1/documents/guide.txt",
            "text/plain",
            "Unsupported lesson document passthrough format",
        ),
        (
            "lesson_exercise_media",
            "document",
            "courses/course-1/lessons/lesson-1/exercises/exercise-1/documents/guide.txt",
            "text/plain",
            "Unsupported lesson document passthrough format",
        ),
    ],
)
async def test_lesson_media_processing_failures_mark_failed_closed(
    monkeypatch,
    purpose,
    media_type,
    source_path,
    source_content_type,
    expected_error,
):
    fixed_now = datetime(2026, 1, 25, tzinfo=timezone.utc)
    calls: dict[str, object] = {}
    source_bucket = "public-media" if media_type == "image" else "course-media"

    class DummyStorage:
        def __init__(self, bucket: str):
            self.bucket = bucket

        async def inspect_object(self, path, *, ttl):
            assert self.bucket == source_bucket
            assert path == source_path
            return worker.storage_service.StorageObjectMetadata(
                path=path,
                content_type=source_content_type,
                size_bytes=12,
            )

    async def fake_increment_processing_attempts(*, media_id: str):
        calls["increment"] = media_id

    async def fake_mark_media_asset_failed(**kwargs):
        calls["failed"] = kwargs

    async def fail_mark_ready(**kwargs):
        raise AssertionError("unsupported passthrough must not mark ready")

    monkeypatch.setattr(worker, "_now", lambda: fixed_now)
    monkeypatch.setattr(
        worker.media_assets_repo,
        "compute_backoff",
        lambda attempts, max_seconds: timedelta(seconds=30),
    )
    monkeypatch.setattr(
        worker.storage_service,
        "get_storage_service",
        lambda bucket: DummyStorage(bucket),
    )
    monkeypatch.setattr(
        worker.media_assets_repo,
        "increment_processing_attempts",
        fake_increment_processing_attempts,
    )
    monkeypatch.setattr(
        worker.media_assets_repo,
        "mark_media_asset_failed",
        fake_mark_media_asset_failed,
    )
    monkeypatch.setattr(
        worker.media_assets_repo,
        "mark_media_asset_ready_from_worker",
        fail_mark_ready,
    )
    await worker._process_asset(
        {
            "id": f"{purpose}-{media_type}-asset-unsupported",
            "processing_attempts": 0,
            "media_type": media_type,
            "purpose": purpose,
            "original_object_path": source_path,
        }
    )

    media_id = f"{purpose}-{media_type}-asset-unsupported"
    assert calls["increment"] == media_id
    if media_type == "video":
        assert calls["failed"] == {
            "media_id": media_id,
            "error_message": worker.media_assets_repo.VIDEO_UNSUPPORTED_MEDIA_CONTRACT_DETAIL,
            "failure_reason": worker.media_assets_repo.VIDEO_UNSUPPORTED_MEDIA_CONTRACT_REASON,
        }
    else:
        assert calls["failed"] == {
            "media_id": media_id,
            "error_message": expected_error,
            "next_retry_at": fixed_now + timedelta(seconds=30),
        }


def test_worker_queue_claim_includes_lesson_image_video_document() -> None:
    source = (
        Path(__file__).resolve().parents[1] / "app/repositories/media_assets.py"
    ).read_text(encoding="utf-8")

    assert "'lesson_media'::app.media_purpose" in source
    assert "'image'::app.media_type" in source
    assert "'video'::app.media_type" in source
    assert "'document'::app.media_type" in source


@pytest.mark.anyio("asyncio")
async def test_derived_upload_falls_back_to_local_storage_in_local_mode(
    monkeypatch,
    tmp_path,
) -> None:
    monkeypatch.setattr(worker.settings, "mcp_mode", "local")
    monkeypatch.setattr(worker.settings, "media_root", str(tmp_path))
    source = tmp_path / "source.mp3"
    source.write_bytes(b"mp3-bytes")

    class DummyStorage:
        bucket = "course-media"

        async def create_upload_url(self, *args, **kwargs):
            raise worker.storage_service.StorageServiceError("upload signing failed")

    await worker._upload_derived_file(
        storage=DummyStorage(),
        object_path="media/derived/audio/demo.mp3",
        source=source,
        content_type="audio/mpeg",
        upsert=True,
        cache_seconds=3600,
    )

    target = tmp_path / "course-media" / "media" / "derived" / "audio" / "demo.mp3"
    assert target.read_bytes() == b"mp3-bytes"
    assert worker._local_storage_object_exists(
        "course-media", "media/derived/audio/demo.mp3"
    )


def test_worker_never_assigns_course_cover_identity() -> None:
    source = Path(worker.__file__).read_text(encoding="utf-8")

    assert "cover_media_id" not in source
    assert "courses_repo" not in source
    assert "update_course(" not in source
    assert "set_course_cover" not in source


@pytest.mark.anyio("asyncio")
async def test_ready_verification_rejects_missing_storage_proof() -> None:
    class DummyStorage:
        bucket = "public-media"

        async def inspect_object(self, path, *, ttl):
            raise worker.storage_service.StorageObjectNotFoundError("missing")

    with pytest.raises(RuntimeError, match="playback object is missing"):
        await worker._verify_ready_contract(
            asset={"media_type": "image", "purpose": "course_cover"},
            playback_storage=DummyStorage(),
            playback_object_path="media/derived/cover/courses/course-1/source.jpg",
            playback_format="jpg",
            playback_content_type="image/jpeg",
            duration_seconds=None,
        )


@pytest.mark.anyio("asyncio")
async def test_course_cover_image_transcode_marks_ready_with_jpg_format(
    monkeypatch,
) -> None:
    calls: dict[str, object] = {}

    class DummySigned:
        url = "https://example.invalid/source"

    class DummyUpload:
        url = "https://example.invalid/upload"
        headers = {"content-type": "image/jpeg"}

    class DummyStorage:
        def __init__(self, bucket: str):
            self.bucket = bucket

        async def get_presigned_url(self, path, **kwargs):
            calls.setdefault("presigned_paths", []).append(path)
            calls.setdefault("presigned_kwargs", []).append(kwargs)
            return DummySigned()

        async def create_upload_url(self, path, *, content_type, upsert, cache_seconds):
            calls["upload_path"] = path
            calls["upload_content_type"] = content_type
            calls["upload_upsert"] = upsert
            calls["upload_cache_seconds"] = cache_seconds
            return DummyUpload()

        async def inspect_object(self, path, *, ttl):
            calls.setdefault("inspect_paths", []).append(path)
            calls.setdefault("inspect_ttls", []).append(ttl)
            return worker.storage_service.StorageObjectMetadata(
                path=path,
                content_type="image/jpeg",
                size_bytes=8,
            )

        async def delete_object(self, path):
            calls["deleted_path"] = path

    def fake_get_storage_service(bucket):
        calls.setdefault("storage_buckets", []).append(bucket)
        return DummyStorage(bucket)

    async def fake_download_to_file(url, destination):
        calls["download_url"] = url
        calls["download_destination"] = destination
        destination.write_bytes(b"png-bytes")

    async def fake_consume_attempt():
        calls["attempt_consumed"] = True

    async def fake_run_ffmpeg_cover(input_path, output_path):
        calls["ffmpeg_input"] = input_path
        calls["ffmpeg_output"] = output_path
        output_path.write_bytes(b"\xff\xd8jpeg\xff\xd9")

    async def fake_upload_file(url, source, headers):
        calls["uploaded_url"] = url
        calls["uploaded_source"] = source
        calls["uploaded_headers"] = headers

    async def fake_mark_course_cover_ready_from_worker(**kwargs):
        calls["mark_ready"] = kwargs
        return {"updated": True}

    monkeypatch.setattr(
        worker.storage_service,
        "get_storage_service",
        fake_get_storage_service,
    )
    monkeypatch.setattr(worker, "_download_to_file", fake_download_to_file)
    monkeypatch.setattr(worker, "_run_ffmpeg_cover", fake_run_ffmpeg_cover)
    monkeypatch.setattr(worker, "_upload_file", fake_upload_file)
    monkeypatch.setattr(
        worker.media_assets_repo,
        "mark_course_cover_ready_from_worker",
        fake_mark_course_cover_ready_from_worker,
    )

    await worker._transcode_cover_asset(
        {
            "id": "course-cover-1",
            "media_type": "image",
            "purpose": "course_cover",
            "original_object_path": "media/source/cover/courses/course-1/source.png",
        },
        fake_consume_attempt,
    )

    assert calls["storage_buckets"] == [
        worker.settings.media_source_bucket,
        worker.settings.media_public_bucket,
    ]
    assert calls["attempt_consumed"] is True
    assert calls["upload_path"] == "media/derived/cover/courses/course-1/source.jpg"
    assert calls["upload_content_type"] == "image/jpeg"
    assert calls["uploaded_source"] == calls["ffmpeg_output"]
    assert calls["inspect_paths"] == [
        "media/derived/cover/courses/course-1/source.jpg",
        "media/derived/cover/courses/course-1/source.jpg",
    ]
    assert calls["mark_ready"] == {
        "media_id": "course-cover-1",
        "playback_object_path": "media/derived/cover/courses/course-1/source.jpg",
        "playback_storage_bucket": worker.settings.media_public_bucket,
        "playback_format": "jpg",
        "codec": "jpeg",
    }


def test_profile_media_output_path_preserves_subject_scope() -> None:
    assert (
        worker._derive_profile_media_output_path(
            "media/source/profile-avatar/user-1/avatar.png",
            "jpg",
        )
        == "media/derived/profile-avatar/user-1/avatar.jpg"
    )


def test_canonical_audio_output_path_uses_media_asset_id_for_new_family() -> None:
    assert (
        worker._resolved_audio_output_path(
            {
                "id": "media-audio-1",
                "purpose": "lesson_media",
                "course_id": "course-1",
                "lesson_id": "lesson-1",
                "original_filename": "demo.wav",
                "original_object_path": "media/media-audio-1/source",
            },
            ext="mp3",
        )
        == "media/media-audio-1/playback.mp3"
    )


def test_canonical_cover_output_path_uses_media_asset_id_for_new_family() -> None:
    assert (
        worker._resolved_cover_output_path(
            {
                "id": "media-cover-1",
                "purpose": "course_cover",
                "course_id": "course-1",
                "original_filename": "cover.png",
                "original_object_path": "media/media-cover-1/source",
            },
            ext="jpg",
        )
        == "media/media-cover-1/playback.jpg"
    )


def test_canonical_profile_output_path_uses_media_asset_id_for_new_family() -> None:
    assert (
        worker._resolved_profile_media_output_path(
            {
                "id": "media-profile-1",
                "purpose": "profile_media",
                "owner_user_id": "user-1",
                "original_filename": "avatar.png",
                "original_object_path": "media/media-profile-1/source",
            },
            ext="jpg",
        )
        == "media/media-profile-1/playback.jpg"
    )


def test_canonical_lesson_image_output_path_uses_media_asset_id_for_new_family() -> (
    None
):
    assert (
        worker._resolved_lesson_media_output_path(
            {
                "id": "media-image-1",
                "purpose": "lesson_media",
                "lesson_id": "lesson-1",
                "original_filename": "diagram.png",
                "original_object_path": "media/media-image-1/source",
            },
            media_type="image",
            ext="jpg",
        )
        == "media/media-image-1/playback.jpg"
    )


def test_metadata_backed_audio_output_path_avoids_path_scope_parsing() -> None:
    assert (
        worker._resolved_audio_output_path(
            {
                "purpose": "lesson_media",
                "course_id": "course-1",
                "lesson_id": "lesson-1",
                "original_filename": "demo.wav",
                "original_object_path": "invalid/source/path.wav",
            },
            ext="mp3",
        )
        == "media/derived/audio/courses/course-1/lessons/lesson-1/demo.mp3"
    )


def test_metadata_backed_profile_output_path_avoids_path_scope_parsing() -> None:
    assert (
        worker._resolved_profile_media_output_path(
            {
                "purpose": "profile_media",
                "owner_user_id": "user-1",
                "original_filename": "avatar.png",
                "original_object_path": "invalid/source/path.png",
            },
            ext="jpg",
        )
        == "media/derived/profile-avatar/user-1/avatar.jpg"
    )


def test_metadata_backed_lesson_image_output_path_avoids_path_scope_parsing() -> None:
    assert (
        worker._resolved_lesson_media_output_path(
            {
                "purpose": "lesson_media",
                "lesson_id": "lesson-1",
                "original_filename": "diagram.png",
                "original_object_path": "invalid/source/path.png",
            },
            media_type="image",
            ext="jpg",
        )
        == "media/derived/lesson-media/image/lessons/lesson-1/images/diagram.jpg"
    )


def test_local_runtime_derived_output_paths_target_dev_namespace(monkeypatch) -> None:
    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.setenv("MCP_MODE", "local")
    monkeypatch.setenv("AVELI_LOCAL_STORAGE_WRITE_NAMESPACE", "dev/owner/local-runtime")

    output_path = worker._resolved_audio_output_path(
        {
            "id": "media-audio-1",
            "purpose": "lesson_media",
            "course_id": "course-1",
            "lesson_id": "lesson-1",
            "original_filename": "demo.wav",
            "original_object_path": "dev/owner/local-runtime/media/media-audio-1/source",
        },
        ext="mp3",
    )

    assert output_path == "dev/owner/local-runtime/media/media-audio-1/playback.mp3"
    assert worker.media_paths.is_local_storage_write_path(output_path)


def test_local_runtime_hls_paths_target_dev_namespace(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.setenv("MCP_MODE", "local")
    monkeypatch.setenv("AVELI_LOCAL_STORAGE_WRITE_NAMESPACE", "dev/owner/local-runtime")
    playlist = tmp_path / "index.m3u8"
    segment = tmp_path / "segment_000.ts"
    playlist.write_text("#EXTM3U\nsegment_000.ts\n", encoding="utf-8")
    segment.write_bytes(b"segment")

    outputs = worker._hls_segment_outputs_from_playlist(
        media_asset_id="media-video-1",
        playlist_file=playlist,
    )

    assert outputs == [
        (
            segment,
            "dev/owner/local-runtime/media/media-video-1/playback/hls/segment_000.ts",
        )
    ]
    assert worker.media_paths.is_canonical_media_asset_hls_segment_for_id(
        outputs[0][1],
        "media-video-1",
    )


@pytest.mark.anyio("asyncio")
async def test_transcode_asset_dispatches_profile_media_image(monkeypatch) -> None:
    calls: dict[str, object] = {}

    async def fake_transcode_profile_media_image_asset(asset, consume_attempt):
        calls["asset"] = asset
        calls["consume_attempt"] = consume_attempt

    async def fake_consume_attempt():
        calls["attempt_consumed"] = True

    monkeypatch.setattr(
        worker,
        "_transcode_profile_media_image_asset",
        fake_transcode_profile_media_image_asset,
    )

    asset = {
        "id": "profile-media-1",
        "media_type": "image",
        "purpose": "profile_media",
    }

    await worker._transcode_asset(asset, fake_consume_attempt)

    assert calls["asset"] == asset
    assert calls["consume_attempt"] == fake_consume_attempt


@pytest.mark.anyio("asyncio")
async def test_profile_media_image_transcode_marks_ready_through_worker(
    monkeypatch,
) -> None:
    calls: dict[str, object] = {}

    class DummySigned:
        url = "https://example.invalid/source"

    class DummyUpload:
        url = "https://example.invalid/upload"
        headers = {"content-type": "image/jpeg"}

    class DummyStorage:
        def __init__(self, bucket: str):
            self.bucket = bucket

        async def get_presigned_url(self, path, **kwargs):
            calls.setdefault("presigned_paths", []).append(path)
            calls.setdefault("presigned_kwargs", []).append(kwargs)
            return DummySigned()

        async def create_upload_url(self, path, *, content_type, upsert, cache_seconds):
            calls["upload_path"] = path
            calls["upload_content_type"] = content_type
            calls["upload_upsert"] = upsert
            calls["upload_cache_seconds"] = cache_seconds
            return DummyUpload()

        async def inspect_object(self, path, *, ttl):
            calls.setdefault("inspect_paths", []).append(path)
            calls.setdefault("inspect_ttls", []).append(ttl)
            return worker.storage_service.StorageObjectMetadata(
                path=path,
                content_type="image/jpeg",
                size_bytes=8,
            )

        async def delete_object(self, path):
            calls["deleted_path"] = path

    def fake_get_storage_service(bucket):
        calls.setdefault("storage_buckets", []).append(bucket)
        return DummyStorage(bucket)

    async def fake_download_to_file(url, destination):
        calls["download_url"] = url
        calls["download_destination"] = destination
        destination.write_bytes(b"profile-image-bytes")

    async def fake_consume_attempt():
        calls["attempt_consumed"] = True

    async def fake_run_ffmpeg_cover(input_path, output_path):
        calls["ffmpeg_input"] = input_path
        calls["ffmpeg_output"] = output_path
        output_path.write_bytes(b"jpeg-bytes")

    async def fake_upload_file(url, source, headers):
        calls["uploaded_url"] = url
        calls["uploaded_source"] = source
        calls["uploaded_headers"] = headers

    async def fake_mark_media_asset_ready_from_worker(**kwargs):
        calls["mark_ready"] = kwargs
        return {"id": kwargs["media_id"], "state": "ready"}

    monkeypatch.setattr(
        worker.storage_service,
        "get_storage_service",
        fake_get_storage_service,
    )
    monkeypatch.setattr(worker, "_download_to_file", fake_download_to_file)
    monkeypatch.setattr(worker, "_run_ffmpeg_cover", fake_run_ffmpeg_cover)
    monkeypatch.setattr(worker, "_upload_file", fake_upload_file)
    monkeypatch.setattr(
        worker.media_assets_repo,
        "mark_media_asset_ready_from_worker",
        fake_mark_media_asset_ready_from_worker,
    )

    await worker._transcode_profile_media_image_asset(
        {
            "id": "profile-media-1",
            "media_type": "image",
            "purpose": "profile_media",
            "original_object_path": "media/source/profile-avatar/user-1/avatar.png",
        },
        fake_consume_attempt,
    )

    assert calls["storage_buckets"] == [
        worker.settings.media_profile_bucket,
        worker.settings.media_public_bucket,
    ]
    assert calls["attempt_consumed"] is True
    assert calls["upload_path"] == "media/derived/profile-avatar/user-1/avatar.jpg"
    assert calls["upload_content_type"] == "image/jpeg"
    assert calls["uploaded_source"] == calls["ffmpeg_output"]
    assert calls["mark_ready"] == {
        "media_id": "profile-media-1",
        "playback_object_path": "media/derived/profile-avatar/user-1/avatar.jpg",
        "playback_storage_bucket": worker.settings.media_public_bucket,
        "playback_format": "jpg",
        "codec": "jpeg",
    }


@pytest.mark.anyio("asyncio")
async def test_teacher_presence_asset_image_transcode_marks_ready_through_worker(
    monkeypatch,
) -> None:
    calls: dict[str, object] = {}

    class DummySigned:
        url = "https://example.invalid/source"

    class DummyUpload:
        url = "https://example.invalid/upload"
        headers = {"content-type": "image/jpeg"}

    class DummyStorage:
        def __init__(self, bucket: str):
            self.bucket = bucket

        async def get_presigned_url(self, path, **kwargs):
            calls.setdefault("presigned_paths", []).append(path)
            calls.setdefault("presigned_kwargs", []).append(kwargs)
            return DummySigned()

        async def create_upload_url(self, path, *, content_type, upsert, cache_seconds):
            calls["upload_path"] = path
            calls["upload_content_type"] = content_type
            calls["upload_upsert"] = upsert
            calls["upload_cache_seconds"] = cache_seconds
            return DummyUpload()

        async def inspect_object(self, path, *, ttl):
            calls.setdefault("inspect_paths", []).append(path)
            calls.setdefault("inspect_ttls", []).append(ttl)
            return worker.storage_service.StorageObjectMetadata(
                path=path,
                content_type="image/jpeg",
                size_bytes=8,
            )

        async def delete_object(self, path):
            calls["deleted_path"] = path

    def fake_get_storage_service(bucket):
        calls.setdefault("storage_buckets", []).append(bucket)
        return DummyStorage(bucket)

    async def fake_download_to_file(url, destination):
        calls["download_url"] = url
        calls["download_destination"] = destination
        destination.write_bytes(b"presence-image-bytes")

    async def fake_consume_attempt():
        calls["attempt_consumed"] = True

    async def fake_run_ffmpeg_teacher_presence_background(input_path, output_path):
        calls["ffmpeg_input"] = input_path
        calls["ffmpeg_output"] = output_path
        output_path.write_bytes(b"jpeg-bytes")

    async def forbidden_run_ffmpeg_cover(input_path, output_path):
        raise AssertionError("shared cover transcode must not run for teacher presence images")

    async def fake_upload_file(url, source, headers):
        calls["uploaded_url"] = url
        calls["uploaded_source"] = source
        calls["uploaded_headers"] = headers

    async def fake_mark_media_asset_ready_from_worker(**kwargs):
        calls["mark_ready"] = kwargs
        return {"id": kwargs["media_id"], "state": "ready"}

    monkeypatch.setattr(
        worker.storage_service,
        "get_storage_service",
        fake_get_storage_service,
    )
    monkeypatch.setattr(worker, "_download_to_file", fake_download_to_file)
    monkeypatch.setattr(
        worker,
        "_run_ffmpeg_teacher_presence_background",
        fake_run_ffmpeg_teacher_presence_background,
    )
    monkeypatch.setattr(worker, "_run_ffmpeg_cover", forbidden_run_ffmpeg_cover)
    monkeypatch.setattr(worker, "_upload_file", fake_upload_file)
    monkeypatch.setattr(
        worker.media_assets_repo,
        "mark_media_asset_ready_from_worker",
        fake_mark_media_asset_ready_from_worker,
    )

    await worker._transcode_teacher_presence_asset_image(
        {
            "id": "presence-media-1",
            "media_type": "image",
            "purpose": "teacher_presence_asset",
            "original_object_path": "media/presence-media-1/source",
        },
        fake_consume_attempt,
    )

    assert calls["storage_buckets"] == [
        worker.settings.media_source_bucket,
        worker.settings.media_public_bucket,
    ]
    assert calls["attempt_consumed"] is True
    assert calls["upload_path"] == "media/presence-media-1/playback.jpg"
    assert calls["upload_content_type"] == "image/jpeg"
    assert calls["uploaded_source"] == calls["ffmpeg_output"]
    assert calls["mark_ready"] == {
        "media_id": "presence-media-1",
        "playback_object_path": "media/presence-media-1/playback.jpg",
        "playback_storage_bucket": worker.settings.media_public_bucket,
        "playback_format": "jpg",
        "codec": "jpeg",
    }
