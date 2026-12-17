import inspect
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app import auth, permissions
from app import schemas
from app.main import app
from app.routes import studio

pytestmark = pytest.mark.anyio("asyncio")

LESSON_ID = "22222222-2222-2222-2222-222222222222"
LESSON_MEDIA_ID = "11111111-1111-1111-1111-111111111111"
LESSON_MEDIA_ID_2 = "11111111-1111-1111-1111-111111111112"
MEDIA_ASSET_ID = "33333333-3333-3333-3333-333333333333"
MEDIA_ASSET_ID_2 = "33333333-3333-3333-3333-333333333334"
UPLOAD_SESSION_ID = "55555555-5555-5555-5555-555555555555"
UPLOAD_SESSION_ID_2 = "55555555-5555-5555-5555-555555555556"
TEACHER_ID = "44444444-4444-4444-4444-444444444444"
FORBIDDEN_MEDIA_FIELDS = {
    "upload_url",
    "storage_path",
    "object_path",
    "download_url",
    "signed_url",
    "provider_url",
}


async def _allow_app_entry(current):
    return current


def _row(*, state: str = "ready") -> dict[str, object]:
    return {
        "lesson_media_id": LESSON_MEDIA_ID,
        "lesson_id": LESSON_ID,
        "media_asset_id": MEDIA_ASSET_ID,
        "position": 1,
        "media_type": "document",
        "state": state,
    }


def _payload_keys(value: object) -> set[str]:
    keys: set[str] = set()
    if isinstance(value, dict):
        keys.update(str(key) for key in value)
        for nested in value.values():
            keys.update(_payload_keys(nested))
    elif isinstance(value, list):
        for nested in value:
            keys.update(_payload_keys(nested))
    return keys


def _expected_canonical_source_path(media_asset_id: str) -> str:
    logical_path = (
        studio.upload_routes.media_paths.build_media_asset_source_object_path(
            media_asset_id
        )
    )
    return studio.upload_routes.media_paths.validate_new_upload_object_path(logical_path)


def _assert_canonical_source_path(path: object, media_asset_id: str) -> None:
    assert studio.upload_routes.media_paths.is_canonical_media_asset_source_for_id(
        str(path),
        media_asset_id,
    )
    assert str(path) == _expected_canonical_source_path(media_asset_id)


@pytest.mark.parametrize(
    "mime_type",
    [
        "audio/m4a",
        "audio/mp4",
        "audio/x-m4a",
        "audio/aac",
        "application/octet-stream",
        "binary/octet-stream",
    ],
)
def test_studio_m4a_audio_mime_variants_normalize_to_audio_mp4(mime_type):
    assert (
        studio._studio_audio_ingest_format(
            filename="focus mix.m4a",
            mime_type=mime_type,
        )
        == "m4a"
    )
    assert (
        studio._normalize_studio_audio_mime_type(
            filename="focus mix.m4a",
            mime_type=mime_type,
        )
        == "audio/mp4"
    )


@pytest.mark.parametrize(
    ("filename", "mime_type"),
    [
        ("focus mix.aac", "audio/aac"),
        ("focus mix.m4a", "audio/wav"),
        ("focus mix.mp3", "audio/mp4"),
        ("focus mix.ogg", "audio/ogg"),
    ],
)
def test_studio_audio_ingest_rejects_extension_mismatches(filename, mime_type):
    with pytest.raises(studio.HTTPException) as exc_info:
        studio._studio_audio_ingest_format(filename=filename, mime_type=mime_type)

    assert exc_info.value.status_code == 415


async def test_studio_lesson_media_item_ready_composes_canonical_media(monkeypatch):
    async def fake_resolve_lesson_media_playback(*, lesson_media_id: str, user_id: str):
        assert lesson_media_id == "11111111-1111-1111-1111-111111111111"
        assert user_id == "teacher-1"
        return {"resolved_url": "https://cdn.test/lesson-media/guide.pdf"}

    monkeypatch.setattr(
        studio.lesson_playback_service,
        "resolve_lesson_media_playback",
        fake_resolve_lesson_media_playback,
        raising=True,
    )

    item = await studio._studio_lesson_media_item_from_row(
        row=_row(state="ready"),
        user_id="teacher-1",
    )

    assert str(item.lesson_media_id) == "11111111-1111-1111-1111-111111111111"
    assert item.media is not None
    assert str(item.media.media_id) == "33333333-3333-3333-3333-333333333333"
    assert item.media.state == "ready"
    assert item.media.resolved_url == "https://cdn.test/lesson-media/guide.pdf"
    payload = item.model_dump(mode="json")
    assert _payload_keys(payload).isdisjoint(FORBIDDEN_MEDIA_FIELDS)


async def test_studio_lesson_media_item_non_ready_returns_null_media(
    monkeypatch,
):
    called = False

    async def fake_resolve_lesson_media_playback(*, lesson_media_id: str, user_id: str):
        nonlocal called
        called = True
        return {"resolved_url": "https://cdn.test/should-not-run"}

    monkeypatch.setattr(
        studio.lesson_playback_service,
        "resolve_lesson_media_playback",
        fake_resolve_lesson_media_playback,
        raising=True,
    )

    item = await studio._studio_lesson_media_item_from_row(
        row=_row(state="uploaded"),
        user_id="teacher-1",
    )

    assert item.media is None
    assert called is False


async def test_studio_lesson_media_item_ready_returns_null_media_when_unresolvable(
    monkeypatch,
):
    async def fake_resolve_lesson_media_playback(*, lesson_media_id: str, user_id: str):
        raise studio.HTTPException(status_code=503, detail="unavailable")

    monkeypatch.setattr(
        studio.lesson_playback_service,
        "resolve_lesson_media_playback",
        fake_resolve_lesson_media_playback,
        raising=True,
    )

    item = await studio._studio_lesson_media_item_from_row(
        row=_row(state="ready"),
        user_id="teacher-1",
    )

    assert item.media is None


async def test_canonical_lesson_media_list_is_placement_owned(monkeypatch):
    authoring_calls: list[str] = []
    playback_calls: list[dict[str, str]] = []

    async def fake_authoring_context(*, lesson_id: str, current):
        assert current["id"] == TEACHER_ID
        authoring_calls.append(lesson_id)
        return "55555555-5555-5555-5555-555555555555"

    async def fake_list_lesson_media_for_studio(lesson_id: str):
        assert lesson_id == LESSON_ID
        return [
            {
                "lesson_media_id": LESSON_MEDIA_ID_2,
                "lesson_id": LESSON_ID,
                "media_asset_id": MEDIA_ASSET_ID_2,
                "position": 2,
                "media_type": "video",
                "display_orientation": "landscape",
                "state": "processing",
                "preview_ready": False,
            },
            {
                "lesson_media_id": LESSON_MEDIA_ID,
                "lesson_id": LESSON_ID,
                "media_asset_id": MEDIA_ASSET_ID,
                "position": 1,
                "media_type": "document",
                "state": "ready",
                "preview_ready": True,
            },
        ]

    async def fake_resolve_lesson_media_playback(*, lesson_media_id: str, user_id: str):
        playback_calls.append(
            {"lesson_media_id": lesson_media_id, "user_id": user_id}
        )
        return {"resolved_url": "https://cdn.test/lesson-media/guide.pdf"}

    monkeypatch.setattr(
        studio,
        "_require_canonical_lesson_media_authoring_context",
        fake_authoring_context,
        raising=True,
    )
    monkeypatch.setattr(
        studio.courses_repo,
        "list_lesson_media_for_studio",
        fake_list_lesson_media_for_studio,
        raising=True,
    )
    monkeypatch.setattr(
        studio.lesson_playback_service,
        "resolve_lesson_media_playback",
        fake_resolve_lesson_media_playback,
        raising=True,
    )

    response = await studio.canonical_list_lesson_media_placements(
        lesson_id=studio.UUID(LESSON_ID),
        current={"id": TEACHER_ID},
    )

    assert authoring_calls == [LESSON_ID]
    assert playback_calls == [
        {"lesson_media_id": LESSON_MEDIA_ID, "user_id": TEACHER_ID}
    ]
    assert [str(item.lesson_media_id) for item in response.items] == [
        LESSON_MEDIA_ID_2,
        LESSON_MEDIA_ID,
    ]
    assert response.items[0].media is None
    assert response.items[1].media is not None
    assert str(response.items[1].media.media_id) == MEDIA_ASSET_ID


async def test_studio_preview_lesson_media_preserves_canonical_row_identity(
    monkeypatch,
):
    preview_expires_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
    resolver_calls: list[dict[str, str]] = []

    async def fake_require_studio_lesson(lesson_id: str):
        assert lesson_id == LESSON_ID
        return {"id": LESSON_ID}

    async def fake_get_lesson_media_for_studio(
        lesson_id: str,
        lesson_media_id: str,
    ):
        assert lesson_id == LESSON_ID
        assert lesson_media_id == LESSON_MEDIA_ID
        return {
            "lesson_media_id": LESSON_MEDIA_ID,
            "lesson_id": LESSON_ID,
            "media_asset_id": MEDIA_ASSET_ID,
            "position": 1,
            "media_type": "video",
            "display_orientation": "portrait",
            "state": "ready",
            "preview_ready": True,
        }

    async def fake_resolve_lesson_media_playback(*, lesson_media_id: str, user_id: str):
        resolver_calls.append(
            {"lesson_media_id": lesson_media_id, "user_id": user_id}
        )
        return {
            "resolved_url": f"/api/media/hls/{MEDIA_ASSET_ID}/playlist?pt=opaque",
            "expires_at": preview_expires_at,
        }

    monkeypatch.setattr(
        studio,
        "_require_studio_lesson",
        fake_require_studio_lesson,
        raising=True,
    )
    monkeypatch.setattr(
        studio.courses_repo,
        "get_lesson_media_for_studio",
        fake_get_lesson_media_for_studio,
        raising=True,
    )
    monkeypatch.setattr(
        studio.lesson_playback_service,
        "resolve_lesson_media_playback",
        fake_resolve_lesson_media_playback,
        raising=True,
    )

    response = await studio.studio_preview_lesson_media(
        lesson_id=studio.UUID(LESSON_ID),
        lesson_media_id=studio.UUID(LESSON_MEDIA_ID),
        current={"id": TEACHER_ID},
    )

    assert resolver_calls == [
        {"lesson_media_id": LESSON_MEDIA_ID, "user_id": TEACHER_ID}
    ]
    payload = response.model_dump(mode="json")
    assert payload == {
        "lesson_media_id": LESSON_MEDIA_ID,
        "lesson_id": LESSON_ID,
        "media_asset_id": MEDIA_ASSET_ID,
        "media_type": "video",
        "asset_state": "ready",
        "display_orientation": "portrait",
        "resolved_url": f"/api/media/hls/{MEDIA_ASSET_ID}/playlist?pt=opaque",
        "preview_url": f"/api/media/hls/{MEDIA_ASSET_ID}/playlist?pt=opaque",
        "expires_at": "2026-01-01T00:00:00Z",
    }
    assert _payload_keys(payload).isdisjoint(
        FORBIDDEN_MEDIA_FIELDS | {"storage_bucket", "token", "playlist_token", "pt"}
    )


async def test_studio_preview_lesson_media_endpoint_returns_hydrated_hls_contract(
    async_client,
    monkeypatch,
):
    preview_expires_at = datetime(2026, 1, 1, tzinfo=timezone.utc)

    async def fake_teacher_entry_user():
        return {"id": TEACHER_ID}

    async def fake_require_studio_lesson(lesson_id: str):
        assert lesson_id == LESSON_ID
        return {"id": LESSON_ID}

    async def fake_get_lesson_media_for_studio(
        lesson_id: str,
        lesson_media_id: str,
    ):
        assert lesson_id == LESSON_ID
        assert lesson_media_id == LESSON_MEDIA_ID
        return {
            "lesson_media_id": LESSON_MEDIA_ID,
            "lesson_id": LESSON_ID,
            "media_asset_id": MEDIA_ASSET_ID,
            "position": 1,
            "media_type": "video",
            "display_orientation": "portrait",
            "state": "ready",
            "preview_ready": True,
        }

    async def fake_resolve_lesson_media_playback(*, lesson_media_id: str, user_id: str):
        assert lesson_media_id == LESSON_MEDIA_ID
        assert user_id == TEACHER_ID
        return {
            "resolved_url": f"/api/media/hls/{MEDIA_ASSET_ID}/playlist?pt=opaque",
            "expires_at": preview_expires_at,
        }

    monkeypatch.setattr(
        studio,
        "_require_studio_lesson",
        fake_require_studio_lesson,
        raising=True,
    )
    monkeypatch.setattr(
        studio.courses_repo,
        "get_lesson_media_for_studio",
        fake_get_lesson_media_for_studio,
        raising=True,
    )
    monkeypatch.setattr(
        studio.lesson_playback_service,
        "resolve_lesson_media_playback",
        fake_resolve_lesson_media_playback,
        raising=True,
    )
    app.dependency_overrides[permissions.require_teacher] = fake_teacher_entry_user
    try:
        response = await async_client.get(
            f"/api/lesson-media/{LESSON_ID}/{LESSON_MEDIA_ID}/preview"
        )
    finally:
        app.dependency_overrides.pop(permissions.require_teacher, None)

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload == {
        "lesson_media_id": LESSON_MEDIA_ID,
        "lesson_id": LESSON_ID,
        "media_asset_id": MEDIA_ASSET_ID,
        "media_type": "video",
        "asset_state": "ready",
        "display_orientation": "portrait",
        "resolved_url": f"/api/media/hls/{MEDIA_ASSET_ID}/playlist?pt=opaque",
        "preview_url": f"/api/media/hls/{MEDIA_ASSET_ID}/playlist?pt=opaque",
        "expires_at": "2026-01-01T00:00:00Z",
    }
    assert _payload_keys(payload).isdisjoint(
        FORBIDDEN_MEDIA_FIELDS | {"storage_bucket", "token", "playlist_token", "pt"}
    )


