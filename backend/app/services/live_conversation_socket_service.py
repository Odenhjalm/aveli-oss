
from __future__ import annotations

import asyncio
from dataclasses import dataclass
import logging
from typing import Any, Protocol
from uuid import uuid4


logger = logging.getLogger(__name__)


# --- Refusal and termination vocabulary -------------------------------------

CONVERSATION_SOCKET_REFUSAL_CLOSE_CODE = 1008

# Post-accept terminations use application close codes (RFC 6455 4000-4999) so a
# client can tell an ordinary lifecycle termination from a transport failure.
# A close code is a wire detail, not authority: none of these grants, withholds,
# or reports eligibility.
CONVERSATION_SOCKET_CLOSE_LESSON_ENDED = 4001
CONVERSATION_SOCKET_CLOSE_ELIGIBILITY_LOST = 4002
CONVERSATION_SOCKET_CLOSE_SUPERSEDED = 4003
CONVERSATION_SOCKET_CLOSE_TEARDOWN = 4004
CONVERSATION_SOCKET_CLOSE_NORMAL = 1000

REFUSAL_UNAUTHENTICATED = "unauthenticated"
REFUSAL_APP_ENTRY_DENIED = "app_entry_denied"
REFUSAL_CLASSROOM_ACCESS_DENIED = "classroom_access_denied"
# One code, because the authority returns one answer. The live-state projection
# an eligible subject reads is the same projection an ineligible subject reads,
# and it does not separate "no lesson is live" from "this lesson is not this
# subject's". The socket adds no finer resolution than the authority gives it.
REFUSAL_NO_LIVE_LESSON_FOR_SUBJECT = "no_live_lesson_for_subject"

TERMINATION_LESSON_ENDED = "lesson_ended"
TERMINATION_ELIGIBILITY_LOST = "eligibility_lost"
TERMINATION_SUPERSEDED = "superseded_by_newer_socket"
TERMINATION_TEARDOWN = "teardown"
TERMINATION_TRANSPORT_FAILURE = "transport_failure"
TERMINATION_CLIENT_DISCONNECT = "client_disconnect"
TERMINATION_SUPERVISION_FAILED = "lifecycle_supervision_failed"

# The live-lesson states during which a lesson is open. "ending" is a session
# whose scheduled end has passed while its broadcast is still live: the lesson
# has not ended, so a socket held for it has not lost its lesson.
LIVE_LESSON_STATES = frozenset({"live", "ending"})

DEFAULT_LIFECYCLE_SUPERVISION_INTERVAL_SECONDS = 15.0


class ConversationSocketTransport(Protocol):

    async def accept(self, subprotocol: str | None = None) -> None: ...

    async def receive(self) -> dict[str, Any]: ...

    async def close(self, code: int = 1000) -> None: ...


class ConversationCatchUpHandler(Protocol):

    async def __call__(
        self,
        *,
        connection: "ConversationSocketConnection",
        subject: dict[str, Any],
    ) -> bool: ...


class ConversationIntakeHandler(Protocol):

    async def __call__(
        self,
        *,
        connection: "ConversationSocketConnection",
        subject: dict[str, Any],
        frame: dict[str, Any],
    ) -> bool: ...


def _emit_socket_event(
    *,
    event_type: str,
    result: str,
    classroom_id: str | None = None,
    gathering_id: str | None = None,
    subject_id: str | None = None,
    connection_id: str | None = None,
    reason_code: str | None = None,
    authority_source: str | None = None,
) -> None:
    logger.info(
        "live_conversation_socket_%s",
        event_type,
        extra={
            "live_conversation_socket": {
                "event_type": event_type,
                "result": result,
                "classroom_id": classroom_id,
                "gathering_id": gathering_id,
                "subject_id": subject_id,
                "connection_id": connection_id,
                "reason_code": reason_code,
                "authority_source": authority_source,
                # The socket is a pipe. None of these are true of it, and the
                # event says so rather than leaving it to be read in.
                "socket_resolved_eligibility": False,
                "socket_carries_authority": False,
                "conversation_delivery": False,
                "inbound_frame_interpreted_here": False,
                "socket_assigned_order": False,
                "catch_up_performed_here": False,
                "presence_or_typing_signal": False,
                "classroom_state_delivery": False,
                "media_transport_dependency": False,
                "provider_dependency": False,
                "frontend_authority": False,
                "message_body_logged": False,
            }
        },
    )


