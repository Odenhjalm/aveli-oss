from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from ..schemas.offers_operational_summary import (
    BACKEND_TEXT_CATALOG_AUTHORITY,
    COURSE_ACCESS_AUTHORITY,
    COURSE_PUBLIC_SURFACE_AUTHORITY,
    FAMILY_PREMIUM_PROGRESSION_AUTHORITY,
    INTRO_COMPLETION_SPECIAL_OFFER_ELIGIBILITY_AUTHORITY,
    INTRO_TRANSITION_MILESTONE_AUTHORITY,
    MEDIA_PIPELINE_AUTHORITY,
    MEDIA_UNIFIED_AUTHORITY,
    OFFERS_SUMMARY_OWNER,
    PREMIUM_OFFER_FAMILY_BINDING_AUTHORITY,
    SPECIAL_OFFER_COMPOSITE_IMAGE_AUTHORITY,
    SPECIAL_OFFER_DOMAIN_AUTHORITY,
    SPECIAL_OFFER_DISCOVERY_FEED_AUTHORITY,
    SPECIAL_OFFER_EXECUTION_AUTHORITY,
    OffersDelegatedActionAvailability,
    OffersOperationalSummaryDelegatedActionReference,
    OffersOperationalSummaryEnvelope,
    OffersOperationalSummaryFreshness,
    OffersOperationalSummaryMeaning,
    OffersOperationalSummaryProjectionReference,
    OffersOperationalSummarySourceReference,
)
from ..schemas.special_offers import SpecialOfferRead
from .intro_completion_special_offer_eligibility_service import (
    EligibilityGenerationResult,
)
from .special_offer_checkout_availability import is_special_offer_checkout_available
from .special_offer_package_description_service import (
    SpecialOfferPackageDescriptionRuntimeProjection,
)


AUTHORITY_PHASE = "OFFER-SPH.1"
AUTHORITY_OWNER = OFFERS_SUMMARY_OWNER

_CONFLICT_TOKENS = {"conflict", "mismatch"}
_UNAVAILABLE_TOKENS = {"unavailable", "not_found", "missing_authority"}
_RECOVERING_STATUSES = {"queued", "running", "pending", "retrying", "recovering"}
_FAILED_STATUSES = {"failed", "errored", "error"}
_BLOCKED_CANDIDATE_STATES = {
    "blocked_existing_active_offer",
    "blocked_archived_offer_manual_review",
    "blocked_no_premium_path",
    "blocked_one_premium_continuation",
    "blocked_probe_or_test",
    "blocked_ambiguous_progression",
}
_ELIGIBLE_OUTCOMES = {"eligible_dry_run", "eligibility_created"}
_DEGRADED_ELIGIBILITY_OUTCOMES = {
    "skipped_family_binding_offer_not_ready",
    "skipped_family_binding_provider_missing",
    "skipped_missing_family_offer_binding",
    "skipped_invalid_offer_binding",
    "skipped_invalid_transition_window",
    "skipped_invalid_intro_alignment",
    "skipped_missing_basis_reference",
}


def _dedupe_strings(values: Iterable[str | None]) -> tuple[str, ...]:
    return tuple(sorted({value for value in values if value}))


def _produced_at(produced_at: datetime | None) -> datetime:
    return produced_at if produced_at is not None else datetime.now(UTC)


def _ensure_typed_sequence(
    name: str,
    items: Sequence[object] | None,
    accepted_types: tuple[type[object], ...],
) -> tuple[object, ...]:
    if items is None:
        return ()
    if isinstance(items, (str, bytes, Mapping)):
        raise ValueError(
            f"offers envelope accepts only typed {name} projections, not raw payloads"
        )
    accepted = tuple(items)
    invalid = [item for item in accepted if not isinstance(item, accepted_types)]
    if invalid:
        raise ValueError(
            f"offers envelope accepts only typed {name} projections, not raw payloads"
        )
    return accepted


def _ensure_mapping_sequence(
    name: str,
    items: Sequence[Mapping[str, Any]] | None,
) -> tuple[Mapping[str, Any], ...]:
    if items is None:
        return ()
    if isinstance(items, (str, bytes, Mapping)):
        raise ValueError(
            f"offers envelope accepts only accepted {name} mappings as a sequence"
        )
    accepted = tuple(items)
    invalid = [item for item in accepted if not isinstance(item, Mapping)]
    if invalid:
        raise ValueError(
            f"offers envelope accepts only accepted {name} mappings"
        )
    return accepted


def _special_offers(
    items: Sequence[SpecialOfferRead] | None,
) -> tuple[SpecialOfferRead, ...]:
    typed = _ensure_typed_sequence("Special Offer", items, (SpecialOfferRead,))
    return tuple(item for item in typed if isinstance(item, SpecialOfferRead))


def _eligibility_results(
    items: Sequence[EligibilityGenerationResult] | None,
) -> tuple[EligibilityGenerationResult, ...]:
    typed = _ensure_typed_sequence(
        "Intro Completion Special Offer Eligibility",
        items,
        (EligibilityGenerationResult,),
    )
    return tuple(
        item for item in typed if isinstance(item, EligibilityGenerationResult)
    )


