from __future__ import annotations

import hashlib
import logging
from typing import Any

from ..db import pool
from ..schemas.communication_delivery import (
    CommunicationDeliveryOrchestrationRequest,
)
from ..schemas.communication_delivery_evidence import (
    CommunicationDeliveryEvidenceRecordRequest,
)
from ..schemas.communication_history import CommunicationHistoryRecordRequest
from ..schemas.communication_intents import CommunicationIntentCreateRequest
from ..schemas.communication_projection import CommunicationProjectionCreateRequest
from ..schemas.communication_recipients import (
    RecipientResolutionInputRecipient,
    RecipientResolutionRequest,
)
from ..schemas.communication_routing import CommunicationChannelRoutingRequest
from ..schemas.communication_source_product import (
    CommunicationSourceProductCapabilityClassification,
    CommunicationSourceProductProjectionSummary,
    CommunicationSourceProductRequest,
    CommunicationSourceProductResponse,
    CommunicationSourceProductSummary,
)
from . import (
    communication_delivery_evidence_service,
    communication_delivery_service,
    communication_history_service,
    communication_intent_service,
    communication_projection_service,
    communication_routing_service,
    recipient_resolution_service,
)


logger = logging.getLogger(__name__)

AUTHORITY_PHASE = "CP.14"
AUTHORITY_OWNER = "backend_source_product_communication_boundary"


class CommunicationSourceProductError(RuntimeError):
    pass


class CommunicationSourceProductValidationError(
    CommunicationSourceProductError,
    ValueError,
):
    pass


def _child_request_id(base_request_id: str, phase: str, identity: str | None = None) -> str:
    material = f"{base_request_id}:{phase}:{identity or ''}"
    digest = hashlib.sha256(material.encode("utf-8")).hexdigest()[:16]
    prefix = base_request_id[:48]
    phase_token = phase[:36]
    return f"{prefix}.cp14.{phase_token}.{digest}"


def _intent_payload(
    payload: CommunicationSourceProductRequest,
) -> CommunicationIntentCreateRequest:
    return CommunicationIntentCreateRequest(
        request_id=_child_request_id(payload.request_id, "intent"),
        source_product_type=payload.source_product_type,
        source_product_id=payload.source_product_id,
        source_reference=payload.source_reference,
        intent_category=payload.intent_category,
        intent_purpose=payload.intent_purpose,
        priority_ref=payload.priority_ref,
        policy_ref=payload.policy_ref,
        template_family_ref=payload.template_family_ref,
        created_by_subject_id=payload.actor_subject_id,
    )


def _recipient_payload(
    payload: CommunicationSourceProductRequest,
    *,
    communication_intent_id: str,
) -> RecipientResolutionRequest:
    return RecipientResolutionRequest(
        request_id=_child_request_id(payload.request_id, "recipients"),
        communication_intent_id=communication_intent_id,
        source_kind="explicit_users",
        source_refs={
            "authority_phase": AUTHORITY_PHASE,
            "source_product_type": payload.source_product_type,
            "source_product_id": payload.source_product_id,
            "source_product_boundary": True,
        },
        explicit_recipients=tuple(
            RecipientResolutionInputRecipient(
                subject_id=recipient.subject_id,
                recipient_role=recipient.recipient_role,
                recipient_state=recipient.recipient_state,
                resolution_reason=recipient.resolution_reason,
                source_authority=recipient.source_authority,
                evidence_refs=recipient.evidence_refs,
                source_snapshot=recipient.source_snapshot,
            )
            for recipient in payload.recipients
        ),
        resolved_by_subject_id=payload.actor_subject_id,
        resolution_metadata={
            "authority_phase": AUTHORITY_PHASE,
            "source_product_boundary": True,
        },
    )


def _routing_payload(
    payload: CommunicationSourceProductRequest,
    *,
    communication_intent_id: str,
    recipient_resolution_id: str,
) -> CommunicationChannelRoutingRequest:
    return CommunicationChannelRoutingRequest(
        request_id=_child_request_id(payload.request_id, "routing"),
        communication_intent_id=communication_intent_id,
        recipient_resolution_id=recipient_resolution_id,
        channel_policy_ref=payload.channel_policy_ref,
        routing_strategy=payload.routing_strategy,
        allowed_channels=payload.allowed_channels,
        blocked_channels=payload.blocked_channels,
        preferred_channels=payload.preferred_channels,
        routing_metadata={
            "authority_phase": AUTHORITY_PHASE,
            "source_product_boundary": True,
            "projection_surface_ref": payload.projection_surface_ref,
        },
        routed_by_subject_id=payload.actor_subject_id,
    )


