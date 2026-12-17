from __future__ import annotations

import logging
import math
import re
from collections.abc import AsyncIterable
from datetime import datetime, timedelta, timezone
from typing import Any

from ..config import settings
from ..repositories import media_assets as media_assets_repo
from ..repositories import media_upload_sessions as upload_sessions_repo
from ..repositories import storage_objects
from ..utils import media_paths
from . import home_player_upload_observability as upload_observability
from . import media_upload_spool, storage_service


DEFAULT_HOME_PLAYER_CHUNK_SIZE = 8 * 1024 * 1024
DEFAULT_SUPABASE_TUS_CHUNK_SIZE = 6 * 1024 * 1024
DEFAULT_UPLOAD_SESSION_TTL_SECONDS = 60 * 60 * 24

UPLOAD_PROTOCOL_LEGACY_BACKEND_CHUNK_SPOOL = (
    upload_sessions_repo.UPLOAD_PROTOCOL_LEGACY_BACKEND_CHUNK_SPOOL
)
UPLOAD_PROTOCOL_SUPABASE_TUS_SIGNED = (
    upload_sessions_repo.UPLOAD_PROTOCOL_SUPABASE_TUS_SIGNED
)
ALLOWED_UPLOAD_PROTOCOLS = upload_sessions_repo.ALLOWED_UPLOAD_PROTOCOLS
_CONTENT_RANGE_RE = re.compile(r"^bytes\s+(\d+)-(\d+)/(\d+)$", re.IGNORECASE)
_M4A_EQUIVALENT_CONTENT_TYPES = frozenset(
    {
        "audio/m4a",
        "audio/mp4",
        "audio/x-m4a",
        "audio/aac",
        "application/octet-stream",
        "binary/octet-stream",
    }
)


class UploadSessionNotFoundError(RuntimeError):
    pass


class UploadSessionConflictError(RuntimeError):
    pass


class UploadChunkConflictError(RuntimeError):
    pass


class UploadChunkRangeError(RuntimeError):
    pass


class UploadChunkChecksumError(RuntimeError):
    pass


class UploadSessionIncompleteError(RuntimeError):
    pass


class UploadSourceVerificationError(RuntimeError):
    pass


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _text(value: Any) -> str:
    return str(value or "").strip()


def _normalized_content_type(value: str) -> str:
    normalized = _text(value).lower().split(";", 1)[0].strip()
    if not normalized:
        raise UploadSessionConflictError("content_type is required")
    return normalized


def _upload_content_types_match(*, received: str, expected: str) -> bool:
    normalized_received = _normalized_content_type(received)
    normalized_expected = _normalized_content_type(expected)
    if normalized_received == normalized_expected:
        return True
    return (
        normalized_expected == "audio/mp4"
        and normalized_received in _M4A_EQUIVALENT_CONTENT_TYPES
    )


def _validate_home_player_asset(
    media_asset: dict[str, Any],
    *,
    owner_user_id: str,
    require_pending_upload: bool = True,
) -> None:
    if _text(media_asset.get("purpose")).lower() != "home_player_audio":
        raise UploadSessionConflictError("media asset is not a Home Player audio asset")
    if _text(media_asset.get("media_type")).lower() != "audio":
        raise UploadSessionConflictError("media asset is not an audio asset")
    if (
        require_pending_upload
        and _text(media_asset.get("state")).lower() != "pending_upload"
    ):
        raise UploadSessionConflictError("media asset cannot receive upload bytes")
    asset_owner = _text(media_asset.get("owner_user_id"))
    if asset_owner and asset_owner != str(owner_user_id):
        raise UploadSessionConflictError(
            "media asset owner does not match upload owner"
        )


def _session_id(row: dict[str, Any]) -> str:
    return str(row["id"])


def _direct_storage_object_path(media_asset: dict[str, Any]) -> str:
    raw_path = _text(media_asset.get("original_object_path")).lstrip("/")
    if not raw_path:
        raw_path = media_paths.build_media_asset_source_object_path(
            str(media_asset["id"])
        )
    try:
        return media_paths.validate_new_upload_object_path(raw_path)
    except ValueError as exc:
        raise UploadSessionConflictError("media asset storage path is invalid") from exc


