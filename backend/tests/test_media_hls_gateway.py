from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from app.media_control_plane.services.media_resolver_service import (
    LessonMediaPlaybackMode,
    LessonMediaResolution,
    LessonMediaResolutionReason,
)
from app.routes import media_hls
from app.services import hls_playback_tokens, storage_service
from app.utils import media_paths

pytestmark = pytest.mark.anyio("asyncio")


def _request() -> Request:
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/api/media/hls/asset-1/segment/token/segment_000.ts",
            "headers": [],
        }
    )


def _resolution(
    *,
    media_asset_id: str = "asset-1",
    lesson_id: str = "lesson-1",
    media_type: str = "video",
    content_type: str | None = "application/vnd.apple.mpegurl",
    media_state: str = "ready",
    storage_path: str | None = None,
    is_playable: bool = True,
) -> LessonMediaResolution:
    return LessonMediaResolution(
        lesson_media_id="lesson-media-1",
        lesson_id=lesson_id,
        media_asset_id=media_asset_id,
        media_type=media_type,
        content_type=content_type,
        media_state=media_state,
        duration_seconds=120,
        storage_bucket="course-media",
        storage_path=(
            storage_path
            if storage_path is not None
            else media_paths.build_media_asset_hls_playlist_object_path(media_asset_id)
        ),
        is_playable=is_playable,
        playback_mode=(
            LessonMediaPlaybackMode.PIPELINE_ASSET
            if is_playable
            else LessonMediaPlaybackMode.NONE
        ),
        failure_reason=(
            LessonMediaResolutionReason.OK_READY_ASSET
            if is_playable
            else LessonMediaResolutionReason.UNSUPPORTED_MEDIA_CONTRACT
        ),
        failure_detail=None,
        runtime_media_id="lesson-media-1",
        course_id="course-1",
    )


def _hls_media(
    media_asset_id: str = "asset-1",
    *,
    lesson_id: str = "lesson-1",
) -> media_hls._HlsMedia:
    resolution = _resolution(media_asset_id=media_asset_id, lesson_id=lesson_id)
    return media_hls._HlsMedia(
        resolution=resolution,
        media_asset_id=media_asset_id,
        playlist_path=str(resolution.storage_path),
        storage_bucket="course-media",
    )


def _expires_at() -> datetime:
    return datetime.now(timezone.utc) + timedelta(minutes=5)


def _valid_playlist_token(
    *,
    media_asset_id: str = "asset-1",
    user_id: str = "user-1",
    lesson_id: str = "lesson-1",
    session_id: str = "session-1",
    expires_at: datetime | None = None,
) -> str:
    return hls_playback_tokens.create_hls_playlist_token(
        media_asset_id=media_asset_id,
        user_id=user_id,
        lesson_id=lesson_id,
        session_id=session_id,
        expires_at=expires_at or _expires_at(),
    )


def _valid_segment_token(
    *,
    media_asset_id: str = "asset-1",
    user_id: str = "user-1",
    lesson_id: str = "lesson-1",
    segment_name: str = "segment_000.ts",
    session_id: str = "session-1",
    expires_at: datetime | None = None,
) -> str:
    return hls_playback_tokens.create_hls_segment_token(
        media_asset_id=media_asset_id,
        user_id=user_id,
        lesson_id=lesson_id,
        session_id=session_id,
        segment_name=segment_name,
        expires_at=expires_at or _expires_at(),
    )


def _rewrite_playlist(playlist_text: str) -> str:
    return media_hls._rewrite_playlist(
        media_asset_id="asset-1",
        playlist_text=playlist_text,
        user_id="user-1",
        lesson_id="lesson-1",
        session_id="session-1",
        expires_at=_expires_at(),
    )


def _first_rewritten_segment(playlist_text: str) -> tuple[str, str]:
    line = next(
        line for line in playlist_text.splitlines() if line.startswith("/api/media/hls/")
    )
    token, segment_name = line.rsplit("/", 2)[1:]
    return token, segment_name


