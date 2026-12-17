from __future__ import annotations

import inspect
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import pytest

from app.routes import special_offers as special_offer_routes
from app.schemas.special_offers import SpecialOfferCourse, SpecialOfferRead
from app.services import special_offer_execution_service as execution_service
from app.services import special_offer_output_versioning
from app.services import special_offer_readiness_projection_service
from app.services import special_offers_service

pytestmark = pytest.mark.anyio("asyncio")

TEACHER_ID = UUID("00000000-0000-0000-0000-000000000111")
COURSE_ID = UUID("00000000-0000-0000-0000-000000000333")
OFFER_ID = UUID("00000000-0000-0000-0000-000000000444")
MEDIA_ID = UUID("00000000-0000-0000-0000-000000000555")
STATE_HASH = "a" * 64


def uuid_from_int(value: int) -> str:
    return str(UUID(int=value))


def _offer(
    *,
    product_title: str | None = "Premiumerbjudande",
    product_description: str | None = "Backendstyrt erbjudande.",
    product_tagline: str | None = "Aveli",
    state_hash: str = STATE_HASH,
) -> SpecialOfferRead:
    return SpecialOfferRead(
        id=OFFER_ID,
        teacher_id=TEACHER_ID,
        price_amount_cents=1900,
        price_currency="sek",
        product_title=product_title,
        product_description=product_description,
        product_tagline=product_tagline,
        state_hash=state_hash,
        lifecycle_status="active",
        courses=[SpecialOfferCourse(course_id=COURSE_ID, position=1)],
    )


def _ready_state(**overrides: object) -> dict[str, object]:
    state: dict[str, object] = {
        "special_offer_id": str(OFFER_ID),
        "active_output_id": None,
        "active_media_asset_id": None,
        "state_hash": STATE_HASH,
        "product_title": "Premiumerbjudande",
        "product_description": "Backendstyrt erbjudande.",
        "product_tagline": "Aveli",
        "attempt_id": None,
        "status": None,
        "text_id": None,
        "source_count": 1,
        "overwrite_applied": False,
        "image_current": False,
        "image_required": True,
        "sellable": False,
        "checkout_ready": False,
        "prepared": False,
        "prepared_at": None,
        "price_currency": "sek",
        "formatted_price": "19 kr",
        "commerce_status": "image_required",
        "blocked_reason": "image_required",
        "product_title_ready": True,
        "product_description_ready": True,
        "product_surface_ready_for_prepare": True,
        "product_surface_ready_for_discovery": True,
    }
    state.update(overrides)
    return state


async def test_create_offer_state_persists_normalized_product_fields(monkeypatch):
    events: list[tuple[str, dict[str, object]]] = []

    @asynccontextmanager
    async def fake_write_transaction(*args, **kwargs):
        yield object()

    async def fake_validate_courses(*args, **kwargs):
        events.append(("validate_courses", dict(kwargs)))

    async def fake_create_special_offer(*args, **kwargs):
        events.append(("create_offer", dict(kwargs)))
        return {"id": OFFER_ID}

    async def fake_replace_courses(*args, **kwargs):
        events.append(("replace_courses", dict(kwargs)))

    async def fake_append_direct_moderation(*args, **kwargs):
        events.append(("direct_moderation", dict(kwargs)))
        return {"id": uuid_from_int(700)}

    async def fake_get_offer(*args, **kwargs):
        return _offer(
            product_title="Stort paket",
            product_description="Learn more at your pace.",
            product_tagline="Starta idag",
        )

    monkeypatch.setattr(execution_service, "_write_transaction", fake_write_transaction)
    monkeypatch.setattr(
        execution_service, "_validate_selected_courses", fake_validate_courses
    )
    monkeypatch.setattr(
        execution_service.special_offers_repo,
        "create_special_offer",
        fake_create_special_offer,
    )
    monkeypatch.setattr(
        execution_service.special_offers_repo,
        "replace_special_offer_courses",
        fake_replace_courses,
    )
    monkeypatch.setattr(
        execution_service.special_offer_usable_package_description_service,
        "append_direct_product_description_moderation_evidence",
        fake_append_direct_moderation,
    )
    monkeypatch.setattr(execution_service, "get_offer", fake_get_offer)

    created = await execution_service._create_offer_state(
        object(),
        teacher_id=TEACHER_ID,
        course_ids=[COURSE_ID],
        price_amount_cents=1900,
        price_currency="SEK",
        product_title="  Stort   paket  ",
        product_description="  Learn    more   at your pace.  ",
        product_tagline="  Starta   idag  ",
    )

    create_event = [event for event in events if event[0] == "create_offer"][0][1]
    assert create_event["product_title"] == "Stort paket"
    assert create_event["product_description"] == "Learn more at your pace."
    assert create_event["product_tagline"] == "Starta idag"
    moderation_event = [
        event for event in events if event[0] == "direct_moderation"
    ][0][1]
    assert moderation_event["decision"].normalized_text == (
        "Learn more at your pace."
    )
    assert moderation_event["decision"].approved is True
    assert created.product_title == "Stort paket"