def _package_description_projections(
    items: Sequence[SpecialOfferPackageDescriptionRuntimeProjection] | None,
) -> tuple[SpecialOfferPackageDescriptionRuntimeProjection, ...]:
    typed = _ensure_typed_sequence(
        "Special Offer package description",
        items,
        (SpecialOfferPackageDescriptionRuntimeProjection,),
    )
    return tuple(
        item
        for item in typed
        if isinstance(item, SpecialOfferPackageDescriptionRuntimeProjection)
    )


def _text(value: object | None) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized or None


def _mapping_text(mapping: Mapping[str, Any], *keys: str) -> str | None:
    for key in keys:
        value = _text(mapping.get(key))
        if value is not None:
            return value
    return None


def _mapping_identifier(
    mapping: Mapping[str, Any],
    *,
    fallback: str,
    keys: tuple[str, ...] = (
        "special_offer_id",
        "candidate_id",
        "eligibility_id",
        "state_hash",
        "generation_id",
    ),
) -> str:
    return _mapping_text(mapping, *keys) or fallback


def _lineage_text(
    projection: SpecialOfferPackageDescriptionRuntimeProjection,
    key: str,
) -> str | None:
    return _text(projection.lineage.get(key))


def _has_any_input(
    special_offers: tuple[SpecialOfferRead, ...],
    readiness_projections: tuple[Mapping[str, Any], ...],
    execution_states: tuple[Mapping[str, Any], ...],
    eligibility_results: tuple[EligibilityGenerationResult, ...],
    family_offer_candidates: tuple[Mapping[str, Any], ...],
    package_description_projections: tuple[
        SpecialOfferPackageDescriptionRuntimeProjection,
        ...,
    ],
) -> bool:
    return any(
        (
            special_offers,
            readiness_projections,
            execution_states,
            eligibility_results,
            family_offer_candidates,
            package_description_projections,
        )
    )


def _contains_token(value: str | None, tokens: set[str]) -> bool:
    if value is None:
        return False
    normalized = value.strip().lower()
    return any(token in normalized for token in tokens)


def _mapping_contains_token(mapping: Mapping[str, Any], tokens: set[str]) -> bool:
    values = (
        _mapping_text(mapping, "blocked_reason"),
        _mapping_text(mapping, "activation_blocked_reason"),
        _mapping_text(mapping, "commerce_status"),
        _mapping_text(mapping, "status"),
        _mapping_text(mapping, "candidate_state"),
        _mapping_text(mapping, "image_blocked_reason"),
    )
    return any(_contains_token(value, tokens) for value in values)


def _readiness_checkout_available(readiness: Mapping[str, Any]) -> bool:
    if any(
        key in readiness
        for key in (
            "lifecycle_status",
            "prepared_state_hash",
            "active_stripe_price_id",
            "package_description_generation_id",
        )
    ):
        return is_special_offer_checkout_available(readiness)
    return readiness.get("checkout_ready") is True


def _readiness_is_degraded(readiness: Mapping[str, Any]) -> bool:
    return (
        readiness.get("blocked_reason") is not None
        or readiness.get("activation_blocked_reason") is not None
        or readiness.get("image_blocked_reason") is not None
        or readiness.get("sellable") is False
        or readiness.get("image_current") is False
        or readiness.get("product_surface_ready_for_discovery") is False
        or (
            readiness.get("checkout_ready") is not None
            and not _readiness_checkout_available(readiness)
        )
    )


def _execution_is_degraded(execution_state: Mapping[str, Any]) -> bool:
    status = (_mapping_text(execution_state, "status") or "").lower()
    return (
        status in _FAILED_STATUSES
        or execution_state.get("image_required") is True
        or execution_state.get("image_current") is False
        or execution_state.get("blocked_reason") is not None
    )


def _candidate_is_degraded(candidate: Mapping[str, Any]) -> bool:
    state = (_mapping_text(candidate, "candidate_state") or "").lower()
    return state in _BLOCKED_CANDIDATE_STATES


def _eligibility_is_degraded(result: EligibilityGenerationResult) -> bool:
    return result.outcome in _DEGRADED_ELIGIBILITY_OUTCOMES


def _freshness_for(
    special_offers: tuple[SpecialOfferRead, ...],
    readiness_projections: tuple[Mapping[str, Any], ...],
    execution_states: tuple[Mapping[str, Any], ...],
    eligibility_results: tuple[EligibilityGenerationResult, ...],
    family_offer_candidates: tuple[Mapping[str, Any], ...],
    package_description_projections: tuple[
        SpecialOfferPackageDescriptionRuntimeProjection,
        ...,
    ],
) -> OffersOperationalSummaryFreshness:
    if not _has_any_input(
        special_offers,
        readiness_projections,
        execution_states,
        eligibility_results,
        family_offer_candidates,
        package_description_projections,
    ):
        return "absent"

    if (
        any(
            _mapping_contains_token(item, _CONFLICT_TOKENS)
            for item in (*readiness_projections, *execution_states)
        )
        or any(
            _contains_token(result.outcome, _CONFLICT_TOKENS)
            or _contains_token(result.detail, _CONFLICT_TOKENS)
            for result in eligibility_results
        )
    ):
        return "conflicting"

    if any(
        _mapping_contains_token(item, _UNAVAILABLE_TOKENS)
        for item in (*readiness_projections, *execution_states)
    ):
        return "unavailable"

    if (
        any(
            (_mapping_text(item, "status") or "").lower()
            in _RECOVERING_STATUSES | _FAILED_STATUSES
            for item in execution_states
        )
        or any(result.outcome == "generator_error" for result in eligibility_results)
    ):
        return "recovering"

    if (
        any(_readiness_is_degraded(item) for item in readiness_projections)
        or any(_execution_is_degraded(item) for item in execution_states)
        or any(_candidate_is_degraded(item) for item in family_offer_candidates)
        or any(_eligibility_is_degraded(item) for item in eligibility_results)
        or any(
            projection.lineage.get("current") is False
            for projection in package_description_projections
        )
    ):
        return "degraded"

    return "fresh"


