import inspect

import pytest

from app.media_control_plane.services import media_resolver_service
from app.repositories import courses as courses_repo
from app.repositories import media_assets as media_assets_repo
from app.services import media_cleanup
from app.services import media_transcode_worker as worker

MEDIA_ASSET_ID = "33333333-3333-3333-3333-333333333333"
LESSON_MEDIA_ID = "11111111-1111-1111-1111-111111111111"


class _FakeCursor:
    def __init__(self, rows: list[dict[str, object] | None]):
        self.rows = rows
        self.executed: list[tuple[str, object]] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def execute(self, query: str, params: object = None):
        self.executed.append((query, params))

    async def fetchone(self):
        return self.rows.pop(0)


class _FakeConnection:
    def __init__(self, cursor: _FakeCursor):
        self.cursor_instance = cursor
        self.commits = 0
        self.rollbacks = 0

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    def cursor(self, **kwargs):
        return self.cursor_instance

    async def commit(self):
        self.commits += 1

    async def rollback(self):
        self.rollbacks += 1


class _FakePool:
    def __init__(self, connection: _FakeConnection):
        self.connection_instance = connection

    def connection(self):
        return self.connection_instance


def test_orientation_patch_reprocesses_ready_hls_without_generic_ready_retry() -> None:
    source = inspect.getsource(
        courses_repo.update_lesson_media_display_orientation_with_reprocess
    ).lower()

    assert "media_asset_placement_count" in source
    assert "sharedvideoassetorientationconflicterror" in source
    assert "and ma.state = 'ready'::app.media_state" in source
    assert "and ma.purpose = 'lesson_media'::app.media_purpose" in source
    assert "and ma.media_type = 'video'::app.media_type" in source
    assert "lm.display_orientation = %s::app.lesson_video_display_orientation" in source
    assert "app.canonical_worker_function_context" in source
    assert "state = 'processing'::app.media_state" in source
    assert "playback_object_path = null" in source
    assert "playback_format = null" in source
    assert "processing_attempts = 0" in source
    assert "processing_locked_at = null" in source
    assert "next_retry_at = transition.transitioned_at" in source
    assert "app.canonical_worker_requeue_failed_media_asset" in source
    assert "original_object_path =" not in source


@pytest.mark.anyio("asyncio")
async def test_repository_orientation_change_ready_hls_transitions_to_processing(
    monkeypatch,
) -> None:
    hls_path = f"media/{MEDIA_ASSET_ID}/playback/hls/index.m3u8"
    cursor = _FakeCursor(
        [
            {
                "lesson_media_id": LESSON_MEDIA_ID,
                "lesson_id": "22222222-2222-2222-2222-222222222222",
                "media_asset_id": MEDIA_ASSET_ID,
                "position": 1,
                "media_type": "video",
                "purpose": "lesson_media",
                "display_orientation": "landscape",
                "state": "ready",
                "original_object_path": f"media/{MEDIA_ASSET_ID}/source",
                "playback_object_path": hls_path,
                "playback_format": "hls",
                "media_asset_placement_count": 1,
                "preview_ready": True,
            },
            {"display_orientation": "portrait"},
            {
                "state": "processing",
                "playback_object_path": None,
                "playback_format": None,
                "processing_attempts": 0,
                "processing_locked_at": None,
                "next_retry_at": "2026-05-11T00:00:00+00:00",
            },
        ]
    )
    connection = _FakeConnection(cursor)
    monkeypatch.setattr(courses_repo, "pool", _FakePool(connection), raising=True)

    result = await courses_repo.update_lesson_media_display_orientation_with_reprocess(
        lesson_media_id=LESSON_MEDIA_ID,
        display_orientation="portrait",
    )

    assert result is not None
    assert result["display_orientation"] == "portrait"
    assert result["state"] == "processing"
    assert result["playback_object_path"] is None
    assert result["playback_format"] is None
    assert result["processing_attempts"] == 0
    assert result["original_object_path"] == f"media/{MEDIA_ASSET_ID}/source"
    assert result["reprocess_triggered"] is True
    assert result["stale_hls_asset"] == {
        "id": MEDIA_ASSET_ID,
        "purpose": "lesson_media",
        "media_type": "video",
        "playback_object_path": hls_path,
        "playback_format": "hls",
    }
    assert connection.commits == 1
    assert connection.rollbacks == 0

    executed_sql = "\n".join(query for query, _params in cursor.executed).lower()
    assert "update app.lesson_media" in executed_sql
    assert "update app.media_assets" in executed_sql
    assert "state = 'processing'::app.media_state" in executed_sql
    assert "playback_object_path = null" in executed_sql
    assert "playback_format = null" in executed_sql
    assert "original_object_path =" not in executed_sql
    assert "app.canonical_worker_function_context" in executed_sql