async def test_hls_playlist_endpoint_returns_rewritten_backend_segment_urls_without_auth_header(
    monkeypatch,
):
    token = _valid_playlist_token()
    authorized: list[tuple[str, str]] = []

    async def fake_resolve_hls_media(media_asset_id: str):
        assert media_asset_id == "asset-1"
        return _hls_media(media_asset_id)

    async def fake_authorize_lesson_resolution_playback(*, resolution, user_id: str):
        authorized.append((str(resolution.lesson_id), user_id))

    async def fake_read_signed_text_object(*, storage_bucket: str, object_path: str):
        assert storage_bucket == "course-media"
        assert object_path == media_paths.build_media_asset_hls_playlist_object_path(
            "asset-1"
        )
        return "\n".join(
            [
                "#EXTM3U",
                "#EXT-X-TARGETDURATION:6",
                "#EXTINF:6.0,",
                "segment_000.ts",
                "#EXTINF:6.0,",
                "segment_001.ts",
                "#EXT-X-ENDLIST",
            ]
        )

    monkeypatch.setattr(media_hls, "_resolve_hls_media", fake_resolve_hls_media)
    monkeypatch.setattr(
        media_hls.lesson_playback_service,
        "authorize_lesson_resolution_playback",
        fake_authorize_lesson_resolution_playback,
    )
    monkeypatch.setattr(
        media_hls,
        "_read_signed_text_object",
        fake_read_signed_text_object,
    )

    response = await media_hls.read_hls_playlist("asset-1", pt=token)
    body = response.body.decode("utf-8")

    assert response.headers["cache-control"] == "no-store"
    assert authorized == [("lesson-1", "user-1")]
    assert "#EXTM3U" in body
    segment_lines = [
        line for line in body.splitlines() if line.startswith("/api/media/hls/")
    ]
    assert len(segment_lines) == 2
    assert segment_lines[0].endswith("/segment_000.ts")
    assert segment_lines[1].endswith("/segment_001.ts")
    assert "course-media" not in body
    assert "playback/hls" not in body
    assert "https://" not in body

    segment_token, segment_name = _first_rewritten_segment(body)
    grant = hls_playback_tokens.validate_hls_segment_token(
        media_asset_id="asset-1",
        segment_name=segment_name,
        token=segment_token,
    )
    assert grant.user_id == "user-1"
    assert grant.lesson_id == "lesson-1"
    assert grant.session_id == "session-1"


async def test_hls_playlist_endpoint_rejects_missing_token(monkeypatch):
    async def fail_resolve(_media_asset_id: str):
        raise AssertionError("missing playlist token must fail before media resolution")

    monkeypatch.setattr(media_hls, "_resolve_hls_media", fail_resolve)

    with pytest.raises(HTTPException) as exc_info:
        await media_hls.read_hls_playlist("asset-1", pt=None)

    assert exc_info.value.status_code == 403
    assert exc_info.value.detail == "Invalid HLS playlist token"


async def test_hls_playlist_endpoint_rejects_expired_token(monkeypatch):
    token = _valid_playlist_token(expires_at=datetime.now(timezone.utc) - timedelta(seconds=1))

    async def fail_resolve(_media_asset_id: str):
        raise AssertionError("expired playlist token must fail before media resolution")

    monkeypatch.setattr(media_hls, "_resolve_hls_media", fail_resolve)

    with pytest.raises(HTTPException) as exc_info:
        await media_hls.read_hls_playlist("asset-1", pt=token)

    assert exc_info.value.status_code == 403
    assert exc_info.value.detail == "Expired HLS playlist token"


async def test_hls_playlist_endpoint_rejects_token_media_mismatch(monkeypatch):
    token = _valid_playlist_token(media_asset_id="asset-2")

    async def fail_resolve(_media_asset_id: str):
        raise AssertionError("playlist media mismatch must fail before media resolution")

    monkeypatch.setattr(media_hls, "_resolve_hls_media", fail_resolve)

    with pytest.raises(HTTPException) as exc_info:
        await media_hls.read_hls_playlist("asset-1", pt=token)

    assert exc_info.value.status_code == 403


