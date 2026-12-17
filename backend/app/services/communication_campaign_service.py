from __future__ import annotations

from datetime import datetime
import hashlib
import json
import logging
from typing import Any, Mapping
from uuid import UUID

from ..db import pool
from ..repositories import communication_campaigns as campaign_repo
from ..repositories import communication_intents as intent_repo
from ..schemas.communication_campaigns import (
    CommunicationCampaignCapabilityClassification,
    CommunicationCampaignCreateRequest,
    CommunicationCampaignIntentLinkRequest,
    CommunicationCampaignIntentMembershipMutationResponse,
    CommunicationCampaignIntentMembershipSummary,
    CommunicationCampaignLifecycleTransitionRequest,
    CommunicationCampaignMutationResponse,
    CommunicationCampaignResponse,
    CommunicationCampaignSummary,
)
from . import communication_governance_service


logger = logging.getLogger(__name__)

AUTHORITY_PHASE = "CP.4"
AUTHORITY_OWNER = "backend_communication_campaign_authority"


class CommunicationCampaignError(RuntimeError):
    pass


class CommunicationCampaignNotFoundError(CommunicationCampaignError):
    pass


class CommunicationCampaignConflictError(CommunicationCampaignError):
    pass


class CommunicationCampaignValidationError(CommunicationCampaignError, ValueError):
    pass


