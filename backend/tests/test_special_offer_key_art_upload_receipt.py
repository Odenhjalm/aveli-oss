from __future__ import annotations

from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException, UploadFile
from PIL import Image

from app.routes import special_offers as routes
from app.services import special_offer_key_art_generation_service as art
from app.services.special_offer_key_art_input_service import SpecialOfferKeyArtInput
from app.services.special_offer_key_art_moderation_service import (
    FakeSpecialOfferKeyArtModerationService,
)
from app.services.special_offers_service import SpecialOfferDomainError


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("scenario", "expected", "http_status"),
    [
        ("first", "applied", 200),
        ("replace", "applied", 200),
        ("storage", "storage_failed", 503),
        ("registration", "storage_failed", 503),
        ("rejected", "moderation_rejected", 422),
        ("technical", "moderation_failed", 503),
        ("bind", "binding_failed", 409),
        ("compose", "source_selected", 409),
        ("raced_composer", "unconfirmed", 409),
        ("raced_readback", "unconfirmed", 409),
        ("wrong_output", "unconfirmed", 409),
        ("missing_delivery", "unconfirmed", 409),
        ("wrong_class", None, 404),
        ("other_teacher", None, 404),
        ("archived", None, 409),
    ],
)
async def test_attempt_receipt_through_teacher_upload(
    monkeypatch, scenario, expected, http_status
):
    offer_id, teacher_id, old, concurrent, output, media = (
        str(uuid4()) for _ in range(6)
    )
    offer = SimpleNamespace(
        teacher_id=teacher_id if scenario != "other_teacher" else str(uuid4()),
        offer_class="platform_authored"
        if scenario == "wrong_class"
        else "teacher_authored",
        lifecycle_status="archived" if scenario == "archived" else "active",
        product_title="Erbjudandet",
    )
    get_offer = AsyncMock(return_value=offer)
    monkeypatch.setattr(routes.special_offers_service, "get_offer", get_offer)
    monkeypatch.setattr(art, "get_offer", get_offer)
    monkeypatch.setattr(routes, "pool", AsyncMock())
    key_input = SpecialOfferKeyArtInput(payload={}, source_art_input_hash="a" * 64)
    monkeypatch.setattr(
        art, "build_special_offer_key_art_input", AsyncMock(return_value=key_input)
    )
    inserted = AsyncMock()
    monkeypatch.setattr(
        art.key_art_repo, "insert_key_art_generation_requested", inserted
    )
    failed = SpecialOfferDomainError("test_stage_failure", status_code=503)
    monkeypatch.setattr(
        art,
        "persist_special_offer_key_art_source_bytes",
        AsyncMock(side_effect=failed if scenario == "storage" else None),
    )
    monkeypatch.setattr(
        art,
        "_persist_generated_source_media",
        AsyncMock(side_effect=failed if scenario == "registration" else None),
    )
    monkeypatch.setattr(art, "_fail_generation_with_moderation", AsyncMock())
    monkeypatch.setattr(art, "_insert_moderation_event", AsyncMock())
    moderator = FakeSpecialOfferKeyArtModerationService(
        image_status="rejected"
        if scenario in {"rejected", "technical"}
        else "approved",
        image_reason_code="key_art_moderation_timeout_failed_closed"
        if scenario == "technical"
        else None,
    )
    monkeypatch.setattr(
        art,
        "build_configured_special_offer_key_art_moderation_service",
        lambda: moderator,
    )
    selected = None if scenario == "first" else old
    published = selected

    async def bind(db, *, generation_id, **kwargs):
        nonlocal selected
        if scenario == "bind":
            raise failed
        selected = str(generation_id)

    async def compose(db, **kwargs):
        nonlocal published, selected
        if scenario == "compose":
            raise failed
        if scenario == "raced_composer":
            selected = concurrent
        published = selected
        return dict(
            special_offer_id=offer_id,
            output_id=output,
            media_asset_id=media,
            source_art_generation_id=published,
            status="succeeded",
        )

    async def readback(*, special_offer_id):
        assert special_offer_id == offer_id
        active = concurrent if scenario == "raced_readback" else selected
        return dict(
            special_offer_id=offer_id,
            active_source_art_generation_id=active,
            active_output_source_art_generation_id=published,
            usable_image=True,
            usable_image_source_kind="teacher_upload",
            image_current=published == selected,
            composite_current=published == selected,
            active_output_id=old if scenario == "wrong_output" else output,
            active_media_asset_id=media,
            image=None
            if scenario == "missing_delivery"
            else {
                "media_id": media,
                "source_art_generation_id": published,
                "state": "ready",
                "resolved_url": "https://example.test/image",
            },
        )

    monkeypatch.setattr(art, "_try_auto_bind_generation", bind)
    monkeypatch.setattr(art, "create_special_offer_hybrid_composite", compose)
    monkeypatch.setattr(
        art,
        "get_special_offer_key_art_status",
        AsyncMock(return_value={"generation_id": concurrent}),
    )
    monkeypatch.setattr(routes, "_build_special_offer_execution_payload", readback)
    source = BytesIO()
    Image.new("RGB", (640, 640)).save(source, "PNG")
    source.seek(0)
    upload = UploadFile(source, filename="teacher.png")
    if http_status == 200:
        response = await routes.upload_special_offer_key_art(
            UUID(offer_id), {"id": teacher_id}, upload
        )
        receipt = response["upload_receipt"]
        assert response["key_art_upload"]["hybrid_output_status"] == "succeeded"
        assert receipt["output_id"] == output and receipt["media_asset_id"] == media
    else:
        with pytest.raises(HTTPException) as exc:
            await routes.upload_special_offer_key_art(
                UUID(offer_id), {"id": teacher_id}, upload
            )
        assert exc.value.status_code == http_status
        if expected is None:
            inserted.assert_not_awaited()
            return
        receipt = exc.value.detail["upload_receipt"]
    assert receipt["outcome"] == expected
    assert receipt["special_offer_id"] == offer_id
    assert receipt["generation_id"] == str(inserted.await_args.kwargs["generation_id"])
    assert upload.file.closed
