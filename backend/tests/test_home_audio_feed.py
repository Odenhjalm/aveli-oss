import asyncio
from datetime import datetime, timedelta, timezone
import logging
import uuid

import pytest
from fastapi import HTTPException, status

from app import db, models
from app.auth import create_access_token
from app.middleware.request_context import PAYLOAD_BYTES_HEADER, STARTUP_TRACE_HEADER
from app.repositories import courses as courses_repo
from app.repositories import media_assets as media_assets_repo
from app.services import home_audio_service


class _StaticUrl:
    def __init__(self, value: str):
        self._value = value

    def unicode_string(self) -> str:
        return self._value


@pytest.fixture(autouse=True)
def _homeplayer_logo_public_storage_url(monkeypatch):
    monkeypatch.setattr(
        home_audio_service.settings,
        "supabase_url",
        _StaticUrl("https://storage.test"),
        raising=False,
    )


def _auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _register_user(
    async_client,
    *,
    email: str,
    password: str,
    display_name: str,
) -> tuple[dict[str, str], str]:
    del async_client, password
    user_id = str(uuid.uuid4())
    membership_id = str(uuid.uuid4())
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                INSERT INTO auth.users (id, email, encrypted_password, created_at, updated_at)
                VALUES (%s::uuid, %s, %s, now(), now())
                """,
                (user_id, email.strip().lower(), "test-hash"),
            )
            await cur.execute(
                """
                INSERT INTO app.auth_subjects (
                  user_id,
                  onboarding_state,
                  role
                )
                VALUES (%s::uuid, 'completed', 'learner')
                """,
                (user_id,),
            )
            await cur.execute(
                """
                INSERT INTO app.profiles (
                  user_id,
                  display_name,
                  bio,
                  avatar_media_id,
                  created_at,
                  updated_at
                )
                VALUES (%s::uuid, %s, null, null, now(), now())
                """,
                (user_id, display_name),
            )
            await cur.execute(
                """
                INSERT INTO app.memberships (
                  membership_id,
                  user_id,
                  status,
                  effective_at,
                  source,
                  created_at,
                  updated_at
                )
                VALUES (%s::uuid, %s::uuid, 'active', now(), 'purchase', now(), now())
                """,
                (membership_id, user_id),
            )
            await conn.commit()

    return _auth_header(create_access_token(user_id)), user_id


async def _promote_to_teacher(user_id: str) -> None:
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                UPDATE app.auth_subjects
                   SET role = 'teacher'
                 WHERE user_id = %s
                """,
                (user_id,),
            )
            await conn.commit()


async def _insert_published_course(*, owner_id: str, slug: str, title: str) -> str:
    course_id = str(uuid.uuid4())
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                INSERT INTO app.courses (
                  id,
                  teacher_id,
                  title,
                  slug,
                  course_group_id,
                  group_position,
                  visibility,
                  content_ready,
                  required_enrollment_source,
                  price_amount_cents,
                  stripe_product_id,
                  active_stripe_price_id,
                  sellable,
                  drip_enabled,
                  drip_interval_days
                )
                VALUES (
                  %s::uuid,
                  %s::uuid,
                  %s,
                  %s,
                  %s::uuid,
                  0,
                  'public'::app.course_visibility,
                  true,
                  'purchase'::app.course_enrollment_source,
                  1000,
                  %s,
                  %s,
                  true,
                  false,
                  null
                )
                RETURNING id
                """,
                (
                    course_id,
                    owner_id,
                    title,
                    slug,
                    str(uuid.uuid4()),
                    f"prod_{uuid.uuid4().hex[:12]}",
                    f"price_{uuid.uuid4().hex[:12]}",
                ),
            )
            row = await cur.fetchone()
            await conn.commit()
    return str(row[0])


async def _insert_media_asset(
    *,
    owner_id: str,
    media_type: str,
    purpose: str,
    state: str,
    original_object_path: str,
    ingest_format: str,
    course_id: str | None = None,
    lesson_id: str | None = None,
    original_content_type: str | None = None,
    original_filename: str | None = None,
    original_size_bytes: int | None = None,
    storage_bucket: str = "course-media",
) -> dict:
    media_asset_id = str(uuid.uuid4())
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                INSERT INTO app.media_assets (
                  id,
                  owner_id,
                  course_id,
                  lesson_id,
                  media_type,
                  ingest_format,
                  original_object_path,
                  original_content_type,
                  original_filename,
                  original_size_bytes,
                  storage_bucket,
                  state,
                  purpose
                )
                VALUES (
                  %s::uuid,
                  %s::uuid,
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
                  %s
                )
                """,
                (
                    media_asset_id,
                    owner_id,
                    course_id,
                    lesson_id,
                    media_type,
                    ingest_format,
                    original_object_path,
                    original_content_type,
                    original_filename,
                    original_size_bytes,
                    storage_bucket,
                    state,
                    purpose,
                ),
            )
            await conn.commit()
    asset = await media_assets_repo.get_media_asset_access(media_asset_id)
    assert asset is not None
    return asset


