from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator, model_validator
from typing import Literal


class SpecialOfferBase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    price_amount_cents: int = Field(ge=1)
    price_currency: str = Field(default="sek", min_length=3, max_length=3)
    product_title: str | None = None
    product_description: str | None = None
    product_tagline: str | None = None

    @field_validator("price_currency")
    @classmethod
    def _validate_price_currency(cls, value: str) -> str:
        normalized = str(value or "").strip().lower()
        if len(normalized) != 3 or not normalized.isalpha():
            raise ValueError("price_currency must be a lowercase 3-letter code")
        return normalized


class SpecialOfferCreate(SpecialOfferBase):
    course_ids: list[UUID] = Field(default_factory=list)
    education_duration_months: StrictInt | None = None

    @field_validator('education_duration_months')
    @classmethod
    def _education_duration(cls, value):
        if value is not None and value not in (9,12):
            raise ValueError('membership_terms_invalid')
        return value

    @model_validator(mode='after')
    def _require_package_membership(self):
        from ..services.education_package_catalog_policy import membership_required
        if membership_required() and self.education_duration_months is None:
            raise ValueError('package_membership_terms_required')
        return self


class SpecialOfferUpdateCourses(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_ids: list[UUID] = Field(default_factory=list)


class SpecialOfferUpdatePrice(SpecialOfferBase):
    pass


class SpecialOfferCourse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_id: UUID
    position: int = Field(ge=1)


class SpecialOfferRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    teacher_id: UUID
    price_amount_cents: int = Field(ge=1)
    price_currency: str = Field(default="sek", min_length=3, max_length=3)
    product_title: str | None = None
    product_description: str | None = None
    product_tagline: str | None = None
    terms_version: Literal['education_package_v3'] | None = None
    education_duration_months: StrictInt | None = None
    included_membership_months: StrictInt | None = None
    course_group_id: UUID | None = Field(default=None, exclude=True)
    generation_ordinal: int | None = Field(default=None, exclude=True)
    state_hash: str = Field(min_length=64, max_length=64)
    prepared_state_hash: str | None = Field(default=None, exclude=True)
    prepared_at: datetime | None = None
    prepared_commerce_terms_hash: str | None = Field(default=None, exclude=True)
    commerce_prepared_at: datetime | None = Field(default=None, exclude=True)
    stripe_product_id: str | None = Field(default=None, exclude=True)
    active_stripe_price_id: str | None = Field(default=None, exclude=True)
    sellable: bool = False
    lifecycle_status: str = "draft"
    offer_class: str = Field(default="teacher_authored", exclude=True)
    courses: list[SpecialOfferCourse] = Field(default_factory=list)

    @model_validator(mode='after')
    def _education_terms_consistent(self):
        terms=(self.terms_version,self.education_duration_months,self.included_membership_months)
        if terms==(None,None,None): return self
        if self.terms_version!='education_package_v3' or self.education_duration_months not in (9,12) or self.included_membership_months!=self.education_duration_months:
            raise ValueError('membership_terms_invalid')
        return self


class SpecialOfferShareLinkResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    special_offer_id: UUID
    share_url: str
    expires_at: datetime


class TeacherActiveOfferLink(BaseModel):
    """Include an offer URL only when the active offer passes the studio link checks."""

    model_config = ConfigDict(extra="forbid")

    special_offer_id: UUID
    title: str
    status: Literal["verified", "unavailable"]
    status_text: str
    offer_url: str | None = None
    formatted_price: str | None = None
    reason_code: str | None = None

    @model_validator(mode="after")
    def _link_only_when_verified(self):
        if (self.status == "verified") != (self.offer_url is not None):
            raise ValueError("offer_url_requires_verified_status")
        return self


class TeacherActiveOfferLinksResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    checked_at: datetime
    items: list[TeacherActiveOfferLink]


__all__ = [
    "SpecialOfferBase",
    "SpecialOfferCourse",
    "SpecialOfferCreate",
    "SpecialOfferRead",
    "SpecialOfferShareLinkResponse",
    "SpecialOfferUpdateCourses",
    "SpecialOfferUpdatePrice",
    "TeacherActiveOfferLink",
    "TeacherActiveOfferLinksResponse",
]