# --- Establishment ----------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ConversationSocketIdentity:
    """What "one socket per subject per lesson" is keyed by."""

    gathering_id: str
    subject_id: str


@dataclass(frozen=True, slots=True)
class ConversationSocketEstablishment:
    subject_id: str
    subject_role: str
    classroom_id: str
    gathering_id: str
    authority_source: str

    @property
    def identity(self) -> ConversationSocketIdentity:
        return ConversationSocketIdentity(
            gathering_id=self.gathering_id,
            subject_id=self.subject_id,
        )


@dataclass(frozen=True, slots=True)
class ConversationSocketRefusal:
    reason_code: str


async def resolve_conversation_socket_establishment(
    *,
    classroom_id: str,
    subject: dict[str, Any],
) -> ConversationSocketEstablishment | ConversationSocketRefusal:
    from . import classroom_live_projection_service

    subject_id = str(subject.get("id") or "").strip()
    subject_role = str(subject.get("role") or "").strip()
    normalized_classroom_id = str(classroom_id or "").strip()
    if not subject_id:
        return ConversationSocketRefusal(REFUSAL_UNAUTHENTICATED)

    if lesson_id := subject.get("invited_gathering_id"):
        from . import classroom_projection_service

        row = await classroom_projection_service.read_invited_lesson(
            subject_id, lesson_id, normalized_classroom_id
        )
        projection = (
            await classroom_projection_service.invited_live_state(row) if row else None
        )
    else:
        projection = (
            await classroom_live_projection_service.read_live_state_for_subject(
                normalized_classroom_id,
                user_id=subject_id,
                subject_role=subject_role,
            )
        )
    if projection is None:
        return ConversationSocketRefusal(REFUSAL_CLASSROOM_ACCESS_DENIED)
    if projection.state not in LIVE_LESSON_STATES or projection.gathering_id is None:
        return ConversationSocketRefusal(REFUSAL_NO_LIVE_LESSON_FOR_SUBJECT)

    return ConversationSocketEstablishment(
        subject_id=subject_id,
        subject_role=subject_role,
        classroom_id=normalized_classroom_id,
        gathering_id=str(projection.gathering_id),
        authority_source="classroom_access_authority+classroom_live_broadcast_authority",
    )


# --- The held connection ----------------------------------------------------


@dataclass(frozen=True, slots=True)
class ConversationSocketTermination:
    reason_code: str
    close_code: int | None


class ConversationSocketConnection:

    def __init__(
        self,
        *,
        identity: ConversationSocketIdentity,
        classroom_id: str,
        transport: ConversationSocketTransport,
        connection_id: str | None = None,
    ) -> None:
        self.identity = identity
        self.classroom_id = classroom_id
        self.transport = transport
        self.connection_id = connection_id or uuid4().hex
        self.discarded_inbound_frames = 0
        self._termination: ConversationSocketTermination | None = None
        self._closed = False

    @property
    def termination(self) -> ConversationSocketTermination | None:
        return self._termination

    @property
    def closed(self) -> bool:
        return self._closed

    def record_termination(
        self,
        *,
        reason_code: str,
        close_code: int | None,
    ) -> None:
        """First cause wins; a later one never rewrites why the socket ended."""
        if self._termination is None:
            self._termination = ConversationSocketTermination(
                reason_code=reason_code,
                close_code=close_code,
            )

    def record_discarded_inbound_frame(self) -> None:
        self.discarded_inbound_frames += 1

    async def close(
        self,
        *,
        reason_code: str | None = None,
        close_code: int | None = None,
    ) -> None:
        """Close once, and never raise on a socket that is already gone."""
        if reason_code is not None:
            self.record_termination(reason_code=reason_code, close_code=close_code)
        if self._closed:
            return
        self._closed = True
        termination = self._termination
        code = (
            termination.close_code
            if termination is not None and termination.close_code is not None
            else CONVERSATION_SOCKET_CLOSE_NORMAL
        )
        try:
            await self.transport.close(code=code)
        except Exception:
            # A transport that is already gone is a closed transport. There is
            # nothing left to retain and nothing to report as authority.
            return


