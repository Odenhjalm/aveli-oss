
from __future__ import annotations

import asyncio
from dataclasses import dataclass
import json
import logging
import os
from typing import Any, Callable
from uuid import UUID, uuid4

from ..config import settings
from . import live_conversation_socket_service as socket_service
from .live_conversation_socket_service import ConversationSocketRegistry


logger = logging.getLogger(__name__)


def _resolve_channel() -> str:
    environment = (
        os.environ.get("APP_ENV")
        or os.environ.get("ENVIRONMENT")
        or os.environ.get("ENV")
        or "local"
    ).strip().lower() or "local"
    return f"live:conv:events:{environment}"


BACKPLANE_CHANNEL = _resolve_channel()

# The two acts that have a local delivery to trigger, named by the slice that
# owns each. This is a closed set: an event of any other kind is ignored.
EVENT_KIND_MESSAGE = "message"
EVENT_KIND_MODERATION = "moderation"
BACKPLANE_EVENT_KINDS = (EVENT_KIND_MESSAGE, EVENT_KIND_MODERATION)

# How long a publish may take before it is abandoned.
#
# This bounds the one place the backplane touches an act's own path: a publish
# happens after the act has committed and after local delivery has run, and this
# is the ceiling on what a wedged broker can add to the caller's latency before
# the publish is dropped. It is an injectable implementation parameter and no
# governance constant — no rate, ceiling or fan-out constant is set here
# (CPWM v3 §5).
PUBLISH_TIMEOUT_SECONDS = 1.0

# Socket-level timeouts for the publishing client, so a broker that accepts a
# connection and then stops answering cannot hold a connection open behind the
# timeout above.
#
# It belongs to the **publisher only**. A read timeout is a promise that a reply
# is owed within it, which is true of `PUBLISH` and false of a subscription: a
# subscriber's whole job is to block on a socket that is silent, for as long as
# nobody publishes. Putting this on the subscriber made every quiet moment look
# like a broken broker — the connection dropped after two seconds of silence and
# reconnected on an ever-growing backoff, so the process was listening for about
# two seconds in every thirty-two. The publisher keeps the bound; the subscriber
# is given a client without one.
PUBLISH_SOCKET_TIMEOUT_SECONDS = 2.0

# How long establishing the publishing connection may take.
#
# Deliberately larger than `PUBLISH_TIMEOUT_SECONDS`, because it bounds a
# different thing. A publish is bounded tightly because it runs on an act's own
# path; *building* a connection — TCP, TLS, and the client's own handshake —
# cannot honour that budget and must not be asked to. `socket_connect_timeout`
# alone is `PUBLISH_SOCKET_TIMEOUT_SECONDS`, so a ceiling below it would cut off
# connects the transport still considers in progress.
#
# This is why the warm-up exists at all: a cold connect can never fit inside a
# publish, so a publish must never be the thing that performs one.
PUBLISH_CONNECT_TIMEOUT_SECONDS = 5.0

# How often the publishing connection is proved still alive.
#
# The publisher is kept warm for the same reason the subscriber is kept
# connected: a Redis connection left to cold-start inside a narrow timeout is a
# connection that fails. A process that publishes on every accepted message
# keeps its own connection warm as a side effect; a process that publishes
# *rarely* does not, and rarity is not an edge case — a process serving a
# moderation for a lesson whose messages are being accepted elsewhere publishes
# exactly once and never otherwise. Before this loop existed, every such publish
# found a cold connection, exceeded its budget, discarded the client on the way
# out, and so arrived cold again next time: the moderation never crossed.
#
# Chosen below a broker's idle reaping (Upstash and friends drop idle
# connections on the order of a minute) so the connection is used often enough
# to survive without being chatty.
PUBLISH_KEEPALIVE_INTERVAL_SECONDS = 20.0

# Reconnect backoff for the publisher's warm-up, bounded, in the same spirit as
# the subscriber's. A broker that is down is retried for as long as the process
# lives, because a publisher that gave up would be a process that silently
# stopped crossing — the failure this whole loop exists to end.
PUBLISH_KEEPALIVE_RETRY_INITIAL_SECONDS = 0.5
PUBLISH_KEEPALIVE_RETRY_MAX_SECONDS = 30.0