async def test_update_execution_persists_product_fields_without_image_or_stripe(
    monkeypatch,
):
    events: list[tuple[str, dict[str, object]]] = []

    async def fake_get_offer(*args, **kwargs):
        return _offer(
            product_title="Gammalt erbjudande",
            product_description="Gammal text",
            product_tagline="Gammal tagline",
        )

    @asynccontextmanager
    async def fake_write_transaction(*args, **kwargs):
        yield object()

    async def fake_require_owned(*args, **kwargs):
        events.append(("owned", dict(kwargs)))

    async def fake_update_product_surface(*args, **kwargs):
        events.append(("product_surface", dict(kwargs)))

    async def fake_get_state(*args, **kwargs):
        return _ready_state(
            state_hash="b" * 64,
            product_title="Nytt erbjudande",
            product_description=None,
            product_tagline=None,
            product_description_ready=False,
            product_surface_ready_for_discovery=False,
        )

    async def fake_require_dependency(*args, **kwargs):
        events.append(("dependency", dict(kwargs)))
        return None

    async def fake_append_dependency(*args, **kwargs):
        events.append(("dependency_unbind", dict(kwargs)))
        return []

    async def fail_side_effect(*args, **kwargs):
        raise AssertionError("product copy update must not prepare image or Stripe")

    monkeypatch.setattr(execution_service, "get_offer", fake_get_offer)
    monkeypatch.setattr(execution_service, "_write_transaction", fake_write_transaction)
    monkeypatch.setattr(
        execution_service, "_require_owned_special_offer", fake_require_owned
    )
    monkeypatch.setattr(
        execution_service.special_offers_repo,
        "update_special_offer_product_surface",
        fake_update_product_surface,
    )
    monkeypatch.setattr(
        execution_service.special_offer_course_dependency_guard,
        "require_special_offer_dependency_confirmation",
        fake_require_dependency,
    )
    monkeypatch.setattr(
        execution_service.special_offer_course_dependency_guard,
        "append_course_dependency_invalidation_events_to_connection",
        fake_append_dependency,
    )
    monkeypatch.setattr(
        execution_service, "get_special_offer_execution_state", fake_get_state
    )
    monkeypatch.setattr(
        execution_service, "_ensure_current_prepare_image", fail_side_effect
    )
    monkeypatch.setattr(
        execution_service, "_resolve_prepare_stripe_mapping", fail_side_effect
    )

    updated = await execution_service.update_special_offer_execution(
        object(),
        special_offer_id=OFFER_ID,
        teacher_id=TEACHER_ID,
        product_title="  Nytt   erbjudande  ",
        product_description="   ",
        product_tagline=None,
    )

    dependency_event = [event for event in events if event[0] == "dependency"][0][1]
    assert dependency_event["changed_input_surfaces"] == [
        "product_title",
        "product_tagline",
        "product_description",
    ]
    product_event = [event for event in events if event[0] == "product_surface"][0][1]
    assert product_event["product_title"] == "Nytt erbjudande"
    assert product_event["product_description"] is None
    assert product_event["product_tagline"] is None
    assert updated["state_hash"] == "b" * 64
    assert updated["sellable"] is False


