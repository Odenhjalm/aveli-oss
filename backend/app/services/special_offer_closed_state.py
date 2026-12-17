
from __future__ import annotations

from typing import Any, Mapping

SPECIAL_OFFER_ARCHIVED = "special_offer_archived"
SPECIAL_OFFER_CAMPAIGN_ENDED = "special_offer_campaign_ended"
CLOSED_REASON_CODES = frozenset({SPECIAL_OFFER_ARCHIVED, SPECIAL_OFFER_CAMPAIGN_ENDED})

# Read the same closure facts from package and checkout projections.
CAMPAIGN_WINDOW_ELAPSED_KEY = "campaign_window_elapsed"
CAMPAIGN_ENDS_AT_KEY = "campaign_ends_at"
ARCHIVED_FROM_ACTIVE_KEY = "archived_from_active"

CLOSED_TITLE_SV = "Erbjudandet är avslutat"
CLOSED_BODY_SV = "Det här erbjudandet går inte längre att köpa."
CLOSED_MESSAGE_SV = f"{CLOSED_TITLE_SV}. {CLOSED_BODY_SV}"
CLOSED_PACKAGE_DESCRIPTION_SV = (
    "Erbjudandet är avslutat och går inte längre att köpa. "
    "Kurserna som ingick i paketet visas nedan."
)


def closed_reason(row: Mapping[str, Any] | None) -> str | None:
    """Return the closure code for a previously public offer, otherwise None."""
    if row is None:
        return None
    lifecycle_status = str(row.get("lifecycle_status") or "").strip().lower()
    if lifecycle_status == "archived" and row.get(ARCHIVED_FROM_ACTIVE_KEY) is True:
        return SPECIAL_OFFER_ARCHIVED
    if (
        lifecycle_status == "active"
        and row.get(CAMPAIGN_WINDOW_ELAPSED_KEY) is True
    ):
        return SPECIAL_OFFER_CAMPAIGN_ENDED
    return None


__all__ = [
    "ARCHIVED_FROM_ACTIVE_KEY",
    "CAMPAIGN_ENDS_AT_KEY",
    "CAMPAIGN_WINDOW_ELAPSED_KEY",
    "CLOSED_BODY_SV",
    "CLOSED_MESSAGE_SV",
    "CLOSED_PACKAGE_DESCRIPTION_SV",
    "CLOSED_REASON_CODES",
    "CLOSED_TITLE_SV",
    "SPECIAL_OFFER_ARCHIVED",
    "SPECIAL_OFFER_CAMPAIGN_ENDED",
    "closed_reason",
]
