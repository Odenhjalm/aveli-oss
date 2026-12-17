from __future__ import annotations

from typing import Literal, Self

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    UUID4,
    field_validator,
    model_validator,
)

from .billing import SubscriptionInterval
from .purchase_event import PurchaseEventType, PurchasePlatform, PurchaseProvider


NativePurchasePlatform = Literal["ios", "android"]


class AppleIapPurchaseEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    flow_id: UUID4 | None = Field(default=None)
    product_id: str | None = Field(default=None, min_length=1)
    transaction_id: str | None = Field(default=None, min_length=1)
    original_transaction_id: str | None = Field(default=None, min_length=1)
    app_account_token: str | None = Field(default=None, min_length=1)
    signed_transaction_jws: str | None = Field(
        default=None,
        min_length=1,
        validation_alias=AliasChoices("signed_transaction_jws", "signedTransactionJws"),
    )
    receipt_data: str | None = Field(
        default=None,
        min_length=1,
        validation_alias=AliasChoices("receipt_data", "receiptData"),
    )
    raw_payload_reference: str | None = Field(default=None, min_length=1)
    event_type: PurchaseEventType = PurchaseEventType.purchase

    @field_validator(
        "product_id",
        "transaction_id",
        "original_transaction_id",
        "app_account_token",
        "signed_transaction_jws",
        "receipt_data",
        "raw_payload_reference",
    )
    @classmethod
    def _strip_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("value must not be blank")
        return stripped

    @model_validator(mode="after")
    def _require_storekit_verification_payload(self) -> Self:
        if self.receipt_data is None and self.signed_transaction_jws is None:
            raise ValueError("receipt_data or signed_transaction_jws is required")
        if self.signed_transaction_jws is None:
            missing = [
                field_name
                for field_name in (
                    "product_id",
                    "transaction_id",
                    "app_account_token",
                    "raw_payload_reference",
                )
                if getattr(self, field_name) is None
            ]
            if missing:
                raise ValueError(
                    f"{', '.join(missing)} required when signed_transaction_jws is absent"
                )
        return self


class GooglePlayBillingPurchaseEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    package_name: str = Field(min_length=1)
    product_id: str = Field(min_length=1)
    purchase_token: str = Field(min_length=1)
    obfuscated_external_account_id: str = Field(min_length=1)
    order_id: str | None = Field(default=None, min_length=1)
    linked_purchase_token: str | None = Field(default=None, min_length=1)
    raw_payload_reference: str = Field(min_length=1)
    event_type: PurchaseEventType = PurchaseEventType.purchase

    @field_validator(
        "package_name",
        "product_id",
        "purchase_token",
        "obfuscated_external_account_id",
        "order_id",
        "linked_purchase_token",
        "raw_payload_reference",
    )
    @classmethod
    def _strip_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("value must not be blank")
        return stripped


class NativeProviderEvidenceShape(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: PurchaseProvider
    platform: PurchasePlatform
    product_id: str = Field(min_length=1)
    product_key: str = Field(min_length=1)
    provider_event_id: str = Field(min_length=1)
    provider_transaction_id: str = Field(min_length=1)
    provider_original_transaction_id: str | None = Field(default=None, min_length=1)
    event_type: PurchaseEventType
    raw_payload_reference: str = Field(min_length=1)
    settleable: bool = False


class NativePurchaseVerificationResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: PurchaseProvider
    status: Literal[
        "disabled",
        "configuration_missing",
        "mapping_missing",
        "not_implemented",
        "verification_failed",
        "invalid",
        "expired",
        "revoked",
        "verified",
        "settled",
        "replayed",
    ]
    detail: str = Field(min_length=1)
    settleable: bool = False
    evidence_shape: NativeProviderEvidenceShape | None = None
    membership_active: bool | None = None
    membership_id: str | None = Field(default=None, min_length=1)
    order_id: str | None = Field(default=None, min_length=1)
    payment_id: str | None = Field(default=None, min_length=1)
    course_id: str | None = Field(default=None, min_length=1)
    enrollment_id: str | None = Field(default=None, min_length=1)
    intro_enrollment_count: int | None = Field(default=None, ge=0)


class NativePurchasePrepareRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_id: str | None = Field(default=None, min_length=1)
    membership_interval: SubscriptionInterval | None = None
    platform: NativePurchasePlatform

    @field_validator("course_id")
    @classmethod
    def _strip_course_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("course_id must not be blank")
        return stripped

    @model_validator(mode="after")
    def _require_exactly_one_product_target(self) -> Self:
        has_course = self.course_id is not None
        has_membership = self.membership_interval is not None
        if has_course == has_membership:
            raise ValueError("provide exactly one of course_id or membership_interval")
        return self


class NativePurchasePrepareResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_key: str = Field(min_length=1)
    provider_product_id: str = Field(min_length=1)
    app_account_token: str | None = Field(default=None, min_length=1)
    obfuscated_external_account_id: str | None = Field(default=None, min_length=1)
    purchase_context_id: str | None = Field(default=None, min_length=1)


__all__ = [
    "AppleIapPurchaseEvidence",
    "GooglePlayBillingPurchaseEvidence",
    "NativeProviderEvidenceShape",
    "NativePurchasePlatform",
    "NativePurchasePrepareRequest",
    "NativePurchasePrepareResponse",
    "NativePurchaseVerificationResult",
]
