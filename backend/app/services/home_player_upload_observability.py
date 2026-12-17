from __future__ import annotations

import hashlib
import logging
from collections.abc import Mapping
from datetime import datetime
from typing import Any
from urllib.parse import urlparse


logger = logging.getLogger(__name__)

EVENT_PROTOCOL_SELECTED = "home_player_upload_protocol_selected"
EVENT_UPLOAD_SESSION_CREATED = "home_player_upload_session_created"
EVENT_TUS_TRANSPORT_ISSUED = "home_player_tus_transport_issued"
EVENT_FINALIZE_REQUESTED = "home_player_finalize_requested"
EVENT_STORAGE_VERIFICATION_PASSED = "home_player_storage_verification_passed"
EVENT_STORAGE_VERIFICATION_FAILED = "home_player_storage_verification_failed"
EVENT_ASSET_MARKED_UPLOADED = "home_player_asset_marked_uploaded"
EVENT_SESSION_FINALIZED = "home_player_session_finalized"
EVENT_DUPLICATE_FINALIZE = "home_player_duplicate_finalize"
EVENT_EXPIRED_TRANSPORT = "home_player_expired_transport"
EVENT_ABANDONED_DIRECT_STORAGE_SESSION_COUNT = (
    "home_player_abandoned_direct_storage_session_count"
)

PLANE_TRANSPORT = "transport"
PLANE_STORAGE_VERIFICATION = "storage_verification"
PLANE_MEDIA_ASSET_UPLOAD = "media_asset_upload"
PLANE_PROCESSING_READINESS = "processing_readiness"

FAILURE_STORAGE_OBJECT_MISSING = "storage_object_missing"
FAILURE_STORAGE_UNVERIFIED = "storage_unverified"
FAILURE_STORAGE_SIZE_MISMATCH = "storage_size_mismatch"
FAILURE_STORAGE_CONTENT_TYPE_MISMATCH = "storage_content_type_mismatch"
FAILURE_STORAGE_TARGET_MISSING = "storage_target_missing"
FAILURE_SESSION_EXPIRED = "session_expired"
FAILURE_TRANSPORT_EXPIRED = "transport_expired"
FAILURE_UNKNOWN = "unknown"

_ALLOWED_PLANES = frozenset(
    {
        PLANE_TRANSPORT,
        PLANE_STORAGE_VERIFICATION,
        PLANE_MEDIA_ASSET_UPLOAD,
        PLANE_PROCESSING_READINESS,
    }
)
_FORBIDDEN_KEY_FRAGMENTS = (
    "authorization",
    "header",
    "object_path",
    "path",
    "secret",
    "service_role",
    "signed_url",
    "signature",
    "token",
    "url",
)
_ALLOWED_KEYS_WITH_FORBIDDEN_FRAGMENTS = frozenset(
    {
        "failure_kind",
        "transport_expires_at",
    }
)


def storage_target_sha256(*, bucket: str | None, object_path: str | None) -> str | None:
    normalized_bucket = str(bucket or "").strip()
    normalized_object = str(object_path or "").strip().lstrip("/")
    if not normalized_bucket or not normalized_object:
        return None
    raw = f"{normalized_bucket}/{normalized_object}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def endpoint_host(endpoint: str | None) -> str | None:
    raw = str(endpoint or "").strip()
    if not raw:
        return None
    parsed = urlparse(raw)
    return parsed.netloc or None


def classify_storage_verification_error(error: BaseException) -> str:
    message = str(error).lower()
    if "target is missing" in message:
        return FAILURE_STORAGE_TARGET_MISSING
    if "object is missing" in message or "source object is missing" in message:
        return FAILURE_STORAGE_OBJECT_MISSING
    if "size is invalid" in message:
        return FAILURE_STORAGE_SIZE_MISMATCH
    if "content type is invalid" in message:
        return FAILURE_STORAGE_CONTENT_TYPE_MISMATCH
    if "cannot be verified" in message:
        return FAILURE_STORAGE_UNVERIFIED
    return FAILURE_UNKNOWN


def log_event(
    event_name: str,
    *,
    plane: str,
    result: str,
    level: int = logging.INFO,
    fields: Mapping[str, Any] | None = None,
) -> None:
    normalized_event = str(event_name).strip()
    normalized_plane = str(plane).strip()
    if normalized_plane not in _ALLOWED_PLANES:
        raise ValueError("unsupported Home Player upload telemetry plane")
    payload: dict[str, Any] = {
        "event": normalized_event,
        "plane": normalized_plane,
        "result": str(result).strip(),
    }
    payload.update(_safe_fields(fields or {}))
    logger.log(
        level,
        "HOME_PLAYER_UPLOAD_OBSERVABILITY",
        extra={"home_player_upload": payload},
    )


def _safe_fields(fields: Mapping[str, Any]) -> dict[str, Any]:
    safe: dict[str, Any] = {}
    for raw_key, raw_value in fields.items():
        key = str(raw_key).strip()
        if not key:
            continue
        lowered = key.lower()
        if (
            key not in _ALLOWED_KEYS_WITH_FORBIDDEN_FRAGMENTS
            and any(fragment in lowered for fragment in _FORBIDDEN_KEY_FRAGMENTS)
        ):
            continue
        value = _safe_value(raw_value)
        if value is not None:
            safe[key] = value
    return safe


def _safe_value(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, bool | int | float):
        return value
    if isinstance(value, str):
        normalized = value.strip()
        return normalized or None
    if isinstance(value, Mapping):
        nested = _safe_fields(value)
        return nested or None
    if isinstance(value, list | tuple | set | frozenset):
        safe_values = [_safe_value(item) for item in value]
        filtered = [item for item in safe_values if item is not None]
        return filtered or None
    return str(value)