def _upload_observability_fields(
    *,
    media_asset: dict[str, Any] | None = None,
    session: dict[str, Any] | None = None,
    media_asset_id: str | None = None,
    upload_session_id: str | None = None,
    owner_user_id: str | None = None,
    upload_protocol: str | None = None,
) -> dict[str, Any]:
    asset_id = media_asset_id or (
        str(media_asset.get("id")) if media_asset is not None else None
    )
    fields: dict[str, Any] = {
        "media_asset_id": asset_id,
        "upload_session_id": upload_session_id,
        "owner_user_id": owner_user_id,
        "upload_protocol": upload_protocol,
    }
    if media_asset is not None:
        fields["asset_state"] = media_asset.get("state")
        fields["media_type"] = media_asset.get("media_type")
        fields["purpose"] = media_asset.get("purpose")
    if session is not None:
        fields.update(
            {
                "upload_session_id": str(session.get("id") or upload_session_id or ""),
                "media_asset_id": str(session.get("media_asset_id") or asset_id or ""),
                "owner_user_id": str(session.get("owner_user_id") or owner_user_id or ""),
                "upload_protocol": str(
                    session.get("upload_protocol") or upload_protocol or ""
                ),
                "session_state": session.get("state"),
                "storage_verification_state": session.get(
                    "storage_verification_state"
                ),
                "total_bytes": session.get("total_bytes"),
                "content_type": session.get("content_type"),
                "transport_expires_at": session.get("transport_expires_at"),
                "expires_at": session.get("expires_at"),
                "storage_target_sha256": upload_observability.storage_target_sha256(
                    bucket=str(session.get("storage_bucket") or ""),
                    object_path=str(session.get("storage_object_path") or ""),
                ),
            }
        )
    return fields


def _chunk_response(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "upload_session_id": row["upload_session_id"],
        "media_asset_id": row["media_asset_id"],
        "chunk_index": int(row["chunk_index"]),
        "byte_start": int(row["byte_start"]),
        "byte_end": int(row["byte_end"]),
        "size_bytes": int(row["size_bytes"]),
        "sha256": str(row["sha256"]),
        "received_bytes": int(row.get("received_bytes") or 0),
    }


def _status_response(
    *,
    session: dict[str, Any],
    media_asset: dict[str, Any],
    chunks: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "upload_session_id": session["id"],
        "media_asset_id": session["media_asset_id"],
        "owner_user_id": session["owner_user_id"],
        "state": session["state"],
        "asset_state": media_asset.get("state"),
        "total_bytes": int(session["total_bytes"]),
        "content_type": session["content_type"],
        "chunk_size": int(session["chunk_size"]),
        "expected_chunks": int(session["expected_chunks"]),
        "received_bytes": int(session["received_bytes"]),
        "expires_at": session["expires_at"],
        "chunks": [
            {
                "chunk_index": int(row["chunk_index"]),
                "byte_start": int(row["byte_start"]),
                "byte_end": int(row["byte_end"]),
                "size_bytes": int(row["size_bytes"]),
                "sha256": str(row["sha256"]),
            }
            for row in chunks
        ],
    }


async def create_home_player_upload_session(
    *,
    media_asset: dict[str, Any],
    owner_user_id: str,
    total_bytes: int,
    content_type: str,
    chunk_size: int = DEFAULT_HOME_PLAYER_CHUNK_SIZE,
    expires_at: datetime | None = None,
) -> dict[str, Any]:
    _validate_home_player_asset(
        media_asset,
        owner_user_id=owner_user_id,
        require_pending_upload=True,
    )
    normalized_total = int(total_bytes)
    if normalized_total <= 0:
        raise UploadSessionConflictError("total_bytes must be positive")
    max_bytes = max(1, int(settings.media_upload_max_audio_bytes))
    if normalized_total > max_bytes:
        raise UploadSessionConflictError("file is too large")

    normalized_chunk_size = max(1, int(chunk_size))
    expected_chunks = max(1, math.ceil(normalized_total / normalized_chunk_size))
    resolved_expires_at = expires_at or (
        _utc_now() + timedelta(seconds=DEFAULT_UPLOAD_SESSION_TTL_SECONDS)
    )
    upload_observability.log_event(
        upload_observability.EVENT_PROTOCOL_SELECTED,
        plane=upload_observability.PLANE_TRANSPORT,
        result="selected",
        fields=_upload_observability_fields(
            media_asset=media_asset,
            owner_user_id=owner_user_id,
            upload_protocol=UPLOAD_PROTOCOL_LEGACY_BACKEND_CHUNK_SPOOL,
        )
        | {
            "total_bytes": normalized_total,
            "content_type": _normalized_content_type(content_type),
        },
    )
    session = await upload_sessions_repo.create_upload_session(
        media_asset_id=str(media_asset["id"]),
        owner_user_id=str(owner_user_id),
        upload_protocol=UPLOAD_PROTOCOL_LEGACY_BACKEND_CHUNK_SPOOL,
        total_bytes=normalized_total,
        content_type=_normalized_content_type(content_type),
        chunk_size=normalized_chunk_size,
        expected_chunks=expected_chunks,
        expires_at=resolved_expires_at,
    )
    upload_observability.log_event(
        upload_observability.EVENT_UPLOAD_SESSION_CREATED,
        plane=upload_observability.PLANE_TRANSPORT,
        result="created",
        fields=_upload_observability_fields(media_asset=media_asset, session=session),
    )
    return session