async def test_hls_playlist_endpoint_fails_after_lesson_access_revoked(monkeypatch):
    token = _valid_playlist_token()

    async def fake_resolve_hls_media(media_asset_id: str):
        return _hls_media(media_asset_id)

    async def fake_authorize_lesson_resolution_playback(**_kwargs):
        raise HTTPException(status_code=403, detail="Access denied")

    async def fail_read_signed_text_object(**_kwargs):
        raise AssertionError("revoked playlist access must fail before storage signing")

    monkeypatch.setattr(media_hls, "_resolve_hls_media", fake_resolve_hls_media)
    monkeypatch.setattr(
        media_hls.lesson_playback_service,
        "authorize_lesson_resolution_playback",
        fake_authorize_lesson_resolution_playback,
    )
    monkeypatch.setattr(media_hls, "_read_signed_text_object", fail_read_signed_text_object)

    with pytest.raises(HTTPException) as exc_info:
        await media_hls.read_hls_playlist("asset-1", pt=token)

    assert exc_info.value.status_code == 403
    assert exc_info.value.detail == "Access denied"


@pytest.mark.parametrize(
    "playlist_line",
    [
        "https://storage.test/media/asset-1/playback/hls/segment_000.ts",
        "//storage.test/media/asset-1/playback/hls/segment_000.ts",
    ],
)
async def test_hls_playlist_rejects_absolute_segment_urls(playlist_line):
    with pytest.raises(HTTPException) as exc_info:
        _rewrite_playlist(f"#EXTM3U\n#EXTINF:6.0,\n{playlist_line}\n")

    assert exc_info.value.status_code == 503
    assert exc_info.value.detail == "Invalid HLS playlist"


@pytest.mark.parametrize("playlist_line", ["../segment_000.ts", "nested/segment_000.ts"])
async def test_hls_playlist_rejects_path_traversal(playlist_line):
    with pytest.raises(HTTPException) as exc_info:
        _rewrite_playlist(f"#EXTM3U\n#EXTINF:6.0,\n{playlist_line}\n")

    assert exc_info.value.status_code == 404
    assert exc_info.value.detail == "HLS segment unavailable"


async def test_hls_playlist_rejects_unknown_segment_filename():
    with pytest.raises(HTTPException) as exc_info:
        _rewrite_playlist("#EXTM3U\n#EXTINF:6.0,\nchunk_000.ts\n")

    assert exc_info.value.status_code == 404
    assert exc_info.value.detail == "HLS segment unavailable"


async def test_hls_segment_endpoint_rejects_invalid_token(monkeypatch):
    async def fail_resolve(_media_asset_id: str):
        raise AssertionError("invalid tokens must fail before media resolution")

    monkeypatch.setattr(media_hls, "_resolve_hls_media", fail_resolve)

    with pytest.raises(HTTPException) as exc_info:
        await media_hls.read_hls_segment(
            "asset-1",
            "not-a-token",
            "segment_000.ts",
            _request(),
        )

    assert exc_info.value.status_code == 403


async def test_hls_segment_endpoint_rejects_expired_token(monkeypatch):
    token = _valid_segment_token(
        expires_at=datetime.now(timezone.utc) - timedelta(seconds=1),
    )

    async def fail_resolve(_media_asset_id: str):
        raise AssertionError("expired tokens must fail before media resolution")

    monkeypatch.setattr(media_hls, "_resolve_hls_media", fail_resolve)

    with pytest.raises(HTTPException) as exc_info:
        await media_hls.read_hls_segment(
            "asset-1",
            token,
            "segment_000.ts",
            _request(),
        )

    assert exc_info.value.status_code == 403
    assert exc_info.value.detail == "Expired HLS segment token"


