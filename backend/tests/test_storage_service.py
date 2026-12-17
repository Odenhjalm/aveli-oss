import pytest
import httpx
from urllib.parse import quote

from app.services import storage_service as storage_module
from app.services.storage_service import (
    StorageObjectNotFoundError,
    StorageService,
    StorageServiceError,
)
from app.utils import media_paths
from app.utils.http_headers import build_content_disposition


def _assert_fail_fast_storage_client(init: dict[str, object]) -> None:
    timeout = init["kwargs"]["timeout"]
    limits = init["kwargs"]["limits"]
    assert isinstance(timeout, httpx.Timeout)
    assert timeout.connect == 5.0
    assert timeout.read == 10.0
    assert isinstance(limits, httpx.Limits)
    assert limits.max_keepalive_connections == 0


def _assert_upload_storage_client(init: dict[str, object]) -> None:
    timeout = init["kwargs"]["timeout"]
    limits = init["kwargs"]["limits"]
    assert isinstance(timeout, httpx.Timeout)
    assert timeout.connect == 5.0
    assert timeout.read == 900.0
    assert timeout.write == 900.0
    assert timeout.pool == 5.0
    assert isinstance(limits, httpx.Limits)
    assert limits.max_keepalive_connections == 0


def _assert_no_storage_secret_leaks(caplog) -> None:
    text = caplog.text
    assert "service-role-key" not in text
    assert "Bearer " not in text
    assert "secret-token" not in text
    assert "token=abc" not in text


@pytest.fixture(autouse=True)
def _isolate_local_storage_namespace_env(monkeypatch):
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.delenv("MCP_MODE", raising=False)
    monkeypatch.delenv("AVELI_LOCAL_STORAGE_WRITE_NAMESPACE", raising=False)
    monkeypatch.delenv("AVELI_LOCAL_STORAGE_DEVELOPER_ID", raising=False)


@pytest.mark.anyio("asyncio")
async def test_get_presigned_url_sets_content_disposition(monkeypatch):
    captured: dict[str, dict[str, object]] = {}

    class DummyResponse:
        status_code = 200

        def json(self):
            return {
                "signedURL": "/storage/v1/object/sign/lesson_media/course/foo.mp4?t=token",
            }

    class DummyAsyncClient:
        def __init__(self, *args, **kwargs):
            captured["init"] = {"args": args, "kwargs": kwargs}

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, json, headers):
            captured["request"] = {"url": url, "json": json, "headers": headers}
            return DummyResponse()

    monkeypatch.setattr(storage_module.httpx, "AsyncClient", DummyAsyncClient)

    service = StorageService(
        bucket="lesson_media",
        supabase_url="https://sample-bde39a.example.invalid",
        service_role_key="service-role-key",
    )

    result = await service.get_presigned_url(
        "course/foo.mp4",
        ttl=120,
        filename="lektion 1.mp4",
    )

    assert "download=lektion%201.mp4" in result.url
    assert result.expires_in == 120
    assert result.headers["Content-Disposition"] == build_content_disposition(
        "lektion 1.mp4"
    )

    request = captured["request"]
    assert request["url"] == (
        "https://sample-bde39a.example.invalid/storage/v1/object/sign/lesson_media/course/foo.mp4"
    )
    assert request["json"] == {"expiresIn": 120}
    assert request["headers"]["apikey"] == "service-role-key"
    assert request["headers"]["Authorization"] == "Bearer service-role-key"
    _assert_fail_fast_storage_client(captured["init"])


@pytest.mark.anyio("asyncio")
async def test_get_presigned_url_object_not_found_raises_typed_error(monkeypatch):
    class DummyResponse:
        status_code = 400

        def json(self):
            return {
                "error": "not_found",
                "message": "Object not found",
                "statusCode": "404",
            }

    class DummyAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, json, headers):
            return DummyResponse()

    monkeypatch.setattr(storage_module.httpx, "AsyncClient", DummyAsyncClient)

    service = StorageService(
        bucket="lesson_media",
        supabase_url="https://sample-bde39a.example.invalid",
        service_role_key="service-role-key",
    )

    with pytest.raises(StorageObjectNotFoundError):
        await service.get_presigned_url(
            "course/missing.wav",
            ttl=120,
            download=False,
        )