async def create_home_player_direct_storage_upload_session(
    *,
    media_asset: dict[str, Any],
    owner_user_id: str,
    total_bytes: int,
    content_type: str,
    expires_at: datetime | None = None,
) -> dict[str, Any]:
    _validate_home_player_asset(
        media_asset,
        owner_user_id=owner_user_id,
        require_pending_upload=True,
    )
    normalized_total = int(total_bytes)
    if normalized_total <= 0:
        raise UploadSessionConflictError("total_bytes must be positive")
    max_bytes = max(1, int(settings.media_upload_max_audio_bytes))
    if normalized_total > max_bytes:
        raise UploadSessionConflictError("file is too large")

    normalized_content_type = _normalized_content_type(content_type)
    object_path = _direct_storage_object_path(media_asset)
    bucket = storage_service.canonical_upload_bucket_for_media_asset(media_asset)
    upload_observability.log_event(
        upload_observability.EVENT_PROTOCOL_SELECTED,
        plane=upload_observability.PLANE_TRANSPORT,
        result="selected",
        fields=_upload_observability_fields(
            media_asset=media_asset,
            owner_user_id=owner_user_id,
            upload_protocol=UPLOAD_PROTOCOL_SUPABASE_TUS_SIGNED,
        )
        | {
            "total_bytes": normalized_total,
            "content_type": normalized_content_type,
            "storage_target_sha256": upload_observability.storage_target_sha256(
                bucket=bucket,
                object_path=object_path,
            ),
        },
    )
    direct_storage = storage_service.get_storage_service(bucket)
    transport = await direct_storage.create_tus_signed_upload_transport(
        object_path,
        content_type=normalized_content_type,
        upsert=False,
    )
    upload_observability.log_event(
        upload_observability.EVENT_TUS_TRANSPORT_ISSUED,
        plane=upload_observability.PLANE_TRANSPORT,
        result="issued",
        fields=_upload_observability_fields(
            media_asset=media_asset,
            owner_user_id=owner_user_id,
            upload_protocol=UPLOAD_PROTOCOL_SUPABASE_TUS_SIGNED,
        )
        | {
            "total_bytes": normalized_total,
            "content_type": normalized_content_type,
            "transport_host": upload_observability.endpoint_host(transport.endpoint),
            "transport_expires_at": transport.expires_at,
            "storage_target_sha256": upload_observability.storage_target_sha256(
                bucket=transport.bucket,
                object_path=transport.path,
            ),
        },
    )
    resolved_expires_at = expires_at or (
        _utc_now() + timedelta(seconds=DEFAULT_UPLOAD_SESSION_TTL_SECONDS)
    )
    expected_chunks = max(
        1,
        math.ceil(normalized_total / DEFAULT_SUPABASE_TUS_CHUNK_SIZE),
    )
    session = await upload_sessions_repo.create_upload_session(
        media_asset_id=str(media_asset["id"]),
        owner_user_id=str(owner_user_id),
        upload_protocol=UPLOAD_PROTOCOL_SUPABASE_TUS_SIGNED,
        total_bytes=normalized_total,
        content_type=normalized_content_type,
        chunk_size=DEFAULT_SUPABASE_TUS_CHUNK_SIZE,
        expected_chunks=expected_chunks,
        storage_bucket=transport.bucket,
        storage_object_path=transport.path,
        transport_expires_at=transport.expires_at,
        storage_verification_state=upload_sessions_repo.STORAGE_VERIFICATION_PENDING,
        cleanup_state=upload_sessions_repo.CLEANUP_STATE_PENDING,
        expires_at=resolved_expires_at,
    )
    upload_observability.log_event(
        upload_observability.EVENT_UPLOAD_SESSION_CREATED,
        plane=upload_observability.PLANE_TRANSPORT,
        result="created",
        fields=_upload_observability_fields(media_asset=media_asset, session=session),
    )
    return {
        "session": session,
        "transport": {
            "transport_protocol": UPLOAD_PROTOCOL_SUPABASE_TUS_SIGNED,
            "upload_endpoint": transport.endpoint,
            "upload_method": "POST",
            "upload_headers": dict(transport.headers),
            "upload_metadata": dict(transport.metadata),
            "transport_expires_at": transport.expires_at,
        },
    }