async def test_hls_segment_endpoint_rejects_token_media_mismatch(monkeypatch):
    token = _valid_segment_token(media_asset_id="asset-2")

    async def fail_resolve(_media_asset_id: str):
        raise AssertionError("media mismatches must fail before media resolution")

    monkeypatch.setattr(media_hls, "_resolve_hls_media", fail_resolve)

    with pytest.raises(HTTPException) as exc_info:
        await media_hls.read_hls_segment(
            "asset-1",
            token,
            "segment_000.ts",
            _request(),
        )

    assert exc_info.value.status_code == 403


async def test_hls_segment_endpoint_rejects_token_segment_mismatch(monkeypatch):
    token = _valid_segment_token(segment_name="segment_000.ts")

    async def fail_resolve(_media_asset_id: str):
        raise AssertionError("segment mismatches must fail before media resolution")

    monkeypatch.setattr(media_hls, "_resolve_hls_media", fail_resolve)

    with pytest.raises(HTTPException) as exc_info:
        await media_hls.read_hls_segment(
            "asset-1",
            token,
            "segment_999.ts",
            _request(),
        )

    assert exc_info.value.status_code == 403


async def test_hls_segment_endpoint_revalidates_access_for_token_user(monkeypatch):
    token = _valid_segment_token(user_id="user-2")

    async def fake_resolve_hls_media(media_asset_id: str):
        return _hls_media(media_asset_id)

    async def fake_authorize_lesson_resolution_playback(*, resolution, user_id: str):
        assert str(resolution.lesson_id) == "lesson-1"
        assert user_id == "user-2"
        raise HTTPException(status_code=403, detail="Access denied")

    async def fail_membership(**_kwargs):
        raise AssertionError("denied token user must fail before membership checks")

    async def fail_stream_signed_segment(**_kwargs):
        raise AssertionError("denied token user must fail before storage streaming")

    monkeypatch.setattr(media_hls, "_resolve_hls_media", fake_resolve_hls_media)
    monkeypatch.setattr(
        media_hls.lesson_playback_service,
        "authorize_lesson_resolution_playback",
        fake_authorize_lesson_resolution_playback,
    )
    monkeypatch.setattr(media_hls, "_validate_hls_segment_membership", fail_membership)
    monkeypatch.setattr(media_hls, "_stream_signed_segment", fail_stream_signed_segment)

    with pytest.raises(HTTPException) as exc_info:
        await media_hls.read_hls_segment(
            "asset-1",
            token,
            "segment_000.ts",
            _request(),
        )

    assert exc_info.value.status_code == 403
    assert exc_info.value.detail == "Access denied"


async def test_hls_segment_endpoint_rejects_mismatched_token_lesson(monkeypatch):
    token = _valid_segment_token(lesson_id="lesson-2")

    async def fake_resolve_hls_media(media_asset_id: str):
        return _hls_media(media_asset_id)

    async def fail_authorize_lesson_resolution_playback(**_kwargs):
        raise AssertionError("lesson mismatch must fail before access authorization")

    async def fail_stream_signed_segment(**_kwargs):
        raise AssertionError("lesson mismatch must fail before storage streaming")

    monkeypatch.setattr(media_hls, "_resolve_hls_media", fake_resolve_hls_media)
    monkeypatch.setattr(
        media_hls.lesson_playback_service,
        "authorize_lesson_resolution_playback",
        fail_authorize_lesson_resolution_playback,
    )
    monkeypatch.setattr(media_hls, "_stream_signed_segment", fail_stream_signed_segment)

    with pytest.raises(HTTPException) as exc_info:
        await media_hls.read_hls_segment(
            "asset-1",
            token,
            "segment_000.ts",
            _request(),
        )

    assert exc_info.value.status_code == 403