async def test_unchanged_direct_description_without_evidence_is_not_a_noop(
    monkeypatch,
):
    events: list[str] = []

    async def fake_get_offer(*args, **kwargs):
        return _offer(product_description="En redan sparad beskrivning")

    @asynccontextmanager
    async def fake_write_transaction(*args, **kwargs):
        yield object()

    async def fake_owned(*args, **kwargs):
        return {"state_hash": STATE_HASH}

    async def fake_append(*args, **kwargs):
        events.append("moderation_evidence")
        assert kwargs["decision"].normalized_text == "En redan sparad beskrivning"
        return {"id": uuid_from_int(701)}

    async def fake_state(*args, **kwargs):
        return _ready_state(product_description="En redan sparad beskrivning")

    monkeypatch.setattr(execution_service, "get_offer", fake_get_offer)
    monkeypatch.setattr(execution_service, "_write_transaction", fake_write_transaction)
    monkeypatch.setattr(execution_service, "_require_owned_special_offer", fake_owned)
    monkeypatch.setattr(
        execution_service.special_offer_usable_package_description_service,
        "append_direct_product_description_moderation_evidence",
        fake_append,
    )
    monkeypatch.setattr(
        execution_service, "get_special_offer_execution_state", fake_state
    )

    await execution_service.update_special_offer_execution(
        object(),
        special_offer_id=OFFER_ID,
        teacher_id=TEACHER_ID,
        product_description="En redan sparad beskrivning",
    )

    assert events == ["moderation_evidence"]


async def test_rejected_direct_description_is_not_persisted(monkeypatch):
    events: list[str] = []

    async def fake_get_offer(*args, **kwargs):
        return _offer(product_description="Tidigare godkänd beskrivning")

    @asynccontextmanager
    async def fake_write_transaction(*args, **kwargs):
        yield object()

    async def fake_owned(*args, **kwargs):
        return {"state_hash": STATE_HASH}

    async def fake_dependency(*args, **kwargs):
        return None

    async def fake_update(*args, **kwargs):
        events.append("updated")

    async def fake_append(*args, **kwargs):
        events.append("rejected_evidence")
        assert kwargs["decision"].approved is False
        assert kwargs["metadata"]["candidate_persisted"] is False
        return {"id": uuid_from_int(702)}

    usable_text_service = (
        execution_service.special_offer_usable_package_description_service
    )
    moderator = usable_text_service.FakeSpecialOfferPackageDescriptionModerationService(
        text_status="rejected"
    )
    rejected = usable_text_service.moderate_direct_product_description_candidate(
        "En ny men avvisad beskrivning", moderation_service=moderator
    )
    monkeypatch.setattr(execution_service, "get_offer", fake_get_offer)
    monkeypatch.setattr(execution_service, "_write_transaction", fake_write_transaction)
    monkeypatch.setattr(execution_service, "_require_owned_special_offer", fake_owned)
    monkeypatch.setattr(
        execution_service.special_offer_course_dependency_guard,
        "require_special_offer_dependency_confirmation",
        fake_dependency,
    )
    monkeypatch.setattr(
        execution_service.special_offers_repo,
        "update_special_offer_product_surface",
        fake_update,
    )
    monkeypatch.setattr(
        usable_text_service,
        "moderate_direct_product_description_candidate",
        lambda value: rejected,
    )
    monkeypatch.setattr(
        usable_text_service,
        "append_direct_product_description_moderation_evidence",
        fake_append,
    )

    with pytest.raises(special_offers_service.SpecialOfferDomainError) as exc_info:
        await execution_service.update_special_offer_execution(
            object(),
            special_offer_id=OFFER_ID,
            teacher_id=TEACHER_ID,
            product_description="En ny men avvisad beskrivning",
        )

    assert exc_info.value.code == (
        "special_offer_product_description_moderation_rejected"
    )
    assert events == ["rejected_evidence"]


