"""Media-owned private PDF upload/read adapter for C3-MAT.

The caller owns the actor/family transaction. These operations never commit it,
publish requirements, or declare an uploaded asset ready. Existing Media spool,
storage and worker transitions remain the transport/readiness owners.
"""

from __future__ import annotations

import hashlib
import logging
from contextlib import contextmanager
from contextvars import ContextVar
from io import BytesIO
from pathlib import Path
import tempfile
from uuid import uuid4

import httpx
from psycopg.rows import dict_row
from pypdf import PdfReader

from ..config import settings
from ..repositories import media_assets
from ..utils import media_paths
from . import media_upload_spool, storage_service
from .media_upload_sessions import DEFAULT_UPLOAD_SESSION_TTL_SECONDS

# A transport/memory bound, not a course, page or practice quota.
PRACTICE_PDF_MAX_BYTES = min(int(settings.lesson_media_max_bytes), 50 * 1024 * 1024)
_PRIVATE_TRANSPORT = ContextVar("practice_pdf_private_transport", default=False)


class _PrivateTransportLogFilter(logging.Filter):
    def filter(self, record):
        # httpx's INFO request line includes the signed URL. Suppression follows
        # this async context only; concurrent unrelated requests keep their logs.
        return not (
            _PRIVATE_TRANSPORT.get()
            and (
                record.name == "httpx"
                or record.name.startswith("httpx.")
                or record.name == "httpcore"
                or record.name.startswith("httpcore.")
            )
        )


@contextmanager
def _private_transport_logs():
    names = {"httpx", "httpcore"} | {
        name
        for name in logging.Logger.manager.loggerDict
        if name.startswith(("httpx.", "httpcore."))
    }
    for name in names:
        logger = logging.getLogger(name)
        if not any(
            isinstance(item, _PrivateTransportLogFilter) for item in logger.filters
        ):
            logger.addFilter(_PrivateTransportLogFilter())
    # Logger filters are not inherited by children. Root handlers also filter
    # newly created transport loggers, preserving other records and contexts.
    for handler in logging.getLogger().handlers:
        if not any(
            isinstance(item, _PrivateTransportLogFilter) for item in handler.filters
        ):
            handler.addFilter(_PrivateTransportLogFilter())
    token = _PRIVATE_TRANSPORT.set(True)
    try:
        yield
    finally:
        _PRIVATE_TRANSPORT.reset(token)


def verified_pdf_identity(content: bytes) -> str:
    if not isinstance(content, bytes) or not 0 < len(content) <= PRACTICE_PDF_MAX_BYTES:
        raise ValueError("practice_material_pdf_invalid")
    try:
        if not content.startswith(b"%PDF-"):
            raise ValueError()
        reader = PdfReader(BytesIO(content), strict=True)
        if reader.is_encrypted or len(reader.pages) == 0:
            raise ValueError()
        # Resolve every page node, not just a claimed MIME or file extension.
        for page in reader.pages:
            if page.get("/Type") != "/Page" or len(page.mediabox) != 4:
                raise ValueError()
    except Exception:
        raise ValueError("practice_material_pdf_invalid") from None
    return hashlib.sha256(content).hexdigest()


async def _one(conn, sql, params=()):
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(sql, params)
        return await cur.fetchone()


async def _locked(conn, asset, session=None):
    row = await _one(
        conn, "select id from app.media_assets where id=%s for update", (asset["id"],)
    )
    if not row:
        raise ValueError("practice_material_unavailable")
    actual = await media_assets.get_media_asset(str(asset["id"]), conn=conn)
    if (
        not actual
        or actual["media_type"] != "document"
        or actual["purpose"] not in {"practice_material", "lesson_media"}
    ):
        raise ValueError("practice_material_unavailable")
    if session is None:
        return actual, None
    current = await _one(
        conn,
        """select *,clock_timestamp()>=expires_at as expired
        from app.media_upload_sessions where id=%s and media_asset_id=%s and owner_user_id=%s for update""",
        (session["id"], actual["id"], actual["owner_user_id"]),
    )
    if (
        not current
        or actual["purpose"] != "practice_material"
        or current["content_type"] != "application/pdf"
    ):
        raise ValueError("practice_material_upload_invalid")
    return actual, current


