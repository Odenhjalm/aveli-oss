from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
import hashlib
import json
import logging
from typing import Any
from uuid import UUID

from ..db import pool
from ..repositories import communication_recovery as recovery_repo
from ..schemas.communication_retry_recovery import (
    CommunicationRecoveryPlanRequest,
    CommunicationRecoveryResponse,
    CommunicationRecoverySummary,
)


logger = logging.getLogger(__name__)

AUTHORITY_PHASE = "CP.12"
AUTHORITY_OWNER = "backend_communication_recovery_authority"

_RECOVERY_ELIGIBLE_HISTORY_STATES = {
    "delivery_rejected",
    "provider_handoff_deferred",
    "provider_handoff_blocked",
    "provider_handoff_unsupported",
    "provider_handoff_adapter_inactive",
    "provider_rejected",
    "not_delivered",
    "expired",
}


class CommunicationRecoveryError(RuntimeError):
    pass


class CommunicationRecoveryConflictError(CommunicationRecoveryError):
    pass


class CommunicationRecoveryNotFoundError(CommunicationRecoveryError):
    pass


class CommunicationRecoveryValidationError(CommunicationRecoveryError, ValueError):
    pass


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


def _request_fingerprint(payload: CommunicationRecoveryPlanRequest) -> str:
    return _sha256_canonical(
        {
            "action": "plan_communication_recovery",
            "communication_intent_id": payload.communication_intent_id,
            "communication_history_id": payload.communication_history_id,
            "recovery_policy_ref": payload.recovery_policy_ref,
            "recovery_reason": payload.recovery_reason,
            "recovery_action_kind": payload.recovery_action_kind,
            "planned_for": payload.planned_for,
            "recovery_delay_seconds": payload.recovery_delay_seconds,
            "max_recovery_actions": payload.max_recovery_actions,
            "recovery_metadata": payload.recovery_metadata,
        }
    )


def _recovery_summary(row: Mapping[str, Any]) -> CommunicationRecoverySummary:
    return CommunicationRecoverySummary(
        communication_recovery_id=str(row["communication_recovery_id"]),
        communication_recovery_action_id=str(row["communication_recovery_action_id"]),
        communication_intent_id=str(row["communication_intent_id"]),
        communication_campaign_id=row.get("communication_campaign_id"),
        communication_delivery_id=str(row["communication_delivery_id"]),
        communication_delivery_request_id=str(
            row["communication_delivery_request_id"]
        ),
        communication_delivery_evidence_id=str(
            row["communication_delivery_evidence_id"]
        ),
        communication_history_id=str(row["communication_history_id"]),
        communication_recipient_id=str(row["communication_recipient_id"]),
        subject_id=str(row["subject_id"]),
        channel_ref=str(row["channel_ref"]),
        recovery_sequence=int(row["recovery_sequence"]),
        intent_recovery_sequence=int(row["intent_recovery_sequence"]),
        recovery_lifecycle_state=str(row["recovery_lifecycle_state"]),
        recovery_policy_ref=str(row["recovery_policy_ref"]),
        recovery_reason=str(row["recovery_reason"]),
        recovery_action_kind=str(row["recovery_action_kind"]),
        recovery_action_state=str(row["recovery_action_state"]),
        escalation_eligible=bool(row["escalation_eligible"]),
        source_history_event_state=str(row["source_history_event_state"]),
        source_evidence_state=str(row["source_evidence_state"]),
        correlation_ref=row.get("correlation_ref"),
        planned_for=row["planned_for"],
        recovery_metadata=dict(row.get("recovery_metadata") or {}),
        request_id=str(row["request_id"]),
        request_fingerprint=str(row["request_fingerprint"]),
        planned_by_subject_id=row.get("planned_by_subject_id"),
        planned_at=row["planned_at"],
        created_at=row["created_at"],
    )


def _planned_recovery_time(payload: CommunicationRecoveryPlanRequest) -> datetime:
    if payload.planned_for is not None:
        return payload.planned_for
    return datetime.now(UTC) + timedelta(seconds=payload.recovery_delay_seconds)