async def test_legacy_studio_lesson_media_listing_is_inert():
    with pytest.raises(studio.HTTPException) as exc_info:
        await studio.list_lesson_media(
            request=object(),
            lesson_id=studio.UUID(LESSON_ID),
            current={"id": TEACHER_ID},
        )

    assert exc_info.value.status_code == 410


async def test_legacy_api_lesson_media_listing_is_inert():
    with pytest.raises(studio.HTTPException) as exc_info:
        await studio.studio_list_lesson_media(
            lesson_id=studio.UUID(LESSON_ID),
            current={"id": TEACHER_ID},
        )

    assert exc_info.value.status_code == 410


async def test_studio_preview_lesson_media_fails_closed_without_row_identity(
    monkeypatch,
):
    resolver_called = False

    async def fake_require_studio_lesson(lesson_id: str):
        assert lesson_id == LESSON_ID
        return {"id": LESSON_ID}

    async def fake_get_lesson_media_for_studio(
        lesson_id: str,
        lesson_media_id: str,
    ):
        assert lesson_id == LESSON_ID
        assert lesson_media_id == LESSON_MEDIA_ID
        return {
            "lesson_id": LESSON_ID,
            "media_asset_id": MEDIA_ASSET_ID,
            "position": 1,
            "media_type": "video",
            "state": "ready",
            "preview_ready": True,
        }

    async def fake_resolve_lesson_media_playback(*, lesson_media_id: str, user_id: str):
        nonlocal resolver_called
        resolver_called = True
        return {
            "resolved_url": "https://cdn.test/preview.mp4",
            "expires_at": datetime(2026, 1, 1, tzinfo=timezone.utc),
        }

    monkeypatch.setattr(
        studio,
        "_require_studio_lesson",
        fake_require_studio_lesson,
        raising=True,
    )
    monkeypatch.setattr(
        studio.courses_repo,
        "get_lesson_media_for_studio",
        fake_get_lesson_media_for_studio,
        raising=True,
    )
    monkeypatch.setattr(
        studio.lesson_playback_service,
        "resolve_lesson_media_playback",
        fake_resolve_lesson_media_playback,
        raising=True,
    )

    with pytest.raises(studio.HTTPException) as exc_info:
        await studio.studio_preview_lesson_media(
            lesson_id=studio.UUID(LESSON_ID),
            lesson_media_id=studio.UUID(LESSON_MEDIA_ID),
            current={"id": TEACHER_ID},
        )

    assert exc_info.value.status_code == 503
    assert resolver_called is False


async def test_canonical_upload_url_creates_asset_without_placement(monkeypatch):
    upload_calls: list[dict[str, object]] = []
    asset_calls: list[dict[str, object]] = []
    storage_buckets: list[str] = []

    async def fake_authoring_context(*, lesson_id: str, current):
        assert lesson_id == LESSON_ID
        assert str(current["id"]) == TEACHER_ID
        return "55555555-5555-5555-5555-555555555555"

    class FakeStorageClient:
        async def create_upload_url(
            self,
            path,
            *,
            content_type=None,
            upsert=False,
            cache_seconds=None,
        ):
            upload_calls.append(
                {
                    "path": path,
                    "content_type": content_type,
                    "upsert": upsert,
                    "cache_seconds": cache_seconds,
                }
            )
            return studio.storage_service.PresignedUpload(
                url=(
                    "https://storage.test/storage/v1/object/upload/sign/"
                    f"course-media/{path}?token=signed"
                ),
                headers={
                    "content-type": content_type or "",
                    "cache-control": "max-age=3600",
                    "x-upsert": "false",
                },
                path=path,
                expires_in=300,
            )

    async def fake_create_media_asset(**kwargs):
        asset_calls.append(dict(kwargs))
        return {
            "id": MEDIA_ASSET_ID,
            "state": "pending_upload",
            "purpose": kwargs["purpose"],
            "media_type": kwargs["media_type"],
            "ingest_format": kwargs["ingest_format"],
            "original_object_path": kwargs["original_object_path"],
        }

    async def fail_create_lesson_media(**kwargs):
        raise AssertionError("upload-url must not create lesson_media")

    monkeypatch.setattr(
        studio,
        "_require_canonical_lesson_media_authoring_context",
        fake_authoring_context,
        raising=True,
    )
    monkeypatch.setattr(
        studio.storage_service,
        "get_storage_service",
        lambda bucket: storage_buckets.append(bucket) or FakeStorageClient(),
        raising=True,
    )
    monkeypatch.setattr(
        studio.media_assets_repo,
        "create_media_asset",
        fake_create_media_asset,
        raising=True,
    )
    monkeypatch.setattr(
        studio,
        "uuid4",
        lambda: studio.UUID(MEDIA_ASSET_ID),
        raising=True,
    )
    monkeypatch.setattr(
        studio.courses_repo,
        "create_lesson_media",
        fail_create_lesson_media,
        raising=True,
    )

    expected_path = _expected_canonical_source_path(MEDIA_ASSET_ID)

    response = await studio.canonical_issue_lesson_media_upload_url(
        lesson_id=studio.UUID(LESSON_ID),
        payload=schemas.CanonicalLessonMediaUploadUrlRequest(
            media_type="document",
            filename="guide.pdf",
            mime_type="application/pdf",
            size_bytes=12,
        ),
        current={"id": TEACHER_ID},
    )

    assert str(response.media_asset_id) == MEDIA_ASSET_ID
    assert response.asset_state == "pending_upload"
    assert str(response.upload_session_id) == MEDIA_ASSET_ID
    assert response.upload_endpoint == (
        "https://storage.test/storage/v1/object/upload/sign/"
        f"course-media/{expected_path}?token=signed"
    )
    assert response.upload_method == "PUT"
    assert response.upload_headers == {
        "content-type": "application/pdf",
        "cache-control": "max-age=3600",
        "x-upsert": "false",
    }
    assert response.completion_endpoint == (
        f"/api/media-assets/{MEDIA_ASSET_ID}/upload-completion"
    )
    assert not hasattr(response, "lesson_media_id")
    assert _payload_keys(response.model_dump(mode="json")).isdisjoint(
        FORBIDDEN_MEDIA_FIELDS | {"storage_bucket", "service_role_key"}
    )
    assert "service-role" not in response.model_dump_json()
    assert len(asset_calls) == 1
    assert asset_calls[0]["purpose"] == "lesson_media"
    assert asset_calls[0]["state"] == "pending_upload"
    assert asset_calls[0]["media_asset_id"] == MEDIA_ASSET_ID
    assert asset_calls[0]["original_filename"] == "guide.pdf"
    assert asset_calls[0]["lesson_id"] == LESSON_ID
    assert asset_calls[0]["course_id"] == "55555555-5555-5555-5555-555555555555"
    _assert_canonical_source_path(
        asset_calls[0]["original_object_path"],
        MEDIA_ASSET_ID,
    )
    assert "guide.pdf" not in str(asset_calls[0]["original_object_path"])
    assert storage_buckets == [studio.storage_service.settings.media_source_bucket]
    assert upload_calls == [
        {
            "path": expected_path,
            "content_type": "application/pdf",
            "upsert": False,
            "cache_seconds": studio.settings.media_public_cache_seconds,
        }
    ]


def test_canonical_lesson_media_scope_prefers_metadata_over_path() -> None:
    media_type, lesson_id, course_id = studio._canonical_lesson_media_asset_scope(
        {
            "media_type": "video",
            "purpose": "lesson_media",
            "lesson_id": LESSON_ID,
            "course_id": "55555555-5555-5555-5555-555555555555",
            "original_object_path": "legacy/incorrect/path.mp4",
        }
    )

    assert media_type == "video"
    assert lesson_id == LESSON_ID
    assert course_id == "55555555-5555-5555-5555-555555555555"


async def test_canonical_upload_completion_does_not_attach(monkeypatch):
    completed: list[str] = []

    async def fake_authorize_media_asset(**kwargs):
        assert kwargs["media_asset_id"] == MEDIA_ASSET_ID
        return {"id": MEDIA_ASSET_ID, "state": "pending_upload"}

    async def fake_mark_uploaded(*, media_id: str):
        completed.append(media_id)
        return {"id": media_id, "state": "uploaded"}

    async def fake_assert_storage_write(media_asset):
        assert media_asset["id"] == MEDIA_ASSET_ID

    async def fail_create_lesson_media(**kwargs):
        raise AssertionError("upload-completion must not attach lesson_media")

    monkeypatch.setattr(
        studio,
        "_authorize_canonical_lesson_media_asset",
        fake_authorize_media_asset,
        raising=True,
    )
    monkeypatch.setattr(
        studio.media_assets_repo,
        "mark_lesson_media_pipeline_asset_uploaded",
        fake_mark_uploaded,
        raising=True,
    )
    monkeypatch.setattr(
        studio,
        "_assert_canonical_media_storage_write",
        fake_assert_storage_write,
        raising=True,
    )
    monkeypatch.setattr(
        studio.courses_repo,
        "create_lesson_media",
        fail_create_lesson_media,
        raising=True,
    )
    monkeypatch.setattr(
        studio,
        "require_app_entry",
        _allow_app_entry,
        raising=True,
    )

    response = await studio.canonical_complete_lesson_media_upload(
        media_asset_id=studio.UUID(MEDIA_ASSET_ID),
        payload=schemas.CanonicalMediaAssetUploadCompletionRequest(),
        current={"id": TEACHER_ID},
    )

    assert str(response.media_asset_id) == MEDIA_ASSET_ID
    assert response.asset_state == "uploaded"
    assert not hasattr(response, "lesson_media_id")
    assert completed == [MEDIA_ASSET_ID]


@pytest.mark.parametrize(
    "endpoint_name",
    [
        "canonical_create_home_player_media_upload_session",
        "canonical_upload_home_player_media_chunk",
        "canonical_get_home_player_upload_session_status",
        "canonical_finalize_home_player_upload_session",
        "canonical_retry_media_asset_processing",
        "canonical_read_media_asset_pipeline_status",
    ],
)
def test_generic_media_runtime_routes_require_app_entry_user(endpoint_name):
    signature = inspect.signature(getattr(studio, endpoint_name))

    assert signature.parameters["current"].annotation is studio.AppEntryUser


@pytest.mark.parametrize(
    "endpoint_name",
    [
        "canonical_upload_media_asset_bytes",
        "canonical_complete_lesson_media_upload",
        "canonical_read_media_asset_status",
    ],
)
def test_shared_direct_media_routes_preserve_avatar_pre_entry_boundary(endpoint_name):
    signature = inspect.signature(getattr(studio, endpoint_name))

    assert signature.parameters["current"].annotation is studio.CurrentUser


async def test_generic_media_runtime_routes_fail_closed_before_app_entry(async_client):
    async def fake_current_user():
        return {
            "id": TEACHER_ID,
            "email": "pre-entry-teacher@example.com",
            "role": "teacher",
            "onboarding_state": "incomplete",
        }

    app.dependency_overrides[auth.get_current_user] = fake_current_user
    try:
        requests = [
            (
                "post",
                f"/api/media-assets/{MEDIA_ASSET_ID}/upload-session",
                {
                    "json": {
                        "total_bytes": 12,
                        "content_type": "audio/wav",
                    },
                },
            ),
            (
                "put",
                f"/api/media-assets/{MEDIA_ASSET_ID}/upload-sessions/{UPLOAD_SESSION_ID}/chunks/0",
                {
                    "content": b"chunk",
                    "headers": {
                        "content-length": "5",
                        "content-range": "bytes 0-4/5",
                    },
                },
            ),
            (
                "get",
                f"/api/media-assets/{MEDIA_ASSET_ID}/upload-sessions/{UPLOAD_SESSION_ID}/status",
                {},
            ),
            (
                "post",
                f"/api/media-assets/{MEDIA_ASSET_ID}/upload-sessions/{UPLOAD_SESSION_ID}/finalize",
                {},
            ),
            (
                "post",
                f"/api/media-assets/{MEDIA_ASSET_ID}/retry-processing",
                {},
            ),
            (
                "get",
                f"/api/media-assets/{MEDIA_ASSET_ID}/pipeline-status",
                {},
            ),
        ]

        for method, path, kwargs in requests:
            response = await getattr(async_client, method)(path, **kwargs)
            assert response.status_code == 403, (path, response.text)
            assert response.json() == {"detail": "canonical_app_entry_required"}
    finally:
        app.dependency_overrides.pop(auth.get_current_user, None)


async def test_shared_direct_media_routes_require_app_entry_for_non_avatar_assets(
    monkeypatch,
):
    calls: list[dict[str, object]] = []

    class DummyRequest:
        headers = {"content-length": "3", "content-type": "audio/wav"}

        async def stream(self):
            yield b"wav"

    async def fake_authorize_media_asset(**kwargs):
        calls.append(dict(kwargs))
        return {
            "id": MEDIA_ASSET_ID,
            "state": "pending_upload",
            "purpose": "home_player_audio",
            "media_type": "audio",
            "owner_user_id": TEACHER_ID,
            "original_object_path": f"media/{MEDIA_ASSET_ID}/source",
        }

    async def fail_require_app_entry(current):
        raise studio.HTTPException(
            status_code=403,
            detail="canonical_app_entry_required",
        )

    async def fail_storage_or_mutation(*args, **kwargs):
        raise AssertionError("generic media mutation must not run before app entry")

    monkeypatch.setattr(
        studio,
        "_authorize_canonical_media_upload_asset",
        fake_authorize_media_asset,
        raising=True,
    )
    monkeypatch.setattr(
        studio,
        "require_app_entry",
        fail_require_app_entry,
        raising=True,
    )
    monkeypatch.setattr(
        studio.storage_service,
        "get_storage_service",
        fail_storage_or_mutation,
        raising=True,
    )
    monkeypatch.setattr(
        studio.media_upload_sessions_service,
        "finalize_active_home_player_upload_session",
        fail_storage_or_mutation,
        raising=True,
    )
    monkeypatch.setattr(
        studio.media_pipeline_events_repo,
        "get_media_pipeline_status",
        fail_storage_or_mutation,
        raising=True,
    )

    guarded_calls = [
        lambda: studio.canonical_upload_media_asset_bytes(
            media_asset_id=studio.UUID(MEDIA_ASSET_ID),
            request=DummyRequest(),
            current={"id": TEACHER_ID},
        ),
        lambda: studio.canonical_complete_lesson_media_upload(
            media_asset_id=studio.UUID(MEDIA_ASSET_ID),
            payload=schemas.CanonicalMediaAssetUploadCompletionRequest(),
            current={"id": TEACHER_ID},
        ),
        lambda: studio.canonical_read_media_asset_status(
            media_asset_id=studio.UUID(MEDIA_ASSET_ID),
            current={"id": TEACHER_ID},
        ),
    ]

    for call in guarded_calls:
        with pytest.raises(studio.HTTPException) as exc_info:
            await call()
        assert exc_info.value.status_code == 403
        assert exc_info.value.detail == "canonical_app_entry_required"

    assert len(calls) == len(guarded_calls)
    signature = inspect.signature(studio.canonical_complete_lesson_media_upload)

    assert signature.parameters["current"].annotation is studio.CurrentUser


