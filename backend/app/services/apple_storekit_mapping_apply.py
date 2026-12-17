from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from ..repositories import commerce_catalog as commerce_catalog_repo
from . import apple_storekit_mapping_planner as planner


APPLE_STOREKIT_MAPPING_APPLY_CONFIRMATION = (
    "I_CONFIRM_THESE_APP_STORE_CONNECT_PRODUCTS_EXIST"
)


class AppleStoreKitMappingApplyError(ValueError):
    pass


@dataclass(frozen=True)
class ConfirmedAppleStoreKitMapping:
    product_key: str
    provider_product_id: str
    app_store_connect_confirmed: bool


@dataclass(frozen=True)
class AppleStoreKitMappingApplyReport:
    provider: Literal["apple_iap"]
    platform: Literal["ios"]
    provider_environment: planner.AppleStoreKitProviderEnvironment
    upserted_product_keys: list[str]
    deactivated_mapping_ids: list[str]
    activated_product_keys: list[str]
    repository_result: Mapping[str, object]


async def apply_confirmed_apple_storekit_mappings(
    *,
    provider_environment: planner.AppleStoreKitProviderEnvironment,
    operator_id: str,
    confirmation: str,
    confirmed_mappings: Sequence[ConfirmedAppleStoreKitMapping],
    deactivate_stale_mapping_ids: Sequence[str] = (),
    deactivate_unsafe_mapping_ids: Sequence[str] = (),
    activate_confirmed_sandbox_mappings: bool = False,
) -> AppleStoreKitMappingApplyReport:
    plan = await planner.build_apple_storekit_mapping_plan(
        provider_environment=provider_environment,
    )
    return await apply_confirmed_apple_storekit_mapping_plan(
        plan,
        operator_id=operator_id,
        confirmation=confirmation,
        confirmed_mappings=confirmed_mappings,
        deactivate_stale_mapping_ids=deactivate_stale_mapping_ids,
        deactivate_unsafe_mapping_ids=deactivate_unsafe_mapping_ids,
        activate_confirmed_sandbox_mappings=activate_confirmed_sandbox_mappings,
    )


async def apply_confirmed_apple_storekit_mapping_plan(
    plan: planner.AppleStoreKitMappingPlannerReport,
    *,
    operator_id: str,
    confirmation: str,
    confirmed_mappings: Sequence[ConfirmedAppleStoreKitMapping],
    deactivate_stale_mapping_ids: Sequence[str] = (),
    deactivate_unsafe_mapping_ids: Sequence[str] = (),
    activate_confirmed_sandbox_mappings: bool = False,
) -> AppleStoreKitMappingApplyReport:
    operator = _required_text(operator_id, label="operator_id")
    _require_confirmation(confirmation)
    if activate_confirmed_sandbox_mappings and plan.provider_environment == "production":
        raise AppleStoreKitMappingApplyError("production mappings cannot be auto-activated")

    expected_by_product_key = {entry.product_key: entry for entry in plan.expected}
    stale_ids = _issue_mapping_ids(plan.stale)
    unsafe_ids = _issue_mapping_ids(plan.unsafe)
    requested_stale_ids = _unique_required_ids(deactivate_stale_mapping_ids)
    requested_unsafe_ids = _unique_required_ids(deactivate_unsafe_mapping_ids)
    _require_known_ids(
        requested_stale_ids,
        known_ids=stale_ids,
        label="deactivate_stale_mapping_ids",
    )
    _require_known_ids(
        requested_unsafe_ids,
        known_ids=unsafe_ids,
        label="deactivate_unsafe_mapping_ids",
    )
    if plan.duplicate:
        raise AppleStoreKitMappingApplyError("duplicate active mappings must be resolved manually")

    confirmed_by_product_key = _confirmed_by_product_key(confirmed_mappings)
    upserts: list[dict[str, object]] = []
    for product_key, confirmed in confirmed_by_product_key.items():
        expected = expected_by_product_key.get(product_key)
        if expected is None:
            raise AppleStoreKitMappingApplyError(
                f"{product_key} is not an expected Apple StoreKit mapping"
            )
        if not confirmed.app_store_connect_confirmed:
            raise AppleStoreKitMappingApplyError(
                f"{product_key} is missing App Store Connect confirmation"
            )
        if confirmed.provider_product_id != expected.provider_product_id:
            raise AppleStoreKitMappingApplyError(
                f"{product_key} confirmed product id does not match deterministic plan"
            )
        _require_blocking_mapping_ids_selected(
            product_key,
            plan.stale,
            selected_ids=requested_stale_ids,
            label="stale",
        )
        _require_blocking_mapping_ids_selected(
            product_key,
            plan.unsafe,
            selected_ids=requested_unsafe_ids,
            label="unsafe",
        )
        active = (
            activate_confirmed_sandbox_mappings
            and plan.provider_environment == "sandbox"
        )
        upserts.append(
            {
                "product_key": expected.product_key,
                "provider_environment": expected.provider_environment,
                "provider_product_id": expected.provider_product_id,
                "store_product_type": expected.store_product_type,
                "amount_cents": expected.amount_cents,
                "currency": expected.currency,
                "version_hash": expected.version_hash,
                "active": active,
                "sellable": active,
            }
        )

    deactivation_ids = [*requested_stale_ids, *requested_unsafe_ids]
    if not upserts and not deactivation_ids:
        raise AppleStoreKitMappingApplyError("at least one confirmed apply action is required")

    repository_result = (
        await commerce_catalog_repo.apply_apple_storekit_provider_mapping_changes(
            upserts=upserts,
            deactivate_mapping_ids=deactivation_ids,
            operator_id=operator,
            confirmation_reference=confirmation,
        )
    )
    return AppleStoreKitMappingApplyReport(
        provider="apple_iap",
        platform="ios",
        provider_environment=plan.provider_environment,
        upserted_product_keys=[str(row["product_key"]) for row in upserts],
        deactivated_mapping_ids=deactivation_ids,
        activated_product_keys=[
            str(row["product_key"]) for row in upserts if bool(row["active"])
        ],
        repository_result=repository_result,
    )


