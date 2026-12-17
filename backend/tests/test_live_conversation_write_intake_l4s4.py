
from __future__ import annotations

import ast
import asyncio
from collections.abc import Iterable
from functools import partial
import json
from pathlib import Path
from typing import Any

import psycopg
import pytest
from psycopg.rows import dict_row

from app.capability_route_registry import (
    WEBSOCKET_ROUTE_METHOD,
    iter_websocket_capability_route_classifications,
    lookup_websocket_capability_route_classification,
)
from app.schemas import gathering_conversations as schemas
from app.services import gathering_conversation_service
from app.services import live_conversation_delivery_service as delivery_service
from app.services import live_conversation_intake_service as intake_service
from app.services import live_conversation_socket_service as socket_service

from tests.test_gathering_conversation_identity_l4s1 import (  # noqa: E402
    _isolated_gathering_conversation_database,
    _pinned_pools,
    _seed_shared_gathering,
    _seed_subject,
)


CLASSROOM_ID = "12ad1506-7f24-59d0-a9bc-c2bb4af25d63"
OTHER_CLASSROOM_ID = "514c82c0-501d-5756-a772-e5bd53151248"
GATHERING_ID = "1ea176bd-8413-5307-a654-dad27cf25525"
OTHER_GATHERING_ID = "3b14dfad-2c48-5f1e-baa9-a61dbf642c6b"

SUBJECT_ID = "b331f392-8c7b-54c8-9f5e-22fe335c9cc3"
OTHER_SUBJECT_ID = "5fd2bdd6-e10e-5cee-8fac-3f4d43b8f9cd"

ROOT_DIR = Path(__file__).resolve().parents[2]
INTAKE_SOURCE_PATH = (
    ROOT_DIR / "backend" / "app" / "services" / "live_conversation_intake_service.py"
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
CLASSROOM_ROUTES_SOURCE_PATH = ROOT_DIR / "backend" / "app" / "routes" / "classrooms.py"
CLASSROOM_CONVERSATION_SOURCE_PATH = (
    ROOT_DIR / "backend" / "app" / "services" / "classroom_conversation_service.py"
)
LIVEKIT_TOKEN_SOURCE_PATH = (
    ROOT_DIR / "backend" / "app" / "services" / "classroom_provider_token_service.py"
)
CAPABILITY_REGISTRY_PATH = ROOT_DIR / "backend" / "app" / "capability_route_registry.py"

CONVERSATION_SOCKET_PATH_TEMPLATE = "/classrooms/{classroom_id}/live/conversation"


@pytest.fixture(autouse=True)
def _test_session_scope() -> Iterable[str]:
    yield "live-conversation-write-intake"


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
    """A websocket double: accept/receive/close, plus the outbound half.

    Inbound frames are pushed in, so an intent can be sent over a socket that is
    already held. Outbound frames are recorded, so what the socket answered —
    and, for a refused intent, that it answered nothing — is observable.
    """

    def __init__(self) -> None:
        self.accepted = False
        self.close_calls: list[int] = []
        self.received: list[dict[str, Any]] = []
        self.send_calls = 0
        self._inbound: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._closed = asyncio.Event()
        self._idle = asyncio.Event()
        self._idle.set()

    async def accept(self) -> None:
        self.accepted = True

    async def receive(self) -> dict[str, Any]:
        if self._inbound.empty():
            self._idle.set()
            done, pending = await asyncio.wait(
                (
                    asyncio.ensure_future(self._inbound.get()),
                    asyncio.ensure_future(self._closed.wait()),
                ),
                return_when=asyncio.FIRST_COMPLETED,
            )
            for task in pending:
                task.cancel()
            for task in done:
                result = task.result()
                if isinstance(result, dict):
                    self._idle.clear()
                    return result
            return {"type": "websocket.disconnect", "code": 1006}
        self._idle.clear()
        return self._inbound.get_nowait()

    async def close(self, code: int = 1000) -> None:
        self.close_calls.append(code)
        self._closed.set()

    async def send_json(self, data: dict[str, Any]) -> None:
        self.send_calls += 1
        self.received.append(data)

    def push(self, frame: dict[str, Any]) -> None:
        self._idle.clear()
        self._inbound.put_nowait(frame)

    async def wait_until_idle(self) -> None:
        """Wait until every pushed frame has been consumed and handled."""
        await self._idle.wait()

    @property
    def delivered_sequences(self) -> list[int]:
        return [frame["message"]["message_sequence"] for frame in self.received]


def _intent_frame(
    message_body: Any = "Hej allihop.",
    **extra: Any,
) -> dict[str, Any]:
    """One intent, as the client puts it on the wire."""
    payload: dict[str, Any] = {
        "type": intake_service.CONVERSATION_INTAKE_FRAME_TYPE,
        "message_body": message_body,
    }
    payload.update(extra)
    return {"type": "websocket.receive", "text": json.dumps(payload)}


def _stub_live_state(monkeypatch: pytest.MonkeyPatch, resolver: Any) -> list[dict]:
    calls: list[dict[str, Any]] = []

    class _StubLiveProjectionService:
        @staticmethod
        async def read_live_state_for_subject(
            classroom_id: str,
            *,
            user_id: str,
            subject_role: str | None = None,
        ) -> Any:
            call = {
                "classroom_id": classroom_id,
                "user_id": user_id,
                "subject_role": subject_role,
            }
            calls.append(call)
            return resolver(call)

    import app.services as services_package

    monkeypatch.setattr(
        services_package,
        "classroom_live_projection_service",
        _StubLiveProjectionService,
        raising=False,
    )
    return calls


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
    intake: Any = None,
) -> asyncio.Task[Any]:
    task = asyncio.ensure_future(
        socket_service.run_conversation_socket(
            transport,
            classroom_id=classroom_id,
            subject={"id": subject_id, "role": role},
            registry=registry,
            supervision_interval_seconds=3600.0,
            intake=intake,
        )
    )
    await transport.wait_until_idle()
    await asyncio.sleep(0)
    return task