class ConversationSocketRegistry:

    def __init__(self) -> None:
        self._connections: dict[
            ConversationSocketIdentity, ConversationSocketConnection
        ] = {}

    def register(
        self,
        connection: ConversationSocketConnection,
    ) -> ConversationSocketConnection | None:
        """Register, returning whichever socket this one displaces."""
        displaced = self._connections.get(connection.identity)
        if displaced is connection:
            return None
        self._connections[connection.identity] = connection
        return displaced

    def release(self, connection: ConversationSocketConnection) -> bool:
        """Remove this exact connection, leaving a successor's entry alone."""
        current = self._connections.get(connection.identity)
        if current is not connection:
            return False
        del self._connections[connection.identity]
        return True

    def lookup(
        self,
        identity: ConversationSocketIdentity,
    ) -> ConversationSocketConnection | None:
        return self._connections.get(identity)

    def active_connection_count(self) -> int:
        return len(self._connections)

    def identities(self) -> tuple[ConversationSocketIdentity, ...]:
        return tuple(self._connections)


CONVERSATION_SOCKET_REGISTRY = ConversationSocketRegistry()


# --- The lifecycle ----------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ConversationSocketOutcome:
    established: bool
    refusal_reason_code: str | None = None
    termination_reason_code: str | None = None
    connection_id: str | None = None
    gathering_id: str | None = None
    discarded_inbound_frames: int = 0


async def refuse_conversation_socket(
    transport: ConversationSocketTransport,
    *,
    reason_code: str,
    classroom_id: str,
    subject_id: str | None = None,
) -> ConversationSocketOutcome:
    """Refuse a handshake before it is accepted. Nothing is established."""
    _emit_socket_event(
        event_type="establishment_refused",
        result="refused",
        classroom_id=classroom_id or None,
        subject_id=subject_id,
        reason_code=reason_code,
    )
    try:
        await transport.close(code=CONVERSATION_SOCKET_REFUSAL_CLOSE_CODE)
    except Exception:
        pass
    return ConversationSocketOutcome(
        established=False,
        refusal_reason_code=reason_code,
    )


async def _hold_until_disconnect(
    connection: ConversationSocketConnection,
    *,
    subject: dict[str, Any],
    intake: ConversationIntakeHandler | None = None,
) -> None:
    while True:
        try:
            message = await connection.transport.receive()
        except asyncio.CancelledError:
            raise
        except Exception:
            connection.record_termination(
                reason_code=TERMINATION_TRANSPORT_FAILURE,
                close_code=None,
            )
            return
        if str(message.get("type") or "") == "websocket.disconnect":
            connection.record_termination(
                reason_code=TERMINATION_CLIENT_DISCONNECT,
                close_code=None,
            )
            return
        if intake is not None and await intake(
            connection=connection,
            subject=subject,
            frame=message,
        ):
            continue
        connection.record_discarded_inbound_frame()


def _discard_task_outcome(task: "asyncio.Task[Any]") -> None:
    """Retrieve and drop a finished task's outcome, so none is left unread."""
    if task.cancelled():
        return
    task.exception()


