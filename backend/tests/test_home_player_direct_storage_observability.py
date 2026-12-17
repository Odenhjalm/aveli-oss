from __future__ import annotations

import inspect
import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from app import beta_route_registry
from app.routes import studio
from app.services import home_player_upload_observability as observability
from app.services import media_upload_sessions as upload_sessions_service
from app.services import storage_service as storage_service_module


ROOT = Path(__file__).resolve().parents[2]
MEDIA_ASSET_ID = "33333333-3333-3333-3333-333333333333"
OWNER_USER_ID = "44444444-4444-4444-4444-444444444444"
UPLOAD_SESSION_ID = "55555555-5555-5555-5555-555555555555"
OBJECT_PATH = f"media/{MEDIA_ASSET_ID}/source"


def _expires_at() -> datetime:
    return datetime.now(timezone.utc) + timedelta(minutes=15)


def _media_asset(*, state: str = "pending_upload") -> dict[str, object]:
    return {
        "id": MEDIA_ASSET_ID,
        "purpose": "home_player_audio",
        "media_type": "audio",
        "state": state,
        "owner_user_id": OWNER_USER_ID,
        "original_object_path": OBJECT_PATH,
    }


def _direct_session(*, state: str = "open") -> dict[str, object]:
    return {
        "id": UPLOAD_SESSION_ID,
        "media_asset_id": MEDIA_ASSET_ID,
        "owner_user_id": OWNER_USER_ID,
        "state": state,
        "upload_protocol": "supabase_tus_signed",
        "total_bytes": 32,
        "content_type": "audio/mpeg",
        "chunk_size": 6 * 1024 * 1024,
        "expected_chunks": 1,
        "received_bytes": 0,
        "storage_bucket": "course-media",
        "storage_object_path": OBJECT_PATH,
        "transport_expires_at": _expires_at(),
        "storage_verification_state": "pending",
        "storage_verified_at": None,
        "cleanup_state": "pending",
        "expires_at": _expires_at(),
    }


def _events(caplog: pytest.LogCaptureFixture) -> list[dict[str, Any]]:
    return [
        record.home_player_upload
        for record in caplog.records
        if hasattr(record, "home_player_upload")
    ]


@pytest.mark.anyio("asyncio")
async def test_direct_storage_creation_emits_redacted_transport_events(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger=observability.logger.name)
    transport_expires_at = _expires_at()

    class FakeStorageService:
        async def create_tus_signed_upload_transport(self, path: str, **kwargs: object):
            return storage_service_module.TusSignedUploadTransport(
                endpoint=(
                    "https://sample-55458b.example.invalid"
                    "/storage/v1/upload/resumable/sign?token=signed-upload-token"
                ),
                headers={
                    "tus-resumable": "1.0.0",
                    "x-signature": "signed-upload-token",
                },
                metadata={
                    "bucketName": "course-media",
                    "objectName": path,
                    "contentType": str(kwargs["content_type"]),
                },
                bucket="course-media",
                path=path,
                expires_in=7200,
                expires_at=transport_expires_at,
            )

    async def fake_create_upload_session(**kwargs: object) -> dict[str, object]:
        return {
            **_direct_session(),
            "id": UPLOAD_SESSION_ID,
            "upload_protocol": kwargs["upload_protocol"],
            "total_bytes": kwargs["total_bytes"],
            "content_type": kwargs["content_type"],
            "chunk_size": kwargs["chunk_size"],
            "expected_chunks": kwargs["expected_chunks"],
            "storage_bucket": kwargs["storage_bucket"],
            "storage_object_path": kwargs["storage_object_path"],
            "transport_expires_at": kwargs["transport_expires_at"],
            "storage_verification_state": kwargs["storage_verification_state"],
            "cleanup_state": kwargs["cleanup_state"],
            "expires_at": kwargs["expires_at"],
        }

    monkeypatch.setattr(
        upload_sessions_service.storage_service,
        "get_storage_service",
        lambda bucket: FakeStorageService(),
        raising=True,
    )
    monkeypatch.setattr(
        upload_sessions_service.upload_sessions_repo,
        "create_upload_session",
        fake_create_upload_session,
        raising=True,
    )

    await upload_sessions_service.create_home_player_direct_storage_upload_session(
        media_asset=_media_asset(),
        owner_user_id=OWNER_USER_ID,
        total_bytes=32,
        content_type="audio/mpeg",
        expires_at=_expires_at(),
    )

    events = _events(caplog)
    assert [event["event"] for event in events] == [
        observability.EVENT_PROTOCOL_SELECTED,
        observability.EVENT_TUS_TRANSPORT_ISSUED,
        observability.EVENT_UPLOAD_SESSION_CREATED,
    ]
    assert {event["plane"] for event in events} == {observability.PLANE_TRANSPORT}
    serialized = json.dumps(events, default=str)
    assert "signed-upload-token" not in serialized
    assert "x-signature" not in serialized
    assert OBJECT_PATH not in serialized
    assert "sample-55458b.example.invalid/storage/v1" not in serialized
    assert "storage_target_sha256" in serialized


