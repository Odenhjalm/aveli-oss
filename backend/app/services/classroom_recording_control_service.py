from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any, Literal

from .. import schemas
from ..config import settings
from ..db import pool
from ..repositories import classrooms as classrooms_repo
from ..repositories import courses as courses_repo
from ..repositories import gathering_recordings as recording_repo
from . import classroom_provider_room_mapping_service as room_mapping_service
from . import gathering_recording_provider_service as provider_service
from . import gathering_recording_service as recording_authority


logger = logging.getLogger(__name__)

PROVIDER_NAME = "livekit"
_ACTIVE_LIVE_STATUSES = frozenset({"live"})
_SURFACE_BY_STATE: dict[str, schemas.StudioClassroomRecordingStatus] = {
    "start_requested": "starting",
    "active": "recording",
    "stop_requested": "stopping",
    "finalizing": "finalizing",
    "reconciliation_required": "support_required",
    "completed": "completed",
    "failed": "failed",
    "cancelled": "cancelled",
}


class RecordingControlError(RuntimeError):
    pass


class RecordingControlNotFoundError(RecordingControlError):
    pass


class RecordingControlForbiddenError(RecordingControlError):
    pass


class RecordingControlConflictError(RecordingControlError):
    pass


class RecordingControlUnavailableError(RecordingControlError):
    pass


class ProviderRecordingCommandUnavailable(RecordingControlUnavailableError):
    pass


def _text(value: Any) -> str:
    return str(value or "").strip()


def _single_runtime_session(rows: list[Mapping[str, Any]]) -> Mapping[str, Any]:
    if len(rows) != 1:
        raise RecordingControlConflictError("classroom_live_runtime_ambiguous")
    return rows[0]


async def _validate_context(
    *,
    classroom_id: str,
    gathering_id: str,
    teacher_id: str,
    conn: Any,
    for_update: bool,
) -> bool:
    schedule = await classrooms_repo.get_schedule_by_id_for_update(
        classroom_id=classroom_id,
        schedule_id=gathering_id,
        conn=conn,
    )
    if schedule is None:
        raise RecordingControlNotFoundError("classroom_gathering_not_found")
    if schedule.get("classroom_lifecycle_status") == "archived":
        raise RecordingControlConflictError("classroom_archived")
    if schedule.get("schedule_status") == "cancelled":
        raise RecordingControlConflictError("classroom_gathering_cancelled")

    family = await courses_repo.get_course_family(str(schedule["course_group_id"]))
    if family is None:
        raise RecordingControlConflictError("classroom_identity_mismatch")
    if _text(family.get("teacher_id")) != _text(teacher_id):
        raise RecordingControlForbiddenError("teacher_classroom_forbidden")

    list_sessions = (
        classrooms_repo.list_session_evidence_for_schedule_for_update
        if for_update
        else classrooms_repo.list_session_evidence_for_schedule
    )
    session = _single_runtime_session(
        await list_sessions(
            classroom_id=classroom_id,
            schedule_id=gathering_id,
            conn=conn,
        )
    )
    return _text(session.get("lifecycle_status")) in _ACTIVE_LIVE_STATUSES


def _provider_configuration_valid() -> bool:
    api_key = _text(settings.livekit_api_key)
    api_secret = _text(settings.livekit_api_secret)
    api_url = _text(settings.livekit_api_url)
    return bool(api_key and api_secret and api_url.startswith("https://"))


async def _current_mapping(
    *,
    classroom_id: str,
    gathering_id: str,
) -> room_mapping_service.ProviderRoomMapping | None:
    try:
        return await room_mapping_service.resolve_provider_room_mapping(
            classroom_id=classroom_id,
            gathering_id=gathering_id,
            provider_name=PROVIDER_NAME,
        )
    except room_mapping_service.ProviderRoomMappingError:
        return None


def _availability(
    *,
    live_running: bool,
    recording_absent: bool,
    mapping: room_mapping_service.ProviderRoomMapping | None,
) -> recording_authority.RecordingAvailability:
    return recording_authority.RecordingAvailability(
        app_entry_accepted=True,
        teacher_rights_accepted=True,
        gathering_control_accepted=True,
        live_running=live_running,
        recording_absent=recording_absent,
        provider_capability_supported=True,
        room_mapping_current=mapping is not None,
        provider_config_valid=_provider_configuration_valid(),
        environment_enabled=settings.recording_provider_runtime_enabled,
        provider_name=PROVIDER_NAME,
        room_mapping_id=mapping.id if mapping else None,
    )


