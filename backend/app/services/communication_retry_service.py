from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
import hashlib
import json
import logging
from typing import Any
from uuid import UUID

from ..db import pool
from ..repositories import communication_retry as retry_repo
from ..schemas.communication_retry_recovery import (
    CommunicationRetryRecoveryCapabilityClassification,
    CommunicationRetryResponse,
    CommunicationRetryScheduleRequest,
    CommunicationRetrySummary,
)


logger = logging.getLogger(__name__)

AUTHORITY_PHASE = "CP.12"
AUTHORITY_OWNER = "backend_communication_retry_authority"

_RETRY_ELIGIBLE_HISTORY_STATES = {
    "delivery_rejected",
    "provider_handoff_deferred",
    "provider_handoff_blocked",
    "provider_handoff_unsupported",
    "provider_handoff_adapter_inactive",
    "provider_rejected",
    "not_delivered",
    "expired",
}


class CommunicationRetryError(RuntimeError):
    pass


class CommunicationRetryConflictError(CommunicationRetryError):
    pass


class CommunicationRetryNotFoundError(CommunicationRetryError):
    pass


class CommunicationRetryValidationError(CommunicationRetryError, ValueError):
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


def _request_fingerprint(payload: CommunicationRetryScheduleRequest) -> str:
    return _sha256_canonical(
        {
            "action": "schedule_communication_retry",
            "communication_intent_id": payload.communication_intent_id,
            "communication_history_id": payload.communication_history_id,
            "retry_policy_ref": payload.retry_policy_ref,
            "retry_reason": payload.retry_reason,
            "scheduled_for": payload.scheduled_for,
            "retry_delay_seconds": payload.retry_delay_seconds,
            "max_retry_attempts": payload.max_retry_attempts,
            "retry_metadata": payload.retry_metadata,
        }
    )


def _retry_summary(row: Mapping[str, Any]) -> CommunicationRetrySummary:
    return CommunicationRetrySummary(
        communication_retry_id=str(row["communication_retry_id"]),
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
        retry_sequence=int(row["retry_sequence"]),
        intent_retry_sequence=int(row["intent_retry_sequence"]),
        delivery_request_retry_attempt=int(row["delivery_request_retry_attempt"]),
        retry_lifecycle_state=str(row["retry_lifecycle_state"]),
        retry_policy_ref=str(row["retry_policy_ref"]),
        retry_reason=str(row["retry_reason"]),
        source_history_event_state=str(row["source_history_event_state"]),
        source_evidence_state=str(row["source_evidence_state"]),
        correlation_ref=row.get("correlation_ref"),
        retry_scheduled_for=row["retry_scheduled_for"],
        retry_metadata=dict(row.get("retry_metadata") or {}),
        request_id=str(row["request_id"]),
        request_fingerprint=str(row["request_fingerprint"]),
        scheduled_by_subject_id=row.get("scheduled_by_subject_id"),
        scheduled_at=row["scheduled_at"],
        created_at=row["created_at"],
    )


def _planned_retry_time(payload: CommunicationRetryScheduleRequest) -> datetime:
    if payload.scheduled_for is not None:
        return payload.scheduled_for
    return datetime.now(UTC) + timedelta(seconds=payload.retry_delay_seconds)


def _retry_metadata(
    payload: CommunicationRetryScheduleRequest,
    *,
    history: Mapping[str, Any],
) -> dict[str, Any]:
    return {
        **_jsonable(payload.retry_metadata),
        "authority_phase": AUTHORITY_PHASE,
        "authority_owner": AUTHORITY_OWNER,
        "retry_authority": True,
        "retry_policy_ref": payload.retry_policy_ref,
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
        "recovery_authority": False,
        "projection_authority": False,
        "transport_send": False,
        "frontend_authority": False,
    }


def _audit_metadata(
    payload: CommunicationRetryScheduleRequest,
    *,
    history: Mapping[str, Any],
) -> dict[str, Any]:
    return {
        "authority_phase": AUTHORITY_PHASE,
        "retry_authority": True,
        "retry_scheduled_once": True,
        "retry_policy_ref": payload.retry_policy_ref,
        "retry_attempt_limit": payload.max_retry_attempts,
        "source_history_event_state": str(history["history_event_state"]),
        "source_evidence_state": str(history["evidence_state"]),
        "history_mutation": False,
        "evidence_mutation": False,
        "evidence_interpretation": False,
        "failure_classification": False,
        "delivery_truth": False,
        "provider_truth": False,
        "recovery_authority": False,
        "projection_authority": False,
        "transport_send": False,
        "frontend_authority": False,
        "request_id": payload.request_id,
    }


