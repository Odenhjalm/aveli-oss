from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
import hashlib
import json
import logging
from typing import Any
from uuid import UUID

from ..db import pool
from ..repositories import communication_projection as projection_repo
from ..schemas.communication_projection import (
    CommunicationProjectionCapabilityClassification,
    CommunicationProjectionCreateRequest,
    CommunicationProjectionListResponse,
    CommunicationProjectionResponse,
    CommunicationProjectionSummary,
)


logger = logging.getLogger(__name__)

AUTHORITY_PHASE = "CP.13"
AUTHORITY_OWNER = "backend_communication_projection_authority"


class CommunicationProjectionError(RuntimeError):
    pass


class CommunicationProjectionConflictError(CommunicationProjectionError):
    pass


class CommunicationProjectionNotFoundError(CommunicationProjectionError):
    pass


class CommunicationProjectionValidationError(CommunicationProjectionError, ValueError):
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


def _request_fingerprint(payload: CommunicationProjectionCreateRequest) -> str:
    return _sha256_canonical(
        {
            "action": "create_communication_projection",
            "communication_intent_id": payload.communication_intent_id,
            "communication_history_id": payload.communication_history_id,
            "surface_ref": payload.surface_ref,
            "projection_context_ref": payload.projection_context_ref,
            "projection_lifecycle_state": payload.projection_lifecycle_state,
            "visibility_state": payload.visibility_state,
            "presentation_state": payload.presentation_state,
            "projection_reason": payload.projection_reason,
            "projection_metadata": payload.projection_metadata,
        }
    )


def _projection_summary(row: Mapping[str, Any]) -> CommunicationProjectionSummary:
    return CommunicationProjectionSummary(
        communication_projection_id=str(row["communication_projection_id"]),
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
        communication_retry_id=row.get("communication_retry_id"),
        communication_recovery_id=row.get("communication_recovery_id"),
        communication_recovery_action_id=row.get("communication_recovery_action_id"),
        communication_recipient_id=str(row["communication_recipient_id"]),
        subject_id=str(row["subject_id"]),
        channel_ref=str(row["channel_ref"]),
        surface_ref=str(row["surface_ref"]),
        projection_context_ref=str(row["projection_context_ref"]),
        projection_sequence=int(row["projection_sequence"]),
        intent_projection_sequence=int(row["intent_projection_sequence"]),
        surface_projection_sequence=int(row["surface_projection_sequence"]),
        projection_lifecycle_state=str(row["projection_lifecycle_state"]),
        visibility_state=str(row["visibility_state"]),
        presentation_state=str(row["presentation_state"]),
        projection_reason=str(row["projection_reason"]),
        source_history_event_state=str(row["source_history_event_state"]),
        source_evidence_state=str(row["source_evidence_state"]),
        retry_lifecycle_state=row.get("retry_lifecycle_state"),
        recovery_lifecycle_state=row.get("recovery_lifecycle_state"),
        recovery_action_state=row.get("recovery_action_state"),
        correlation_ref=row.get("correlation_ref"),
        projection_metadata=dict(row.get("projection_metadata") or {}),
        request_id=str(row["request_id"]),
        request_fingerprint=str(row["request_fingerprint"]),
        projected_by_subject_id=row.get("projected_by_subject_id"),
        projected_at=row["projected_at"],
        created_at=row["created_at"],
    )


def _projection_metadata(
    payload: CommunicationProjectionCreateRequest,
    *,
    context: Mapping[str, Any],
) -> dict[str, Any]:
    return {
        **_jsonable(payload.projection_metadata),
        "authority_phase": AUTHORITY_PHASE,
        "authority_owner": AUTHORITY_OWNER,
        "communication_projection_authority": True,
        "projection_identity": True,
        "projection_composition": True,
        "projection_visibility": True,
        "projection_presentation_state": True,
        "projection_lifecycle": True,
        "surface_safe_representation": True,
        "product_surface_consumption_boundary": True,
        "surface_ref": payload.surface_ref,
        "projection_context_ref": payload.projection_context_ref,
        "history_input": True,
        "delivery_evidence_input": True,
        "retry_input": context.get("communication_retry_id") is not None,
        "recovery_input": context.get("communication_recovery_id") is not None,
        "communication_intent_truth": False,
        "communication_campaign_truth": False,
        "recipient_resolution": False,
        "channel_routing": False,
        "delivery_truth": False,
        "delivery_evidence_truth": False,
        "history_truth": False,
        "retry_truth": False,
        "recovery_truth": False,
        "provider_truth": False,
        "transport_send": False,
        "template_rendering": False,
        "analytics": False,
        "dashboard": False,
        "source_product_truth": False,
        "frontend_authority": False,
    }


