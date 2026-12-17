from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from jose import JWTError, jwt

from ..auth import decode_jwt, is_token_expired
from ..config import settings

HLS_PLAYLIST_TOKEN_TYPE = "hls_playlist"
HLS_SEGMENT_TOKEN_TYPE = "hls_segment"
HLS_PLAYBACK_TOKEN_TTL_SECONDS = 5 * 60


class HlsPlaybackTokenError(Exception):
    def __init__(self, detail: str = "Invalid HLS playback token") -> None:
        super().__init__(detail)
        self.detail = detail


@dataclass(frozen=True, slots=True)
class HlsPlaylistGrant:
    media_asset_id: str
    user_id: str
    lesson_id: str
    session_id: str
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class HlsSegmentGrant:
    media_asset_id: str
    user_id: str
    lesson_id: str
    session_id: str
    segment_name: str
    expires_at: datetime


def new_hls_session_id() -> str:
    return uuid4().hex


def hls_token_expires_at(*, now: datetime | None = None) -> datetime:
    current = now or datetime.now(timezone.utc)
    return current + timedelta(seconds=HLS_PLAYBACK_TOKEN_TTL_SECONDS)


def _required_text(payload: dict[str, Any], key: str) -> str:
    value = str(payload.get(key) or "").strip()
    if not value:
        raise HlsPlaybackTokenError()
    return value


def _payload_exp_datetime(payload: dict[str, Any]) -> datetime:
    exp = payload.get("exp")
    if isinstance(exp, (int, float)):
        return datetime.fromtimestamp(exp, tz=timezone.utc)
    if isinstance(exp, datetime):
        return exp if exp.tzinfo else exp.replace(tzinfo=timezone.utc)
    if isinstance(exp, str):
        try:
            parsed = datetime.fromisoformat(exp)
        except ValueError as exc:
            raise HlsPlaybackTokenError() from exc
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    raise HlsPlaybackTokenError()


def _decode_token(token: str) -> dict[str, Any]:
    try:
        return decode_jwt(token)
    except JWTError as exc:
        raise HlsPlaybackTokenError() from exc


def _encode(payload: dict[str, Any]) -> str:
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def create_hls_playlist_token(
    *,
    media_asset_id: str,
    user_id: str,
    lesson_id: str,
    session_id: str,
    expires_at: datetime,
) -> str:
    payload = {
        "token_type": HLS_PLAYLIST_TOKEN_TYPE,
        "media_asset_id": str(media_asset_id or "").strip(),
        "user_id": str(user_id or "").strip(),
        "lesson_id": str(lesson_id or "").strip(),
        "sid": str(session_id or "").strip(),
        "exp": expires_at,
    }
    for key in ("media_asset_id", "user_id", "lesson_id", "sid"):
        _required_text(payload, key)
    _payload_exp_datetime(payload)
    return _encode(payload)


def create_hls_segment_token(
    *,
    media_asset_id: str,
    user_id: str,
    lesson_id: str,
    session_id: str,
    segment_name: str,
    expires_at: datetime,
) -> str:
    payload = {
        "token_type": HLS_SEGMENT_TOKEN_TYPE,
        "media_asset_id": str(media_asset_id or "").strip(),
        "user_id": str(user_id or "").strip(),
        "lesson_id": str(lesson_id or "").strip(),
        "sid": str(session_id or "").strip(),
        "segment_name": str(segment_name or "").strip(),
        "exp": expires_at,
    }
    for key in ("media_asset_id", "user_id", "lesson_id", "sid", "segment_name"):
        _required_text(payload, key)
    _payload_exp_datetime(payload)
    return _encode(payload)


def validate_hls_playlist_token(
    *,
    media_asset_id: str,
    token: str,
    now: datetime | None = None,
) -> HlsPlaylistGrant:
    current = now or datetime.now(timezone.utc)
    payload = _decode_token(token)
    if payload.get("token_type") != HLS_PLAYLIST_TOKEN_TYPE:
        raise HlsPlaybackTokenError()
    expires_at = _payload_exp_datetime(payload)
    if is_token_expired(payload, now=current):
        raise HlsPlaybackTokenError("Expired HLS playlist token")
    token_media_asset_id = _required_text(payload, "media_asset_id")
    if token_media_asset_id != str(media_asset_id or "").strip():
        raise HlsPlaybackTokenError()
    return HlsPlaylistGrant(
        media_asset_id=token_media_asset_id,
        user_id=_required_text(payload, "user_id"),
        lesson_id=_required_text(payload, "lesson_id"),
        session_id=_required_text(payload, "sid"),
        expires_at=expires_at,
    )