async def _create_lesson_audio_source(
    *,
    owner_id: str,
    course_id: str,
    lesson_title: str,
    media_state: str,
    broken_ready: bool = False,
) -> tuple[str, dict, dict]:
    lesson = await courses_repo.create_lesson(
        course_id,
        title=lesson_title,
        position=0,
        is_intro=False,
    )
    assert lesson
    lesson_id = str(lesson["id"])

    initial_state = "uploaded" if media_state == "ready" else media_state
    asset = await _insert_media_asset(
        owner_id=owner_id,
        media_type="audio",
        purpose="lesson_audio",
        state=initial_state,
        original_object_path=f"media/source/audio/courses/{course_id}/{uuid.uuid4().hex}.wav",
        ingest_format="wav",
        course_id=course_id,
        lesson_id=lesson_id,
        original_content_type="audio/wav",
        original_filename="lesson.wav",
        original_size_bytes=128,
    )
    assert asset

    if media_state == "ready":
        if broken_ready:
            async with db.pool.connection() as conn:  # type: ignore[attr-defined]
                async with conn.cursor() as cur:  # type: ignore[attr-defined]
                    await cur.execute(
                        """
                        UPDATE app.media_assets
                           SET state = 'ready',
                               updated_at = now()
                         WHERE id = %s::uuid
                        """,
                        (str(asset["id"]),),
                    )
                    await conn.commit()
        else:
            await media_assets_repo._call_canonical_worker_transition(
                str(asset["id"]),
                target_state="processing",
            )
            await media_assets_repo.mark_media_asset_ready_from_worker(
                media_id=str(asset["id"]),
                playback_object_path=(
                    f"media/derived/audio/courses/{course_id}/{uuid.uuid4().hex}.mp3"
                ),
                playback_format="mp3",
                duration_seconds=12,
                codec="mp3",
                playback_storage_bucket="course-media",
            )

    lesson_media = await models.add_lesson_media_entry(
        lesson_id=lesson_id,
        kind="audio",
        storage_path=None,
        storage_bucket="course-media",
        media_id=None,
        media_asset_id=str(asset["id"]),
        position=1,
        duration_seconds=None,
    )
    assert lesson_media
    return lesson_id, asset, lesson_media


async def _create_home_audio_asset(
    *,
    owner_id: str,
    media_state: str,
    broken_ready: bool = False,
) -> dict:
    initial_state = "uploaded" if media_state == "ready" else media_state
    asset = await _insert_media_asset(
        owner_id=owner_id,
        media_type="audio",
        purpose="home_player_audio",
        state=initial_state,
        original_object_path=f"media/source/audio/home/{uuid.uuid4().hex}.wav",
        ingest_format="wav",
        original_content_type="audio/wav",
        original_filename="home.wav",
        original_size_bytes=256,
    )
    assert asset

    if media_state == "ready":
        if broken_ready:
            async with db.pool.connection() as conn:  # type: ignore[attr-defined]
                async with conn.cursor() as cur:  # type: ignore[attr-defined]
                    await cur.execute(
                        """
                        UPDATE app.media_assets
                           SET state = 'ready',
                               updated_at = now()
                         WHERE id = %s::uuid
                        """,
                        (str(asset["id"]),),
                    )
                    await conn.commit()
        else:
            await media_assets_repo._call_canonical_worker_transition(
                str(asset["id"]),
                target_state="processing",
            )
            await media_assets_repo.mark_media_asset_ready_from_worker(
                media_id=str(asset["id"]),
                playback_object_path=f"media/derived/audio/home/{uuid.uuid4().hex}.mp3",
                playback_format="mp3",
                duration_seconds=91,
                codec="mp3",
                playback_storage_bucket="course-media",
            )

    return asset


def _find_item_by_media_id(items: list[dict], media_asset_id: str) -> dict | None:
    return next(
        (
            item
            for item in items
            if str((item.get("media") or {}).get("media_id") or "") == media_asset_id
        ),
        None,
    )


def _assert_no_legacy_home_audio_fields(item: dict) -> None:
    for field in (
        "id",
        "runtime_media_id",
        "playback_state",
        "failure_reason",
        "media_state",
        "content_type",
        "is_playable",
        "media_asset_id",
        "media_id",
        "storage_bucket",
        "storage_path",
        "signed_url",
        "download_url",
    ):
        assert field not in item


async def _fake_media_asset_access_map(
    media_asset_ids,
) -> dict[str, dict[str, str]]:
    return {media_asset_id: {"id": media_asset_id} for media_asset_id in media_asset_ids}


def _source_timestamp(*, minutes_ago: int = 0) -> datetime:
    return datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)


def test_home_audio_candidate_rotation_is_time_bucketed_and_stable():
    candidates = [{"title": f"Track {index}"} for index in range(5)]

    first_bucket = home_audio_service._rotate_home_audio_candidates(
        list(candidates),
        limit=2,
        now=datetime.fromtimestamp(0, tz=timezone.utc),
    )
    second_bucket = home_audio_service._rotate_home_audio_candidates(
        list(candidates),
        limit=2,
        now=datetime.fromtimestamp(
            home_audio_service._HOME_AUDIO_ROTATION_INTERVAL_SECONDS,
            tz=timezone.utc,
        ),
    )

    assert [row["title"] for row in first_bucket] == [
        "Track 0",
        "Track 1",
        "Track 2",
        "Track 3",
        "Track 4",
    ]
    assert [row["title"] for row in second_bucket] == [
        "Track 2",
        "Track 3",
        "Track 4",
        "Track 0",
        "Track 1",
    ]


