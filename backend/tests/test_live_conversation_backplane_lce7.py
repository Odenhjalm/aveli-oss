
from __future__ import annotations

import ast
import asyncio
from contextlib import contextmanager
import json
from pathlib import Path
import subprocess
import sys
from typing import Any

import pytest

from app.schemas import gathering_conversations as schemas
from app.services import gathering_conversation_moderation_service as moderation
from app.services import gathering_conversation_service as conversation_service
from app.services import live_conversation_backplane as backplane
from app.services import live_conversation_delivery_service as delivery_service
from app.services import live_conversation_moderation_delivery_service as subject_scoped
from app.services import live_conversation_socket_service as socket_service

from tests.test_gathering_conversation_identity_l4s1 import (  # noqa: E402
    _isolated_gathering_conversation_database,
    _open,
    _pinned_pools,
    _seed_shared_gathering,
)
from tests.test_live_conversation_write_intake_l4s4 import (  # noqa: E402
    CLASSROOM_ID,
    _FakeTransport,
    _executable_source,
    _gathering_per_classroom,
    _hold_socket,
    _release,
    _stub_live_state,
)


pytestmark = pytest.mark.anyio("asyncio")

ROOT_DIR = Path(__file__).resolve().parents[2]
BACKPLANE_SERVICE_PATH = (
    ROOT_DIR / "backend" / "app" / "services" / "live_conversation_backplane.py"
)
FAN_OUT_SERVICE_PATH = (
    ROOT_DIR / "backend" / "app" / "services" / "live_conversation_delivery_service.py"
)
MODERATION_DELIVERY_SERVICE_PATH = (
    ROOT_DIR
    / "backend"
    / "app"
    / "services"
    / "live_conversation_moderation_delivery_service.py"
)
SOCKET_SERVICE_PATH = (
    ROOT_DIR / "backend" / "app" / "services" / "live_conversation_socket_service.py"
)
BASELINE_SLOTS_DIR = ROOT_DIR / "backend" / "supabase" / "baseline_v2_slots"
BASELINE_LOCK_PATH = (
    ROOT_DIR / "backend" / "supabase" / "baseline_v2_slots.lock.json"
)

OPEN_BROADCAST_WINDOW = conversation_service.BroadcastAuthoringWindow(
    is_open=True,
    authority_source="classroom_live_broadcast_authority",
)

NO_REASON = schemas.GatheringConversationModerationRequest()

# How long a cross-process delivery is waited for before the test calls it a
# failure. It is a test-side patience bound and nothing the module declares.
DELIVERY_DEADLINE_SECONDS = 20.0


# --- A real broker, on a real socket -----------------------------------------


def _resp(parts: list[bytes | int]) -> bytes:
    encoded = [f"*{len(parts)}\r\n".encode()]
    for part in parts:
        if isinstance(part, int):
            encoded.append(f":{part}\r\n".encode())
        else:
            encoded.append(b"$" + str(len(part)).encode() + b"\r\n" + part + b"\r\n")
    return b"".join(encoded)


async def _read_command(reader: asyncio.StreamReader) -> list[bytes] | None:
    line = await reader.readline()
    if not line:
        return None
    line = line.strip()
    if not line:
        return []
    if not line.startswith(b"*"):
        return line.split()
    arguments: list[bytes] = []
    for _ in range(int(line[1:])):
        header = await reader.readline()
        if not header.startswith(b"$"):
            return None
        payload = await reader.readexactly(int(header[1:]))
        await reader.readexactly(2)
        arguments.append(payload)
    return arguments


class _Broker:

    def __init__(self) -> None:
        self._subscriptions: dict[asyncio.StreamWriter, set[bytes]] = {}
        self._server: asyncio.AbstractServer | None = None
        self.port = 0
        self.published: list[bytes] = []
        # How long a *new* connection takes to become usable. Zero by default, so
        # every existing test is unaffected. Raised by the warm-keeping tests to
        # stand in for what a real broker costs to reach — TLS to a hosted Redis
        # is not free — which is the whole reason a connect cannot be performed
        # inside a publish's budget.
        self.connect_delay = 0.0

    @property
    def url(self) -> str:
        return f"redis://127.0.0.1:{self.port}"

    async def start(self) -> None:
        self._server = await asyncio.start_server(
            self._serve_client, "127.0.0.1", 0
        )
        self.port = self._server.sockets[0].getsockname()[1]

    async def stop(self) -> None:
        for writer in list(self._subscriptions):
            self._close(writer)
        self._subscriptions.clear()
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None

    def drop_all_connections(self) -> None:
        """Sever every live connection, as a broker restart or failover would."""
        for writer in list(self._subscriptions):
            self._close(writer)
        self._subscriptions.clear()

    @property
    def subscriber_count(self) -> int:
        return sum(1 for channels in self._subscriptions.values() if channels)

    @property
    def connection_count(self) -> int:
        """Every live connection, subscribing or not.

        The publisher holds one without ever subscribing, so this is how a warm
        publishing connection is observed from the far end.
        """
        return len(self._subscriptions)

    @staticmethod
    def _close(writer: asyncio.StreamWriter) -> None:
        try:
            writer.close()
        except Exception:
            pass

    async def _serve_client(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        if self.connect_delay:
            await asyncio.sleep(self.connect_delay)
        self._subscriptions[writer] = set()
        try:
            while True:
                command = await _read_command(reader)
                if command is None:
                    break
                if not command:
                    continue
                await self._apply(command, writer)
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError, asyncio.CancelledError):
            pass
        finally:
            self._subscriptions.pop(writer, None)
            self._close(writer)

    async def _apply(
        self, command: list[bytes], writer: asyncio.StreamWriter
    ) -> None:
        name = command[0].upper()
        channels = self._subscriptions.setdefault(writer, set())
        if name == b"SUBSCRIBE":
            for channel in command[1:]:
                channels.add(channel)
                writer.write(_resp([b"subscribe", channel, len(channels)]))
        elif name == b"UNSUBSCRIBE":
            for channel in command[1:] or list(channels):
                channels.discard(channel)
                writer.write(_resp([b"unsubscribe", channel, len(channels)]))
        elif name == b"PUBLISH":
            channel, payload = command[1], command[2]
            self.published.append(payload)
            reached = 0
            for peer, peer_channels in list(self._subscriptions.items()):
                if channel not in peer_channels:
                    continue
                try:
                    peer.write(_resp([b"message", channel, payload]))
                    await peer.drain()
                    reached += 1
                except Exception:
                    continue
            writer.write(f":{reached}\r\n".encode())
        elif name == b"PING":
            if channels:
                writer.write(
                    _resp([b"pong", command[1] if len(command) > 1 else b""])
                )
            else:
                writer.write(b"+PONG\r\n")
        else:
            writer.write(b"+OK\r\n")


@pytest.fixture
async def broker():
    pytest.importorskip(
        "redis",
        reason="the backplane's transport client is not in the shipped closure yet",
    )
    running = _Broker()
    await running.start()
    try:
        yield running
    finally:
        await running.stop()


@pytest.fixture(scope="module")
def isolated_database():
    with _isolated_gathering_conversation_database() as database_conninfo:
        yield database_conninfo


@contextmanager
def _pinned(monkeypatch, conn):
    with _pinned_pools(monkeypatch, conn) as pinned:
        monkeypatch.setattr(moderation, "pool", pinned)
        yield pinned


async def _started(
    running: _Broker,
    *,
    origin: str,
    registry: socket_service.ConversationSocketRegistry | None = None,
    subscribers: int = 1,
) -> backplane.ConversationBackplane:
    """One process's end of the backplane, listening on the real broker."""
    instance = backplane.ConversationBackplane(
        redis_url=running.url,
        origin=origin,
        registry=registry,
    )
    await instance.start()
    await asyncio.wait_for(instance.subscribed.wait(), timeout=DELIVERY_DEADLINE_SECONDS)
    await _await_subscribers(running, count=subscribers)
    return instance


