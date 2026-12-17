from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from ..schemas.operator_canonical_family_offer_inventory import (
    CanonicalFamilyOfferCommerceInventoryProjection,
    CanonicalFamilyOfferInventoryFamilyRow,
    CanonicalFamilyOfferReadinessSummary,
    CanonicalFamilyOfferSpecialOfferProjection,
    CanonicalFamilyOfferStripeSummary,
)
from ..schemas.operator_canonical_family_offer_ratification import (
    CanonicalFamilyOfferPolicyProjection,
    CanonicalFamilyOfferRatificationCandidate,
    CanonicalFamilyOfferRatificationClassification,
    CanonicalFamilyOfferRatificationFamilyRow,
    CanonicalFamilyOfferRatificationProjection,
    CanonicalFamilyOfferRecommendation,
    CanonicalFamilyOfferRecommendationAction,
)
from . import operator_canonical_family_offer_inventory_service as inventory_service

# The only lifecycle a candidate may be in. See `_ratification_family_row`.
_CANDIDATE_LIFECYCLE_STATUS = "active"


@dataclass(frozen=True, slots=True)
class _RatificationSelection:
    classification: CanonicalFamilyOfferRatificationClassification
    selected: CanonicalFamilyOfferRatificationCandidate | None = None


async def build_canonical_family_offer_ratification(
    *,
    conn: Any | None = None,
    generated_at: datetime | None = None,
    environment: str | None = None,
) -> CanonicalFamilyOfferRatificationProjection:
    inventory = await inventory_service.build_canonical_family_offer_commerce_inventory(
        conn=conn,
        generated_at=generated_at,
        environment=environment,
    )
    return build_canonical_family_offer_ratification_from_inventory(inventory)


def build_canonical_family_offer_ratification_from_inventory(
    inventory: CanonicalFamilyOfferCommerceInventoryProjection,
) -> CanonicalFamilyOfferRatificationProjection:
    family_rows = [
        _ratification_family_row(row)
        for row in inventory.family_rows
        if row.eligible_for_family_offer
    ]
    return CanonicalFamilyOfferRatificationProjection(
        generated_at=inventory.generated_at,
        environment=inventory.environment,
        policy=CanonicalFamilyOfferPolicyProjection(),
        eligible_family_count=len(family_rows),
        ratified_family_count=0,
        decision_required_count=sum(
            1 for row in family_rows if row.operator_decision_required
        ),
        create_new_count=sum(
            1
            for row in family_rows
            if row.recommended_classification == "create_new"
        ),
        clone_archived_count=sum(
            1
            for row in family_rows
            if row.recommended_classification == "clone_archived"
        ),
        ready_count=sum(
            1 for row in family_rows if row.recommended_classification == "ready"
        ),
        family_rows=family_rows,
    )


def _ratification_family_row(
    row: CanonicalFamilyOfferInventoryFamilyRow,
) -> CanonicalFamilyOfferRatificationFamilyRow:
    candidates = [
        _candidate_projection(offer)
        for offer in row.existing_special_offers
        if _status(offer.lifecycle_status) == _CANDIDATE_LIFECYCLE_STATUS
        and _is_platform_offer(offer)
    ]
    selection = _recommended_selection(row, candidates)
    classification = selection.classification
    recommendation = _recommendation(selection, candidates)
    missing_assets = _missing_assets(selection, candidates)
    decision_required = classification == "operator_decision_required"
    return CanonicalFamilyOfferRatificationFamilyRow(
        course_group_id=row.course_group_id,
        family_name=row.family_name,
        teacher_id=row.teacher_id,
        intro_courses=row.intro_courses,
        premium_purchase_courses=row.premium_purchase_courses,
        existing_candidates=candidates,
        recommended_classification=classification,
        canonical_recommendation=recommendation,
        missing_assets=missing_assets,
        operator_decision_required=decision_required,
        decision_reason=_decision_reason(classification, candidates),
    )