@pytest.mark.anyio("asyncio")
async def test_home_audio_requires_auth(async_client):
    resp = await async_client.get("/home/audio")
    assert resp.status_code == 401
    assert resp.json() == {
        "status": "error",
        "error_code": "home_audio_access_failed",
        "message": "Du har inte behörighet att öppna Home-spelarens ljud.",
    }


@pytest.mark.anyio("asyncio")
async def test_home_upload_direct_storage_route_is_absent(async_client):
    resp = await async_client.get(f"/home/uploads/{uuid.uuid4()}")
    assert resp.status_code == 404


@pytest.mark.anyio("asyncio")
async def test_home_audio_returns_items_with_canonical_nested_media(
    async_client, monkeypatch
):
    teacher_headers, teacher_id = await _register_user(
        async_client,
        email=f"home_audio_owner_{uuid.uuid4().hex[:6]}@example.org",
        password="Passw0rd!",
        display_name="Home Audio Owner",
    )
    await _promote_to_teacher(teacher_id)

    slug = f"home-audio-{uuid.uuid4().hex[:8]}"
    course_id = str(uuid.uuid4())
    lesson_id = str(uuid.uuid4())
    media_asset_id = str(uuid.uuid4())
    accessible_users = {teacher_id}
    course_link_rows = [
        {
            "teacher_id": teacher_id,
            "title": "Home track",
            "created_at": _source_timestamp(minutes_ago=5),
            "teacher_name": "Home Audio Owner",
            "lesson_id": lesson_id,
            "course_id": course_id,
            "lesson_title": "Lesson",
            "course_title": "Home Audio Course",
            "course_slug": slug,
            "media_asset_id": media_asset_id,
            "media_state": "processing",
        }
    ]

    async def fake_list_direct_uploads(*, limit: int = 100):
        return []

    async def fake_list_course_links(*, limit: int = 100):
        return list(course_link_rows[:limit])

    async def fake_read_access(user_id: str, candidate_lesson_id: str):
        assert candidate_lesson_id == lesson_id
        return {
            "lesson": {"id": lesson_id},
            "can_access": user_id in accessible_users,
        }

    async def fake_resolve_media_asset_playback_from_asset(
        *, media_asset_id: str, media_asset: dict | None
    ):
        assert media_asset_id == course_link_rows[0]["media_asset_id"]
        assert media_asset == {"id": media_asset_id}
        return {"resolved_url": "https://stream.local/home-track.mp3"}

    monkeypatch.setattr(
        home_audio_service.home_audio_runtime_repo,
        "list_home_audio_direct_upload_sources",
        fake_list_direct_uploads,
        raising=True,
    )
    monkeypatch.setattr(
        home_audio_service.home_audio_runtime_repo,
        "list_home_audio_course_link_sources",
        fake_list_course_links,
        raising=True,
    )
    monkeypatch.setattr(
        home_audio_service.courses_service,
        "read_canonical_lesson_access",
        fake_read_access,
        raising=True,
    )
    monkeypatch.setattr(
        home_audio_service.media_assets_repo,
        "get_media_asset_access_map",
        _fake_media_asset_access_map,
        raising=True,
    )
    monkeypatch.setattr(
        home_audio_service.lesson_playback_service,
        "resolve_media_asset_playback_from_asset",
        fake_resolve_media_asset_playback_from_asset,
        raising=True,
    )

    teacher_resp = await async_client.get(
        "/home/audio",
        headers=teacher_headers,
        params={"limit": 50},
    )
    assert teacher_resp.status_code == 200, teacher_resp.text
    payload = teacher_resp.json()
    assert set(payload) == {"items", "homeplayer_logo", "text_bundle"}
    assert payload["homeplayer_logo"] == {
        "closed": {
            "asset_key": "homeplayer_logo_closed",
            "resolved_url": (
                "https://storage.test/storage/v1/object/public/public-media/"
                "brand/logos/v2-20261105/aveli-logo-original.png"
            ),
        },
        "open": {
            "asset_key": "homeplayer_logo_open",
            "resolved_url": (
                "https://storage.test/storage/v1/object/public/public-media/"
                "brand/logos/v2-20261105/aveli-logo-original.png"
            ),
        },
    }
    assert payload["text_bundle"]["home.audio.section_title"]["value"] == (
        "Ljud i Home-spelaren"
    )
    assert payload["text_bundle"]["home.audio.load_failed_error"][
        "authority_class"
    ] == ("backend_error_text")
    item = _find_item_by_media_id(payload.get("items") or [], media_asset_id)
    assert item, payload
    assert item["source_type"] == "course_link"
    assert item["title"] == "Home track"
    assert item["lesson_title"] == "Lesson"
    assert item["course_id"] == course_id
    assert item["course_title"] == "Home Audio Course"
    assert item["course_slug"] == slug
    assert item["teacher_id"] == teacher_id
    assert item["media"]["media_id"] == media_asset_id
    assert item["media"]["state"] == "processing"
    _assert_no_legacy_home_audio_fields(item)

    other_headers, other_user_id = await _register_user(
        async_client,
        email=f"home_audio_other_{uuid.uuid4().hex[:6]}@example.com",
        password="Passw0rd!",
        display_name="Home Audio Other",
    )
    other_resp = await async_client.get(
        "/home/audio",
        headers=other_headers,
        params={"limit": 50},
    )
    assert other_resp.status_code == 200, other_resp.text
    assert (
        _find_item_by_media_id(other_resp.json().get("items") or [], media_asset_id)
        is None
    )

    accessible_users.add(other_user_id)
    enrolled_resp = await async_client.get(
        "/home/audio",
        headers=other_headers,
        params={"limit": 50},
    )
    assert enrolled_resp.status_code == 200, enrolled_resp.text
    enrolled_item = _find_item_by_media_id(
        enrolled_resp.json().get("items") or [],
        media_asset_id,
    )
    assert enrolled_item
    assert enrolled_item["media"]["media_id"] == media_asset_id

    course_link_rows[0]["media_state"] = "ready"

    ready_resp = await async_client.get(
        "/home/audio",
        headers=teacher_headers,
        params={"limit": 50},
    )
    assert ready_resp.status_code == 200, ready_resp.text
    ready_item = _find_item_by_media_id(
        ready_resp.json().get("items") or [],
        media_asset_id,
    )
    assert ready_item
    assert ready_item["media"]["state"] == "ready"
    assert ready_item["media"]["resolved_url"] == "https://stream.local/home-track.mp3"
    assert lesson_id


