
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
import hashlib
import hmac
import logging
from pathlib import Path
from typing import AsyncIterator, Literal
from urllib.parse import quote, urlsplit
from xml.etree import ElementTree

import httpx


ObjectStorageOutcome = Literal["retryable", "rejected", "reconciliation_required"]

_SERVICE = "s3"
_ALGORITHM = "AWS4-HMAC-SHA256"
_EMPTY_PAYLOAD_SHA256 = (
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
)
_CONNECT_TIMEOUT_SECONDS = 15.0
_READ_TIMEOUT_SECONDS = 300.0
_DOWNLOAD_CHUNK_BYTES = 1024 * 1024
_UPLOAD_CHUNK_BYTES = 1024 * 1024
_LIST_PAGE_KEYS = 1000
_LIST_PAGE_LIMIT = 10_000
_S3_LIST_NAMESPACE = "{http://s3.amazonaws.com/doc/2006-03-01/}"


class _StorageUrlLogFilter(logging.Filter):
    """Drop httpx's own request line for the Recording source endpoint.

    httpx logs every request at INFO with its full URL, and for this client
    that URL carries the bucket and the object key.  The Recording contracts
    forbid storage-coordinate exposure, so those records are filtered by host.
    Every other httpx log line is left untouched.
    """

    def __init__(self, host: str) -> None:
        super().__init__()
        self._host = host

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            return self._host not in record.getMessage()
        except Exception:  # pragma: no cover - never let logging break a fetch
            return True


_suppressed_hosts: set[str] = set()


def _suppress_transport_url_logging(host: str) -> None:
    if host in _suppressed_hosts:
        return
    logging.getLogger("httpx").addFilter(_StorageUrlLogFilter(host))
    _suppressed_hosts.add(host)


class RecordingSourceObjectStorageError(RuntimeError):
    """Classified, coordinate-free object-storage failure."""

    def __init__(self, outcome: ObjectStorageOutcome, reason_code: str) -> None:
        super().__init__(reason_code)
        self.outcome: ObjectStorageOutcome = outcome
        self.reason_code = reason_code


@dataclass(frozen=True, slots=True, repr=False)
class RecordingSourceS3Settings:
    """Resolved Layer 1 credentials.

    ``repr`` is suppressed so the secret cannot reach a traceback or log line
    through an incidental repr of a holding object.
    """

    endpoint_url: str
    region: str
    bucket: str
    access_key_id: str
    secret_access_key: str

    def __post_init__(self) -> None:
        for value in (
            self.endpoint_url,
            self.region,
            self.bucket,
            self.access_key_id,
            self.secret_access_key,
        ):
            if not value.strip():
                raise RecordingSourceObjectStorageError(
                    "reconciliation_required",
                    "artifact_source_object_storage_not_configured",
                )


def settings_from_config(config: object) -> RecordingSourceS3Settings:
    """Build Layer 1 settings from the one shared configuration set."""

    return RecordingSourceS3Settings(
        endpoint_url=str(getattr(config, "recording_source_s3_endpoint_url", "")),
        region=str(getattr(config, "recording_source_s3_region", "")),
        bucket=str(getattr(config, "recording_source_s3_bucket", "")),
        access_key_id=str(getattr(config, "recording_source_s3_access_key_id", "")),
        secret_access_key=str(
            getattr(config, "recording_source_s3_secret_access_key", "")
        ),
    )


def _sign(key: bytes, message: str) -> bytes:
    return hmac.new(key, message.encode("utf-8"), hashlib.sha256).digest()


def _signing_key(secret_access_key: str, datestamp: str, region: str) -> bytes:
    key = _sign(f"AWS4{secret_access_key}".encode("utf-8"), datestamp)
    key = _sign(key, region)
    key = _sign(key, _SERVICE)
    return _sign(key, "aws4_request")


def _canonical_object_path(base_path: str, bucket: str, object_key: str) -> str:
    segments = [bucket, *[part for part in object_key.split("/") if part]]
    encoded = "/".join(quote(segment, safe="") for segment in segments)
    prefix = base_path.rstrip("/")
    return f"{prefix}/{encoded}"


