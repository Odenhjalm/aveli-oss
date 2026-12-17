from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
import hashlib
import logging
from typing import Any

from ..db import pool
from ..repositories import provider_evidence_interpreter as provider_evidence_repo
from ..repositories import provider_room_mappings as provider_room_mapping_repo
from . import classroom_provider_room_mapping_service as mapping_service
from . import livekit


logger = logging.getLogger(__name__)

PROVIDER_NAME = mapping_service.PROVIDER_NAME
_SUPPORTED_ACTIONS = frozenset({"start_recording", "stop_recording"})
_AUTHORITY_SOURCES = (
    "teacher_recording_control_authority",
    "provider_executable_authority",
    "provider_room_mapping_authority",
    "provider_evidence_substrate",
    "recording_artifact_authority",
    "replay_authority",
)


class ProviderRecordingCommandError(RuntimeError):
    pass


class ProviderRecordingCommandInvalidError(ProviderRecordingCommandError):
    pass


class ProviderRecordingCommandUnavailable(ProviderRecordingCommandError):
    pass


@dataclass(frozen=True, slots=True)
class ProviderRecordingCommandDecision:
    provider_name: str
    accepted: bool
    reason_code: str | None = None


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _normalize_text(value: Any) -> str:
    return str(value or "").strip()


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _safe_metadata(
    *,
    action: str,
    result: str,
    classroom_id: str,
    gathering_id: str,
    mapping: mapping_service.ProviderRoomMapping,
    reason_code: str,
    provider_reference_id: str | None = None,
) -> dict[str, Any]:
    return {
        "provider_name": PROVIDER_NAME,
        "recording_command_action": action,
        "result": result,
        "reason_code": reason_code,
        "classroom_id": classroom_id,
        "gathering_id": gathering_id,
        "room_mapping_id": mapping.id,
        "backend_live_activity_key": mapping.backend_live_activity_key,
        "provider_reference_hash": _sha256(provider_reference_id)
        if provider_reference_id
        else None,
        "provider_room_identifier_logged": False,
        "provider_recording_identifier_logged": False,
        "provider_secret_logged": False,
        "provider_authority": False,
        "provider_owns_recording": False,
        "teacher_intent_authority": True,
        "recording_control_mutation": False,
        "recording_artifact_mutation": False,
        "recording_artifact_candidate_only": action == "stop_recording"
        and result in {"accepted", "reused"},
        "replay_mutation": False,
        "replay_publication": False,
        "media_mutation": False,
        "conversation_mutation": False,
        "course_material_mutation": False,
        "teacher_board_mutation": False,
        "notification_mutation": False,
        "frontend_mutation": False,
        "authority_sources": list(_AUTHORITY_SOURCES),
        "observed_at_runtime_utc": _utc_now().isoformat(),
    }


def _emit_recording_command_event(
    *,
    event_type: str,
    result: str,
    classroom_id: str | None = None,
    gathering_id: str | None = None,
    room_mapping_id: str | None = None,
    action: str | None = None,
    reason_code: str | None = None,
) -> None:
    logger.info(
        "classroom_provider_recording_command_%s",
        event_type,
        extra={
            "classroom_provider_recording_command": {
                "event_type": event_type,
                "result": result,
                "provider_name": PROVIDER_NAME,
                "classroom_id": classroom_id,
                "gathering_id": gathering_id,
                "room_mapping_id": room_mapping_id,
                "action": action,
                "reason_code": reason_code,
                "provider_room_identifier_logged": False,
                "provider_recording_identifier_logged": False,
                "provider_secret_logged": False,
                "provider_authority": False,
                "teacher_intent_authority": True,
                "recording_control_mutation": False,
                "recording_artifact_mutation": False,
                "replay_mutation": False,
                "replay_publication": False,
                "media_mutation": False,
                "frontend_mutation": False,
            }
        },
    )


def _validate_mapping(
    *,
    classroom_id: str,
    gathering_id: str,
    mapping: mapping_service.ProviderRoomMapping,
) -> tuple[str, str]:
    normalized_classroom_id = _normalize_text(classroom_id)
    normalized_gathering_id = _normalize_text(gathering_id)
    if not normalized_classroom_id or not normalized_gathering_id:
        raise ProviderRecordingCommandInvalidError(
            "provider_recording_command_identity_missing"
        )
    expected_activity_key = mapping_service.live_activity_key(
        classroom_id=normalized_classroom_id,
        gathering_id=normalized_gathering_id,
    )
    if mapping.provider_name != PROVIDER_NAME:
        raise ProviderRecordingCommandInvalidError(
            "provider_recording_command_provider_mismatch"
        )
    if mapping.classroom_id != normalized_classroom_id:
        raise ProviderRecordingCommandInvalidError(
            "provider_recording_command_classroom_mismatch"
        )
    if mapping.backend_live_activity_key != expected_activity_key:
        raise ProviderRecordingCommandInvalidError(
            "provider_recording_command_activity_mismatch"
        )
    if mapping.mapping_status != "active":
        raise ProviderRecordingCommandInvalidError(
            "provider_recording_command_mapping_inactive"
        )
    return normalized_classroom_id, normalized_gathering_id


