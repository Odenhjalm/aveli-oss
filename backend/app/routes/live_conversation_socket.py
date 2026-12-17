
from __future__ import annotations

from dataclasses import dataclass
from functools import partial
from typing import Annotated, Any
from uuid import UUID

from fastapi import Depends, HTTPException, WebSocket

from ..auth import get_current_user, require_app_entry

from ..auth import _build_current_user
from ..services import live_conversation_intake_service
from ..services import live_conversation_reconnect_service
from ..services import live_conversation_socket_service
from ..services import live_conversation_socket_tickets


LIVE_CONVERSATION_SOCKET_ROUTE_TEMPLATE = "/classrooms/{classroom_id}/live/conversation"
LIVE_CONVERSATION_SOCKET_ROUTE_NAME = "live_conversation_socket"

LIVE_CONVERSATION_SOCKET_SUBPROTOCOL = "aveli.live-conversation.v1"


@dataclass(frozen=True, slots=True)
class AppEntryWebsocketSubject:
    """The app-entry gate's answer for one handshake."""

    subject: dict[str, Any] | None
    refusal_reason_code: str | None
    accept_subprotocol: str | None = None


def _bearer_token(websocket: WebSocket) -> str | None:
    header = websocket.headers.get("authorization") or ""
    scheme, _separator, token = header.partition(" ")
    if scheme.strip().lower() != "bearer":
        return None
    normalized = token.strip()
    return normalized or None


def _subprotocol_ticket(websocket: WebSocket) -> str | None:
    header = websocket.headers.get("sec-websocket-protocol") or ""
    offered = [item.strip() for item in header.split(",") if item.strip()]
    if LIVE_CONVERSATION_SOCKET_SUBPROTOCOL not in offered:
        return None
    candidates = [
        item for item in offered if item != LIVE_CONVERSATION_SOCKET_SUBPROTOCOL
    ]
    if len(candidates) != 1:
        return None
    return candidates[0]


async def _conversation_entry(websocket: WebSocket, current: dict) -> dict:
    lesson = websocket.query_params.get("live_lesson")
    if lesson is None:
        return await require_app_entry(current, None)
    from ..services import classroom_projection_service

    try:
        lesson_id = str(UUID(lesson))
    except ValueError as exc:
        raise HTTPException(403) from exc
    row = await classroom_projection_service.read_invited_lesson(
        str(current["id"]), lesson_id, str(websocket.path_params.get("classroom_id"))
    )
    if row is None:
        raise HTTPException(403)
    return {**current, "invited_gathering_id": lesson_id}


async def require_app_entry_websocket(
    websocket: WebSocket,
) -> AppEntryWebsocketSubject:
    token = _bearer_token(websocket)
    if token is not None:
        try:
            current = await get_current_user(None, token)
        except HTTPException:
            return AppEntryWebsocketSubject(
                subject=None,
                refusal_reason_code=(
                    live_conversation_socket_service.REFUSAL_UNAUTHENTICATED
                ),
            )
        try:
            subject = await _conversation_entry(websocket, current)
        except HTTPException:
            return AppEntryWebsocketSubject(
                subject=None,
                refusal_reason_code=(
                    live_conversation_socket_service.REFUSAL_APP_ENTRY_DENIED
                ),
            )
        return AppEntryWebsocketSubject(subject=subject, refusal_reason_code=None)

    ticket = _subprotocol_ticket(websocket)
    if ticket is None:
        return AppEntryWebsocketSubject(
            subject=None,
            refusal_reason_code=(
                live_conversation_socket_service.REFUSAL_UNAUTHENTICATED
            ),
        )
    try:
        grant = live_conversation_socket_tickets.validate_conversation_socket_ticket(
            ticket=ticket,
            classroom_id=str(websocket.path_params.get("classroom_id") or ""),
        )
    except live_conversation_socket_tickets.ConversationSocketTicketError:
        return AppEntryWebsocketSubject(
            subject=None,
            refusal_reason_code=(
                live_conversation_socket_service.REFUSAL_UNAUTHENTICATED
            ),
        )
    try:
        current = await _build_current_user(grant.subject_id, {})
    except ValueError:
        return AppEntryWebsocketSubject(
            subject=None,
            refusal_reason_code=(
                live_conversation_socket_service.REFUSAL_UNAUTHENTICATED
            ),
        )
    try:
        subject = await _conversation_entry(websocket, current)
    except HTTPException:
        return AppEntryWebsocketSubject(
            subject=None,
            refusal_reason_code=(
                live_conversation_socket_service.REFUSAL_APP_ENTRY_DENIED
            ),
        )
    return AppEntryWebsocketSubject(
        subject=subject,
        refusal_reason_code=None,
        accept_subprotocol=LIVE_CONVERSATION_SOCKET_SUBPROTOCOL,
    )


async def live_conversation_socket(
    websocket: WebSocket,
    classroom_id: UUID,
    app_entry: Annotated[
        AppEntryWebsocketSubject,
        Depends(require_app_entry_websocket),
    ],
) -> None:
    if app_entry.subject is None:
        await live_conversation_socket_service.refuse_conversation_socket(
            websocket,
            reason_code=(
                app_entry.refusal_reason_code
                or live_conversation_socket_service.REFUSAL_UNAUTHENTICATED
            ),
            classroom_id=str(classroom_id),
        )
        return

    cursor = live_conversation_reconnect_service.read_catch_up_cursor(
        websocket.query_params.get(
            live_conversation_reconnect_service.CONVERSATION_CATCH_UP_CURSOR_PARAM
        )
    )

    await live_conversation_socket_service.run_conversation_socket(
        websocket,
        classroom_id=str(classroom_id),
        subject=app_entry.subject,
        accept_subprotocol=app_entry.accept_subprotocol,
        intake=live_conversation_intake_service.take_in_message_intent,
        catch_up=partial(
            live_conversation_reconnect_service.catch_up_established_connection,
            cursor=cursor,
        ),
    )