async def test_canonical_upload_bytes_storage_timeout_fails_closed(monkeypatch, caplog):
    assert_storage_called = False

    class DummyRequest:
        headers = {
            "content-length": "3",
            "content-type": "audio/wav",
            "x-aveli-upload-session": UPLOAD_SESSION_ID,
            "x-request-id": "fallback-request-id",
        }
        state = SimpleNamespace(request_id="route-request-id")

        async def stream(self):
            yield b"wav"

    class FailingStorage:
        async def upload_object(self, object_path, **kwargs):
            assert object_path == f"media/{MEDIA_ASSET_ID}/source"
            assert kwargs["content_type"] == "audio/wav"
            assert kwargs["content_length"] == 3
            assert kwargs["media_asset_id"] == MEDIA_ASSET_ID
            raise studio.storage_service.StorageServiceError(
                "Supabase Storage upload timed out",
                phase="timeout",
                bucket=studio.storage_service.settings.media_source_bucket,
                object_path=object_path,
                content_type=kwargs["content_type"],
                content_length=kwargs["content_length"],
                elapsed_ms=1250,
            )

    async def fake_authorize_media_asset(**kwargs):
        assert kwargs["media_asset_id"] == MEDIA_ASSET_ID
        return {
            "id": MEDIA_ASSET_ID,
            "state": "pending_upload",
            "purpose": "home_player_audio",
            "media_type": "audio",
            "ingest_format": "wav",
            "original_object_path": f"media/{MEDIA_ASSET_ID}/source",
        }

    async def fail_assert_storage_write(media_asset):
        nonlocal assert_storage_called
        assert_storage_called = True
        raise AssertionError("storage verification must not run after upload failure")

    monkeypatch.setattr(
        studio,
        "_authorize_canonical_media_upload_asset",
        fake_authorize_media_asset,
        raising=True,
    )
    monkeypatch.setattr(
        studio.storage_service,
        "get_storage_service",
        lambda bucket: FailingStorage(),
        raising=True,
    )
    monkeypatch.setattr(
        studio,
        "_assert_canonical_media_storage_write",
        fail_assert_storage_write,
        raising=True,
    )
    monkeypatch.setattr(
        studio,
        "require_app_entry",
        _allow_app_entry,
        raising=True,
    )

    caplog.set_level("WARNING", logger=studio.logger.name)
    with pytest.raises(studio.HTTPException) as exc_info:
        await studio.canonical_upload_media_asset_bytes(
            media_asset_id=studio.UUID(MEDIA_ASSET_ID),
            request=DummyRequest(),
            current={"id": TEACHER_ID},
        )

    assert exc_info.value.status_code == 503
    assert exc_info.value.detail == "Storage upload failed"
    assert assert_storage_called is False

    records = [
        record
        for record in caplog.records
        if record.getMessage().startswith("MEDIA_UPLOAD_STORAGE_FAILURE")
    ]
    assert len(records) == 1
    record = records[0]
    assert record.event == "MEDIA_UPLOAD_STORAGE_FAILURE"
    assert record.media_asset_id == MEDIA_ASSET_ID
    assert record.upload_session_id == UPLOAD_SESSION_ID
    assert record.user_id == TEACHER_ID
    assert record.request_id == "route-request-id"
    assert record.phase == "timeout"
    assert record.bucket == studio.storage_service.settings.media_source_bucket
    assert record.object_path == f"media/{MEDIA_ASSET_ID}/source"
    assert record.content_type == "audio/wav"
    assert record.content_length == 3
    assert record.elapsed_ms == 1250


async def test_canonical_upload_completion_rejects_missing_storage_object(
    monkeypatch,
):
    completed: list[str] = []
    expected_bucket = studio.storage_service.settings.media_source_bucket
    expected_path = f"media/{MEDIA_ASSET_ID}/source"

    async def fake_authorize_media_asset(**kwargs):
        assert kwargs["media_asset_id"] == MEDIA_ASSET_ID
        return {
            "id": MEDIA_ASSET_ID,
            "state": "pending_upload",
            "purpose": "lesson_media",
            "media_type": "audio",
            "ingest_format": "wav",
            "original_object_path": expected_path,
        }

    async def fake_fetch_storage_object_existence(pairs):
        assert list(pairs) == [(expected_bucket, expected_path)]
        return {(expected_bucket, expected_path): False}, True

    async def fail_mark_uploaded(*, media_id: str):
        completed.append(media_id)
        raise AssertionError("missing source object must not mark uploaded")

    monkeypatch.setattr(
        studio,
        "_authorize_canonical_media_upload_asset",
        fake_authorize_media_asset,
        raising=True,
    )
    monkeypatch.setattr(
        studio.storage_objects,
        "fetch_storage_object_existence",
        fake_fetch_storage_object_existence,
        raising=True,
    )
    monkeypatch.setattr(
        studio.media_assets_repo,
        "mark_lesson_media_pipeline_asset_uploaded",
        fail_mark_uploaded,
        raising=True,
    )
    monkeypatch.setattr(
        studio,
        "require_app_entry",
        _allow_app_entry,
        raising=True,
    )

    with pytest.raises(studio.HTTPException) as exc_info:
        await studio.canonical_complete_lesson_media_upload(
            media_asset_id=studio.UUID(MEDIA_ASSET_ID),
            payload=schemas.CanonicalMediaAssetUploadCompletionRequest(),
            current={"id": TEACHER_ID},
        )

    assert exc_info.value.status_code == 409
    assert exc_info.value.detail == "Uploaded file is missing from storage"
    assert completed == []


async def test_canonical_upload_completion_accepts_local_namespaced_source_path(
    monkeypatch,
):
    completed: list[str] = []
    expected_bucket = studio.storage_service.settings.media_source_bucket
    expected_path = _expected_canonical_source_path(MEDIA_ASSET_ID)

    async def fake_authorize_media_asset(**kwargs):
        assert kwargs["media_asset_id"] == MEDIA_ASSET_ID
        return {
            "id": MEDIA_ASSET_ID,
            "state": "pending_upload",
            "purpose": "lesson_media",
            "media_type": "document",
            "ingest_format": "pdf",
            "original_object_path": expected_path,
        }

    async def fake_fetch_storage_object_existence(pairs):
        assert list(pairs) == [(expected_bucket, expected_path)]
        return {(expected_bucket, expected_path): True}, True

    async def fake_mark_uploaded(*, media_id: str):
        completed.append(media_id)
        return {"id": media_id, "state": "uploaded"}

    async def fake_record_event(**kwargs):
        assert kwargs["media_asset_id"] == MEDIA_ASSET_ID
        assert kwargs["event_type"] == "upload_completed"

    monkeypatch.setattr(
        studio,
        "_authorize_canonical_media_upload_asset",
        fake_authorize_media_asset,
        raising=True,
    )
    monkeypatch.setattr(
        studio.storage_objects,
        "fetch_storage_object_existence",
        fake_fetch_storage_object_existence,
        raising=True,
    )
    monkeypatch.setattr(
        studio.media_assets_repo,
        "mark_lesson_media_pipeline_asset_uploaded",
        fake_mark_uploaded,
        raising=True,
    )
    monkeypatch.setattr(
        studio.media_pipeline_events_repo,
        "record_media_pipeline_event_safely",
        fake_record_event,
        raising=True,
    )
    monkeypatch.setattr(
        studio,
        "require_app_entry",
        _allow_app_entry,
        raising=True,
    )

    response = await studio.canonical_complete_lesson_media_upload(
        media_asset_id=studio.UUID(MEDIA_ASSET_ID),
        payload=schemas.CanonicalMediaAssetUploadCompletionRequest(),
        current={"id": TEACHER_ID},
    )

    assert str(response.media_asset_id) == MEDIA_ASSET_ID
    assert response.asset_state == "uploaded"
    assert completed == [MEDIA_ASSET_ID]


async def test_home_player_chunk_receipt_does_not_mark_media_asset_uploaded(
    monkeypatch,
):
    chunk_route = getattr(studio, "canonical_upload_home_player_media_chunk", None)
    assert chunk_route is not None, (
        "Home Player WAV uploads must use the backend chunk/spool receipt route."
    )
    session_service = getattr(studio, "media_upload_sessions_service", None)
    assert session_service is not None, (
        "Home Player chunk routes must delegate to the upload-session service."
    )
    chunk_calls: list[dict[str, object]] = []

    class DummyRequest:
        headers = {
            "content-length": "10",
            "content-range": "bytes 0-9/10",
            "content-type": "audio/wav",
            "x-aveli-chunk-sha256": "a" * 64,
        }

        async def stream(self):
            yield b"wav-header"

    async def fake_authorize_media_asset(**kwargs):
        assert kwargs["media_asset_id"] == MEDIA_ASSET_ID
        return {
            "id": MEDIA_ASSET_ID,
            "state": "pending_upload",
            "purpose": "home_player_audio",
            "media_type": "audio",
            "ingest_format": "wav",
            "original_object_path": f"media/{MEDIA_ASSET_ID}/source",
        }

    async def fake_receive_home_player_upload_chunk(**kwargs):
        chunk_calls.append(dict(kwargs))
        return {
            "upload_session_id": UPLOAD_SESSION_ID,
            "media_asset_id": MEDIA_ASSET_ID,
            "chunk_index": 0,
            "byte_start": 0,
            "byte_end": 9,
            "size_bytes": 10,
            "sha256": "a" * 64,
            "received_bytes": 10,
        }

    async def fail_mark_uploaded(*args, **kwargs):
        raise AssertionError("chunk receipt alone must not mark media_assets uploaded")

    monkeypatch.setattr(
        studio,
        "_authorize_canonical_media_upload_asset",
        fake_authorize_media_asset,
        raising=True,
    )
    monkeypatch.setattr(
        session_service,
        "receive_home_player_upload_chunk",
        fake_receive_home_player_upload_chunk,
        raising=True,
    )
    monkeypatch.setattr(
        studio.media_assets_repo,
        "mark_lesson_media_pipeline_asset_uploaded",
        fail_mark_uploaded,
        raising=True,
    )
    monkeypatch.setattr(
        studio.media_assets_repo,
        "mark_media_asset_uploaded",
        fail_mark_uploaded,
        raising=True,
    )

    response = await chunk_route(
        media_asset_id=studio.UUID(MEDIA_ASSET_ID),
        upload_session_id=studio.UUID(UPLOAD_SESSION_ID),
        chunk_index=0,
        request=DummyRequest(),
        current={"id": TEACHER_ID},
    )

    assert str(response.media_asset_id) == MEDIA_ASSET_ID
    assert str(response.upload_session_id) == UPLOAD_SESSION_ID
    assert response.chunk_index == 0
    assert chunk_calls[0]["media_asset_id"] == MEDIA_ASSET_ID
    assert chunk_calls[0]["upload_session_id"] == UPLOAD_SESSION_ID
    assert chunk_calls[0]["owner_user_id"] == TEACHER_ID


async def test_home_player_upload_completion_delegates_to_active_session_finalize(
    monkeypatch,
):
    session_service = getattr(studio, "media_upload_sessions_service", None)
    assert session_service is not None
    finalize_calls: list[dict[str, object]] = []

    async def fake_authorize_media_asset(**kwargs):
        assert kwargs["media_asset_id"] == MEDIA_ASSET_ID
        return {
            "id": MEDIA_ASSET_ID,
            "state": "pending_upload",
            "purpose": "home_player_audio",
            "media_type": "audio",
            "owner_user_id": TEACHER_ID,
            "original_object_path": f"media/{MEDIA_ASSET_ID}/source",
        }

    async def fake_finalize_active_home_player_upload_session(**kwargs):
        finalize_calls.append(dict(kwargs))
        return {
            "upload_session_id": UPLOAD_SESSION_ID,
            "media_asset_id": MEDIA_ASSET_ID,
            "asset_state": "uploaded",
        }

    async def fail_storage_assert(*args, **kwargs):
        raise AssertionError(
            "active Home Player upload-completion must finalize the upload session"
        )

    async def fail_mark_uploaded(*args, **kwargs):
        raise AssertionError("active session finalization owns the uploaded transition")

    monkeypatch.setattr(
        studio,
        "_authorize_canonical_media_upload_asset",
        fake_authorize_media_asset,
        raising=True,
    )
    monkeypatch.setattr(
        session_service,
        "finalize_active_home_player_upload_session",
        fake_finalize_active_home_player_upload_session,
        raising=True,
    )
    monkeypatch.setattr(
        studio,
        "_assert_canonical_media_storage_write",
        fail_storage_assert,
        raising=True,
    )
    monkeypatch.setattr(
        studio.media_assets_repo,
        "mark_lesson_media_pipeline_asset_uploaded",
        fail_mark_uploaded,
        raising=True,
    )
    monkeypatch.setattr(
        studio,
        "require_app_entry",
        _allow_app_entry,
        raising=True,
    )

    response = await studio.canonical_complete_lesson_media_upload(
        media_asset_id=studio.UUID(MEDIA_ASSET_ID),
        payload=schemas.CanonicalMediaAssetUploadCompletionRequest(),
        current={"id": TEACHER_ID},
    )

    assert str(response.media_asset_id) == MEDIA_ASSET_ID
    assert response.asset_state == "uploaded"
    assert finalize_calls[0]["media_asset_id"] == MEDIA_ASSET_ID
    assert finalize_calls[0]["owner_user_id"] == TEACHER_ID


