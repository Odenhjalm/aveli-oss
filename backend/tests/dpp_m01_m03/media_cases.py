"""Actual PostgreSQL and isolated local Media bytes; no external storage calls."""

from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
import tempfile
import traceback
import re
from uuid import uuid4

from pypdf import PdfWriter

from app.repositories import media_assets
from app.services import practice_material_media as media
from app.services import (
    media_cleanup,
    media_upload_spool,
    media_transcode_worker as worker,
)


def require(value):
    if not value:
        raise AssertionError("Media invariant failed")


async def run(conn, connect=None):
    results = []

    async def case(name, fn):
        try:
            await fn()
            results.append(
                {
                    "id": "media." + name,
                    "status": "PASS",
                    "detail": "Disposable PostgreSQL and isolated local bytes verified",
                }
            )
        except Exception as exc:
            primary = str(
                getattr(getattr(exc, "diag", None), "message_primary", "") or ""
            )
            safe_primary = (
                primary if re.fullmatch(r"[A-Za-z_ :.-]{1,160}", primary) else ""
            )
            trace = traceback.extract_tb(exc.__traceback__)
            results.append(
                {
                    "id": "media." + name,
                    "status": "FAIL",
                    "detail": type(exc).__name__,
                    "sqlstate": getattr(exc, "sqlstate", None),
                    "diagnostic": safe_primary,
                    "frames": [
                        Path(frame.filename).name + ":" + str(frame.lineno)
                        for frame in trace
                    ],
                }
            )

    owner, family = uuid4(), uuid4()
    async with conn.transaction():
        await conn.execute(
            "insert into app.auth_subjects(user_id,email,role,onboarding_state) values(%s,%s,'teacher','completed')",
            (owner, str(owner) + "@example.test"),
        )
        await conn.execute(
            "insert into app.course_families(id,name,teacher_id) values(%s,'Synthetic Media Family',%s)",
            (family, owner),
        )
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    target = BytesIO()
    writer.write(target)
    content = target.getvalue()
    saved = {}
    old_root, old_mode, old_spool = (
        worker.settings.media_root,
        worker.settings.mcp_mode,
        media_upload_spool._SPOOL_ROOT,
    )
    old_pool, old_cleanup_pool = media_assets.pool, media_cleanup.pool
    old_event = (
        media_assets.media_pipeline_events_repo.record_media_pipeline_event_safely
    )

    class Lease:
        async def __aenter__(self):
            return conn

        async def __aexit__(self, *args):
            return False

    async def no_event(**kwargs):
        pass

    with tempfile.TemporaryDirectory(prefix="aveli-m01-media-") as directory:
        try:
            worker.settings.media_root = directory
            worker.settings.mcp_mode = "local"
            media_upload_spool._SPOOL_ROOT = Path(directory) / "spool"
            media_assets.pool = SimpleNamespace(connection=Lease)
            media_cleanup.pool = SimpleNamespace(connection=Lease)
            media_assets.media_pipeline_events_repo.record_media_pipeline_event_safely = no_event

            async def rollback():
                ref = None
                try:
                    async with conn.transaction():
                        asset, _ = await media.create_practice_material_upload(
                            conn=conn,
                            owner_user_id=owner,
                            filename="rollback.pdf",
                            total_bytes=len(content),
                        )
                        ref = asset["id"]
                        raise ValueError("synthetic_rollback")
                except ValueError:
                    pass
                require(await media_assets.get_media_asset(str(ref), conn=conn) is None)

            await case("caller_rollback_removes_asset_and_session", rollback)

            async def upload():
                async with conn.transaction():
                    asset, session = await media.create_practice_material_upload(
                        conn=conn,
                        owner_user_id=owner,
                        filename="synthetic.pdf",
                        total_bytes=len(content),
                    )
                    require(
                        await media.receive_practice_material_bytes(
                            conn=conn,
                            media_asset=asset,
                            session=session,
                            content=content,
                        )
                        is False
                    )
                    require(
                        await media.receive_practice_material_bytes(
                            conn=conn,
                            media_asset=asset,
                            session=session,
                            content=content,
                        )
                        is True
                    )
                    try:
                        await media.receive_practice_material_bytes(
                            conn=conn,
                            media_asset=asset,
                            session=session,
                            content=content + b"different",
                        )
                    except ValueError:
                        pass
                    else:
                        raise AssertionError("Changed upload bytes accepted")
                    await media.complete_practice_material_upload(
                        conn=conn, media_asset=asset, session=session
                    )
                    row = await media_assets.get_media_asset(
                        str(asset["id"]), conn=conn
                    )
                    require(
                        row["state"] == "uploaded"
                        and row["content_hash"] == media.verified_pdf_identity(content)
                    )
                    saved.update(asset=row, session=session)
                require(
                    await media._read_storage_bytes(
                        saved["asset"], saved["asset"]["original_object_path"]
                    )
                    == content
                )

            await case("upload_replay_and_actual_source_completion_not_ready", upload)

            async def ready():
                asset = saved["asset"]
                async with conn.transaction():
                    await media_assets._call_canonical_worker_transition(
                        str(asset["id"]), target_state="processing", conn=conn
                    )
                asset = await media_assets.get_media_asset(str(asset["id"]), conn=conn)

                async def consume():
                    pass

                await worker._transcode_asset(asset, consume)
                actual = await media_assets.get_media_asset(str(asset["id"]), conn=conn)
                require(
                    actual["state"] == "ready" and actual["playback_format"] == "pdf"
                )
                require(
                    await media.read_practice_material_pdf(
                        conn=conn, media_asset=actual
                    )
                    == content
                )
                saved["asset"] = actual

            if saved:
                await case(
                    "canonical_worker_pdf_ready_and_verified_private_bytes", ready
                )

            async def retained():
                asset = saved["asset"]
                async with conn.transaction():
                    digest = await media.verify_practice_material_pdf(
                        conn=conn, media_asset=asset
                    )
                    await conn.execute(
                        """insert into app.dpp_material_registrations
                        (family_id,media_asset_id,label,content_sha256,mime_type,source_kind,registered_by_subject_id)
                        values(%s,%s,'Synthetic retained PDF',%s,'application/pdf','practice_material',%s)""",
                        (family, asset["id"], digest, owner),
                    )
                require(
                    await media_cleanup._should_skip_storage_delete(
                        storage_bucket=None,
                        storage_path=asset["playback_object_path"],
                        allow_lesson_storage_paths=True,
                    )
                )
                refused = False
                try:
                    async with conn.transaction():
                        await conn.execute(
                            "delete from app.media_assets where id=%s", (asset["id"],)
                        )
                except Exception as exc:
                    refused = getattr(exc, "sqlstate", None) == "P0001"
                require(refused)
                require(
                    await media.read_practice_material_pdf(conn=conn, media_asset=asset)
                    == content
                )

            if saved and saved["asset"]["state"] == "ready":
                await case(
                    "unpublished_registration_blocks_asset_and_byte_deletion", retained
                )
        finally:
            (
                worker.settings.media_root,
                worker.settings.mcp_mode,
                media_upload_spool._SPOOL_ROOT,
            ) = old_root, old_mode, old_spool
            media_assets.pool, media_cleanup.pool = old_pool, old_cleanup_pool
            media_assets.media_pipeline_events_repo.record_media_pipeline_event_safely = old_event
    return results
