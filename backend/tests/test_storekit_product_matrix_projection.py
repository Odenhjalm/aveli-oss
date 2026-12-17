from __future__ import annotations

import inspect
from typing import Any

import pytest
from fastapi import HTTPException

from app import permissions
from app.main import app
from app.routes import operator as operator_routes
from app.schemas.storekit_product_matrix import AppleStoreKitProductMatrixProjection
from app.services import storekit_product_matrix


pytestmark = pytest.mark.anyio("asyncio")


@pytest.fixture(autouse=True)
def _clear_dependency_overrides():
    yield
    app.dependency_overrides.clear()


def _row(
    *,
    product_key: str,
    product_type: str,
    target_kind: str,
    provider_product_id: str | None = None,
    mapping_id: str | None = None,
    target_id: str | None = None,
    membership_interval: str | None = None,
    store_product_type: str | None = None,
    provider_price_id: str | None = None,
) -> dict[str, Any]:
    return {
        "product_key": product_key,
        "product_type": product_type,
        "target_kind": target_kind,
        "target_id": target_id,
        "membership_interval": membership_interval,
        "product_version_hash": None,
        "product_active": True,
        "product_sellable": True,
        "product_metadata": {},
        "mapping_id": mapping_id,
        "provider": "apple_iap" if mapping_id else None,
        "provider_environment": "sandbox" if mapping_id else None,
        "platform": "ios" if mapping_id else None,
        "provider_product_id": provider_product_id,
        "provider_price_id": provider_price_id,
        "store_product_type": store_product_type,
        "amount_cents": None,
        "currency": None,
        "mapping_version_hash": None,
        "mapping_active": bool(mapping_id),
        "mapping_sellable": bool(mapping_id),
        "mapping_metadata": {},
    }


def _by_type(matrix: AppleStoreKitProductMatrixProjection):
    return {group.product_type: group for group in matrix.product_types}


async def test_matrix_resolves_membership_and_marks_missing_non_membership_mappings(
    monkeypatch,
) -> None:
    async def fake_rows(*, provider_environment: str, conn=None):
        del conn
        assert provider_environment == "sandbox"
        return [
            _row(
                product_key="membership:month",
                product_type="membership_subscription",
                target_kind="membership",
                membership_interval="month",
                mapping_id="11111111-1111-1111-1111-111111111111",
                provider_product_id="org.example.membership.monthly",
                store_product_type="auto_renewable_subscription",
            ),
            _row(
                product_key="membership:year",
                product_type="membership_subscription",
                target_kind="membership",
                membership_interval="year",
                mapping_id="22222222-2222-2222-2222-222222222222",
                provider_product_id="org.example.membership.annual",
                store_product_type="auto_renewable_subscription",
            ),
            _row(
                product_key="course:33333333-3333-3333-3333-333333333333:purchase",
                product_type="course_purchase",
                target_kind="course",
                target_id="33333333-3333-3333-3333-333333333333",
            ),
            _row(
                product_key=(
                    "special_offer:44444444-4444-4444-4444-444444444444:purchase"
                ),
                product_type="special_offer_purchase",
                target_kind="special_offer",
                target_id="44444444-4444-4444-4444-444444444444",
            ),
            _row(
                product_key="bundle:55555555-5555-5555-5555-555555555555:purchase",
                product_type="bundle_purchase",
                target_kind="bundle",
                target_id="55555555-5555-5555-5555-555555555555",
            ),
        ]

    monkeypatch.setattr(
        storekit_product_matrix.commerce_catalog_repo,
        "list_active_sellable_apple_storekit_product_matrix_rows",
        fake_rows,
    )

    matrix = await storekit_product_matrix.build_apple_storekit_product_matrix()

    groups = _by_type(matrix)
    assert matrix.provider == "apple_iap"
    assert matrix.platform == "ios"
    assert matrix.provider_environment == "sandbox"
    assert matrix.matrix_complete is False
    assert matrix.queryable_product_ids == [
        "org.example.membership.monthly",
        "org.example.membership.annual",
    ]
    assert groups["membership_subscription"].status == "available"
    assert groups["membership_subscription"].queryable_product_ids == [
        "org.example.membership.monthly",
        "org.example.membership.annual",
    ]
    assert groups["course_purchase"].status == "unavailable"
    assert groups["course_purchase"].missing_product_keys == [
        "course:33333333-3333-3333-3333-333333333333:purchase"
    ]
    assert groups["course_purchase"].queryable_product_ids == []
    assert groups["special_offer_purchase"].status == "unavailable"
    assert groups["special_offer_purchase"].missing_product_keys == [
        "special_offer:44444444-4444-4444-4444-444444444444:purchase"
    ]
    assert groups["bundle_purchase"].status == "unavailable"
    assert groups["bundle_purchase"].missing_product_keys == [
        "bundle:55555555-5555-5555-5555-555555555555:purchase"
    ]


