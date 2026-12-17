
from __future__ import annotations

from dataclasses import dataclass
import asyncio
import json
import logging
import time
from typing import Any, Mapping

from pydantic import ValidationError

from ..schemas import gathering_conversations as schemas
from . import gathering_conversation_service
from . import live_conversation_delivery_service as delivery_service
from . import live_conversation_socket_service as socket_service


logger = logging.getLogger(__name__)


# The intake frame's discriminator. Its runtime shape is `LCE.0`'s, exactly as
# the delivered frame's is: no frame, payload, field name or acknowledgement
# form is defined as governance here, and none is claimed.
CONVERSATION_INTAKE_FRAME_TYPE = "gathering_conversation.message_intent"

# The one field an intent carries. Everything else a frame contains is not read.
CONVERSATION_INTAKE_BODY_FIELD = "message_body"

BROADCAST_WINDOW_AUTHORITY_SOURCE = "classroom_live_broadcast_authority"

BROADCAST_WINDOW_OPEN_AUTHORITY_SOURCE = (
    "classroom_access_authority+classroom_live_broadcast_authority"
)

INTAKE_RESULT_ACCEPTED = "accepted"
INTAKE_RESULT_REFUSED = "refused"
INTAKE_RESULT_UNAVAILABLE = "acceptance_unavailable"

REASON_INTENT_NOT_WELL_FORMED = "intent_not_well_formed"
REASON_CONVERSATION_NOT_FOUND = "gathering_conversation_not_found"
REASON_ACCEPTANCE_UNAVAILABLE = "acceptance_unavailable"


def _emit_intake_event(
    *,
    event_type: str,
    result: str,
    gathering_id: str | None = None,
    subject_id: str | None = None,
    connection_id: str | None = None,
    message_id: str | None = None,
    message_sequence: int | None = None,
    reason_code: str | None = None,
    authority_source: str | None = None,
) -> None:
    """Structured evidence, with the boundaries of this slice stated as data.

    Mirrors the shipped conversation, socket and delivery observability shapes.
    No message body is ever logged, and no field below is authority for anything.
    """
    logger.info(
        "live_conversation_intake_%s",
        event_type,
        extra={
            "live_conversation_intake": {
                "event_type": event_type,
                "result": result,
                "gathering_id": gathering_id,
                "subject_id": subject_id,
                "connection_id": connection_id,
                "message_id": message_id,
                # The backend-assigned canonical position, recorded as evidence
                # of what acceptance assigned. It is not proposed, adjusted or
                # reinterpreted here, and a refused intent has none.
                "message_sequence": message_sequence,
                "reason_code": reason_code,
                "authority_source": authority_source,
                # None of these are true of intake, and the event says so rather
                # than leaving it to be read in.
                "message_body_logged": False,
                "socket_assigned_order": False,
                "socket_granted_eligibility": False,
                "socket_carries_authority": False,
                "moderation_bypassed": False,
                "client_supplied_ordering_read": False,
                "client_supplied_identity_read": False,
                "optimistic_state_is_truth": False,
                "http_intake_path_retired": False,
                "authoring_right_added_or_removed": False,
                "media_grant_touched": False,
                "acknowledgement_frame_sent": False,
                "wire_authority_defined": False,
                "cross_process_delivery": False,
                "backplane_topology_selected": False,
                "production_reach_activated": False,
                "eligibility_created": False,
                "reconnect_catch_up": False,
                "register_surface": False,
                "composer_surface": False,
                "moderation_transition": False,
                "frontend_authority": False,
                "provider_dependency": False,
            }
        },
    )


# --- What arrives -----------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ConversationMessageIntent:
    """One frame that declares itself authoring intent.

    It carries the raw body the subject wrote and nothing else. The value is
    unvalidated on purpose: validation is the acceptance point's DTO, and this
    dataclass exists only to say "this frame asked to author", never to decide
    whether it may.
    """

    message_body: Any


