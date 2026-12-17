from __future__ import annotations

from typing import Any, Mapping

from ..config import settings


def is_special_offer_checkout_available(readiness: Mapping[str, Any] | None) -> bool:
    """Shared fail-closed availability predicate for Special Offer checkout."""

    if not settings.special_offer_checkout_enabled or readiness is None:
        return False

    return (
        str(readiness.get("lifecycle_status") or "").strip().lower() == "active"
        and readiness.get("checkout_ready") is True
        and readiness.get("usable_selected_key_art", True) is True
        and readiness.get(
            "usable_customer_composite",
            readiness.get("image_current"),
        )
        is True
        and readiness.get(
            "usable_package_description",
            readiness.get("product_description_ready"),
        )
        is True
        and readiness.get("commerce_mapping_current", True) is True
        and bool(str(readiness.get("active_stripe_price_id") or "").strip())
    )


__all__ = ["is_special_offer_checkout_available"]