def _availability_for(freshness: OffersOperationalSummaryFreshness) -> str:
    if freshness == "absent":
        return "absent"
    if freshness in {"unavailable", "conflicting"}:
        return "unavailable"
    if freshness in {"stale", "degraded", "recovering", "unknown"}:
        return "degraded"
    return "available"


def _lifecycle_for(freshness: OffersOperationalSummaryFreshness) -> str:
    if freshness in {
        "absent",
        "unavailable",
        "stale",
        "degraded",
        "conflicting",
        "recovering",
    }:
        return freshness
    return "accepted"


def _has_high_relevance(
    special_offers: tuple[SpecialOfferRead, ...],
    readiness_projections: tuple[Mapping[str, Any], ...],
    eligibility_results: tuple[EligibilityGenerationResult, ...],
    family_offer_candidates: tuple[Mapping[str, Any], ...],
) -> bool:
    return (
        any(offer.lifecycle_status in {"prepared", "active"} for offer in special_offers)
        or any(
            item.get("activation_ready") is True
            or item.get("checkout_ready") is True
            or item.get("sellable") is True
            for item in readiness_projections
        )
        or any(result.outcome in _ELIGIBLE_OUTCOMES for result in eligibility_results)
        or any(
            _mapping_text(item, "candidate_state") == "eligible_draft_candidate"
            for item in family_offer_candidates
        )
    )


def _relevance_for(
    freshness: OffersOperationalSummaryFreshness,
    special_offers: tuple[SpecialOfferRead, ...],
    readiness_projections: tuple[Mapping[str, Any], ...],
    eligibility_results: tuple[EligibilityGenerationResult, ...],
    family_offer_candidates: tuple[Mapping[str, Any], ...],
) -> str:
    if freshness == "absent":
        return "none"
    if freshness in {"unavailable", "conflicting", "degraded", "recovering"}:
        return "blocked"
    if _has_high_relevance(
        special_offers,
        readiness_projections,
        eligibility_results,
        family_offer_candidates,
    ):
        return "high"
    return "normal"


def _summary_meaning(
    freshness: OffersOperationalSummaryFreshness,
    readiness_projections: tuple[Mapping[str, Any], ...],
    eligibility_results: tuple[EligibilityGenerationResult, ...],
    family_offer_candidates: tuple[Mapping[str, Any], ...],
) -> str:
    if freshness == "absent":
        return (
            "Offers has no accepted Operational Summary Envelope available "
            "for TOS consumption."
        )
    if freshness == "conflicting":
        return (
            "Offers meaning is conflicting and must remain with Special Offer "
            "Authority for resolution."
        )
    if freshness == "unavailable":
        return (
            "Offers has accepted source meaning, but opportunity meaning is "
            "not currently available for trusted composition."
        )
    if freshness == "recovering":
        return (
            "Offers has accepted opportunity meaning with source-owned recovery "
            "context available."
        )
    if freshness == "degraded":
        return (
            "Offers has accepted opportunity meaning with blocked, stale, or "
            "incomplete readiness."
        )
    if any(result.outcome in _ELIGIBLE_OUTCOMES for result in eligibility_results):
        return "Offers has accepted learner-specific Premium readiness meaning."
    if any(
        _mapping_text(item, "candidate_state") == "eligible_draft_candidate"
        for item in family_offer_candidates
    ):
        return "Offers has accepted Premium opportunity candidate meaning."
    if any(item.get("checkout_ready") is True for item in readiness_projections):
        return "Offers has accepted Special Offer checkout-readiness meaning."
    return "Offers has accepted educational opportunity meaning for TOS composition."


def _orientation(
    freshness: OffersOperationalSummaryFreshness,
    has_input: bool,
) -> tuple[str, ...]:
    if not has_input:
        return (
            "No accepted Offers envelope is currently available.",
            "Absence is not proof that Offers has no meaningful opportunity work.",
        )
    orientation = [
        "Offers meaning is available through accepted offer source projections.",
        "Source truth remains with Offer Source Authorities.",
    ]
    if freshness in {"stale", "degraded", "recovering", "conflicting", "unavailable"}:
        orientation.append(
            "Freshness, degradation, recovery, or conflict must remain visible to TOS."
        )
    return tuple(orientation)


