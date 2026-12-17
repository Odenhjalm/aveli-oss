from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
import hashlib
import json
import logging
from typing import Any
from uuid import UUID

from ..db import pool
from ..repositories import communication_delivery as delivery_repo
from ..repositories import communication_delivery_evidence as evidence_repo
from ..schemas.communication_delivery_evidence import (
    CommunicationDeliveryEvidenceCapabilityClassification,
    CommunicationDeliveryEvidenceRecordRequest,
    CommunicationDeliveryEvidenceResponse,
    CommunicationDeliveryEvidenceSummary,
)


logger = logging.getLogger(__name__)

AUTHORITY_PHASE = "CP.10"
AUTHORITY_OWNER = "backend_delivery_evidence_authority"

_HANDOFF_STATE_TO_EVIDENCE_STATE = {
    "prepared": "provider_handoff_prepared",
    "deferred": "provider_handoff_deferred",
    "blocked": "provider_handoff_blocked",
    "unsupported": "provider_handoff_unsupported",
    "adapter_inactive": "provider_handoff_adapter_inactive",
}


class CommunicationDeliveryEvidenceError(RuntimeError):
    pass


class CommunicationDeliveryEvidenceConflictError(CommunicationDeliveryEvidenceError):
    pass


class CommunicationDeliveryEvidenceNotFoundError(CommunicationDeliveryEvidenceError):
    pass


class CommunicationDeliveryEvidenceValidationError(
    CommunicationDeliveryEvidenceError,
    ValueError,
):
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


def _request_fingerprint(payload: CommunicationDeliveryEvidenceRecordRequest) -> str:
    return _sha256_canonical(
        {
            "action": "record_communication_delivery_evidence",
            "communication_intent_id": payload.communication_intent_id,
            "communication_delivery_id": payload.communication_delivery_id,
            "communication_delivery_request_id": (
                payload.communication_delivery_request_id
            ),
            "communication_provider_adapter_handoff_id": (
                payload.communication_provider_adapter_handoff_id
            ),
            "evidence_source_kind": payload.evidence_source_kind,
            "evidence_source_ref": payload.evidence_source_ref,
            "evidence_signal_kind": payload.evidence_signal_kind,
            "evidence_state": payload.evidence_state,
            "evidence_reason": payload.evidence_reason,
            "provider_adapter_ref": payload.provider_adapter_ref,
            "provider_message_ref": payload.provider_message_ref,
            "correlation_ref": payload.correlation_ref,
            "provider_event_at": payload.provider_event_at,
            "evidence_observed_at": payload.evidence_observed_at,
            "evidence_metadata": payload.evidence_metadata,
        }
    )


def _evidence_summary(row: Mapping[str, Any]) -> CommunicationDeliveryEvidenceSummary:
    return CommunicationDeliveryEvidenceSummary(
        communication_delivery_evidence_id=str(
            row["communication_delivery_evidence_id"]
        ),
        communication_delivery_id=str(row["communication_delivery_id"]),
        communication_delivery_request_id=str(
            row["communication_delivery_request_id"]
        ),
        communication_intent_id=str(row["communication_intent_id"]),
        communication_provider_adapter_handoff_id=row.get(
            "communication_provider_adapter_handoff_id"
        ),
        provider_adapter_ref=row.get("provider_adapter_ref"),
        channel_ref=str(row["channel_ref"]),
        evidence_state=str(row["evidence_state"]),
        evidence_lifecycle_state=str(row["evidence_lifecycle_state"]),
        evidence_source_kind=str(row["evidence_source_kind"]),
        evidence_source_ref=str(row["evidence_source_ref"]),
        evidence_signal_kind=str(row["evidence_signal_kind"]),
        evidence_reason=str(row["evidence_reason"]),
        provider_message_ref=row.get("provider_message_ref"),
        correlation_ref=row.get("correlation_ref"),
        provider_event_at=row.get("provider_event_at"),
        evidence_observed_at=row.get("evidence_observed_at"),
        evidence_metadata=dict(row.get("evidence_metadata") or {}),
        request_id=str(row["request_id"]),
        request_fingerprint=str(row["request_fingerprint"]),
        recorded_by_subject_id=row.get("recorded_by_subject_id"),
        recorded_at=row["recorded_at"],
        created_at=row["created_at"],
    )


def _evidence_metadata(
    payload: CommunicationDeliveryEvidenceRecordRequest,
    *,
    delivery: Mapping[str, Any],
    delivery_request: Mapping[str, Any],
    handoff: Mapping[str, Any] | None,
) -> dict[str, Any]:
    return {
        **_jsonable(payload.evidence_metadata),
        "authority_phase": AUTHORITY_PHASE,
        "authority_owner": AUTHORITY_OWNER,
        "delivery_evidence_authority": True,
        "objective_evidence_only": True,
        "communication_delivery_id": str(delivery["communication_delivery_id"]),
        "communication_delivery_request_id": str(
            delivery_request["communication_delivery_request_id"]
        ),
        "communication_intent_id": payload.communication_intent_id,
        "channel_ref": str(delivery_request["channel_ref"]),
        "provider_adapter_handoff_consumed": handoff is not None,
        "provider_output_subordinate": payload.evidence_source_kind
        in {"provider_signal", "provider_adapter_handoff"},
        "provider_response_subordinate": payload.evidence_source_kind
        == "provider_signal",
        "delivery_current_state_mutation": False,
        "failure_classification": False,
        "history_authority": False,
        "retry_authority": False,
        "recovery_authority": False,
        "projection_authority": False,
        "transport_send": False,
        "frontend_authority": False,
    }