def _require_confirmation(value: str) -> None:
    if value != APPLE_STOREKIT_MAPPING_APPLY_CONFIRMATION:
        raise AppleStoreKitMappingApplyError("explicit App Store Connect confirmation is required")


def _confirmed_by_product_key(
    confirmed_mappings: Sequence[ConfirmedAppleStoreKitMapping],
) -> dict[str, ConfirmedAppleStoreKitMapping]:
    by_product_key: dict[str, ConfirmedAppleStoreKitMapping] = {}
    for confirmed in confirmed_mappings:
        product_key = _required_text(confirmed.product_key, label="product_key")
        if product_key.startswith("membership:"):
            raise AppleStoreKitMappingApplyError("membership mappings are not managed here")
        if product_key in by_product_key:
            raise AppleStoreKitMappingApplyError(f"{product_key} is confirmed twice")
        provider_product_id = _required_text(
            confirmed.provider_product_id,
            label="provider_product_id",
        )
        by_product_key[product_key] = ConfirmedAppleStoreKitMapping(
            product_key=product_key,
            provider_product_id=provider_product_id,
            app_store_connect_confirmed=bool(confirmed.app_store_connect_confirmed),
        )
    return by_product_key


def _require_blocking_mapping_ids_selected(
    product_key: str,
    issues: Iterable[planner.AppleStoreKitMappingPlannerIssue],
    *,
    selected_ids: set[str],
    label: str,
) -> None:
    blocking_ids = {
        issue.mapping_id
        for issue in issues
        if issue.product_key == product_key and issue.mapping_id is not None
    }
    missing_ids = sorted(blocking_ids.difference(selected_ids))
    if missing_ids:
        raise AppleStoreKitMappingApplyError(
            f"{product_key} has {label} mappings that must be explicitly deactivated"
        )


def _issue_mapping_ids(
    issues: Iterable[planner.AppleStoreKitMappingPlannerIssue],
) -> set[str]:
    return {
        issue.mapping_id
        for issue in issues
        if issue.mapping_id is not None
    }


def _unique_required_ids(values: Sequence[str]) -> set[str]:
    result: set[str] = set()
    for value in values:
        normalized = _required_text(value, label="mapping_id")
        if normalized in result:
            raise AppleStoreKitMappingApplyError(f"{normalized} was provided twice")
        result.add(normalized)
    return result


def _require_known_ids(values: set[str], *, known_ids: set[str], label: str) -> None:
    unknown = sorted(values.difference(known_ids))
    if unknown:
        raise AppleStoreKitMappingApplyError(
            f"{label} contains ids not reported by the planner"
        )


def _required_text(value: object, *, label: str) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise AppleStoreKitMappingApplyError(f"{label} is required")
    return normalized


__all__ = [
    "APPLE_STOREKIT_MAPPING_APPLY_CONFIRMATION",
    "AppleStoreKitMappingApplyError",
    "AppleStoreKitMappingApplyReport",
    "ConfirmedAppleStoreKitMapping",
    "apply_confirmed_apple_storekit_mapping_plan",
    "apply_confirmed_apple_storekit_mappings",
]
