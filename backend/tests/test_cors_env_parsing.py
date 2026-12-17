import re

import pytest

from app.config import Settings


def _settings(**overrides) -> Settings:
    return Settings(
        _env_file=None,
        database_host="localhost",
        database_port=5432,
        database_name="aveli_test",
        database_user="postgres",
        database_password="postgres",
        **overrides,
    )


def test_cors_defaults_include_prod_origin_and_localhost_regex():
    settings = _settings()

    assert settings.cors_allow_origins == ["https://example.invalid"]
    assert settings.cors_allow_origin_regex == r"http://(localhost|127\.0\.0\.1)(:\d+)?"
    assert re.fullmatch(settings.cors_allow_origin_regex, "http://localhost:51829")
    assert re.fullmatch(settings.cors_allow_origin_regex, "http://127.0.0.1:51829")


def test_cors_includes_configured_frontend_origin_when_regex_does_not_cover_it():
    settings = _settings(frontend_base_url="https://example.invalid/dashboard")

    assert settings.cors_allow_origins == [
        "https://example.invalid",
        "https://example.invalid",
    ]


def test_cors_parses_json_array():
    settings = _settings(
        cors_allow_origins='["https://example.invalid/", "http://localhost:3000"]'
    )

    assert settings.cors_allow_origins == [
        "https://example.invalid",
        "http://localhost:3000",
    ]


def test_cors_parses_csv_and_deduplicates():
    settings = _settings(
        cors_allow_origins="https://example.invalid/, http://localhost:3000, https://example.invalid"
    )

    assert settings.cors_allow_origins == [
        "https://example.invalid",
        "http://localhost:3000",
    ]


def test_cors_reads_allowed_origins_from_env(monkeypatch):
    monkeypatch.setenv("ALLOWED_ORIGINS", "https://example.invalid, https://example.invalid")

    settings = _settings()

    assert settings.cors_allow_origins == [
        "https://example.invalid",
        "https://example.invalid",
    ]


def test_cors_rejects_wildcard_origin_entries():
    with pytest.raises(ValueError, match="Wildcard CORS origins are not allowed"):
        _settings(cors_allow_origins="*")


def test_public_backend_base_url_uses_canonical_env(monkeypatch):
    monkeypatch.setenv("PUBLIC_BACKEND_BASE_URL", "https://service.example.invalid/")
    monkeypatch.setenv("BACKEND_BASE_URL", "https://legacy-backend.example")
    monkeypatch.setenv("API_BASE_URL", "https://frontend-compat.example")

    settings = _settings()

    assert settings.public_backend_base_url == "https://service.example.invalid"


def test_public_backend_base_url_uses_backend_base_url_fallback(monkeypatch):
    monkeypatch.delenv("PUBLIC_BACKEND_BASE_URL", raising=False)
    monkeypatch.setenv("BACKEND_BASE_URL", "https://backend.example/")
    monkeypatch.setenv("API_BASE_URL", "https://frontend-compat.example")

    settings = _settings()

    assert settings.public_backend_base_url == "https://backend.example"


def test_public_backend_base_url_ignores_api_base_url(monkeypatch):
    monkeypatch.delenv("PUBLIC_BACKEND_BASE_URL", raising=False)
    monkeypatch.delenv("BACKEND_BASE_URL", raising=False)
    monkeypatch.setenv("API_BASE_URL", "https://frontend-compat.example")

    settings = _settings()

    assert settings.public_backend_base_url is None


def test_public_backend_base_url_rejects_non_http_url():
    with pytest.raises(ValueError, match="PUBLIC_BACKEND_BASE_URL must be an http"):
        _settings(public_backend_base_url="ftp://backend.example")
