from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any
from collections.abc import Sequence
from contextlib import asynccontextmanager

from psycopg.rows import dict_row

from ..db import pool
from ..config import settings
from ..repositories import media_pipeline_events as media_pipeline_events_repo
from ..services import storage_service
from ..utils import media_paths

@asynccontextmanager
async def _media_connection(conn=None):
    """Reuse the domain transaction without committing its caller's facts."""
    if conn is not None:
        yield conn
    else:
        async with pool.connection() as active:
            yield active


logger = logging.getLogger(__name__)
_FAILURE_LIMIT_MAX = 100
_ORPHAN_LIMIT_MAX = 200
_QUEUE_SUPPORT_REQUIRED_COLUMNS = frozenset(
    {
        "created_at",
        "updated_at",
        "error_message",
        "failure_reason",
        "failure_timestamp",
        "processing_attempts",
        "processing_locked_at",
        "next_retry_at",
    }
)
_CONTROL_PLANE_PURPOSES = (
    "lesson_audio",
    "lesson_media",
    "lesson_exercise_media",
    "home_player_audio",
    "teacher_identity_media",
    "teacher_presence_asset",
)
_RETRYABLE_M4A_AUDIO_PURPOSES = frozenset(
    {
        "lesson_media",
        "lesson_exercise_media",
        "home_player_audio",
        "teacher_identity_media",
    }
)
_LESSON_VIDEO_DISPLAY_ORIENTATIONS = frozenset({"landscape", "portrait"})
_OBSERVABILITY_DEFAULTS: dict[str, Any] = {
    "storage_bucket": None,
    "course_id": None,
    "lesson_id": None,
    "exercise_id": None,
    "owner_user_id": None,
    "original_content_type": None,
    "original_size_bytes": None,
    "original_filename": None,
    "playback_object_path": None,
    "codec": None,
    "duration_seconds": None,
    "error_message": None,
    "failure_reason": None,
    "failure_timestamp": None,
    "processing_attempts": 0,
    "processing_locked_at": None,
    "next_retry_at": None,
    "display_orientation": None,
    "created_at": None,
    "updated_at": None,
    "home_player_upload_id": None,
    "home_player_upload_title": None,
    "home_player_upload_active": None,
}
_media_processing_queue_supported_cache: bool | None = None
_MEDIA_ASSET_RETURNING_SQL = """
    id,
    media_type::text as media_type,
    purpose::text as purpose,
    original_filename,
    lesson_id::text as lesson_id,
    exercise_id::text as exercise_id,
    course_id::text as course_id,
    owner_user_id::text as owner_user_id,
    original_object_path,
    ingest_format,
    playback_object_path,
    playback_format,
    state::text as state,
    error_message,
    failure_reason,
    failure_timestamp,
    processing_attempts,
    processing_locked_at,
    next_retry_at,
    created_at,
    updated_at
"""
_MEDIA_TRANSCODE_WORKER_SQL = """
    id,
    media_type::text as media_type,
    purpose::text as purpose,
    exercise_id::text as exercise_id,
    original_object_path,
    ingest_format,
    state::text as state,
    error_message,
    failure_reason,
    failure_timestamp,
    processing_attempts
"""
VIDEO_UNSUPPORTED_MEDIA_CONTRACT_REASON = "unsupported_media_contract"
VIDEO_UNSUPPORTED_MEDIA_CONTRACT_DETAIL = "video requires HLS playback"
TEACHER_PRESENCE_BACKGROUND_TOO_SMALL_REASON = "teacher_presence_background_too_small"
_HLS_PLAYLIST_CONTENT_TYPE = "application/vnd.apple.mpegurl"
_HLS_SEGMENT_CONTENT_TYPE = "video/mp2t"


class UnsupportedMediaContractError(RuntimeError):
    """Raised when a worker output cannot satisfy the media contract."""


class MediaProcessingRetryNotAllowedError(RuntimeError):
    """Raised when an asset state/type is not eligible for processing retry."""


class MediaAssetOrientationConflictError(RuntimeError):
    """Raised when one video asset has mixed placement orientations."""


