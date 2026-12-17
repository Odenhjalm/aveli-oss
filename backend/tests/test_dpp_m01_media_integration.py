from io import BytesIO, StringIO
import asyncio
import logging
from types import SimpleNamespace
from uuid import uuid4

import pytest
import httpx
from pypdf import PdfWriter

from app.repositories import media_assets
from app.services import practice_material_media as media
from app.services import media_cleanup, media_transcode_worker as worker


def pdf_bytes():
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    target = BytesIO()
    writer.write(target)
    return target.getvalue()


def test_pdf_identity_requires_parseable_unencrypted_actual_pages():
    content = pdf_bytes()
    digest = media.verified_pdf_identity(content)
    assert len(digest) == 64
    for invalid in (b"%PDF-1.7\nnot a PDF\n%%EOF", b"<html>pdf</html>", b""):
        with pytest.raises(ValueError, match="practice_material_pdf_invalid"):
            media.verified_pdf_identity(invalid)
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.encrypt("test-only")
    target = BytesIO()
    writer.write(target)
    with pytest.raises(ValueError, match="practice_material_pdf_invalid"):
        media.verified_pdf_identity(target.getvalue())


class Cursor:
    def __init__(self, owner):
        self.owner = owner

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def execute(self, sql, params):
        self.owner.calls.append(sql)

    async def fetchone(self):
        return dict(self.owner.row)


class Connection:
    def __init__(self, row):
        self.row, self.calls, self.commits = row, [], 0

    def cursor(self, **kwargs):
        return Cursor(self)

    async def commit(self):
        self.commits += 1

    async def execute(self, sql, params=()):
        self.calls.append(sql)


@pytest.mark.anyio
async def test_media_create_get_and_uploaded_reuse_callers_transaction(monkeypatch):
    ref = str(uuid4())
    conn = Connection(
        {
            "id": ref,
            "state": "pending_upload",
            "purpose": "practice_material",
            "media_type": "document",
        }
    )

    def forbidden_pool():
        raise AssertionError("caller transaction was escaped")

    monkeypatch.setattr(
        media_assets, "pool", SimpleNamespace(connection=forbidden_pool)
    )
    await media_assets.create_media_asset(
        media_asset_id=ref,
        media_type="document",
        purpose="practice_material",
        original_object_path="media/test/source",
        ingest_format="pdf",
        state="pending_upload",
        conn=conn,
    )
    await media_assets.get_media_asset(ref, conn=conn)
    await media_assets.mark_media_asset_uploaded(media_id=ref, conn=conn)
    assert conn.commits == 0
    assert any("canonical_worker_transition_media_asset" in sql for sql in conn.calls)


def test_practice_ready_admission_is_document_only():
    kwargs = {
        "media_id": str(uuid4()),
        "playback_object_path": "media/test/derived.pdf",
        "playback_format": "pdf",
    }
    media_assets._require_worker_ready_asset(
        asset={"purpose": "practice_material", "media_type": "document"}, **kwargs
    )
    for kind in ("video", "audio", "image"):
        with pytest.raises(RuntimeError, match="PDF document"):
            media_assets._require_worker_ready_asset(
                asset={"purpose": "practice_material", "media_type": kind}, **kwargs
            )