async def test_update_execution_route_returns_package_invalidation_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_update_execution(*args, **kwargs):
        raise special_offers_service.SpecialOfferDomainError(
            "special_offer_package_description_invalidation_failed",
            status_code=503,
        )

    monkeypatch.setattr(
        special_offer_routes.special_offer_execution_service,
        "update_special_offer_execution",
        fake_update_execution,
    )

    with pytest.raises(special_offer_routes.HTTPException) as exc_info:
        await special_offer_routes.update_special_offer_execution(
            OFFER_ID,
            special_offer_routes.SpecialOfferExecutionUpdateRequest(
                product_title="Nytt erbjudande",
                special_offer_dependency_confirmation_hash="c" * 64,
            ),
            {"id": str(TEACHER_ID)},
        )

    assert exc_info.value.status_code == 503
    assert exc_info.value.detail == {
        "error_code": "special_offer_package_description_invalidation_failed"
    }


async def test_read_payload_returns_product_fields_and_readiness(monkeypatch):
    async def fake_get_offer(*args, **kwargs):
        return _offer()

    async def fake_current_package_description(*args, **kwargs):
        return None

    monkeypatch.setattr(
        special_offer_routes.special_offers_service,
        "get_offer",
        fake_get_offer,
    )
    monkeypatch.setattr(
        special_offer_routes.special_offer_package_description_service,
        "read_current_package_description_projection",
        fake_current_package_description,
    )

    payload = await special_offer_routes._build_special_offer_execution_payload(
        special_offer_id=str(OFFER_ID),
        execution_state=_ready_state(),
    )

    assert payload["product_title"] == "Premiumerbjudande"
    assert payload["product_description"] == "Backendstyrt erbjudande."
    assert payload["product_tagline"] == "Aveli"
    assert payload["product_title_ready"] is True
    assert payload["product_surface_ready_for_prepare"] is True


async def test_read_payload_exposes_derived_campaign_eligibility_reason(monkeypatch):
    async def fake_get_offer(*args, **kwargs):
        return _offer()

    async def fake_current_package_description(*args, **kwargs):
        return None

    async def fake_public_openability(*args, **kwargs):
        return SimpleNamespace(
            openable=False,
            blocker_code="campaign_offer_public_destination_unavailable",
            reason_code="special_offer_public_customer_composite_unavailable",
        )

    @asynccontextmanager
    async def fake_connection():
        yield object()

    monkeypatch.setattr(
        special_offer_routes.special_offers_service,
        "get_offer",
        fake_get_offer,
    )
    monkeypatch.setattr(
        special_offer_routes.special_offer_package_description_service,
        "read_current_package_description_projection",
        fake_current_package_description,
    )
    monkeypatch.setattr(
        special_offer_routes.special_offer_public_openability_service,
        "evaluate_public_openability",
        fake_public_openability,
    )
    monkeypatch.setattr(
        special_offer_routes,
        "pool",
        SimpleNamespace(connection=fake_connection),
    )

    payload = await special_offer_routes._build_special_offer_execution_payload(
        special_offer_id=str(OFFER_ID),
        execution_state=_ready_state(campaign_ready=True),
    )

    assert payload["campaign_eligible"] is False
    assert payload["campaign_eligibility_blocker"] == (
        "campaign_offer_public_destination_unavailable"
    )
    assert payload["campaign_eligibility_reason"] == (
        "special_offer_public_customer_composite_unavailable"
    )