async def test_canonical_media_retry_processing_requeues_failed_video(monkeypatch):
    authorize_calls: list[dict[str, object]] = []
    retry_calls: list[str] = []

    async def fake_authorize_media_asset(**kwargs):
        authorize_calls.append(dict(kwargs))
        return {
            "id": MEDIA_ASSET_ID,
            "state": "failed",
            "purpose": "lesson_media",
            "media_type": "video",
            "original_object_path": f"media/{MEDIA_ASSET_ID}/source",
        }

    async def fake_retry_media_processing(media_asset_id: str):
        retry_calls.append(media_asset_id)
        return {
            "id": media_asset_id,
            "state": "processing",
            "failure_reason": None,
            "failure_timestamp": None,
        }

    monkeypatch.setattr(
        studio,
        "_authorize_canonical_media_upload_asset",
        fake_authorize_media_asset,
        raising=True,
    )
    monkeypatch.setattr(
        studio.media_transcode_worker,
        "retry_media_processing",
        fake_retry_media_processing,
        raising=True,
    )

    response = await studio.canonical_retry_media_asset_processing(
        media_asset_id=studio.UUID(MEDIA_ASSET_ID),
        current={"id": TEACHER_ID},
    )

    assert response.asset_state == "processing"
    assert response.failure_reason is None
    assert retry_calls == [MEDIA_ASSET_ID]
    assert authorize_calls[0]["media_asset_id"] == MEDIA_ASSET_ID


async def test_canonical_media_retry_processing_blocks_ready_video(monkeypatch):
    async def fake_authorize_media_asset(**kwargs):
        return {
            "id": MEDIA_ASSET_ID,
            "state": "ready",
            "purpose": "lesson_media",
            "media_type": "video",
        }

    async def fake_retry_media_processing(media_asset_id: str):
        raise studio.media_assets_repo.MediaProcessingRetryNotAllowedError(
            "ready media retry is not allowed"
        )

    monkeypatch.setattr(
        studio,
        "_authorize_canonical_media_upload_asset",
        fake_authorize_media_asset,
        raising=True,
    )
    monkeypatch.setattr(
        studio.media_transcode_worker,
        "retry_media_processing",
        fake_retry_media_processing,
        raising=True,
    )

    with pytest.raises(studio.HTTPException) as exc_info:
        await studio.canonical_retry_media_asset_processing(
            media_asset_id=studio.UUID(MEDIA_ASSET_ID),
            current={"id": TEACHER_ID},
        )

    assert exc_info.value.status_code == 409
    assert exc_info.value.detail == "ready media retry is not allowed"


async def test_course_cover_upload_url_persists_metadata_without_exposing_storage(
    monkeypatch,
) -> None:
    created: dict[str, object] = {}
    course_id = "55555555-5555-5555-5555-555555555555"

    async def fake_authoring_context(*, course_id: str, current):
        assert str(current["id"]) == TEACHER_ID
        return course_id

    async def fake_create_media_asset(**kwargs):
        created.update(kwargs)
        return {"id": MEDIA_ASSET_ID, "state": "pending_upload"}

    monkeypatch.setattr(
        studio,
        "_require_canonical_course_cover_authoring_context",
        fake_authoring_context,
        raising=True,
    )
    monkeypatch.setattr(
        studio.media_assets_repo,
        "create_media_asset",
        fake_create_media_asset,
        raising=True,
    )
    monkeypatch.setattr(
        studio,
        "uuid4",
        lambda: studio.UUID(MEDIA_ASSET_ID),
        raising=True,
    )

    response = await studio.canonical_issue_course_cover_upload_url(
        course_id=studio.UUID(course_id),
        payload=schemas.CanonicalCourseCoverUploadUrlRequest(
            filename="cover art.png",
            mime_type="image/png",
            size_bytes=12,
        ),
        current={"id": TEACHER_ID},
    )

    assert str(response.media_asset_id) == MEDIA_ASSET_ID
    assert response.upload_endpoint == f"/api/media-assets/{MEDIA_ASSET_ID}/upload-bytes"
    assert _payload_keys(response.model_dump(mode="json")).isdisjoint(
        FORBIDDEN_MEDIA_FIELDS | {"headers", "storage_bucket"}
    )
    assert created["purpose"] == "course_cover"
    assert created["media_asset_id"] == MEDIA_ASSET_ID
    assert created["original_filename"] == "cover art.png"
    assert created["course_id"] == course_id
    _assert_canonical_source_path(created["original_object_path"], MEDIA_ASSET_ID)
    assert "cover art.png" not in str(created["original_object_path"])


async def test_home_player_upload_url_persists_owner_metadata_without_exposing_storage(
    monkeypatch,
) -> None:
    created: dict[str, object] = {}
    session_calls: list[dict[str, object]] = []
    expires_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
    session_service = getattr(studio, "media_upload_sessions_service", None)
    assert session_service is not None, (
        "Home Player upload-url must create a DB-backed chunk upload session."
    )

    async def fake_create_media_asset(**kwargs):
        created.update(kwargs)
        return {"id": MEDIA_ASSET_ID, "state": "pending_upload"}

    async def fake_create_home_player_upload_session(**kwargs):
        session_calls.append(dict(kwargs))
        return {
            "id": UPLOAD_SESSION_ID,
            "media_asset_id": MEDIA_ASSET_ID,
            "owner_user_id": TEACHER_ID,
            "state": "open",
            "total_bytes": 12,
            "content_type": "audio/wav",
            "chunk_size": 8 * 1024 * 1024,
            "expected_chunks": 1,
            "received_bytes": 0,
            "expires_at": expires_at,
        }

    monkeypatch.setattr(
        studio.media_assets_repo,
        "create_media_asset",
        fake_create_media_asset,
        raising=True,
    )
    monkeypatch.setattr(
        studio,
        "uuid4",
        lambda: studio.UUID(MEDIA_ASSET_ID),
        raising=True,
    )
    monkeypatch.setattr(
        session_service,
        "create_home_player_upload_session",
        fake_create_home_player_upload_session,
        raising=True,
    )

    response = await studio.canonical_issue_home_player_upload_url(
        payload=schemas.CanonicalHomePlayerMediaUploadUrlRequest(
            filename="focus mix.wav",
            mime_type="audio/wav",
            size_bytes=12,
        ),
        current={"id": TEACHER_ID},
    )

    assert str(response.media_asset_id) == MEDIA_ASSET_ID
    assert str(response.upload_session_id) == UPLOAD_SESSION_ID
    assert response.upload_endpoint == (
        f"/api/media-assets/{MEDIA_ASSET_ID}/upload-sessions/"
        f"{UPLOAD_SESSION_ID}/chunks/0"
    )
    assert response.chunk_upload_url_template == (
        f"/api/media-assets/{MEDIA_ASSET_ID}/upload-sessions/"
        f"{UPLOAD_SESSION_ID}/chunks/{{chunk_index}}"
    )
    assert response.session_status_endpoint == (
        f"/api/media-assets/{MEDIA_ASSET_ID}/upload-sessions/"
        f"{UPLOAD_SESSION_ID}/status"
    )
    assert response.finalize_endpoint == (
        f"/api/media-assets/{MEDIA_ASSET_ID}/upload-sessions/"
        f"{UPLOAD_SESSION_ID}/finalize"
    )
    assert response.chunk_size == 8 * 1024 * 1024
    assert response.expected_chunks == 1
    assert _payload_keys(response.model_dump(mode="json")).isdisjoint(
        FORBIDDEN_MEDIA_FIELDS | {"headers", "storage_bucket"}
    )
    assert created["purpose"] == "home_player_audio"
    assert created["media_asset_id"] == MEDIA_ASSET_ID
    assert created["original_filename"] == "focus mix.wav"
    assert created["owner_user_id"] == TEACHER_ID
    _assert_canonical_source_path(created["original_object_path"], MEDIA_ASSET_ID)
    assert "focus mix.wav" not in str(created["original_object_path"])
    assert session_calls[0]["media_asset"]["id"] == MEDIA_ASSET_ID
    assert session_calls[0]["owner_user_id"] == TEACHER_ID
    assert session_calls[0]["total_bytes"] == 12
    assert session_calls[0]["content_type"] == "audio/wav"


async def test_home_player_upload_url_uses_media_asset_id_paths_for_duplicate_filenames(
    monkeypatch,
) -> None:
    created: list[dict[str, object]] = []
    media_asset_ids = iter((MEDIA_ASSET_ID, MEDIA_ASSET_ID_2))
    upload_session_ids = iter((UPLOAD_SESSION_ID, UPLOAD_SESSION_ID_2))
    session_service = getattr(studio, "media_upload_sessions_service", None)
    assert session_service is not None, (
        "Home Player upload-url must create one upload session per media asset."
    )

    async def fake_create_media_asset(**kwargs):
        created.append(dict(kwargs))
        return {"id": kwargs["media_asset_id"], "state": "pending_upload"}

    async def fake_create_home_player_upload_session(**kwargs):
        media_asset = kwargs["media_asset"]
        return {
            "id": next(upload_session_ids),
            "media_asset_id": media_asset["id"],
            "owner_user_id": TEACHER_ID,
            "state": "open",
            "total_bytes": kwargs["total_bytes"],
            "content_type": kwargs["content_type"],
            "chunk_size": 8 * 1024 * 1024,
            "expected_chunks": 1,
            "received_bytes": 0,
            "expires_at": datetime(2026, 1, 1, tzinfo=timezone.utc),
        }

    monkeypatch.setattr(
        studio.media_assets_repo,
        "create_media_asset",
        fake_create_media_asset,
        raising=True,
    )
    monkeypatch.setattr(
        studio,
        "uuid4",
        lambda: studio.UUID(next(media_asset_ids)),
        raising=True,
    )
    monkeypatch.setattr(
        session_service,
        "create_home_player_upload_session",
        fake_create_home_player_upload_session,
        raising=True,
    )

    first = await studio.canonical_issue_home_player_upload_url(
        payload=schemas.CanonicalHomePlayerMediaUploadUrlRequest(
            filename="focus mix #?.m4a",
            mime_type="audio/mp4",
            size_bytes=12,
        ),
        current={"id": TEACHER_ID},
    )
    second = await studio.canonical_issue_home_player_upload_url(
        payload=schemas.CanonicalHomePlayerMediaUploadUrlRequest(
            filename="focus mix #?.m4a",
            mime_type="audio/mp4",
            size_bytes=12,
        ),
        current={"id": TEACHER_ID},
    )

    assert str(first.media_asset_id) == MEDIA_ASSET_ID
    assert str(second.media_asset_id) == MEDIA_ASSET_ID_2
    assert str(first.upload_session_id) == UPLOAD_SESSION_ID
    assert str(second.upload_session_id) == UPLOAD_SESSION_ID_2
    _assert_canonical_source_path(created[0]["original_object_path"], MEDIA_ASSET_ID)
    _assert_canonical_source_path(created[1]["original_object_path"], MEDIA_ASSET_ID_2)
    assert created[0]["original_object_path"] != created[1]["original_object_path"]
    assert "focus mix #?.m4a" not in str(created[0]["original_object_path"])
    assert "focus mix #?.m4a" not in str(created[1]["original_object_path"])


async def test_canonical_placement_attaches_uploaded_asset_without_asset_creation(
    monkeypatch,
):
    placements: list[dict[str, object]] = []

    async def fake_authoring_context(*, lesson_id: str, current):
        assert lesson_id == LESSON_ID
        return "55555555-5555-5555-5555-555555555555"

    async def fake_authorize_media_asset(**kwargs):
        assert kwargs["media_asset_id"] == MEDIA_ASSET_ID
        assert kwargs["expected_lesson_id"] == LESSON_ID
        return {"id": MEDIA_ASSET_ID, "state": "uploaded"}

    async def fake_asset_is_linked(media_asset_id: str):
        assert media_asset_id == MEDIA_ASSET_ID
        return False

    async def fake_create_lesson_media(**kwargs):
        placements.append(dict(kwargs))
        return {
            "lesson_media_id": LESSON_MEDIA_ID,
            "lesson_id": LESSON_ID,
            "media_asset_id": MEDIA_ASSET_ID,
            "position": 1,
            "media_type": "document",
            "state": "uploaded",
        }

    async def fail_create_media_asset(**kwargs):
        raise AssertionError("placement must not create media_assets")

    monkeypatch.setattr(
        studio,
        "_require_canonical_lesson_media_authoring_context",
        fake_authoring_context,
        raising=True,
    )
    monkeypatch.setattr(
        studio,
        "_authorize_canonical_lesson_media_asset",
        fake_authorize_media_asset,
        raising=True,
    )
    monkeypatch.setattr(
        studio.courses_repo,
        "lesson_media_asset_is_linked",
        fake_asset_is_linked,
        raising=True,
    )
    monkeypatch.setattr(
        studio.courses_repo,
        "create_lesson_media",
        fake_create_lesson_media,
        raising=True,
    )
    monkeypatch.setattr(
        studio.media_assets_repo,
        "create_media_asset",
        fail_create_media_asset,
        raising=True,
    )

    response = await studio.canonical_create_lesson_media_placement(
        lesson_id=studio.UUID(LESSON_ID),
        payload=schemas.CanonicalLessonMediaPlacementCreate(
            media_asset_id=studio.UUID(MEDIA_ASSET_ID),
        ),
        current={"id": TEACHER_ID},
    )

    assert str(response.lesson_media_id) == LESSON_MEDIA_ID
    assert str(response.media_asset_id) == MEDIA_ASSET_ID
    assert response.asset_state == "uploaded"
    assert placements == [
        {"lesson_id": LESSON_ID, "media_asset_id": MEDIA_ASSET_ID}
    ]


