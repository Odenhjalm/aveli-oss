"""Check the teacher video routes, upload and completion flows."""

from __future__ import annotations

from uuid import uuid4

import pytest
from psycopg.rows import dict_row

from app import db
from app.config import settings

from .test_special_offer_video_worker import (  # noqa: F401 - pytest fixtures
    _canonical_object_paths,
    moderation,
    run_worker,
    seed_offer,
    short_video,
    substrate,
)
from .utils import register_user

pytestmark = pytest.mark.anyio

UPLOAD_URL_FIELDS = {
    "media_asset_id",
    "asset_state",
    "upload_session_id",
    "upload_endpoint",
    "upload_method",
    "upload_headers",
    "expires_at",
    "completion_endpoint",
}


async def _teacher(async_client) -> tuple[dict[str, str], str]:
    _, user_id, email = await register_user(async_client)
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                "update app.auth_subjects set onboarding_state = 'completed', role = 'teacher' where user_id = %s",
                (user_id,),
            )
            await cur.execute(
                """
                insert into app.memberships (
                  membership_id, user_id, status, effective_at, expires_at, source, created_at, updated_at
                ) values (%s, %s, 'active', now(), now() + interval '30 days', 'purchase', now(), now())
                on conflict (user_id) do update
                set status = 'active', expires_at = now() + interval '30 days', updated_at = now()
                """,
                (str(uuid4()), user_id),
            )
        await conn.commit()
    login = await async_client.post("/auth/login", json={"email": email, "password": "Secret123!"})
    assert login.status_code == 200, login.text
    return {"Authorization": f"Bearer {login.json()['access_token']}"}, str(user_id)


async def _offer_for(teacher_id: str) -> str:
    return (await seed_offer(teacher_id))["offer_id"]


def _url(offer_id: str, suffix: str) -> str:
    return f"/api/teachers/special-offers/{offer_id}/video{suffix}"


async def _media(media_id: str) -> dict:
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                "select ma.purpose::text as purpose, ma.media_type::text as media_type, ma.state::text as state, "
                "ma.owner_user_id::text as owner_user_id, ma.original_object_path, v.special_offer_id::text as offer_id "
                "from app.media_assets ma left join app.special_offer_videos v on v.media_asset_id = ma.id "
                "where ma.id = %s",
                (media_id,),
            )
            return dict(await cur.fetchone())


async def _upload_url(async_client, headers, offer_id, **overrides):
    body = {"filename": "film.mp4", "mime_type": "video/mp4", "size_bytes": 1024, **overrides}
    return await async_client.post(_url(offer_id, "/upload-url"), headers=headers, json=body)


async def test_upload_url_creates_teacher_owned_media_and_video_record_in_lesson_shape(async_client, substrate):
    headers, teacher_id = await _teacher(async_client)
    offer_id = await _offer_for(teacher_id)

    response = await _upload_url(async_client, headers, offer_id)
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == UPLOAD_URL_FIELDS
    assert body["asset_state"] == "pending_upload" and body["upload_method"] == "PUT"
    assert body["upload_session_id"] == body["media_asset_id"]
    assert body["completion_endpoint"] == f"/api/media-assets/{body['media_asset_id']}/upload-completion"
    assert body["upload_endpoint"].startswith(f"local-substrate://{settings.media_source_bucket}/")
    media = await _media(body["media_asset_id"])
    assert media == {
        "purpose": "special_offer_video",
        "media_type": "video",
        "state": "pending_upload",
        "owner_user_id": teacher_id,
        "original_object_path": f"media/{body['media_asset_id']}/source",
        "offer_id": offer_id,
    }

    status = await async_client.get(_url(offer_id, "/status"), headers=headers)
    assert status.status_code == 200
    assert status.json() == {"state": "pending_upload", "video": None, "blocked_reason": None, "failure_reason": None}


async def test_upload_url_requires_video_mime_size_limit_and_open_offer(async_client, substrate, monkeypatch):
    headers, teacher_id = await _teacher(async_client)
    offer_id = await _offer_for(teacher_id)

    wrong_mime = await _upload_url(async_client, headers, offer_id, filename="bild.png", mime_type="image/png")
    assert wrong_mime.status_code == 415

    monkeypatch.setattr(settings, "special_offer_video_max_bytes", 1000)
    too_large = await _upload_url(async_client, headers, offer_id, size_bytes=1001)
    assert too_large.status_code == 413
    assert too_large.json()["detail"]["error_code"] == "special_offer_video_too_large"

    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute("update app.special_offers set lifecycle_status = 'archived' where id = %s", (offer_id,))
        await conn.commit()
    archived = await _upload_url(async_client, headers, offer_id, size_bytes=10)
    assert archived.status_code == 409
    assert archived.json()["detail"]["error_code"] == "offer_not_active"
    status = await async_client.get(_url(offer_id, "/status"), headers=headers)
    assert status.json()["blocked_reason"] == "offer_not_active"