def _decorate_media_asset_row(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if row is None:
        return None
    normalized = dict(row)
    for key, value in _OBSERVABILITY_DEFAULTS.items():
        normalized.setdefault(key, value)
    return normalized


def _required_ready_text(value: Any, field_name: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise RuntimeError(f"canonical worker ready transition requires {field_name}")
    return text


def _optional_uuid_text(value: Any) -> str | None:
    text = str(value or "").strip()
    return text or None


def _require_course_cover_ready_asset(
    *,
    media_id: str,
    asset: dict[str, Any],
    playback_object_path: str,
    playback_format: str,
) -> None:
    media_type = str(asset.get("media_type") or "").strip().lower()
    purpose = str(asset.get("purpose") or "").strip().lower()
    if media_type != "image":
        raise RuntimeError("course cover ready requires image media")
    if purpose != "course_cover":
        raise RuntimeError("course cover ready requires purpose course_cover")
    if not str(media_id or "").strip():
        raise RuntimeError("course cover ready requires media_id")
    _required_ready_text(playback_object_path, "playback_object_path")
    if _required_ready_text(playback_format, "playback_format") != "jpg":
        raise RuntimeError("course cover ready requires playback_format jpg")


def _require_worker_ready_asset(
    *,
    media_id: str,
    asset: dict[str, Any],
    playback_object_path: str,
    playback_format: str,
) -> None:
    media_type = str(asset.get("media_type") or "").strip().lower()
    purpose = str(asset.get("purpose") or "").strip().lower()
    resolved_format = _required_ready_text(
        playback_format,
        "playback_format",
    ).lower()
    _required_ready_text(playback_object_path, "playback_object_path")
    if not str(media_id or "").strip():
        raise RuntimeError("canonical worker ready transition requires media_id")

    if purpose == "practice_material":
        if media_type != "document" or resolved_format != "pdf":
            raise RuntimeError("practice material ready requires a PDF document")
        return

    if media_type == "audio":
        if resolved_format != "mp3":
            raise RuntimeError("audio ready requires playback_format mp3")
        return

    if media_type == "image" and purpose == "course_cover":
        _require_course_cover_ready_asset(
            media_id=media_id,
            asset=asset,
            playback_object_path=playback_object_path,
            playback_format=resolved_format,
        )
        return

    if media_type == "image" and purpose == "profile_media":
        if resolved_format != "jpg":
            raise RuntimeError("profile media image ready requires playback_format jpg")
        return

    if media_type == "image" and purpose == "teacher_presence_asset":
        if resolved_format not in {"jpg", "png"}:
            raise RuntimeError(
                "teacher presence asset image ready requires playback_format jpg or png"
            )
        return

    if purpose == "special_offer_video":
        if (
            media_type != "video"
            or resolved_format != "hls"
            or not media_paths.is_canonical_media_asset_hls_playlist_for_id(
                playback_object_path,
                media_id,
            )
        ):
            raise UnsupportedMediaContractError(
                VIDEO_UNSUPPORTED_MEDIA_CONTRACT_DETAIL
            )
        return

    if purpose not in {
        "lesson_media",
        "lesson_exercise_media",
        "teacher_identity_media",
    }:
        raise RuntimeError("unsupported canonical worker ready media purpose")

    if media_type == "image":
        if resolved_format not in {"jpg", "png"}:
            raise RuntimeError("lesson image ready requires playback_format jpg or png")
        return

    if media_type == "video":
        if resolved_format != "hls":
            raise UnsupportedMediaContractError(
                VIDEO_UNSUPPORTED_MEDIA_CONTRACT_DETAIL
            )
        if (
            resolved_format == "hls"
            and not media_paths.is_canonical_media_asset_hls_playlist_for_id(
                playback_object_path,
                media_id,
            )
        ):
            raise UnsupportedMediaContractError(
                VIDEO_UNSUPPORTED_MEDIA_CONTRACT_DETAIL
            )
        return

    if media_type == "document":
        if resolved_format != "pdf":
            raise RuntimeError("lesson document ready requires playback_format pdf")
        return

    raise RuntimeError("unsupported canonical worker ready media type")


def _is_lesson_video_asset(asset: dict[str, Any]) -> bool:
    return (
        str(asset.get("purpose") or "").strip().lower()
        in {"lesson_media", "lesson_exercise_media", "teacher_identity_media"}
        and str(asset.get("media_type") or "").strip().lower() == "video"
    )


def _is_special_offer_video_asset(asset: dict[str, Any]) -> bool:
    return (
        str(asset.get("purpose") or "").strip().lower() == "special_offer_video"
        and str(asset.get("media_type") or "").strip().lower() == "video"
    )


def _is_retryable_m4a_audio_asset(asset: dict[str, Any]) -> bool:
    return (
        str(asset.get("purpose") or "").strip().lower()
        in _RETRYABLE_M4A_AUDIO_PURPOSES
        and str(asset.get("media_type") or "").strip().lower() == "audio"
        and str(asset.get("ingest_format") or "").strip().lower().lstrip(".")
        == "m4a"
    )


def _is_retryable_media_processing_asset(asset: dict[str, Any]) -> bool:
    return _is_lesson_video_asset(asset) or _is_retryable_m4a_audio_asset(asset)


def _normalized_content_type(value: Any) -> str | None:
    normalized = str(value or "").strip().lower()
    if not normalized:
        return None
    return normalized.split(";", 1)[0].strip() or None


async def _inspect_required_hls_object(
    *,
    storage: storage_service.StorageService,
    object_path: str,
    expected_content_type: str,
) -> None:
    inspect_object = getattr(storage, "inspect_object", None)
    if not callable(inspect_object):
        raise UnsupportedMediaContractError(VIDEO_UNSUPPORTED_MEDIA_CONTRACT_DETAIL)
    try:
        metadata = await inspect_object(
            object_path,
            ttl=settings.media_playback_url_ttl_seconds,
        )
    except storage_service.StorageObjectNotFoundError as exc:
        raise UnsupportedMediaContractError(
            VIDEO_UNSUPPORTED_MEDIA_CONTRACT_DETAIL
        ) from exc
    if metadata is None:
        raise UnsupportedMediaContractError(VIDEO_UNSUPPORTED_MEDIA_CONTRACT_DETAIL)
    if metadata.size_bytes is not None and metadata.size_bytes <= 0:
        raise UnsupportedMediaContractError(VIDEO_UNSUPPORTED_MEDIA_CONTRACT_DETAIL)
    if _normalized_content_type(metadata.content_type) != expected_content_type:
        raise UnsupportedMediaContractError(VIDEO_UNSUPPORTED_MEDIA_CONTRACT_DETAIL)


async def _verify_lesson_video_hls_ready_outputs(
    *,
    media_id: str,
    playback_object_path: str,
    playback_storage_bucket: str | None,
    hls_segment_object_paths: Sequence[str] | None,
) -> None:
    if not media_paths.is_canonical_media_asset_hls_playlist_for_id(
        playback_object_path,
        media_id,
    ):
        raise UnsupportedMediaContractError(VIDEO_UNSUPPORTED_MEDIA_CONTRACT_DETAIL)
    normalized_bucket = str(playback_storage_bucket or "").strip()
    if not normalized_bucket:
        raise UnsupportedMediaContractError(VIDEO_UNSUPPORTED_MEDIA_CONTRACT_DETAIL)
    segment_paths = [
        str(path or "").strip()
        for path in (hls_segment_object_paths or ())
        if str(path or "").strip()
    ]
    if not segment_paths:
        raise UnsupportedMediaContractError(VIDEO_UNSUPPORTED_MEDIA_CONTRACT_DETAIL)

    playback_storage = storage_service.get_storage_service(normalized_bucket)
    await _inspect_required_hls_object(
        storage=playback_storage,
        object_path=playback_object_path,
        expected_content_type=_HLS_PLAYLIST_CONTENT_TYPE,
    )
    for segment_path in segment_paths:
        try:
            media_paths.validate_media_asset_hls_segment_membership(
                media_asset_id=media_id,
                segment_path=segment_path,
            )
        except ValueError as exc:
            raise UnsupportedMediaContractError(
                VIDEO_UNSUPPORTED_MEDIA_CONTRACT_DETAIL
            ) from exc
        await _inspect_required_hls_object(
            storage=playback_storage,
            object_path=segment_path,
            expected_content_type=_HLS_SEGMENT_CONTENT_TYPE,
        )


def _canonical_storage_bucket_for_access(row: dict[str, Any]) -> str | None:
    playback_object_path = (
        str(row.get("playback_object_path") or "").strip().lstrip("/")
    )
    original_object_path = (
        str(row.get("original_object_path") or "").strip().lstrip("/")
    )
    purpose = str(row.get("purpose") or "").strip().lower()
    media_type = str(row.get("media_type") or "").strip().lower()

    if playback_object_path:
        if media_type == "image" and purpose in {
            "course_cover",
            "profile_media",
            "teacher_presence_asset",
        }:
            return settings.media_public_bucket
        return storage_service.canonical_source_bucket_for_media_asset(row)
    if purpose == "teacher_presence_asset":
        return storage_service.canonical_upload_bucket_for_media_asset(row)
    if purpose == "profile_media":
        return settings.media_profile_bucket
    if purpose == "lesson_media" and media_type == "image":
        return settings.media_public_bucket
    if purpose in {
        "lesson_media",
        "lesson_exercise_media",
        "course_cover",
        "home_player_audio",
    } or media_type == "audio":
        return storage_service.canonical_upload_bucket_for_media_asset(row)
    if original_object_path.startswith("lessons/"):
        return settings.media_public_bucket
    if playback_object_path or original_object_path:
        return storage_service.canonical_source_bucket_for_media_asset(row)
    return None


def _clamp_limit(limit: int | None, *, default: int, maximum: int) -> int:
    return max(1, min(int(limit or default), maximum))


def _transcode_worker_limit(limit: int) -> int:
    return _clamp_limit(limit, default=1, maximum=100)


async def _table_columns(schema: str, table: str) -> set[str]:
    query = """
        select column_name
        from information_schema.columns
        where table_schema = %s
          and table_name = %s
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (schema, table))
            rows = await cur.fetchall()
    return {str(row[0]) for row in rows}


async def _relation_exists(qualified_name: str) -> bool:
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute("select to_regclass(%s) is not null", (qualified_name,))
            row = await cur.fetchone()
    return bool(row[0]) if row else False


async def get_media_asset(media_asset_id: str, *, conn: Any | None = None) -> dict[str, Any] | None:
    query = """
        select
            id,
            media_type::text as media_type,
            purpose::text as purpose,
            original_filename,
            file_size, content_hash, content_hash_algorithm,
            lesson_id::text as lesson_id,
            exercise_id::text as exercise_id,
            course_id::text as course_id,
            owner_user_id::text as owner_user_id,
            original_object_path,
            ingest_format,
            playback_object_path,
            playback_format,
            state::text as state,
            error_message,
            failure_reason,
            failure_timestamp,
            processing_attempts,
            processing_locked_at,
            next_retry_at,
            created_at,
            updated_at
        from app.media_assets
        where id = %s
        limit 1
    """
    async with _media_connection(conn) as active_conn:  # type: ignore
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (media_asset_id,))
            row = await cur.fetchone()
    return _decorate_media_asset_row(dict(row) if row else None)


async def get_lesson_media_pipeline_asset(media_asset_id: str) -> dict[str, Any] | None:
    query = f"""
        select
            {_MEDIA_ASSET_RETURNING_SQL}
        from app.media_assets
        where id = %s::uuid
        limit 1
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (media_asset_id,))
            row = await cur.fetchone()
    return _decorate_media_asset_row(dict(row) if row else None)


async def get_course_cover_pipeline_asset(media_asset_id: str) -> dict[str, Any] | None:
    query = f"""
        select
            {_MEDIA_ASSET_RETURNING_SQL}
        from app.media_assets
        where id = %s::uuid
        limit 1
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (media_asset_id,))
            row = await cur.fetchone()
    return _decorate_media_asset_row(dict(row) if row else None)


async def get_media_assets(media_asset_ids: Sequence[str]) -> dict[str, dict[str, Any]]:
    ids = [
        str(media_asset_id).strip()
        for media_asset_id in media_asset_ids
        if str(media_asset_id).strip()
    ]
    if not ids:
        return {}

    query = """
        select
            id,
            media_type::text as media_type,
            purpose::text as purpose,
            original_filename,
            lesson_id::text as lesson_id,
            exercise_id::text as exercise_id,
            course_id::text as course_id,
            owner_user_id::text as owner_user_id,
            original_object_path,
            ingest_format,
            playback_object_path,
            playback_format,
            state::text as state,
            error_message,
            failure_reason,
            failure_timestamp,
            processing_attempts,
            processing_locked_at,
            next_retry_at,
            created_at,
            updated_at
        from app.media_assets
        where id = any(%s::uuid[])
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (ids,))
            rows = await cur.fetchall()
    return {str(row["id"]): _decorate_media_asset_row(dict(row)) or {} for row in rows}