async def test_canonical_video_placement_create_persists_display_orientation(
    monkeypatch,
):
    placements: list[dict] = []

    async def fake_authoring_context(*, lesson_id: str, current):
        assert lesson_id == LESSON_ID
        return "55555555-5555-5555-5555-555555555555"

    async def fake_authorize_media_asset(**kwargs):
        assert kwargs["media_asset_id"] == MEDIA_ASSET_ID
        assert kwargs["expected_lesson_id"] == LESSON_ID
        return {
            "id": MEDIA_ASSET_ID,
            "media_type": "video",
            "state": "uploaded",
        }

    async def fake_asset_is_linked(media_asset_id: str):
        assert media_asset_id == MEDIA_ASSET_ID
        return False

    async def fake_create_lesson_media(**kwargs):
        placements.append(dict(kwargs))
        return {
            "lesson_media_id": LESSON_MEDIA_ID,
            "lesson_id": LESSON_ID,
            "media_asset_id": MEDIA_ASSET_ID,
            "position": 1,
            "media_type": "video",
            "display_orientation": "portrait",
            "state": "uploaded",
        }

    monkeypatch.setattr(
        studio,
        "_require_canonical_lesson_media_authoring_context",
        fake_authoring_context,
        raising=True,
    )
    monkeypatch.setattr(
        studio,
        "_authorize_canonical_lesson_media_asset",
        fake_authorize_media_asset,
        raising=True,
    )
    monkeypatch.setattr(
        studio.courses_repo,
        "lesson_media_asset_is_linked",
        fake_asset_is_linked,
        raising=True,
    )
    monkeypatch.setattr(
        studio.courses_repo,
        "create_lesson_media",
        fake_create_lesson_media,
        raising=True,
    )

    response = await studio.canonical_create_lesson_media_placement(
        lesson_id=studio.UUID(LESSON_ID),
        payload=schemas.CanonicalLessonMediaPlacementCreate(
            media_asset_id=studio.UUID(MEDIA_ASSET_ID),
            display_orientation="portrait",
        ),
        current={"id": TEACHER_ID},
    )

    payload = response.model_dump(mode="json")
    assert payload["media_type"] == "video"
    assert payload["display_orientation"] == "portrait"
    assert "media" not in payload
    assert placements == [
        {
            "lesson_id": LESSON_ID,
            "media_asset_id": MEDIA_ASSET_ID,
            "display_orientation": "portrait",
        }
    ]


async def test_canonical_video_placement_create_uses_backend_default_orientation(
    monkeypatch,
):
    placements: list[dict] = []

    async def fake_authoring_context(*, lesson_id: str, current):
        assert lesson_id == LESSON_ID
        return "55555555-5555-5555-5555-555555555555"

    async def fake_authorize_media_asset(**kwargs):
        assert kwargs["media_asset_id"] == MEDIA_ASSET_ID
        return {
            "id": MEDIA_ASSET_ID,
            "media_type": "video",
            "state": "uploaded",
        }

    async def fake_asset_is_linked(media_asset_id: str):
        assert media_asset_id == MEDIA_ASSET_ID
        return False

    async def fake_create_lesson_media(**kwargs):
        placements.append(dict(kwargs))
        return {
            "lesson_media_id": LESSON_MEDIA_ID,
            "lesson_id": LESSON_ID,
            "media_asset_id": MEDIA_ASSET_ID,
            "position": 1,
            "media_type": "video",
            "display_orientation": "landscape",
            "state": "uploaded",
        }

    monkeypatch.setattr(
        studio,
        "_require_canonical_lesson_media_authoring_context",
        fake_authoring_context,
        raising=True,
    )
    monkeypatch.setattr(
        studio,
        "_authorize_canonical_lesson_media_asset",
        fake_authorize_media_asset,
        raising=True,
    )
    monkeypatch.setattr(
        studio.courses_repo,
        "lesson_media_asset_is_linked",
        fake_asset_is_linked,
        raising=True,
    )
    monkeypatch.setattr(
        studio.courses_repo,
        "create_lesson_media",
        fake_create_lesson_media,
        raising=True,
    )

    response = await studio.canonical_create_lesson_media_placement(
        lesson_id=studio.UUID(LESSON_ID),
        payload=schemas.CanonicalLessonMediaPlacementCreate(
            media_asset_id=studio.UUID(MEDIA_ASSET_ID),
        ),
        current={"id": TEACHER_ID},
    )

    payload = response.model_dump(mode="json")
    assert payload["display_orientation"] == "landscape"
    assert placements == [
        {
            "lesson_id": LESSON_ID,
            "media_asset_id": MEDIA_ASSET_ID,
        }
    ]


async def test_canonical_placement_create_rejects_non_video_orientation(
    monkeypatch,
):
    async def fake_authoring_context(*, lesson_id: str, current):
        assert lesson_id == LESSON_ID
        return "55555555-5555-5555-5555-555555555555"

    async def fake_authorize_media_asset(**kwargs):
        assert kwargs["media_asset_id"] == MEDIA_ASSET_ID
        return {
            "id": MEDIA_ASSET_ID,
            "media_type": "image",
            "state": "uploaded",
        }

    async def fail_asset_is_linked(media_asset_id: str):
        raise AssertionError("non-video display_orientation must fail before linking")

    monkeypatch.setattr(
        studio,
        "_require_canonical_lesson_media_authoring_context",
        fake_authoring_context,
        raising=True,
    )
    monkeypatch.setattr(
        studio,
        "_authorize_canonical_lesson_media_asset",
        fake_authorize_media_asset,
        raising=True,
    )
    monkeypatch.setattr(
        studio.courses_repo,
        "lesson_media_asset_is_linked",
        fail_asset_is_linked,
        raising=True,
    )

    with pytest.raises(studio.HTTPException) as excinfo:
        await studio.canonical_create_lesson_media_placement(
            lesson_id=studio.UUID(LESSON_ID),
            payload=schemas.CanonicalLessonMediaPlacementCreate(
                media_asset_id=studio.UUID(MEDIA_ASSET_ID),
                display_orientation="portrait",
            ),
            current={"id": TEACHER_ID},
        )

    assert excinfo.value.status_code == 400
    assert excinfo.value.detail == (
        "display_orientation is valid only for lesson video placements"
    )


async def test_canonical_placement_read_returns_backend_authored_media(monkeypatch):
    async def fake_get_lesson_media_by_id_for_studio(lesson_media_id: str):
        assert lesson_media_id == LESSON_MEDIA_ID
        return {
            "lesson_media_id": LESSON_MEDIA_ID,
            "lesson_id": LESSON_ID,
            "media_asset_id": MEDIA_ASSET_ID,
            "position": 1,
            "media_type": "document",
            "state": "ready",
        }

    async def fake_authoring_context(*, lesson_id: str, current):
        assert lesson_id == LESSON_ID
        return "55555555-5555-5555-5555-555555555555"

    async def fake_compose_studio_media(**kwargs):
        assert kwargs["lesson_media_id"] == LESSON_MEDIA_ID
        assert kwargs["media_asset_id"] == MEDIA_ASSET_ID
        return schemas.ResolvedMedia(
            media_id=studio.UUID(MEDIA_ASSET_ID),
            state="ready",
            resolved_url="https://cdn.test/guide.pdf",
        )

    monkeypatch.setattr(
        studio.courses_repo,
        "get_lesson_media_by_id_for_studio",
        fake_get_lesson_media_by_id_for_studio,
        raising=True,
    )
    monkeypatch.setattr(
        studio,
        "_require_canonical_lesson_media_authoring_context",
        fake_authoring_context,
        raising=True,
    )
    monkeypatch.setattr(
        studio,
        "_compose_studio_media",
        fake_compose_studio_media,
        raising=True,
    )

    response = await studio.canonical_get_lesson_media_placement(
        lesson_media_id=studio.UUID(LESSON_MEDIA_ID),
        current={"id": TEACHER_ID},
    )

    payload = response.model_dump(mode="json")
    assert payload == {
        "lesson_media_id": LESSON_MEDIA_ID,
        "lesson_id": LESSON_ID,
        "media_asset_id": MEDIA_ASSET_ID,
        "position": 1,
        "media_type": "document",
        "asset_state": "ready",
        "media": {
            "media_id": MEDIA_ASSET_ID,
            "state": "ready",
            "resolved_url": "https://cdn.test/guide.pdf",
        },
    }
    assert "preview_ready" not in payload
    assert "original_name" not in payload


async def test_canonical_video_placement_read_returns_display_orientation_sibling(
    monkeypatch,
):
    async def fake_get_lesson_media_by_id_for_studio(lesson_media_id: str):
        assert lesson_media_id == LESSON_MEDIA_ID
        return {
            "lesson_media_id": LESSON_MEDIA_ID,
            "lesson_id": LESSON_ID,
            "media_asset_id": MEDIA_ASSET_ID,
            "position": 1,
            "media_type": "video",
            "display_orientation": "portrait",
            "state": "ready",
        }

    async def fake_authoring_context(*, lesson_id: str, current):
        assert lesson_id == LESSON_ID
        return "55555555-5555-5555-5555-555555555555"

    async def fake_compose_studio_media(**kwargs):
        assert kwargs["lesson_media_id"] == LESSON_MEDIA_ID
        assert kwargs["media_asset_id"] == MEDIA_ASSET_ID
        return schemas.ResolvedMedia(
            media_id=studio.UUID(MEDIA_ASSET_ID),
            state="ready",
            resolved_url="https://cdn.test/video.m3u8",
        )

    monkeypatch.setattr(
        studio.courses_repo,
        "get_lesson_media_by_id_for_studio",
        fake_get_lesson_media_by_id_for_studio,
        raising=True,
    )
    monkeypatch.setattr(
        studio,
        "_require_canonical_lesson_media_authoring_context",
        fake_authoring_context,
        raising=True,
    )
    monkeypatch.setattr(
        studio,
        "_compose_studio_media",
        fake_compose_studio_media,
        raising=True,
    )

    response = await studio.canonical_get_lesson_media_placement(
        lesson_media_id=studio.UUID(LESSON_MEDIA_ID),
        current={"id": TEACHER_ID},
    )

    payload = response.model_dump(mode="json")
    assert payload["display_orientation"] == "portrait"
    assert payload["media"] == {
        "media_id": MEDIA_ASSET_ID,
        "state": "ready",
        "resolved_url": "https://cdn.test/video.m3u8",
    }
    assert "display_orientation" not in payload["media"]


async def test_canonical_video_placement_patch_same_orientation_does_not_reprocess(
    monkeypatch,
):
    async def fake_get_lesson_media_by_id_for_studio(lesson_media_id: str):
        assert lesson_media_id == LESSON_MEDIA_ID
        return {
            "lesson_media_id": LESSON_MEDIA_ID,
            "lesson_id": LESSON_ID,
            "media_asset_id": MEDIA_ASSET_ID,
            "position": 1,
            "media_type": "video",
            "display_orientation": "landscape",
            "state": "ready",
        }

    async def fake_authoring_context(*, lesson_id: str, current):
        assert lesson_id == LESSON_ID
        assert str(current["id"]) == TEACHER_ID
        return "55555555-5555-5555-5555-555555555555"

    async def fail_update_lesson_media_display_orientation_with_reprocess(**kwargs):
        raise AssertionError("same orientation must not reprocess")

    async def fail_resolve_lesson_media_playback(**kwargs):
        raise AssertionError("orientation patch must not resolve playback")

    async def fail_delete_lesson_video_hls_playback_artifacts(*args, **kwargs):
        raise AssertionError("same orientation must not invalidate HLS")

    async def fail_record_media_pipeline_event_safely(*args, **kwargs):
        raise AssertionError("same orientation must not emit retry event")

    monkeypatch.setattr(
        studio.courses_repo,
        "get_lesson_media_by_id_for_studio",
        fake_get_lesson_media_by_id_for_studio,
        raising=True,
    )
    monkeypatch.setattr(
        studio,
        "_require_canonical_lesson_media_authoring_context",
        fake_authoring_context,
        raising=True,
    )
    monkeypatch.setattr(
        studio.courses_repo,
        "update_lesson_media_display_orientation_with_reprocess",
        fail_update_lesson_media_display_orientation_with_reprocess,
        raising=True,
    )
    monkeypatch.setattr(
        studio.lesson_playback_service,
        "resolve_lesson_media_playback",
        fail_resolve_lesson_media_playback,
        raising=True,
    )
    monkeypatch.setattr(
        studio.media_cleanup,
        "delete_lesson_video_hls_playback_artifacts",
        fail_delete_lesson_video_hls_playback_artifacts,
        raising=True,
    )
    monkeypatch.setattr(
        studio.media_pipeline_events_repo,
        "record_media_pipeline_event_safely",
        fail_record_media_pipeline_event_safely,
        raising=True,
    )

    response = await studio.canonical_update_lesson_media_placement(
        lesson_media_id=studio.UUID(LESSON_MEDIA_ID),
        payload=schemas.CanonicalLessonMediaPlacementPatch(
            display_orientation="landscape",
        ),
        current={"id": TEACHER_ID},
    )

    payload = response.model_dump(mode="json")
    assert payload == {
        "lesson_media_id": LESSON_MEDIA_ID,
        "lesson_id": LESSON_ID,
        "media_asset_id": MEDIA_ASSET_ID,
        "position": 1,
        "media_type": "video",
        "display_orientation": "landscape",
        "asset_state": "ready",
    }
    assert "media" not in payload


