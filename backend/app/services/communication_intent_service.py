from __future__ import annotations

from datetime import datetime
import hashlib
import json
import logging
from typing import Any, Mapping
from uuid import UUID

from ..db import pool
from ..repositories import communication_intents as intent_repo
from ..schemas.communication_intents import (
    CommunicationIntentCapabilityClassification,
    CommunicationIntentCreateRequest,
    CommunicationIntentLifecycleTransitionRequest,
    CommunicationIntentMutationResponse,
    CommunicationIntentResponse,
    CommunicationIntentSummary,
)
from . import communication_governance_service


logger = logging.getLogger(__name__)

AUTHORITY_PHASE = "CP.3"
AUTHORITY_OWNER = "backend_communication_intent_authority"


class CommunicationIntentError(RuntimeError):
    pass


class CommunicationIntentNotFoundError(CommunicationIntentError):
    pass


class CommunicationIntentConflictError(CommunicationIntentError):
    pass


class CommunicationIntentValidationError(CommunicationIntentError, ValueError):
    pass


_TERMINAL_STATUSES = {
    "cancelled",
    "completed",
    "superseded",
    "expired",
    "failed",
}
_ALLOWED_TRANSITIONS = {
    "created": {"active", *_TERMINAL_STATUSES},
    "active": _TERMINAL_STATUSES,
}


def _jsonable(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, dict):
        return {str(key): _jsonable(value[key]) for key in sorted(value)}
    if isinstance(value, list):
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


def _source_reference_fingerprint(
    payload: CommunicationIntentCreateRequest,
) -> str:
    return _sha256_canonical(payload.source_reference)


def _request_fingerprint(payload: CommunicationIntentCreateRequest) -> str:
    return _sha256_canonical(
        {
            "source_product_type": payload.source_product_type,
            "source_product_id": payload.source_product_id,
            "source_reference": payload.source_reference,
            "intent_category": payload.intent_category,
            "intent_purpose": payload.intent_purpose,
            "priority_ref": payload.priority_ref,
            "policy_ref": payload.policy_ref,
            "template_family_ref": payload.template_family_ref,
        }
    )


def _transition_request_fingerprint(
    payload: CommunicationIntentLifecycleTransitionRequest,
) -> str:
    return _sha256_canonical(
        {
            "action": "communication_intent_lifecycle_transition",
            "next_lifecycle_status": payload.next_lifecycle_status,
            "reason_code": payload.reason_code,
        }
    )


def _id_set(records: tuple[Any, ...]) -> set[str]:
    return {str(record.id) for record in records}


def _validate_governance_references(
    payload: CommunicationIntentCreateRequest,
) -> None:
    catalog = communication_governance_service.read_governance_catalog()
    categories = _id_set(catalog.communication_categories)
    priorities = _id_set(catalog.communication_priorities)
    delivery_policies = _id_set(catalog.delivery_policy_references)
    template_families = _id_set(catalog.template_families)

    if payload.intent_category not in categories:
        raise CommunicationIntentValidationError(
            f"ungoverned communication category: {payload.intent_category}"
        )
    if payload.priority_ref not in priorities:
        raise CommunicationIntentValidationError(
            f"ungoverned communication priority: {payload.priority_ref}"
        )
    if payload.policy_ref not in delivery_policies:
        raise CommunicationIntentValidationError(
            f"ungoverned delivery policy reference: {payload.policy_ref}"
        )
    if (
        payload.template_family_ref is not None
        and payload.template_family_ref not in template_families
    ):
        raise CommunicationIntentValidationError(
            f"ungoverned template family reference: {payload.template_family_ref}"
        )


def _governance_refs(payload: CommunicationIntentCreateRequest) -> dict[str, Any]:
    policy_family_ref = payload.policy_ref.removeprefix("delivery_policy_ref.")
    return {
        "authority_phase": AUTHORITY_PHASE,
        "governance_version": communication_governance_service.read_governance_catalog().version,
        "intent_category": payload.intent_category,
        "priority_ref": payload.priority_ref,
        "policy_ref": payload.policy_ref,
        "policy_family_ref": policy_family_ref,
        "template_family_ref": payload.template_family_ref,
        "recipient_resolution": False,
        "channel_routing": False,
        "delivery": False,
        "delivery_evidence": False,
        "history": False,
        "recovery": False,
        "provider_authority": False,
        "frontend_authority": False,
    }


def _audit_metadata() -> dict[str, Any]:
    return {
        "authority_phase": AUTHORITY_PHASE,
        "communication_intent_identity": True,
        "recipient_resolution": False,
        "channel_routing": False,
        "delivery": False,
        "delivery_evidence": False,
        "history": False,
        "recovery": False,
        "provider_authority": False,
        "frontend_authority": False,
    }