@pytest.mark.anyio("asyncio")
async def test_get_presigned_url_wraps_http_errors(monkeypatch):
    captured: dict[str, dict[str, object]] = {}

    class DummyAsyncClient:
        def __init__(self, *args, **kwargs):
            captured["init"] = {"args": args, "kwargs": kwargs}

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, json, headers):
            raise httpx.ConnectTimeout("connect timed out")

    monkeypatch.setattr(storage_module.httpx, "AsyncClient", DummyAsyncClient)

    service = StorageService(
        bucket="lesson_media",
        supabase_url="https://sample-bde39a.example.invalid",
        service_role_key="service-role-key",
    )

    with pytest.raises(StorageServiceError) as exc_info:
        await service.get_presigned_url(
            "course/foo.mp4",
            ttl=120,
            download=False,
        )

    assert isinstance(exc_info.value.__cause__, httpx.ConnectTimeout)
    _assert_fail_fast_storage_client(captured["init"])


@pytest.mark.anyio("asyncio")
async def test_create_upload_url_returns_put_headers(monkeypatch):
    captured: dict[str, dict[str, object]] = {}

    class DummyResponse:
        status_code = 200

        def json(self):
            return {
                "url": "/storage/v1/object/upload/sign/lesson_media/course/foo.mp4?token=abc"
            }

    class DummyAsyncClient:
        def __init__(self, *args, **kwargs):
            captured["init"] = {"args": args, "kwargs": kwargs}

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, json, headers):
            captured["request"] = {"url": url, "json": json, "headers": headers}
            return DummyResponse()

    monkeypatch.setattr(storage_module.httpx, "AsyncClient", DummyAsyncClient)

    service = StorageService(
        bucket="lesson_media",
        supabase_url="https://sample-bde39a.example.invalid",
        service_role_key="service-role-key",
    )

    result = await service.create_upload_url(
        "course/foo.mp4",
        content_type="video/mp4",
        upsert=True,
        cache_seconds=300,
    )

    assert result.url == (
        "https://sample-bde39a.example.invalid/storage/v1/object/upload/sign/"
        "lesson_media/course/foo.mp4?token=abc"
    )
    assert result.headers["x-upsert"] == "true"
    assert result.headers["content-type"] == "video/mp4"
    assert result.headers["cache-control"] == "max-age=300"
    assert result.expires_in == 7200
    assert result.path == "course/foo.mp4"
    assert result.signed_token is None

    request = captured["request"]
    assert request["headers"]["x-upsert"] == "true"
    _assert_fail_fast_storage_client(captured["init"])


def test_local_namespace_path_generation_is_deterministic(monkeypatch):
    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.setenv("MCP_MODE", "local")
    monkeypatch.setenv("AVELI_LOCAL_STORAGE_WRITE_NAMESPACE", "dev/Owner/local-runtime")

    assert media_paths.local_storage_write_prefix() == "dev/owner/local-runtime/"
    assert (
        media_paths.validate_new_upload_object_path("media/source/demo.jpg")
        == "dev/owner/local-runtime/media/source/demo.jpg"
    )
    assert (
        media_paths.validate_new_upload_object_path(
            "dev/owner/local-runtime/media/source/demo.jpg"
        )
        == "dev/owner/local-runtime/media/source/demo.jpg"
    )


def test_local_namespace_write_refusal_is_deterministic(monkeypatch):
    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.setenv("MCP_MODE", "local")
    monkeypatch.setenv("AVELI_LOCAL_STORAGE_WRITE_NAMESPACE", "dev/owner/local-runtime")

    with pytest.raises(ValueError, match="local runtime storage delete"):
        media_paths.require_local_storage_write_path(
            "media/source/production-ref.jpg",
            operation="delete",
        )

    assert (
        media_paths.require_local_storage_write_path(
            "dev/owner/local-runtime/media/source/local.jpg",
            operation="delete",
        )
        == "dev/owner/local-runtime/media/source/local.jpg"
    )


def test_local_namespace_rejects_ambiguous_explicit_prefix(monkeypatch):
    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.setenv("MCP_MODE", "local")
    monkeypatch.setenv("AVELI_LOCAL_STORAGE_WRITE_NAMESPACE", "media/source")

    with pytest.raises(ValueError, match="must start with dev/ or local-shadow/"):
        media_paths.local_storage_write_prefix()