async def _await_subscribers(running: _Broker, *, count: int) -> None:
    """Wait until the broker itself has the subscription registered.

    The client sets its own `subscribed` event as soon as it has written the
    command; this waits for the far end to have processed it, so a publish in
    the next line cannot race the subscription.
    """
    deadline = asyncio.get_running_loop().time() + DELIVERY_DEADLINE_SECONDS
    while running.subscriber_count < count:
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError(
                f"expected {count} subscriber(s), saw {running.subscriber_count}"
            )
        await asyncio.sleep(0.01)


async def _await_frames(transport: _FakeTransport, *, count: int) -> None:
    deadline = asyncio.get_running_loop().time() + DELIVERY_DEADLINE_SECONDS
    while len(transport.received) < count:
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError(
                f"expected {count} frame(s), saw {len(transport.received)}"
            )
        await asyncio.sleep(0.01)


def _delivery_frames(transport: _FakeTransport) -> list[dict]:
    return [
        frame
        for frame in transport.received
        if frame.get("type") == delivery_service.CONVERSATION_DELIVERY_FRAME_TYPE
    ]


def _moderation_frames(transport: _FakeTransport) -> list[dict]:
    return [
        frame
        for frame in transport.received
        if frame.get("type") == subject_scoped.CONVERSATION_MODERATION_FRAME_TYPE
    ]


async def _accept(*, gathering_id: str, subject_id: str, body: str, registry):
    return await delivery_service.accept_and_deliver_message(
        gathering_id=gathering_id,
        subject_id=subject_id,
        payload=schemas.GatheringConversationAcceptMessageRequest(message_body=body),
        broadcast_window=OPEN_BROADCAST_WINDOW,
        registry=registry,
    )


async def _moderate(*, action, gathering_id, message_id, teacher_id, registry):
    """Moderate, then wait for the propagation the act deliberately does not.

    The origin returns once the transition is durable and schedules the
    subject-scoped delivery; tests assert on what arrived, so they wait here for
    what production is free not to.
    """
    outcome = await subject_scoped.moderate_and_deliver_message(
        action=action,
        gathering_id=gathering_id,
        message_id=message_id,
        payload=NO_REASON,
        teacher_id=teacher_id,
        registry=registry,
    )
    await subject_scoped.drain_pending_moderation_deliveries(timeout=30.0)
    return outcome


# --- The cross-process property ----------------------------------------------


