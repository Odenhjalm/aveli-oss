
from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any, AsyncIterator

from ..config import settings
from ..repositories import special_offer_videos as videos_repo
from . import media_cleanup, storage_service
from .special_offer_key_art_moderation_service import (
    SpecialOfferKeyArtModerationResult,
    build_configured_special_offer_key_art_moderation_service,
)
from .special_offers_service import SpecialOfferDomainError, get_offer

logger = logging.getLogger(__name__)

PURPOSE = "special_offer_video"
REMOVED_BY_TEACHER = "removed_by_teacher"
SUPERSEDED_BY_NEW_UPLOAD = "superseded_by_new_upload"
TOO_LONG = "special_offer_video_too_long"
MODERATION_REJECTED = "special_offer_video_moderation_rejected"
DURATION_UNAVAILABLE = "special_offer_video_duration_unavailable"
FRAMES_UNAVAILABLE = "special_offer_video_frames_unavailable"

_IN_FLIGHT_STATES = {"pending_upload", "uploaded", "processing"}

IssueUploadSession = Callable[..., Awaitable[tuple[dict[str, Any], datetime]]]


@asynccontextmanager
async def _write_transaction(db: Any) -> AsyncIterator[Any]:
    async with db.connection() as conn:  # type: ignore[attr-defined]
        try:
            yield conn
        except BaseException:
            await conn.rollback()
            raise
        else:
            await conn.commit()


def build_video_moderation_service() -> Any:
    """Use the image provider and model with a local test implementation."""
    return build_configured_special_offer_key_art_moderation_service()


def _ensure_offer_open_for_video(offer: Any, teacher_id: str) -> None:
    if str(getattr(offer, "teacher_id", "") or "").strip() != teacher_id:
        raise SpecialOfferDomainError("offer_not_owned", status_code=403)
    if str(getattr(offer, "lifecycle_status", "") or "").strip().lower() == "archived":
        raise SpecialOfferDomainError("offer_not_active", status_code=409)


async def create_upload_session(
    db: Any,
    *,
    special_offer_id: str,
    teacher_id: str,
    filename: str,
    mime_type: str,
    ingest_format: str,
    size_bytes: int,
    issue_upload_session: IssueUploadSession,
) -> tuple[dict[str, Any], datetime]:
    """Create the teacher's pending media and video rows in one transaction."""
    if int(size_bytes) > int(settings.special_offer_video_max_bytes):
        raise SpecialOfferDomainError("special_offer_video_too_large", status_code=413)
    offer = await get_offer(db, special_offer_id)
    _ensure_offer_open_for_video(offer, teacher_id)
    async with _write_transaction(db) as conn:
        media_asset, expires_at = await issue_upload_session(
            mime_type=mime_type,
            media_type="video",
            purpose=PURPOSE,
            ingest_format=ingest_format,
            original_filename=filename,
            owner_user_id=teacher_id,
            conn=conn,
        )
        await videos_repo.insert_special_offer_video(
            conn,
            special_offer_id=special_offer_id,
            media_asset_id=str(media_asset["id"]),
            uploaded_by_subject_id=teacher_id,
            original_filename=filename,
            size_bytes=int(size_bytes),
        )
    return media_asset, expires_at


def governed_video_payload(
    *,
    media_asset_id: str | None,
    playback_object_path: str | None,
) -> dict[str, Any] | None:
    """Return media_id, state and resolved_url for the current video, or None."""
    media_id = str(media_asset_id or "").strip()
    path = str(playback_object_path or "").strip()
    if not media_id or not path:
        return None
    try:
        resolved = storage_service.get_storage_service(settings.media_public_bucket).public_url(path)
    except storage_service.StorageServiceError:
        return None
    resolved = str(resolved or "").strip()
    if not resolved:
        return None
    return {"media_id": media_id, "state": "ready", "resolved_url": resolved}


async def read_current_video_payload(db: Any, *, special_offer_id: str) -> dict[str, Any] | None:
    async with db.connection() as conn:  # type: ignore[attr-defined]
        current = await videos_repo.get_current_special_offer_video(conn, special_offer_id=special_offer_id)
    if current is None:
        return None
    return governed_video_payload(
        media_asset_id=current["media_asset_id"],
        playback_object_path=current["playback_object_path"],
    )