def sigv4_headers(
    *,
    settings: RecordingSourceS3Settings,
    method: str,
    canonical_path: str,
    host: str,
    now: datetime,
    payload_sha256: str = _EMPTY_PAYLOAD_SHA256,
) -> dict[str, str]:
    """Sign one request with AWS Signature Version 4 (single chunk, no body)."""

    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    datestamp = now.strftime("%Y%m%d")
    canonical_headers = (
        f"host:{host}\n"
        f"x-amz-content-sha256:{payload_sha256}\n"
        f"x-amz-date:{amz_date}\n"
    )
    signed_headers = "host;x-amz-content-sha256;x-amz-date"
    canonical_request = "\n".join(
        (
            method,
            canonical_path,
            "",
            canonical_headers,
            signed_headers,
            payload_sha256,
        )
    )
    scope = f"{datestamp}/{settings.region}/{_SERVICE}/aws4_request"
    string_to_sign = "\n".join(
        (
            _ALGORITHM,
            amz_date,
            scope,
            hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
        )
    )
    signature = hmac.new(
        _signing_key(settings.secret_access_key, datestamp, settings.region),
        string_to_sign.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    authorization = (
        f"{_ALGORITHM} Credential={settings.access_key_id}/{scope}, "
        f"SignedHeaders={signed_headers}, Signature={signature}"
    )
    return {
        "Authorization": authorization,
        "x-amz-content-sha256": payload_sha256,
        "x-amz-date": amz_date,
    }


def sigv4_headers_with_query(
    *,
    settings: RecordingSourceS3Settings,
    method: str,
    canonical_path: str,
    canonical_query: str,
    host: str,
    now: datetime,
    payload_sha256: str = _EMPTY_PAYLOAD_SHA256,
) -> dict[str, str]:
    """Sign one request that carries a query string.

    ``sigv4_headers`` signs with an empty canonical query and is Layer 1's
    signer; it is left untouched.  Only the bucket listing needs a query, so
    the two live side by side rather than one growing a parameter.
    """

    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    datestamp = now.strftime("%Y%m%d")
    canonical_headers = (
        f"host:{host}\n"
        f"x-amz-content-sha256:{payload_sha256}\n"
        f"x-amz-date:{amz_date}\n"
    )
    signed_headers = "host;x-amz-content-sha256;x-amz-date"
    canonical_request = "\n".join(
        (
            method,
            canonical_path,
            canonical_query,
            canonical_headers,
            signed_headers,
            payload_sha256,
        )
    )
    scope = f"{datestamp}/{settings.region}/{_SERVICE}/aws4_request"
    string_to_sign = "\n".join(
        (
            _ALGORITHM,
            amz_date,
            scope,
            hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
        )
    )
    signature = hmac.new(
        _signing_key(settings.secret_access_key, datestamp, settings.region),
        string_to_sign.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    authorization = (
        f"{_ALGORITHM} Credential={settings.access_key_id}/{scope}, "
        f"SignedHeaders={signed_headers}, Signature={signature}"
    )
    return {
        "Authorization": authorization,
        "x-amz-content-sha256": payload_sha256,
        "x-amz-date": amz_date,
    }


def _canonical_bucket_path(base_path: str, bucket: str) -> str:
    prefix = base_path.rstrip("/")
    return f"{prefix}/{quote(bucket, safe='')}"


def _hash_local_file(source_path: Path) -> tuple[str, int]:

    digest = hashlib.sha256()
    size = 0
    with source_path.open("rb") as handle:
        while True:
            chunk = handle.read(_UPLOAD_CHUNK_BYTES)
            if not chunk:
                break
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


async def _file_chunks(source_path: Path) -> AsyncIterator[bytes]:
    """Stream the body asynchronously.

    httpx refuses a sync iterable on an ``AsyncClient`` outright, and the object
    this streams can be a whole lesson recording — far too large to read on the
    event loop in one blocking call.  The reads therefore go to a thread while
    the loop keeps running.
    """

    with source_path.open("rb") as handle:
        while True:
            chunk = await asyncio.to_thread(handle.read, _UPLOAD_CHUNK_BYTES)
            if not chunk:
                return
            yield chunk


def _classify_status(status_code: int) -> RecordingSourceObjectStorageError:
    if status_code in {401, 403}:
        return RecordingSourceObjectStorageError(
            "rejected", "artifact_source_object_storage_not_authorized"
        )
    if status_code == 404:
        return RecordingSourceObjectStorageError(
            "rejected", "artifact_source_conclusively_absent"
        )
    if status_code == 429 or status_code >= 500:
        return RecordingSourceObjectStorageError(
            "retryable", "artifact_source_object_storage_temporarily_unavailable"
        )
    return RecordingSourceObjectStorageError(
        "reconciliation_required", "artifact_source_object_storage_response_rejected"
    )


@dataclass(frozen=True, slots=True)
class ObjectHead:
    size_bytes: int


@dataclass(frozen=True, slots=True)
class StoredObject:
    """What the store accepted, as the store itself confirmed it."""

    object_key: str
    sha256: str
    byte_count: int


@dataclass(frozen=True, slots=True)
class ObjectBody:
    """Bytes read back, whole or ranged, with the object's full size."""

    content: bytes
    total_byte_count: int
    range_start: int | None
    range_end_inclusive: int | None


@dataclass(frozen=True, slots=True)
class ListedObject:
    object_key: str
    size_bytes: int


class RecordingSourceObjectStorageClient:

    def __init__(
        self,
        settings: RecordingSourceS3Settings,
        *,
        client_factory: object | None = None,
    ) -> None:
        self._settings = settings
        parsed = urlsplit(settings.endpoint_url.strip())
        if not parsed.scheme or not parsed.netloc:
            raise RecordingSourceObjectStorageError(
                "reconciliation_required",
                "artifact_source_object_storage_endpoint_invalid",
            )
        self._scheme = parsed.scheme
        self._host = parsed.netloc
        self._base_path = parsed.path
        self._client_factory = client_factory
        _suppress_transport_url_logging(self._host)

    @property
    def bucket(self) -> str:
        return self._settings.bucket

    def _request_target(self, object_key: str) -> tuple[str, str]:
        canonical_path = _canonical_object_path(
            self._base_path, self._settings.bucket, object_key
        )
        return canonical_path, f"{self._scheme}://{self._host}{canonical_path}"

    def _headers(self, method: str, canonical_path: str) -> dict[str, str]:
        return sigv4_headers(
            settings=self._settings,
            method=method,
            canonical_path=canonical_path,
            host=self._host,
            now=datetime.now(UTC),
        )

    def _open_client(self) -> httpx.AsyncClient:
        if self._client_factory is not None:
            return self._client_factory()  # type: ignore[operator]
        return httpx.AsyncClient(
            timeout=httpx.Timeout(
                _READ_TIMEOUT_SECONDS, connect=_CONNECT_TIMEOUT_SECONDS
            )
        )

    async def head_object(self, object_key: str) -> ObjectHead:
        canonical_path, url = self._request_target(object_key)
        headers = self._headers("HEAD", canonical_path)
        headers["Accept-Encoding"] = "identity"
        try:
            async with self._open_client() as client:
                response = await client.request("HEAD", url, headers=headers)
        except httpx.HTTPError as exc:
            raise RecordingSourceObjectStorageError(
                "retryable",
                "artifact_source_object_storage_temporarily_unavailable",
            ) from exc
        if response.status_code >= 400:
            raise _classify_status(response.status_code)
        raw_length = response.headers.get("content-length")
        try:
            size_bytes = int(raw_length) if raw_length is not None else -1
        except (TypeError, ValueError):
            size_bytes = -1
        if size_bytes < 0:
            raise RecordingSourceObjectStorageError(
                "reconciliation_required",
                "artifact_source_object_storage_size_unresolved",
            )
        return ObjectHead(size_bytes=size_bytes)

    async def iter_object(self, object_key: str) -> AsyncIterator[bytes]:
        """Stream one object's bytes; the caller owns hashing and placement."""

        canonical_path, url = self._request_target(object_key)
        headers = self._headers("GET", canonical_path)
        try:
            async with self._open_client() as client:
                async with client.stream("GET", url, headers=headers) as response:
                    if response.status_code >= 400:
                        await response.aread()
                        raise _classify_status(response.status_code)
                    async for chunk in response.aiter_bytes(_DOWNLOAD_CHUNK_BYTES):
                        yield chunk
        except httpx.HTTPError as exc:
            raise RecordingSourceObjectStorageError(
                "retryable",
                "artifact_source_object_storage_temporarily_unavailable",
            ) from exc

    async def delete_object(self, object_key: str) -> None:
        canonical_path, url = self._request_target(object_key)
        headers = self._headers("DELETE", canonical_path)
        try:
            async with self._open_client() as client:
                response = await client.request("DELETE", url, headers=headers)
        except httpx.HTTPError as exc:
            raise RecordingSourceObjectStorageError(
                "retryable",
                "artifact_source_cleanup_temporarily_unavailable",
            ) from exc
        if response.status_code == 404:
            # Already gone is the intended end state of a cleanup.
            return
        if response.status_code >= 400:
            failure = _classify_status(response.status_code)
            if failure.reason_code == (
                "artifact_source_object_storage_not_authorized"
            ):
                raise RecordingSourceObjectStorageError(
                    "rejected", "artifact_source_cleanup_not_authorized"
                )
            if failure.outcome == "retryable":
                raise RecordingSourceObjectStorageError(
                    "retryable", "artifact_source_cleanup_temporarily_unavailable"
                )
            raise failure

    async def put_object(
        self,
        object_key: str,
        *,
        source_path: Path,
        content_type: str,
    ) -> StoredObject:

        digest, size = _hash_local_file(source_path)
        if size < 1:
            raise RecordingSourceObjectStorageError(
                "rejected", "recording_media_object_storage_body_empty"
            )
        canonical_path, url = self._request_target(object_key)
        headers = sigv4_headers(
            settings=self._settings,
            method="PUT",
            canonical_path=canonical_path,
            host=self._host,
            now=datetime.now(UTC),
            payload_sha256=digest,
        )
        headers["Content-Length"] = str(size)
        headers["Content-Type"] = content_type
        try:
            async with self._open_client() as client:
                response = await client.request(
                    "PUT",
                    url,
                    headers=headers,
                    content=_file_chunks(source_path),
                )
        except httpx.HTTPError as exc:
            raise RecordingSourceObjectStorageError(
                "retryable",
                "recording_media_object_storage_temporarily_unavailable",
            ) from exc
        if response.status_code >= 400:
            raise _classify_status(response.status_code)
        return StoredObject(object_key=object_key, sha256=digest, byte_count=size)

    async def get_object_bytes(
        self,
        object_key: str,
        *,
        byte_range: tuple[int, int] | None = None,
    ) -> ObjectBody:
        """Read one object whole, or one closed byte range of it."""

        canonical_path, url = self._request_target(object_key)
        headers = self._headers("GET", canonical_path)
        if byte_range is not None:
            headers["Range"] = f"bytes={byte_range[0]}-{byte_range[1]}"
        try:
            async with self._open_client() as client:
                response = await client.request("GET", url, headers=headers)
        except httpx.HTTPError as exc:
            raise RecordingSourceObjectStorageError(
                "retryable",
                "recording_media_object_storage_temporarily_unavailable",
            ) from exc
        if response.status_code >= 400:
            raise _classify_status(response.status_code)
        content = response.content
        if byte_range is None:
            return ObjectBody(
                content=content,
                total_byte_count=len(content),
                range_start=None,
                range_end_inclusive=None,
            )
        total = _total_from_content_range(response.headers.get("content-range"))
        if total is None or response.status_code != 206:
            raise RecordingSourceObjectStorageError(
                "reconciliation_required",
                "recording_media_object_storage_range_unresolved",
            )
        return ObjectBody(
            content=content,
            total_byte_count=total,
            range_start=byte_range[0],
            range_end_inclusive=byte_range[1],
        )

    async def list_prefix(self, prefix: str) -> tuple[ListedObject, ...]:
        """Every object whose key starts with ``prefix``, following pages."""

        canonical_path = _canonical_bucket_path(self._base_path, self._settings.bucket)
        url = f"{self._scheme}://{self._host}{canonical_path}"
        listed: list[ListedObject] = []
        continuation: str | None = None
        for _ in range(_LIST_PAGE_LIMIT):
            query_pairs = [
                ("continuation-token", continuation) if continuation else None,
                ("list-type", "2"),
                ("max-keys", str(_LIST_PAGE_KEYS)),
                ("prefix", prefix),
            ]
            pairs = sorted(pair for pair in query_pairs if pair is not None)
            canonical_query = "&".join(
                f"{quote(name, safe='')}={quote(value, safe='')}"
                for name, value in pairs
            )
            headers = sigv4_headers_with_query(
                settings=self._settings,
                method="GET",
                canonical_path=canonical_path,
                canonical_query=canonical_query,
                host=self._host,
                now=datetime.now(UTC),
            )
            try:
                async with self._open_client() as client:
                    response = await client.request(
                        "GET", f"{url}?{canonical_query}", headers=headers
                    )
            except httpx.HTTPError as exc:
                raise RecordingSourceObjectStorageError(
                    "retryable",
                    "recording_media_object_storage_temporarily_unavailable",
                ) from exc
            if response.status_code >= 400:
                raise _classify_status(response.status_code)
            page, continuation = _parse_listing(response.text)
            listed.extend(page)
            if continuation is None:
                return tuple(listed)
        raise RecordingSourceObjectStorageError(
            "reconciliation_required",
            "recording_media_object_storage_listing_unbounded",
        )


def _total_from_content_range(value: str | None) -> int | None:
    if value is None:
        return None
    _, _, total = str(value).strip().partition("/")
    try:
        parsed = int(total)
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


def _parse_listing(payload: str) -> tuple[tuple[ListedObject, ...], str | None]:
    """Read one ListObjectsV2 page: its contents and its continuation token."""

    try:
        root = ElementTree.fromstring(payload)
    except ElementTree.ParseError as exc:
        raise RecordingSourceObjectStorageError(
            "reconciliation_required",
            "recording_media_object_storage_listing_unreadable",
        ) from exc
    listed: list[ListedObject] = []
    for entry in root.findall(f"{_S3_LIST_NAMESPACE}Contents"):
        key_node = entry.find(f"{_S3_LIST_NAMESPACE}Key")
        size_node = entry.find(f"{_S3_LIST_NAMESPACE}Size")
        if key_node is None or key_node.text is None or size_node is None:
            raise RecordingSourceObjectStorageError(
                "reconciliation_required",
                "recording_media_object_storage_listing_unreadable",
            )
        try:
            size_bytes = int(str(size_node.text).strip())
        except (TypeError, ValueError) as exc:
            raise RecordingSourceObjectStorageError(
                "reconciliation_required",
                "recording_media_object_storage_listing_unreadable",
            ) from exc
        listed.append(ListedObject(object_key=key_node.text, size_bytes=size_bytes))
    truncated = root.find(f"{_S3_LIST_NAMESPACE}IsTruncated")
    token = root.find(f"{_S3_LIST_NAMESPACE}NextContinuationToken")
    is_truncated = (
        truncated is not None
        and str(truncated.text or "").strip().lower() == "true"
    )
    if is_truncated and token is not None and token.text:
        return tuple(listed), token.text
    return tuple(listed), None


__all__ = [
    "ListedObject",
    "ObjectBody",
    "ObjectHead",
    "StoredObject",
    "RecordingSourceObjectStorageClient",
    "RecordingSourceObjectStorageError",
    "RecordingSourceS3Settings",
    "settings_from_config",
    "sigv4_headers",
    "sigv4_headers_with_query",
]
