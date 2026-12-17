"""Exercise the offer video worker against local storage."""

from __future__ import annotations

import logging
import shutil
import subprocess
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import pytest
from psycopg.rows import dict_row

from app import db
from app.config import settings
from app.repositories import media_assets as media_assets_repo
from app.repositories import special_offer_videos as videos_repo
from app.routes import studio as studio_routes
from app.services import media_cleanup
from app.services import media_transcode_worker as worker
from app.services import special_offer_video_service as video_service
from app.services import storage_service
from app.services.special_offer_key_art_moderation_service import (
    FakeSpecialOfferKeyArtModerationService,
)

pytestmark = pytest.mark.anyio

SUBSTRATE_SCHEME = "local-substrate"


class LocalSubstrate:
    """Track files by bucket and path with one storage.objects row per object."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.content_types: dict[tuple[str, str], str] = {}

    def file(self, bucket: str, path: str) -> Path:
        return self.root / bucket / path.lstrip("/")

    async def put(self, bucket: str, path: str, data: bytes, content_type: str) -> None:
        target = self.file(bucket, path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        self.content_types[(bucket, path.lstrip("/"))] = content_type
        async with db.pool.connection() as conn:  # type: ignore[attr-defined]
            async with conn.cursor() as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    "delete from storage.objects where bucket_id = %s and name = %s",
                    (bucket, path.lstrip("/")),
                )
                await cur.execute(
                    "insert into storage.objects (bucket_id, name) values (%s, %s)",
                    (bucket, path.lstrip("/")),
                )
            await conn.commit()

    async def remove(self, bucket: str, path: str) -> bool:
        target = self.file(bucket, path)
        existed = target.is_file()
        if existed:
            target.unlink()
        async with db.pool.connection() as conn:  # type: ignore[attr-defined]
            async with conn.cursor() as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    "delete from storage.objects where bucket_id = %s and name = %s",
                    (bucket, path.lstrip("/")),
                )
            await conn.commit()
        return existed

    def objects(self, bucket: str, prefix: str) -> list[str]:
        base = self.root / bucket
        if not base.exists():
            return []
        return sorted(
            p.relative_to(base).as_posix()
            for p in base.rglob("*")
            if p.is_file() and p.relative_to(base).as_posix().startswith(prefix)
        )

    async def inventory(self, bucket: str, prefix: str) -> list[str]:
        async with db.pool.connection() as conn:  # type: ignore[attr-defined]
            async with conn.cursor() as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    "select name from storage.objects where bucket_id = %s and name like %s order by name",
                    (bucket, prefix + "%"),
                )
                rows = await cur.fetchall()
        return [row[0] for row in rows]


class SubstrateStorage:
    def __init__(self, substrate: LocalSubstrate, bucket: str) -> None:
        self._substrate = substrate
        self._bucket = bucket

    @property
    def bucket(self) -> str:
        return self._bucket

    @property
    def enabled(self) -> bool:
        return True

    def _url(self, path: str) -> str:
        return f"{SUBSTRATE_SCHEME}://{self._bucket}/{path.lstrip('/')}"

    async def create_upload_url(self, path, *, content_type=None, upsert=False, cache_seconds=None):
        del upsert, cache_seconds
        return storage_service.PresignedUpload(
            url=self._url(path),
            headers={"content-type": content_type or "application/octet-stream"},
            path=path,
            expires_in=3600,
        )

    async def get_presigned_url(self, path, ttl, filename=None, *, download=True):
        del filename, download
        if not self._substrate.file(self._bucket, path).is_file():
            raise storage_service.StorageObjectNotFoundError(path)
        return storage_service.PresignedUrl(url=self._url(path), expires_in=ttl, headers={})

    async def inspect_object(self, path, *, ttl=60):
        del ttl
        target = self._substrate.file(self._bucket, path)
        if not target.is_file():
            raise storage_service.StorageObjectNotFoundError(path)
        return storage_service.StorageObjectMetadata(
            path=path,
            content_type=self._substrate.content_types.get((self._bucket, path.lstrip("/"))),
            size_bytes=target.stat().st_size,
        )

    async def delete_object(self, path):
        return await self._substrate.remove(self._bucket, path)

    def public_url(self, path):
        return f"https://storage.example.test/storage/v1/object/public/{self._bucket}/{path.lstrip('/')}"


def _substrate_target(url: str) -> tuple[str, str]:
    parts = urlsplit(url)
    assert parts.scheme == SUBSTRATE_SCHEME, url
    return parts.netloc, parts.path.lstrip("/")


@pytest.fixture(autouse=True)
def _canonical_object_paths(monkeypatch):
    """Use canonical media paths without a local write prefix."""
    for name in ("APP_ENV", "MCP_MODE", "AVELI_LOCAL_STORAGE_WRITE_NAMESPACE", "AVELI_LOCAL_STORAGE_DEVELOPER_ID"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def substrate(tmp_path, monkeypatch) -> LocalSubstrate:
    root = tmp_path / "substrate"
    root.mkdir()
    local = LocalSubstrate(root)
    services: dict[str, SubstrateStorage] = {}

    def get_storage_service(bucket):
        normalized = (bucket or "").strip() or settings.media_source_bucket
        return services.setdefault(normalized, SubstrateStorage(local, normalized))

    async def upload_file(url, source, headers):
        bucket, path = _substrate_target(url)
        await local.put(bucket, path, Path(source).read_bytes(), dict(headers or {}).get("content-type", ""))

    async def download_to_file(url, destination):
        bucket, path = _substrate_target(url)
        Path(destination).write_bytes(local.file(bucket, path).read_bytes())

    monkeypatch.setattr(storage_service, "get_storage_service", get_storage_service)
    monkeypatch.setattr(worker, "_upload_file", upload_file)
    monkeypatch.setattr(worker, "_download_to_file", download_to_file)
    return local


@pytest.fixture(scope="module")
def short_video(tmp_path_factory) -> bytes:
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg is required for the special offer video worker proof")
    out = tmp_path_factory.mktemp("video") / "film.mp4"
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "testsrc=duration=3:size=320x240:rate=25",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=3",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", "-y", str(out),
        ],
        check=True,
    )
    return out.read_bytes()


def moderation(monkeypatch, status: str) -> list[int]:
    calls: list[int] = []

    class Recording(FakeSpecialOfferKeyArtModerationService):
        def moderate_video_frames(self, *, frames, subject_ref):
            calls.append(len(frames))
            return super().moderate_video_frames(frames=frames, subject_ref=subject_ref)

    monkeypatch.setattr(
        video_service,
        "build_video_moderation_service",
        lambda: Recording(video_frame_status=status),
    )
    return calls


async def seed_offer(teacher_id: str | None = None) -> dict[str, str]:
    existing_teacher = teacher_id is not None
    teacher_id = teacher_id or str(uuid4())
    course_id, offer_id = str(uuid4()), str(uuid4())
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            if not existing_teacher:
                await cur.execute(
                    "insert into auth.users (id, email) values (%s, %s)",
                    (teacher_id, f"{teacher_id}@example.test"),
                )
                await cur.execute(
                    "insert into app.auth_subjects (user_id, email, role, onboarding_state) "
                    "values (%s, %s, 'teacher', 'completed')",
                    (teacher_id, f"{teacher_id}@example.test"),
                )
            family_id = str(uuid4())
            await cur.execute(
                "insert into app.course_families (id, name, teacher_id) values (%s, 'Videofamilj', %s)",
                (family_id, teacher_id),
            )
            await cur.execute(
                """
                insert into app.courses (
                  id, teacher_id, title, slug, course_group_id, group_position, visibility,
                  content_ready, sellable, drip_enabled, required_enrollment_source,
                  price_amount_cents, price_currency
                ) values (%s, %s, 'Videokurs', %s, %s, 0, 'public', true, false, false,
                          'purchase'::app.course_enrollment_source, 99900, 'sek')
                """,
                (course_id, teacher_id, f"videokurs-{course_id}", family_id),
            )
            await cur.execute(
                "insert into app.special_offers (id, teacher_id, price_amount_cents, price_currency, "
                "product_title, lifecycle_status, sellable) values (%s, %s, 199900, 'sek', 'Videopaket', 'active', false)",
                (offer_id, teacher_id),
            )
            await cur.execute(
                "insert into app.special_offer_courses (special_offer_id, course_id, position) values (%s, %s, 1)",
                (offer_id, course_id),
            )
        await conn.commit()
    return {"teacher_id": teacher_id, "course_id": course_id, "offer_id": offer_id}


async def upload_source(substrate: LocalSubstrate, seeded: dict[str, str], data: bytes) -> str:
    media_asset, _ = await video_service.create_upload_session(
        db.pool,
        special_offer_id=seeded["offer_id"],
        teacher_id=seeded["teacher_id"],
        filename="film.mp4",
        mime_type="video/mp4",
        ingest_format="mp4",
        size_bytes=len(data),
        issue_upload_session=studio_routes._issue_canonical_media_upload_session,
    )
    await substrate.put(
        settings.media_source_bucket,
        str(media_asset["original_object_path"]),
        data,
        "video/mp4",
    )
    uploaded = await media_assets_repo.mark_lesson_media_pipeline_asset_uploaded(media_id=str(media_asset["id"]))
    assert uploaded and uploaded["state"] == "uploaded"
    return str(media_asset["id"])


async def run_worker(media_id: str) -> None:
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute("select (app.canonical_worker_lock_media_asset_for_processing(%s::uuid)).id", (media_id,))
        await conn.commit()
    asset = await media_assets_repo.get_media_asset(media_id)
    assert asset and asset["state"] == "processing"
    await worker._process_asset(asset)


async def media_row(media_id: str) -> dict:
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                "select state::text as state, failure_reason, next_retry_at, playback_object_path, "
                "playback_format, original_object_path from app.media_assets where id = %s",
                (media_id,),
            )
            return dict(await cur.fetchone())


async def offer_readiness(offer_id: str) -> dict:
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                "select * from app.special_offer_prepare_readiness_surface where special_offer_id = %s",
                (offer_id,),
            )
            row = dict(await cur.fetchone())
            await cur.execute("select state_hash, prepared_state_hash from app.special_offers where id = %s", (offer_id,))
            row.update({"offer_" + k: v for k, v in dict(await cur.fetchone()).items()})
    return row


async def moderation_statuses(media_id: str) -> list[str]:
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                "select me.moderation_status from app.special_offer_video_moderation_events me "
                "join app.special_offer_videos v on v.id = me.video_id where v.media_asset_id = %s "
                "order by me.event_sequence",
                (media_id,),
            )
            return [row[0] for row in await cur.fetchall()]


async def current_media(offer_id: str) -> str | None:
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        current = await videos_repo.get_current_special_offer_video(conn, special_offer_id=offer_id)
    return current["media_asset_id"] if current else None


def hls_prefix(media_id: str) -> str:
    return f"media/{media_id}/playback/hls/"


async def test_approved_video_is_published_to_public_media_only_after_moderation_and_bound(
    substrate, short_video, monkeypatch
):
    calls = moderation(monkeypatch, "approved")
    seeded = await seed_offer()
    before = await offer_readiness(seeded["offer_id"])
    media_id = await upload_source(substrate, seeded, short_video)

    published_before_moderation: list[list[str]] = []
    original = video_service.build_video_moderation_service

    def checking_factory():
        published_before_moderation.append(substrate.objects(settings.media_public_bucket, f"media/{media_id}/"))
        return original()

    monkeypatch.setattr(video_service, "build_video_moderation_service", checking_factory)
    await run_worker(media_id)

    assert published_before_moderation == [[]]
    assert calls and 1 <= calls[0] <= 3
    row = await media_row(media_id)
    assert row["state"] == "ready" and row["playback_format"] == "hls"
    assert row["playback_object_path"] == f"{hls_prefix(media_id)}index.m3u8"
    public = substrate.objects(settings.media_public_bucket, hls_prefix(media_id))
    assert f"{hls_prefix(media_id)}index.m3u8" in public
    assert any(name.endswith(".ts") for name in public)
    assert substrate.objects(settings.media_source_bucket, hls_prefix(media_id)) == []
    assert await substrate.inventory(settings.media_public_bucket, hls_prefix(media_id)) == public
    assert await moderation_statuses(media_id) == ["approved"]
    assert await current_media(seeded["offer_id"]) == media_id

    status = await video_service.read_status(db.pool, special_offer_id=seeded["offer_id"])
    assert status["state"] == "ready" and status["failure_reason"] is None
    assert set(status["video"]) == {"media_id", "state", "resolved_url"}
    assert status["video"]["resolved_url"].endswith(
        f"/public/{settings.media_public_bucket}/{hls_prefix(media_id)}index.m3u8"
    )

    # The offer's readiness, prepared state and state_hash do not see the video.
    assert await offer_readiness(seeded["offer_id"]) == before


async def test_rejected_video_fails_without_public_bytes_and_leaves_the_offer_untouched(
    substrate, short_video, monkeypatch
):
    moderation(monkeypatch, "rejected")
    seeded = await seed_offer()
    before = await offer_readiness(seeded["offer_id"])
    media_id = await upload_source(substrate, seeded, short_video)
    await run_worker(media_id)

    row = await media_row(media_id)
    assert row["state"] == "failed"
    assert row["failure_reason"] == video_service.MODERATION_REJECTED
    assert substrate.objects(settings.media_public_bucket, f"media/{media_id}/") == []
    assert await moderation_statuses(media_id) == ["rejected"]
    assert await current_media(seeded["offer_id"]) is None
    status = await video_service.read_status(db.pool, special_offer_id=seeded["offer_id"])
    assert status["state"] == "rejected" and status["video"] is None
    assert status["failure_reason"] == video_service.MODERATION_REJECTED
    assert await offer_readiness(seeded["offer_id"]) == before


async def test_provider_error_defers_with_retry_and_publishes_nothing(substrate, short_video, monkeypatch):
    moderation(monkeypatch, "error")
    seeded = await seed_offer()
    media_id = await upload_source(substrate, seeded, short_video)
    await run_worker(media_id)

    row = await media_row(media_id)
    assert row["state"] == "processing" and row["next_retry_at"] is not None
    assert row["failure_reason"] is None
    assert substrate.objects(settings.media_public_bucket, f"media/{media_id}/") == []
    assert await moderation_statuses(media_id) == ["error"]
    status = await video_service.read_status(db.pool, special_offer_id=seeded["offer_id"])
    assert status["state"] == "processing" and status["video"] is None


async def test_too_long_video_fails_before_moderation_without_retry(substrate, short_video, monkeypatch):
    calls = moderation(monkeypatch, "approved")
    monkeypatch.setattr(settings, "special_offer_video_max_duration_seconds", 2)
    seeded = await seed_offer()
    media_id = await upload_source(substrate, seeded, short_video)
    await run_worker(media_id)

    row = await media_row(media_id)
    assert row["state"] == "failed" and row["failure_reason"] == video_service.TOO_LONG
    assert calls == []
    assert substrate.objects(settings.media_public_bucket, f"media/{media_id}/") == []
    status = await video_service.read_status(db.pool, special_offer_id=seeded["offer_id"])
    assert status["state"] == "failed" and status["failure_reason"] == video_service.TOO_LONG


async def test_replacement_retires_the_old_video_and_deletes_its_public_hls(substrate, short_video, monkeypatch, caplog):
    moderation(monkeypatch, "approved")
    seeded = await seed_offer()
    first = await upload_source(substrate, seeded, short_video)
    await run_worker(first)
    first_row = await media_row(first)
    assert substrate.objects(settings.media_public_bucket, hls_prefix(first))

    caplog.set_level(logging.INFO, logger=video_service.logger.name)
    second = await upload_source(substrate, seeded, short_video)
    await run_worker(second)

    assert await current_media(seeded["offer_id"]) == second
    old = await media_row(first)
    assert old["state"] == "deleted" and old["playback_object_path"] == first_row["playback_object_path"]
    assert substrate.objects(settings.media_public_bucket, hls_prefix(first)) == []
    assert await substrate.inventory(settings.media_public_bucket, hls_prefix(first)) == []
    assert substrate.file(settings.media_source_bucket, first_row["original_object_path"]).is_file()
    assert substrate.objects(settings.media_public_bucket, hls_prefix(second))
    cleanup = [r for r in caplog.records if r.getMessage() == "SPECIAL_OFFER_VIDEO_HLS_CLEANUP"]
    assert cleanup and cleanup[-1].media_asset_id == first
    assert cleanup[-1].reason_code == video_service.SUPERSEDED_BY_NEW_UPLOAD
    assert cleanup[-1].deleted_count >= 2 and cleanup[-1].remaining_count == 0


async def test_removal_deletes_public_hls_keeps_source_and_row_and_status_is_none(
    substrate, short_video, monkeypatch, caplog
):
    moderation(monkeypatch, "approved")
    seeded = await seed_offer()
    media_id = await upload_source(substrate, seeded, short_video)
    await run_worker(media_id)
    row = await media_row(media_id)
    before = await offer_readiness(seeded["offer_id"])

    caplog.set_level(logging.INFO, logger=video_service.logger.name)
    status = await video_service.remove_current_video(
        db.pool,
        special_offer_id=seeded["offer_id"],
        teacher_id=seeded["teacher_id"],
    )
    assert status == {"state": "none", "video": None, "blocked_reason": None, "failure_reason": None}
    assert (await media_row(media_id))["state"] == "deleted"
    assert substrate.objects(settings.media_public_bucket, f"media/{media_id}/") == []
    assert await substrate.inventory(settings.media_public_bucket, f"media/{media_id}/") == []
    assert substrate.file(settings.media_source_bucket, row["original_object_path"]).is_file()
    assert await current_media(seeded["offer_id"]) is None
    cleanup = [r for r in caplog.records if r.getMessage() == "SPECIAL_OFFER_VIDEO_HLS_CLEANUP"]
    assert cleanup and cleanup[-1].reason_code == video_service.REMOVED_BY_TEACHER
    assert cleanup[-1].remaining_count == 0 and cleanup[-1].deleted_count >= 2
    assert all(set(entry) == {"bucket_path_hash"} for entry in cleanup[-1].deleted)
    assert await offer_readiness(seeded["offer_id"]) == before

    # A second removal with no current video changes nothing.
    again = await video_service.remove_current_video(
        db.pool,
        special_offer_id=seeded["offer_id"],
        teacher_id=seeded["teacher_id"],
    )
    assert again == status

    # GC never deletes a row an offer-video record references.
    assert await media_cleanup.delete_media_asset_and_objects(media_id=media_id) is False
    assert (await media_row(media_id))["state"] == "deleted"


async def test_cleanup_refuses_a_video_that_is_not_retired(substrate, short_video, monkeypatch):
    moderation(monkeypatch, "approved")
    seeded = await seed_offer()
    media_id = await upload_source(substrate, seeded, short_video)
    await run_worker(media_id)
    report = await media_cleanup.delete_special_offer_video_hls_playback_artifacts({"id": media_id})
    assert report == {"deleted": [], "remaining": []}
    assert substrate.objects(settings.media_public_bucket, hls_prefix(media_id))


def test_bucket_choice_changes_only_for_special_offer_video():
    def bucket(fn, purpose, media_type):
        return fn({"purpose": purpose, "media_type": media_type})

    playback = storage_service.canonical_source_bucket_for_media_asset
    upload = storage_service.canonical_upload_bucket_for_media_asset
    assert bucket(playback, "special_offer_video", "video") == settings.media_public_bucket
    assert bucket(upload, "special_offer_video", "video") == settings.media_source_bucket
    assert bucket(playback, "lesson_media", "video") == settings.media_source_bucket
    assert bucket(upload, "lesson_media", "video") == settings.media_source_bucket
    assert bucket(playback, "special_offer_key_art_source", "image") == settings.media_source_bucket
    assert bucket(upload, "special_offer_key_art_source", "image") == settings.media_source_bucket
    assert bucket(playback, "teacher_identity_media", "video") == settings.media_public_bucket
    assert bucket(playback, "profile_media", "image") == settings.media_profile_bucket
