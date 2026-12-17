
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

import pytest
from fastapi import HTTPException
from jose import JWTError

from app.auth import _decode_access_token, create_access_token
from app.routes import live_conversation_socket as socket_route
from app.routes.classrooms import classroom_live_conversation_socket_ticket
from app.services import live_conversation_socket_service as socket_service
from app.services import live_conversation_socket_tickets as tickets


CLASSROOM_ID = "12ad1506-7f24-59d0-a9bc-c2bb4af25d63"
OTHER_CLASSROOM_ID = "514c82c0-501d-5756-a772-e5bd53151248"
SUBJECT_ID = "b331f392-8c7b-54c8-9f5e-22fe335c9cc3"
GATHERING_ID = "1ea176bd-8413-5307-a654-dad27cf25525"

MARKER = socket_route.LIVE_CONVERSATION_SOCKET_SUBPROTOCOL


@pytest.fixture(autouse=True)
def _test_session_scope() -> Any:
    yield "live-conversation-socket-web-ticket"


@pytest.fixture(autouse=True)
def _temp_media_root() -> Any:
    yield None


@pytest.fixture(autouse=True)
def _local_supabase_registration_stub() -> Any:
    yield None


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


def _mint(
    *,
    subject_id: str = SUBJECT_ID,
    classroom_id: str = CLASSROOM_ID,
    expires_at: datetime | None = None,
) -> str:
    return tickets.create_conversation_socket_ticket(
        subject_id=subject_id,
        classroom_id=classroom_id,
        expires_at=expires_at or tickets.ticket_expires_at(),
    )


class _FakeWebSocket:
    """Just the surface the gate reads: headers and path params."""

    def __init__(
        self,
        *,
        headers: dict[str, str] | None = None,
        classroom_id: str = CLASSROOM_ID,
    ) -> None:
        self.query_params = {}
        self.headers = headers or {}
        self.path_params = {"classroom_id": classroom_id}




def test_a_ticket_validates_for_its_own_classroom_and_subject() -> None:
    expires_at = tickets.ticket_expires_at()
    grant = tickets.validate_conversation_socket_ticket(
        ticket=_mint(expires_at=expires_at),
        classroom_id=CLASSROOM_ID,
    )

    assert grant.subject_id == SUBJECT_ID
    assert grant.classroom_id == CLASSROOM_ID
    assert abs((grant.expires_at - expires_at).total_seconds()) < 1


def test_the_ttl_is_seconds_not_minutes() -> None:
    now = datetime.now(timezone.utc)
    assert tickets.ticket_expires_at(now=now) == now + timedelta(
        seconds=tickets.CONVERSATION_SOCKET_TICKET_TTL_SECONDS
    )
    assert tickets.CONVERSATION_SOCKET_TICKET_TTL_SECONDS == 90


def test_an_expired_ticket_is_refused() -> None:
    expired = _mint(
        expires_at=datetime.now(timezone.utc) - timedelta(seconds=1)
    )

    with pytest.raises(tickets.ConversationSocketTicketError):
        tickets.validate_conversation_socket_ticket(
            ticket=expired, classroom_id=CLASSROOM_ID
        )


def test_a_ticket_for_another_classroom_is_refused() -> None:
    with pytest.raises(tickets.ConversationSocketTicketError):
        tickets.validate_conversation_socket_ticket(
            ticket=_mint(classroom_id=OTHER_CLASSROOM_ID),
            classroom_id=CLASSROOM_ID,
        )


def test_a_tampered_ticket_is_refused() -> None:
    ticket = _mint()
    tampered = ticket[:-2] + ("AA" if not ticket.endswith("AA") else "BB")

    with pytest.raises(tickets.ConversationSocketTicketError):
        tickets.validate_conversation_socket_ticket(
            ticket=tampered, classroom_id=CLASSROOM_ID
        )


def test_an_access_token_is_refused_as_a_ticket() -> None:
    # The cross-use wall, direction one: the subject's real bearer credential
    # cannot be smuggled through the subprotocol.
    access_token = create_access_token(SUBJECT_ID)

    with pytest.raises(tickets.ConversationSocketTicketError):
        tickets.validate_conversation_socket_ticket(
            ticket=access_token, classroom_id=CLASSROOM_ID
        )