@pytest.mark.anyio("asyncio")
async def test_direct_storage_finalize_emits_separate_plane_events(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger=observability.logger.name)
    session = _direct_session()
    verified_session = {
        **session,
        "storage_verification_state": "verified",
        "storage_verified_at": datetime.now(timezone.utc),
    }
    finalized_session = {**verified_session, "state": "finalized"}
    uploaded_asset = {**_media_asset(), "state": "uploaded"}

    class FakeStorageService:
        async def inspect_object(self, path: str, **kwargs: object):
            return storage_service_module.StorageObjectMetadata(
                path=path,
                content_type="audio/mpeg",
                size_bytes=32,
            )

    async def fake_get_session(**kwargs: object) -> dict[str, object]:
        return session

    monkeypatch.setattr(
        upload_sessions_service.upload_sessions_repo,
        "get_upload_session_for_owner_media_asset",
        fake_get_session,
        raising=True,
    )
    monkeypatch.setattr(
        upload_sessions_service.storage_service,
        "get_storage_service",
        lambda bucket: FakeStorageService(),
        raising=True,
    )

    async def fake_mark_verified(**kwargs: object) -> dict[str, object]:
        return verified_session

    async def fake_mark_uploaded(**kwargs: object) -> dict[str, object]:
        return uploaded_asset

    async def fake_mark_finalized(**kwargs: object) -> dict[str, object]:
        return finalized_session

    monkeypatch.setattr(
        upload_sessions_service.upload_sessions_repo,
        "mark_direct_storage_upload_session_verified",
        fake_mark_verified,
        raising=True,
    )
    monkeypatch.setattr(
        upload_sessions_service.media_assets_repo,
        "mark_lesson_media_pipeline_asset_uploaded",
        fake_mark_uploaded,
        raising=True,
    )
    monkeypatch.setattr(
        upload_sessions_service.upload_sessions_repo,
        "mark_upload_session_finalized",
        fake_mark_finalized,
        raising=True,
    )

    result = await upload_sessions_service.finalize_home_player_upload_session(
        media_asset=_media_asset(),
        media_asset_id=MEDIA_ASSET_ID,
        upload_session_id=UPLOAD_SESSION_ID,
        owner_user_id=OWNER_USER_ID,
    )

    assert result["asset_state"] == "uploaded"
    events = _events(caplog)
    event_names = [event["event"] for event in events]
    assert observability.EVENT_FINALIZE_REQUESTED in event_names
    assert observability.EVENT_STORAGE_VERIFICATION_PASSED in event_names
    assert observability.EVENT_ASSET_MARKED_UPLOADED in event_names
    assert observability.EVENT_SESSION_FINALIZED in event_names
    assert all(
        event["plane"] != observability.PLANE_PROCESSING_READINESS
        for event in events
    )
    assert {
        event["plane"]
        for event in events
        if event["event"] == observability.EVENT_STORAGE_VERIFICATION_PASSED
    } == {observability.PLANE_STORAGE_VERIFICATION}
    assert {
        event["plane"]
        for event in events
        if event["event"] == observability.EVENT_ASSET_MARKED_UPLOADED
    } == {observability.PLANE_MEDIA_ASSET_UPLOAD}