def _projection_references(
    special_offers: tuple[SpecialOfferRead, ...],
    readiness_projections: tuple[Mapping[str, Any], ...],
    execution_states: tuple[Mapping[str, Any], ...],
    eligibility_results: tuple[EligibilityGenerationResult, ...],
    family_offer_candidates: tuple[Mapping[str, Any], ...],
    package_description_projections: tuple[
        SpecialOfferPackageDescriptionRuntimeProjection,
        ...,
    ],
    accepted_at: datetime,
) -> tuple[OffersOperationalSummaryProjectionReference, ...]:
    refs: dict[str, OffersOperationalSummaryProjectionReference] = {}

    def add(
        *,
        projection_ref: str,
        source_authority: str,
        projection_type: str,
        projection_version: str,
    ) -> None:
        refs[projection_ref] = OffersOperationalSummaryProjectionReference(
            projection_ref=projection_ref,
            source_authority=source_authority,
            projection_type=projection_type,
            projection_version=projection_version,
            accepted_at=accepted_at,
        )

    for offer in special_offers:
        add(
            projection_ref=f"{SPECIAL_OFFER_DOMAIN_AUTHORITY}:special_offer:{offer.id}",
            source_authority=SPECIAL_OFFER_DOMAIN_AUTHORITY,
            projection_type="special_offer_state",
            projection_version="special_offer_state_v1",
        )
    for index, readiness in enumerate(readiness_projections):
        identifier = _mapping_identifier(readiness, fallback=f"index:{index}")
        add(
            projection_ref=f"{SPECIAL_OFFER_DOMAIN_AUTHORITY}:readiness:{identifier}",
            source_authority=SPECIAL_OFFER_DOMAIN_AUTHORITY,
            projection_type="special_offer_readiness",
            projection_version="special_offer_readiness_v1",
        )
    for index, state in enumerate(execution_states):
        identifier = _mapping_identifier(state, fallback=f"index:{index}")
        add(
            projection_ref=f"{SPECIAL_OFFER_EXECUTION_AUTHORITY}:execution:{identifier}",
            source_authority=SPECIAL_OFFER_EXECUTION_AUTHORITY,
            projection_type="special_offer_execution_state",
            projection_version="special_offer_execution_state_v1",
        )
    for index, result in enumerate(eligibility_results):
        identifier = (
            result.eligibility_id
            or result.basis_id
            or result.milestone_id
            or result.completion_id
            or f"{result.user_id}:{result.course_id}:{index}"
        )
        add(
            projection_ref=(
                f"{INTRO_COMPLETION_SPECIAL_OFFER_ELIGIBILITY_AUTHORITY}:"
                f"eligibility:{identifier}"
            ),
            source_authority=INTRO_COMPLETION_SPECIAL_OFFER_ELIGIBILITY_AUTHORITY,
            projection_type="intro_completion_special_offer_eligibility",
            projection_version="intro_completion_special_offer_eligibility_v1",
        )
    for index, candidate in enumerate(family_offer_candidates):
        identifier = _mapping_identifier(candidate, fallback=f"index:{index}")
        add(
            projection_ref=f"{FAMILY_PREMIUM_PROGRESSION_AUTHORITY}:candidate:{identifier}",
            source_authority=FAMILY_PREMIUM_PROGRESSION_AUTHORITY,
            projection_type="family_premium_progression_candidate",
            projection_version="family_premium_progression_candidate_v1",
        )
    for index, projection in enumerate(package_description_projections):
        identifier = _lineage_text(projection, "generation_id") or f"index:{index}"
        add(
            projection_ref=f"{BACKEND_TEXT_CATALOG_AUTHORITY}:package_description:{identifier}",
            source_authority=BACKEND_TEXT_CATALOG_AUTHORITY,
            projection_type="special_offer_package_description_currentness",
            projection_version="special_offer_package_description_currentness_v1",
        )
    return tuple(refs[key] for key in sorted(refs))