async def test_hls_segment_endpoint_fails_after_lesson_access_revoked(monkeypatch):
    token = _valid_segment_token()

    async def fake_resolve_hls_media(media_asset_id: str):
        return _hls_media(media_asset_id)

    async def fake_authorize_lesson_resolution_playback(**_kwargs):
        raise HTTPException(status_code=403, detail="Access denied")

    async def fail_membership(**_kwargs):
        raise AssertionError("revoked access must fail before membership checks")

    async def fail_stream_signed_segment(**_kwargs):
        raise AssertionError("revoked access must fail before storage streaming")

    monkeypatch.setattr(media_hls, "_resolve_hls_media", fake_resolve_hls_media)
    monkeypatch.setattr(
        media_hls.lesson_playback_service,
        "authorize_lesson_resolution_playback",
        fake_authorize_lesson_resolution_playback,
    )
    monkeypatch.setattr(media_hls, "_validate_hls_segment_membership", fail_membership)
    monkeypatch.setattr(media_hls, "_stream_signed_segment", fail_stream_signed_segment)

    with pytest.raises(HTTPException) as exc_info:
        await media_hls.read_hls_segment(
            "asset-1",
            token,
            "segment_000.ts",
            _request(),
        )

    assert exc_info.value.status_code == 403
    assert exc_info.value.detail == "Access denied"


async def test_hls_segment_endpoint_works_without_process_local_session(monkeypatch):
    token = _valid_segment_token(session_id="worker-a-session")
    authorized: list[tuple[str, str]] = []
    membership_checks: list[str] = []
    streamed_paths: list[str] = []

    async def fake_resolve_hls_media(media_asset_id: str):
        return _hls_media(media_asset_id)

    async def fake_authorize_lesson_resolution_playback(*, resolution, user_id: str):
        authorized.append((str(resolution.lesson_id), user_id))

    async def fake_validate_hls_segment_membership(*, hls_media, segment_name: str):
        assert hls_media.media_asset_id == "asset-1"
        membership_checks.append(segment_name)

    async def fake_stream_signed_segment(**kwargs):
        streamed_paths.append(kwargs["segment_object_path"])
        return media_hls.StreamingResponse(iter([b"data"]), media_type="video/mp2t")

    monkeypatch.setattr(media_hls, "_resolve_hls_media", fake_resolve_hls_media)
    monkeypatch.setattr(
        media_hls.lesson_playback_service,
        "authorize_lesson_resolution_playback",
        fake_authorize_lesson_resolution_playback,
    )
    monkeypatch.setattr(
        media_hls,
        "_validate_hls_segment_membership",
        fake_validate_hls_segment_membership,
    )
    monkeypatch.setattr(media_hls, "_stream_signed_segment", fake_stream_signed_segment)

    response = await media_hls.read_hls_segment(
        "asset-1",
        token,
        "segment_000.ts",
        _request(),
    )

    assert response.media_type == "video/mp2t"
    assert authorized == [("lesson-1", "user-1")]
    assert membership_checks == ["segment_000.ts"]
    assert streamed_paths == ["media/asset-1/playback/hls/segment_000.ts"]
    assert not hasattr(media_hls, "_SEGMENT_SESSIONS")


async def test_hls_segment_endpoint_rejects_segment_not_in_playlist(monkeypatch):
    token = _valid_segment_token(segment_name="segment_999.ts")

    async def fake_resolve_hls_media(media_asset_id: str):
        return _hls_media(media_asset_id)

    async def fake_authorize_lesson_resolution_playback(*, resolution, user_id: str):
        assert str(resolution.lesson_id) == "lesson-1"
        assert user_id == "user-1"

    async def fake_read_signed_text_object(*, storage_bucket: str, object_path: str):
        assert storage_bucket == "course-media"
        assert object_path == media_paths.build_media_asset_hls_playlist_object_path(
            "asset-1"
        )
        return "#EXTM3U\n#EXTINF:6.0,\nsegment_000.ts\n"

    async def fail_stream_signed_segment(**_kwargs):
        raise AssertionError("unlisted segment must fail before storage streaming")

    monkeypatch.setattr(media_hls, "_resolve_hls_media", fake_resolve_hls_media)
    monkeypatch.setattr(
        media_hls.lesson_playback_service,
        "authorize_lesson_resolution_playback",
        fake_authorize_lesson_resolution_playback,
    )
    monkeypatch.setattr(media_hls, "_read_signed_text_object", fake_read_signed_text_object)
    monkeypatch.setattr(media_hls, "_stream_signed_segment", fail_stream_signed_segment)

    with pytest.raises(HTTPException) as exc_info:
        await media_hls.read_hls_segment(
            "asset-1",
            token,
            "segment_999.ts",
            _request(),
        )

    assert exc_info.value.status_code == 404
    assert exc_info.value.detail == "HLS segment unavailable"