async def create_practice_material_upload(
    *, conn, owner_user_id, filename, total_bytes
):
    if type(total_bytes) is not int or not 0 < total_bytes <= PRACTICE_PDF_MAX_BYTES:
        raise ValueError("practice_material_upload_size_invalid")
    if (
        not isinstance(filename, str)
        or not filename.strip()
        or not filename.lower().endswith(".pdf")
    ):
        raise ValueError("practice_material_upload_invalid")
    media_id = str(uuid4())
    asset = await media_assets.create_media_asset(
        media_asset_id=media_id,
        media_type="document",
        purpose="practice_material",
        original_object_path=media_paths.build_media_asset_source_object_path(media_id),
        ingest_format="pdf",
        state="pending_upload",
        original_filename=filename,
        owner_user_id=str(owner_user_id),
        conn=conn,
    )
    session = await _one(
        conn,
        """insert into app.media_upload_sessions
        (media_asset_id,owner_user_id,total_bytes,content_type,chunk_size,expected_chunks,expires_at)
        values(%s,%s,%s,'application/pdf',%s,1,clock_timestamp()+%s*interval '1 second') returning *""",
        (
            media_id,
            owner_user_id,
            total_bytes,
            total_bytes,
            DEFAULT_UPLOAD_SESSION_TTL_SECONDS,
        ),
    )
    return asset, session


async def receive_practice_material_bytes(*, conn, media_asset, session, content):
    asset, current = await _locked(conn, media_asset, session)
    digest = verified_pdf_identity(content)
    if len(content) != current["total_bytes"]:
        raise ValueError("practice_material_upload_size_invalid")
    chunk = await _one(
        conn,
        "select * from app.media_upload_chunks where upload_session_id=%s and chunk_index=0",
        (current["id"],),
    )
    if chunk:
        if chunk["sha256"] != digest or chunk["size_bytes"] != len(content):
            raise ValueError("practice_material_upload_conflict")
        return True
    if (
        current["expired"]
        or current["state"] != "open"
        or asset["state"] != "pending_upload"
    ):
        raise ValueError("practice_material_upload_conflict")
    try:
        spool = await media_upload_spool.write_chunk(
            media_asset_id=str(asset["id"]),
            upload_session_id=str(current["id"]),
            chunk_index=0,
            content=content,
            expected_sha256=digest,
            expected_size_bytes=len(content),
        )
    except Exception:
        raise ValueError("practice_material_upload_unavailable") from None
    await conn.execute(
        """insert into app.media_upload_chunks
        (upload_session_id,media_asset_id,chunk_index,byte_start,byte_end,size_bytes,sha256,spool_object_path)
        values(%s,%s,0,0,%s,%s,%s,%s)""",
        (
            current["id"],
            asset["id"],
            len(content) - 1,
            len(content),
            digest,
            spool["spool_object_path"],
        ),
    )
    await conn.execute(
        "update app.media_upload_sessions set received_bytes=%s,updated_at=clock_timestamp() where id=%s",
        (len(content), current["id"]),
    )
    await conn.execute(
        """update app.media_assets set file_size=%s,content_hash=%s,content_hash_algorithm='sha256'
        where id=%s and state::text='pending_upload'""",
        (len(content), digest, asset["id"]),
    )
    return False


async def _read_storage_bytes(asset, path):
    """Server-only resolver. Never return or log a storage URL/token."""
    from . import media_transcode_worker as worker

    bucket = storage_service.canonical_source_bucket_for_media_asset(asset)
    try:
        if worker._local_storage_enabled():
            local = worker._local_storage_object_path(bucket, path)
            if not 0 < local.stat().st_size <= PRACTICE_PDF_MAX_BYTES:
                raise ValueError()
            return local.read_bytes()
        storage = storage_service.get_storage_service(bucket)
        parts, total = [], 0
        with _private_transport_logs():
            signed = await storage.get_presigned_url(path, ttl=60, download=False)
            async with httpx.AsyncClient(timeout=30, follow_redirects=False) as client:
                async with client.stream("GET", signed.url) as response:
                    if response.status_code != 200:
                        raise ValueError()
                    async for part in response.aiter_bytes():
                        total += len(part)
                        if total > PRACTICE_PDF_MAX_BYTES:
                            raise ValueError()
                        parts.append(part)
        return b"".join(parts)
    except Exception:
        raise ValueError("practice_material_storage_unavailable") from None


