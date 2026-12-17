
from __future__ import annotations

import asyncio
from dataclasses import dataclass
import logging
from typing import Any

from ..schemas import gathering_conversations as schemas
from . import gathering_conversation_moderation_service as moderation_service
from . import gathering_conversation_service
from . import live_conversation_delivery_service as delivery_service
from .live_conversation_socket_service import (
    ConversationSocketConnection,
    ConversationSocketRegistry,
)


logger = logging.getLogger(__name__)


# The delivered frame's discriminator. A receiver that does not recognise a
# frame interprets nothing, exactly as it did before this delivery existed —
# which is what makes adding it safe for a client that has not been updated.
CONVERSATION_MODERATION_FRAME_TYPE = "gathering_conversation.message_moderated"

MODERATION_DISPOSITION_PROJECTED = "projected"
MODERATION_DISPOSITION_WITHDRAWN = "withdrawn"

MODERATION_DELIVERY_RESULT_DELIVERED = "delivered"
MODERATION_DELIVERY_RESULT_PARTIAL = "partially_delivered"
MODERATION_DELIVERY_RESULT_UNDELIVERED = "undelivered"
MODERATION_DELIVERY_RESULT_NO_HELD_SOCKET = "no_held_socket"
# The origin has handed the delivery to the background and has not waited for
# it. It is not "undelivered": nothing has been attempted yet, and what this
# reports is that the transition committed and the propagation was scheduled.
MODERATION_DELIVERY_RESULT_SCHEDULED = "scheduled"

REASON_UNKNOWN_ACTION = moderation_service.REASON_UNKNOWN_ACTION


def _emit_moderation_delivery_event(
    *,
    event_type: str,
    result: str,
    gathering_id: str | None = None,
    message_id: str | None = None,
    connections_targeted: int | None = None,
    projected_frames: int | None = None,
    withdrawn_frames: int | None = None,
    delivered: int | None = None,
    undelivered: int | None = None,
    unresolved: int | None = None,
) -> None:
    logger.info(
        "live_conversation_moderation_delivery_%s",
        event_type,
        extra={
            "live_conversation_moderation_delivery": {
                "event_type": event_type,
                "result": result,
                "gathering_id": gathering_id,
                "message_id": message_id,
                "connections_targeted": connections_targeted,
                "projected_frames": projected_frames,
                "withdrawn_frames": withdrawn_frames,
                "delivered": delivered,
                "undelivered": undelivered,
                # Connections whose own projection could not be read. They are
                # sent nothing at all — never a withdrawal.
                "unresolved": unresolved,
                # None of these are true of this delivery, and the event says so
                # rather than leaving it to be read in.
                "message_body_logged": False,
                "moderation_transition_performed": False,
                "moderation_authority_created": False,
                "visibility_decided": False,
                "frontend_visibility_decision": False,
                "frontend_authority": False,
                "delivery_is_ordering_truth": False,
                "canonical_order_altered": False,
                "uniform_fan_out_changed": False,
                "item_removed_without_transition": False,
                "read_state_advanced": False,
                "eligibility_created": False,
                "connection_registry_mutated": False,
                "socket_transport_intake": False,
                "acknowledgement_expected": False,
                "cross_process_delivery": False,
                "backplane_topology_selected": False,
                "socket_ceiling_or_rate_set": False,
                "supported_scale_claim": False,
                "pin_transition": False,
                "durable_audit_row_written": False,
                "substrate_defined": False,
                "production_reach_activated": False,
                "provider_dependency": False,
            }
        },
    )


# --- What is delivered ------------------------------------------------------


def build_moderation_frame(
    *,
    gathering_id: str,
    message_id: str,
    message: schemas.GatheringConversationMessageProjection | None,
) -> dict[str, Any]:
    normalized_gathering_id = str(gathering_id or "").strip()
    frame: dict[str, Any] = {
        "type": CONVERSATION_MODERATION_FRAME_TYPE,
        "gathering_id": normalized_gathering_id,
        "message_id": str(message_id or "").strip(),
    }
    if message is None:
        frame["disposition"] = MODERATION_DISPOSITION_WITHDRAWN
        frame["message"] = None
        return frame

    frame["disposition"] = MODERATION_DISPOSITION_PROJECTED
    frame["message"] = delivery_service.build_delivery_frame(
        gathering_id=normalized_gathering_id,
        message=message,
    )["message"]
    return frame


# --- What one subject may see ------------------------------------------------


@dataclass(frozen=True, slots=True)
class _SubjectScopedFrame:
    frame: dict[str, Any]
    withdrawn: bool