def _connection(
    transport: _FakeTransport,
    *,
    subject_id: str = SUBJECT_ID,
    gathering_id: str = GATHERING_ID,
    classroom_id: str = CLASSROOM_ID,
) -> socket_service.ConversationSocketConnection:
    return socket_service.ConversationSocketConnection(
        identity=socket_service.ConversationSocketIdentity(
            gathering_id=gathering_id,
            subject_id=subject_id,
        ),
        classroom_id=classroom_id,
        transport=transport,
    )


async def _release(*tasks: asyncio.Task[Any]) -> None:
    for task in tasks:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


def _executable_source(path: Path) -> str:
    """The module's code, with its docstrings removed.

    A boundary this slice *states* — "bypasses no moderation", "answers nothing
    on the wire" — must not read as the boundary being crossed. Those
    assertions are made against what the module executes, and the prose is
    asserted separately, positively, for saying what it should.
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
    """The code that *acts*, with the observability event excluded.

    That event names the acts this slice does not perform only to record, as
    data, that none of them happened. Its flags are asserted on their own.
    """
    stripped = ast.parse(_executable_source(path))
    stripped.body = [
        node
        for node in stripped.body
        if not (
            isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name == "_emit_intake_event"
        )
    ]
    return ast.unparse(stripped)


def _intake_event_flags() -> dict[str, bool]:
    """The observability flags the intake event carries, read off the source."""
    emitter = next(
        node
        for node in ast.parse(INTAKE_SOURCE_PATH.read_text()).body
        if isinstance(node, ast.FunctionDef) and node.name == "_emit_intake_event"
    )
    return {
        key.value: node.value
        for dictionary in ast.walk(emitter)
        if isinstance(dictionary, ast.Dict)
        for key, node in zip(dictionary.keys, dictionary.values)
        if isinstance(key, ast.Constant)
        and isinstance(node, ast.Constant)
        and isinstance(node.value, bool)
    }


# --- What is read off the wire, and what is not -----------------------------


@pytest.mark.parametrize(
    "frame",
    [
        {"type": "websocket.disconnect", "code": 1000},
        {"type": "websocket.receive", "bytes": b"\x00\x01"},
        {"type": "websocket.receive", "text": "not json"},
        {"type": "websocket.receive", "text": "[1, 2, 3]"},
        {"type": "websocket.receive", "text": '{"message_body": "no type"}'},
        {
            "type": "websocket.receive",
            "text": '{"type": "gathering_conversation.message_delivered"}',
        },
    ],
)
def test_a_frame_that_is_not_intent_is_read_as_nothing(frame: dict[str, Any]) -> None:
    """Everything that does not declare itself intent is still interpreted as
    nothing at all, exactly as it was before intake existed."""
    assert intake_service.read_message_intent(frame) is None


def test_an_intent_carries_a_body_and_nothing_else_is_read() -> None:
    intent = intake_service.read_message_intent(
        _intent_frame(
            "Hej allihop.",
            message_id="client-invented",
            message_sequence=999,
            created_at="1999-01-01T00:00:00Z",
            author_subject_id=OTHER_SUBJECT_ID,
            gathering_id=OTHER_GATHERING_ID,
            visibility_state="accepted",
        )
    )

    assert intent is not None
    assert intent.message_body == "Hej allihop."
    # The intent dataclass has exactly one field: there is nowhere for a
    # client-supplied position or identity to live, even in memory.
    assert [
        field
        for field in intake_service.ConversationMessageIntent.__dataclass_fields__
    ] == ["message_body"]


def test_the_reader_reads_only_the_type_and_the_body() -> None:
    """Asserted structurally, so a future field cannot be read in quietly."""
    tree = ast.parse(_executable_source(INTAKE_SOURCE_PATH))
    reader = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "read_message_intent"
    )
    literals = {
        node.value
        for node in ast.walk(reader)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    }

    # The frame's own envelope, the text half of it, and nothing named after a
    # conversation field. The body's field name is the module constant.
    assert literals <= {"type", "websocket.receive", "text", ""}
    subscripts = {
        ast.unparse(node)
        for node in ast.walk(reader)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "get"
    }
    assert subscripts == {
        "frame.get('type')",
        "frame.get('text')",
        "decoded.get('type')",
        "decoded.get(CONVERSATION_INTAKE_BODY_FIELD)",
    }


# --- The socket hands the frame over and interprets none of it --------------


def test_the_hold_loop_offers_frames_and_interprets_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_live_state(monkeypatch, _gathering_per_classroom({}))
    seen: list[dict[str, Any]] = []

    async def recording_intake(*, connection: Any, subject: Any, frame: Any) -> bool:
        seen.append({"frame": frame, "subject": subject, "connection": connection})
        return frame.get("text") == "taken"

    async def scenario() -> socket_service.ConversationSocketOutcome:
        registry = socket_service.ConversationSocketRegistry()
        transport = _FakeTransport()
        task = await _hold_socket(
            registry,
            transport,
            subject_id=SUBJECT_ID,
            intake=recording_intake,
        )
        transport.push({"type": "websocket.receive", "text": "taken"})
        transport.push({"type": "websocket.receive", "text": "not taken"})
        await transport.wait_until_idle()
        transport.push({"type": "websocket.disconnect", "code": 1000})
        return await task

    outcome = _run(scenario())

    # Both frames were offered; only the one no handler took was discarded.
    assert [frame["frame"].get("text") for frame in seen] == ["taken", "not taken"]
    assert outcome.discarded_inbound_frames == 1
    assert seen[0]["subject"] == {"id": SUBJECT_ID, "role": "learner"}
    assert seen[0]["connection"].identity.subject_id == SUBJECT_ID


def test_without_an_intake_handler_the_socket_behaves_exactly_as_before(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_live_state(monkeypatch, _gathering_per_classroom({}))

    async def scenario() -> socket_service.ConversationSocketOutcome:
        registry = socket_service.ConversationSocketRegistry()
        transport = _FakeTransport()
        task = await _hold_socket(registry, transport, subject_id=SUBJECT_ID)
        transport.push(_intent_frame("Hej."))
        await transport.wait_until_idle()
        transport.push({"type": "websocket.disconnect", "code": 1000})
        return await task

    outcome = _run(scenario())

    assert outcome.discarded_inbound_frames == 1


# --- The author, the Gathering, and the window ------------------------------


def test_the_intent_is_authored_as_the_held_subject_into_the_held_gathering(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The socket names the author and the Gathering; the frame cannot."""
    _stub_live_state(monkeypatch, _gathering_per_classroom({}))
    calls: list[dict[str, Any]] = []

    async def recording_accept(**kwargs: Any) -> Any:
        calls.append(kwargs)
        raise gathering_conversation_service.GatheringConversationForbiddenError(
            gathering_conversation_service.REASON_NOT_ELIGIBLE
        )

    monkeypatch.setattr(
        delivery_service,
        "accept_and_deliver_message",
        recording_accept,
    )

    async def scenario() -> None:
        transport = _FakeTransport()
        connection = _connection(transport)
        taken = await intake_service.take_in_message_intent(
            connection=connection,
            subject={"id": SUBJECT_ID, "role": "learner"},
            frame=_intent_frame(
                "  Hej allihop.  ",
                message_sequence=999,
                message_id="client-invented",
                author_subject_id=OTHER_SUBJECT_ID,
                gathering_id=OTHER_GATHERING_ID,
            ),
        )
        assert taken is True

    _run(scenario())

    assert len(calls) == 1
    accepted = calls[0]
    assert accepted["gathering_id"] == GATHERING_ID
    assert accepted["subject_id"] == SUBJECT_ID
    # The DTO the acceptance point defines, carrying the body and nothing else.
    assert isinstance(
        accepted["payload"], schemas.GatheringConversationAcceptMessageRequest
    )
    assert accepted["payload"].message_body == "Hej allihop."
    assert set(accepted["payload"].model_dump()) == {"message_body"}