async def _append_failure_evidence(
    *,
    action: str,
    classroom_id: str,
    gathering_id: str,
    mapping: mapping_service.ProviderRoomMapping,
    reason_code: str,
) -> str:
    metadata = _safe_metadata(
        action=action,
        result="failed_closed",
        classroom_id=classroom_id,
        gathering_id=gathering_id,
        mapping=mapping,
        reason_code=reason_code,
    )
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            failure = (
                await provider_room_mapping_repo.append_room_lifecycle_failure_evidence(
                    provider_name=PROVIDER_NAME,
                    failure_scope="recording",
                    failure_code=reason_code,
                    room_mapping_id=mapping.id,
                    evidence_metadata=metadata,
                    conn=conn,
                )
            )
            failure_id = str(failure["id"])
            await provider_room_mapping_repo.append_mapping_audit_event(
                provider_name=PROVIDER_NAME,
                room_mapping_id=mapping.id,
                audit_event_type="failure_state_changed",
                failure_evidence_id=failure_id,
                audit_metadata=metadata,
                conn=conn,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise
    return failure_id


async def _append_runtime_evidence(
    *,
    action: str,
    classroom_id: str,
    gathering_id: str,
    mapping: mapping_service.ProviderRoomMapping,
    provider_reference_id: str,
    result: str,
    provider_status: str,
) -> str:
    metadata = {
        **_safe_metadata(
            action=action,
            result=result,
            classroom_id=classroom_id,
            gathering_id=gathering_id,
            mapping=mapping,
            reason_code=f"provider_recording_{action}_accepted",
            provider_reference_id=provider_reference_id,
        ),
        "provider_status": provider_status,
    }
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            runtime = await provider_evidence_repo.append_runtime_evidence(
                provider_name=PROVIDER_NAME,
                evidence_kind="recording",
                evidence_status="accepted",
                provider_reference_id=provider_reference_id,
                evidence_hash=_sha256(provider_reference_id),
                evidence_metadata=metadata,
                room_mapping_id=mapping.id,
                conn=conn,
            )
            runtime_id = str(runtime["id"])
            await provider_room_mapping_repo.append_mapping_audit_event(
                provider_name=PROVIDER_NAME,
                room_mapping_id=mapping.id,
                audit_event_type="provider_evidence_persisted",
                runtime_evidence_id=runtime_id,
                audit_metadata=metadata,
                conn=conn,
            )
            if action == "stop_recording":
                handoff = await provider_evidence_repo.append_downstream_handoff_evidence(
                    consumer_surface="recording_artifact",
                    queue_id=None,  # type: ignore[arg-type]
                    runtime_evidence_id=runtime_id,
                    handoff_status="blocked_no_consumer_gate",
                    reason_code="recording_artifact_consumer_gate_pending",
                    evidence_metadata=metadata,
                    conn=conn,
                )
                await provider_evidence_repo.append_audit_event(
                    provider_name=PROVIDER_NAME,
                    audit_event_type="handoff_evidence_recorded",
                    runtime_evidence_id=runtime_id,
                    handoff_evidence_id=str(handoff["id"]),
                    audit_metadata=metadata,
                    conn=conn,
                )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise
    return runtime_id


async def _latest_started_reference(
    *,
    mapping_id: str,
) -> str | None:
    row = await provider_evidence_repo.get_latest_runtime_evidence(
        provider_name=PROVIDER_NAME,
        room_mapping_id=mapping_id,
        evidence_kind="recording",
        evidence_status="accepted",
        metadata_key="recording_command_action",
        metadata_value="start_recording",
    )
    if row is None:
        return None
    return _normalize_text(row.get("provider_reference_id")) or None


async def execute_provider_recording_command(
    *,
    action: str,
    mapping: mapping_service.ProviderRoomMapping,
    classroom_id: str,
    gathering_id: str,
) -> ProviderRecordingCommandDecision:
    normalized_action = _normalize_text(action)
    if normalized_action not in _SUPPORTED_ACTIONS:
        raise ProviderRecordingCommandInvalidError(
            "provider_recording_command_action_invalid"
        )
    normalized_classroom_id, normalized_gathering_id = _validate_mapping(
        classroom_id=classroom_id,
        gathering_id=gathering_id,
        mapping=mapping,
    )
    _emit_recording_command_event(
        event_type="command_requested",
        result="started",
        classroom_id=normalized_classroom_id,
        gathering_id=normalized_gathering_id,
        room_mapping_id=mapping.id,
        action=normalized_action,
    )

    try:
        if normalized_action == "start_recording":
            existing_reference = await _latest_started_reference(mapping_id=mapping.id)
            if existing_reference:
                _emit_recording_command_event(
                    event_type="command_completed",
                    result="reused",
                    classroom_id=normalized_classroom_id,
                    gathering_id=normalized_gathering_id,
                    room_mapping_id=mapping.id,
                    action=normalized_action,
                    reason_code="provider_recording_already_started",
                )
                return ProviderRecordingCommandDecision(
                    provider_name=PROVIDER_NAME,
                    accepted=True,
                    reason_code="provider_recording_already_started",
                )
            provider_result = await livekit.start_recording(
                mapping.provider_room_for_token,
                metadata=_safe_metadata(
                    action=normalized_action,
                    result="requested",
                    classroom_id=normalized_classroom_id,
                    gathering_id=normalized_gathering_id,
                    mapping=mapping,
                    reason_code="provider_recording_start_requested",
                ),
            )
        else:
            provider_reference_id = await _latest_started_reference(mapping_id=mapping.id)
            if not provider_reference_id:
                reason_code = "provider_recording_reference_missing"
                await _append_failure_evidence(
                    action=normalized_action,
                    classroom_id=normalized_classroom_id,
                    gathering_id=normalized_gathering_id,
                    mapping=mapping,
                    reason_code=reason_code,
                )
                _emit_recording_command_event(
                    event_type="command_rejected",
                    result="failed_closed",
                    classroom_id=normalized_classroom_id,
                    gathering_id=normalized_gathering_id,
                    room_mapping_id=mapping.id,
                    action=normalized_action,
                    reason_code=reason_code,
                )
                return ProviderRecordingCommandDecision(
                    provider_name=PROVIDER_NAME,
                    accepted=False,
                    reason_code=reason_code,
                )
            provider_result = await livekit.stop_recording(
                mapping.provider_room_for_token,
                provider_reference_id=provider_reference_id,
                metadata=_safe_metadata(
                    action=normalized_action,
                    result="requested",
                    classroom_id=normalized_classroom_id,
                    gathering_id=normalized_gathering_id,
                    mapping=mapping,
                    reason_code="provider_recording_stop_requested",
                    provider_reference_id=provider_reference_id,
                ),
            )
    except livekit.LiveKitRESTError as exc:
        reason_code = exc.reason_code
        await _append_failure_evidence(
            action=normalized_action,
            classroom_id=normalized_classroom_id,
            gathering_id=normalized_gathering_id,
            mapping=mapping,
            reason_code=reason_code,
        )
        _emit_recording_command_event(
            event_type="provider_failure",
            result="failed_closed",
            classroom_id=normalized_classroom_id,
            gathering_id=normalized_gathering_id,
            room_mapping_id=mapping.id,
            action=normalized_action,
            reason_code=reason_code,
        )
        return ProviderRecordingCommandDecision(
            provider_name=PROVIDER_NAME,
            accepted=False,
            reason_code=reason_code,
        )

    await _append_runtime_evidence(
        action=normalized_action,
        classroom_id=normalized_classroom_id,
        gathering_id=normalized_gathering_id,
        mapping=mapping,
        provider_reference_id=provider_result.provider_reference_id,
        result="reused" if provider_result.reused else "accepted",
        provider_status=provider_result.provider_status,
    )
    _emit_recording_command_event(
        event_type="provider_recording_started"
        if normalized_action == "start_recording"
        else "provider_recording_stopped",
        result="reused" if provider_result.reused else "accepted",
        classroom_id=normalized_classroom_id,
        gathering_id=normalized_gathering_id,
        room_mapping_id=mapping.id,
        action=normalized_action,
    )
    _emit_recording_command_event(
        event_type="command_completed",
        result="accepted",
        classroom_id=normalized_classroom_id,
        gathering_id=normalized_gathering_id,
        room_mapping_id=mapping.id,
        action=normalized_action,
    )
    return ProviderRecordingCommandDecision(
        provider_name=PROVIDER_NAME,
        accepted=True,
    )
