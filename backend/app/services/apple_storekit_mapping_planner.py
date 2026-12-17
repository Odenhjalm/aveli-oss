from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Literal, cast

from ..repositories import commerce_catalog as commerce_catalog_repo
from . import apple_storekit_mapping_naming as naming


AppleStoreKitPlannerProductType = Literal[
    "course_purchase",
    "special_offer_purchase",
    "bundle_purchase",
]
AppleStoreKitProviderEnvironment = Literal["sandbox", "production"]

_PRODUCT_TYPE_ORDER: tuple[AppleStoreKitPlannerProductType, ...] = (
    "course_purchase",
    "special_offer_purchase",
    "bundle_purchase",
)
_EXPECTED_STORE_PRODUCT_TYPE = "non_consumable"


@dataclass(frozen=True)
class AppleStoreKitExpectedMappingPlan:
    product_key: str
    product_type: AppleStoreKitPlannerProductType
    target_id: str
    provider_environment: AppleStoreKitProviderEnvironment
    provider_product_id: str
    store_product_type: Literal["non_consumable"]
    version_hash: str | None
    amount_cents: int | None
    currency: str | None


@dataclass(frozen=True)
class AppleStoreKitMappingPlannerIssue:
    code: str
    product_key: str | None = None
    product_type: AppleStoreKitPlannerProductType | None = None
    mapping_id: str | None = None
    provider_product_id: str | None = None
    expected_provider_product_id: str | None = None
    detail: str | None = None


@dataclass(frozen=True)
class AppleStoreKitMappingPlannerReport:
    provider: Literal["apple_iap"]
    platform: Literal["ios"]
    provider_environment: AppleStoreKitProviderEnvironment
    expected: list[AppleStoreKitExpectedMappingPlan]
    missing: list[AppleStoreKitMappingPlannerIssue]
    stale: list[AppleStoreKitMappingPlannerIssue]
    duplicate: list[AppleStoreKitMappingPlannerIssue]
    unsafe: list[AppleStoreKitMappingPlannerIssue]
    inactive: list[AppleStoreKitMappingPlannerIssue]

    @property
    def has_blocking_issues(self) -> bool:
        return bool(
            self.missing
            or self.stale
            or self.duplicate
            or self.unsafe
            or self.inactive
        )


async def build_apple_storekit_mapping_plan(
    *,
    provider_environment: AppleStoreKitProviderEnvironment = "sandbox",
) -> AppleStoreKitMappingPlannerReport:
    environment = _provider_environment(provider_environment)
    rows = await commerce_catalog_repo.list_apple_storekit_mapping_planner_rows(
        provider_environment=environment,
    )
    return build_apple_storekit_mapping_plan_from_rows(
        rows,
        provider_environment=environment,
    )


def build_apple_storekit_mapping_plan_from_rows(
    rows: Iterable[Mapping[str, Any]],
    *,
    provider_environment: AppleStoreKitProviderEnvironment = "sandbox",
) -> AppleStoreKitMappingPlannerReport:
    environment = _provider_environment(provider_environment)
    expected: list[AppleStoreKitExpectedMappingPlan] = []
    missing: list[AppleStoreKitMappingPlannerIssue] = []
    stale: list[AppleStoreKitMappingPlannerIssue] = []
    duplicate: list[AppleStoreKitMappingPlannerIssue] = []
    unsafe: list[AppleStoreKitMappingPlannerIssue] = []
    inactive: list[AppleStoreKitMappingPlannerIssue] = []

    rows_by_product_key: dict[str, list[dict[str, Any]]] = {}
    for raw_row in rows:
        row = dict(raw_row)
        product_type = _optional_text(row.get("product_type"))
        if product_type not in _PRODUCT_TYPE_ORDER:
            continue
        product_key = _optional_text(row.get("product_key"))
        if product_key is None:
            unsafe.append(
                AppleStoreKitMappingPlannerIssue(
                    code="product_key_missing",
                    detail="catalog row is missing product_key",
                )
            )
            continue
        rows_by_product_key.setdefault(product_key, []).append(row)

    active_rows: list[dict[str, Any]] = []
    for product_key, product_rows in rows_by_product_key.items():
        source_row = product_rows[0]
        try:
            expected_plan = _expected_mapping(
                source_row,
                provider_environment=environment,
            )
        except ValueError as exc:
            unsafe.append(
                AppleStoreKitMappingPlannerIssue(
                    code="expected_mapping_unavailable",
                    product_key=product_key,
                    product_type=_issue_product_type(source_row),
                    detail=str(exc),
                )
            )
            continue

        expected.append(expected_plan)
        mapping_rows = [
            row for row in product_rows if _optional_text(row.get("mapping_id")) is not None
        ]
        if not mapping_rows:
            missing.append(
                AppleStoreKitMappingPlannerIssue(
                    code="apple_iap_mapping_missing",
                    product_key=product_key,
                    product_type=expected_plan.product_type,
                    expected_provider_product_id=expected_plan.provider_product_id,
                )
            )
            continue

        for mapping_row in mapping_rows:
            _collect_mapping_shape_issues(
                mapping_row,
                expected_plan=expected_plan,
                unsafe=unsafe,
            )
            if bool(mapping_row.get("mapping_active")):
                active_rows.append(mapping_row)
            if _mapping_inactive(mapping_row):
                inactive.append(
                    AppleStoreKitMappingPlannerIssue(
                        code="apple_iap_mapping_inactive",
                        product_key=product_key,
                        product_type=expected_plan.product_type,
                        mapping_id=_optional_text(mapping_row.get("mapping_id")),
                        provider_product_id=_optional_text(
                            mapping_row.get("provider_product_id")
                        ),
                        expected_provider_product_id=expected_plan.provider_product_id,
                    )
                )
                continue
            if not bool(mapping_row.get("mapping_active")):
                continue
            _collect_stale_mapping_issues(
                mapping_row,
                expected_plan=expected_plan,
                stale=stale,
            )

    duplicate.extend(_duplicate_active_mapping_issues(active_rows))

    return AppleStoreKitMappingPlannerReport(
        provider="apple_iap",
        platform="ios",
        provider_environment=environment,
        expected=expected,
        missing=missing,
        stale=stale,
        duplicate=duplicate,
        unsafe=unsafe,
        inactive=inactive,
    )