def _recovery_metadata(
    payload: CommunicationRecoveryPlanRequest,
    *,
    history: Mapping[str, Any],
) -> dict[str, Any]:
    return {
        **_jsonable(payload.recovery_metadata),
        "authority_phase": AUTHORITY_PHASE,
        "authority_owner": AUTHORITY_OWNER,
        "recovery_authority": True,
        "recovery_policy_ref": payload.recovery_policy_ref,
        "recovery_action_kind": payload.recovery_action_kind,
        "history_input": True,
        "delivery_evidence_input": True,
        "source_history_event_state": str(history["history_event_state"]),
        "source_evidence_state": str(history["evidence_state"]),
        "history_mutation": False,
        "evidence_mutation": False,
        "evidence_interpretation": False,
        "failure_classification": False,
        "delivery_truth": False,
        "provider_truth": False,
        "retry_execution": False,
        "projection_authority": False,
        "transport_send": False,
        "frontend_authority": False,
    }


def _audit_metadata(
    payload: CommunicationRecoveryPlanRequest,
    *,
    history: Mapping[str, Any],
) -> dict[str, Any]:
    return {
        "authority_phase": AUTHORITY_PHASE,
        "recovery_authority": True,
        "recovery_planned_once": True,
        "recovery_policy_ref": payload.recovery_policy_ref,
        "recovery_action_kind": payload.recovery_action_kind,
        "max_recovery_actions": payload.max_recovery_actions,
        "source_history_event_state": str(history["history_event_state"]),
        "source_evidence_state": str(history["evidence_state"]),
        "history_mutation": False,
        "evidence_mutation": False,
        "evidence_interpretation": False,
        "failure_classification": False,
        "delivery_truth": False,
        "provider_truth": False,
        "retry_execution": False,
        "projection_authority": False,
        "transport_send": False,
        "frontend_authority": False,
        "request_id": payload.request_id,
    }


def _emit_communication_recovery_event(
    *,
    event_type: str,
    result: str,
    communication_intent_id: str | None = None,
    communication_recovery_id: str | None = None,
    recovery_lifecycle_state: str | None = None,
) -> None:
    logger.info(
        "communication_recovery_%s",
        event_type,
        extra={
            "communication_recovery": {
                "event_type": event_type,
                "result": result,
                "communication_intent_id": communication_intent_id,
                "communication_recovery_id": communication_recovery_id,
                "recovery_lifecycle_state": recovery_lifecycle_state,
                "authority_phase": AUTHORITY_PHASE,
                "recovery_authority": True,
                "history_mutation": False,
                "evidence_mutation": False,
                "evidence_interpretation": False,
                "failure_classification": False,
                "retry_execution": False,
                "projection_authority": False,
                "transport_send": False,
                "frontend_authority": False,
            }
        },
    )


async def _idempotent_response_from_event(
    event: Mapping[str, Any],
    *,
    request_fingerprint: str,
    conn: Any,
) -> CommunicationRecoveryResponse:
    if str(event["request_fingerprint"]) != request_fingerprint:
        raise CommunicationRecoveryConflictError(
            "communication_recovery_request_conflict"
        )

    recovery = await recovery_repo.get_recovery_by_id(
        communication_recovery_id=str(event["communication_recovery_id"]),
        conn=conn,
    )
    if recovery is None:
        raise CommunicationRecoveryValidationError(
            "communication_recovery_event_missing_recovery"
        )
    return CommunicationRecoveryResponse(recovery=_recovery_summary(recovery))


async def _validate_history_reference(
    payload: CommunicationRecoveryPlanRequest,
    *,
    conn: Any,
) -> Mapping[str, Any]:
    history = await recovery_repo.get_history_context_for_recovery(
        communication_history_id=payload.communication_history_id,
        conn=conn,
    )
    if history is None:
        raise CommunicationRecoveryValidationError("communication_history_not_found")
    if str(history["communication_intent_id"]) != payload.communication_intent_id:
        raise CommunicationRecoveryValidationError(
            "communication_recovery_history_intent_mismatch"
        )
    if str(history["history_event_state"]) != str(history["evidence_state"]):
        raise CommunicationRecoveryValidationError(
            "communication_recovery_history_evidence_state_mismatch"
        )
    if str(history["history_event_state"]) not in _RECOVERY_ELIGIBLE_HISTORY_STATES:
        raise CommunicationRecoveryValidationError(
            "communication_recovery_history_not_eligible"
        )
    return history