async def test_read_payload_exposes_compositor_metadata_without_storage_internals(
    monkeypatch,
):
    async def fake_get_offer(*args, **kwargs):
        return _offer()

    async def fake_current_package_description(*args, **kwargs):
        return None

    async def fake_get_media_asset(*args, **kwargs):
        return {
            "id": str(MEDIA_ID),
            "media_type": "image",
            "purpose": "special_offer_composite_image",
            "state": "ready",
            "playback_format": "jpg",
            "playback_object_path": "special-offers/output.jpg",
        }

    monkeypatch.setattr(
        special_offer_routes.special_offers_service,
        "get_offer",
        fake_get_offer,
    )
    monkeypatch.setattr(
        special_offer_routes.media_assets_repo,
        "get_media_asset",
        fake_get_media_asset,
    )
    monkeypatch.setattr(
        special_offer_routes.special_offer_package_description_service,
        "read_current_package_description_projection",
        fake_current_package_description,
    )
    monkeypatch.setattr(
        special_offer_routes.storage_service,
        "get_storage_service",
        lambda bucket: SimpleNamespace(
            public_url=lambda object_path: f"https://media.example/{object_path}"
        ),
    )

    payload = await special_offer_routes._build_special_offer_execution_payload(
        special_offer_id=str(OFFER_ID),
        execution_state=_ready_state(
            active_output_id=uuid_from_int(666),
            active_media_asset_id=str(MEDIA_ID),
            active_compositor_version="legacy_square_v1",
            active_output_width=1600,
            active_output_height=1600,
            active_output_aspect_ratio=1.0,
        ),
    )

    assert payload["active_compositor_version"] == "legacy_square_v1"
    assert payload["active_output_width"] == 1600
    assert payload["active_output_height"] == 1600
    assert payload["active_output_aspect_ratio"] == 1.0
    assert payload["image"] == {
        "media_id": str(MEDIA_ID),
        "state": "ready",
        "resolved_url": "https://media.example/special-offers/output.jpg",
        "source_art_generation_id": None,
        "compositor_version": "legacy_square_v1",
        "output_width": 1600,
        "output_height": 1600,
        "aspect_ratio": 1.0,
    }
    assert "playback_object_path" not in payload["image"]


async def test_product_surface_validation_normalizes_blank_and_rejects_invalid_text():
    assert (
        special_offers_service.normalize_product_surface_field(
            "product_title",
            "  Sommar   paket  ",
        )
        == "Sommar paket"
    )
    assert (
        special_offers_service.normalize_product_surface_field(
            "product_tagline",
            "   ",
        )
        is None
    )

    with pytest.raises(special_offers_service.SpecialOfferDomainError) as too_long:
        special_offers_service.normalize_product_surface_field(
            "product_title",
            "x" * 97,
        )
    assert too_long.value.code == "special_offer_invalid_product_title"

    with pytest.raises(special_offers_service.SpecialOfferDomainError) as control:
        special_offers_service.normalize_product_surface_field(
            "product_description",
            "Rad ett\nRad tva",
        )
    assert control.value.code == "special_offer_invalid_product_description"


async def test_prepare_fails_without_product_title_before_side_effects(monkeypatch):
    events: list[str] = []

    async def fake_get_offer(*args, **kwargs):
        return _offer(product_title=None)

    async def fail_side_effect(*args, **kwargs):
        events.append("side_effect")
        raise AssertionError("prepare must stop before image, Stripe, or DB work")

    monkeypatch.setattr(execution_service, "get_offer", fake_get_offer)
    monkeypatch.setattr(
        execution_service, "_validate_selected_courses", fail_side_effect
    )
    monkeypatch.setattr(
        execution_service, "_ensure_current_prepare_image", fail_side_effect
    )
    monkeypatch.setattr(
        execution_service, "_resolve_prepare_stripe_mapping", fail_side_effect
    )

    with pytest.raises(execution_service.SpecialOfferDomainError) as exc_info:
        await execution_service.prepare_special_offer(
            object(),
            special_offer_id=OFFER_ID,
            teacher_id=TEACHER_ID,
        )

    assert exc_info.value.code == "product_title_required"
    assert events == []


async def test_readiness_projection_blocks_missing_product_title():
    projection = special_offer_readiness_projection_service.build_readiness_projection(
        {
            "lifecycle_status": "active",
            "state_hash": STATE_HASH,
            "prepared_state_hash": STATE_HASH,
            "prepared_at": object(),
            "stripe_product_id": "prod_offer",
            "active_stripe_price_id": "price_offer",
            "sellable": False,
            "checkout_ready": False,
            "image_current": True,
            "product_title_ready": False,
            "product_description_ready": True,
            "product_surface_ready_for_prepare": False,
            "product_surface_ready_for_discovery": False,
        },
        price_amount_cents=1900,
        price_currency="sek",
        state_hash=STATE_HASH,
    )

    assert projection["commerce_status"] == "product_title_required"
    assert projection["blocked_reason"] == "product_title_required"
    assert projection["product_title_ready"] is False
    assert projection["checkout_ready"] is False


