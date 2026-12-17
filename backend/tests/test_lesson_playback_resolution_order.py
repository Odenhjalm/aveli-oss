from datetime import datetime, timezone
import logging
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi import HTTPException, status

from app.media_control_plane.services.media_resolver_service import (
    LessonMediaPlaybackMode,
    LessonMediaResolution,
    LessonMediaResolutionReason,
)
from app.services import hls_playback_tokens, lesson_playback_service
from app.utils import media_paths


pytestmark = pytest.mark.anyio("asyncio")


def _resolution(
    *,
    playback_mode: LessonMediaPlaybackMode,
    failure_reason: LessonMediaResolutionReason,
    is_playable: bool,
    runtime_media_id: str = "runtime-media-1",
    media_asset_id: str | None = None,
    media_type: str | None = "audio",
    content_type: str | None = "audio/mpeg",
    media_state: str | None = "ready",
    storage_bucket: str | None = "course-media",
    storage_path: str | None = "media/derived/audio/courses/demo/lessons/demo.mp3",
) -> LessonMediaResolution:
    return LessonMediaResolution(
        lesson_media_id="lesson-media-1",
        lesson_id="lesson-1",
        media_asset_id=media_asset_id,
        media_type=media_type,
        content_type=content_type,
        media_state=media_state,
        duration_seconds=120,
        storage_bucket=storage_bucket,
        storage_path=storage_path,
        is_playable=is_playable,
        playback_mode=playback_mode,
        failure_reason=failure_reason,
        failure_detail=None,
        runtime_media_id=runtime_media_id,
        course_id="course-1",
    )


def test_resolution_log_fields_exclude_storage_identity_by_default():
    resolution = _resolution(
        playback_mode=LessonMediaPlaybackMode.NONE,
        failure_reason=LessonMediaResolutionReason.UNSUPPORTED_MEDIA_CONTRACT,
        is_playable=False,
        media_asset_id="asset-1",
        storage_bucket="course-media",
        storage_path="media/asset-1/playback.png",
    )

    fields = resolution.log_fields()

    assert "storage_bucket" not in fields
    assert "storage_path" not in fields
    assert resolution.log_fields(include_storage=True)["storage_path"] == (
        "media/asset-1/playback.png"
    )


def test_image_playback_log_does_not_emit_signed_url_or_storage_path(caplog):
    resolution = _resolution(
        playback_mode=LessonMediaPlaybackMode.PIPELINE_ASSET,
        failure_reason=LessonMediaResolutionReason.OK_READY_ASSET,
        is_playable=True,
        media_asset_id="asset-1",
        media_type="image",
        content_type="image/png",
        storage_path="media/asset-1/playback.png",
    )
    caplog.set_level(logging.INFO, logger=lesson_playback_service.logger.name)

    lesson_playback_service._log_image_playback_resolution(
        resolution=resolution,
        playback={
            "resolved_url": "https://signed.test/media/asset-1/playback.png?token=secret"
        },
    )

    rendered = "\n".join(record.getMessage() for record in caplog.records)
    assert "LESSON_IMAGE_PLAYBACK_READ" in rendered
    assert "asset-1" in rendered
    assert "resolved_url" not in rendered
    assert "token=secret" not in rendered
    assert "media/asset-1/playback.png" not in rendered


class _FakeStorage:
    def __init__(self, bucket: str, calls: list[tuple[str, str, dict[str, object]]]):
        self.bucket = bucket
        self.calls = calls

    async def get_presigned_url(self, path: str, **kwargs):
        self.calls.append((self.bucket, path, kwargs))
        return lesson_playback_service.storage_service.PresignedUrl(
            url=f"https://signed.test/{self.bucket}/{path}",
            expires_in=300,
            headers={},
        )


async def test_resolve_runtime_media_playback_uses_canonical_asset_resolution(monkeypatch):
    resolution = _resolution(
        playback_mode=LessonMediaPlaybackMode.PIPELINE_ASSET,
        failure_reason=LessonMediaResolutionReason.OK_READY_ASSET,
        is_playable=True,
        media_asset_id="asset-1",
    )

    async def fake_resolve_runtime_media(runtime_media_id: str):
        assert runtime_media_id == "runtime-media-1"
        return resolution

    async def fake_pipeline_resolution(*, resolution: LessonMediaResolution, user_id: str):
        assert resolution.failure_reason == LessonMediaResolutionReason.OK_READY_ASSET
        assert resolution.media_asset_id == "asset-1"
        assert user_id == "user-1"
        return {"resolved_url": "https://stream.test/asset.mp3"}

    monkeypatch.setattr(
        lesson_playback_service.canonical_media_resolver,
        "resolve_runtime_media",
        fake_resolve_runtime_media,
        raising=True,
    )
    monkeypatch.setattr(
        lesson_playback_service,
        "_resolve_pipeline_playback_from_resolution",
        fake_pipeline_resolution,
        raising=True,
    )

    result = await lesson_playback_service.resolve_runtime_media_playback(
        runtime_media_id="runtime-media-1",
        user_id="user-1",
    )

    assert result["resolved_url"] == "https://stream.test/asset.mp3"


