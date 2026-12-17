from __future__ import annotations

from importlib import import_module
from datetime import datetime, timezone


BASE = {
    "special_offer_id": "11111111-1111-1111-1111-111111111111",
    "teacher_id": "22222222-2222-2222-2222-222222222222",
    "price_amount_cents": 1900,
    "price_currency": "sek",
    "ordered_course_ids": (
        "33333333-3333-3333-3333-333333333333",
        "44444444-4444-4444-4444-444444444444",
    ),
}


def test_image_only_edit_preserves_commerce_currentness() -> None:
    service = import_module("backend.app.services.special_offer_commerce_terms_service")

    before = service.compute_special_offer_commerce_terms_hash(
        **BASE, selected_image_id="55555555-5555-5555-5555-555555555555"
    )
    after = service.compute_special_offer_commerce_terms_hash(
        **BASE, selected_image_id="66666666-6666-6666-6666-666666666666"
    )

    assert before == after


def test_content_and_unselected_candidate_changes_preserve_commerce() -> None:
    service = import_module("backend.app.services.special_offer_commerce_terms_service")
    baseline = service.compute_special_offer_commerce_terms_hash(**BASE)

    for excluded_change in (
        {"product_description": "Ny beskrivning"},
        {"product_title": "Ny titel"},
        {"product_tagline": "Nytt budskap"},
        {"generation_provenance": {"candidate": "unselected"}},
    ):
        assert baseline == service.compute_special_offer_commerce_terms_hash(
            **BASE, **excluded_change
        )


def test_price_currency_and_purchased_course_changes_invalidate_commerce() -> None:
    service = import_module("backend.app.services.special_offer_commerce_terms_service")
    baseline = service.compute_special_offer_commerce_terms_hash(**BASE)

    for changed in (
        {"price_amount_cents": 2900},
        {"price_currency": "eur"},
        {"ordered_course_ids": BASE["ordered_course_ids"][:1]},
        {"ordered_course_ids": tuple(reversed(BASE["ordered_course_ids"]))},
        {
            "ordered_course_ids": (
                *BASE["ordered_course_ids"],
                "55555555-5555-5555-5555-555555555555",
            )
        },
    ):
        facts = {**BASE, **changed}
        assert baseline != service.compute_special_offer_commerce_terms_hash(**facts)


def test_commerce_currentness_requires_exact_preparation_and_mapping_hash() -> None:
    service = import_module("backend.app.services.special_offer_commerce_terms_service")
    current_hash = service.compute_special_offer_commerce_terms_hash(**BASE)
    facts = {
        "prepared_commerce_terms_hash": current_hash,
        "commerce_terms_hash": current_hash,
        "commerce_prepared_at": datetime.now(timezone.utc),
        "stripe_product_id": "prod_offer",
        "active_stripe_price_id": "price_offer",
        "active_price_mapping_id": "55555555-5555-5555-5555-555555555555",
    }

    assert service.commerce_mapping_is_current(
        facts, current_commerce_terms_hash=current_hash
    )
    assert not service.commerce_mapping_is_current(
        {**facts, "commerce_terms_hash": "f" * 64},
        current_commerce_terms_hash=current_hash,
    )
