from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import json
import logging
import re
from typing import Any, Optional

import httpx
from jose import jwt

from ..config import settings


logger = logging.getLogger(__name__)

PROVIDER_NAME = "livekit"
_REQUEST_TIMEOUT_SECONDS = 10.0
_ADMIN_TOKEN_TTL_MINUTES = 5


@dataclass(frozen=True, slots=True)
class LiveKitRoomTransportResult:
    provider_room_id: str
    provider_room_name: str
    provider_status: str
    reused: bool = False


@dataclass(frozen=True, slots=True)
class LiveKitRoomShutdownResult:
    provider_room_name: str
    provider_status: str
    already_closed: bool = False


@dataclass(frozen=True, slots=True)
class LiveKitRecordingCommandResult:
    provider_reference_id: str
    provider_status: str
    reused: bool = False


class LiveKitConfigError(RuntimeError):
    """Raised when LiveKit transport configuration is missing or invalid."""


class LiveKitRESTError(RuntimeError):
    """Raised when the LiveKit REST transport request fails closed."""

    def __init__(
        self,
        reason_code: str,
        *,
        status_code: int | None = None,
        failure_class: str | None = None,
    ) -> None:
        super().__init__(reason_code)
        self.reason_code = reason_code
        self.status_code = status_code
        self.failure_class = failure_class


def _normalize_text(value: Any) -> str:
    return str(value or "").strip()


def _provider_config() -> tuple[str, str, str]:
    api_key = _normalize_text(settings.livekit_api_key)
    api_secret = _normalize_text(settings.livekit_api_secret)
    api_url = _normalize_text(settings.livekit_api_url).rstrip("/")
    if not api_key or not api_secret or not api_url:
        raise LiveKitConfigError("livekit_config_missing")
    if not api_url.startswith("https://"):
        raise LiveKitConfigError("livekit_config_invalid")
    return api_key, api_secret, api_url


def _admin_token(
    *,
    room_name: str,
    can_create_room: bool = False,
    can_record_room: bool = False,
) -> str:
    api_key, api_secret, _api_url = _provider_config()
    now = datetime.now(UTC)
    expires_at = now + timedelta(minutes=_ADMIN_TOKEN_TTL_MINUTES)
    payload = {
        "iss": api_key,
        "sub": "aveli-provider-room-lifecycle",
        "nbf": int((now - timedelta(seconds=5)).timestamp()),
        "exp": int(expires_at.timestamp()),
        "video": {
            "room": room_name,
            "roomAdmin": True,
            "roomCreate": bool(can_create_room),
            "roomRecord": bool(can_record_room),
        },
    }
    return jwt.encode(payload, api_secret, algorithm="HS256")


def _room_endpoint(api_url: str, method: str) -> str:
    return f"{api_url}/twirp/livekit.RoomService/{method}"


def _egress_endpoint(api_url: str, method: str) -> str:
    return f"{api_url}/twirp/livekit.Egress/{method}"