async def plan_communication_recovery_in_transaction(
    payload: CommunicationRecoveryPlanRequest,
    *,
    conn: Any,
) -> CommunicationRecoveryResponse:
    request_fingerprint = _request_fingerprint(payload)
    history = await _validate_history_reference(payload, conn=conn)

    existing_event = await recovery_repo.get_recovery_event_by_request_id(
        communication_intent_id=payload.communication_intent_id,
        request_id=payload.request_id,
        conn=conn,
    )
    if existing_event is not None:
        return await _idempotent_response_from_event(
            existing_event,
            request_fingerprint=request_fingerprint,
            conn=conn,
        )

    existing_recovery = await recovery_repo.get_recovery_by_history_id(
        communication_history_id=payload.communication_history_id,
        conn=conn,
    )
    if existing_recovery is not None:
        raise CommunicationRecoveryConflictError(
            "communication_recovery_duplicate_history"
        )

    if payload.max_recovery_actions != 1:
        raise CommunicationRecoveryValidationError(
            "communication_recovery_only_one_action_per_plan"
        )

    escalation_eligible = payload.recovery_action_kind == "escalation_review"
    recovery_row = await recovery_repo.insert_recovery(
        communication_intent_id=payload.communication_intent_id,
        communication_campaign_id=history.get("communication_campaign_id"),
        communication_delivery_id=str(history["communication_delivery_id"]),
        communication_delivery_request_id=str(
            history["communication_delivery_request_id"]
        ),
        communication_delivery_evidence_id=str(
            history["communication_delivery_evidence_id"]
        ),
        communication_history_id=payload.communication_history_id,
        communication_recipient_id=str(history["communication_recipient_id"]),
        subject_id=str(history["subject_id"]),
        channel_ref=str(history["channel_ref"]),
        recovery_policy_ref=payload.recovery_policy_ref,
        recovery_reason=payload.recovery_reason,
        recovery_action_kind=payload.recovery_action_kind,
        escalation_eligible=escalation_eligible,
        source_history_event_state=str(history["history_event_state"]),
        source_evidence_state=str(history["evidence_state"]),
        correlation_ref=history.get("correlation_ref"),
        planned_for=_planned_recovery_time(payload),
        recovery_metadata=_recovery_metadata(payload, history=history),
        request_id=payload.request_id,
        request_fingerprint=request_fingerprint,
        planned_by_subject_id=payload.planned_by_subject_id,
        conn=conn,
    )

    await recovery_repo.append_recovery_event(
        communication_recovery_id=str(recovery_row["communication_recovery_id"]),
        communication_recovery_action_id=str(
            recovery_row["communication_recovery_action_id"]
        ),
        communication_intent_id=payload.communication_intent_id,
        event_type="recovery_planned",
        actor_subject_id=payload.planned_by_subject_id,
        request_id=payload.request_id,
        request_fingerprint=request_fingerprint,
        audit_metadata=_audit_metadata(payload, history=history),
        conn=conn,
    )

    return CommunicationRecoveryResponse(recovery=_recovery_summary(recovery_row))


async def plan_communication_recovery(
    payload: CommunicationRecoveryPlanRequest,
) -> CommunicationRecoveryResponse:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            response = await plan_communication_recovery_in_transaction(
                payload,
                conn=conn,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    _emit_communication_recovery_event(
        event_type="planned",
        result="accepted",
        communication_intent_id=response.recovery.communication_intent_id,
        communication_recovery_id=response.recovery.communication_recovery_id,
        recovery_lifecycle_state=response.recovery.recovery_lifecycle_state,
    )
    return response


__all__ = [
    "CommunicationRecoveryConflictError",
    "CommunicationRecoveryError",
    "CommunicationRecoveryNotFoundError",
    "CommunicationRecoveryValidationError",
    "plan_communication_recovery",
    "plan_communication_recovery_in_transaction",
]