async def _write_source(asset, content):
    from . import media_transcode_worker as worker

    bucket = storage_service.canonical_source_bucket_for_media_asset(asset)
    path = asset["original_object_path"]
    try:
        if worker._local_storage_enabled():
            with tempfile.TemporaryDirectory(prefix="aveli_practice_pdf_") as directory:
                source = Path(directory) / "source.pdf"
                source.write_bytes(content)
                await worker._write_local_storage_object(
                    bucket=bucket, object_path=path, source=source, upsert=False
                )
        else:
            await storage_service.get_storage_service(bucket).upload_object(
                path,
                content=content,
                content_type="application/pdf",
                content_length=len(content),
                media_asset_id=str(asset["id"]),
                upsert=False,
                cache_seconds=0,
            )
    except Exception:
        # A crash after immutable storage upload but before DB commit is safe to
        # retry only when the retained object is byte-identical. Never overwrite.
        existing = await _read_storage_bytes(asset, path)
        if existing != content:
            raise ValueError("practice_material_storage_conflict") from None


async def complete_practice_material_upload(*, conn, media_asset, session):
    asset, current = await _locked(conn, media_asset, session)
    if current["state"] == "finalized" and asset["state"] in {
        "uploaded",
        "processing",
        "ready",
        "failed",
    }:
        return
    if (
        current["expired"]
        or current["state"] != "open"
        or asset["state"] != "pending_upload"
    ):
        raise ValueError("practice_material_upload_conflict")
    chunk = await _one(
        conn,
        "select * from app.media_upload_chunks where upload_session_id=%s and chunk_index=0",
        (current["id"],),
    )
    if (
        not chunk
        or chunk["size_bytes"] != current["total_bytes"]
        or current["received_bytes"] != current["total_bytes"]
    ):
        raise ValueError("practice_material_upload_incomplete")
    try:
        spool_path = media_upload_spool._path_for_logical_path(
            chunk["spool_object_path"]
        )
        if spool_path.stat().st_size != current["total_bytes"]:
            raise ValueError()
        content = spool_path.read_bytes()
        digest = verified_pdf_identity(content)
        if (
            digest != chunk["sha256"]
            or digest != asset["content_hash"]
            or asset["file_size"] != len(content)
        ):
            raise ValueError()
    except Exception:
        raise ValueError("practice_material_upload_incomplete") from None
    await _write_source(asset, content)
    retained = await _read_storage_bytes(asset, asset["original_object_path"])
    if retained != content or verified_pdf_identity(retained) != digest:
        raise ValueError("practice_material_storage_conflict")
    updated = await media_assets.mark_media_asset_uploaded(
        media_id=str(asset["id"]), conn=conn
    )
    if not updated:
        raise ValueError("practice_material_upload_conflict")
    await conn.execute(
        """update app.media_upload_sessions set state='finalized',finalized_at=clock_timestamp(),updated_at=clock_timestamp()
        where id=%s""",
        (current["id"],),
    )
    # Spool remains until normal Media cleanup: deleting it before caller commit
    # would turn a DB rollback into an unrecoverable transport failure.


async def _verified_ready_content(conn, media_asset, *, capture_legacy_identity=False):
    asset, _ = await _locked(conn, media_asset)
    if (
        asset["state"] != "ready"
        or asset.get("playback_format") != "pdf"
        or not asset.get("playback_object_path")
    ):
        raise ValueError("practice_material_not_ready")
    content = await _read_storage_bytes(asset, asset["playback_object_path"])
    digest = verified_pdf_identity(content)
    existing_hash = asset.get("content_hash")
    # A legacy ready lesson PDF may predate Media's content-identity columns.
    # Capture its actual retained bytes under the same asset lock as registration.
    if (
        capture_legacy_identity
        and existing_hash is None
        and asset.get("content_hash_algorithm") is None
    ):
        await conn.execute(
            "update app.media_assets set file_size=%s,content_hash=%s,content_hash_algorithm='sha256' where id=%s",
            (len(content), digest, asset["id"]),
        )
    elif (
        existing_hash != digest
        or asset.get("content_hash_algorithm") != "sha256"
        or asset.get("file_size") != len(content)
    ):
        raise ValueError("practice_material_identity_invalid")
    return content, digest


async def verify_practice_material_pdf(*, conn, media_asset):
    return (
        await _verified_ready_content(conn, media_asset, capture_legacy_identity=True)
    )[1]


async def read_practice_material_pdf(*, conn, media_asset):
    return (await _verified_ready_content(conn, media_asset))[0]
