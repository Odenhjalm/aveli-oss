import uuid
from pathlib import Path

import pytest

from app.config import settings
from app.repositories import courses as courses_repo
from app.repositories import media_assets as media_assets_repo
from app.routes import api_media
from app.utils import media_paths

pytestmark = pytest.mark.anyio("asyncio")


async def test_create_media_asset_requires_pending_upload_initial_state():
    with pytest.raises(
        RuntimeError,
        match="canonical pending_upload initial state",
    ):
        await media_assets_repo.create_media_asset(
            media_asset_id=str(uuid.uuid4()),
            media_type="audio",
            purpose="lesson_audio",
            original_object_path=(
                "media/source/audio/courses/course-1/lessons/lesson-1/demo.wav"
            ),
            ingest_format="wav",
            state="uploaded",
        )


async def test_create_media_asset_rejects_playback_metadata():
    with pytest.raises(
        RuntimeError,
        match="playback metadata is assigned only through canonical worker helpers",
    ):
        await media_assets_repo.create_media_asset(
            media_asset_id=str(uuid.uuid4()),
            media_type="audio",
            purpose="lesson_audio",
            original_object_path=(
                "media/source/audio/courses/course-1/lessons/lesson-1/demo.wav"
            ),
            ingest_format="wav",
            state="pending_upload",
            playback_object_path=(
                "media/derived/audio/courses/course-1/lessons/lesson-1/demo.mp3"
            ),
            playback_format="mp3",
        )


async def test_update_media_asset_state_enforces_uploaded_transition_boundary():
    media_asset_id = str(uuid.uuid4())

    with pytest.raises(
        RuntimeError,
        match="canonical uploaded transition",
    ):
        await media_assets_repo.update_media_asset_state(
            media_asset_id,
            state="ready",
        )

    with pytest.raises(
        RuntimeError,
        match="playback metadata is assigned only through canonical worker helpers",
    ):
        await media_assets_repo.update_media_asset_state(
            media_asset_id,
            state="uploaded",
            playback_object_path=(
                "media/derived/audio/courses/course-1/lessons/lesson-1/demo.mp3"
            ),
        )


async def test_mark_media_asset_ready_passthrough_is_removed():
    with pytest.raises(
        RuntimeError,
        match="removed from canonical runtime",
    ):
        await media_assets_repo.mark_media_asset_ready_passthrough(
            media_id=str(uuid.uuid4()),
            playback_object_path="media/derived/audio/demo.mp3",
            storage_bucket=settings.media_source_bucket,
            playback_format="mp3",
        )


async def test_retry_media_processing_requeues_failed_lesson_video(monkeypatch):
    media_id = str(uuid.uuid4())
    events: list[dict[str, object]] = []

    async def fake_get_media_asset(_: str):
        return {
            "id": media_id,
            "media_type": "video",
            "purpose": "lesson_media",
            "state": "failed",
            "failure_reason": "unsupported_media_contract",
            "error_message": "video requires HLS playback",
        }

    async def fake_requeue(_: str):
        return {
            "id": media_id,
            "media_type": "video",
            "purpose": "lesson_media",
            "state": "processing",
            "failure_reason": None,
            "error_message": None,
            "failure_timestamp": None,
            "next_retry_at": None,
        }

    async def fake_record_event(**kwargs):
        events.append(dict(kwargs))

    monkeypatch.setattr(media_assets_repo, "get_media_asset", fake_get_media_asset)
    monkeypatch.setattr(
        media_assets_repo,
        "_call_canonical_worker_requeue_failed_media_asset",
        fake_requeue,
    )
    monkeypatch.setattr(
        media_assets_repo.media_pipeline_events_repo,
        "record_media_pipeline_event_safely",
        fake_record_event,
    )

    result = await media_assets_repo.retry_media_processing(media_id)

    assert result["id"] == media_id
    assert result["state"] == "processing"
    assert result["failure_reason"] is None
    assert events[0]["event_type"] == "retry_scheduled"
    assert events[0]["asset_state"] == "processing"
    assert events[0]["metadata"] == {
        "reason": "manual_failed_media_retry",
        "media_type": "video",
        "purpose": "lesson_media",
        "ingest_format": "",
    }


