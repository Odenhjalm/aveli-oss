from __future__ import annotations

from importlib import import_module


def _facts(**changes):
    facts = {
        "selected_key_art_generation_id": "11111111-1111-1111-1111-111111111111",
        "selected_key_art_media_asset_id": "22222222-2222-2222-2222-222222222222",
        "selected_key_art_content_hash": "a" * 64,
        "ordered_course_sources": (
            {
                "position": 1,
                "course_id": "33333333-3333-3333-3333-333333333333",
                "media_asset_id": "44444444-4444-4444-4444-444444444444",
                "media_content_hash": "b" * 64,
            },
        ),
        "product_title": "Lugn start",
        "product_tagline": "Tre kurser, en väg",
        "price_amount_cents": 1900,
        "price_currency": "sek",
        "compositor_version": "landscape_luxury_hybrid_v1",
        "output_width": 1600,
        "output_height": 1000,
    }
    facts.update(changes)
    return facts


def test_unrelated_package_description_change_does_not_stale_composite() -> None:
    service = import_module(
        "backend.app.services.special_offer_composite_rendered_facts_service"
    )

    before = service.compute_composite_rendered_facts_hash(
        **_facts(), package_description="Den första beskrivningen"
    )
    after = service.compute_composite_rendered_facts_hash(
        **_facts(), package_description="En helt annan beskrivning"
    )

    assert before == after


def test_generation_provenance_change_does_not_stale_composite() -> None:
    service = import_module(
        "backend.app.services.special_offer_composite_rendered_facts_service"
    )
    before = service.compute_composite_rendered_facts_hash(
        **_facts(), generation_provider="teacher_upload", generation_input_hash="a"
    )
    after = service.compute_composite_rendered_facts_hash(
        **_facts(), generation_provider="openai", generation_input_hash="b"
    )
    assert before == after


def test_rendered_source_image_change_stales_composite() -> None:
    service = import_module(
        "backend.app.services.special_offer_composite_rendered_facts_service"
    )
    before = service.compute_composite_rendered_facts_hash(**_facts())
    after = service.compute_composite_rendered_facts_hash(
        **_facts(selected_key_art_content_hash="c" * 64)
    )
    assert before != after


def test_title_and_tagline_changes_stale_composite() -> None:
    service = import_module(
        "backend.app.services.special_offer_composite_rendered_facts_service"
    )
    baseline = service.compute_composite_rendered_facts_hash(**_facts())
    assert baseline != service.compute_composite_rendered_facts_hash(
        **_facts(product_title="Ny rubrik")
    )
    assert baseline != service.compute_composite_rendered_facts_hash(
        **_facts(product_tagline="Nytt budskap")
    )


def test_price_and_currency_changes_stale_composite() -> None:
    service = import_module(
        "backend.app.services.special_offer_composite_rendered_facts_service"
    )
    baseline = service.compute_composite_rendered_facts_hash(**_facts())
    assert baseline != service.compute_composite_rendered_facts_hash(
        **_facts(price_amount_cents=2900)
    )
    assert baseline != service.compute_composite_rendered_facts_hash(
        **_facts(price_currency="usd")
    )


def test_rendered_course_media_and_order_changes_stale_composite() -> None:
    service = import_module(
        "backend.app.services.special_offer_composite_rendered_facts_service"
    )
    second = {
        "position": 2,
        "course_id": "55555555-5555-5555-5555-555555555555",
        "media_asset_id": "66666666-6666-6666-6666-666666666666",
        "media_content_hash": "c" * 64,
    }
    sources = (*_facts()["ordered_course_sources"], second)
    baseline = service.compute_composite_rendered_facts_hash(
        **_facts(ordered_course_sources=sources)
    )
    changed_media = (
        _facts()["ordered_course_sources"][0],
        {**second, "media_content_hash": "d" * 64},
    )
    assert baseline != service.compute_composite_rendered_facts_hash(
        **_facts(ordered_course_sources=changed_media)
    )
    reordered = (
        {**second, "position": 1},
        {**_facts()["ordered_course_sources"][0], "position": 2},
    )
    assert baseline != service.compute_composite_rendered_facts_hash(
        **_facts(ordered_course_sources=reordered)
    )


def test_updated_logo_invalidates_old_composite_until_it_is_rendered_again(monkeypatch):
    service = import_module(
        "backend.app.services.special_offer_composite_rendered_facts_service"
    )
    # The production constant stays aligned with slot 0187 until the coordinated
    # migration. Exercise the future pixel revision without activating it.
    old_hash = service.compute_composite_rendered_facts_hash(**_facts())
    monkeypatch.setattr(
        service, "LOGO_ASSET_REVISION", "aveli_logo_20261105_067534891ab0"
    )
    current_hash = service.compute_composite_rendered_facts_hash(**_facts())
    output = {
        "compositor_version": "landscape_luxury_hybrid_v1",
        "output_width": 1600,
        "output_height": 1000,
        "rendered_facts_hash_version": service.RENDERED_FACTS_HASH_VERSION,
        "rendered_facts_hash": old_hash,
    }
    assert not service.composite_output_is_current(
        output, current_rendered_facts_hash=current_hash
    )
    output["rendered_facts_hash"] = current_hash
    assert service.composite_output_is_current(
        output, current_rendered_facts_hash=current_hash
    )
