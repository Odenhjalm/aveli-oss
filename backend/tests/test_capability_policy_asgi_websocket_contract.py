from __future__ import annotations

import ast
import asyncio
from dataclasses import replace
from pathlib import Path
from types import MappingProxyType
from typing import Any

import pytest

from app import capability_policy_asgi, capability_route_registry
from app.capability_policy import DENY, PASS_THROUGH_NO_DECISION
from app.capability_policy_asgi import (
    CAPABILITY_POLICY_MOUNT_MODE_ENFORCE,
    CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
    DENIAL_RESPONSE_BODY,
    DENIAL_RESPONSE_STATUS,
    DENIAL_WEBSOCKET_CLOSE_CODE,
    CapabilityPolicyAsgiAdapter,
    match_capability_policy_record,
)
from app.capability_route_registry import (
    CAPABILITY_ROUTE_REGISTRY,
    WEBSOCKET_ROUTE_METHOD,
    capability_websocket_route_key,
    lookup_capability_route_classification,
)


ADAPTER_SOURCE_PATH = Path("backend/app/capability_policy_asgi.py")

WEBSOCKET_PROBE_PATH = "/scratch/capability-probe"
UNCLASSIFIED_WEBSOCKET_PATH = "/scratch/unclassified-probe"
CONVERSATION_SOCKET_PATH = "/classrooms/{classroom_id}/live/conversation"
DENYING_POSTURE = "ios_external_beta_readonly"
PASSING_POSTURE = "canonical_production_web"

# The classified HTTP record whose form the probe websocket record reuses. The
# probe exists only inside these tests: no websocket route is mounted anywhere,
# and nothing is added to the real registry.
SOURCE_RECORD_KEY = ("PATCH", "/profiles/me")


@pytest.fixture(autouse=True)
def _test_session_scope() -> Any:
    # These tests drive the ASGI adapter directly and must not require Postgres.
    yield "capability-policy-asgi-websocket-read-only"


@pytest.fixture(autouse=True)
def _temp_media_root() -> Any:
    yield None


@pytest.fixture(autouse=True)
def _local_supabase_registration_stub() -> Any:
    yield None


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


def _websocket_scope(
    *,
    path: str = WEBSOCKET_PROBE_PATH,
    headers: tuple[tuple[bytes, bytes], ...] = (),
) -> dict[str, Any]:
    # A real websocket scope carries no "method" key.
    return {
        "type": "websocket",
        "path": path,
        "raw_path": path.encode("utf-8"),
        "root_path": "",
        "headers": headers,
        "subprotocols": [],
    }


def _http_scope(
    *,
    method: str = "PATCH",
    path: str = "/profiles/me",
    headers: tuple[tuple[bytes, bytes], ...] = (),
) -> dict[str, Any]:
    return {
        "type": "http",
        "method": method,
        "path": path,
        "raw_path": path.encode("utf-8"),
        "root_path": "",
        "headers": headers,
    }


async def _receive_raises() -> dict[str, Any]:
    raise AssertionError("adapter must not read the connection channel")


def _send_collector(messages: list[dict[str, Any]]):
    async def send(message: dict[str, Any]) -> None:
        messages.append(message)

    return send


def _downstream_recorder(state: dict[str, Any]):
    async def app(scope, receive, send) -> None:
        state["scope"] = scope
        state["receive"] = receive

    return app


def _unreachable_downstream():
    async def app(scope, receive, send) -> None:
        raise AssertionError("denied connection must never reach the application")

    return app


def _websocket_probe_record():
    source_record = lookup_capability_route_classification(*SOURCE_RECORD_KEY)
    assert source_record is not None
    return replace(
        source_record,
        method=WEBSOCKET_ROUTE_METHOD,
        route_template=WEBSOCKET_PROBE_PATH,
    )


def _classify_websocket_probe(monkeypatch: pytest.MonkeyPatch):
    record = _websocket_probe_record()
    patched = MappingProxyType(
        {**CAPABILITY_ROUTE_REGISTRY, capability_websocket_route_key(
            WEBSOCKET_PROBE_PATH
        ): record}
    )
    monkeypatch.setattr(
        capability_route_registry,
        "CAPABILITY_ROUTE_REGISTRY",
        patched,
    )
    monkeypatch.setattr(
        capability_policy_asgi,
        "CAPABILITY_ROUTE_REGISTRY",
        patched,
    )
    return record


def test_only_the_conversation_socket_is_classified_without_the_test_probe() -> None:
    assert capability_websocket_route_key(WEBSOCKET_PROBE_PATH) not in (
        CAPABILITY_ROUTE_REGISTRY
    )
    assert [
        key for key in CAPABILITY_ROUTE_REGISTRY if key[0] == WEBSOCKET_ROUTE_METHOD
    ] == [capability_websocket_route_key(CONVERSATION_SOCKET_PATH)]