async def test_readiness_projection_marks_square_legacy_stale_after_hybrid_switch():
    projection = special_offer_readiness_projection_service.build_readiness_projection(
        {
            "lifecycle_status": "active",
            "state_hash": STATE_HASH,
            "prepared_state_hash": STATE_HASH,
            "prepared_at": object(),
            "stripe_product_id": "prod_offer",
            "active_stripe_price_id": "price_offer",
            "sellable": True,
            "checkout_ready": True,
            "active_output_id": uuid_from_int(777),
            "active_compositor_version": "legacy_square_v1",
            "active_output_width": 1600,
            "active_output_height": 1600,
            "active_output_aspect_ratio": 1.0,
            "image_current": True,
            "product_title_ready": True,
            "product_description_ready": True,
            "product_surface_ready_for_prepare": True,
            "product_surface_ready_for_discovery": True,
        },
        price_amount_cents=1900,
        price_currency="sek",
        state_hash=STATE_HASH,
    )

    assert (
        special_offer_output_versioning.RUNTIME_REQUIRED_OUTPUT_SPEC
        == special_offer_output_versioning.LANDSCAPE_LUXURY_HYBRID_V1
    )
    assert projection["image_current"] is False
    assert projection["checkout_ready"] is False
    assert projection["commerce_status"] == "image_version_stale"
    assert projection["blocked_reason"] == "image_version_stale"


async def test_readiness_projection_marks_legacy_landscape_stale_when_hybrid_required():
    projection = special_offer_readiness_projection_service.build_readiness_projection(
        {
            "lifecycle_status": "active",
            "state_hash": STATE_HASH,
            "prepared_state_hash": STATE_HASH,
            "prepared_at": object(),
            "stripe_product_id": "prod_offer",
            "active_stripe_price_id": "price_offer",
            "sellable": True,
            "checkout_ready": True,
            "active_output_id": uuid_from_int(778),
            "active_compositor_version": "landscape_luxury_v1",
            "active_output_width": 1600,
            "active_output_height": 1000,
            "active_output_aspect_ratio": 1.6,
            "image_current": True,
            "product_title_ready": True,
            "product_description_ready": True,
            "product_surface_ready_for_prepare": True,
            "product_surface_ready_for_discovery": True,
        },
        price_amount_cents=1900,
        price_currency="sek",
        state_hash=STATE_HASH,
    )

    assert (
        special_offer_output_versioning.CANONICAL_SPECIAL_OFFER_OUTPUT_SPEC
        == special_offer_output_versioning.LANDSCAPE_LUXURY_HYBRID_V1
    )
    assert projection["image_current"] is False
    assert projection["checkout_ready"] is False
    assert projection["commerce_status"] == "image_version_stale"
    assert projection["blocked_reason"] == "image_version_stale"


async def test_readiness_projection_accepts_bound_hybrid_landscape_output():
    source_art_generation_id = uuid_from_int(779)
    projection = special_offer_readiness_projection_service.build_readiness_projection(
        {
            "lifecycle_status": "active",
            "state_hash": STATE_HASH,
            "prepared_state_hash": STATE_HASH,
            "prepared_at": object(),
            "stripe_product_id": "prod_offer",
            "active_stripe_price_id": "price_offer",
            "sellable": True,
            "checkout_ready": True,
            "active_output_id": uuid_from_int(780),
            "active_compositor_version": "landscape_luxury_hybrid_v1",
            "active_output_width": 1600,
            "active_output_height": 1000,
            "active_output_aspect_ratio": 1.6,
            "active_output_source_art_generation_id": source_art_generation_id,
            "active_source_art_generation_id": source_art_generation_id,
            "active_source_art_profile": "special_offer_key_art_v1",
            "active_source_art_input_hash": STATE_HASH,
            "image_current": True,
            "product_title_ready": True,
            "product_description_ready": True,
            "product_surface_ready_for_prepare": True,
            "product_surface_ready_for_discovery": True,
        },
        price_amount_cents=1900,
        price_currency="sek",
        state_hash=STATE_HASH,
    )

    assert projection["image_current"] is True
    assert projection["checkout_ready"] is True
    assert projection["activation_ready"] is True
    assert projection["active_compositor_version"] == "landscape_luxury_hybrid_v1"
    assert projection["active_output_source_art_generation_id"] == str(
        source_art_generation_id
    )


