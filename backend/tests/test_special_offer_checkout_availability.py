from __future__ import annotations

from pathlib import Path

from app.services import special_offer_checkout_availability as availability


def _ready_row(**overrides):
    row = {
        "lifecycle_status": "active",
        "checkout_ready": True,
        "state_hash": "a" * 64,
        "prepared_state_hash": "a" * 64,
        "image_current": True,
        "package_description_generation_id": "00000000-0000-0000-0000-000000000001",
        "product_description_ready": True,
        "product_surface_ready_for_discovery": True,
        "active_stripe_price_id": "price_special",
    }
    row.update(overrides)
    return row


def test_special_offer_checkout_availability_fails_closed_by_default(monkeypatch):
    monkeypatch.setattr(
        availability.settings,
        "special_offer_checkout_enabled",
        False,
    )

    assert availability.is_special_offer_checkout_available(_ready_row()) is False


def test_special_offer_checkout_availability_requires_full_predicate(monkeypatch):
    monkeypatch.setattr(
        availability.settings,
        "special_offer_checkout_enabled",
        True,
    )

    assert availability.is_special_offer_checkout_available(_ready_row()) is True
    assert (
        availability.is_special_offer_checkout_available(
            _ready_row(lifecycle_status="prepared")
        )
        is False
    )
    assert (
        availability.is_special_offer_checkout_available(
            _ready_row(commerce_mapping_current=False)
        )
        is False
    )
    assert (
        availability.is_special_offer_checkout_available(
            _ready_row(image_current=False)
        )
        is False
    )
    assert (
        availability.is_special_offer_checkout_available(
            _ready_row(product_description_ready=False)
        )
        is False
    )
    assert (
        availability.is_special_offer_checkout_available(
            _ready_row(active_stripe_price_id="")
        )
        is False
    )


def test_checkout_accepts_manual_sources_with_current_commerce(monkeypatch):
    monkeypatch.setattr(
        availability.settings,
        "special_offer_checkout_enabled",
        True,
    )

    assert availability.is_special_offer_checkout_available(
        _ready_row(
            package_description_generation_id=None,
            package_description_source_kind="direct_product_description",
            usable_package_description=True,
            usable_selected_key_art=True,
            usable_customer_composite=True,
            commerce_mapping_current=True,
        )
    ) is True


def test_projection_and_route_use_same_checkout_availability_predicate():
    projection_source = Path(
        "backend/app/services/discovery_projection_service.py"
    ).read_text(encoding="utf-8")
    checkout_source = Path(
        "backend/app/services/special_offer_checkout_service.py"
    ).read_text(encoding="utf-8")
    predicate = (
        "special_offer_checkout_availability.is_special_offer_checkout_available"
    )

    assert predicate in projection_source
    assert predicate in checkout_source
