
from __future__ import annotations

import ast
import asyncio
from collections.abc import Iterable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

import psycopg
import pytest
from psycopg.rows import dict_row

from app.schemas import gathering_conversations as schemas
from app.services import gathering_conversation_service
from app.services import live_conversation_delivery_service as delivery_service
from app.services import live_conversation_socket_service as socket_service

from tests.test_gathering_conversation_identity_l4s1 import (  # noqa: E402
    OPEN_BROADCAST_WINDOW,
    _isolated_gathering_conversation_database,
    _pinned_pools,
    _seed_shared_gathering,
)


CLASSROOM_ID = "12ad1506-7f24-59d0-a9bc-c2bb4af25d63"
OTHER_CLASSROOM_ID = "514c82c0-501d-5756-a772-e5bd53151248"
THIRD_CLASSROOM_ID = "65d6734e-f05f-5481-9f1d-e94c59a4d4f5"
GATHERING_ID = "1ea176bd-8413-5307-a654-dad27cf25525"
OTHER_GATHERING_ID = "3b14dfad-2c48-5f1e-baa9-a61dbf642c6b"

TEACHER_ID = "b331f392-8c7b-54c8-9f5e-22fe335c9cc3"
LEARNER_A_ID = "5fd2bdd6-e10e-5cee-8fac-3f4d43b8f9cd"
LEARNER_B_ID = "5de4191c-7b6e-5f79-8501-2fdd8da7bcc3"
OUTSIDER_ID = "b641209c-c5aa-5d20-b56a-0e786dab78c6"

ROOT_DIR = Path(__file__).resolve().parents[2]
DELIVERY_SOURCE_PATH = (
    ROOT_DIR / "backend" / "app" / "services" / "live_conversation_delivery_service.py"
)
SOCKET_SOURCE_PATH = (
    ROOT_DIR / "backend" / "app" / "services" / "live_conversation_socket_service.py"
)
ACCEPTANCE_SOURCE_PATH = (
    ROOT_DIR / "backend" / "app" / "services" / "gathering_conversation_service.py"
)
CAPABILITY_REGISTRY_PATH = (
    ROOT_DIR / "backend" / "app" / "capability_route_registry.py"
)


@pytest.fixture(autouse=True)
def _test_session_scope() -> Iterable[str]:
    yield "live-conversation-fan-out-delivery"


@pytest.fixture(autouse=True)
def _temp_media_root() -> Iterable[None]:
    yield None


@pytest.fixture(autouse=True)
def _local_supabase_registration_stub() -> Iterable[None]:
    yield None


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


# --- Doubles ----------------------------------------------------------------


class _LiveProjection:
    def __init__(self, *, state: str, gathering_id: str | None) -> None:
        self.state = state
        self.gathering_id = gathering_id


class _FakeTransport:
    """A websocket double with accept/receive/close and the outbound half.

    `send_json` is the surface delivery uses. Received frames are recorded in
    arrival order so a test can tell what reached this socket and when.
    """

    def __init__(self, inbound: list[dict[str, Any]] | None = None) -> None:
        self.accepted = False
        self.close_calls: list[int] = []
        self.received: list[dict[str, Any]] = []
        self.send_calls = 0
        self.send_error: Exception | None = None
        self.fail_sends_until: int = 0
        self._inbound = list(inbound or [])
        self._drained = asyncio.Event()
        self._closed = asyncio.Event()

    async def accept(self) -> None:
        self.accepted = True

    async def receive(self) -> dict[str, Any]:
        if self._inbound:
            return self._inbound.pop(0)
        self._drained.set()
        await self._closed.wait()
        return {"type": "websocket.disconnect", "code": 1006}

    async def close(self, code: int = 1000) -> None:
        self.close_calls.append(code)
        self._closed.set()

    async def send_json(self, data: dict[str, Any]) -> None:
        self.send_calls += 1
        if self.send_error is not None:
            raise self.send_error
        if self.send_calls <= self.fail_sends_until:
            raise RuntimeError("transient send failure")
        self.received.append(data)

    async def wait_until_drained(self) -> None:
        await self._drained.wait()

    @property
    def delivered_sequences(self) -> list[int]:
        return [frame["message"]["message_sequence"] for frame in self.received]


def _stub_live_state(monkeypatch: pytest.MonkeyPatch, resolver: Any) -> None:
    class _StubLiveProjectionService:
        @staticmethod
        async def read_live_state_for_subject(
            classroom_id: str,
            *,
            user_id: str,
            subject_role: str | None = None,
        ) -> Any:
            return resolver({"classroom_id": classroom_id, "user_id": user_id})

    import app.services as services_package

    monkeypatch.setattr(
        services_package,
        "classroom_live_projection_service",
        _StubLiveProjectionService,
        raising=False,
    )