# How often the subscriber's client checks that its connection is still alive.
#
# This — not a read timeout — is what notices a broker that went away without
# closing the socket: `redis.asyncio` pings on an idle connection and a failed
# ping raises, which the reconnect loop already handles. Silence is normal and is
# not a failure; an unanswered ping is a failure and is treated as one.
SUBSCRIBE_HEALTH_CHECK_INTERVAL_SECONDS = 30

# How long letting go of a failed publishing client may take. Discarding one
# runs on the act's own path — it is what a failed publish does before it
# returns — so it is bounded for the same reason the publish is. A close that
# will not complete is abandoned rather than waited on.
CLIENT_CLOSE_TIMEOUT_SECONDS = 1.0

# How many announced events may wait to be dispatched before the oldest are
# dropped.
#
# Dispatching inline in the subscriber's read loop would be the obvious thing
# and is the wrong one: a moderation dispatch reads one projection per held
# socket, and a process holding many sockets would stop reading its Redis
# connection for as long as that takes. The broker's own pub/sub output buffer
# would then fill and Redis would **kill the subscriber** — dropping every event
# in the gap, on precisely the processes the backplane exists for. So the read
# loop only enqueues, and the queue is bounded rather than allowed to grow:
# under a burst the accelerator sheds and the durable poll carries it, which is
# the whole robustness frame stated as a data structure.
DISPATCH_QUEUE_MAXSIZE = 512

# How many dispatches run at once. More than one so a slow projection read does
# not stall the next event; few enough that a burst cannot claim a pool lease
# per event. An implementation parameter, not a bound (CPWM v3 §5).
DISPATCH_WORKERS = 4

# Reconnect backoff for the subscriber, bounded. A subscriber that lost its
# broker retries forever, because the alternative — giving up — would leave a
# process permanently deaf with no signal that it is.
SUBSCRIBE_RETRY_INITIAL_SECONDS = 0.5
SUBSCRIBE_RETRY_MAX_SECONDS = 30.0

# How long a subscription must have been held before the backoff is considered
# to have earned a reset. Without it, a broker that accepts a subscription and
# immediately drops it would be reconnected to twice a second forever, because
# every attempt would look like a success followed by a fresh failure.
SUBSCRIBE_STABLE_AFTER_SECONDS = 5.0


def _resolve_instance_origin() -> str:
    machine = (os.environ.get("FLY_MACHINE_ID") or "").strip() or "local"
    return f"{machine}-{uuid4().hex}"


INSTANCE_ORIGIN = _resolve_instance_origin()


DISPATCH_DELIVERED = "delivered"
DISPATCH_SKIPPED_SELF = "skipped_self_origin"
DISPATCH_NO_HELD_SOCKET = "no_held_socket"
DISPATCH_IGNORED = "ignored"


def _emit_backplane_event(
    *,
    event_type: str,
    result: str,
    gathering_id: str | None = None,
    message_id: str | None = None,
    kind: str | None = None,
    detail: str | None = None,
    level: int = logging.INFO,
) -> None:
    logger.log(
        level,
        "live_conversation_backplane_%s",
        event_type,
        extra={
            "live_conversation_backplane": {
                "event_type": event_type,
                "result": result,
                "gathering_id": gathering_id,
                "message_id": message_id,
                "kind": kind,
                "detail": detail,
                # None of these are true of the backplane, and the event says so
                # rather than leaving it to be read in.
                "message_body_logged": False,
                "message_body_on_the_wire": False,
                "frame_on_the_wire": False,
                "subject_scoped_frame_crossed_process": False,
                "authority_created": False,
                "moderation_transition_performed": False,
                "visibility_decided": False,
                # The backplane resolves neither. The subject-scoped delivery it
                # re-runs resolves both, per holding subject, on the process that
                # holds the socket — exactly as it does at the origin — so the
                # claim is that no *second* resolution exists, not that none does.
                "eligibility_resolved_by_backplane": False,
                "role_read_by_backplane": False,
                "wire_form_defined": False,
                "delivery_is_ordering_truth": False,
                "canonical_order_altered": False,
                "act_blocked_on_backplane": False,
                "act_rolled_back_on_backplane": False,
                "durable_state_written": False,
                "substrate_defined": False,
                "receiver_republished": False,
                "connection_registry_mutated": False,
                "uniform_fan_out_changed": False,
                "subject_scoped_delivery_changed": False,
                "socket_ceiling_or_rate_set": False,
                "supported_scale_claim": False,
                "production_reach_activated": False,
            }
        },
    )


