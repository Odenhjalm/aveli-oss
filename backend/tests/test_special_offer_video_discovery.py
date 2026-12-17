"""Check offer video fields in public projections."""

from __future__ import annotations

import pytest

from app import db
from app.repositories import special_offers as special_offers_repo
from app.services import discovery_projection_service as service
from app.services import special_offer_public_openability_service as openability

from .test_special_offer_discovery_projection import (
    _install_projection_fakes,
    _offer_course_rows,
    _offer_row,
    _uuid,
)
from .test_special_offer_video_worker import (  # noqa: F401 - pytest fixtures
    _canonical_object_paths,
    moderation,
    run_worker,
    seed_offer,
    short_video,
    substrate,
    upload_source,
)

pytestmark = pytest.mark.anyio

VIDEO_MEDIA_ID = _uuid(4242)
VIDEO_PATH = f"media/{VIDEO_MEDIA_ID}/playback/hls/index.m3u8"
FORBIDDEN_PUBLIC_WORDS = (
    "playback_object_path",
    "original_object_path",
    "course-media",
    "/source",
    "moderation",
    "binding",
    "bucket",
)


def _with_video(row: dict) -> dict:
    return {
        **row,
        "current_video_media_asset_id": str(VIDEO_MEDIA_ID),
        "current_video_playback_object_path": VIDEO_PATH,
    }


def _without_video(row: dict) -> dict:
    return {**row, "current_video_media_asset_id": None, "current_video_playback_object_path": None}


async def test_package_view_carries_the_governed_video_form_and_nothing_else(monkeypatch):
    await _install_projection_fakes(monkeypatch, offer_row=_with_video(_offer_row()))
    payload = (await service.read_special_offer_package_view(_uuid(1))).model_dump(mode="json")

    assert payload["item"]["video"] == {
        "media_id": str(VIDEO_MEDIA_ID),
        "state": "ready",
        "resolved_url": f"https://media.test/{VIDEO_PATH}",
    }
    video_text = str(payload["item"]["video"]).lower()
    for word in FORBIDDEN_PUBLIC_WORDS:
        assert word not in video_text, word


async def test_package_view_without_video_renders_exactly_as_before(monkeypatch):
    await _install_projection_fakes(monkeypatch, offer_row=_offer_row())
    legacy = (await service.read_special_offer_package_view(_uuid(1))).model_dump(mode="json")
    await _install_projection_fakes(monkeypatch, offer_row=_without_video(_offer_row()))
    plain = (await service.read_special_offer_package_view(_uuid(1))).model_dump(mode="json")
    await _install_projection_fakes(monkeypatch, offer_row=_with_video(_offer_row()))
    with_video = (await service.read_special_offer_package_view(_uuid(1))).model_dump(mode="json")

    assert legacy["item"]["video"] is None and plain["item"]["video"] is None
    assert legacy == plain
    # The video adds one field. The image, readiness, CTA and structure are the same.
    for key in ("image", "readiness", "cta", "checkout_ready", "checkout_available", "access"):
        assert with_video["item"][key] == plain["item"][key], key
    assert with_video["courses"] == plain["courses"]


async def test_package_preview_and_discovery_items_share_the_video_field(monkeypatch):
    await _install_projection_fakes(monkeypatch, offer_row=_with_video(_offer_row()))
    preview = (await service.read_special_offer_package_preview(_uuid(1))).model_dump(mode="json")
    assert preview["item"]["video"]["media_id"] == str(VIDEO_MEDIA_ID)

    feed = (await service.read_typed_discovery_feed(surface="course_catalog", limit=12)).model_dump(mode="json")
    offers = [item for item in feed["items"] if item["type"] == "special_offer"]
    assert len(offers) == 1 and offers[0]["video"]["state"] == "ready"


def test_openability_does_not_read_the_video():
    row = _offer_row()
    plain = openability.evaluate_loaded(_without_video(row), _offer_course_rows(), None)
    with_video = openability.evaluate_loaded(_with_video(row), _offer_course_rows(), None)
    assert plain.openable == with_video.openable
    assert plain.blocker_code == with_video.blocker_code


async def test_discovery_candidate_sql_reads_the_current_video_in_the_same_query(
    substrate, short_video, monkeypatch
):
    moderation(monkeypatch, "approved")
    seeded = await seed_offer()
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        before = await special_offers_repo.get_special_offer_discovery_candidate(conn, seeded["offer_id"])
    assert before["current_video_media_asset_id"] is None
    assert before["current_video_playback_object_path"] is None

    media_id = await upload_source(substrate, seeded, short_video)
    await run_worker(media_id)
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        after = await special_offers_repo.get_special_offer_discovery_candidate(conn, seeded["offer_id"])
    assert after["current_video_media_asset_id"] == media_id
    assert after["current_video_playback_object_path"] == f"media/{media_id}/playback/hls/index.m3u8"
    # Readiness and the image columns are what they were without the video.
    for key, value in before.items():
        if not key.startswith("current_video_"):
            assert after[key] == value, key


def test_both_candidate_queries_join_the_current_binding_view_once():
    import inspect

    for fn in (
        special_offers_repo.get_special_offer_discovery_candidate,
        special_offers_repo.list_special_offer_discovery_candidates,
    ):
        source = inspect.getsource(fn)
        assert source.count("LEFT JOIN app.special_offer_video_current_binding AS vb") == 1, fn.__name__
        assert "current_video_media_asset_id" in source and "current_video_playback_object_path" in source