def _delivery_payload(
    payload: CommunicationSourceProductRequest,
    *,
    communication_intent_id: str,
    recipient_resolution_id: str,
    channel_routing_id: str,
) -> CommunicationDeliveryOrchestrationRequest:
    return CommunicationDeliveryOrchestrationRequest(
        request_id=_child_request_id(payload.request_id, "delivery"),
        communication_intent_id=communication_intent_id,
        recipient_resolution_id=recipient_resolution_id,
        channel_routing_id=channel_routing_id,
        delivery_strategy="route_decision_orchestration",
        orchestration_metadata={
            "authority_phase": AUTHORITY_PHASE,
            "source_product_boundary": True,
            "transport_invoked": False,
        },
        orchestrated_by_subject_id=payload.actor_subject_id,
    )


def _evidence_payload(
    payload: CommunicationSourceProductRequest,
    *,
    communication_intent_id: str,
    communication_delivery_id: str,
    communication_delivery_request_id: str,
) -> CommunicationDeliveryEvidenceRecordRequest:
    return CommunicationDeliveryEvidenceRecordRequest(
        request_id=_child_request_id(
            payload.request_id,
            "evidence",
            communication_delivery_request_id,
        ),
        communication_intent_id=communication_intent_id,
        communication_delivery_id=communication_delivery_id,
        communication_delivery_request_id=communication_delivery_request_id,
        evidence_source_kind="delivery_request",
        evidence_source_ref=communication_delivery_request_id,
        evidence_signal_kind="delivery_requested",
        evidence_state="delivery_requested",
        evidence_reason="source_product.requested",
        correlation_ref=_child_request_id(
            payload.request_id,
            "correlation",
            communication_delivery_request_id,
        ),
        evidence_metadata={
            "authority_phase": AUTHORITY_PHASE,
            "source_product_boundary": True,
            "fact_recorded": "delivery_requested",
        },
        recorded_by_subject_id=payload.actor_subject_id,
    )


def _history_payload(
    payload: CommunicationSourceProductRequest,
    *,
    communication_intent_id: str,
    communication_delivery_evidence_id: str,
) -> CommunicationHistoryRecordRequest:
    return CommunicationHistoryRecordRequest(
        request_id=_child_request_id(
            payload.request_id,
            "history",
            communication_delivery_evidence_id,
        ),
        communication_intent_id=communication_intent_id,
        communication_delivery_evidence_id=communication_delivery_evidence_id,
        history_metadata={
            "authority_phase": AUTHORITY_PHASE,
            "source_product_boundary": True,
        },
        recorded_by_subject_id=payload.actor_subject_id,
    )


def _projection_payload(
    payload: CommunicationSourceProductRequest,
    *,
    communication_intent_id: str,
    communication_history_id: str,
) -> CommunicationProjectionCreateRequest:
    return CommunicationProjectionCreateRequest(
        request_id=_child_request_id(
            payload.request_id,
            "projection",
            communication_history_id,
        ),
        communication_intent_id=communication_intent_id,
        communication_history_id=communication_history_id,
        surface_ref=payload.projection_surface_ref,
        projection_context_ref=payload.projection_context_ref,
        projection_reason=payload.projection_reason,
        projection_metadata={
            "authority_phase": AUTHORITY_PHASE,
            "source_product_boundary": True,
            "product_surface_consumption": True,
        },
        projected_by_subject_id=payload.actor_subject_id,
    )


def _emit_source_product_event(
    *,
    event_type: str,
    result: str,
    source_product_type: str | None = None,
    communication_intent_id: str | None = None,
    projection_count: int | None = None,
) -> None:
    logger.info(
        "communication_source_product_%s",
        event_type,
        extra={
            "communication_source_product": {
                "event_type": event_type,
                "result": result,
                "source_product_type": source_product_type,
                "communication_intent_id": communication_intent_id,
                "projection_count": projection_count,
                "authority_phase": AUTHORITY_PHASE,
                "source_products_retain_source_truth": True,
                "canonical_communication_chain": True,
                "product_surface_projection_only": True,
                "provider_authority": False,
                "transport_send": False,
                "frontend_authority": False,
            }
        },
    )


