from __future__ import annotations

from datetime import datetime, timezone
import inspect
from uuid import UUID

import pytest
from pydantic import ValidationError

from app.schemas.offers_operational_summary import (
    FAMILY_PREMIUM_PROGRESSION_AUTHORITY,
    INTRO_COMPLETION_SPECIAL_OFFER_ELIGIBILITY_AUTHORITY,
    OFFERS_OPERATIONAL_SUMMARY_ENVELOPE_ID,
    SPECIAL_OFFER_COMPOSITE_IMAGE_AUTHORITY,
    SPECIAL_OFFER_DOMAIN_AUTHORITY,
    SPECIAL_OFFER_EXECUTION_AUTHORITY,
    OffersOperationalSummaryEnvelope,
)
from app.schemas.special_offers import SpecialOfferCourse, SpecialOfferRead
from app.services import offers_operational_summary_service
from app.services.intro_completion_special_offer_eligibility_service import (
    EligibilityGenerationResult,
)
from app.services.special_offer_output_versioning import RUNTIME_REQUIRED_OUTPUT_SPEC
from app.services.special_offer_package_description_service import (
    SpecialOfferPackageDescriptionRuntimeProjection,
)
from app.services.special_offer_readiness_projection_service import (
    build_readiness_projection,
)


TEACHER_ID = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
SPECIAL_OFFER_ID = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
COURSE_ID = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"
PREMIUM_COURSE_ID = "dddddddd-dddd-4ddd-8ddd-dddddddddddd"
ELIGIBILITY_ID = "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee"
GENERATION_ID = "ffffffff-ffff-4fff-8fff-ffffffffffff"
OUTPUT_ID = "11111111-2222-4333-8444-555555555555"
MEDIA_ASSET_ID = "22222222-3333-4444-8555-666666666666"
STATE_HASH = "a" * 64
SOURCE_ART_HASH = "b" * 64


def _now() -> datetime:
    return datetime(2026, 7, 10, 12, 0, tzinfo=timezone.utc)


def _special_offer(*, lifecycle_status: str = "active") -> SpecialOfferRead:
    return SpecialOfferRead(
        id=UUID(SPECIAL_OFFER_ID),
        teacher_id=UUID(TEACHER_ID),
        price_amount_cents=1900,
        price_currency="sek",
        product_title="Secret Offer Title",
        product_description="Secret offer description.",
        product_tagline="Secret tagline",
        state_hash=STATE_HASH,
        prepared_state_hash=STATE_HASH,
        prepared_at=_now(),
        stripe_product_id="prod_secret",
        active_stripe_price_id="price_secret",
        sellable=True,
        lifecycle_status=lifecycle_status,
        courses=[
            SpecialOfferCourse(
                course_id=UUID(COURSE_ID),
                position=1,
            )
        ],
    )


def _readiness_projection(*, image_current: bool = True) -> dict[str, object]:
    readiness = {
        "special_offer_id": SPECIAL_OFFER_ID,
        "lifecycle_status": "active",
        "prepared_state_hash": STATE_HASH,
        "state_hash": STATE_HASH,
        "prepared_at": _now(),
        "sellable": True,
        "stripe_product_id": "prod_secret",
        "active_stripe_price_id": "price_secret",
        "product_title_ready": True,
        "product_description_ready": True,
        "product_surface_ready_for_prepare": True,
        "product_surface_ready_for_discovery": True,
        "checkout_ready": True,
        "image_current": image_current,
        "active_output_id": OUTPUT_ID,
        "active_compositor_version": RUNTIME_REQUIRED_OUTPUT_SPEC.compositor_version,
        "active_output_width": RUNTIME_REQUIRED_OUTPUT_SPEC.output_width,
        "active_output_height": RUNTIME_REQUIRED_OUTPUT_SPEC.output_height,
        "active_output_source_art_generation_id": GENERATION_ID,
        "active_source_art_generation_id": GENERATION_ID,
        "active_source_art_profile": "premium_path",
        "active_source_art_input_hash": SOURCE_ART_HASH,
    }
    projection = build_readiness_projection(
        readiness,
        price_amount_cents=1900,
        price_currency="sek",
        state_hash=STATE_HASH,
    )
    projection["special_offer_id"] = SPECIAL_OFFER_ID
    return projection


def _execution_state() -> dict[str, object]:
    return {
        "special_offer_id": SPECIAL_OFFER_ID,
        "active_output_id": OUTPUT_ID,
        "active_media_asset_id": MEDIA_ASSET_ID,
        "attempt_id": "33333333-4444-4555-8666-777777777777",
        "state_hash": STATE_HASH,
        "product_title": "Secret Offer Title",
        "product_description": "Secret offer description.",
        "product_tagline": "Secret tagline",
        "status": "succeeded",
        "text_id": "special_offer.ready",
        "image_current": True,
        "image_required": False,
    }