async def test_retry_media_processing_requeues_failed_m4a_audio(monkeypatch):
    media_id = str(uuid.uuid4())
    events: list[dict[str, object]] = []

    async def fake_get_media_asset(_: str):
        return {
            "id": media_id,
            "media_type": "audio",
            "purpose": "home_player_audio",
            "ingest_format": "m4a",
            "state": "failed",
            "failure_reason": "unsupported_audio_source",
            "error_message": "Unsupported audio source codec",
        }

    async def fake_requeue(_: str):
        return {
            "id": media_id,
            "media_type": "audio",
            "purpose": "home_player_audio",
            "ingest_format": "m4a",
            "state": "processing",
            "failure_reason": None,
            "error_message": None,
            "failure_timestamp": None,
            "next_retry_at": None,
        }

    async def fake_record_event(**kwargs):
        events.append(dict(kwargs))

    monkeypatch.setattr(media_assets_repo, "get_media_asset", fake_get_media_asset)
    monkeypatch.setattr(
        media_assets_repo,
        "_call_canonical_worker_requeue_failed_media_asset",
        fake_requeue,
    )
    monkeypatch.setattr(
        media_assets_repo.media_pipeline_events_repo,
        "record_media_pipeline_event_safely",
        fake_record_event,
    )

    result = await media_assets_repo.retry_media_processing(media_id)

    assert result["id"] == media_id
    assert result["state"] == "processing"
    assert events[0]["metadata"] == {
        "reason": "manual_failed_media_retry",
        "media_type": "audio",
        "purpose": "home_player_audio",
        "ingest_format": "m4a",
    }


async def test_retry_media_processing_is_idempotent_for_processing_video(monkeypatch):
    media_id = str(uuid.uuid4())

    async def fake_get_media_asset(_: str):
        return {
            "id": media_id,
            "media_type": "video",
            "purpose": "lesson_media",
            "state": "processing",
            "failure_reason": None,
        }

    async def fail_requeue(_: str):
        raise AssertionError("processing retry must be a no-op")

    monkeypatch.setattr(media_assets_repo, "get_media_asset", fake_get_media_asset)
    monkeypatch.setattr(
        media_assets_repo,
        "_call_canonical_worker_requeue_failed_media_asset",
        fail_requeue,
    )

    result = await media_assets_repo.retry_media_processing(media_id)

    assert result["state"] == "processing"


async def test_retry_media_processing_blocks_ready_video(monkeypatch):
    media_id = str(uuid.uuid4())

    async def fake_get_media_asset(_: str):
        return {
            "id": media_id,
            "media_type": "video",
            "purpose": "lesson_media",
            "state": "ready",
        }

    monkeypatch.setattr(media_assets_repo, "get_media_asset", fake_get_media_asset)

    with pytest.raises(
        media_assets_repo.MediaProcessingRetryNotAllowedError,
        match="ready media retry is not allowed",
    ):
        await media_assets_repo.retry_media_processing(media_id)


@pytest.mark.parametrize(
    "media_asset",
    [
        {"media_type": "image", "purpose": "lesson_media", "state": "failed"},
        {
            "media_type": "audio",
            "purpose": "lesson_media",
            "ingest_format": "wav",
            "state": "failed",
        },
    ],
)
async def test_retry_media_processing_blocks_unsupported_failed_media(
    monkeypatch,
    media_asset,
):
    media_id = str(uuid.uuid4())

    async def fake_get_media_asset(_: str):
        return {"id": media_id, **media_asset}

    monkeypatch.setattr(media_assets_repo, "get_media_asset", fake_get_media_asset)

    with pytest.raises(
        media_assets_repo.MediaProcessingRetryNotAllowedError,
        match="failed m4a audio media",
    ):
        await media_assets_repo.retry_media_processing(media_id)


async def test_mark_media_asset_ready_from_worker_requires_processing_state(
    monkeypatch,
):
    async def fake_get_media_asset(_: str):
        return {
            "id": str(uuid.uuid4()),
            "media_type": "image",
            "purpose": "course_cover",
            "original_object_path": "media/source/cover/courses/course-1/source.png",
            "playback_object_path": None,
            "playback_format": None,
            "state": "uploaded",
        }

    async def fail_transition(*args, **kwargs):
        raise AssertionError("ready helper must not promote uploaded media")

    monkeypatch.setattr(media_assets_repo, "get_media_asset", fake_get_media_asset)
    monkeypatch.setattr(
        media_assets_repo,
        "_call_canonical_worker_transition",
        fail_transition,
    )

    with pytest.raises(
        RuntimeError,
        match="ready transition requires processing state",
    ):
        await media_assets_repo.mark_media_asset_ready_from_worker(
            media_id=str(uuid.uuid4()),
            playback_object_path="media/derived/cover/courses/course-1/source.jpg",
            playback_format="jpg",
        )