async def read_status(db: Any, *, special_offer_id: str) -> dict[str, Any]:
    """Describe both the latest upload and the currently displayed video."""
    offer = await get_offer(db, special_offer_id)
    async with db.connection() as conn:  # type: ignore[attr-defined]
        latest = await videos_repo.get_latest_special_offer_video(conn, special_offer_id=special_offer_id)
        current = await videos_repo.get_current_special_offer_video(conn, special_offer_id=special_offer_id)
    video = (
        governed_video_payload(
            media_asset_id=current["media_asset_id"],
            playback_object_path=current["playback_object_path"],
        )
        if current
        else None
    )
    state = "none"
    failure_reason = None
    if latest is not None:
        media_state = str(latest.get("media_state") or "")
        if media_state in _IN_FLIGHT_STATES:
            state = media_state
        elif media_state == "failed":
            failure_reason = latest.get("media_failure_reason") or latest.get("moderation_reason_code")
            rejected = (
                latest.get("moderation_status") == "rejected"
                or failure_reason == MODERATION_REJECTED
            )
            state = "rejected" if rejected else "failed"
        elif media_state == "ready":
            is_current = current is not None and current["media_asset_id"] == latest["media_asset_id"]
            # Report an unbound ready video as processing until it becomes visible.
            state = "ready" if is_current else "processing"
    blocked_reason = (
        "offer_not_active"
        if str(getattr(offer, "lifecycle_status", "") or "").strip().lower() == "archived"
        else None
    )
    return {
        "state": state,
        "video": video,
        "blocked_reason": blocked_reason,
        "failure_reason": failure_reason,
    }


def _cleanup_log_fields(report: dict[str, Any], *, media_asset_id: str, reason_code: str) -> dict[str, Any]:
    metadata = media_cleanup._cleanup_storage_report_metadata(report)
    return {
        "media_asset_id": media_asset_id,
        "reason_code": reason_code,
        "deleted_count": len(report.get("deleted") or []),
        "remaining_count": len(report.get("remaining") or []),
        "deleted": metadata["deleted"],
        "remaining": metadata["remaining"],
    }


async def delete_retired_video_hls(*, media_asset_id: str, reason_code: str) -> dict[str, Any]:
    """Remove playlists and segments from public-media after commit and log the result."""
    report = await media_cleanup.delete_special_offer_video_hls_playback_artifacts({"id": media_asset_id})
    fields = _cleanup_log_fields(report, media_asset_id=media_asset_id, reason_code=reason_code)
    if fields["remaining_count"]:
        logger.warning("SPECIAL_OFFER_VIDEO_HLS_CLEANUP_REMAINING", extra={"event": "SPECIAL_OFFER_VIDEO_HLS_CLEANUP", **fields})
    else:
        logger.info("SPECIAL_OFFER_VIDEO_HLS_CLEANUP", extra={"event": "SPECIAL_OFFER_VIDEO_HLS_CLEANUP", **fields})
    return report