def _audit_metadata(
    payload: CommunicationProjectionCreateRequest,
    *,
    context: Mapping[str, Any],
) -> dict[str, Any]:
    return {
        "authority_phase": AUTHORITY_PHASE,
        "communication_projection_authority": True,
        "projection_created_once": True,
        "projection_identity": True,
        "projection_composition": True,
        "product_surface_consumption_boundary": True,
        "surface_ref": payload.surface_ref,
        "projection_context_ref": payload.projection_context_ref,
        "source_history_event_state": str(context["history_event_state"]),
        "source_evidence_state": str(context["evidence_state"]),
        "history_mutation": False,
        "evidence_mutation": False,
        "retry_mutation": False,
        "recovery_mutation": False,
        "communication_intent_truth": False,
        "delivery_truth": False,
        "provider_truth": False,
        "transport_send": False,
        "source_product_truth": False,
        "frontend_authority": False,
        "request_id": payload.request_id,
    }


def _emit_communication_projection_event(
    *,
    event_type: str,
    result: str,
    communication_intent_id: str | None = None,
    communication_projection_id: str | None = None,
    surface_ref: str | None = None,
) -> None:
    logger.info(
        "communication_projection_%s",
        event_type,
        extra={
            "communication_projection": {
                "event_type": event_type,
                "result": result,
                "communication_intent_id": communication_intent_id,
                "communication_projection_id": communication_projection_id,
                "surface_ref": surface_ref,
                "authority_phase": AUTHORITY_PHASE,
                "communication_projection_authority": True,
                "history_mutation": False,
                "evidence_mutation": False,
                "retry_mutation": False,
                "recovery_mutation": False,
                "communication_intent_truth": False,
                "delivery_truth": False,
                "provider_truth": False,
                "transport_send": False,
                "source_product_truth": False,
                "frontend_authority": False,
            }
        },
    )


async def _idempotent_response_from_event(
    event: Mapping[str, Any],
    *,
    request_fingerprint: str,
    conn: Any,
) -> CommunicationProjectionResponse:
    if str(event["request_fingerprint"]) != request_fingerprint:
        raise CommunicationProjectionConflictError(
            "communication_projection_request_conflict"
        )

    projection = await projection_repo.get_projection_by_id(
        communication_projection_id=str(event["communication_projection_id"]),
        conn=conn,
    )
    if projection is None:
        raise CommunicationProjectionValidationError(
            "communication_projection_event_missing_projection"
        )
    return CommunicationProjectionResponse(
        projection=_projection_summary(projection)
    )


async def _validate_projection_context(
    payload: CommunicationProjectionCreateRequest,
    *,
    conn: Any,
) -> Mapping[str, Any]:
    context = await projection_repo.get_projection_context(
        communication_history_id=payload.communication_history_id,
        conn=conn,
    )
    if context is None:
        raise CommunicationProjectionValidationError("communication_history_not_found")
    if str(context["communication_intent_id"]) != payload.communication_intent_id:
        raise CommunicationProjectionValidationError(
            "communication_projection_history_intent_mismatch"
        )
    return context