async def test_canonical_video_placement_patch_orientation_change_reprocesses_and_invalidates_hls(
    monkeypatch,
):
    update_calls: list[dict[str, str]] = []
    cleanup_calls: list[dict[str, object]] = []
    event_calls: list[dict[str, object]] = []

    async def fake_get_lesson_media_by_id_for_studio(lesson_media_id: str):
        assert lesson_media_id == LESSON_MEDIA_ID
        return {
            "lesson_media_id": LESSON_MEDIA_ID,
            "lesson_id": LESSON_ID,
            "media_asset_id": MEDIA_ASSET_ID,
            "position": 1,
            "media_type": "video",
            "display_orientation": "landscape",
            "state": "ready",
        }

    async def fake_authoring_context(*, lesson_id: str, current):
        assert lesson_id == LESSON_ID
        assert str(current["id"]) == TEACHER_ID
        return "55555555-5555-5555-5555-555555555555"

    async def fake_update_lesson_media_display_orientation_with_reprocess(**kwargs):
        update_calls.append(dict(kwargs))
        return {
            "lesson_media_id": LESSON_MEDIA_ID,
            "lesson_id": LESSON_ID,
            "media_asset_id": MEDIA_ASSET_ID,
            "position": 1,
            "media_type": "video",
            "display_orientation": kwargs["display_orientation"],
            "state": "processing",
            "reprocess_triggered": True,
            "next_retry_at": datetime(2026, 5, 11, tzinfo=timezone.utc),
            "stale_hls_asset": {
                "id": MEDIA_ASSET_ID,
                "purpose": "lesson_media",
                "media_type": "video",
                "playback_format": "hls",
                "playback_object_path": (
                    f"media/{MEDIA_ASSET_ID}/playback/hls/index.m3u8"
                ),
            },
        }

    async def fake_delete_lesson_video_hls_playback_artifacts(asset):
        cleanup_calls.append(dict(asset))
        return {
            "deleted": [
                {
                    "bucket": "media",
                    "path": f"media/{MEDIA_ASSET_ID}/playback/hls/index.m3u8",
                }
            ],
            "remaining": [],
        }

    async def fake_record_media_pipeline_event_safely(**kwargs):
        event_calls.append(dict(kwargs))

    monkeypatch.setattr(
        studio.courses_repo,
        "get_lesson_media_by_id_for_studio",
        fake_get_lesson_media_by_id_for_studio,
        raising=True,
    )
    monkeypatch.setattr(
        studio,
        "_require_canonical_lesson_media_authoring_context",
        fake_authoring_context,
        raising=True,
    )
    monkeypatch.setattr(
        studio.courses_repo,
        "update_lesson_media_display_orientation_with_reprocess",
        fake_update_lesson_media_display_orientation_with_reprocess,
        raising=True,
    )
    monkeypatch.setattr(
        studio.media_cleanup,
        "delete_lesson_video_hls_playback_artifacts",
        fake_delete_lesson_video_hls_playback_artifacts,
        raising=True,
    )
    monkeypatch.setattr(
        studio.media_pipeline_events_repo,
        "record_media_pipeline_event_safely",
        fake_record_media_pipeline_event_safely,
        raising=True,
    )

    response = await studio.canonical_update_lesson_media_placement(
        lesson_media_id=studio.UUID(LESSON_MEDIA_ID),
        payload=schemas.CanonicalLessonMediaPlacementPatch(
            display_orientation="portrait",
        ),
        current={"id": TEACHER_ID},
    )

    payload = response.model_dump(mode="json")
    assert payload == {
        "lesson_media_id": LESSON_MEDIA_ID,
        "lesson_id": LESSON_ID,
        "media_asset_id": MEDIA_ASSET_ID,
        "position": 1,
        "media_type": "video",
        "display_orientation": "portrait",
        "asset_state": "processing",
    }
    assert update_calls == [
        {
            "lesson_media_id": LESSON_MEDIA_ID,
            "display_orientation": "portrait",
        }
    ]
    assert cleanup_calls == [
        {
            "id": MEDIA_ASSET_ID,
            "purpose": "lesson_media",
            "media_type": "video",
            "playback_format": "hls",
            "playback_object_path": f"media/{MEDIA_ASSET_ID}/playback/hls/index.m3u8",
        }
    ]
    assert event_calls[0]["media_asset_id"] == MEDIA_ASSET_ID
    assert event_calls[0]["asset_state"] == "processing"
    assert event_calls[0]["metadata"]["reason"] == (
        "lesson_video_display_orientation_changed"
    )
    assert event_calls[0]["metadata"]["artifact_invalidation"] == {
        "strategy": "delete_canonical_hls_prefix_and_playlist",
        "deleted": 1,
        "remaining": 0,
    }


async def test_canonical_video_placement_patch_blocks_shared_asset_orientation_change(
    monkeypatch,
):
    async def fake_get_lesson_media_by_id_for_studio(lesson_media_id: str):
        assert lesson_media_id == LESSON_MEDIA_ID
        return {
            "lesson_media_id": LESSON_MEDIA_ID,
            "lesson_id": LESSON_ID,
            "media_asset_id": MEDIA_ASSET_ID,
            "position": 1,
            "media_type": "video",
            "display_orientation": "landscape",
            "state": "ready",
        }

    async def fake_authoring_context(*, lesson_id: str, current):
        assert lesson_id == LESSON_ID
        return "55555555-5555-5555-5555-555555555555"

    async def fake_update_lesson_media_display_orientation_with_reprocess(**kwargs):
        raise studio.courses_repo.SharedVideoAssetOrientationConflictError(
            "shared video assets cannot change display_orientation"
        )

    async def fail_delete_lesson_video_hls_playback_artifacts(*args, **kwargs):
        raise AssertionError("shared asset conflict must not invalidate HLS")

    monkeypatch.setattr(
        studio.courses_repo,
        "get_lesson_media_by_id_for_studio",
        fake_get_lesson_media_by_id_for_studio,
        raising=True,
    )
    monkeypatch.setattr(
        studio,
        "_require_canonical_lesson_media_authoring_context",
        fake_authoring_context,
        raising=True,
    )
    monkeypatch.setattr(
        studio.courses_repo,
        "update_lesson_media_display_orientation_with_reprocess",
        fake_update_lesson_media_display_orientation_with_reprocess,
        raising=True,
    )
    monkeypatch.setattr(
        studio.media_cleanup,
        "delete_lesson_video_hls_playback_artifacts",
        fail_delete_lesson_video_hls_playback_artifacts,
        raising=True,
    )

    with pytest.raises(studio.HTTPException) as excinfo:
        await studio.canonical_update_lesson_media_placement(
            lesson_media_id=studio.UUID(LESSON_MEDIA_ID),
            payload=schemas.CanonicalLessonMediaPlacementPatch(
                display_orientation="portrait",
            ),
            current={"id": TEACHER_ID},
        )

    assert excinfo.value.status_code == 409
    assert excinfo.value.detail == {
        "code": "shared_video_asset_orientation_conflict",
        "message": "shared video assets cannot change display_orientation",
    }


async def test_canonical_video_placement_patch_rejects_invalid_orientation():
    with pytest.raises(ValidationError):
        schemas.CanonicalLessonMediaPlacementPatch(
            display_orientation="square",
        )


async def test_canonical_video_placement_patch_rejects_non_video(
    monkeypatch,
):
    async def fake_get_lesson_media_by_id_for_studio(lesson_media_id: str):
        assert lesson_media_id == LESSON_MEDIA_ID
        return {
            "lesson_media_id": LESSON_MEDIA_ID,
            "lesson_id": LESSON_ID,
            "media_asset_id": MEDIA_ASSET_ID,
            "position": 1,
            "media_type": "image",
            "state": "ready",
        }

    async def fake_authoring_context(*, lesson_id: str, current):
        assert lesson_id == LESSON_ID
        return "55555555-5555-5555-5555-555555555555"

    async def fail_update_lesson_media_display_orientation_with_reprocess(**kwargs):
        raise AssertionError("non-video orientation patch must not update")

    monkeypatch.setattr(
        studio.courses_repo,
        "get_lesson_media_by_id_for_studio",
        fake_get_lesson_media_by_id_for_studio,
        raising=True,
    )
    monkeypatch.setattr(
        studio,
        "_require_canonical_lesson_media_authoring_context",
        fake_authoring_context,
        raising=True,
    )
    monkeypatch.setattr(
        studio.courses_repo,
        "update_lesson_media_display_orientation_with_reprocess",
        fail_update_lesson_media_display_orientation_with_reprocess,
        raising=True,
    )

    with pytest.raises(studio.HTTPException) as excinfo:
        await studio.canonical_update_lesson_media_placement(
            lesson_media_id=studio.UUID(LESSON_MEDIA_ID),
            payload=schemas.CanonicalLessonMediaPlacementPatch(
                display_orientation="portrait",
            ),
            current={"id": TEACHER_ID},
        )

    assert excinfo.value.status_code == 400
    assert excinfo.value.detail == (
        "display_orientation is valid only for lesson video placements"
    )


async def test_canonical_video_placement_patch_missing_placement_404(
    monkeypatch,
):
    async def fake_get_lesson_media_by_id_for_studio(lesson_media_id: str):
        assert lesson_media_id == LESSON_MEDIA_ID
        return None

    async def fail_authoring_context(**kwargs):
        raise AssertionError("missing placement must fail before ownership")

    async def fail_update_lesson_media_display_orientation_with_reprocess(**kwargs):
        raise AssertionError("missing placement must not update")

    monkeypatch.setattr(
        studio.courses_repo,
        "get_lesson_media_by_id_for_studio",
        fake_get_lesson_media_by_id_for_studio,
        raising=True,
    )
    monkeypatch.setattr(
        studio,
        "_require_canonical_lesson_media_authoring_context",
        fail_authoring_context,
        raising=True,
    )
    monkeypatch.setattr(
        studio.courses_repo,
        "update_lesson_media_display_orientation_with_reprocess",
        fail_update_lesson_media_display_orientation_with_reprocess,
        raising=True,
    )

    with pytest.raises(studio.HTTPException) as excinfo:
        await studio.canonical_update_lesson_media_placement(
            lesson_media_id=studio.UUID(LESSON_MEDIA_ID),
            payload=schemas.CanonicalLessonMediaPlacementPatch(
                display_orientation="portrait",
            ),
            current={"id": TEACHER_ID},
        )

    assert excinfo.value.status_code == 404
    assert excinfo.value.detail == "Lesson media not found"


async def test_canonical_video_placement_patch_requires_owner(
    monkeypatch,
):
    async def fake_get_lesson_media_by_id_for_studio(lesson_media_id: str):
        assert lesson_media_id == LESSON_MEDIA_ID
        return {
            "lesson_media_id": LESSON_MEDIA_ID,
            "lesson_id": LESSON_ID,
            "media_asset_id": MEDIA_ASSET_ID,
            "position": 1,
            "media_type": "video",
            "display_orientation": "landscape",
            "state": "ready",
        }

    async def fake_authoring_context(*, lesson_id: str, current):
        assert lesson_id == LESSON_ID
        raise studio.HTTPException(status_code=403, detail="Not course owner")

    async def fail_update_lesson_media_display_orientation_with_reprocess(**kwargs):
        raise AssertionError("unauthorized orientation patch must not update")

    monkeypatch.setattr(
        studio.courses_repo,
        "get_lesson_media_by_id_for_studio",
        fake_get_lesson_media_by_id_for_studio,
        raising=True,
    )
    monkeypatch.setattr(
        studio,
        "_require_canonical_lesson_media_authoring_context",
        fake_authoring_context,
        raising=True,
    )
    monkeypatch.setattr(
        studio.courses_repo,
        "update_lesson_media_display_orientation_with_reprocess",
        fail_update_lesson_media_display_orientation_with_reprocess,
        raising=True,
    )

    with pytest.raises(studio.HTTPException) as excinfo:
        await studio.canonical_update_lesson_media_placement(
            lesson_media_id=studio.UUID(LESSON_MEDIA_ID),
            payload=schemas.CanonicalLessonMediaPlacementPatch(
                display_orientation="portrait",
            ),
            current={"id": "99999999-9999-9999-9999-999999999999"},
        )

    assert excinfo.value.status_code == 403
    assert excinfo.value.detail == "Not course owner"


async def test_canonical_video_placement_patch_follow_up_read_preserves_media_shape(
    monkeypatch,
):
    async def fake_get_lesson_media_by_id_for_studio(lesson_media_id: str):
        assert lesson_media_id == LESSON_MEDIA_ID
        return {
            "lesson_media_id": LESSON_MEDIA_ID,
            "lesson_id": LESSON_ID,
            "media_asset_id": MEDIA_ASSET_ID,
            "position": 1,
            "media_type": "video",
            "display_orientation": "portrait",
            "state": "ready",
        }

    async def fake_authoring_context(*, lesson_id: str, current):
        assert lesson_id == LESSON_ID
        return "55555555-5555-5555-5555-555555555555"

    async def fake_compose_studio_media(**kwargs):
        assert kwargs["lesson_media_id"] == LESSON_MEDIA_ID
        assert kwargs["media_asset_id"] == MEDIA_ASSET_ID
        return schemas.ResolvedMedia(
            media_id=studio.UUID(MEDIA_ASSET_ID),
            state="ready",
            resolved_url="https://cdn.test/video.m3u8",
        )

    monkeypatch.setattr(
        studio.courses_repo,
        "get_lesson_media_by_id_for_studio",
        fake_get_lesson_media_by_id_for_studio,
        raising=True,
    )
    monkeypatch.setattr(
        studio,
        "_require_canonical_lesson_media_authoring_context",
        fake_authoring_context,
        raising=True,
    )
    monkeypatch.setattr(
        studio,
        "_compose_studio_media",
        fake_compose_studio_media,
        raising=True,
    )

    response = await studio.canonical_get_lesson_media_placement(
        lesson_media_id=studio.UUID(LESSON_MEDIA_ID),
        current={"id": TEACHER_ID},
    )

    payload = response.model_dump(mode="json")
    assert payload["display_orientation"] == "portrait"
    assert payload["media"] == {
        "media_id": MEDIA_ASSET_ID,
        "state": "ready",
        "resolved_url": "https://cdn.test/video.m3u8",
    }
    assert "display_orientation" not in payload["media"]