async def remove_current_video(
    db: Any,
    *,
    special_offer_id: str,
    teacher_id: str,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Unbind the selected video and mark it deleted in one transaction."""
    offer = await get_offer(db, special_offer_id)
    if str(getattr(offer, "teacher_id", "") or "").strip() != teacher_id:
        raise SpecialOfferDomainError("offer_not_owned", status_code=403)
    removed_media_asset_id: str | None = None
    async with _write_transaction(db) as conn:
        current = await videos_repo.get_current_special_offer_video(
            conn,
            special_offer_id=special_offer_id,
            for_update=True,
        )
        if current is not None:
            await videos_repo.insert_binding_event(
                conn,
                special_offer_id=special_offer_id,
                video_id=current["video_id"],
                binding_status="unbound",
                actor_subject_id=teacher_id,
                reason_code=REMOVED_BY_TEACHER,
                request_id=request_id,
            )
            await videos_repo.retire_special_offer_video_media(
                conn,
                media_asset_id=current["media_asset_id"],
                reason_code=REMOVED_BY_TEACHER,
            )
            removed_media_asset_id = current["media_asset_id"]
    if removed_media_asset_id is not None:
        await delete_retired_video_hls(media_asset_id=removed_media_asset_id, reason_code=REMOVED_BY_TEACHER)
    return await read_status(db, special_offer_id=special_offer_id)


def _moderation_fields(result: SpecialOfferKeyArtModerationResult) -> dict[str, Any]:
    return {
        "moderation_status": result.moderation_status,
        "moderation_provider": result.moderation_provider,
        "moderation_provider_version": result.moderation_provider_version,
        "reason_code": result.reason_code,
        "sampled_frame_count": int((result.metadata or {}).get("sampled_frame_count") or 0),
        "moderation_payload_hash": result.moderation_payload_hash,
        "metadata": {key: value for key, value in (result.metadata or {}).items() if key != "sampled_frame_count"},
    }


async def record_moderation(db: Any, *, media_asset_id: str, result: SpecialOfferKeyArtModerationResult) -> None:
    """Record a rejection or error without publishing."""
    async with _write_transaction(db) as conn:
        video = await videos_repo.get_special_offer_video_by_media_asset(conn, media_asset_id=media_asset_id)
        if video is None:
            raise RuntimeError("special offer video record is missing for media asset")
        await videos_repo.insert_moderation_event(conn, video_id=video["video_id"], **_moderation_fields(result))


async def bind_after_ready(
    db: Any,
    *,
    media_asset_id: str,
    result: SpecialOfferKeyArtModerationResult,
) -> dict[str, Any]:
    """Commit moderation approval and binding together once the video is ready."""
    if not result.approved:
        raise RuntimeError("only approved special offer video may be bound")
    superseded_media_asset_id: str | None = None
    async with _write_transaction(db) as conn:
        video = await videos_repo.get_special_offer_video_by_media_asset(conn, media_asset_id=media_asset_id)
        if video is None:
            raise RuntimeError("special offer video record is missing for media asset")
        special_offer_id = video["special_offer_id"]
        await videos_repo.insert_moderation_event(conn, video_id=video["video_id"], **_moderation_fields(result))
        previous = await videos_repo.get_current_special_offer_video(
            conn,
            special_offer_id=special_offer_id,
            for_update=True,
        )
        if previous is not None and previous["video_id"] != video["video_id"]:
            await videos_repo.insert_binding_event(
                conn,
                special_offer_id=special_offer_id,
                video_id=previous["video_id"],
                binding_status="unbound",
                reason_code=SUPERSEDED_BY_NEW_UPLOAD,
                metadata={"superseded_by_video_id": video["video_id"]},
            )
            await videos_repo.retire_special_offer_video_media(
                conn,
                media_asset_id=previous["media_asset_id"],
                reason_code=SUPERSEDED_BY_NEW_UPLOAD,
            )
            superseded_media_asset_id = previous["media_asset_id"]
        await videos_repo.insert_binding_event(
            conn,
            special_offer_id=special_offer_id,
            video_id=video["video_id"],
            binding_status="bound",
            reason_code="moderation_approved",
        )
    if superseded_media_asset_id is not None:
        await delete_retired_video_hls(
            media_asset_id=superseded_media_asset_id,
            reason_code=SUPERSEDED_BY_NEW_UPLOAD,
        )
    return {
        "special_offer_id": special_offer_id,
        "video_id": video["video_id"],
        "superseded_media_asset_id": superseded_media_asset_id,
    }


__all__ = [
    "DURATION_UNAVAILABLE",
    "FRAMES_UNAVAILABLE",
    "MODERATION_REJECTED",
    "PURPOSE",
    "REMOVED_BY_TEACHER",
    "SUPERSEDED_BY_NEW_UPLOAD",
    "TOO_LONG",
    "bind_after_ready",
    "build_video_moderation_service",
    "create_upload_session",
    "delete_retired_video_hls",
    "governed_video_payload",
    "read_current_video_payload",
    "read_status",
    "record_moderation",
    "remove_current_video",
]
