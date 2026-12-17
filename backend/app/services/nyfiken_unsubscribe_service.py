from __future__ import annotations

import hashlib
import re
import secrets
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Protocol

from ..repositories.nyfiken_unsubscribe import NyfikenUnsubscribeRepository

PURPOSE = "nyfiken_winback"
_TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]{43}\Z")


class SuppressionRepository(Protocol):
    async def create_link(
        self, *, token_digest: str, address_digest: str, purpose: str
    ) -> None: ...

    async def record_opt_out(self, *, token_digest: str, purpose: str) -> bool: ...

    async def find_suppressed(
        self, *, address_digests, purpose: str
    ) -> frozenset[str]: ...


class NyfikenUnsubscribeError(ValueError):
    pass


@dataclass(frozen=True)
class IssuedUnsubscribeLink:
    # This bearer credential is process-owned. It must never enter logs,
    # tracked artifacts, screenshots, public issuer routes or database rows.
    token: str = field(repr=False)


def address_digest(address: str) -> str:
    normalized = str(address).strip().lower()
    parts = normalized.split(chr(64))
    if (
        len(parts) != 2
        or not all(parts)
        or len(normalized) > 320
        or any(character.isspace() for character in normalized)
    ):
        raise NyfikenUnsubscribeError("INVALID_RECIPIENT")
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


class NyfikenUnsubscribeService:
    def __init__(self, *, repository: SuppressionRepository | None = None) -> None:
        self.repository = (
            repository if repository is not None else NyfikenUnsubscribeRepository()
        )

    async def issue_link(self, address: str) -> IssuedUnsubscribeLink:
        digest = address_digest(address)
        token = secrets.token_urlsafe(32)
        await self.repository.create_link(
            token_digest=hashlib.sha256(token.encode("ascii")).hexdigest(),
            address_digest=digest,
            purpose=PURPOSE,
        )
        return IssuedUnsubscribeLink(token=token)

    async def opt_out(self, token: str) -> bool:
        if not isinstance(token, str) or _TOKEN_PATTERN.fullmatch(token) is None:
            return False
        return await self.repository.record_opt_out(
            token_digest=hashlib.sha256(token.encode("ascii")).hexdigest(),
            purpose=PURPOSE,
        )

    async def is_suppressed(self, address: str) -> bool:
        digest = address_digest(address)
        return digest in await self.repository.find_suppressed(
            address_digests=[digest], purpose=PURPOSE
        )

    async def require_eligible_recipient(self, address: str) -> None:
        """Necessary suppression gate, never consent or dispatch authority."""
        if await self.is_suppressed(address):
            raise NyfikenUnsubscribeError("RECIPIENT_SUPPRESSED")

    async def suppressed_account_ids(
        self, candidates: Mapping[str, str]
    ) -> frozenset[str]:
        """Return opaque IDs only; callers keep addresses process-owned."""
        by_account = {
            account_id: address_digest(address)
            for account_id, address in candidates.items()
        }
        suppressed = await self.repository.find_suppressed(
            address_digests=by_account.values(), purpose=PURPOSE
        )
        return frozenset(
            account_id
            for account_id, digest in by_account.items()
            if digest in suppressed
        )