async def create_media_asset(
    *,
    media_asset_id: str,
    media_type: str,
    purpose: str,
    original_object_path: str,
    ingest_format: str,
    state: str,
    original_filename: str | None = None,
    lesson_id: str | None = None,
    exercise_id: str | None = None,
    course_id: str | None = None,
    owner_user_id: str | None = None,
    playback_object_path: str | None = None,
    playback_format: str | None = None,
    conn: Any | None = None,
) -> dict[str, Any]:
    normalized_state = str(state or "").strip().lower()
    if normalized_state != "pending_upload":
        raise RuntimeError(
            "create_media_asset only supports the canonical pending_upload initial state"
        )
    if playback_object_path is not None or playback_format is not None:
        raise RuntimeError(
            "playback metadata is assigned only through canonical worker helpers"
        )
    query = """
        insert into app.media_assets (
            id,
            media_type,
            purpose,
            original_filename,
            lesson_id,
            exercise_id,
            course_id,
            owner_user_id,
            original_object_path,
            ingest_format,
            playback_object_path,
            playback_format,
            state
        )
        values (
            %s::uuid,
            %s::app.media_type,
            %s::app.media_purpose,
            %s,
            %s::uuid,
            %s::uuid,
            %s::uuid,
            %s::uuid,
            %s,
            %s,
            %s,
            %s,
            %s::app.media_state
        )
        returning
            id,
            media_type::text as media_type,
            purpose::text as purpose,
            original_filename,
            lesson_id::text as lesson_id,
            exercise_id::text as exercise_id,
            course_id::text as course_id,
            owner_user_id::text as owner_user_id,
            original_object_path,
            ingest_format,
            playback_object_path,
            playback_format,
            state::text as state,
            error_message,
            failure_reason,
            failure_timestamp,
            processing_attempts,
            processing_locked_at,
            next_retry_at,
            created_at,
            updated_at
    """
    normalized_original_filename = media_paths.normalize_media_filename(
        original_filename or "",
        fallback=None,
    )
    normalized_lesson_id = _optional_uuid_text(lesson_id)
    normalized_exercise_id = _optional_uuid_text(exercise_id)
    normalized_course_id = _optional_uuid_text(course_id)
    normalized_owner_user_id = _optional_uuid_text(owner_user_id)
    async with _media_connection(conn) as active_conn:  # type: ignore
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (
                    media_asset_id,
                    media_type,
                    purpose,
                    normalized_original_filename,
                    normalized_lesson_id,
                    normalized_exercise_id,
                    normalized_course_id,
                    normalized_owner_user_id,
                    original_object_path,
                    ingest_format,
                    None,
                    None,
                    normalized_state,
                ),
            )
            row = await cur.fetchone()
            if conn is None:
                await active_conn.commit()
    if row is None:
        raise RuntimeError("created media_asset was not returned")
    return _decorate_media_asset_row(dict(row)) or {}


