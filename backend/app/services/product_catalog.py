from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..repositories import commerce_catalog as commerce_catalog_repo


class ProductCatalogError(RuntimeError):
    """Raised when provider-neutral product catalog resolution fails closed."""


@dataclass(frozen=True)
class CatalogProviderMapping:
    id: str
    product_key: str
    provider: str
    provider_environment: str
    platform: str
    provider_product_id: str
    provider_price_id: str | None
    store_product_type: str
    amount_cents: int | None
    currency: str | None
    version_hash: str | None
    active: bool
    sellable: bool
    metadata: dict[str, Any]


@dataclass(frozen=True)
class CatalogProduct:
    product_key: str
    product_type: str
    target_kind: str
    target_id: str | None
    membership_interval: str | None
    version_hash: str | None
    active: bool
    sellable: bool
    metadata: dict[str, Any]


def _product_from_row(row: dict[str, Any] | None) -> CatalogProduct | None:
    if row is None:
        return None
    return CatalogProduct(
        product_key=str(row["product_key"]),
        product_type=str(row["product_type"]),
        target_kind=str(row["target_kind"]),
        target_id=str(row["target_id"]) if row.get("target_id") else None,
        membership_interval=(
            str(row["membership_interval"]) if row.get("membership_interval") else None
        ),
        version_hash=str(row["version_hash"]) if row.get("version_hash") else None,
        active=bool(row["active"]),
        sellable=bool(row["sellable"]),
        metadata=dict(row.get("metadata") or {}),
    )


def _mapping_from_row(row: dict[str, Any] | None) -> CatalogProviderMapping | None:
    if row is None:
        return None
    return CatalogProviderMapping(
        id=str(row["id"]),
        product_key=str(row["product_key"]),
        provider=str(row["provider"]),
        provider_environment=str(row["provider_environment"]),
        platform=str(row["platform"]),
        provider_product_id=str(row["provider_product_id"]),
        provider_price_id=(
            str(row["provider_price_id"]) if row.get("provider_price_id") else None
        ),
        store_product_type=str(row["store_product_type"]),
        amount_cents=(
            int(row["amount_cents"]) if row.get("amount_cents") is not None else None
        ),
        currency=str(row["currency"]) if row.get("currency") else None,
        version_hash=str(row["version_hash"]) if row.get("version_hash") else None,
        active=bool(row["active"]),
        sellable=bool(row["sellable"]),
        metadata=dict(row.get("metadata") or {}),
    )


async def get_product_by_key(
    product_key: str,
    *,
    require_active: bool = True,
) -> CatalogProduct:
    row = await commerce_catalog_repo.get_product_by_key(
        product_key,
        active_only=require_active,
    )
    product = _product_from_row(row)
    if product is None:
        raise ProductCatalogError("commerce_product_missing")
    return product


async def resolve_product_key_provider_mapping(
    *,
    product_key: str,
    provider: str,
    provider_environment: str,
    platform: str | None = None,
    require_sellable: bool = False,
) -> CatalogProviderMapping:
    row = await commerce_catalog_repo.get_active_provider_mapping_for_product_key(
        product_key,
        provider=provider,
        provider_environment=provider_environment,
        platform=platform,
    )
    mapping = _mapping_from_row(row)
    if mapping is None:
        raise ProductCatalogError("provider_product_mapping_missing")
    if require_sellable and not mapping.sellable:
        raise ProductCatalogError("provider_product_mapping_not_sellable")
    return mapping


async def resolve_provider_product_mapping(
    *,
    provider: str,
    provider_environment: str,
    provider_product_id: str,
    provider_price_id: str | None = None,
    platform: str | None = None,
    require_sellable: bool = False,
) -> CatalogProviderMapping:
    row = await commerce_catalog_repo.get_active_provider_mapping_by_provider_identity(
        commerce_catalog_repo.ProviderProductIdentity(
            provider=provider,
            provider_environment=provider_environment,
            provider_product_id=provider_product_id,
            provider_price_id=provider_price_id,
            platform=platform,
        )
    )
    mapping = _mapping_from_row(row)
    if mapping is None:
        raise ProductCatalogError("provider_product_mapping_missing")
    if require_sellable and not mapping.sellable:
        raise ProductCatalogError("provider_product_mapping_not_sellable")
    return mapping


async def resolve_provider_product_mapping_any_environment(
    *,
    provider: str,
    provider_product_id: str,
    provider_price_id: str | None = None,
    platform: str | None = None,
    require_sellable: bool = False,
) -> CatalogProviderMapping:
    rows = await commerce_catalog_repo.list_provider_mappings_by_provider_product_id(
        provider=provider,
        provider_product_id=provider_product_id,
        provider_price_id=provider_price_id,
        platform=platform,
        active_only=True,
    )
    mappings = [_mapping_from_row(row) for row in rows]
    resolved = [mapping for mapping in mappings if mapping is not None]
    if require_sellable:
        resolved = [mapping for mapping in resolved if mapping.sellable]
    if not resolved:
        raise ProductCatalogError("provider_product_mapping_missing")

    product_keys = {mapping.product_key for mapping in resolved}
    if len(product_keys) != 1:
        raise ProductCatalogError("provider_product_mapping_ambiguous")
    return resolved[0]


__all__ = [
    "CatalogProduct",
    "CatalogProviderMapping",
    "ProductCatalogError",
    "get_product_by_key",
    "resolve_product_key_provider_mapping",
    "resolve_provider_product_mapping_any_environment",
    "resolve_provider_product_mapping",
]