def _source_references(
    special_offers: tuple[SpecialOfferRead, ...],
    readiness_projections: tuple[Mapping[str, Any], ...],
    execution_states: tuple[Mapping[str, Any], ...],
    eligibility_results: tuple[EligibilityGenerationResult, ...],
    family_offer_candidates: tuple[Mapping[str, Any], ...],
    package_description_projections: tuple[
        SpecialOfferPackageDescriptionRuntimeProjection,
        ...,
    ],
) -> tuple[OffersOperationalSummarySourceReference, ...]:
    refs: dict[tuple[str, str, str], OffersOperationalSummarySourceReference] = {}

    def add(authority: str, reference_type: str, reference_id: object | None) -> None:
        if reference_id is None:
            return
        reference_id_value = str(reference_id).strip()
        if not reference_id_value:
            return
        key = (authority, reference_type, reference_id_value)
        refs[key] = OffersOperationalSummarySourceReference(
            source_authority=authority,
            source_reference_type=reference_type,
            source_reference_id=reference_id_value,
        )

    for offer in special_offers:
        add(SPECIAL_OFFER_DOMAIN_AUTHORITY, "special_offer", offer.id)
        add(SPECIAL_OFFER_DOMAIN_AUTHORITY, "special_offer_state", offer.state_hash)
        add(SPECIAL_OFFER_DOMAIN_AUTHORITY, "teacher_offer_owner", offer.teacher_id)
        if offer.lifecycle_status in {"draft", "prepared", "active", "archived"}:
            add(SPECIAL_OFFER_DOMAIN_AUTHORITY, "offer_lifecycle", offer.id)
        for course in offer.courses:
            add(SPECIAL_OFFER_DOMAIN_AUTHORITY, "selected_offer_course", course.course_id)

    for readiness in readiness_projections:
        add(
            SPECIAL_OFFER_DOMAIN_AUTHORITY,
            "special_offer_readiness",
            _mapping_text(readiness, "special_offer_id", "state_hash"),
        )
        add(
            SPECIAL_OFFER_DOMAIN_AUTHORITY,
            "offer_checkout_readiness",
            _mapping_text(readiness, "special_offer_id", "state_hash"),
        )
        if readiness.get("image_current") is not None:
            add(
                SPECIAL_OFFER_COMPOSITE_IMAGE_AUTHORITY,
                "composite_image_currentness",
                _mapping_text(
                    readiness,
                    "active_output_source_art_generation_id",
                    "active_source_art_generation_id",
                    "state_hash",
                ),
            )
        if readiness.get("active_source_art_generation_id") is not None:
            add(
                MEDIA_UNIFIED_AUTHORITY,
                "governed_offer_media",
                readiness.get("active_source_art_generation_id"),
            )

    for state in execution_states:
        add(SPECIAL_OFFER_EXECUTION_AUTHORITY, "special_offer_execution", state.get("special_offer_id"))
        add(SPECIAL_OFFER_EXECUTION_AUTHORITY, "special_offer_attempt", state.get("attempt_id"))
        add(
            SPECIAL_OFFER_COMPOSITE_IMAGE_AUTHORITY,
            "special_offer_composite_output",
            state.get("active_output_id"),
        )
        add(MEDIA_UNIFIED_AUTHORITY, "governed_offer_media", state.get("active_media_asset_id"))
        if state.get("image_required") is True or state.get("image_current") is False:
            add(
                MEDIA_PIPELINE_AUTHORITY,
                "offer_media_pipeline",
                _mapping_text(state, "active_output_id", "special_offer_id"),
            )

    for result in eligibility_results:
        add(
            INTRO_COMPLETION_SPECIAL_OFFER_ELIGIBILITY_AUTHORITY,
            "premium_offer_eligibility",
            result.eligibility_id or result.basis_id or result.completion_id,
        )
        add(
            INTRO_COMPLETION_SPECIAL_OFFER_ELIGIBILITY_AUTHORITY,
            "learner_readiness",
            result.user_id,
        )
        add(
            INTRO_TRANSITION_MILESTONE_AUTHORITY,
            "intro_transition_milestone",
            result.milestone_id,
        )
        add(PREMIUM_OFFER_FAMILY_BINDING_AUTHORITY, "offer_config", result.offer_config_id)
        add(SPECIAL_OFFER_DOMAIN_AUTHORITY, "special_offer", result.special_offer_id)
        add(COURSE_ACCESS_AUTHORITY, "intro_course", result.intro_course_id or result.course_id)

    for candidate in family_offer_candidates:
        add(
            FAMILY_PREMIUM_PROGRESSION_AUTHORITY,
            "family_premium_progression_candidate",
            _mapping_text(candidate, "candidate_id", "course_group_id"),
        )
        add(
            FAMILY_PREMIUM_PROGRESSION_AUTHORITY,
            "course_family",
            candidate.get("course_group_id"),
        )
        add(COURSE_PUBLIC_SURFACE_AUTHORITY, "intro_course", candidate.get("intro_course_id"))
        for course_id in candidate.get("included_premium_course_ids") or ():
            add(COURSE_PUBLIC_SURFACE_AUTHORITY, "premium_course", course_id)

    for projection in package_description_projections:
        add(
            BACKEND_TEXT_CATALOG_AUTHORITY,
            "special_offer_package_description",
            _lineage_text(projection, "generation_id"),
        )
        add(
            BACKEND_TEXT_CATALOG_AUTHORITY,
            "package_description_input",
            _lineage_text(projection, "input_hash"),
        )

    return tuple(refs[key] for key in sorted(refs))


def _special_offer_ids(
    special_offers: tuple[SpecialOfferRead, ...],
    readiness_projections: tuple[Mapping[str, Any], ...],
    execution_states: tuple[Mapping[str, Any], ...],
    eligibility_results: tuple[EligibilityGenerationResult, ...],
) -> tuple[str, ...]:
    return _dedupe_strings(
        (
            *(str(offer.id) for offer in special_offers),
            *(
                _mapping_text(item, "special_offer_id")
                for item in (*readiness_projections, *execution_states)
            ),
            *(result.special_offer_id for result in eligibility_results),
        )
    )


def _candidate_ids(
    family_offer_candidates: tuple[Mapping[str, Any], ...],
) -> tuple[str, ...]:
    return _dedupe_strings(
        (
            _mapping_text(candidate, "candidate_id", "course_group_id")
            for candidate in family_offer_candidates
        )
    )


def _eligibility_ids(
    eligibility_results: tuple[EligibilityGenerationResult, ...],
) -> tuple[str, ...]:
    return _dedupe_strings(
        (
            result.eligibility_id
            or result.basis_id
            or result.milestone_id
            or result.completion_id
            or result.user_id
            for result in eligibility_results
        )
    )