async def update_media_asset_state(
    media_asset_id: str,
    *,
    state: str,
    playback_object_path: str | None = None,
    playback_format: str | None = None,
) -> dict[str, Any] | None:
    normalized_state = str(state or "").strip().lower()
    if normalized_state != "uploaded":
        raise RuntimeError(
            "update_media_asset_state only supports the canonical uploaded transition"
        )
    if playback_object_path is not None or playback_format is not None:
        raise RuntimeError(
            "playback metadata is assigned only through canonical worker helpers"
        )
    return await mark_media_asset_uploaded(media_id=media_asset_id)


async def _call_canonical_worker_transition(
    media_asset_id: str,
    *,
    target_state: str,
    playback_object_path: str | None = None,
    playback_format: str | None = None,
    error_message: str | None = None,
    failure_reason: str | None = None,
    next_retry_at: Any | None = None,
    conn: Any | None = None,
) -> dict[str, Any] | None:
    params: tuple[Any, ...]
    if failure_reason is not None:
        query = """
            select
                result.id as id,
                result.media_type::text as media_type,
                result.purpose::text as purpose,
                result.original_filename as original_filename,
                result.lesson_id::text as lesson_id,
                result.course_id::text as course_id,
                result.owner_user_id::text as owner_user_id,
                result.original_object_path as original_object_path,
                result.ingest_format as ingest_format,
                result.playback_object_path as playback_object_path,
                result.playback_format as playback_format,
                result.state::text as state,
                result.error_message as error_message,
                result.failure_reason as failure_reason,
                result.failure_timestamp as failure_timestamp,
                result.processing_attempts as processing_attempts,
                result.processing_locked_at as processing_locked_at,
                result.next_retry_at as next_retry_at,
                result.created_at as created_at,
                result.updated_at as updated_at
            from app.canonical_worker_transition_media_asset(
                %s::uuid,
                %s::app.media_state,
                %s,
                %s,
                %s,
                %s,
                %s
            ) as result
        """
        params = (
            media_asset_id,
            target_state,
            playback_object_path,
            playback_format,
            error_message,
            next_retry_at,
            failure_reason,
        )
    else:
        query = """
        select
            result.id as id,
            result.media_type::text as media_type,
            result.purpose::text as purpose,
            result.original_filename as original_filename,
            result.lesson_id::text as lesson_id,
            result.course_id::text as course_id,
            result.owner_user_id::text as owner_user_id,
            result.original_object_path as original_object_path,
            result.ingest_format as ingest_format,
            result.playback_object_path as playback_object_path,
            result.playback_format as playback_format,
            result.state::text as state,
            result.error_message as error_message,
            result.failure_reason as failure_reason,
            result.failure_timestamp as failure_timestamp,
            result.processing_attempts as processing_attempts,
            result.processing_locked_at as processing_locked_at,
            result.next_retry_at as next_retry_at,
            result.created_at as created_at,
            result.updated_at as updated_at
        from app.canonical_worker_transition_media_asset(
            %s::uuid,
            %s::app.media_state,
            %s,
            %s,
            %s,
            %s
        ) as result
        """
        params = (
            media_asset_id,
            target_state,
            playback_object_path,
            playback_format,
            error_message,
            next_retry_at,
        )
    async with _media_connection(conn) as active_conn:  # type: ignore
        async with active_conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                params,
            )
            row = await cur.fetchone()
            if conn is None:
                await active_conn.commit()
    return _decorate_media_asset_row(dict(row) if row else None)