@pytest.mark.anyio("asyncio")
async def test_home_audio_direct_upload_is_global_and_uses_media_asset_identity_only(
    async_client, monkeypatch
):
    teacher_headers, teacher_id = await _register_user(
        async_client,
        email=f"home_audio_direct_{uuid.uuid4().hex[:6]}@example.org",
        password="Passw0rd!",
        display_name="Home Audio Direct",
    )
    await _promote_to_teacher(teacher_id)

    media_asset_id = str(uuid.uuid4())
    direct_rows = [
        {
            "teacher_id": teacher_id,
            "title": "Direct track",
            "created_at": _source_timestamp(minutes_ago=1),
            "teacher_name": "Home Audio Direct",
            "media_asset_id": media_asset_id,
            "media_state": "ready",
        }
    ]

    async def fake_list_direct_uploads(*, limit: int = 100):
        return list(direct_rows[:limit])

    async def fake_list_course_links(*, limit: int = 100):
        return []

    async def fake_resolve_media_asset_playback_from_asset(
        *, media_asset_id: str, media_asset: dict | None
    ):
        assert media_asset_id == direct_rows[0]["media_asset_id"]
        assert media_asset == {"id": media_asset_id}
        return {"resolved_url": "https://stream.local/direct-track.mp3"}

    monkeypatch.setattr(
        home_audio_service.home_audio_runtime_repo,
        "list_home_audio_direct_upload_sources",
        fake_list_direct_uploads,
        raising=True,
    )
    monkeypatch.setattr(
        home_audio_service.home_audio_runtime_repo,
        "list_home_audio_course_link_sources",
        fake_list_course_links,
        raising=True,
    )
    monkeypatch.setattr(
        home_audio_service.media_assets_repo,
        "get_media_asset_access_map",
        _fake_media_asset_access_map,
        raising=True,
    )
    monkeypatch.setattr(
        home_audio_service.lesson_playback_service,
        "resolve_media_asset_playback_from_asset",
        fake_resolve_media_asset_playback_from_asset,
        raising=True,
    )

    feed_resp = await async_client.get(
        "/home/audio",
        headers=teacher_headers,
        params={"limit": 50},
    )
    assert feed_resp.status_code == 200, feed_resp.text
    assert int(feed_resp.headers["x-aveli-payload-bytes"]) == len(feed_resp.content)
    assert float(feed_resp.headers["x-aveli-backend-duration-ms"]) >= 0
    item = _find_item_by_media_id(feed_resp.json().get("items") or [], media_asset_id)
    assert item, feed_resp.json()
    assert item["source_type"] == "direct_upload"
    assert item["title"] == "Direct track"
    assert item["teacher_id"] == teacher_id
    assert item["lesson_title"] is None
    assert item["course_id"] is None
    assert item["course_title"] is None
    assert item["course_slug"] is None
    assert item["media"]["media_id"] == media_asset_id
    assert item["media"]["state"] == "ready"
    assert item["media"]["resolved_url"] == "https://stream.local/direct-track.mp3"
    _assert_no_legacy_home_audio_fields(item)

    other_headers, _ = await _register_user(
        async_client,
        email=f"home_audio_hidden_{uuid.uuid4().hex[:6]}@example.com",
        password="Passw0rd!",
        display_name="Home Audio Hidden",
    )
    global_resp = await async_client.get(
        "/home/audio",
        headers=other_headers,
        params={"limit": 50},
    )
    assert global_resp.status_code == 200, global_resp.text
    global_item = _find_item_by_media_id(
        global_resp.json().get("items") or [],
        media_asset_id,
    )
    assert global_item, global_resp.json()
    assert global_item["source_type"] == "direct_upload"
    assert global_item["teacher_id"] == teacher_id
    assert global_item["media"]["media_id"] == media_asset_id
    assert global_item["media"]["state"] == "ready"
    assert (
        global_item["media"]["resolved_url"] == "https://stream.local/direct-track.mp3"
    )
    _assert_no_legacy_home_audio_fields(global_item)