async def test_hls_segment_endpoint_signs_only_valid_referenced_segment(monkeypatch):
    token = _valid_segment_token()
    signed_paths: list[str] = []
    streamed_urls: list[str] = []
    authorized: list[tuple[str, str]] = []
    membership_checks: list[str] = []

    async def fake_resolve_hls_media(media_asset_id: str):
        return _hls_media(media_asset_id)

    async def fake_authorize_lesson_resolution_playback(*, resolution, user_id: str):
        authorized.append((str(resolution.lesson_id), user_id))

    async def fake_validate_hls_segment_membership(*, hls_media, segment_name: str):
        assert hls_media.media_asset_id == "asset-1"
        membership_checks.append(segment_name)

    class FakeStorage:
        async def get_presigned_url(self, path: str, ttl: int, filename: str, download: bool):
            signed_paths.append(path)
            return storage_service.PresignedUrl(
                url=f"https://storage.test/signed/{Path(path).name}",
                expires_in=ttl,
                headers={},
            )

    class FakeUpstream:
        status_code = 200
        headers = {"accept-ranges": "bytes", "content-length": "4"}

        async def aiter_bytes(self):
            yield b"data"

    class FakeStreamContext:
        async def __aenter__(self):
            return FakeUpstream()

        async def __aexit__(self, exc_type, exc, tb):
            return None

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        def stream(self, method: str, url: str, headers: dict[str, str]):
            streamed_urls.append(url)
            return FakeStreamContext()

        async def aclose(self):
            return None

    monkeypatch.setattr(media_hls, "_resolve_hls_media", fake_resolve_hls_media)
    monkeypatch.setattr(
        media_hls.lesson_playback_service,
        "authorize_lesson_resolution_playback",
        fake_authorize_lesson_resolution_playback,
    )
    monkeypatch.setattr(
        media_hls,
        "_validate_hls_segment_membership",
        fake_validate_hls_segment_membership,
    )
    monkeypatch.setattr(
        media_hls.storage_service,
        "get_storage_service",
        lambda _bucket: FakeStorage(),
    )
    monkeypatch.setattr(media_hls.httpx, "AsyncClient", FakeAsyncClient)

    response = await media_hls.read_hls_segment(
        "asset-1",
        token,
        "segment_000.ts",
        _request(),
    )

    assert response.media_type == "video/mp2t"
    assert authorized == [("lesson-1", "user-1")]
    assert membership_checks == ["segment_000.ts"]
    assert signed_paths == ["media/asset-1/playback/hls/segment_000.ts"]
    assert streamed_urls == ["https://storage.test/signed/segment_000.ts"]


async def test_hls_playlist_endpoint_rejects_mp4_video(monkeypatch):
    token = _valid_playlist_token()

    async def fake_resolve_lesson_video_media_asset(
        media_asset_id: str,
        *,
        emit_logs: bool,
    ):
        return _resolution(
            media_asset_id=media_asset_id,
            content_type="video/mp4",
            storage_path="media/asset-1/playback.mp4",
        )

    monkeypatch.setattr(
        media_hls.media_resolver_service,
        "resolve_lesson_video_media_asset",
        fake_resolve_lesson_video_media_asset,
    )

    with pytest.raises(HTTPException) as exc_info:
        await media_hls.read_hls_playlist("asset-1", pt=token)

    assert exc_info.value.status_code == 404
    assert exc_info.value.detail == "HLS media unavailable"