def _candidate_projection(
    offer: CanonicalFamilyOfferSpecialOfferProjection,
) -> CanonicalFamilyOfferRatificationCandidate:
    return CanonicalFamilyOfferRatificationCandidate(
        special_offer_id=offer.special_offer_id,
        title=offer.title,
        offer_class=offer.offer_class,
        lifecycle_status=offer.lifecycle_status,
        sellable=offer.sellable,
        price_amount_cents=offer.price_amount_cents,
        price_currency=offer.price_currency,
        package_course_ids=offer.package_course_ids,
        package_course_titles=offer.package_course_titles,
        readiness_summary=CanonicalFamilyOfferReadinessSummary(
            existing_offer_count=1,
            active_offer_count=1 if _status(offer.lifecycle_status) == "active" else 0,
            archived_offer_count=(
                1 if _status(offer.lifecycle_status) == "archived" else 0
            ),
            checkout_ready_offer_count=1 if offer.checkout_ready else 0,
            ready_offer_count=1 if offer.readiness_status == "ready" else 0,
            offer_not_ready_count=0 if offer.readiness_status == "ready" else 1,
        ),
        stripe_summary=CanonicalFamilyOfferStripeSummary(
            mapped_offer_count=1 if _stripe_ready(offer) else 0,
            missing_stripe_offer_count=0 if _stripe_ready(offer) else 1,
        ),
        strengths=_strengths(offer),
        blockers=_blockers(offer),
        is_clone_descendant=offer.is_clone_descendant,
        source_archived_special_offer_id=offer.source_archived_special_offer_id,
        clone_lineage_plan_digest=offer.clone_lineage_plan_digest,
        clone_lineage_action_id=offer.clone_lineage_action_id,
        clone_lineage_idempotency_key_hash=(
            offer.clone_lineage_idempotency_key_hash
        ),
        lineage_role=offer.lineage_role,
    )


def _recommended_selection(
    row: CanonicalFamilyOfferInventoryFamilyRow,
    candidates: list[CanonicalFamilyOfferRatificationCandidate],
) -> _RatificationSelection:
    if not row.eligible_for_family_offer:
        return _RatificationSelection("not_eligible")
    if not candidates:
        return _RatificationSelection("create_new")

    ready_candidates = [candidate for candidate in candidates if not candidate.blockers]
    clone_pairs, clone_conflict = _valid_clone_lineage_pairs(candidates)
    if len(ready_candidates) == 1 and not clone_conflict:
        return _RatificationSelection("ready", selected=ready_candidates[0])
    if len(ready_candidates) > 1 or clone_conflict:
        return _RatificationSelection("operator_decision_required")

    if len(clone_pairs) == 1:
        source_candidate, clone_candidate = clone_pairs[0]
        lineage_candidate_ids = {
            source_candidate.special_offer_id,
            clone_candidate.special_offer_id,
        }
        unrelated_candidates = [
            candidate
            for candidate in candidates
            if candidate.special_offer_id not in lineage_candidate_ids
        ]
        if not unrelated_candidates:
            return _RatificationSelection(
                "clone_descendant",
                selected=clone_candidate,
            )
    elif len(clone_pairs) > 1:
        return _RatificationSelection("operator_decision_required")

    if len(candidates) > 1:
        return _RatificationSelection("operator_decision_required")

    candidate = candidates[0]
    if _status(candidate.lifecycle_status) == "archived":
        return _RatificationSelection("clone_archived", selected=candidate)
    if not candidate.blockers:
        return _RatificationSelection("ready", selected=candidate)
    if _platform_candidate_needs_only_repair(candidate):
        return _RatificationSelection("platform_offer_repair", selected=candidate)
    return _RatificationSelection("operator_decision_required")


_PLATFORM_OFFER_CLASS = "intro_transition"
_PLATFORM_REPAIRABLE_BLOCKERS = frozenset(
    {
        "checkout_not_ready",
        "openai_hero_image",
        "prepared_state_not_current",
    }
)


def _is_platform_offer(offer: Any) -> bool:
    return (
        str(getattr(offer, "offer_class", "") or "").strip().lower()
        == _PLATFORM_OFFER_CLASS
    )