def _audit_metadata(payload: CommunicationDeliveryEvidenceRecordRequest) -> dict[str, Any]:
    return {
        "authority_phase": AUTHORITY_PHASE,
        "delivery_evidence_authority": True,
        "objective_evidence_only": True,
        "evidence_recorded_once": True,
        "provider_output_subordinate": payload.evidence_source_kind
        in {"provider_signal", "provider_adapter_handoff"},
        "delivery_current_state_mutation": False,
        "failure_classification": False,
        "history_authority": False,
        "retry_authority": False,
        "recovery_authority": False,
        "projection_authority": False,
        "transport_send": False,
        "frontend_authority": False,
    }


def _emit_delivery_evidence_event(
    *,
    event_type: str,
    result: str,
    communication_intent_id: str | None = None,
    communication_delivery_id: str | None = None,
    evidence_state: str | None = None,
) -> None:
    logger.info(
        "communication_delivery_evidence_%s",
        event_type,
        extra={
            "communication_delivery_evidence": {
                "event_type": event_type,
                "result": result,
                "communication_intent_id": communication_intent_id,
                "communication_delivery_id": communication_delivery_id,
                "evidence_state": evidence_state,
                "authority_phase": AUTHORITY_PHASE,
                "objective_evidence_only": True,
                "failure_classification": False,
                "history_authority": False,
                "retry_authority": False,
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
) -> CommunicationDeliveryEvidenceResponse:
    if str(event["request_fingerprint"]) != request_fingerprint:
        raise CommunicationDeliveryEvidenceConflictError(
            "communication_delivery_evidence_request_conflict"
        )

    evidence = await evidence_repo.get_evidence_by_id(
        communication_delivery_evidence_id=str(
            event["communication_delivery_evidence_id"]
        ),
        conn=conn,
    )
    if evidence is None:
        raise CommunicationDeliveryEvidenceValidationError(
            "communication_delivery_evidence_event_missing_evidence"
        )
    return CommunicationDeliveryEvidenceResponse(evidence=_evidence_summary(evidence))


async def _validate_references(
    payload: CommunicationDeliveryEvidenceRecordRequest,
    *,
    conn: Any,
) -> tuple[Mapping[str, Any], Mapping[str, Any], Mapping[str, Any] | None]:
    delivery = await delivery_repo.get_delivery_by_intent_for_update(
        communication_intent_id=payload.communication_intent_id,
        conn=conn,
    )
    if delivery is None:
        raise CommunicationDeliveryEvidenceValidationError(
            "communication_delivery_not_found"
        )
    if (
        payload.communication_delivery_id is not None
        and str(delivery["communication_delivery_id"])
        != payload.communication_delivery_id
    ):
        raise CommunicationDeliveryEvidenceValidationError(
            "communication_delivery_mismatch"
        )

    delivery_request = await evidence_repo.get_delivery_request_for_update(
        communication_delivery_request_id=payload.communication_delivery_request_id,
        conn=conn,
    )
    if delivery_request is None:
        raise CommunicationDeliveryEvidenceValidationError(
            "communication_delivery_request_not_found"
        )
    if (
        str(delivery_request["communication_delivery_id"])
        != str(delivery["communication_delivery_id"])
        or str(delivery_request["communication_intent_id"])
        != payload.communication_intent_id
    ):
        raise CommunicationDeliveryEvidenceValidationError(
            "communication_delivery_request_mismatch"
        )

    handoff = None
    if payload.communication_provider_adapter_handoff_id is not None:
        handoff = await evidence_repo.get_provider_adapter_handoff_for_update(
            communication_provider_adapter_handoff_id=(
                payload.communication_provider_adapter_handoff_id
            ),
            conn=conn,
        )
        if handoff is None:
            raise CommunicationDeliveryEvidenceValidationError(
                "communication_provider_adapter_handoff_not_found"
            )
        if (
            str(handoff["communication_delivery_id"])
            != str(delivery["communication_delivery_id"])
            or str(handoff["communication_delivery_request_id"])
            != payload.communication_delivery_request_id
            or str(handoff["communication_intent_id"])
            != payload.communication_intent_id
        ):
            raise CommunicationDeliveryEvidenceValidationError(
                "communication_provider_adapter_handoff_mismatch"
            )
        if (
            payload.provider_adapter_ref is not None
            and str(handoff["provider_adapter_ref"]) != payload.provider_adapter_ref
        ):
            raise CommunicationDeliveryEvidenceValidationError(
                "communication_provider_adapter_ref_mismatch"
            )

    if (
        payload.evidence_source_kind == "provider_adapter_handoff"
        and handoff is None
    ):
        raise CommunicationDeliveryEvidenceValidationError(
            "provider_adapter_handoff_evidence_requires_handoff"
        )

    if payload.evidence_source_kind == "provider_adapter_handoff" and handoff:
        expected_state = _HANDOFF_STATE_TO_EVIDENCE_STATE[str(handoff["handoff_state"])]
        if payload.evidence_state != expected_state:
            raise CommunicationDeliveryEvidenceValidationError(
                "provider_adapter_handoff_state_mismatch"
            )

    return delivery, delivery_request, handoff


async def record_delivery_evidence_in_transaction(
    payload: CommunicationDeliveryEvidenceRecordRequest,
    *,
    conn: Any,
) -> CommunicationDeliveryEvidenceResponse:
    request_fingerprint = _request_fingerprint(payload)
    delivery, delivery_request, handoff = await _validate_references(
        payload,
        conn=conn,
    )
    existing_event = await evidence_repo.get_evidence_event_by_request_id(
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

    existing_evidence = await evidence_repo.get_evidence_by_source_identity(
        communication_delivery_request_id=payload.communication_delivery_request_id,
        evidence_state=payload.evidence_state,
        evidence_source_kind=payload.evidence_source_kind,
        evidence_source_ref=payload.evidence_source_ref,
        conn=conn,
    )
    if existing_evidence is not None:
        raise CommunicationDeliveryEvidenceConflictError(
            "communication_delivery_evidence_duplicate_source"
        )

    provider_adapter_ref = payload.provider_adapter_ref
    if provider_adapter_ref is None and handoff is not None:
        provider_adapter_ref = str(handoff["provider_adapter_ref"])

    evidence_row = await evidence_repo.insert_delivery_evidence(
        communication_delivery_id=str(delivery["communication_delivery_id"]),
        communication_delivery_request_id=payload.communication_delivery_request_id,
        communication_intent_id=payload.communication_intent_id,
        communication_provider_adapter_handoff_id=(
            payload.communication_provider_adapter_handoff_id
        ),
        provider_adapter_ref=provider_adapter_ref,
        channel_ref=str(delivery_request["channel_ref"]),
        evidence_state=payload.evidence_state,
        evidence_source_kind=payload.evidence_source_kind,
        evidence_source_ref=payload.evidence_source_ref,
        evidence_signal_kind=payload.evidence_signal_kind,
        evidence_reason=payload.evidence_reason,
        provider_message_ref=payload.provider_message_ref,
        correlation_ref=payload.correlation_ref,
        provider_event_at=payload.provider_event_at,
        evidence_observed_at=payload.evidence_observed_at,
        evidence_metadata=_evidence_metadata(
            payload,
            delivery=delivery,
            delivery_request=delivery_request,
            handoff=handoff,
        ),
        request_id=payload.request_id,
        request_fingerprint=request_fingerprint,
        recorded_by_subject_id=payload.recorded_by_subject_id,
        conn=conn,
    )

    await evidence_repo.append_delivery_evidence_event(
        communication_delivery_evidence_id=str(
            evidence_row["communication_delivery_evidence_id"]
        ),
        communication_delivery_id=str(delivery["communication_delivery_id"]),
        communication_delivery_request_id=payload.communication_delivery_request_id,
        communication_intent_id=payload.communication_intent_id,
        event_type="evidence_recorded",
        evidence_state=payload.evidence_state,
        actor_subject_id=payload.recorded_by_subject_id,
        request_id=payload.request_id,
        request_fingerprint=request_fingerprint,
        audit_metadata=_audit_metadata(payload),
        conn=conn,
    )

    return CommunicationDeliveryEvidenceResponse(evidence=_evidence_summary(evidence_row))


async def record_delivery_evidence(
    payload: CommunicationDeliveryEvidenceRecordRequest,
) -> CommunicationDeliveryEvidenceResponse:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            response = await record_delivery_evidence_in_transaction(
                payload,
                conn=conn,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    _emit_delivery_evidence_event(
        event_type="recorded",
        result="accepted",
        communication_intent_id=response.evidence.communication_intent_id,
        communication_delivery_id=response.evidence.communication_delivery_id,
        evidence_state=response.evidence.evidence_state,
    )
    return response


def read_communication_delivery_evidence_capabilities() -> (
    CommunicationDeliveryEvidenceCapabilityClassification
):
    return CommunicationDeliveryEvidenceCapabilityClassification()


__all__ = [
    "CommunicationDeliveryEvidenceConflictError",
    "CommunicationDeliveryEvidenceError",
    "CommunicationDeliveryEvidenceNotFoundError",
    "CommunicationDeliveryEvidenceValidationError",
    "record_delivery_evidence",
    "record_delivery_evidence_in_transaction",
    "read_communication_delivery_evidence_capabilities",
]
