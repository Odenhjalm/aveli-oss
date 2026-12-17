from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
import hashlib
import json
import logging
from typing import Any
from uuid import UUID

from ..db import pool
from ..repositories import communication_campaigns as campaign_repo
from ..repositories import communication_delivery as delivery_repo
from ..repositories import communication_intents as intent_repo
from ..repositories import communication_recipients as recipient_repo
from ..repositories import communication_routing as routing_repo
from ..repositories import communication_scheduling as scheduling_repo
from ..schemas.communication_delivery import (
    CommunicationDeliveryCapabilityClassification,
    CommunicationDeliveryMutationResponse,
    CommunicationDeliveryOrchestrationRequest,
    CommunicationDeliveryRequestSummary,
    CommunicationDeliveryResponse,
    CommunicationDeliverySummary,
)


logger = logging.getLogger(__name__)

AUTHORITY_PHASE = "CP.8"
AUTHORITY_OWNER = "backend_delivery_authority"


class CommunicationDeliveryError(RuntimeError):
    pass


class CommunicationDeliveryNotFoundError(CommunicationDeliveryError):
    pass


class CommunicationDeliveryConflictError(CommunicationDeliveryError):
    pass


class CommunicationDeliveryValidationError(CommunicationDeliveryError, ValueError):
    pass


_BLOCKED_DECISION_STATES = {
    "expired",
    "replaced",
    "skipped",
    "suppressed",
}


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


def _request_fingerprint(payload: CommunicationDeliveryOrchestrationRequest) -> str:
    return _sha256_canonical(
        {
            "action": "orchestrate_communication_delivery",
            "communication_intent_id": payload.communication_intent_id,
            "communication_campaign_id": payload.communication_campaign_id,
            "recipient_resolution_id": payload.recipient_resolution_id,
            "channel_routing_id": payload.channel_routing_id,
            "communication_schedule_id": payload.communication_schedule_id,
            "delivery_strategy": payload.delivery_strategy,
            "orchestration_metadata": payload.orchestration_metadata,
        }
    )


def _audit_metadata() -> dict[str, Any]:
    return {
        "authority_phase": AUTHORITY_PHASE,
        "communication_delivery_engine": True,
        "delivery_orchestration_output": True,
        "communication_intent_truth": False,
        "communication_campaign_truth": False,
        "recipient_resolution": False,
        "channel_routing": False,
        "delivery_evidence_authority": False,
        "history_authority": False,
        "recovery_authority": False,
        "provider_authority": False,
        "transport_authority": False,
        "rendering_authority": False,
        "frontend_authority": False,
    }