@pytest.mark.anyio("asyncio")
async def test_local_storage_writes_refuse_production_namespace(monkeypatch):
    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.setenv("MCP_MODE", "local")
    monkeypatch.setenv("AVELI_LOCAL_STORAGE_WRITE_NAMESPACE", "dev/owner/local-runtime")

    class FailClient:
        def __init__(self, *args, **kwargs):
            raise AssertionError("storage network must not be reached")

    monkeypatch.setattr(storage_module.httpx, "AsyncClient", FailClient)
    service = StorageService(
        bucket="public-media",
        supabase_url="https://sample-bde39a.example.invalid",
        service_role_key="service-role-key",
    )

    with pytest.raises(StorageServiceError) as exc:
        await service.create_upload_url(
            "media/source/production-ref.jpg",
            content_type="image/jpeg",
        )

    assert exc.value.phase == "namespace"
    assert "dev/owner/local-runtime/" in str(exc.value.error)


@pytest.mark.anyio("asyncio")
async def test_local_storage_writes_allow_dev_namespace(monkeypatch):
    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.setenv("MCP_MODE", "local")
    monkeypatch.setenv("AVELI_LOCAL_STORAGE_WRITE_NAMESPACE", "dev/owner/local-runtime")
    captured: dict[str, object] = {}

    class DummyResponse:
        status_code = 200

        def json(self):
            return {
                "url": (
                    "/storage/v1/object/upload/sign/public-media/dev/owner/"
                    "local-runtime/media/source/local.jpg?token=abc"
                ),
            }

    class DummyAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, json, headers):
            captured["url"] = url
            return DummyResponse()

    monkeypatch.setattr(storage_module.httpx, "AsyncClient", DummyAsyncClient)
    service = StorageService(
        bucket="public-media",
        supabase_url="https://sample-bde39a.example.invalid",
        service_role_key="service-role-key",
    )

    result = await service.create_upload_url(
        "dev/owner/local-runtime/media/source/local.jpg",
        content_type="image/jpeg",
    )

    assert result.path == "dev/owner/local-runtime/media/source/local.jpg"
    assert captured["url"] == (
        "https://sample-bde39a.example.invalid/storage/v1/object/upload/sign/"
        "public-media/dev/owner/local-runtime/media/source/local.jpg"
    )


@pytest.mark.anyio("asyncio")
async def test_local_storage_delete_refuses_production_namespace(monkeypatch):
    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.setenv("MCP_MODE", "local")
    monkeypatch.setenv("AVELI_LOCAL_STORAGE_WRITE_NAMESPACE", "dev/owner/local-runtime")

    class FailClient:
        def __init__(self, *args, **kwargs):
            raise AssertionError("storage network must not be reached")

    monkeypatch.setattr(storage_module.httpx, "AsyncClient", FailClient)
    service = StorageService(
        bucket="public-media",
        supabase_url="https://sample-bde39a.example.invalid",
        service_role_key="service-role-key",
    )

    with pytest.raises(StorageServiceError) as exc:
        await service.delete_object("media/derived/production-ref.jpg")

    assert exc.value.phase == "namespace"


@pytest.mark.anyio("asyncio")
async def test_local_storage_copy_refuses_production_destination(monkeypatch):
    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.setenv("MCP_MODE", "local")
    monkeypatch.setenv("AVELI_LOCAL_STORAGE_WRITE_NAMESPACE", "dev/owner/local-runtime")

    class FailClient:
        def __init__(self, *args, **kwargs):
            raise AssertionError("storage network must not be reached")

    monkeypatch.setattr(storage_module.httpx, "AsyncClient", FailClient)

    with pytest.raises(StorageServiceError) as exc:
        await storage_module.copy_object(
            source_bucket="public-media",
            source_path="media/derived/production-ref.jpg",
            destination_bucket="public-media",
            destination_path="media/derived/copied-production-ref.jpg",
            content_type="image/jpeg",
        )

    assert exc.value.phase == "namespace"