@pytest.mark.anyio("asyncio")
async def test_home_audio_emits_v1_backend_phase_events_with_safe_fields(
    async_client,
    monkeypatch,
    caplog,
):
    headers, teacher_id = await _register_user(
        async_client,
        email=f"home_audio_v1_{uuid.uuid4().hex[:6]}@example.org",
        password="Passw0rd!",
        display_name="Home Audio V1",
    )
    media_asset_id = str(uuid.uuid4())
    direct_rows = [
        {
            "teacher_id": teacher_id,
            "title": "V1 Direct 1",
            "created_at": _source_timestamp(minutes_ago=0),
            "teacher_name": "Home Audio V1",
            "media_asset_id": media_asset_id,
            "media_state": "ready",
        },
        {
            "teacher_id": teacher_id,
            "title": "V1 Direct 2",
            "created_at": _source_timestamp(minutes_ago=1),
            "teacher_name": "Home Audio V1",
            "media_asset_id": media_asset_id,
            "media_state": "ready",
        },
    ]
    map_calls: list[list[str]] = []
    signing_calls: list[str] = []

    async def fake_list_direct_uploads(*, limit: int = 100):
        return list(direct_rows[:limit])

    async def fake_list_course_links(*, limit: int = 100):
        return []

    async def fake_get_media_asset_access_map(media_asset_ids):
        map_calls.append(list(media_asset_ids))
        return {
            item: {
                "id": item,
                "media_type": "audio",
                "state": "ready",
                "playback_format": "mp3",
                "playback_object_path": f"playback/{item}.mp3",
                "storage_bucket": "course-media",
            }
            for item in media_asset_ids
        }

    async def fake_resolve_media_asset_playback_from_asset(
        *, media_asset_id: str, media_asset: dict | None
    ):
        assert media_asset is not None
        signing_calls.append(media_asset_id)
        return {"resolved_url": f"https://stream.local/{media_asset_id}.mp3"}

    monkeypatch.setattr(
        home_audio_service.home_audio_runtime_repo,
        "list_home_audio_direct_upload_sources",
        fake_list_direct_uploads,
        raising=True,
    )
    monkeypatch.setattr(
        home_audio_service.home_audio_runtime_repo,
        "list_home_audio_course_link_sources",
        fake_list_course_links,
        raising=True,
    )
    monkeypatch.setattr(
        home_audio_service.media_assets_repo,
        "get_media_asset_access_map",
        fake_get_media_asset_access_map,
        raising=True,
    )
    monkeypatch.setattr(
        home_audio_service.lesson_playback_service,
        "resolve_media_asset_playback_from_asset",
        fake_resolve_media_asset_playback_from_asset,
        raising=True,
    )

    startup_trace_id = "trace_home_audio_v1"
    backend_request_id = "req_home_audio_v1"
    caplog.set_level(logging.INFO)
    response = await async_client.get(
        "/home/audio",
        headers={
            **headers,
            STARTUP_TRACE_HEADER: startup_trace_id,
            "X-Request-ID": backend_request_id,
        },
        params={"limit": 30},
    )

    assert response.status_code == 200, response.text
    assert response.headers["X-Request-ID"] == backend_request_id
    assert int(response.headers[PAYLOAD_BYTES_HEADER]) == len(response.content)
    payload = response.json()
    assert set(payload) == {"items", "homeplayer_logo", "text_bundle"}
    assert len(payload["items"]) == 2
    assert map_calls == [[media_asset_id]]
    assert signing_calls == [media_asset_id]

    events = [
        record.home_audio_observability
        for record in caplog.records
        if hasattr(record, "home_audio_observability")
    ]
    assert [event["event_name"] for event in events] == [
        "home_audio.selection_complete",
        "home_audio.media_resolution_complete",
        "home_audio.signing_complete",
        "home_audio.serialization_complete",
        "home_audio.response_complete",
    ]

    common_fields = {
        "duration_ms",
        "startup_trace_id",
        "backend_request_id",
        "phase",
        "outcome",
    }
    forbidden_fields = {
        "media_id",
        "media_asset_id",
        "storage_path",
        "playback_object_path",
        "signed_url",
        "lesson_text",
        "user_id",
        "teacher_name",
        "request_body",
        "response_body",
        "auth_token",
        "cookie",
        "password",
    }
    for event in events:
        assert common_fields.issubset(event)
        assert event["startup_trace_id"] == startup_trace_id
        assert event["backend_request_id"] == backend_request_id
        assert event["outcome"] == "complete"
        assert isinstance(event["duration_ms"], int | float)
        assert event["duration_ms"] >= 0
        assert not forbidden_fields.intersection(event)

    by_name = {event["event_name"]: event for event in events}
    assert by_name["home_audio.selection_complete"] | {
        "candidate_count": 2,
        "filtered_item_count": 2,
        "direct_source_count": 2,
        "course_link_source_count": 0,
        "item_limit": 30,
    } == by_name["home_audio.selection_complete"]
    assert by_name["home_audio.media_resolution_complete"] | {
        "ready_item_count": 2,
        "media_asset_count": 1,
        "missing_asset_count": 0,
        "invalid_ready_count": 0,
    } == by_name["home_audio.media_resolution_complete"]
    assert by_name["home_audio.signing_complete"] | {
        "ready_item_count": 2,
        "media_asset_count": 1,
        "signed_asset_count": 1,
        "signing_failure_count": 0,
        "duplicate_media_asset_count": 1,
        "concurrency_limit": home_audio_service._HOME_AUDIO_READY_SIGNING_CONCURRENCY,
    } == by_name["home_audio.signing_complete"]
    assert by_name["home_audio.serialization_complete"] | {
        "item_count": 2,
        "ready_item_count": 2,
        "payload_bytes": len(response.content),
    } == by_name["home_audio.serialization_complete"]
    assert by_name["home_audio.response_complete"] | {
        "item_count": 2,
        "ready_item_count": 2,
        "payload_bytes": len(response.content),
    } == by_name["home_audio.response_complete"]
    assert isinstance(
        by_name["home_audio.response_complete"]["backend_duration_ms"],
        int | float,
    )
    assert by_name["home_audio.response_complete"]["backend_duration_ms"] >= 0


