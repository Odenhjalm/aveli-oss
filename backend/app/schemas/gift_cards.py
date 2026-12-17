"""Public contracts for product-bound gift cards; secrets never enter URLs."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

GiftKind = Literal["course", "special_offer"]
GiftStatus = Literal[
    "pending", "issued", "redeemed", "failed", "refunded", "review", "expired"
]


class GiftAvailability(BaseModel):
    available: bool
    title: str | None = None
    amount_cents: int | None = None
    currency: str | None = None
    included_membership_months: int = 0
    trio_amount_cents: int | None = None
    trio_terms_hash: str | None = None
    validity_months: int = 12
    terms_hash: str | None = None


class GiftCheckoutRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: GiftKind
    product_id: str = Field(min_length=1, max_length=255)
    terms_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    request_id: UUID


class GiftCheckoutResponse(BaseModel):
    order_id: UUID
    checkout_url: str | None = None
    status: GiftStatus


class GiftDeliveryCard(BaseModel):
    number: int
    status: GiftStatus
    code: str | None = Field(default=None, repr=False)
    email_state: Literal["queued", "sent", "unavailable"] | None = None


class GiftMailRequest(BaseModel):
    address: str = Field(min_length=3, max_length=254, repr=False)


class GiftOrderResponse(BaseModel):
    cards: list[GiftDeliveryCard] = Field(default_factory=list)
    buyer_email_state: Literal["queued", "sent", "unavailable"] | None = None
    order_id: UUID
    status: GiftStatus
    title: str
    amount_cents: int
    currency: str
    included_membership_months: int
    expires_at: datetime | None = None
    code: str | None = Field(default=None, repr=False)


class GiftRedeemRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(min_length=1, max_length=100, repr=False)


class GiftRedeemResponse(BaseModel):
    status: Literal["redeemed"] = "redeemed"
    title: str
    course_slug: str | None = None
    kind: GiftKind
    included_membership_months: int = 0