def _eligibility_result() -> EligibilityGenerationResult:
    return EligibilityGenerationResult(
        outcome="eligibility_created",
        mode="write",
        trigger_source="intro_transition_milestone",
        user_id="3876c39c-b4e6-532e-ab1e-be29cb613a3f",
        course_id=COURSE_ID,
        lesson_id="e28219bb-1215-5167-be86-202187a0a6c6",
        completion_id="93ef11e8-2589-5ef3-8867-dfabc18f9a53",
        intro_course_id=COURSE_ID,
        special_offer_id=SPECIAL_OFFER_ID,
        offer_config_id="premium_offer_family_binding:family-one",
        eligibility_id=ELIGIBILITY_ID,
        milestone_id="88888888-9999-4aaa-8bbb-cccccccccccc",
        basis_id="77777777-8888-4999-8aaa-bbbbbbbbbbbb",
    )


def _family_candidate(*, state: str = "eligible_draft_candidate") -> dict[str, object]:
    return {
        "source_authority": "family_premium_progression",
        "candidate_id": "family_candidate_one",
        "course_group_id": "family_one",
        "family_title": "Secret Family Title",
        "intro_course_id": COURSE_ID,
        "included_premium_course_ids": [PREMIUM_COURSE_ID],
        "progression_class": "two_step_premium_path",
        "candidate_state": state,
        "draft_status": "candidate_only",
        "suggested_product_title": "Secret Suggested Product",
    }


def _package_description_projection() -> SpecialOfferPackageDescriptionRuntimeProjection:
    return SpecialOfferPackageDescriptionRuntimeProjection(
        package_description="Secret generated package description that must not leak.",
        lineage={
            "generation_id": GENERATION_ID,
            "description_profile": "default",
            "runtime_language": "sv",
            "input_hash": SOURCE_ART_HASH,
            "prompt_template_version": "special_offer_package_description_v1",
            "prompt_template_hash": "c" * 64,
            "generated_text_hash": "d" * 64,
            "moderation_status": "approved",
            "current": True,
        },
    )


def test_envelope_preserves_offers_summary_ownership():
    envelope = (
        offers_operational_summary_service.produce_offers_operational_summary_envelope(
            special_offers=[_special_offer()],
            readiness_projections=[_readiness_projection()],
            execution_states=[_execution_state()],
            eligibility_results=[_eligibility_result()],
            family_offer_candidates=[_family_candidate()],
            package_description_projections=[_package_description_projection()],
            produced_at=_now(),
        )
    )

    assert envelope.envelope_id == OFFERS_OPERATIONAL_SUMMARY_ENVELOPE_ID
    assert envelope.operational_space == "offers"
    assert envelope.summary_owner == "special_offer_authority"
    assert envelope.freshness == "fresh"
    assert envelope.availability == "available"
    assert envelope.accepted_teacher_relevance == "high"
    assert SPECIAL_OFFER_DOMAIN_AUTHORITY in envelope.source_authorities
    assert SPECIAL_OFFER_EXECUTION_AUTHORITY in envelope.source_authorities
    assert FAMILY_PREMIUM_PROGRESSION_AUTHORITY in envelope.source_authorities
    assert (
        INTRO_COMPLETION_SPECIAL_OFFER_ELIGIBILITY_AUTHORITY
        in envelope.source_authorities
    )
    assert {action.target_source_authority for action in envelope.delegated_action_references} >= {
        SPECIAL_OFFER_EXECUTION_AUTHORITY,
        FAMILY_PREMIUM_PROGRESSION_AUTHORITY,
        INTRO_COMPLETION_SPECIAL_OFFER_ELIGIBILITY_AUTHORITY,
    }


def test_envelope_exposes_references_not_raw_offer_payload():
    envelope = (
        offers_operational_summary_service.produce_offers_operational_summary_envelope(
            special_offers=[_special_offer()],
            readiness_projections=[_readiness_projection()],
            execution_states=[_execution_state()],
            eligibility_results=[_eligibility_result()],
            family_offer_candidates=[_family_candidate()],
            package_description_projections=[_package_description_projection()],
            produced_at=_now(),
        )
    )

    rendered = repr(envelope.model_dump(mode="json"))

    assert SPECIAL_OFFER_ID in rendered
    assert "Secret Offer Title" not in rendered
    assert "Secret offer description" not in rendered
    assert "Secret tagline" not in rendered
    assert "Secret Family Title" not in rendered
    assert "Secret Suggested Product" not in rendered
    assert "Secret generated package description" not in rendered
    assert "prod_secret" not in rendered
    assert "price_secret" not in rendered
    assert "formatted_price" not in rendered
    assert "primary_teacher_outcome" not in rendered
    assert "teacher_capability" not in rendered
    assert "summary_composition" not in rendered