@pytest.mark.anyio("asyncio")
async def test_repository_orientation_change_failed_video_requeues_to_processing(
    monkeypatch,
) -> None:
    cursor = _FakeCursor(
        [
            {
                "lesson_media_id": LESSON_MEDIA_ID,
                "lesson_id": "22222222-2222-2222-2222-222222222222",
                "media_asset_id": MEDIA_ASSET_ID,
                "position": 1,
                "media_type": "video",
                "purpose": "lesson_media",
                "display_orientation": "landscape",
                "state": "failed",
                "original_object_path": f"media/{MEDIA_ASSET_ID}/source",
                "playback_object_path": None,
                "playback_format": None,
                "media_asset_placement_count": 1,
                "preview_ready": False,
            },
            {"display_orientation": "portrait"},
            {
                "state": "processing",
                "playback_object_path": None,
                "playback_format": None,
                "error_message": None,
                "failure_reason": None,
                "failure_timestamp": None,
                "processing_attempts": 0,
                "processing_locked_at": None,
                "next_retry_at": "2026-05-11T00:00:00+00:00",
            },
        ]
    )
    connection = _FakeConnection(cursor)
    monkeypatch.setattr(courses_repo, "pool", _FakePool(connection), raising=True)

    result = await courses_repo.update_lesson_media_display_orientation_with_reprocess(
        lesson_media_id=LESSON_MEDIA_ID,
        display_orientation="portrait",
    )

    assert result is not None
    assert result["display_orientation"] == "portrait"
    assert result["state"] == "processing"
    assert result["reprocess_triggered"] is True
    assert result["preview_ready"] is False
    assert result["failure_reason"] is None
    assert result["failure_timestamp"] is None
    assert result["processing_attempts"] == 0
    assert result["processing_locked_at"] is None
    assert result["next_retry_at"] == "2026-05-11T00:00:00+00:00"
    assert connection.commits == 1
    assert connection.rollbacks == 0

    executed_sql = "\n".join(query for query, _params in cursor.executed).lower()
    assert "update app.lesson_media" in executed_sql
    assert "app.canonical_worker_requeue_failed_media_asset" in executed_sql
    assert "clock_timestamp()" in executed_sql


@pytest.mark.anyio("asyncio")
async def test_repository_same_orientation_does_not_reprocess(monkeypatch) -> None:
    cursor = _FakeCursor(
        [
            {
                "lesson_media_id": LESSON_MEDIA_ID,
                "lesson_id": "22222222-2222-2222-2222-222222222222",
                "media_asset_id": MEDIA_ASSET_ID,
                "position": 1,
                "media_type": "video",
                "purpose": "lesson_media",
                "display_orientation": "portrait",
                "state": "ready",
                "original_object_path": f"media/{MEDIA_ASSET_ID}/source",
                "playback_object_path": f"media/{MEDIA_ASSET_ID}/playback/hls/index.m3u8",
                "playback_format": "hls",
                "media_asset_placement_count": 1,
                "preview_ready": True,
            },
        ]
    )
    connection = _FakeConnection(cursor)
    monkeypatch.setattr(courses_repo, "pool", _FakePool(connection), raising=True)

    result = await courses_repo.update_lesson_media_display_orientation_with_reprocess(
        lesson_media_id=LESSON_MEDIA_ID,
        display_orientation="portrait",
    )

    assert result is not None
    assert result["state"] == "ready"
    assert result["orientation_changed"] is False
    assert result["reprocess_triggered"] is False
    assert connection.commits == 1
    executed_sql = "\n".join(query for query, _params in cursor.executed).lower()
    assert "update app.lesson_media" not in executed_sql
    assert "update app.media_assets" not in executed_sql


