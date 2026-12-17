from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
import hashlib
import json
import logging
from typing import Any
from uuid import UUID

from ..db import pool
from ..repositories import communication_history as history_repo
from ..schemas.communication_history import (
    CommunicationHistoryCapabilityClassification,
    CommunicationHistoryListResponse,
    CommunicationHistoryRecordRequest,
    CommunicationHistoryResponse,
    CommunicationHistorySummary,
)


logger = logging.getLogger(__name__)

AUTHORITY_PHASE = "CP.11"
AUTHORITY_OWNER = "backend_communication_history_authority"


class CommunicationHistoryError(RuntimeError):
    pass


class CommunicationHistoryConflictError(CommunicationHistoryError):
    pass


class CommunicationHistoryNotFoundError(CommunicationHistoryError):
    pass


class CommunicationHistoryValidationError(CommunicationHistoryError, ValueError):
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


def _request_fingerprint(payload: CommunicationHistoryRecordRequest) -> str:
    return _sha256_canonical(
        {
            "action": "record_communication_history",
            "communication_intent_id": payload.communication_intent_id,
            "communication_delivery_evidence_id": (
                payload.communication_delivery_evidence_id
            ),
            "history_metadata": payload.history_metadata,
        }
    )


def _history_summary(row: Mapping[str, Any]) -> CommunicationHistorySummary:
    return CommunicationHistorySummary(
        communication_history_id=str(row["communication_history_id"]),
        communication_intent_id=str(row["communication_intent_id"]),
        communication_campaign_id=row.get("communication_campaign_id"),
        communication_delivery_id=str(row["communication_delivery_id"]),
        communication_delivery_request_id=str(
            row["communication_delivery_request_id"]
        ),
        communication_delivery_evidence_id=str(
            row["communication_delivery_evidence_id"]
        ),
        communication_recipient_id=str(row["communication_recipient_id"]),
        subject_id=str(row["subject_id"]),
        channel_ref=str(row["channel_ref"]),
        history_sequence=int(row["history_sequence"]),
        intent_history_sequence=int(row["intent_history_sequence"]),
        history_lifecycle_state=str(row["history_lifecycle_state"]),
        history_event_type=str(row["history_event_type"]),
        history_event_state=str(row["history_event_state"]),
        history_event_reason=str(row["history_event_reason"]),
        correlation_ref=row.get("correlation_ref"),
        history_occurred_at=row["history_occurred_at"],
        history_metadata=dict(row.get("history_metadata") or {}),
        request_id=str(row["request_id"]),
        request_fingerprint=str(row["request_fingerprint"]),
        recorded_by_subject_id=row.get("recorded_by_subject_id"),
        recorded_at=row["recorded_at"],
        created_at=row["created_at"],
    )


def _history_sort_key(row: Mapping[str, Any]) -> tuple[Any, int, str]:
    return (
        row["history_occurred_at"],
        int(row["intent_history_sequence"]),
        str(row["communication_history_id"]),
    )


def _history_metadata(
    payload: CommunicationHistoryRecordRequest,
    *,
    evidence: Mapping[str, Any],
) -> dict[str, Any]:
    return {
        **_jsonable(payload.history_metadata),
        "authority_phase": AUTHORITY_PHASE,
        "authority_owner": AUTHORITY_OWNER,
        "communication_history_authority": True,
        "canonical_chronology": True,
        "immutable_history": True,
        "delivery_evidence_input": True,
        "source_evidence_state": str(evidence["evidence_state"]),
        "source_evidence_reason": str(evidence["evidence_reason"]),
        "delivery_evidence_authority": False,
        "evidence_interpretation": False,
        "failure_classification": False,
        "retry_authority": False,
        "recovery_authority": False,
        "projection_authority": False,
        "provider_truth": False,
        "transport_send": False,
        "frontend_authority": False,
    }


def _audit_metadata(
    payload: CommunicationHistoryRecordRequest,
    *,
    evidence: Mapping[str, Any],
) -> dict[str, Any]:
    return {
        "authority_phase": AUTHORITY_PHASE,
        "communication_history_authority": True,
        "canonical_chronology": True,
        "immutable_history": True,
        "history_recorded_once": True,
        "source_evidence_state": str(evidence["evidence_state"]),
        "delivery_evidence_authority": False,
        "evidence_interpretation": False,
        "failure_classification": False,
        "retry_authority": False,
        "recovery_authority": False,
        "projection_authority": False,
        "provider_truth": False,
        "transport_send": False,
        "frontend_authority": False,
        "request_id": payload.request_id,
    }


def _history_occurred_at(evidence: Mapping[str, Any]) -> Any:
    return (
        evidence.get("provider_event_at")
        or evidence.get("evidence_observed_at")
        or evidence["evidence_recorded_at"]
    )


def _emit_communication_history_event(
    *,
    event_type: str,
    result: str,
    communication_intent_id: str | None = None,
    communication_history_id: str | None = None,
    history_event_state: str | None = None,
) -> None:
    logger.info(
        "communication_history_%s",
        event_type,
        extra={
            "communication_history": {
                "event_type": event_type,
                "result": result,
                "communication_intent_id": communication_intent_id,
                "communication_history_id": communication_history_id,
                "history_event_state": history_event_state,
                "authority_phase": AUTHORITY_PHASE,
                "communication_history_authority": True,
                "immutable_history": True,
                "failure_classification": False,
                "retry_authority": False,
                "recovery_authority": False,
                "projection_authority": False,
                "frontend_authority": False,
            }
        },
    )


