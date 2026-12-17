from __future__ import annotations

from datetime import datetime
from typing import Any

from psycopg import errors
from psycopg.rows import dict_row

from ..db import pool


UPLOAD_PROTOCOL_LEGACY_BACKEND_CHUNK_SPOOL = "legacy_backend_chunk_spool"
UPLOAD_PROTOCOL_SUPABASE_TUS_SIGNED = "supabase_tus_signed"
ALLOWED_UPLOAD_PROTOCOLS = frozenset(
    {
        UPLOAD_PROTOCOL_LEGACY_BACKEND_CHUNK_SPOOL,
        UPLOAD_PROTOCOL_SUPABASE_TUS_SIGNED,
    }
)

STORAGE_VERIFICATION_NOT_APPLICABLE = "not_applicable"
STORAGE_VERIFICATION_PENDING = "pending"
STORAGE_VERIFICATION_VERIFIED = "verified"
STORAGE_VERIFICATION_FAILED = "failed"
ALLOWED_STORAGE_VERIFICATION_STATES = frozenset(
    {
        STORAGE_VERIFICATION_NOT_APPLICABLE,
        STORAGE_VERIFICATION_PENDING,
        STORAGE_VERIFICATION_VERIFIED,
        STORAGE_VERIFICATION_FAILED,
    }
)

CLEANUP_STATE_NOT_APPLICABLE = "not_applicable"
CLEANUP_STATE_PENDING = "pending"
CLEANUP_STATE_COMPLETED = "completed"
CLEANUP_STATE_FAILED = "failed"
ALLOWED_CLEANUP_STATES = frozenset(
    {
        CLEANUP_STATE_NOT_APPLICABLE,
        CLEANUP_STATE_PENDING,
        CLEANUP_STATE_COMPLETED,
        CLEANUP_STATE_FAILED,
    }
)


class UploadChunkAlreadyExistsError(RuntimeError):
    """Raised when a chunk insert races an existing session chunk."""


class UploadSessionProtocolError(ValueError):
    """Raised when upload-session protocol metadata is not representable."""


_SESSION_COLUMNS = """
    id,
    media_asset_id,
    owner_user_id,
    state,
    upload_protocol,
    total_bytes,
    content_type,
    chunk_size,
    expected_chunks,
    received_bytes,
    storage_bucket,
    storage_object_path,
    transport_expires_at,
    storage_verification_state,
    storage_verified_at,
    cleanup_state,
    expires_at,
    finalized_at,
    created_at,
    updated_at
"""

_CHUNK_COLUMNS = """
    id,
    upload_session_id,
    media_asset_id,
    chunk_index,
    byte_start,
    byte_end,
    size_bytes,
    sha256,
    spool_object_path,
    created_at
"""


def _row(value: Any) -> dict[str, Any] | None:
    return dict(value) if value is not None else None


def normalize_upload_protocol(value: str | None) -> str:
    normalized = str(value or UPLOAD_PROTOCOL_LEGACY_BACKEND_CHUNK_SPOOL).strip()
    if normalized not in ALLOWED_UPLOAD_PROTOCOLS:
        raise UploadSessionProtocolError("unsupported upload protocol")
    return normalized


def _normalize_storage_verification_state(
    value: str | None,
    *,
    upload_protocol: str,
) -> str:
    default = (
        STORAGE_VERIFICATION_PENDING
        if upload_protocol == UPLOAD_PROTOCOL_SUPABASE_TUS_SIGNED
        else STORAGE_VERIFICATION_NOT_APPLICABLE
    )
    normalized = str(value or default).strip()
    if normalized not in ALLOWED_STORAGE_VERIFICATION_STATES:
        raise UploadSessionProtocolError("unsupported storage verification state")
    return normalized