def _gathering_per_classroom(mapping: dict[str, str]) -> Any:
    def resolver(call: dict[str, Any]) -> Any:
        return _LiveProjection(
            state="live",
            gathering_id=mapping.get(call["classroom_id"], GATHERING_ID),
        )

    return resolver


async def _hold_socket(
    registry: socket_service.ConversationSocketRegistry,
    transport: _FakeTransport,
    *,
    subject_id: str,
    classroom_id: str = CLASSROOM_ID,
    role: str = "learner",
) -> asyncio.Task[Any]:
    task = asyncio.ensure_future(
        socket_service.run_conversation_socket(
            transport,
            classroom_id=classroom_id,
            subject={"id": subject_id, "role": role},
            registry=registry,
            supervision_interval_seconds=3600.0,
        )
    )
    await transport.wait_until_drained()
    return task


async def _release(*tasks: asyncio.Task[Any]) -> None:
    for task in tasks:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


def _executable_source(path: Path) -> str:
    """The module's code, with its docstrings and comments removed.

    A boundary this slice *states* — "reconnects nothing", "not a
    supported-scale claim" — must not read as the boundary being crossed. These
    assertions are therefore made against what the module executes, and the
    prose is asserted separately, positively, for saying what it should.
    """
    tree = ast.parse(path.read_text())
    for node in ast.walk(tree):
        if not isinstance(
            node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
        ):
            continue
        body = node.body
        if (
            body
            and isinstance(body[0], ast.Expr)
            and isinstance(body[0].value, ast.Constant)
            and isinstance(body[0].value.value, str)
        ):
            node.body = body[1:] or [ast.Pass()]
    return ast.unparse(tree)


def _projection_message(
    *,
    message_sequence: int,
    message_id: str | None = None,
    author_subject_id: str = TEACHER_ID,
    visibility_state: str = "accepted",
    message_body: str | None = "Hej allihop.",
    author_display_name: str = "Rut Lärare",
    author_avatar_url: str | None = "https://media.test/avatar.jpg",
) -> schemas.GatheringConversationMessageProjection:
    """An accepted message exactly as the acceptance point projects one."""
    moment = datetime(2026, 8, 4, 12, 0, 0, tzinfo=timezone.utc)
    return schemas.GatheringConversationMessageProjection(
        message_id=message_id or str(uuid4()),
        message_sequence=message_sequence,
        author_subject_id=author_subject_id,
        author_state="active",
        # Resolved by the acceptance point, carried by delivery. Delivery
        # resolves no identity of its own (`C1` §6).
        author_display=schemas.GatheringConversationAuthorDisplayProjection(
            display_name=author_display_name,
            avatar_url=author_avatar_url,
        ),
        visibility_state=visibility_state,
        message_body=message_body,
        created_at=moment,
        updated_at=moment,
    )


# --- The acceptance property: every socket held for the Gathering -----------