def _meaning(
    freshness: OffersOperationalSummaryFreshness,
    special_offers: tuple[SpecialOfferRead, ...],
    readiness_projections: tuple[Mapping[str, Any], ...],
    execution_states: tuple[Mapping[str, Any], ...],
    eligibility_results: tuple[EligibilityGenerationResult, ...],
    family_offer_candidates: tuple[Mapping[str, Any], ...],
    package_description_projections: tuple[
        SpecialOfferPackageDescriptionRuntimeProjection,
        ...,
    ],
) -> tuple[OffersOperationalSummaryMeaning, ...]:
    offer_ids = _special_offer_ids(
        special_offers,
        readiness_projections,
        execution_states,
        eligibility_results,
    )
    candidate_ids = _candidate_ids(family_offer_candidates)
    eligibility_ids = _eligibility_ids(eligibility_results)
    source_ids = offer_ids or candidate_ids or eligibility_ids
    if not source_ids:
        return ()

    items: list[OffersOperationalSummaryMeaning] = [
        OffersOperationalSummaryMeaning(
            meaning_id="opportunity_readiness",
            kind="opportunity_readiness",
            source_authority=SPECIAL_OFFER_DOMAIN_AUTHORITY,
            teacher_meaning="Offers has accepted educational opportunity orientation.",
            reason="Accepted Offers source projections are available for envelope production.",
            source_reference_ids=source_ids,
        ),
    ]

    if readiness_projections or execution_states:
        items.append(
            OffersOperationalSummaryMeaning(
                meaning_id="checkout_readiness",
                kind="checkout_readiness",
                source_authority=SPECIAL_OFFER_DOMAIN_AUTHORITY,
                teacher_meaning="Offers has accepted Special Offer readiness meaning.",
                reason="Special Offer readiness or execution state is accepted as Offers input.",
                source_reference_ids=offer_ids or source_ids,
            )
        )

    if any(item.get("product_surface_ready_for_discovery") is True for item in readiness_projections):
        items.append(
            OffersOperationalSummaryMeaning(
                meaning_id="visibility",
                kind="visibility",
                source_authority=SPECIAL_OFFER_DISCOVERY_FEED_AUTHORITY,
                teacher_meaning="Offers has accepted opportunity visibility meaning.",
                reason="Accepted Special Offer readiness supports discovery visibility.",
                source_reference_ids=offer_ids or source_ids,
            )
        )

    if eligibility_results:
        items.append(
            OffersOperationalSummaryMeaning(
                meaning_id="eligibility",
                kind="eligibility",
                source_authority=INTRO_COMPLETION_SPECIAL_OFFER_ELIGIBILITY_AUTHORITY,
                teacher_meaning="Offers has accepted learner-specific eligibility meaning.",
                reason="Intro completion Special Offer eligibility results are accepted.",
                source_reference_ids=eligibility_ids or source_ids,
            )
        )

    if family_offer_candidates:
        items.append(
            OffersOperationalSummaryMeaning(
                meaning_id="premium_readiness",
                kind="premium_readiness",
                source_authority=FAMILY_PREMIUM_PROGRESSION_AUTHORITY,
                teacher_meaning="Offers has accepted Premium opportunity readiness meaning.",
                reason="Family Premium progression candidates are accepted as Offers input.",
                source_reference_ids=candidate_ids or source_ids,
            )
        )

    if any(item.get("checkout_ready") is True for item in readiness_projections):
        items.append(
            OffersOperationalSummaryMeaning(
                meaning_id="acquisition_attention",
                kind="acquisition_attention",
                source_authority=SPECIAL_OFFER_DOMAIN_AUTHORITY,
                teacher_meaning="Offers has accepted acquisition-readiness meaning.",
                reason="Accepted Special Offer readiness indicates checkout readiness.",
                source_reference_ids=offer_ids or source_ids,
            )
        )

    if (
        any(item.get("image_current") is not None for item in readiness_projections)
        or any(state.get("active_output_id") is not None for state in execution_states)
    ):
        items.append(
            OffersOperationalSummaryMeaning(
                meaning_id="media_readiness",
                kind="media_readiness",
                source_authority=SPECIAL_OFFER_COMPOSITE_IMAGE_AUTHORITY,
                teacher_meaning="Offers has accepted offer-media readiness meaning.",
                reason="Accepted projections include governed composite-image currentness.",
                source_reference_ids=offer_ids or source_ids,
            )
        )

    if package_description_projections:
        items.append(
            OffersOperationalSummaryMeaning(
                meaning_id="offer_communication",
                kind="offer_communication",
                source_authority=BACKEND_TEXT_CATALOG_AUTHORITY,
                teacher_meaning="Offers has accepted package-description currentness meaning.",
                reason="Package description currentness is accepted without exposing generated text.",
                source_reference_ids=source_ids,
            )
        )

    if freshness in {"degraded", "recovering", "conflicting", "unavailable"}:
        items.append(
            OffersOperationalSummaryMeaning(
                meaning_id="safe_wait",
                kind="safe_wait",
                source_authority=SPECIAL_OFFER_DOMAIN_AUTHORITY,
                teacher_meaning=(
                    "Some Offers meaning may need to stay quiet until source "
                    "freshness, recovery, or conflict is trustworthy."
                ),
                reason="Offers envelope freshness is not fully fresh.",
                source_reference_ids=source_ids,
            )
        )

    return tuple(items)