def _platform_candidate_needs_only_repair(
    candidate: CanonicalFamilyOfferRatificationCandidate,
) -> bool:
    if not _is_platform_offer(candidate):
        return False
    if _status(candidate.lifecycle_status) != "active":
        return False
    blockers = set(candidate.blockers)
    return bool(blockers) and blockers <= _PLATFORM_REPAIRABLE_BLOCKERS


def _valid_clone_lineage_pairs(
    candidates: list[CanonicalFamilyOfferRatificationCandidate],
) -> tuple[
    list[
        tuple[
            CanonicalFamilyOfferRatificationCandidate,
            CanonicalFamilyOfferRatificationCandidate,
        ]
    ],
    bool,
]:
    candidates_by_id = {candidate.special_offer_id: candidate for candidate in candidates}
    clone_candidates = [
        candidate
        for candidate in candidates
        if candidate.is_clone_descendant
        and candidate.lineage_role == "clone_descendant"
    ]
    pairs: list[
        tuple[
            CanonicalFamilyOfferRatificationCandidate,
            CanonicalFamilyOfferRatificationCandidate,
        ]
    ] = []
    source_seen: set[object] = set()
    conflict = False
    for clone_candidate in clone_candidates:
        source_id = clone_candidate.source_archived_special_offer_id
        if (
            source_id is None
            or not clone_candidate.clone_lineage_plan_digest
            or not clone_candidate.clone_lineage_action_id
            or not clone_candidate.clone_lineage_idempotency_key_hash
        ):
            conflict = True
            continue
        source_candidate = candidates_by_id.get(source_id)
        if source_candidate is None:
            conflict = True
            continue
        if (
            source_candidate.lineage_role != "source_archived"
            or source_candidate.source_archived_special_offer_id != source_id
            or _status(source_candidate.lifecycle_status) != "archived"
        ):
            conflict = True
            continue
        if source_id in source_seen:
            conflict = True
            continue
        source_seen.add(source_id)
        pairs.append((source_candidate, clone_candidate))
    if len(pairs) > 1:
        conflict = True
    return pairs, conflict


def _recommendation(
    selection: _RatificationSelection,
    candidates: list[CanonicalFamilyOfferRatificationCandidate],
) -> CanonicalFamilyOfferRecommendation:
    classification = selection.classification
    action: CanonicalFamilyOfferRecommendationAction
    selected = selection.selected
    if classification in {"ready", "platform_offer_repair"}:
        action = "use_existing"
    elif classification == "clone_descendant":
        action = "use_clone_descendant"
    elif classification == "clone_archived":
        action = "clone_archived"
    elif classification == "create_new":
        action = "create_new"
    elif classification == "operator_decision_required":
        action = "operator_decision_required"
        selected = None
    else:
        action = "none"
        selected = None

    return CanonicalFamilyOfferRecommendation(
        action=action,
        special_offer_id=selected.special_offer_id if selected else None,
        title=selected.title if selected else None,
        recommendation_basis=_recommendation_basis(classification, candidates),
        product_policy=CanonicalFamilyOfferPolicyProjection(),
    )


def _recommendation_basis(
    classification: CanonicalFamilyOfferRatificationClassification,
    candidates: list[CanonicalFamilyOfferRatificationCandidate],
) -> list[str]:
    if classification == "ready":
        return ["exactly_one_checkout_ready_candidate"]
    if classification == "platform_offer_repair":
        return [
            "single_platform_candidate",
            "readiness_repair_planned_without_decision",
        ]
    if classification == "clone_descendant":
        return [
            "digest_bound_clone_descendant",
            "archived_source_preserved_as_evidence",
        ]
    if classification == "clone_archived":
        return ["exactly_one_archived_candidate", "operator_must_clone"]
    if classification == "create_new":
        return ["no_existing_family_offer_candidate"]
    if classification == "operator_decision_required":
        if len(candidates) > 1:
            return ["multiple_existing_candidates", "human_choice_required"]
        return ["single_candidate_has_blockers", "human_review_required"]
    return ["family_not_eligible_for_family_offer"]


