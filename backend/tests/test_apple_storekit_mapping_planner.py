from __future__ import annotations

import inspect
from typing import Any

import pytest

from app.services import (
    apple_storekit_mapping_naming as naming,
    apple_storekit_mapping_planner as planner,
    product_mapping,
)


pytestmark = pytest.mark.anyio("asyncio")

COURSE_ID = "33333333-3333-3333-3333-333333333333"
OFFER_ID = "44444444-4444-4444-4444-444444444444"
BUNDLE_ID = "55555555-5555-5555-5555-555555555555"
OFFER_HASH = "a" * 64
BUNDLE_HASH = "6361cb4fd7e36d64a2c881caa0f3b686d13da2216002bffa0c8ea9805cc90055"


def _row(
    *,
    product_key: str,
    product_type: str,
    target_kind: str,
    target_id: str,
    source_amount_cents: int | None = 9900,
    source_currency: str | None = "sek",
    source_version_hash: str | None = None,
    product_version_hash: str | None = None,
    bundle_title: str | None = None,
    bundle_course_ids: list[str] | None = None,
    mapping_id: str | None = None,
    provider_product_id: str | None = None,
    provider_price_id: str | None = None,
    store_product_type: str | None = "non_consumable",
    amount_cents: int | None = None,
    currency: str | None = None,
    mapping_version_hash: str | None = None,
    mapping_active: bool | None = None,
    mapping_sellable: bool | None = None,
) -> dict[str, Any]:
    has_mapping = mapping_id is not None
    return {
        "product_key": product_key,
        "product_type": product_type,
        "target_kind": target_kind,
        "target_id": target_id,
        "membership_interval": None,
        "product_version_hash": product_version_hash,
        "product_active": True,
        "product_sellable": True,
        "product_metadata": {},
        "source_amount_cents": source_amount_cents,
        "source_currency": source_currency,
        "source_version_hash": source_version_hash,
        "bundle_title": bundle_title,
        "bundle_course_ids": bundle_course_ids,
        "mapping_id": mapping_id,
        "provider": "apple_iap" if has_mapping else None,
        "provider_environment": "sandbox" if has_mapping else None,
        "platform": "ios" if has_mapping else None,
        "provider_product_id": provider_product_id,
        "provider_price_id": provider_price_id,
        "store_product_type": store_product_type if has_mapping else None,
        "amount_cents": amount_cents,
        "currency": currency,
        "mapping_version_hash": mapping_version_hash,
        "mapping_active": has_mapping if mapping_active is None else mapping_active,
        "mapping_sellable": has_mapping if mapping_sellable is None else mapping_sellable,
        "mapping_metadata": {},
    }


def _codes(issues):
    return [issue.code for issue in issues]


def test_apple_iap_product_id_helpers_generate_deterministic_valid_ids() -> None:
    assert naming.apple_course_product_id(COURSE_ID) == (
        "org.example.course.33333333333333333333333333333333"
    )
    assert naming.apple_special_offer_product_id(OFFER_ID, OFFER_HASH) == (
        "org.example.offer.44444444444444444444444444444444.aaaaaaaaaaaa"
    )
    assert (
        naming.bundle_version_hash(
            bundle_id=BUNDLE_ID,
            title="Bundle Alpha",
            price_amount_cents=24900,
            currency="SEK",
            course_ids=[COURSE_ID, OFFER_ID],
        )
        == BUNDLE_HASH
    )
    assert naming.apple_bundle_product_id(BUNDLE_ID, BUNDLE_HASH) == (
        "org.example.bundle.55555555555555555555555555555555.6361cb4fd7e3"
    )
    assert naming.is_valid_apple_product_id("org.example.course.abc_123-ok")
    assert not naming.is_valid_apple_product_id("org.example.course.has space")


def test_bundle_version_hash_is_order_sensitive_and_stable() -> None:
    first = naming.bundle_version_hash(
        bundle_id=BUNDLE_ID,
        title="Bundle Alpha",
        price_amount_cents=24900,
        currency="sek",
        course_ids=[COURSE_ID, OFFER_ID],
    )
    second = naming.bundle_version_hash(
        bundle_id=BUNDLE_ID,
        title="Bundle Alpha",
        price_amount_cents=24900,
        currency="SEK",
        course_ids=[COURSE_ID, OFFER_ID],
    )
    reordered = naming.bundle_version_hash(
        bundle_id=BUNDLE_ID,
        title="Bundle Alpha",
        price_amount_cents=24900,
        currency="sek",
        course_ids=[OFFER_ID, COURSE_ID],
    )

    assert first == second == BUNDLE_HASH
    assert reordered != first


def test_planner_reports_missing_mappings_and_leaves_membership_unchanged() -> None:
    report = planner.build_apple_storekit_mapping_plan_from_rows(
        [
            _row(
                product_key="membership:month",
                product_type="membership_subscription",
                target_kind="membership",
                target_id="",
            ),
            _row(
                product_key=f"course:{COURSE_ID}:purchase",
                product_type="course_purchase",
                target_kind="course",
                target_id=COURSE_ID,
            ),
        ]
    )

    assert product_mapping.APPLE_MEMBERSHIP_MONTHLY_PRODUCT_ID == (
        "org.example.membership.monthly"
    )
    assert product_mapping.APPLE_MEMBERSHIP_ANNUAL_PRODUCT_ID == (
        "org.example.membership.annual"
    )
    assert [item.product_type for item in report.expected] == ["course_purchase"]
    assert report.expected[0].provider_product_id == (
        "org.example.course.33333333333333333333333333333333"
    )
    assert _codes(report.missing) == ["apple_iap_mapping_missing"]
    assert report.stale == []
    assert report.duplicate == []
    assert report.inactive == []