async def _call_canonical_worker_requeue_failed_media_asset(
    media_asset_id: str,
) -> dict[str, Any] | None:
    query = """
        select
            result.id as id,
            result.media_type::text as media_type,
            result.purpose::text as purpose,
            result.original_filename as original_filename,
            result.lesson_id::text as lesson_id,
            result.course_id::text as course_id,
            result.owner_user_id::text as owner_user_id,
            result.original_object_path as original_object_path,
            result.ingest_format as ingest_format,
            result.playback_object_path as playback_object_path,
            result.playback_format as playback_format,
            result.state::text as state,
            result.error_message as error_message,
            result.failure_reason as failure_reason,
            result.failure_timestamp as failure_timestamp,
            result.processing_attempts as processing_attempts,
            result.processing_locked_at as processing_locked_at,
            result.next_retry_at as next_retry_at,
            result.created_at as created_at,
            result.updated_at as updated_at
        from app.canonical_worker_requeue_failed_media_asset(
            %s::uuid
        ) as result
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (media_asset_id,))
            row = await cur.fetchone()
            await conn.commit()
    return _decorate_media_asset_row(dict(row) if row else None)


async def mark_media_asset_uploaded(*, media_id: str, conn: Any | None = None) -> dict[str, Any] | None:
    media_asset = await get_media_asset(media_id, conn=conn) if conn is not None else await get_media_asset(media_id)
    if media_asset is None:
        return None
    current_state = str(media_asset.get("state") or "").strip().lower()
    if current_state == "uploaded":
        return media_asset
    if current_state != "pending_upload":
        return None

    return await _call_canonical_worker_transition(
        media_id,
        target_state="uploaded",
        **({"conn": conn} if conn is not None else {}),
    )


async def retry_media_processing(media_asset_id: str) -> dict[str, Any] | None:
    media_asset = await get_media_asset(media_asset_id)
    if media_asset is None:
        return None
    if not _is_retryable_media_processing_asset(media_asset):
        raise MediaProcessingRetryNotAllowedError(
            "media processing retry is only supported for lesson or exercise video media, or failed m4a audio media"
        )

    current_state = str(media_asset.get("state") or "").strip().lower()
    if current_state == "ready":
        raise MediaProcessingRetryNotAllowedError("ready media retry is not allowed")
    if current_state == "processing":
        return media_asset
    if current_state != "failed":
        raise MediaProcessingRetryNotAllowedError(
            "media processing retry requires failed media state"
        )

    updated = await _call_canonical_worker_requeue_failed_media_asset(media_asset_id)
    if updated is not None:
        await media_pipeline_events_repo.record_media_pipeline_event_safely(
            media_asset_id=media_asset_id,
            event_type="retry_scheduled",
            pipeline_stage="retry_scheduled",
            asset_state="processing",
            attempt_number=0,
            next_retry_at=updated.get("next_retry_at"),
            emitted_by="api",
            severity="info",
            metadata={
                "reason": "manual_failed_media_retry",
                "media_type": str(media_asset.get("media_type") or "").strip().lower(),
                "purpose": str(media_asset.get("purpose") or ""),
                "ingest_format": str(media_asset.get("ingest_format") or "")
                .strip()
                .lower(),
            },
        )
    return updated


async def mark_lesson_media_pipeline_asset_uploaded(
    *,
    media_id: str,
) -> dict[str, Any] | None:
    media_asset = await get_lesson_media_pipeline_asset(media_id)
    if media_asset is None:
        return None
    current_state = str(media_asset.get("state") or "").strip().lower()
    if current_state == "uploaded":
        return media_asset
    if current_state != "pending_upload":
        return None

    return await _call_canonical_worker_transition(
        media_id,
        target_state="uploaded",
    )


async def mark_media_asset_ready_passthrough(
    *,
    media_id: str,
    playback_object_path: str,
    storage_bucket: str,
    playback_format: str,
    original_content_type: str | None = None,
    original_size_bytes: int | None = None,
) -> dict[str, Any] | None:
    del (
        media_id,
        playback_object_path,
        storage_bucket,
        playback_format,
        original_content_type,
        original_size_bytes,
    )
    raise RuntimeError(
        "mark_media_asset_ready_passthrough is removed from canonical runtime"
    )


async def mark_media_asset_ready_from_worker(
    *,
    media_id: str,
    playback_object_path: str,
    playback_format: str | None = None,
    duration_seconds: int | None = None,
    codec: str | None = None,
    playback_storage_bucket: str | None = None,
    hls_segment_object_paths: Sequence[str] | None = None,
) -> dict[str, Any] | None:
    del duration_seconds, codec
    resolved_playback_object_path = _required_ready_text(
        playback_object_path,
        "playback_object_path",
    )
    resolved_playback_format = _required_ready_text(
        playback_format,
        "playback_format",
    )
    media_asset = await get_media_asset(media_id)
    if media_asset is None:
        return None

    current_state = str(media_asset.get("state") or "").strip().lower()
    if current_state != "processing":
        raise RuntimeError(
            "canonical worker ready transition requires processing state"
        )
    _require_worker_ready_asset(
        media_id=media_id,
        asset=media_asset,
        playback_object_path=resolved_playback_object_path,
        playback_format=resolved_playback_format,
    )
    if _is_lesson_video_asset(media_asset) or _is_special_offer_video_asset(media_asset):
        await _verify_lesson_video_hls_ready_outputs(
            media_id=media_id,
            playback_object_path=resolved_playback_object_path,
            playback_storage_bucket=playback_storage_bucket,
            hls_segment_object_paths=hls_segment_object_paths,
        )
    updated = await _call_canonical_worker_transition(
        media_id,
        target_state="ready",
        playback_object_path=resolved_playback_object_path,
        playback_format=resolved_playback_format,
    )
    if updated is not None:
        logger.info(
            "MEDIA_LATENCY_TRACE boundary=%s media_asset_id=%s lesson_media_id=%s upload_session_id=%s",
            "worker_db_ready_transition_committed",
            media_id,
            None,
            media_id,
            extra={
                "event": "MEDIA_LATENCY_TRACE",
                "boundary": "worker_db_ready_transition_committed",
                "media_asset_id": media_id,
                "upload_session_id": media_id,
                "media_type": str(media_asset.get("media_type") or ""),
                "purpose": str(media_asset.get("purpose") or ""),
                "asset_state": str(updated.get("state") or ""),
                "playback_format": resolved_playback_format,
            },
        )
        ready_media_type = str(media_asset.get("media_type") or "").strip().lower()
        ready_purpose = str(media_asset.get("purpose") or "").strip().lower()
        await media_pipeline_events_repo.record_media_pipeline_event_safely(
            media_asset_id=media_id,
            event_type="ready",
            pipeline_stage="ready",
            asset_state="ready",
            attempt_number=int(media_asset.get("processing_attempts") or 0),
            emitted_by="worker",
            metadata={
                "media_type": ready_media_type,
                "purpose": ready_purpose,
                "playback_format": resolved_playback_format,
            },
        )
    return updated


async def mark_course_cover_ready_from_worker(
    *,
    media_id: str,
    playback_object_path: str,
    playback_storage_bucket: str | None = None,
    playback_format: str | None = None,
    codec: str | None = None,
) -> dict[str, Any]:
    del playback_storage_bucket, codec
    resolved_playback_object_path = _required_ready_text(
        playback_object_path,
        "playback_object_path",
    )
    resolved_playback_format = _required_ready_text(
        playback_format,
        "playback_format",
    )
    if resolved_playback_format != "jpg":
        raise RuntimeError("course cover ready requires playback_format jpg")
    asset = await get_course_cover_pipeline_asset(media_id)
    if asset is None:
        return {"updated": False}
    _require_course_cover_ready_asset(
        media_id=media_id,
        asset=asset,
        playback_object_path=resolved_playback_object_path,
        playback_format=resolved_playback_format,
    )
    updated = await mark_media_asset_ready_from_worker(
        media_id=media_id,
        playback_object_path=resolved_playback_object_path,
        playback_format=resolved_playback_format,
    )
    return {"updated": updated is not None}


async def get_media_asset_access(media_asset_id: str) -> dict[str, Any] | None:
    row = await get_media_asset(media_asset_id)
    if not row:
        return None
    row["storage_bucket"] = _canonical_storage_bucket_for_access(row)
    return row


async def get_media_asset_access_map(
    media_asset_ids: Sequence[str],
) -> dict[str, dict[str, Any]]:
    rows = await get_media_assets(media_asset_ids)
    access_rows: dict[str, dict[str, Any]] = {}
    for media_asset_id, row in rows.items():
        normalized = dict(row)
        normalized["storage_bucket"] = _canonical_storage_bucket_for_access(normalized)
        access_rows[media_asset_id] = normalized
    return access_rows


async def media_processing_queue_supported() -> bool:
    global _media_processing_queue_supported_cache
    if _media_processing_queue_supported_cache is None:
        columns = await _table_columns("app", "media_assets")
        _media_processing_queue_supported_cache = (
            _QUEUE_SUPPORT_REQUIRED_COLUMNS.issubset(columns)
        )
    return _media_processing_queue_supported_cache


async def list_media_failures(
    *,
    limit: int | None = None,
    media_id: str | None = None,
) -> list[dict[str, Any]]:
    bounded_limit = _clamp_limit(limit, default=25, maximum=_FAILURE_LIMIT_MAX)
    params: list[Any] = ["failed", bounded_limit]
    where = "where state::text = %s"
    if media_id:
        where += " and id = %s::uuid"
        params.insert(1, media_id)

    query = f"""
        select
            {_MEDIA_ASSET_RETURNING_SQL}
        from app.media_assets
        {where}
        order by id asc
        limit %s
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, tuple(params))
            rows = await cur.fetchall()
    return [_decorate_media_asset_row(dict(row)) or {} for row in rows]