def _expected_mapping(
    row: Mapping[str, Any],
    *,
    provider_environment: AppleStoreKitProviderEnvironment,
) -> AppleStoreKitExpectedMappingPlan:
    product_type = _product_type(row.get("product_type"))
    product_key = _required_text(row.get("product_key"), label="product_key")
    target_id = _required_text(row.get("target_id"), label="target_id")
    amount_cents = _optional_int(row.get("source_amount_cents"))
    currency = _optional_text(row.get("source_currency"))
    version_hash: str | None = None

    if product_type == "course_purchase":
        _require_product_key(product_key, prefix="course", target_id=target_id)
        provider_product_id = naming.apple_course_product_id(target_id)
    elif product_type == "special_offer_purchase":
        _require_product_key(product_key, prefix="special_offer", target_id=target_id)
        version_hash = _required_text(
            row.get("source_version_hash") or row.get("product_version_hash"),
            label="special_offer_version_hash",
        )
        provider_product_id = naming.apple_special_offer_product_id(
            target_id,
            version_hash,
        )
    else:
        _require_product_key(product_key, prefix="bundle", target_id=target_id)
        version_hash = naming.bundle_version_hash(
            bundle_id=target_id,
            title=row.get("bundle_title"),
            price_amount_cents=amount_cents,
            currency=currency or "sek",
            course_ids=_course_ids(row.get("bundle_course_ids")),
        )
        provider_product_id = naming.apple_bundle_product_id(
            target_id,
            version_hash,
        )

    return AppleStoreKitExpectedMappingPlan(
        product_key=product_key,
        product_type=product_type,
        target_id=target_id,
        provider_environment=provider_environment,
        provider_product_id=provider_product_id,
        store_product_type=_EXPECTED_STORE_PRODUCT_TYPE,
        version_hash=version_hash,
        amount_cents=amount_cents,
        currency=currency,
    )


def _collect_mapping_shape_issues(
    row: Mapping[str, Any],
    *,
    expected_plan: AppleStoreKitExpectedMappingPlan,
    unsafe: list[AppleStoreKitMappingPlannerIssue],
) -> None:
    mapping_id = _optional_text(row.get("mapping_id"))
    product_id = _optional_text(row.get("provider_product_id"))
    if product_id is None:
        unsafe.append(
            _issue(
                "provider_product_id_missing",
                row,
                expected_plan=expected_plan,
                mapping_id=mapping_id,
            )
        )
    elif not naming.is_valid_apple_product_id(product_id):
        unsafe.append(
            _issue(
                "provider_product_id_invalid",
                row,
                expected_plan=expected_plan,
                mapping_id=mapping_id,
            )
        )
    if _optional_text(row.get("provider_price_id")) is not None:
        unsafe.append(
            _issue(
                "provider_price_id_must_be_null",
                row,
                expected_plan=expected_plan,
                mapping_id=mapping_id,
            )
        )
    if _optional_text(row.get("store_product_type")) != _EXPECTED_STORE_PRODUCT_TYPE:
        unsafe.append(
            _issue(
                "store_product_type_mismatch",
                row,
                expected_plan=expected_plan,
                mapping_id=mapping_id,
            )
        )


