from __future__ import annotations

import logging
import time
from collections.abc import AsyncIterable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import parse_qs, quote, urlsplit, urlunsplit

import httpx

from ..config import settings
from ..utils import media_paths
from ..utils.http_headers import build_content_disposition

logger = logging.getLogger(__name__)
_REDACTED = "<redacted>"
_REDACTED_URL = "<redacted-url>"
_RELEVANT_RESPONSE_HEADERS = (
    "x-request-id",
    "request-id",
    "x-correlation-id",
    "x-supabase-request-id",
    "sb-request-id",
    "cf-ray",
    "content-type",
)
_SENSITIVE_RESPONSE_KEY_FRAGMENTS = (
    "apikey",
    "api_key",
    "authorization",
    "bearer",
    "key",
    "secret",
    "signed",
    "token",
)


def storage_http_timeout() -> httpx.Timeout:
    return httpx.Timeout(10.0, connect=5.0, read=10.0)


def storage_upload_http_timeout() -> httpx.Timeout:
    return httpx.Timeout(900.0, connect=5.0, read=900.0, write=900.0, pool=5.0)


def storage_http_limits() -> httpx.Limits:
    return httpx.Limits(max_keepalive_connections=0)


def redact_http_url(url: str) -> str:
    try:
        parsed = urlsplit(str(url))
    except ValueError:
        return "<invalid-url>"
    if not parsed.query:
        return str(url)
    return urlunsplit(
        (parsed.scheme, parsed.netloc, parsed.path, "<redacted>", parsed.fragment)
    )


def _sanitize_response_string(value: str) -> str:
    text = str(value or "")
    if not text:
        return text
    lower = text.lower()
    if "bearer " in lower:
        return _REDACTED
    if "token=" in lower or "signature=" in lower or "x-amz-signature=" in lower:
        return redact_http_url(text) if "://" in text else _REDACTED
    if "://" in text and "?" in text:
        return redact_http_url(text)
    if len(text) > 2048:
        return f"{text[:2048]}..."
    return text


def _sanitize_response_value(value: Any, *, key: str | None = None, depth: int = 0) -> Any:
    key_lower = str(key or "").strip().lower()
    if key_lower and any(
        fragment in key_lower for fragment in _SENSITIVE_RESPONSE_KEY_FRAGMENTS
    ):
        if "url" in key_lower:
            return _REDACTED_URL
        return _REDACTED
    if depth > 5:
        return _REDACTED
    if isinstance(value, dict):
        return {
            str(item_key): _sanitize_response_value(
                item_value,
                key=str(item_key),
                depth=depth + 1,
            )
            for item_key, item_value in value.items()
        }
    if isinstance(value, list):
        return [
            _sanitize_response_value(item, depth=depth + 1)
            for item in value[:20]
        ]
    if isinstance(value, tuple):
        return [
            _sanitize_response_value(item, depth=depth + 1)
            for item in value[:20]
        ]
    if isinstance(value, str):
        return _sanitize_response_string(value)
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return _sanitize_response_string(str(value))


def _sanitized_response_body(response: httpx.Response) -> Any | None:
    try:
        parsed = response.json()
    except ValueError:
        text = str(getattr(response, "text", "") or "").strip()
        return _sanitize_response_string(text) if text else None
    return _sanitize_response_value(parsed)


def _response_error(payload: Any | None) -> str | None:
    if not isinstance(payload, dict):
        return None
    for key in ("error", "code", "statusCode"):
        value = payload.get(key)
        if value is not None:
            text = str(value).strip()
            if text:
                return text
    return None


def _response_headers(response: httpx.Response) -> dict[str, str]:
    headers = getattr(response, "headers", {}) or {}
    result: dict[str, str] = {}
    for header in _RELEVANT_RESPONSE_HEADERS:
        value = headers.get(header)
        if value is None:
            continue
        result[header] = _sanitize_response_string(str(value))
    return result


def _supabase_request_id(headers: Mapping[str, str]) -> str | None:
    for header in (
        "x-supabase-request-id",
        "sb-request-id",
        "x-request-id",
        "request-id",
        "x-correlation-id",
        "cf-ray",
    ):
        value = headers.get(header)
        if value:
            return value
    return None