# --- Who holds what ----------------------------------------------------------


def holds_gathering(
    gathering_id: str,
    *,
    registry: ConversationSocketRegistry | None = None,
) -> bool:
    active_registry = (
        registry
        if registry is not None
        else socket_service.CONVERSATION_SOCKET_REGISTRY
    )
    normalized_gathering_id = str(gathering_id or "").strip()
    if not normalized_gathering_id:
        return False
    return any(
        identity.gathering_id == normalized_gathering_id
        for identity in active_registry.identities()
    )


# --- What travels ------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class BackplaneEvent:
    """An identity, and deliberately nothing more.

    Four fields, none of which is content and none of which is authority: which
    Gathering, which message, which of the two local deliveries to run, and which
    process already ran it. Everything a receiver shows a subject is composed
    from the substrate on the receiving process, by the same code that composes
    it at the origin.
    """

    gathering_id: str
    message_id: str
    kind: str
    origin: str

    def to_payload(self) -> str:
        return json.dumps(
            {
                "gathering_id": self.gathering_id,
                "message_id": self.message_id,
                "kind": self.kind,
                "origin": self.origin,
            },
            separators=(",", ":"),
        )

    @property
    def is_wellformed(self) -> bool:
        return bool(
            self.origin
            and self.kind in BACKPLANE_EVENT_KINDS
            and _is_identifier(self.gathering_id)
            and _is_identifier(self.message_id)
        )


def _is_identifier(value: str) -> bool:
    """Is this the shape of an identifier the substrate could be asked about?

    The Gathering and the message are cast to `uuid` by every query that
    consumes them, so anything that is not a UUID is not an event about anything
    this process could deliver — it is a payload that would reach the database
    only to be rejected there. Recognising it here is the difference between
    "trusts the wire for nothing" and "forwards the wire to SQL".
    """
    try:
        UUID(value)
    except (ValueError, AttributeError, TypeError):
        return False
    return True


def parse_event(raw: Any) -> BackplaneEvent | None:
    """Read one published payload, trusting it for nothing.

    Anything that is not a well-formed event of a known kind is `None`, and the
    caller drops it. A malformed payload is not an error condition to recover
    from: the broker is shared infrastructure and the subscriber must survive
    whatever arrives on it, including nothing it recognises.
    """
    if isinstance(raw, (bytes, bytearray)):
        try:
            raw = raw.decode("utf-8")
        except UnicodeDecodeError:
            return None
    if not isinstance(raw, str):
        return None
    try:
        decoded = json.loads(raw)
    except (ValueError, TypeError):
        return None
    if not isinstance(decoded, dict):
        return None
    event = BackplaneEvent(
        gathering_id=str(decoded.get("gathering_id") or "").strip(),
        message_id=str(decoded.get("message_id") or "").strip(),
        kind=str(decoded.get("kind") or "").strip(),
        origin=str(decoded.get("origin") or "").strip(),
    )
    return event if event.is_wellformed else None


# --- The backplane -----------------------------------------------------------


ClientFactory = Callable[[], Any]


async def _close_quietly(closable: Any) -> None:
    """Let go of a transport object, bounded, and never raise for it.

    Closing runs on the act's own path — a failed publish discards its client
    before returning — and on shutdown, where a SIGTERM is already counting. A
    close that will not complete is abandoned: the object is being thrown away
    either way, and waiting on a broker that has stopped answering is exactly
    what the publish timeout above exists to prevent.
    """
    if closable is None:
        return
    closer = getattr(closable, "aclose", None) or getattr(closable, "close", None)
    if closer is None:
        return
    try:
        result = closer()
        if asyncio.iscoroutine(result):
            await asyncio.wait_for(result, timeout=CLIENT_CLOSE_TIMEOUT_SECONDS)
    except asyncio.CancelledError:
        raise
    except Exception:
        return