@pytest.mark.anyio("asyncio")
async def test_local_storage_read_allows_production_shadow_reference(monkeypatch):
    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.setenv("MCP_MODE", "local")
    monkeypatch.setenv("AVELI_LOCAL_STORAGE_WRITE_NAMESPACE", "dev/owner/local-runtime")
    captured: dict[str, object] = {}

    class DummyResponse:
        status_code = 200

        def json(self):
            return {
                "signedURL": "/storage/v1/object/sign/public-media/media/derived/course-cover.jpg?t=token",
            }

    class DummyAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, json, headers):
            captured["url"] = url
            return DummyResponse()

    monkeypatch.setattr(storage_module.httpx, "AsyncClient", DummyAsyncClient)
    service = StorageService(
        bucket="public-media",
        supabase_url="https://sample-bde39a.example.invalid",
        service_role_key="service-role-key",
    )

    result = await service.get_presigned_url(
        "media/derived/course-cover.jpg",
        ttl=120,
        download=False,
    )

    assert result.url.startswith("https://sample-bde39a.example.invalid/storage/v1/object/sign/")
    assert captured["url"] == (
        "https://sample-bde39a.example.invalid/storage/v1/object/sign/"
        "public-media/media/derived/course-cover.jpg"
    )


@pytest.mark.anyio("asyncio")
async def test_create_tus_signed_upload_transport_uses_signed_token_without_auth_headers(
    monkeypatch,
):
    captured: dict[str, dict[str, object]] = {}

    class DummyResponse:
        status_code = 200

        def json(self):
            return {
                "url": "/storage/v1/object/upload/sign/lesson_media/course/foo.mp3",
                "token": "signed-token",
            }

    class DummyAsyncClient:
        def __init__(self, *args, **kwargs):
            captured["init"] = {"args": args, "kwargs": kwargs}

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, json, headers):
            captured["request"] = {"url": url, "json": json, "headers": headers}
            return DummyResponse()

    monkeypatch.setattr(storage_module.httpx, "AsyncClient", DummyAsyncClient)

    service = StorageService(
        bucket="lesson_media",
        supabase_url="https://sample-272e85.example.invalid",
        service_role_key="service-role-key",
    )

    result = await service.create_tus_signed_upload_transport(
        "course/foo.mp3",
        content_type="audio/mpeg",
        upsert=False,
        cache_seconds=600,
    )

    assert result.endpoint == (
        "https://sample-55458b.example.invalid/storage/v1/upload/resumable/sign"
    )
    assert result.headers == {
        "tus-resumable": "1.0.0",
        "x-signature": "signed-token",
        "x-upsert": "false",
    }
    assert "authorization" not in {key.lower() for key in result.headers}
    assert "apikey" not in {key.lower() for key in result.headers}
    assert result.metadata == {
        "bucketName": "lesson_media",
        "objectName": "course/foo.mp3",
        "contentType": "audio/mpeg",
        "cacheControl": "600",
    }
    assert result.bucket == "lesson_media"
    assert result.path == "course/foo.mp3"
    assert result.expires_in == 7200
    _assert_fail_fast_storage_client(captured["init"])


@pytest.mark.anyio("asyncio")
async def test_create_tus_signed_upload_transport_fails_closed_without_token(
    monkeypatch,
):
    class DummyResponse:
        status_code = 200

        def json(self):
            return {"url": "/storage/v1/object/upload/sign/lesson_media/course/foo.mp3"}

    class DummyAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, json, headers):
            return DummyResponse()

    monkeypatch.setattr(storage_module.httpx, "AsyncClient", DummyAsyncClient)

    service = StorageService(
        bucket="lesson_media",
        supabase_url="https://sample-272e85.example.invalid",
        service_role_key="service-role-key",
    )

    with pytest.raises(StorageServiceError):
        await service.create_tus_signed_upload_transport(
            "course/foo.mp3",
            content_type="audio/mpeg",
        )