async def test_canonical_readiness_keeps_generation_staleness_advisory_only():
    projection = special_offer_readiness_projection_service.build_readiness_projection(
        {
            "lifecycle_status": "active",
            "product_title": "Ett användbart paket",
            "stripe_product_id": "prod_offer",
            "active_stripe_price_id": "price_offer",
            "sellable": True,
            "checkout_ready": True,
            "campaign_ready": True,
            "discovery_ready": True,
            "usable_selected_key_art": True,
            "usable_image_source_kind": "teacher_upload",
            "usable_package_description": True,
            "package_description_source_kind": "direct_product_description",
            "usable_customer_composite": True,
            "composite_current": True,
            "commerce_mapping_current": True,
            "stripe_product_valid": True,
            "active_price_valid": True,
            "generation_context_stale": True,
            "blocker_codes": [],
            "advisory_codes": ["generation_context_stale"],
            "active_compositor_version": "landscape_luxury_hybrid_v1",
            "active_output_width": 1600,
            "active_output_height": 1000,
        },
        price_amount_cents=1900,
        price_currency="sek",
        state_hash=STATE_HASH,
    )

    assert projection["checkout_ready"] is True
    assert projection["campaign_ready"] is True
    assert projection["discovery_ready"] is True
    assert projection["generation_context_stale"] is True
    assert projection["blocker_codes"] == []
    assert projection["advisory_codes"] == ["generation_context_stale"]


async def test_canonical_readiness_normalizes_null_composite_blocker() -> None:
    projection = special_offer_readiness_projection_service.build_readiness_projection(
        {
            "lifecycle_status": "active",
            "product_title": "Ett användbart paket",
            "stripe_product_id": "prod_offer",
            "active_stripe_price_id": "price_offer",
            "sellable": False,
            "checkout_ready": False,
            "campaign_ready": False,
            "discovery_ready": False,
            "usable_selected_key_art": True,
            "usable_package_description": True,
            "usable_customer_composite": None,
            "composite_current": None,
            "composite_blocker": "special_offer_composite_stale",
            "commerce_mapping_current": False,
            "stripe_product_valid": True,
            "active_price_valid": True,
            "blocker_codes": ["special_offer_commerce_mapping_stale"],
            "primary_blocker": "special_offer_commerce_mapping_stale",
        },
        price_amount_cents=1900,
        price_currency="sek",
        state_hash=STATE_HASH,
    )

    assert projection["composite_current"] is False
    assert projection["blocker_codes"] == [
        "special_offer_composite_stale",
        "special_offer_commerce_mapping_stale",
    ]
    assert projection["primary_blocker"] == "special_offer_composite_stale"
    assert projection["blocked_reason"] == "special_offer_composite_stale"


async def test_no_course_title_fallback_and_hash_authority_are_explicit():
    prepare_source = inspect.getsource(execution_service._validate_prepare_subject)
    baseline_source = Path(
        "backend/supabase/baseline_v2_slots/"
        "V2_0051_special_offer_product_surface_fields.sql"
    ).read_text(encoding="utf-8")

    assert "require_prepare_product_title" in prepare_source
    assert "course.title" not in prepare_source
    assert "course_title" not in prepare_source
    assert (
        "product_title=%s|product_description=%s|product_tagline=%s" in baseline_source
    )
    assert "new.prepared_state_hash := null" in baseline_source
    assert "new.active_stripe_price_id := null" in baseline_source
