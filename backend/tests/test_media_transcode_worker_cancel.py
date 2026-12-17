import asyncio

import pytest

from app.services import media_transcode_worker as worker

pytestmark = pytest.mark.anyio("asyncio")


async def test_worker_reschedules_locked_batch_on_cancel(monkeypatch):
    batch = [{"id": "a"}, {"id": "b"}]

    async def fake_fetch_and_lock_pending_media_assets(*, limit, max_attempts):
        return batch

    async def fake_list_pending_media_assets_missing_source(*, limit, max_attempts):
        return []

    rescheduled: list[str] = []

    async def fake_defer_media_asset_processing(*, media_id):
        rescheduled.append(str(media_id))

    async def fake_process_asset(asset):
        raise asyncio.CancelledError

    monkeypatch.setattr(
        worker.media_assets_repo,
        "fetch_and_lock_pending_media_assets",
        fake_fetch_and_lock_pending_media_assets,
        raising=True,
    )
    monkeypatch.setattr(
        worker.media_assets_repo,
        "list_pending_media_assets_missing_source",
        fake_list_pending_media_assets_missing_source,
        raising=True,
    )
    monkeypatch.setattr(
        worker.media_assets_repo,
        "defer_media_asset_processing",
        fake_defer_media_asset_processing,
        raising=True,
    )
    monkeypatch.setattr(worker, "_process_asset", fake_process_asset, raising=True)

    await worker._poll_loop()

    assert set(rescheduled) == {"a", "b"}


async def test_worker_poll_loop_enters_processing_for_locked_uploaded_video(monkeypatch):
    locked_video = {
        "id": "video-asset-1",
        "media_type": "video",
        "purpose": "lesson_media",
        "state": "processing",
        "processing_attempts": 0,
    }
    processed: list[dict] = []
    rescheduled: list[str] = []

    async def fake_fetch_and_lock_pending_media_assets(*, limit, max_attempts):
        return [locked_video]

    async def fake_list_pending_media_assets_missing_source(*, limit, max_attempts):
        return []

    async def fake_defer_media_asset_processing(*, media_id):
        rescheduled.append(str(media_id))

    async def fake_process_asset(asset):
        processed.append(asset)
        raise asyncio.CancelledError

    monkeypatch.setattr(
        worker.media_assets_repo,
        "fetch_and_lock_pending_media_assets",
        fake_fetch_and_lock_pending_media_assets,
        raising=True,
    )
    monkeypatch.setattr(
        worker.media_assets_repo,
        "list_pending_media_assets_missing_source",
        fake_list_pending_media_assets_missing_source,
        raising=True,
    )
    monkeypatch.setattr(
        worker.media_assets_repo,
        "defer_media_asset_processing",
        fake_defer_media_asset_processing,
        raising=True,
    )
    monkeypatch.setattr(worker, "_process_asset", fake_process_asset, raising=True)

    await worker._poll_loop()

    assert processed == [locked_video]
    assert processed[0]["media_type"] == "video"
    assert processed[0]["purpose"] == "lesson_media"
    assert processed[0]["state"] == "processing"
    assert rescheduled == ["video-asset-1"]