async def test_matrix_uses_catalog_authoritative_non_membership_product_ids(
    monkeypatch,
) -> None:
    async def fake_rows(*, provider_environment: str, conn=None):
        del conn
        assert provider_environment == "production"
        return [
            _row(
                product_key="membership:month",
                product_type="membership_subscription",
                target_kind="membership",
                membership_interval="month",
                mapping_id="11111111-1111-1111-1111-111111111111",
                provider_product_id="catalog.membership.monthly",
                store_product_type="auto_renewable_subscription",
            ),
            _row(
                product_key="membership:year",
                product_type="membership_subscription",
                target_kind="membership",
                membership_interval="year",
                mapping_id="22222222-2222-2222-2222-222222222222",
                provider_product_id="catalog.membership.annual",
                store_product_type="auto_renewable_subscription",
            ),
            _row(
                product_key="course:33333333-3333-3333-3333-333333333333:purchase",
                product_type="course_purchase",
                target_kind="course",
                target_id="33333333-3333-3333-3333-333333333333",
                mapping_id="33333333-3333-3333-3333-333333333333",
                provider_product_id="catalog.course.333",
                store_product_type="non_consumable",
            ),
            _row(
                product_key=(
                    "special_offer:44444444-4444-4444-4444-444444444444:purchase"
                ),
                product_type="special_offer_purchase",
                target_kind="special_offer",
                target_id="44444444-4444-4444-4444-444444444444",
                mapping_id="44444444-4444-4444-4444-444444444444",
                provider_product_id="catalog.offer.444",
                store_product_type="non_consumable",
            ),
            _row(
                product_key="bundle:55555555-5555-5555-5555-555555555555:purchase",
                product_type="bundle_purchase",
                target_kind="bundle",
                target_id="55555555-5555-5555-5555-555555555555",
                mapping_id="55555555-5555-5555-5555-555555555555",
                provider_product_id="catalog.bundle.555",
                store_product_type="non_consumable",
            ),
        ]

    monkeypatch.setattr(
        storekit_product_matrix.commerce_catalog_repo,
        "list_active_sellable_apple_storekit_product_matrix_rows",
        fake_rows,
    )

    matrix = await storekit_product_matrix.build_apple_storekit_product_matrix(
        provider_environment="production",
    )

    assert matrix.matrix_complete is True
    assert matrix.queryable_product_ids == [
        "catalog.membership.monthly",
        "catalog.membership.annual",
        "catalog.course.333",
        "catalog.offer.444",
        "catalog.bundle.555",
    ]
    groups = _by_type(matrix)
    assert groups["course_purchase"].mappings[0].provider_product_id == (
        "catalog.course.333"
    )
    assert groups["special_offer_purchase"].mappings[0].provider_product_id == (
        "catalog.offer.444"
    )
    assert groups["bundle_purchase"].mappings[0].provider_product_id == (
        "catalog.bundle.555"
    )


async def test_operator_storekit_matrix_route_is_admin_read_only(
    async_client,
    monkeypatch,
) -> None:
    async def fake_admin():
        return {"id": "admin-user-id", "role": "admin"}

    async def fake_matrix(*, provider_environment: str):
        assert provider_environment == "production"
        return AppleStoreKitProductMatrixProjection(
            provider_environment="production",
            matrix_complete=False,
            queryable_product_ids=[],
            product_types=[],
        )

    app.dependency_overrides[permissions.require_admin] = fake_admin
    monkeypatch.setattr(
        operator_routes.storekit_product_matrix,
        "build_apple_storekit_product_matrix",
        fake_matrix,
    )

    response = await async_client.get(
        "/operator/storekit/apple-product-matrix?provider_environment=production",
    )

    assert response.status_code == 200, response.text
    assert response.json() == {
        "provider": "apple_iap",
        "platform": "ios",
        "provider_environment": "production",
        "matrix_complete": False,
        "queryable_product_ids": [],
        "product_types": [],
    }


async def test_operator_storekit_matrix_route_blocks_non_admin_before_projection(
    async_client,
    monkeypatch,
) -> None:
    called = False

    async def deny_admin():
        raise HTTPException(status_code=403, detail="admin_required")

    async def fail_matrix(*args, **kwargs):
        nonlocal called
        called = True
        raise AssertionError("matrix projection must not run for non-admin")

    app.dependency_overrides[permissions.require_admin] = deny_admin
    monkeypatch.setattr(
        operator_routes.storekit_product_matrix,
        "build_apple_storekit_product_matrix",
        fail_matrix,
    )

    response = await async_client.get("/operator/storekit/apple-product-matrix")

    assert response.status_code == 403
    assert response.json()["detail"] == "admin_required"
    assert called is False


def test_storekit_product_matrix_slice_is_read_only() -> None:
    service_source = inspect.getsource(storekit_product_matrix).lower()
    repo_source = inspect.getsource(
        storekit_product_matrix.commerce_catalog_repo
        .list_active_sellable_apple_storekit_product_matrix_rows
    ).lower()

    combined = f"{service_source}\n{repo_source}"
    for forbidden in (
        "insert into",
        "update ",
        "delete from",
        "settle_verified",
        "verify_apple",
        "prepare_native_purchase",
    ):
        assert forbidden not in combined