async def _load_open_session(
    *,
    media_asset_id: str,
    upload_session_id: str,
    owner_user_id: str,
) -> dict[str, Any]:
    session = await upload_sessions_repo.get_upload_session_for_owner_media_asset(
        upload_session_id=upload_session_id,
        media_asset_id=media_asset_id,
        owner_user_id=owner_user_id,
    )
    if not session:
        raise UploadSessionNotFoundError("upload session was not found")
    if _text(session.get("state")).lower() != "open":
        raise UploadSessionConflictError("upload session is not open")
    if _aware(session["expires_at"]) <= _utc_now():
        raise UploadSessionConflictError("upload session has expired")
    return session


async def _load_session_for_finalize(
    *,
    media_asset_id: str,
    upload_session_id: str,
    owner_user_id: str,
) -> dict[str, Any]:
    session = await upload_sessions_repo.get_upload_session_for_owner_media_asset(
        upload_session_id=upload_session_id,
        media_asset_id=media_asset_id,
        owner_user_id=owner_user_id,
    )
    if not session:
        raise UploadSessionNotFoundError("upload session was not found")
    state = _text(session.get("state")).lower()
    if state not in {"open", "finalized"}:
        raise UploadSessionConflictError("upload session is not open")
    if state == "open" and _aware(session["expires_at"]) <= _utc_now():
        upload_observability.log_event(
            upload_observability.EVENT_EXPIRED_TRANSPORT,
            plane=upload_observability.PLANE_TRANSPORT,
            result="rejected",
            level=logging.WARNING,
            fields=_upload_observability_fields(session=session)
            | {"failure_kind": upload_observability.FAILURE_SESSION_EXPIRED},
        )
        raise UploadSessionConflictError("upload session has expired")
    return session


def _parse_content_range(
    value: str | None,
    *,
    chunk_index: int,
    content_length: int | None,
    session: dict[str, Any],
) -> tuple[int, int, int]:
    total_bytes = int(session["total_bytes"])
    chunk_size = int(session["chunk_size"])
    expected_chunks = int(session["expected_chunks"])
    normalized_chunk_index = int(chunk_index)
    if normalized_chunk_index < 0:
        raise UploadChunkRangeError("chunk index must be non-negative")
    if normalized_chunk_index >= expected_chunks:
        raise UploadChunkRangeError("chunk index exceeds expected chunk count")

    raw = _text(value)
    if raw:
        match = _CONTENT_RANGE_RE.match(raw)
        if not match:
            raise UploadChunkRangeError("invalid content range")
        byte_start = int(match.group(1))
        byte_end = int(match.group(2))
        declared_total = int(match.group(3))
    else:
        if content_length is None:
            raise UploadChunkRangeError("content length is required")
        byte_start = normalized_chunk_index * chunk_size
        byte_end = byte_start + int(content_length) - 1
        declared_total = total_bytes

    size_bytes = byte_end - byte_start + 1
    expected_start = normalized_chunk_index * chunk_size
    is_final_chunk = normalized_chunk_index == expected_chunks - 1
    expected_end = (
        total_bytes - 1 if is_final_chunk else expected_start + chunk_size - 1
    )
    if declared_total != total_bytes:
        raise UploadChunkRangeError("content range total does not match session total")
    if byte_start < 0 or byte_end < byte_start or size_bytes <= 0:
        raise UploadChunkRangeError("content range is invalid")
    if content_length is not None and size_bytes != int(content_length):
        raise UploadChunkRangeError("content range does not match content length")
    if byte_start != expected_start:
        raise UploadChunkRangeError("content range does not match chunk index")
    if byte_end != expected_end:
        raise UploadChunkRangeError("content range does not match expected chunk end")
    return byte_start, byte_end, size_bytes


def _same_chunk(existing: dict[str, Any], expected: dict[str, Any]) -> bool:
    return (
        int(existing["byte_start"]) == int(expected["byte_start"])
        and int(existing["byte_end"]) == int(expected["byte_end"])
        and int(existing["size_bytes"]) == int(expected["size_bytes"])
        and str(existing["sha256"]).lower() == str(expected["sha256"]).lower()
    )


async def _idempotent_chunk_response_or_raise(
    *,
    upload_session_id: str,
    media_asset_id: str,
    owner_user_id: str,
    chunk_index: int,
    expected: dict[str, Any],
) -> dict[str, Any]:
    existing = await upload_sessions_repo.get_upload_chunk(
        upload_session_id=upload_session_id,
        chunk_index=chunk_index,
    )
    if existing is None or not _same_chunk(existing, expected):
        raise UploadChunkConflictError("chunk already exists with different metadata")
    session = await _load_open_session(
        media_asset_id=media_asset_id,
        upload_session_id=upload_session_id,
        owner_user_id=owner_user_id,
    )
    row = dict(existing)
    row["received_bytes"] = session["received_bytes"]
    return _chunk_response(row)