async def create_communication_projection_in_transaction(
    payload: CommunicationProjectionCreateRequest,
    *,
    conn: Any,
) -> CommunicationProjectionResponse:
    request_fingerprint = _request_fingerprint(payload)
    context = await _validate_projection_context(payload, conn=conn)

    existing_event = await projection_repo.get_projection_event_by_request_id(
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

    existing_projection = (
        await projection_repo.get_projection_by_history_surface_context(
            communication_history_id=payload.communication_history_id,
            surface_ref=payload.surface_ref,
            projection_context_ref=payload.projection_context_ref,
            conn=conn,
        )
    )
    if existing_projection is not None:
        raise CommunicationProjectionConflictError(
            "communication_projection_duplicate_surface_context"
        )

    projection = await projection_repo.insert_projection(
        communication_intent_id=payload.communication_intent_id,
        communication_campaign_id=context.get("communication_campaign_id"),
        communication_delivery_id=str(context["communication_delivery_id"]),
        communication_delivery_request_id=str(
            context["communication_delivery_request_id"]
        ),
        communication_delivery_evidence_id=str(
            context["communication_delivery_evidence_id"]
        ),
        communication_history_id=payload.communication_history_id,
        communication_retry_id=context.get("communication_retry_id"),
        communication_recovery_id=context.get("communication_recovery_id"),
        communication_recovery_action_id=context.get(
            "communication_recovery_action_id"
        ),
        communication_recipient_id=str(context["communication_recipient_id"]),
        subject_id=str(context["subject_id"]),
        channel_ref=str(context["channel_ref"]),
        surface_ref=payload.surface_ref,
        projection_context_ref=payload.projection_context_ref,
        projection_lifecycle_state=payload.projection_lifecycle_state,
        visibility_state=payload.visibility_state,
        presentation_state=payload.presentation_state,
        projection_reason=payload.projection_reason,
        source_history_event_state=str(context["history_event_state"]),
        source_evidence_state=str(context["evidence_state"]),
        retry_lifecycle_state=context.get("retry_lifecycle_state"),
        recovery_lifecycle_state=context.get("recovery_lifecycle_state"),
        recovery_action_state=context.get("recovery_action_state"),
        correlation_ref=context.get("correlation_ref"),
        projection_metadata=_projection_metadata(payload, context=context),
        request_id=payload.request_id,
        request_fingerprint=request_fingerprint,
        projected_by_subject_id=payload.projected_by_subject_id,
        conn=conn,
    )
    await projection_repo.append_projection_event(
        communication_projection_id=str(projection["communication_projection_id"]),
        communication_intent_id=payload.communication_intent_id,
        event_type="projection_created",
        actor_subject_id=payload.projected_by_subject_id,
        request_id=payload.request_id,
        request_fingerprint=request_fingerprint,
        audit_metadata=_audit_metadata(payload, context=context),
        conn=conn,
    )
    return CommunicationProjectionResponse(
        projection=_projection_summary(projection)
    )


async def create_communication_projection(
    payload: CommunicationProjectionCreateRequest,
) -> CommunicationProjectionResponse:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            response = await create_communication_projection_in_transaction(
                payload,
                conn=conn,
            )
        except Exception:
            await conn.rollback()
            _emit_communication_projection_event(
                event_type="create",
                result="failed",
                communication_intent_id=payload.communication_intent_id,
                surface_ref=payload.surface_ref,
            )
            raise
        await conn.commit()
    _emit_communication_projection_event(
        event_type="create",
        result="accepted",
        communication_intent_id=response.projection.communication_intent_id,
        communication_projection_id=response.projection.communication_projection_id,
        surface_ref=response.projection.surface_ref,
    )
    return response


async def list_communication_projections_for_surface(
    *,
    surface_ref: str,
    projection_context_ref: str | None = None,
    limit: int = 100,
) -> CommunicationProjectionListResponse:
    rows = await projection_repo.list_projections_for_surface(
        surface_ref=surface_ref,
        projection_context_ref=projection_context_ref,
        limit=limit,
    )
    return CommunicationProjectionListResponse(
        projections=tuple(_projection_summary(row) for row in rows)
    )


def read_communication_projection_capabilities() -> (
    CommunicationProjectionCapabilityClassification
):
    return CommunicationProjectionCapabilityClassification()


__all__ = [
    "CommunicationProjectionConflictError",
    "CommunicationProjectionError",
    "CommunicationProjectionNotFoundError",
    "CommunicationProjectionValidationError",
    "create_communication_projection",
    "create_communication_projection_in_transaction",
    "list_communication_projections_for_surface",
    "read_communication_projection_capabilities",
]