async def test_an_act_on_one_process_reaches_a_socket_held_by_another(
    isolated_database, broker, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = _seed_shared_gathering(isolated_database, classroom_count=1)
    learner_id = fixture.learner_ids[0]
    _stub_live_state(
        monkeypatch,
        _gathering_per_classroom({CLASSROOM_ID: fixture.gathering_id}),
    )

    conn = await _open(isolated_database)
    process_a = process_b = None
    learner_task = None
    try:
        registry_a = socket_service.ConversationSocketRegistry()
        registry_b = socket_service.ConversationSocketRegistry()
        process_a = await _started(broker, origin="machine-a", registry=registry_a)
        process_b = await _started(broker, origin="machine-b", registry=registry_b, subscribers=2)

        learner_transport = _FakeTransport()
        learner_task = await _hold_socket(
            registry_b,
            learner_transport,
            subject_id=learner_id,
            classroom_id=CLASSROOM_ID,
        )
        learner_transport.received.clear()

        with _pinned(monkeypatch, conn):
            # The act happens on A. A's own publish hook is bypassed only in the
            # sense that the module-level singleton is not A — so A publishes
            # explicitly through its own instance, which is the same call the
            # hook makes.
            accepted = await _accept(
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                body="Ett meddelande fran en annan process.",
                registry=registry_a,
            )
            message_id = str(accepted.accepted.message.message_id)
            # A holds no socket for this Gathering, so its own fan-out reached
            # nobody. Everything the learner sees below came across the broker.
            assert accepted.delivery.connections_targeted == 0

            assert await process_a.publish(
                gathering_id=fixture.gathering_id,
                message_id=message_id,
                kind=backplane.EVENT_KIND_MESSAGE,
            )
            await _await_frames(learner_transport, count=1)

            delivered = _delivery_frames(learner_transport)
            assert len(delivered) == 1
            assert delivered[0]["gathering_id"] == fixture.gathering_id
            assert delivered[0]["message"]["message_id"] == message_id
            assert delivered[0]["message"]["visibility_state"] == "accepted"
            assert (
                delivered[0]["message"]["message_body"]
                == "Ett meddelande fran en annan process."
            )
            # The canonical position crossed intact, and no second ordering
            # signal was added anywhere along the way (§4.2).
            assert delivered[0]["message"]["message_sequence"] == int(
                accepted.accepted.message.message_sequence
            )
            assert set(delivered[0]) == {"type", "gathering_id", "message"}

            # --- and a moderation, the same way -----------------------------
            await _moderate(
                action=moderation.ACTION_HIDE,
                gathering_id=fixture.gathering_id,
                message_id=message_id,
                teacher_id=fixture.teacher_id,
                registry=registry_a,
            )
            assert await process_a.publish(
                gathering_id=fixture.gathering_id,
                message_id=message_id,
                kind=backplane.EVENT_KIND_MODERATION,
            )
            await _await_frames(learner_transport, count=2)

            moderated = _moderation_frames(learner_transport)
            assert len(moderated) == 1
            assert (
                moderated[0]["disposition"]
                == subject_scoped.MODERATION_DISPOSITION_WITHDRAWN
            )
            assert moderated[0]["message"] is None

        # What actually crossed the boundary: two identities, and nothing else.
        crossed = [json.loads(payload) for payload in broker.published]
        assert len(crossed) == 2
        for event in crossed:
            assert set(event) == {"gathering_id", "message_id", "kind", "origin"}
            assert event["origin"] == "machine-a"
            assert event["gathering_id"] == fixture.gathering_id
            assert event["message_id"] == message_id
        assert [event["kind"] for event in crossed] == ["message", "moderation"]
    finally:
        for instance in (process_a, process_b):
            if instance is not None:
                await instance.stop()
        if learner_task is not None:
            await _release(learner_task)
        await conn.close()


async def test_a_separate_operating_system_process_publishes_and_this_one_delivers(
    isolated_database, broker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cross-process, demonstrated by an actual second operating-system process.

    A child process — its own interpreter, its own memory, its own connection to
    the broker, sharing nothing with this one — publishes the event through the
    real `redis.asyncio` client. This process holds the socket and delivers.
    """
    fixture = _seed_shared_gathering(isolated_database, classroom_count=1)
    learner_id = fixture.learner_ids[0]
    _stub_live_state(
        monkeypatch,
        _gathering_per_classroom({CLASSROOM_ID: fixture.gathering_id}),
    )

    conn = await _open(isolated_database)
    receiver = None
    learner_task = None
    try:
        registry = socket_service.ConversationSocketRegistry()
        origin_registry = socket_service.ConversationSocketRegistry()
        receiver = await _started(
            broker, origin="machine-receiver", registry=registry
        )

        learner_transport = _FakeTransport()
        learner_task = await _hold_socket(
            registry,
            learner_transport,
            subject_id=learner_id,
            classroom_id=CLASSROOM_ID,
        )
        learner_transport.received.clear()

        with _pinned(monkeypatch, conn):
            accepted = await _accept(
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                body="Publicerat fran en annan OS-process.",
                registry=origin_registry,
            )
            message_id = str(accepted.accepted.message.message_id)

            payload = json.dumps(
                {
                    "gathering_id": fixture.gathering_id,
                    "message_id": message_id,
                    "kind": backplane.EVENT_KIND_MESSAGE,
                    "origin": "machine-elsewhere",
                },
                separators=(",", ":"),
            )
            script = (
                "import asyncio, sys\n"
                "from redis.asyncio import Redis\n"
                "async def main():\n"
                "    client = Redis.from_url(sys.argv[1])\n"
                "    reached = await client.publish(sys.argv[2], sys.argv[3])\n"
                "    await client.aclose()\n"
                "    print(reached)\n"
                "asyncio.run(main())\n"
            )
            completed = await asyncio.get_running_loop().run_in_executor(
                None,
                lambda: subprocess.run(
                    [
                        sys.executable,
                        "-c",
                        script,
                        broker.url,
                        backplane.BACKPLANE_CHANNEL,
                        payload,
                    ],
                    capture_output=True,
                    text=True,
                    timeout=30,
                ),
            )
            assert completed.returncode == 0, completed.stderr
            # The child saw this process's subscription on the broker.
            assert completed.stdout.strip() == "1"

            await _await_frames(learner_transport, count=1)
            delivered = _delivery_frames(learner_transport)
            assert len(delivered) == 1
            assert delivered[0]["message"]["message_id"] == message_id
            assert (
                delivered[0]["message"]["message_body"]
                == "Publicerat fran en annan OS-process."
            )
    finally:
        if receiver is not None:
            await receiver.stop()
        if learner_task is not None:
            await _release(learner_task)
        await conn.close()


async def test_moderation_over_the_backplane_stays_subject_scoped(
    isolated_database, broker, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = _seed_shared_gathering(isolated_database, classroom_count=1)
    learner_id = fixture.learner_ids[0]
    _stub_live_state(
        monkeypatch,
        _gathering_per_classroom({CLASSROOM_ID: fixture.gathering_id}),
    )

    conn = await _open(isolated_database)
    process_a = process_b = None
    tasks: list = []
    try:
        registry_a = socket_service.ConversationSocketRegistry()
        registry_b = socket_service.ConversationSocketRegistry()
        process_a = await _started(broker, origin="machine-a", registry=registry_a)
        process_b = await _started(broker, origin="machine-b", registry=registry_b, subscribers=2)

        learner_transport = _FakeTransport()
        teacher_transport = _FakeTransport()
        tasks.append(
            await _hold_socket(
                registry_b,
                learner_transport,
                subject_id=learner_id,
                classroom_id=CLASSROOM_ID,
            )
        )
        tasks.append(
            await _hold_socket(
                registry_b,
                teacher_transport,
                subject_id=fixture.teacher_id,
                classroom_id=CLASSROOM_ID,
                role="teacher",
            )
        )
        learner_transport.received.clear()
        teacher_transport.received.clear()

        with _pinned(monkeypatch, conn):
            accepted = await _accept(
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                body="En reflektion.",
                registry=registry_a,
            )
            message_id = str(accepted.accepted.message.message_id)
            await process_a.publish(
                gathering_id=fixture.gathering_id,
                message_id=message_id,
                kind=backplane.EVENT_KIND_MESSAGE,
            )
            await _await_frames(learner_transport, count=1)
            await _await_frames(teacher_transport, count=1)

            await _moderate(
                action=moderation.ACTION_HIDE,
                gathering_id=fixture.gathering_id,
                message_id=message_id,
                teacher_id=fixture.teacher_id,
                registry=registry_a,
            )
            await process_a.publish(
                gathering_id=fixture.gathering_id,
                message_id=message_id,
                kind=backplane.EVENT_KIND_MODERATION,
            )
            await _await_frames(learner_transport, count=2)
            await _await_frames(teacher_transport, count=2)

            learner_frame = _moderation_frames(learner_transport)[0]
            teacher_frame = _moderation_frames(teacher_transport)[0]

            assert (
                learner_frame["disposition"]
                == subject_scoped.MODERATION_DISPOSITION_WITHDRAWN
            )
            assert learner_frame["message"] is None

            assert (
                teacher_frame["disposition"]
                == subject_scoped.MODERATION_DISPOSITION_PROJECTED
            )
            assert teacher_frame["message"]["visibility_state"] == "hidden"
            assert teacher_frame["message"]["message_body"] == "En reflektion."

        # One moderation event crossed, and it said nothing about either subject.
        crossed = [json.loads(payload) for payload in broker.published]
        assert [event["kind"] for event in crossed] == ["message", "moderation"]
        for event in crossed:
            assert set(event) == {"gathering_id", "message_id", "kind", "origin"}
            assert "subject_id" not in event
            assert "visibility_state" not in event
            assert "disposition" not in event
    finally:
        for instance in (process_a, process_b):
            if instance is not None:
                await instance.stop()
        await _release(*tasks)
        await conn.close()


async def test_the_shipped_couplings_publish_and_the_far_socket_is_reached(
    isolated_database, broker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """End to end through the real hooks, with nothing published by the test.

    `accept_and_deliver_message` and `moderate_and_deliver_message` are called
    exactly as the routes call them, on process A, and the only thing that makes
    the far socket move is the publish those functions perform themselves. This
    is the wiring the other cross-process tests take as given.
    """
    fixture = _seed_shared_gathering(isolated_database, classroom_count=1)
    learner_id = fixture.learner_ids[0]
    _stub_live_state(
        monkeypatch,
        _gathering_per_classroom({CLASSROOM_ID: fixture.gathering_id}),
    )

    conn = await _open(isolated_database)
    process_a = process_b = None
    learner_task = None
    try:
        registry_a = socket_service.ConversationSocketRegistry()
        registry_b = socket_service.ConversationSocketRegistry()
        process_a = await _started(broker, origin="machine-a", registry=registry_a)
        process_b = await _started(broker, origin="machine-b", registry=registry_b, subscribers=2)
        # The publishing hooks reach the module singleton; on process A, that is
        # process A's own end of the backplane.
        monkeypatch.setattr(backplane, "CONVERSATION_BACKPLANE", process_a)

        learner_transport = _FakeTransport()
        learner_task = await _hold_socket(
            registry_b,
            learner_transport,
            subject_id=learner_id,
            classroom_id=CLASSROOM_ID,
        )
        learner_transport.received.clear()

        with _pinned(monkeypatch, conn):
            accepted = await _accept(
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                body="Kroken publicerar sjalv.",
                registry=registry_a,
            )
            message_id = str(accepted.accepted.message.message_id)
            await _await_frames(learner_transport, count=1)
            assert _delivery_frames(learner_transport)[0]["message"][
                "message_id"
            ] == message_id

            await _moderate(
                action=moderation.ACTION_REDACT,
                gathering_id=fixture.gathering_id,
                message_id=message_id,
                teacher_id=fixture.teacher_id,
                registry=registry_a,
            )
            await _await_frames(learner_transport, count=2)
            redacted = _moderation_frames(learner_transport)[0]
            # A redaction is visible to a learner as a redaction projection with
            # no raw content (§6.1) — composed on B, by B, from B's own read.
            assert (
                redacted["disposition"]
                == subject_scoped.MODERATION_DISPOSITION_PROJECTED
            )
            assert redacted["message"]["visibility_state"] == "redacted"
            assert redacted["message"]["message_body"] is None

        crossed = [json.loads(payload) for payload in broker.published]
        assert [event["kind"] for event in crossed] == ["message", "moderation"]
        assert {event["origin"] for event in crossed} == {"machine-a"}
    finally:
        for instance in (process_a, process_b):
            if instance is not None:
                await instance.stop()
        if learner_task is not None:
            await _release(learner_task)
        await conn.close()


# --- Exactly one delivery -----------------------------------------------------


async def test_the_origin_never_delivers_its_own_event_a_second_time(
    isolated_database, broker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Origin-dedupe: the publishing process delivered locally and skips itself.

    The origin holds the learner's socket, so its own fan-out already reached it.
    Its own subscriber then receives its own published event — and drops it,
    because `origin == self`. The socket holds exactly one frame.
    """
    fixture = _seed_shared_gathering(isolated_database, classroom_count=1)
    learner_id = fixture.learner_ids[0]
    _stub_live_state(
        monkeypatch,
        _gathering_per_classroom({CLASSROOM_ID: fixture.gathering_id}),
    )

    conn = await _open(isolated_database)
    origin = None
    learner_task = None
    try:
        registry = socket_service.ConversationSocketRegistry()
        origin = await _started(broker, origin="machine-a", registry=registry)

        learner_transport = _FakeTransport()
        learner_task = await _hold_socket(
            registry,
            learner_transport,
            subject_id=learner_id,
            classroom_id=CLASSROOM_ID,
        )
        learner_transport.received.clear()

        with _pinned(monkeypatch, conn):
            accepted = await _accept(
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                body="En gang, och bara en gang.",
                registry=registry,
            )
            message_id = str(accepted.accepted.message.message_id)
            assert accepted.delivery.delivered == 1
            assert len(_delivery_frames(learner_transport)) == 1

            assert await origin.publish(
                gathering_id=fixture.gathering_id,
                message_id=message_id,
                kind=backplane.EVENT_KIND_MESSAGE,
            )
            # Give the subscriber every chance to deliver a duplicate.
            for _ in range(50):
                await asyncio.sleep(0.01)
            assert len(_delivery_frames(learner_transport)) == 1

        # And stated directly, so the reason is asserted and not inferred.
        assert (
            await origin.dispatch(
                backplane.BackplaneEvent(
                    gathering_id=fixture.gathering_id,
                    message_id=message_id,
                    kind=backplane.EVENT_KIND_MESSAGE,
                    origin=origin.origin,
                )
            )
            == backplane.DISPATCH_SKIPPED_SELF
        )
    finally:
        if origin is not None:
            await origin.stop()
        if learner_task is not None:
            await _release(learner_task)
        await conn.close()


async def test_a_receiver_republishes_nothing(
    isolated_database, broker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No loop and no amplification: a delivered event produces no second event.

    A receiver runs the *delivery* functions, never the *coupling* functions, so
    there is nothing on its path that publishes. Two processes both subscribed,
    one event published, one event on the broker — forever.
    """
    fixture = _seed_shared_gathering(isolated_database, classroom_count=1)
    learner_id = fixture.learner_ids[0]
    _stub_live_state(
        monkeypatch,
        _gathering_per_classroom({CLASSROOM_ID: fixture.gathering_id}),
    )

    conn = await _open(isolated_database)
    process_a = process_b = None
    learner_task = None
    try:
        registry_a = socket_service.ConversationSocketRegistry()
        registry_b = socket_service.ConversationSocketRegistry()
        process_a = await _started(broker, origin="machine-a", registry=registry_a)
        process_b = await _started(broker, origin="machine-b", registry=registry_b, subscribers=2)

        learner_transport = _FakeTransport()
        learner_task = await _hold_socket(
            registry_b,
            learner_transport,
            subject_id=learner_id,
            classroom_id=CLASSROOM_ID,
        )
        learner_transport.received.clear()

        with _pinned(monkeypatch, conn):
            accepted = await _accept(
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                body="Ingen loop.",
                registry=registry_a,
            )
            await process_a.publish(
                gathering_id=fixture.gathering_id,
                message_id=str(accepted.accepted.message.message_id),
                kind=backplane.EVENT_KIND_MESSAGE,
            )
            await _await_frames(learner_transport, count=1)
            for _ in range(50):
                await asyncio.sleep(0.01)

        assert len(broker.published) == 1
        assert len(_delivery_frames(learner_transport)) == 1
    finally:
        for instance in (process_a, process_b):
            if instance is not None:
                await instance.stop()
        if learner_task is not None:
            await _release(learner_task)
        await conn.close()


def test_two_processes_on_one_machine_never_share_an_origin() -> None:
    """Origin identifies a process, not a machine — or dedupe would deafen a peer.

    Two serving processes on one machine hold two separate registries, so each
    must deliver the other's events. If they shared an origin, each would skip
    the other's act as its own and half the machine's sockets would go unreached.
    """
    origins = {backplane._resolve_instance_origin() for _ in range(8)}
    assert len(origins) == 8
    assert all(origin.startswith("local-") for origin in origins)


async def test_a_process_holding_nothing_for_the_gathering_does_nothing(
    broker,
) -> None:
    instance = backplane.ConversationBackplane(
        redis_url=broker.url,
        origin="machine-idle",
        registry=socket_service.ConversationSocketRegistry(),
    )
    outcome = await instance.dispatch(
        backplane.BackplaneEvent(
            gathering_id="11111111-1111-1111-1111-111111111111",
            message_id="22222222-2222-2222-2222-222222222222",
            kind=backplane.EVENT_KIND_MESSAGE,
            origin="machine-elsewhere",
        )
    )
    assert outcome == backplane.DISPATCH_NO_HELD_SOCKET
    assert not backplane.holds_gathering(
        "11111111-1111-1111-1111-111111111111",
        registry=socket_service.ConversationSocketRegistry(),
    )


# --- Best-effort: no act blocks, rolls, or fails on the backplane --------------


async def test_a_publish_failure_never_reaches_the_act(
    isolated_database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A broken broker leaves acceptance and moderation exactly as they were.

    Both acts commit, both local deliveries run, and both return normally, while
    every publish beneath them fails. The register the origin holds is complete;
    a remote register is on the durable poll, which is where it was before this
    module existed.
    """
    fixture = _seed_shared_gathering(isolated_database, classroom_count=1)
    learner_id = fixture.learner_ids[0]
    _stub_live_state(
        monkeypatch,
        _gathering_per_classroom({CLASSROOM_ID: fixture.gathering_id}),
    )

    class _BrokenClient:
        async def publish(self, *_args, **_kwargs):
            raise ConnectionError("broker is gone")

        async def aclose(self) -> None:
            return None

    broken = backplane.ConversationBackplane(
        redis_url="redis://unused",
        origin="machine-a",
        client_factory=_BrokenClient,
    )
    monkeypatch.setattr(backplane, "CONVERSATION_BACKPLANE", broken)

    conn = await _open(isolated_database)
    learner_task = None
    try:
        registry = socket_service.ConversationSocketRegistry()
        learner_transport = _FakeTransport()
        learner_task = await _hold_socket(
            registry,
            learner_transport,
            subject_id=learner_id,
            classroom_id=CLASSROOM_ID,
        )
        learner_transport.received.clear()

        with _pinned(monkeypatch, conn):
            accepted = await _accept(
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                body="Acceptansen overlever.",
                registry=registry,
            )
            message_id = str(accepted.accepted.message.message_id)
            assert accepted.delivery.delivered == 1
            assert len(_delivery_frames(learner_transport)) == 1

            moderated = await _moderate(
                action=moderation.ACTION_HIDE,
                gathering_id=fixture.gathering_id,
                message_id=message_id,
                teacher_id=fixture.teacher_id,
                registry=registry,
            )
            assert str(moderated.moderated.message.visibility_state) == "hidden"
            assert len(_moderation_frames(learner_transport)) == 1

            # And the message is durably there, so nothing rolled back.
            projection = await conversation_service.read_conversation_for_subject(
                gathering_id=fixture.gathering_id,
                subject_id=fixture.teacher_id,
            )
            assert [str(item.message_id) for item in projection.messages] == [
                message_id
            ]

        # The publish itself reported failure, and told no one but its log.
        assert (
            await broken.publish(
                gathering_id=fixture.gathering_id,
                message_id=message_id,
                kind=backplane.EVENT_KIND_MESSAGE,
            )
            is False
        )
    finally:
        if learner_task is not None:
            await _release(learner_task)
        await conn.close()


async def test_a_hanging_broker_cannot_hold_an_act_open(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A broker that accepts and never answers is abandoned, not waited on.

    The publish is bounded, so the worst a wedged broker can do to an act that
    has already committed and already delivered locally is add the timeout —
    after which it is dropped and the act returns.
    """

    class _HangingClient:
        async def publish(self, *_args, **_kwargs):
            await asyncio.sleep(3600)

        async def aclose(self) -> None:
            return None

    monkeypatch.setattr(backplane, "PUBLISH_TIMEOUT_SECONDS", 0.05)
    instance = backplane.ConversationBackplane(
        redis_url="redis://unused",
        origin="machine-a",
        client_factory=_HangingClient,
    )
    started = asyncio.get_running_loop().time()
    assert (
        await instance.publish(
            gathering_id="11111111-1111-1111-1111-111111111111",
            message_id="22222222-2222-2222-2222-222222222222",
            kind=backplane.EVENT_KIND_MESSAGE,
        )
        is False
    )
    assert asyncio.get_running_loop().time() - started < 2.0


async def test_no_redis_url_is_no_backplane(
    isolated_database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The default, and the regression: local delivery, unchanged, end to end.

    With no transport configured the backplane is fully inert — it starts no
    task, publishes nothing, and touches no client — and the shipped
    process-local realtime delivery behaves exactly as it did before `LCE.7`.
    """
    inert = backplane.ConversationBackplane(redis_url=None, origin="machine-a")
    assert inert.enabled is False
    assert await inert.start() is False
    assert (
        await inert.publish(
            gathering_id="11111111-1111-1111-1111-111111111111",
            message_id="22222222-2222-2222-2222-222222222222",
            kind=backplane.EVENT_KIND_MESSAGE,
        )
        is False
    )
    await inert.stop()

    fixture = _seed_shared_gathering(isolated_database, classroom_count=1)
    learner_id = fixture.learner_ids[0]
    _stub_live_state(
        monkeypatch,
        _gathering_per_classroom({CLASSROOM_ID: fixture.gathering_id}),
    )
    monkeypatch.setattr(backplane, "CONVERSATION_BACKPLANE", inert)

    conn = await _open(isolated_database)
    learner_task = None
    try:
        registry = socket_service.ConversationSocketRegistry()
        learner_transport = _FakeTransport()
        learner_task = await _hold_socket(
            registry,
            learner_transport,
            subject_id=learner_id,
            classroom_id=CLASSROOM_ID,
        )
        learner_transport.received.clear()

        with _pinned(monkeypatch, conn):
            accepted = await _accept(
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                body="Rent processlokalt.",
                registry=registry,
            )
            assert accepted.delivery.result == delivery_service.DELIVERY_RESULT_DELIVERED
            assert len(_delivery_frames(learner_transport)) == 1

            await _moderate(
                action=moderation.ACTION_HIDE,
                gathering_id=fixture.gathering_id,
                message_id=str(accepted.accepted.message.message_id),
                teacher_id=fixture.teacher_id,
                registry=registry,
            )
            assert len(_moderation_frames(learner_transport)) == 1
    finally:
        if learner_task is not None:
            await _release(learner_task)
        await conn.close()


# --- Resilience ---------------------------------------------------------------


async def test_the_subscriber_survives_a_malformed_event(broker) -> None:
    """Whatever arrives on a shared channel, the subscriber keeps listening."""
    registry = socket_service.ConversationSocketRegistry()
    instance = backplane.ConversationBackplane(
        redis_url=broker.url, origin="machine-b", registry=registry
    )
    gathering = "11111111-1111-1111-1111-111111111111"
    message = "22222222-2222-2222-2222-222222222222"
    wellformed = (
        f'{{"gathering_id":"{gathering}","message_id":"{message}",'
        '"kind":"message","origin":"a"}'
    ).encode()
    try:
        for payload in (
            b"not json at all",
            b"[]",
            f'{{"gathering_id":"{gathering}"}}'.encode(),
            wellformed.replace(b'"message"', b'"unknown"'),
            wellformed.replace(gathering.encode(), b""),
            wellformed.replace(b'"origin":"a"', b'"origin":""'),
            # Not an identifier the substrate could be asked about. It is
            # refused here rather than forwarded into a `::uuid` cast.
            wellformed.replace(gathering.encode(), b"'; drop table --"),
            wellformed.replace(message.encode(), b"not-a-uuid"),
            b"\xff\xfe\x00",
        ):
            assert backplane.parse_event(payload) is None, payload
            assert await instance.handle_payload(payload) == backplane.DISPATCH_IGNORED

        # A well-formed one still parses, after all of that.
        parsed = backplane.parse_event(wellformed)
        assert parsed is not None and parsed.kind == backplane.EVENT_KIND_MESSAGE
        assert parsed.gathering_id == gathering
    finally:
        await instance.stop()


async def test_a_silent_subscription_survives_being_idle(
    broker, monkeypatch: pytest.MonkeyPatch
) -> None:
    events: list[dict] = []
    emit = backplane._emit_backplane_event

    def recording_emit(**fields):
        events.append(fields)
        return emit(**fields)

    monkeypatch.setattr(backplane, "_emit_backplane_event", recording_emit)

    registry = socket_service.ConversationSocketRegistry()
    instance = await _started(broker, origin="machine-quiet", registry=registry)
    try:
        first_task = instance._subscriber_task

        # Longer than the old 2s read timeout, and past the 5s stability
        # threshold so the backoff reset is proven too.
        idle_for = backplane.SUBSCRIBE_STABLE_AFTER_SECONDS + 3.0
        assert idle_for > 2.0
        loop = asyncio.get_running_loop()
        deadline = loop.time() + idle_for
        while loop.time() < deadline:
            # Held continuously — not merely re-established between samples.
            assert instance.subscribed.is_set(), "the subscription was dropped"
            assert broker.subscriber_count == 1, "the broker lost the subscriber"
            await asyncio.sleep(0.2)

        # The same task, never having reconnected, and never having reported a
        # disconnect. `closed_after_*` is the clean-return path and counts too.
        assert instance._subscriber_task is first_task
        assert not first_task.done()
        disconnects = [
            event
            for event in events
            if event.get("event_type") == "subscribe"
            and event.get("result") == "disconnected"
        ]
        assert disconnects == [], disconnects
        assert (
            len([e for e in events if e.get("result") == "subscribed"]) == 1
        ), "the subscription was re-established, so it had been lost"

        # And it is still a working subscription after all that quiet, which is
        # the property the flapping actually cost: an event published into the
        # silence must still arrive. Published from another origin, because the
        # listener would rightly skip its own.
        elsewhere = backplane.ConversationBackplane(
            redis_url=broker.url, origin="machine-elsewhere"
        )
        assert await elsewhere.publish(
            gathering_id="11111111-1111-1111-1111-111111111111",
            message_id="22222222-2222-2222-2222-222222222222",
            kind=backplane.EVENT_KIND_MESSAGE,
        )
        received = None
        for _ in range(int(DELIVERY_DEADLINE_SECONDS / 0.05)):
            received = [
                event
                for event in events
                if event.get("event_type") == "dispatch"
                and event.get("result") == backplane.DISPATCH_NO_HELD_SOCKET
            ]
            if received:
                break
            await asyncio.sleep(0.05)
        assert received, "an event published after the silence never arrived"
        await elsewhere.stop()
    finally:
        await instance.stop()


async def test_the_publishing_half_keeps_its_bound_and_the_listening_half_has_none(
    broker,
) -> None:
    """The split, asserted where it is decided rather than inferred from behaviour.

    A read timeout on the publisher is what keeps a wedged broker off an act's
    path. The same option on the subscriber is what broke it. They are therefore
    two clients, and an injected factory is still exactly one — a caller that
    supplies its own client has already decided how it behaves.
    """
    built: list[dict] = []

    class _Recorder:
        @staticmethod
        def from_url(url, **options):
            built.append(options)
            return object()

    import sys
    import types

    module = types.ModuleType("redis.asyncio")
    module.Redis = _Recorder
    parent = types.ModuleType("redis")
    parent.asyncio = module
    monkey = {"redis": parent, "redis.asyncio": module}
    saved = {name: sys.modules.get(name) for name in monkey}
    sys.modules.update(monkey)
    try:
        backplane._default_publishing_client_factory("redis://example.invalid:6379")()
        backplane._default_subscribing_client_factory("redis://example.invalid:6379")()
    finally:
        for name, previous in saved.items():
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous

    publisher, subscriber = built
    assert publisher["socket_timeout"] == backplane.PUBLISH_SOCKET_TIMEOUT_SECONDS
    assert "socket_timeout" not in subscriber, subscriber
    assert subscriber["socket_keepalive"] is True
    for options in (publisher, subscriber):
        # Connecting stays bounded for both: a handshake that never completes is
        # a failure either way. Only *reading* differs.
        assert options["socket_connect_timeout"] == (
            backplane.PUBLISH_SOCKET_TIMEOUT_SECONDS
        )
        assert options["health_check_interval"] == (
            backplane.SUBSCRIBE_HEALTH_CHECK_INTERVAL_SECONDS
        )

    # The injection contract is untouched: one injected factory serves both.
    injected = backplane.ConversationBackplane(
        redis_url="redis://unused", origin="x", client_factory=lambda: None
    )
    assert injected._client_factory is injected._subscriber_client_factory

    # And the default path gives the two halves different clients.
    split = backplane.ConversationBackplane(redis_url=broker.url, origin="y")
    assert split._client_factory is not split._subscriber_client_factory


async def test_the_subscriber_reconnects_after_the_broker_drops_it(broker) -> None:
    """A severed connection is reconnected to, and the process never crashes."""
    registry = socket_service.ConversationSocketRegistry()
    instance = backplane.ConversationBackplane(
        redis_url=broker.url, origin="machine-b", registry=registry
    )
    try:
        await instance.start()
        await asyncio.wait_for(
            instance.subscribed.wait(), timeout=DELIVERY_DEADLINE_SECONDS
        )
        await _await_subscribers(broker, count=1)

        broker.drop_all_connections()
        instance.subscribed.clear()
        assert broker.subscriber_count == 0

        # It comes back on its own backoff, without anything intervening.
        await asyncio.wait_for(
            instance.subscribed.wait(), timeout=DELIVERY_DEADLINE_SECONDS
        )
        await _await_subscribers(broker, count=1)

        # And it is still a working subscriber: a malformed payload over the
        # fresh connection is dropped rather than fatal.
        assert await instance.handle_payload(b"garbage") == backplane.DISPATCH_IGNORED
    finally:
        await instance.stop()


async def test_a_missing_transport_client_fails_loudly_at_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An unbuildable client is refused at start, not swallowed per act forever.

    Without this, a `REDIS_URL` set on a runtime whose closure lacks the client
    package would look exactly like success: every publish swallowing a
    `ModuleNotFoundError`, the subscriber retrying it every 30 seconds, and the
    feature simply absent. `start` reaches the transport once and says so.
    """

    def _unbuildable() -> Any:
        raise ModuleNotFoundError("No module named 'redis'")

    instance = backplane.ConversationBackplane(
        redis_url="redis://unused",
        origin="machine-a",
        client_factory=_unbuildable,
    )
    assert await instance.start() is False
    # And nothing was left running or half-built behind that refusal.
    assert instance._subscriber_task is None
    assert (
        await instance.publish(
            gathering_id="11111111-1111-1111-1111-111111111111",
            message_id="22222222-2222-2222-2222-222222222222",
            kind=backplane.EVENT_KIND_MESSAGE,
        )
        is False
    )
    await instance.stop()


async def test_a_dispatch_never_stalls_the_read_loop_and_a_backlog_sheds() -> None:
    """The read loop enqueues; slow dispatches cannot stop it reading Redis.

    A subscriber that stops reading its connection is one whose broker-side
    output buffer fills, and Redis kills it — losing every event in the gap, on
    exactly the processes holding the most sockets. So the loop only enqueues,
    the queue is bounded, and a burst sheds the oldest rather than growing: what
    is shed is an acceleration, and the durable poll still carries it.
    """
    instance = backplane.ConversationBackplane(
        redis_url="redis://unused",
        origin="machine-b",
        client_factory=lambda: None,
        registry=socket_service.ConversationSocketRegistry(),
    )
    instance._dispatch_queue = asyncio.Queue(maxsize=2)

    def _event(index: int) -> bytes:
        return json.dumps(
            {
                "gathering_id": f"1111111{index % 10}-1111-1111-1111-111111111111",
                "message_id": "22222222-2222-2222-2222-222222222222",
                "kind": "message",
                "origin": "machine-a",
            },
            separators=(",", ":"),
        ).encode()

    # Every enqueue is synchronous and immediate — never awaited, never blocked.
    for index in range(50):
        assert instance.enqueue_payload(_event(index)) is True
    assert instance._dispatch_queue.qsize() == 2
    assert instance.dropped_events == 48

    # The newest survive: under a burst the later state is the useful one.
    surviving = [instance._dispatch_queue.get_nowait() for _ in range(2)]
    assert [event.gathering_id[:8] for event in surviving] == ["11111118", "11111119"]

    # A payload that is not an event is refused without touching the queue.
    assert instance.enqueue_payload(b"garbage") is False
    assert instance._dispatch_queue.qsize() == 0


async def test_stopping_does_not_swallow_a_cancellation_of_the_shutdown_itself(
    broker,
) -> None:
    """`stop` absorbs the subscriber's cancellation, never its caller's.

    Swallowing an outer cancellation would let a cancelled shutdown continue
    past this point — into `pool.close()` — as though it had not been cancelled.
    """
    instance = await _started(broker, origin="machine-b")
    stopping = asyncio.ensure_future(instance.stop())
    await asyncio.sleep(0)
    stopping.cancel()
    with pytest.raises(asyncio.CancelledError):
        await stopping

    # And an ordinary stop still returns normally, twice over.
    await instance.stop()
    await instance.stop()
    assert instance._subscriber_task is None


async def test_a_broker_that_is_not_there_leaves_the_process_serving(
    isolated_database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Start against a dead address: no crash, no raise, and local delivery works."""
    pytest.importorskip(
        "redis",
        reason="the backplane's transport client is not in the shipped closure yet",
    )
    instance = backplane.ConversationBackplane(
        redis_url="redis://127.0.0.1:1",
        origin="machine-a",
        registry=socket_service.ConversationSocketRegistry(),
    )
    try:
        assert await instance.start() is True
        for _ in range(20):
            await asyncio.sleep(0.01)
        # Retrying, not subscribed, and nothing propagated out of it.
        assert not instance.subscribed.is_set()
        assert (
            await instance.publish(
                gathering_id="11111111-1111-1111-1111-111111111111",
                message_id="22222222-2222-2222-2222-222222222222",
                kind=backplane.EVENT_KIND_MESSAGE,
            )
            is False
        )
    finally:
        await instance.stop()


# --- The receiving side's message path ----------------------------------------


async def test_the_receiver_composes_the_same_uniform_frame_the_origin_did(
    isolated_database, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = _seed_shared_gathering(isolated_database, classroom_count=1)
    learner_id = fixture.learner_ids[0]
    _stub_live_state(
        monkeypatch,
        _gathering_per_classroom({CLASSROOM_ID: fixture.gathering_id}),
    )

    conn = await _open(isolated_database)
    try:
        with _pinned(monkeypatch, conn):
            accepted = await _accept(
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                body="Samma ram, komponerad pa nytt.",
                registry=socket_service.ConversationSocketRegistry(),
            )
            message_id = str(accepted.accepted.message.message_id)

            reconstructed = await conversation_service.read_message_for_delivery(
                gathering_id=fixture.gathering_id,
                message_id=message_id,
            )
            assert reconstructed is not None
            assert delivery_service.build_delivery_frame(
                gathering_id=fixture.gathering_id,
                message=reconstructed,
            ) == delivery_service.build_delivery_frame(
                gathering_id=fixture.gathering_id,
                message=accepted.accepted.message,
            )

            # An unknown message, and an unknown Gathering, are absences rather
            # than errors — and nothing is materialized to answer either.
            assert (
                await conversation_service.read_message_for_delivery(
                    gathering_id=fixture.gathering_id,
                    message_id="33333333-3333-3333-3333-333333333333",
                )
                is None
            )
            assert (
                await conversation_service.read_message_for_delivery(
                    gathering_id="44444444-4444-4444-4444-444444444444",
                    message_id=message_id,
                )
                is None
            )
    finally:
        await conn.close()


async def test_a_hidden_message_is_never_uniformly_fanned_out_from_a_remote_origin(
    isolated_database, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = _seed_shared_gathering(isolated_database, classroom_count=1)
    learner_id = fixture.learner_ids[0]
    _stub_live_state(
        monkeypatch,
        _gathering_per_classroom({CLASSROOM_ID: fixture.gathering_id}),
    )

    conn = await _open(isolated_database)
    learner_task = None
    try:
        registry = socket_service.ConversationSocketRegistry()
        learner_transport = _FakeTransport()
        learner_task = await _hold_socket(
            registry,
            learner_transport,
            subject_id=learner_id,
            classroom_id=CLASSROOM_ID,
        )

        with _pinned(monkeypatch, conn):
            accepted = await _accept(
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                body="Doljs strax.",
                registry=socket_service.ConversationSocketRegistry(),
            )
            message_id = str(accepted.accepted.message.message_id)
            await _moderate(
                action=moderation.ACTION_HIDE,
                gathering_id=fixture.gathering_id,
                message_id=message_id,
                teacher_id=fixture.teacher_id,
                registry=socket_service.ConversationSocketRegistry(),
            )

            assert (
                await conversation_service.read_message_for_delivery(
                    gathering_id=fixture.gathering_id,
                    message_id=message_id,
                )
                is None
            )

            learner_transport.received.clear()
            instance = backplane.ConversationBackplane(
                redis_url="redis://unused",
                origin="machine-b",
                client_factory=lambda: None,
                registry=registry,
            )
            assert (
                await instance.dispatch(
                    backplane.BackplaneEvent(
                        gathering_id=fixture.gathering_id,
                        message_id=message_id,
                        kind=backplane.EVENT_KIND_MESSAGE,
                        origin="machine-a",
                    )
                )
                == backplane.DISPATCH_IGNORED
            )
            assert _delivery_frames(learner_transport) == []
    finally:
        if learner_task is not None:
            await _release(learner_task)
        await conn.close()


# --- The boundaries, asserted on the source itself ----------------------------


def test_the_backplane_defines_no_substrate_and_no_wire_form() -> None:
    """The payload is four identity fields, and the module owns no slot."""
    event = backplane.BackplaneEvent(
        gathering_id="g", message_id="m", kind="message", origin="o"
    )
    assert json.loads(event.to_payload()) == {
        "gathering_id": "g",
        "message_id": "m",
        "kind": "message",
        "origin": "o",
    }
    assert backplane.BACKPLANE_EVENT_KINDS == ("message", "moderation")

    source = BACKPLANE_SERVICE_PATH.read_text(encoding="utf-8")

    # Exactly one publish, and it publishes the event's own four-field payload
    # and nothing composed beside it.
    assert source.count(".publish(BACKPLANE_CHANNEL") == 1
    assert "client.publish(BACKPLANE_CHANNEL, event.to_payload())" in source

    # Nothing that is content, authority or position appears anywhere in what
    # the module executes. Prose is excluded — a boundary this module *states*
    # must not read as the boundary being crossed — and so is the observability
    # event, whose only mention of these names is a `*_logged` /
    # `*_on_the_wire` boolean saying none of them is here.
    executable = _executable_source(BACKPLANE_SERVICE_PATH)
    head, _, tail = executable.partition("def _emit_backplane_event(")
    code = head + tail.partition("def holds_gathering(")[2]
    for forbidden in (
        "message_body",
        "visibility_state",
        "author_subject_id",
        "message_sequence",
        "author_display",
        "create table",
        "alter table",
        "baseline_v2_slots",
    ):
        assert forbidden not in code, forbidden

    # A receiver runs the deliveries, never the couplings — which is what makes
    # the topology loop-free and keeps every authority at the origin.
    assert "deliver_moderated_message" in source
    assert "deliver_accepted_message" in source
    assert "moderate_and_deliver_message" not in source
    assert "accept_and_deliver_message" not in source


def test_the_shipped_deliveries_and_the_registry_are_unchanged_in_behaviour() -> None:
    unchanged = subprocess.run(
        [
            "git",
            "--no-optional-locks",
            "diff",
            "--stat",
            "HEAD",
            "--",
            "backend/app/services/live_conversation_socket_service.py",
        ],
        cwd=str(ROOT_DIR),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert unchanged.returncode == 0, unchanged.stderr
    assert unchanged.stdout.strip() == "", "L4.S2's registry is byte-unchanged"
    # And the module still knows nothing of a backplane: the local filter is the
    # backplane's own, built on the registry's existing `identities()` read.
    assert "holds_gathering" not in SOCKET_SERVICE_PATH.read_text(encoding="utf-8")
    assert "holds_gathering" in BACKPLANE_SERVICE_PATH.read_text(encoding="utf-8")

    for path in (FAN_OUT_SERVICE_PATH, MODERATION_DELIVERY_SERVICE_PATH):
        source = path.read_text(encoding="utf-8")
        # Exactly one publish, in exactly one function: the coupling.
        assert source.count("publish_event(") == 1

    fan_out = FAN_OUT_SERVICE_PATH.read_text(encoding="utf-8")
    accept_body = fan_out.split("async def accept_and_deliver_message")[1]
    assert accept_body.index("deliver_accepted_message(") < accept_body.index(
        "publish_event("
    ), "the local fan-out runs before anything is published"

    moderation_source = MODERATION_DELIVERY_SERVICE_PATH.read_text(encoding="utf-8")
    moderate_body = moderation_source.split("async def moderate_and_deliver_message")[1]
    # The local delivery is scheduled rather than awaited — it is O(N) in held
    # sockets and the teacher's request no longer waits on it — but the ordering
    # this guards is unchanged and is the point: the transition commits first,
    # the local propagation is handed off second, and the announcement is last.
    assert moderate_body.index("await act(") < moderate_body.index(
        "schedule_moderated_message_delivery("
    ) < moderate_body.index("publish_event("), (
        "the transition commits, then delivers locally, then announces"
    )


def test_the_transport_client_is_imported_only_where_one_is_configured() -> None:
    executable = _executable_source(BACKPLANE_SERVICE_PATH)
    assert "\nimport redis" not in executable
    assert "\nfrom redis" not in executable
    assert executable.count("from redis.asyncio import Redis") == 1

    tree = ast.parse(BACKPLANE_SERVICE_PATH.read_text(encoding="utf-8"))
    importers = [
        node
        for node in ast.walk(tree)
        if isinstance(node, (ast.Import, ast.ImportFrom))
        and "redis" in ast.unparse(node)
    ]
    assert len(importers) == 1
    enclosing = [
        node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and importers[0] in ast.walk(node)
    ]
    assert {node.name for node in enclosing} == {"_default_client_factory", "factory"}

    # The transport is in the shipped closure, without the optional native
    # extra: `redis.asyncio` does not need `hiredis`, and a compiled component
    # would be a licence and provenance obligation bought for nothing.
    manifest = (ROOT_DIR / "backend" / "pyproject.toml").read_text(encoding="utf-8")
    runtime_dependencies = manifest.split("[tool.poetry.dependencies]")[1].split("\n[")[
        0
    ]
    assert 'redis = "^6.4.0"' in runtime_dependencies
    assert "hiredis" not in manifest

    lock_text = (ROOT_DIR / "backend" / "poetry.lock").read_text(encoding="utf-8")
    assert '\nname = "redis"\n' in lock_text


def test_the_lifespan_starts_after_the_pool_opens_and_stops_before_it_closes() -> None:
    """Started where the substrate is available; stopped while it still is.

    A receiving process composes its frames from the substrate, so the
    subscriber may not outlive the pool in either direction. It is also started
    outside the local background workers, which cloud runtime skips — and cloud
    runtime, with more than one machine, is exactly where the backplane matters.
    """
    main_source = (ROOT_DIR / "backend" / "app" / "main.py").read_text(
        encoding="utf-8"
    )
    assert main_source.count("start_backplane()") == 1
    assert main_source.count("stop_backplane()") == 1

    assert (
        main_source.index("database_pool_open_complete")
        < main_source.index("await live_conversation_backplane.start_backplane()")
        < main_source.index("_STARTED_WORKERS = await _start_local_background_workers()")
    ), "the subscriber starts after the pool is open"

    shutdown = main_source.partition("async def lifespan(")[2]
    assert (
        shutdown.index("await _stop_local_background_workers(_STARTED_WORKERS)")
        < shutdown.index("await live_conversation_backplane.stop_backplane()")
        < shutdown.index("await pool.close()")
    ), "the subscriber stops before the pool closes"


def test_no_slot_or_lock_is_touched_by_this_slice() -> None:
    """Application changes must leave the baseline files and lock intact.

    The first public commit has no parent. Compare its checked-out baseline
    to HEAD. For subsequent commits also check the delta from the parent.
    """
    ancestry = subprocess.run(
        ["git", "--no-optional-locks", "show", "-s", "--format=%H %P", "HEAD"],
        cwd=ROOT_DIR, capture_output=True, text=True, timeout=60, check=True,
    )
    revisions = ancestry.stdout.split()
    assert len(revisions) in (1, 2), "Expected a root or a single-parent application change"
    comparisons = [[revisions[0]]]
    if len(revisions) == 2:
        comparisons.append([revisions[1], revisions[0]])
    for history in comparisons:
        completed = subprocess.run(
            [
                "git", "--no-optional-locks", "diff", "--name-only", *history, "--",
                "backend/supabase/baseline_v2_slots",
                "backend/supabase/baseline_v2_slots.lock.json",
            ],
            cwd=ROOT_DIR, capture_output=True, text=True, timeout=60, check=True,
        )
        assert completed.stdout.strip() == ""
    assert BASELINE_LOCK_PATH.exists() and BASELINE_SLOTS_DIR.is_dir()


async def _await_publisher(
    instance: backplane.ConversationBackplane,
    running: _Broker,
    *,
    connections: int = 2,
    timeout: float = 15.0,
) -> None:
    """Wait until the publishing connection is established *and warm*.

    Both halves matter. `instance._publisher` says a proven client is installed;
    the broker's own connection count says the far end agrees. Waiting on the
    attribute alone would race the establishment it is meant to wait for — and
    did, which is how the assign-before-prove window in the module was found.
    """
    deadline = asyncio.get_running_loop().time() + timeout
    while instance._publisher is None or running.connection_count < connections:
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError(
                f"publisher never warmed (client={instance._publisher is not None}, "
                f"connections={running.connection_count})"
            )
        await asyncio.sleep(0.01)


async def test_the_publisher_is_established_at_start_before_any_publish(
    broker,
) -> None:
    """A connection exists, and a keepalive holds it, before the first act.

    `Redis.from_url` builds an object and connects nothing, so "a client exists"
    was never the same as "a connection exists". Start is where that difference
    is closed.
    """
    instance = backplane.ConversationBackplane(
        redis_url=broker.url, origin="machine-b"
    )
    try:
        assert await instance.start() is True
        await asyncio.wait_for(
            instance.subscribed.wait(), timeout=DELIVERY_DEADLINE_SECONDS
        )
        await _await_publisher(instance, broker)

        # The keepalive is running, and it is a task of this object's lifecycle.
        assert instance._publisher_keepalive_task is not None
        assert not instance._publisher_keepalive_task.done()

        # Two connections at the far end: one subscribing, one not. The one that
        # is not subscribing is the warm publisher, held open having published
        # nothing at all.
        assert broker.connection_count >= 2
        assert broker.subscriber_count == 1
        assert broker.published == []
    finally:
        await instance.stop()

    # And stopping lets go of both halves.
    assert instance._publisher_keepalive_task is None
    assert instance._publisher is None


async def test_a_process_that_publishes_rarely_still_publishes(broker) -> None:
    broker.connect_delay = 1.5
    gathering_id = "11111111-1111-1111-1111-111111111111"
    message_id = "22222222-2222-2222-2222-222222222222"

    warm = backplane.ConversationBackplane(redis_url=broker.url, origin="machine-warm")
    try:
        assert await warm.start() is True
        await _await_publisher(warm, broker)
        # Nothing has been published by this process: this mirrors a machine that
        # only ever serves a moderation.
        assert broker.published == []

        started = asyncio.get_running_loop().time()
        assert (
            await warm.publish(
                gathering_id=gathering_id,
                message_id=message_id,
                kind=backplane.EVENT_KIND_MODERATION,
            )
            is True
        )
        # It fit the budget because it did not have to connect.
        assert (
            asyncio.get_running_loop().time() - started
            < backplane.PUBLISH_TIMEOUT_SECONDS
        )
        assert len(broker.published) == 1
    finally:
        await warm.stop()

    # The cold path, for contrast: never started, so the client is built on the
    # act's own path and the connect has to fit inside the publish budget.
    cold = backplane.ConversationBackplane(redis_url=broker.url, origin="machine-cold")
    try:
        assert (
            await cold.publish(
                gathering_id=gathering_id,
                message_id=message_id,
                kind=backplane.EVENT_KIND_MODERATION,
            )
            is False
        )
        # And it failed by exceeding its budget, not by refusing to try.
        assert len(broker.published) == 1
    finally:
        await cold.stop()


async def test_the_keepalive_rewarms_after_the_broker_drops_the_publisher(
    broker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Best-effort is unchanged, and the connection comes back on its own.

    A severed broker still makes a publish return `False` rather than raise — no
    act may ever be blocked or rolled back on this transport — and the keepalive
    restores the connection without anything on an act's path intervening, so the
    next publish succeeds.
    """
    monkeypatch.setattr(backplane, "PUBLISH_KEEPALIVE_INTERVAL_SECONDS", 0.05)
    gathering_id = "11111111-1111-1111-1111-111111111111"
    message_id = "22222222-2222-2222-2222-222222222222"

    instance = backplane.ConversationBackplane(
        redis_url=broker.url, origin="machine-b"
    )
    try:
        assert await instance.start() is True
        await _await_publisher(instance, broker)
        assert (
            await instance.publish(
                gathering_id=gathering_id,
                message_id=message_id,
                kind=backplane.EVENT_KIND_MESSAGE,
            )
            is True
        )

        broker.drop_all_connections()

        # Whatever the severed connection does to the next publish, it does it by
        # returning False. Nothing raises into the act.
        outcome = await instance.publish(
            gathering_id=gathering_id,
            message_id=message_id,
            kind=backplane.EVENT_KIND_MODERATION,
        )
        assert outcome in (True, False)

        # The keepalive re-establishes without help, and publishing works again.
        before = len(broker.published)
        deadline = asyncio.get_running_loop().time() + DELIVERY_DEADLINE_SECONDS
        while True:
            if await instance.publish(
                gathering_id=gathering_id,
                message_id=message_id,
                kind=backplane.EVENT_KIND_MODERATION,
            ):
                break
            if asyncio.get_running_loop().time() > deadline:
                raise AssertionError("the publisher never came back")
            await asyncio.sleep(0.05)
        assert len(broker.published) > before
    finally:
        await instance.stop()


async def test_the_keepalive_is_inert_without_a_transport() -> None:
    """`REDIS_URL` unset stays a full stop, keepalive included."""
    inert = backplane.ConversationBackplane(redis_url=None, origin="machine-a")
    assert inert.enabled is False
    assert await inert.start() is False
    assert inert._publisher_keepalive_task is None
    # Establishing is refused rather than attempted, so nothing is built.
    assert await inert._establish_publisher() is False
    assert inert._publisher is None
    await inert.stop()


async def test_an_injected_client_needs_no_ping(broker) -> None:
    """The injection contract is untouched: a double without `ping` is fine.

    A caller supplying its own client has already decided how it behaves, so the
    keepalive requires nothing of it — it proves what it can and leaves the rest
    alone.
    """
    closed: list[bool] = []

    class _Double:
        async def publish(self, *_args, **_kwargs) -> int:
            return 1

        async def aclose(self) -> None:
            closed.append(True)

    injected = backplane.ConversationBackplane(
        redis_url="redis://unused", origin="machine-a", client_factory=_Double
    )
    try:
        # No `ping` on the double, and warming it is still a success.
        assert await injected._establish_publisher() is True
        assert await injected._keepalive_once() is True
        assert (
            await injected.publish(
                gathering_id="11111111-1111-1111-1111-111111111111",
                message_id="22222222-2222-2222-2222-222222222222",
                kind=backplane.EVENT_KIND_MESSAGE,
            )
            is True
        )
    finally:
        await injected.stop()
    assert closed == [True]
