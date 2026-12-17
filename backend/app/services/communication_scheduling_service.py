from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone
import hashlib
import json
import logging
from typing import Any
from uuid import UUID

from ..db import pool
from ..repositories import communication_campaigns as campaign_repo
from ..repositories import communication_intents as intent_repo
from ..repositories import communication_recipients as recipient_repo
from ..repositories import communication_scheduling as scheduling_repo
from ..schemas.communication_scheduling import (
    CommunicationScheduleCreateRequest,
    CommunicationScheduleLifecycleTransitionRequest,
    CommunicationScheduleMutationResponse,
    CommunicationScheduleResponse,
    CommunicationScheduleSummary,
    CommunicationSchedulingCapabilityClassification,
)


logger = logging.getLogger(__name__)

AUTHORITY_PHASE = "CP.6"
AUTHORITY_OWNER = "backend_communication_scheduling_authority"


class CommunicationSchedulingError(RuntimeError):
    pass


class CommunicationScheduleNotFoundError(CommunicationSchedulingError):
    pass


class CommunicationScheduleConflictError(CommunicationSchedulingError):
    pass


class CommunicationScheduleValidationError(
    CommunicationSchedulingError,
    ValueError,
):
    pass


_TERMINAL_STATUSES = {"cancelled", "expired", "completed"}
_ALLOWED_TRANSITIONS = {
    "scheduled": {"due", "paused", "rescheduled", *_TERMINAL_STATUSES},
    "due": {"paused", "rescheduled", *_TERMINAL_STATUSES},
    "paused": {"scheduled", "due", "rescheduled", *_TERMINAL_STATUSES},
    "rescheduled": {"scheduled", "due", "paused", *_TERMINAL_STATUSES},
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _jsonable(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, Mapping):
        return {str(key): _jsonable(value[key]) for key in sorted(value)}
    if isinstance(value, list | tuple):
        return [_jsonable(item) for item in value]
    return value


def _sha256_canonical(value: Mapping[str, Any]) -> str:
    encoded = json.dumps(
        _jsonable(dict(value)),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _request_fingerprint(payload: CommunicationScheduleCreateRequest) -> str:
    return _sha256_canonical(
        {
            "action": "create_communication_schedule",
            "communication_intent_id": payload.communication_intent_id,
            "communication_campaign_id": payload.communication_campaign_id,
            "recipient_resolution_id": payload.recipient_resolution_id,
            "schedule_kind": payload.schedule_kind,
            "due_at": payload.due_at,
            "not_before_at": payload.not_before_at,
            "not_after_at": payload.not_after_at,
            "durable_available_until_at": payload.durable_available_until_at,
            "expires_at": payload.expires_at,
            "recurrence": payload.recurrence,
            "reminder_policy": payload.reminder_policy,
            "cadence_ref": payload.cadence_ref,
            "timing_refs": payload.timing_refs,
        }
    )


def _transition_request_fingerprint(
    payload: CommunicationScheduleLifecycleTransitionRequest,
) -> str:
    return _sha256_canonical(
        {
            "action": "communication_schedule_lifecycle_transition",
            "next_schedule_status": payload.next_schedule_status,
            "reason_code": payload.reason_code,
        }
    )


def _audit_metadata() -> dict[str, Any]:
    return {
        "authority_phase": AUTHORITY_PHASE,
        "communication_scheduling": True,
        "scheduling_constraints_output": True,
        "communication_intent_truth": False,
        "communication_campaign_truth": False,
        "recipient_resolution": False,
        "channel_routing": False,
        "delivery": False,
        "delivery_evidence": False,
        "history": False,
        "recovery": False,
        "provider_authority": False,
        "frontend_authority": False,
    }


def _schedule_summary(row: Mapping[str, Any]) -> CommunicationScheduleSummary:
    return CommunicationScheduleSummary(
        communication_schedule_id=str(row["communication_schedule_id"]),
        communication_intent_id=str(row["communication_intent_id"]),
        communication_campaign_id=row.get("communication_campaign_id"),
        recipient_resolution_id=row.get("recipient_resolution_id"),
        schedule_kind=str(row["schedule_kind"]),
        schedule_status=str(row["schedule_status"]),
        due_at=row["due_at"],
        not_before_at=row.get("not_before_at"),
        not_after_at=row.get("not_after_at"),
        durable_available_until_at=row.get("durable_available_until_at"),
        expires_at=row.get("expires_at"),
        recurrence=dict(row.get("recurrence") or {}),
        reminder_policy=dict(row.get("reminder_policy") or {}),
        cadence_ref=dict(row.get("cadence_ref") or {}),
        timing_refs=dict(row.get("timing_refs") or {}),
        request_id=str(row["request_id"]),
        request_fingerprint=str(row["request_fingerprint"]),
        schedule_metadata=dict(row.get("schedule_metadata") or {}),
        created_by_subject_id=row.get("created_by_subject_id"),
        updated_by_subject_id=row.get("updated_by_subject_id"),
        paused_at=row.get("paused_at"),
        due_marked_at=row.get("due_marked_at"),
        rescheduled_at=row.get("rescheduled_at"),
        cancelled_at=row.get("cancelled_at"),
        expired_at=row.get("expired_at"),
        completed_at=row.get("completed_at"),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _emit_schedule_event(
    *,
    event_type: str,
    result: str,
    communication_schedule_id: str | None = None,
    communication_intent_id: str | None = None,
    schedule_status: str | None = None,
) -> None:
    logger.info(
        "communication_schedule_%s",
        event_type,
        extra={
            "communication_schedule": {
                "event_type": event_type,
                "result": result,
                "communication_schedule_id": communication_schedule_id,
                "communication_intent_id": communication_intent_id,
                "schedule_status": schedule_status,
                "authority_phase": AUTHORITY_PHASE,
                "channel_routing": False,
                "delivery": False,
                "delivery_evidence": False,
                "provider_authority": False,
                "frontend_authority": False,
            }
        },
    )


def _ensure_transition_allowed(previous: str, next_status: str) -> None:
    if previous == next_status:
        return
    if previous in _TERMINAL_STATUSES:
        raise CommunicationScheduleValidationError("communication_schedule_terminal")
    if next_status not in _ALLOWED_TRANSITIONS.get(previous, set()):
        raise CommunicationScheduleValidationError(
            f"communication_schedule_transition_not_allowed:{previous}->{next_status}"
        )


def _initial_due_at(payload: CommunicationScheduleCreateRequest) -> datetime:
    if payload.due_at is not None:
        return payload.due_at
    return _now()


def _initial_status(payload: CommunicationScheduleCreateRequest) -> str:
    if payload.schedule_kind == "immediate":
        return "due"
    return "scheduled"


def _event_type_for_status(status: str, *, existing: Mapping[str, Any] | None) -> str:
    if existing is not None:
        return "schedule_rescheduled"
    if status == "due":
        return "schedule_due"
    return "schedule_created"


async def _validate_references(
    payload: CommunicationScheduleCreateRequest,
    *,
    conn: Any,
) -> None:
    intent = await intent_repo.get_intent_by_id_for_update(
        communication_intent_id=payload.communication_intent_id,
        conn=conn,
    )
    if intent is None:
        raise CommunicationScheduleValidationError("communication_intent_not_found")

    if payload.communication_campaign_id is not None:
        campaign = await campaign_repo.get_campaign_by_id_for_update(
            communication_campaign_id=payload.communication_campaign_id,
            conn=conn,
        )
        if campaign is None:
            raise CommunicationScheduleValidationError("communication_campaign_not_found")

    if payload.recipient_resolution_id is not None:
        resolution = await recipient_repo.get_resolution_by_intent_for_update(
            communication_intent_id=payload.communication_intent_id,
            conn=conn,
        )
        if resolution is None:
            raise CommunicationScheduleValidationError("recipient_resolution_not_found")
        if str(resolution["recipient_resolution_id"]) != payload.recipient_resolution_id:
            raise CommunicationScheduleValidationError(
                "recipient_resolution_intent_mismatch"
            )


async def create_communication_schedule_in_transaction(
    payload: CommunicationScheduleCreateRequest,
    *,
    conn: Any,
) -> CommunicationScheduleMutationResponse:
    await _validate_references(payload, conn=conn)
    request_fingerprint = _request_fingerprint(payload)
    existing = await scheduling_repo.get_schedule_by_intent_for_update(
        communication_intent_id=payload.communication_intent_id,
        conn=conn,
    )
    if existing is not None and str(existing["request_fingerprint"]) == request_fingerprint:
        return CommunicationScheduleMutationResponse(schedule=_schedule_summary(existing))

    due_at = _initial_due_at(payload)
    status = _initial_status(payload)
    previous_status = str(existing["schedule_status"]) if existing else None
    schedule = await scheduling_repo.upsert_schedule(
        communication_intent_id=payload.communication_intent_id,
        communication_campaign_id=payload.communication_campaign_id,
        recipient_resolution_id=payload.recipient_resolution_id,
        schedule_kind=payload.schedule_kind,
        schedule_status=status,
        due_at=due_at,
        not_before_at=payload.not_before_at,
        not_after_at=payload.not_after_at,
        durable_available_until_at=payload.durable_available_until_at,
        expires_at=payload.expires_at,
        recurrence=_jsonable(payload.recurrence),
        reminder_policy=_jsonable(payload.reminder_policy),
        cadence_ref=_jsonable(payload.cadence_ref),
        timing_refs=_jsonable(payload.timing_refs),
        request_id=payload.request_id,
        request_fingerprint=request_fingerprint,
        schedule_metadata={
            **_jsonable(payload.schedule_metadata),
            "authority_phase": AUTHORITY_PHASE,
            "schedule_kind": payload.schedule_kind,
            "channel_routing": False,
            "delivery": False,
            "provider_authority": False,
            "frontend_authority": False,
        },
        created_or_updated_by_subject_id=payload.created_by_subject_id,
        conn=conn,
    )
    await scheduling_repo.append_schedule_event(
        communication_schedule_id=str(schedule["communication_schedule_id"]),
        communication_intent_id=payload.communication_intent_id,
        communication_campaign_id=payload.communication_campaign_id,
        event_type=_event_type_for_status(status, existing=existing),
        previous_schedule_status=previous_status,
        next_schedule_status=status,
        actor_subject_id=payload.created_by_subject_id,
        reason_code="communication_schedule.create",
        request_id=payload.request_id,
        request_fingerprint=request_fingerprint,
        audit_metadata=_audit_metadata(),
        conn=conn,
    )
    return CommunicationScheduleMutationResponse(schedule=_schedule_summary(schedule))


async def create_communication_schedule(
    payload: CommunicationScheduleCreateRequest,
) -> CommunicationScheduleMutationResponse:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            response = await create_communication_schedule_in_transaction(
                payload,
                conn=conn,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    _emit_schedule_event(
        event_type="created",
        result="accepted",
        communication_schedule_id=response.schedule.communication_schedule_id,
        communication_intent_id=response.schedule.communication_intent_id,
        schedule_status=response.schedule.schedule_status,
    )
    return response


async def read_communication_schedule(
    communication_schedule_id: str,
) -> CommunicationScheduleResponse:
    schedule = await scheduling_repo.get_schedule_by_id(
        communication_schedule_id=communication_schedule_id
    )
    if schedule is None:
        raise CommunicationScheduleNotFoundError("communication_schedule_not_found")
    return CommunicationScheduleResponse(schedule=_schedule_summary(schedule))


async def transition_communication_schedule_in_transaction(
    communication_schedule_id: str,
    payload: CommunicationScheduleLifecycleTransitionRequest,
    *,
    conn: Any,
) -> CommunicationScheduleMutationResponse:
    request_fingerprint = _transition_request_fingerprint(payload)
    schedule = await scheduling_repo.get_schedule_by_id_for_update(
        communication_schedule_id=communication_schedule_id,
        conn=conn,
    )
    if schedule is None:
        raise CommunicationScheduleNotFoundError("communication_schedule_not_found")

    existing_event = await scheduling_repo.get_schedule_event_by_request_id(
        communication_schedule_id=communication_schedule_id,
        request_id=payload.request_id,
        conn=conn,
    )
    if existing_event is not None:
        if str(existing_event["request_fingerprint"]) != request_fingerprint:
            raise CommunicationScheduleConflictError(
                "communication_schedule_request_conflict"
            )
        return CommunicationScheduleMutationResponse(schedule=_schedule_summary(schedule))

    previous_status = str(schedule["schedule_status"])
    next_status = str(payload.next_schedule_status)
    _ensure_transition_allowed(previous_status, next_status)
    if previous_status == next_status:
        return CommunicationScheduleMutationResponse(schedule=_schedule_summary(schedule))

    updated = await scheduling_repo.update_schedule_status(
        communication_schedule_id=communication_schedule_id,
        next_schedule_status=next_status,
        updated_by_subject_id=payload.actor_subject_id,
        conn=conn,
    )
    if updated is None:
        raise CommunicationScheduleNotFoundError("communication_schedule_not_found")

    await scheduling_repo.append_schedule_event(
        communication_schedule_id=communication_schedule_id,
        communication_intent_id=str(updated["communication_intent_id"]),
        communication_campaign_id=updated.get("communication_campaign_id"),
        event_type=(
            "schedule_due"
            if next_status == "due"
            else "schedule_paused"
            if next_status == "paused"
            else "schedule_rescheduled"
            if next_status == "rescheduled"
            else "schedule_cancelled"
            if next_status == "cancelled"
            else "schedule_expired"
            if next_status == "expired"
            else "schedule_completed"
        ),
        previous_schedule_status=previous_status,
        next_schedule_status=next_status,
        actor_subject_id=payload.actor_subject_id,
        reason_code=payload.reason_code,
        request_id=payload.request_id,
        request_fingerprint=request_fingerprint,
        audit_metadata=_audit_metadata(),
        conn=conn,
    )
    return CommunicationScheduleMutationResponse(schedule=_schedule_summary(updated))


async def transition_communication_schedule(
    communication_schedule_id: str,
    payload: CommunicationScheduleLifecycleTransitionRequest,
) -> CommunicationScheduleMutationResponse:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            response = await transition_communication_schedule_in_transaction(
                communication_schedule_id,
                payload,
                conn=conn,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    _emit_schedule_event(
        event_type="lifecycle_changed",
        result="accepted",
        communication_schedule_id=response.schedule.communication_schedule_id,
        communication_intent_id=response.schedule.communication_intent_id,
        schedule_status=response.schedule.schedule_status,
    )
    return response


def read_communication_scheduling_capabilities() -> (
    CommunicationSchedulingCapabilityClassification
):
    return CommunicationSchedulingCapabilityClassification()