def _delivery_request_summary(
    row: Mapping[str, Any],
) -> CommunicationDeliveryRequestSummary:
    return CommunicationDeliveryRequestSummary(
        communication_delivery_request_id=str(row["communication_delivery_request_id"]),
        communication_delivery_id=str(row["communication_delivery_id"]),
        communication_intent_id=str(row["communication_intent_id"]),
        channel_routing_id=str(row["channel_routing_id"]),
        communication_route_decision_id=str(row["communication_route_decision_id"]),
        communication_recipient_id=str(row["communication_recipient_id"]),
        subject_id=str(row["subject_id"]),
        communication_preference_id=row.get("communication_preference_id"),
        communication_schedule_id=row.get("communication_schedule_id"),
        channel_ref=str(row["channel_ref"]),
        delivery_request_state=str(row["delivery_request_state"]),
        orchestration_reason=str(row["orchestration_reason"]),
        orchestration_rank=int(row["orchestration_rank"]),
        priority_rank=int(row["priority_rank"]),
        delivery_orchestration_context=dict(
            row.get("delivery_orchestration_context") or {}
        ),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _delivery_summary(
    row: Mapping[str, Any],
    requests: Sequence[Mapping[str, Any]],
) -> CommunicationDeliverySummary:
    return CommunicationDeliverySummary(
        communication_delivery_id=str(row["communication_delivery_id"]),
        communication_intent_id=str(row["communication_intent_id"]),
        communication_campaign_id=row.get("communication_campaign_id"),
        recipient_resolution_id=str(row["recipient_resolution_id"]),
        channel_routing_id=str(row["channel_routing_id"]),
        communication_schedule_id=row.get("communication_schedule_id"),
        delivery_status=str(row["delivery_status"]),
        delivery_strategy=str(row["delivery_strategy"]),
        selected_request_count=int(row["selected_request_count"]),
        deferred_request_count=int(row["deferred_request_count"]),
        blocked_request_count=int(row["blocked_request_count"]),
        request_id=str(row["request_id"]),
        request_fingerprint=str(row["request_fingerprint"]),
        orchestration_metadata=dict(row.get("orchestration_metadata") or {}),
        failure_code=row.get("failure_code"),
        failure_detail=row.get("failure_detail"),
        orchestrated_by_subject_id=row.get("orchestrated_by_subject_id"),
        orchestrated_at=row["orchestrated_at"],
        ready_at=row.get("ready_at"),
        deferred_at=row.get("deferred_at"),
        blocked_at=row.get("blocked_at"),
        cancelled_at=row.get("cancelled_at"),
        failed_at=row.get("failed_at"),
        completed_at=row.get("completed_at"),
        superseded_at=row.get("superseded_at"),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        requests=tuple(_delivery_request_summary(request) for request in requests),
    )


def _emit_delivery_event(
    *,
    event_type: str,
    result: str,
    communication_intent_id: str | None = None,
    communication_delivery_id: str | None = None,
    selected_request_count: int | None = None,
) -> None:
    logger.info(
        "communication_delivery_%s",
        event_type,
        extra={
            "communication_delivery": {
                "event_type": event_type,
                "result": result,
                "communication_intent_id": communication_intent_id,
                "communication_delivery_id": communication_delivery_id,
                "selected_request_count": selected_request_count,
                "authority_phase": AUTHORITY_PHASE,
                "delivery_evidence_authority": False,
                "history_authority": False,
                "recovery_authority": False,
                "provider_authority": False,
                "transport_authority": False,
                "frontend_authority": False,
            }
        },
    )


def _request_state_and_reason(decision: Mapping[str, Any]) -> tuple[str, str]:
    decision_state = str(decision["decision_state"])
    if bool(decision["eligible_for_delivery"]) and decision_state == "selected":
        return "ready_for_provider", "route_selected"
    if decision_state == "delayed":
        return "deferred", "route_delayed"
    if decision_state in _BLOCKED_DECISION_STATES:
        return "blocked", f"route_{decision_state}"
    return "blocked", "route_not_deliverable"


def _delivery_status_for_requests(
    selected_request_count: int,
    deferred_request_count: int,
) -> str:
    if selected_request_count > 0:
        return "ready_for_provider"
    if deferred_request_count > 0:
        return "deferred"
    return "blocked"


def _delivery_event_type(delivery_status: str) -> str:
    if delivery_status == "ready_for_provider":
        return "delivery_orchestrated"
    if delivery_status == "deferred":
        return "delivery_deferred"
    if delivery_status == "blocked":
        return "delivery_blocked"
    if delivery_status == "cancelled":
        return "delivery_cancelled"
    if delivery_status == "failed":
        return "delivery_failed"
    if delivery_status == "completed":
        return "delivery_completed"
    return "delivery_superseded"


async def _validate_references(
    payload: CommunicationDeliveryOrchestrationRequest,
    *,
    conn: Any,
) -> tuple[Mapping[str, Any], Mapping[str, Any], Mapping[str, Any], Mapping[str, Any] | None]:
    intent = await intent_repo.get_intent_by_id_for_update(
        communication_intent_id=payload.communication_intent_id,
        conn=conn,
    )
    if intent is None:
        raise CommunicationDeliveryValidationError("communication_intent_not_found")

    routing = await routing_repo.get_routing_by_intent_for_update(
        communication_intent_id=payload.communication_intent_id,
        conn=conn,
    )
    if routing is None:
        raise CommunicationDeliveryValidationError("communication_channel_routing_not_found")
    if (
        payload.channel_routing_id is not None
        and str(routing["channel_routing_id"]) != payload.channel_routing_id
    ):
        raise CommunicationDeliveryValidationError("communication_channel_routing_mismatch")
    if str(routing["routing_status"]) in {"failed", "stale", "superseded"}:
        raise CommunicationDeliveryValidationError("communication_channel_routing_not_current")

    if payload.communication_campaign_id is not None:
        campaign = await campaign_repo.get_campaign_by_id_for_update(
            communication_campaign_id=payload.communication_campaign_id,
            conn=conn,
        )
        if campaign is None:
            raise CommunicationDeliveryValidationError("communication_campaign_not_found")
    elif routing.get("communication_campaign_id") is not None:
        campaign = await campaign_repo.get_campaign_by_id_for_update(
            communication_campaign_id=str(routing["communication_campaign_id"]),
            conn=conn,
        )
        if campaign is None:
            raise CommunicationDeliveryValidationError("communication_campaign_not_found")

    resolution = await recipient_repo.get_resolution_by_intent_for_update(
        communication_intent_id=payload.communication_intent_id,
        conn=conn,
    )
    if resolution is None:
        raise CommunicationDeliveryValidationError("recipient_resolution_not_found")
    if str(resolution["recipient_resolution_id"]) != str(routing["recipient_resolution_id"]):
        raise CommunicationDeliveryValidationError("recipient_resolution_routing_mismatch")
    if (
        payload.recipient_resolution_id is not None
        and str(resolution["recipient_resolution_id"]) != payload.recipient_resolution_id
    ):
        raise CommunicationDeliveryValidationError("recipient_resolution_intent_mismatch")
    if str(resolution["resolution_status"]) != "current":
        raise CommunicationDeliveryValidationError("recipient_resolution_not_current")

    schedule = None
    schedule_id = payload.communication_schedule_id or routing.get(
        "communication_schedule_id"
    )
    if schedule_id is not None:
        schedule = await scheduling_repo.get_schedule_by_id_for_update(
            communication_schedule_id=str(schedule_id),
            conn=conn,
        )
        if schedule is None:
            raise CommunicationDeliveryValidationError("communication_schedule_not_found")
        if str(schedule["communication_intent_id"]) != payload.communication_intent_id:
            raise CommunicationDeliveryValidationError("communication_schedule_intent_mismatch")
        if (
            payload.communication_schedule_id is not None
            and str(schedule["communication_schedule_id"])
            != payload.communication_schedule_id
        ):
            raise CommunicationDeliveryValidationError("communication_schedule_mismatch")
        if (
            routing.get("communication_schedule_id") is not None
            and str(schedule["communication_schedule_id"])
            != str(routing["communication_schedule_id"])
        ):
            raise CommunicationDeliveryValidationError("communication_schedule_routing_mismatch")

    return intent, routing, resolution, schedule


def _build_delivery_requests(
    *,
    route_decisions: Sequence[Mapping[str, Any]],
    channel_routing_id: str,
) -> tuple[dict[str, Any], ...]:
    requests: list[dict[str, Any]] = []
    for orchestration_rank, decision in enumerate(route_decisions, start=1):
        request_state, reason = _request_state_and_reason(decision)
        requests.append(
            {
                "communication_route_decision_id": str(
                    decision["communication_route_decision_id"]
                ),
                "communication_recipient_id": str(decision["communication_recipient_id"]),
                "subject_id": str(decision["subject_id"]),
                "communication_preference_id": decision.get(
                    "communication_preference_id"
                ),
                "communication_schedule_id": decision.get("communication_schedule_id"),
                "channel_ref": str(decision["channel_ref"]),
                "delivery_request_state": request_state,
                "orchestration_reason": reason,
                "orchestration_rank": orchestration_rank,
                "priority_rank": int(decision["priority_rank"]),
                "delivery_orchestration_context": {
                    "authority_phase": AUTHORITY_PHASE,
                    "channel_routing_id": channel_routing_id,
                    "route_decision_state": str(decision["decision_state"]),
                    "route_decision_reason": str(decision["decision_reason"]),
                    "recipient_resolution_consumed": True,
                    "channel_routing_consumed": True,
                    "preference_consumed": decision.get("communication_preference_id")
                    is not None,
                    "scheduling_consumed": decision.get("communication_schedule_id")
                    is not None,
                    "provider_authority": False,
                    "transport_authority": False,
                    "delivery_evidence_authority": False,
                    "history_authority": False,
                    "recovery_authority": False,
                    "frontend_authority": False,
                },
            }
        )
    return tuple(requests)


async def orchestrate_communication_delivery_in_transaction(
    payload: CommunicationDeliveryOrchestrationRequest,
    *,
    conn: Any,
) -> CommunicationDeliveryMutationResponse:
    request_fingerprint = _request_fingerprint(payload)
    _, routing, resolution, schedule = await _validate_references(payload, conn=conn)
    existing = await delivery_repo.get_delivery_by_intent_for_update(
        communication_intent_id=payload.communication_intent_id,
        conn=conn,
    )
    existing_event = await delivery_repo.get_event_by_request_id(
        communication_intent_id=payload.communication_intent_id,
        request_id=payload.request_id,
        conn=conn,
    )
    if existing_event is not None:
        if str(existing_event["request_fingerprint"]) != request_fingerprint:
            raise CommunicationDeliveryConflictError(
                "communication_delivery_request_conflict"
            )
        if existing is not None:
            requests = await delivery_repo.list_delivery_requests_for_delivery(
                communication_delivery_id=str(existing["communication_delivery_id"]),
                conn=conn,
            )
            return CommunicationDeliveryMutationResponse(
                delivery=_delivery_summary(existing, requests)
            )

    if existing is not None and str(existing["request_fingerprint"]) == request_fingerprint:
        requests = await delivery_repo.list_delivery_requests_for_delivery(
            communication_delivery_id=str(existing["communication_delivery_id"]),
            conn=conn,
        )
        return CommunicationDeliveryMutationResponse(
            delivery=_delivery_summary(existing, requests)
        )

    channel_routing_id = str(routing["channel_routing_id"])
    route_decisions = await routing_repo.list_route_decisions_for_routing(
        channel_routing_id=channel_routing_id,
        conn=conn,
    )
    delivery_requests = _build_delivery_requests(
        route_decisions=route_decisions,
        channel_routing_id=channel_routing_id,
    )
    selected_count = sum(
        1
        for request in delivery_requests
        if request["delivery_request_state"] == "ready_for_provider"
    )
    deferred_count = sum(
        1 for request in delivery_requests if request["delivery_request_state"] == "deferred"
    )
    blocked_count = len(delivery_requests) - selected_count - deferred_count
    delivery_status = _delivery_status_for_requests(selected_count, deferred_count)
    previous_status = str(existing["delivery_status"]) if existing is not None else None
    failure_code = None
    failure_detail = None
    if delivery_status == "blocked":
        failure_code = "delivery_no_ready_route_decision"
        failure_detail = "no route decisions are ready for delivery orchestration"

    delivery = await delivery_repo.upsert_delivery(
        communication_intent_id=payload.communication_intent_id,
        communication_campaign_id=payload.communication_campaign_id
        or routing.get("communication_campaign_id"),
        recipient_resolution_id=str(resolution["recipient_resolution_id"]),
        channel_routing_id=channel_routing_id,
        communication_schedule_id=(
            str(schedule["communication_schedule_id"]) if schedule is not None else None
        ),
        delivery_status=delivery_status,
        delivery_strategy=payload.delivery_strategy,
        selected_request_count=selected_count,
        deferred_request_count=deferred_count,
        blocked_request_count=blocked_count,
        request_id=payload.request_id,
        request_fingerprint=request_fingerprint,
        orchestration_metadata={
            **_jsonable(payload.orchestration_metadata),
            "authority_phase": AUTHORITY_PHASE,
            "recipient_resolution_consumed": True,
            "channel_routing_consumed": True,
            "preferences_consumed": any(
                request.get("communication_preference_id") is not None
                for request in delivery_requests
            ),
            "scheduling_consumed": schedule is not None,
            "delivery_orchestration_output": True,
            "provider_authority": False,
            "transport_authority": False,
            "delivery_evidence_authority": False,
            "history_authority": False,
            "recovery_authority": False,
            "frontend_authority": False,
        },
        failure_code=failure_code,
        failure_detail=failure_detail,
        orchestrated_by_subject_id=payload.orchestrated_by_subject_id,
        conn=conn,
    )
    requests = await delivery_repo.replace_delivery_requests(
        communication_delivery_id=str(delivery["communication_delivery_id"]),
        communication_intent_id=payload.communication_intent_id,
        channel_routing_id=channel_routing_id,
        requests=delivery_requests,
        conn=conn,
    )
    await delivery_repo.append_delivery_event(
        communication_delivery_id=str(delivery["communication_delivery_id"]),
        communication_intent_id=payload.communication_intent_id,
        communication_campaign_id=delivery.get("communication_campaign_id"),
        event_type=_delivery_event_type(delivery_status),
        previous_delivery_status=previous_status,
        next_delivery_status=delivery_status,
        actor_subject_id=payload.orchestrated_by_subject_id,
        request_id=payload.request_id,
        request_fingerprint=request_fingerprint,
        audit_metadata=_audit_metadata(),
        conn=conn,
    )
    return CommunicationDeliveryMutationResponse(
        delivery=_delivery_summary(delivery, requests)
    )


async def orchestrate_communication_delivery(
    payload: CommunicationDeliveryOrchestrationRequest,
) -> CommunicationDeliveryMutationResponse:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            response = await orchestrate_communication_delivery_in_transaction(
                payload,
                conn=conn,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    _emit_delivery_event(
        event_type="orchestrated",
        result="accepted",
        communication_intent_id=response.delivery.communication_intent_id,
        communication_delivery_id=response.delivery.communication_delivery_id,
        selected_request_count=response.delivery.selected_request_count,
    )
    return response


async def read_communication_delivery(
    communication_intent_id: str,
) -> CommunicationDeliveryResponse:
    delivery = await delivery_repo.get_delivery_by_intent(
        communication_intent_id=communication_intent_id
    )
    if delivery is None:
        raise CommunicationDeliveryNotFoundError("communication_delivery_not_found")
    requests = await delivery_repo.list_delivery_requests_for_delivery(
        communication_delivery_id=str(delivery["communication_delivery_id"])
    )
    return CommunicationDeliveryResponse(delivery=_delivery_summary(delivery, requests))


def read_communication_delivery_capabilities() -> (
    CommunicationDeliveryCapabilityClassification
):
    return CommunicationDeliveryCapabilityClassification()