class StorageServiceError(RuntimeError):
    """Raised when Supabase Storage returns an error."""

    def __init__(
        self,
        message: str,
        *,
        phase: str | None = None,
        upstream_status_code: int | None = None,
        status_code: int | None = None,
        error: str | None = None,
        sanitized_response_body: Any | None = None,
        supabase_request_id: str | None = None,
        response_headers: Mapping[str, str] | None = None,
        bucket: str | None = None,
        object_path: str | None = None,
        content_type: str | None = None,
        content_length: int | None = None,
        elapsed_ms: int | None = None,
    ) -> None:
        super().__init__(message)
        resolved_status = upstream_status_code if upstream_status_code is not None else status_code
        self.phase = phase
        self.upstream_status_code = resolved_status
        self.status_code = resolved_status
        self.error = error
        self.sanitized_response_body = sanitized_response_body
        self.supabase_request_id = supabase_request_id
        self.response_headers = dict(response_headers or {})
        self.bucket = bucket
        self.object_path = object_path
        self.content_type = content_type
        self.content_length = content_length
        self.elapsed_ms = elapsed_ms

    def to_log_fields(self) -> dict[str, Any]:
        fields: dict[str, Any] = {
            "phase": self.phase,
            "upstream_status_code": self.upstream_status_code,
            "storage_error": self.error,
            "sanitized_response_body": self.sanitized_response_body,
            "supabase_request_id": self.supabase_request_id,
            "response_headers": self.response_headers or None,
            "bucket": self.bucket,
            "object_path": self.object_path,
            "content_type": self.content_type,
            "content_length": self.content_length,
            "elapsed_ms": self.elapsed_ms,
        }
        return {key: value for key, value in fields.items() if value is not None}


class StorageObjectNotFoundError(StorageServiceError):
    """Raised when Supabase Storage reports an object is missing."""


@dataclass(slots=True)
class PresignedUrl:
    url: str
    expires_in: int
    headers: Mapping[str, str]


@dataclass(slots=True)
class PresignedUpload:
    url: str
    headers: Mapping[str, str]
    path: str
    expires_in: int
    signed_token: str | None = None


@dataclass(frozen=True, slots=True)
class TusSignedUploadTransport:
    endpoint: str
    headers: Mapping[str, str]
    metadata: Mapping[str, str]
    bucket: str
    path: str
    expires_in: int
    expires_at: datetime


@dataclass(slots=True)
class StorageObjectMetadata:
    path: str
    content_type: str | None
    size_bytes: int | None


def _normalize_content_type(value: str | None) -> str | None:
    normalized = str(value or "").strip().lower()
    if not normalized:
        return None
    return normalized.split(";", 1)[0].strip() or None


def _normalize_storage_path(path: str) -> str:
    normalized = str(path or "").strip().lstrip("/")
    if not normalized:
        raise StorageServiceError("storage path is required")
    return normalized


def local_storage_write_namespace() -> str:
    return media_paths.local_storage_write_namespace()


def local_storage_write_prefix() -> str:
    return media_paths.local_storage_write_prefix()


def local_storage_namespace_enabled() -> bool:
    return media_paths.local_storage_namespace_enabled()


def is_local_storage_write_path(path: str) -> bool:
    return media_paths.is_local_storage_write_path(path)


def localize_new_upload_object_path(path: str) -> str:
    return media_paths.localize_new_upload_object_path(path)


def require_local_storage_write_path(
    path: str,
    *,
    operation: str = "write",
) -> str:
    try:
        return media_paths.require_local_storage_write_path(
            path,
            operation=operation,
        )
    except ValueError as exc:
        raise StorageServiceError(
            "local runtime storage namespace violation",
            phase="namespace",
            object_path=str(path or "").strip().lstrip("/") or None,
            error=str(exc),
        ) from exc


def _quoted_storage_path(path: str) -> str:
    return quote(_normalize_storage_path(path), safe="/")


def _storage_tus_endpoint(base_url: str) -> str:
    parsed = urlsplit(base_url.rstrip("/"))
    netloc = parsed.netloc
    if (
        parsed.scheme in {"http", "https"}
        and netloc.endswith(".supabase.co")
        and not netloc.endswith(".storage.supabase.co")
    ):
        netloc = f"{netloc.removesuffix('.supabase.co')}.storage.supabase.co"
    return urlunsplit(
        (parsed.scheme, netloc, "/storage/v1/upload/resumable/sign", "", "")
    )


def _signed_upload_token_from_url(url: str) -> str:
    parsed = urlsplit(str(url or ""))
    query = parse_qs(parsed.query)
    for key in ("token", "signature"):
        values = query.get(key) or []
        for value in values:
            token = str(value or "").strip()
            if token:
                return token
    raise StorageServiceError("signed upload token missing in Supabase response")