def test_the_window_is_consumed_from_the_live_state_authority(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _stub_live_state(monkeypatch, _gathering_per_classroom({}))

    window = _run(
        intake_service.resolve_broadcast_window(
            classroom_id=CLASSROOM_ID,
            subject={"id": SUBJECT_ID, "role": "learner"},
            gathering_id=GATHERING_ID,
        )
    )

    assert window.is_open is True
    assert "classroom_live_broadcast_authority" in window.authority_source
    assert calls == [
        {
            "classroom_id": CLASSROOM_ID,
            "user_id": SUBJECT_ID,
            "subject_role": "learner",
        }
    ]


@pytest.mark.parametrize(
    "resolver",
    [
        pytest.param(
            lambda _call: _LiveProjection(state="ended", gathering_id=GATHERING_ID),
            id="lesson_not_live",
        ),
        pytest.param(lambda _call: None, id="classroom_access_denied"),
        pytest.param(
            lambda _call: _LiveProjection(state="live", gathering_id=OTHER_GATHERING_ID),
            id="another_lesson_is_the_live_one",
        ),
    ],
)
def test_the_window_fails_closed_on_every_answer_that_is_not_yes(
    monkeypatch: pytest.MonkeyPatch, resolver: Any
) -> None:
    _stub_live_state(monkeypatch, resolver)

    window = _run(
        intake_service.resolve_broadcast_window(
            classroom_id=CLASSROOM_ID,
            subject={"id": SUBJECT_ID, "role": "learner"},
            gathering_id=GATHERING_ID,
        )
    )

    assert window.is_open is False
    assert window.authority_source


def test_an_authority_that_cannot_answer_authors_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def raising(_call: dict[str, Any]) -> Any:
        raise RuntimeError("authority unavailable")

    _stub_live_state(monkeypatch, raising)

    window = _run(
        intake_service.resolve_broadcast_window(
            classroom_id=CLASSROOM_ID,
            subject={"id": SUBJECT_ID, "role": "learner"},
            gathering_id=GATHERING_ID,
        )
    )

    assert window.is_open is False


# --- A refused intent leaves nothing, and ends nothing ----------------------


def test_a_refused_intent_produces_no_frame_and_holds_the_socket_open(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_live_state(monkeypatch, _gathering_per_classroom({}))

    async def refusing_accept(**_kwargs: Any) -> Any:
        raise gathering_conversation_service.GatheringConversationForbiddenError(
            gathering_conversation_service.REASON_AUTHORING_WINDOW_CLOSED
        )

    monkeypatch.setattr(
        delivery_service, "accept_and_deliver_message", refusing_accept
    )

    async def scenario() -> tuple[Any, _FakeTransport, Any]:
        registry = socket_service.ConversationSocketRegistry()
        transport = _FakeTransport()
        task = await _hold_socket(
            registry,
            transport,
            subject_id=SUBJECT_ID,
            intake=intake_service.take_in_message_intent,
        )
        transport.push(_intent_frame("Utanför sändningen"))
        await transport.wait_until_idle()
        held = registry.lookup(
            socket_service.ConversationSocketIdentity(
                gathering_id=GATHERING_ID,
                subject_id=SUBJECT_ID,
            )
        )
        still_held = held is not None and not held.closed
        transport.push({"type": "websocket.disconnect", "code": 1000})
        outcome = await task
        return outcome, transport, still_held

    outcome, transport, still_held = _run(scenario())

    # Refused: nothing on the wire, in either direction. No delivery frame,
    # and no acknowledgement or refusal frame either — there is no such form.
    assert transport.send_calls == 0
    assert transport.received == []
    # The socket was still held while the refusal happened, and it ended only
    # when the client disconnected. An authoring refusal is not a transport
    # event.
    assert still_held is True
    assert outcome.termination_reason_code == (
        socket_service.TERMINATION_CLIENT_DISCONNECT
    )
    # The frame was intake, so it is not counted as an uninterpreted frame.
    assert outcome.discarded_inbound_frames == 0


def test_a_malformed_intent_is_refused_and_reaches_no_acceptance(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An empty, oversized, or non-textual body never reaches acceptance."""
    _stub_live_state(monkeypatch, _gathering_per_classroom({}))
    reached: list[Any] = []

    async def recording_accept(**kwargs: Any) -> Any:
        reached.append(kwargs)
        raise AssertionError("a malformed intent must not reach acceptance")

    monkeypatch.setattr(
        delivery_service, "accept_and_deliver_message", recording_accept
    )

    async def scenario() -> list[intake_service.ConversationIntakeOutcome]:
        transport = _FakeTransport()
        connection = _connection(transport)
        outcomes = []
        for body in ("", "   ", None, 17, "x" * 4001):
            intent = intake_service.read_message_intent(_intent_frame(body))
            assert intent is not None
            outcomes.append(
                await intake_service.accept_message_intent(
                    connection=connection,
                    subject={"id": SUBJECT_ID, "role": "learner"},
                    intent=intent,
                )
            )
        return outcomes

    outcomes = _run(scenario())

    assert reached == []
    for outcome in outcomes:
        assert outcome.result == intake_service.INTAKE_RESULT_REFUSED
        assert outcome.reason_code == intake_service.REASON_INTENT_NOT_WELL_FORMED
        assert outcome.message_id is None
        assert outcome.message_sequence is None


def test_acceptance_that_cannot_be_reached_authors_nothing_and_never_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_live_state(monkeypatch, _gathering_per_classroom({}))

    async def exploding_accept(**_kwargs: Any) -> Any:
        raise RuntimeError("acceptance unavailable")

    monkeypatch.setattr(
        delivery_service, "accept_and_deliver_message", exploding_accept
    )

    async def scenario() -> tuple[bool, Any]:
        transport = _FakeTransport()
        connection = _connection(transport)
        taken = await intake_service.take_in_message_intent(
            connection=connection,
            subject={"id": SUBJECT_ID, "role": "learner"},
            frame=_intent_frame("Hej."),
        )
        return taken, transport

    taken, transport = _run(scenario())

    assert taken is True
    assert transport.send_calls == 0


# --- Boundaries, asserted on the sources ------------------------------------


def test_intake_answers_nothing_on_the_wire() -> None:
    code = _acting_source(INTAKE_SOURCE_PATH).lower()

    for forbidden in (
        "send_json",
        "send_text",
        "send_bytes",
        "websocket.send",
        "acknowledg",
        "receipt",
        "ack_frame",
        "message_ack",
    ):
        assert forbidden not in code, forbidden

    # The one frame type this slice names is the inbound one it reads.
    frame_types = [
        node.value
        for node in ast.walk(ast.parse(INTAKE_SOURCE_PATH.read_text()))
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and node.value.startswith("gathering_conversation.")
    ]
    assert frame_types == ["gathering_conversation.message_intent"]


def test_intake_assigns_no_order_and_creates_no_eligibility() -> None:
    code = _acting_source(INTAKE_SOURCE_PATH).lower()

    for forbidden in (
        "sort(",
        "sorted(",
        "position",
        "next_sequence",
        "eligib",
        "audience_resolution",
        "insert into",
        "append_message",
    ):
        assert forbidden not in code, forbidden

    # `message_sequence` appears only as evidence read off what acceptance
    # already assigned — never assigned, computed, or compared here.
    tree = ast.parse(INTAKE_SOURCE_PATH.read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            assert "message_sequence" not in ast.unparse(node.targets[0])


def test_intake_reconnects_nothing_renders_nothing_and_moderates_nothing() -> None:
    code = _acting_source(INTAKE_SOURCE_PATH).lower()

    for forbidden in (
        "reconnect",
        "catch_up",
        "backfill",
        "gap_fill",
        "since_sequence",
        "last_seen",
        "retry",
        "hide_message",
        "redact",
        "restore_message",
        "moderate",
        "widget",
        "render",
        "composer",
        "presence",
        "typing_signal",
        "is_typing",
        "typing_indicator",
    ):
        assert forbidden not in code, forbidden


def test_intake_presumes_no_backplane_and_activates_no_production_reach() -> None:
    code = _acting_source(INTAKE_SOURCE_PATH).lower()

    for forbidden in (
        "backplane",
        "redis",
        "pubsub",
        "pub_sub",
        "nats",
        "kafka",
        "cross_process",
        "fanout_bus",
        "cluster",
        "feature_flag",
        "environment",
        "production",
    ):
        assert forbidden not in code, forbidden

    # The note is carried in the module, not left to be remembered.
    prose = INTAKE_SOURCE_PATH.read_text()
    assert "R9 `F2`" in prose
    assert "Production activation of socket" in prose
    assert "requires the `F2` topology decision first" in prose

    # And recorded as data on every intake event.
    flags = _intake_event_flags()
    for flag in (
        "cross_process_delivery",
        "backplane_topology_selected",
        "production_reach_activated",
        "socket_assigned_order",
        "socket_granted_eligibility",
        "socket_carries_authority",
        "moderation_bypassed",
        "client_supplied_ordering_read",
        "client_supplied_identity_read",
        "optimistic_state_is_truth",
        "http_intake_path_retired",
        "authoring_right_added_or_removed",
        "media_grant_touched",
        "acknowledgement_frame_sent",
        "wire_authority_defined",
        "eligibility_created",
        "reconnect_catch_up",
        "register_surface",
        "composer_surface",
        "moderation_transition",
        "message_body_logged",
    ):
        assert flags[flag] is False, flag


def test_intake_adds_no_route_and_the_socket_route_stays_the_only_one() -> None:
    code = _acting_source(INTAKE_SOURCE_PATH).lower()

    for forbidden in ("apirouter", "@router", "add_api_route", "add_websocket_route"):
        assert forbidden not in code, forbidden

    registry_source = CAPABILITY_REGISTRY_PATH.read_text()
    assert registry_source.count(CONVERSATION_SOCKET_PATH_TEMPLATE) == 1
    assert len(iter_websocket_capability_route_classifications()) == 1


def test_the_socket_record_carries_the_write_and_stays_behind_the_beta_cohort() -> None:
    """The registry record says what the surface now does, and stays gated.

    The mutation posture is expressed in the risk categories, never in the
    method token — the verb-keyed mutation invariant reads that token, and it
    must keep meaning "websocket surface".
    """
    record = lookup_websocket_capability_route_classification(
        CONVERSATION_SOCKET_PATH_TEMPLATE
    )
    assert record is not None
    decisions = dict(record.runtime_posture_decisions)

    assert record.method == WEBSOCKET_ROUTE_METHOD
    assert "write_capable" in record.risk_categories
    assert "gathering_conversation_authority" in record.authority_dependency
    # Still gated, and gated on the ground that actually applies: the whole
    # live-classroom redesign is behind the beta cohort, and a refused handshake
    # refuses the write with it.
    assert decisions["ios_external_beta_readonly"] == (
        "deny_beta_live_classroom_redesign"
    )
    assert decisions["untrusted"] == "deny_untrusted_segment"
    assert record.pre_body_hard_deny is True


def test_text_is_not_media_and_the_provider_grants_are_untouched() -> None:
    code = (
        _acting_source(INTAKE_SOURCE_PATH) + _executable_source(ROUTE_SOURCE_PATH)
    ).lower()

    for forbidden in (
        "can_publish",
        "can_subscribe",
        "livekit",
        "room_name",
        "provider_token",
        "vp.6",
        "media",
    ):
        assert forbidden not in code, forbidden

    grants = LIVEKIT_TOKEN_SOURCE_PATH.read_text()
    assert 'can_publish=mapped_context.role_claim == "host"' in grants
    assert "can_publish_data=False" in grants


def test_the_shipped_http_write_is_not_retired() -> None:
    """WS-intake amendment §2 — a path is *added*. The HTTP one stands."""
    routes = CLASSROOM_ROUTES_SOURCE_PATH.read_text()
    service = CLASSROOM_CONVERSATION_SOURCE_PATH.read_text()

    assert '@router.post(\n    "/{classroom_id}/conversation/messages",' in routes
    assert "async def classroom_post_conversation_message(" in routes
    assert "await classroom_conversation_service.post_message(" in routes
    assert "except classroom_conversation_service.ConversationForbiddenError" in routes
    assert "except classroom_conversation_service.ConversationNotFoundError" in routes
    assert "async def post_message(" in service

    reached = {
        alias.name
        for node in ast.walk(ast.parse(INTAKE_SOURCE_PATH.read_text()))
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for alias in node.names
    } | {
        node.module
        for node in ast.walk(ast.parse(INTAKE_SOURCE_PATH.read_text()))
        if isinstance(node, ast.ImportFrom) and node.module
    }
    for forbidden in (
        "classroom_conversation_service",
        "classroom_conversations",
        "classrooms",
    ):
        assert forbidden not in reached, forbidden


def test_the_acceptance_point_and_the_fan_out_are_unchanged_by_this_slice() -> None:
    acceptance = ACCEPTANCE_SOURCE_PATH.read_text()
    for forbidden in (
        "live_conversation_socket_service",
        "live_conversation_delivery_service",
        "live_conversation_intake_service",
        "websocket",
    ):
        assert forbidden not in acceptance, forbidden

    delivery = DELIVERY_SOURCE_PATH.read_text()
    assert "live_conversation_intake_service" not in delivery
    assert '"write_intake": False' in delivery

    socket = SOCKET_SOURCE_PATH.read_text()
    for forbidden in (
        "send_text",
        "send_json",
        "send_bytes",
        "websocket.send",
        "live_conversation_delivery_service",
        "live_conversation_intake_service",
        "gathering_conversation_service",
    ):
        assert forbidden not in socket, forbidden
    assert "a connection registry, not a subscription registry" in socket


def test_the_route_wires_the_caller_and_adds_nothing_else() -> None:
    source = ROUTE_SOURCE_PATH.read_text()

    assert "intake=live_conversation_intake_service.take_in_message_intent," in source
    # One route, and it is the one already classified.
    assert source.count("LIVE_CONVERSATION_SOCKET_ROUTE_TEMPLATE") == 1
    for forbidden in ("@router", "APIRouter", "add_api_route", "add_websocket_route"):
        assert forbidden not in source, forbidden


# --- The loop, end to end over the real substrate ---------------------------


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
async def test_intent_over_the_socket_is_accepted_and_fanned_out(
    isolated_database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The loop, closed: intent → acceptance → fan-out.

    One Gathering, two eligible Classrooms, a teacher and a learner holding
    sockets through different Classrooms. Each writes over their own socket, and
    both messages reach both sockets carrying the positions the backend assigned
    — including the author's own socket, under the same operation.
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
        intake = partial(intake_service.take_in_message_intent, registry=registry)
        teacher_transport = _FakeTransport()
        learner_transport = _FakeTransport()
        tasks = [
            await _hold_socket(
                registry,
                teacher_transport,
                subject_id=fixture.teacher_id,
                classroom_id=CLASSROOM_ID,
                role="teacher",
                intake=intake,
            ),
            await _hold_socket(
                registry,
                learner_transport,
                subject_id=learner_id,
                classroom_id=OTHER_CLASSROOM_ID,
                intake=intake,
            ),
        ]

        with _pinned_pools(monkeypatch, conn):
            teacher_transport.push(_intent_frame("Välkomna till lektionen."))
            await teacher_transport.wait_until_idle()
            learner_transport.push(_intent_frame("Tack!"))
            await learner_transport.wait_until_idle()
            await conn.commit()

        await _release(*tasks)

        rows = await (
            await conn.execute(
                "select m.message_sequence, m.author_subject_id, m.message_body, "
                "       m.visibility_state "
                "  from app.gathering_conversation_messages m "
                "  join app.gathering_conversations c "
                "    on c.id = m.conversation_id "
                " where c.gathering_id = %s::uuid "
                " order by m.message_sequence",
                (fixture.gathering_id,),
            )
        ).fetchall()
    finally:
        await conn.close()

    # Accepted into the one canonical order, positioned by the backend.
    assert [row["message_sequence"] for row in rows] == [1, 2]
    assert [str(row["author_subject_id"]) for row in rows] == [
        fixture.teacher_id,
        learner_id,
    ]
    assert [row["message_body"] for row in rows] == [
        "Välkomna till lektionen.",
        "Tack!",
    ]

    # Delivered to every socket held for the Gathering, across both eligible
    # Classrooms, including each author's own socket.
    for transport in (teacher_transport, learner_transport):
        assert transport.delivered_sequences == [1, 2]
        assert [frame["message"]["message_body"] for frame in transport.received] == [
            "Välkomna till lektionen.",
            "Tack!",
        ]
    assert teacher_transport.received == learner_transport.received


@pytest.mark.anyio("asyncio")
async def test_the_socket_assigns_no_position_a_client_names(
    isolated_database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """WS-intake §3 — ordering truth is backend-assigned at acceptance."""
    fixture = _seed_shared_gathering(isolated_database)
    learner_id = fixture.learner_ids[0]
    _stub_live_state(
        monkeypatch,
        _gathering_per_classroom({CLASSROOM_ID: fixture.gathering_id}),
    )

    conn = await _open(isolated_database)
    try:
        registry = socket_service.ConversationSocketRegistry()
        intake = partial(intake_service.take_in_message_intent, registry=registry)
        transport = _FakeTransport()
        task = await _hold_socket(
            registry,
            transport,
            subject_id=learner_id,
            intake=intake,
        )

        with _pinned_pools(monkeypatch, conn):
            transport.push(
                _intent_frame(
                    "Först!",
                    message_sequence=999,
                    message_id="11111111-2222-3333-4444-555555555555",
                    created_at="1999-01-01T00:00:00Z",
                )
            )
            await transport.wait_until_idle()
            await conn.commit()

        await _release(task)

        rows = await (
            await conn.execute(
                "select m.id as message_id, m.message_sequence, m.created_at "
                "  from app.gathering_conversation_messages m "
                "  join app.gathering_conversations c "
                "    on c.id = m.conversation_id "
                " where c.gathering_id = %s::uuid",
                (fixture.gathering_id,),
            )
        ).fetchall()
    finally:
        await conn.close()

    assert len(rows) == 1
    assert rows[0]["message_sequence"] == 1
    assert str(rows[0]["message_id"]) != "11111111-2222-3333-4444-555555555555"
    assert rows[0]["created_at"].year >= 2026
    assert transport.delivered_sequences == [1]


@pytest.mark.anyio("asyncio")
async def test_the_socket_grants_no_eligibility_the_subject_did_not_hold(
    isolated_database, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = _seed_shared_gathering(isolated_database)
    with psycopg.connect(isolated_database, autocommit=True) as seed_conn:
        outsider_id = _seed_subject(seed_conn, "learner")
    _stub_live_state(
        monkeypatch,
        _gathering_per_classroom({CLASSROOM_ID: fixture.gathering_id}),
    )

    conn = await _open(isolated_database)
    try:
        registry = socket_service.ConversationSocketRegistry()
        transport = _FakeTransport()
        connection = _connection(
            transport,
            subject_id=outsider_id,
            gathering_id=fixture.gathering_id,
        )

        with _pinned_pools(monkeypatch, conn):
            over_the_socket = await intake_service.accept_message_intent(
                connection=connection,
                subject={"id": outsider_id, "role": "learner"},
                intent=intake_service.ConversationMessageIntent(
                    message_body="Släpp in mig"
                ),
                registry=registry,
            )

            # The same intent, reaching the acceptance point the way every
            # non-socket caller must reach it.
            with pytest.raises(
                gathering_conversation_service.GatheringConversationForbiddenError
            ) as refused:
                await gathering_conversation_service.accept_message(
                    gathering_id=fixture.gathering_id,
                    subject_id=outsider_id,
                    payload=schemas.GatheringConversationAcceptMessageRequest(
                        message_body="Släpp in mig"
                    ),
                    broadcast_window=(
                        gathering_conversation_service.BroadcastAuthoringWindow(
                            is_open=True,
                            authority_source="classroom_live_broadcast_authority",
                        )
                    ),
                )
            await conn.commit()

        rows = await (
            await conn.execute(
                "select count(*) as total "
                "  from app.gathering_conversation_messages m "
                "  join app.gathering_conversations c "
                "    on c.id = m.conversation_id "
                " where c.gathering_id = %s::uuid",
                (fixture.gathering_id,),
            )
        ).fetchone()
    finally:
        await conn.close()

    # Same refusal, same reason code, whichever path the subject chose.
    assert over_the_socket.result == intake_service.INTAKE_RESULT_REFUSED
    assert over_the_socket.reason_code == gathering_conversation_service.REASON_NOT_ELIGIBLE
    assert gathering_conversation_service.REASON_NOT_ELIGIBLE in str(refused.value)
    # And no trace in any projection: nothing was written at all.
    assert rows["total"] == 0
    assert transport.send_calls == 0


@pytest.mark.anyio("asyncio")
async def test_the_socket_grants_no_bypass_of_the_account_deletion_condition(
    isolated_database, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = _seed_shared_gathering(isolated_database)
    learner_id = fixture.learner_ids[0]
    with psycopg.connect(isolated_database, autocommit=True) as seed_conn:
        seed_conn.execute(
            "update app.auth_subjects "
            "   set deletion_state = 'deletion_requested', "
            "       deletion_requested_at = now() "
            " where user_id = %s::uuid",
            (learner_id,),
        )
    _stub_live_state(
        monkeypatch,
        _gathering_per_classroom({CLASSROOM_ID: fixture.gathering_id}),
    )

    conn = await _open(isolated_database)
    try:
        transport = _FakeTransport()
        connection = _connection(
            transport,
            subject_id=learner_id,
            gathering_id=fixture.gathering_id,
        )
        with _pinned_pools(monkeypatch, conn):
            outcome = await intake_service.accept_message_intent(
                connection=connection,
                subject={"id": learner_id, "role": "learner"},
                intent=intake_service.ConversationMessageIntent(
                    message_body="Efter radering"
                ),
            )
            await conn.commit()

        rows = await (
            await conn.execute(
                "select count(*) as total "
                "  from app.gathering_conversation_messages m "
                "  join app.gathering_conversations c "
                "    on c.id = m.conversation_id "
                " where c.gathering_id = %s::uuid",
                (fixture.gathering_id,),
            )
        ).fetchone()
    finally:
        await conn.close()

    assert outcome.result == intake_service.INTAKE_RESULT_REFUSED
    assert outcome.reason_code == (
        gathering_conversation_service.REASON_DELETION_STATE_BLOCKS
    )
    assert rows["total"] == 0


@pytest.mark.anyio("asyncio")
async def test_a_closed_broadcast_window_refuses_the_socket_write(
    isolated_database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ephemeral amendment §2.2 — authoring lives inside the Broadcast.

    The lesson this socket was admitted to is no longer the live one. The window
    the intake consumes closes, and the acceptance point refuses on it.
    """
    fixture = _seed_shared_gathering(isolated_database)
    learner_id = fixture.learner_ids[0]
    _stub_live_state(
        monkeypatch,
        _gathering_per_classroom({CLASSROOM_ID: OTHER_GATHERING_ID}),
    )

    conn = await _open(isolated_database)
    try:
        transport = _FakeTransport()
        connection = _connection(
            transport,
            subject_id=learner_id,
            gathering_id=fixture.gathering_id,
        )
        with _pinned_pools(monkeypatch, conn):
            outcome = await intake_service.accept_message_intent(
                connection=connection,
                subject={"id": learner_id, "role": "learner"},
                intent=intake_service.ConversationMessageIntent(
                    message_body="Efter sändningen"
                ),
            )
            await conn.commit()

        rows = await (
            await conn.execute(
                "select count(*) as total "
                "  from app.gathering_conversation_messages m "
                "  join app.gathering_conversations c "
                "    on c.id = m.conversation_id "
                " where c.gathering_id = %s::uuid",
                (fixture.gathering_id,),
            )
        ).fetchone()
    finally:
        await conn.close()

    assert outcome.result == intake_service.INTAKE_RESULT_REFUSED
    assert outcome.reason_code == (
        gathering_conversation_service.REASON_AUTHORING_WINDOW_CLOSED
    )
    assert rows["total"] == 0
    assert transport.send_calls == 0


@pytest.mark.anyio("asyncio")
async def test_an_accepted_message_is_visible_as_the_backend_projected_it(
    isolated_database, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = _seed_shared_gathering(isolated_database)
    learner_id = fixture.learner_ids[0]
    _stub_live_state(
        monkeypatch,
        _gathering_per_classroom({CLASSROOM_ID: fixture.gathering_id}),
    )

    conn = await _open(isolated_database)
    try:
        registry = socket_service.ConversationSocketRegistry()
        transport = _FakeTransport()
        task = await _hold_socket(
            registry,
            transport,
            subject_id=learner_id,
            intake=partial(intake_service.take_in_message_intent, registry=registry),
        )
        with _pinned_pools(monkeypatch, conn):
            transport.push(
                _intent_frame("Hej!", visibility_state="hidden", author_state="tombstoned")
            )
            await transport.wait_until_idle()
            await conn.commit()
        await _release(task)

        row = await (
            await conn.execute(
                "select m.visibility_state "
                "  from app.gathering_conversation_messages m "
                "  join app.gathering_conversations c "
                "    on c.id = m.conversation_id "
                " where c.gathering_id = %s::uuid",
                (fixture.gathering_id,),
            )
        ).fetchone()
    finally:
        await conn.close()

    # The client asked for `hidden`; the backend accepted a message and the
    # state is the one it decided, not the one the frame carried.
    assert row["visibility_state"] == "accepted"
    assert [frame["message"]["visibility_state"] for frame in transport.received] == [
        "accepted"
    ]
    assert [frame["message"]["author_state"] for frame in transport.received] == [
        "active"
    ]
