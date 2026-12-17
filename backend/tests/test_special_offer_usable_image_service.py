from __future__ import annotations

from importlib import import_module
from types import SimpleNamespace

import pytest


pytestmark = pytest.mark.anyio("asyncio")


OFFER_ID = "33333333-3333-3333-3333-333333333333"


def _valid_evidence(**changes):
    evidence = {
        "special_offer_id": OFFER_ID,
        "binding_event_id": "44444444-4444-4444-4444-444444444444",
        "binding_status": "bound",
        "generation_id": "11111111-1111-1111-1111-111111111111",
        "generation_special_offer_id": OFFER_ID,
        "generation_status": "generated",
        "source_art_input_hash": "a" * 64,
        "provider_name": "teacher_upload",
        "moderation_event_id": "55555555-5555-5555-5555-555555555555",
        "moderation_status": "approved",
        "source_media_asset_id": "22222222-2222-2222-2222-222222222222",
        "source_media_content_hash": "b" * 64,
        "media_content_hash": "b" * 64,
        "content_hash_algorithm": "sha256",
        "media_type": "image",
        "media_purpose": "special_offer_key_art_source",
        "media_state": "ready",
        "playback_format": "jpg",
        "playback_object_path": "media/derived/key-art/teacher.jpg",
    }
    evidence.update(changes)
    return evidence


def _install(monkeypatch, service, evidence):
    calls = []

    async def selected_evidence(_conn, *, special_offer_id):
        calls.append(special_offer_id)
        return evidence

    storage = SimpleNamespace(
        public_url=lambda path: f"https://media.example/{path}"
    )
    monkeypatch.setattr(
        service.key_art_repo,
        "get_selected_key_art_evidence",
        selected_evidence,
    )
    monkeypatch.setattr(
        service.storage_service,
        "get_storage_service",
        lambda _bucket: storage,
    )
    return calls


async def test_teacher_upload_with_stale_provenance_is_usable(monkeypatch) -> None:
    service = import_module(
        "backend.app.services.special_offer_usable_image_service"
    )

    calls = _install(monkeypatch, service, _valid_evidence())

    result = await service.resolve_usable_special_offer_image(
        object(),
        special_offer_id=OFFER_ID,
        expected_generation_input_hash="c" * 64,
    )

    assert result.usable is True
    assert result.source_kind == "teacher_upload"
    assert result.failure_reason is None
    assert result.generation_context_stale is True
    assert result.advisory_codes == ("generation_context_stale",)
    assert calls == [OFFER_ID]


async def test_generated_image_is_equally_usable(monkeypatch) -> None:
    service = import_module(
        "backend.app.services.special_offer_usable_image_service"
    )
    _install(
        monkeypatch,
        service,
        _valid_evidence(provider_name="openai", provider_model="gpt-image-2.5-sunburst"),
    )

    result = await service.resolve_usable_special_offer_image(
        object(),
        special_offer_id=OFFER_ID,
        expected_generation_input_hash="a" * 64,
    )

    assert result.usable is True
    assert result.source_kind == "generated"
    assert result.generation_context_stale is False
    assert result.advisory_codes == ()


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"binding_status": None}, "special_offer_image_missing"),
        ({"binding_status": "unbound"}, "special_offer_image_unbound"),
        ({"generation_status": "failed"}, "special_offer_image_invalid"),
        ({"generation_special_offer_id": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"}, "special_offer_image_invalid"),
        ({"moderation_status": "rejected"}, "special_offer_image_moderation_rejected"),
        ({"moderation_status": "blocked"}, "special_offer_image_moderation_rejected"),
        ({"moderation_status": None}, "special_offer_image_invalid"),
        ({"source_media_asset_id": None}, "special_offer_image_invalid"),
        ({"media_type": "video"}, "special_offer_image_invalid"),
        ({"media_purpose": "course_cover"}, "special_offer_image_invalid"),
        ({"media_state": "processing"}, "special_offer_image_not_ready"),
        ({"media_state": "deleted"}, "special_offer_image_invalid"),
        ({"playback_object_path": None}, "special_offer_image_storage_unavailable"),
        ({"playback_format": "png"}, "special_offer_image_storage_unavailable"),
        ({"source_media_content_hash": "c" * 64}, "special_offer_image_integrity_mismatch"),
        ({"media_content_hash": None}, "special_offer_image_integrity_mismatch"),
    ],
)
async def test_unusable_selected_image_reports_exact_reason(
    monkeypatch,
    changes,
    reason,
) -> None:
    service = import_module(
        "backend.app.services.special_offer_usable_image_service"
    )
    _install(monkeypatch, service, _valid_evidence(**changes))

    result = await service.resolve_usable_special_offer_image(
        object(),
        special_offer_id=OFFER_ID,
    )

    assert result.usable is False
    assert result.failure_reason == reason
    assert result.advisory_codes == ()


async def test_storage_resolution_failure_is_not_usable(monkeypatch) -> None:
    service = import_module(
        "backend.app.services.special_offer_usable_image_service"
    )
    _install(monkeypatch, service, _valid_evidence())

    class BrokenStorage:
        def public_url(self, _path: str) -> str:
            raise service.storage_service.StorageServiceError("unavailable")

    monkeypatch.setattr(
        service.storage_service,
        "get_storage_service",
        lambda _bucket: BrokenStorage(),
    )

    result = await service.resolve_usable_special_offer_image(
        object(),
        special_offer_id=OFFER_ID,
    )

    assert result.usable is False
    assert result.failure_reason == "special_offer_image_storage_unavailable"