@pytest.mark.anyio
async def test_private_source_storage_retries_only_identical_bytes(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(worker.settings, "mcp_mode", "local")
    monkeypatch.setattr(worker.settings, "media_root", str(tmp_path))
    asset = {
        "id": str(uuid4()),
        "purpose": "practice_material",
        "media_type": "document",
        "original_object_path": "media/test/source",
    }
    content = pdf_bytes()
    await media._write_source(asset, content)
    await media._write_source(asset, content)
    assert (
        await media._read_storage_bytes(asset, asset["original_object_path"]) == content
    )
    with pytest.raises(ValueError, match="practice_material_storage_conflict"):
        await media._write_source(asset, content + b"\nchanged")
    assert (
        await media._read_storage_bytes(asset, asset["original_object_path"]) == content
    )


@pytest.mark.anyio
async def test_ready_read_never_repairs_identity_and_detects_changed_bytes(monkeypatch):
    content = pdf_bytes()
    asset = {
        "id": str(uuid4()),
        "purpose": "lesson_media",
        "state": "ready",
        "media_type": "document",
        "playback_format": "pdf",
        "playback_object_path": "test/source.pdf",
        "content_hash": None,
        "content_hash_algorithm": None,
        "file_size": None,
    }

    async def locked(*args):
        return dict(asset), None

    async def read(*args):
        return content

    monkeypatch.setattr(media, "_locked", locked)
    monkeypatch.setattr(media, "_read_storage_bytes", read)
    conn = Connection({})
    with pytest.raises(ValueError, match="practice_material_identity_invalid"):
        await media.read_practice_material_pdf(conn=conn, media_asset=asset)
    assert not conn.calls
    digest = await media.verify_practice_material_pdf(conn=conn, media_asset=asset)
    assert len(conn.calls) == 1
    assert len(digest) == 64
    asset.update(
        content_hash=digest, content_hash_algorithm="sha256", file_size=len(content)
    )
    assert (
        await media.read_practice_material_pdf(conn=conn, media_asset=asset) == content
    )
    asset["content_hash"] = "0" * 64
    with pytest.raises(ValueError, match="practice_material_identity_invalid"):
        await media.read_practice_material_pdf(conn=conn, media_asset=asset)


@pytest.mark.anyio
async def test_retained_material_storage_never_reaches_storage_delete(monkeypatch):
    conn = Connection({"retained": True})

    class Lease:
        async def __aenter__(self):
            return conn

        async def __aexit__(self, *args):
            return False

    monkeypatch.setattr(media_cleanup, "pool", SimpleNamespace(connection=Lease))

    async def forbidden(**kwargs):
        raise AssertionError("retained source should have stopped cleanup")

    monkeypatch.setattr(media_cleanup, "_shared_storage_reference_counts", forbidden)
    assert await media_cleanup._should_skip_storage_delete(
        storage_bucket="test",
        storage_path="retained.pdf",
        allow_lesson_storage_paths=True,
    )


@pytest.mark.anyio
async def test_signed_pdf_transport_logging_is_suppressed_only_in_private_context(
    caplog,
):
    entered, resume = asyncio.Event(), asyncio.Event()
    logger = logging.getLogger("httpx")
    caplog.set_level(logging.INFO, logger="httpx")

    async def private_read():
        with media._private_transport_logs():
            entered.set()
            await resume.wait()
            logger.info(
                "HTTP Request: GET https://synthetic.test/private?token=PRIVATE-TEST-MARKER"
            )

    task = asyncio.create_task(private_read())
    await entered.wait()
    logger.info("Unrelated concurrent request")
    resume.set()
    await task
    logger.info("Completed private transport")
    assert "PRIVATE-TEST-MARKER" not in caplog.text
    assert "Unrelated concurrent request" in caplog.text
    assert "Completed private transport" in caplog.text


@pytest.mark.anyio
async def test_private_transport_filters_child_loggers_and_actual_httpx_request(caplog):
    caplog.set_level(logging.INFO)
    # An existing child with its own handler does not traverse root handlers.
    direct_output = StringIO()
    existing = logging.getLogger("httpcore.private_pdf_existing_test")
    handler = logging.StreamHandler(direct_output)
    old_propagate, old_level = existing.propagate, existing.level
    existing.addHandler(handler)
    existing.propagate = False
    existing.setLevel(logging.INFO)
    transport = httpx.MockTransport(
        lambda request: httpx.Response(200, content=b"synthetic")
    )
    try:
        async with httpx.AsyncClient(transport=transport) as client:
            with pytest.raises(RuntimeError, match="synthetic exit"):
                with media._private_transport_logs():
                    existing.info("PRIVATE-EXISTING-CHILD")
                    # This child is first created after context entry; its root
                    # handler, rather than an inherited logger filter, protects it.
                    created = logging.getLogger(
                        "httpcore.private_pdf_new_" + uuid4().hex
                    )
                    created.warning("PRIVATE-NEW-CHILD")
                    await client.get(
                        "https://synthetic.test/private?token=PRIVATE-ACTUAL-REQUEST"
                    )
                    logging.getLogger("app.private_pdf_test").warning(
                        "Application event remains visible"
                    )
                    raise RuntimeError("synthetic exit")
            await client.get("https://synthetic.test/public-after")
            existing.info("Child logging restored")
        combined = caplog.text + direct_output.getvalue()
        assert "PRIVATE-EXISTING-CHILD" not in combined
        assert "PRIVATE-NEW-CHILD" not in combined
        assert "PRIVATE-ACTUAL-REQUEST" not in combined
        assert "Application event remains visible" in caplog.text
        assert "public-after" in caplog.text
        assert "Child logging restored" in direct_output.getvalue()
    finally:
        existing.removeHandler(handler)
        existing.propagate, existing.level = old_propagate, old_level