def _status_text(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        return ""
    if not isinstance(payload, dict):
        return ""
    return _normalize_text(payload.get("code")) or _normalize_text(
        payload.get("msg")
    )


def _is_provider_already_exists(response: httpx.Response) -> bool:
    provider_status = _status_text(response).lower()
    return response.status_code == 409 or provider_status in {
        "already_exists",
        "room_already_exists",
    }


def _is_provider_not_found(response: httpx.Response) -> bool:
    provider_status = _status_text(response).lower()
    return response.status_code == 404 or provider_status in {
        "not_found",
        "room_not_found",
    }


def _safe_room_metadata(metadata: Optional[dict[str, Any]]) -> str | None:
    if not metadata:
        return None
    return json.dumps(metadata, sort_keys=True, separators=(",", ":"))


def _safe_recording_filepath(room_name: str) -> str:
    normalized = re.sub(r"[^a-zA-Z0-9_.:-]+", "-", room_name).strip("-")
    if not normalized:
        normalized = "classroom-live"
    observed_at = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    return f"live-recordings/{normalized}/{observed_at}.mp4"


def _recording_upload_target() -> dict[str, Any] | None:
    """The ``S3Upload`` block for the egress request, or ``None`` when unset.

    Field names are the ``livekit.S3Upload`` message members (access_key,
    secret, region, endpoint, bucket, force_path_style) rendered in the
    protobuf-JSON lowerCamelCase form this payload already uses elsewhere.
    ``filepath`` keeps its role as the object key inside the bucket.
    """

    if not settings.recording_source_uses_object_storage:
        return None
    bucket = settings.recording_source_s3_bucket.strip()
    endpoint = settings.recording_source_s3_endpoint_url.strip()
    region = settings.recording_source_s3_region.strip()
    access_key = settings.recording_source_s3_access_key_id.strip()
    secret = settings.recording_source_s3_secret_access_key.strip()
    if not all((bucket, endpoint, region, access_key, secret)):
        raise LiveKitConfigError("livekit_recording_upload_target_incomplete")
    return {
        "accessKey": access_key,
        "secret": secret,
        "region": region,
        "endpoint": endpoint,
        "bucket": bucket,
        "forcePathStyle": True,
    }


def _emit_transport_event(
    *,
    event_type: str,
    result: str,
    reason_code: str | None = None,
) -> None:
    logger.info(
        "livekit_room_transport_%s",
        event_type,
        extra={
            "livekit_room_transport": {
                "event_type": event_type,
                "result": result,
                "provider_name": PROVIDER_NAME,
                "reason_code": reason_code,
                "provider_room_identifier_logged": False,
                "provider_secret_logged": False,
                "product_truth_mutation": False,
                "classroom_mutation": False,
                "live_mutation": False,
                "recording_mutation": False,
                "replay_mutation": False,
                "conversation_mutation": False,
                "notification_mutation": False,
            }
        },
    )


def _emit_recording_transport_event(
    *,
    event_type: str,
    result: str,
    reason_code: str | None = None,
) -> None:
    logger.info(
        "livekit_recording_transport_%s",
        event_type,
        extra={
            "livekit_recording_transport": {
                "event_type": event_type,
                "result": result,
                "provider_name": PROVIDER_NAME,
                "reason_code": reason_code,
                "provider_recording_identifier_logged": False,
                "provider_room_identifier_logged": False,
                "provider_secret_logged": False,
                "product_truth_mutation": False,
                "classroom_mutation": False,
                "live_mutation": False,
                "recording_artifact_mutation": False,
                "replay_mutation": False,
                "conversation_mutation": False,
                "notification_mutation": False,
            }
        },
    )


async def create_room(
    name: str,
    *,
    metadata: Optional[dict[str, Any]] = None,
    max_participants: Optional[int] = None,
    empty_timeout: int = 0,
) -> LiveKitRoomTransportResult:
    normalized_name = _normalize_text(name)
    if not normalized_name:
        raise LiveKitRESTError(
            "livekit_room_name_missing",
            failure_class="integrity_invalid",
        )
    try:
        _api_key, _api_secret, api_url = _provider_config()
        token = _admin_token(room_name=normalized_name, can_create_room=True)
    except LiveKitConfigError as exc:
        raise LiveKitRESTError(str(exc), failure_class="configuration") from exc

    payload: dict[str, Any] = {
        "name": normalized_name,
        "emptyTimeout": max(0, int(empty_timeout)),
    }
    encoded_metadata = _safe_room_metadata(metadata)
    if encoded_metadata is not None:
        payload["metadata"] = encoded_metadata
    if max_participants is not None:
        payload["maxParticipants"] = max(0, int(max_participants))

    _emit_transport_event(event_type="room_creation_requested", result="started")
    try:
        async with httpx.AsyncClient(timeout=_REQUEST_TIMEOUT_SECONDS) as client:
            response = await client.post(
                _room_endpoint(api_url, "CreateRoom"),
                headers={"Authorization": f"Bearer {token}"},
                json=payload,
            )
    except httpx.TimeoutException as exc:
        _emit_transport_event(
            event_type="provider_failure",
            result="failed_closed",
            reason_code="livekit_provider_timeout",
        )
        raise LiveKitRESTError(
            "livekit_provider_timeout",
            failure_class="timeout",
        ) from exc
    except httpx.HTTPError as exc:
        _emit_transport_event(
            event_type="provider_failure",
            result="failed_closed",
            reason_code="livekit_provider_unavailable",
        )
        raise LiveKitRESTError(
            "livekit_provider_unavailable",
            failure_class="network",
        ) from exc

    if _is_provider_already_exists(response):
        _emit_transport_event(event_type="room_created", result="reused")
        return LiveKitRoomTransportResult(
            provider_room_id=normalized_name,
            provider_room_name=normalized_name,
            provider_status="already_exists",
            reused=True,
        )
    if response.status_code >= 400:
        _emit_transport_event(
            event_type="provider_failure",
            result="failed_closed",
            reason_code="livekit_provider_room_create_failed",
        )
        raise LiveKitRESTError(
            "livekit_provider_room_create_failed",
            status_code=response.status_code,
            failure_class="provider_response",
        )

    try:
        body = response.json()
    except ValueError as exc:
        _emit_transport_event(
            event_type="provider_failure",
            result="failed_closed",
            reason_code="livekit_provider_room_create_invalid_response",
        )
        raise LiveKitRESTError(
            "livekit_provider_room_create_invalid_response",
            failure_class="operator_review",
        ) from exc
    if not isinstance(body, dict):
        raise LiveKitRESTError(
            "livekit_provider_room_create_invalid_response",
            failure_class="operator_review",
        )

    provider_room_id = _normalize_text(body.get("sid")) or normalized_name
    provider_room_name = _normalize_text(body.get("name")) or normalized_name
    _emit_transport_event(event_type="room_created", result="accepted")
    return LiveKitRoomTransportResult(
        provider_room_id=provider_room_id,
        provider_room_name=provider_room_name,
        provider_status="created",
    )


async def end_room(
    name: str,
    *,
    reason: Optional[str] = None,
) -> LiveKitRoomShutdownResult:
    normalized_name = _normalize_text(name)
    if not normalized_name:
        raise LiveKitRESTError(
            "livekit_room_name_missing",
            failure_class="integrity_invalid",
        )
    try:
        _api_key, _api_secret, api_url = _provider_config()
        token = _admin_token(room_name=normalized_name, can_create_room=True)
    except LiveKitConfigError as exc:
        raise LiveKitRESTError(str(exc), failure_class="configuration") from exc

    del reason
    _emit_transport_event(event_type="room_shutdown_requested", result="started")
    try:
        async with httpx.AsyncClient(timeout=_REQUEST_TIMEOUT_SECONDS) as client:
            response = await client.post(
                _room_endpoint(api_url, "DeleteRoom"),
                headers={"Authorization": f"Bearer {token}"},
                json={"room": normalized_name},
            )
    except httpx.TimeoutException as exc:
        _emit_transport_event(
            event_type="provider_failure",
            result="failed_closed",
            reason_code="livekit_provider_timeout",
        )
        raise LiveKitRESTError(
            "livekit_provider_timeout",
            failure_class="timeout",
        ) from exc
    except httpx.HTTPError as exc:
        _emit_transport_event(
            event_type="provider_failure",
            result="failed_closed",
            reason_code="livekit_provider_unavailable",
        )
        raise LiveKitRESTError(
            "livekit_provider_unavailable",
            failure_class="network",
        ) from exc

    if _is_provider_not_found(response):
        _emit_transport_event(event_type="room_shutdown_completed", result="reused")
        return LiveKitRoomShutdownResult(
            provider_room_name=normalized_name,
            provider_status="not_found",
            already_closed=True,
        )
    if response.status_code >= 400:
        _emit_transport_event(
            event_type="provider_failure",
            result="failed_closed",
            reason_code="livekit_provider_room_shutdown_failed",
        )
        raise LiveKitRESTError(
            "livekit_provider_room_shutdown_failed",
            status_code=response.status_code,
            failure_class="provider_response",
        )

    _emit_transport_event(event_type="room_shutdown_completed", result="accepted")
    return LiveKitRoomShutdownResult(
        provider_room_name=normalized_name,
        provider_status="ended",
    )


async def list_participant_identities(name: str) -> list[str]:
    normalized_name = _normalize_text(name)
    if not normalized_name:
        raise LiveKitRESTError(
            "livekit_room_name_missing",
            failure_class="integrity_invalid",
        )
    try:
        _api_key, _api_secret, api_url = _provider_config()
        token = _admin_token(room_name=normalized_name)
    except LiveKitConfigError as exc:
        raise LiveKitRESTError(str(exc), failure_class="configuration") from exc

    _emit_transport_event(
        event_type="participant_evidence_requested",
        result="started",
    )
    try:
        async with httpx.AsyncClient(timeout=_REQUEST_TIMEOUT_SECONDS) as client:
            response = await client.post(
                _room_endpoint(api_url, "ListParticipants"),
                headers={"Authorization": f"Bearer {token}"},
                json={"room": normalized_name},
            )
    except httpx.TimeoutException as exc:
        _emit_transport_event(
            event_type="provider_failure",
            result="failed_closed",
            reason_code="livekit_provider_timeout",
        )
        raise LiveKitRESTError(
            "livekit_provider_timeout",
            failure_class="timeout",
        ) from exc
    except httpx.HTTPError as exc:
        _emit_transport_event(
            event_type="provider_failure",
            result="failed_closed",
            reason_code="livekit_provider_unavailable",
        )
        raise LiveKitRESTError(
            "livekit_provider_unavailable",
            failure_class="network",
        ) from exc

    if _is_provider_not_found(response):
        _emit_transport_event(
            event_type="participant_evidence_read",
            result="room_not_found",
        )
        return []
    if response.status_code >= 400:
        _emit_transport_event(
            event_type="provider_failure",
            result="failed_closed",
            reason_code="livekit_provider_participant_read_failed",
        )
        raise LiveKitRESTError(
            "livekit_provider_participant_read_failed",
            status_code=response.status_code,
            failure_class="provider_response",
        )

    try:
        body = response.json()
    except ValueError as exc:
        _emit_transport_event(
            event_type="provider_failure",
            result="failed_closed",
            reason_code="livekit_provider_participant_read_invalid_response",
        )
        raise LiveKitRESTError(
            "livekit_provider_participant_read_invalid_response",
            failure_class="operator_review",
        ) from exc
    if not isinstance(body, dict):
        raise LiveKitRESTError(
            "livekit_provider_participant_read_invalid_response",
            failure_class="operator_review",
        )

    participants = body.get("participants")
    identities = [
        _normalize_text(entry.get("identity"))
        for entry in (participants if isinstance(participants, list) else [])
        if isinstance(entry, dict) and _normalize_text(entry.get("identity"))
    ]
    _emit_transport_event(
        event_type="participant_evidence_read",
        result="accepted",
    )
    return identities


async def start_recording(
    room_name: str,
    *,
    metadata: Optional[dict[str, Any]] = None,
    filepath: Optional[str] = None,
    layout: str = "speaker",
) -> LiveKitRecordingCommandResult:
    del metadata
    normalized_room_name = _normalize_text(room_name)
    if not normalized_room_name:
        raise LiveKitRESTError("livekit_room_name_missing")
    try:
        _api_key, _api_secret, api_url = _provider_config()
        token = _admin_token(
            room_name=normalized_room_name,
            can_create_room=False,
            can_record_room=True,
        )
        upload = _recording_upload_target()
    except LiveKitConfigError as exc:
        raise LiveKitRESTError(str(exc)) from exc

    file_output: dict[str, Any] = {
        "fileType": "MP4",
        "filepath": _normalize_text(filepath)
        or _safe_recording_filepath(normalized_room_name),
    }
    if upload is not None:
        file_output["s3"] = upload
    payload: dict[str, Any] = {
        "roomName": normalized_room_name,
        "layout": _normalize_text(layout) or "speaker",
        "fileOutputs": [file_output],
    }

    _emit_recording_transport_event(
        event_type="recording_start_requested",
        result="started",
    )
    try:
        async with httpx.AsyncClient(timeout=_REQUEST_TIMEOUT_SECONDS) as client:
            response = await client.post(
                _egress_endpoint(api_url, "StartRoomCompositeEgress"),
                headers={"Authorization": f"Bearer {token}"},
                json=payload,
            )
    except httpx.HTTPError as exc:
        _emit_recording_transport_event(
            event_type="provider_failure",
            result="failed_closed",
            reason_code="livekit_provider_unavailable",
        )
        raise LiveKitRESTError("livekit_provider_unavailable") from exc

    if response.status_code >= 400:
        _emit_recording_transport_event(
            event_type="provider_failure",
            result="failed_closed",
            reason_code="livekit_provider_recording_start_failed",
        )
        raise LiveKitRESTError("livekit_provider_recording_start_failed")

    try:
        body = response.json()
    except ValueError as exc:
        _emit_recording_transport_event(
            event_type="provider_failure",
            result="failed_closed",
            reason_code="livekit_provider_recording_start_invalid_response",
        )
        raise LiveKitRESTError(
            "livekit_provider_recording_start_invalid_response"
        ) from exc
    if not isinstance(body, dict):
        raise LiveKitRESTError("livekit_provider_recording_start_invalid_response")

    provider_reference_id = (
        _normalize_text(body.get("egressId"))
        or _normalize_text(body.get("egress_id"))
        or _normalize_text(body.get("egressID"))
    )
    if not provider_reference_id:
        _emit_recording_transport_event(
            event_type="provider_failure",
            result="failed_closed",
            reason_code="livekit_provider_recording_start_missing_reference",
        )
        raise LiveKitRESTError("livekit_provider_recording_start_missing_reference")

    _emit_recording_transport_event(
        event_type="provider_recording_started",
        result="accepted",
    )
    return LiveKitRecordingCommandResult(
        provider_reference_id=provider_reference_id,
        provider_status=_normalize_text(body.get("status")) or "started",
    )


async def stop_recording(
    room_name: str,
    *,
    provider_reference_id: str,
    metadata: Optional[dict[str, Any]] = None,
) -> LiveKitRecordingCommandResult:
    del metadata
    normalized_room_name = _normalize_text(room_name)
    normalized_reference = _normalize_text(provider_reference_id)
    if not normalized_room_name:
        raise LiveKitRESTError("livekit_room_name_missing")
    if not normalized_reference:
        raise LiveKitRESTError("livekit_recording_reference_missing")
    try:
        _api_key, _api_secret, api_url = _provider_config()
        token = _admin_token(
            room_name=normalized_room_name,
            can_create_room=False,
            can_record_room=True,
        )
    except LiveKitConfigError as exc:
        raise LiveKitRESTError(str(exc)) from exc

    payload: dict[str, Any] = {"egressId": normalized_reference}

    _emit_recording_transport_event(
        event_type="recording_stop_requested",
        result="started",
    )
    try:
        async with httpx.AsyncClient(timeout=_REQUEST_TIMEOUT_SECONDS) as client:
            response = await client.post(
                _egress_endpoint(api_url, "StopEgress"),
                headers={"Authorization": f"Bearer {token}"},
                json=payload,
            )
    except httpx.HTTPError as exc:
        _emit_recording_transport_event(
            event_type="provider_failure",
            result="failed_closed",
            reason_code="livekit_provider_unavailable",
        )
        raise LiveKitRESTError("livekit_provider_unavailable") from exc

    if _is_provider_not_found(response):
        _emit_recording_transport_event(
            event_type="provider_recording_stopped",
            result="reused",
        )
        return LiveKitRecordingCommandResult(
            provider_reference_id=normalized_reference,
            provider_status="not_found",
            reused=True,
        )
    if response.status_code >= 400:
        _emit_recording_transport_event(
            event_type="provider_failure",
            result="failed_closed",
            reason_code="livekit_provider_recording_stop_failed",
        )
        raise LiveKitRESTError("livekit_provider_recording_stop_failed")

    try:
        body = response.json()
    except ValueError:
        body = {}
    if not isinstance(body, dict):
        body = {}

    _emit_recording_transport_event(
        event_type="provider_recording_stopped",
        result="accepted",
    )
    return LiveKitRecordingCommandResult(
        provider_reference_id=(
            _normalize_text(body.get("egressId"))
            or _normalize_text(body.get("egress_id"))
            or _normalize_text(body.get("egressID"))
            or normalized_reference
        ),
        provider_status=_normalize_text(body.get("status")) or "stopped",
    )
