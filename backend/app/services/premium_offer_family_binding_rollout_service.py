from __future__ import annotations

import logging
from typing import Any

from ..repositories import intro_completion_special_offer_eligibilities as repo
from ..schemas.premium_offer_family_binding_rollout import (
    PremiumOfferFamilyBindingRolloutResponse,
)


logger = logging.getLogger(__name__)

ERROR_BINDING_NOT_ACTIVE = "premium_offer_family_binding_not_active"
ERROR_OFFER_MISMATCH = "premium_offer_family_binding_offer_mismatch"


class PremiumOfferFamilyBindingRolloutError(Exception):
    def __init__(
        self,
        code: str,
        *,
        status_code: int = 409,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(code)
        self.code = code
        self.status_code = status_code
        self.details = details or {}


async def set_binding_rollout_state(
    *,
    binding_id: str,
    next_rollout_state: str,
    expected_special_offer_id: str,
    operator_reason: str,
    operator_subject_id: str,
) -> PremiumOfferFamilyBindingRolloutResponse:
    """Promote or demote one active family binding, with an audit event.

    The expected offer id is a misfire guard: an operator who pastes the wrong
    binding id gets a 409 naming both offers rather than a silently promoted
    binding pointing at a different Special Offer.
    """

    existing = await repo.load_premium_offer_family_binding_by_id(
        binding_id=binding_id,
    )
    if existing is None or str(existing.get("binding_state")) != "active":
        raise PremiumOfferFamilyBindingRolloutError(
            ERROR_BINDING_NOT_ACTIVE,
            status_code=404 if existing is None else 409,
            details={
                "binding_id": binding_id,
                "binding_state": (
                    str(existing.get("binding_state")) if existing else None
                ),
            },
        )
    if str(existing.get("special_offer_id")) != expected_special_offer_id:
        raise PremiumOfferFamilyBindingRolloutError(
            ERROR_OFFER_MISMATCH,
            status_code=409,
            details={
                "binding_id": binding_id,
                "expected_special_offer_id": expected_special_offer_id,
                "bound_special_offer_id": str(existing.get("special_offer_id")),
            },
        )

    updated = await repo.set_premium_offer_family_binding_rollout_state(
        binding_id=binding_id,
        next_rollout_state=next_rollout_state,
        actor_subject_id=operator_subject_id,
        expected_special_offer_id=expected_special_offer_id,
        event_metadata={
            "runtime": "premium_offer_family_binding_rollout",
            "operator_reason": operator_reason,
            "operator_subject_id": operator_subject_id,
            "expected_special_offer_id": expected_special_offer_id,
        },
    )
    if updated is None:  # pragma: no cover - lost race with a deactivation
        raise PremiumOfferFamilyBindingRolloutError(
            ERROR_BINDING_NOT_ACTIVE,
            status_code=409,
            details={"binding_id": binding_id},
        )

    response = PremiumOfferFamilyBindingRolloutResponse(
        binding_id=str(updated["id"]),
        course_group_id=str(updated["course_group_id"]),
        special_offer_id=str(updated["special_offer_id"]),
        package_id=(
            str(updated["package_id"])
            if updated.get("package_id") is not None
            else None
        ),
        campaign_id=updated.get("campaign_id"),
        binding_state=str(updated["binding_state"]),
        previous_rollout_state=str(updated["previous_rollout_state"]),
        rollout_state=str(updated["rollout_state"]),
        changed=bool(updated["changed"]),
        event_id=updated.get("event_id"),
    )
    logger.info(
        "PREMIUM_OFFER_FAMILY_BINDING_ROLLOUT_CHANGED",
        extra={
            "binding_id": response.binding_id,
            "course_group_id": response.course_group_id,
            "special_offer_id": response.special_offer_id,
            "previous_rollout_state": response.previous_rollout_state,
            "rollout_state": response.rollout_state,
            "changed": response.changed,
            "operator_subject_id": operator_subject_id,
        },
    )
    return response


__all__ = [
    "ERROR_BINDING_NOT_ACTIVE",
    "ERROR_OFFER_MISMATCH",
    "PremiumOfferFamilyBindingRolloutError",
    "set_binding_rollout_state",
]
