from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Protocol
from urllib.parse import quote

import httpx
from jose import jwt

from ..config import settings
from .apple_jws_verifier import AppleJWSVerificationError, normalize_apple_environment

try:  # pragma: no cover - dependency is exercised by signer tests.
    from cryptography.hazmat.primitives import serialization
except ImportError:  # pragma: no cover
    serialization = None  # type: ignore[assignment]


APPLE_APP_STORE_SERVER_API_AUDIENCE = "appstoreconnect-v1"
APPLE_APP_STORE_SERVER_API_TOKEN_TTL_SECONDS = 5 * 60
APPLE_APP_STORE_SERVER_API_TIMEOUT_SECONDS = 10.0
APPLE_APP_STORE_SERVER_PRODUCTION_BASE_URL = "https://api.storekit.apple.com"
APPLE_APP_STORE_SERVER_SANDBOX_BASE_URL = "https://api.storekit-sandbox.apple.com"


class AppleAppStoreServerAPIError(RuntimeError):
    def __init__(self, detail: str, status_code: int = 503) -> None:
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


@dataclass(frozen=True)
class AppleAppStoreServerAPIConfig:
    issuer_id: str
    key_id: str
    private_key_pem: str
    bundle_id: str
    environment: str


@dataclass(frozen=True)
class AppleAppStoreServerTransactionInfo:
    signed_transaction_info: str


class AppleAppStoreServerAPIClientProtocol(Protocol):
    async def get_transaction_info(
        self,
        transaction_id: str,
    ) -> AppleAppStoreServerTransactionInfo:
        ...


def current_app_store_server_api_config() -> AppleAppStoreServerAPIConfig:
    issuer_id = _required_config_text(settings.apple_app_store_server_issuer_id)
    key_id = _required_config_text(settings.apple_app_store_server_key_id)
    private_key_pem = _required_config_text(
        settings.apple_app_store_server_private_key_pem
    )
    bundle_id = _required_config_text(settings.apple_iap_bundle_id)
    environment = _required_environment(settings.apple_app_store_server_environment)
    _require_iap_environment_match(environment)
    return AppleAppStoreServerAPIConfig(
        issuer_id=issuer_id,
        key_id=key_id,
        private_key_pem=private_key_pem,
        bundle_id=bundle_id,
        environment=environment,
    )


def generate_app_store_server_api_jwt(
    config: AppleAppStoreServerAPIConfig,
    *,
    now: datetime | None = None,
) -> str:
    _validate_private_key_pem(config.private_key_pem)
    issued_at = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    expires_at = issued_at + timedelta(
        seconds=APPLE_APP_STORE_SERVER_API_TOKEN_TTL_SECONDS
    )
    return jwt.encode(
        {
            "bid": config.bundle_id,
            "iss": config.issuer_id,
            "aud": APPLE_APP_STORE_SERVER_API_AUDIENCE,
            "exp": int(expires_at.timestamp()),
        },
        config.private_key_pem,
        algorithm="ES256",
        headers={"kid": config.key_id},
    )


def app_store_server_api_base_url(environment: str) -> str:
    normalized = _required_environment(environment)
    if normalized == "production":
        return APPLE_APP_STORE_SERVER_PRODUCTION_BASE_URL
    return APPLE_APP_STORE_SERVER_SANDBOX_BASE_URL


class AppleAppStoreServerAPIClient:
    def __init__(
        self,
        config: AppleAppStoreServerAPIConfig,
        *,
        timeout_seconds: float = APPLE_APP_STORE_SERVER_API_TIMEOUT_SECONDS,
    ) -> None:
        self._config = config
        self._base_url = app_store_server_api_base_url(config.environment)
        self._timeout = httpx.Timeout(timeout_seconds)

    async def get_transaction_info(
        self,
        transaction_id: str,
    ) -> AppleAppStoreServerTransactionInfo:
        normalized_transaction_id = str(transaction_id or "").strip()
        if not normalized_transaction_id:
            raise AppleAppStoreServerAPIError(
                "apple_app_store_transaction_not_found",
                422,
            )
        url = (
            f"{self._base_url}/inApps/v1/transactions/"
            f"{quote(normalized_transaction_id, safe='')}"
        )
        try:
            token = generate_app_store_server_api_jwt(self._config)
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                response = await client.get(
                    url,
                    headers={
                        "Accept": "application/json",
                        "Authorization": f"Bearer {token}",
                    },
                )
        except AppleAppStoreServerAPIError:
            raise
        except httpx.TimeoutException as exc:
            raise AppleAppStoreServerAPIError(
                "apple_app_store_server_api_unavailable",
                503,
            ) from exc
        except httpx.HTTPError as exc:
            raise AppleAppStoreServerAPIError(
                "apple_app_store_server_api_unavailable",
                503,
            ) from exc

        return _parse_transaction_info_response(response)


