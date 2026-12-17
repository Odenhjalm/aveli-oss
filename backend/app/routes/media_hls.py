from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, HTTPException, Query, Request, Response, status
from fastapi.responses import PlainTextResponse, StreamingResponse
from starlette.background import BackgroundTask

from ..media_control_plane.services.media_resolver_service import (
    LessonMediaPlaybackMode,
    LessonMediaResolution,
    LessonMediaResolutionReason,
    media_resolver_service,
)
from ..services import hls_playback_tokens, lesson_playback_service, storage_service
from ..utils import media_paths

router = APIRouter(prefix="/api/media/hls", tags=["media"])

_HLS_PLAYLIST_CONTENT_TYPE = "application/vnd.apple.mpegurl"
_HLS_SEGMENT_CONTENT_TYPE = "video/mp2t"
_HLS_STORAGE_SIGN_TTL_SECONDS = 60


@dataclass(frozen=True, slots=True)
class _HlsMedia:
    resolution: LessonMediaResolution
    media_asset_id: str
    playlist_path: str
    storage_bucket: str


def _hls_http_error(
    *,
    status_code: int = status.HTTP_404_NOT_FOUND,
    detail: str = "HLS media unavailable",
) -> HTTPException:
    return HTTPException(status_code=status_code, detail=detail)


def _token_http_error(detail: str = "Invalid HLS segment token") -> HTTPException:
    return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)


def _normalize_segment_name(segment_name: str) -> str:
    candidate = str(segment_name or "").strip()
    if (
        not candidate
        or "/" in candidate
        or "\\" in candidate
        or "?" in candidate
        or "#" in candidate
        or "%" in candidate
        or urlsplit(candidate).scheme
    ):
        raise _hls_http_error(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="HLS segment unavailable",
        )
    return candidate


def _canonical_hls_segment_object_path(
    *,
    media_asset_id: str,
    segment_name: str,
) -> str:
    try:
        return media_paths.build_media_asset_hls_segment_object_path(
            media_asset_id,
            _normalize_segment_name(segment_name),
        )
    except ValueError as exc:
        raise _hls_http_error(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="HLS segment unavailable",
        ) from exc


def _is_absolute_uri(value: str) -> bool:
    parsed = urlsplit(value)
    return bool(parsed.scheme or parsed.netloc or value.startswith("//"))


def _validate_hls_metadata_line(line: str) -> None:
    normalized = str(line or "").strip()
    if "URI=" not in normalized.upper():
        return
    raise _hls_http_error(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Invalid HLS playlist",
    )


def _playlist_segment_name(
    *,
    media_asset_id: str,
    line: str,
) -> str | None:
    candidate = str(line or "").strip()
    if not candidate:
        return None
    if candidate.startswith("#"):
        _validate_hls_metadata_line(candidate)
        return None
    if _is_absolute_uri(candidate):
        raise _hls_http_error(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Invalid HLS playlist",
        )
    segment_name = _normalize_segment_name(candidate)
    _canonical_hls_segment_object_path(
        media_asset_id=media_asset_id,
        segment_name=segment_name,
    )
    return segment_name


def _playlist_grant_from_token(
    *,
    media_asset_id: str,
    token: str | None,
) -> hls_playback_tokens.HlsPlaylistGrant:
    if not token:
        raise _token_http_error("Invalid HLS playlist token")
    try:
        return hls_playback_tokens.validate_hls_playlist_token(
            media_asset_id=media_asset_id,
            token=token,
        )
    except hls_playback_tokens.HlsPlaybackTokenError as exc:
        raise _token_http_error(exc.detail) from exc


def _segment_token(
    *,
    media_asset_id: str,
    user_id: str,
    lesson_id: str,
    session_id: str,
    segment_name: str,
    expires_at: datetime,
) -> str:
    try:
        return hls_playback_tokens.create_hls_segment_token(
            media_asset_id=media_asset_id,
            user_id=user_id,
            lesson_id=lesson_id,
            session_id=session_id,
            segment_name=segment_name,
            expires_at=expires_at,
        )
    except hls_playback_tokens.HlsPlaybackTokenError as exc:
        raise _token_http_error(exc.detail) from exc


def _validate_segment_token(
    *,
    media_asset_id: str,
    segment_name: str,
    token: str,
) -> hls_playback_tokens.HlsSegmentGrant:
    try:
        return hls_playback_tokens.validate_hls_segment_token(
            media_asset_id=media_asset_id,
            segment_name=segment_name,
            token=token,
        )
    except hls_playback_tokens.HlsPlaybackTokenError as exc:
        raise _token_http_error(exc.detail) from exc