@pytest.mark.anyio("asyncio")
async def test_create_upload_url_signing_401_logs_sanitized_upstream_body(
    monkeypatch,
    caplog,
):
    class DummyResponse:
        status_code = 401
        headers = {
            "x-supabase-request-id": "req-signing-401",
            "content-type": "application/json",
        }

        def json(self):
            return {
                "error": "InvalidJWT",
                "message": "JWT invalid",
                "token": "secret-token",
                "signedUrl": (
                    "https://sample-bde39a.example.invalid/storage/v1/object/upload/sign/lesson_media/course/audio.wav?token=abc"
                ),
                "metadata": {"Authorization": "Bearer secret-token"},
            }

    class DummyAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, json, headers):
            return DummyResponse()

    monkeypatch.setattr(storage_module.httpx, "AsyncClient", DummyAsyncClient)

    service = StorageService(
        bucket="lesson_media",
        supabase_url="https://sample-bde39a.example.invalid",
        service_role_key="service-role-key",
    )

    caplog.set_level("WARNING", logger=storage_module.logger.name)
    with pytest.raises(StorageServiceError) as exc_info:
        await service.create_upload_url(
            "course/audio.wav",
            content_type="audio/wav",
        )

    exc = exc_info.value
    assert exc.phase == "signing"
    assert exc.upstream_status_code == 401
    assert exc.error == "InvalidJWT"
    assert exc.supabase_request_id == "req-signing-401"
    assert exc.bucket == "lesson_media"
    assert exc.object_path == "course/audio.wav"
    assert exc.content_type == "audio/wav"
    assert exc.sanitized_response_body["token"] == "<redacted>"
    assert exc.sanitized_response_body["signedUrl"] == "<redacted-url>"
    assert exc.sanitized_response_body["metadata"]["Authorization"] == "<redacted>"

    records = [
        record
        for record in caplog.records
        if record.getMessage().startswith("SUPABASE_STORAGE_SIGNING_RESULT")
    ]
    assert len(records) == 1
    record = records[0]
    assert record.phase == "signing"
    assert record.upstream_status_code == 401
    assert record.supabase_request_id == "req-signing-401"
    assert record.sanitized_response_body["token"] == "<redacted>"
    assert isinstance(record.elapsed_ms, int)
    _assert_no_storage_secret_leaks(caplog)


@pytest.mark.anyio("asyncio")
async def test_upload_object_uses_extended_timeout_and_logs_success(
    monkeypatch, caplog
):
    captured: dict[str, list[dict[str, object]] | dict[str, object]] = {
        "init": []
    }

    class SignResponse:
        status_code = 200

        def json(self):
            return {
                "url": "/storage/v1/object/upload/sign/lesson_media/course/audio.wav?token=abc"
            }

    class UploadResponse:
        status_code = 200

    class DummyAsyncClient:
        def __init__(self, *args, **kwargs):
            captured["init"].append({"args": args, "kwargs": kwargs})

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, json, headers):
            captured["sign"] = {"url": url, "json": json, "headers": headers}
            return SignResponse()

        async def put(self, url, headers, content):
            captured["upload"] = {
                "url": url,
                "headers": headers,
                "content": content,
            }
            return UploadResponse()

    monkeypatch.setattr(storage_module.httpx, "AsyncClient", DummyAsyncClient)

    service = StorageService(
        bucket="lesson_media",
        supabase_url="https://sample-bde39a.example.invalid",
        service_role_key="service-role-key",
    )

    caplog.set_level("INFO", logger=storage_module.logger.name)
    result = await service.upload_object(
        "course/audio.wav",
        content=b"wav",
        content_type="audio/wav",
        content_length=3,
        media_asset_id="media-1",
    )

    assert result.path == "course/audio.wav"
    init_calls = captured["init"]
    assert len(init_calls) == 2
    _assert_fail_fast_storage_client(init_calls[0])
    _assert_upload_storage_client(init_calls[1])
    assert captured["upload"]["headers"]["content-type"] == "audio/wav"
    assert "token=abc" not in caplog.text

    success_records = [
        record
        for record in caplog.records
        if record.getMessage().startswith("SUPABASE_STORAGE_UPLOAD_RESULT")
    ]
    assert len(success_records) == 1
    record = success_records[0]
    assert record.media_asset_id == "media-1"
    assert record.bucket == "lesson_media"
    assert record.object_path == "course/audio.wav"
    assert record.content_length == 3
    assert record.content_type == "audio/wav"
    assert record.result == "success"
    assert record.error_class is None
    assert isinstance(record.elapsed_ms, int)


