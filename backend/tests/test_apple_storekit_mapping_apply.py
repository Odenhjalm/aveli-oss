from __future__ import annotations

import inspect
from typing import Any

import pytest

from app.repositories import commerce_catalog
from app.services import (
    apple_storekit_mapping_apply as apply,
    apple_storekit_mapping_planner as planner,
)


pytestmark = pytest.mark.anyio("asyncio")

COURSE_PRODUCT_KEY = "course:33333333-3333-3333-3333-333333333333:purchase"
COURSE_PRODUCT_ID = "org.example.course.33333333333333333333333333333333"
STALE_MAPPING_ID = "11111111-1111-1111-1111-111111111111"
UNSAFE_MAPPING_ID = "22222222-2222-2222-2222-222222222222"


def _expected_course(
    *,
    provider_environment: planner.AppleStoreKitProviderEnvironment = "sandbox",
) -> planner.AppleStoreKitExpectedMappingPlan:
    return planner.AppleStoreKitExpectedMappingPlan(
        product_key=COURSE_PRODUCT_KEY,
        product_type="course_purchase",
        target_id="33333333-3333-3333-3333-333333333333",
        provider_environment=provider_environment,
        provider_product_id=COURSE_PRODUCT_ID,
        store_product_type="non_consumable",
        version_hash=None,
        amount_cents=9900,
        currency="sek",
    )


def _plan(
    *,
    provider_environment: planner.AppleStoreKitProviderEnvironment = "sandbox",
    expected: list[planner.AppleStoreKitExpectedMappingPlan] | None = None,
    stale: list[planner.AppleStoreKitMappingPlannerIssue] | None = None,
    unsafe: list[planner.AppleStoreKitMappingPlannerIssue] | None = None,
    duplicate: list[planner.AppleStoreKitMappingPlannerIssue] | None = None,
) -> planner.AppleStoreKitMappingPlannerReport:
    return planner.AppleStoreKitMappingPlannerReport(
        provider="apple_iap",
        platform="ios",
        provider_environment=provider_environment,
        expected=expected if expected is not None else [_expected_course()],
        missing=[],
        stale=stale or [],
        duplicate=duplicate or [],
        unsafe=unsafe or [],
        inactive=[],
    )


def _confirmed(product_id: str = COURSE_PRODUCT_ID):
    return apply.ConfirmedAppleStoreKitMapping(
        product_key=COURSE_PRODUCT_KEY,
        provider_product_id=product_id,
        app_store_connect_confirmed=True,
    )


async def test_apply_requires_explicit_confirmation(monkeypatch) -> None:
    called = False

    async def fake_apply(*args, **kwargs):
        nonlocal called
        called = True
        raise AssertionError("repository writer must not run")

    monkeypatch.setattr(
        apply.commerce_catalog_repo,
        "apply_apple_storekit_provider_mapping_changes",
        fake_apply,
    )

    with pytest.raises(
        apply.AppleStoreKitMappingApplyError,
        match="explicit App Store Connect confirmation",
    ):
        await apply.apply_confirmed_apple_storekit_mapping_plan(
            _plan(),
            operator_id="operator-user",
            confirmation="yes",
            confirmed_mappings=[_confirmed()],
        )

    assert called is False


async def test_apply_requires_operator_confirmed_deterministic_product_id(
    monkeypatch,
) -> None:
    called = False

    async def fake_apply(*args, **kwargs):
        nonlocal called
        called = True
        raise AssertionError("repository writer must not run")

    monkeypatch.setattr(
        apply.commerce_catalog_repo,
        "apply_apple_storekit_provider_mapping_changes",
        fake_apply,
    )

    with pytest.raises(
        apply.AppleStoreKitMappingApplyError,
        match="does not match deterministic plan",
    ):
        await apply.apply_confirmed_apple_storekit_mapping_plan(
            _plan(),
            operator_id="operator-user",
            confirmation=apply.APPLE_STOREKIT_MAPPING_APPLY_CONFIRMATION,
            confirmed_mappings=[_confirmed("org.example.course.wrong")],
        )

    assert called is False