async def _resolve_hls_media(media_asset_id: str) -> _HlsMedia:
    resolution = await media_resolver_service.resolve_lesson_video_media_asset(
        media_asset_id,
        emit_logs=False,
    )
    exact_media_asset_id = str(resolution.media_asset_id or "").strip()
    playlist_path = str(resolution.storage_path or "").strip()
    storage_bucket = str(resolution.storage_bucket or "").strip()
    if (
        not resolution.is_playable
        or resolution.playback_mode != LessonMediaPlaybackMode.PIPELINE_ASSET
        or resolution.failure_reason != LessonMediaResolutionReason.OK_READY_ASSET
        or resolution.media_state != "ready"
        or resolution.media_type != "video"
        or resolution.content_type != _HLS_PLAYLIST_CONTENT_TYPE
        or exact_media_asset_id != str(media_asset_id or "").strip()
        or not storage_bucket
        or not media_paths.is_canonical_media_asset_hls_playlist_for_id(
            playlist_path,
            exact_media_asset_id,
        )
    ):
        raise _hls_http_error()
    return _HlsMedia(
        resolution=resolution,
        media_asset_id=exact_media_asset_id,
        playlist_path=playlist_path,
        storage_bucket=storage_bucket,
    )


async def _authorize_hls_playlist(
    *,
    hls_media: _HlsMedia,
    grant: hls_playback_tokens.HlsPlaylistGrant,
) -> None:
    resolution_lesson_id = str(hls_media.resolution.lesson_id or "").strip()
    if grant.lesson_id != resolution_lesson_id:
        raise _token_http_error("Invalid HLS playlist token")
    await lesson_playback_service.authorize_lesson_resolution_playback(
        resolution=hls_media.resolution,
        user_id=grant.user_id,
    )


async def _authorize_hls_segment(
    *,
    hls_media: _HlsMedia,
    grant: hls_playback_tokens.HlsSegmentGrant,
) -> None:
    resolution_lesson_id = str(hls_media.resolution.lesson_id or "").strip()
    if grant.lesson_id != resolution_lesson_id:
        raise _token_http_error()
    await lesson_playback_service.authorize_lesson_resolution_playback(
        resolution=hls_media.resolution,
        user_id=grant.user_id,
    )


async def _read_signed_text_object(
    *,
    storage_bucket: str,
    object_path: str,
) -> str:
    storage_client = storage_service.get_storage_service(storage_bucket)
    try:
        signed = await storage_client.get_presigned_url(
            object_path,
            ttl=_HLS_STORAGE_SIGN_TTL_SECONDS,
            filename=Path(object_path).name,
            download=False,
        )
    except storage_service.StorageObjectNotFoundError as exc:
        raise _hls_http_error(detail="HLS playlist unavailable") from exc
    except storage_service.StorageServiceError as exc:
        raise _hls_http_error(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="HLS playlist unavailable",
        ) from exc

    async with httpx.AsyncClient(
        follow_redirects=True,
        timeout=storage_service.storage_http_timeout(),
        limits=storage_service.storage_http_limits(),
    ) as client:
        try:
            response = await client.get(signed.url)
        except httpx.HTTPError as exc:
            raise _hls_http_error(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="HLS playlist unavailable",
            ) from exc
    if response.status_code == status.HTTP_404_NOT_FOUND:
        raise _hls_http_error(detail="HLS playlist unavailable")
    if response.status_code >= 400:
        raise _hls_http_error(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="HLS playlist unavailable",
        )
    try:
        return response.content.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise _hls_http_error(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Invalid HLS playlist",
        ) from exc


