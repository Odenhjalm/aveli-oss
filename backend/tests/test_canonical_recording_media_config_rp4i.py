from __future__ import annotations

import pytest

from app.config import Settings


_ENV_KEYS = (
    "RUN_RECORDING_MEDIA_RUNTIME",
    "RECORDING_MEDIA_WORKER_INTERVAL_SECONDS",
    "RECORDING_MEDIA_WORKER_BATCH_SIZE",
    "RECORDING_MEDIA_STALE_LOCK_SECONDS",
    "RECORDING_MEDIA_MAX_ATTEMPTS",
    "RECORDING_MEDIA_RETRY_SECONDS",
    "RECORDING_MEDIA_PROCESSING_TIMEOUT_SECONDS",
    "RECORDING_MEDIA_SOURCE_ROOT",
    "RECORDING_MEDIA_WORK_ROOT",
    "RECORDING_MEDIA_STORAGE_ROOT",
    "RECORDING_MEDIA_S3_BUCKET",
    "RECORDING_SOURCE_S3_ENDPOINT_URL",
    "RECORDING_SOURCE_S3_REGION",
    "RECORDING_SOURCE_S3_ACCESS_KEY_ID",
    "RECORDING_SOURCE_S3_SECRET_ACCESS_KEY",
    "RECORDING_MEDIA_FFMPEG_BINARY",
    "RECORDING_MEDIA_FFPROBE_BINARY",
    "RECORDING_MEDIA_EXPECTED_TOOL_VERSION",
    "RECORDING_MEDIA_EXPECTED_TOOL_CONFIGURATION_SHA256",
    "RECORDING_MEDIA_HLS_SEGMENT_SECONDS",
)


def _local_environment(monkeypatch) -> None:
    for key in (*_ENV_KEYS, "FLY_APP_NAME", "K_SERVICE", "AWS_EXECUTION_ENV", "DYNO"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.setenv("MCP_MODE", "local")
    monkeypatch.setenv(
        "DATABASE_URL", "postgresql://postgres:pw@127.0.0.1:5432/aveli_local"
    )
    monkeypatch.setenv("DATABASE_HOST", "localhost")
    monkeypatch.setenv("DATABASE_PORT", "5432")
    monkeypatch.setenv("DATABASE_NAME", "aveli_local")
    monkeypatch.setenv("DATABASE_USER", "postgres")
    monkeypatch.setenv("DATABASE_PASSWORD", "pw")
    monkeypatch.delenv("MCP_PRODUCTION_DATABASE_URL", raising=False)
    monkeypatch.delenv("MCP_PRODUCTION_SUPABASE_DB_URL", raising=False)


def _enabled(tmp_path) -> dict[str, object]:
    return {
        "recording_media_worker_enabled": True,
        "recording_media_source_root": str(tmp_path / "source"),
        "recording_media_work_root": str(tmp_path / "work"),
        "recording_media_ffmpeg_binary": "/opt/aveli/bin/ffmpeg-mp1",
        "recording_media_ffprobe_binary": "/opt/aveli/bin/ffprobe-mp1",
        "recording_media_expected_tool_version": "ffmpeg-mp1",
        "recording_media_expected_tool_configuration_sha256": "a" * 64,
        "recording_media_processing_timeout_seconds": 1800,
        "recording_media_stale_lock_seconds": 1801,
    }


def test_recording_media_runtime_is_explicitly_disabled_by_default(
    monkeypatch,
) -> None:
    _local_environment(monkeypatch)
    settings = Settings(_env_file=None)
    assert settings.recording_media_worker_enabled is False
    assert settings.recording_media_source_root == ""
    assert settings.recording_media_s3_bucket == ""
    assert settings.recording_media_expected_tool_version == ""


@pytest.mark.parametrize("runtime_kind", ("production", "cloud", "mcp_production"))
def test_recording_media_runtime_fails_closed_outside_local_mode(
    monkeypatch, tmp_path, runtime_kind: str
) -> None:
    _local_environment(monkeypatch)
    values = _enabled(tmp_path)
    if runtime_kind == "production":
        monkeypatch.setenv("APP_ENV", "production")
    elif runtime_kind == "cloud":
        monkeypatch.setenv("APP_ENV", "staging")
        monkeypatch.setenv("FLY_APP_NAME", "example-staging")
    else:
        monkeypatch.setenv("MCP_MODE", "production")
        monkeypatch.setenv(
            "MCP_PRODUCTION_DATABASE_URL",
            "postgresql://postgres.prod:pw@sample-3ad658.example.invalid:5432/postgres",
        )
    with pytest.raises(
        ValueError,
        match="RUN_RECORDING_MEDIA_RUNTIME is not authorized",
    ):
        Settings(_env_file=None, **values)


def test_recording_media_runtime_is_permitted_with_rollout_approval(
    monkeypatch, tmp_path
) -> None:
    _local_environment(monkeypatch)
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("FLY_APP_NAME", "aveli")
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql://postgres.prodref:pw@sample-553947.example.invalid:5432/postgres"
        "?sslmode=require",
    )
    monkeypatch.setenv("RECORDING_PRODUCTION_ROLLOUT_APPROVED", "true")

    settings = Settings(_env_file=None, **_enabled(tmp_path))

    assert settings.recording_production_rollout_approved is True
    assert settings.recording_media_worker_enabled is True