async def _idempotent_response_from_event(
    event: Mapping[str, Any],
    *,
    request_fingerprint: str,
    conn: Any,
) -> CommunicationHistoryResponse:
    if str(event["request_fingerprint"]) != request_fingerprint:
        raise CommunicationHistoryConflictError(
            "communication_history_request_conflict"
        )

    history = await history_repo.get_history_by_id(
        communication_history_id=str(event["communication_history_id"]),
        conn=conn,
    )
    if history is None:
        raise CommunicationHistoryValidationError(
            "communication_history_event_missing_history"
        )
    return CommunicationHistoryResponse(history=_history_summary(history))


async def _validate_evidence_reference(
    payload: CommunicationHistoryRecordRequest,
    *,
    conn: Any,
) -> Mapping[str, Any]:
    evidence = await history_repo.get_delivery_evidence_for_history_for_update(
        communication_delivery_evidence_id=payload.communication_delivery_evidence_id,
        conn=conn,
    )
    if evidence is None:
        raise CommunicationHistoryValidationError(
            "communication_delivery_evidence_not_found"
        )
    if str(evidence["communication_intent_id"]) != payload.communication_intent_id:
        raise CommunicationHistoryValidationError(
            "communication_delivery_evidence_intent_mismatch"
        )
    return evidence


async def record_communication_history_in_transaction(
    payload: CommunicationHistoryRecordRequest,
    *,
    conn: Any,
) -> CommunicationHistoryResponse:
    request_fingerprint = _request_fingerprint(payload)
    evidence = await _validate_evidence_reference(payload, conn=conn)

    existing_event = await history_repo.get_history_event_by_request_id(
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

    existing_history = await history_repo.get_history_by_delivery_evidence_id(
        communication_delivery_evidence_id=payload.communication_delivery_evidence_id,
        conn=conn,
    )
    if existing_history is not None:
        raise CommunicationHistoryConflictError(
            "communication_history_duplicate_delivery_evidence"
        )

    history_row = await history_repo.insert_history_entry(
        communication_intent_id=payload.communication_intent_id,
        communication_campaign_id=evidence.get("communication_campaign_id"),
        communication_delivery_id=str(evidence["communication_delivery_id"]),
        communication_delivery_request_id=str(
            evidence["communication_delivery_request_id"]
        ),
        communication_delivery_evidence_id=payload.communication_delivery_evidence_id,
        communication_recipient_id=str(evidence["communication_recipient_id"]),
        subject_id=str(evidence["subject_id"]),
        channel_ref=str(evidence["channel_ref"]),
        history_event_type="delivery_evidence_recorded",
        history_event_state=str(evidence["evidence_state"]),
        history_event_reason=str(evidence["evidence_reason"]),
        correlation_ref=evidence.get("correlation_ref"),
        history_occurred_at=_history_occurred_at(evidence),
        history_metadata=_history_metadata(payload, evidence=evidence),
        request_id=payload.request_id,
        request_fingerprint=request_fingerprint,
        recorded_by_subject_id=payload.recorded_by_subject_id,
        conn=conn,
    )

    await history_repo.append_history_event(
        communication_history_id=str(history_row["communication_history_id"]),
        communication_intent_id=payload.communication_intent_id,
        event_type="history_recorded",
        actor_subject_id=payload.recorded_by_subject_id,
        request_id=payload.request_id,
        request_fingerprint=request_fingerprint,
        audit_metadata=_audit_metadata(payload, evidence=evidence),
        conn=conn,
    )

    return CommunicationHistoryResponse(history=_history_summary(history_row))


async def record_communication_history(
    payload: CommunicationHistoryRecordRequest,
) -> CommunicationHistoryResponse:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            response = await record_communication_history_in_transaction(
                payload,
                conn=conn,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    _emit_communication_history_event(
        event_type="recorded",
        result="accepted",
        communication_intent_id=response.history.communication_intent_id,
        communication_history_id=response.history.communication_history_id,
        history_event_state=response.history.history_event_state,
    )
    return response


async def list_communication_history_for_intent(
    *,
    communication_intent_id: str,
) -> CommunicationHistoryListResponse:
    normalized_intent_id = str(UUID(str(communication_intent_id)))
    rows = await history_repo.list_history_for_intent(
        communication_intent_id=normalized_intent_id,
    )
    ordered = sorted(rows, key=_history_sort_key)
    return CommunicationHistoryListResponse(
        history=tuple(_history_summary(row) for row in ordered)
    )


def read_communication_history_capabilities() -> (
    CommunicationHistoryCapabilityClassification
):
    return CommunicationHistoryCapabilityClassification()


__all__ = [
    "CommunicationHistoryConflictError",
    "CommunicationHistoryError",
    "CommunicationHistoryNotFoundError",
    "CommunicationHistoryValidationError",
    "list_communication_history_for_intent",
    "read_communication_history_capabilities",
    "record_communication_history",
    "record_communication_history_in_transaction",
]
