
from __future__ import annotations

import ast
import asyncio
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import pytest

from app.capability_policy import DENY, PASS_THROUGH_NO_DECISION
from app.capability_policy_asgi import (
    CAPABILITY_POLICY_MOUNT_MODE_ENFORCE,
    DENIAL_WEBSOCKET_CLOSE_CODE,
    CapabilityPolicyAsgiAdapter,
    match_capability_policy_record,
)
from app.capability_route_registry import WEBSOCKET_ROUTE_METHOD
from app.routes import live_conversation_socket as socket_route
from app.services import live_conversation_socket_service as socket_service


CONVERSATION_SOCKET_PATH_TEMPLATE = "/classrooms/{classroom_id}/live/conversation"
CLASSROOM_ID = "12ad1506-7f24-59d0-a9bc-c2bb4af25d63"
OTHER_CLASSROOM_ID = "514c82c0-501d-5756-a772-e5bd53151248"
GATHERING_ID = "1ea176bd-8413-5307-a654-dad27cf25525"
OTHER_GATHERING_ID = "3b14dfad-2c48-5f1e-baa9-a61dbf642c6b"
SUBJECT_ID = "b331f392-8c7b-54c8-9f5e-22fe335c9cc3"
OTHER_SUBJECT_ID = "5fd2bdd6-e10e-5cee-8fac-3f4d43b8f9cd"

DENYING_POSTURE = "ios_external_beta_readonly"
PASSING_POSTURE = "canonical_production_web"

SERVICE_SOURCE_PATH = Path("backend/app/services/live_conversation_socket_service.py")
ROUTE_SOURCE_PATH = Path("backend/app/routes/live_conversation_socket.py")
LIVEKIT_TOKEN_SOURCE_PATH = Path("backend/app/services/classroom_provider_token_service.py")


@pytest.fixture(autouse=True)
def _test_session_scope() -> Iterable[str]:
    # The lifecycle is exercised against a transport double and a stubbed
    # authority: no database, no provider, no real socket.
    yield "live-conversation-socket-contract"


@pytest.fixture(autouse=True)
def _temp_media_root() -> Iterable[None]:
    yield None


@pytest.fixture(autouse=True)
def _local_supabase_registration_stub() -> Iterable[None]:
    yield None


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


def _subject(subject_id: str = SUBJECT_ID, role: str = "learner") -> dict[str, Any]:
    return {"id": subject_id, "role": role}


class _LiveProjection:
    """The shape the live-state authority returns, and nothing more."""

    def __init__(self, *, state: str, gathering_id: str | None) -> None:
        self.state = state
        self.gathering_id = gathering_id


class _FakeTransport:

    def __init__(self, inbound: list[dict[str, Any]] | None = None) -> None:
        self.accepted = False
        self.accept_calls = 0
        self.close_calls: list[int] = []
        self._inbound = list(inbound or [])
        self._drained = asyncio.Event()
        self._closed = asyncio.Event()
        self.accept_error: Exception | None = None

    async def accept(self) -> None:
        self.accept_calls += 1
        if self.accept_error is not None:
            raise self.accept_error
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

    async def wait_until_drained(self) -> None:
        await self._drained.wait()


def _stub_live_state(
    monkeypatch: pytest.MonkeyPatch,
    resolver: Any,
) -> list[dict[str, Any]]:
    """Replace the live-state authority with a recording stub."""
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


def _live(*, gathering_id: str = GATHERING_ID) -> Any:
    return lambda _call: _LiveProjection(state="live", gathering_id=gathering_id)


# --- Establishment under eligibility ----------------------------------------


