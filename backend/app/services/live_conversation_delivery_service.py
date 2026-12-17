
from __future__ import annotations

from dataclasses import dataclass
import asyncio
import logging
from typing import TYPE_CHECKING, Any, Awaitable, Callable, Protocol

from ..schemas import gathering_conversations as schemas
from . import live_conversation_socket_service as socket_service
from .live_conversation_socket_service import (
    ConversationSocketConnection,
    ConversationSocketRegistry,
)

if TYPE_CHECKING:  # pragma: no cover - typing only
    # The acceptance point is named here for the signature and reached at
    # runtime only from the one coupling function below, so the delivery path
    # itself depends on nothing but the connection registry.
    from .gathering_conversation_service import BroadcastAuthoringWindow


logger = logging.getLogger(__name__)


# The delivered frame's discriminator. A receiver that does not recognise a
# frame interprets nothing, exactly as it did before delivery existed.
CONVERSATION_DELIVERY_FRAME_TYPE = "gathering_conversation.message_delivered"

# How many times one frame is offered to one socket before the attempt is
# recorded as undeliverable.
#
# This is a measurable, injectable implementation parameter, not a governance
# constant: CPWM v3 §5 reserves fan-out bounds to accepted target-topology
# measurement and records no `[O]` value. It is no socket ceiling, no message
# rate, and no fan-out constant. Every caller may set it, precisely so that
# measurement — not this file — settles what it should be.
DEFAULT_DELIVERY_SEND_ATTEMPTS = 2

DELIVERY_RESULT_DELIVERED = "delivered"
DELIVERY_RESULT_PARTIAL = "partially_delivered"
DELIVERY_RESULT_UNDELIVERED = "undelivered"
DELIVERY_RESULT_NO_HELD_SOCKET = "no_held_socket"


class ConversationDeliveryTransport(Protocol):

    async def send_json(self, data: dict[str, Any]) -> None: ...


def _emit_delivery_event(
    *,
    event_type: str,
    result: str,
    gathering_id: str | None = None,
    message_id: str | None = None,
    message_sequence: int | None = None,
    connections_targeted: int | None = None,
    delivered: int | None = None,
    undelivered: int | None = None,
) -> None:
    """Structured evidence, with the boundaries of this slice stated as data.

    Mirrors the shipped conversation and socket observability shapes. No message
    body is ever logged, and no field below is authority for anything.
    """
    logger.info(
        "live_conversation_delivery_%s",
        event_type,
        extra={
            "live_conversation_delivery": {
                "event_type": event_type,
                "result": result,
                "gathering_id": gathering_id,
                "message_id": message_id,
                # The backend-assigned canonical position, carried as evidence
                # of what was delivered. It is not assigned, adjusted, or
                # reinterpreted here.
                "message_sequence": message_sequence,
                "connections_targeted": connections_targeted,
                "delivered": delivered,
                "undelivered": undelivered,
                # None of these are true of fan-out, and the event says so
                # rather than leaving it to be read in.
                "message_body_logged": False,
                "delivery_is_ordering_truth": False,
                "visibility_decided": False,
                "visible_item_removed": False,
                "canonical_order_altered": False,
                "subscription_registry": False,
                "connection_registry_mutated": False,
                "cross_process_delivery": False,
                "backplane_topology_selected": False,
                "socket_ceiling_or_rate_set": False,
                "supported_scale_claim": False,
                "database_read_per_delivery": False,
                "write_intake": False,
                "reconnect_catch_up": False,
                "register_surface": False,
                "moderation_transition": False,
                "eligibility_created": False,
                "frontend_authority": False,
                "provider_dependency": False,
            }
        },
    )


# --- What is delivered ------------------------------------------------------


def build_delivery_frame(
    *,
    gathering_id: str,
    message: schemas.GatheringConversationMessageProjection,
) -> dict[str, Any]:
    return {
        "type": CONVERSATION_DELIVERY_FRAME_TYPE,
        "gathering_id": str(gathering_id),
        "message": {
            "message_id": str(message.message_id),
            "message_sequence": int(message.message_sequence),
            "author_subject_id": (
                str(message.author_subject_id)
                if message.author_subject_id is not None
                else None
            ),
            "author_state": message.author_state,
            "author_display": {
                "display_name": message.author_display.display_name,
                "avatar_url": message.author_display.avatar_url,
            },
            # Carried exactly as projected. This module decides no visibility
            # (§6.1); it delivers what the projection says is deliverable.
            "visibility_state": message.visibility_state,
            "message_body": message.message_body,
            "created_at": message.created_at.isoformat(),
            "updated_at": message.updated_at.isoformat(),
        },
    }


# --- Who it is delivered to -------------------------------------------------