@pytest.mark.anyio("asyncio")
async def test_home_audio_batches_ready_media_with_bounded_concurrency_and_reuse(
    monkeypatch,
):
    teacher_id = str(uuid.uuid4())
    unique_media_ids = [str(uuid.uuid4()) for _ in range(8)]
    duplicate_media_id = unique_media_ids[1]
    bad_media_id = unique_media_ids[5]
    ordered_media_ids = [
        unique_media_ids[0],
        duplicate_media_id,
        unique_media_ids[2],
        duplicate_media_id,
        unique_media_ids[3],
        bad_media_id,
        unique_media_ids[4],
        unique_media_ids[6],
        unique_media_ids[7],
    ]
    direct_rows = [
        {
            "teacher_id": teacher_id,
            "title": f"Direct track {index}",
            "created_at": _source_timestamp(minutes_ago=index),
            "teacher_name": "Home Audio Direct",
            "media_asset_id": media_asset_id,
            "media_state": "ready",
        }
        for index, media_asset_id in enumerate(ordered_media_ids)
    ]
    batch_calls: list[list[str]] = []
    resolve_calls: list[str] = []
    active_resolutions = 0
    max_active_resolutions = 0

    async def fake_list_direct_uploads(*, limit: int = 100):
        return list(direct_rows[:limit])

    async def fake_list_course_links(*, limit: int = 100):
        return []

    async def fake_get_media_asset_access_map(media_asset_ids):
        batch_calls.append(list(media_asset_ids))
        return {
            media_asset_id: {"id": media_asset_id}
            for media_asset_id in media_asset_ids
        }

    async def fake_resolve_media_asset_playback_from_asset(
        *, media_asset_id: str, media_asset: dict | None
    ):
        nonlocal active_resolutions, max_active_resolutions
        assert media_asset == {"id": media_asset_id}
        resolve_calls.append(media_asset_id)
        active_resolutions += 1
        max_active_resolutions = max(max_active_resolutions, active_resolutions)
        try:
            await asyncio.sleep(0.01)
            if media_asset_id == bad_media_id:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Strömningen är inte tillgänglig.",
                )
            return {"resolved_url": f"https://stream.local/{media_asset_id}.mp3"}
        finally:
            active_resolutions -= 1

    monkeypatch.setattr(
        home_audio_service.home_audio_runtime_repo,
        "list_home_audio_direct_upload_sources",
        fake_list_direct_uploads,
        raising=True,
    )
    monkeypatch.setattr(
        home_audio_service.home_audio_runtime_repo,
        "list_home_audio_course_link_sources",
        fake_list_course_links,
        raising=True,
    )
    monkeypatch.setattr(
        home_audio_service.media_assets_repo,
        "get_media_asset_access_map",
        fake_get_media_asset_access_map,
        raising=True,
    )
    monkeypatch.setattr(
        home_audio_service.lesson_playback_service,
        "resolve_media_asset_playback_from_asset",
        fake_resolve_media_asset_playback_from_asset,
        raising=True,
    )

    items = await home_audio_service.list_home_audio_media(
        str(uuid.uuid4()),
        limit=len(direct_rows),
    )

    expected_batch_ids = list(dict.fromkeys(ordered_media_ids))
    assert batch_calls == [expected_batch_ids]
    assert resolve_calls.count(duplicate_media_id) == 1
    assert set(resolve_calls) == set(expected_batch_ids)
    assert (
        max_active_resolutions
        <= home_audio_service._HOME_AUDIO_READY_SIGNING_CONCURRENCY
    )
    assert max_active_resolutions > 1
    assert [
        str((item.get("media") or {}).get("media_id") or "") for item in items
    ] == [
        media_asset_id
        for media_asset_id in ordered_media_ids
        if media_asset_id != bad_media_id
    ]
    duplicate_items = [
        item
        for item in items
        if str((item.get("media") or {}).get("media_id") or "") == duplicate_media_id
    ]
    assert len(duplicate_items) == 2
    assert {
        (item.get("media") or {}).get("resolved_url") for item in duplicate_items
    } == {f"https://stream.local/{duplicate_media_id}.mp3"}