async def compose_subject_scoped_frame(
    *,
    gathering_id: str,
    message_id: str,
    subject_id: str,
) -> _SubjectScopedFrame | None:
    try:
        projection = await gathering_conversation_service.read_conversation_for_subject(
            gathering_id=gathering_id,
            subject_id=subject_id,
        )
    except asyncio.CancelledError:
        raise
    except Exception:
        return None

    normalized_message_id = str(message_id or "").strip()
    moderated = next(
        (
            item
            for item in projection.messages
            if str(item.message_id) == normalized_message_id
        ),
        None,
    )
    return _SubjectScopedFrame(
        frame=build_moderation_frame(
            gathering_id=gathering_id,
            message_id=normalized_message_id,
            message=moderated,
        ),
        withdrawn=moderated is None,
    )


# --- The delivery ------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ModerationDeliveryOutcome:
    """What one moderation delivery reached. Evidence, and authority for nothing."""

    gathering_id: str
    message_id: str
    connections_targeted: int
    projected_frames: int
    withdrawn_frames: int
    delivered: int
    undelivered: int
    unresolved: int
    # True where this outcome describes a delivery that was handed to the
    # background rather than performed. The counts below it are then a snapshot
    # of what was scheduled, not of what was reached.
    scheduled: bool = False

    @property
    def result(self) -> str:
        if self.scheduled:
            return MODERATION_DELIVERY_RESULT_SCHEDULED
        if self.connections_targeted == 0:
            return MODERATION_DELIVERY_RESULT_NO_HELD_SOCKET
        if self.undelivered == 0 and self.unresolved == 0:
            return MODERATION_DELIVERY_RESULT_DELIVERED
        if self.delivered == 0:
            return MODERATION_DELIVERY_RESULT_UNDELIVERED
        return MODERATION_DELIVERY_RESULT_PARTIAL


async def deliver_moderated_message(
    *,
    gathering_id: str,
    message_id: str,
    registry: ConversationSocketRegistry | None = None,
    send_attempts: int = delivery_service.DEFAULT_DELIVERY_SEND_ATTEMPTS,
) -> ModerationDeliveryOutcome:
    normalized_gathering_id = str(gathering_id or "").strip()
    normalized_message_id = str(message_id or "").strip()
    connections: tuple[ConversationSocketConnection, ...] = (
        delivery_service.held_connections_for_gathering(
            normalized_gathering_id,
            registry=registry,
        )
    )

    projected = 0
    withdrawn = 0
    delivered = 0
    unresolved = 0
    for connection in connections:
        composed = await compose_subject_scoped_frame(
            gathering_id=normalized_gathering_id,
            message_id=normalized_message_id,
            # The connection's own subject, resolved by the establishment
            # authorities for this socket. It is never taken from a client, a
            # frame, or the acting teacher, so a moderation update cannot be
            # composed in another subject's name.
            subject_id=connection.identity.subject_id,
        )
        if composed is None:
            unresolved += 1
            continue
        if composed.withdrawn:
            withdrawn += 1
        else:
            projected += 1
        reached = await delivery_service.deliver_frame_to_connection(
            connection,
            composed.frame,
            attempts=send_attempts,
        )
        if reached:
            delivered += 1

    outcome = ModerationDeliveryOutcome(
        gathering_id=normalized_gathering_id,
        message_id=normalized_message_id,
        connections_targeted=len(connections),
        projected_frames=projected,
        withdrawn_frames=withdrawn,
        delivered=delivered,
        undelivered=(projected + withdrawn) - delivered,
        unresolved=unresolved,
    )
    _emit_moderation_delivery_event(
        event_type="moderation_delivery",
        result=outcome.result,
        gathering_id=outcome.gathering_id or None,
        message_id=outcome.message_id or None,
        connections_targeted=outcome.connections_targeted,
        projected_frames=outcome.projected_frames,
        withdrawn_frames=outcome.withdrawn_frames,
        delivered=outcome.delivered,
        undelivered=outcome.undelivered,
        unresolved=outcome.unresolved,
    )
    return outcome


_DELIVERY_LOOP_STATE: dict[Any, tuple[asyncio.Semaphore, set[Any]]] = {}


def _delivery_loop_state() -> tuple[asyncio.Semaphore, set[Any]]:
    loop = asyncio.get_running_loop()
    state = _DELIVERY_LOOP_STATE.get(loop)
    if state is None:
        state = (asyncio.Semaphore(1), set())
        _DELIVERY_LOOP_STATE[loop] = state
    return state