def _default_client_factory(
    redis_url: str,
    *,
    socket_timeout: float | None,
    socket_keepalive: bool = False,
) -> ClientFactory:
    """Build a client for one half of the backplane.

    `socket_timeout=None` means reads may block indefinitely, which is what a
    subscription requires and what a publish must never do. Connecting is bounded
    either way: a handshake that never completes is a failure for both halves.
    """

    def factory() -> Any:
        # Imported at call time so the dependency is only required where a
        # backplane is actually configured. With no `redis_url`, nothing here
        # runs and the module imports on a runtime without the package.
        from redis.asyncio import Redis

        options: dict[str, Any] = {
            "socket_connect_timeout": PUBLISH_SOCKET_TIMEOUT_SECONDS,
            "health_check_interval": SUBSCRIBE_HEALTH_CHECK_INTERVAL_SECONDS,
        }
        if socket_timeout is not None:
            options["socket_timeout"] = socket_timeout
        if socket_keepalive:
            options["socket_keepalive"] = True
        return Redis.from_url(redis_url, **options)

    return factory


def _default_publishing_client_factory(redis_url: str) -> ClientFactory:
    """The publishing half: bounded, because it runs on an act's own path."""
    return _default_client_factory(
        redis_url,
        socket_timeout=PUBLISH_SOCKET_TIMEOUT_SECONDS,
    )


def _default_subscribing_client_factory(redis_url: str) -> ClientFactory:
    """The listening half: no read timeout, because silence is not a failure.

    A subscription is idle exactly as often as nobody is talking, which on a
    lesson-scale conversation is most of the time. Liveness is the health check's
    to detect and TCP keepalive's to notice underneath it — neither of which
    mistakes quiet for death.
    """
    return _default_client_factory(
        redis_url,
        socket_timeout=None,
        socket_keepalive=True,
    )


