
from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import re
from uuid import UUID

from psycopg.rows import dict_row

from ..config import settings
from ..db import pool
from . import notification_service
from .notification_contracts import EMAIL_CONSENT_OWNER_TYPES, email_consent_owner_type

logger = logging.getLogger(__name__)

UNSUBSCRIBE_PATH = "/api/communication/email-unsubscribe"
_TOKEN_PURPOSE = b"aveli.email-unsubscribe.v1"
_TOKEN_PATTERN = re.compile(r"[0-9a-f]{32}\.[A-Za-z0-9_-]{22}")
_DEFAULT_SIGNING_SECRET = "change-me"
_DEFAULT_FRONTEND_BASE_URL = "http://localhost:3000"


class UnsubscribeKeyUnavailableError(RuntimeError):
    """No usable signing key: the secret is empty, or it is the default in
    the cloud."""


def _cloud_runtime() -> bool:
    return settings.cloud_runtime


def unsubscribe_signing_key(purpose: bytes) -> bytes:
    secret = str(settings.jwt_secret or "")
    if not secret or (secret == _DEFAULT_SIGNING_SECRET and _cloud_runtime()):
        raise UnsubscribeKeyUnavailableError(
            "the unsubscribe link cannot be signed without JWT_SECRET"
        )
    return hmac.new(secret.encode("utf-8"), purpose, hashlib.sha256).digest()


def _mac(key: bytes, notification_bytes: bytes) -> str:
    digest = hmac.new(key, notification_bytes, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")[:22]


def issue_token(notification_id: str) -> str:
    """``{hex}.{mac}`` for one notification row. Raises
    `UnsubscribeKeyUnavailableError` when nothing can be signed."""
    notification_uuid = UUID(str(notification_id))
    return f"{notification_uuid.hex}.{_mac(unsubscribe_signing_key(_TOKEN_PURPOSE), notification_uuid.bytes)}"


def notification_id_from_token(token: str) -> str | None:
    """The notification id a token was signed for, or None.

    The shape is checked first, then the MAC — compared in constant time —
    and only then is the id read. Every failure is the same None.
    """
    if not isinstance(token, str) or _TOKEN_PATTERN.fullmatch(token) is None:
        return None
    try:
        key = unsubscribe_signing_key(_TOKEN_PURPOSE)
    except UnsubscribeKeyUnavailableError:
        return None
    hex_part, presented_mac = token.split(".")
    notification_bytes = bytes.fromhex(hex_part)
    if not hmac.compare_digest(_mac(key, notification_bytes), presented_mac):
        return None
    return str(UUID(bytes=notification_bytes))


def unsubscribe_url(notification_id: str) -> str:
    base = (settings.frontend_base_url or _DEFAULT_FRONTEND_BASE_URL).rstrip("/")
    return f"{base}{UNSUBSCRIBE_PATH}?t={issue_token(notification_id)}"


def list_unsubscribe_headers(url: str) -> dict[str, str]:
    if not str(url or "").startswith("https://"):
        return {}
    return {
        "List-Unsubscribe": f"<{url}>",
        "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
    }


def unsubscribable_types() -> frozenset[str]:
    return frozenset(EMAIL_CONSENT_OWNER_TYPES) | {"teacher_offer_campaign", "intro_offer_email"}


def preference_type(notification_type: str) -> str:
    if notification_type in {"teacher_offer_campaign", "intro_offer_email"}:
        return "offers"
    return email_consent_owner_type(notification_type)


async def apply_unsubscribe(notification_id: str) -> bool:
    """Say no to the intro letters for the notification row's account.

    False — and nothing written — for an unknown row, a type outside
    `unsubscribable_types`, or an account that is not active. Idempotent: a
    repeated POST writes the same answer again.
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                select n.user_id::text as user_id,
                       n.type,
                       coalesce(to_jsonb(s) ->> 'deletion_state', 'active')
                           as deletion_state
                  from app.notifications as n
                  join app.auth_subjects as s
                    on s.user_id = n.user_id
                 where n.id = %s::uuid
                """,
                (notification_id,),
            )
            row = await cur.fetchone()
        if (
            row is None
            or str(row["type"]) not in unsubscribable_types()
            or str(row["deletion_state"]) != "active"
        ):
            return False
        notification_type = str(row["type"])
        await notification_service.set_notification_preference(
            user_id=str(row["user_id"]),
            type=preference_type(notification_type),
            email_enabled=False,
            conn=conn,
        )
        await conn.commit()

    logger.info(
        "intro_email_unsubscribe_applied",
        extra={"intro_email_unsubscribe": {"type": notification_type}},
    )
    return True


__all__ = [
    "UNSUBSCRIBE_PATH",
    "UnsubscribeKeyUnavailableError",
    "apply_unsubscribe",
    "issue_token",
    "list_unsubscribe_headers",
    "notification_id_from_token",
    "unsubscribable_types",
    "unsubscribe_url",
]