async def _offer_catch_up(
    connection: ConversationSocketConnection,
    *,
    subject: dict[str, Any],
    catch_up: ConversationCatchUpHandler,
) -> None:
    try:
        await catch_up(connection=connection, subject=subject)
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.warning(
            "live_conversation_socket_catch_up_handler_failed",
            exc_info=True,
        )


async def _supervise_lifecycle(
    connection: ConversationSocketConnection,
    *,
    classroom_id: str,
    subject: dict[str, Any],
    interval_seconds: float,
) -> None:
    while True:
        await asyncio.sleep(interval_seconds)
        resolution = await resolve_conversation_socket_establishment(
            classroom_id=classroom_id,
            subject=subject,
        )
        if isinstance(resolution, ConversationSocketRefusal):
            if resolution.reason_code == REFUSAL_NO_LIVE_LESSON_FOR_SUBJECT:
                connection.record_termination(
                    reason_code=TERMINATION_LESSON_ENDED,
                    close_code=CONVERSATION_SOCKET_CLOSE_LESSON_ENDED,
                )
            else:
                connection.record_termination(
                    reason_code=TERMINATION_ELIGIBILITY_LOST,
                    close_code=CONVERSATION_SOCKET_CLOSE_ELIGIBILITY_LOST,
                )
            return
        if resolution.gathering_id != connection.identity.gathering_id:
            # The lesson this socket was established for is no longer the live
            # one. A socket belongs to one lesson and never migrates to another.
            connection.record_termination(
                reason_code=TERMINATION_LESSON_ENDED,
                close_code=CONVERSATION_SOCKET_CLOSE_LESSON_ENDED,
            )
            return