async def receive_home_player_upload_chunk(
    *,
    media_asset_id: str,
    upload_session_id: str,
    owner_user_id: str,
    chunk_index: int,
    content: bytes | AsyncIterable[bytes],
    content_range: str | None = None,
    content_length: int | None = None,
    content_type: str | None = None,
    chunk_sha256: str | None = None,
) -> dict[str, Any]:
    session = await _load_open_session(
        media_asset_id=media_asset_id,
        upload_session_id=upload_session_id,
        owner_user_id=owner_user_id,
    )
    if content_type and not _upload_content_types_match(
        received=content_type,
        expected=str(session["content_type"]),
    ):
        raise UploadSessionConflictError("chunk content type does not match session")

    normalized_chunk_index = int(chunk_index)
    byte_start, byte_end, size_bytes = _parse_content_range(
        content_range,
        chunk_index=normalized_chunk_index,
        content_length=content_length,
        session=session,
    )
    expected_digest = _text(chunk_sha256).lower()
    if not re.fullmatch(r"[0-9a-f]{64}", expected_digest):
        raise UploadChunkChecksumError("chunk checksum is invalid")
    expected = {
        "byte_start": byte_start,
        "byte_end": byte_end,
        "size_bytes": size_bytes,
        "sha256": expected_digest,
    }

    existing = await upload_sessions_repo.get_upload_chunk(
        upload_session_id=upload_session_id,
        chunk_index=normalized_chunk_index,
    )
    if existing is not None:
        if _same_chunk(existing, expected):
            row = dict(existing)
            row["received_bytes"] = session["received_bytes"]
            return _chunk_response(row)
        raise UploadChunkConflictError("chunk already exists with different metadata")

    try:
        spool = await media_upload_spool.write_chunk(
            media_asset_id=media_asset_id,
            upload_session_id=upload_session_id,
            chunk_index=normalized_chunk_index,
            content=content,
            expected_sha256=expected_digest,
            expected_size_bytes=size_bytes,
        )
    except media_upload_spool.SpoolChecksumMismatchError as exc:
        raise UploadChunkChecksumError(str(exc)) from exc
    except media_upload_spool.SpoolSizeMismatchError as exc:
        raise UploadChunkRangeError(str(exc)) from exc
    except media_upload_spool.SpoolChunkConflictError as exc:
        raise UploadChunkConflictError(str(exc)) from exc

    try:
        created = await upload_sessions_repo.create_upload_chunk(
            upload_session_id=upload_session_id,
            media_asset_id=media_asset_id,
            chunk_index=normalized_chunk_index,
            byte_start=byte_start,
            byte_end=byte_end,
            size_bytes=size_bytes,
            sha256=str(spool["sha256"]),
            spool_object_path=str(spool["spool_object_path"]),
        )
    except upload_sessions_repo.UploadChunkAlreadyExistsError:
        return await _idempotent_chunk_response_or_raise(
            upload_session_id=upload_session_id,
            media_asset_id=media_asset_id,
            owner_user_id=owner_user_id,
            chunk_index=normalized_chunk_index,
            expected={
                "byte_start": byte_start,
                "byte_end": byte_end,
                "size_bytes": size_bytes,
                "sha256": str(spool["sha256"]),
            },
        )
    return _chunk_response(created)


async def get_home_player_upload_session_status(
    *,
    media_asset: dict[str, Any],
    media_asset_id: str,
    upload_session_id: str,
    owner_user_id: str,
) -> dict[str, Any]:
    _validate_home_player_asset(
        media_asset,
        owner_user_id=owner_user_id,
        require_pending_upload=False,
    )
    session = await upload_sessions_repo.get_upload_session_for_owner_media_asset(
        upload_session_id=upload_session_id,
        media_asset_id=media_asset_id,
        owner_user_id=owner_user_id,
    )
    if not session:
        raise UploadSessionNotFoundError("upload session was not found")
    chunks = await upload_sessions_repo.list_upload_chunks(
        upload_session_id=upload_session_id,
    )
    return _status_response(session=session, media_asset=media_asset, chunks=chunks)


def _validate_complete_chunks(
    *,
    session: dict[str, Any],
    chunks: list[dict[str, Any]],
) -> None:
    expected_chunks = int(session["expected_chunks"])
    total_bytes = int(session["total_bytes"])
    if len(chunks) != expected_chunks:
        raise UploadSessionIncompleteError("upload session is missing chunks")
    expected_start = 0
    for expected_index, row in enumerate(chunks):
        if int(row["chunk_index"]) != expected_index:
            raise UploadSessionIncompleteError("upload chunks are not contiguous")
        if int(row["byte_start"]) != expected_start:
            raise UploadSessionIncompleteError(
                "upload chunk byte ranges are not contiguous"
            )
        byte_end = int(row["byte_end"])
        if byte_end < expected_start:
            raise UploadSessionIncompleteError("upload chunk byte range is invalid")
        expected_start = byte_end + 1
    if expected_start != total_bytes:
        raise UploadSessionIncompleteError("upload chunks do not match total bytes")


