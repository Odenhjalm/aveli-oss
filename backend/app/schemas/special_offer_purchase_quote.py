from pydantic import BaseModel, ConfigDict, Field
from typing import Literal


class SpecialOfferPurchaseQuote(BaseModel):
    model_config = ConfigDict(extra="ignore")

    quote_id: str
    currency: str
    package_amount_cents: int = Field(ge=0)
    deduction_amount_cents: int = Field(ge=0)
    small_balance_credit_amount_cents: int = Field(default=0, ge=0)
    payable_amount_cents: int = Field(ge=0)
    owned_course_count: int = Field(ge=0)
    included_membership_days: int = Field(ge=0)
    formatted_package_price: str
    formatted_deduction: str
    formatted_small_balance_credit: str = "0 kr"
    formatted_payable_price: str
    all_courses_owned: bool = False
    owned_courses: list[dict] = Field(default_factory=list)


class EducationPackageQuoteV3(BaseModel):
    model_config=ConfigDict(extra='forbid')
    quote_id: str
    terms_version: Literal['education_package_v3']
    commerce_terms_hash: str
    currency: Literal['sek']
    package_amount_cents: int=Field(ge=0)
    deduction_amount_cents: int=Field(ge=0)
    small_balance_credit_amount_cents: int=Field(ge=0)
    payable_amount_cents: int=Field(ge=0)
    owned_course_count: int=Field(ge=0)
    owned_courses: list[dict]
    all_courses_owned: bool
    education_duration_months: Literal[9,12]
    included_membership_months: Literal[9,12]
    calendar_policy: Literal['utc_clamp_v1']
    membership_extension_policy: Literal['append_paid_coverage_v1']
    course_access_policy: Literal['retained_purchase_access_v1']
    formatted_package_price: str
    formatted_deduction: str
    formatted_small_balance_credit: str
    formatted_payable_price: str