async def get_media_processing_worker_summary(
    *,
    stale_after_seconds: int,
) -> dict[str, Any]:
    del stale_after_seconds
    query = """
        select
            count(*) filter (where state::text = 'pending_upload') as pending_upload,
            count(*) filter (where state::text = 'uploaded') as uploaded,
            count(*) filter (where state::text = 'processing') as processing,
            count(*) filter (where state::text = 'failed') as failed,
            count(*) filter (where state::text = 'ready') as ready
        from app.media_assets
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query)
            row = await cur.fetchone()
    summary = dict(row) if row else {}
    summary.setdefault("stale_processing_locks", 0)
    summary.setdefault("oldest_unfinished_created_at", None)
    summary["queue_contract_supported"] = await media_processing_queue_supported()
    return summary


async def list_orphaned_control_plane_assets(
    *,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    bounded_limit = _clamp_limit(limit, default=100, maximum=_ORPHAN_LIMIT_MAX)
    query = """
        with lesson_media_links as (
            select media_asset_id, count(*)::int as lesson_media_count
            from app.lesson_media
            where media_asset_id is not null
            group by media_asset_id
        ),
        runtime_media_links as (
            select media_asset_id, count(*)::int as runtime_media_count
            from app.runtime_media
            where media_asset_id is not null
            group by media_asset_id
        ),
        home_player_upload_links as (
            select media_asset_id, count(*)::int as home_player_upload_count
            from app.home_player_uploads
            where media_asset_id is not null
            group by media_asset_id
        )
        select
            ma.id,
            ma.media_type::text as media_type,
            ma.purpose::text as purpose,
            ma.original_filename,
            ma.lesson_id::text as lesson_id,
            ma.course_id::text as course_id,
            ma.owner_user_id::text as owner_user_id,
            ma.original_object_path,
            ma.ingest_format,
            ma.playback_object_path,
            ma.playback_format,
            ma.state::text as state,
            coalesce(lml.lesson_media_count, 0) as lesson_media_count,
            coalesce(rml.runtime_media_count, 0) as runtime_media_count,
            coalesce(hpul.home_player_upload_count, 0) as home_player_upload_count
        from app.media_assets as ma
        left join lesson_media_links as lml on lml.media_asset_id = ma.id
        left join runtime_media_links as rml on rml.media_asset_id = ma.id
        left join home_player_upload_links as hpul on hpul.media_asset_id = ma.id
        where ma.purpose::text = any(%s::text[])
          and not exists (select 1 from app.dpp_material_registrations dmr where dmr.media_asset_id = ma.id)
          and not exists (select 1 from app.dpp_requirement_materials drm where drm.media_asset_id = ma.id)
          and (
            (
              ma.purpose::text in ('lesson_audio', 'lesson_media')
              and coalesce(lml.lesson_media_count, 0) = 0
              and coalesce(rml.runtime_media_count, 0) = 0
            )
            or (
              ma.purpose::text = 'home_player_audio'
              and coalesce(hpul.home_player_upload_count, 0) = 0
            )
          )
        order by ma.id asc
        limit %s
    """
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (list(_CONTROL_PLANE_PURPOSES), bounded_limit))
            rows = await cur.fetchall()
    return [_decorate_media_asset_row(dict(row)) or {} for row in rows]


def compute_backoff(attempt: int, *, max_seconds: int) -> timedelta:
    capped_attempt = max(1, int(attempt))
    seconds = min(max(1, int(max_seconds)), 2 ** (capped_attempt - 1))
    return timedelta(seconds=seconds)


async def release_processing_media_assets(*, stale_after_seconds: int) -> int:
    if not await media_processing_queue_supported():
        return 0
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                select app.canonical_worker_release_stale_media_asset_locks(
                    %s::integer
                ) as released
                """,
                (max(1, int(stale_after_seconds)),),
            )
            row = await cur.fetchone()
            await conn.commit()
    return int(row[0] if row else 0)