@pytest.mark.anyio("asyncio")
async def test_home_audio_course_link_disappears_when_source_deleted(
    async_client, monkeypatch
):
    teacher_headers, teacher_id = await _register_user(
        async_client,
        email=f"home_audio_missing_{uuid.uuid4().hex[:6]}@example.org",
        password="Passw0rd!",
        display_name="Home Audio Owner",
    )
    await _promote_to_teacher(teacher_id)

    media_asset_id = str(uuid.uuid4())
    lesson_id = str(uuid.uuid4())
    rows = [
        {
            "teacher_id": teacher_id,
            "title": "Home track",
            "created_at": _source_timestamp(minutes_ago=3),
            "teacher_name": "Home Audio Owner",
            "lesson_id": lesson_id,
            "course_id": str(uuid.uuid4()),
            "lesson_title": "Lesson",
            "course_title": "Course",
            "course_slug": "course",
            "media_asset_id": media_asset_id,
            "media_state": "processing",
        }
    ]

    async def fake_list_direct_uploads(*, limit: int = 100):
        return []

    async def fake_list_course_links(*, limit: int = 100):
        return list(rows[:limit])

    async def fake_read_access(user_id: str, candidate_lesson_id: str):
        assert candidate_lesson_id == lesson_id
        return {"lesson": {"id": lesson_id}, "can_access": user_id == teacher_id}

    monkeypatch.setattr(
        home_audio_service.home_audio_runtime_repo,
        "list_home_audio_direct_upload_sources",
        fake_list_direct_uploads,
        raising=True,
    )
    monkeypatch.setattr(
        home_audio_service.home_audio_runtime_repo,
        "list_home_audio_course_link_sources",
        fake_list_course_links,
        raising=True,
    )
    monkeypatch.setattr(
        home_audio_service.courses_service,
        "read_canonical_lesson_access",
        fake_read_access,
        raising=True,
    )

    feed_before = await async_client.get(
        "/home/audio",
        headers=teacher_headers,
        params={"limit": 50},
    )
    assert feed_before.status_code == 200, feed_before.text
    assert _find_item_by_media_id(feed_before.json().get("items") or [], media_asset_id)

    rows.clear()

    feed_after = await async_client.get(
        "/home/audio",
        headers=teacher_headers,
        params={"limit": 50},
    )
    assert feed_after.status_code == 200, feed_after.text
    assert (
        _find_item_by_media_id(feed_after.json().get("items") or [], media_asset_id)
        is None
    )


@pytest.mark.anyio("asyncio")
async def test_home_audio_non_ready_items_return_resolved_url_null(
    async_client, monkeypatch
):
    teacher_headers, teacher_id = await _register_user(
        async_client,
        email=f"home_audio_non_ready_{uuid.uuid4().hex[:6]}@example.org",
        password="Passw0rd!",
        display_name="Home Audio Non Ready",
    )
    await _promote_to_teacher(teacher_id)

    media_asset_id = str(uuid.uuid4())
    lesson_id = str(uuid.uuid4())

    async def fake_list_direct_uploads(*, limit: int = 100):
        return []

    async def fake_list_course_links(*, limit: int = 100):
        return [
            {
                "teacher_id": teacher_id,
                "title": "Not ready track",
                "created_at": _source_timestamp(minutes_ago=2),
                "teacher_name": "Home Audio Non Ready",
                "lesson_id": lesson_id,
                "course_id": str(uuid.uuid4()),
                "lesson_title": "Lesson",
                "course_title": "Home Audio Non Ready Course",
                "course_slug": f"home-audio-non-ready-{uuid.uuid4().hex[:8]}",
                "media_asset_id": media_asset_id,
                "media_state": "uploaded",
            }
        ]

    async def fake_read_access(user_id: str, candidate_lesson_id: str):
        assert candidate_lesson_id == lesson_id
        return {"lesson": {"id": lesson_id}, "can_access": user_id == teacher_id}

    async def fail_batch_media_asset_access_map(*args, **kwargs):
        raise AssertionError(
            f"non-ready media must not batch load facts: {args} {kwargs}"
        )

    async def fail_playback_resolution(**kwargs):
        raise AssertionError(f"non-ready media must not resolve playback: {kwargs}")

    monkeypatch.setattr(
        home_audio_service.home_audio_runtime_repo,
        "list_home_audio_direct_upload_sources",
        fake_list_direct_uploads,
        raising=True,
    )
    monkeypatch.setattr(
        home_audio_service.home_audio_runtime_repo,
        "list_home_audio_course_link_sources",
        fake_list_course_links,
        raising=True,
    )
    monkeypatch.setattr(
        home_audio_service.courses_service,
        "read_canonical_lesson_access",
        fake_read_access,
        raising=True,
    )
    monkeypatch.setattr(
        home_audio_service.media_assets_repo,
        "get_media_asset_access_map",
        fail_batch_media_asset_access_map,
        raising=True,
    )
    monkeypatch.setattr(
        home_audio_service.lesson_playback_service,
        "resolve_media_asset_playback_from_asset",
        fail_playback_resolution,
        raising=True,
    )

    feed_resp = await async_client.get(
        "/home/audio",
        headers=teacher_headers,
        params={"limit": 50},
    )
    assert feed_resp.status_code == 200, feed_resp.text
    item = _find_item_by_media_id(feed_resp.json().get("items") or [], media_asset_id)
    assert item, feed_resp.json()
    assert item["media"]["media_id"] == media_asset_id
    assert item["media"]["state"] == "uploaded"
    assert "resolved_url" in item["media"]
    assert item["media"]["resolved_url"] is None