def test_establishment_asks_the_existing_live_state_authority(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _stub_live_state(monkeypatch, _live())

    resolution = _run(
        socket_service.resolve_conversation_socket_establishment(
            classroom_id=CLASSROOM_ID,
            subject=_subject(),
        )
    )

    assert isinstance(resolution, socket_service.ConversationSocketEstablishment)
    assert resolution.gathering_id == GATHERING_ID
    assert resolution.subject_id == SUBJECT_ID
    # Exactly the call the shipped live-state surface makes: same authority,
    # same arguments. The socket resolves nothing itself.
    assert calls == [
        {
            "classroom_id": CLASSROOM_ID,
            "user_id": SUBJECT_ID,
            "subject_role": "learner",
        }
    ]


@pytest.mark.parametrize(
    ("projection", "expected_reason"),
    [
        (None, socket_service.REFUSAL_CLASSROOM_ACCESS_DENIED),
        (
            _LiveProjection(state="unavailable", gathering_id=None),
            socket_service.REFUSAL_NO_LIVE_LESSON_FOR_SUBJECT,
        ),
        (
            _LiveProjection(state="scheduled", gathering_id=GATHERING_ID),
            socket_service.REFUSAL_NO_LIVE_LESSON_FOR_SUBJECT,
        ),
        (
            _LiveProjection(state="ended", gathering_id=GATHERING_ID),
            socket_service.REFUSAL_NO_LIVE_LESSON_FOR_SUBJECT,
        ),
        (
            _LiveProjection(state="cancelled", gathering_id=GATHERING_ID),
            socket_service.REFUSAL_NO_LIVE_LESSON_FOR_SUBJECT,
        ),
        (
            _LiveProjection(state="live", gathering_id=None),
            socket_service.REFUSAL_NO_LIVE_LESSON_FOR_SUBJECT,
        ),
    ],
)
def test_no_socket_is_established_outside_a_live_lesson(
    monkeypatch: pytest.MonkeyPatch,
    projection: Any,
    expected_reason: str,
) -> None:
    _stub_live_state(monkeypatch, lambda _call: projection)
    registry = socket_service.ConversationSocketRegistry()
    transport = _FakeTransport()

    outcome = _run(
        socket_service.run_conversation_socket(
            transport,
            classroom_id=CLASSROOM_ID,
            subject=_subject(),
            registry=registry,
        )
    )

    assert outcome.established is False
    assert outcome.refusal_reason_code == expected_reason
    assert transport.accepted is False
    assert transport.accept_calls == 0
    assert transport.close_calls == [
        socket_service.CONVERSATION_SOCKET_REFUSAL_CLOSE_CODE
    ]
    assert registry.active_connection_count() == 0


def test_an_overtime_lesson_is_still_a_live_lesson(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # "ending" is a session past its scheduled end whose broadcast is still
    # live. The lesson has not ended, so the socket has not lost its lesson.
    _stub_live_state(
        monkeypatch,
        lambda _call: _LiveProjection(state="ending", gathering_id=GATHERING_ID),
    )

    resolution = _run(
        socket_service.resolve_conversation_socket_establishment(
            classroom_id=CLASSROOM_ID,
            subject=_subject(),
        )
    )

    assert isinstance(resolution, socket_service.ConversationSocketEstablishment)


def test_the_socket_grants_nothing_the_subject_did_not_already_hold(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_live_state(
        monkeypatch,
        lambda call: (
            None
            if call["user_id"] == OTHER_SUBJECT_ID
            else _LiveProjection(state="live", gathering_id=GATHERING_ID)
        ),
    )
    registry = socket_service.ConversationSocketRegistry()

    refused = _run(
        socket_service.run_conversation_socket(
            _FakeTransport(),
            classroom_id=CLASSROOM_ID,
            subject=_subject(OTHER_SUBJECT_ID),
            registry=registry,
        )
    )

    assert refused.established is False
    assert refused.refusal_reason_code == (
        socket_service.REFUSAL_CLASSROOM_ACCESS_DENIED
    )
    assert registry.active_connection_count() == 0
    assert registry.identities() == ()


# --- One socket per subject per lesson --------------------------------------


async def _hold_socket(
    registry: socket_service.ConversationSocketRegistry,
    transport: _FakeTransport,
    *,
    subject: dict[str, Any],
    classroom_id: str = CLASSROOM_ID,
    supervision_interval_seconds: float = 3600.0,
) -> asyncio.Task[Any]:
    task = asyncio.ensure_future(
        socket_service.run_conversation_socket(
            transport,
            classroom_id=classroom_id,
            subject=subject,
            registry=registry,
            supervision_interval_seconds=supervision_interval_seconds,
        )
    )
    await transport.wait_until_drained()
    return task


def test_a_second_socket_for_the_same_subject_and_lesson_displaces_the_first(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_live_state(monkeypatch, _live())

    async def scenario() -> tuple[Any, Any, _FakeTransport, _FakeTransport, int]:
        registry = socket_service.ConversationSocketRegistry()
        first_transport = _FakeTransport()
        first = await _hold_socket(registry, first_transport, subject=_subject())
        assert registry.active_connection_count() == 1

        second_transport = _FakeTransport()
        second = await _hold_socket(registry, second_transport, subject=_subject())
        first_outcome = await asyncio.wait_for(first, timeout=5)
        held_while_second_is_open = registry.active_connection_count()

        second.cancel()
        try:
            await second
        except asyncio.CancelledError:
            pass
        return (
            first_outcome,
            None,
            first_transport,
            second_transport,
            held_while_second_is_open,
        )

    (
        first_outcome,
        _second_outcome,
        first_transport,
        second_transport,
        held,
    ) = _run(scenario())

    # Never two at once: the registry holds exactly one, and the displaced
    # socket was closed before the newer one was accepted.
    assert held == 1
    assert first_outcome.termination_reason_code == socket_service.TERMINATION_SUPERSEDED
    assert socket_service.CONVERSATION_SOCKET_CLOSE_SUPERSEDED in (
        first_transport.close_calls
    )
    assert second_transport.accepted is True


def test_a_socket_displaced_while_its_handshake_completes_never_holds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Two handshakes racing for the same subject and lesson. The slower one's
    # accept finishes after it has already been displaced; it must not enter
    # the hold loop, or two sockets would be open at once.
    _stub_live_state(monkeypatch, _live())

    async def scenario() -> tuple[Any, int]:
        registry = socket_service.ConversationSocketRegistry()
        slow_transport = _FakeTransport()
        accept_gate = asyncio.Event()
        original_accept = slow_transport.accept

        async def gated_accept() -> None:
            await accept_gate.wait()
            await original_accept()

        slow_transport.accept = gated_accept  # type: ignore[method-assign]

        slow = asyncio.ensure_future(
            socket_service.run_conversation_socket(
                slow_transport,
                classroom_id=CLASSROOM_ID,
                subject=_subject(),
                registry=registry,
                supervision_interval_seconds=3600.0,
            )
        )
        # Let the slow handshake register and block inside accept.
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        assert registry.active_connection_count() == 1

        fast_transport = _FakeTransport()
        fast = await _hold_socket(registry, fast_transport, subject=_subject())

        accept_gate.set()
        slow_outcome = await asyncio.wait_for(slow, timeout=5)
        held = registry.active_connection_count()

        fast.cancel()
        try:
            await fast
        except asyncio.CancelledError:
            pass
        return slow_outcome, held

    slow_outcome, held = _run(scenario())

    assert slow_outcome.established is False
    assert slow_outcome.termination_reason_code == (
        socket_service.TERMINATION_SUPERSEDED
    )
    assert held == 1


def test_two_subjects_in_the_same_lesson_hold_their_own_sockets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_live_state(monkeypatch, _live())

    async def scenario() -> int:
        registry = socket_service.ConversationSocketRegistry()
        first = await _hold_socket(registry, _FakeTransport(), subject=_subject())
        second = await _hold_socket(
            registry,
            _FakeTransport(),
            subject=_subject(OTHER_SUBJECT_ID),
        )
        count = registry.active_connection_count()
        for task in (first, second):
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        return count

    assert _run(scenario()) == 2


def test_one_subject_in_two_lessons_is_keyed_per_lesson(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # "One socket per subject per lesson" is keyed on the lesson, not on the
    # subject alone: a second lesson does not displace the first one's socket.
    _stub_live_state(
        monkeypatch,
        lambda call: _LiveProjection(
            state="live",
            gathering_id=(
                OTHER_GATHERING_ID
                if call["classroom_id"] == OTHER_CLASSROOM_ID
                else GATHERING_ID
            ),
        ),
    )

    async def scenario() -> tuple[int, tuple[Any, ...]]:
        registry = socket_service.ConversationSocketRegistry()
        first = await _hold_socket(registry, _FakeTransport(), subject=_subject())
        second = await _hold_socket(
            registry,
            _FakeTransport(),
            subject=_subject(),
            classroom_id=OTHER_CLASSROOM_ID,
        )
        count = registry.active_connection_count()
        identities = registry.identities()
        for task in (first, second):
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        return count, identities

    count, identities = _run(scenario())

    assert count == 2
    assert {identity.gathering_id for identity in identities} == {
        GATHERING_ID,
        OTHER_GATHERING_ID,
    }
    assert {identity.subject_id for identity in identities} == {SUBJECT_ID}


# --- Termination on every closing condition ---------------------------------


def test_termination_on_client_disconnect_leaves_no_registration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_live_state(monkeypatch, _live())
    registry = socket_service.ConversationSocketRegistry()
    transport = _FakeTransport(inbound=[{"type": "websocket.disconnect", "code": 1000}])

    outcome = _run(
        socket_service.run_conversation_socket(
            transport,
            classroom_id=CLASSROOM_ID,
            subject=_subject(),
            registry=registry,
            supervision_interval_seconds=3600.0,
        )
    )

    assert outcome.established is True
    assert outcome.termination_reason_code == (
        socket_service.TERMINATION_CLIENT_DISCONNECT
    )
    assert registry.active_connection_count() == 0
    assert registry.identities() == ()


def test_termination_on_transport_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_live_state(monkeypatch, _live())
    registry = socket_service.ConversationSocketRegistry()

    class _FailingTransport(_FakeTransport):
        async def receive(self) -> dict[str, Any]:
            self._exhausted.set()
            raise RuntimeError("transport is gone")

    transport = _FailingTransport()
    outcome = _run(
        socket_service.run_conversation_socket(
            transport,
            classroom_id=CLASSROOM_ID,
            subject=_subject(),
            registry=registry,
            supervision_interval_seconds=3600.0,
        )
    )

    assert outcome.termination_reason_code == (
        socket_service.TERMINATION_TRANSPORT_FAILURE
    )
    assert registry.active_connection_count() == 0


def test_termination_when_the_lesson_ends(monkeypatch: pytest.MonkeyPatch) -> None:
    states = ["live", "ended"]

    def resolver(_call: dict[str, Any]) -> Any:
        state = states.pop(0) if len(states) > 1 else states[0]
        return _LiveProjection(state=state, gathering_id=GATHERING_ID)

    _stub_live_state(monkeypatch, resolver)
    registry = socket_service.ConversationSocketRegistry()
    transport = _FakeTransport()

    outcome = _run(
        socket_service.run_conversation_socket(
            transport,
            classroom_id=CLASSROOM_ID,
            subject=_subject(),
            registry=registry,
            supervision_interval_seconds=0.0,
        )
    )

    assert outcome.termination_reason_code == socket_service.TERMINATION_LESSON_ENDED
    assert transport.close_calls[-1] == (
        socket_service.CONVERSATION_SOCKET_CLOSE_LESSON_ENDED
    )
    assert registry.active_connection_count() == 0


def test_termination_when_eligibility_is_lost(monkeypatch: pytest.MonkeyPatch) -> None:
    projections: list[Any] = [
        _LiveProjection(state="live", gathering_id=GATHERING_ID),
        None,
    ]

    def resolver(_call: dict[str, Any]) -> Any:
        return projections.pop(0) if len(projections) > 1 else projections[0]

    _stub_live_state(monkeypatch, resolver)
    registry = socket_service.ConversationSocketRegistry()
    transport = _FakeTransport()

    outcome = _run(
        socket_service.run_conversation_socket(
            transport,
            classroom_id=CLASSROOM_ID,
            subject=_subject(),
            registry=registry,
            supervision_interval_seconds=0.0,
        )
    )

    assert outcome.termination_reason_code == (
        socket_service.TERMINATION_ELIGIBILITY_LOST
    )
    assert transport.close_calls[-1] == (
        socket_service.CONVERSATION_SOCKET_CLOSE_ELIGIBILITY_LOST
    )
    assert registry.active_connection_count() == 0


def test_termination_when_a_different_lesson_becomes_the_live_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gatherings = [GATHERING_ID, OTHER_GATHERING_ID]

    def resolver(_call: dict[str, Any]) -> Any:
        gathering_id = gatherings.pop(0) if len(gatherings) > 1 else gatherings[0]
        return _LiveProjection(state="live", gathering_id=gathering_id)

    _stub_live_state(monkeypatch, resolver)
    registry = socket_service.ConversationSocketRegistry()

    outcome = _run(
        socket_service.run_conversation_socket(
            _FakeTransport(),
            classroom_id=CLASSROOM_ID,
            subject=_subject(),
            registry=registry,
            supervision_interval_seconds=0.0,
        )
    )

    assert outcome.termination_reason_code == socket_service.TERMINATION_LESSON_ENDED
    assert registry.active_connection_count() == 0


def test_termination_on_teardown_leaves_nothing_registered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_live_state(monkeypatch, _live())

    async def scenario() -> tuple[socket_service.ConversationSocketRegistry, _FakeTransport]:
        registry = socket_service.ConversationSocketRegistry()
        transport = _FakeTransport()
        task = await _hold_socket(registry, transport, subject=_subject())
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        return registry, transport

    registry, transport = _run(scenario())

    assert registry.active_connection_count() == 0
    assert registry.identities() == ()
    assert transport.close_calls[-1] == (
        socket_service.CONVERSATION_SOCKET_CLOSE_TEARDOWN
    )


def test_a_failed_accept_registers_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_live_state(monkeypatch, _live())
    registry = socket_service.ConversationSocketRegistry()
    transport = _FakeTransport()
    transport.accept_error = RuntimeError("handshake failed")

    outcome = _run(
        socket_service.run_conversation_socket(
            transport,
            classroom_id=CLASSROOM_ID,
            subject=_subject(),
            registry=registry,
        )
    )

    assert outcome.established is False
    assert outcome.termination_reason_code == (
        socket_service.TERMINATION_TRANSPORT_FAILURE
    )
    assert registry.active_connection_count() == 0




def test_inbound_frames_are_discarded_and_never_read_as_intent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_live_state(monkeypatch, _live())
    registry = socket_service.ConversationSocketRegistry()
    transport = _FakeTransport(
        inbound=[
            {"type": "websocket.receive", "text": '{"message_body":"hello"}'},
            {"type": "websocket.receive", "bytes": b"\x00\x01"},
            {"type": "websocket.disconnect", "code": 1000},
        ]
    )

    outcome = _run(
        socket_service.run_conversation_socket(
            transport,
            classroom_id=CLASSROOM_ID,
            subject=_subject(),
            registry=registry,
            supervision_interval_seconds=3600.0,
        )
    )

    assert outcome.discarded_inbound_frames == 2
    assert outcome.termination_reason_code == (
        socket_service.TERMINATION_CLIENT_DISCONNECT
    )


def test_the_connection_owner_sends_nothing_over_the_socket() -> None:
    tree = ast.parse(SERVICE_SOURCE_PATH.read_text())
    literals = {
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    }
    source = SERVICE_SOURCE_PATH.read_text()

    assert "websocket.send" not in literals
    assert "send_text" not in source
    assert "send_json" not in source
    assert "send_bytes" not in source


def _reached_module_names(*paths: Path) -> set[str]:
    """Every module name these sources import, including deferred imports."""
    names: set[str] = set()
    for path in paths:
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Import):
                names.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    names.add(node.module)
                names.update(alias.name for alias in node.names)
    return names


def test_the_socket_carries_no_conversation_or_classroom_state_authority() -> None:
    owner_reached = _reached_module_names(SERVICE_SOURCE_PATH)
    reached = _reached_module_names(SERVICE_SOURCE_PATH, ROUTE_SOURCE_PATH)

    assert "live_conversation_intake_service" not in owner_reached
    for forbidden in (
        "classroom_conversation_service",
        "classroom_conversations",
        "gathering_conversation_service",
        "gathering_conversations",
        "live_conversation_delivery_service",
    ):
        assert forbidden not in owner_reached

    # Keep these events out of permanent conversations, classroom state delivery and provider authorization.
    for forbidden in (
        "classroom_conversation_service",
        "classroom_conversations",
        "classroom_projection_service",
        "entry_state",
        "livekit",
        "livekit_tokens",
        "classroom_provider_token_service",
    ):
        assert forbidden not in reached

    assert "classroom_live_projection_service" in owner_reached
    assert "live_conversation_intake_service" in reached


def test_the_socket_never_touches_the_provider_media_transport() -> None:
    source = SERVICE_SOURCE_PATH.read_text() + ROUTE_SOURCE_PATH.read_text()

    for forbidden in (
        "livekit",
        "LiveKit",
        "can_publish",
        "can_subscribe",
        "room_name",
        "provider_token",
    ):
        assert forbidden not in source


def test_provider_media_grants_are_untouched_by_this_slice() -> None:
    source = LIVEKIT_TOKEN_SOURCE_PATH.read_text()

    assert 'can_publish=mapped_context.role_claim == "host"' in source
    assert "can_publish_data=False" in source


# --- The beta cohort gate: one gate, consumed, not rebuilt ------------------


def _websocket_scope(path: str) -> dict[str, Any]:
    return {
        "type": "websocket",
        "path": path,
        "raw_path": path.encode("utf-8"),
        "root_path": "",
        "headers": (),
        "subprotocols": [],
    }


async def _receive_raises() -> dict[str, Any]:
    raise AssertionError("the gate must not read the connection channel")


def _send_collector(messages: list[dict[str, Any]]):
    async def send(message: dict[str, Any]) -> None:
        messages.append(message)

    return send


def _unreachable_downstream():
    async def app(scope, receive, send) -> None:
        raise AssertionError("a denied handshake must never reach the application")

    return app


def _downstream_recorder(state: dict[str, Any]):
    async def app(scope, receive, send) -> None:
        state["scope"] = scope

    return app


def test_the_socket_route_resolves_to_its_own_registry_record() -> None:
    route_template, record = match_capability_policy_record(
        WEBSOCKET_ROUTE_METHOD,
        f"/classrooms/{CLASSROOM_ID}/live/conversation",
    )

    assert route_template == CONVERSATION_SOCKET_PATH_TEMPLATE
    assert record is not None
    assert record.route_group == "classroom_live_conversation_socket"


def test_the_external_beta_segment_is_denied_at_the_handshake() -> None:
    messages: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    adapter = CapabilityPolicyAsgiAdapter(
        _unreachable_downstream(),
        runtime_posture=DENYING_POSTURE,
        mount_mode=CAPABILITY_POLICY_MOUNT_MODE_ENFORCE,
        observability_sink=events.append,
    )

    _run(
        adapter(
            _websocket_scope(f"/classrooms/{CLASSROOM_ID}/live/conversation"),
            _receive_raises,
            _send_collector(messages),
        )
    )

    # Pre-accept close: refused, never established, and off for those users.
    assert messages == [
        {"type": "websocket.close", "code": DENIAL_WEBSOCKET_CLOSE_CODE}
    ]
    assert "websocket.accept" not in {message["type"] for message in messages}
    assert events[0]["decision"] == DENY
    assert events[0]["method"] == WEBSOCKET_ROUTE_METHOD
    assert events[0]["deny_category"] == "deny_beta_live_classroom_redesign"
    assert events[0]["route_template"] == CONVERSATION_SOCKET_PATH_TEMPLATE
    assert events[0]["pre_body_denied"] is True


def test_a_non_beta_posture_reaches_the_route() -> None:
    downstream_state: dict[str, Any] = {}
    messages: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    scope = _websocket_scope(f"/classrooms/{CLASSROOM_ID}/live/conversation")
    adapter = CapabilityPolicyAsgiAdapter(
        _downstream_recorder(downstream_state),
        runtime_posture=PASSING_POSTURE,
        mount_mode=CAPABILITY_POLICY_MOUNT_MODE_ENFORCE,
        observability_sink=events.append,
    )

    _run(adapter(scope, _receive_raises, _send_collector(messages)))

    assert downstream_state["scope"] is scope
    assert messages == []
    assert events[0]["decision"] == PASS_THROUGH_NO_DECISION


def test_the_route_builds_no_second_cohort_gate() -> None:
    # The capability classification, enforced by the websocket-aware ASGI layer,
    # is the only cohort gate. No beta adapter, no `decide_beta_policy` copy, no
    # build-channel reading of its own.
    source = ROUTE_SOURCE_PATH.read_text() + SERVICE_SOURCE_PATH.read_text()

    for forbidden in (
        "beta_policy",
        "decide_beta_policy",
        "beta_route_dependencies",
        "beta_route_registry",
        "build_channel",
        "testflight",
        "runtime_posture",
    ):
        assert forbidden not in source


def test_the_route_gate_is_the_ratified_app_entry_authority() -> None:
    source = ROUTE_SOURCE_PATH.read_text()

    assert "from ..auth import get_current_user, require_app_entry" in source
    assert "await get_current_user(" in source
    assert "await require_app_entry(" in source
    assert "_decode_access_token" not in source
    assert "jwt" not in source


def test_the_lifecycle_sets_no_governance_constant() -> None:
    # CPWM v3 §5 reserves socket bounds to accepted measurement. The one timing
    # value here is an injectable implementation parameter, and there is no
    # ceiling, rate, fan-out constant, or backplane topology anywhere.
    source = SERVICE_SOURCE_PATH.read_text()

    for forbidden in (
        "MAX_SOCKETS",
        "MAX_CONNECTIONS",
        "SOCKET_CEILING",
        "RATE_LIMIT",
        "redis",
        "pubsub",
        "kafka",
        "nats",
    ):
        assert forbidden.lower() not in source.lower()

    # A default, not a bound: the caller sets it, and measurement — not this
    # file — settles what it should be.
    assert socket_service.DEFAULT_LIFECYCLE_SUPERVISION_INTERVAL_SECONDS > 0
    assert (
        "supervision_interval_seconds"
        in socket_service.run_conversation_socket.__code__.co_varnames
    )


# --- The mounted route, end to end through the real application ------------


def _test_client():
    # Deliberately not entered as a context manager: running the application
    # lifespan would start the workers and the database pool, and this slice's
    # route touches neither. The handshake still traverses the real mounted
    # middleware stack and the real route.
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)


def _stub_app_entry(
    monkeypatch: pytest.MonkeyPatch,
    *,
    subject: dict[str, Any] | None,
    app_entry_denied: bool = False,
) -> None:
    from fastapi import HTTPException

    async def _get_current_user(_request: Any, token: str) -> dict[str, Any]:
        if subject is None:
            raise HTTPException(status_code=401, detail="unauthenticated")
        assert token == "handshake-token"
        return subject

    async def _require_app_entry(current: dict[str, Any], _request: Any = None):
        if app_entry_denied:
            raise HTTPException(status_code=403, detail="canonical_app_entry_required")
        return current

    monkeypatch.setattr(socket_route, "get_current_user", _get_current_user)
    monkeypatch.setattr(socket_route, "require_app_entry", _require_app_entry)


def test_the_mounted_route_establishes_a_socket_for_an_eligible_subject(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_live_state(monkeypatch, _live())
    _stub_app_entry(monkeypatch, subject=_subject())
    registry = socket_service.ConversationSocketRegistry()
    monkeypatch.setattr(socket_service, "CONVERSATION_SOCKET_REGISTRY", registry)

    client = _test_client()
    with client.websocket_connect(
        f"/classrooms/{CLASSROOM_ID}/live/conversation",
        headers={"Authorization": "Bearer handshake-token"},
    ) as websocket:
        # Established and held. Nothing is delivered over it, so there is
        # nothing to read: the socket is the pipe and only the pipe.
        assert registry.active_connection_count() == 1
        websocket.close()

    assert registry.active_connection_count() == 0


@pytest.mark.parametrize(
    ("headers", "subject", "app_entry_denied"),
    [
        ({}, _subject(), False),
        ({"Authorization": "Basic nope"}, _subject(), False),
        ({"Authorization": "Bearer handshake-token"}, None, False),
        ({"Authorization": "Bearer handshake-token"}, _subject(), True),
    ],
)
def test_the_mounted_route_refuses_a_handshake_without_app_entry(
    monkeypatch: pytest.MonkeyPatch,
    headers: dict[str, str],
    subject: dict[str, Any] | None,
    app_entry_denied: bool,
) -> None:
    from starlette.websockets import WebSocketDisconnect

    _stub_live_state(monkeypatch, _live())
    _stub_app_entry(monkeypatch, subject=subject, app_entry_denied=app_entry_denied)
    registry = socket_service.ConversationSocketRegistry()
    monkeypatch.setattr(socket_service, "CONVERSATION_SOCKET_REGISTRY", registry)

    client = _test_client()
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(
            f"/classrooms/{CLASSROOM_ID}/live/conversation",
            headers=headers,
        ):
            raise AssertionError("a refused handshake must never be accepted")

    assert registry.active_connection_count() == 0


def test_the_route_template_and_name_are_the_ones_classified() -> None:
    assert socket_route.LIVE_CONVERSATION_SOCKET_ROUTE_TEMPLATE == (
        CONVERSATION_SOCKET_PATH_TEMPLATE
    )
    assert socket_route.LIVE_CONVERSATION_SOCKET_ROUTE_NAME == (
        "live_conversation_socket"
    )