def _normalize_cleanup_state(value: str | None, *, upload_protocol: str) -> str:
    default = (
        CLEANUP_STATE_PENDING
        if upload_protocol == UPLOAD_PROTOCOL_SUPABASE_TUS_SIGNED
        else CLEANUP_STATE_NOT_APPLICABLE
    )
    normalized = str(value or default).strip()
    if normalized not in ALLOWED_CLEANUP_STATES:
        raise UploadSessionProtocolError("unsupported upload cleanup state")
    return normalized


def _normalize_optional_text(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized or None


def _validate_upload_protocol_metadata(
    *,
    upload_protocol: str,
    storage_bucket: str | None,
    storage_object_path: str | None,
    transport_expires_at: datetime | None,
    storage_verification_state: str,
    storage_verified_at: datetime | None,
    cleanup_state: str,
) -> None:
    if upload_protocol == UPLOAD_PROTOCOL_LEGACY_BACKEND_CHUNK_SPOOL:
        if storage_bucket or storage_object_path or transport_expires_at:
            raise UploadSessionProtocolError(
                "legacy upload sessions must not carry storage transport metadata"
            )
        if storage_verification_state != STORAGE_VERIFICATION_NOT_APPLICABLE:
            raise UploadSessionProtocolError(
                "legacy upload sessions must not carry storage verification state"
            )
        if storage_verified_at is not None:
            raise UploadSessionProtocolError(
                "legacy upload sessions must not carry storage verification time"
            )
        if cleanup_state != CLEANUP_STATE_NOT_APPLICABLE:
            raise UploadSessionProtocolError(
                "legacy upload sessions must not carry direct-storage cleanup state"
            )
        return

    if upload_protocol == UPLOAD_PROTOCOL_SUPABASE_TUS_SIGNED:
        if (
            not storage_bucket
            or not storage_object_path
            or transport_expires_at is None
        ):
            raise UploadSessionProtocolError(
                "direct storage upload sessions require durable storage metadata"
            )
        if storage_verification_state == STORAGE_VERIFICATION_NOT_APPLICABLE:
            raise UploadSessionProtocolError(
                "direct storage upload sessions require storage verification state"
            )
        if (
            storage_verification_state == STORAGE_VERIFICATION_VERIFIED
            and storage_verified_at is None
        ):
            raise UploadSessionProtocolError(
                "verified storage upload sessions require storage_verified_at"
            )
        if (
            storage_verification_state != STORAGE_VERIFICATION_VERIFIED
            and storage_verified_at is not None
        ):
            raise UploadSessionProtocolError(
                "unverified storage upload sessions must not carry storage_verified_at"
            )
        if cleanup_state == CLEANUP_STATE_NOT_APPLICABLE:
            raise UploadSessionProtocolError(
                "direct storage upload sessions require cleanup state"
            )


async def create_upload_session(
    *,
    media_asset_id: str,
    owner_user_id: str,
    total_bytes: int,
    content_type: str,
    chunk_size: int,
    expected_chunks: int,
    expires_at: datetime,
    upload_protocol: str = UPLOAD_PROTOCOL_LEGACY_BACKEND_CHUNK_SPOOL,
    storage_bucket: str | None = None,
    storage_object_path: str | None = None,
    transport_expires_at: datetime | None = None,
    storage_verification_state: str | None = None,
    storage_verified_at: datetime | None = None,
    cleanup_state: str | None = None,
) -> dict[str, Any]:
    normalized_protocol = normalize_upload_protocol(upload_protocol)
    normalized_storage_bucket = _normalize_optional_text(storage_bucket)
    normalized_storage_object_path = _normalize_optional_text(storage_object_path)
    normalized_storage_verification_state = _normalize_storage_verification_state(
        storage_verification_state,
        upload_protocol=normalized_protocol,
    )
    normalized_cleanup_state = _normalize_cleanup_state(
        cleanup_state,
        upload_protocol=normalized_protocol,
    )
    _validate_upload_protocol_metadata(
        upload_protocol=normalized_protocol,
        storage_bucket=normalized_storage_bucket,
        storage_object_path=normalized_storage_object_path,
        transport_expires_at=transport_expires_at,
        storage_verification_state=normalized_storage_verification_state,
        storage_verified_at=storage_verified_at,
        cleanup_state=normalized_cleanup_state,
    )
    query = f"""
        insert into app.media_upload_sessions (
            media_asset_id,
            owner_user_id,
            upload_protocol,
            total_bytes,
            content_type,
            chunk_size,
            expected_chunks,
            storage_bucket,
            storage_object_path,
            transport_expires_at,
            storage_verification_state,
            storage_verified_at,
            cleanup_state,
            expires_at
        )
        values (
            %s::uuid,
            %s::uuid,
            %s,
            %s,
            %s,
            %s,
            %s,
            %s,
            %s,
            %s,
            %s,
            %s,
            %s,
            %s
        )
        returning {_SESSION_COLUMNS}
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (
                    media_asset_id,
                    owner_user_id,
                    normalized_protocol,
                    total_bytes,
                    content_type,
                    chunk_size,
                    expected_chunks,
                    normalized_storage_bucket,
                    normalized_storage_object_path,
                    transport_expires_at,
                    normalized_storage_verification_state,
                    storage_verified_at,
                    normalized_cleanup_state,
                    expires_at,
                ),
            )
            row = await cur.fetchone()
            await conn.commit()
    if row is None:
        raise RuntimeError("created media upload session was not returned")
    return dict(row)


async def get_upload_session_for_owner_media_asset(
    *,
    upload_session_id: str,
    media_asset_id: str,
    owner_user_id: str,
) -> dict[str, Any] | None:
    query = f"""
        select {_SESSION_COLUMNS}
          from app.media_upload_sessions
         where id = %s::uuid
           and media_asset_id = %s::uuid
           and owner_user_id = %s::uuid
         limit 1
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (upload_session_id, media_asset_id, owner_user_id))
            row = await cur.fetchone()
    return _row(row)