@pytest.mark.parametrize(
    ("purpose", "media_type", "playback_format", "playback_object_path"),
    [
        ("lesson_media", "image", "jpg", "media/derived/lesson-media/image/source.jpg"),
        ("lesson_media", "image", "png", "media/derived/lesson-media/image/source.png"),
        ("lesson_media", "video", "hls", None),
        (
            "lesson_media",
            "document",
            "pdf",
            "media/derived/lesson-media/document/source.pdf",
        ),
        (
            "lesson_exercise_media",
            "image",
            "jpg",
            "media/derived/lesson-media/image/exercise-source.jpg",
        ),
        ("lesson_exercise_media", "video", "hls", None),
        (
            "lesson_exercise_media",
            "document",
            "pdf",
            "media/derived/lesson-media/document/exercise-source.pdf",
        ),
    ],
)
async def test_mark_media_asset_ready_from_worker_allows_lesson_scoped_media_formats(
    monkeypatch,
    purpose,
    media_type,
    playback_format,
    playback_object_path,
):
    media_id = str(uuid.uuid4())
    calls: dict[str, object] = {}
    resolved_playback_object_path = (
        playback_object_path
        or media_paths.build_media_asset_hls_playlist_object_path(media_id)
    )
    hls_segment_paths = [
        media_paths.build_media_asset_hls_segment_object_path(
            media_id,
            "segment_00000.ts",
        )
    ]

    class DummyStorage:
        async def inspect_object(self, path, *, ttl):
            del ttl
            if path == resolved_playback_object_path:
                return media_assets_repo.storage_service.StorageObjectMetadata(
                    path=path,
                    content_type="application/vnd.apple.mpegurl",
                    size_bytes=120,
                )
            if path in hls_segment_paths:
                return media_assets_repo.storage_service.StorageObjectMetadata(
                    path=path,
                    content_type="video/mp2t",
                    size_bytes=120,
                )
            raise media_assets_repo.storage_service.StorageObjectNotFoundError(
                "missing"
            )

    async def fake_get_media_asset(_: str):
        return {
            "id": media_id,
            "media_type": media_type,
            "purpose": purpose,
            "original_object_path": f"source.{playback_format}",
            "playback_object_path": None,
            "playback_format": None,
            "state": "processing",
        }

    async def fake_transition(*args, **kwargs):
        calls["transition"] = kwargs
        return {
            "id": media_id,
            "state": "ready",
            "playback_object_path": kwargs["playback_object_path"],
            "playback_format": kwargs["playback_format"],
            "processing_locked_at": None,
            "next_retry_at": None,
        }

    monkeypatch.setattr(media_assets_repo, "get_media_asset", fake_get_media_asset)
    monkeypatch.setattr(
        media_assets_repo,
        "_call_canonical_worker_transition",
        fake_transition,
    )
    monkeypatch.setattr(
        media_assets_repo.storage_service,
        "get_storage_service",
        lambda bucket: DummyStorage(),
    )

    ready_kwargs = {
        "media_id": media_id,
        "playback_object_path": resolved_playback_object_path,
        "playback_format": playback_format,
    }
    if media_type == "video":
        ready_kwargs["playback_storage_bucket"] = "course-media"
        ready_kwargs["hls_segment_object_paths"] = hls_segment_paths

    result = await media_assets_repo.mark_media_asset_ready_from_worker(**ready_kwargs)

    assert result == {
        "id": media_id,
        "state": "ready",
        "playback_object_path": resolved_playback_object_path,
        "playback_format": playback_format,
        "processing_locked_at": None,
        "next_retry_at": None,
    }
    assert calls["transition"]["target_state"] == "ready"
    assert calls["transition"]["playback_object_path"] == resolved_playback_object_path
    assert calls["transition"]["playback_format"] == playback_format


async def test_mark_media_asset_ready_from_worker_rejects_video_without_hls_segments(
    monkeypatch,
):
    media_id = str(uuid.uuid4())

    async def fake_get_media_asset(_: str):
        return {
            "id": media_id,
            "media_type": "video",
            "purpose": "lesson_media",
            "original_object_path": "source.mp4",
            "playback_object_path": None,
            "playback_format": None,
            "state": "processing",
        }

    async def fail_transition(*args, **kwargs):
        raise AssertionError("video without HLS segments must not become ready")

    monkeypatch.setattr(media_assets_repo, "get_media_asset", fake_get_media_asset)
    monkeypatch.setattr(
        media_assets_repo,
        "_call_canonical_worker_transition",
        fail_transition,
    )

    with pytest.raises(
        media_assets_repo.UnsupportedMediaContractError,
        match=media_assets_repo.VIDEO_UNSUPPORTED_MEDIA_CONTRACT_DETAIL,
    ):
        await media_assets_repo.mark_media_asset_ready_from_worker(
            media_id=media_id,
            playback_object_path=media_paths.build_media_asset_hls_playlist_object_path(
                media_id
            ),
            playback_format="hls",
            playback_storage_bucket="course-media",
            hls_segment_object_paths=[],
        )


