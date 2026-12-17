from __future__ import annotations

from collections.abc import Iterable
from typing import Any, cast

from ..repositories import commerce_catalog as commerce_catalog_repo
from ..schemas.storekit_product_matrix import (
    AppleStoreKitProductMatrixProjection,
    AppleStoreKitProductMappingProjection,
    AppleStoreKitProductType,
    AppleStoreKitProductTypeProjection,
    AppleStoreKitProviderEnvironment,
)


APPLE_STOREKIT_PRODUCT_TYPE_ORDER: tuple[AppleStoreKitProductType, ...] = (
    "membership_subscription",
    "course_purchase",
    "special_offer_purchase",
    "bundle_purchase",
)

_REQUIRED_MEMBERSHIP_PRODUCT_KEYS = ("membership:month", "membership:year")
_STORE_PRODUCT_TYPE_BY_PRODUCT_TYPE = {
    "membership_subscription": "auto_renewable_subscription",
    "course_purchase": "non_consumable",
    "special_offer_purchase": "non_consumable",
    "bundle_purchase": "non_consumable",
}


async def build_apple_storekit_product_matrix(
    *,
    provider_environment: AppleStoreKitProviderEnvironment = "sandbox",
) -> AppleStoreKitProductMatrixProjection:
    environment = _provider_environment(provider_environment)
    rows = (
        await commerce_catalog_repo.list_active_sellable_apple_storekit_product_matrix_rows(
            provider_environment=environment,
        )
    )
    rows_by_type: dict[AppleStoreKitProductType, list[dict[str, Any]]] = {
        product_type: [] for product_type in APPLE_STOREKIT_PRODUCT_TYPE_ORDER
    }
    for row in rows:
        product_type = _product_type(row.get("product_type"))
        rows_by_type[product_type].append(dict(row))

    groups = [
        _product_type_projection(
            product_type,
            rows_by_type[product_type],
            provider_environment=environment,
        )
        for product_type in APPLE_STOREKIT_PRODUCT_TYPE_ORDER
    ]
    product_ids = _unique_in_order(
        product_id
        for group in groups
        for product_id in group.queryable_product_ids
    )
    return AppleStoreKitProductMatrixProjection(
        provider_environment=environment,
        matrix_complete=all(group.status == "available" for group in groups),
        queryable_product_ids=product_ids,
        product_types=groups,
    )


def _product_type_projection(
    product_type: AppleStoreKitProductType,
    rows: list[dict[str, Any]],
    *,
    provider_environment: AppleStoreKitProviderEnvironment,
) -> AppleStoreKitProductTypeProjection:
    mappings: list[AppleStoreKitProductMappingProjection] = []
    missing_product_keys: list[str] = []
    seen_missing: set[str] = set()
    seen_product_keys: set[str] = set()

    for row in rows:
        product_key = _required_text(row.get("product_key"))
        seen_product_keys.add(product_key)
        if _is_queryable_mapping(row, product_type=product_type):
            mappings.append(
                _mapping_projection(
                    row,
                    product_type=product_type,
                    provider_environment=provider_environment,
                )
            )
            continue
        if product_key not in seen_missing:
            missing_product_keys.append(product_key)
            seen_missing.add(product_key)

    if product_type == "membership_subscription":
        for product_key in _REQUIRED_MEMBERSHIP_PRODUCT_KEYS:
            if product_key not in seen_product_keys and product_key not in seen_missing:
                missing_product_keys.append(product_key)
                seen_missing.add(product_key)

    if not mappings:
        unavailable_reason = (
            "no_active_sellable_catalog_products"
            if not rows
            else "apple_iap_mapping_missing"
        )
        return AppleStoreKitProductTypeProjection(
            product_type=product_type,
            status="unavailable",
            queryable_product_ids=[],
            mappings=[],
            missing_product_keys=missing_product_keys,
            unavailable_reason=unavailable_reason,
        )

    product_ids = _unique_in_order(
        mapping.provider_product_id for mapping in mappings
    )
    if missing_product_keys:
        return AppleStoreKitProductTypeProjection(
            product_type=product_type,
            status="partial",
            queryable_product_ids=product_ids,
            mappings=mappings,
            missing_product_keys=missing_product_keys,
            unavailable_reason="apple_iap_mapping_missing",
        )

    return AppleStoreKitProductTypeProjection(
        product_type=product_type,
        status="available",
        queryable_product_ids=product_ids,
        mappings=mappings,
        missing_product_keys=[],
        unavailable_reason=None,
    )


def _mapping_projection(
    row: dict[str, Any],
    *,
    product_type: AppleStoreKitProductType,
    provider_environment: AppleStoreKitProviderEnvironment,
) -> AppleStoreKitProductMappingProjection:
    return AppleStoreKitProductMappingProjection(
        mapping_id=_required_text(row.get("mapping_id")),
        product_key=_required_text(row.get("product_key")),
        product_type=product_type,
        target_kind=_required_text(row.get("target_kind")),
        target_id=_optional_text(row.get("target_id")),
        membership_interval=_optional_text(row.get("membership_interval")),
        provider_environment=provider_environment,
        provider_product_id=_required_text(row.get("provider_product_id")),
        store_product_type=_required_text(row.get("store_product_type")),
        amount_cents=_optional_int(row.get("amount_cents")),
        currency=_optional_text(row.get("currency")),
        product_version_hash=_optional_text(row.get("product_version_hash")),
        mapping_version_hash=_optional_text(row.get("mapping_version_hash")),
    )


def _is_queryable_mapping(
    row: dict[str, Any],
    *,
    product_type: AppleStoreKitProductType,
) -> bool:
    if _optional_text(row.get("mapping_id")) is None:
        return False
    if _optional_text(row.get("provider_product_id")) is None:
        return False
    if _optional_text(row.get("provider_price_id")) is not None:
        return False
    expected_store_product_type = _STORE_PRODUCT_TYPE_BY_PRODUCT_TYPE[product_type]
    if _optional_text(row.get("store_product_type")) != expected_store_product_type:
        return False
    return True


def _provider_environment(value: object) -> AppleStoreKitProviderEnvironment:
    normalized = str(value or "").strip()
    if normalized in {"sandbox", "production"}:
        return cast(AppleStoreKitProviderEnvironment, normalized)
    raise ValueError("provider_environment must be sandbox or production")


def _product_type(value: object) -> AppleStoreKitProductType:
    normalized = str(value or "").strip()
    if normalized in APPLE_STOREKIT_PRODUCT_TYPE_ORDER:
        return cast(AppleStoreKitProductType, normalized)
    raise ValueError("unsupported StoreKit product type")


def _required_text(value: object) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise ValueError("required StoreKit matrix value missing")
    return normalized


def _optional_text(value: object) -> str | None:
    normalized = str(value or "").strip()
    return normalized or None


def _optional_int(value: object) -> int | None:
    if value is None:
        return None
    return int(value)


def _unique_in_order(values: Iterable[object]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        normalized = str(value or "").strip()
        if not normalized or normalized in seen:
            continue
        result.append(normalized)
        seen.add(normalized)
    return result


__all__ = [
    "APPLE_STOREKIT_PRODUCT_TYPE_ORDER",
    "build_apple_storekit_product_matrix",
]