def read_message_intent(frame: Mapping[str, Any]) -> ConversationMessageIntent | None:
    if str(frame.get("type") or "") != "websocket.receive":
        return None
    text = frame.get("text")
    if not isinstance(text, str):
        # A binary frame is not intake. Nothing here decodes one.
        return None
    try:
        decoded = json.loads(text)
    except (ValueError, TypeError):
        return None
    if not isinstance(decoded, dict):
        return None
    if decoded.get("type") != CONVERSATION_INTAKE_FRAME_TYPE:
        return None
    return ConversationMessageIntent(
        message_body=decoded.get(CONVERSATION_INTAKE_BODY_FIELD)
    )


# --- The window, consumed from the authority that owns it -------------------


BROADCAST_WINDOW_ACCESS_MEMO_TTL_SECONDS = (
    socket_service.DEFAULT_LIFECYCLE_SUPERVISION_INTERVAL_SECONDS / 3.0
)

# A bound on the map itself, so a process holding many lessons cannot grow it
# without limit. Entries are per (Gathering, subject) and expire on their own;
# this only stops an unbounded accumulation of expired ones.
_ACCESS_MEMO_MAX_ENTRIES = 4096

# Process-local, keyed on (classroom, subject, Gathering). Nothing here is
# shared between processes, written anywhere durable, or read as truth: it is a
# reuse of one authority's own recent answer, and every path below still asks
# the live-state authority itself.
_ACCESS_MEMO: dict[tuple[str, str, str], tuple[float, Any]] = {}


def reset_broadcast_window_access_memo() -> None:
    """Forget every reused access answer. For tests and for teardown."""
    _ACCESS_MEMO.clear()


def _access_memo_get(key: tuple[str, str, str]) -> Any | None:
    entry = _ACCESS_MEMO.get(key)
    if entry is None:
        return None
    expires_at, evaluation = entry
    if time.monotonic() >= expires_at:
        _ACCESS_MEMO.pop(key, None)
        return None
    return evaluation


def _access_memo_put(key: tuple[str, str, str], evaluation: Any) -> None:
    if len(_ACCESS_MEMO) >= _ACCESS_MEMO_MAX_ENTRIES:
        now = time.monotonic()
        for stale_key in [k for k, (exp, _) in _ACCESS_MEMO.items() if now >= exp]:
            _ACCESS_MEMO.pop(stale_key, None)
        if len(_ACCESS_MEMO) >= _ACCESS_MEMO_MAX_ENTRIES:
            _ACCESS_MEMO.clear()
    _ACCESS_MEMO[key] = (
        time.monotonic() + BROADCAST_WINDOW_ACCESS_MEMO_TTL_SECONDS,
        evaluation,
    )


def _access_memo_drop(key: tuple[str, str, str]) -> None:
    _ACCESS_MEMO.pop(key, None)