@pytest.mark.anyio("asyncio")
async def test_storage_verification_failure_taxonomy_is_redacted(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger=observability.logger.name)
    session = _direct_session()

    class FakeStorageService:
        async def inspect_object(self, path: str, **kwargs: object):
            return storage_service_module.StorageObjectMetadata(
                path=path,
                content_type="audio/mpeg",
                size_bytes=31,
            )

    monkeypatch.setattr(
        upload_sessions_service.storage_service,
        "get_storage_service",
        lambda bucket: FakeStorageService(),
        raising=True,
    )

    with pytest.raises(upload_sessions_service.UploadSourceVerificationError):
        await upload_sessions_service.verify_home_player_direct_storage_source_object(
            session=session,
        )

    events = _events(caplog)
    assert events[-1]["event"] == observability.EVENT_STORAGE_VERIFICATION_FAILED
    assert events[-1]["failure_kind"] == observability.FAILURE_STORAGE_SIZE_MISMATCH
    assert events[-1]["plane"] == observability.PLANE_STORAGE_VERIFICATION
    serialized = json.dumps(events, default=str)
    assert OBJECT_PATH not in serialized


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        (
            "direct storage target is missing",
            observability.FAILURE_STORAGE_TARGET_MISSING,
        ),
        (
            "uploaded source object is missing",
            observability.FAILURE_STORAGE_OBJECT_MISSING,
        ),
        (
            "uploaded source object cannot be verified",
            observability.FAILURE_STORAGE_UNVERIFIED,
        ),
        (
            "uploaded source object size is invalid",
            observability.FAILURE_STORAGE_SIZE_MISMATCH,
        ),
        (
            "uploaded source object content type is invalid",
            observability.FAILURE_STORAGE_CONTENT_TYPE_MISMATCH,
        ),
        ("unexpected", observability.FAILURE_UNKNOWN),
    ],
)
def test_storage_verification_failure_taxonomy_is_stable(
    message: str,
    expected: str,
) -> None:
    assert (
        observability.classify_storage_verification_error(RuntimeError(message))
        == expected
    )


@pytest.mark.anyio("asyncio")
async def test_duplicate_finalize_is_observable(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger=observability.logger.name)
    session = {
        **_direct_session(state="finalized"),
        "storage_verification_state": "verified",
    }

    async def fake_get_session(**kwargs: object) -> dict[str, object]:
        return session

    monkeypatch.setattr(
        upload_sessions_service.upload_sessions_repo,
        "get_upload_session_for_owner_media_asset",
        fake_get_session,
        raising=True,
    )

    await upload_sessions_service.finalize_home_player_upload_session(
        media_asset=_media_asset(state="uploaded"),
        media_asset_id=MEDIA_ASSET_ID,
        upload_session_id=UPLOAD_SESSION_ID,
        owner_user_id=OWNER_USER_ID,
    )

    assert observability.EVENT_DUPLICATE_FINALIZE in {
        event["event"] for event in _events(caplog)
    }


@pytest.mark.anyio("asyncio")
async def test_abandoned_direct_storage_session_count_is_observable(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger=observability.logger.name)

    async def fake_count(**kwargs: object) -> int:
        return 3

    async def fake_expire(**kwargs: object) -> int:
        return 5

    monkeypatch.setattr(
        upload_sessions_service.upload_sessions_repo,
        "count_abandoned_direct_storage_upload_sessions",
        fake_count,
        raising=True,
    )
    monkeypatch.setattr(
        upload_sessions_service.upload_sessions_repo,
        "expire_abandoned_upload_sessions",
        fake_expire,
        raising=True,
    )

    assert await upload_sessions_service.cleanup_abandoned_upload_sessions() == 5
    events = _events(caplog)
    assert events == [
        {
            "event": observability.EVENT_ABANDONED_DIRECT_STORAGE_SESSION_COUNT,
            "plane": observability.PLANE_STORAGE_VERIFICATION,
            "result": "observed",
            "upload_protocol": "supabase_tus_signed",
            "abandoned_session_count": 3,
        }
    ]


def test_home_player_direct_storage_has_fail_closed_subject_allowlist_gate() -> None:
    route_source = inspect.getsource(studio.canonical_issue_home_player_upload_url)
    gate = "if _home_player_direct_storage_uploads_enabled_for_subject("
    direct_create = "create_home_player_direct_storage_upload_session"
    assert gate in route_source
    assert direct_create in route_source
    assert route_source.index(gate) < route_source.index(direct_create)
    assert "cohort" not in route_source.lower()

    registered_templates = {
        classification.route_template
        for classification in beta_route_registry.PILOT_BETA_ROUTE_CLASSIFICATIONS.values()
    }
    assert "/home-player/media-assets/upload-url" not in registered_templates
    assert not any("upload-sessions" in route for route in registered_templates)

    config_source = (ROOT / "backend/app/config.py").read_text(encoding="utf-8")
    assert (
        'validation_alias="HOME_PLAYER_DIRECT_STORAGE_UPLOADS_ENABLED"'
        in config_source
    )
    assert (
        'validation_alias="HOME_PLAYER_DIRECT_STORAGE_UPLOADS_SUBJECT_ALLOWLIST"'
        in config_source
    )
    assert (
        "home_player_direct_storage_uploads_enabled: bool = Field(\n"
        "        default=False,"
    ) in config_source
    assert (
        "home_player_direct_storage_uploads_subject_allowlist: str = Field(\n"
        "        default=\"\","
    ) in config_source
