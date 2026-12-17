"""Signed, recipient-bound opt-out for automated Aveli mail, including guests."""

from __future__ import annotations

import hashlib
import hmac
import re
from ipaddress import ip_address
from urllib.parse import urlsplit

from ..config import settings
from ..db import pool
from .intro_email_unsubscribe import (
    UNSUBSCRIBE_PATH,
    UnsubscribeKeyUnavailableError,
    unsubscribe_signing_key,
)
from .nyfiken_unsubscribe_service import address_digest

_PURPOSE = b"aveli.address-email-unsubscribe.v1"
_TOKEN = re.compile(r"a1\.([0-9a-f]{64})\.([0-9a-f]{64})")
_LOOKUP = "select 1 from app.email_opt_outs where address_digest = %s"


def _signature(digest: str) -> str:
    return hmac.new(
        unsubscribe_signing_key(_PURPOSE), bytes.fromhex(digest), hashlib.sha256
    ).hexdigest()


def _public_origin(url: str) -> bool:
    parsed = urlsplit(url)
    if parsed.port == 0 or any(char.isspace() for char in url):
        return False
    host = (parsed.hostname or "").rstrip(".").lower()
    if (
        parsed.scheme != "https"
        or not host
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path
        or parsed.query
        or parsed.fragment
    ):
        return False
    try:
        return ip_address(host).is_global
    except ValueError:
        return "." in host and not host.endswith(".localhost")


def unsubscribe_url(address: str) -> str:
    digest = address_digest(address)
    token = f"a1.{digest}.{_signature(digest)}"
    base = (settings.frontend_base_url or "http://localhost:3000").rstrip("/")
    if settings.cloud_runtime and not _public_origin(base):
        raise ValueError("a public HTTPS frontend URL is required for unsubscribe links")
    return f"{base}{UNSUBSCRIBE_PATH}?t={token}"


def digest_from_token(token: str) -> str | None:
    match = _TOKEN.fullmatch(token)
    if match is None:
        return None
    digest, signature = match.groups()
    try:
        expected = _signature(digest)
    except UnsubscribeKeyUnavailableError:
        return None
    return digest if hmac.compare_digest(expected, signature) else None


async def record_opt_out(digest: str) -> None:
    async with pool.connection() as conn:
        async with conn.transaction():
            await conn.execute(
                "insert into app.email_opt_outs (address_digest) values (%s) "
                "on conflict (address_digest) do nothing",
                (digest,),
            )


async def is_suppressed(address: str, *, conn=None) -> bool:
    if conn is None:
        async with pool.connection() as owned:
            return await is_suppressed(address, conn=owned)
    cursor = await conn.execute(_LOOKUP, (address_digest(address),))
    return await cursor.fetchone() is not None


def is_suppressed_sync(conn, address: str) -> bool:
    return conn.execute(_LOOKUP, (address_digest(address),)).fetchone() is not None