@pytest.mark.anyio("asyncio")
async def test_upload_object_timeout_logs_and_wraps(monkeypatch, caplog):
    captured: dict[str, list[dict[str, object]]] = {"init": []}

    class SignResponse:
        status_code = 200

        def json(self):
            return {
                "url": "/storage/v1/object/upload/sign/lesson_media/course/audio.wav?token=abc"
            }

    class DummyAsyncClient:
        def __init__(self, *args, **kwargs):
            captured["init"].append({"args": args, "kwargs": kwargs})

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, json, headers):
            return SignResponse()

        async def put(self, url, headers, content):
            raise httpx.WriteTimeout("upload too slow")

    monkeypatch.setattr(storage_module.httpx, "AsyncClient", DummyAsyncClient)

    service = StorageService(
        bucket="lesson_media",
        supabase_url="https://sample-bde39a.example.invalid",
        service_role_key="service-role-key",
    )

    caplog.set_level("WARNING", logger=storage_module.logger.name)
    with pytest.raises(StorageServiceError) as exc_info:
        await service.upload_object(
            "course/audio.wav",
            content=b"wav",
            content_type="audio/wav",
            content_length=3,
            media_asset_id="media-1",
        )

    assert isinstance(exc_info.value.__cause__, httpx.WriteTimeout)
    init_calls = captured["init"]
    assert len(init_calls) == 2
    _assert_fail_fast_storage_client(init_calls[0])
    _assert_upload_storage_client(init_calls[1])
    _assert_no_storage_secret_leaks(caplog)

    timeout_records = [
        record
        for record in caplog.records
        if record.getMessage().startswith("SUPABASE_STORAGE_UPLOAD_RESULT")
    ]
    assert len(timeout_records) == 1
    record = timeout_records[0]
    assert record.media_asset_id == "media-1"
    assert record.bucket == "lesson_media"
    assert record.object_path == "course/audio.wav"
    assert record.content_length == 3
    assert record.content_type == "audio/wav"
    assert record.result == "timeout"
    assert record.error_class == "WriteTimeout"
    assert isinstance(record.elapsed_ms, int)
    assert exc_info.value.phase == "timeout"
    assert exc_info.value.bucket == "lesson_media"
    assert exc_info.value.object_path == "course/audio.wav"
    assert exc_info.value.content_type == "audio/wav"
    assert exc_info.value.content_length == 3
    assert isinstance(exc_info.value.elapsed_ms, int)


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize(
    ("status_code", "body", "request_id"),
    [
        (
            401,
            {
                "error": "InvalidJWT",
                "message": "JWT invalid",
                "token": "secret-token",
            },
            "req-upload-401",
        ),
        (
            413,
            {
                "error": "PayloadTooLarge",
                "message": "Payload too large",
                "upload_url": (
                    "https://sample-bde39a.example.invalid/storage/v1/object/upload/sign/lesson_media/course/audio.wav?token=abc"
                ),
            },
            "req-upload-413",
        ),
    ],
)
async def test_upload_object_put_failure_logs_sanitized_upstream_body(
    monkeypatch,
    caplog,
    status_code,
    body,
    request_id,
):
    class SignResponse:
        status_code = 200

        def json(self):
            return {
                "url": "/storage/v1/object/upload/sign/lesson_media/course/audio.wav?token=abc"
            }

    class UploadResponse:
        headers = {
            "x-supabase-request-id": request_id,
            "content-type": "application/json",
        }

        def __init__(self):
            self.status_code = status_code

        def json(self):
            return body

    class DummyAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, json, headers):
            return SignResponse()

        async def put(self, url, headers, content):
            return UploadResponse()

    monkeypatch.setattr(storage_module.httpx, "AsyncClient", DummyAsyncClient)

    service = StorageService(
        bucket="lesson_media",
        supabase_url="https://sample-bde39a.example.invalid",
        service_role_key="service-role-key",
    )

    caplog.set_level("WARNING", logger=storage_module.logger.name)
    with pytest.raises(StorageServiceError) as exc_info:
        await service.upload_object(
            "course/audio.wav",
            content=b"wav",
            content_type="audio/wav",
            content_length=3,
            media_asset_id="media-1",
        )

    exc = exc_info.value
    assert exc.phase == "upload"
    assert exc.upstream_status_code == status_code
    assert exc.error == body["error"]
    assert exc.supabase_request_id == request_id
    assert exc.bucket == "lesson_media"
    assert exc.object_path == "course/audio.wav"
    assert exc.content_type == "audio/wav"
    assert exc.content_length == 3

    records = [
        record
        for record in caplog.records
        if record.getMessage().startswith("SUPABASE_STORAGE_UPLOAD_RESULT")
    ]
    assert len(records) == 1
    record = records[0]
    assert record.phase == "upload"
    assert record.upstream_status_code == status_code
    assert record.supabase_request_id == request_id
    assert record.bucket == "lesson_media"
    assert record.object_path == "course/audio.wav"
    assert record.content_type == "audio/wav"
    assert record.content_length == 3
    assert record.sanitized_response_body["error"] == body["error"]
    assert isinstance(record.elapsed_ms, int)
    _assert_no_storage_secret_leaks(caplog)


