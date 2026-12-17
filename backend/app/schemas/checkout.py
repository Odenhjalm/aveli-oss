from __future__ import annotations

from enum import Enum
from typing import Optional,Literal

from pydantic import BaseModel, model_validator

from .billing import SubscriptionInterval
from .marketing import MarketingConversionSignal
from .special_offer_purchase_quote import SpecialOfferPurchaseQuote,EducationPackageQuoteV3


class CheckoutType(str, Enum):
    course = "course"
    service = "service"
    subscription = "subscription"


class CheckoutCreateRequest(BaseModel):
    type: CheckoutType
    slug: Optional[str] = None
    interval: Optional[SubscriptionInterval] = None

    @model_validator(mode="after")
    def _validate_fields(self):
        if self.type in {CheckoutType.course, CheckoutType.service} and not self.slug:
            raise ValueError("slug is required for course and service checkouts")
        if self.type is CheckoutType.subscription and not self.interval:
            raise ValueError("interval is required for subscriptions")
        return self


class CheckoutCreateResponse(BaseModel):
    url: str
    session_id: Optional[str] = None
    order_id: Optional[str] = None
    price_quote: SpecialOfferPurchaseQuote | None = None


class SpecialOfferAcquisitionCheckoutRequest(BaseModel):
    marketing_signal: MarketingConversionSignal | None = None
    expected_quote_id: Optional[str] = None
    acquisition_intent_id: Optional[str] = None
    acquisition_intent_token: Optional[str] = None
    source_authority: Optional[str] = None
    eligibility_id: Optional[str] = None
    course_group_id: Optional[str] = None
    premium_offer_family_binding_id: Optional[str] = None
    special_offer_id: Optional[str] = None
    terms_version: Literal['education_package_v3'] | None = None
    channel_context: dict | None = None


class EducationCheckoutResponse(BaseModel):
    response_version: Literal['education_checkout_v1']='education_checkout_v1'
    kind: Literal['hosted','embedded','completed','pending']
    order_id: str
    attempt_id: str | None = None
    session_id: str | None = None
    checkout_url: str | None = None
    client_secret: str | None = None
    result_url: str
    price_quote: EducationPackageQuoteV3 | None = None

    @model_validator(mode='after')
    def _exclusive_checkout_surface(self):
        if self.kind!='pending' and (not self.attempt_id or self.price_quote is None): raise ValueError('Education launch needs frozen terms and attempt')
        if self.kind=='hosted' and (not self.checkout_url or self.client_secret or not self.session_id): raise ValueError('Hosted checkout needs URL/session only')
        if self.kind=='embedded' and (not self.client_secret or self.checkout_url or not self.session_id): raise ValueError('Embedded checkout needs secret/session only')
        if self.kind in ('completed','pending') and (self.checkout_url or self.client_secret): raise ValueError('Result-only checkout has no payable surface')
        return self