async def _verify_source_object(*, bucket: str, object_path: str) -> None:
    existence, table_available = await storage_objects.fetch_storage_object_existence(
        [(bucket, object_path)]
    )
    if table_available:
        if not existence.get((bucket, object_path), False):
            raise UploadSourceVerificationError("uploaded source object is missing")
        return
    try:
        service = storage_service.get_storage_service(bucket)
        await service.get_presigned_url(object_path, ttl=60, download=False)
    except storage_service.StorageObjectNotFoundError as exc:
        raise UploadSourceVerificationError(
            "uploaded source object is missing"
        ) from exc
    except storage_service.StorageServiceError as exc:
        raise UploadSourceVerificationError(
            "uploaded source object cannot be verified"
        ) from exc


async def verify_home_player_direct_storage_source_object(
    *,
    session: dict[str, Any],
) -> storage_service.StorageObjectMetadata:
    if _text(session.get("upload_protocol")) != UPLOAD_PROTOCOL_SUPABASE_TUS_SIGNED:
        raise UploadSessionConflictError("upload session is not direct storage")
    bucket = _text(session.get("storage_bucket"))
    object_path = _text(session.get("storage_object_path")).lstrip("/")
    if not bucket or not object_path:
        upload_observability.log_event(
            upload_observability.EVENT_STORAGE_VERIFICATION_FAILED,
            plane=upload_observability.PLANE_STORAGE_VERIFICATION,
            result="failed",
            level=logging.WARNING,
            fields=_upload_observability_fields(session=session)
            | {
                "failure_kind": upload_observability.FAILURE_STORAGE_TARGET_MISSING,
            },
        )
        raise UploadSourceVerificationError("direct storage target is missing")
    try:
        metadata = await storage_service.get_storage_service(bucket).inspect_object(
            object_path,
            ttl=60,
        )
    except storage_service.StorageObjectNotFoundError as exc:
        upload_observability.log_event(
            upload_observability.EVENT_STORAGE_VERIFICATION_FAILED,
            plane=upload_observability.PLANE_STORAGE_VERIFICATION,
            result="failed",
            level=logging.WARNING,
            fields=_upload_observability_fields(session=session)
            | {
                "failure_kind": upload_observability.FAILURE_STORAGE_OBJECT_MISSING,
            },
        )
        raise UploadSourceVerificationError(
            "uploaded source object is missing"
        ) from exc
    except storage_service.StorageServiceError as exc:
        upload_observability.log_event(
            upload_observability.EVENT_STORAGE_VERIFICATION_FAILED,
            plane=upload_observability.PLANE_STORAGE_VERIFICATION,
            result="failed",
            level=logging.WARNING,
            fields=_upload_observability_fields(session=session)
            | {
                "failure_kind": upload_observability.FAILURE_STORAGE_UNVERIFIED,
            },
        )
        raise UploadSourceVerificationError(
            "uploaded source object cannot be verified"
        ) from exc

    expected_size = int(session["total_bytes"])
    if metadata.size_bytes is None or int(metadata.size_bytes) != expected_size:
        upload_observability.log_event(
            upload_observability.EVENT_STORAGE_VERIFICATION_FAILED,
            plane=upload_observability.PLANE_STORAGE_VERIFICATION,
            result="failed",
            level=logging.WARNING,
            fields=_upload_observability_fields(session=session)
            | {
                "failure_kind": upload_observability.FAILURE_STORAGE_SIZE_MISMATCH,
                "expected_size_bytes": expected_size,
                "actual_size_bytes": metadata.size_bytes,
            },
        )
        raise UploadSourceVerificationError("uploaded source object size is invalid")
    expected_content_type = str(session["content_type"])
    if metadata.content_type and not _upload_content_types_match(
        received=metadata.content_type,
        expected=expected_content_type,
    ):
        upload_observability.log_event(
            upload_observability.EVENT_STORAGE_VERIFICATION_FAILED,
            plane=upload_observability.PLANE_STORAGE_VERIFICATION,
            result="failed",
            level=logging.WARNING,
            fields=_upload_observability_fields(session=session)
            | {
                "failure_kind": (
                    upload_observability.FAILURE_STORAGE_CONTENT_TYPE_MISMATCH
                ),
                "expected_content_type": expected_content_type,
                "actual_content_type": metadata.content_type,
            },
        )
        raise UploadSourceVerificationError(
            "uploaded source object content type is invalid"
        )
    upload_observability.log_event(
        upload_observability.EVENT_STORAGE_VERIFICATION_PASSED,
        plane=upload_observability.PLANE_STORAGE_VERIFICATION,
        result="passed",
        fields=_upload_observability_fields(session=session)
        | {
            "expected_size_bytes": expected_size,
            "actual_size_bytes": metadata.size_bytes,
            "expected_content_type": expected_content_type,
            "actual_content_type": metadata.content_type,
        },
    )
    return metadata


