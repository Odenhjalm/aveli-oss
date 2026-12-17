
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
from app.services import live_conversation_reconnect_service as reconnect_service
from app.services import live_conversation_socket_service as socket_service

from tests.test_gathering_conversation_identity_l4s1 import (  # noqa: E402
    OPEN_BROADCAST_WINDOW,
    _isolated_gathering_conversation_database,
    _pinned_pools,
    _seed_shared_gathering,
)


CLASSROOM_ID = "12ad1506-7f24-59d0-a9bc-c2bb4af25d63"
OTHER_CLASSROOM_ID = "514c82c0-501d-5756-a772-e5bd53151248"
GATHERING_ID = "1ea176bd-8413-5307-a654-dad27cf25525"

TEACHER_ID = "b331f392-8c7b-54c8-9f5e-22fe335c9cc3"
LEARNER_A_ID = "5fd2bdd6-e10e-5cee-8fac-3f4d43b8f9cd"

ROOT_DIR = Path(__file__).resolve().parents[2]
RECONNECT_SOURCE_PATH = (
    ROOT_DIR / "backend" / "app" / "services" / "live_conversation_reconnect_service.py"
)
SOCKET_SOURCE_PATH = (
    ROOT_DIR / "backend" / "app" / "services" / "live_conversation_socket_service.py"
)
DELIVERY_SOURCE_PATH = (
    ROOT_DIR / "backend" / "app" / "services" / "live_conversation_delivery_service.py"
)
ACCEPTANCE_SOURCE_PATH = (
    ROOT_DIR / "backend" / "app" / "services" / "gathering_conversation_service.py"
)
ROUTE_SOURCE_PATH = (
    ROOT_DIR / "backend" / "app" / "routes" / "live_conversation_socket.py"
)
CAPABILITY_REGISTRY_PATH = ROOT_DIR / "backend" / "app" / "capability_route_registry.py"
LIVEKIT_TOKEN_SOURCE_PATH = (
    ROOT_DIR / "backend" / "app" / "services" / "classroom_provider_token_service.py"
)

FRONTEND_DIR = ROOT_DIR / "frontend" / "lib" / "features" / "classrooms"
PROVIDER_RECONNECT_SOURCES = (
    FRONTEND_DIR / "application" / "live_classroom_reconnect_session_controller.dart",
    FRONTEND_DIR / "application" / "live_classroom_failure_recovery_controller.dart",
)