def test_canonical_upload_bucket_uses_profile_media_bucket_for_profile_assets():
    assert (
        storage_module.canonical_upload_bucket_for_media_asset(
            {"purpose": "profile_media", "media_type": "image"}
        )
        == storage_module.settings.media_profile_bucket
    )


def test_canonical_upload_bucket_preserves_existing_course_media_fallbacks():
    assert (
        storage_module.canonical_upload_bucket_for_media_asset(
            {"purpose": "course_cover", "media_type": "image"}
        )
        == storage_module.settings.media_source_bucket
    )
    assert (
        storage_module.canonical_upload_bucket_for_media_asset(
            {"purpose": "lesson_media", "media_type": "audio"}
        )
        == storage_module.settings.media_source_bucket
    )


def test_canonical_upload_bucket_preserves_public_lesson_image_mapping():
    assert (
        storage_module.canonical_upload_bucket_for_media_asset(
            {"purpose": "lesson_media", "media_type": "image"}
        )
        == storage_module.settings.media_public_bucket
    )


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize(
    "path",
    [
        "folder/space name.png",
        "folder/question?.png",
        "folder/hash#.png",
        "folder/unicodé.png",
        "folder/mix # ? /unicodé file.png",
    ],
)
async def test_get_presigned_url_quotes_storage_path_segments(monkeypatch, path):
    captured: dict[str, object] = {}

    class DummyResponse:
        status_code = 200

        def json(self):
            return {"signedURL": "/storage/v1/object/sign/lesson_media/demo?t=token"}

    class DummyAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, json, headers):
            captured["url"] = url
            return DummyResponse()

    monkeypatch.setattr(storage_module.httpx, "AsyncClient", DummyAsyncClient)

    service = StorageService(
        bucket="lesson_media",
        supabase_url="https://sample-bde39a.example.invalid",
        service_role_key="service-role-key",
    )

    await service.get_presigned_url(path, ttl=120, download=False)

    assert captured["url"] == (
        "https://sample-bde39a.example.invalid/storage/v1/object/sign/lesson_media/"
        f"{quote(path, safe='/')}"
    )


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize(
    "path",
    [
        "folder/space name.png",
        "folder/question?.png",
        "folder/hash#.png",
        "folder/unicodé.png",
        "folder/mix # ? /unicodé file.png",
    ],
)
async def test_create_upload_url_quotes_storage_path_segments(monkeypatch, path):
    captured: dict[str, object] = {}

    class DummyResponse:
        status_code = 200

        def json(self):
            return {"url": "/storage/v1/object/upload/sign/lesson_media/demo?token=abc"}

    class DummyAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, json, headers):
            captured["url"] = url
            return DummyResponse()

    monkeypatch.setattr(storage_module.httpx, "AsyncClient", DummyAsyncClient)

    service = StorageService(
        bucket="lesson_media",
        supabase_url="https://sample-bde39a.example.invalid",
        service_role_key="service-role-key",
    )

    await service.create_upload_url(path, content_type="image/png")

    assert captured["url"] == (
        "https://sample-bde39a.example.invalid/storage/v1/object/upload/sign/lesson_media/"
        f"{quote(path, safe='/')}"
    )


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize(
    "path",
    [
        "folder/space name.png",
        "folder/question?.png",
        "folder/hash#.png",
        "folder/unicodé.png",
        "folder/mix # ? /unicodé file.png",
    ],
)
async def test_delete_object_quotes_storage_path_segments(monkeypatch, path):
    captured: dict[str, object] = {}

    class DummyResponse:
        status_code = 200

    class DummyAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def delete(self, url, headers):
            captured["url"] = url
            return DummyResponse()

    monkeypatch.setattr(storage_module.httpx, "AsyncClient", DummyAsyncClient)

    service = StorageService(
        bucket="lesson_media",
        supabase_url="https://sample-bde39a.example.invalid",
        service_role_key="service-role-key",
    )

    deleted = await service.delete_object(path)

    assert deleted is True
    assert captured["url"] == (
        "https://sample-bde39a.example.invalid/storage/v1/object/lesson_media/"
        f"{quote(path, safe='/')}"
    )