async def test_apply_builds_idempotent_sandbox_upsert(monkeypatch) -> None:
    captured: dict[str, Any] = {}

    async def fake_apply(*, upserts, deactivate_mapping_ids, operator_id, confirmation_reference):
        captured["upserts"] = upserts
        captured["deactivate_mapping_ids"] = deactivate_mapping_ids
        captured["operator_id"] = operator_id
        captured["confirmation_reference"] = confirmation_reference
        return {"upserted": [{"id": "mapping-id"}], "deactivated": []}

    monkeypatch.setattr(
        apply.commerce_catalog_repo,
        "apply_apple_storekit_provider_mapping_changes",
        fake_apply,
    )

    report = await apply.apply_confirmed_apple_storekit_mapping_plan(
        _plan(),
        operator_id="operator-user",
        confirmation=apply.APPLE_STOREKIT_MAPPING_APPLY_CONFIRMATION,
        confirmed_mappings=[_confirmed()],
        activate_confirmed_sandbox_mappings=True,
    )

    assert captured["operator_id"] == "operator-user"
    assert captured["confirmation_reference"] == (
        apply.APPLE_STOREKIT_MAPPING_APPLY_CONFIRMATION
    )
    assert captured["deactivate_mapping_ids"] == []
    assert captured["upserts"] == [
        {
            "product_key": COURSE_PRODUCT_KEY,
            "provider_environment": "sandbox",
            "provider_product_id": COURSE_PRODUCT_ID,
            "store_product_type": "non_consumable",
            "amount_cents": 9900,
            "currency": "sek",
            "version_hash": None,
            "active": True,
            "sellable": True,
        }
    ]
    assert report.upserted_product_keys == [COURSE_PRODUCT_KEY]
    assert report.activated_product_keys == [COURSE_PRODUCT_KEY]


async def test_apply_does_not_auto_activate_production_mappings(monkeypatch) -> None:
    called = False

    async def fake_apply(*args, **kwargs):
        nonlocal called
        called = True
        raise AssertionError("repository writer must not run")

    monkeypatch.setattr(
        apply.commerce_catalog_repo,
        "apply_apple_storekit_provider_mapping_changes",
        fake_apply,
    )

    with pytest.raises(
        apply.AppleStoreKitMappingApplyError,
        match="production mappings cannot be auto-activated",
    ):
        await apply.apply_confirmed_apple_storekit_mapping_plan(
            _plan(
                provider_environment="production",
                expected=[_expected_course(provider_environment="production")],
            ),
            operator_id="operator-user",
            confirmation=apply.APPLE_STOREKIT_MAPPING_APPLY_CONFIRMATION,
            confirmed_mappings=[_confirmed()],
            activate_confirmed_sandbox_mappings=True,
        )

    assert called is False


async def test_apply_deactivates_explicit_stale_and_unsafe_mapping_ids(
    monkeypatch,
) -> None:
    captured: dict[str, Any] = {}

    async def fake_apply(*, upserts, deactivate_mapping_ids, operator_id, confirmation_reference):
        del operator_id, confirmation_reference
        captured["upserts"] = upserts
        captured["deactivate_mapping_ids"] = deactivate_mapping_ids
        return {"upserted": [], "deactivated": [{"id": mapping_id} for mapping_id in deactivate_mapping_ids]}

    monkeypatch.setattr(
        apply.commerce_catalog_repo,
        "apply_apple_storekit_provider_mapping_changes",
        fake_apply,
    )
    stale_issue = planner.AppleStoreKitMappingPlannerIssue(
        code="provider_product_id_stale",
        product_key=COURSE_PRODUCT_KEY,
        product_type="course_purchase",
        mapping_id=STALE_MAPPING_ID,
        provider_product_id="org.example.course.legacy",
        expected_provider_product_id=COURSE_PRODUCT_ID,
    )
    unsafe_issue = planner.AppleStoreKitMappingPlannerIssue(
        code="provider_price_id_must_be_null",
        product_key=COURSE_PRODUCT_KEY,
        product_type="course_purchase",
        mapping_id=UNSAFE_MAPPING_ID,
        provider_product_id=COURSE_PRODUCT_ID,
        expected_provider_product_id=COURSE_PRODUCT_ID,
    )

    with pytest.raises(
        apply.AppleStoreKitMappingApplyError,
        match="stale mappings",
    ):
        await apply.apply_confirmed_apple_storekit_mapping_plan(
            _plan(stale=[stale_issue], unsafe=[unsafe_issue]),
            operator_id="operator-user",
            confirmation=apply.APPLE_STOREKIT_MAPPING_APPLY_CONFIRMATION,
            confirmed_mappings=[_confirmed()],
            deactivate_unsafe_mapping_ids=[UNSAFE_MAPPING_ID],
        )

    report = await apply.apply_confirmed_apple_storekit_mapping_plan(
        _plan(stale=[stale_issue], unsafe=[unsafe_issue]),
        operator_id="operator-user",
        confirmation=apply.APPLE_STOREKIT_MAPPING_APPLY_CONFIRMATION,
        confirmed_mappings=[_confirmed()],
        deactivate_stale_mapping_ids=[STALE_MAPPING_ID],
        deactivate_unsafe_mapping_ids=[UNSAFE_MAPPING_ID],
    )

    assert captured["deactivate_mapping_ids"] == [
        STALE_MAPPING_ID,
        UNSAFE_MAPPING_ID,
    ]
    assert captured["upserts"][0]["product_key"] == COURSE_PRODUCT_KEY
    assert report.deactivated_mapping_ids == [STALE_MAPPING_ID, UNSAFE_MAPPING_ID]


