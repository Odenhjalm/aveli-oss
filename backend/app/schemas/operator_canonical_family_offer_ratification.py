from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from .operator_canonical_family_offer_inventory import (
    CanonicalFamilyOfferCourseProjection,
    CanonicalFamilyOfferLineageRole,
    CanonicalFamilyOfferReadinessSummary,
    CanonicalFamilyOfferStripeSummary,
)


CanonicalFamilyOfferRatificationClassification = Literal[
    "ready",
    "platform_offer_repair",
    "clone_descendant",
    "clone_archived",
    "create_new",
    "operator_decision_required",
    "not_eligible",
]

CanonicalFamilyOfferRecommendationAction = Literal[
    "use_existing",
    "use_clone_descendant",
    "clone_archived",
    "create_new",
    "operator_decision_required",
    "none",
]


class CanonicalFamilyOfferPolicyProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    discount_percent: Literal[25] = 25
    openai_hero_image_required: Literal[True] = True
    openai_product_description_required: Literal[True] = True
    learner_time_window_authority: Literal[
        "intro_completion_special_offer_eligibility"
    ] = "intro_completion_special_offer_eligibility"
    binding_creation_policy: Literal["after_ratification_only"] = (
        "after_ratification_only"
    )
    content_generation_policy: Literal[
        "operator_approved_no_automatic_generation"
    ] = "operator_approved_no_automatic_generation"


class CanonicalFamilyOfferRatificationCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    special_offer_id: UUID
    title: str | None = None
    offer_class: str | None = None
    lifecycle_status: str | None = None
    sellable: bool = False
    price_amount_cents: int | None = Field(default=None, ge=0)
    price_currency: str | None = None
    package_course_ids: list[UUID]
    package_course_titles: list[str]
    readiness_summary: CanonicalFamilyOfferReadinessSummary
    stripe_summary: CanonicalFamilyOfferStripeSummary
    strengths: list[str]
    blockers: list[str]
    is_clone_descendant: bool = False
    source_archived_special_offer_id: UUID | None = None
    clone_lineage_plan_digest: str | None = None
    clone_lineage_action_id: str | None = None
    clone_lineage_idempotency_key_hash: str | None = None
    lineage_role: CanonicalFamilyOfferLineageRole = "standalone_candidate"


class CanonicalFamilyOfferRecommendation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: CanonicalFamilyOfferRecommendationAction
    special_offer_id: UUID | None = None
    title: str | None = None
    recommendation_basis: list[str]
    product_policy: CanonicalFamilyOfferPolicyProjection


class CanonicalFamilyOfferRatificationFamilyRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_group_id: UUID
    family_name: str
    teacher_id: UUID | None = None
    intro_courses: list[CanonicalFamilyOfferCourseProjection]
    premium_purchase_courses: list[CanonicalFamilyOfferCourseProjection]
    existing_candidates: list[CanonicalFamilyOfferRatificationCandidate]
    recommended_classification: CanonicalFamilyOfferRatificationClassification
    canonical_recommendation: CanonicalFamilyOfferRecommendation
    missing_assets: list[str]
    operator_decision_required: bool = False
    decision_reason: str | None = None


class CanonicalFamilyOfferRatificationProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[
        "canonical_family_offer_ratification_projection_v1"
    ] = "canonical_family_offer_ratification_projection_v1"
    authority_note: Literal["read_only_operator_observability_no_execution"] = (
        "read_only_operator_observability_no_execution"
    )
    generated_at: datetime
    environment: str
    policy: CanonicalFamilyOfferPolicyProjection
    eligible_family_count: int = Field(ge=0)
    ratified_family_count: int = Field(ge=0)
    decision_required_count: int = Field(ge=0)
    create_new_count: int = Field(ge=0)
    clone_archived_count: int = Field(ge=0)
    ready_count: int = Field(ge=0)
    family_rows: list[CanonicalFamilyOfferRatificationFamilyRow]


__all__ = [
    "CanonicalFamilyOfferPolicyProjection",
    "CanonicalFamilyOfferRatificationCandidate",
    "CanonicalFamilyOfferRatificationClassification",
    "CanonicalFamilyOfferRatificationFamilyRow",
    "CanonicalFamilyOfferRatificationProjection",
    "CanonicalFamilyOfferRecommendation",
    "CanonicalFamilyOfferRecommendationAction",
]