async def resolve_broadcast_window(
    *,
    classroom_id: str,
    subject: Mapping[str, Any],
    gathering_id: str,
) -> gathering_conversation_service.BroadcastAuthoringWindow:
    subject_id = str(subject.get("id") or "").strip()
    subject_role = str(subject.get("role") or "").strip()
    normalized_classroom_id = str(classroom_id or "").strip()
    if not subject_id:
        # The establishment authority's own first refusal, on the same terms.
        return gathering_conversation_service.BroadcastAuthoringWindow(
            is_open=False,
            authority_source=BROADCAST_WINDOW_AUTHORITY_SOURCE,
        )

    if subject.get("invited_gathering_id"):
        try:
            decision = await socket_service.resolve_conversation_socket_establishment(
                classroom_id=normalized_classroom_id, subject=dict(subject)
            )
        except Exception:
            logger.exception("invited_lesson_authoring_check_unavailable")
            decision = None
        allowed = isinstance(
            decision, socket_service.ConversationSocketEstablishment
        ) and decision.gathering_id == str(gathering_id)
        return gathering_conversation_service.BroadcastAuthoringWindow(
            is_open=allowed,
            authority_source=BROADCAST_WINDOW_OPEN_AUTHORITY_SOURCE
            if allowed
            else BROADCAST_WINDOW_AUTHORITY_SOURCE,
        )

    memo_key = (normalized_classroom_id, subject_id, str(gathering_id))
    from . import classroom_live_projection_service
    from . import classroom_projection_service

    try:
        # Pre-resolving the access authority is an optimisation and is treated
        # as one: if it is unavailable for any reason, nothing is remembered and
        # the composed authority below resolves access itself, exactly as it did
        # before this reuse existed. The reuse can make this path cheaper; it can
        # never be the reason it fails.
        access_evaluation = _access_memo_get(memo_key)
        if access_evaluation is None:
            try:
                access_evaluation = (
                    await classroom_projection_service.read_classroom_access(
                        normalized_classroom_id,
                        user_id=subject_id,
                        subject_role=subject_role,
                    )
                )
            except asyncio.CancelledError:
                raise
            except Exception:
                access_evaluation = None
            else:
                if access_evaluation is not None:
                    _access_memo_put(memo_key, access_evaluation)
        if access_evaluation is None:
            # The call this function has always made, unchanged in shape as well
            # as in meaning: the live-state authority resolves access itself.
            projection = (
                await classroom_live_projection_service.read_live_state_for_subject(
                    normalized_classroom_id,
                    user_id=subject_id,
                    subject_role=subject_role,
                )
            )
        else:
            projection = (
                await classroom_live_projection_service.read_live_state_for_subject(
                    normalized_classroom_id,
                    user_id=subject_id,
                    subject_role=subject_role,
                    access_evaluation=access_evaluation,
                )
            )
    except asyncio.CancelledError:
        raise
    except Exception:
        # An unanswered question also drops what was remembered: the next intent
        # resolves the access authority again rather than building on an answer
        # that may have been the thing that failed.
        _access_memo_drop(memo_key)
        # An authority that could not answer has not said yes. Nothing is
        # inferred, and nothing is authored on an unanswered question.
        return gathering_conversation_service.BroadcastAuthoringWindow(
            is_open=False,
            authority_source=BROADCAST_WINDOW_AUTHORITY_SOURCE,
        )

    if projection is None:
        # Classroom access denied. Whatever was remembered is dropped with it.
        _access_memo_drop(memo_key)
        return gathering_conversation_service.BroadcastAuthoringWindow(
            is_open=False,
            authority_source=BROADCAST_WINDOW_AUTHORITY_SOURCE,
        )
    if (
        projection.state not in socket_service.LIVE_LESSON_STATES
        or projection.gathering_id is None
    ):
        # The lesson is not live for this subject — it ended, or the subject is
        # no longer in its Audience Resolution. Both are the projection's answer,
        # read fresh on this intent, and both close the window now rather than
        # when anything expires.
        _access_memo_drop(memo_key)
        return gathering_conversation_service.BroadcastAuthoringWindow(
            is_open=False,
            authority_source=BROADCAST_WINDOW_AUTHORITY_SOURCE,
        )
    if str(projection.gathering_id) != str(gathering_id):
        # The live lesson is no longer the one this socket was admitted to. A
        # socket belongs to one lesson and authors into no other.
        _access_memo_drop(memo_key)
        return gathering_conversation_service.BroadcastAuthoringWindow(
            is_open=False,
            authority_source=BROADCAST_WINDOW_AUTHORITY_SOURCE,
        )
    return gathering_conversation_service.BroadcastAuthoringWindow(
        is_open=True,
        # Who decided, named exactly as the establishment authority names itself.
        authority_source=BROADCAST_WINDOW_OPEN_AUTHORITY_SOURCE,
    )


# --- The intake -------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ConversationIntakeOutcome:
    """What became of one intent. Evidence, and authority for nothing."""

    result: str
    gathering_id: str
    subject_id: str
    message_id: str | None = None
    message_sequence: int | None = None
    reason_code: str | None = None

    @property
    def accepted(self) -> bool:
        return self.result == INTAKE_RESULT_ACCEPTED


async def take_in_message_intent(
    *,
    connection: socket_service.ConversationSocketConnection,
    subject: Mapping[str, Any],
    frame: Mapping[str, Any],
    registry: socket_service.ConversationSocketRegistry | None = None,
    send_attempts: int = delivery_service.DEFAULT_DELIVERY_SEND_ATTEMPTS,
) -> bool:
    intent = read_message_intent(frame)
    if intent is None:
        return False
    await accept_message_intent(
        connection=connection,
        subject=subject,
        intent=intent,
        registry=registry,
        send_attempts=send_attempts,
    )
    return True