def _response_size_bytes(response: httpx.Response) -> int | None:
    content_range = str(response.headers.get("content-range") or "").strip()
    if "/" in content_range:
        total = content_range.rsplit("/", 1)[-1].strip()
        if total and total != "*":
            try:
                return int(total)
            except ValueError:
                pass
    content_length = str(response.headers.get("content-length") or "").strip()
    if content_length:
        try:
            return int(content_length)
        except ValueError:
            return None
    return None


class StorageService:
    def __init__(
        self,
        *,
        bucket: str = "course-media",
        supabase_url: str | None = None,
        service_role_key: str | None = None,
    ) -> None:
        self._bucket = bucket.strip() or "course-media"
        self._supabase_url = supabase_url or (
            settings.supabase_url.unicode_string()
            if settings.supabase_url is not None
            else None
        )
        self._service_role_key = service_role_key or settings.supabase_service_role_key

    @property
    def bucket(self) -> str:
        return self._bucket

    @property
    def enabled(self) -> bool:
        return bool(self._supabase_url and self._service_role_key)

    def public_url(self, path: str) -> str:
        supabase_url = self._supabase_url
        if not supabase_url:
            raise StorageServiceError("Supabase Storage is not configured")

        normalized_path = _normalize_storage_path(path)
        base_url = supabase_url.rstrip("/")
        return (
            f"{base_url}/storage/v1/object/public/{self._bucket}/"
            f"{_quoted_storage_path(normalized_path)}"
        )

    async def get_presigned_url(
        self,
        path: str,
        ttl: int,
        filename: str | None = None,
        *,
        download: bool = True,
    ) -> PresignedUrl:
        supabase_url = self._supabase_url
        service_role_key = self._service_role_key
        if not supabase_url or not service_role_key:
            raise StorageServiceError("Supabase Storage is not configured")

        normalized_path = _normalize_storage_path(path)
        expires_in = max(60, min(int(ttl), 60 * 60 * 24))
        download_name = filename or Path(normalized_path).name or "media"

        base_url = supabase_url.rstrip("/")
        request_url = (
            f"{base_url}/storage/v1/object/sign/{self._bucket}/"
            f"{_quoted_storage_path(normalized_path)}"
        )
        payload: dict[str, Any] = {"expiresIn": expires_in}

        logger.info(
            "Supabase Storage presigned URL request started bucket=%s path=%s",
            self._bucket,
            normalized_path,
        )
        async with httpx.AsyncClient(
            timeout=storage_http_timeout(),
            limits=storage_http_limits(),
        ) as client:
            try:
                response = await client.post(
                    request_url,
                    json=payload,
                    headers={
                        "apikey": service_role_key,
                        "Authorization": f"Bearer {service_role_key}",
                        "Content-Type": "application/json",
                    },
                )
            except httpx.HTTPError as exc:  # pragma: no cover - network failure path
                logger.warning(
                    "Supabase Storage presigned URL request failed bucket=%s path=%s error=%s",
                    self._bucket,
                    normalized_path,
                    exc,
                )
                raise StorageServiceError("Failed to call Supabase Storage") from exc
        logger.info(
            "Supabase Storage presigned URL request completed bucket=%s path=%s status=%s",
            self._bucket,
            normalized_path,
            response.status_code,
        )

        if response.status_code >= 400:
            error = None
            message = None
            response_payload: Any = None
            try:
                response_payload = response.json()
            except ValueError:
                response_payload = None
            if isinstance(response_payload, dict):
                error = response_payload.get("error")
                message = response_payload.get("message")
            if (
                response.status_code == 400
                and str(error or "") == "not_found"
                and str(message or "") == "Object not found"
            ):
                raise StorageObjectNotFoundError(
                    "Supabase Storage object not found",
                    status_code=response.status_code,
                    error=str(error),
                )
            raise StorageServiceError(
                f"Supabase Storage signing failed with status {response.status_code}",
                status_code=response.status_code,
                error=str(error) if error is not None else None,
            )

        data = response.json()
        signed_path = data.get("signedURL")
        if not signed_path:
            raise StorageServiceError("signedURL missing in Supabase response")

        if download:
            connector = "&" if "?" in signed_path else "?"
            quoted_download = quote(download_name, safe="")
            signed_path = f"{signed_path}{connector}download={quoted_download}"
            headers = {"Content-Disposition": build_content_disposition(download_name)}
        else:
            headers = {}
        if signed_path.startswith("/object/"):
            absolute_url = f"{base_url}/storage/v1{signed_path}"
        elif signed_path.startswith("/"):
            absolute_url = f"{base_url}{signed_path}"
        else:
            absolute_url = signed_path
        return PresignedUrl(url=absolute_url, expires_in=expires_in, headers=headers)

    async def inspect_object(self, path: str, *, ttl: int = 60) -> StorageObjectMetadata:
        if not path:
            raise StorageServiceError("storage path is required")

        normalized_path = path.lstrip("/")
        signed = await self.get_presigned_url(
            normalized_path,
            ttl=ttl,
            download=False,
        )

        async with httpx.AsyncClient(
            timeout=storage_http_timeout(),
            limits=storage_http_limits(),
        ) as client:
            try:
                response = await client.head(signed.url)
                if response.status_code in {405, 501}:
                    response = await client.get(
                        signed.url,
                        headers={"Range": "bytes=0-0"},
                    )
            except httpx.HTTPError as exc:  # pragma: no cover - network failure path
                logger.warning(
                    "Supabase Storage inspection failed bucket=%s path=%s error=%s",
                    self._bucket,
                    normalized_path,
                    exc,
                )
                raise StorageServiceError("Failed to inspect storage object") from exc

        logger.info(
            "Supabase Storage inspection completed bucket=%s path=%s status=%s",
            self._bucket,
            normalized_path,
            response.status_code,
        )
        if response.status_code == 404:
            raise StorageObjectNotFoundError("Supabase Storage object not found")
        if response.status_code >= 400:
            raise StorageServiceError(
                f"Supabase Storage inspection failed with status {response.status_code}",
                status_code=response.status_code,
            )

        return StorageObjectMetadata(
            path=normalized_path,
            content_type=_normalize_content_type(response.headers.get("content-type")),
            size_bytes=_response_size_bytes(response),
        )

    async def create_upload_url(
        self,
        path: str,
        *,
        content_type: str | None = None,
        upsert: bool = False,
        cache_seconds: int | None = None,
    ) -> PresignedUpload:
        supabase_url = self._supabase_url
        service_role_key = self._service_role_key
        if not supabase_url or not service_role_key:
            raise StorageServiceError(
                "Supabase Storage is not configured",
                phase="config",
                bucket=self._bucket,
                object_path=str(path or "").strip().lstrip("/") or None,
                content_type=content_type,
            )

        normalized_path = require_local_storage_write_path(
            _normalize_storage_path(path),
            operation="sign",
        )
        base_url = supabase_url.rstrip("/")
        request_url = (
            f"{base_url}/storage/v1/object/upload/sign/"
            f"{self._bucket}/{_quoted_storage_path(normalized_path)}"
        )
        headers = {
            "apikey": service_role_key,
            "Authorization": f"Bearer {service_role_key}",
            "Content-Type": "application/json",
        }
        if upsert:
            headers["x-upsert"] = "true"

        logger.info(
            "Supabase Storage upload signing request started bucket=%s path=%s",
            self._bucket,
            normalized_path,
        )
        started_at = time.monotonic()
        async with httpx.AsyncClient(
            timeout=storage_http_timeout(),
            limits=storage_http_limits(),
        ) as client:
            try:
                response = await client.post(
                    request_url,
                    json={},
                    headers=headers,
                )
            except httpx.TimeoutException as exc:
                elapsed_ms = int((time.monotonic() - started_at) * 1000)
                logger.warning(
                    "SUPABASE_STORAGE_SIGNING_RESULT bucket=%s object_path=%s elapsed_ms=%s result=timeout"
                    " error_class=%s phase=%s",
                    self._bucket,
                    normalized_path,
                    elapsed_ms,
                    exc.__class__.__name__,
                    "timeout",
                    extra={
                        "phase": "timeout",
                        "bucket": self._bucket,
                        "object_path": normalized_path,
                        "content_type": content_type,
                        "elapsed_ms": elapsed_ms,
                        "result": "timeout",
                        "error_class": exc.__class__.__name__,
                    },
                )
                raise StorageServiceError(
                    "Supabase Storage upload signing timed out",
                    phase="timeout",
                    bucket=self._bucket,
                    object_path=normalized_path,
                    content_type=content_type,
                    elapsed_ms=elapsed_ms,
                ) from exc
            except httpx.HTTPError as exc:  # pragma: no cover - network failure path
                elapsed_ms = int((time.monotonic() - started_at) * 1000)
                logger.warning(
                    "SUPABASE_STORAGE_SIGNING_RESULT bucket=%s object_path=%s elapsed_ms=%s result=network"
                    " error_class=%s phase=%s",
                    self._bucket,
                    normalized_path,
                    elapsed_ms,
                    exc.__class__.__name__,
                    "network",
                    extra={
                        "phase": "network",
                        "bucket": self._bucket,
                        "object_path": normalized_path,
                        "content_type": content_type,
                        "elapsed_ms": elapsed_ms,
                        "result": "network",
                        "error_class": exc.__class__.__name__,
                    },
                )
                raise StorageServiceError(
                    "Failed to call Supabase Storage",
                    phase="network",
                    bucket=self._bucket,
                    object_path=normalized_path,
                    content_type=content_type,
                    elapsed_ms=elapsed_ms,
                ) from exc
        logger.info(
            "Supabase Storage upload signing request completed bucket=%s path=%s status=%s",
            self._bucket,
            normalized_path,
            response.status_code,
        )

        if response.status_code >= 400:
            elapsed_ms = int((time.monotonic() - started_at) * 1000)
            sanitized_body = _sanitized_response_body(response)
            response_headers = _response_headers(response)
            supabase_request_id = _supabase_request_id(response_headers)
            error = _response_error(sanitized_body)
            error_class = f"HTTP_{response.status_code}"
            logger.warning(
                "SUPABASE_STORAGE_SIGNING_RESULT bucket=%s object_path=%s upstream_status_code=%s elapsed_ms=%s"
                " result=error error_class=%s phase=%s",
                self._bucket,
                normalized_path,
                response.status_code,
                elapsed_ms,
                error_class,
                "signing",
                extra={
                    "phase": "signing",
                    "bucket": self._bucket,
                    "object_path": normalized_path,
                    "content_type": content_type,
                    "elapsed_ms": elapsed_ms,
                    "result": "error",
                    "error_class": error_class,
                    "upstream_status_code": response.status_code,
                    "sanitized_response_body": sanitized_body,
                    "supabase_request_id": supabase_request_id,
                    "response_headers": response_headers,
                },
            )
            raise StorageServiceError(
                f"Supabase Storage upload signing failed with status {response.status_code}",
                phase="signing",
                upstream_status_code=response.status_code,
                error=error,
                sanitized_response_body=sanitized_body,
                supabase_request_id=supabase_request_id,
                response_headers=response_headers,
                bucket=self._bucket,
                object_path=normalized_path,
                content_type=content_type,
                elapsed_ms=elapsed_ms,
            )

        data = response.json()
        relative_url = data.get("url") or data.get("signedUrl")
        if not relative_url:
            raise StorageServiceError("signed upload URL missing in Supabase response")
        signed_token = str(data.get("token") or "").strip() or None
        if relative_url.startswith("/object/"):
            absolute_url = f"{base_url}/storage/v1{relative_url}"
        elif relative_url.startswith("/"):
            absolute_url = f"{base_url}{relative_url}"
        else:
            absolute_url = relative_url
        resolved_cache = cache_seconds or settings.media_public_cache_seconds or 3600
        resolved_cache = max(60, int(resolved_cache))
        normalized_type = content_type or "application/octet-stream"
        upload_headers = {
            "x-upsert": "true" if upsert else "false",
            "cache-control": f"max-age={resolved_cache}",
            "content-type": normalized_type,
        }
        # Supabase signed upload URLs currently expire after 2 hours.
        return PresignedUpload(
            url=absolute_url,
            headers=upload_headers,
            path=normalized_path,
            expires_in=7200,
            signed_token=signed_token,
        )

    async def create_tus_signed_upload_transport(
        self,
        path: str,
        *,
        content_type: str,
        upsert: bool = False,
        cache_seconds: int | None = None,
        now_at: datetime | None = None,
    ) -> TusSignedUploadTransport:
        """Create backend-owned Supabase TUS upload transport coordinates."""

        normalized_content_type = _normalize_content_type(content_type)
        if not normalized_content_type:
            raise StorageServiceError(
                "content type is required for TUS upload transport"
            )
        signed = await self.create_upload_url(
            path,
            content_type=normalized_content_type,
            upsert=upsert,
            cache_seconds=cache_seconds,
        )
        token = signed.signed_token or _signed_upload_token_from_url(signed.url)
        issued_at = now_at or datetime.now(timezone.utc)
        if issued_at.tzinfo is None:
            issued_at = issued_at.replace(tzinfo=timezone.utc)
        resolved_cache = cache_seconds or settings.media_public_cache_seconds or 3600
        resolved_cache = max(60, int(resolved_cache))
        return TusSignedUploadTransport(
            endpoint=_storage_tus_endpoint(str(self._supabase_url or "")),
            headers={
                "tus-resumable": "1.0.0",
                "x-signature": token,
                "x-upsert": "true" if upsert else "false",
            },
            metadata={
                "bucketName": self._bucket,
                "objectName": signed.path,
                "contentType": normalized_content_type,
                "cacheControl": str(resolved_cache),
            },
            bucket=self._bucket,
            path=signed.path,
            expires_in=signed.expires_in,
            expires_at=issued_at + timedelta(seconds=signed.expires_in),
        )

    async def upload_object(
        self,
        path: str,
        *,
        content: bytes | AsyncIterable[bytes],
        content_type: str | None = None,
        content_length: int | None = None,
        media_asset_id: str | None = None,
        upsert: bool = False,
        cache_seconds: int | None = None,
    ) -> PresignedUpload:
        """Upload bytes to storage through a server-owned signed upload."""

        try:
            upload = await self.create_upload_url(
                path,
                content_type=content_type,
                upsert=upsert,
                cache_seconds=cache_seconds,
            )
        except StorageServiceError as exc:
            if exc.content_length is None:
                exc.content_length = content_length
            if exc.content_type is None:
                exc.content_type = content_type
            raise
        logged_content_type = str(
            upload.headers.get("content-type") or content_type or ""
        ).strip() or None
        logger.info(
            "SUPABASE_STORAGE_UPLOAD_STARTED media_asset_id=%s bucket=%s object_path=%s content_length=%s"
            " content_type=%s",
            media_asset_id,
            self._bucket,
            upload.path,
            content_length,
            logged_content_type,
        )
        started_at = time.monotonic()
        async with httpx.AsyncClient(
            timeout=storage_upload_http_timeout(),
            limits=storage_http_limits(),
        ) as client:
            try:
                response = await client.put(
                    upload.url,
                    headers=dict(upload.headers),
                    content=content,
                )
            except httpx.TimeoutException as exc:
                elapsed_ms = int((time.monotonic() - started_at) * 1000)
                logger.warning(
                    "SUPABASE_STORAGE_UPLOAD_RESULT media_asset_id=%s bucket=%s object_path=%s content_length=%s"
                    " content_type=%s elapsed_ms=%s result=timeout error_class=%s phase=%s",
                    media_asset_id,
                    self._bucket,
                    upload.path,
                    content_length,
                    logged_content_type,
                    elapsed_ms,
                    exc.__class__.__name__,
                    "timeout",
                    extra={
                        "phase": "timeout",
                        "media_asset_id": media_asset_id,
                        "bucket": self._bucket,
                        "object_path": upload.path,
                        "content_length": content_length,
                        "content_type": logged_content_type,
                        "elapsed_ms": elapsed_ms,
                        "result": "timeout",
                        "error_class": exc.__class__.__name__,
                    },
                )
                raise StorageServiceError(
                    "Supabase Storage upload timed out",
                    phase="timeout",
                    bucket=self._bucket,
                    object_path=upload.path,
                    content_type=logged_content_type,
                    content_length=content_length,
                    elapsed_ms=elapsed_ms,
                ) from exc
            except httpx.HTTPError as exc:  # pragma: no cover - network failure path
                elapsed_ms = int((time.monotonic() - started_at) * 1000)
                logger.warning(
                    "SUPABASE_STORAGE_UPLOAD_RESULT media_asset_id=%s bucket=%s object_path=%s content_length=%s"
                    " content_type=%s elapsed_ms=%s result=network error_class=%s phase=%s",
                    media_asset_id,
                    self._bucket,
                    upload.path,
                    content_length,
                    logged_content_type,
                    elapsed_ms,
                    exc.__class__.__name__,
                    "network",
                    extra={
                        "phase": "network",
                        "media_asset_id": media_asset_id,
                        "bucket": self._bucket,
                        "object_path": upload.path,
                        "content_length": content_length,
                        "content_type": logged_content_type,
                        "elapsed_ms": elapsed_ms,
                        "result": "network",
                        "error_class": exc.__class__.__name__,
                    },
                )
                raise StorageServiceError(
                    "Failed to upload storage object",
                    phase="network",
                    bucket=self._bucket,
                    object_path=upload.path,
                    content_type=logged_content_type,
                    content_length=content_length,
                    elapsed_ms=elapsed_ms,
                ) from exc

        elapsed_ms = int((time.monotonic() - started_at) * 1000)
        if response.status_code >= 400:
            sanitized_body = _sanitized_response_body(response)
            response_headers = _response_headers(response)
            supabase_request_id = _supabase_request_id(response_headers)
            error = _response_error(sanitized_body)
            error_class = f"HTTP_{response.status_code}"
            logger.warning(
                "SUPABASE_STORAGE_UPLOAD_RESULT media_asset_id=%s bucket=%s object_path=%s content_length=%s"
                " content_type=%s elapsed_ms=%s result=error error_class=%s phase=%s upstream_status_code=%s"
                " supabase_request_id=%s",
                media_asset_id,
                self._bucket,
                upload.path,
                content_length,
                logged_content_type,
                elapsed_ms,
                error_class,
                "upload",
                response.status_code,
                supabase_request_id,
                extra={
                    "phase": "upload",
                    "media_asset_id": media_asset_id,
                    "bucket": self._bucket,
                    "object_path": upload.path,
                    "content_length": content_length,
                    "content_type": logged_content_type,
                    "elapsed_ms": elapsed_ms,
                    "result": "error",
                    "error_class": error_class,
                    "upstream_status_code": response.status_code,
                    "sanitized_response_body": sanitized_body,
                    "supabase_request_id": supabase_request_id,
                    "response_headers": response_headers,
                },
            )
            raise StorageServiceError(
                f"Supabase Storage upload failed with status {response.status_code}",
                phase="upload",
                upstream_status_code=response.status_code,
                error=error,
                sanitized_response_body=sanitized_body,
                supabase_request_id=supabase_request_id,
                response_headers=response_headers,
                bucket=self._bucket,
                object_path=upload.path,
                content_type=logged_content_type,
                content_length=content_length,
                elapsed_ms=elapsed_ms,
            )
        logger.info(
            "SUPABASE_STORAGE_UPLOAD_RESULT media_asset_id=%s bucket=%s object_path=%s content_length=%s"
            " content_type=%s elapsed_ms=%s result=success error_class=%s",
            media_asset_id,
            self._bucket,
            upload.path,
            content_length,
            logged_content_type,
            elapsed_ms,
            "none",
            extra={
                "media_asset_id": media_asset_id,
                "bucket": self._bucket,
                "object_path": upload.path,
                "content_length": content_length,
                "content_type": logged_content_type,
                "elapsed_ms": elapsed_ms,
                "result": "success",
                "error_class": None,
            },
        )
        return upload

    async def delete_object(self, path: str) -> bool:
        supabase_url = self._supabase_url
        service_role_key = self._service_role_key
        if not supabase_url or not service_role_key:
            raise StorageServiceError("Supabase Storage is not configured")

        normalized_path = require_local_storage_write_path(
            _normalize_storage_path(path),
            operation="delete",
        )
        base_url = supabase_url.rstrip("/")
        quoted_path = _quoted_storage_path(normalized_path)
        request_url = f"{base_url}/storage/v1/object/{self._bucket}/{quoted_path}"

        logger.info(
            "Supabase Storage delete request started bucket=%s path=%s",
            self._bucket,
            normalized_path,
        )
        async with httpx.AsyncClient(
            timeout=storage_http_timeout(),
            limits=storage_http_limits(),
        ) as client:
            try:
                response = await client.delete(
                    request_url,
                    headers={
                        "apikey": service_role_key,
                        "Authorization": f"Bearer {service_role_key}",
                    },
                )
            except httpx.HTTPError as exc:  # pragma: no cover - network failure path
                logger.warning(
                    "Supabase Storage delete request failed bucket=%s path=%s error=%s",
                    self._bucket,
                    normalized_path,
                    exc,
                )
                raise StorageServiceError("Failed to call Supabase Storage") from exc
        logger.info(
            "Supabase Storage delete request completed bucket=%s path=%s status=%s",
            self._bucket,
            normalized_path,
            response.status_code,
        )

        if response.status_code in {200, 204}:
            return True
        if response.status_code == 404:
            return False
        if response.status_code >= 400:
            raise StorageServiceError(
                f"Supabase Storage delete failed with status {response.status_code}"
            )
        return True