@pytest.mark.parametrize("asset_state", ["uploaded", "processing", "failed"])
async def test_canonical_placement_read_returns_null_media_until_ready(
    monkeypatch,
    asset_state: str,
):
    async def fake_get_lesson_media_by_id_for_studio(lesson_media_id: str):
        assert lesson_media_id == LESSON_MEDIA_ID
        return {
            "lesson_media_id": LESSON_MEDIA_ID,
            "lesson_id": LESSON_ID,
            "media_asset_id": MEDIA_ASSET_ID,
            "position": 1,
            "media_type": "audio",
            "state": asset_state,
        }

    async def fake_authoring_context(*, lesson_id: str, current):
        assert lesson_id == LESSON_ID
        return "55555555-5555-5555-5555-555555555555"

    async def fail_resolve_lesson_media_playback(**kwargs):
        raise AssertionError("non-ready media must not request playback")

    monkeypatch.setattr(
        studio.courses_repo,
        "get_lesson_media_by_id_for_studio",
        fake_get_lesson_media_by_id_for_studio,
        raising=True,
    )
    monkeypatch.setattr(
        studio,
        "_require_canonical_lesson_media_authoring_context",
        fake_authoring_context,
        raising=True,
    )
    monkeypatch.setattr(
        studio.lesson_playback_service,
        "resolve_lesson_media_playback",
        fail_resolve_lesson_media_playback,
        raising=True,
    )

    response = await studio.canonical_get_lesson_media_placement(
        lesson_media_id=studio.UUID(LESSON_MEDIA_ID),
        current={"id": TEACHER_ID},
    )

    payload = response.model_dump(mode="json")
    assert payload["media_type"] == "audio"
    assert payload["asset_state"] == asset_state
    assert payload["media"] is None


async def test_canonical_audio_placement_read_returns_ready_mp3_media(monkeypatch):
    async def fake_get_lesson_media_by_id_for_studio(lesson_media_id: str):
        assert lesson_media_id == LESSON_MEDIA_ID
        return {
            "lesson_media_id": LESSON_MEDIA_ID,
            "lesson_id": LESSON_ID,
            "media_asset_id": MEDIA_ASSET_ID,
            "position": 1,
            "media_type": "audio",
            "state": "ready",
        }

    async def fake_authoring_context(*, lesson_id: str, current):
        assert lesson_id == LESSON_ID
        return "55555555-5555-5555-5555-555555555555"

    async def fake_resolve_lesson_media_playback(*, lesson_media_id: str, user_id: str):
        assert lesson_media_id == LESSON_MEDIA_ID
        assert user_id == TEACHER_ID
        return {"resolved_url": "https://cdn.test/media/playback.mp3"}

    monkeypatch.setattr(
        studio.courses_repo,
        "get_lesson_media_by_id_for_studio",
        fake_get_lesson_media_by_id_for_studio,
        raising=True,
    )
    monkeypatch.setattr(
        studio,
        "_require_canonical_lesson_media_authoring_context",
        fake_authoring_context,
        raising=True,
    )
    monkeypatch.setattr(
        studio.lesson_playback_service,
        "resolve_lesson_media_playback",
        fake_resolve_lesson_media_playback,
        raising=True,
    )

    response = await studio.canonical_get_lesson_media_placement(
        lesson_media_id=studio.UUID(LESSON_MEDIA_ID),
        current={"id": TEACHER_ID},
    )

    payload = response.model_dump(mode="json")
    assert payload["media_type"] == "audio"
    assert payload["asset_state"] == "ready"
    assert payload["media"] == {
        "media_id": MEDIA_ASSET_ID,
        "state": "ready",
        "resolved_url": "https://cdn.test/media/playback.mp3",
    }


async def test_canonical_placement_reorder_updates_only_lesson_media_position(
    monkeypatch,
):
    reorder_calls: list[tuple[str, list[str]]] = []

    async def fake_authoring_context(*, lesson_id: str, current):
        assert lesson_id == LESSON_ID
        assert str(current["id"]) == TEACHER_ID
        return "55555555-5555-5555-5555-555555555555"

    async def fake_reorder_lesson_media(
        lesson_id: str,
        ordered_lesson_media_ids: list[str],
    ):
        reorder_calls.append((lesson_id, list(ordered_lesson_media_ids)))

    async def fail_delete_media_asset(*args, **kwargs):
        raise AssertionError("reorder must not delete media_assets")

    async def fail_lifecycle_request(*args, **kwargs):
        raise AssertionError("reorder must not request cleanup")

    monkeypatch.setattr(
        studio,
        "_require_canonical_lesson_media_authoring_context",
        fake_authoring_context,
        raising=True,
    )
    monkeypatch.setattr(
        studio.courses_repo,
        "reorder_lesson_media",
        fake_reorder_lesson_media,
        raising=True,
    )
    monkeypatch.setattr(
        studio.media_assets_repo,
        "delete_media_asset",
        fail_delete_media_asset,
        raising=False,
    )
    monkeypatch.setattr(
        studio.media_cleanup,
        "request_lifecycle_evaluation",
        fail_lifecycle_request,
        raising=True,
    )

    response = await studio.canonical_reorder_lesson_media_placements(
        lesson_id=studio.UUID(LESSON_ID),
        payload=schemas.StudioLessonMediaReorder(
            lesson_media_ids=[
                studio.UUID(LESSON_MEDIA_ID_2),
                studio.UUID(LESSON_MEDIA_ID),
            ],
        ),
        current={"id": TEACHER_ID},
    )

    assert response == {"ok": True}
    assert reorder_calls == [
        (LESSON_ID, [LESSON_MEDIA_ID_2, LESSON_MEDIA_ID])
    ]


@pytest.mark.parametrize("asset_state", ["pending_upload", "uploaded", "failed"])
async def test_canonical_placement_delete_removes_only_target_link(
    monkeypatch,
    asset_state: str,
):
    delete_calls: list[tuple[str, str]] = []
    media_asset_delete_calls: list[
        tuple[tuple[object, ...], dict[str, object]]
    ] = []
    lifecycle_calls: list[dict[str, object]] = []

    async def fake_get_lesson_media_by_id_for_studio(lesson_media_id: str):
        assert lesson_media_id == LESSON_MEDIA_ID
        return {
            "lesson_media_id": LESSON_MEDIA_ID,
            "lesson_id": LESSON_ID,
            "media_asset_id": MEDIA_ASSET_ID,
            "position": 1,
            "media_type": "document",
            "state": asset_state,
        }

    async def fake_authoring_context(*, lesson_id: str, current):
        assert lesson_id == LESSON_ID
        assert str(current["id"]) == TEACHER_ID
        return "55555555-5555-5555-5555-555555555555"

    async def fake_delete_lesson_media(lesson_id: str, lesson_media_id: str):
        delete_calls.append((lesson_id, lesson_media_id))
        return {
            "id": LESSON_MEDIA_ID,
            "lesson_id": LESSON_ID,
            "media_asset_id": MEDIA_ASSET_ID,
            "position": 1,
        }

    async def fake_lifecycle_request(**kwargs):
        lifecycle_calls.append(dict(kwargs))
        return 1

    async def fake_lesson_content_references_lesson_media(
        lesson_id: str,
        lesson_media_id: str,
        teacher_id: str,
    ) -> bool:
        assert lesson_id == LESSON_ID
        assert lesson_media_id == LESSON_MEDIA_ID
        assert teacher_id == TEACHER_ID
        return False

    async def fail_delete_media_asset(*args, **kwargs):
        media_asset_delete_calls.append((args, dict(kwargs)))
        raise AssertionError("placement delete must not delete media_assets")

    monkeypatch.setattr(
        studio.courses_repo,
        "get_lesson_media_by_id_for_studio",
        fake_get_lesson_media_by_id_for_studio,
        raising=True,
    )
    monkeypatch.setattr(
        studio,
        "_require_canonical_lesson_media_authoring_context",
        fake_authoring_context,
        raising=True,
    )
    monkeypatch.setattr(
        studio.courses_repo,
        "delete_lesson_media",
        fake_delete_lesson_media,
        raising=True,
    )
    monkeypatch.setattr(
        studio.media_cleanup,
        "request_lifecycle_evaluation",
        fake_lifecycle_request,
        raising=True,
    )
    monkeypatch.setattr(
        studio.courses_service,
        "lesson_content_references_lesson_media",
        fake_lesson_content_references_lesson_media,
        raising=True,
    )
    monkeypatch.setattr(
        studio.media_assets_repo,
        "delete_media_asset",
        fail_delete_media_asset,
        raising=False,
    )

    response = await studio.canonical_delete_lesson_media_placement(
        lesson_media_id=studio.UUID(LESSON_MEDIA_ID),
        current={"id": TEACHER_ID},
    )

    assert response == {"deleted": True}
    assert delete_calls == [(LESSON_ID, LESSON_MEDIA_ID)]
    assert media_asset_delete_calls == []
    assert lifecycle_calls == [
        {
            "media_asset_ids": [MEDIA_ASSET_ID],
            "trigger_source": "placement_delete",
            "subject_type": "lesson_media",
            "subject_id": LESSON_MEDIA_ID,
        }
    ]


async def test_canonical_placement_delete_rejects_referenced_lesson_content(
    monkeypatch,
):
    delete_calls: list[tuple[str, str]] = []
    lifecycle_calls: list[dict[str, object]] = []

    async def fake_get_lesson_media_by_id_for_studio(lesson_media_id: str):
        assert lesson_media_id == LESSON_MEDIA_ID
        return {
            "lesson_media_id": LESSON_MEDIA_ID,
            "lesson_id": LESSON_ID,
            "media_asset_id": MEDIA_ASSET_ID,
            "position": 1,
            "media_type": "document",
            "state": "ready",
        }

    async def fake_authoring_context(*, lesson_id: str, current):
        assert lesson_id == LESSON_ID
        assert str(current["id"]) == TEACHER_ID
        return "55555555-5555-5555-5555-555555555555"

    async def fake_lesson_content_references_lesson_media(
        lesson_id: str,
        lesson_media_id: str,
        teacher_id: str,
    ) -> bool:
        assert lesson_id == LESSON_ID
        assert lesson_media_id == LESSON_MEDIA_ID
        assert teacher_id == TEACHER_ID
        return True

    async def fake_delete_lesson_media(lesson_id: str, lesson_media_id: str):
        delete_calls.append((lesson_id, lesson_media_id))
        raise AssertionError("referenced placement must not be deleted")

    async def fake_lifecycle_request(**kwargs):
        lifecycle_calls.append(dict(kwargs))
        raise AssertionError("referenced placement must not request cleanup")

    monkeypatch.setattr(
        studio.courses_repo,
        "get_lesson_media_by_id_for_studio",
        fake_get_lesson_media_by_id_for_studio,
        raising=True,
    )
    monkeypatch.setattr(
        studio,
        "_require_canonical_lesson_media_authoring_context",
        fake_authoring_context,
        raising=True,
    )
    monkeypatch.setattr(
        studio.courses_service,
        "lesson_content_references_lesson_media",
        fake_lesson_content_references_lesson_media,
        raising=True,
    )
    monkeypatch.setattr(
        studio.courses_repo,
        "delete_lesson_media",
        fake_delete_lesson_media,
        raising=True,
    )
    monkeypatch.setattr(
        studio.media_cleanup,
        "request_lifecycle_evaluation",
        fake_lifecycle_request,
        raising=True,
    )

    with pytest.raises(studio.HTTPException) as exc_info:
        await studio.canonical_delete_lesson_media_placement(
            lesson_media_id=studio.UUID(LESSON_MEDIA_ID),
            current={"id": TEACHER_ID},
        )

    assert exc_info.value.status_code == 409
    assert exc_info.value.detail == "Lesson media is still referenced by lesson content"
    assert delete_calls == []
    assert lifecycle_calls == []


@pytest.mark.parametrize(
    ("asset_state", "detail"),
    [
        ("processing", "Media asset is still processing and cannot be deleted"),
        ("ready", "Ready media deletion is handled by media lifecycle cleanup"),
    ],
)
async def test_canonical_placement_delete_rejects_unsafe_asset_states(
    monkeypatch,
    asset_state: str,
    detail: str,
):
    delete_calls: list[tuple[str, str]] = []
    lifecycle_calls: list[dict[str, object]] = []

    async def fake_get_lesson_media_by_id_for_studio(lesson_media_id: str):
        assert lesson_media_id == LESSON_MEDIA_ID
        return {
            "lesson_media_id": LESSON_MEDIA_ID,
            "lesson_id": LESSON_ID,
            "media_asset_id": MEDIA_ASSET_ID,
            "position": 1,
            "media_type": "document",
            "state": asset_state,
        }

    async def fake_authoring_context(*, lesson_id: str, current):
        assert lesson_id == LESSON_ID
        assert str(current["id"]) == TEACHER_ID
        return "55555555-5555-5555-5555-555555555555"

    async def fake_lesson_content_references_lesson_media(
        lesson_id: str,
        lesson_media_id: str,
        teacher_id: str,
    ) -> bool:
        assert lesson_id == LESSON_ID
        assert lesson_media_id == LESSON_MEDIA_ID
        assert teacher_id == TEACHER_ID
        return False

    async def fake_delete_lesson_media(lesson_id: str, lesson_media_id: str):
        delete_calls.append((lesson_id, lesson_media_id))
        raise AssertionError("unsafe asset state must not delete placement")

    async def fake_lifecycle_request(**kwargs):
        lifecycle_calls.append(dict(kwargs))
        raise AssertionError("unsafe asset state must not request cleanup")

    monkeypatch.setattr(
        studio.courses_repo,
        "get_lesson_media_by_id_for_studio",
        fake_get_lesson_media_by_id_for_studio,
        raising=True,
    )
    monkeypatch.setattr(
        studio,
        "_require_canonical_lesson_media_authoring_context",
        fake_authoring_context,
        raising=True,
    )
    monkeypatch.setattr(
        studio.courses_service,
        "lesson_content_references_lesson_media",
        fake_lesson_content_references_lesson_media,
        raising=True,
    )
    monkeypatch.setattr(
        studio.courses_repo,
        "delete_lesson_media",
        fake_delete_lesson_media,
        raising=True,
    )
    monkeypatch.setattr(
        studio.media_cleanup,
        "request_lifecycle_evaluation",
        fake_lifecycle_request,
        raising=True,
    )

    with pytest.raises(studio.HTTPException) as exc_info:
        await studio.canonical_delete_lesson_media_placement(
            lesson_media_id=studio.UUID(LESSON_MEDIA_ID),
            current={"id": TEACHER_ID},
        )

    assert exc_info.value.status_code == 409
    assert exc_info.value.detail == detail
    assert delete_calls == []
    assert lifecycle_calls == []