def test_an_accepted_message_reaches_every_socket_held_for_the_gathering(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_live_state(
        monkeypatch,
        _gathering_per_classroom(
            {
                CLASSROOM_ID: GATHERING_ID,
                OTHER_CLASSROOM_ID: GATHERING_ID,
                THIRD_CLASSROOM_ID: GATHERING_ID,
            }
        ),
    )

    async def scenario() -> tuple[list[_FakeTransport], Any]:
        registry = socket_service.ConversationSocketRegistry()
        transports = [_FakeTransport() for _ in range(3)]
        tasks = [
            await _hold_socket(
                registry,
                transports[0],
                subject_id=TEACHER_ID,
                classroom_id=CLASSROOM_ID,
                role="teacher",
            ),
            await _hold_socket(
                registry,
                transports[1],
                subject_id=LEARNER_A_ID,
                classroom_id=OTHER_CLASSROOM_ID,
            ),
            await _hold_socket(
                registry,
                transports[2],
                subject_id=LEARNER_B_ID,
                classroom_id=THIRD_CLASSROOM_ID,
            ),
        ]
        assert registry.active_connection_count() == 3

        outcome = await delivery_service.deliver_accepted_message(
            gathering_id=GATHERING_ID,
            # Authored by the teacher, who holds transports[0].
            message=_projection_message(message_sequence=7),
            registry=registry,
        )
        await _release(*tasks)
        return transports, outcome

    transports, outcome = _run(scenario())

    assert outcome.connections_targeted == 3
    assert outcome.delivered == 3
    assert outcome.undelivered == 0
    assert outcome.result == delivery_service.DELIVERY_RESULT_DELIVERED

    for transport in transports:
        assert len(transport.received) == 1
        frame = transport.received[0]
        assert frame["type"] == delivery_service.CONVERSATION_DELIVERY_FRAME_TYPE
        assert frame["gathering_id"] == GATHERING_ID
        assert frame["message"]["message_sequence"] == 7
        assert frame["message"]["message_body"] == "Hej allihop."

    assert len({repr(transport.received[0]) for transport in transports}) == 1
    # The author's own socket received its own delivery (CPWM v3 §7).
    assert transports[0].received[0]["message"]["author_subject_id"] == TEACHER_ID


def test_the_receiving_subject_does_nothing_to_get_the_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The held socket is the subscription. The message reaches a socket that
    # only ever held itself open: nothing was requested over it, no inbound
    # frame arrived or was interpreted, and no read was issued to fetch it.
    _stub_live_state(monkeypatch, _gathering_per_classroom({}))

    async def scenario() -> tuple[_FakeTransport, Any, Any]:
        registry = socket_service.ConversationSocketRegistry()
        transport = _FakeTransport()
        task = await _hold_socket(registry, transport, subject_id=LEARNER_A_ID)
        delivery = await delivery_service.deliver_accepted_message(
            gathering_id=GATHERING_ID,
            message=_projection_message(message_sequence=1),
            registry=registry,
        )
        await transport.close()
        socket_outcome = await asyncio.wait_for(task, timeout=5)
        return transport, delivery, socket_outcome

    transport, delivery, socket_outcome = _run(scenario())

    assert delivery.delivered == 1
    assert len(transport.received) == 1
    assert transport.received[0]["message"]["message_sequence"] == 1
    # Nothing arrived from the receiving side over the socket's whole life.
    assert socket_outcome.established is True
    assert socket_outcome.discarded_inbound_frames == 0


def test_a_socket_held_for_another_gathering_receives_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_live_state(
        monkeypatch,
        _gathering_per_classroom(
            {
                CLASSROOM_ID: GATHERING_ID,
                OTHER_CLASSROOM_ID: OTHER_GATHERING_ID,
            }
        ),
    )

    async def scenario() -> tuple[_FakeTransport, _FakeTransport, Any]:
        registry = socket_service.ConversationSocketRegistry()
        inside = _FakeTransport()
        outside = _FakeTransport()
        tasks = [
            await _hold_socket(registry, inside, subject_id=LEARNER_A_ID),
            await _hold_socket(
                registry,
                outside,
                subject_id=OUTSIDER_ID,
                classroom_id=OTHER_CLASSROOM_ID,
            ),
        ]
        outcome = await delivery_service.deliver_accepted_message(
            gathering_id=GATHERING_ID,
            message=_projection_message(message_sequence=3),
            registry=registry,
        )
        await _release(*tasks)
        return inside, outside, outcome

    inside, outside, outcome = _run(scenario())

    assert outcome.connections_targeted == 1
    assert len(inside.received) == 1
    assert outside.received == []
    assert outside.send_calls == 0


def test_delivery_to_an_empty_gathering_reaches_nothing_and_fails_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_live_state(monkeypatch, _gathering_per_classroom({}))
    registry = socket_service.ConversationSocketRegistry()

    outcome = _run(
        delivery_service.deliver_accepted_message(
            gathering_id=GATHERING_ID,
            message=_projection_message(message_sequence=1),
            registry=registry,
        )
    )

    assert outcome.connections_targeted == 0
    assert outcome.delivered == 0
    assert outcome.undelivered == 0
    assert outcome.result == delivery_service.DELIVERY_RESULT_NO_HELD_SOCKET


# --- Delivery is never ordering truth ---------------------------------------


def test_the_delivered_frame_carries_the_canonical_position_and_no_other(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    frame = delivery_service.build_delivery_frame(
        gathering_id=GATHERING_ID,
        message=_projection_message(message_sequence=42),
    )

    assert frame["message"]["message_sequence"] == 42
    assert set(frame) == {"type", "gathering_id", "message"}
    assert set(frame["message"]) == {
        "message_id",
        "message_sequence",
        "author_subject_id",
        "author_state",
        # The author display the projection resolved. It is identity, not a
        # second ordering signal, and it is carried rather than computed at the
        # far end (`C1` §6).
        "author_display",
        "visibility_state",
        "message_body",
        "created_at",
        "updated_at",
    }
    assert set(frame["message"]["author_display"]) == {"display_name", "avatar_url"}
    for forbidden in (
        "delivered_at",
        "delivery_order",
        "arrival_index",
        "position",
        "sent_at",
        "client_timestamp",
        "ordinal",
    ):
        assert forbidden not in frame["message"]
        assert forbidden not in frame


def test_emission_out_of_canonical_order_leaves_the_canonical_order_alone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Two accepted messages fanned out in the reverse of their canonical order.
    # Delivery carries each item's own position: the arrival order the socket
    # observed is evidence only, and the order is recoverable from the frames
    # alone. The receiver's ordering is asserted on the client side.
    _stub_live_state(monkeypatch, _gathering_per_classroom({}))

    async def scenario() -> _FakeTransport:
        registry = socket_service.ConversationSocketRegistry()
        transport = _FakeTransport()
        task = await _hold_socket(registry, transport, subject_id=LEARNER_A_ID)
        for sequence in (2, 1):
            await delivery_service.deliver_accepted_message(
                gathering_id=GATHERING_ID,
                message=_projection_message(message_sequence=sequence),
                registry=registry,
            )
        await _release(task)
        return transport

    transport = _run(scenario())

    assert transport.delivered_sequences == [2, 1]
    assert sorted(transport.delivered_sequences) == [1, 2]


# --- Only accepted messages are delivered -----------------------------------


@pytest.mark.parametrize("visibility_state", ["submitted", "rejected"])
def test_a_message_that_never_reached_a_projection_cannot_be_delivered(
    visibility_state: str,
) -> None:
    with pytest.raises(Exception):
        schemas.GatheringConversationMessageProjection(
            message_id=str(uuid4()),
            message_sequence=1,
            author_subject_id=TEACHER_ID,
            author_state="active",
            # Complete in every other respect, so the refusal below is the
            # visibility state's and nothing else's.
            author_display=schemas.GatheringConversationAuthorDisplayProjection(
                display_name="Rut Lärare",
            ),
            visibility_state=visibility_state,
            message_body="never delivered",
            created_at=datetime(2026, 8, 4, tzinfo=timezone.utc),
            updated_at=datetime(2026, 8, 4, tzinfo=timezone.utc),
        )

    signature_annotation = (
        delivery_service.deliver_accepted_message.__annotations__["message"]
    )
    assert signature_annotation is (
        schemas.GatheringConversationMessageProjection
    ) or signature_annotation == (
        "schemas.GatheringConversationMessageProjection"
    )


def test_delivery_decides_no_visibility() -> None:
    source = DELIVERY_SOURCE_PATH.read_text()
    tree = ast.parse(source)

    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            rendered = ast.unparse(node)
            assert "visibility_state" not in rendered
        if isinstance(node, ast.If):
            assert "visibility" not in ast.unparse(node.test)

    frame = delivery_service.build_delivery_frame(
        gathering_id=GATHERING_ID,
        message=_projection_message(message_sequence=1, visibility_state="restored"),
    )
    assert frame["message"]["visibility_state"] == "restored"


# --- Failure and retry lose nothing -----------------------------------------


def test_a_send_failure_reaches_no_other_socket_and_removes_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """§4.3 guarantee 4 — a delivery failure removes no visible item.

    One socket cannot be reached. The others receive the message; the failing
    socket is not closed, not deregistered, and not repaired here; and the
    failure is recorded as evidence rather than acted on.
    """
    _stub_live_state(monkeypatch, _gathering_per_classroom({}))

    async def scenario() -> tuple[list[_FakeTransport], Any, int, list[int]]:
        registry = socket_service.ConversationSocketRegistry()
        healthy_one = _FakeTransport()
        broken = _FakeTransport()
        broken.send_error = RuntimeError("socket is gone")
        healthy_two = _FakeTransport()
        tasks = [
            await _hold_socket(registry, healthy_one, subject_id=LEARNER_A_ID),
            await _hold_socket(registry, broken, subject_id=LEARNER_B_ID),
            await _hold_socket(registry, healthy_two, subject_id=TEACHER_ID),
        ]
        identities_before = registry.identities()
        outcome = await delivery_service.deliver_accepted_message(
            gathering_id=GATHERING_ID,
            message=_projection_message(message_sequence=5),
            registry=registry,
        )
        held_after = registry.active_connection_count()
        closed_by_delivery = list(broken.close_calls)
        assert set(identities_before) == set(registry.identities())
        await _release(*tasks)
        return (
            [healthy_one, broken, healthy_two],
            outcome,
            held_after,
            closed_by_delivery,
        )

    (
        (healthy_one, broken, healthy_two),
        outcome,
        held_after,
        closed_by_delivery,
    ) = _run(scenario())

    assert outcome.connections_targeted == 3
    assert outcome.delivered == 2
    assert outcome.undelivered == 1
    assert outcome.result == delivery_service.DELIVERY_RESULT_PARTIAL

    assert healthy_one.delivered_sequences == [5]
    assert healthy_two.delivered_sequences == [5]
    assert broken.received == []
    assert closed_by_delivery == []
    assert held_after == 3


def test_a_retry_redelivers_the_same_item_and_never_a_different_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The first attempt fails and the second succeeds. What is re-sent is the
    # identical frame under the identical `message_id` and `message_sequence`,
    # so a retry can duplicate a frame but never an item, and can reorder or
    # remove nothing.
    _stub_live_state(monkeypatch, _gathering_per_classroom({}))

    async def scenario() -> tuple[_FakeTransport, Any]:
        registry = socket_service.ConversationSocketRegistry()
        flaky = _FakeTransport()
        flaky.fail_sends_until = 1
        task = await _hold_socket(registry, flaky, subject_id=LEARNER_A_ID)
        outcome = await delivery_service.deliver_accepted_message(
            gathering_id=GATHERING_ID,
            message=_projection_message(
                message_sequence=9,
                message_id="d91b9e9f-354c-5987-a4db-3817a9b07388",
            ),
            registry=registry,
            send_attempts=2,
        )
        await _release(task)
        return flaky, outcome

    flaky, outcome = _run(scenario())

    assert flaky.send_calls == 2
    assert outcome.delivered == 1
    assert outcome.undelivered == 0
    assert flaky.delivered_sequences == [9]
    assert flaky.received[0]["message"]["message_id"] == (
        "d91b9e9f-354c-5987-a4db-3817a9b07388"
    )


def test_a_retry_budget_is_bounded_and_injectable() -> None:
    # No unbounded retry, and no constant this file settles. The default exists
    # so a caller has one; measurement, not this module, sizes it (CPWM v3 §5).
    assert delivery_service.DEFAULT_DELIVERY_SEND_ATTEMPTS >= 1
    assert (
        "send_attempts"
        in delivery_service.deliver_accepted_message.__code__.co_varnames
    )
    assert (
        "send_attempts"
        in delivery_service.accept_and_deliver_message.__code__.co_varnames
    )


def test_delivery_never_raises_into_the_caller(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Every socket is broken. Delivery still returns, because acceptance has
    # already happened and a socket does not undo it.
    _stub_live_state(monkeypatch, _gathering_per_classroom({}))

    async def scenario() -> Any:
        registry = socket_service.ConversationSocketRegistry()
        broken = _FakeTransport()
        broken.send_error = RuntimeError("socket is gone")
        task = await _hold_socket(registry, broken, subject_id=LEARNER_A_ID)
        outcome = await delivery_service.deliver_accepted_message(
            gathering_id=GATHERING_ID,
            message=_projection_message(message_sequence=1),
            registry=registry,
        )
        await _release(task)
        return outcome

    outcome = _run(scenario())

    assert outcome.delivered == 0
    assert outcome.undelivered == 1
    assert outcome.result == delivery_service.DELIVERY_RESULT_UNDELIVERED


# --- Process-local, with no topology chosen and no scale claimed ------------


def test_delivery_reaches_the_process_local_registry_and_presumes_nothing_more() -> None:
    source = DELIVERY_SOURCE_PATH.read_text()

    for forbidden in (
        "redis",
        "pubsub",
        "pub_sub",
        "kafka",
        "nats",
        "rabbitmq",
        "amqp",
        "celery",
        "listen/notify",
        "pg_notify",
        "broadcast_channel",
        "message_bus",
        "sticky_session",
        "process_affinity",
    ):
        assert forbidden.lower() not in source.lower(), forbidden

    assert "socket_service.CONVERSATION_SOCKET_REGISTRY" in source
    assert not hasattr(delivery_service, "CONVERSATION_SOCKET_REGISTRY")

    replacement = socket_service.ConversationSocketRegistry()
    original = socket_service.CONVERSATION_SOCKET_REGISTRY
    try:
        socket_service.CONVERSATION_SOCKET_REGISTRY = replacement
        assert delivery_service.held_connections_for_gathering(GATHERING_ID) == ()
        connection = socket_service.ConversationSocketConnection(
            identity=socket_service.ConversationSocketIdentity(
                gathering_id=GATHERING_ID,
                subject_id=LEARNER_A_ID,
            ),
            classroom_id=CLASSROOM_ID,
            transport=_FakeTransport(),
        )
        replacement.register(connection)
        assert delivery_service.held_connections_for_gathering(GATHERING_ID) == (
            connection,
        )
    finally:
        socket_service.CONVERSATION_SOCKET_REGISTRY = original


def test_no_socket_ceiling_message_rate_or_fan_out_constant_is_set() -> None:
    # CPWM v3 §5 reserves these to accepted target-topology measurement, and
    # records no `[O]` value. The one numeric default is injectable.
    tree = ast.parse(DELIVERY_SOURCE_PATH.read_text())
    code = _executable_source(DELIVERY_SOURCE_PATH)

    module_constants = {
        target.id
        for node in tree.body
        if isinstance(node, ast.Assign)
        for target in node.targets
        if isinstance(target, ast.Name)
    }
    for name in module_constants:
        lowered = name.lower()
        for forbidden in ("max_", "ceiling", "limit", "rate", "throttle", "batch"):
            assert forbidden not in lowered, name

    numeric_constants = {
        name
        for name in module_constants
        if isinstance(getattr(delivery_service, name, None), (int, float))
        and not isinstance(getattr(delivery_service, name), bool)
    }
    # Exactly one number in the module, and it is the injectable one.
    assert numeric_constants == {"DEFAULT_DELIVERY_SEND_ATTEMPTS"}

    # No bound is applied to how many sockets are reached or how often: the
    # connection set is used whole, and nothing slices, caps or paces it.
    for forbidden in ("[:", "islice", "sleep", "throttle", "semaphore"):
        assert forbidden.lower() not in code.lower(), forbidden


def test_no_supported_scale_claim_is_made() -> None:
    prose = DELIVERY_SOURCE_PATH.read_text().lower()

    for forbidden in (
        "is a supported scale",
        "supported at",
        "validated for",
        "certified for",
        "proven to",
        "scales to",
        "benchmarked",
        "measured at",
        "concurrent users supported",
        "sockets per process",
    ):
        assert forbidden not in prose, forbidden

    # And the disclaimers CPWM v3 §8.2 requires are stated, not merely implied.
    assert "not** a supported-scale claim" in DELIVERY_SOURCE_PATH.read_text()
    assert "cw-33" in prose


def test_no_subscription_registry_is_built_beside_the_connection_registry() -> None:
    for name in dir(delivery_service):
        if name.startswith("__"):
            continue
        value = getattr(delivery_service, name)
        assert not isinstance(value, (dict, set, list)), name

    source = DELIVERY_SOURCE_PATH.read_text()
    assert "registry.identities()" in source
    assert "registry.lookup(" in source

    for forbidden in (
        "subscribe(",
        "unsubscribe(",
        "_subscriptions",
        "SUBSCRIPTIONS",
        "subscribers[",
        "self._connections",
    ):
        assert forbidden not in source, forbidden


def test_delivery_mutates_neither_the_registry_nor_a_connection() -> None:
    source = DELIVERY_SOURCE_PATH.read_text()

    for forbidden in (
        ".register(",
        ".release(",
        ".close(",
        "record_termination",
        "record_discarded_inbound_frame",
    ):
        assert forbidden not in source, forbidden


def test_fan_out_takes_in_nothing_reconnects_nothing_and_renders_nothing() -> None:
    full_code = _executable_source(DELIVERY_SOURCE_PATH).lower()
    code = "\n".join(
        ast.unparse(node).lower()
        for node in ast.parse(_executable_source(DELIVERY_SOURCE_PATH)).body
        if not (
            isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name == "_emit_delivery_event"
        )
    )

    for forbidden in (
        ".receive(",
        "websocket.receive",
        "iter_json",
        "reconnect",
        "catch_up",
        "backfill",
        "gap_fill",
        "since_sequence",
        "last_seen",
        "hide_message",
        "redact",
        "restore_message",
        "moderate",
        "presence",
        "typing_signal",
        "is_typing",
        "typing_indicator",
        "widget",
        "render",
    ):
        assert forbidden not in code, forbidden

    # The only flags naming those acts are the observability ones that record
    # they did not happen.
    for flag in (
        "write_intake",
        "reconnect_catch_up",
        "register_surface",
        "moderation_transition",
        "delivery_is_ordering_truth",
        "visibility_decided",
        "visible_item_removed",
        "canonical_order_altered",
        "subscription_registry",
        "connection_registry_mutated",
        "cross_process_delivery",
        "backplane_topology_selected",
        "socket_ceiling_or_rate_set",
        "supported_scale_claim",
    ):
        assert f"'{flag}': false" in full_code, flag


def test_fan_out_reads_no_database_per_delivery() -> None:
    tree = ast.parse(DELIVERY_SOURCE_PATH.read_text())
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imported.add(node.module)
            imported.update(alias.name for alias in node.names)

    for name in imported:
        assert "repositories" not in name, name
    for forbidden in ("db", "pool", "..db", "psycopg"):
        assert forbidden not in imported, forbidden

    # The projection *shape* is reached, and nothing that could read a row.
    assert "schemas" in imported

    # The acceptance point is reached only from the coupling function, and only
    # to accept — the delivery path itself touches nothing but the registry.
    # Its module-level appearance is the `TYPE_CHECKING` name for the signature,
    # which imports nothing at runtime.
    assert "gathering_conversation_service" in imported
    runtime_imports = {
        alias.name
        for node in ast.parse(DELIVERY_SOURCE_PATH.read_text()).body
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
    }
    assert "BroadcastAuthoringWindow" not in runtime_imports

    delivery_body = next(
        node
        for node in tree.body
        if isinstance(node, ast.AsyncFunctionDef)
        and node.name == "deliver_accepted_message"
    )
    assert "gathering_conversation_service" not in ast.unparse(delivery_body)


def test_this_slice_adds_no_route() -> None:
    code = _executable_source(DELIVERY_SOURCE_PATH).lower()

    for forbidden in (
        "apirouter",
        "@router",
        "add_api_route",
        "add_websocket_route",
        "fastapi",
        "starlette",
    ):
        assert forbidden not in code, forbidden

    registry_source = CAPABILITY_REGISTRY_PATH.read_text()
    assert registry_source.count("/classrooms/{classroom_id}/live/conversation") == 1


# --- The coupling between acceptance and delivery ---------------------------


def test_acceptance_is_coupled_to_delivery_in_exactly_one_place() -> None:
    """The accept -> deliver coupling is one function, and it is process-local.

    The acceptance point stays delivery-blind: it neither imports nor calls
    anything in this module, so delivery is consumed from outside acceptance
    rather than grown inside it.
    """
    # The acceptance point calls nothing that delivers, and names no socket.
    acceptance_code = _executable_source(ACCEPTANCE_SOURCE_PATH)
    for node in ast.walk(ast.parse(acceptance_code)):
        if isinstance(node, ast.Call):
            rendered = ast.unparse(node.func).lower()
            assert "deliver" not in rendered, rendered
            assert "socket" not in rendered, rendered
            assert "send" not in rendered, rendered

    # And delivery reaches into acceptance exactly once, from the one coupling.
    tree = ast.parse(DELIVERY_SOURCE_PATH.read_text())
    calls_accept = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and "accept_message" in ast.unparse(node.func)
    ]
    assert len(calls_accept) == 1

    coupling = next(
        node
        for node in tree.body
        if isinstance(node, ast.AsyncFunctionDef)
        and node.name == "accept_and_deliver_message"
    )
    assert "accept_message" in ast.unparse(coupling)


def test_nothing_is_delivered_inside_a_caller_transaction() -> None:
    assert (
        "conn" in gathering_conversation_service.accept_message.__code__.co_varnames
    )
    assert "conn" not in (
        delivery_service.accept_and_deliver_message.__code__.co_varnames
    )
    assert "conn" not in delivery_service.deliver_accepted_message.__code__.co_varnames

    coupling = next(
        node
        for node in ast.parse(DELIVERY_SOURCE_PATH.read_text()).body
        if isinstance(node, ast.AsyncFunctionDef)
        and node.name == "accept_and_deliver_message"
    )
    assert "conn=" not in ast.unparse(coupling)


def test_a_refused_intent_reaches_no_socket(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_live_state(monkeypatch, _gathering_per_classroom({}))

    async def refusing_accept(**_kwargs: Any) -> Any:
        raise gathering_conversation_service.GatheringConversationForbiddenError(
            gathering_conversation_service.REASON_AUTHORING_WINDOW_CLOSED
        )

    monkeypatch.setattr(
        gathering_conversation_service,
        "accept_message",
        refusing_accept,
    )

    async def scenario() -> _FakeTransport:
        registry = socket_service.ConversationSocketRegistry()
        transport = _FakeTransport()
        task = await _hold_socket(registry, transport, subject_id=LEARNER_A_ID)
        with pytest.raises(
            gathering_conversation_service.GatheringConversationForbiddenError
        ):
            await delivery_service.accept_and_deliver_message(
                gathering_id=GATHERING_ID,
                subject_id=LEARNER_A_ID,
                payload=schemas.GatheringConversationAcceptMessageRequest(
                    message_body="Inte accepterat."
                ),
                broadcast_window=gathering_conversation_service.BroadcastAuthoringWindow(
                    is_open=False,
                    authority_source="classroom_live_broadcast_authority",
                ),
                registry=registry,
            )
        await _release(task)
        return transport

    transport = _run(scenario())

    assert transport.received == []
    assert transport.send_calls == 0


# --- End to end, over the real substrate ------------------------------------


@pytest.fixture(scope="module")
def isolated_database():
    with _isolated_gathering_conversation_database() as database_conninfo:
        yield database_conninfo


async def _open(database_conninfo: str):
    return await psycopg.AsyncConnection.connect(
        database_conninfo,
        row_factory=dict_row,
    )


@pytest.mark.anyio("asyncio")
async def test_every_accepted_message_reaches_every_socket_in_canonical_order(
    isolated_database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The acceptance property, end to end over the real acceptance point.

    One Gathering, two eligible Classrooms, a teacher and a learner holding
    sockets through different Classrooms. Two messages are accepted, and both
    reach both sockets carrying the positions the backend assigned.
    """
    fixture = _seed_shared_gathering(isolated_database, classroom_count=2)
    learner_id = fixture.learner_ids[0]
    _stub_live_state(
        monkeypatch,
        _gathering_per_classroom(
            {
                CLASSROOM_ID: fixture.gathering_id,
                OTHER_CLASSROOM_ID: fixture.gathering_id,
            }
        ),
    )

    conn = await _open(isolated_database)
    try:
        registry = socket_service.ConversationSocketRegistry()
        teacher_transport = _FakeTransport()
        learner_transport = _FakeTransport()
        tasks = [
            await _hold_socket(
                registry,
                teacher_transport,
                subject_id=fixture.teacher_id,
                classroom_id=CLASSROOM_ID,
                role="teacher",
            ),
            await _hold_socket(
                registry,
                learner_transport,
                subject_id=learner_id,
                classroom_id=OTHER_CLASSROOM_ID,
            ),
        ]

        with _pinned_pools(monkeypatch, conn):
            first = await delivery_service.accept_and_deliver_message(
                gathering_id=fixture.gathering_id,
                subject_id=fixture.teacher_id,
                payload=schemas.GatheringConversationAcceptMessageRequest(
                    message_body="Välkomna till lektionen."
                ),
                broadcast_window=OPEN_BROADCAST_WINDOW,
                registry=registry,
            )
            second = await delivery_service.accept_and_deliver_message(
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
                payload=schemas.GatheringConversationAcceptMessageRequest(
                    message_body="Tack!"
                ),
                broadcast_window=OPEN_BROADCAST_WINDOW,
                registry=registry,
            )
            await conn.commit()

        await _release(*tasks)
    finally:
        await conn.close()

    # The canonical order the acceptance point assigned.
    assert first.accepted.message.message_sequence == 1
    assert second.accepted.message.message_sequence == 2

    # Reached every socket held for the Gathering, through either Classroom.
    assert first.delivery.connections_targeted == 2
    assert first.delivery.delivered == 2
    assert second.delivery.delivered == 2

    for transport in (teacher_transport, learner_transport):
        assert transport.delivered_sequences == [1, 2]
        bodies = [frame["message"]["message_body"] for frame in transport.received]
        assert bodies == ["Välkomna till lektionen.", "Tack!"]
        assert {
            frame["message"]["visibility_state"] for frame in transport.received
        } == {"accepted"}
        assert {frame["gathering_id"] for frame in transport.received} == {
            fixture.gathering_id
        }

    assert teacher_transport.received == learner_transport.received


@pytest.mark.anyio("asyncio")
async def test_a_failed_delivery_leaves_the_canonical_order_and_the_record_intact(
    isolated_database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """§4.3 — a delivery failure is lag at worst, never loss or reordering.

    One socket cannot be reached for the first message and can be for the
    second. The conversation's own projection still holds both messages, in
    order, with no gap: nothing about a failed delivery reached the record.
    """
    fixture = _seed_shared_gathering(isolated_database, classroom_count=1)
    learner_id = fixture.learner_ids[0]
    _stub_live_state(
        monkeypatch,
        _gathering_per_classroom({CLASSROOM_ID: fixture.gathering_id}),
    )

    conn = await _open(isolated_database)
    try:
        registry = socket_service.ConversationSocketRegistry()
        transport = _FakeTransport()
        # Both attempts at the first message fail; the second message lands.
        transport.fail_sends_until = 2
        task = await _hold_socket(
            registry,
            transport,
            subject_id=learner_id,
            classroom_id=CLASSROOM_ID,
        )

        with _pinned_pools(monkeypatch, conn):
            lost = await delivery_service.accept_and_deliver_message(
                gathering_id=fixture.gathering_id,
                subject_id=fixture.teacher_id,
                payload=schemas.GatheringConversationAcceptMessageRequest(
                    message_body="Den här nådde ingen socket."
                ),
                broadcast_window=OPEN_BROADCAST_WINDOW,
                registry=registry,
                send_attempts=2,
            )
            landed = await delivery_service.accept_and_deliver_message(
                gathering_id=fixture.gathering_id,
                subject_id=fixture.teacher_id,
                payload=schemas.GatheringConversationAcceptMessageRequest(
                    message_body="Den här kom fram."
                ),
                broadcast_window=OPEN_BROADCAST_WINDOW,
                registry=registry,
                send_attempts=2,
            )
            projection = await gathering_conversation_service.read_conversation_for_subject(
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
            )
            await conn.commit()

        held_after = registry.active_connection_count()
        closed_by_delivery = list(transport.close_calls)
        await _release(task)
    finally:
        await conn.close()

    assert lost.delivery.delivered == 0
    assert lost.delivery.undelivered == 1
    assert landed.delivery.delivered == 1

    # The socket is behind by one item — permitted. It is not wrong: what it
    # did receive carries its own canonical position.
    assert transport.delivered_sequences == [2]
    # The record is intact: both accepted messages, in order, nothing removed.
    assert [message.message_sequence for message in projection.messages] == [1, 2]
    assert [message.message_body for message in projection.messages] == [
        "Den här nådde ingen socket.",
        "Den här kom fram.",
    ]
    # The socket that could not be reached is still held.
    assert held_after == 1
    assert closed_by_delivery == []




def test_the_socket_slice_still_sends_nothing_of_its_own() -> None:
    source = SOCKET_SOURCE_PATH.read_text()

    assert "send_text" not in source
    assert "send_json" not in source
    assert "send_bytes" not in source
    assert "websocket.send" not in source
    # And it still keeps a connection registry, not a subscription registry.
    assert "a connection registry, not a subscription registry" in source
    assert "live_conversation_delivery_service" not in source


def test_the_acceptance_point_still_delivers_nothing() -> None:
    source = ACCEPTANCE_SOURCE_PATH.read_text()

    for forbidden in (
        "live_conversation_socket_service",
        "live_conversation_delivery_service",
        "ConversationSocketRegistry",
        "send_json",
        "websocket",
    ):
        assert forbidden not in source, forbidden