def test_same_orientation_returns_before_reprocess_mutation() -> None:
    source = inspect.getsource(
        courses_repo.update_lesson_media_display_orientation_with_reprocess
    )

    no_change_index = source.index('if not result["orientation_changed"]')
    placement_update_index = source.index("update app.lesson_media")
    media_update_index = source.index("update app.media_assets")

    assert no_change_index < placement_update_index < media_update_index


def test_hls_artifact_invalidation_deletes_only_canonical_playback_artifacts() -> None:
    source = inspect.getsource(
        media_cleanup.delete_lesson_video_hls_playback_artifacts
    )

    assert "_hls_storage_targets_for_asset" in source
    assert "is_canonical_media_asset_hls_playlist_for_id" in source
    assert "_delete_storage_targets" in source
    assert "_asset_delete_targets" not in source
    assert "original_object_path" not in source


def test_worker_lock_does_not_select_arbitrary_lesson_media_orientation() -> None:
    source = inspect.getsource(media_assets_repo.fetch_and_lock_pending_media_assets)
    lowered = source.lower()

    assert "count(distinct lm.display_orientation)" in lowered
    assert "from app.lesson_media as lm" in lowered
    assert "where lm.media_asset_id = result.id" in lowered
    assert "order by lm.id asc" not in lowered
    assert "coalesce(" not in lowered[lowered.index("as display_orientation") - 500 :]


def test_worker_pickup_where_clause_can_match_failed_orientation_requeue() -> None:
    source = inspect.getsource(media_assets_repo.fetch_and_lock_pending_media_assets)
    lowered = source.lower()

    assert "'processing'::app.media_state" in lowered
    assert "coalesce(processing_attempts, 0) < %s::integer" in lowered
    assert "processing_locked_at is null" in lowered
    assert "coalesce(next_retry_at, now()) <= now()" in lowered
    assert "order by coalesce(next_retry_at, created_at, updated_at, now()) asc" in lowered
    assert "for update skip locked" in lowered


def test_worker_pickup_includes_teacher_identity_media() -> None:
    source = inspect.getsource(media_assets_repo.fetch_and_lock_pending_media_assets)
    lowered = source.lower()

    assert "'teacher_identity_media'::app.media_purpose" in lowered


def test_worker_pickup_includes_teacher_presence_asset_images() -> None:
    source = inspect.getsource(media_assets_repo.fetch_and_lock_pending_media_assets)
    lowered = source.lower()

    image_purpose_clause = lowered[
        lowered.index("media_type = 'image'::app.media_type") :
        lowered.index("media_type in (")
    ]

    assert "'teacher_presence_asset'::app.media_purpose" in image_purpose_clause


@pytest.mark.anyio("asyncio")
async def test_repository_orientation_change_non_video_failed_asset_not_requeued(
    monkeypatch,
) -> None:
    cursor = _FakeCursor(
        [
            {
                "lesson_media_id": LESSON_MEDIA_ID,
                "lesson_id": "22222222-2222-2222-2222-222222222222",
                "media_asset_id": MEDIA_ASSET_ID,
                "position": 1,
                "media_type": "audio",
                "purpose": "lesson_media",
                "display_orientation": None,
                "state": "failed",
                "original_object_path": f"media/{MEDIA_ASSET_ID}/source",
                "playback_object_path": None,
                "playback_format": None,
                "media_asset_placement_count": 1,
                "preview_ready": False,
            },
        ]
    )
    connection = _FakeConnection(cursor)
    monkeypatch.setattr(courses_repo, "pool", _FakePool(connection), raising=True)

    result = await courses_repo.update_lesson_media_display_orientation_with_reprocess(
        lesson_media_id=LESSON_MEDIA_ID,
        display_orientation="portrait",
    )

    assert result is None
    assert connection.commits == 1
    executed_sql = "\n".join(query for query, _params in cursor.executed).lower()
    assert "update app.lesson_media" not in executed_sql
    assert "app.canonical_worker_requeue_failed_media_asset" not in executed_sql