async def test_mark_media_asset_ready_from_worker_preserves_audio_mp3_readiness(
    monkeypatch,
):
    media_id = str(uuid.uuid4())
    calls: dict[str, object] = {}

    async def fake_get_media_asset(_: str):
        return {
            "id": media_id,
            "media_type": "audio",
            "purpose": "lesson_audio",
            "original_object_path": "source.wav",
            "playback_object_path": None,
            "playback_format": None,
            "state": "processing",
        }

    async def fake_transition(*args, **kwargs):
        calls["transition"] = kwargs
        return {
            "id": media_id,
            "state": "ready",
            "playback_object_path": kwargs["playback_object_path"],
            "playback_format": kwargs["playback_format"],
            "processing_locked_at": None,
            "next_retry_at": None,
        }

    monkeypatch.setattr(media_assets_repo, "get_media_asset", fake_get_media_asset)
    monkeypatch.setattr(
        media_assets_repo,
        "_call_canonical_worker_transition",
        fake_transition,
    )

    result = await media_assets_repo.mark_media_asset_ready_from_worker(
        media_id=media_id,
        playback_object_path=f"media/{media_id}/playback.mp3",
        playback_format="mp3",
    )

    assert result == {
        "id": media_id,
        "state": "ready",
        "playback_object_path": f"media/{media_id}/playback.mp3",
        "playback_format": "mp3",
        "processing_locked_at": None,
        "next_retry_at": None,
    }
    assert calls["transition"]["target_state"] == "ready"
    assert calls["transition"]["playback_format"] == "mp3"


async def test_mark_media_asset_ready_from_worker_rejects_invalid_lesson_video_format(
    monkeypatch,
):
    media_id = str(uuid.uuid4())

    async def fake_get_media_asset(_: str):
        return {
            "id": media_id,
            "media_type": "video",
            "purpose": "lesson_media",
            "original_object_path": "source.webm",
            "playback_object_path": None,
            "playback_format": None,
            "state": "processing",
        }

    async def fail_transition(*args, **kwargs):
        raise AssertionError("invalid lesson video format must not transition ready")

    monkeypatch.setattr(media_assets_repo, "get_media_asset", fake_get_media_asset)
    monkeypatch.setattr(
        media_assets_repo,
        "_call_canonical_worker_transition",
        fail_transition,
    )

    with pytest.raises(
        media_assets_repo.UnsupportedMediaContractError,
        match=media_assets_repo.VIDEO_UNSUPPORTED_MEDIA_CONTRACT_DETAIL,
    ):
        await media_assets_repo.mark_media_asset_ready_from_worker(
            media_id=media_id,
            playback_object_path=media_paths.build_media_asset_hls_playlist_object_path(
                media_id
            ),
            playback_format="mp4",
        )


async def test_mark_media_asset_ready_from_worker_rejects_invalid_lesson_video_path(
    monkeypatch,
):
    media_id = str(uuid.uuid4())

    async def fake_get_media_asset(_: str):
        return {
            "id": media_id,
            "media_type": "video",
            "purpose": "lesson_media",
            "original_object_path": "source.mp4",
            "playback_object_path": None,
            "playback_format": None,
            "state": "processing",
        }

    async def fail_transition(*args, **kwargs):
        raise AssertionError("invalid lesson video path must not transition ready")

    monkeypatch.setattr(media_assets_repo, "get_media_asset", fake_get_media_asset)
    monkeypatch.setattr(
        media_assets_repo,
        "_call_canonical_worker_transition",
        fail_transition,
    )

    with pytest.raises(
        media_assets_repo.UnsupportedMediaContractError,
        match=media_assets_repo.VIDEO_UNSUPPORTED_MEDIA_CONTRACT_DETAIL,
    ):
        await media_assets_repo.mark_media_asset_ready_from_worker(
            media_id=media_id,
            playback_object_path=f"media/{media_id}/playback.mp4",
            playback_format="hls",
        )


