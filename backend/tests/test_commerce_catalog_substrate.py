from __future__ import annotations

from pathlib import Path

import psycopg
import pytest

from app.services import product_catalog
from backend.bootstrap import baseline_v2
from backend.tests.test_baseline_v2_lesson_exercise_substrate import (
    _apply_baseline_v2_slots,
    _baseline_v2_connection,
)


ROOT = Path(__file__).resolve().parents[2]
SLOT_PATH = (
    ROOT
    / "backend"
    / "supabase"
    / "baseline_v2_slots"
    / "V2_0097_commerce_catalog_storekit_substrate.sql"
)


def test_storekit_option_b_catalog_slot_is_additive_substrate() -> None:
    source = SLOT_PATH.read_text(encoding="utf-8").lower()

    assert "create table if not exists app.commerce_products" in source
    assert "create table if not exists app.commerce_provider_product_mappings" in source
    assert "create table if not exists app.purchase_settlement_events" in source
    assert "create table if not exists app.native_purchase_contexts" in source
    assert "add column if not exists provider_checkout_id" in source
    assert "add column if not exists provider_payment_reference" in source
    assert "add column if not exists purchase_settlement_event_id" in source
    assert "org.example.membership.monthly" in source
    assert "org.example.membership.annual" in source
    assert "stripe.checkout.session.create" not in source
    assert "/api/native-payments" not in source


@pytest.mark.anyio("asyncio")
async def test_catalog_resolves_product_key_to_provider_mapping(monkeypatch) -> None:
    async def fake_get_active_provider_mapping_for_product_key(
        product_key: str,
        *,
        provider: str,
        provider_environment: str,
        platform: str | None = None,
        conn=None,
    ):
        del conn
        assert product_key == "membership:month"
        assert provider == "apple_iap"
        assert provider_environment == "sandbox"
        assert platform == "ios"
        return {
            "id": "11111111-1111-1111-1111-111111111111",
            "product_key": product_key,
            "provider": provider,
            "provider_environment": provider_environment,
            "platform": platform,
            "provider_product_id": "org.example.membership.monthly",
            "provider_price_id": None,
            "store_product_type": "auto_renewable_subscription",
            "amount_cents": None,
            "currency": None,
            "version_hash": None,
            "active": True,
            "sellable": True,
            "metadata": {"seed_source": "test"},
        }

    monkeypatch.setattr(
        product_catalog.commerce_catalog_repo,
        "get_active_provider_mapping_for_product_key",
        fake_get_active_provider_mapping_for_product_key,
    )

    mapping = await product_catalog.resolve_product_key_provider_mapping(
        product_key="membership:month",
        provider="apple_iap",
        provider_environment="sandbox",
        platform="ios",
        require_sellable=True,
    )

    assert mapping.product_key == "membership:month"
    assert mapping.provider_product_id == "org.example.membership.monthly"
    assert mapping.provider_price_id is None


@pytest.mark.anyio("asyncio")
async def test_catalog_resolves_provider_identity_to_product_key(monkeypatch) -> None:
    async def fake_get_active_provider_mapping_by_provider_identity(identity, *, conn=None):
        del conn
        assert identity.provider == "stripe"
        assert identity.provider_environment == "test"
        assert identity.provider_product_id == "prod_course"
        assert identity.provider_price_id == "price_course"
        return {
            "id": "22222222-2222-2222-2222-222222222222",
            "product_key": "course:33333333-3333-3333-3333-333333333333:purchase",
            "provider": identity.provider,
            "provider_environment": identity.provider_environment,
            "platform": "web",
            "provider_product_id": identity.provider_product_id,
            "provider_price_id": identity.provider_price_id,
            "store_product_type": "stripe_price",
            "amount_cents": 49000,
            "currency": "sek",
            "version_hash": None,
            "active": True,
            "sellable": True,
            "metadata": {},
        }

    monkeypatch.setattr(
        product_catalog.commerce_catalog_repo,
        "get_active_provider_mapping_by_provider_identity",
        fake_get_active_provider_mapping_by_provider_identity,
    )

    mapping = await product_catalog.resolve_provider_product_mapping(
        provider="stripe",
        provider_environment="test",
        provider_product_id="prod_course",
        provider_price_id="price_course",
        platform="web",
    )

    assert mapping.product_key == "course:33333333-3333-3333-3333-333333333333:purchase"
    assert mapping.store_product_type == "stripe_price"


def test_active_provider_mapping_duplicate_identity_is_rejected() -> None:
    with _baseline_v2_connection() as conn:
        baseline_v2._ensure_local_substrate(conn)
        _apply_baseline_v2_slots(conn)
        with conn.cursor() as cur:
            cur.execute(
                """
                select product_key
                  from app.commerce_products
                 where product_key in ('membership:month', 'membership:year')
                 order by product_key
                """
            )
            assert cur.fetchall() == [("membership:month",), ("membership:year",)]

            cur.execute(
                """
                select product_key, provider, provider_environment, provider_product_id
                  from app.commerce_provider_product_mappings
                 where provider = 'apple_iap'
                   and platform = 'ios'
                   and active is true
                 order by product_key, provider_environment
                """
            )
            assert cur.fetchall() == [
                (
                    "membership:month",
                    "apple_iap",
                    "production",
                    "org.example.membership.monthly",
                ),
                (
                    "membership:month",
                    "apple_iap",
                    "sandbox",
                    "org.example.membership.monthly",
                ),
                (
                    "membership:year",
                    "apple_iap",
                    "production",
                    "org.example.membership.annual",
                ),
                (
                    "membership:year",
                    "apple_iap",
                    "sandbox",
                    "org.example.membership.annual",
                ),
            ]

            with pytest.raises(psycopg.errors.UniqueViolation):
                cur.execute(
                    """
                    insert into app.commerce_provider_product_mappings (
                      product_key,
                      provider,
                      provider_environment,
                      platform,
                      provider_product_id,
                      provider_price_id,
                      store_product_type,
                      active,
                      sellable
                    )
                    values (
                      'membership:month',
                      'apple_iap',
                      'sandbox',
                      'ios',
                      'org.example.membership.monthly',
                      null,
                      'auto_renewable_subscription',
                      true,
                      true
                    )
                    """
                )