def test_websocket_scope_resolves_through_the_same_registry_lookup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record = _classify_websocket_probe(monkeypatch)

    route_template, matched = match_capability_policy_record(
        WEBSOCKET_ROUTE_METHOD,
        WEBSOCKET_PROBE_PATH,
    )

    assert route_template == WEBSOCKET_PROBE_PATH
    assert matched is record


def test_classified_websocket_handshake_is_denied_with_websocket_close(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _classify_websocket_probe(monkeypatch)
    messages: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    adapter = CapabilityPolicyAsgiAdapter(
        _unreachable_downstream(),
        runtime_posture=DENYING_POSTURE,
        mount_mode=CAPABILITY_POLICY_MOUNT_MODE_ENFORCE,
        observability_sink=events.append,
    )

    _run(adapter(_websocket_scope(), _receive_raises, _send_collector(messages)))

    assert messages == [
        {"type": "websocket.close", "code": DENIAL_WEBSOCKET_CLOSE_CODE}
    ]
    assert events[0]["decision"] == DENY
    assert events[0]["method"] == WEBSOCKET_ROUTE_METHOD
    assert events[0]["deny_category"] == "deny_beta_write"
    assert events[0]["pre_body_denied"] is True


def test_websocket_denial_sends_no_http_response_and_never_accepts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _classify_websocket_probe(monkeypatch)
    messages: list[dict[str, Any]] = []
    adapter = CapabilityPolicyAsgiAdapter(
        _unreachable_downstream(),
        runtime_posture=DENYING_POSTURE,
        mount_mode=CAPABILITY_POLICY_MOUNT_MODE_ENFORCE,
    )

    _run(adapter(_websocket_scope(), _receive_raises, _send_collector(messages)))

    message_types = {message["type"] for message in messages}
    assert message_types == {"websocket.close"}
    assert "websocket.accept" not in message_types
    assert not any(message["type"].startswith("http.") for message in messages)
    assert DENIAL_RESPONSE_BODY not in {
        message.get("body") for message in messages
    }


def test_websocket_denial_never_reads_the_connection_channel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _classify_websocket_probe(monkeypatch)
    receive_calls: list[int] = []

    async def receive() -> dict[str, Any]:
        receive_calls.append(1)
        return {"type": "websocket.connect"}

    adapter = CapabilityPolicyAsgiAdapter(
        _unreachable_downstream(),
        runtime_posture=DENYING_POSTURE,
        mount_mode=CAPABILITY_POLICY_MOUNT_MODE_ENFORCE,
    )

    _run(adapter(_websocket_scope(), receive, _send_collector([])))

    assert receive_calls == []


def test_classified_websocket_passes_through_under_a_non_denying_posture(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _classify_websocket_probe(monkeypatch)
    downstream_state: dict[str, Any] = {}
    messages: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    scope = _websocket_scope()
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


def test_websocket_shadow_mode_never_closes_the_handshake(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _classify_websocket_probe(monkeypatch)
    downstream_state: dict[str, Any] = {}
    messages: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    scope = _websocket_scope()
    adapter = CapabilityPolicyAsgiAdapter(
        _downstream_recorder(downstream_state),
        runtime_posture=DENYING_POSTURE,
        mount_mode=CAPABILITY_POLICY_MOUNT_MODE_SHADOW,
        observability_sink=events.append,
    )

    _run(adapter(scope, _receive_raises, _send_collector(messages)))

    assert downstream_state["scope"] is scope
    assert messages == []
    assert events[0]["decision"] == PASS_THROUGH_NO_DECISION
    assert events[0]["would_deny_not_enforced"] is True
    assert events[0]["no_runtime_effect"] is True


def test_unclassified_websocket_scope_passes_through_like_an_unclassified_route(
) -> None:
    websocket_state: dict[str, Any] = {}
    websocket_events: list[dict[str, Any]] = []
    websocket_scope = _websocket_scope(path=UNCLASSIFIED_WEBSOCKET_PATH)
    websocket_adapter = CapabilityPolicyAsgiAdapter(
        _downstream_recorder(websocket_state),
        runtime_posture=DENYING_POSTURE,
        mount_mode=CAPABILITY_POLICY_MOUNT_MODE_ENFORCE,
        observability_sink=websocket_events.append,
    )

    http_state: dict[str, Any] = {}
    http_events: list[dict[str, Any]] = []
    http_scope = _http_scope(method="PATCH", path=UNCLASSIFIED_WEBSOCKET_PATH)
    http_adapter = CapabilityPolicyAsgiAdapter(
        _downstream_recorder(http_state),
        runtime_posture=DENYING_POSTURE,
        mount_mode=CAPABILITY_POLICY_MOUNT_MODE_ENFORCE,
        observability_sink=http_events.append,
    )

    websocket_messages: list[dict[str, Any]] = []
    http_messages: list[dict[str, Any]] = []
    _run(
        websocket_adapter(
            websocket_scope,
            _receive_raises,
            _send_collector(websocket_messages),
        )
    )
    _run(http_adapter(http_scope, _receive_raises, _send_collector(http_messages)))

    assert websocket_state["scope"] is websocket_scope
    assert websocket_messages == []
    assert http_messages == []
    assert (
        websocket_events[0]["reason_code"]
        == "capability_policy_unknown_route_no_decision"
    )
    assert websocket_events[0]["reason_code"] == http_events[0]["reason_code"]
    assert websocket_events[0]["decision"] == http_events[0]["decision"]
    assert websocket_events[0]["route_template"] is None


def test_websocket_and_http_share_one_evaluation_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _classify_websocket_probe(monkeypatch)
    websocket_events: list[dict[str, Any]] = []
    http_events: list[dict[str, Any]] = []

    websocket_adapter = CapabilityPolicyAsgiAdapter(
        _unreachable_downstream(),
        runtime_posture=DENYING_POSTURE,
        mount_mode=CAPABILITY_POLICY_MOUNT_MODE_ENFORCE,
        observability_sink=websocket_events.append,
    )
    http_adapter = CapabilityPolicyAsgiAdapter(
        _unreachable_downstream(),
        runtime_posture=DENYING_POSTURE,
        mount_mode=CAPABILITY_POLICY_MOUNT_MODE_ENFORCE,
        observability_sink=http_events.append,
    )

    _run(
        websocket_adapter(
            _websocket_scope(),
            _receive_raises,
            _send_collector([]),
        )
    )
    _run(http_adapter(_http_scope(), _receive_raises, _send_collector([])))

    websocket_event = dict(websocket_events[0])
    http_event = dict(http_events[0])
    differing = {"method", "path_observed", "route_template"}

    assert websocket_event["method"] == WEBSOCKET_ROUTE_METHOD
    assert http_event["method"] == "PATCH"
    assert {
        key: value
        for key, value in websocket_event.items()
        if key not in differing
    } == {key: value for key, value in http_event.items() if key not in differing}


def test_http_enforcement_behaviour_is_unchanged() -> None:
    messages: list[dict[str, Any]] = []
    deny_adapter = CapabilityPolicyAsgiAdapter(
        _unreachable_downstream(),
        runtime_posture=DENYING_POSTURE,
        mount_mode=CAPABILITY_POLICY_MOUNT_MODE_ENFORCE,
    )

    _run(deny_adapter(_http_scope(), _receive_raises, _send_collector(messages)))

    assert messages[0]["type"] == "http.response.start"
    assert messages[0]["status"] == DENIAL_RESPONSE_STATUS
    assert messages[1]["type"] == "http.response.body"
    assert messages[1]["body"] == DENIAL_RESPONSE_BODY

    downstream_state: dict[str, Any] = {}
    pass_messages: list[dict[str, Any]] = []
    scope = _http_scope()
    pass_adapter = CapabilityPolicyAsgiAdapter(
        _downstream_recorder(downstream_state),
        runtime_posture=PASSING_POSTURE,
        mount_mode=CAPABILITY_POLICY_MOUNT_MODE_ENFORCE,
    )

    _run(pass_adapter(scope, _receive_raises, _send_collector(pass_messages)))

    assert downstream_state["scope"] is scope
    assert pass_messages == []


@pytest.mark.parametrize(
    "scope_type",
    ["lifespan", "", "unknown_future_transport"],
)
def test_other_scope_types_still_pass_through_unevaluated(scope_type: str) -> None:
    downstream_state: dict[str, Any] = {}
    events: list[dict[str, Any]] = []
    messages: list[dict[str, Any]] = []
    scope: dict[str, Any] = {"type": scope_type}
    adapter = CapabilityPolicyAsgiAdapter(
        _downstream_recorder(downstream_state),
        runtime_posture=DENYING_POSTURE,
        mount_mode=CAPABILITY_POLICY_MOUNT_MODE_ENFORCE,
        observability_sink=events.append,
    )

    _run(adapter(scope, _receive_raises, _send_collector(messages)))

    assert downstream_state["scope"] is scope
    assert events == []
    assert messages == []


def test_websocket_method_token_is_owned_by_the_registry() -> None:
    assert capability_policy_asgi.WEBSOCKET_ROUTE_METHOD is (
        capability_route_registry.WEBSOCKET_ROUTE_METHOD
    )
    assert WEBSOCKET_ROUTE_METHOD == "WEBSOCKET"


def test_adapter_never_establishes_a_websocket() -> None:
    # The adapter may refuse a handshake; it may never establish, read, or write
    # a socket. Asserted over the source's string literals, which is the only
    # place an outbound ASGI message type can come from.
    tree = ast.parse(ADAPTER_SOURCE_PATH.read_text())
    string_literals = {
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    }

    assert "websocket.accept" not in string_literals
    assert "websocket.send" not in string_literals
    assert "websocket.receive" not in string_literals
    assert "websocket.close" in string_literals
