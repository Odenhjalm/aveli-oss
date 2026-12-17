
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping

from ..db import pool
from ..repositories import special_offers as special_offers_repo
from ..schemas.special_offers import (
    TeacherActiveOfferLink,
    TeacherActiveOfferLinksResponse,
)
from . import (
    discovery_projection_service,
    special_offer_closed_state,
    special_offer_share_link_service,
)

VERIFIED_TEXT_SV = "Aktivt. Alla kan öppna länken och köpa."
PAGE_UNAVAILABLE_TEXT_SV = (
    "Ingen länk visas eftersom erbjudandets sida inte går att öppna just nu."
)
PURCHASE_UNAVAILABLE_TEXT_SV = (
    "Ingen länk visas eftersom köp inte går att starta just nu."
)
UNTITLED_OFFER_SV = "Erbjudande utan rubrik"
CHECKOUT_UNAVAILABLE_REASON = "special_offer_checkout_unavailable"


def _unavailable(
    row: Mapping[str, Any], *, reason_code: str | None, status_text: str
) -> TeacherActiveOfferLink:
    return TeacherActiveOfferLink(
        special_offer_id=row["id"],
        title=str(row.get("product_title") or "").strip() or UNTITLED_OFFER_SV,
        status="unavailable",
        status_text=status_text,
        reason_code=reason_code,
    )


async def _verified_link(row: Mapping[str, Any]) -> TeacherActiveOfferLink:
    special_offer_id = str(row["id"])
    try:
        view = await discovery_projection_service.read_special_offer_package_view(
            special_offer_id,
            current_user=None,
        )
    except discovery_projection_service.DiscoveryProjectionError as exc:
        closed = exc.error_code in special_offer_closed_state.CLOSED_REASON_CODES
        return _unavailable(
            row,
            reason_code=exc.error_code,
            status_text=(
                special_offer_closed_state.CLOSED_MESSAGE_SV
                if closed
                else PAGE_UNAVAILABLE_TEXT_SV
            ),
        )

    item = view.item
    if not (
        item.readiness.ready_for_discovery
        and item.checkout_available
        and item.cta.enabled
    ):
        return _unavailable(
            row,
            reason_code=(
                item.cta.reason_code
                or item.readiness.blocked_reason
                or CHECKOUT_UNAVAILABLE_REASON
            ),
            status_text=PURCHASE_UNAVAILABLE_TEXT_SV,
        )

    return TeacherActiveOfferLink(
        special_offer_id=item.id,
        title=item.product_title,
        status="verified",
        status_text=VERIFIED_TEXT_SV,
        offer_url=special_offer_share_link_service.public_offer_url(special_offer_id),
        formatted_price=(
            item.price_quote.formatted_package_price
            if item.price_quote is not None
            else item.formatted_price
        ),
    )


async def read_teacher_active_offer_links(
    teacher_id: str,
) -> TeacherActiveOfferLinksResponse:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        rows = await special_offers_repo.list_teacher_active_special_offers(
            conn,
            teacher_id=teacher_id,
        )
    return TeacherActiveOfferLinksResponse(
        checked_at=datetime.now(timezone.utc),
        items=[await _verified_link(row) for row in rows],
    )


__all__ = ["read_teacher_active_offer_links"]