async def finalize_home_player_upload_session(
    *,
    media_asset: dict[str, Any],
    media_asset_id: str,
    upload_session_id: str,
    owner_user_id: str,
) -> dict[str, Any]:
    _validate_home_player_asset(
        media_asset,
        owner_user_id=owner_user_id,
        require_pending_upload=False,
    )
    session = await _load_session_for_finalize(
        media_asset_id=media_asset_id,
        upload_session_id=upload_session_id,
        owner_user_id=owner_user_id,
    )
    upload_protocol = _text(session.get("upload_protocol"))
    asset_state = _text(media_asset.get("state")).lower()
    session_state = _text(session.get("state")).lower()
    upload_observability.log_event(
        upload_observability.EVENT_FINALIZE_REQUESTED,
        plane=upload_observability.PLANE_TRANSPORT,
        result="requested",
        fields=_upload_observability_fields(media_asset=media_asset, session=session),
    )
    if upload_protocol == UPLOAD_PROTOCOL_SUPABASE_TUS_SIGNED:
        transport_expires_at = session.get("transport_expires_at")
        if (
            transport_expires_at is not None
            and _aware(transport_expires_at) <= _utc_now()
        ):
            upload_observability.log_event(
                upload_observability.EVENT_EXPIRED_TRANSPORT,
                plane=upload_observability.PLANE_TRANSPORT,
                result="observed",
                level=logging.WARNING,
                fields=_upload_observability_fields(
                    media_asset=media_asset,
                    session=session,
                )
                | {"failure_kind": upload_observability.FAILURE_TRANSPORT_EXPIRED},
            )
        if session_state == "finalized":
            if asset_state == "pending_upload":
                raise UploadSessionConflictError(
                    "direct storage upload session finalized before media asset"
                )
            upload_observability.log_event(
                upload_observability.EVENT_DUPLICATE_FINALIZE,
                plane=upload_observability.PLANE_MEDIA_ASSET_UPLOAD,
                result="idempotent",
                fields=_upload_observability_fields(
                    media_asset=media_asset,
                    session=session,
                ),
            )
            return {
                "upload_session_id": session["id"],
                "media_asset_id": media_asset_id,
                "asset_state": media_asset.get("state"),
                "upload_flow": UPLOAD_PROTOCOL_SUPABASE_TUS_SIGNED,
                "emit_upload_completed_event": False,
            }
        if asset_state != "pending_upload":
            if _text(session.get("storage_verification_state")) == (
                upload_sessions_repo.STORAGE_VERIFICATION_VERIFIED
            ):
                finalized = await upload_sessions_repo.mark_upload_session_finalized(
                    upload_session_id=upload_session_id,
                    media_asset_id=media_asset_id,
                    owner_user_id=owner_user_id,
                )
                if not finalized:
                    raise UploadSessionConflictError(
                        "upload session cannot be finalized"
                    )
                upload_observability.log_event(
                    upload_observability.EVENT_SESSION_FINALIZED,
                    plane=upload_observability.PLANE_MEDIA_ASSET_UPLOAD,
                    result="finalized",
                    fields=_upload_observability_fields(
                        media_asset=media_asset,
                        session=finalized,
                    ),
                )
                return {
                    "upload_session_id": finalized["id"],
                    "media_asset_id": media_asset_id,
                    "asset_state": media_asset.get("state"),
                    "upload_flow": UPLOAD_PROTOCOL_SUPABASE_TUS_SIGNED,
                }
            raise UploadSessionConflictError("media asset cannot be finalized")
        await verify_home_player_direct_storage_source_object(session=session)
        verified = (
            await upload_sessions_repo.mark_direct_storage_upload_session_verified(
                upload_session_id=upload_session_id,
                media_asset_id=media_asset_id,
                owner_user_id=owner_user_id,
            )
        )
        if not verified:
            raise UploadSessionConflictError(
                "direct storage upload session cannot be verified"
            )
        updated = await media_assets_repo.mark_lesson_media_pipeline_asset_uploaded(
            media_id=media_asset_id,
        )
        if not updated:
            raise UploadSessionConflictError("media asset cannot be marked uploaded")
        upload_observability.log_event(
            upload_observability.EVENT_ASSET_MARKED_UPLOADED,
            plane=upload_observability.PLANE_MEDIA_ASSET_UPLOAD,
            result="uploaded",
            fields=_upload_observability_fields(
                media_asset=updated,
                session=verified,
            ),
        )
        finalized = await upload_sessions_repo.mark_upload_session_finalized(
            upload_session_id=upload_session_id,
            media_asset_id=media_asset_id,
            owner_user_id=owner_user_id,
        )
        if not finalized:
            raise UploadSessionConflictError("upload session cannot be finalized")
        upload_observability.log_event(
            upload_observability.EVENT_SESSION_FINALIZED,
            plane=upload_observability.PLANE_MEDIA_ASSET_UPLOAD,
            result="finalized",
            fields=_upload_observability_fields(media_asset=updated, session=finalized),
        )
        return {
            "upload_session_id": finalized["id"],
            "media_asset_id": media_asset_id,
            "asset_state": updated["state"],
            "upload_flow": UPLOAD_PROTOCOL_SUPABASE_TUS_SIGNED,
        }

    if session_state != "open":
        raise UploadSessionConflictError("upload session is not open")
    if asset_state != "pending_upload":
        raise UploadSessionConflictError("media asset cannot receive upload bytes")
    chunks = await upload_sessions_repo.list_upload_chunks(
        upload_session_id=upload_session_id,
    )
    _validate_complete_chunks(session=session, chunks=chunks)

    object_path = _text(media_asset.get("original_object_path")).lstrip("/")
    if not object_path:
        raise UploadSourceVerificationError("media asset source path is missing")
    bucket = settings.media_source_bucket
    await media_upload_spool.reconstruct_source_object(
        media_asset_id=media_asset_id,
        upload_session_id=upload_session_id,
        chunks=chunks,
        destination_object_path=object_path,
        content_type=str(session["content_type"]),
        total_bytes=int(session["total_bytes"]),
        bucket=bucket,
    )
    await _verify_source_object(bucket=bucket, object_path=object_path)

    updated = await media_assets_repo.mark_lesson_media_pipeline_asset_uploaded(
        media_id=media_asset_id,
    )
    if not updated:
        raise UploadSessionConflictError("media asset cannot be marked uploaded")
    upload_observability.log_event(
        upload_observability.EVENT_ASSET_MARKED_UPLOADED,
        plane=upload_observability.PLANE_MEDIA_ASSET_UPLOAD,
        result="uploaded",
        fields=_upload_observability_fields(media_asset=updated, session=session),
    )
    finalized = await upload_sessions_repo.mark_upload_session_finalized(
        upload_session_id=upload_session_id,
        media_asset_id=media_asset_id,
        owner_user_id=owner_user_id,
    )
    if not finalized:
        raise UploadSessionConflictError("upload session cannot be finalized")
    upload_observability.log_event(
        upload_observability.EVENT_SESSION_FINALIZED,
        plane=upload_observability.PLANE_MEDIA_ASSET_UPLOAD,
        result="finalized",
        fields=_upload_observability_fields(media_asset=updated, session=finalized),
    )
    await media_upload_spool.delete_session_spool(
        media_asset_id=media_asset_id,
        upload_session_id=upload_session_id,
    )
    return {
        "upload_session_id": finalized["id"],
        "media_asset_id": media_asset_id,
        "asset_state": updated["state"],
        "upload_flow": UPLOAD_PROTOCOL_LEGACY_BACKEND_CHUNK_SPOOL,
    }