async def test_mark_course_cover_ready_from_worker_requires_playback_format():
    with pytest.raises(
        RuntimeError,
        match="ready transition requires playback_format",
    ):
        await media_assets_repo.mark_course_cover_ready_from_worker(
            media_id=str(uuid.uuid4()),
            playback_object_path="media/derived/cover/courses/course-1/source.jpg",
            playback_format=None,
        )


async def test_mark_course_cover_ready_from_worker_requires_jpg_format():
    with pytest.raises(
        RuntimeError,
        match="course cover ready requires playback_format jpg",
    ):
        await media_assets_repo.mark_course_cover_ready_from_worker(
            media_id=str(uuid.uuid4()),
            playback_object_path="media/derived/cover/courses/course-1/source.png",
            playback_format="png",
        )


async def test_mark_course_cover_ready_from_worker_rejects_wrong_media_type(
    monkeypatch,
):
    async def fake_get_course_cover_pipeline_asset(_: str):
        return {
            "id": str(uuid.uuid4()),
            "media_type": "audio",
            "purpose": "course_cover",
            "original_object_path": "media/source/cover/courses/course-1/source.png",
            "playback_object_path": None,
            "playback_format": None,
            "state": "processing",
        }

    monkeypatch.setattr(
        media_assets_repo,
        "get_course_cover_pipeline_asset",
        fake_get_course_cover_pipeline_asset,
    )

    with pytest.raises(RuntimeError, match="course cover ready requires image media"):
        await media_assets_repo.mark_course_cover_ready_from_worker(
            media_id=str(uuid.uuid4()),
            playback_object_path="media/derived/cover/courses/course-1/source.jpg",
            playback_format="jpg",
        )


async def test_mark_course_cover_ready_from_worker_rejects_wrong_purpose(
    monkeypatch,
):
    async def fake_get_course_cover_pipeline_asset(_: str):
        return {
            "id": str(uuid.uuid4()),
            "media_type": "image",
            "purpose": "profile_media",
            "original_object_path": "media/source/profile-avatar/user-1/avatar.png",
            "playback_object_path": None,
            "playback_format": None,
            "state": "processing",
        }

    monkeypatch.setattr(
        media_assets_repo,
        "get_course_cover_pipeline_asset",
        fake_get_course_cover_pipeline_asset,
    )

    with pytest.raises(
        RuntimeError,
        match="course cover ready requires purpose course_cover",
    ):
        await media_assets_repo.mark_course_cover_ready_from_worker(
            media_id=str(uuid.uuid4()),
            playback_object_path="media/derived/cover/courses/course-1/source.jpg",
            playback_format="jpg",
        )


async def test_mark_course_cover_ready_from_worker_preserves_jpg_format(
    monkeypatch,
):
    media_id = str(uuid.uuid4())
    calls: dict[str, object] = {}

    async def fake_get_course_cover_pipeline_asset(_: str):
        return {
            "id": media_id,
            "media_type": "image",
            "purpose": "course_cover",
            "original_object_path": "media/source/cover/courses/course-1/source.png",
            "playback_object_path": None,
            "playback_format": None,
            "state": "processing",
        }

    async def fake_mark_ready(**kwargs):
        calls["ready"] = kwargs
        return {"id": kwargs["media_id"], "state": "ready"}

    monkeypatch.setattr(
        media_assets_repo,
        "get_course_cover_pipeline_asset",
        fake_get_course_cover_pipeline_asset,
    )
    monkeypatch.setattr(
        media_assets_repo,
        "mark_media_asset_ready_from_worker",
        fake_mark_ready,
    )

    result = await media_assets_repo.mark_course_cover_ready_from_worker(
        media_id=media_id,
        playback_object_path="media/derived/cover/courses/course-1/source.jpg",
        playback_format="jpg",
    )

    assert result == {"updated": True}
    assert calls["ready"] == {
        "media_id": media_id,
        "playback_object_path": "media/derived/cover/courses/course-1/source.jpg",
        "playback_format": "jpg",
    }


async def test_get_media_asset_access_derives_public_cover_bucket(monkeypatch):
    async def fake_get_media_asset(_: str):
        return {
            "id": str(uuid.uuid4()),
            "media_type": "image",
            "purpose": "course_cover",
            "original_object_path": "media/source/cover/courses/course-1/source.png",
            "playback_object_path": "media/derived/cover/courses/course-1/cover.jpg",
            "playback_format": "jpg",
            "state": "ready",
            "storage_bucket": None,
        }

    monkeypatch.setattr(media_assets_repo, "get_media_asset", fake_get_media_asset)

    media_asset = await media_assets_repo.get_media_asset_access(str(uuid.uuid4()))

    assert media_asset is not None
    assert media_asset["storage_bucket"] == settings.media_public_bucket