async def get_active_upload_session_for_owner_media_asset(
    *,
    media_asset_id: str,
    owner_user_id: str,
) -> dict[str, Any] | None:
    query = f"""
        select {_SESSION_COLUMNS}
          from app.media_upload_sessions
         where media_asset_id = %s::uuid
           and owner_user_id = %s::uuid
           and state = 'open'
           and expires_at > now()
         order by created_at desc
         limit 1
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (media_asset_id, owner_user_id))
            row = await cur.fetchone()
    return _row(row)


async def get_upload_chunk(
    *,
    upload_session_id: str,
    chunk_index: int,
) -> dict[str, Any] | None:
    query = f"""
        select {_CHUNK_COLUMNS}
          from app.media_upload_chunks
         where upload_session_id = %s::uuid
           and chunk_index = %s
         limit 1
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (upload_session_id, chunk_index))
            row = await cur.fetchone()
    return _row(row)


async def create_upload_chunk(
    *,
    upload_session_id: str,
    media_asset_id: str,
    chunk_index: int,
    byte_start: int,
    byte_end: int,
    size_bytes: int,
    sha256: str,
    spool_object_path: str,
) -> dict[str, Any]:
    insert_query = f"""
        insert into app.media_upload_chunks (
            upload_session_id,
            media_asset_id,
            chunk_index,
            byte_start,
            byte_end,
            size_bytes,
            sha256,
            spool_object_path
        )
        values (
            %s::uuid,
            %s::uuid,
            %s,
            %s,
            %s,
            %s,
            %s,
            %s
        )
        returning {_CHUNK_COLUMNS}
    """
    update_query = f"""
        update app.media_upload_sessions
           set received_bytes = received_bytes + %s,
               updated_at = now()
         where id = %s::uuid
           and media_asset_id = %s::uuid
        returning {_SESSION_COLUMNS}
    """
    try:
        async with pool.connection() as conn:  # type: ignore[attr-defined]
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    insert_query,
                    (
                        upload_session_id,
                        media_asset_id,
                        chunk_index,
                        byte_start,
                        byte_end,
                        size_bytes,
                        sha256,
                        spool_object_path,
                    ),
                )
                chunk = await cur.fetchone()
                await cur.execute(
                    update_query,
                    (size_bytes, upload_session_id, media_asset_id),
                )
                session = await cur.fetchone()
                await conn.commit()
    except errors.UniqueViolation as exc:
        raise UploadChunkAlreadyExistsError(str(exc)) from exc

    if chunk is None or session is None:
        raise RuntimeError("created media upload chunk was not returned")
    result = dict(chunk)
    result["received_bytes"] = session["received_bytes"]
    return result