async def finalize_active_home_player_upload_session(
    *,
    media_asset: dict[str, Any],
    media_asset_id: str,
    owner_user_id: str,
) -> dict[str, Any]:
    _validate_home_player_asset(
        media_asset,
        owner_user_id=owner_user_id,
        require_pending_upload=True,
    )
    session = (
        await upload_sessions_repo.get_active_upload_session_for_owner_media_asset(
            media_asset_id=media_asset_id,
            owner_user_id=owner_user_id,
        )
    )
    if not session:
        raise UploadSessionNotFoundError("active upload session was not found")
    return await finalize_home_player_upload_session(
        media_asset=media_asset,
        media_asset_id=media_asset_id,
        upload_session_id=str(session["id"]),
        owner_user_id=owner_user_id,
    )


async def cleanup_abandoned_upload_sessions() -> int:
    now_at = _utc_now()
    direct_storage_count = (
        await upload_sessions_repo.count_abandoned_direct_storage_upload_sessions(
            now_at=now_at,
        )
    )
    upload_observability.log_event(
        upload_observability.EVENT_ABANDONED_DIRECT_STORAGE_SESSION_COUNT,
        plane=upload_observability.PLANE_STORAGE_VERIFICATION,
        result="observed",
        fields={
            "upload_protocol": UPLOAD_PROTOCOL_SUPABASE_TUS_SIGNED,
            "abandoned_session_count": direct_storage_count,
        },
    )
    return await upload_sessions_repo.expire_abandoned_upload_sessions(now_at=now_at)