def held_connections_for_gathering(
    gathering_id: str,
    *,
    registry: ConversationSocketRegistry | None = None,
) -> tuple[ConversationSocketConnection, ...]:
    active_registry = (
        registry
        if registry is not None
        else socket_service.CONVERSATION_SOCKET_REGISTRY
    )
    normalized_gathering_id = str(gathering_id or "").strip()
    connections: list[ConversationSocketConnection] = []
    for identity in active_registry.identities():
        if identity.gathering_id != normalized_gathering_id:
            continue
        connection = active_registry.lookup(identity)
        if connection is not None:
            connections.append(connection)
    return tuple(connections)


def _sender(
    connection: ConversationSocketConnection,
) -> Callable[[dict[str, Any]], Awaitable[None]] | None:
    sender = getattr(connection.transport, "send_json", None)
    return sender if callable(sender) else None


# --- The delivery -----------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ConversationDeliveryOutcome:
    """What one fan-out reached. Evidence, and authority for nothing."""

    gathering_id: str
    message_id: str
    message_sequence: int
    connections_targeted: int
    delivered: int
    undelivered: int

    @property
    def result(self) -> str:
        if self.connections_targeted == 0:
            return DELIVERY_RESULT_NO_HELD_SOCKET
        if self.undelivered == 0:
            return DELIVERY_RESULT_DELIVERED
        if self.delivered == 0:
            return DELIVERY_RESULT_UNDELIVERED
        return DELIVERY_RESULT_PARTIAL


async def deliver_frame_to_connection(
    connection: ConversationSocketConnection,
    frame: dict[str, Any],
    *,
    attempts: int = DEFAULT_DELIVERY_SEND_ATTEMPTS,
) -> bool:
    if connection.closed:
        return False
    sender = _sender(connection)
    if sender is None:
        return False
    bounded_attempts = max(1, int(attempts))
    for attempt in range(bounded_attempts):
        try:
            await sender(frame)
            return True
        except asyncio.CancelledError:
            raise
        except Exception:
            if attempt + 1 >= bounded_attempts:
                return False
    return False


async def deliver_accepted_message(
    *,
    gathering_id: str,
    message: schemas.GatheringConversationMessageProjection,
    registry: ConversationSocketRegistry | None = None,
    send_attempts: int = DEFAULT_DELIVERY_SEND_ATTEMPTS,
) -> ConversationDeliveryOutcome:
    normalized_gathering_id = str(gathering_id or "").strip()
    connections = held_connections_for_gathering(
        normalized_gathering_id,
        registry=registry,
    )
    frame = build_delivery_frame(
        gathering_id=normalized_gathering_id,
        message=message,
    )

    results = await asyncio.gather(
        *(
            deliver_frame_to_connection(connection, frame, attempts=send_attempts)
            for connection in connections
        ),
        return_exceptions=False,
    )
    delivered = sum(1 for reached in results if reached)

    outcome = ConversationDeliveryOutcome(
        gathering_id=normalized_gathering_id,
        message_id=str(message.message_id),
        message_sequence=int(message.message_sequence),
        connections_targeted=len(connections),
        delivered=delivered,
        undelivered=len(connections) - delivered,
    )
    _emit_delivery_event(
        event_type="message_fan_out",
        result=outcome.result,
        gathering_id=outcome.gathering_id or None,
        message_id=outcome.message_id,
        message_sequence=outcome.message_sequence,
        connections_targeted=outcome.connections_targeted,
        delivered=outcome.delivered,
        undelivered=outcome.undelivered,
    )
    return outcome


# --- Acceptance, coupled to delivery ----------------------------------------


@dataclass(frozen=True, slots=True)
class AcceptedMessageDelivery:
    accepted: schemas.GatheringConversationMessageResponse
    delivery: ConversationDeliveryOutcome


async def accept_and_deliver_message(
    *,
    gathering_id: str,
    subject_id: str,
    payload: schemas.GatheringConversationAcceptMessageRequest,
    broadcast_window: "BroadcastAuthoringWindow",
    registry: ConversationSocketRegistry | None = None,
    send_attempts: int = DEFAULT_DELIVERY_SEND_ATTEMPTS,
) -> AcceptedMessageDelivery:
    from . import gathering_conversation_service

    accepted = await gathering_conversation_service.accept_message(
        gathering_id=gathering_id,
        subject_id=subject_id,
        payload=payload,
        broadcast_window=broadcast_window,
    )
    # The Gathering the backend resolved, not the one the caller named.
    resolved_gathering_id = str(accepted.conversation.summary.gathering_id)
    delivery = await deliver_accepted_message(
        gathering_id=resolved_gathering_id,
        message=accepted.message,
        registry=registry,
        send_attempts=send_attempts,
    )
    from . import live_conversation_backplane

    await live_conversation_backplane.publish_event(
        gathering_id=resolved_gathering_id,
        message_id=str(accepted.message.message_id),
        kind=live_conversation_backplane.EVENT_KIND_MESSAGE,
    )
    return AcceptedMessageDelivery(accepted=accepted, delivery=delivery)
