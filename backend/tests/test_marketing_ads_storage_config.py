from __future__ import annotations

import pytest

from app.config import Settings


_AD_CREATIVE_ENV_KEYS = (
    "AD_CREATIVE_S3_ENDPOINT_URL",
    "AD_CREATIVE_S3_REGION",
    "AD_CREATIVE_S3_BUCKET",
    "AD_CREATIVE_S3_ACCESS_KEY_ID",
    "AD_CREATIVE_S3_SECRET_ACCESS_KEY",
)


def _local_environment(monkeypatch) -> None:
    for key in (
        *_AD_CREATIVE_ENV_KEYS,
        "FLY_APP_NAME",
        "K_SERVICE",
        "AWS_EXECUTION_ENV",
        "DYNO",
    ):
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


def _complete() -> dict[str, object]:
    return {
        "ad_creative_s3_endpoint_url": "https://acct.r2.cloudflarestorage.com",
        "ad_creative_s3_region": "auto",
        "ad_creative_s3_bucket": "annonser",
        "ad_creative_s3_access_key_id": "key-id",
        "ad_creative_s3_secret_access_key": "secret",
    }


def test_ad_creative_storage_absent_is_legal_and_reports_unconfigured(monkeypatch):
    # No environment is required to carry ad-creative storage: the governed
    # media_purpose it will serve is still behind the baseline sequence.
    _local_environment(monkeypatch)

    settings = Settings(_env_file=None)

    assert settings.ad_creative_object_storage_configured is False
    assert settings.ad_creative_s3_bucket == ""


def test_ad_creative_storage_complete_is_configured(monkeypatch):
    _local_environment(monkeypatch)

    settings = Settings(_env_file=None, **_complete())

    assert settings.ad_creative_object_storage_configured is True
    assert settings.ad_creative_s3_bucket == "annonser"
    assert settings.ad_creative_s3_region == "auto"


@pytest.mark.parametrize("omitted", sorted(_complete()))
def test_ad_creative_storage_rejects_partial_configuration(monkeypatch, omitted):
    # A half-set bucket is the shape that writes an ad video somewhere nobody
    # looks for it again, so partial configuration fails at boot rather than
    # at the first upload.
    _local_environment(monkeypatch)
    values = _complete()
    values[omitted] = ""

    with pytest.raises(ValueError) as excinfo:
        Settings(_env_file=None, **values)

    assert "partially configured" in str(excinfo.value)
    assert omitted.upper() in str(excinfo.value)


def test_ad_creative_bucket_must_be_a_bare_name(monkeypatch):
    _local_environment(monkeypatch)
    values = _complete()
    values["ad_creative_s3_bucket"] = "https://acct.r2.cloudflarestorage.com/annonser"

    with pytest.raises(ValueError) as excinfo:
        Settings(_env_file=None, **values)

    assert "bare bucket name" in str(excinfo.value)


def test_ad_creative_endpoint_must_be_absolute_url(monkeypatch):
    _local_environment(monkeypatch)
    values = _complete()
    values["ad_creative_s3_endpoint_url"] = "acct.r2.cloudflarestorage.com"

    with pytest.raises(ValueError) as excinfo:
        Settings(_env_file=None, **values)

    assert "absolute http(s) URL" in str(excinfo.value)