def test_absent_envelope_does_not_claim_empty_source_truth():
    envelope = (
        offers_operational_summary_service.produce_offers_operational_summary_envelope(
            produced_at=_now(),
        )
    )

    assert envelope.freshness == "absent"
    assert envelope.availability == "absent"
    assert envelope.accepted_teacher_relevance == "none"
    assert envelope.source_authorities == ()
    assert envelope.source_references == ()
    assert envelope.source_projection_references == ()
    assert any("not proof" in limit for limit in envelope.trust_limits)


def test_degraded_readiness_preserves_source_owned_degradation():
    envelope = (
        offers_operational_summary_service.produce_offers_operational_summary_envelope(
            special_offers=[_special_offer()],
            readiness_projections=[_readiness_projection(image_current=False)],
            produced_at=_now(),
        )
    )

    assert envelope.freshness == "degraded"
    assert envelope.availability == "degraded"
    assert envelope.accepted_teacher_relevance == "blocked"
    assert any(item.kind == "safe_wait" for item in envelope.meaning)
    assert any(
        action.target_source_authority == SPECIAL_OFFER_COMPOSITE_IMAGE_AUTHORITY
        for action in envelope.delegated_action_references
    )


def test_conflicting_execution_state_preserves_conflict():
    envelope = (
        offers_operational_summary_service.produce_offers_operational_summary_envelope(
            execution_states=[
                {
                    "special_offer_id": SPECIAL_OFFER_ID,
                    "status": "special_offer_output_conflict",
                    "blocked_reason": "special_offer_output_conflict",
                }
            ],
            produced_at=_now(),
        )
    )

    assert envelope.freshness == "conflicting"
    assert envelope.availability == "unavailable"
    assert envelope.accepted_teacher_relevance == "blocked"
    assert any(item.kind == "safe_wait" for item in envelope.meaning)


def test_schema_rejects_unaccepted_authority_and_tos_ownership():
    with pytest.raises(ValidationError):
        OffersOperationalSummaryEnvelope(
            operational_space="teacher_operating_system",
            freshness="fresh",
            availability="available",
            lifecycle="accepted",
            accepted_teacher_relevance="normal",
            summary_meaning="Invalid owner.",
            source_authorities=("teacher_operating_system",),
            produced_at=_now(),
        )


def test_service_rejects_raw_payloads_for_typed_boundaries():
    with pytest.raises(ValueError, match="typed Special Offer"):
        offers_operational_summary_service.produce_offers_operational_summary_envelope(
            special_offers=[{"id": SPECIAL_OFFER_ID}],  # type: ignore[list-item]
            produced_at=_now(),
        )

    with pytest.raises(ValueError, match="accepted Special Offer readiness"):
        offers_operational_summary_service.produce_offers_operational_summary_envelope(
            readiness_projections={"checkout_ready": True},  # type: ignore[arg-type]
            produced_at=_now(),
        )


def test_service_does_not_import_tos_or_runtime_owners():
    source = inspect.getsource(offers_operational_summary_service)

    forbidden = (
        "from ..repositories",
        "import repositories",
        "from ..routes",
        "import routes",
        "frontend.",
        "providers.",
        "teacher_operating_system",
        "communication_operational_summary",
        "teaching_operational_summary",
        "learners_operational_summary",
        "courses_operational_summary",
    )
    for token in forbidden:
        assert token not in source


def test_offers_capability_flags_preserve_summary_production_boundary():
    capabilities = (
        offers_operational_summary_service.read_offers_operational_summary_capabilities()
    )

    assert capabilities["authority_phase"] == "OFFER-SPH.1"
    assert capabilities["special_offer_authority_owns_envelope"] is True
    assert capabilities["tos_owns_summary_composition_only"] is True
    assert capabilities["consumes_accepted_offer_projections"] is True
    assert capabilities["raw_projection_exposure"] is False
    assert capabilities["raw_database_rows"] is False
    assert capabilities["route_payload_exposure"] is False
    assert capabilities["product_copy_exposure"] is False
    assert capabilities["generated_text_exposure"] is False
    assert capabilities["media_url_exposure"] is False
    assert capabilities["provider_state"] is False
    assert capabilities["frontend_inference"] is False
    assert capabilities["dashboard_behavior"] is False
    assert capabilities["primary_teacher_outcome"] is False
    assert capabilities["teacher_capability"] is False
    assert capabilities["summary_composition"] is False
