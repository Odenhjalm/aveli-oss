from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


PREMIUM_OFFER_FAMILY_BINDING_ROLLOUT_AUTHORITY = "premium_offer_family_binding_rollout"

PremiumOfferFamilyBindingRolloutTarget = Literal["dry_run", "write"]


class PremiumOfferFamilyBindingRolloutRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    next_rollout_state: PremiumOfferFamilyBindingRolloutTarget
    expected_special_offer_id: UUID
    operator_reason: str = Field(min_length=8, max_length=512)


class PremiumOfferFamilyBindingRolloutResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_authority: Literal["premium_offer_family_binding_rollout"] = (
        PREMIUM_OFFER_FAMILY_BINDING_ROLLOUT_AUTHORITY
    )
    binding_id: UUID
    course_group_id: UUID
    special_offer_id: UUID
    package_id: UUID | None = None
    campaign_id: str | None = None
    binding_state: str
    previous_rollout_state: str
    rollout_state: str
    changed: bool
    event_id: UUID | None = None


__all__ = [
    "PREMIUM_OFFER_FAMILY_BINDING_ROLLOUT_AUTHORITY",
    "PremiumOfferFamilyBindingRolloutRequest",
    "PremiumOfferFamilyBindingRolloutResponse",
    "PremiumOfferFamilyBindingRolloutTarget",
]