async def test_resolve_runtime_media_playback_returns_hls_backend_endpoint_without_storage_signing(
    monkeypatch,
):
    expires_at = datetime(2099, 1, 1, tzinfo=timezone.utc)
    playlist_path = media_paths.build_media_asset_hls_playlist_object_path("asset-1")
    resolution = _resolution(
        playback_mode=LessonMediaPlaybackMode.PIPELINE_ASSET,
        failure_reason=LessonMediaResolutionReason.OK_READY_ASSET,
        is_playable=True,
        media_asset_id="asset-1",
        media_type="video",
        content_type="application/vnd.apple.mpegurl",
        storage_path=playlist_path,
    )

    async def fake_resolve_runtime_media(runtime_media_id: str):
        assert runtime_media_id == "runtime-media-1"
        return resolution

    async def fake_authorize_lesson_resolution_playback(**_kwargs):
        return None

    def fail_get_storage_service(_bucket: str):
        raise AssertionError("HLS video playback must not request storage signing")

    monkeypatch.setattr(
        lesson_playback_service.canonical_media_resolver,
        "resolve_runtime_media",
        fake_resolve_runtime_media,
        raising=True,
    )
    monkeypatch.setattr(
        lesson_playback_service,
        "_authorize_lesson_resolution_playback",
        fake_authorize_lesson_resolution_playback,
        raising=True,
    )
    monkeypatch.setattr(
        lesson_playback_service.storage_service,
        "get_storage_service",
        fail_get_storage_service,
        raising=True,
    )
    monkeypatch.setattr(
        lesson_playback_service.hls_playback_tokens,
        "hls_token_expires_at",
        lambda: expires_at,
        raising=True,
    )

    result = await lesson_playback_service.resolve_runtime_media_playback(
        runtime_media_id="runtime-media-1",
        user_id="user-1",
    )

    resolved_url = result["resolved_url"]
    parsed = urlsplit(resolved_url)
    assert parsed.path == "/api/media/hls/asset-1/playlist"
    query = parse_qs(parsed.query)
    assert set(query) == {"pt"}
    grant = hls_playback_tokens.validate_hls_playlist_token(
        media_asset_id="asset-1",
        token=query["pt"][0],
    )
    assert grant.media_asset_id == "asset-1"
    assert grant.user_id == "user-1"
    assert grant.lesson_id == "lesson-1"
    assert result["expires_at"] == expires_at
    assert "format" not in result
    assert "course-media" not in resolved_url
    assert "playback/hls" not in resolved_url
    assert "https://" not in resolved_url


async def test_build_pipeline_playback_response_rejects_non_hls_video_without_storage_signing(
    monkeypatch,
):
    resolution = _resolution(
        playback_mode=LessonMediaPlaybackMode.PIPELINE_ASSET,
        failure_reason=LessonMediaResolutionReason.OK_READY_ASSET,
        is_playable=True,
        media_asset_id="asset-1",
        media_type="video",
        content_type="video/mp4",
        storage_path="media/asset-1/playback.mp4",
    )

    def fail_get_storage_service(_bucket: str):
        raise AssertionError("MP4 video playback must not request storage signing")

    monkeypatch.setattr(
        lesson_playback_service.storage_service,
        "get_storage_service",
        fail_get_storage_service,
        raising=True,
    )

    with pytest.raises(HTTPException) as exc_info:
        await lesson_playback_service._build_pipeline_playback_response(
            resolution=resolution,
        )

    assert exc_info.value.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
    assert exc_info.value.detail == "Streaming asset unavailable"


async def test_build_pipeline_playback_response_preserves_audio_signed_url(monkeypatch):
    calls: list[tuple[str, str, dict[str, object]]] = []
    expected_ttl = lesson_playback_service.settings.media_playback_url_ttl_seconds

    def fake_get_storage_service(bucket: str):
        return _FakeStorage(bucket, calls)

    monkeypatch.setattr(
        lesson_playback_service.storage_service,
        "get_storage_service",
        fake_get_storage_service,
        raising=True,
    )
    resolution = _resolution(
        playback_mode=LessonMediaPlaybackMode.PIPELINE_ASSET,
        failure_reason=LessonMediaResolutionReason.OK_READY_ASSET,
        is_playable=True,
        media_asset_id="asset-1",
    )

    result = await lesson_playback_service._build_pipeline_playback_response(
        resolution=resolution,
    )

    assert result["resolved_url"] == (
        "https://signed.test/course-media/"
        "media/derived/audio/courses/demo/lessons/demo.mp3"
    )
    assert result["format"] == "mp3"
    assert calls == [
        (
            "course-media",
            "media/derived/audio/courses/demo/lessons/demo.mp3",
            {
                "ttl": expected_ttl,
                "filename": "demo.mp3",
                "download": False,
            },
        )
    ]


