from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from secrets import token_urlsafe
from typing import Any, Mapping
from urllib.parse import quote
from uuid import UUID, uuid4

from ..config import settings
from ..repositories import special_offer_share_links as share_links_repo
from . import special_offer_checkout_service, special_offer_closed_state


SHARE_LINK_TTL_DAYS = 30
_TOKEN_BYTES = 32
_CAMPAIGN_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")


@dataclass(frozen=True)
class CreatedSpecialOfferShareLink:
    row: Mapping[str, Any]
    token: str
    share_url: str
    # Cap the expiry shown to the teacher at the end of the offer window.
    valid_until: datetime | None = None


@dataclass(frozen=True)
class ResolvedSpecialOfferShareLink:
    row: Mapping[str, Any]
    special_offer_id: str
    campaign_id: str
    referrer_user_id: str


# Supply display messages for link failures at purchase time.
SHARE_LINK_NOT_FOUND_MESSAGE_SV = (
    "Länken till erbjudandet känns inte igen. Kontrollera att hela länken "
    "kom med, eller be läraren om en ny länk."
)
SHARE_LINK_INACTIVE_MESSAGE_SV = (
    "Länken till erbjudandet gäller inte längre. Be läraren om en ny länk."
)
SHARE_LINK_EXPIRED_MESSAGE_SV = (
    "Länken till erbjudandet har gått ut. Be läraren om en ny länk."
)


class SpecialOfferShareLinkError(Exception):
    def __init__(
        self,
        error_code: str,
        *,
        status_code: int = 400,
        message: str | None = None,
        special_offer_id: str | None = None,
    ) -> None:
        super().__init__(error_code)
        self.error_code = error_code
        self.status_code = status_code
        self.message = message
        # Resolve the offer behind a revoked or expired link for purchase checks.
        self.special_offer_id = special_offer_id


def _hash_token(token: str) -> str:
    normalized = str(token or "").strip()
    if not normalized:
        raise SpecialOfferShareLinkError(
            "special_offer_share_link_token_required",
            status_code=400,
        )
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _is_expired(row: Mapping[str, Any], *, now: datetime | None = None) -> bool:
    raw = row.get("expires_at")
    if not isinstance(raw, datetime):
        return True
    expires_at = raw if raw.tzinfo else raw.replace(tzinfo=timezone.utc)
    return expires_at <= (now or datetime.now(timezone.utc))


def public_offer_url(special_offer_id: str) -> str:
    base = (settings.frontend_base_url or "http://localhost:3000").rstrip("/")
    return f"{base}/offers/{quote(special_offer_id, safe='')}"


def _share_url(*, special_offer_id: str, token: str) -> str:
    return f"{public_offer_url(special_offer_id)}?offer_link={quote(token, safe='')}"


def _link_valid_until(
    expires_at: datetime,
    readiness: Mapping[str, Any],
) -> datetime:
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    campaign_ends_at = readiness.get(special_offer_closed_state.CAMPAIGN_ENDS_AT_KEY)
    if isinstance(campaign_ends_at, datetime):
        if campaign_ends_at.tzinfo is None:
            campaign_ends_at = campaign_ends_at.replace(tzinfo=timezone.utc)
        if campaign_ends_at < expires_at:
            return campaign_ends_at
    return expires_at


def _campaign_id_for_link(link_id: UUID) -> str:
    campaign_id = f"special_offer_share:{link_id.hex}"
    if _CAMPAIGN_ID_RE.fullmatch(campaign_id) is None:
        raise SpecialOfferShareLinkError(
            "special_offer_share_link_campaign_invalid",
            status_code=500,
        )
    return campaign_id


async def create_share_link(
    db: Any,
    *,
    special_offer_id: str | UUID,
    teacher_id: str | UUID,
) -> CreatedSpecialOfferShareLink:
    (
        offer,
        readiness,
        course_rows,
    ) = await special_offer_checkout_service._load_checkout_authority(
        db,
        special_offer_id=special_offer_id,
    )
    subject = special_offer_checkout_service._validate_checkout_subject(
        offer=offer,
        readiness=readiness,
        course_rows=course_rows,
    )

    normalized_teacher_id = str(teacher_id)
    if str(subject.teacher_id) != normalized_teacher_id:
        raise SpecialOfferShareLinkError(
            "special_offer_share_link_not_owned",
            status_code=403,
        )

    link_id = uuid4()
    token = token_urlsafe(_TOKEN_BYTES)
    expires_at = datetime.now(timezone.utc) + timedelta(days=SHARE_LINK_TTL_DAYS)
    row = await share_links_repo.create_share_link(
        link_id=link_id,
        token_hash=_hash_token(token),
        teacher_id=normalized_teacher_id,
        special_offer_id=str(subject.special_offer_id),
        campaign_id=_campaign_id_for_link(link_id),
        expires_at=expires_at,
    )
    stored_expires_at = row.get("expires_at")
    return CreatedSpecialOfferShareLink(
        row=row,
        token=token,
        share_url=_share_url(
            special_offer_id=str(subject.special_offer_id), token=token
        ),
        valid_until=_link_valid_until(
            (
                stored_expires_at
                if isinstance(stored_expires_at, datetime)
                else expires_at
            ),
            readiness,
        ),
    )


async def resolve_share_link_token(token: str) -> ResolvedSpecialOfferShareLink:
    row = await share_links_repo.get_share_link_by_token_hash(_hash_token(token))
    if row is None:
        raise SpecialOfferShareLinkError(
            "special_offer_share_link_not_found",
            status_code=404,
            message=SHARE_LINK_NOT_FOUND_MESSAGE_SV,
        )
    linked_offer_id = str(row.get("special_offer_id") or "").strip() or None
    if row.get("active") is not True or row.get("revoked_at") is not None:
        raise SpecialOfferShareLinkError(
            "special_offer_share_link_inactive",
            status_code=409,
            message=SHARE_LINK_INACTIVE_MESSAGE_SV,
            special_offer_id=linked_offer_id,
        )
    if _is_expired(row):
        raise SpecialOfferShareLinkError(
            "special_offer_share_link_expired",
            status_code=409,
            message=SHARE_LINK_EXPIRED_MESSAGE_SV,
            special_offer_id=linked_offer_id,
        )

    special_offer_id = str(row.get("special_offer_id") or "").strip()
    campaign_id = str(row.get("campaign_id") or "").strip()
    referrer_user_id = str(row.get("teacher_id") or "").strip()
    if not special_offer_id or not campaign_id or not referrer_user_id:
        raise SpecialOfferShareLinkError(
            "special_offer_share_link_invalid",
            status_code=409,
        )
    return ResolvedSpecialOfferShareLink(
        row=row,
        special_offer_id=special_offer_id,
        campaign_id=campaign_id,
        referrer_user_id=referrer_user_id,
    )


__all__ = [
    "CreatedSpecialOfferShareLink",
    "ResolvedSpecialOfferShareLink",
    "SHARE_LINK_EXPIRED_MESSAGE_SV",
    "SHARE_LINK_INACTIVE_MESSAGE_SV",
    "SHARE_LINK_NOT_FOUND_MESSAGE_SV",
    "SHARE_LINK_TTL_DAYS",
    "SpecialOfferShareLinkError",
    "create_share_link",
    "public_offer_url",
    "resolve_share_link_token",
]
