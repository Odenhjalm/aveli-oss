from __future__ import annotations

from datetime import datetime, timezone

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from jose import jwt

from app.config import Settings, settings
from app.services import apple_app_store_server_api as app_store_api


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


def _private_key_pem() -> str:
    private_key = ec.generate_private_key(ec.SECP256R1())
    return private_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode("utf-8")


def _api_config(
    *,
    environment: str = "sandbox",
) -> app_store_api.AppleAppStoreServerAPIConfig:
    return app_store_api.AppleAppStoreServerAPIConfig(
        issuer_id="issuer-id",
        key_id="KEY123",
        private_key_pem=_private_key_pem(),
        bundle_id="org.example.aveli",
        environment=environment,
    )


def test_app_store_server_api_config_defaults_safe_off() -> None:
    parsed = _settings()

    assert parsed.apple_app_store_server_api_enabled is False
    assert parsed.apple_app_store_server_issuer_id is None
    assert parsed.apple_app_store_server_key_id is None
    assert parsed.apple_app_store_server_private_key_pem is None


def test_app_store_server_api_jwt_signer_emits_expected_header_and_claims() -> None:
    token = app_store_api.generate_app_store_server_api_jwt(
        _api_config(),
        now=datetime(2026, 6, 10, 12, 0, tzinfo=timezone.utc),
    )

    header = jwt.get_unverified_header(token)
    claims = jwt.get_unverified_claims(token)

    assert header["alg"] == "ES256"
    assert header["kid"] == "KEY123"
    assert claims == {
        "bid": "org.example.aveli",
        "iss": "issuer-id",
        "aud": "appstoreconnect-v1",
        "exp": 1781093100,
    }


def test_app_store_server_api_base_url_selects_environment() -> None:
    assert (
        app_store_api.app_store_server_api_base_url("production")
        == "https://api.storekit.apple.com"
    )
    assert (
        app_store_api.app_store_server_api_base_url("sandbox")
        == "https://api.storekit-sandbox.apple.com"
    )


@pytest.mark.anyio("asyncio")
async def test_get_transaction_info_sends_expected_request_and_parses_response(
    monkeypatch,
) -> None:
    captured: dict[str, object] = {}

    class DummyAsyncClient:
        def __init__(self, *, timeout) -> None:
            captured["timeout"] = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb) -> None:
            return None

        async def get(self, url: str, *, headers: dict[str, str]):
            captured["url"] = url
            captured["headers"] = headers
            return httpx.Response(
                200,
                json={"signedTransactionInfo": "api.payload.signature"},
                request=httpx.Request("GET", url),
            )

    monkeypatch.setattr(app_store_api.httpx, "AsyncClient", DummyAsyncClient)

    result = await app_store_api.AppleAppStoreServerAPIClient(
        _api_config(environment="sandbox")
    ).get_transaction_info("100000000000001")

    assert result.signed_transaction_info == "api.payload.signature"
    assert captured["url"] == (
        "https://api.storekit-sandbox.apple.com"
        "/inApps/v1/transactions/100000000000001"
    )
    headers = captured["headers"]
    assert isinstance(headers, dict)
    assert headers["Accept"] == "application/json"
    assert headers["Authorization"].startswith("Bearer ")


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize(
    ("status_code", "expected_detail"),
    [
        (404, "apple_app_store_transaction_not_found"),
        (401, "apple_app_store_server_api_authorization_failed"),
        (500, "apple_app_store_server_api_unavailable"),
    ],
)
async def test_get_transaction_info_maps_apple_error_responses(
    monkeypatch,
    status_code: int,
    expected_detail: str,
) -> None:
    class DummyAsyncClient:
        def __init__(self, *, timeout) -> None:
            del timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb) -> None:
            return None

        async def get(self, url: str, *, headers: dict[str, str]):
            del headers
            return httpx.Response(
                status_code,
                json={"errorCode": 4040010, "errorMessage": "not found"},
                request=httpx.Request("GET", url),
            )

    monkeypatch.setattr(app_store_api.httpx, "AsyncClient", DummyAsyncClient)

    with pytest.raises(app_store_api.AppleAppStoreServerAPIError) as caught:
        await app_store_api.AppleAppStoreServerAPIClient(
            _api_config()
        ).get_transaction_info("100000000000001")

    assert caught.value.detail == expected_detail


@pytest.mark.anyio("asyncio")
async def test_get_transaction_info_maps_timeout_to_unavailable(monkeypatch) -> None:
    class DummyAsyncClient:
        def __init__(self, *, timeout) -> None:
            del timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb) -> None:
            return None

        async def get(self, url: str, *, headers: dict[str, str]):
            del url, headers
            raise httpx.ReadTimeout("read timed out")

    monkeypatch.setattr(app_store_api.httpx, "AsyncClient", DummyAsyncClient)

    with pytest.raises(app_store_api.AppleAppStoreServerAPIError) as caught:
        await app_store_api.AppleAppStoreServerAPIClient(
            _api_config()
        ).get_transaction_info("100000000000001")

    assert caught.value.detail == "apple_app_store_server_api_unavailable"


def test_current_app_store_server_api_config_requires_credentials(monkeypatch) -> None:
    monkeypatch.setattr(settings, "apple_app_store_server_issuer_id", None, raising=True)
    monkeypatch.setattr(settings, "apple_app_store_server_key_id", "KEY123", raising=True)
    monkeypatch.setattr(
        settings,
        "apple_app_store_server_private_key_pem",
        _private_key_pem(),
        raising=True,
    )
    monkeypatch.setattr(settings, "apple_iap_bundle_id", "org.example.aveli", raising=True)
    monkeypatch.setattr(
        settings,
        "apple_app_store_server_environment",
        "sandbox",
        raising=True,
    )

    with pytest.raises(app_store_api.AppleAppStoreServerAPIError) as caught:
        app_store_api.current_app_store_server_api_config()

    assert caught.value.detail == "apple_app_store_server_api_configuration_missing"
