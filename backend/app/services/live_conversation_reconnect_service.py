
from __future__ import annotations

import asyncio
from dataclasses import dataclass
import logging
from typing import Any, Mapping

from . import gathering_conversation_service
from . import live_conversation_delivery_service as delivery_service
from . import live_conversation_socket_service as socket_service


logger = logging.getLogger(__name__)


# Where the client says it is. Its runtime shape is `LCE.0`'s, exactly as the
# delivered and intake frames' are: no wire authority is defined here.
#
# It is the client's statement of the last position it received, and it is
# never trusted for anything but bounding what is sent back to that same
# client. A subject cannot obtain a message, an order, a visibility, or an
# eligibility by choosing a value: the projection this is applied to was
# already resolved for that subject by the authorities that own those answers.
CONVERSATION_CATCH_UP_CURSOR_PARAM = "after_message_sequence"

CONVERSATION_CATCH_UP_FROM_START = 0

CATCH_UP_RESULT_DELIVERED = "delivered"
CATCH_UP_RESULT_NOTHING_TO_FILL = "nothing_to_fill"
CATCH_UP_RESULT_INTERRUPTED = "interrupted"
CATCH_UP_RESULT_REFUSED = "refused"
CATCH_UP_RESULT_UNAVAILABLE = "canonical_order_unavailable"

REASON_CONVERSATION_NOT_FOUND = "gathering_conversation_not_found"
REASON_CANONICAL_ORDER_UNAVAILABLE = "canonical_order_unavailable"
REASON_SEND_INTERRUPTED = "gap_send_interrupted"


def _emit_catch_up_event(
    *,
    event_type: str,
    result: str,
    gathering_id: str | None = None,
    subject_id: str | None = None,
    connection_id: str | None = None,
    cursor: int | None = None,
    gap_size: int | None = None,
    delivered: int | None = None,
    highest_sequence_delivered: int | None = None,
    reason_code: str | None = None,
    authority_source: str | None = None,
) -> None:
    """Structured evidence, with the boundaries of this slice stated as data.

    Mirrors the shipped conversation, socket, delivery and intake observability
    shapes. No message body is ever logged, and no field below is authority for
    anything.

    `cursor`, `gap_size` and `delivered` are the re-establishment evidence CPWM
    v3 §5 sizes `R_ws` from. They are measurements of what happened, and they
    are not, and never become, a target.
    """
    logger.info(
        "live_conversation_reconnect_%s",
        event_type,
        extra={
            "live_conversation_reconnect": {
                "event_type": event_type,
                "result": result,
                "gathering_id": gathering_id,
                "subject_id": subject_id,
                "connection_id": connection_id,
                # What the client said it held, and what was ordered above it.
                "client_cursor": cursor,
                "gap_size": gap_size,
                "delivered": delivered,
                # The backend-assigned canonical position of the last frame put
                # on the wire. Carried as evidence; assigned nowhere but at
                # acceptance.
                "highest_sequence_delivered": highest_sequence_delivered,
                "reason_code": reason_code,
                "authority_source": authority_source,
                # None of these are true of catch-up, and the event says so
                # rather than leaving it to be read in.
                "message_body_logged": False,
                "freshness_target_set": False,
                "poll_interval_set": False,
                "delivery_is_ordering_truth": False,
                "canonical_order_altered": False,
                "visible_item_removed": False,
                "visibility_decided": False,
                "read_state_advanced": False,
                "eligibility_created": False,
                "client_supplied_ordering_read": False,
                "client_supplied_identity_read": False,
                "second_socket_created": False,
                "connection_registry_mutated": False,
                "cross_process_delivery": False,
                "backplane_topology_selected": False,
                "socket_ceiling_or_rate_set": False,
                "production_reach_activated": False,
                "write_intake": False,
                "register_surface": False,
                "moderation_transition": False,
                "learner_action_requested": False,
                "frontend_authority": False,
                "provider_dependency": False,
            }
        },
    )


# --- Where the client says it is --------------------------------------------


def read_catch_up_cursor(value: Any) -> int:
    if isinstance(value, bool):
        return CONVERSATION_CATCH_UP_FROM_START
    if isinstance(value, int):
        return max(CONVERSATION_CATCH_UP_FROM_START, value)
    try:
        parsed = int(str(value).strip())
    except (TypeError, ValueError):
        return CONVERSATION_CATCH_UP_FROM_START
    return max(CONVERSATION_CATCH_UP_FROM_START, parsed)


# --- What the gap is --------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ConversationCatchUpOutcome:
    """What one catch-up filled. Evidence, and authority for nothing."""

    result: str
    gathering_id: str
    subject_id: str
    cursor: int
    gap_size: int
    delivered: int
    highest_sequence_delivered: int | None = None
    reason_code: str | None = None

    @property
    def complete(self) -> bool:
        return self.delivered == self.gap_size


async def read_gap_after_cursor(
    *,
    gathering_id: str,
    subject_id: str,
    cursor: int,
) -> list[Any]:
    projection = await gathering_conversation_service.read_conversation_for_subject(
        gathering_id=gathering_id,
        subject_id=subject_id,
    )
    return [
        message
        for message in projection.messages
        if int(message.message_sequence) > cursor
    ]