@pytest.mark.anyio("asyncio")
async def test_repository_resolves_uniform_portrait_encode_orientation(
    monkeypatch,
) -> None:
    cursor = _FakeCursor(
        [
            {
                "placement_count": 2,
                "orientation_count": 1,
                "display_orientation": "portrait",
            }
        ]
    )
    connection = _FakeConnection(cursor)
    monkeypatch.setattr(media_assets_repo, "pool", _FakePool(connection), raising=True)

    result = await media_assets_repo.resolve_lesson_video_encode_orientation(
        MEDIA_ASSET_ID
    )

    assert result == {
        "media_asset_id": MEDIA_ASSET_ID,
        "placement_count": 2,
        "orientation_count": 1,
        "display_orientation": "portrait",
        "resolution": "canonical_placement",
    }


@pytest.mark.anyio("asyncio")
async def test_repository_encode_orientation_fallback_only_when_no_placement(
    monkeypatch,
) -> None:
    cursor = _FakeCursor(
        [
            {
                "placement_count": 0,
                "orientation_count": 0,
                "display_orientation": None,
            }
        ]
    )
    connection = _FakeConnection(cursor)
    monkeypatch.setattr(media_assets_repo, "pool", _FakePool(connection), raising=True)

    result = await media_assets_repo.resolve_lesson_video_encode_orientation(
        MEDIA_ASSET_ID
    )

    assert result == {
        "media_asset_id": MEDIA_ASSET_ID,
        "placement_count": 0,
        "orientation_count": 0,
        "display_orientation": None,
        "resolution": "missing_placement",
    }


@pytest.mark.anyio("asyncio")
async def test_repository_blocks_conflicting_encode_orientation(monkeypatch) -> None:
    cursor = _FakeCursor(
        [
            {
                "placement_count": 2,
                "orientation_count": 2,
                "display_orientation": "landscape",
            }
        ]
    )
    connection = _FakeConnection(cursor)
    monkeypatch.setattr(media_assets_repo, "pool", _FakePool(connection), raising=True)

    with pytest.raises(media_assets_repo.MediaAssetOrientationConflictError):
        await media_assets_repo.resolve_lesson_video_encode_orientation(MEDIA_ASSET_ID)


def test_worker_hls_orientation_uses_source_stream_authority() -> None:
    source = inspect.getsource(worker._transcode_lesson_video_hls_asset)

    assert "resolve_lesson_video_encode_orientation" not in source
    assert "_hls_expected_output_dimensions_from_source" in source
    assert "_display_orientation_from_dimensions" in source


def test_runtime_resolver_masks_stale_playback_for_processing_assets() -> None:
    source = inspect.getsource(
        media_resolver_service.MediaResolverService._resolve_row
    )

    not_ready_index = source.index('if media_state != "ready"')
    storage_mask_index = source.index("storage_path=None", not_ready_index)
    playable_index = source.index("is_playable=False", not_ready_index)

    assert not_ready_index < storage_mask_index < playable_index


def test_generic_ready_media_retry_remains_blocked() -> None:
    source = inspect.getsource(media_assets_repo.retry_media_processing)

    assert 'current_state == "ready"' in source
    assert "ready media retry is not allowed" in source
    assert "update_lesson_media_display_orientation_with_reprocess" not in source