def _availability_for_action(
    availability: OffersDelegatedActionAvailability,
) -> OffersDelegatedActionAvailability:
    return availability


def _delegated_action_references(
    freshness: OffersOperationalSummaryFreshness,
    special_offers: tuple[SpecialOfferRead, ...],
    readiness_projections: tuple[Mapping[str, Any], ...],
    execution_states: tuple[Mapping[str, Any], ...],
    eligibility_results: tuple[EligibilityGenerationResult, ...],
    family_offer_candidates: tuple[Mapping[str, Any], ...],
) -> tuple[OffersOperationalSummaryDelegatedActionReference, ...]:
    refs: dict[str, OffersOperationalSummaryDelegatedActionReference] = {}

    def add(
        *,
        action_ref: str,
        target: str,
        teacher_intent: str,
        availability: OffersDelegatedActionAvailability,
        reason: str,
        source_reference_id: str | None,
    ) -> None:
        if source_reference_id is None:
            return
        refs[action_ref] = OffersOperationalSummaryDelegatedActionReference(
            action_ref=action_ref,
            target_source_authority=target,
            teacher_intent=teacher_intent,
            availability=_availability_for_action(availability),
            reason=reason,
            source_reference_ids=(source_reference_id,),
        )

    for offer in special_offers:
        availability: OffersDelegatedActionAvailability = (
            "available"
            if offer.lifecycle_status in {"draft", "prepared"}
            else "blocked"
        )
        add(
            action_ref=f"offers:prepare:{offer.id}",
            target=SPECIAL_OFFER_EXECUTION_AUTHORITY,
            teacher_intent="preserve_offer_preparation_intent",
            availability=availability,
            reason=(
                "Offer preparation remains source-owned by Special Offer "
                "Execution Authority."
            ),
            source_reference_id=str(offer.id),
        )

    for readiness in readiness_projections:
        identifier = _mapping_identifier(readiness, fallback="readiness")
        if readiness.get("checkout_ready") is True:
            add(
                action_ref=f"offers:share:{identifier}",
                target=SPECIAL_OFFER_EXECUTION_AUTHORITY,
                teacher_intent="preserve_offer_share_intent",
                availability="available",
                reason="Offer sharing remains delegated to Special Offer Execution Authority.",
                source_reference_id=identifier,
            )
        if _readiness_is_degraded(readiness):
            target = (
                SPECIAL_OFFER_COMPOSITE_IMAGE_AUTHORITY
                if readiness.get("image_current") is False
                or readiness.get("image_blocked_reason") is not None
                else SPECIAL_OFFER_EXECUTION_AUTHORITY
            )
            add(
                action_ref=f"offers:recover_readiness:{identifier}",
                target=target,
                teacher_intent="preserve_offer_readiness_recovery_intent",
                availability="blocked",
                reason="Readiness recovery remains delegated to the owning Offer authority.",
                source_reference_id=identifier,
            )

    for state in execution_states:
        identifier = _mapping_identifier(state, fallback="execution")
        status = (_mapping_text(state, "status") or "").lower()
        if status in _RECOVERING_STATUSES | _FAILED_STATUSES or freshness == "recovering":
            add(
                action_ref=f"offers:recover_execution:{identifier}",
                target=SPECIAL_OFFER_EXECUTION_AUTHORITY,
                teacher_intent="preserve_offer_execution_recovery_intent",
                availability="recovering" if status in _RECOVERING_STATUSES else "blocked",
                reason="Execution recovery remains owned by Special Offer Execution Authority.",
                source_reference_id=identifier,
            )

    for result in eligibility_results:
        identifier = (
            result.eligibility_id
            or result.basis_id
            or result.completion_id
            or result.user_id
        )
        availability = "available" if result.outcome in _ELIGIBLE_OUTCOMES else "blocked"
        add(
            action_ref=f"offers:eligibility:{identifier}",
            target=INTRO_COMPLETION_SPECIAL_OFFER_ELIGIBILITY_AUTHORITY,
            teacher_intent="preserve_offer_eligibility_context",
            availability=availability,
            reason=(
                "Learner-specific offer eligibility remains owned by Intro "
                "Completion Special Offer Eligibility Authority."
            ),
            source_reference_id=identifier,
        )

    for candidate in family_offer_candidates:
        identifier = _mapping_identifier(candidate, fallback="candidate")
        candidate_state = _mapping_text(candidate, "candidate_state")
        availability = (
            "available"
            if candidate_state == "eligible_draft_candidate"
            else "blocked"
        )
        add(
            action_ref=f"offers:premium_candidate:{identifier}",
            target=FAMILY_PREMIUM_PROGRESSION_AUTHORITY,
            teacher_intent="preserve_premium_opportunity_context",
            availability=availability,
            reason="Premium opportunity readiness remains with Family Premium Progression.",
            source_reference_id=identifier,
        )

    return tuple(refs[key] for key in sorted(refs))


