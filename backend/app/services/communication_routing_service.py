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
from ..repositories import communication_intents as intent_repo
from ..repositories import communication_recipients as recipient_repo
from ..repositories import communication_routing as routing_repo
from ..repositories import communication_scheduling as scheduling_repo
from ..schemas.communication_routing import (
    CommunicationChannelRoutingCapabilityClassification,
    CommunicationChannelRoutingMutationResponse,
    CommunicationChannelRoutingRequest,
    CommunicationChannelRoutingResponse,
    CommunicationChannelRoutingSummary,
    CommunicationRouteDecisionSummary,
)
from . import communication_governance_service


logger = logging.getLogger(__name__)

AUTHORITY_PHASE = "CP.7"
AUTHORITY_OWNER = "backend_channel_routing_authority"


class CommunicationRoutingError(RuntimeError):
    pass


class CommunicationRoutingNotFoundError(CommunicationRoutingError):
    pass


class CommunicationRoutingConflictError(CommunicationRoutingError):
    pass


class CommunicationRoutingValidationError(CommunicationRoutingError, ValueError):
    pass


_PRIORITY_RANKS = {
    "urgent": 1,
    "high": 2,
    "normal": 3,
    "low": 4,
}

_CHANNEL_KIND_RANKS = {
    "attention_first": {"attention": 1, "product_surface": 2, "external_durable": 3},
    "durable_first": {"external_durable": 1, "product_surface": 2, "attention": 3},
    "surface_first": {"product_surface": 1, "attention": 2, "external_durable": 3},
    "preference_aware": {"product_surface": 1, "attention": 2, "external_durable": 3},
    "policy_required": {"product_surface": 1, "attention": 2, "external_durable": 3},
    "future_escalation_ready": {
        "attention": 1,
        "external_durable": 2,
        "product_surface": 3,
    },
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


def _request_fingerprint(payload: CommunicationChannelRoutingRequest) -> str:
    return _sha256_canonical(
        {
            "action": "route_communication_channels",
            "communication_intent_id": payload.communication_intent_id,
            "communication_campaign_id": payload.communication_campaign_id,
            "recipient_resolution_id": payload.recipient_resolution_id,
            "communication_schedule_id": payload.communication_schedule_id,
            "channel_policy_ref": payload.channel_policy_ref,
            "routing_strategy": payload.routing_strategy,
            "allowed_channels": payload.allowed_channels,
            "blocked_channels": payload.blocked_channels,
            "preferred_channels": payload.preferred_channels,
            "routing_metadata": payload.routing_metadata,
        }
    )


def _audit_metadata() -> dict[str, Any]:
    return {
        "authority_phase": AUTHORITY_PHASE,
        "channel_routing": True,
        "routing_decisions_output": True,
        "communication_intent_truth": False,
        "communication_campaign_truth": False,
        "recipient_resolution": False,
        "delivery_authority": False,
        "delivery_evidence_authority": False,
        "history_authority": False,
        "recovery_authority": False,
        "provider_authority": False,
        "frontend_authority": False,
    }


def _route_decision_summary(row: Mapping[str, Any]) -> CommunicationRouteDecisionSummary:
    return CommunicationRouteDecisionSummary(
        communication_route_decision_id=str(row["communication_route_decision_id"]),
        channel_routing_id=str(row["channel_routing_id"]),
        communication_intent_id=str(row["communication_intent_id"]),
        communication_recipient_id=str(row["communication_recipient_id"]),
        subject_id=str(row["subject_id"]),
        communication_preference_id=row.get("communication_preference_id"),
        communication_schedule_id=row.get("communication_schedule_id"),
        channel_ref=str(row["channel_ref"]),
        decision_state=str(row["decision_state"]),
        eligibility_state=str(row["eligibility_state"]),
        preference_state=str(row["preference_state"]),
        decision_reason=str(row["decision_reason"]),
        fallback_rank=int(row["fallback_rank"]),
        priority_rank=int(row["priority_rank"]),
        eligible_for_delivery=bool(row["eligible_for_delivery"]),
        routing_evidence=dict(row.get("routing_evidence") or {}),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _routing_summary(
    row: Mapping[str, Any],
    decisions: Sequence[Mapping[str, Any]],
) -> CommunicationChannelRoutingSummary:
    return CommunicationChannelRoutingSummary(
        channel_routing_id=str(row["channel_routing_id"]),
        communication_intent_id=str(row["communication_intent_id"]),
        communication_campaign_id=row.get("communication_campaign_id"),
        recipient_resolution_id=str(row["recipient_resolution_id"]),
        communication_schedule_id=row.get("communication_schedule_id"),
        routing_status=str(row["routing_status"]),
        channel_policy_ref=str(row["channel_policy_ref"]),
        routing_strategy=str(row["routing_strategy"]),
        allowed_channel_count=int(row["allowed_channel_count"]),
        blocked_channel_count=int(row["blocked_channel_count"]),
        selected_decision_count=int(row["selected_decision_count"]),
        request_id=str(row["request_id"]),
        request_fingerprint=str(row["request_fingerprint"]),
        routing_metadata=dict(row.get("routing_metadata") or {}),
        failure_code=row.get("failure_code"),
        failure_detail=row.get("failure_detail"),
        routed_by_subject_id=row.get("routed_by_subject_id"),
        routed_at=row["routed_at"],
        stale_at=row.get("stale_at"),
        failed_at=row.get("failed_at"),
        superseded_at=row.get("superseded_at"),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        decisions=tuple(_route_decision_summary(decision) for decision in decisions),
    )


def _emit_routing_event(
    *,
    event_type: str,
    result: str,
    communication_intent_id: str | None = None,
    channel_routing_id: str | None = None,
    selected_decision_count: int | None = None,
) -> None:
    logger.info(
        "communication_channel_routing_%s",
        event_type,
        extra={
            "communication_channel_routing": {
                "event_type": event_type,
                "result": result,
                "communication_intent_id": communication_intent_id,
                "channel_routing_id": channel_routing_id,
                "selected_decision_count": selected_decision_count,
                "authority_phase": AUTHORITY_PHASE,
                "delivery_authority": False,
                "delivery_evidence_authority": False,
                "provider_authority": False,
                "frontend_authority": False,
            }
        },
    )


def _catalog_ids(records: Sequence[Any]) -> set[str]:
    return {str(record.id) for record in records}


def _channel_kind(channel: Any) -> str:
    return str(getattr(channel, "channel_kind", "product_surface"))


def _policy_allows_channel(channel_policy_ref: str, channel: Any) -> bool:
    kind = _channel_kind(channel)
    if channel_policy_ref == "attention_channel_policy":
        return kind == "attention"
    if channel_policy_ref == "durable_external_policy":
        return kind == "external_durable"
    if channel_policy_ref == "product_surface_policy":
        return kind == "product_surface"
    if channel_policy_ref == "legacy_notification_policy":
        return "notification_contracts" in tuple(getattr(channel, "consumes", ()))
    return True


def _ordered_channel_refs(payload: CommunicationChannelRoutingRequest) -> tuple[str, ...]:
    catalog = communication_governance_service.read_governance_catalog()
    channel_by_ref = {str(channel.id): channel for channel in catalog.channels}
    channel_refs = set(payload.allowed_channels) if payload.allowed_channels else set(channel_by_ref)
    channel_refs |= set(payload.blocked_channels)
    missing = sorted(channel_refs - set(channel_by_ref))
    if missing:
        raise CommunicationRoutingValidationError(
            f"ungoverned communication channels: {missing}"
        )
    channel_policies = _catalog_ids(catalog.channel_policies)
    if payload.channel_policy_ref not in channel_policies:
        raise CommunicationRoutingValidationError(
            f"ungoverned channel policy reference: {payload.channel_policy_ref}"
        )

    preferred = set(payload.preferred_channels)
    missing_preferred = sorted(preferred - set(channel_by_ref))
    if missing_preferred:
        raise CommunicationRoutingValidationError(
            f"ungoverned preferred communication channels: {missing_preferred}"
        )
    rank_by_kind = _CHANNEL_KIND_RANKS[payload.routing_strategy]

    def sort_key(channel_ref: str) -> tuple[int, int, str]:
        channel = channel_by_ref[channel_ref]
        return (
            0 if channel_ref in preferred else 1,
            rank_by_kind.get(_channel_kind(channel), 99),
            channel_ref,
        )

    return tuple(sorted(channel_refs, key=sort_key))


def _preference_index(
    rows: Sequence[Mapping[str, Any]],
) -> dict[str, dict[str, tuple[str | None, str | None]]]:
    indexed: dict[str, dict[str, tuple[str | None, str | None]]] = {}
    for row in rows:
        subject_id = str(row["subject_id"])
        subject_index = indexed.setdefault(subject_id, {})
        preference_id = str(row["communication_preference_id"])
        for channel in row.get("disabled_channels") or ():
            subject_index.setdefault(str(channel), ("disabled", preference_id))
        for channel in row.get("allowed_channels") or ():
            subject_index.setdefault(str(channel), ("allowed", preference_id))
        channel_ref = row.get("channel_ref")
        if channel_ref is not None:
            subject_index.setdefault(str(channel_ref), ("preferred", preference_id))
    return indexed


def _schedule_decision(schedule: Mapping[str, Any] | None) -> tuple[str, str] | None:
    if schedule is None:
        return None
    status = str(schedule["schedule_status"])
    if status in {"scheduled", "paused", "rescheduled"}:
        return ("delayed", f"schedule_{status}")
    if status == "cancelled":
        return ("suppressed", "schedule_cancelled")
    if status == "expired":
        return ("expired", "schedule_expired")
    if status == "completed":
        return ("suppressed", "schedule_completed")
    return None


def _state_to_eligibility(decision_state: str) -> str:
    if decision_state == "selected":
        return "eligible"
    if decision_state == "delayed":
        return "delayed"
    if decision_state == "expired":
        return "expired"
    if decision_state == "suppressed":
        return "suppressed"
    return "ineligible"


def _priority_rank(intent: Mapping[str, Any]) -> int:
    return _PRIORITY_RANKS.get(str(intent.get("priority_ref") or "normal"), 99)


def _build_decisions(
    *,
    payload: CommunicationChannelRoutingRequest,
    intent: Mapping[str, Any],
    recipients: Sequence[Mapping[str, Any]],
    preference_rows: Sequence[Mapping[str, Any]],
    schedule: Mapping[str, Any] | None,
) -> tuple[dict[str, Any], ...]:
    catalog = communication_governance_service.read_governance_catalog()
    channel_by_ref = {str(channel.id): channel for channel in catalog.channels}
    channel_refs = _ordered_channel_refs(payload)
    preferences = _preference_index(preference_rows)
    requested_blocked = set(payload.blocked_channels)
    requested_preferred = set(payload.preferred_channels)
    schedule_effect = _schedule_decision(schedule)
    priority_rank = _priority_rank(intent)
    decisions: list[dict[str, Any]] = []

    active_recipients = [
        recipient
        for recipient in recipients
        if str(recipient.get("recipient_state")) == "active"
    ]
    for recipient in active_recipients:
        subject_id = str(recipient["subject_id"])
        subject_preferences = preferences.get(subject_id, {})
        for fallback_rank, channel_ref in enumerate(channel_refs, start=1):
            channel = channel_by_ref[channel_ref]
            preference_state, preference_id = subject_preferences.get(
                channel_ref,
                ("neutral", None),
            )
            decision_state = "selected"
            decision_reason = "channel_selected"
            if channel_ref in requested_blocked:
                decision_state = "suppressed"
                preference_state = "policy_blocked"
                decision_reason = "channel_blocked_by_request"
            elif not _policy_allows_channel(payload.channel_policy_ref, channel):
                decision_state = "skipped"
                preference_state = "policy_blocked"
                decision_reason = "channel_policy_not_allowed"
            elif preference_state == "disabled":
                decision_state = "suppressed"
                decision_reason = "preference_disabled"
            elif schedule_effect is not None:
                decision_state, decision_reason = schedule_effect
            elif channel_ref in requested_preferred:
                preference_state = "preferred"
                decision_reason = "preferred_channel_selected"
            elif preference_state == "allowed":
                decision_reason = "preference_allowed_channel_selected"

            decisions.append(
                {
                    "communication_recipient_id": str(
                        recipient["communication_recipient_id"]
                    ),
                    "subject_id": subject_id,
                    "communication_preference_id": preference_id,
                    "communication_schedule_id": (
                        str(schedule["communication_schedule_id"])
                        if schedule is not None
                        else None
                    ),
                    "channel_ref": channel_ref,
                    "decision_state": decision_state,
                    "eligibility_state": _state_to_eligibility(decision_state),
                    "preference_state": preference_state,
                    "decision_reason": decision_reason,
                    "fallback_rank": fallback_rank,
                    "priority_rank": priority_rank,
                    "eligible_for_delivery": decision_state == "selected",
                    "routing_evidence": {
                        "authority_phase": AUTHORITY_PHASE,
                        "channel_policy_ref": payload.channel_policy_ref,
                        "routing_strategy": payload.routing_strategy,
                        "channel_kind": _channel_kind(channel),
                        "communication_priority_ref": intent.get("priority_ref"),
                        "delivery_policy_ref": intent.get("policy_ref"),
                        "preference_consumed": preference_id is not None,
                        "schedule_consumed": schedule is not None,
                        "provider_authority": False,
                        "delivery_authority": False,
                        "delivery_evidence_authority": False,
                        "frontend_authority": False,
                    },
                }
            )
    return tuple(decisions)


async def _validate_references(
    payload: CommunicationChannelRoutingRequest,
    *,
    conn: Any,
) -> tuple[Mapping[str, Any], Mapping[str, Any], Mapping[str, Any] | None]:
    intent = await intent_repo.get_intent_by_id_for_update(
        communication_intent_id=payload.communication_intent_id,
        conn=conn,
    )
    if intent is None:
        raise CommunicationRoutingValidationError("communication_intent_not_found")

    if payload.communication_campaign_id is not None:
        campaign = await campaign_repo.get_campaign_by_id_for_update(
            communication_campaign_id=payload.communication_campaign_id,
            conn=conn,
        )
        if campaign is None:
            raise CommunicationRoutingValidationError("communication_campaign_not_found")

    resolution = await recipient_repo.get_resolution_by_intent_for_update(
        communication_intent_id=payload.communication_intent_id,
        conn=conn,
    )
    if resolution is None:
        raise CommunicationRoutingValidationError("recipient_resolution_not_found")
    if (
        payload.recipient_resolution_id is not None
        and str(resolution["recipient_resolution_id"]) != payload.recipient_resolution_id
    ):
        raise CommunicationRoutingValidationError("recipient_resolution_intent_mismatch")
    if str(resolution["resolution_status"]) != "current":
        raise CommunicationRoutingValidationError("recipient_resolution_not_current")

    schedule = None
    if payload.communication_schedule_id is not None:
        schedule = await scheduling_repo.get_schedule_by_id_for_update(
            communication_schedule_id=payload.communication_schedule_id,
            conn=conn,
        )
        if schedule is None:
            raise CommunicationRoutingValidationError("communication_schedule_not_found")
        if str(schedule["communication_intent_id"]) != payload.communication_intent_id:
            raise CommunicationRoutingValidationError("communication_schedule_intent_mismatch")
    else:
        schedule = await scheduling_repo.get_schedule_by_intent_for_update(
            communication_intent_id=payload.communication_intent_id,
            conn=conn,
        )
    return intent, resolution, schedule


async def route_communication_channels_in_transaction(
    payload: CommunicationChannelRoutingRequest,
    *,
    conn: Any,
) -> CommunicationChannelRoutingMutationResponse:
    request_fingerprint = _request_fingerprint(payload)
    intent, resolution, schedule = await _validate_references(payload, conn=conn)
    existing = await routing_repo.get_routing_by_intent_for_update(
        communication_intent_id=payload.communication_intent_id,
        conn=conn,
    )
    existing_event = await routing_repo.get_event_by_request_id(
        communication_intent_id=payload.communication_intent_id,
        request_id=payload.request_id,
        conn=conn,
    )
    if existing_event is not None:
        if str(existing_event["request_fingerprint"]) != request_fingerprint:
            raise CommunicationRoutingConflictError(
                "communication_channel_routing_request_conflict"
            )
        if existing is not None:
            decisions = await routing_repo.list_route_decisions_for_routing(
                channel_routing_id=str(existing["channel_routing_id"]),
                conn=conn,
            )
            return CommunicationChannelRoutingMutationResponse(
                routing=_routing_summary(existing, decisions)
            )

    if existing is not None and str(existing["request_fingerprint"]) == request_fingerprint:
        decisions = await routing_repo.list_route_decisions_for_routing(
            channel_routing_id=str(existing["channel_routing_id"]),
            conn=conn,
        )
        return CommunicationChannelRoutingMutationResponse(
            routing=_routing_summary(existing, decisions)
        )

    recipients = await recipient_repo.list_recipients_for_resolution(
        recipient_resolution_id=str(resolution["recipient_resolution_id"]),
        conn=conn,
    )
    subject_ids = tuple(
        sorted(
            {
                str(recipient["subject_id"])
                for recipient in recipients
                if str(recipient.get("recipient_state")) == "active"
            }
        )
    )
    preference_rows = await routing_repo.list_active_preferences_for_subjects(
        subject_ids=subject_ids,
        conn=conn,
    )
    decision_candidates = _build_decisions(
        payload=payload,
        intent=intent,
        recipients=recipients,
        preference_rows=preference_rows,
        schedule=schedule,
    )
    selected_count = sum(
        1 for decision in decision_candidates if decision["decision_state"] == "selected"
    )
    allowed_count = sum(
        1
        for decision in decision_candidates
        if decision["decision_state"] in {"selected", "delayed"}
    )
    blocked_count = len(decision_candidates) - allowed_count
    status = "current" if selected_count or allowed_count else "blocked"
    previous_status = str(existing["routing_status"]) if existing is not None else None
    routing = await routing_repo.upsert_routing(
        communication_intent_id=payload.communication_intent_id,
        communication_campaign_id=payload.communication_campaign_id
        or resolution.get("communication_campaign_id"),
        recipient_resolution_id=str(resolution["recipient_resolution_id"]),
        communication_schedule_id=(
            str(schedule["communication_schedule_id"]) if schedule is not None else None
        ),
        routing_status=status,
        channel_policy_ref=payload.channel_policy_ref,
        routing_strategy=payload.routing_strategy,
        allowed_channel_count=allowed_count,
        blocked_channel_count=blocked_count,
        selected_decision_count=selected_count,
        request_id=payload.request_id,
        request_fingerprint=request_fingerprint,
        routing_metadata={
            **_jsonable(payload.routing_metadata),
            "authority_phase": AUTHORITY_PHASE,
            "governance_version": communication_governance_service.read_governance_catalog().version,
            "recipient_resolution_consumed": True,
            "preferences_consumed": True,
            "scheduling_consumed": schedule is not None,
            "delivery_authority": False,
            "delivery_evidence_authority": False,
            "provider_authority": False,
            "frontend_authority": False,
        },
        failure_code=None if status == "current" else "routing_no_selected_channel",
        failure_detail=None if status == "current" else "no selected route decisions",
        routed_by_subject_id=payload.routed_by_subject_id,
        conn=conn,
    )
    decisions = await routing_repo.replace_route_decisions(
        channel_routing_id=str(routing["channel_routing_id"]),
        communication_intent_id=payload.communication_intent_id,
        decisions=decision_candidates,
        conn=conn,
    )
    await routing_repo.append_routing_event(
        channel_routing_id=str(routing["channel_routing_id"]),
        communication_intent_id=payload.communication_intent_id,
        communication_campaign_id=routing.get("communication_campaign_id"),
        event_type="routing_completed" if status == "current" else "routing_blocked",
        previous_routing_status=previous_status,
        next_routing_status=status,
        actor_subject_id=payload.routed_by_subject_id,
        request_id=payload.request_id,
        request_fingerprint=request_fingerprint,
        audit_metadata=_audit_metadata(),
        conn=conn,
    )
    return CommunicationChannelRoutingMutationResponse(
        routing=_routing_summary(routing, decisions)
    )


async def route_communication_channels(
    payload: CommunicationChannelRoutingRequest,
) -> CommunicationChannelRoutingMutationResponse:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            response = await route_communication_channels_in_transaction(
                payload,
                conn=conn,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    _emit_routing_event(
        event_type="routed",
        result="accepted",
        communication_intent_id=response.routing.communication_intent_id,
        channel_routing_id=response.routing.channel_routing_id,
        selected_decision_count=response.routing.selected_decision_count,
    )
    return response


async def read_communication_channel_routing(
    communication_intent_id: str,
) -> CommunicationChannelRoutingResponse:
    routing = await routing_repo.get_routing_by_intent(
        communication_intent_id=communication_intent_id
    )
    if routing is None:
        raise CommunicationRoutingNotFoundError("communication_channel_routing_not_found")
    decisions = await routing_repo.list_route_decisions_for_routing(
        channel_routing_id=str(routing["channel_routing_id"])
    )
    return CommunicationChannelRoutingResponse(
        routing=_routing_summary(routing, decisions)
    )


def read_communication_channel_routing_capabilities() -> (
    CommunicationChannelRoutingCapabilityClassification
):
    return CommunicationChannelRoutingCapabilityClassification()