async def create_source_product_communication_in_transaction(
    payload: CommunicationSourceProductRequest,
    *,
    conn: Any,
) -> CommunicationSourceProductResponse:
    intent_response = await communication_intent_service.create_communication_intent_in_transaction(
        _intent_payload(payload),
        conn=conn,
    )
    intent = intent_response.communication_intent

    recipient_response = (
        await recipient_resolution_service.resolve_recipients_in_transaction(
            _recipient_payload(
                payload,
                communication_intent_id=intent.communication_intent_id,
            ),
            conn=conn,
        )
    )
    recipient_resolution = recipient_response.recipient_resolution

    routing_response = (
        await communication_routing_service.route_communication_channels_in_transaction(
            _routing_payload(
                payload,
                communication_intent_id=intent.communication_intent_id,
                recipient_resolution_id=recipient_resolution.recipient_resolution_id,
            ),
            conn=conn,
        )
    )
    routing = routing_response.routing

    delivery_response = (
        await communication_delivery_service.orchestrate_communication_delivery_in_transaction(
            _delivery_payload(
                payload,
                communication_intent_id=intent.communication_intent_id,
                recipient_resolution_id=recipient_resolution.recipient_resolution_id,
                channel_routing_id=routing.channel_routing_id,
            ),
            conn=conn,
        )
    )
    delivery = delivery_response.delivery

    projection_summaries: list[CommunicationSourceProductProjectionSummary] = []
    for delivery_request in delivery.requests:
        evidence_response = (
            await communication_delivery_evidence_service.record_delivery_evidence_in_transaction(
                _evidence_payload(
                    payload,
                    communication_intent_id=intent.communication_intent_id,
                    communication_delivery_id=delivery.communication_delivery_id,
                    communication_delivery_request_id=(
                        delivery_request.communication_delivery_request_id
                    ),
                ),
                conn=conn,
            )
        )
        evidence = evidence_response.evidence
        history_response = (
            await communication_history_service.record_communication_history_in_transaction(
                _history_payload(
                    payload,
                    communication_intent_id=intent.communication_intent_id,
                    communication_delivery_evidence_id=(
                        evidence.communication_delivery_evidence_id
                    ),
                ),
                conn=conn,
            )
        )
        history = history_response.history
        projection_response = (
            await communication_projection_service.create_communication_projection_in_transaction(
                _projection_payload(
                    payload,
                    communication_intent_id=intent.communication_intent_id,
                    communication_history_id=history.communication_history_id,
                ),
                conn=conn,
            )
        )
        projection = projection_response.projection
        projection_summaries.append(
            CommunicationSourceProductProjectionSummary(
                communication_projection_id=projection.communication_projection_id,
                communication_history_id=projection.communication_history_id,
                communication_delivery_evidence_id=(
                    projection.communication_delivery_evidence_id
                ),
                communication_delivery_request_id=(
                    projection.communication_delivery_request_id
                ),
                communication_recipient_id=projection.communication_recipient_id,
                subject_id=projection.subject_id,
                channel_ref=projection.channel_ref,
                surface_ref=projection.surface_ref,
                projection_context_ref=projection.projection_context_ref,
            )
        )

    response = CommunicationSourceProductResponse(
        communication=CommunicationSourceProductSummary(
            communication_intent_id=intent.communication_intent_id,
            recipient_resolution_id=recipient_resolution.recipient_resolution_id,
            channel_routing_id=routing.channel_routing_id,
            communication_delivery_id=delivery.communication_delivery_id,
            communication_projection_ids=tuple(
                item.communication_projection_id for item in projection_summaries
            ),
            recipient_count=recipient_resolution.recipient_count,
            delivery_request_count=len(delivery.requests),
            evidence_count=len(projection_summaries),
            history_count=len(projection_summaries),
            projection_count=len(projection_summaries),
            projections=tuple(projection_summaries),
        )
    )
    _emit_source_product_event(
        event_type="communication_projected",
        result="accepted",
        source_product_type=payload.source_product_type,
        communication_intent_id=intent.communication_intent_id,
        projection_count=response.communication.projection_count,
    )
    return response


async def create_source_product_communication(
    payload: CommunicationSourceProductRequest,
) -> CommunicationSourceProductResponse:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            response = await create_source_product_communication_in_transaction(
                payload,
                conn=conn,
            )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise
    return response


def read_source_product_communication_capabilities(
) -> CommunicationSourceProductCapabilityClassification:
    return CommunicationSourceProductCapabilityClassification()