def _allowed_actions(
    snapshot: recording_authority.RecordingSnapshot | None,
    *,
    first_start_available: bool,
) -> list[schemas.StudioClassroomRecordingAction]:
    if snapshot is None:
        return ["start_recording"] if first_start_available else []
    if snapshot.state == "start_requested":
        if recording_authority.safe_retry_allowed(snapshot):
            return ["retry_recording"]
        if snapshot.attempt_not_dispatched:
            return ["withdraw_recording"]
        if snapshot.provider_reference_present:
            return ["stop_recording"]
        return []
    if snapshot.state == "active":
        return ["stop_recording"]
    return []


def _projection(
    *,
    classroom_id: str,
    gathering_id: str,
    snapshot: recording_authority.RecordingSnapshot | None,
    availability: recording_authority.RecordingAvailability,
) -> schemas.StudioClassroomRecordingControlResponse:
    failed_gates = _failed_first_start_gates(
        snapshot=snapshot,
        availability=availability,
    )
    first_start_available = not failed_gates
    if snapshot is None:
        # Predicate names describe internal capability and configuration
        # boundaries. They are useful to operators but neither actionable nor
        # stable teacher copy, so they stop at the log boundary in [_emit].
        status: schemas.StudioClassroomRecordingStatus = (
            "available" if first_start_available else "unavailable"
        )
        reason_code = (
            "recording_available"
            if first_start_available
            else "recording_unavailable"
        )
    else:
        status = _SURFACE_BY_STATE.get(snapshot.state, "support_required")
        reason_code = {
            "starting": "recording_starting",
            "recording": "recording_active",
            "stopping": "recording_stopping",
            "finalizing": "recording_finalizing",
            "completed": "recording_completed",
            "failed": "recording_failed",
            "cancelled": "recording_cancelled",
            "support_required": "recording_support_required",
        }[status]
    actions = _allowed_actions(
        snapshot,
        first_start_available=first_start_available,
    )
    recording = schemas.StudioClassroomRecordingControlProjection(
        classroom_id=classroom_id,
        gathering_id=gathering_id,
        recording_status=status,
        allowed_actions=actions,
        reason_code=reason_code,
    )
    return schemas.StudioClassroomRecordingControlResponse(
        recording=recording,
        allowed_actions=actions,
    )


def _failed_first_start_gates(
    *,
    snapshot: recording_authority.RecordingSnapshot | None,
    availability: recording_authority.RecordingAvailability,
) -> tuple[str, ...]:
    if snapshot is not None:
        return ()
    return availability.failed_gates(require_recording_absent=True)


async def _snapshot_for_gathering(
    *, gathering_id: str, conn: Any
) -> recording_authority.RecordingSnapshot | None:
    row = await recording_repo.get_recording_by_gathering(
        gathering_id=gathering_id,
        conn=conn,
    )
    if not isinstance(row, Mapping):
        return None
    return recording_authority.RecordingSnapshot.from_mapping(row)


def _emit(
    *,
    event_type: str,
    result: str,
    action: str | None,
    status: str,
    failed_gates: tuple[str, ...] = (),
) -> None:
    failed_gate_names = ",".join(failed_gates) or "none"
    logger.info(
        "gathering_recording_surface_%s failed_gates=%s",
        event_type,
        failed_gate_names,
        extra={
            "gathering_recording_surface": {
                "event_type": event_type,
                "result": result,
                "action": action,
                "recording_status": status,
                "failed_gates": list(failed_gates),
                "classroom_identifier_logged": False,
                "gathering_identifier_logged": False,
                "teacher_identifier_logged": False,
                "provider_identifier_logged": False,
                "output_descriptor_logged": False,
                "artifact_mutation": False,
                "media_mutation": False,
                "replay_mutation": False,
                "frontend_authority": False,
            }
        },
    )


async def read_recording_control(
    *,
    classroom_id: str,
    gathering_id: str,
    teacher_id: str,
) -> schemas.StudioClassroomRecordingControlResponse:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        live_running = await _validate_context(
            classroom_id=classroom_id,
            gathering_id=gathering_id,
            teacher_id=teacher_id,
            conn=conn,
            for_update=False,
        )
        snapshot = await _snapshot_for_gathering(
            gathering_id=gathering_id,
            conn=conn,
        )
    mapping = (
        await _current_mapping(
            classroom_id=classroom_id,
            gathering_id=gathering_id,
        )
        if snapshot is None and live_running
        else None
    )
    availability = _availability(
        live_running=live_running,
        recording_absent=snapshot is None,
        mapping=mapping,
    )
    response = _projection(
        classroom_id=classroom_id,
        gathering_id=gathering_id,
        snapshot=snapshot,
        availability=availability,
    )
    _emit(
        event_type="projected",
        result="accepted",
        action=None,
        status=response.recording.recording_status,
        failed_gates=_failed_first_start_gates(
            snapshot=snapshot,
            availability=availability,
        ),
    )
    return response