def test_a_ticket_is_refused_as_an_access_token() -> None:
    ticket = _mint()

    with pytest.raises(JWTError):
        _decode_access_token(ticket)


def test_the_ticket_gate_refusal_names_no_detail() -> None:
    try:
        tickets.validate_conversation_socket_ticket(
            ticket="not-a-ticket", classroom_id=CLASSROOM_ID
        )
    except tickets.ConversationSocketTicketError as refusal:
        assert "not-a-ticket" not in str(refusal)
    else:  # pragma: no cover
        raise AssertionError("an invalid ticket must be refused")


# --- The handshake gate -----------------------------------------------------


def _stub_identity(
    monkeypatch: pytest.MonkeyPatch,
    *,
    subject: dict[str, Any] | None = None,
    build_error: Exception | None = None,
    entry_error: Exception | None = None,
) -> dict[str, Any]:
    calls: dict[str, Any] = {"built_for": [], "entered_with": []}
    resolved_subject = subject or {"id": SUBJECT_ID, "role": "learner"}

    async def _fake_build(user_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        calls["built_for"].append(user_id)
        if build_error is not None:
            raise build_error
        return {"id": user_id, "role": "learner"}

    async def _fake_entry(current: dict[str, Any], request: Any) -> dict[str, Any]:
        calls["entered_with"].append(current)
        if entry_error is not None:
            raise entry_error
        return resolved_subject

    monkeypatch.setattr(socket_route, "_build_current_user", _fake_build)
    monkeypatch.setattr(socket_route, "require_app_entry", _fake_entry)
    return calls


def test_a_ticket_handshake_resolves_the_same_subject_and_echoes_the_marker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _stub_identity(monkeypatch)
    websocket = _FakeWebSocket(
        headers={"sec-websocket-protocol": f"{MARKER}, {_mint()}"}
    )

    answer = _run(socket_route.require_app_entry_websocket(websocket))

    assert answer.subject == {"id": SUBJECT_ID, "role": "learner"}
    assert answer.refusal_reason_code is None
    assert answer.accept_subprotocol == MARKER
    assert calls["built_for"] == [SUBJECT_ID]
    assert calls["entered_with"] == [{"id": SUBJECT_ID, "role": "learner"}]


def test_a_bearer_handshake_is_unchanged_and_echoes_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _fake_current_user(request: Any, token: str) -> dict[str, Any]:
        assert token == "bearer-token"
        return {"id": SUBJECT_ID, "role": "learner"}

    async def _fake_entry(current: dict[str, Any], request: Any) -> dict[str, Any]:
        return current

    monkeypatch.setattr(socket_route, "get_current_user", _fake_current_user)
    monkeypatch.setattr(socket_route, "require_app_entry", _fake_entry)
    websocket = _FakeWebSocket(headers={"authorization": "Bearer bearer-token"})

    answer = _run(socket_route.require_app_entry_websocket(websocket))

    assert answer.subject == {"id": SUBJECT_ID, "role": "learner"}
    assert answer.refusal_reason_code is None
    assert answer.accept_subprotocol is None


def test_the_bearer_header_wins_over_any_offered_subprotocol(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The bearer credential is the stronger, fresher statement; a subprotocol
    # beside it is never read as a credential.
    async def _fake_current_user(request: Any, token: str) -> dict[str, Any]:
        return {"id": SUBJECT_ID, "role": "learner"}

    async def _fake_entry(current: dict[str, Any], request: Any) -> dict[str, Any]:
        return current

    monkeypatch.setattr(socket_route, "get_current_user", _fake_current_user)
    monkeypatch.setattr(socket_route, "require_app_entry", _fake_entry)
    websocket = _FakeWebSocket(
        headers={
            "authorization": "Bearer bearer-token",
            "sec-websocket-protocol": f"{MARKER}, garbage",
        }
    )

    answer = _run(socket_route.require_app_entry_websocket(websocket))

    assert answer.subject is not None
    assert answer.accept_subprotocol is None


def test_a_handshake_with_neither_credential_is_unauthenticated() -> None:
    answer = _run(socket_route.require_app_entry_websocket(_FakeWebSocket()))

    assert answer.subject is None
    assert answer.refusal_reason_code == socket_service.REFUSAL_UNAUTHENTICATED


def test_a_ticket_without_the_marker_is_not_a_credential() -> None:
    websocket = _FakeWebSocket(
        headers={"sec-websocket-protocol": _mint()}
    )

    answer = _run(socket_route.require_app_entry_websocket(websocket))

    assert answer.subject is None
    assert answer.refusal_reason_code == socket_service.REFUSAL_UNAUTHENTICATED


def test_an_ambiguous_subprotocol_offer_is_refused_not_guessed_at() -> None:
    websocket = _FakeWebSocket(
        headers={"sec-websocket-protocol": f"{MARKER}, {_mint()}, {_mint()}"}
    )

    answer = _run(socket_route.require_app_entry_websocket(websocket))

    assert answer.subject is None
    assert answer.refusal_reason_code == socket_service.REFUSAL_UNAUTHENTICATED


def test_a_ticket_for_another_classrooms_route_is_unauthenticated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _stub_identity(monkeypatch)
    websocket = _FakeWebSocket(
        headers={"sec-websocket-protocol": f"{MARKER}, {_mint()}"},
        classroom_id=OTHER_CLASSROOM_ID,
    )

    answer = _run(socket_route.require_app_entry_websocket(websocket))

    assert answer.subject is None
    assert answer.refusal_reason_code == socket_service.REFUSAL_UNAUTHENTICATED
    # The invalid credential never reaches identity building.
    assert calls["built_for"] == []


def test_an_expired_ticket_handshake_is_unauthenticated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _stub_identity(monkeypatch)
    expired = _mint(
        expires_at=datetime.now(timezone.utc) - timedelta(seconds=1)
    )
    websocket = _FakeWebSocket(
        headers={"sec-websocket-protocol": f"{MARKER}, {expired}"}
    )

    answer = _run(socket_route.require_app_entry_websocket(websocket))

    assert answer.subject is None
    assert answer.refusal_reason_code == socket_service.REFUSAL_UNAUTHENTICATED
    assert calls["built_for"] == []


def test_a_ticket_for_a_vanished_subject_is_unauthenticated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_identity(
        monkeypatch, build_error=ValueError("Canonical auth user missing")
    )
    websocket = _FakeWebSocket(
        headers={"sec-websocket-protocol": f"{MARKER}, {_mint()}"}
    )

    answer = _run(socket_route.require_app_entry_websocket(websocket))

    assert answer.subject is None
    assert answer.refusal_reason_code == socket_service.REFUSAL_UNAUTHENTICATED


def test_a_ticket_subject_denied_app_entry_is_refused_as_the_bearer_would_be(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_identity(
        monkeypatch,
        entry_error=HTTPException(status_code=403, detail="app_entry_denied"),
    )
    websocket = _FakeWebSocket(
        headers={"sec-websocket-protocol": f"{MARKER}, {_mint()}"}
    )

    answer = _run(socket_route.require_app_entry_websocket(websocket))

    assert answer.subject is None
    assert answer.refusal_reason_code == socket_service.REFUSAL_APP_ENTRY_DENIED


# --- The accept echo --------------------------------------------------------


class _EchoTransport:
    """A transport double that records what accept was asked to select."""

    def __init__(self) -> None:
        self.accept_calls: list[str | None] = []
        self.close_calls: list[int] = []
        self._closed = asyncio.Event()

    async def accept(self, subprotocol: str | None = None) -> None:
        self.accept_calls.append(subprotocol)

    async def receive(self) -> dict[str, Any]:
        await self._closed.wait()
        return {"type": "websocket.disconnect", "code": 1006}

    async def close(self, code: int = 1000) -> None:
        self.close_calls.append(code)
        self._closed.set()


class _LiveProjection:
    def __init__(self) -> None:
        self.state = "live"
        self.gathering_id = GATHERING_ID


def _stub_live_state(monkeypatch: pytest.MonkeyPatch) -> None:
    class _StubLiveProjectionService:
        @staticmethod
        async def read_live_state_for_subject(
            classroom_id: str,
            *,
            user_id: str,
            subject_role: str | None = None,
        ) -> Any:
            return _LiveProjection()

    import app.services as services_package

    monkeypatch.setattr(
        services_package,
        "classroom_live_projection_service",
        _StubLiveProjectionService,
        raising=False,
    )


async def _establish_and_disconnect(
    transport: _EchoTransport, *, accept_subprotocol: str | None
) -> None:
    task = asyncio.create_task(
        socket_service.run_conversation_socket(
            transport,
            classroom_id=CLASSROOM_ID,
            subject={"id": SUBJECT_ID, "role": "learner"},
            registry=socket_service.ConversationSocketRegistry(),
            accept_subprotocol=accept_subprotocol,
        )
    )
    await asyncio.sleep(0)
    while not transport.accept_calls:
        await asyncio.sleep(0)
    await transport.close()
    await task


def test_a_ticket_establishment_echoes_the_marker_at_accept(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_live_state(monkeypatch)
    transport = _EchoTransport()

    _run(_establish_and_disconnect(transport, accept_subprotocol=MARKER))

    assert transport.accept_calls == [MARKER]


def test_a_bearer_establishment_accepts_exactly_as_before(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_live_state(monkeypatch)
    transport = _EchoTransport()

    _run(_establish_and_disconnect(transport, accept_subprotocol=None))

    assert transport.accept_calls == [None]


# --- The mint route ---------------------------------------------------------


def test_the_mint_binds_the_ticket_to_the_caller_and_the_route_classroom() -> None:
    response = _run(
        classroom_live_conversation_socket_ticket(
            classroom_id=UUID(CLASSROOM_ID),
            current={"id": SUBJECT_ID, "role": "learner"},
        )
    )

    assert response.token_type == "conversation_socket"
    grant = tickets.validate_conversation_socket_ticket(
        ticket=response.ticket, classroom_id=CLASSROOM_ID
    )
    assert grant.subject_id == SUBJECT_ID
    assert grant.classroom_id == CLASSROOM_ID
    # JWT `exp` carries whole seconds; the response carries the mint's own
    # datetime. Same moment, sub-second encoding difference.
    assert abs((response.expires_at - grant.expires_at).total_seconds()) < 1
    with pytest.raises(tickets.ConversationSocketTicketError):
        tickets.validate_conversation_socket_ticket(
            ticket=response.ticket, classroom_id=OTHER_CLASSROOM_ID
        )


def test_the_mint_is_rate_limited_per_subject() -> None:
    from fastapi import HTTPException

    from app.routes.classrooms import (
        _SOCKET_TICKET_RATE_LIMIT_MAX_MINTS,
        _socket_ticket_mints,
    )

    subject_id = "fe966f0e-0b66-586c-804c-f46531f200cd"
    _socket_ticket_mints.pop(subject_id, None)
    try:
        for _ in range(_SOCKET_TICKET_RATE_LIMIT_MAX_MINTS):
            _run(
                classroom_live_conversation_socket_ticket(
                    classroom_id=UUID(CLASSROOM_ID),
                    current={"id": subject_id, "role": "learner"},
                )
            )

        with pytest.raises(HTTPException) as refused:
            _run(
                classroom_live_conversation_socket_ticket(
                    classroom_id=UUID(CLASSROOM_ID),
                    current={"id": subject_id, "role": "learner"},
                )
            )
        assert refused.value.status_code == 429
        assert refused.value.detail == "socket_ticket_rate_limited"

        # Keyed on the subject: another learner is unaffected.
        other = _run(
            classroom_live_conversation_socket_ticket(
                classroom_id=UUID(CLASSROOM_ID),
                current={"id": SUBJECT_ID, "role": "learner"},
            )
        )
        assert other.token_type == "conversation_socket"
    finally:
        _socket_ticket_mints.pop(subject_id, None)