async def accept_message_intent(
    *,
    connection: socket_service.ConversationSocketConnection,
    subject: Mapping[str, Any],
    intent: ConversationMessageIntent,
    registry: socket_service.ConversationSocketRegistry | None = None,
    send_attempts: int = delivery_service.DEFAULT_DELIVERY_SEND_ATTEMPTS,
) -> ConversationIntakeOutcome:
    """Carry one intent to the acceptance point, and report what it decided.

    The subject and the Gathering are the connection's — the app-entry-
    authenticated subject the handshake admitted, and the Gathering the
    live-state authority resolved for it. Neither can be named by the frame, so
    an intent cannot be authored as another subject or aimed at another
    conversation.
    """
    gathering_id = connection.identity.gathering_id
    subject_id = connection.identity.subject_id

    _emit_intake_event(
        event_type="message_intent_received",
        result="started",
        gathering_id=gathering_id,
        subject_id=subject_id,
        connection_id=connection.connection_id,
    )

    try:
        payload = schemas.GatheringConversationAcceptMessageRequest(
            message_body=intent.message_body
        )
    except ValidationError:
        return _refused(
            connection=connection,
            reason_code=REASON_INTENT_NOT_WELL_FORMED,
        )

    window = await resolve_broadcast_window(
        classroom_id=connection.classroom_id,
        subject=subject,
        gathering_id=gathering_id,
    )

    try:
        delivered = await delivery_service.accept_and_deliver_message(
            gathering_id=gathering_id,
            subject_id=subject_id,
            payload=payload,
            broadcast_window=window,
            registry=registry,
            send_attempts=send_attempts,
        )
    except gathering_conversation_service.GatheringConversationForbiddenError as refusal:
        return _refused(
            connection=connection,
            reason_code=str(refusal) or None,
            authority_source=window.authority_source,
        )
    except gathering_conversation_service.GatheringConversationNotFoundError:
        return _refused(
            connection=connection,
            reason_code=REASON_CONVERSATION_NOT_FOUND,
            authority_source=window.authority_source,
        )
    except asyncio.CancelledError:
        raise
    except Exception:
        # Acceptance could not be reached. Nothing is accepted on an unanswered
        # question, and the socket survives its own failure to author.
        _emit_intake_event(
            event_type="intake_decision",
            result=INTAKE_RESULT_UNAVAILABLE,
            gathering_id=gathering_id,
            subject_id=subject_id,
            connection_id=connection.connection_id,
            reason_code=REASON_ACCEPTANCE_UNAVAILABLE,
        )
        return ConversationIntakeOutcome(
            result=INTAKE_RESULT_UNAVAILABLE,
            gathering_id=gathering_id,
            subject_id=subject_id,
            reason_code=REASON_ACCEPTANCE_UNAVAILABLE,
        )

    accepted = delivered.accepted.message
    outcome = ConversationIntakeOutcome(
        result=INTAKE_RESULT_ACCEPTED,
        gathering_id=str(delivered.accepted.conversation.summary.gathering_id),
        subject_id=subject_id,
        message_id=str(accepted.message_id),
        message_sequence=int(accepted.message_sequence),
    )
    _emit_intake_event(
        event_type="intake_decision",
        result=INTAKE_RESULT_ACCEPTED,
        gathering_id=outcome.gathering_id,
        subject_id=outcome.subject_id,
        connection_id=connection.connection_id,
        message_id=outcome.message_id,
        message_sequence=outcome.message_sequence,
        authority_source=window.authority_source,
    )
    return outcome


def _refused(
    *,
    connection: socket_service.ConversationSocketConnection,
    reason_code: str | None,
    authority_source: str | None = None,
) -> ConversationIntakeOutcome:
    """A refused intent: no position, no message, no frame, no trace."""
    _emit_intake_event(
        event_type="intake_decision",
        result=INTAKE_RESULT_REFUSED,
        gathering_id=connection.identity.gathering_id,
        subject_id=connection.identity.subject_id,
        connection_id=connection.connection_id,
        reason_code=reason_code,
        authority_source=authority_source,
    )
    return ConversationIntakeOutcome(
        result=INTAKE_RESULT_REFUSED,
        gathering_id=connection.identity.gathering_id,
        subject_id=connection.identity.subject_id,
        reason_code=reason_code,
    )