class ConversationBackplane:
    """One process's end of the backplane: it publishes, and it listens.

    Both halves are best-effort by construction. `publish` never raises and never
    blocks past its timeout; the subscriber never raises out of its own task,
    survives a malformed payload and a dropped connection alike, and reconnects
    with backoff for as long as the process lives.
    """

    def __init__(
        self,
        *,
        redis_url: str | None = None,
        origin: str = INSTANCE_ORIGIN,
        client_factory: ClientFactory | None = None,
        registry: ConversationSocketRegistry | None = None,
    ) -> None:
        self._redis_url = (redis_url or "").strip() or None
        self.origin = origin
        # An injected factory stays exactly what it was: one factory, used by
        # both halves. The split below is the **default** path's only, because
        # the thing being split is a `redis.asyncio` socket option and a caller
        # that supplies its own client has already decided how it behaves.
        subscriber_factory = client_factory
        if client_factory is None and self._redis_url is not None:
            client_factory = _default_publishing_client_factory(self._redis_url)
            subscriber_factory = _default_subscribing_client_factory(self._redis_url)
        self._client_factory: ClientFactory | None = client_factory
        self._subscriber_client_factory: ClientFactory | None = subscriber_factory
        self._registry = registry
        self._publisher: Any | None = None
        self._publisher_lock = asyncio.Lock()
        self._subscriber_task: asyncio.Task[None] | None = None
        self._publisher_keepalive_task: asyncio.Task[None] | None = None
        self._dispatch_queue: asyncio.Queue[BackplaneEvent] | None = None
        self._dispatch_workers: list[asyncio.Task[None]] = []
        self._stopping = False
        self.dropped_events = 0
        # Set once the `SUBSCRIBE` command has been written on a live connection.
        # It is not a promise that the broker has registered it — the client does
        # not read that confirmation — so nothing gates on it: a process that is
        # not yet listening is a process that is behind, which is permitted.
        self.subscribed = asyncio.Event()

    @property
    def enabled(self) -> bool:
        """No transport configured means no backplane, and that is a full stop.

        Every publish and the whole subscriber are skipped, and the process
        behaves exactly as it did before this module existed: process-local
        realtime delivery over the durable poll.
        """
        return self._client_factory is not None

    # --- Publishing ----------------------------------------------------------

    async def _publishing_client(self) -> Any:
        async with self._publisher_lock:
            if self._publisher is None:
                factory = self._client_factory
                if factory is None:
                    raise RuntimeError("conversation backplane is not configured")
                self._publisher = factory()
            return self._publisher

    async def _discard_publisher(self) -> None:
        async with self._publisher_lock:
            client, self._publisher = self._publisher, None
        await _close_quietly(client)

    async def _prove_publisher(self, client: Any) -> None:
        ping = getattr(client, "ping", None)
        if ping is None:
            return
        result = ping()
        if asyncio.iscoroutine(result) or isinstance(result, asyncio.Future):
            await asyncio.wait_for(result, timeout=PUBLISH_CONNECT_TIMEOUT_SECONDS)

    async def _establish_publisher(self) -> bool:
        """Build and warm the publishing connection. Never raises.

        Failure is reported and swallowed for the same reason every other failure
        in this module is: no act is waiting on this, and a broker that cannot be
        reached leaves remote registers on the durable poll, which is where they
        were before the backplane existed.
        """
        if not self.enabled or self._stopping:
            return False
        async with self._publisher_lock:
            if self._publisher is not None:
                return True
            factory = self._client_factory
            if factory is None:
                return False
            client = factory()
            try:
                await self._prove_publisher(client)
            except asyncio.CancelledError:
                await _close_quietly(client)
                raise
            except Exception as exc:  # noqa: BLE001 - nothing escapes the keepalive
                await _close_quietly(client)
                _emit_backplane_event(
                    event_type="publish_keepalive",
                    result="unavailable",
                    detail=type(exc).__name__,
                )
                return False
            self._publisher = client
        _emit_backplane_event(event_type="publish_keepalive", result="established")
        return True

    async def _keepalive_once(self) -> bool:
        """One pass: prove the connection, or replace it. Never raises."""
        async with self._publisher_lock:
            client = self._publisher
        if client is None:
            return await self._establish_publisher()
        try:
            await self._prove_publisher(client)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - nothing may escape the keepalive
            await self._discard_publisher()
            _emit_backplane_event(
                event_type="publish_keepalive",
                result="lost",
                detail=type(exc).__name__,
            )
            return await self._establish_publisher()
        _emit_backplane_event(
            event_type="publish_keepalive", result="alive", level=logging.DEBUG
        )
        return True

    async def _run_publisher_keepalive(self) -> None:
        delay = 0.0
        while not self._stopping:
            if delay:
                await asyncio.sleep(delay)
                if self._stopping:
                    return
            healthy = await self._keepalive_once()
            if healthy:
                delay = PUBLISH_KEEPALIVE_INTERVAL_SECONDS
            else:
                delay = min(
                    max(delay * 2, PUBLISH_KEEPALIVE_RETRY_INITIAL_SECONDS),
                    PUBLISH_KEEPALIVE_RETRY_MAX_SECONDS,
                )

    async def publish(
        self,
        *,
        gathering_id: str,
        message_id: str,
        kind: str,
    ) -> bool:
        normalized_gathering_id = str(gathering_id or "").strip()
        normalized_message_id = str(message_id or "").strip()
        event = BackplaneEvent(
            gathering_id=normalized_gathering_id,
            message_id=normalized_message_id,
            kind=str(kind or "").strip(),
            origin=self.origin,
        )
        # `_stopping` is consulted so a publish racing shutdown cannot build a
        # fresh client after `stop` has already let the last one go — which
        # would leave one open with nothing left to close it.
        if not self.enabled or self._stopping or not event.is_wellformed:
            return False

        try:
            client = await self._publishing_client()
            await asyncio.wait_for(
                client.publish(BACKPLANE_CHANNEL, event.to_payload()),
                timeout=PUBLISH_TIMEOUT_SECONDS,
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - nothing may escape to an act
            # Deliberately every exception, including the timeout above and the
            # transport's own. This runs on the acceptance and moderation paths,
            # after those acts have committed, and no failure of a transport may
            # be allowed to surface there. Cancellation and process-level signals
            # are re-raised rather than swallowed: those are not the backplane's
            # failures to absorb.
            await self._discard_publisher()
            _emit_backplane_event(
                event_type="publish",
                result="failed",
                gathering_id=normalized_gathering_id or None,
                message_id=normalized_message_id or None,
                kind=event.kind or None,
                detail=type(exc).__name__,
            )
            return False

        _emit_backplane_event(
            event_type="publish",
            result="published",
            gathering_id=normalized_gathering_id or None,
            message_id=normalized_message_id or None,
            kind=event.kind,
        )
        return True

    # --- Receiving -----------------------------------------------------------

    async def dispatch(self, event: BackplaneEvent) -> str:
        if event.origin == self.origin:
            # The origin already delivered to its own sockets, synchronously, on
            # the act's own path. Delivering again here is the one way this
            # design could duplicate a frame, and this is where it does not.
            return DISPATCH_SKIPPED_SELF
        if not holds_gathering(event.gathering_id, registry=self._registry):
            # Routine and high-volume — most processes hold nothing for most
            # Gatherings — so it is debug rather than silent. Silent is what made
            # a deployed backplane hard to verify: a well-formed probe for a
            # Gathering nobody holds left no trace that the bytes had arrived.
            _emit_backplane_event(
                event_type="dispatch",
                result=DISPATCH_NO_HELD_SOCKET,
                gathering_id=event.gathering_id,
                message_id=event.message_id,
                kind=event.kind,
                level=logging.DEBUG,
            )
            return DISPATCH_NO_HELD_SOCKET

        # Imported at dispatch rather than at module import: the delivery slices
        # know nothing of a backplane, and the publishing hooks live in them, so
        # binding them here at import would close a cycle.
        from . import live_conversation_delivery_service as delivery_service
        from . import (
            live_conversation_moderation_delivery_service as moderation_delivery,
        )

        try:
            if event.kind == EVENT_KIND_MODERATION:
                await moderation_delivery.deliver_moderated_message(
                    gathering_id=event.gathering_id,
                    message_id=event.message_id,
                    registry=self._registry,
                )
            else:
                from . import gathering_conversation_service

                message = (
                    await gathering_conversation_service.read_message_for_delivery(
                        gathering_id=event.gathering_id,
                        message_id=event.message_id,
                    )
                )
                if message is None:
                    # Not in the subject-visible subsequence — moderated away
                    # between the act and this read, or never there. Nothing is
                    # delivered and nothing is inferred from it.
                    return DISPATCH_IGNORED
                await delivery_service.deliver_accepted_message(
                    gathering_id=event.gathering_id,
                    message=message,
                    registry=self._registry,
                )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            _emit_backplane_event(
                event_type="dispatch",
                result="failed",
                gathering_id=event.gathering_id,
                message_id=event.message_id,
                kind=event.kind,
                detail=type(exc).__name__,
            )
            return DISPATCH_IGNORED

        _emit_backplane_event(
            event_type="dispatch",
            result=DISPATCH_DELIVERED,
            gathering_id=event.gathering_id,
            message_id=event.message_id,
            kind=event.kind,
        )
        return DISPATCH_DELIVERED

    async def handle_payload(self, raw: Any) -> str:
        event = parse_event(raw)
        if event is None:
            _emit_backplane_event(
                event_type="receive",
                result="ignored_malformed",
            )
            return DISPATCH_IGNORED
        return await self.dispatch(event)

    def enqueue_payload(self, raw: Any) -> bool:
        event = parse_event(raw)
        if event is None:
            _emit_backplane_event(event_type="receive", result="ignored_malformed")
            return False
        queue = self._dispatch_queue
        if queue is None:
            return False
        while True:
            try:
                queue.put_nowait(event)
                return True
            except asyncio.QueueFull:
                try:
                    queue.get_nowait()
                    queue.task_done()
                except asyncio.QueueEmpty:  # pragma: no cover - drained meanwhile
                    continue
                self.dropped_events += 1
                _emit_backplane_event(
                    event_type="receive",
                    result="dropped_backlog",
                    gathering_id=event.gathering_id,
                    message_id=event.message_id,
                    kind=event.kind,
                    detail=str(self.dropped_events),
                )

    async def _dispatch_worker(self) -> None:
        """Drain the queue, forever, containing everything that happens in it."""
        queue = self._dispatch_queue
        if queue is None:
            return
        while True:
            event = await queue.get()
            try:
                await self.dispatch(event)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # pragma: no cover - dispatch already contains
                _emit_backplane_event(
                    event_type="dispatch",
                    result="failed",
                    gathering_id=event.gathering_id,
                    message_id=event.message_id,
                    kind=event.kind,
                    detail=type(exc).__name__,
                )
            finally:
                queue.task_done()

    async def _listen_once(self) -> float:
        """One subscription, held until the connection ends or the process stops.

        Returns how long the subscription was actually held, so the caller can
        tell a connection that worked from one that merely opened.

        The client comes from the **subscriber's** factory, whose reads do not
        time out: this loop is supposed to sit still on a silent socket, and a
        read timeout here would turn every quiet minute into a reconnect.
        """
        factory = self._subscriber_client_factory
        if factory is None:
            return 0.0
        held_from: float | None = None
        client: Any = None
        pubsub: Any = None
        try:
            # Inside the `try`, so a client that cannot even build its pub/sub
            # object is still let go of rather than left to the collector.
            client = factory()
            pubsub = client.pubsub(ignore_subscribe_messages=True)
            await pubsub.subscribe(BACKPLANE_CHANNEL)
            held_from = asyncio.get_running_loop().time()
            self.subscribed.set()
            _emit_backplane_event(event_type="subscribe", result="subscribed")
            async for raw in pubsub.listen():
                if self._stopping:
                    return asyncio.get_running_loop().time() - held_from
                if not isinstance(raw, dict) or raw.get("type") != "message":
                    continue
                # Enqueue and keep reading. Dispatching here would stop this loop
                # for as long as one act's projection reads take, and a subscriber
                # that stops reading is a subscriber Redis eventually kills.
                self.enqueue_payload(raw.get("data"))
        finally:
            self.subscribed.clear()
            for closable in (pubsub, client):
                await _close_quietly(closable)
        return (
            0.0
            if held_from is None
            else asyncio.get_running_loop().time() - held_from
        )

    async def _run_subscriber(self) -> None:
        """Listen forever, and survive everything short of being cancelled.

        A broker that goes away is reconnected to with bounded backoff; a payload
        that makes no sense is dropped; an exception from a dispatch is already
        contained below it. Nothing in here reaches the application, because a
        deaf process is a process whose registers fall back to the durable poll,
        and a crashed process is a process whose registers lose their sockets.
        """
        delay = SUBSCRIBE_RETRY_INITIAL_SECONDS
        while not self._stopping:
            try:
                held_for = await self._listen_once()
                if held_for >= SUBSCRIBE_STABLE_AFTER_SECONDS:
                    # Only a subscription that actually stood counts as a
                    # recovery. A broker that accepts and immediately drops keeps
                    # escalating the backoff instead of being hammered.
                    delay = SUBSCRIBE_RETRY_INITIAL_SECONDS
                if not self._stopping:
                    # A connection that ended without raising is still a
                    # connection that ended — an idle reaper, a failover, a
                    # graceful close. It is evidence, and it is emitted, because
                    # a subscriber that flaps quietly is a process that is deaf
                    # quietly.
                    _emit_backplane_event(
                        event_type="subscribe",
                        result="disconnected",
                        detail=f"closed_after_{held_for:.1f}s",
                    )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                _emit_backplane_event(
                    event_type="subscribe",
                    result="disconnected",
                    detail=type(exc).__name__,
                )
            if self._stopping:
                return
            await asyncio.sleep(delay)
            delay = min(delay * 2, SUBSCRIBE_RETRY_MAX_SECONDS)

    # --- Lifecycle -----------------------------------------------------------

    async def start(self) -> bool:
        if not self.enabled:
            return False
        if self._subscriber_task is not None and self._subscriber_task.done():
            self._subscriber_task = None
        if self._subscriber_task is not None:
            return True

        # Reaching the transport once, loudly, at start. Without this a missing
        # client package is a `ModuleNotFoundError` swallowed per act, forever,
        # with the feature silently absent — the one failure mode that looks
        # exactly like success.
        if not self._transport_available():
            return False

        self._stopping = False
        self._dispatch_queue = asyncio.Queue(maxsize=DISPATCH_QUEUE_MAXSIZE)
        self._dispatch_workers = [
            asyncio.create_task(
                self._dispatch_worker(),
                name=f"aveli-live-conversation-backplane-dispatch-{index}",
            )
            for index in range(DISPATCH_WORKERS)
        ]
        self._subscriber_task = asyncio.create_task(
            self._run_subscriber(),
            name="aveli-live-conversation-backplane",
        )
        # Started beside the subscriber, and for the symmetrical reason: both
        # halves of this module need a connection that already exists by the time
        # it is used. Its first pass runs immediately, but nothing here waits on
        # it — a publisher that cannot warm yet is a publisher that keeps trying,
        # and starting is best-effort exactly as it is for the subscriber.
        self._publisher_keepalive_task = asyncio.create_task(
            self._run_publisher_keepalive(),
            name="aveli-live-conversation-backplane-publisher-keepalive",
        )
        return True

    def _transport_available(self) -> bool:
        """Can this process actually build a client? Answered once, out loud."""
        try:
            self._client_factory()  # type: ignore[misc]
        except Exception as exc:
            _emit_backplane_event(
                event_type="lifecycle",
                result="transport_unavailable",
                detail=type(exc).__name__,
            )
            logger.error(
                "live_conversation_backplane transport unavailable: %s",
                exc,
                extra={"live_conversation_backplane_transport_error": repr(exc)},
            )
            return False
        return True

    async def stop(self) -> None:
        """Stop listening and let go of the transport. Never raises.

        A cancellation of *this* coroutine is re-raised: swallowing it would let
        a cancelled shutdown continue past this point as if it had not been
        cancelled. What is absorbed is the subscriber's own cancellation, which
        is the thing being asked for.
        """
        self._stopping = True
        tasks = [
            task
            for task in (
                [self._subscriber_task, self._publisher_keepalive_task]
                + self._dispatch_workers
            )
            if task is not None and not task.done()
        ]
        self._subscriber_task = None
        self._publisher_keepalive_task = None
        self._dispatch_workers = []
        for task in tasks:
            task.cancel()
        current = asyncio.current_task()
        for task in tasks:
            try:
                await task
            except asyncio.CancelledError:
                # `cancelling()` counts cancellations delivered to *this*
                # coroutine. Non-zero means the shutdown itself was cancelled —
                # not the subscriber we just cancelled on purpose — and that is
                # not this method's to absorb.
                if current is not None and current.cancelling() > 0:
                    raise
            except Exception:
                continue
        self._dispatch_queue = None
        self.subscribed.clear()
        await self._discard_publisher()
        _emit_backplane_event(event_type="lifecycle", result="stopped")


# The process-local backplane, configured from the one settings object. With no
# `redis_url` this is a fully inert object: `enabled` is `False`, `publish`
# returns `False` without touching anything, and `start` creates no task.
CONVERSATION_BACKPLANE = ConversationBackplane(
    redis_url=str(settings.redis_url) if settings.redis_url else None,
)


async def publish_event(
    *,
    gathering_id: str,
    message_id: str,
    kind: str,
) -> bool:
    """The publishing hooks' one entry point. Never raises."""
    return await CONVERSATION_BACKPLANE.publish(
        gathering_id=gathering_id,
        message_id=message_id,
        kind=kind,
    )


async def start_backplane() -> bool:
    return await CONVERSATION_BACKPLANE.start()


async def stop_backplane() -> None:
    await CONVERSATION_BACKPLANE.stop()