def _parse_transaction_info_response(
    response: httpx.Response,
) -> AppleAppStoreServerTransactionInfo:
    if 200 <= response.status_code < 300:
        try:
            body = response.json()
        except ValueError as exc:
            raise AppleAppStoreServerAPIError(
                "apple_app_store_server_api_unavailable",
                503,
            ) from exc
        signed_transaction_info = str(body.get("signedTransactionInfo") or "").strip()
        if not signed_transaction_info:
            raise AppleAppStoreServerAPIError(
                "apple_app_store_server_api_unavailable",
                503,
            )
        return AppleAppStoreServerTransactionInfo(
            signed_transaction_info=signed_transaction_info
        )

    if response.status_code == 404:
        raise AppleAppStoreServerAPIError("apple_app_store_transaction_not_found", 422)
    if response.status_code in {401, 403}:
        raise AppleAppStoreServerAPIError(
            "apple_app_store_server_api_authorization_failed",
            503,
        )
    if response.status_code == 429 or response.status_code >= 500:
        raise AppleAppStoreServerAPIError(
            "apple_app_store_server_api_unavailable",
            503,
        )
    raise AppleAppStoreServerAPIError(
        "apple_app_store_server_api_unavailable",
        503,
    )


def _required_config_text(value: Any) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise AppleAppStoreServerAPIError(
            "apple_app_store_server_api_configuration_missing",
            503,
        )
    return normalized


def _required_environment(value: Any) -> str:
    try:
        return normalize_apple_environment(_required_config_text(value))
    except (AppleAppStoreServerAPIError, AppleJWSVerificationError) as exc:
        raise AppleAppStoreServerAPIError(
            "apple_app_store_server_api_configuration_missing",
            503,
        ) from exc


def _require_iap_environment_match(app_store_server_environment: str) -> None:
    raw_iap_environment = str(settings.apple_iap_environment or "").strip()
    if not raw_iap_environment:
        return
    try:
        iap_environment = normalize_apple_environment(raw_iap_environment)
    except AppleJWSVerificationError as exc:
        raise AppleAppStoreServerAPIError(
            "apple_app_store_server_api_configuration_missing",
            503,
        ) from exc
    if iap_environment != app_store_server_environment:
        raise AppleAppStoreServerAPIError(
            "apple_app_store_environment_mismatch",
            409,
        )


def _validate_private_key_pem(private_key_pem: str) -> None:
    if serialization is None:
        raise AppleAppStoreServerAPIError(
            "apple_app_store_server_api_configuration_missing",
            503,
        )
    try:
        serialization.load_pem_private_key(
            private_key_pem.encode("utf-8"),
            password=None,
        )
    except Exception as exc:
        raise AppleAppStoreServerAPIError(
            "apple_app_store_server_api_configuration_missing",
            503,
        ) from exc


__all__ = [
    "APPLE_APP_STORE_SERVER_API_AUDIENCE",
    "APPLE_APP_STORE_SERVER_API_TOKEN_TTL_SECONDS",
    "APPLE_APP_STORE_SERVER_PRODUCTION_BASE_URL",
    "APPLE_APP_STORE_SERVER_SANDBOX_BASE_URL",
    "AppleAppStoreServerAPIClient",
    "AppleAppStoreServerAPIClientProtocol",
    "AppleAppStoreServerAPIConfig",
    "AppleAppStoreServerAPIError",
    "AppleAppStoreServerTransactionInfo",
    "app_store_server_api_base_url",
    "current_app_store_server_api_config",
    "generate_app_store_server_api_jwt",
]