def _missing_assets(
    selection: _RatificationSelection,
    candidates: list[CanonicalFamilyOfferRatificationCandidate],
) -> list[str]:
    classification = selection.classification
    if classification == "create_new":
        return [
            "canonical_special_offer",
            "canonical_package",
            "openai_hero_image",
            "openai_product_description",
            "stripe_product_price",
            "future_premium_offer_family_binding",
        ]
    if not candidates:
        return []

    if classification == "clone_archived":
        clone_ignored_blockers = {
            "offer_archived",
            "not_sellable",
            "prepared_not_current",
            "prepared_state_not_current",
            "checkout_not_ready",
        }
        missing = {
            blocker
            for candidate in candidates
            for blocker in candidate.blockers
            if blocker not in clone_ignored_blockers
        }
        missing.add("archived_offer_clone_required")
    elif classification == "clone_descendant" and selection.selected is not None:
        missing = set(selection.selected.blockers)
    else:
        missing = {
            blocker
            for candidate in candidates
            for blocker in candidate.blockers
            if blocker != "offer_archived"
        }
    if classification not in {
        "ready",
        "platform_offer_repair",
        "clone_archived",
        "clone_descendant",
    }:
        missing.add("operator_canonical_decision")
    return sorted(missing)


def _decision_reason(
    classification: CanonicalFamilyOfferRatificationClassification,
    candidates: list[CanonicalFamilyOfferRatificationCandidate],
) -> str | None:
    if classification == "operator_decision_required":
        if len(candidates) > 1:
            return "multiple plausible family offer candidates require operator choice"
        return "candidate exists but missing assets or readiness evidence"
    if classification == "platform_offer_repair":
        return (
            "the family's own intro transition offer exists but its readiness "
            "has gone stale; the preparation plan repairs it without a decision"
        )
    if classification == "create_new":
        return "no existing family offer candidate found"
    if classification == "clone_archived":
        return "single archived candidate can be cloned after operator approval"
    return None


def _strengths(offer: CanonicalFamilyOfferSpecialOfferProjection) -> list[str]:
    strengths: list[str] = []
    if _status(offer.lifecycle_status) == "active":
        strengths.append("active_lifecycle")
    if offer.sellable:
        strengths.append("sellable")
    if offer.checkout_ready:
        strengths.append("checkout_ready")
    if offer.product_title_ready:
        strengths.append("product_title_ready")
    if offer.product_description_ready:
        strengths.append("product_description_ready")
    if offer.image_current:
        strengths.append("image_current")
    if offer.prepared_current:
        strengths.append("prepared_current")
    if _stripe_ready(offer):
        strengths.append("stripe_ready")
    if offer.package_course_ids:
        strengths.append("package_present")
    if not offer.contains_intro_course and not offer.contains_wrong_family_course:
        strengths.append("family_premium_only_package")
    return strengths


def _blockers(offer: CanonicalFamilyOfferSpecialOfferProjection) -> list[str]:
    blockers: list[str] = []
    status = _status(offer.lifecycle_status)
    if status == "archived":
        blockers.append("offer_archived")
    elif status != "active":
        blockers.append("offer_not_active")
    if not offer.sellable:
        blockers.append("not_sellable")
    if not offer.checkout_ready:
        blockers.append("checkout_not_ready")
    if not _stripe_ready(offer):
        blockers.append("stripe_missing")
    if not offer.package_course_ids:
        blockers.append("package_missing")
    if offer.contains_intro_course:
        blockers.append("package_contains_intro_course")
    if offer.contains_wrong_family_course:
        blockers.append("package_wrong_family")
    if not offer.product_title_ready:
        blockers.append("product_title_missing")
    if not offer.product_description_ready:
        blockers.append("openai_product_description")
    if not offer.image_current:
        blockers.append("openai_hero_image")
    if not offer.prepared_current:
        blockers.append("prepared_state_not_current")
    return blockers


def _stripe_ready(offer: CanonicalFamilyOfferSpecialOfferProjection) -> bool:
    return (
        offer.stripe_product_mapped
        and offer.active_price_mapped
        and offer.provider_price_mapping_exists
    )


def _status(value: str | None) -> str:
    return str(value or "").strip().lower()


__all__ = [
    "build_canonical_family_offer_ratification",
    "build_canonical_family_offer_ratification_from_inventory",
]