async def run_conversation_socket(
    transport: ConversationSocketTransport,
    *,
    classroom_id: str,
    subject: dict[str, Any],
    registry: ConversationSocketRegistry | None = None,
    supervision_interval_seconds: float = (
        DEFAULT_LIFECYCLE_SUPERVISION_INTERVAL_SECONDS
    ),
    intake: ConversationIntakeHandler | None = None,
    catch_up: ConversationCatchUpHandler | None = None,
    accept_subprotocol: str | None = None,
) -> ConversationSocketOutcome:
    active_registry = registry if registry is not None else CONVERSATION_SOCKET_REGISTRY
    normalized_classroom_id = str(classroom_id or "").strip()

    resolution = await resolve_conversation_socket_establishment(
        classroom_id=normalized_classroom_id,
        subject=subject,
    )
    if isinstance(resolution, ConversationSocketRefusal):
        return await refuse_conversation_socket(
            transport,
            reason_code=resolution.reason_code,
            classroom_id=normalized_classroom_id,
            subject_id=str(subject.get("id") or "").strip() or None,
        )

    connection = ConversationSocketConnection(
        identity=resolution.identity,
        classroom_id=resolution.classroom_id,
        transport=transport,
    )
    displaced = active_registry.register(connection)
    if displaced is not None:
        # One per subject per lesson: the older socket is closed before the
        # newer one is accepted, so two are never open at once.
        await displaced.close(
            reason_code=TERMINATION_SUPERSEDED,
            close_code=CONVERSATION_SOCKET_CLOSE_SUPERSEDED,
        )
        _emit_socket_event(
            event_type="socket_superseded",
            result="closed",
            classroom_id=displaced.classroom_id,
            gathering_id=displaced.identity.gathering_id,
            subject_id=displaced.identity.subject_id,
            connection_id=displaced.connection_id,
            reason_code=TERMINATION_SUPERSEDED,
        )

    try:
        if accept_subprotocol is None:
            await transport.accept()
        else:
            await transport.accept(subprotocol=accept_subprotocol)
    except Exception:
        active_registry.release(connection)
        connection.record_termination(
            reason_code=TERMINATION_TRANSPORT_FAILURE,
            close_code=None,
        )
        _emit_socket_event(
            event_type="establishment_failed",
            result="failed",
            classroom_id=resolution.classroom_id,
            gathering_id=resolution.gathering_id,
            subject_id=resolution.subject_id,
            connection_id=connection.connection_id,
            reason_code=TERMINATION_TRANSPORT_FAILURE,
        )
        return ConversationSocketOutcome(
            established=False,
            termination_reason_code=TERMINATION_TRANSPORT_FAILURE,
            connection_id=connection.connection_id,
            gathering_id=resolution.gathering_id,
        )

    if active_registry.lookup(connection.identity) is not connection:
        # A newer socket for the same subject and lesson displaced this one
        # while the handshake was completing. Two are never held: this one
        # never enters the hold loop and closes immediately.
        connection.record_termination(
            reason_code=TERMINATION_SUPERSEDED,
            close_code=CONVERSATION_SOCKET_CLOSE_SUPERSEDED,
        )
        await connection.close()
        _emit_socket_event(
            event_type="socket_superseded",
            result="closed",
            classroom_id=connection.classroom_id,
            gathering_id=connection.identity.gathering_id,
            subject_id=connection.identity.subject_id,
            connection_id=connection.connection_id,
            reason_code=TERMINATION_SUPERSEDED,
        )
        return ConversationSocketOutcome(
            established=False,
            termination_reason_code=TERMINATION_SUPERSEDED,
            connection_id=connection.connection_id,
            gathering_id=connection.identity.gathering_id,
        )

    _emit_socket_event(
        event_type="socket_established",
        result="accepted",
        classroom_id=resolution.classroom_id,
        gathering_id=resolution.gathering_id,
        subject_id=resolution.subject_id,
        connection_id=connection.connection_id,
        authority_source=resolution.authority_source,
    )

    catch_up_task = (
        asyncio.create_task(_offer_catch_up(connection, subject=subject, catch_up=catch_up))
        if catch_up is not None
        else None
    )
    hold_task = asyncio.create_task(
        _hold_until_disconnect(connection, subject=subject, intake=intake)
    )
    supervision_task = asyncio.create_task(
        _supervise_lifecycle(
            connection,
            classroom_id=normalized_classroom_id,
            subject=subject,
            interval_seconds=supervision_interval_seconds,
        )
    )
    lifecycle_tasks = (hold_task, supervision_task)
    try:
        try:
            done, _pending = await asyncio.wait(
                set(lifecycle_tasks),
                return_when=asyncio.FIRST_COMPLETED,
            )
        except asyncio.CancelledError:
            connection.record_termination(
                reason_code=TERMINATION_TEARDOWN,
                close_code=CONVERSATION_SOCKET_CLOSE_TEARDOWN,
            )
            raise
        for task in done:
            if task.cancelled():
                continue
            if task.exception() is not None:
                connection.record_termination(
                    reason_code=TERMINATION_SUPERVISION_FAILED,
                    close_code=CONVERSATION_SOCKET_CLOSE_NORMAL,
                )
    finally:
        for task in (*lifecycle_tasks, catch_up_task):
            if task is not None and not task.done():
                task.cancel()
        await asyncio.gather(*lifecycle_tasks, return_exceptions=True)
        if catch_up_task is not None:
            catch_up_task.add_done_callback(_discard_task_outcome)
        active_registry.release(connection)
        await connection.close()
        termination = connection.termination
        _emit_socket_event(
            event_type="socket_terminated",
            result="closed",
            classroom_id=connection.classroom_id,
            gathering_id=connection.identity.gathering_id,
            subject_id=connection.identity.subject_id,
            connection_id=connection.connection_id,
            reason_code=(
                termination.reason_code if termination is not None else None
            ),
        )

    termination = connection.termination
    return ConversationSocketOutcome(
        established=True,
        termination_reason_code=(
            termination.reason_code if termination is not None else None
        ),
        connection_id=connection.connection_id,
        gathering_id=connection.identity.gathering_id,
        discarded_inbound_frames=connection.discarded_inbound_frames,
    )