async def test_get_media_asset_access_derives_public_profile_media_bucket(monkeypatch):
    async def fake_get_media_asset(_: str):
        return {
            "id": str(uuid.uuid4()),
            "media_type": "image",
            "purpose": "profile_media",
            "original_object_path": ("media/source/profile-avatar/user-1/avatar.png"),
            "playback_object_path": ("media/derived/profile-avatar/user-1/avatar.jpg"),
            "playback_format": "jpg",
            "state": "ready",
            "storage_bucket": None,
        }

    monkeypatch.setattr(media_assets_repo, "get_media_asset", fake_get_media_asset)

    media_asset = await media_assets_repo.get_media_asset_access(str(uuid.uuid4()))

    assert media_asset is not None
    assert media_asset["storage_bucket"] == settings.media_public_bucket


async def test_get_media_asset_access_derives_profile_media_source_bucket(monkeypatch):
    async def fake_get_media_asset(_: str):
        return {
            "id": str(uuid.uuid4()),
            "media_type": "image",
            "purpose": "profile_media",
            "original_object_path": ("media/source/profile-avatar/user-1/avatar.png"),
            "playback_object_path": None,
            "playback_format": None,
            "state": "pending_upload",
            "storage_bucket": None,
        }

    monkeypatch.setattr(media_assets_repo, "get_media_asset", fake_get_media_asset)

    media_asset = await media_assets_repo.get_media_asset_access(str(uuid.uuid4()))

    assert media_asset is not None
    assert media_asset["storage_bucket"] == settings.media_profile_bucket


async def test_get_media_asset_access_map_derives_storage_buckets(monkeypatch):
    media_asset_id = str(uuid.uuid4())

    async def fake_get_media_assets(media_asset_ids):
        assert list(media_asset_ids) == [media_asset_id]
        return {
            media_asset_id: {
                "id": media_asset_id,
                "media_type": "image",
                "purpose": "course_cover",
                "original_object_path": (
                    "media/source/cover/courses/course-1/source.png"
                ),
                "playback_object_path": (
                    "media/derived/cover/courses/course-1/cover.jpg"
                ),
                "playback_format": "jpg",
                "state": "ready",
                "storage_bucket": None,
            }
        }

    monkeypatch.setattr(media_assets_repo, "get_media_assets", fake_get_media_assets)

    media_assets = await media_assets_repo.get_media_asset_access_map([media_asset_id])

    assert (
        media_assets[media_asset_id]["storage_bucket"] == settings.media_public_bucket
    )


def test_media_original_name_sql_prefers_metadata_then_basename_fallback() -> None:
    normalized_sql = " ".join(courses_repo._MEDIA_ORIGINAL_NAME_SQL.lower().split())

    assert "coalesce(" in normalized_sql
    assert "nullif(btrim(ma.original_filename), '')" in normalized_sql
    assert "regexp_replace(ma.original_object_path, '^.*/', '')" in normalized_sql


def test_media_worker_queue_includes_profile_media_images():
    source = Path(media_assets_repo.__file__).read_text(encoding="utf-8")

    assert "'profile_media'::app.media_purpose" in source


async def test_canonical_media_asset_scope_uses_path_authority_for_lesson_audio():
    scope = api_media._canonical_media_asset_scope(
        {
            "media_type": "audio",
            "purpose": "lesson_audio",
            "original_object_path": (
                "media/source/audio/courses/course-1/lessons/lesson-1/demo.wav"
            ),
            "course_id": "legacy-course",
            "lesson_id": "legacy-lesson",
            "storage_bucket": "legacy-bucket",
        }
    )

    assert scope.course_id == "course-1"
    assert scope.lesson_id == "lesson-1"
    assert scope.storage_bucket == api_media.storage_service.storage_service.bucket


async def test_canonical_media_asset_scope_uses_public_image_bucket():
    scope = api_media._canonical_media_asset_scope(
        {
            "media_type": "image",
            "purpose": "lesson_media",
            "original_object_path": "lessons/lesson-1/images/diagram.png",
            "storage_bucket": "legacy-bucket",
        }
    )

    assert scope.lesson_id == "lesson-1"
    assert scope.storage_bucket == settings.media_public_bucket