async def fetch_and_lock_pending_media_assets(
    *,
    limit: int,
    max_attempts: int,
) -> list[dict[str, Any]]:
    if not await media_processing_queue_supported():
        return []
    bounded_limit = _transcode_worker_limit(limit)
    bounded_attempts = max(1, int(max_attempts))
    locked_rows: list[dict[str, Any]] = []

    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                select
                    id,
                    state::text as state
                from app.media_assets
                where (
                    media_type = 'audio'::app.media_type
                    or (
                        media_type = 'image'::app.media_type
                        and purpose in (
                            'course_cover'::app.media_purpose,
                            'profile_media'::app.media_purpose,
                            'lesson_media'::app.media_purpose,
                            'lesson_exercise_media'::app.media_purpose,
                            'teacher_identity_media'::app.media_purpose,
                            'teacher_presence_asset'::app.media_purpose
                        )
                    )
                    or (
                        media_type = 'document'::app.media_type
                        and purpose::text = 'practice_material'
                    )
                    or (
                        media_type = 'video'::app.media_type
                        and purpose::text = 'special_offer_video'
                    )
                    or (
                        media_type in (
                            'video'::app.media_type,
                            'document'::app.media_type
                        )
                        and purpose in (
                            'lesson_media'::app.media_purpose,
                            'lesson_exercise_media'::app.media_purpose,
                            'teacher_identity_media'::app.media_purpose
                        )
                    )
                )
                  and state in (
                    'uploaded'::app.media_state,
                    'processing'::app.media_state
                  )
                  and coalesce(processing_attempts, 0) < %s::integer
                  and processing_locked_at is null
                  and coalesce(next_retry_at, now()) <= now()
                order by coalesce(next_retry_at, created_at, updated_at, now()) asc, id asc
                limit %s::integer
                for update skip locked
                """,
                (bounded_attempts, bounded_limit),
            )
            candidates = [dict(row) for row in await cur.fetchall()]

            for candidate in candidates:
                media_id = str(candidate.get("id") or "").strip()
                if not media_id:
                    continue
                await cur.execute(
                    """
                    select
                        result.id as id,
                        result.media_type::text as media_type,
                        result.purpose::text as purpose,
                        result.original_filename as original_filename,
                        result.lesson_id::text as lesson_id,
                        result.course_id::text as course_id,
                        result.owner_user_id::text as owner_user_id,
                        result.original_object_path as original_object_path,
                        result.ingest_format as ingest_format,
                        result.file_size as file_size,
                        result.content_hash as content_hash,
                        result.content_hash_algorithm as content_hash_algorithm,
                        result.state::text as state,
                        result.processing_attempts as processing_attempts,
                        case
                            when result.media_type = 'video'::app.media_type
                             and result.purpose = 'lesson_media'::app.media_purpose
                            then (
                                select case
                                    when count(*) = 0 then null
                                    when count(distinct lm.display_orientation) = 1
                                        then min(lm.display_orientation::text)
                                    else null
                                end
                                from app.lesson_media as lm
                                where lm.media_asset_id = result.id
                            )
                            else null
                        end as display_orientation
                    from app.canonical_worker_lock_media_asset_for_processing(
                        %s::uuid
                    ) as result
                    """,
                    (media_id,),
                )
                row = await cur.fetchone()
                if row is not None:
                    locked = _decorate_media_asset_row(dict(row)) or {}
                    logger.info(
                        "MEDIA_LATENCY_TRACE boundary=%s media_asset_id=%s lesson_media_id=%s upload_session_id=%s",
                        "worker_dequeue_lock_acquired",
                        media_id,
                        None,
                        media_id,
                        extra={
                            "event": "MEDIA_LATENCY_TRACE",
                            "boundary": "worker_dequeue_lock_acquired",
                            "media_asset_id": media_id,
                            "upload_session_id": media_id,
                            "media_type": str(locked.get("media_type") or ""),
                            "purpose": str(locked.get("purpose") or ""),
                            "asset_state": str(locked.get("state") or ""),
                            "processing_attempts": int(
                                locked.get("processing_attempts") or 0
                            ),
                        },
                    )
                    locked_rows.append(locked)
            await conn.commit()

    return locked_rows


async def resolve_lesson_video_encode_orientation(
    media_asset_id: str,
) -> dict[str, Any]:
    normalized_media_asset_id = str(media_asset_id or "").strip()
    if not normalized_media_asset_id:
        raise ValueError("media_asset_id is required")

    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                select
                    count(*)::int as placement_count,
                    count(distinct lm.display_orientation)::int as orientation_count,
                    min(lm.display_orientation::text) as display_orientation
                from app.lesson_media as lm
                where lm.media_asset_id = %s::uuid
                """,
                (normalized_media_asset_id,),
            )
            row = await cur.fetchone()

    result = dict(row or {})
    placement_count = int(result.get("placement_count") or 0)
    orientation_count = int(result.get("orientation_count") or 0)
    display_orientation = str(result.get("display_orientation") or "").strip().lower()

    if placement_count == 0:
        return {
            "media_asset_id": normalized_media_asset_id,
            "placement_count": 0,
            "orientation_count": 0,
            "display_orientation": None,
            "resolution": "missing_placement",
        }

    if (
        orientation_count == 1
        and display_orientation in _LESSON_VIDEO_DISPLAY_ORIENTATIONS
    ):
        return {
            "media_asset_id": normalized_media_asset_id,
            "placement_count": placement_count,
            "orientation_count": orientation_count,
            "display_orientation": display_orientation,
            "resolution": "canonical_placement",
        }

    raise MediaAssetOrientationConflictError(
        "lesson video media asset has conflicting placement display_orientation"
    )