def _trust_limits(
    freshness: OffersOperationalSummaryFreshness,
    has_input: bool,
) -> tuple[str, ...]:
    if not has_input:
        return (
            "Offers Summary absence is not proof that Offers source work is absent.",
            "TOS must not replace the absent envelope by reading raw Offer projections.",
        )
    limits = [
        "Envelope meaning is limited to accepted Offers source meaning.",
        "The envelope does not expose raw Special Offer rows or route payloads.",
        "The envelope does not expose product copy, generated text, media URLs, or provider state.",
        "TOS must not use this envelope to infer Primary Teacher Outcome or Teacher Capability.",
    ]
    if freshness in {"stale", "degraded", "unavailable", "conflicting", "recovering"}:
        limits.append(
            "TOS must preserve the envelope freshness and degradation state during composition."
        )
    return tuple(limits)


def produce_offers_operational_summary_envelope(
    *,
    special_offers: Sequence[SpecialOfferRead] | None = None,
    readiness_projections: Sequence[Mapping[str, Any]] | None = None,
    execution_states: Sequence[Mapping[str, Any]] | None = None,
    eligibility_results: Sequence[EligibilityGenerationResult] | None = None,
    family_offer_candidates: Sequence[Mapping[str, Any]] | None = None,
    package_description_projections: Sequence[
        SpecialOfferPackageDescriptionRuntimeProjection
    ]
    | None = None,
    produced_at: datetime | None = None,
) -> OffersOperationalSummaryEnvelope:
    accepted_special_offers = _special_offers(special_offers)
    accepted_readiness = _ensure_mapping_sequence(
        "Special Offer readiness projection",
        readiness_projections,
    )
    accepted_execution = _ensure_mapping_sequence(
        "Special Offer execution state",
        execution_states,
    )
    accepted_eligibility = _eligibility_results(eligibility_results)
    accepted_candidates = _ensure_mapping_sequence(
        "Family Premium progression candidate",
        family_offer_candidates,
    )
    accepted_package_descriptions = _package_description_projections(
        package_description_projections
    )
    accepted_at = _produced_at(produced_at)
    freshness = _freshness_for(
        accepted_special_offers,
        accepted_readiness,
        accepted_execution,
        accepted_eligibility,
        accepted_candidates,
        accepted_package_descriptions,
    )
    has_input = _has_any_input(
        accepted_special_offers,
        accepted_readiness,
        accepted_execution,
        accepted_eligibility,
        accepted_candidates,
        accepted_package_descriptions,
    )
    source_references = _source_references(
        accepted_special_offers,
        accepted_readiness,
        accepted_execution,
        accepted_eligibility,
        accepted_candidates,
        accepted_package_descriptions,
    )
    projection_references = _projection_references(
        accepted_special_offers,
        accepted_readiness,
        accepted_execution,
        accepted_eligibility,
        accepted_candidates,
        accepted_package_descriptions,
        accepted_at,
    )
    delegated_actions = _delegated_action_references(
        freshness,
        accepted_special_offers,
        accepted_readiness,
        accepted_execution,
        accepted_eligibility,
        accepted_candidates,
    )
    source_authorities = _dedupe_strings(
        (
            *(reference.source_authority for reference in source_references),
            *(reference.source_authority for reference in projection_references),
            *(
                action.target_source_authority
                for action in delegated_actions
            ),
        )
    )
    return OffersOperationalSummaryEnvelope(
        freshness=freshness,
        availability=_availability_for(freshness),
        lifecycle=_lifecycle_for(freshness),
        accepted_teacher_relevance=_relevance_for(
            freshness,
            accepted_special_offers,
            accepted_readiness,
            accepted_eligibility,
            accepted_candidates,
        ),
        summary_meaning=_summary_meaning(
            freshness,
            accepted_readiness,
            accepted_eligibility,
            accepted_candidates,
        ),
        accepted_teacher_orientation=_orientation(freshness, has_input),
        source_authorities=source_authorities,
        source_references=source_references,
        source_projection_references=projection_references,
        meaning=_meaning(
            freshness,
            accepted_special_offers,
            accepted_readiness,
            accepted_execution,
            accepted_eligibility,
            accepted_candidates,
            accepted_package_descriptions,
        ),
        delegated_action_references=delegated_actions,
        trust_limits=_trust_limits(freshness, has_input),
        produced_at=accepted_at,
    )


def read_offers_operational_summary_capabilities() -> dict[str, object]:
    return {
        "authority_phase": AUTHORITY_PHASE,
        "authority_owner": AUTHORITY_OWNER,
        "operational_space": "offers",
        "canonical_operational_summary_envelope": True,
        "source_authorities_own_truth": True,
        "special_offer_authority_owns_envelope": True,
        "tos_owns_summary_composition_only": True,
        "consumes_accepted_offer_projections": True,
        "raw_projection_exposure": False,
        "raw_database_rows": False,
        "route_payload_exposure": False,
        "product_copy_exposure": False,
        "generated_text_exposure": False,
        "media_url_exposure": False,
        "provider_state": False,
        "frontend_inference": False,
        "dashboard_behavior": False,
        "primary_teacher_outcome": False,
        "teacher_capability": False,
        "summary_composition": False,
        "command_execution": False,
    }


__all__ = [
    "AUTHORITY_OWNER",
    "AUTHORITY_PHASE",
    "produce_offers_operational_summary_envelope",
    "read_offers_operational_summary_capabilities",
]