async def list_upload_chunks(*, upload_session_id: str) -> list[dict[str, Any]]:
    query = f"""
        select {_CHUNK_COLUMNS}
          from app.media_upload_chunks
         where upload_session_id = %s::uuid
         order by chunk_index asc
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (upload_session_id,))
            rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def mark_upload_session_finalized(
    *,
    upload_session_id: str,
    media_asset_id: str,
    owner_user_id: str,
) -> dict[str, Any] | None:
    query = f"""
        update app.media_upload_sessions
           set state = 'finalized',
               finalized_at = coalesce(finalized_at, now()),
               updated_at = now()
         where id = %s::uuid
           and media_asset_id = %s::uuid
           and owner_user_id = %s::uuid
           and state in ('open', 'finalized')
        returning {_SESSION_COLUMNS}
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (upload_session_id, media_asset_id, owner_user_id))
            row = await cur.fetchone()
            await conn.commit()
    return _row(row)


async def mark_direct_storage_upload_session_verified(
    *,
    upload_session_id: str,
    media_asset_id: str,
    owner_user_id: str,
    verified_at: datetime | None = None,
) -> dict[str, Any] | None:
    timestamp_clause = "%s" if verified_at is not None else "now()"
    query = f"""
        update app.media_upload_sessions
           set storage_verification_state = %s,
               storage_verified_at = {timestamp_clause},
               updated_at = now()
         where id = %s::uuid
           and media_asset_id = %s::uuid
           and owner_user_id = %s::uuid
           and upload_protocol = %s
        returning {_SESSION_COLUMNS}
    """
    params: tuple[Any, ...]
    if verified_at is not None:
        params = (
            STORAGE_VERIFICATION_VERIFIED,
            verified_at,
            upload_session_id,
            media_asset_id,
            owner_user_id,
            UPLOAD_PROTOCOL_SUPABASE_TUS_SIGNED,
        )
    else:
        params = (
            STORAGE_VERIFICATION_VERIFIED,
            upload_session_id,
            media_asset_id,
            owner_user_id,
            UPLOAD_PROTOCOL_SUPABASE_TUS_SIGNED,
        )
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            row = await cur.fetchone()
            await conn.commit()
    return _row(row)


async def expire_abandoned_upload_sessions(*, now_at: datetime | None = None) -> int:
    timestamp_clause = "%s" if now_at is not None else "now()"
    query = f"""
        update app.media_upload_sessions
           set state = 'expired',
               updated_at = now()
         where state = 'open'
           and expires_at < {timestamp_clause}
    """
    params: tuple[Any, ...] = (now_at,) if now_at is not None else ()
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            count = int(cur.rowcount or 0)
            await conn.commit()
    return count


async def count_abandoned_direct_storage_upload_sessions(
    *,
    now_at: datetime | None = None,
) -> int:
    timestamp_clause = "%s" if now_at is not None else "now()"
    query = f"""
        select count(*) as count
          from app.media_upload_sessions
         where state = 'open'
           and upload_protocol = %s
           and expires_at < {timestamp_clause}
    """
    params: tuple[Any, ...] = (
        (UPLOAD_PROTOCOL_SUPABASE_TUS_SIGNED, now_at)
        if now_at is not None
        else (UPLOAD_PROTOCOL_SUPABASE_TUS_SIGNED,)
    )
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, params)
            row = await cur.fetchone()
    return int((row or {}).get("count") or 0)