@pytest.mark.parametrize(
    ("override", "message"),
    (
        ({"recording_media_source_root": " "}, "RECORDING_MEDIA_SOURCE_ROOT"),
        ({"recording_media_work_root": " "}, "RECORDING_MEDIA_WORK_ROOT"),
        (
            {"recording_media_expected_tool_version": " "},
            "RECORDING_MEDIA_EXPECTED_TOOL_VERSION",
        ),
        (
            {"recording_media_expected_tool_configuration_sha256": "invalid"},
            "RECORDING_MEDIA_EXPECTED_TOOL_CONFIGURATION_SHA256",
        ),
        (
            {"recording_media_ffmpeg_binary": " "},
            "requires pinned ffmpeg and ffprobe binaries",
        ),
        (
            {"recording_media_hls_segment_seconds": 0},
            "requires positive worker, retry, processing, and HLS limits",
        ),
    ),
)
def test_recording_media_runtime_requires_complete_bounded_configuration(
    monkeypatch,
    tmp_path,
    override: dict[str, object],
    message: str,
) -> None:
    _local_environment(monkeypatch)
    values = _enabled(tmp_path)
    values.update(override)
    with pytest.raises(ValueError, match=message):
        Settings(_env_file=None, **values)


def test_recording_media_stale_fence_exceeds_processing_timeout(
    monkeypatch, tmp_path
) -> None:
    _local_environment(monkeypatch)
    values = _enabled(tmp_path)
    values["recording_media_stale_lock_seconds"] = 1800
    with pytest.raises(
        ValueError,
        match=(
            "RECORDING_MEDIA_STALE_LOCK_SECONDS must exceed "
            "RECORDING_MEDIA_PROCESSING_TIMEOUT_SECONDS"
        ),
    ):
        Settings(_env_file=None, **values)

    values["recording_media_stale_lock_seconds"] = 1801
    settings = Settings(_env_file=None, **values)
    assert settings.recording_media_worker_enabled is True


def test_recording_media_runtime_does_not_block_process_startup_on_layer_two_storage(
    monkeypatch,
    tmp_path,
) -> None:

    _local_environment(monkeypatch)
    values = _enabled(tmp_path)
    for absent in (
        "recording_media_s3_bucket",
        "recording_source_s3_endpoint_url",
        "recording_source_s3_region",
        "recording_source_s3_access_key_id",
        "recording_source_s3_secret_access_key",
    ):
        values[absent] = ""

    settings = Settings(_env_file=None, **values)

    assert settings.recording_media_worker_enabled is True
    assert settings.recording_media_s3_bucket == ""


def test_layer_two_object_storage_refuses_a_blank_bucket_at_the_worker() -> None:
    """The guarantee the validator used to carry, at the layer that owns it."""

    from app.services.recording_source_object_storage import (
        RecordingSourceObjectStorageError,
        RecordingSourceS3Settings,
    )

    with pytest.raises(RecordingSourceObjectStorageError) as error:
        RecordingSourceS3Settings(
            endpoint_url="https://object.invalid",
            region="eu-north-1",
            bucket="",
            access_key_id="test-key-id",
            secret_access_key="test-secret",
        )
    assert error.value.reason_code == "artifact_source_object_storage_not_configured"