_TERMINAL_STATUSES = {
    "completed",
    "cancelled",
    "expired",
    "superseded",
    "failed",
}
_ALLOWED_TRANSITIONS = {
    "draft": {"scheduled", "active", "cancelled", "expired", "superseded", "failed", "archived"},
    "scheduled": {"active", "paused", "cancelled", "expired", "superseded", "failed", "archived"},
    "active": {"paused", *_TERMINAL_STATUSES},
    "paused": {"active", *_TERMINAL_STATUSES},
    "completed": {"archived"},
    "cancelled": {"archived"},
    "expired": {"archived"},
    "superseded": {"archived"},
    "failed": {"archived"},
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


def _source_reference_fingerprint(payload: CommunicationCampaignCreateRequest) -> str:
    return _sha256_canonical(payload.source_reference)


def _campaign_request_fingerprint(payload: CommunicationCampaignCreateRequest) -> str:
    return _sha256_canonical(
        {
            "source_product_type": payload.source_product_type,
            "source_product_id": payload.source_product_id,
            "source_reference": payload.source_reference,
            "campaign_category": payload.campaign_category,
            "objective": payload.objective,
            "priority_ref": payload.priority_ref,
            "policy_ref": payload.policy_ref,
            "schedule_kind": payload.schedule_kind,
            "schedule_anchor_at": payload.schedule_anchor_at,
            "schedule_end_at": payload.schedule_end_at,
            "cadence": payload.cadence,
            "recurrence": payload.recurrence,
            "sequencing": payload.sequencing,
            "success_criteria": payload.success_criteria,
            "reporting_refs": payload.reporting_refs,
            "analytics_refs": payload.analytics_refs,
            "audience_refs": payload.audience_refs,
            "campaign_metadata": payload.campaign_metadata,
        }
    )


def _transition_request_fingerprint(
    payload: CommunicationCampaignLifecycleTransitionRequest,
) -> str:
    return _sha256_canonical(
        {
            "action": "communication_campaign_lifecycle_transition",
            "next_lifecycle_status": payload.next_lifecycle_status,
            "reason_code": payload.reason_code,
        }
    )


def _intent_link_request_fingerprint(
    payload: CommunicationCampaignIntentLinkRequest,
) -> str:
    return _sha256_canonical(
        {
            "action": "communication_campaign_intent_link",
            "communication_intent_id": payload.communication_intent_id,
            "orchestration_role": payload.orchestration_role,
            "sequence_position": payload.sequence_position,
            "sequence_key": payload.sequence_key,
            "orchestration_metadata": payload.orchestration_metadata,
        }
    )


def _id_set(records: tuple[Any, ...]) -> set[str]:
    return {str(record.id) for record in records}


def _validate_governance_references(
    payload: CommunicationCampaignCreateRequest,
) -> None:
    catalog = communication_governance_service.read_governance_catalog()
    categories = _id_set(catalog.communication_categories)
    priorities = _id_set(catalog.communication_priorities)
    delivery_policies = _id_set(catalog.delivery_policy_references)

    if payload.campaign_category not in categories:
        raise CommunicationCampaignValidationError(
            f"ungoverned campaign category: {payload.campaign_category}"
        )
    if payload.priority_ref not in priorities:
        raise CommunicationCampaignValidationError(
            f"ungoverned communication priority: {payload.priority_ref}"
        )
    if payload.policy_ref not in delivery_policies:
        raise CommunicationCampaignValidationError(
            f"ungoverned delivery policy reference: {payload.policy_ref}"
        )


def _governance_refs(payload: CommunicationCampaignCreateRequest) -> dict[str, Any]:
    policy_family_ref = payload.policy_ref.removeprefix("delivery_policy_ref.")
    return {
        "authority_phase": AUTHORITY_PHASE,
        "governance_version": communication_governance_service.read_governance_catalog().version,
        "campaign_category": payload.campaign_category,
        "priority_ref": payload.priority_ref,
        "policy_ref": payload.policy_ref,
        "policy_family_ref": policy_family_ref,
        "campaign_orchestration": True,
        "communication_intent_truth": False,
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
        "communication_campaign_identity": True,
        "campaign_orchestration": True,
        "communication_intent_truth": False,
        "recipient_resolution": False,
        "channel_routing": False,
        "delivery": False,
        "delivery_evidence": False,
        "history": False,
        "recovery": False,
        "provider_authority": False,
        "frontend_authority": False,
    }


def _initial_progress_state() -> dict[str, Any]:
    return {
        "intents_grouped": 0,
        "campaign_completion": "not_started",
        "recipient_resolution": False,
        "channel_routing": False,
        "delivery": False,
    }


def _campaign_summary(row: Mapping[str, Any]) -> CommunicationCampaignSummary:
    return CommunicationCampaignSummary(
        communication_campaign_id=str(row["communication_campaign_id"]),
        source_product_type=str(row["source_product_type"]),
        source_product_id=row.get("source_product_id"),
        source_reference=dict(row.get("source_reference") or {}),
        source_reference_fingerprint=str(row["source_reference_fingerprint"]),
        campaign_category=str(row["campaign_category"]),
        objective=str(row["objective"]),
        priority_ref=str(row["priority_ref"]),
        policy_ref=str(row["policy_ref"]),
        schedule_kind=row["schedule_kind"],
        schedule_anchor_at=row.get("schedule_anchor_at"),
        schedule_end_at=row.get("schedule_end_at"),
        cadence=dict(row.get("cadence") or {}),
        recurrence=dict(row.get("recurrence") or {}),
        sequencing=dict(row.get("sequencing") or {}),
        success_criteria=dict(row.get("success_criteria") or {}),
        reporting_refs=dict(row.get("reporting_refs") or {}),
        analytics_refs=dict(row.get("analytics_refs") or {}),
        audience_refs=dict(row.get("audience_refs") or {}),
        campaign_metadata=dict(row.get("campaign_metadata") or {}),
        progress_state=dict(row.get("progress_state") or {}),
        lifecycle_status=row["lifecycle_status"],
        governance_refs=dict(row.get("governance_refs") or {}),
        request_id=str(row["request_id"]),
        request_fingerprint=str(row["request_fingerprint"]),
        created_by_subject_id=row.get("created_by_subject_id"),
        updated_by_subject_id=row.get("updated_by_subject_id"),
        scheduled_at=row.get("scheduled_at"),
        activated_at=row.get("activated_at"),
        paused_at=row.get("paused_at"),
        completed_at=row.get("completed_at"),
        cancelled_at=row.get("cancelled_at"),
        expired_at=row.get("expired_at"),
        superseded_at=row.get("superseded_at"),
        failed_at=row.get("failed_at"),
        archived_at=row.get("archived_at"),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _membership_summary(
    row: Mapping[str, Any],
) -> CommunicationCampaignIntentMembershipSummary:
    return CommunicationCampaignIntentMembershipSummary(
        campaign_intent_membership_id=str(row["campaign_intent_membership_id"]),
        communication_campaign_id=str(row["communication_campaign_id"]),
        communication_intent_id=str(row["communication_intent_id"]),
        membership_status=row["membership_status"],
        orchestration_role=str(row["orchestration_role"]),
        sequence_position=row.get("sequence_position"),
        sequence_key=row.get("sequence_key"),
        orchestration_metadata=dict(row.get("orchestration_metadata") or {}),
        request_id=str(row["request_id"]),
        request_fingerprint=str(row["request_fingerprint"]),
        created_by_subject_id=row.get("created_by_subject_id"),
        updated_by_subject_id=row.get("updated_by_subject_id"),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _emit_campaign_event(
    *,
    event_type: str,
    result: str,
    communication_campaign_id: str | None = None,
    communication_intent_id: str | None = None,
    source_product_type: str | None = None,
    lifecycle_status: str | None = None,
) -> None:
    logger.info(
        "communication_campaign_%s",
        event_type,
        extra={
            "communication_campaign": {
                "event_type": event_type,
                "result": result,
                "communication_campaign_id": communication_campaign_id,
                "communication_intent_id": communication_intent_id,
                "source_product_type": source_product_type,
                "lifecycle_status": lifecycle_status,
                "authority_phase": AUTHORITY_PHASE,
                "communication_intent_truth": False,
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
    if previous == "archived":
        raise CommunicationCampaignValidationError("communication_campaign_archived")
    if next_status not in _ALLOWED_TRANSITIONS.get(previous, set()):
        raise CommunicationCampaignValidationError(
            f"communication_campaign_transition_not_allowed:{previous}->{next_status}"
        )


async def create_campaign_in_transaction(
    payload: CommunicationCampaignCreateRequest,
    *,
    conn: Any,
    communication_campaign_id: str | None = None,
) -> CommunicationCampaignMutationResponse:
    _validate_governance_references(payload)
    request_fingerprint = _campaign_request_fingerprint(payload)
    source_reference_fingerprint = _source_reference_fingerprint(payload)

    existing = await campaign_repo.get_campaign_by_source_request(
        source_product_type=payload.source_product_type,
        request_id=payload.request_id,
        conn=conn,
    )
    if existing is not None:
        if str(existing["request_fingerprint"]) != request_fingerprint:
            raise CommunicationCampaignConflictError(
                "communication_campaign_request_conflict"
            )
        return CommunicationCampaignMutationResponse(
            communication_campaign=_campaign_summary(existing)
        )

    campaign = await campaign_repo.create_campaign(
        communication_campaign_id=communication_campaign_id,
        source_product_type=payload.source_product_type,
        source_product_id=payload.source_product_id,
        source_reference=_jsonable(payload.source_reference),
        source_reference_fingerprint=source_reference_fingerprint,
        campaign_category=payload.campaign_category,
        objective=payload.objective,
        priority_ref=payload.priority_ref,
        policy_ref=payload.policy_ref,
        schedule_kind=payload.schedule_kind,
        schedule_anchor_at=payload.schedule_anchor_at,
        schedule_end_at=payload.schedule_end_at,
        cadence=_jsonable(payload.cadence),
        recurrence=_jsonable(payload.recurrence),
        sequencing=_jsonable(payload.sequencing),
        success_criteria=_jsonable(payload.success_criteria),
        reporting_refs=_jsonable(payload.reporting_refs),
        analytics_refs=_jsonable(payload.analytics_refs),
        audience_refs=_jsonable(payload.audience_refs),
        campaign_metadata=_jsonable(payload.campaign_metadata),
        progress_state=_initial_progress_state(),
        lifecycle_status="draft",
        governance_refs=_governance_refs(payload),
        request_id=payload.request_id,
        request_fingerprint=request_fingerprint,
        created_by_subject_id=payload.created_by_subject_id,
        conn=conn,
    )
    await campaign_repo.append_campaign_event(
        communication_campaign_id=str(campaign["communication_campaign_id"]),
        communication_intent_id=None,
        event_type="campaign_created",
        previous_lifecycle_status=None,
        next_lifecycle_status="draft",
        actor_subject_id=payload.created_by_subject_id,
        reason_code=None,
        request_id=payload.request_id,
        request_fingerprint=request_fingerprint,
        audit_metadata=_audit_metadata(),
        conn=conn,
    )
    return CommunicationCampaignMutationResponse(
        communication_campaign=_campaign_summary(campaign)
    )


async def create_campaign(
    payload: CommunicationCampaignCreateRequest,
) -> CommunicationCampaignMutationResponse:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            response = await create_campaign_in_transaction(payload, conn=conn)
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    _emit_campaign_event(
        event_type="created",
        result="accepted",
        communication_campaign_id=(
            response.communication_campaign.communication_campaign_id
        ),
        source_product_type=response.communication_campaign.source_product_type,
        lifecycle_status=response.communication_campaign.lifecycle_status,
    )
    return response


async def read_campaign(communication_campaign_id: str) -> CommunicationCampaignResponse:
    campaign = await campaign_repo.get_campaign_by_id(
        communication_campaign_id=communication_campaign_id
    )
    if campaign is None:
        raise CommunicationCampaignNotFoundError("communication_campaign_not_found")
    return CommunicationCampaignResponse(communication_campaign=_campaign_summary(campaign))


async def transition_campaign_lifecycle_in_transaction(
    communication_campaign_id: str,
    payload: CommunicationCampaignLifecycleTransitionRequest,
    *,
    conn: Any,
) -> CommunicationCampaignMutationResponse:
    request_fingerprint = _transition_request_fingerprint(payload)
    campaign = await campaign_repo.get_campaign_by_id_for_update(
        communication_campaign_id=communication_campaign_id,
        conn=conn,
    )
    if campaign is None:
        raise CommunicationCampaignNotFoundError("communication_campaign_not_found")

    existing_event = await campaign_repo.get_campaign_event_by_request_id(
        communication_campaign_id=communication_campaign_id,
        request_id=payload.request_id,
        conn=conn,
    )
    if existing_event is not None:
        if str(existing_event["request_fingerprint"]) != request_fingerprint:
            raise CommunicationCampaignConflictError(
                "communication_campaign_request_conflict"
            )
        return CommunicationCampaignMutationResponse(
            communication_campaign=_campaign_summary(campaign)
        )

    previous_status = str(campaign["lifecycle_status"])
    next_status = str(payload.next_lifecycle_status)
    _ensure_transition_allowed(previous_status, next_status)
    if previous_status == next_status:
        return CommunicationCampaignMutationResponse(
            communication_campaign=_campaign_summary(campaign)
        )

    updated = await campaign_repo.update_campaign_lifecycle(
        communication_campaign_id=communication_campaign_id,
        next_lifecycle_status=next_status,
        updated_by_subject_id=payload.actor_subject_id,
        conn=conn,
    )
    if updated is None:
        raise CommunicationCampaignNotFoundError("communication_campaign_not_found")

    await campaign_repo.append_campaign_event(
        communication_campaign_id=communication_campaign_id,
        communication_intent_id=None,
        event_type="campaign_lifecycle_changed",
        previous_lifecycle_status=previous_status,
        next_lifecycle_status=next_status,
        actor_subject_id=payload.actor_subject_id,
        reason_code=payload.reason_code,
        request_id=payload.request_id,
        request_fingerprint=request_fingerprint,
        audit_metadata=_audit_metadata(),
        conn=conn,
    )
    return CommunicationCampaignMutationResponse(
        communication_campaign=_campaign_summary(updated)
    )


async def transition_campaign_lifecycle(
    communication_campaign_id: str,
    payload: CommunicationCampaignLifecycleTransitionRequest,
) -> CommunicationCampaignMutationResponse:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            response = await transition_campaign_lifecycle_in_transaction(
                communication_campaign_id,
                payload,
                conn=conn,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    _emit_campaign_event(
        event_type="lifecycle_changed",
        result="accepted",
        communication_campaign_id=(
            response.communication_campaign.communication_campaign_id
        ),
        source_product_type=response.communication_campaign.source_product_type,
        lifecycle_status=response.communication_campaign.lifecycle_status,
    )
    return response


async def group_intent_in_campaign_in_transaction(
    communication_campaign_id: str,
    payload: CommunicationCampaignIntentLinkRequest,
    *,
    conn: Any,
) -> CommunicationCampaignIntentMembershipMutationResponse:
    request_fingerprint = _intent_link_request_fingerprint(payload)
    campaign = await campaign_repo.get_campaign_by_id_for_update(
        communication_campaign_id=communication_campaign_id,
        conn=conn,
    )
    if campaign is None:
        raise CommunicationCampaignNotFoundError("communication_campaign_not_found")

    existing_by_request = await campaign_repo.get_intent_membership_by_request_id(
        communication_campaign_id=communication_campaign_id,
        request_id=payload.request_id,
        conn=conn,
    )
    if existing_by_request is not None:
        if str(existing_by_request["request_fingerprint"]) != request_fingerprint:
            raise CommunicationCampaignConflictError(
                "communication_campaign_intent_request_conflict"
            )
        return CommunicationCampaignIntentMembershipMutationResponse(
            membership=_membership_summary(existing_by_request)
        )

    existing_by_intent = await campaign_repo.get_intent_membership_by_campaign_intent(
        communication_campaign_id=communication_campaign_id,
        communication_intent_id=payload.communication_intent_id,
        conn=conn,
    )
    if existing_by_intent is not None:
        return CommunicationCampaignIntentMembershipMutationResponse(
            membership=_membership_summary(existing_by_intent)
        )

    intent = await intent_repo.get_intent_by_id_for_update(
        communication_intent_id=payload.communication_intent_id,
        conn=conn,
    )
    if intent is None:
        raise CommunicationCampaignValidationError("communication_intent_not_found")

    membership = await campaign_repo.create_intent_membership(
        communication_campaign_id=communication_campaign_id,
        communication_intent_id=payload.communication_intent_id,
        membership_status="active",
        orchestration_role=payload.orchestration_role,
        sequence_position=payload.sequence_position,
        sequence_key=payload.sequence_key,
        orchestration_metadata=_jsonable(payload.orchestration_metadata),
        request_id=payload.request_id,
        request_fingerprint=request_fingerprint,
        created_by_subject_id=payload.actor_subject_id,
        conn=conn,
    )
    await campaign_repo.append_campaign_event(
        communication_campaign_id=communication_campaign_id,
        communication_intent_id=payload.communication_intent_id,
        event_type="campaign_intent_grouped",
        previous_lifecycle_status=str(campaign["lifecycle_status"]),
        next_lifecycle_status=str(campaign["lifecycle_status"]),
        actor_subject_id=payload.actor_subject_id,
        reason_code="campaign.intent_grouped",
        request_id=payload.request_id,
        request_fingerprint=request_fingerprint,
        audit_metadata=_audit_metadata(),
        conn=conn,
    )
    return CommunicationCampaignIntentMembershipMutationResponse(
        membership=_membership_summary(membership)
    )


async def group_intent_in_campaign(
    communication_campaign_id: str,
    payload: CommunicationCampaignIntentLinkRequest,
) -> CommunicationCampaignIntentMembershipMutationResponse:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            response = await group_intent_in_campaign_in_transaction(
                communication_campaign_id,
                payload,
                conn=conn,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    _emit_campaign_event(
        event_type="intent_grouped",
        result="accepted",
        communication_campaign_id=response.membership.communication_campaign_id,
        communication_intent_id=response.membership.communication_intent_id,
    )
    return response


def communication_campaign_capability_classification() -> tuple[
    CommunicationCampaignCapabilityClassification,
    ...,
]:
    return (
        CommunicationCampaignCapabilityClassification(
            id="communication_campaign.identity_runtime",
            capability_kind="runtime",
            authority_owner=AUTHORITY_OWNER,
            authority_phase=AUTHORITY_PHASE,
        ),
        CommunicationCampaignCapabilityClassification(
            id="communication_campaign.lifecycle_runtime",
            capability_kind="lifecycle",
            authority_owner=AUTHORITY_OWNER,
            authority_phase=AUTHORITY_PHASE,
        ),
        CommunicationCampaignCapabilityClassification(
            id="communication_campaign.orchestration_runtime",
            capability_kind="orchestration",
            authority_owner=AUTHORITY_OWNER,
            authority_phase=AUTHORITY_PHASE,
        ),
        CommunicationCampaignCapabilityClassification(
            id="communication_campaign.scheduling_substrate",
            capability_kind="schedule_substrate",
            authority_owner=AUTHORITY_OWNER,
            authority_phase=AUTHORITY_PHASE,
        ),
    )


__all__ = [
    "CommunicationCampaignConflictError",
    "CommunicationCampaignError",
    "CommunicationCampaignNotFoundError",
    "CommunicationCampaignValidationError",
    "communication_campaign_capability_classification",
    "create_campaign",
    "create_campaign_in_transaction",
    "group_intent_in_campaign",
    "group_intent_in_campaign_in_transaction",
    "read_campaign",
    "transition_campaign_lifecycle",
    "transition_campaign_lifecycle_in_transaction",
]