def schedule_moderated_message_delivery(
    *,
    gathering_id: str,
    message_id: str,
    registry: ConversationSocketRegistry | None = None,
    send_attempts: int = delivery_service.DEFAULT_DELIVERY_SEND_ATTEMPTS,
) -> ModerationDeliveryOutcome:
    """Schedule the subject-scoped delivery and return without performing it.

    Returns what is known synchronously — how many sockets this process holds for
    the Gathering — with `result == "scheduled"`. Never raises: scheduling a
    propagation cannot fail an act that has already committed.
    """
    normalized_gathering_id = str(gathering_id or "").strip()
    normalized_message_id = str(message_id or "").strip()
    connections = delivery_service.held_connections_for_gathering(
        normalized_gathering_id,
        registry=registry,
    )

    def _outcome(scheduled: bool) -> ModerationDeliveryOutcome:
        return ModerationDeliveryOutcome(
            gathering_id=normalized_gathering_id,
            message_id=normalized_message_id,
            connections_targeted=len(connections),
            projected_frames=0,
            withdrawn_frames=0,
            delivered=0,
            undelivered=0,
            unresolved=0,
            scheduled=scheduled,
        )

    async def _run() -> None:
        gate, _pending = _delivery_loop_state()
        async with gate:
            await deliver_moderated_message(
                gathering_id=normalized_gathering_id,
                message_id=normalized_message_id,
                registry=registry,
                send_attempts=send_attempts,
            )

    try:
        _gate, pending = _delivery_loop_state()
        task = asyncio.create_task(
            _run(),
            name=f"aveli-moderation-delivery-{normalized_message_id[:8]}",
        )
    except RuntimeError:
        # No running loop to schedule onto. The durable transition stands and the
        # poll carries it — the same guarantee a failed send already had.
        return _outcome(False)

    # Held so the task cannot be garbage-collected mid-flight, and discarded on
    # completion so the set cannot grow without bound.
    pending.add(task)
    task.add_done_callback(pending.discard)
    return _outcome(True)


async def drain_pending_moderation_deliveries(
    *, timeout: float | None = None
) -> int:
    """Wait for scheduled deliveries to finish. Returns how many were awaited.

    Called at shutdown *before* the pool closes — a delivery in flight reads the
    substrate, exactly as a backplane dispatch does — and used by tests that need
    the background propagation to be deterministic. Never raises.
    """
    try:
        _gate, pending = _delivery_loop_state()
    except RuntimeError:
        return 0
    outstanding = [task for task in pending if not task.done()]
    if not outstanding:
        return 0
    try:
        await asyncio.wait_for(
            asyncio.gather(*outstanding, return_exceptions=True),
            timeout=timeout,
        )
    except (asyncio.TimeoutError, asyncio.CancelledError):
        pass
    except Exception:  # noqa: BLE001 - draining never raises into shutdown
        pass
    return len(outstanding)


# --- The transition, coupled to its delivery ---------------------------------


@dataclass(frozen=True, slots=True)
class ModeratedMessageDelivery:
    moderated: schemas.GatheringConversationMessageResponse
    delivery: ModerationDeliveryOutcome


_MODERATION_ACTS = {
    moderation_service.ACTION_HIDE: moderation_service.hide_message,
    moderation_service.ACTION_RESTORE: moderation_service.restore_message,
    moderation_service.ACTION_REDACT: moderation_service.redact_message,
    moderation_service.ACTION_DELETE: moderation_service.delete_message,
}


async def moderate_and_deliver_message(
    *,
    action: str,
    gathering_id: str,
    message_id: str,
    payload: schemas.GatheringConversationModerationRequest,
    teacher_id: str,
    registry: ConversationSocketRegistry | None = None,
    send_attempts: int = delivery_service.DEFAULT_DELIVERY_SEND_ATTEMPTS,
) -> ModeratedMessageDelivery:
    act = _MODERATION_ACTS.get(str(action or "").strip())
    if act is None:
        raise moderation_service.GatheringModerationConflictError(REASON_UNKNOWN_ACTION)

    moderated = await act(
        gathering_id,
        message_id,
        payload,
        teacher_id=teacher_id,
    )
    # The Gathering and the message the backend resolved, never the ones the
    # caller named.
    resolved_gathering_id = str(moderated.conversation.summary.gathering_id)
    resolved_message_id = str(moderated.message.message_id)
    delivery = schedule_moderated_message_delivery(
        gathering_id=resolved_gathering_id,
        message_id=resolved_message_id,
        registry=registry,
        send_attempts=send_attempts,
    )
    # The sockets this process holds have now been updated. The sockets **other**
    # processes hold are announced to (`LCE.7`), so that each of them runs this
    # same subject-scoped delivery for its own connections — composing each
    # frame from that subject's own projection, on that process.
    #
    # What crosses the process boundary is the message's identity and nothing
    # else: no frame, no visibility state, no per-subject answer. §6.2's
    # authority was resolved at the origin, before the transition committed, and
    # a receiving process performs no transition and decides no visibility.
    #
    # It is deliberately last, and its outcome is deliberately not consulted:
    # the transition is committed and the local delivery has run, so a transport
    # failure has nothing to undo. A remote register that is not reached stays on
    # the durable gap-fill poll, which never carried the hidden item.
    from . import live_conversation_backplane

    await live_conversation_backplane.publish_event(
        gathering_id=resolved_gathering_id,
        message_id=resolved_message_id,
        kind=live_conversation_backplane.EVENT_KIND_MODERATION,
    )
    return ModeratedMessageDelivery(moderated=moderated, delivery=delivery)
