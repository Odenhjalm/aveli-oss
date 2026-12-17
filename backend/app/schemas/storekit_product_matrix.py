from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


AppleStoreKitProviderEnvironment = Literal["sandbox", "production"]
AppleStoreKitProductType = Literal[
    "membership_subscription",
    "course_purchase",
    "special_offer_purchase",
    "bundle_purchase",
]
AppleStoreKitTargetKind = Literal["membership", "course", "special_offer", "bundle"]
AppleStoreKitStoreProductType = Literal[
    "auto_renewable_subscription",
    "non_consumable",
]
AppleStoreKitProductTypeStatus = Literal["available", "partial", "unavailable"]


class AppleStoreKitProductMappingProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mapping_id: str = Field(min_length=1)
    product_key: str = Field(min_length=1)
    product_type: AppleStoreKitProductType
    target_kind: AppleStoreKitTargetKind
    target_id: str | None = Field(default=None, min_length=1)
    membership_interval: Literal["month", "year"] | None = None
    provider_environment: AppleStoreKitProviderEnvironment
    provider_product_id: str = Field(min_length=1)
    store_product_type: AppleStoreKitStoreProductType
    amount_cents: int | None = Field(default=None, gt=0)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    product_version_hash: str | None = Field(default=None, min_length=64, max_length=64)
    mapping_version_hash: str | None = Field(default=None, min_length=64, max_length=64)


class AppleStoreKitProductTypeProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_type: AppleStoreKitProductType
    status: AppleStoreKitProductTypeStatus
    queryable_product_ids: list[str]
    mappings: list[AppleStoreKitProductMappingProjection]
    missing_product_keys: list[str]
    unavailable_reason: str | None = Field(default=None, min_length=1)


class AppleStoreKitProductMatrixProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: Literal["apple_iap"] = "apple_iap"
    platform: Literal["ios"] = "ios"
    provider_environment: AppleStoreKitProviderEnvironment
    matrix_complete: bool
    queryable_product_ids: list[str]
    product_types: list[AppleStoreKitProductTypeProjection]


__all__ = [
    "AppleStoreKitProductMatrixProjection",
    "AppleStoreKitProductMappingProjection",
    "AppleStoreKitProductType",
    "AppleStoreKitProductTypeProjection",
    "AppleStoreKitProviderEnvironment",
]