RecordingIntent = Literal["start", "retry", "stop", "withdraw"]


async def _submit_intent(
    *,
    classroom_id: str,
    gathering_id: str,
    payload: schemas.StudioClassroomRecordingControlRequest,
    teacher_id: str,
    intent: RecordingIntent,
) -> schemas.StudioClassroomRecordingControlResponse:
    mapping: room_mapping_service.ProviderRoomMapping | None = None
    command_id: str | None = None
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            live_running = await _validate_context(
                classroom_id=classroom_id,
                gathering_id=gathering_id,
                teacher_id=teacher_id,
                conn=conn,
                for_update=True,
            )
            existing = await _snapshot_for_gathering(
                gathering_id=gathering_id,
                conn=conn,
            )
            if intent in {"start", "retry"} and (
                existing is None or intent == "retry"
            ):
                mapping = await _current_mapping(
                    classroom_id=classroom_id,
                    gathering_id=gathering_id,
                )
            availability = _availability(
                live_running=live_running,
                recording_absent=existing is None,
                mapping=mapping,
            )
            if intent in {"start", "retry"}:
                operation = await recording_authority.request_start(
                    gathering_id=gathering_id,
                    actor_subject_id=teacher_id,
                    request_id=payload.request_id,
                    retry=intent == "retry",
                    availability=(
                        availability
                        if existing is None or intent == "retry"
                        else None
                    ),
                    conn=conn,
                )
            else:
                operation = await recording_authority.request_stop(
                    gathering_id=gathering_id,
                    actor_subject_id=teacher_id,
                    request_id=payload.request_id,
                    source="teacher_stop",
                    conn=conn,
                )
            command_id = operation.command_id
            await conn.commit()
        except recording_authority.GatheringRecordingUnavailableError as exc:
            await conn.rollback()
            raise RecordingControlUnavailableError("recording_unavailable") from exc
        except (
            recording_authority.GatheringRecordingConflictError,
            recording_authority.GatheringRecordingTransitionError,
            recording_authority.GatheringRecordingEvidenceError,
        ) as exc:
            await conn.rollback()
            raise RecordingControlConflictError(str(exc)) from exc
        except Exception:
            await conn.rollback()
            raise

    if command_id and settings.recording_provider_runtime_enabled:
        try:
            await provider_service.dispatch_semantic_command(command_id)
        except Exception:
            logger.warning(
                "gathering_recording_command_dispatch_deferred",
                extra={
                    "gathering_recording_surface": {
                        "event_type": "command_dispatch_deferred",
                        "recording_command_identifier_logged": False,
                        "provider_identifier_logged": False,
                        "recording_intent_durable": True,
                    }
                },
            )

    response = await read_recording_control(
        classroom_id=classroom_id,
        gathering_id=gathering_id,
        teacher_id=teacher_id,
    )
    _emit(
        event_type="intent_accepted",
        result="accepted",
        action=intent,
        status=response.recording.recording_status,
    )
    return response


async def start_recording(
    *,
    classroom_id: str,
    gathering_id: str,
    payload: schemas.StudioClassroomRecordingControlRequest,
    teacher_id: str,
) -> schemas.StudioClassroomRecordingControlResponse:
    return await _submit_intent(
        classroom_id=classroom_id,
        gathering_id=gathering_id,
        payload=payload,
        teacher_id=teacher_id,
        intent="start",
    )


async def retry_recording(
    *,
    classroom_id: str,
    gathering_id: str,
    payload: schemas.StudioClassroomRecordingControlRequest,
    teacher_id: str,
) -> schemas.StudioClassroomRecordingControlResponse:
    return await _submit_intent(
        classroom_id=classroom_id,
        gathering_id=gathering_id,
        payload=payload,
        teacher_id=teacher_id,
        intent="retry",
    )


async def stop_recording(
    *,
    classroom_id: str,
    gathering_id: str,
    payload: schemas.StudioClassroomRecordingControlRequest,
    teacher_id: str,
) -> schemas.StudioClassroomRecordingControlResponse:
    return await _submit_intent(
        classroom_id=classroom_id,
        gathering_id=gathering_id,
        payload=payload,
        teacher_id=teacher_id,
        intent="stop",
    )


async def withdraw_recording(
    *,
    classroom_id: str,
    gathering_id: str,
    payload: schemas.StudioClassroomRecordingControlRequest,
    teacher_id: str,
) -> schemas.StudioClassroomRecordingControlResponse:
    return await _submit_intent(
        classroom_id=classroom_id,
        gathering_id=gathering_id,
        payload=payload,
        teacher_id=teacher_id,
        intent="withdraw",
    )