async def list_pending_media_assets_missing_source(
    *,
    limit: int,
    max_attempts: int,
) -> list[dict[str, Any]]:
    del limit, max_attempts
    if not await media_processing_queue_supported():
        return []
    return []


async def defer_media_asset_processing(
    *,
    media_id: str,
    next_retry_at: Any | None = None,
) -> None:
    if not await media_processing_queue_supported():
        return
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                select app.canonical_worker_defer_media_asset_processing(
                    %s::uuid,
                    coalesce(%s::timestamptz, clock_timestamp())
                )
                """,
                (media_id, next_retry_at),
            )
            await conn.commit()
    await media_pipeline_events_repo.record_media_pipeline_event_safely(
        media_asset_id=media_id,
        event_type="deferred",
        pipeline_stage="deferred",
        asset_state="processing",
        next_retry_at=next_retry_at,
        emitted_by="worker",
        severity="warning",
        metadata={"reason": "source_not_ready_or_cancelled"},
    )
    await media_pipeline_events_repo.record_media_pipeline_event_safely(
        media_asset_id=media_id,
        event_type="retry_scheduled",
        pipeline_stage="retry_scheduled",
        asset_state="processing",
        next_retry_at=next_retry_at,
        emitted_by="worker",
        severity="info",
        metadata={"reason": "non_terminal_defer"},
    )


async def mark_media_asset_failed(
    *,
    media_id: str,
    error_message: str | None = None,
    failure_reason: str | None = None,
    next_retry_at: Any | None = None,
) -> None:
    resolved_error_message = str(error_message or failure_reason or "").strip()
    resolved_failure_reason = str(failure_reason or error_message or "").strip()
    if not resolved_failure_reason:
        raise RuntimeError("canonical worker failed transition requires failure_reason")

    media_asset = await get_media_asset(media_id)
    if media_asset is None:
        return

    current_state = str(media_asset.get("state") or "").strip().lower()
    if current_state == "uploaded":
        transitioned_media_asset = await _call_canonical_worker_transition(
            media_id,
            target_state="processing",
        )
        if transitioned_media_asset is None:
            raise RuntimeError("canonical worker processing transition returned no asset")
        media_asset = transitioned_media_asset
        current_state = str(media_asset.get("state") or "").strip().lower()
    if current_state == "processing":
        await _call_canonical_worker_transition(
            media_id,
            target_state="failed",
            error_message=resolved_error_message or resolved_failure_reason,
            failure_reason=(
                resolved_failure_reason
                if resolved_failure_reason != (resolved_error_message or resolved_failure_reason)
                else None
            ),
            next_retry_at=next_retry_at,
        )
        await media_pipeline_events_repo.record_media_pipeline_event_safely(
            media_asset_id=media_id,
            event_type="failed",
            pipeline_stage="failed",
            asset_state="failed",
            attempt_number=int(media_asset.get("processing_attempts") or 0),
            next_retry_at=next_retry_at,
            failure_reason=resolved_failure_reason,
            emitted_by="worker",
            severity="error",
            metadata={"failure_kind": "terminal"},
        )
    elif (
        current_state == "ready"
        and _is_lesson_video_asset(media_asset)
        and resolved_failure_reason == VIDEO_UNSUPPORTED_MEDIA_CONTRACT_REASON
    ):
        await _call_canonical_worker_transition(
            media_id,
            target_state="failed",
            error_message=resolved_error_message or VIDEO_UNSUPPORTED_MEDIA_CONTRACT_DETAIL,
            failure_reason=resolved_failure_reason,
            next_retry_at=next_retry_at,
        )
        await media_pipeline_events_repo.record_media_pipeline_event_safely(
            media_asset_id=media_id,
            event_type="failed",
            pipeline_stage="failed",
            asset_state="failed",
            attempt_number=int(media_asset.get("processing_attempts") or 0),
            next_retry_at=next_retry_at,
            failure_reason=resolved_failure_reason,
            emitted_by="worker",
            severity="error",
            metadata={"failure_kind": "unsupported_media_contract"},
        )
    elif current_state != "failed":
        raise RuntimeError(
            "canonical worker failed transition requires uploaded or processing state"
        )


async def increment_processing_attempts(*, media_id: str) -> None:
    if not await media_processing_queue_supported():
        return
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                select app.canonical_worker_increment_media_asset_attempts(
                    %s::uuid
                )
                """,
                (media_id,),
            )
            await conn.commit()