async def test_apply_rejects_membership_mappings_before_writer(monkeypatch) -> None:
    called = False

    async def fake_apply(*args, **kwargs):
        nonlocal called
        called = True
        raise AssertionError("repository writer must not run")

    monkeypatch.setattr(
        apply.commerce_catalog_repo,
        "apply_apple_storekit_provider_mapping_changes",
        fake_apply,
    )

    with pytest.raises(
        apply.AppleStoreKitMappingApplyError,
        match="membership mappings are not managed here",
    ):
        await apply.apply_confirmed_apple_storekit_mapping_plan(
            _plan(),
            operator_id="operator-user",
            confirmation=apply.APPLE_STOREKIT_MAPPING_APPLY_CONFIRMATION,
            confirmed_mappings=[
                apply.ConfirmedAppleStoreKitMapping(
                    product_key="membership:month",
                    provider_product_id="org.example.membership.monthly",
                    app_store_connect_confirmed=True,
                )
            ],
        )

    assert called is False


async def test_apply_uses_phase_4b3_planner_before_writing(monkeypatch) -> None:
    calls: list[str] = []

    async def fake_plan(*, provider_environment):
        calls.append(f"plan:{provider_environment}")
        return _plan(provider_environment=provider_environment)

    async def fake_apply(*, upserts, deactivate_mapping_ids, operator_id, confirmation_reference):
        del upserts, deactivate_mapping_ids, operator_id, confirmation_reference
        calls.append("write")
        return {"upserted": [], "deactivated": []}

    monkeypatch.setattr(apply.planner, "build_apple_storekit_mapping_plan", fake_plan)
    monkeypatch.setattr(
        apply.commerce_catalog_repo,
        "apply_apple_storekit_provider_mapping_changes",
        fake_apply,
    )

    await apply.apply_confirmed_apple_storekit_mappings(
        provider_environment="sandbox",
        operator_id="operator-user",
        confirmation=apply.APPLE_STOREKIT_MAPPING_APPLY_CONFIRMATION,
        confirmed_mappings=[_confirmed()],
    )

    assert calls == ["plan:sandbox", "write"]


def test_dry_run_planner_remains_read_only() -> None:
    service_source = inspect.getsource(planner).lower()
    repo_source = inspect.getsource(
        planner.commerce_catalog_repo.list_apple_storekit_mapping_planner_rows
    ).lower()
    combined = f"{service_source}\n{repo_source}"

    for forbidden in ("insert into", "update ", "delete from"):
        assert forbidden not in combined


def test_repository_apply_path_is_update_or_insert_and_deactivate_scoped() -> None:
    source = inspect.getsource(
        commerce_catalog.apply_apple_storekit_provider_mapping_changes
    ).lower()

    assert "update app.commerce_provider_product_mappings" in source
    assert "insert into app.commerce_provider_product_mappings" in source
    assert "provider_product_id = %s" in source
    assert "provider_price_id is null" in source
    assert "product_key not like 'membership:" in source


def test_apply_slice_does_not_touch_purchase_execution_surfaces() -> None:
    source = inspect.getsource(apply).lower()

    for forbidden in (
        "prepare_native_purchase",
        "verify_apple",
        "settle_verified",
        "notification",
        "frontend",
    ):
        assert forbidden not in source