async def test_canonical_delete_all_removes_ready_placement_asset_and_storage(
    monkeypatch,
):
    course_id = "55555555-5555-5555-5555-555555555555"
    delete_all_calls: list[dict[str, str]] = []
    lifecycle_calls: list[dict[str, object]] = []

    async def fake_get_lesson_media_by_id_for_studio(lesson_media_id: str):
        assert lesson_media_id == LESSON_MEDIA_ID
        return {
            "lesson_media_id": LESSON_MEDIA_ID,
            "lesson_id": LESSON_ID,
            "media_asset_id": MEDIA_ASSET_ID,
            "position": 1,
            "media_type": "image",
            "state": "ready",
        }

    async def fake_authoring_context(*, lesson_id: str, current):
        assert lesson_id == LESSON_ID
        assert str(current["id"]) == TEACHER_ID
        return course_id

    async def fake_get_lesson_media_pipeline_asset(media_asset_id: str):
        assert media_asset_id == MEDIA_ASSET_ID
        return {
            "id": MEDIA_ASSET_ID,
            "media_type": "image",
            "purpose": "lesson_media",
            "lesson_id": LESSON_ID,
            "course_id": course_id,
            "original_object_path": f"media/{MEDIA_ASSET_ID}/source",
            "state": "ready",
        }

    async def fake_lesson_content_references_lesson_media(
        lesson_id: str,
        lesson_media_id: str,
        teacher_id: str,
    ) -> bool:
        assert lesson_id == LESSON_ID
        assert lesson_media_id == LESSON_MEDIA_ID
        assert teacher_id == TEACHER_ID
        return False

    async def fake_delete_lesson_media_placement_and_asset(**kwargs):
        delete_all_calls.append(dict(kwargs))
        return {
            "deleted": True,
            "lesson_media_id": LESSON_MEDIA_ID,
            "media_asset_id": MEDIA_ASSET_ID,
            "storage_cleanup": {
                "deleted": [
                    {
                        "bucket": "course-media",
                        "path": f"media/{MEDIA_ASSET_ID}/source",
                    },
                    {
                        "bucket": "course-media",
                        "path": f"media/{MEDIA_ASSET_ID}/playback.jpg",
                    },
                ],
                "remaining": [],
            },
        }

    async def fail_lifecycle_request(**kwargs):
        lifecycle_calls.append(dict(kwargs))
        raise AssertionError("delete-all must not enqueue implicit lifecycle cleanup")

    monkeypatch.setattr(
        studio.courses_repo,
        "get_lesson_media_by_id_for_studio",
        fake_get_lesson_media_by_id_for_studio,
        raising=True,
    )
    monkeypatch.setattr(
        studio,
        "_require_canonical_lesson_media_authoring_context",
        fake_authoring_context,
        raising=True,
    )
    monkeypatch.setattr(
        studio.media_assets_repo,
        "get_lesson_media_pipeline_asset",
        fake_get_lesson_media_pipeline_asset,
        raising=True,
    )
    monkeypatch.setattr(
        studio.courses_service,
        "lesson_content_references_lesson_media",
        fake_lesson_content_references_lesson_media,
        raising=True,
    )
    monkeypatch.setattr(
        studio.media_cleanup,
        "delete_lesson_media_placement_and_asset",
        fake_delete_lesson_media_placement_and_asset,
        raising=True,
    )
    monkeypatch.setattr(
        studio.media_cleanup,
        "request_lifecycle_evaluation",
        fail_lifecycle_request,
        raising=True,
    )

    response = await studio.canonical_delete_lesson_media_placement_and_asset(
        lesson_media_id=studio.UUID(LESSON_MEDIA_ID),
        current={"id": TEACHER_ID},
    )

    assert response.deleted is True
    assert str(response.lesson_media_id) == LESSON_MEDIA_ID
    assert str(response.lesson_id) == LESSON_ID
    assert str(response.media_asset_id) == MEDIA_ASSET_ID
    assert response.storage_targets_deleted == 2
    assert response.storage_targets_remaining == 0
    assert delete_all_calls == [
        {
            "lesson_id": LESSON_ID,
            "lesson_media_id": LESSON_MEDIA_ID,
            "media_asset_id": MEDIA_ASSET_ID,
        }
    ]
    assert lifecycle_calls == []


async def test_canonical_delete_all_rejects_referenced_lesson_content(
    monkeypatch,
):
    delete_all_calls: list[dict[str, str]] = []

    async def fake_get_lesson_media_by_id_for_studio(lesson_media_id: str):
        assert lesson_media_id == LESSON_MEDIA_ID
        return {
            "lesson_media_id": LESSON_MEDIA_ID,
            "lesson_id": LESSON_ID,
            "media_asset_id": MEDIA_ASSET_ID,
            "position": 1,
            "media_type": "image",
            "state": "ready",
        }

    async def fake_authoring_context(*, lesson_id: str, current):
        assert lesson_id == LESSON_ID
        assert str(current["id"]) == TEACHER_ID
        return "55555555-5555-5555-5555-555555555555"

    async def fake_get_lesson_media_pipeline_asset(media_asset_id: str):
        assert media_asset_id == MEDIA_ASSET_ID
        return {
            "id": MEDIA_ASSET_ID,
            "media_type": "image",
            "purpose": "lesson_media",
            "lesson_id": LESSON_ID,
            "course_id": "55555555-5555-5555-5555-555555555555",
            "original_object_path": f"media/{MEDIA_ASSET_ID}/source",
            "state": "ready",
        }

    async def fake_lesson_content_references_lesson_media(
        lesson_id: str,
        lesson_media_id: str,
        teacher_id: str,
    ) -> bool:
        assert lesson_id == LESSON_ID
        assert lesson_media_id == LESSON_MEDIA_ID
        assert teacher_id == TEACHER_ID
        return True

    async def fail_delete_lesson_media_placement_and_asset(**kwargs):
        delete_all_calls.append(dict(kwargs))
        raise AssertionError("referenced lesson media must not be deleted")

    monkeypatch.setattr(
        studio.courses_repo,
        "get_lesson_media_by_id_for_studio",
        fake_get_lesson_media_by_id_for_studio,
        raising=True,
    )
    monkeypatch.setattr(
        studio,
        "_require_canonical_lesson_media_authoring_context",
        fake_authoring_context,
        raising=True,
    )
    monkeypatch.setattr(
        studio.media_assets_repo,
        "get_lesson_media_pipeline_asset",
        fake_get_lesson_media_pipeline_asset,
        raising=True,
    )
    monkeypatch.setattr(
        studio.courses_service,
        "lesson_content_references_lesson_media",
        fake_lesson_content_references_lesson_media,
        raising=True,
    )
    monkeypatch.setattr(
        studio.media_cleanup,
        "delete_lesson_media_placement_and_asset",
        fail_delete_lesson_media_placement_and_asset,
        raising=True,
    )

    with pytest.raises(studio.HTTPException) as exc_info:
        await studio.canonical_delete_lesson_media_placement_and_asset(
            lesson_media_id=studio.UUID(LESSON_MEDIA_ID),
            current={"id": TEACHER_ID},
        )

    assert exc_info.value.status_code == 409
    assert exc_info.value.detail == "Lesson media is still referenced by lesson content"
    assert delete_all_calls == []


async def test_canonical_delete_all_rejects_processing_asset(
    monkeypatch,
):
    delete_all_calls: list[dict[str, str]] = []

    async def fake_get_lesson_media_by_id_for_studio(lesson_media_id: str):
        assert lesson_media_id == LESSON_MEDIA_ID
        return {
            "lesson_media_id": LESSON_MEDIA_ID,
            "lesson_id": LESSON_ID,
            "media_asset_id": MEDIA_ASSET_ID,
            "position": 1,
            "media_type": "video",
            "state": "processing",
        }

    async def fake_authoring_context(*, lesson_id: str, current):
        assert lesson_id == LESSON_ID
        assert str(current["id"]) == TEACHER_ID
        return "55555555-5555-5555-5555-555555555555"

    async def fake_get_lesson_media_pipeline_asset(media_asset_id: str):
        assert media_asset_id == MEDIA_ASSET_ID
        return {
            "id": MEDIA_ASSET_ID,
            "media_type": "video",
            "purpose": "lesson_media",
            "lesson_id": LESSON_ID,
            "course_id": "55555555-5555-5555-5555-555555555555",
            "original_object_path": f"media/{MEDIA_ASSET_ID}/source",
            "state": "processing",
        }

    async def fake_lesson_content_references_lesson_media(
        lesson_id: str,
        lesson_media_id: str,
        teacher_id: str,
    ) -> bool:
        assert lesson_id == LESSON_ID
        assert lesson_media_id == LESSON_MEDIA_ID
        assert teacher_id == TEACHER_ID
        return False

    async def fail_delete_lesson_media_placement_and_asset(**kwargs):
        delete_all_calls.append(dict(kwargs))
        raise AssertionError("processing media asset must not be deleted")

    monkeypatch.setattr(
        studio.courses_repo,
        "get_lesson_media_by_id_for_studio",
        fake_get_lesson_media_by_id_for_studio,
        raising=True,
    )
    monkeypatch.setattr(
        studio,
        "_require_canonical_lesson_media_authoring_context",
        fake_authoring_context,
        raising=True,
    )
    monkeypatch.setattr(
        studio.media_assets_repo,
        "get_lesson_media_pipeline_asset",
        fake_get_lesson_media_pipeline_asset,
        raising=True,
    )
    monkeypatch.setattr(
        studio.courses_service,
        "lesson_content_references_lesson_media",
        fake_lesson_content_references_lesson_media,
        raising=True,
    )
    monkeypatch.setattr(
        studio.media_cleanup,
        "delete_lesson_media_placement_and_asset",
        fail_delete_lesson_media_placement_and_asset,
        raising=True,
    )

    with pytest.raises(studio.HTTPException) as exc_info:
        await studio.canonical_delete_lesson_media_placement_and_asset(
            lesson_media_id=studio.UUID(LESSON_MEDIA_ID),
            current={"id": TEACHER_ID},
        )

    assert exc_info.value.status_code == 409
    assert (
        exc_info.value.detail == "Media asset is still processing and cannot be deleted"
    )
    assert delete_all_calls == []


async def test_canonical_delete_all_uses_authoritative_asset_state_before_cleanup(
    monkeypatch,
):
    delete_all_calls: list[dict[str, str]] = []

    async def fake_get_lesson_media_by_id_for_studio(lesson_media_id: str):
        assert lesson_media_id == LESSON_MEDIA_ID
        return {
            "lesson_media_id": LESSON_MEDIA_ID,
            "lesson_id": LESSON_ID,
            "media_asset_id": MEDIA_ASSET_ID,
            "position": 1,
            "media_type": "video",
            "state": "ready",
        }

    async def fake_authoring_context(*, lesson_id: str, current):
        assert lesson_id == LESSON_ID
        assert str(current["id"]) == TEACHER_ID
        return "55555555-5555-5555-5555-555555555555"

    async def fake_get_lesson_media_pipeline_asset(media_asset_id: str):
        assert media_asset_id == MEDIA_ASSET_ID
        return {
            "id": MEDIA_ASSET_ID,
            "media_type": "video",
            "purpose": "lesson_media",
            "lesson_id": LESSON_ID,
            "course_id": "55555555-5555-5555-5555-555555555555",
            "original_object_path": f"media/{MEDIA_ASSET_ID}/source",
            "state": "processing",
        }

    async def fake_lesson_content_references_lesson_media(
        lesson_id: str,
        lesson_media_id: str,
        teacher_id: str,
    ) -> bool:
        assert lesson_id == LESSON_ID
        assert lesson_media_id == LESSON_MEDIA_ID
        assert teacher_id == TEACHER_ID
        return False

    async def fail_delete_lesson_media_placement_and_asset(**kwargs):
        delete_all_calls.append(dict(kwargs))
        raise AssertionError("stale ready placement state must not delete asset")

    monkeypatch.setattr(
        studio.courses_repo,
        "get_lesson_media_by_id_for_studio",
        fake_get_lesson_media_by_id_for_studio,
        raising=True,
    )
    monkeypatch.setattr(
        studio,
        "_require_canonical_lesson_media_authoring_context",
        fake_authoring_context,
        raising=True,
    )
    monkeypatch.setattr(
        studio.media_assets_repo,
        "get_lesson_media_pipeline_asset",
        fake_get_lesson_media_pipeline_asset,
        raising=True,
    )
    monkeypatch.setattr(
        studio.courses_service,
        "lesson_content_references_lesson_media",
        fake_lesson_content_references_lesson_media,
        raising=True,
    )
    monkeypatch.setattr(
        studio.media_cleanup,
        "delete_lesson_media_placement_and_asset",
        fail_delete_lesson_media_placement_and_asset,
        raising=True,
    )

    with pytest.raises(studio.HTTPException) as exc_info:
        await studio.canonical_delete_lesson_media_placement_and_asset(
            lesson_media_id=studio.UUID(LESSON_MEDIA_ID),
            current={"id": TEACHER_ID},
        )

    assert exc_info.value.status_code == 409
    assert (
        exc_info.value.detail == "Media asset is still processing and cannot be deleted"
    )
    assert delete_all_calls == []