async def _validate_hls_segment_membership(
    *,
    hls_media: _HlsMedia,
    segment_name: str,
) -> None:
    playlist_text = await _read_signed_text_object(
        storage_bucket=hls_media.storage_bucket,
        object_path=hls_media.playlist_path,
    )
    for line in (
        str(playlist_text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    ):
        candidate = _playlist_segment_name(
            media_asset_id=hls_media.media_asset_id,
            line=line,
        )
        if candidate == segment_name:
            return
    raise _hls_http_error(
        status_code=status.HTTP_404_NOT_FOUND,
        detail="HLS segment unavailable",
    )


def _rewrite_playlist(
    *,
    media_asset_id: str,
    playlist_text: str,
    user_id: str,
    lesson_id: str,
    session_id: str,
    expires_at: datetime,
) -> str:
    raw_lines = (
        str(playlist_text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    )
    segment_names: list[str] = []
    for line in raw_lines:
        segment_name = _playlist_segment_name(
            media_asset_id=media_asset_id,
            line=line,
        )
        if segment_name is not None:
            segment_names.append(segment_name)
    if not segment_names:
        raise _hls_http_error(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Invalid HLS playlist",
        )

    rewritten_lines: list[str] = []
    for line in raw_lines:
        segment_name = _playlist_segment_name(
            media_asset_id=media_asset_id,
            line=line,
        )
        if segment_name is None:
            rewritten_lines.append(line)
            continue
        token = _segment_token(
            media_asset_id=media_asset_id,
            user_id=user_id,
            lesson_id=lesson_id,
            session_id=session_id,
            segment_name=segment_name,
            expires_at=expires_at,
        )
        rewritten_lines.append(
            f"/api/media/hls/{media_asset_id}/segment/{token}/{segment_name}"
        )
    return "\n".join(rewritten_lines)


async def _stream_signed_segment(
    *,
    request: Request,
    storage_bucket: str,
    segment_object_path: str,
    segment_name: str,
) -> StreamingResponse:
    storage_client = storage_service.get_storage_service(storage_bucket)
    try:
        signed = await storage_client.get_presigned_url(
            segment_object_path,
            ttl=_HLS_STORAGE_SIGN_TTL_SECONDS,
            filename=segment_name,
            download=False,
        )
    except storage_service.StorageObjectNotFoundError as exc:
        raise _hls_http_error(detail="HLS segment unavailable") from exc
    except storage_service.StorageServiceError as exc:
        raise _hls_http_error(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="HLS segment unavailable",
        ) from exc

    request_headers: dict[str, str] = {}
    range_header = request.headers.get("range")
    if range_header:
        request_headers["Range"] = range_header

    client = httpx.AsyncClient(
        follow_redirects=True,
        timeout=storage_service.storage_http_timeout(),
        limits=storage_service.storage_http_limits(),
    )
    upstream_ctx = client.stream("GET", signed.url, headers=request_headers)
    try:
        upstream = await upstream_ctx.__aenter__()
    except httpx.HTTPError as exc:
        await client.aclose()
        raise _hls_http_error(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="HLS segment unavailable",
        ) from exc

    if upstream.status_code == status.HTTP_404_NOT_FOUND:
        await upstream_ctx.__aexit__(None, None, None)
        await client.aclose()
        raise _hls_http_error(detail="HLS segment unavailable")
    if upstream.status_code >= 400:
        await upstream_ctx.__aexit__(None, None, None)
        await client.aclose()
        raise _hls_http_error(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="HLS segment unavailable",
        )

    async def _cleanup() -> None:
        await upstream_ctx.__aexit__(None, None, None)
        await client.aclose()

    async def _stream_upstream():
        try:
            async for chunk in upstream.aiter_bytes():
                yield chunk
        except httpx.HTTPError as exc:
            raise storage_service.StorageServiceError(
                "HLS segment stream failed"
            ) from exc

    headers = {
        "Accept-Ranges": upstream.headers.get("accept-ranges", "bytes"),
        "Cache-Control": f"private, max-age={_HLS_STORAGE_SIGN_TTL_SECONDS}",
    }
    for header_name in ("content-range", "content-length"):
        if header_name in upstream.headers:
            headers[header_name.title()] = upstream.headers[header_name]

    return StreamingResponse(
        _stream_upstream(),
        status_code=upstream.status_code,
        media_type=_HLS_SEGMENT_CONTENT_TYPE,
        headers=headers,
        background=BackgroundTask(_cleanup),
    )


@router.get("/{media_asset_id}/playlist", response_class=PlainTextResponse)
async def read_hls_playlist(
    media_asset_id: str,
    pt: str | None = Query(default=None),
) -> Response:
    grant = _playlist_grant_from_token(media_asset_id=media_asset_id, token=pt)
    hls_media = await _resolve_hls_media(media_asset_id)
    await _authorize_hls_playlist(
        hls_media=hls_media,
        grant=grant,
    )
    playlist_text = await _read_signed_text_object(
        storage_bucket=hls_media.storage_bucket,
        object_path=hls_media.playlist_path,
    )
    rewritten = _rewrite_playlist(
        media_asset_id=hls_media.media_asset_id,
        playlist_text=playlist_text,
        user_id=grant.user_id,
        lesson_id=grant.lesson_id,
        session_id=grant.session_id,
        expires_at=grant.expires_at,
    )
    return PlainTextResponse(
        rewritten,
        media_type=_HLS_PLAYLIST_CONTENT_TYPE,
        headers={"Cache-Control": "no-store"},
    )


@router.get("/{media_asset_id}/segment/{token}/{segment_name}")
async def read_hls_segment(
    media_asset_id: str,
    token: str,
    segment_name: str,
    request: Request,
) -> StreamingResponse:
    normalized_segment_name = _normalize_segment_name(segment_name)
    grant = _validate_segment_token(
        media_asset_id=media_asset_id,
        segment_name=normalized_segment_name,
        token=token,
    )
    hls_media = await _resolve_hls_media(media_asset_id)
    await _authorize_hls_segment(
        hls_media=hls_media,
        grant=grant,
    )
    await _validate_hls_segment_membership(
        hls_media=hls_media,
        segment_name=normalized_segment_name,
    )
    segment_object_path = _canonical_hls_segment_object_path(
        media_asset_id=hls_media.media_asset_id,
        segment_name=normalized_segment_name,
    )
    return await _stream_signed_segment(
        request=request,
        storage_bucket=hls_media.storage_bucket,
        segment_object_path=segment_object_path,
        segment_name=normalized_segment_name,
    )


__all__ = [
    "router",
]