def _emit_communication_retry_event(
    *,
    event_type: str,
    result: str,
    communication_intent_id: str | None = None,
    communication_retry_id: str | None = None,
    retry_lifecycle_state: str | None = None,
) -> None:
    logger.info(
        "communication_retry_%s",
        event_type,
        extra={
            "communication_retry": {
                "event_type": event_type,
                "result": result,
                "communication_intent_id": communication_intent_id,
                "communication_retry_id": communication_retry_id,
                "retry_lifecycle_state": retry_lifecycle_state,
                "authority_phase": AUTHORITY_PHASE,
                "retry_authority": True,
                "history_mutation": False,
                "evidence_mutation": False,
                "evidence_interpretation": False,
                "failure_classification": False,
                "recovery_authority": False,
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
) -> CommunicationRetryResponse:
    if str(event["request_fingerprint"]) != request_fingerprint:
        raise CommunicationRetryConflictError("communication_retry_request_conflict")

    retry = await retry_repo.get_retry_by_id(
        communication_retry_id=str(event["communication_retry_id"]),
        conn=conn,
    )
    if retry is None:
        raise CommunicationRetryValidationError(
            "communication_retry_event_missing_retry"
        )
    return CommunicationRetryResponse(retry=_retry_summary(retry))


async def _validate_history_reference(
    payload: CommunicationRetryScheduleRequest,
    *,
    conn: Any,
) -> Mapping[str, Any]:
    history = await retry_repo.get_history_context_for_retry(
        communication_history_id=payload.communication_history_id,
        conn=conn,
    )
    if history is None:
        raise CommunicationRetryValidationError("communication_history_not_found")
    if str(history["communication_intent_id"]) != payload.communication_intent_id:
        raise CommunicationRetryValidationError(
            "communication_retry_history_intent_mismatch"
        )
    if str(history["history_event_state"]) != str(history["evidence_state"]):
        raise CommunicationRetryValidationError(
            "communication_retry_history_evidence_state_mismatch"
        )
    if str(history["history_event_state"]) not in _RETRY_ELIGIBLE_HISTORY_STATES:
        raise CommunicationRetryValidationError(
            "communication_retry_history_not_eligible"
        )
    return history


async def schedule_communication_retry_in_transaction(
    payload: CommunicationRetryScheduleRequest,
    *,
    conn: Any,
) -> CommunicationRetryResponse:
    request_fingerprint = _request_fingerprint(payload)
    history = await _validate_history_reference(payload, conn=conn)

    existing_event = await retry_repo.get_retry_event_by_request_id(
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

    existing_retry = await retry_repo.get_retry_by_history_id(
        communication_history_id=payload.communication_history_id,
        conn=conn,
    )
    if existing_retry is not None:
        raise CommunicationRetryConflictError("communication_retry_duplicate_history")

    existing_attempts = await retry_repo.count_retries_for_delivery_request(
        communication_delivery_request_id=str(
            history["communication_delivery_request_id"]
        ),
        conn=conn,
    )
    if existing_attempts >= payload.max_retry_attempts:
        raise CommunicationRetryValidationError("communication_retry_limit_exhausted")

    retry_attempt = existing_attempts + 1
    retry_row = await retry_repo.insert_retry(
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
        delivery_request_retry_attempt=retry_attempt,
        retry_policy_ref=payload.retry_policy_ref,
        retry_reason=payload.retry_reason,
        source_history_event_state=str(history["history_event_state"]),
        source_evidence_state=str(history["evidence_state"]),
        correlation_ref=history.get("correlation_ref"),
        retry_scheduled_for=_planned_retry_time(payload),
        retry_metadata=_retry_metadata(payload, history=history),
        request_id=payload.request_id,
        request_fingerprint=request_fingerprint,
        scheduled_by_subject_id=payload.scheduled_by_subject_id,
        conn=conn,
    )

    await retry_repo.append_retry_event(
        communication_retry_id=str(retry_row["communication_retry_id"]),
        communication_intent_id=payload.communication_intent_id,
        event_type="retry_scheduled",
        actor_subject_id=payload.scheduled_by_subject_id,
        request_id=payload.request_id,
        request_fingerprint=request_fingerprint,
        audit_metadata=_audit_metadata(payload, history=history),
        conn=conn,
    )

    return CommunicationRetryResponse(retry=_retry_summary(retry_row))


async def schedule_communication_retry(
    payload: CommunicationRetryScheduleRequest,
) -> CommunicationRetryResponse:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            response = await schedule_communication_retry_in_transaction(
                payload,
                conn=conn,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    _emit_communication_retry_event(
        event_type="scheduled",
        result="accepted",
        communication_intent_id=response.retry.communication_intent_id,
        communication_retry_id=response.retry.communication_retry_id,
        retry_lifecycle_state=response.retry.retry_lifecycle_state,
    )
    return response


def read_communication_retry_recovery_capabilities() -> (
    CommunicationRetryRecoveryCapabilityClassification
):
    return CommunicationRetryRecoveryCapabilityClassification()


__all__ = [
    "CommunicationRetryConflictError",
    "CommunicationRetryError",
    "CommunicationRetryNotFoundError",
    "CommunicationRetryValidationError",
    "read_communication_retry_recovery_capabilities",
    "schedule_communication_retry",
    "schedule_communication_retry_in_transaction",
]