async def test_build_pipeline_playback_response_preserves_image_signed_url(monkeypatch):
    calls: list[tuple[str, str, dict[str, object]]] = []
    expected_ttl = lesson_playback_service.settings.media_playback_url_ttl_seconds

    def fake_get_storage_service(bucket: str):
        return _FakeStorage(bucket, calls)

    monkeypatch.setattr(
        lesson_playback_service.storage_service,
        "get_storage_service",
        fake_get_storage_service,
        raising=True,
    )
    resolution = _resolution(
        playback_mode=LessonMediaPlaybackMode.PIPELINE_ASSET,
        failure_reason=LessonMediaResolutionReason.OK_READY_ASSET,
        is_playable=True,
        media_asset_id="asset-1",
        media_type="image",
        content_type="image/png",
        storage_path="media/asset-1/playback.png",
    )

    result = await lesson_playback_service._build_pipeline_playback_response(
        resolution=resolution,
    )

    assert result["resolved_url"] == (
        "https://signed.test/course-media/media/asset-1/playback.png"
    )
    assert result["format"] == "png"
    assert calls == [
        (
            "course-media",
            "media/asset-1/playback.png",
            {
                "ttl": expected_ttl,
                "filename": "playback.png",
                "download": False,
            },
        )
    ]


async def test_resolve_runtime_media_playback_returns_not_ready_for_unplayable_asset(
    monkeypatch,
):
    resolution = _resolution(
        playback_mode=LessonMediaPlaybackMode.NONE,
        failure_reason=LessonMediaResolutionReason.ASSET_NOT_READY,
        is_playable=False,
        media_asset_id="asset-1",
        media_state="processing",
        storage_bucket=None,
        storage_path=None,
        content_type="audio/wav",
    )

    async def fake_resolve_runtime_media(_runtime_media_id: str):
        return resolution

    monkeypatch.setattr(
        lesson_playback_service.canonical_media_resolver,
        "resolve_runtime_media",
        fake_resolve_runtime_media,
        raising=True,
    )

    with pytest.raises(HTTPException) as exc_info:
        await lesson_playback_service.resolve_runtime_media_playback(
            runtime_media_id="runtime-media-1",
            user_id="user-1",
        )

    assert exc_info.value.status_code == status.HTTP_409_CONFLICT
    assert exc_info.value.detail == "Media is not ready"


async def test_resolve_lesson_media_playback_looks_up_runtime_media_and_delegates(
    monkeypatch,
):
    async def fake_lookup_runtime_media_id_for_lesson_media(lesson_media_id: str):
        assert lesson_media_id == "lesson-media-1"
        return "runtime-media-1"

    async def fake_resolve_runtime_media_playback(*, runtime_media_id: str, user_id: str):
        assert runtime_media_id == "runtime-media-1"
        assert user_id == "user-1"
        return {"resolved_url": "https://stream.test/asset.mp3"}

    monkeypatch.setattr(
        lesson_playback_service.canonical_media_resolver,
        "lookup_runtime_media_id_for_lesson_media",
        fake_lookup_runtime_media_id_for_lesson_media,
        raising=True,
    )
    monkeypatch.setattr(
        lesson_playback_service,
        "resolve_runtime_media_playback",
        fake_resolve_runtime_media_playback,
        raising=True,
    )

    result = await lesson_playback_service.resolve_lesson_media_playback(
        lesson_media_id="lesson-media-1",
        user_id="user-1",
    )

    assert result["resolved_url"] == "https://stream.test/asset.mp3"


async def test_resolve_lesson_media_playback_returns_not_found_when_runtime_mapping_is_missing(
    monkeypatch,
):
    async def fake_lookup_runtime_media_id_for_lesson_media(_lesson_media_id: str):
        return None

    monkeypatch.setattr(
        lesson_playback_service.canonical_media_resolver,
        "lookup_runtime_media_id_for_lesson_media",
        fake_lookup_runtime_media_id_for_lesson_media,
        raising=True,
    )

    with pytest.raises(HTTPException) as exc_info:
        await lesson_playback_service.resolve_lesson_media_playback(
            lesson_media_id="lesson-media-1",
            user_id="user-1",
        )

    assert exc_info.value.status_code == status.HTTP_404_NOT_FOUND
    assert exc_info.value.detail == "Active runtime media not found"