def test_planner_builds_expected_bundle_mapping_from_source_shape() -> None:
    report = planner.build_apple_storekit_mapping_plan_from_rows(
        [
            _row(
                product_key=f"bundle:{BUNDLE_ID}:purchase",
                product_type="bundle_purchase",
                target_kind="bundle",
                target_id=BUNDLE_ID,
                source_amount_cents=24900,
                source_currency="sek",
                bundle_title="Bundle Alpha",
                bundle_course_ids=[COURSE_ID, OFFER_ID],
            )
        ]
    )

    assert report.expected[0].version_hash == BUNDLE_HASH
    assert report.expected[0].provider_product_id == (
        "org.example.bundle.55555555555555555555555555555555.6361cb4fd7e3"
    )
    assert _codes(report.missing) == ["apple_iap_mapping_missing"]
    assert report.unsafe == []


def test_planner_reports_stale_and_inactive_mappings() -> None:
    report = planner.build_apple_storekit_mapping_plan_from_rows(
        [
            _row(
                product_key=f"course:{COURSE_ID}:purchase",
                product_type="course_purchase",
                target_kind="course",
                target_id=COURSE_ID,
                mapping_id="11111111-1111-1111-1111-111111111111",
                provider_product_id="org.example.course.legacy",
                amount_cents=9900,
                currency="sek",
            ),
            _row(
                product_key=f"special_offer:{OFFER_ID}:purchase",
                product_type="special_offer_purchase",
                target_kind="special_offer",
                target_id=OFFER_ID,
                source_version_hash=OFFER_HASH,
                mapping_id="22222222-2222-2222-2222-222222222222",
                provider_product_id=naming.apple_special_offer_product_id(
                    OFFER_ID,
                    OFFER_HASH,
                ),
                mapping_version_hash=OFFER_HASH,
                mapping_active=True,
                mapping_sellable=False,
            ),
        ]
    )

    assert _codes(report.stale) == ["provider_product_id_stale"]
    assert report.stale[0].expected_provider_product_id == (
        "org.example.course.33333333333333333333333333333333"
    )
    assert _codes(report.inactive) == ["apple_iap_mapping_inactive"]
    assert report.missing == []


def test_planner_reports_duplicate_active_mappings() -> None:
    expected_course_product_id = naming.apple_course_product_id(COURSE_ID)
    report = planner.build_apple_storekit_mapping_plan_from_rows(
        [
            _row(
                product_key=f"course:{COURSE_ID}:purchase",
                product_type="course_purchase",
                target_kind="course",
                target_id=COURSE_ID,
                mapping_id="11111111-1111-1111-1111-111111111111",
                provider_product_id=expected_course_product_id,
            ),
            _row(
                product_key=f"course:{COURSE_ID}:purchase",
                product_type="course_purchase",
                target_kind="course",
                target_id=COURSE_ID,
                mapping_id="22222222-2222-2222-2222-222222222222",
                provider_product_id=expected_course_product_id,
            ),
            _row(
                product_key=f"special_offer:{OFFER_ID}:purchase",
                product_type="special_offer_purchase",
                target_kind="special_offer",
                target_id=OFFER_ID,
                source_version_hash=OFFER_HASH,
                mapping_id="33333333-3333-3333-3333-333333333333",
                provider_product_id=expected_course_product_id,
                mapping_version_hash=OFFER_HASH,
            ),
        ]
    )

    assert _codes(report.duplicate) == [
        "duplicate_active_product_mapping",
        "duplicate_active_provider_product_id",
    ]


def test_planner_reports_unsafe_mapping_shapes() -> None:
    report = planner.build_apple_storekit_mapping_plan_from_rows(
        [
            _row(
                product_key=f"course:{COURSE_ID}:purchase",
                product_type="course_purchase",
                target_kind="course",
                target_id=COURSE_ID,
                mapping_id="11111111-1111-1111-1111-111111111111",
                provider_product_id="invalid product id",
                provider_price_id="price_should_not_exist",
                store_product_type="stripe_price",
            ),
            _row(
                product_key=f"bundle:{BUNDLE_ID}:purchase",
                product_type="bundle_purchase",
                target_kind="bundle",
                target_id=BUNDLE_ID,
                source_amount_cents=24900,
                source_currency="sek",
                bundle_title="",
                bundle_course_ids=[COURSE_ID],
            ),
        ]
    )

    assert _codes(report.unsafe) == [
        "provider_product_id_invalid",
        "provider_price_id_must_be_null",
        "store_product_type_mismatch",
        "expected_mapping_unavailable",
    ]


async def test_async_planner_fetches_repository_rows(monkeypatch) -> None:
    async def fake_rows(*, provider_environment: str, conn=None):
        del conn
        assert provider_environment == "production"
        return [
            _row(
                product_key=f"course:{COURSE_ID}:purchase",
                product_type="course_purchase",
                target_kind="course",
                target_id=COURSE_ID,
            )
        ]

    monkeypatch.setattr(
        planner.commerce_catalog_repo,
        "list_apple_storekit_mapping_planner_rows",
        fake_rows,
    )

    report = await planner.build_apple_storekit_mapping_plan(
        provider_environment="production",
    )

    assert report.provider_environment == "production"
    assert report.expected[0].provider_product_id == (
        "org.example.course.33333333333333333333333333333333"
    )


def test_planner_slice_is_read_only() -> None:
    service_source = inspect.getsource(planner).lower()
    repo_source = inspect.getsource(
        planner.commerce_catalog_repo.list_apple_storekit_mapping_planner_rows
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