_storage_services: dict[str, StorageService] = {}


def canonical_source_bucket_for_media_asset(media_asset: Mapping[str, Any]) -> str:
    purpose = str(media_asset.get("purpose") or "").strip().lower()
    if purpose == "profile_media":
        return settings.media_profile_bucket
    if purpose in {"teacher_identity_media", "teacher_presence_asset"}:
        return settings.media_public_bucket
    if purpose == "special_offer_video":
        # Serve the offer video playlist and segments through public HLS storage.
        return settings.media_public_bucket
    return settings.media_source_bucket


def canonical_upload_bucket_for_media_asset(media_asset: Mapping[str, Any]) -> str:
    purpose = str(media_asset.get("purpose") or "").strip().lower()
    media_type = str(media_asset.get("media_type") or "").strip().lower()
    if purpose == "profile_media":
        return settings.media_profile_bucket
    if purpose == "lesson_media" and media_type == "image":
        return settings.media_public_bucket
    return settings.media_source_bucket


def get_storage_service(bucket: str | None) -> StorageService:
    normalized = (bucket or "").strip() or settings.media_source_bucket
    service = _storage_services.get(normalized)
    if service is None:
        service = StorageService(bucket=normalized)
        _storage_services[normalized] = service
    return service


storage_service = get_storage_service(settings.media_source_bucket)
public_storage_service = get_storage_service(settings.media_public_bucket)