@pytest.mark.anyio("asyncio")
async def test_home_audio_invalid_ready_items_are_excluded(async_client, monkeypatch):
    teacher_headers, teacher_id = await _register_user(
        async_client,
        email=f"home_audio_invalid_ready_{uuid.uuid4().hex[:6]}@example.org",
        password="Passw0rd!",
        display_name="Home Audio Invalid Ready",
    )
    await _promote_to_teacher(teacher_id)

    good_media_asset_id = str(uuid.uuid4())
    bad_media_asset_id = str(uuid.uuid4())
    lesson_id = str(uuid.uuid4())

    async def fake_list_direct_uploads(*, limit: int = 100):
        return []

    async def fake_list_course_links(*, limit: int = 100):
        return [
            {
                "teacher_id": teacher_id,
                "title": "Good track",
                "created_at": _source_timestamp(minutes_ago=2),
                "teacher_name": "Home Audio Invalid Ready",
                "lesson_id": lesson_id,
                "course_id": str(uuid.uuid4()),
                "lesson_title": "Good Lesson",
                "course_title": "Home Audio Invalid Ready Course",
                "course_slug": f"home-audio-invalid-{uuid.uuid4().hex[:8]}",
                "media_asset_id": good_media_asset_id,
                "media_state": "ready",
            },
            {
                "teacher_id": teacher_id,
                "title": "Bad track",
                "created_at": _source_timestamp(minutes_ago=1),
                "teacher_name": "Home Audio Invalid Ready",
                "lesson_id": lesson_id,
                "course_id": str(uuid.uuid4()),
                "lesson_title": "Bad Lesson",
                "course_title": "Home Audio Invalid Ready Course",
                "course_slug": f"home-audio-invalid-{uuid.uuid4().hex[:8]}",
                "media_asset_id": bad_media_asset_id,
                "media_state": "ready",
            },
        ]

    async def fake_read_access(user_id: str, candidate_lesson_id: str):
        assert candidate_lesson_id == lesson_id
        return {"lesson": {"id": lesson_id}, "can_access": user_id == teacher_id}

    monkeypatch.setattr(
        home_audio_service.home_audio_runtime_repo,
        "list_home_audio_direct_upload_sources",
        fake_list_direct_uploads,
        raising=True,
    )
    monkeypatch.setattr(
        home_audio_service.home_audio_runtime_repo,
        "list_home_audio_course_link_sources",
        fake_list_course_links,
        raising=True,
    )
    monkeypatch.setattr(
        home_audio_service.courses_service,
        "read_canonical_lesson_access",
        fake_read_access,
        raising=True,
    )

    async def fake_resolve_media_asset_playback_from_asset(
        *, media_asset_id: str, media_asset: dict | None
    ):
        assert media_asset == {"id": media_asset_id}
        if media_asset_id == good_media_asset_id:
            return {"resolved_url": "https://stream.local/good-track.mp3"}
        assert media_asset_id == bad_media_asset_id
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Strömningen är inte tillgänglig.",
        )

    monkeypatch.setattr(
        home_audio_service.media_assets_repo,
        "get_media_asset_access_map",
        _fake_media_asset_access_map,
        raising=True,
    )
    monkeypatch.setattr(
        home_audio_service.lesson_playback_service,
        "resolve_media_asset_playback_from_asset",
        fake_resolve_media_asset_playback_from_asset,
        raising=True,
    )

    feed_resp = await async_client.get(
        "/home/audio",
        headers=teacher_headers,
        params={"limit": 50},
    )
    assert feed_resp.status_code == 200, feed_resp.text
    items = feed_resp.json().get("items") or []
    assert _find_item_by_media_id(items, good_media_asset_id)
    assert _find_item_by_media_id(items, bad_media_asset_id) is None
