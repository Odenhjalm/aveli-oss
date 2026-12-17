
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from jose import JWTError, jwt

from ..auth import decode_jwt, is_token_expired
from ..config import settings

CONVERSATION_SOCKET_TICKET_TOKEN_TYPE = "conversation_socket"
CONVERSATION_SOCKET_TICKET_TTL_SECONDS = 90


class ConversationSocketTicketError(Exception):

    def __init__(self, detail: str = "Invalid conversation socket ticket") -> None:
        super().__init__(detail)
        self.detail = detail


@dataclass(frozen=True, slots=True)
class ConversationSocketTicketGrant:
    subject_id: str
    classroom_id: str
    expires_at: datetime


def ticket_expires_at(*, now: datetime | None = None) -> datetime:
    current = now or datetime.now(timezone.utc)
    return current + timedelta(seconds=CONVERSATION_SOCKET_TICKET_TTL_SECONDS)


def _required_text(payload: dict[str, Any], key: str) -> str:
    value = str(payload.get(key) or "").strip()
    if not value:
        raise ConversationSocketTicketError()
    return value


def _normalized_uuid(value: str) -> str:
    try:
        return str(UUID(str(value or "").strip()))
    except (ValueError, AttributeError, TypeError) as exc:
        raise ConversationSocketTicketError() from exc


def _payload_exp_datetime(payload: dict[str, Any]) -> datetime:
    exp = payload.get("exp")
    if isinstance(exp, (int, float)):
        return datetime.fromtimestamp(exp, tz=timezone.utc)
    if isinstance(exp, datetime):
        return exp if exp.tzinfo else exp.replace(tzinfo=timezone.utc)
    raise ConversationSocketTicketError()


def create_conversation_socket_ticket(
    *,
    subject_id: str,
    classroom_id: str,
    expires_at: datetime,
) -> str:
    payload = {
        "token_type": CONVERSATION_SOCKET_TICKET_TOKEN_TYPE,
        "sub": _normalized_uuid(subject_id),
        "classroom_id": _normalized_uuid(classroom_id),
        "exp": expires_at,
    }
    _payload_exp_datetime(payload)
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def validate_conversation_socket_ticket(
    *,
    ticket: str,
    classroom_id: str,
    now: datetime | None = None,
) -> ConversationSocketTicketGrant:
    current = now or datetime.now(timezone.utc)
    try:
        payload = decode_jwt(ticket)
    except JWTError as exc:
        raise ConversationSocketTicketError() from exc
    if payload.get("token_type") != CONVERSATION_SOCKET_TICKET_TOKEN_TYPE:
        raise ConversationSocketTicketError()
    expires_at = _payload_exp_datetime(payload)
    if is_token_expired(payload, now=current):
        raise ConversationSocketTicketError("Expired conversation socket ticket")
    ticket_classroom_id = _normalized_uuid(_required_text(payload, "classroom_id"))
    if ticket_classroom_id != _normalized_uuid(classroom_id):
        raise ConversationSocketTicketError()
    return ConversationSocketTicketGrant(
        subject_id=_normalized_uuid(_required_text(payload, "sub")),
        classroom_id=ticket_classroom_id,
        expires_at=expires_at,
    )