# --- The catch-up -----------------------------------------------------------


async def deliver_conversation_catch_up(
    *,
    connection: socket_service.ConversationSocketConnection,
    subject: Mapping[str, Any] | None = None,
    cursor: int = CONVERSATION_CATCH_UP_FROM_START,
    send_attempts: int = delivery_service.DEFAULT_DELIVERY_SEND_ATTEMPTS,
) -> ConversationCatchUpOutcome:
    gathering_id = connection.identity.gathering_id
    subject_id = connection.identity.subject_id
    normalized_cursor = read_catch_up_cursor(cursor)

    _emit_catch_up_event(
        event_type="catch_up_started",
        result="started",
        gathering_id=gathering_id,
        subject_id=subject_id,
        connection_id=connection.connection_id,
        cursor=normalized_cursor,
    )

    try:
        gap = await read_gap_after_cursor(
            gathering_id=gathering_id,
            subject_id=subject_id,
            cursor=normalized_cursor,
        )
    except gathering_conversation_service.GatheringConversationForbiddenError as refusal:
        return _nothing_filled(
            connection=connection,
            cursor=normalized_cursor,
            result=CATCH_UP_RESULT_REFUSED,
            reason_code=str(refusal) or None,
        )
    except gathering_conversation_service.GatheringConversationNotFoundError:
        return _nothing_filled(
            connection=connection,
            cursor=normalized_cursor,
            result=CATCH_UP_RESULT_REFUSED,
            reason_code=REASON_CONVERSATION_NOT_FOUND,
        )
    except asyncio.CancelledError:
        raise
    except Exception:
        # The canonical order could not be read. Nothing is invented, nothing
        # is remembered, and nothing is sent on an unanswered question.
        return _nothing_filled(
            connection=connection,
            cursor=normalized_cursor,
            result=CATCH_UP_RESULT_UNAVAILABLE,
            reason_code=REASON_CANONICAL_ORDER_UNAVAILABLE,
        )

    if not gap:
        return _nothing_filled(
            connection=connection,
            cursor=normalized_cursor,
            result=CATCH_UP_RESULT_NOTHING_TO_FILL,
        )

    delivered = 0
    highest: int | None = None
    interrupted = False
    for message in gap:
        frame = delivery_service.build_delivery_frame(
            gathering_id=gathering_id,
            message=message,
        )
        reached = await delivery_service.deliver_frame_to_connection(
            connection,
            frame,
            attempts=send_attempts,
        )
        if not reached:
            # Prefix integrity: the socket stops here rather than being handed
            # a later message with an earlier one missing under it. Behind is
            # permitted; wrong is not (§4.3 guarantees 2 and 3).
            interrupted = True
            break
        delivered += 1
        highest = int(message.message_sequence)

    outcome = ConversationCatchUpOutcome(
        result=(
            CATCH_UP_RESULT_INTERRUPTED if interrupted else CATCH_UP_RESULT_DELIVERED
        ),
        gathering_id=gathering_id,
        subject_id=subject_id,
        cursor=normalized_cursor,
        gap_size=len(gap),
        delivered=delivered,
        highest_sequence_delivered=highest,
        reason_code=REASON_SEND_INTERRUPTED if interrupted else None,
    )
    _emit_catch_up_event(
        event_type="catch_up_complete",
        result=outcome.result,
        gathering_id=outcome.gathering_id,
        subject_id=outcome.subject_id,
        connection_id=connection.connection_id,
        cursor=outcome.cursor,
        gap_size=outcome.gap_size,
        delivered=outcome.delivered,
        highest_sequence_delivered=outcome.highest_sequence_delivered,
        reason_code=outcome.reason_code,
    )
    return outcome


def _nothing_filled(
    *,
    connection: socket_service.ConversationSocketConnection,
    cursor: int,
    result: str,
    reason_code: str | None = None,
) -> ConversationCatchUpOutcome:
    """A catch-up that filled nothing: no frame, no closure, no trace."""
    outcome = ConversationCatchUpOutcome(
        result=result,
        gathering_id=connection.identity.gathering_id,
        subject_id=connection.identity.subject_id,
        cursor=cursor,
        gap_size=0,
        delivered=0,
        reason_code=reason_code,
    )
    _emit_catch_up_event(
        event_type="catch_up_complete",
        result=outcome.result,
        gathering_id=outcome.gathering_id,
        subject_id=outcome.subject_id,
        connection_id=connection.connection_id,
        cursor=outcome.cursor,
        gap_size=0,
        delivered=0,
        reason_code=outcome.reason_code,
    )
    return outcome


async def catch_up_established_connection(
    *,
    connection: socket_service.ConversationSocketConnection,
    subject: Mapping[str, Any],
    cursor: int = CONVERSATION_CATCH_UP_FROM_START,
    send_attempts: int = delivery_service.DEFAULT_DELIVERY_SEND_ATTEMPTS,
) -> bool:
    outcome = await deliver_conversation_catch_up(
        connection=connection,
        subject=subject,
        cursor=cursor,
        send_attempts=send_attempts,
    )
    return outcome.delivered > 0