def _intent_summary(row: Mapping[str, Any]) -> CommunicationIntentSummary:
    return CommunicationIntentSummary(
        communication_intent_id=str(row["communication_intent_id"]),
        source_product_type=str(row["source_product_type"]),
        source_product_id=row.get("source_product_id"),
        source_reference=dict(row.get("source_reference") or {}),
        source_reference_fingerprint=str(row["source_reference_fingerprint"]),
        intent_category=str(row["intent_category"]),
        intent_purpose=str(row["intent_purpose"]),
        priority_ref=str(row["priority_ref"]),
        policy_ref=str(row["policy_ref"]),
        template_family_ref=row.get("template_family_ref"),
        lifecycle_status=row["lifecycle_status"],
        governance_refs=dict(row.get("governance_refs") or {}),
        request_id=str(row["request_id"]),
        request_fingerprint=str(row["request_fingerprint"]),
        created_by_subject_id=row.get("created_by_subject_id"),
        updated_by_subject_id=row.get("updated_by_subject_id"),
        cancelled_at=row.get("cancelled_at"),
        completed_at=row.get("completed_at"),
        superseded_at=row.get("superseded_at"),
        expired_at=row.get("expired_at"),
        failed_at=row.get("failed_at"),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _emit_intent_event(
    *,
    event_type: str,
    result: str,
    communication_intent_id: str | None = None,
    source_product_type: str | None = None,
    lifecycle_status: str | None = None,
) -> None:
    logger.info(
        "communication_intent_%s",
        event_type,
        extra={
            "communication_intent": {
                "event_type": event_type,
                "result": result,
                "communication_intent_id": communication_intent_id,
                "source_product_type": source_product_type,
                "lifecycle_status": lifecycle_status,
                "authority_phase": AUTHORITY_PHASE,
                "recipient_resolution": False,
                "channel_routing": False,
                "delivery": False,
                "delivery_evidence": False,
                "history": False,
                "recovery": False,
                "provider_authority": False,
                "frontend_authority": False,
            }
        },
    )


def _ensure_transition_allowed(previous: str, next_status: str) -> None:
    if previous == next_status:
        return
    if previous in _TERMINAL_STATUSES:
        raise CommunicationIntentValidationError("communication_intent_terminal")
    if next_status not in _ALLOWED_TRANSITIONS.get(previous, set()):
        raise CommunicationIntentValidationError(
            f"communication_intent_transition_not_allowed:{previous}->{next_status}"
        )


async def create_communication_intent_in_transaction(
    payload: CommunicationIntentCreateRequest,
    *,
    conn: Any,
    communication_intent_id: str | None = None,
) -> CommunicationIntentMutationResponse:
    _validate_governance_references(payload)
    request_fingerprint = _request_fingerprint(payload)
    source_reference_fingerprint = _source_reference_fingerprint(payload)

    existing = await intent_repo.get_intent_by_source_request(
        source_product_type=payload.source_product_type,
        request_id=payload.request_id,
        conn=conn,
    )
    if existing is not None:
        if str(existing["request_fingerprint"]) != request_fingerprint:
            raise CommunicationIntentConflictError("communication_intent_request_conflict")
        return CommunicationIntentMutationResponse(
            communication_intent=_intent_summary(existing)
        )

    intent = await intent_repo.create_communication_intent(
        communication_intent_id=communication_intent_id,
        source_product_type=payload.source_product_type,
        source_product_id=payload.source_product_id,
        source_reference=_jsonable(payload.source_reference),
        source_reference_fingerprint=source_reference_fingerprint,
        intent_category=payload.intent_category,
        intent_purpose=payload.intent_purpose,
        priority_ref=payload.priority_ref,
        policy_ref=payload.policy_ref,
        template_family_ref=payload.template_family_ref,
        lifecycle_status="created",
        governance_refs=_governance_refs(payload),
        request_id=payload.request_id,
        request_fingerprint=request_fingerprint,
        created_by_subject_id=payload.created_by_subject_id,
        conn=conn,
    )
    await intent_repo.append_lifecycle_event(
        communication_intent_id=str(intent["communication_intent_id"]),
        event_type="intent_created",
        previous_lifecycle_status=None,
        next_lifecycle_status="created",
        actor_subject_id=payload.created_by_subject_id,
        reason_code=None,
        request_id=payload.request_id,
        request_fingerprint=request_fingerprint,
        audit_metadata=_audit_metadata(),
        conn=conn,
    )
    return CommunicationIntentMutationResponse(
        communication_intent=_intent_summary(intent)
    )


async def create_communication_intent(
    payload: CommunicationIntentCreateRequest,
) -> CommunicationIntentMutationResponse:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            response = await create_communication_intent_in_transaction(
                payload,
                conn=conn,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    _emit_intent_event(
        event_type="created",
        result="accepted",
        communication_intent_id=response.communication_intent.communication_intent_id,
        source_product_type=response.communication_intent.source_product_type,
        lifecycle_status=response.communication_intent.lifecycle_status,
    )
    return response


async def read_communication_intent(
    communication_intent_id: str,
) -> CommunicationIntentResponse:
    intent = await intent_repo.get_intent_by_id(
        communication_intent_id=communication_intent_id
    )
    if intent is None:
        raise CommunicationIntentNotFoundError("communication_intent_not_found")
    return CommunicationIntentResponse(communication_intent=_intent_summary(intent))


async def transition_communication_intent_lifecycle_in_transaction(
    communication_intent_id: str,
    payload: CommunicationIntentLifecycleTransitionRequest,
    *,
    conn: Any,
) -> CommunicationIntentMutationResponse:
    request_fingerprint = _transition_request_fingerprint(payload)
    intent = await intent_repo.get_intent_by_id_for_update(
        communication_intent_id=communication_intent_id,
        conn=conn,
    )
    if intent is None:
        raise CommunicationIntentNotFoundError("communication_intent_not_found")

    existing_event = await intent_repo.get_lifecycle_event_by_request_id(
        communication_intent_id=communication_intent_id,
        request_id=payload.request_id,
        conn=conn,
    )
    if existing_event is not None:
        if str(existing_event["request_fingerprint"]) != request_fingerprint:
            raise CommunicationIntentConflictError("communication_intent_request_conflict")
        return CommunicationIntentMutationResponse(
            communication_intent=_intent_summary(intent)
        )

    previous_status = str(intent["lifecycle_status"])
    next_status = str(payload.next_lifecycle_status)
    _ensure_transition_allowed(previous_status, next_status)

    if previous_status == next_status:
        return CommunicationIntentMutationResponse(
            communication_intent=_intent_summary(intent)
        )

    updated = await intent_repo.update_intent_lifecycle(
        communication_intent_id=communication_intent_id,
        next_lifecycle_status=next_status,
        updated_by_subject_id=payload.actor_subject_id,
        conn=conn,
    )
    if updated is None:
        raise CommunicationIntentNotFoundError("communication_intent_not_found")

    await intent_repo.append_lifecycle_event(
        communication_intent_id=communication_intent_id,
        event_type="intent_lifecycle_changed",
        previous_lifecycle_status=previous_status,
        next_lifecycle_status=next_status,
        actor_subject_id=payload.actor_subject_id,
        reason_code=payload.reason_code,
        request_id=payload.request_id,
        request_fingerprint=request_fingerprint,
        audit_metadata=_audit_metadata(),
        conn=conn,
    )
    return CommunicationIntentMutationResponse(
        communication_intent=_intent_summary(updated)
    )


async def transition_communication_intent_lifecycle(
    communication_intent_id: str,
    payload: CommunicationIntentLifecycleTransitionRequest,
) -> CommunicationIntentMutationResponse:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            response = await transition_communication_intent_lifecycle_in_transaction(
                communication_intent_id,
                payload,
                conn=conn,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    _emit_intent_event(
        event_type="lifecycle_changed",
        result="accepted",
        communication_intent_id=response.communication_intent.communication_intent_id,
        source_product_type=response.communication_intent.source_product_type,
        lifecycle_status=response.communication_intent.lifecycle_status,
    )
    return response


def communication_intent_capability_classification() -> tuple[
    CommunicationIntentCapabilityClassification,
    ...,
]:
    return (
        CommunicationIntentCapabilityClassification(
            id="communication_intent.identity_runtime",
            capability_kind="runtime",
            authority_owner=AUTHORITY_OWNER,
            authority_phase=AUTHORITY_PHASE,
        ),
        CommunicationIntentCapabilityClassification(
            id="communication_intent.lifecycle_runtime",
            capability_kind="lifecycle",
            authority_owner=AUTHORITY_OWNER,
            authority_phase=AUTHORITY_PHASE,
        ),
        CommunicationIntentCapabilityClassification(
            id="communication_intent.audit_runtime",
            capability_kind="audit",
            authority_owner=AUTHORITY_OWNER,
            authority_phase=AUTHORITY_PHASE,
        ),
    )


__all__ = [
    "CommunicationIntentConflictError",
    "CommunicationIntentError",
    "CommunicationIntentNotFoundError",
    "CommunicationIntentValidationError",
    "communication_intent_capability_classification",
    "create_communication_intent",
    "create_communication_intent_in_transaction",
    "read_communication_intent",
    "transition_communication_intent_lifecycle",
    "transition_communication_intent_lifecycle_in_transaction",
]
