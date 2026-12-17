from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any, Literal, Optional
from uuid import UUID

from jose import jwt

from ..config import settings


class LiveKitTokenConfigError(RuntimeError):
    """Raised when LiveKit token configuration is missing or invalid."""


class LiveKitTokenBuildError(RuntimeError):
    """Raised when adapter-only LiveKit token construction fails."""


def _normalize_text(value: Any) -> str:
    return str(value or "").strip()


def _provider_config() -> tuple[str, str, str]:
    api_key = _normalize_text(settings.livekit_api_key)
    api_secret = _normalize_text(settings.livekit_api_secret)
    ws_url = _normalize_text(settings.livekit_ws_url)
    if not api_key or not api_secret or not ws_url:
        raise LiveKitTokenConfigError("livekit_config_missing")
    if not ws_url.startswith("wss://"):
        raise LiveKitTokenConfigError("livekit_config_invalid")
    return api_key, api_secret, ws_url


def configured_ws_url() -> str:
    _api_key, _api_secret, ws_url = _provider_config()
    return ws_url


def token_expires_at(*, ttl_minutes: int = 10, now: datetime | None = None) -> datetime:
    current = now or datetime.now(UTC)
    return current + timedelta(minutes=max(1, min(int(ttl_minutes), 15)))


def build_token(
    *,
    seminar_id: UUID,
    session_id: Optional[UUID],
    user_id: UUID,
    identity: str,
    display_name: Optional[str],
    avatar_url: Optional[str],
    role: Literal["host", "participant"],
    room_name: str,
    can_create_room: bool = False,
    can_publish: bool = True,
    can_publish_data: Optional[bool] = None,
    can_subscribe: bool = True,
    ttl_minutes: int = 60,
    extra_metadata: Optional[dict[str, Any]] = None,
) -> str:
    del seminar_id, session_id, user_id, avatar_url
    api_key, api_secret, _ws_url = _provider_config()
    normalized_identity = _normalize_text(identity)
    normalized_room_name = _normalize_text(room_name)
    if not normalized_identity or not normalized_room_name:
        raise LiveKitTokenBuildError("livekit_token_identity_or_room_missing")
    expires_at = token_expires_at(ttl_minutes=ttl_minutes)
    video_grant = {
        "roomJoin": True,
        "room": normalized_room_name,
        "canPublish": bool(can_publish),
        "canPublishData": bool(can_publish_data)
        if can_publish_data is not None
        else bool(can_publish),
        "canSubscribe": bool(can_subscribe),
        "roomCreate": bool(can_create_room),
    }
    payload: dict[str, Any] = {
        "iss": api_key,
        "sub": normalized_identity,
        "exp": int(expires_at.timestamp()),
        "video": video_grant,
    }
    normalized_name = _normalize_text(display_name)
    if normalized_name:
        payload["name"] = normalized_name
    if extra_metadata:
        payload["metadata"] = extra_metadata
    if role == "host":
        video_grant["roomAdmin"] = False

    try:
        return jwt.encode(payload, api_secret, algorithm="HS256")
    except Exception as exc:  # pragma: no cover - jose failure is environment-specific
        raise LiveKitTokenBuildError("livekit_token_build_failed") from exc