async def copy_object(
    *,
    source_bucket: str,
    source_path: str,
    destination_bucket: str,
    destination_path: str,
    content_type: str | None = None,
    cache_seconds: int | None = None,
) -> None:
    normalized_source_bucket = str(source_bucket or "").strip()
    normalized_source_path = str(source_path or "").strip().lstrip("/")
    normalized_destination_bucket = str(destination_bucket or "").strip()
    normalized_destination_path = str(destination_path or "").strip().lstrip("/")
    if not normalized_source_bucket or not normalized_source_path:
        raise StorageServiceError("source storage reference is required")
    if not normalized_destination_bucket or not normalized_destination_path:
        raise StorageServiceError("destination storage reference is required")
    normalized_destination_path = require_local_storage_write_path(
        normalized_destination_path,
        operation="copy",
    )

    source_storage = get_storage_service(normalized_source_bucket)
    destination_storage = get_storage_service(normalized_destination_bucket)
    signed_source = await source_storage.get_presigned_url(
        normalized_source_path,
        ttl=max(60, int(settings.media_playback_url_ttl_seconds)),
        download=False,
    )
    signed_destination = await destination_storage.create_upload_url(
        normalized_destination_path,
        content_type=content_type,
        upsert=False,
        cache_seconds=cache_seconds,
    )

    async with httpx.AsyncClient(
        timeout=storage_http_timeout(),
        limits=storage_http_limits(),
    ) as client:
        logger.info(
            "Supabase Storage copy download request started source_bucket=%s source_path=%s url=%s",
            normalized_source_bucket,
            normalized_source_path,
            redact_http_url(signed_source.url),
        )
        try:
            source_response = await client.get(signed_source.url)
        except httpx.HTTPError as exc:  # pragma: no cover - network failure path
            logger.warning(
                "Supabase Storage copy download request failed source_bucket=%s source_path=%s url=%s error=%s",
                normalized_source_bucket,
                normalized_source_path,
                redact_http_url(signed_source.url),
                exc,
            )
            raise StorageServiceError("Failed to download source object") from exc
        logger.info(
            "Supabase Storage copy download request completed source_bucket=%s source_path=%s status=%s bytes=%s",
            normalized_source_bucket,
            normalized_source_path,
            source_response.status_code,
            len(source_response.content or b""),
        )

        if source_response.status_code == 404:
            raise StorageObjectNotFoundError("Supabase Storage object not found")
        if source_response.status_code >= 400:
            raise StorageServiceError(
                f"Supabase Storage download failed with status {source_response.status_code}"
            )

        logger.info(
            "Supabase Storage copy upload request started destination_bucket=%s destination_path=%s url=%s",
            normalized_destination_bucket,
            normalized_destination_path,
            redact_http_url(signed_destination.url),
        )
        try:
            destination_response = await client.put(
                signed_destination.url,
                headers=dict(signed_destination.headers),
                content=source_response.content,
            )
        except httpx.HTTPError as exc:  # pragma: no cover - network failure path
            logger.warning(
                "Supabase Storage copy upload request failed destination_bucket=%s destination_path=%s url=%s error=%s",
                normalized_destination_bucket,
                normalized_destination_path,
                redact_http_url(signed_destination.url),
                exc,
            )
            raise StorageServiceError("Failed to upload destination object") from exc
        logger.info(
            "Supabase Storage copy upload request completed destination_bucket=%s destination_path=%s status=%s",
            normalized_destination_bucket,
            normalized_destination_path,
            destination_response.status_code,
        )

    if destination_response.status_code >= 400:
        raise StorageServiceError(
            f"Supabase Storage copy upload failed with status {destination_response.status_code}"
        )
