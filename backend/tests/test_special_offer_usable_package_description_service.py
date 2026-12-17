from __future__ import annotations

from importlib import import_module

import pytest


pytestmark = pytest.mark.anyio("asyncio")


OFFER_ID = "33333333-3333-3333-3333-333333333333"


def _selected(service, **changes):
    text = (
        "En tydlig paketbeskrivning som är tillräckligt lång för det styrda "
        "textformatet och trygg att använda för familjens köpbeslut."
    )
    evidence = {
        "special_offer_id": OFFER_ID,
        "binding_event_id": "44444444-4444-4444-4444-444444444444",
        "binding_status": "bound",
        "generation_id": "11111111-1111-1111-1111-111111111111",
        "generation_special_offer_id": OFFER_ID,
        "description_profile": "special_offer_package_description_v1",
        "runtime_language": "sv-SE",
        "input_hash": "a" * 64,
        "provider_name": "teacher",
        "provider_model": "manual_edit",
        "generated_text": text,
        "generated_text_hash": service.hash_normalized_package_description(text),
        "moderation_event_id": "55555555-5555-5555-5555-555555555555",
        "moderation_status": "approved",
    }
    evidence.update(changes)
    return evidence


def _direct(service, **changes):
    text = "En kort, tydlig och modererad beskrivning av kurspaketet."
    evidence = {
        "special_offer_id": OFFER_ID,
        "product_description": text,
        "moderation_event_id": "66666666-6666-6666-6666-666666666666",
        "normalized_text": text,
        "normalized_text_hash": service.hash_normalized_package_description(text),
        "normalization_version": "special_offer_product_surface_v1",
        "moderation_status": "approved",
    }
    evidence.update(changes)
    return evidence


def _install(monkeypatch, service, *, selected=None, direct=None):
    async def selected_evidence(_conn, *, special_offer_id):
        assert special_offer_id == OFFER_ID
        return selected

    async def direct_evidence(_conn, *, special_offer_id):
        assert special_offer_id == OFFER_ID
        return direct

    monkeypatch.setattr(
        service.package_description_repo,
        "get_selected_package_description_evidence",
        selected_evidence,
    )
    monkeypatch.setattr(
        service.package_description_repo,
        "get_direct_product_description_evidence",
        direct_evidence,
    )


async def test_selected_manual_text_with_stale_input_remains_usable(
    monkeypatch,
) -> None:
    service = import_module(
        "backend.app.services.special_offer_usable_package_description_service"
    )

    _install(monkeypatch, service, selected=_selected(service))

    result = await service.resolve_usable_special_offer_package_description(
        object(),
        special_offer_id=OFFER_ID,
        expected_generation_input_hash="c" * 64,
    )

    assert result.usable is True
    assert result.source_kind == "selected_manual"
    assert result.generation_context_stale is True
    assert result.advisory_codes == ("generation_context_stale",)


async def test_selected_generated_text_is_equally_usable(monkeypatch) -> None:
    service = import_module(
        "backend.app.services.special_offer_usable_package_description_service"
    )
    _install(
        monkeypatch,
        service,
        selected=_selected(
            service,
            provider_name="openai",
            provider_model="gpt-5.4-mini",
        ),
    )

    result = await service.resolve_usable_special_offer_package_description(
        object(), special_offer_id=OFFER_ID, expected_generation_input_hash="a" * 64
    )

    assert result.usable is True
    assert result.source_kind == "selected_generated"
    assert result.generation_context_stale is False


async def test_direct_moderated_product_description_is_fallback(monkeypatch) -> None:
    service = import_module(
        "backend.app.services.special_offer_usable_package_description_service"
    )
    _install(monkeypatch, service, selected=None, direct=_direct(service))

    result = await service.resolve_usable_special_offer_package_description(
        object(), special_offer_id=OFFER_ID
    )

    assert result.usable is True
    assert result.source_kind == "direct_product_description"
    assert result.generation_id is None
    assert result.binding_event_id is None


@pytest.mark.parametrize(
    ("selected_changes", "direct_changes", "reason"),
    [
        (None, {"moderation_event_id": None}, "special_offer_package_description_direct_moderation_missing"),
        (None, {"moderation_status": "rejected"}, "special_offer_package_description_moderation_rejected"),
        (None, {"normalized_text_hash": "f" * 64}, "special_offer_package_description_integrity_mismatch"),
        ({"binding_status": "unbound"}, None, "special_offer_package_description_unbound"),
        ({"generated_text_hash": "f" * 64}, None, "special_offer_package_description_integrity_mismatch"),
        ({"moderation_status": "blocked"}, None, "special_offer_package_description_moderation_rejected"),
    ],
)
async def test_unusable_package_description_reports_exact_reason(
    monkeypatch,
    selected_changes,
    direct_changes,
    reason,
) -> None:
    service = import_module(
        "backend.app.services.special_offer_usable_package_description_service"
    )
    selected = (
        _selected(service, **selected_changes)
        if selected_changes is not None
        else None
    )
    direct = _direct(service, **direct_changes) if direct_changes is not None else None
    _install(monkeypatch, service, selected=selected, direct=direct)

    result = await service.resolve_usable_special_offer_package_description(
        object(), special_offer_id=OFFER_ID
    )

    assert result.usable is False
    assert result.failure_reason == reason


def test_direct_moderation_normalizes_and_never_calls_generator() -> None:
    service = import_module(
        "backend.app.services.special_offer_usable_package_description_service"
    )

    result = service.moderate_direct_product_description_candidate(
        "  En   direkt   beskrivning  "
    )

    assert result is not None
    assert result.normalized_text == "En direkt beskrivning"
    assert result.approved is True
    assert result.moderation.metadata["content_generator_called"] is False