def validate_hls_segment_token(
    *,
    media_asset_id: str,
    segment_name: str,
    token: str,
    now: datetime | None = None,
) -> HlsSegmentGrant:
    current = now or datetime.now(timezone.utc)
    payload = _decode_token(token)
    if payload.get("token_type") != HLS_SEGMENT_TOKEN_TYPE:
        raise HlsPlaybackTokenError()
    expires_at = _payload_exp_datetime(payload)
    if is_token_expired(payload, now=current):
        raise HlsPlaybackTokenError("Expired HLS segment token")
    token_media_asset_id = _required_text(payload, "media_asset_id")
    token_segment_name = _required_text(payload, "segment_name")
    if (
        token_media_asset_id != str(media_asset_id or "").strip()
        or token_segment_name != str(segment_name or "").strip()
    ):
        raise HlsPlaybackTokenError()
    return HlsSegmentGrant(
        media_asset_id=token_media_asset_id,
        user_id=_required_text(payload, "user_id"),
        lesson_id=_required_text(payload, "lesson_id"),
        session_id=_required_text(payload, "sid"),
        segment_name=token_segment_name,
        expires_at=expires_at,
    )


# CG.11.6-D AMENDMENT V §C.1 — the Replay playback type. Scoped to one Replay
# and one subject (AMENDMENT IV condition 2), sharing the module's five-minute
# TTL (condition 1). The payload deliberately omits any `segment_name`-style
# member naming: members stay addressed by the gate's own `?member=` reference
# (AMENDMENT V §B, condition 5). The two lesson types above are untouched.
REPLAY_PLAYBACK_TOKEN_TYPE = "replay_playback"


@dataclass(frozen=True, slots=True)
class ReplayPlaybackGrant:
    replay_id: str
    user_id: str
    expires_at: datetime


def create_replay_playback_token(
    *,
    replay_id: str,
    user_id: str,
    expires_at: datetime,
) -> str:
    payload = {
        "token_type": REPLAY_PLAYBACK_TOKEN_TYPE,
        "replay_id": str(replay_id or "").strip(),
        "user_id": str(user_id or "").strip(),
        "exp": expires_at,
    }
    for key in ("replay_id", "user_id"):
        _required_text(payload, key)
    _payload_exp_datetime(payload)
    return _encode(payload)


def validate_replay_playback_token(
    *,
    replay_id: str,
    token: str,
    now: datetime | None = None,
) -> ReplayPlaybackGrant:
    current = now or datetime.now(timezone.utc)
    payload = _decode_token(token)
    if payload.get("token_type") != REPLAY_PLAYBACK_TOKEN_TYPE:
        raise HlsPlaybackTokenError()
    expires_at = _payload_exp_datetime(payload)
    if is_token_expired(payload, now=current):
        raise HlsPlaybackTokenError("Expired replay playback token")
    token_replay_id = _required_text(payload, "replay_id")
    if token_replay_id != str(replay_id or "").strip():
        raise HlsPlaybackTokenError()
    return ReplayPlaybackGrant(
        replay_id=token_replay_id,
        user_id=_required_text(payload, "user_id"),
        expires_at=expires_at,
    )


REPLAY_MEMBER_TOKEN_TYPE = "replay_member"
REPLAY_MEMBER_TOKEN_TTL_SECONDS = 180 * 60


@dataclass(frozen=True, slots=True)
class ReplayMemberGrant:
    replay_id: str
    user_id: str
    member_reference: str
    expires_at: datetime


def replay_member_token_expires_at(*, now: datetime | None = None) -> datetime:
    current = now or datetime.now(timezone.utc)
    return current + timedelta(seconds=REPLAY_MEMBER_TOKEN_TTL_SECONDS)


def create_replay_member_token(
    *,
    replay_id: str,
    user_id: str,
    member_reference: str,
    expires_at: datetime,
) -> str:
    payload = {
        "token_type": REPLAY_MEMBER_TOKEN_TYPE,
        "replay_id": str(replay_id or "").strip(),
        "user_id": str(user_id or "").strip(),
        "member_reference": str(member_reference or "").strip(),
        "exp": expires_at,
    }
    for key in ("replay_id", "user_id", "member_reference"):
        _required_text(payload, key)
    _payload_exp_datetime(payload)
    return _encode(payload)


def validate_replay_member_token(
    *,
    replay_id: str,
    member_reference: str,
    token: str,
    now: datetime | None = None,
) -> ReplayMemberGrant:
    current = now or datetime.now(timezone.utc)
    payload = _decode_token(token)
    if payload.get("token_type") != REPLAY_MEMBER_TOKEN_TYPE:
        raise HlsPlaybackTokenError()
    expires_at = _payload_exp_datetime(payload)
    if is_token_expired(payload, now=current):
        raise HlsPlaybackTokenError("Expired replay member token")
    token_replay_id = _required_text(payload, "replay_id")
    token_member_reference = _required_text(payload, "member_reference")
    if (
        token_replay_id != str(replay_id or "").strip()
        or token_member_reference != str(member_reference or "").strip()
    ):
        raise HlsPlaybackTokenError()
    return ReplayMemberGrant(
        replay_id=token_replay_id,
        user_id=_required_text(payload, "user_id"),
        member_reference=token_member_reference,
        expires_at=expires_at,
    )