@pytest.fixture(autouse=True)
def _test_session_scope() -> Iterable[str]:
    yield "live-conversation-reconnect-catch-up"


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
    """A websocket double with accept/receive/close and the outbound half."""

    def __init__(self, inbound: list[dict[str, Any]] | None = None) -> None:
        self.accepted = False
        self.close_calls: list[int] = []
        self.received: list[dict[str, Any]] = []
        self.send_calls = 0
        self.send_error: Exception | None = None
        self.fail_send_from: int | None = None
        # Exactly these sends fail, counted from one, and every other send
        # succeeds. That is what tells "stopped at the failure" apart from
        # "skipped the failure and kept going".
        self.fail_send_at: set[int] = set()
        # Sends that pause until released, so a test can hold one open and act
        # in the gap it leaves.
        self.pause_send_at: set[int] = set()
        self.send_released = asyncio.Event()
        self.send_paused = asyncio.Event()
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
        if self.fail_send_from is not None and self.send_calls >= self.fail_send_from:
            raise RuntimeError("socket is gone")
        if self.send_calls in self.fail_send_at:
            raise RuntimeError("this one send could not be made")
        if self.send_calls in self.pause_send_at:
            self.send_paused.set()
            await self.send_released.wait()
        self.received.append(data)

    def release_paused_send(self) -> None:
        self.send_released.set()

    async def wait_until_drained(self) -> None:
        await self._drained.wait()

    @property
    def delivered_sequences(self) -> list[int]:
        return [frame["message"]["message_sequence"] for frame in self.received]

    @property
    def delivered_message_ids(self) -> list[str]:
        return [frame["message"]["message_id"] for frame in self.received]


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
    catch_up: Any = None,
) -> asyncio.Task[Any]:
    task = asyncio.ensure_future(
        socket_service.run_conversation_socket(
            transport,
            classroom_id=classroom_id,
            subject={"id": subject_id, "role": role},
            registry=registry,
            supervision_interval_seconds=3600.0,
            catch_up=catch_up,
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

    A boundary this slice *states* — "sets no freshness constant", "asks the
    learner for nothing" — must not read as the boundary being crossed.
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


def _acting_source(path: Path) -> str:
    """The code that acts, with the observability event excluded.

    The event names the acts this slice does not perform in order to record, as
    data, that none of them happened. Its flags are asserted separately.
    """
    tree = ast.parse(_executable_source(path))
    return "\n".join(
        ast.unparse(node)
        for node in tree.body
        if not (
            isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name == "_emit_catch_up_event"
        )
    )


def _catch_up_event_flags() -> dict[str, bool]:
    tree = ast.parse(RECONNECT_SOURCE_PATH.read_text())
    emit = next(
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name == "_emit_catch_up_event"
    )
    flags: dict[str, bool] = {}
    for node in ast.walk(emit):
        if not isinstance(node, ast.Dict):
            continue
        for key, value in zip(node.keys, node.values):
            if (
                isinstance(key, ast.Constant)
                and isinstance(value, ast.Constant)
                and isinstance(value.value, bool)
            ):
                flags[str(key.value)] = value.value
    return flags


class _RecordedCatchUp:
    """The catch-up handler, wired so a test can await the act it performs."""

    def __init__(self, *, cursor: int) -> None:
        self.cursor = cursor
        self.outcomes: list[Any] = []
        self.finished = asyncio.Event()

    async def __call__(self, *, connection: Any, subject: Any = None) -> bool:
        try:
            outcome = await reconnect_service.deliver_conversation_catch_up(
                connection=connection,
                subject=subject,
                cursor=self.cursor,
            )
            self.outcomes.append(outcome)
            return outcome.delivered > 0
        finally:
            self.finished.set()

    async def wait(self) -> Any:
        await asyncio.wait_for(self.finished.wait(), timeout=30)
        return self.outcomes[0] if self.outcomes else None


def _projection_message(
    *,
    message_sequence: int,
    message_id: str | None = None,
    author_subject_id: str = TEACHER_ID,
    visibility_state: str = "accepted",
    message_body: str | None = "Hej allihop.",
) -> schemas.GatheringConversationMessageProjection:
    moment = datetime(2026, 8, 4, 12, 0, 0, tzinfo=timezone.utc)
    return schemas.GatheringConversationMessageProjection(
        message_id=message_id or str(uuid4()),
        message_sequence=message_sequence,
        author_subject_id=author_subject_id,
        author_state="active",
        author_display=schemas.GatheringConversationAuthorDisplayProjection(
            display_name="Rut Lärare",
            avatar_url=None,
        ),
        visibility_state=visibility_state,
        message_body=message_body,
        created_at=moment,
        updated_at=moment,
    )


def _stub_gap(monkeypatch: pytest.MonkeyPatch, messages: list[Any]) -> list[int]:
    """Stand in for the canonical read, recording the cursor it was asked for."""
    cursors: list[int] = []

    async def _read_gap(*, gathering_id: str, subject_id: str, cursor: int) -> list[Any]:
        cursors.append(cursor)
        return [
            message for message in messages if message.message_sequence > cursor
        ]

    monkeypatch.setattr(reconnect_service, "read_gap_after_cursor", _read_gap)
    return cursors


# --- The cursor: what the client says, and what it can never do -------------


def test_a_cursor_that_is_not_a_position_is_read_as_an_empty_prefix() -> None:
    """A misread cursor delivers more, never less, and never something else."""
    for value in (None, "", "  ", "abc", "-4", -1, "1.5", [], {}, True, False):
        assert reconnect_service.read_catch_up_cursor(value) == (
            reconnect_service.CONVERSATION_CATCH_UP_FROM_START
        )

    assert reconnect_service.read_catch_up_cursor(7) == 7
    assert reconnect_service.read_catch_up_cursor("7") == 7
    assert reconnect_service.read_catch_up_cursor(" 12 ") == 12


def test_the_cursor_names_no_message_subject_gathering_or_order() -> None:
    code = _acting_source(RECONNECT_SOURCE_PATH)

    # The only thing done with a cursor is comparing a canonical position to it.
    comparisons = [
        ast.unparse(node)
        for node in ast.walk(ast.parse(code))
        if isinstance(node, ast.Compare)
    ]
    assert any("message_sequence" in rendered for rendered in comparisons)

    for forbidden in (
        "message_id=",
        "gathering_id=frame",
        "subject_id=frame",
        "author",
        "visibility_state ==",
        "sort(",
        "sorted(",
        "reverse",
        "insert into",
        "append_message",
        "upsert_read_state",
        "mark_read",
    ):
        assert forbidden not in code, forbidden

    # The Gathering and the subject are read off the connection's identity, and
    # from nowhere else.
    assert "connection.identity.gathering_id" in code
    assert "connection.identity.subject_id" in code


# --- The gap, from the canonical order ---------------------------------------


def test_the_gap_is_exactly_what_was_ordered_above_the_cursor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_live_state(monkeypatch, _gathering_per_classroom({}))
    _stub_gap(
        monkeypatch,
        [_projection_message(message_sequence=position) for position in range(1, 9)],
    )

    async def scenario() -> tuple[_FakeTransport, Any]:
        registry = socket_service.ConversationSocketRegistry()
        transport = _FakeTransport()
        task = await _hold_socket(registry, transport, subject_id=LEARNER_A_ID)
        connection = registry.lookup(
            socket_service.ConversationSocketIdentity(
                gathering_id=GATHERING_ID,
                subject_id=LEARNER_A_ID,
            )
        )
        outcome = await reconnect_service.deliver_conversation_catch_up(
            connection=connection,
            subject={"id": LEARNER_A_ID, "role": "learner"},
            cursor=4,
        )
        await _release(task)
        return transport, outcome

    transport, outcome = _run(scenario())

    assert transport.delivered_sequences == [5, 6, 7, 8]
    assert outcome.result == reconnect_service.CATCH_UP_RESULT_DELIVERED
    assert outcome.gap_size == 4
    assert outcome.delivered == 4
    assert outcome.highest_sequence_delivered == 8
    assert outcome.complete is True
    # Nothing below the cursor is re-sent, and nothing above it is skipped.
    assert 4 not in transport.delivered_sequences


def test_the_gap_goes_out_in_canonical_order_and_carries_no_other_position(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_live_state(monkeypatch, _gathering_per_classroom({}))
    # Handed back in canonical order by the projection; nothing here re-sorts.
    _stub_gap(
        monkeypatch,
        [_projection_message(message_sequence=position) for position in (1, 2, 3)],
    )

    async def scenario() -> _FakeTransport:
        registry = socket_service.ConversationSocketRegistry()
        transport = _FakeTransport()
        task = await _hold_socket(registry, transport, subject_id=LEARNER_A_ID)
        await reconnect_service.deliver_conversation_catch_up(
            connection=registry.lookup(
                socket_service.ConversationSocketIdentity(
                    gathering_id=GATHERING_ID, subject_id=LEARNER_A_ID
                )
            ),
            cursor=0,
        )
        await _release(task)
        return transport

    transport = _run(scenario())

    assert transport.delivered_sequences == [1, 2, 3]
    for frame in transport.received:
        assert frame["type"] == delivery_service.CONVERSATION_DELIVERY_FRAME_TYPE
        assert set(frame) == {"type", "gathering_id", "message"}
        assert set(frame["message"]) == {
            "message_id",
            "message_sequence",
            "author_subject_id",
            "author_state",
            "author_display",
            "visibility_state",
            "message_body",
            "created_at",
            "updated_at",
        }


def test_an_empty_gap_sends_nothing_and_fails_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_live_state(monkeypatch, _gathering_per_classroom({}))
    _stub_gap(
        monkeypatch,
        [_projection_message(message_sequence=position) for position in (1, 2)],
    )

    async def scenario() -> tuple[_FakeTransport, Any]:
        registry = socket_service.ConversationSocketRegistry()
        transport = _FakeTransport()
        task = await _hold_socket(registry, transport, subject_id=LEARNER_A_ID)
        outcome = await reconnect_service.deliver_conversation_catch_up(
            connection=registry.lookup(
                socket_service.ConversationSocketIdentity(
                    gathering_id=GATHERING_ID, subject_id=LEARNER_A_ID
                )
            ),
            cursor=2,
        )
        await _release(task)
        return transport, outcome

    transport, outcome = _run(scenario())

    assert transport.received == []
    assert transport.send_calls == 0
    assert outcome.result == reconnect_service.CATCH_UP_RESULT_NOTHING_TO_FILL
    assert outcome.delivered == 0


def test_a_send_that_fails_ends_the_catch_up_rather_than_breaking_the_prefix(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """§4.3 guarantee 2 — behind is permitted; a hole under a later item is not.

    **Exactly one** send fails, and the ones after it would have succeeded. The
    catch-up stops there rather than moving past it, so the socket is left
    holding an unbroken run and the rest arrives the next time it comes back.
    A version that skipped the failure and kept going would deliver 1, 2, 4 —
    which is why the failure is one send and not all of them.
    """
    _stub_live_state(monkeypatch, _gathering_per_classroom({}))
    _stub_gap(
        monkeypatch,
        [_projection_message(message_sequence=position) for position in range(1, 5)],
    )

    async def scenario() -> tuple[_FakeTransport, Any, int, list[int]]:
        registry = socket_service.ConversationSocketRegistry()
        transport = _FakeTransport()
        task = await _hold_socket(registry, transport, subject_id=LEARNER_A_ID)
        transport.fail_send_at = {3}
        outcome = await reconnect_service.deliver_conversation_catch_up(
            connection=registry.lookup(
                socket_service.ConversationSocketIdentity(
                    gathering_id=GATHERING_ID, subject_id=LEARNER_A_ID
                )
            ),
            cursor=0,
            send_attempts=1,
        )
        held = registry.active_connection_count()
        closed = list(transport.close_calls)
        await _release(task)
        return transport, outcome, held, closed

    transport, outcome, held, closed = _run(scenario())

    assert transport.delivered_sequences == [1, 2]
    # Three sends attempted, and no fourth: the catch-up stopped at the hole
    # rather than skipping over it.
    assert transport.send_calls == 3
    assert 4 not in transport.delivered_sequences
    assert outcome.result == reconnect_service.CATCH_UP_RESULT_INTERRUPTED
    assert outcome.delivered == 2
    assert outcome.gap_size == 4
    assert outcome.complete is False
    # The socket is behind, not closed, not deregistered, not repaired here.
    assert held == 1
    assert closed == []


def test_an_interrupted_catch_up_is_repaired_by_the_next_establishment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Being behind is a state that is recovered from, not one that persists.

    The first fill stops at a send failure, leaving the socket holding an
    unbroken run and nothing above it. The socket comes back stating that run,
    and the same act fills the rest — no second mechanism, no repair path, and
    nothing the subject did.
    """
    _stub_live_state(monkeypatch, _gathering_per_classroom({}))
    cursors = _stub_gap(
        monkeypatch,
        [_projection_message(message_sequence=position) for position in range(1, 6)],
    )

    async def scenario() -> tuple[_FakeTransport, _FakeTransport, Any, Any]:
        registry = socket_service.ConversationSocketRegistry()
        identity = socket_service.ConversationSocketIdentity(
            gathering_id=GATHERING_ID, subject_id=LEARNER_A_ID
        )

        first = _FakeTransport()
        first_task = await _hold_socket(registry, first, subject_id=LEARNER_A_ID)
        first.fail_send_from = 3
        interrupted = await reconnect_service.deliver_conversation_catch_up(
            connection=registry.lookup(identity),
            cursor=0,
            send_attempts=1,
        )
        await first.close()
        await asyncio.wait_for(first_task, timeout=5)

        second = _FakeTransport()
        second_task = await _hold_socket(registry, second, subject_id=LEARNER_A_ID)
        # The client comes back stating the run it holds, which is what the
        # interrupted fill actually left it with.
        repaired = await reconnect_service.deliver_conversation_catch_up(
            connection=registry.lookup(identity),
            cursor=max(first.delivered_sequences),
        )
        await _release(second_task)
        return first, second, interrupted, repaired

    first, second, interrupted, repaired = _run(scenario())

    assert first.delivered_sequences == [1, 2]
    assert interrupted.result == reconnect_service.CATCH_UP_RESULT_INTERRUPTED
    # The rest, from under nothing it already held, in canonical order.
    assert second.delivered_sequences == [3, 4, 5]
    assert repaired.result == reconnect_service.CATCH_UP_RESULT_DELIVERED
    assert cursors == [0, 2]
    # Everything the subject observed, in one relative order, with no hole.
    assert first.delivered_sequences + second.delivered_sequences == [1, 2, 3, 4, 5]


def test_a_message_accepted_during_a_catch_up_carries_its_own_position(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_live_state(monkeypatch, _gathering_per_classroom({}))
    gap = [_projection_message(message_sequence=position) for position in (1, 2, 3)]
    _stub_gap(monkeypatch, gap)
    live = _projection_message(message_sequence=4, message_body="Under tiden.")

    async def scenario() -> _FakeTransport:
        registry = socket_service.ConversationSocketRegistry()
        transport = _FakeTransport()
        transport.pause_send_at = {3}
        task = await _hold_socket(registry, transport, subject_id=LEARNER_A_ID)
        connection = registry.lookup(
            socket_service.ConversationSocketIdentity(
                gathering_id=GATHERING_ID, subject_id=LEARNER_A_ID
            )
        )
        catch_up = asyncio.ensure_future(
            reconnect_service.deliver_conversation_catch_up(
                connection=connection,
                cursor=0,
            )
        )
        # Wait until the fill is holding its third frame open.
        await asyncio.wait_for(transport.send_paused.wait(), timeout=30)
        # And fan a newly accepted message into exactly that gap.
        await delivery_service.deliver_accepted_message(
            gathering_id=GATHERING_ID,
            message=live,
            registry=registry,
        )
        transport.release_paused_send()
        await catch_up
        await _release(task)
        return transport

    transport = _run(scenario())

    # The live message really did land before the gap frame ordered under it:
    # arrival order is not the canonical order, and never was ordering truth.
    assert transport.delivered_sequences == [1, 2, 4, 3]
    # Every position arrived exactly once, under its own identity, carrying the
    # position acceptance gave it — nothing re-positioned by the interleave.
    assert sorted(transport.delivered_sequences) == [1, 2, 3, 4]
    assert len(set(transport.delivered_message_ids)) == 4
    landed = {
        frame["message"]["message_sequence"]: frame["message"]["message_id"]
        for frame in transport.received
    }
    assert landed[4] == str(live.message_id)
    assert landed[3] == str(gap[2].message_id)


def test_an_overlapping_cursor_redelivers_the_identical_item(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A redelivery is the same item under the same position, never a second one.

    The client settles it in place on `message_id`; nothing about the frame
    invites a second position, because the frame is byte-identical to the one
    fan-out sent.
    """
    _stub_live_state(monkeypatch, _gathering_per_classroom({}))
    message = _projection_message(
        message_sequence=3,
        message_id="d91b9e9f-354c-5987-a4db-3817a9b07388",
    )
    _stub_gap(monkeypatch, [message])

    async def scenario() -> tuple[dict[str, Any], dict[str, Any]]:
        registry = socket_service.ConversationSocketRegistry()
        transport = _FakeTransport()
        task = await _hold_socket(registry, transport, subject_id=LEARNER_A_ID)
        connection = registry.lookup(
            socket_service.ConversationSocketIdentity(
                gathering_id=GATHERING_ID, subject_id=LEARNER_A_ID
            )
        )
        # Once as ordinary fan-out, once as catch-up over an overlapping cursor.
        await delivery_service.deliver_accepted_message(
            gathering_id=GATHERING_ID,
            message=message,
            registry=registry,
        )
        await reconnect_service.deliver_conversation_catch_up(
            connection=connection,
            cursor=2,
        )
        await _release(task)
        return transport.received[0], transport.received[1]

    fanned_out, caught_up = _run(scenario())

    assert fanned_out == caught_up
    assert fanned_out["message"]["message_id"] == (
        "d91b9e9f-354c-5987-a4db-3817a9b07388"
    )
    assert fanned_out["message"]["message_sequence"] == 3


def test_a_read_the_authority_refuses_delivers_nothing_and_closes_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_live_state(monkeypatch, _gathering_per_classroom({}))

    async def _refuse(*, gathering_id: str, subject_id: str, cursor: int) -> list[Any]:
        raise gathering_conversation_service.GatheringConversationForbiddenError(
            "subject_not_eligible_for_gathering"
        )

    monkeypatch.setattr(reconnect_service, "read_gap_after_cursor", _refuse)

    async def scenario() -> tuple[_FakeTransport, Any, int]:
        registry = socket_service.ConversationSocketRegistry()
        transport = _FakeTransport()
        task = await _hold_socket(registry, transport, subject_id=LEARNER_A_ID)
        outcome = await reconnect_service.deliver_conversation_catch_up(
            connection=registry.lookup(
                socket_service.ConversationSocketIdentity(
                    gathering_id=GATHERING_ID, subject_id=LEARNER_A_ID
                )
            ),
            cursor=0,
        )
        held = registry.active_connection_count()
        await _release(task)
        return transport, outcome, held

    transport, outcome, held = _run(scenario())

    assert transport.received == []
    assert transport.send_calls == 0
    assert outcome.result == reconnect_service.CATCH_UP_RESULT_REFUSED
    assert outcome.reason_code == "subject_not_eligible_for_gathering"
    assert held == 1


def test_a_canonical_order_that_cannot_be_read_sends_nothing_and_never_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_live_state(monkeypatch, _gathering_per_classroom({}))

    async def _unavailable(
        *, gathering_id: str, subject_id: str, cursor: int
    ) -> list[Any]:
        raise RuntimeError("the projection could not be read")

    monkeypatch.setattr(reconnect_service, "read_gap_after_cursor", _unavailable)

    async def scenario() -> tuple[_FakeTransport, Any]:
        registry = socket_service.ConversationSocketRegistry()
        transport = _FakeTransport()
        task = await _hold_socket(registry, transport, subject_id=LEARNER_A_ID)
        outcome = await reconnect_service.deliver_conversation_catch_up(
            connection=registry.lookup(
                socket_service.ConversationSocketIdentity(
                    gathering_id=GATHERING_ID, subject_id=LEARNER_A_ID
                )
            ),
            cursor=0,
        )
        await _release(task)
        return transport, outcome

    transport, outcome = _run(scenario())

    assert transport.received == []
    assert outcome.result == reconnect_service.CATCH_UP_RESULT_UNAVAILABLE
    assert outcome.reason_code == reconnect_service.REASON_CANONICAL_ORDER_UNAVAILABLE


# --- One socket, not two -----------------------------------------------------


def test_a_reconnecting_subject_holds_one_socket_and_the_gap_goes_to_the_new_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CPWM v3 §7 `J08` — re-establishment displaces; it never doubles.

    The returning socket is admitted by the same authorities, freshly, and the
    one it replaces is closed before it is accepted. The catch-up runs on the
    socket that came back and reaches nothing else.
    """
    _stub_live_state(monkeypatch, _gathering_per_classroom({}))
    cursors = _stub_gap(
        monkeypatch,
        [_projection_message(message_sequence=position) for position in (1, 2, 3)],
    )

    async def scenario() -> tuple[_FakeTransport, _FakeTransport, int, Any]:
        registry = socket_service.ConversationSocketRegistry()
        first = _FakeTransport()
        first_task = await _hold_socket(registry, first, subject_id=LEARNER_A_ID)

        returning = _FakeTransport()
        catch_up = _RecordedCatchUp(cursor=1)
        second_task = await _hold_socket(
            registry,
            returning,
            subject_id=LEARNER_A_ID,
            catch_up=catch_up,
        )
        # The catch-up runs beside the hold loop; wait for it to land.
        await catch_up.wait()
        held = registry.active_connection_count()
        first_outcome = await asyncio.wait_for(first_task, timeout=5)
        await _release(second_task)
        return first, returning, held, first_outcome

    first, returning, held, first_outcome = _run(scenario())

    # One socket for this subject and lesson, at every observable point.
    assert held == 1
    assert first_outcome.termination_reason_code == (
        socket_service.TERMINATION_SUPERSEDED
    )
    # The gap reached the socket that came back, and only it.
    assert returning.delivered_sequences == [2, 3]
    assert first.received == []
    assert cursors == [1]


def test_the_catch_up_registers_releases_and_closes_nothing() -> None:
    code = _acting_source(RECONNECT_SOURCE_PATH)

    for forbidden in (
        ".register(",
        ".release(",
        ".close(",
        "record_termination",
        "record_discarded_inbound_frame",
        "run_conversation_socket",
        "ConversationSocketRegistry(",
        "CONVERSATION_SOCKET_REGISTRY",
        "resolve_conversation_socket_establishment",
        "accept(",
    ):
        assert forbidden not in code, forbidden

    flags = _catch_up_event_flags()
    assert flags["second_socket_created"] is False
    assert flags["connection_registry_mutated"] is False


# --- Freshness is delivered, never a constant --------------------------------


def test_no_freshness_target_interval_or_poll_is_set() -> None:
    code = _acting_source(RECONNECT_SOURCE_PATH).lower()

    for forbidden in (
        "sleep",
        "interval",
        "timer",
        "schedule",
        "periodic",
        "poll",
        "refresh",
        "staleness",
        "stale_after",
        "freshness_target",
        "max_lag",
        "deadline",
        "timeout",
        "while true",
        "asyncio.wait",
    ):
        assert forbidden not in code, forbidden

    # No numeric module constant at all, so none of them could become a bound.
    tree = ast.parse(RECONNECT_SOURCE_PATH.read_text())
    numeric_constants = {
        target.id
        for node in tree.body
        if isinstance(node, ast.Assign)
        for target in node.targets
        if isinstance(target, ast.Name)
        and isinstance(getattr(reconnect_service, target.id, None), (int, float))
        and not isinstance(getattr(reconnect_service, target.id), bool)
    }
    # The one number is the empty-prefix position — a value of the cursor
    # vocabulary, not a bound on anything.
    assert numeric_constants == {"CONVERSATION_CATCH_UP_FROM_START"}
    assert reconnect_service.CONVERSATION_CATCH_UP_FROM_START == 0

    assert (
        "send_attempts" in reconnect_service.deliver_conversation_catch_up.__code__.co_varnames
    )

    flags = _catch_up_event_flags()
    assert flags["freshness_target_set"] is False
    assert flags["poll_interval_set"] is False


def test_no_socket_ceiling_rate_or_backplane_topology_is_chosen() -> None:
    code = _acting_source(RECONNECT_SOURCE_PATH).lower()

    for forbidden in (
        "redis",
        "pubsub",
        "pub_sub",
        "kafka",
        "nats",
        "fanout_bus",
        "cluster",
        "max_sockets",
        "socket_ceiling",
        "rate_limit",
        "throttle",
        "production",
        "feature_flag",
        "environment",
    ):
        assert forbidden not in code, forbidden

    # The topology question is carried in the module rather than left to be
    # remembered, and the live fan-out stays process-local.
    prose = RECONNECT_SOURCE_PATH.read_text()
    assert "R9 `F2` and CPWM v3 §6 leave the backplane" in prose
    assert "part of the **live** cross-process fan-out question" in prose

    flags = _catch_up_event_flags()
    assert flags["cross_process_delivery"] is False
    assert flags["backplane_topology_selected"] is False
    assert flags["socket_ceiling_or_rate_set"] is False
    assert flags["production_reach_activated"] is False


def test_the_catch_up_is_db_borne_and_presumes_no_process_local_memory() -> None:
    """The gap comes from the canonical projection, not from anything remembered.

    A subject reconnecting to a different process is filled from the same
    substrate, which is why this reads the projection rather than a buffer. The
    module holds no state at all: no mapping, no set, no list, no cache.
    """
    for name in dir(reconnect_service):
        if name.startswith("__"):
            continue
        value = getattr(reconnect_service, name)
        assert not isinstance(value, (dict, set, list)), name

    code = _acting_source(RECONNECT_SOURCE_PATH)
    assert "gathering_conversation_service.read_conversation_for_subject" in code

    for forbidden in (
        "_buffer",
        "_cache",
        "_history",
        "_recent",
        "deque",
        "lru_cache",
    ):
        assert forbidden not in code, forbidden


def test_the_gap_is_read_through_the_acceptance_slices_own_projection() -> None:
    tree = ast.parse(RECONNECT_SOURCE_PATH.read_text())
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
    for forbidden in ("db", "pool", "psycopg", "classroom_conversation_service"):
        assert forbidden not in imported, forbidden

    source = RECONNECT_SOURCE_PATH.read_text()
    for forbidden in ("select ", "insert into", "update ", "for update"):
        assert forbidden not in source.lower(), forbidden

    # The three modules it does reach: the read authority, the send path, and
    # the connection type.
    assert "gathering_conversation_service" in imported
    assert "live_conversation_delivery_service" in imported
    assert "live_conversation_socket_service" in imported


def test_the_gap_travels_the_fan_out_path_rather_than_a_second_one() -> None:
    code = _acting_source(RECONNECT_SOURCE_PATH)

    assert "delivery_service.build_delivery_frame" in code
    assert "delivery_service.deliver_frame_to_connection" in code
    # No second frame type, no second send discipline, no wire of its own.
    for forbidden in ("send_json", "send_text", "send_bytes", "websocket.send"):
        assert forbidden not in code, forbidden
    frame_types = [
        node.value
        for node in ast.walk(ast.parse(RECONNECT_SOURCE_PATH.read_text()))
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and node.value.startswith("gathering_conversation.")
    ]
    assert frame_types == []


def test_the_catch_up_advances_no_read_state_and_decides_no_visibility() -> None:
    """§7.1 and §6.1 — delivering is not reading, and carries no moderation."""
    code = _acting_source(RECONNECT_SOURCE_PATH)

    for forbidden in (
        "mark_read",
        "read_state",
        "last_read",
        "unread",
        "hide_message",
        "redact",
        "restore_message",
        "moderate",
        "visibility_state",
    ):
        assert forbidden not in code, forbidden

    flags = _catch_up_event_flags()
    assert flags["read_state_advanced"] is False
    assert flags["visibility_decided"] is False
    assert flags["visible_item_removed"] is False
    assert flags["canonical_order_altered"] is False
    assert flags["delivery_is_ordering_truth"] is False
    assert flags["eligibility_created"] is False
    assert flags["message_body_logged"] is False


def test_the_catch_up_asks_the_learner_for_nothing() -> None:
    code = _acting_source(RECONNECT_SOURCE_PATH).lower()

    for forbidden in (
        "ladda om",
        "försök igen",
        "återanslut",
        "reload",
        "try again",
        "tap to",
        "press ",
        "button",
        "cta",
        "troubleshoot",
        "refresh the page",
    ):
        assert forbidden not in code, forbidden

    # Every string literal that acts is machine vocabulary: lowercase, no
    # spaces, no sentence punctuation — nothing a learner could be shown.
    literals = [
        node.value
        for node in ast.walk(ast.parse(_acting_source(RECONNECT_SOURCE_PATH)))
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    ]
    for literal in literals:
        assert literal == literal.lower(), literal
        assert " " not in literal, literal
        assert "." not in literal, literal

    flags = _catch_up_event_flags()
    assert flags["learner_action_requested"] is False
    assert flags["frontend_authority"] is False


def test_the_provider_transport_and_its_taxonomy_are_untouched() -> None:
    source = (
        _acting_source(RECONNECT_SOURCE_PATH)
        + _executable_source(ROUTE_SOURCE_PATH)
    )

    for forbidden in (
        "livekit",
        "LiveKit",
        "can_publish",
        "can_subscribe",
        "room_name",
        "provider_token",
    ):
        assert forbidden not in source, forbidden

    grants = LIVEKIT_TOKEN_SOURCE_PATH.read_text()
    assert 'can_publish=mapped_context.role_claim == "host"' in grants
    assert "can_publish_data=False" in grants

    # The client-side provider reconnect path exists and is not this socket's.
    for path in PROVIDER_RECONNECT_SOURCES:
        provider_source = path.read_text()
        assert "live_conversation_socket" not in provider_source
        assert "gathering_conversation" not in provider_source




def test_the_connection_owner_still_sends_nothing_and_reads_no_conversation() -> None:
    source = SOCKET_SOURCE_PATH.read_text()

    for forbidden in (
        "send_text",
        "send_json",
        "send_bytes",
        "websocket.send",
        "live_conversation_delivery_service",
        "live_conversation_reconnect_service",
        "gathering_conversation_service",
        "gathering_conversations",
    ):
        assert forbidden not in source, forbidden

    code = _executable_source(SOCKET_SOURCE_PATH).lower()
    for forbidden in (
        "cursor",
        "message_sequence",
        "message_id",
        "conversation_projection",
    ):
        assert forbidden not in code, forbidden

    assert "a connection registry, not a subscription registry" in source
    assert (
        "catch_up" in socket_service.run_conversation_socket.__code__.co_varnames
    )
    assert '"catch_up_performed_here": False' in source
    # And the flag that would be untrue is gone rather than defended.
    assert '"reconnect_catch_up"' not in source


def test_a_catch_up_handler_that_fails_leaves_the_socket_established(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A gap that could not be filled is not a transport event."""
    _stub_live_state(monkeypatch, _gathering_per_classroom({}))

    failed = asyncio.Event()

    async def _explode(*, connection: Any, subject: Any) -> bool:
        failed.set()
        raise RuntimeError("the handler failed")

    async def scenario() -> tuple[int, Any, _FakeTransport]:
        registry = socket_service.ConversationSocketRegistry()
        transport = _FakeTransport()
        task = await _hold_socket(
            registry,
            transport,
            subject_id=LEARNER_A_ID,
            catch_up=_explode,
        )
        await asyncio.wait_for(failed.wait(), timeout=30)
        held = registry.active_connection_count()
        await transport.close()
        outcome = await asyncio.wait_for(task, timeout=5)
        return held, outcome, transport

    held, outcome, transport = _run(scenario())

    assert held == 1
    assert outcome.established is True
    assert outcome.termination_reason_code == (
        socket_service.TERMINATION_CLIENT_DISCONNECT
    )
    assert transport.received == []


def test_a_refused_handshake_never_reaches_a_catch_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Nothing is filled for a socket that was never established."""
    _stub_live_state(
        monkeypatch,
        lambda _call: _LiveProjection(state="scheduled", gathering_id=None),
    )
    offered: list[Any] = []

    async def _record(*, connection: Any, subject: Any) -> bool:
        offered.append(connection)
        return False

    transport = _FakeTransport()
    registry = socket_service.ConversationSocketRegistry()
    outcome = _run(
        socket_service.run_conversation_socket(
            transport,
            classroom_id=CLASSROOM_ID,
            subject={"id": LEARNER_A_ID, "role": "learner"},
            registry=registry,
            supervision_interval_seconds=3600.0,
            catch_up=_record,
        )
    )

    assert outcome.established is False
    assert outcome.refusal_reason_code == (
        socket_service.REFUSAL_NO_LIVE_LESSON_FOR_SUBJECT
    )
    assert offered == []
    assert transport.accepted is False
    assert registry.active_connection_count() == 0


def test_the_route_wires_the_catch_up_and_adds_nothing_else() -> None:
    source = ROUTE_SOURCE_PATH.read_text()

    assert "intake=live_conversation_intake_service.take_in_message_intent," in source
    assert "catch_up=partial(" in source
    assert "live_conversation_reconnect_service.catch_up_established_connection" in source
    assert "websocket.query_params.get(" in source
    assert "read_catch_up_cursor(" in source

    # One route, and it is the one already classified.
    assert source.count("LIVE_CONVERSATION_SOCKET_ROUTE_TEMPLATE") == 1
    for forbidden in ("@router", "APIRouter", "add_api_route", "add_websocket_route"):
        assert forbidden not in source, forbidden

    registry_source = CAPABILITY_REGISTRY_PATH.read_text()
    assert registry_source.count("/classrooms/{classroom_id}/live/conversation") == 1


def test_the_acceptance_point_and_the_fan_out_are_unchanged_in_kind() -> None:
    acceptance = ACCEPTANCE_SOURCE_PATH.read_text()
    for forbidden in (
        "live_conversation_socket_service",
        "live_conversation_delivery_service",
        "live_conversation_reconnect_service",
        "websocket",
    ):
        assert forbidden not in acceptance, forbidden

    # Scanned over the code that acts, with the observability event excluded:
    # its `reconnect_catch_up: False` flag records that fan-out fills no gap,
    # and asserting over it would read that record as the act.
    delivery_code = "\n".join(
        ast.unparse(node).lower()
        for node in ast.parse(_executable_source(DELIVERY_SOURCE_PATH)).body
        if not (
            isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name == "_emit_delivery_event"
        )
    )
    for forbidden in ("reconnect", "catch_up", "backfill", "gap_fill", "cursor"):
        assert forbidden not in delivery_code, forbidden
    # The one seam it gained is a visibility change on the send it already had.
    assert "async def deliver_frame_to_connection(" in DELIVERY_SOURCE_PATH.read_text()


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
async def test_the_subject_comes_back_to_everything_ordered_while_it_was_away(
    isolated_database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The acceptance property, end to end over the real acceptance point.

    A learner holds a socket and receives the first two messages. The socket
    drops. Two more are accepted while it is away. The socket comes back —
    displacing nothing, since the old one is gone — states the position it had
    reached, and is filled from the canonical order: exactly the two it missed,
    in order, with nothing missing under them and nothing duplicated.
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
        before = _FakeTransport()
        first_task = await _hold_socket(
            registry,
            before,
            subject_id=learner_id,
            classroom_id=CLASSROOM_ID,
        )

        with _pinned_pools(monkeypatch, conn):
            for body in ("Ett.", "Två."):
                await delivery_service.accept_and_deliver_message(
                    gathering_id=fixture.gathering_id,
                    subject_id=fixture.teacher_id,
                    payload=schemas.GatheringConversationAcceptMessageRequest(
                        message_body=body
                    ),
                    broadcast_window=OPEN_BROADCAST_WINDOW,
                    registry=registry,
                )
            await conn.commit()

            # The socket drops. Nothing reaches it from here on.
            await before.close()
            first_outcome = await asyncio.wait_for(first_task, timeout=5)
            assert registry.active_connection_count() == 0

            for body in ("Tre.", "Fyra."):
                await delivery_service.accept_and_deliver_message(
                    gathering_id=fixture.gathering_id,
                    subject_id=fixture.teacher_id,
                    payload=schemas.GatheringConversationAcceptMessageRequest(
                        message_body=body
                    ),
                    broadcast_window=OPEN_BROADCAST_WINDOW,
                    registry=registry,
                )
            await conn.commit()

            # And it comes back, stating where it had got to.
            after = _FakeTransport()
            catch_up = _RecordedCatchUp(cursor=max(before.delivered_sequences))
            second_task = await _hold_socket(
                registry,
                after,
                subject_id=learner_id,
                classroom_id=CLASSROOM_ID,
                catch_up=catch_up,
            )
            await catch_up.wait()

            held = registry.active_connection_count()
            projection = await gathering_conversation_service.read_conversation_for_subject(
                gathering_id=fixture.gathering_id,
                subject_id=learner_id,
            )
        await _release(second_task)
    finally:
        await conn.close()

    # What it held before the drop, and what it was given on return.
    assert before.delivered_sequences == [1, 2]
    assert after.delivered_sequences == [3, 4]
    assert [frame["message"]["message_body"] for frame in after.received] == [
        "Tre.",
        "Fyra.",
    ]

    # Everything the subject saw, in one relative order, with no hole and no
    # position twice.
    observed = before.delivered_sequences + after.delivered_sequences
    assert observed == sorted(observed)
    assert observed == [1, 2, 3, 4]
    assert len(set(before.delivered_message_ids + after.delivered_message_ids)) == 4

    # The canonical order is exactly what the subject ended up observing.
    assert [message.message_sequence for message in projection.messages] == [1, 2, 3, 4]

    # One socket, not two — and the drop was the client's, not a displacement.
    assert held == 1
    assert first_outcome.termination_reason_code == (
        socket_service.TERMINATION_CLIENT_DISCONNECT
    )


@pytest.mark.anyio("asyncio")
async def test_the_gap_is_filled_from_the_substrate_by_a_process_that_held_nothing(
    isolated_database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cross-machine safe: the gap is DB-borne, not remembered.

    The returning socket is registered in a **fresh** registry that never saw
    the earlier messages and never held the earlier socket — the shape a
    reconnect to another serving process has. The catch-up still fills the gap,
    because it reads the canonical order rather than anything a process kept.
    """
    fixture = _seed_shared_gathering(isolated_database, classroom_count=1)
    learner_id = fixture.learner_ids[0]
    _stub_live_state(
        monkeypatch,
        _gathering_per_classroom({CLASSROOM_ID: fixture.gathering_id}),
    )

    conn = await _open(isolated_database)
    try:
        accepting_registry = socket_service.ConversationSocketRegistry()
        with _pinned_pools(monkeypatch, conn):
            for body in ("Ett.", "Två.", "Tre."):
                await delivery_service.accept_and_deliver_message(
                    gathering_id=fixture.gathering_id,
                    subject_id=fixture.teacher_id,
                    payload=schemas.GatheringConversationAcceptMessageRequest(
                        message_body=body
                    ),
                    broadcast_window=OPEN_BROADCAST_WINDOW,
                    registry=accepting_registry,
                )
            await conn.commit()

            other_process_registry = socket_service.ConversationSocketRegistry()
            transport = _FakeTransport()
            catch_up = _RecordedCatchUp(cursor=1)
            task = await _hold_socket(
                other_process_registry,
                transport,
                subject_id=learner_id,
                classroom_id=CLASSROOM_ID,
                catch_up=catch_up,
            )
            await catch_up.wait()
        await _release(task)
    finally:
        await conn.close()

    # Nothing was delivered live to this socket — it did not exist yet — and
    # the accepting registry held nothing at all.
    assert accepting_registry.active_connection_count() == 0
    assert transport.delivered_sequences == [2, 3]
    assert [frame["message"]["message_body"] for frame in transport.received] == [
        "Två.",
        "Tre.",
    ]


@pytest.mark.anyio("asyncio")
async def test_a_subject_who_lost_eligibility_while_away_is_filled_with_nothing(
    isolated_database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """CPWM v3 §7 `J08` — eligibility is re-resolved, freshly, on return.

    Audience Resolution stops naming the subject eligible while its socket is
    away. The read authority refuses at the moment of the catch-up, so the
    returning socket is filled with nothing at all — not a partial answer, not
    a cached one.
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
        with _pinned_pools(monkeypatch, conn):
            for body in ("Ett.", "Två."):
                await delivery_service.accept_and_deliver_message(
                    gathering_id=fixture.gathering_id,
                    subject_id=fixture.teacher_id,
                    payload=schemas.GatheringConversationAcceptMessageRequest(
                        message_body=body
                    ),
                    broadcast_window=OPEN_BROADCAST_WINDOW,
                    registry=registry,
                )
            # The authority stops naming this subject eligible: its current
            # resolution no longer carries them at all.
            await conn.execute(
                "delete from app.gathering_audience_resolution_learners "
                " where learner_subject_id = %s::uuid",
                (learner_id,),
            )
            await conn.commit()

            transport = _FakeTransport()
            catch_up = _RecordedCatchUp(cursor=0)
            task = await _hold_socket(
                registry,
                transport,
                subject_id=learner_id,
                classroom_id=CLASSROOM_ID,
                catch_up=catch_up,
            )
            outcome = await catch_up.wait()
            held = registry.active_connection_count()
        await _release(task)
    finally:
        await conn.close()

    assert transport.received == []
    assert transport.send_calls == 0
    assert outcome.result == reconnect_service.CATCH_UP_RESULT_REFUSED
    assert outcome.reason_code == gathering_conversation_service.REASON_NOT_ELIGIBLE
    assert outcome.delivered == 0
    # One socket, and the refusal was the read authority's — the socket the
    # live-state authority admitted is not closed, released, or doubled here.
    assert held == 1


@pytest.mark.anyio("asyncio")
async def test_the_catch_up_reads_the_subjects_own_visible_subsequence(
    isolated_database, monkeypatch: pytest.MonkeyPatch
) -> None:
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
        with _pinned_pools(monkeypatch, conn):
            for body in ("Ett.", "Två."):
                await delivery_service.accept_and_deliver_message(
                    gathering_id=fixture.gathering_id,
                    subject_id=fixture.teacher_id,
                    payload=schemas.GatheringConversationAcceptMessageRequest(
                        message_body=body
                    ),
                    broadcast_window=OPEN_BROADCAST_WINDOW,
                    registry=registry,
                )
            await conn.execute(
                "update app.gathering_conversation_messages as message "
                "   set visibility_state = 'hidden' "
                "  from app.gathering_conversations as conversation "
                " where conversation.id = message.conversation_id "
                "   and conversation.gathering_id = %s::uuid "
                "   and message.message_sequence = 1",
                (fixture.gathering_id,),
            )
            await conn.commit()

            learner_transport = _FakeTransport()
            teacher_transport = _FakeTransport()
            learner_catch_up = _RecordedCatchUp(cursor=0)
            teacher_catch_up = _RecordedCatchUp(cursor=0)
            tasks = [
                await _hold_socket(
                    registry,
                    learner_transport,
                    subject_id=learner_id,
                    classroom_id=CLASSROOM_ID,
                    catch_up=learner_catch_up,
                ),
                await _hold_socket(
                    registry,
                    teacher_transport,
                    subject_id=fixture.teacher_id,
                    classroom_id=OTHER_CLASSROOM_ID,
                    role="teacher",
                    catch_up=teacher_catch_up,
                ),
            ]
            await learner_catch_up.wait()
            await teacher_catch_up.wait()
        await _release(*tasks)
    finally:
        await conn.close()

    # The learner is filled with their own order-preserving subsequence: the
    # hidden message is not in it, and its absence leaves the rest in order.
    assert learner_transport.delivered_sequences == [2]
    # The teacher who owns the Gathering is filled with theirs.
    assert teacher_transport.delivered_sequences == [1, 2]
    assert {
        frame["message"]["visibility_state"] for frame in teacher_transport.received
    } == {"hidden", "accepted"}