async def test_another_teacher_reaches_none_of_the_three_routes_nor_the_bytes_path(async_client, substrate):
    owner_headers, owner_id = await _teacher(async_client)
    other_headers, _ = await _teacher(async_client)
    offer_id = await _offer_for(owner_id)

    created = await _upload_url(async_client, owner_headers, offer_id)
    media_id = created.json()["media_asset_id"]

    # The offer gate answers as if the offer did not exist (the key-art gate's 404).
    assert (await _upload_url(async_client, other_headers, offer_id)).status_code == 404
    assert (await async_client.get(_url(offer_id, "/status"), headers=other_headers)).status_code == 404
    assert (await async_client.delete(_url(offer_id, ""), headers=other_headers)).status_code == 404
    # The canonical bytes path refuses a media asset the caller does not own.
    completion = await async_client.post(
        f"/api/media-assets/{media_id}/upload-completion", headers=other_headers, json={}
    )
    assert completion.status_code == 403
    assert (await _media(media_id))["state"] == "pending_upload"


async def test_status_walks_the_upload_to_ready_and_remove_returns_none(
    async_client, substrate, short_video, monkeypatch
):
    moderation(monkeypatch, "approved")
    headers, teacher_id = await _teacher(async_client)
    offer_id = await _offer_for(teacher_id)

    created = (await _upload_url(async_client, headers, offer_id, size_bytes=len(short_video))).json()
    media_id = created["media_asset_id"]
    bucket, path = created["upload_endpoint"].split("://", 1)[1].split("/", 1)
    await substrate.put(bucket, path, short_video, "video/mp4")

    completion = await async_client.post(created["completion_endpoint"], headers=headers, json={})
    assert completion.status_code == 200, completion.text
    assert completion.json() == {"media_asset_id": media_id, "asset_state": "uploaded"}
    assert (await async_client.get(_url(offer_id, "/status"), headers=headers)).json()["state"] == "uploaded"

    await run_worker(media_id)
    ready = (await async_client.get(_url(offer_id, "/status"), headers=headers)).json()
    assert ready["state"] == "ready"
    assert ready["video"]["media_id"] == media_id and ready["video"]["state"] == "ready"
    assert ready["video"]["resolved_url"].endswith(f"/public/{settings.media_public_bucket}/media/{media_id}/playback/hls/index.m3u8")

    removed = await async_client.delete(_url(offer_id, ""), headers=headers)
    assert removed.status_code == 200
    assert removed.json() == {"state": "none", "video": None, "blocked_reason": None, "failure_reason": None}
    assert (await _media(media_id))["state"] == "deleted"
    assert substrate.objects(settings.media_public_bucket, f"media/{media_id}/") == []


async def test_execution_payload_carries_the_governed_video_form(async_client, substrate, short_video, monkeypatch):
    from app.services import special_offer_video_service as video_service

    moderation(monkeypatch, "approved")
    headers, teacher_id = await _teacher(async_client)
    offer_id = await _offer_for(teacher_id)
    assert await video_service.read_current_video_payload(db.pool, special_offer_id=offer_id) is None
    empty = await async_client.get(f"/api/teachers/special-offers/{offer_id}/execution", headers=headers)
    assert empty.status_code == 200, empty.text
    assert empty.json()["video"] is None
    readiness_keys = ("campaign_ready", "campaign_eligible", "state_hash", "image_current", "usable_image", "prepared")
    without_video = {key: empty.json()[key] for key in readiness_keys}

    created = (await _upload_url(async_client, headers, offer_id, size_bytes=len(short_video))).json()
    bucket, path = created["upload_endpoint"].split("://", 1)[1].split("/", 1)
    await substrate.put(bucket, path, short_video, "video/mp4")
    assert (await async_client.post(created["completion_endpoint"], headers=headers, json={})).status_code == 200
    await run_worker(created["media_asset_id"])

    payload = await video_service.read_current_video_payload(db.pool, special_offer_id=offer_id)
    execution = await async_client.get(f"/api/teachers/special-offers/{offer_id}/execution", headers=headers)
    assert execution.status_code == 200, execution.text
    assert execution.json()["video"] == payload
    assert set(payload) == {"media_id", "state", "resolved_url"}
    assert payload["media_id"] == created["media_asset_id"] and payload["state"] == "ready"
    assert {key: execution.json()[key] for key in readiness_keys} == without_video
    source = (await _media(created["media_asset_id"]))["original_object_path"]
    assert source not in payload["resolved_url"] and settings.media_source_bucket not in payload["resolved_url"]


async def test_upload_url_rejects_unknown_fields(async_client, substrate):
    headers, teacher_id = await _teacher(async_client)
    offer_id = await _offer_for(teacher_id)
    response = await _upload_url(async_client, headers, offer_id, purpose="lesson_media")
    assert response.status_code == 422