def _collect_stale_mapping_issues(
    row: Mapping[str, Any],
    *,
    expected_plan: AppleStoreKitExpectedMappingPlan,
    stale: list[AppleStoreKitMappingPlannerIssue],
) -> None:
    product_id = _optional_text(row.get("provider_product_id"))
    mapping_id = _optional_text(row.get("mapping_id"))
    if product_id != expected_plan.provider_product_id:
        stale.append(
            _issue(
                "provider_product_id_stale",
                row,
                expected_plan=expected_plan,
                mapping_id=mapping_id,
            )
        )
    if expected_plan.version_hash is not None:
        mapping_version_hash = _optional_text(row.get("mapping_version_hash"))
        if mapping_version_hash != expected_plan.version_hash:
            stale.append(
                _issue(
                    "version_hash_stale",
                    row,
                    expected_plan=expected_plan,
                    mapping_id=mapping_id,
                )
            )
    mapping_amount = _optional_int(row.get("amount_cents"))
    if (
        expected_plan.amount_cents is not None
        and mapping_amount is not None
        and mapping_amount != expected_plan.amount_cents
    ):
        stale.append(
            _issue(
                "amount_cents_stale",
                row,
                expected_plan=expected_plan,
                mapping_id=mapping_id,
            )
        )
    mapping_currency = _optional_text(row.get("currency"))
    if (
        expected_plan.currency is not None
        and mapping_currency is not None
        and mapping_currency.lower() != expected_plan.currency.lower()
    ):
        stale.append(
            _issue(
                "currency_stale",
                row,
                expected_plan=expected_plan,
                mapping_id=mapping_id,
            )
        )


def _duplicate_active_mapping_issues(
    active_rows: Iterable[Mapping[str, Any]],
) -> list[AppleStoreKitMappingPlannerIssue]:
    product_key_rows: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    provider_product_rows: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for row in active_rows:
        product_key = _optional_text(row.get("product_key"))
        provider_product_id = _optional_text(row.get("provider_product_id"))
        if product_key is not None:
            product_key_rows[product_key].append(row)
        if provider_product_id is not None:
            provider_product_rows[provider_product_id].append(row)

    issues: list[AppleStoreKitMappingPlannerIssue] = []
    for product_key, rows in product_key_rows.items():
        if len(rows) <= 1:
            continue
        issues.append(
            AppleStoreKitMappingPlannerIssue(
                code="duplicate_active_product_mapping",
                product_key=product_key,
                product_type=_issue_product_type(rows[0]),
                detail=f"{len(rows)} active Apple mappings exist for one product_key",
            )
        )
    for provider_product_id, rows in provider_product_rows.items():
        product_keys = {
            product_key
            for row in rows
            if (product_key := _optional_text(row.get("product_key"))) is not None
        }
        if len(product_keys) <= 1:
            continue
        issues.append(
            AppleStoreKitMappingPlannerIssue(
                code="duplicate_active_provider_product_id",
                provider_product_id=provider_product_id,
                detail=(
                    "active Apple provider product id is assigned to "
                    f"{len(product_keys)} product_keys"
                ),
            )
        )
    return issues


def _issue(
    code: str,
    row: Mapping[str, Any],
    *,
    expected_plan: AppleStoreKitExpectedMappingPlan,
    mapping_id: str | None,
) -> AppleStoreKitMappingPlannerIssue:
    return AppleStoreKitMappingPlannerIssue(
        code=code,
        product_key=expected_plan.product_key,
        product_type=expected_plan.product_type,
        mapping_id=mapping_id,
        provider_product_id=_optional_text(row.get("provider_product_id")),
        expected_provider_product_id=expected_plan.provider_product_id,
    )


def _mapping_inactive(row: Mapping[str, Any]) -> bool:
    return not bool(row.get("mapping_active")) or not bool(row.get("mapping_sellable"))


def _require_product_key(product_key: str, *, prefix: str, target_id: str) -> None:
    expected = f"{prefix}:{target_id}:purchase"
    if product_key != expected:
        raise ValueError(f"product_key must be {expected}")


def _course_ids(value: object) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    return [str(item) for item in cast(Iterable[object], value)]


def _provider_environment(value: object) -> AppleStoreKitProviderEnvironment:
    normalized = str(value or "").strip()
    if normalized in {"sandbox", "production"}:
        return cast(AppleStoreKitProviderEnvironment, normalized)
    raise ValueError("provider_environment must be sandbox or production")


def _product_type(value: object) -> AppleStoreKitPlannerProductType:
    normalized = str(value or "").strip()
    if normalized in _PRODUCT_TYPE_ORDER:
        return cast(AppleStoreKitPlannerProductType, normalized)
    raise ValueError("unsupported StoreKit planner product type")


def _issue_product_type(
    row: Mapping[str, Any],
) -> AppleStoreKitPlannerProductType | None:
    try:
        return _product_type(row.get("product_type"))
    except ValueError:
        return None


def _required_text(value: object, *, label: str) -> str:
    normalized = _optional_text(value)
    if normalized is None:
        raise ValueError(f"{label} is required")
    return normalized


def _optional_text(value: object) -> str | None:
    normalized = str(value or "").strip()
    return normalized or None


def _optional_int(value: object) -> int | None:
    if value is None:
        return None
    return int(value)


__all__ = [
    "AppleStoreKitExpectedMappingPlan",
    "AppleStoreKitMappingPlannerIssue",
    "AppleStoreKitMappingPlannerReport",
    "build_apple_storekit_mapping_plan",
    "build_apple_storekit_mapping_plan_from_rows",
]
