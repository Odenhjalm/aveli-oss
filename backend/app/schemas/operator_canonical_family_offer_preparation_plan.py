from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .operator_canonical_family_offer_inventory import (
    CanonicalFamilyOfferCourseProjection,
)
from .operator_canonical_family_offer_ratification import (
    CanonicalFamilyOfferPolicyProjection,
    CanonicalFamilyOfferRecommendationAction,
)


CanonicalFamilyOfferPreparationPlanState = Literal[
    "ready_for_execute_review",
    "blocked_ratification_required",
]

CanonicalFamilyOfferPreparationFamilyStatus = Literal[
    "ready_for_runtime_after_execute",
    "blocked_ratification_required",
    "no_action_required",
]

CanonicalFamilyOfferPreparationActionType = Literal[
    "NONE",
    "CREATE_SPECIAL_OFFER",
    "CLONE_SPECIAL_OFFER",
    "UPDATE_SPECIAL_OFFER",
    "GENERATE_OPENAI_IMAGE",
    "APPROVE_KEY_ART_GENERATION_CURRENT",
    "GENERATE_KEY_ART_COMPOSITE",
    "GENERATE_OPENAI_DESCRIPTION",
    "APPROVE_PACKAGE_DESCRIPTION_GENERATION_CURRENT",
    "GENERATE_OPENAI_PRODUCT_SUMMARY",
    "APPROVE_PRODUCT_SUMMARY_AS_PRODUCT_DESCRIPTION",
    "PREPARE_SPECIAL_OFFER",
    "CREATE_STRIPE_PRODUCT",
    "CREATE_STRIPE_PRICE",
    "UPDATE_STRIPE_PRICE",
    "CREATE_BINDING",
    "UPDATE_BINDING",
    "NO_ACTION_REQUIRED",
]


class CanonicalFamilyOfferPreparationTarget(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resource_type: str
    deterministic_id: str
    course_group_id: UUID
    special_offer_id: UUID | None = None
    title: str | None = None


class CanonicalFamilyOfferPreparationAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action_id: str
    action_type: CanonicalFamilyOfferPreparationActionType
    sequence: int = Field(ge=0)
    deterministic_target: CanonicalFamilyOfferPreparationTarget
    reason: str
    authority_owner: str
    dependencies: list[str]
    expected_result: str
    mutation_scope: str
    source_archived_special_offer_id: UUID | None = None
    teacher_id: UUID | None = None
    package_course_ids: list[UUID] = Field(default_factory=list)
    package_course_titles: list[str] = Field(default_factory=list)
    intended_new_canonical_offer_title: str | None = None
    source_evidence: dict[str, Any] = Field(default_factory=dict)
    expected_new_special_offer_placeholder: str | None = None
    downstream_dependency_ids: list[str] = Field(default_factory=list)
    dry_run_only: Literal[True] = True


class CanonicalFamilyOfferPreparationDependencyEdge(BaseModel):
    model_config = ConfigDict(extra="forbid")

    from_action_id: str
    to_action_id: str
    reason: str


class CanonicalFamilyOfferPreparationDependencyGraph(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nodes: list[str]
    edges: list[CanonicalFamilyOfferPreparationDependencyEdge]
    ready_for_runtime_depends_on: list[str]
    final_state: str


class CanonicalFamilyOfferPreparationCanonicalOffer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: CanonicalFamilyOfferRecommendationAction
    special_offer_id: UUID | None = None
    title: str | None = None
    recommendation_basis: list[str]


class CanonicalFamilyOfferPreparationFamilyPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_group_id: UUID
    family_name: str
    teacher_id: UUID | None = None
    intro_courses: list[CanonicalFamilyOfferCourseProjection]
    premium_purchase_courses: list[CanonicalFamilyOfferCourseProjection]
    inventory_status: str
    ratification_classification: str
    ratification_complete: bool
    canonical_offer: CanonicalFamilyOfferPreparationCanonicalOffer
    plan_status: CanonicalFamilyOfferPreparationFamilyStatus
    stop_reason: str | None = None
    required_actions: list[CanonicalFamilyOfferPreparationAction]
    required_commerce_actions: list[CanonicalFamilyOfferPreparationAction]
    required_stripe_actions: list[CanonicalFamilyOfferPreparationAction]
    required_content_actions: list[CanonicalFamilyOfferPreparationAction]
    required_binding_actions: list[CanonicalFamilyOfferPreparationAction]
    dependency_graph: CanonicalFamilyOfferPreparationDependencyGraph
    ready_for_runtime: bool


class CanonicalFamilyOfferPreparationPlanProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[
        "canonical_family_offer_preparation_plan_projection_v1"
    ] = "canonical_family_offer_preparation_plan_projection_v1"
    authority_note: Literal["dry_run_operator_plan_no_execution"] = (
        "dry_run_operator_plan_no_execution"
    )
    generated_at: datetime
    environment: str
    plan_state: CanonicalFamilyOfferPreparationPlanState
    policy: CanonicalFamilyOfferPolicyProjection
    eligible_family_count: int = Field(ge=0)
    planned_family_count: int = Field(ge=0)
    blocked_family_count: int = Field(ge=0)
    total_action_count: int = Field(ge=0)
    mutation_free: Literal[True] = True
    execute_supported: Literal[True] = True
    allowed_actions: list[CanonicalFamilyOfferPreparationActionType]
    family_plans: list[CanonicalFamilyOfferPreparationFamilyPlan]


class CanonicalFamilyOfferPreparationExecuteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plan_digest: str = Field(min_length=64, max_length=64)
    confirmation_phrase: str = Field(min_length=1, max_length=256)
    action_ids: list[str] = Field(min_length=1)
    expected_action_count: int = Field(ge=1)
    expected_course_group_ids: list[UUID] = Field(min_length=1)
    operator_reason: str = Field(min_length=1, max_length=1000)

    @model_validator(mode="after")
    def validate_expected_counts(self):
        if self.expected_action_count != len(self.action_ids):
            raise ValueError("expected_action_count_mismatch")
        if len(set(self.action_ids)) != len(self.action_ids):
            raise ValueError("duplicate_action_ids")
        normalized_groups = {str(item) for item in self.expected_course_group_ids}
        if len(normalized_groups) != len(self.expected_course_group_ids):
            raise ValueError("duplicate_expected_course_group_ids")
        return self


class CanonicalFamilyOfferPreparationExecuteActionResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action_id: str
    action_type: CanonicalFamilyOfferPreparationActionType
    course_group_id: UUID
    special_offer_id: UUID
    source_archived_special_offer_id: UUID | None = None
    package_id: UUID | None = None
    binding_id: UUID | None = None
    binding_state: Literal["active"] | None = None
    rollout_state: Literal["dry_run"] | None = None
    stripe_product_id: str | None = None
    stripe_price_id: str | None = None
    price_amount_cents: int | None = Field(default=None, ge=0)
    price_currency: str | None = None
    state_hash: str | None = Field(default=None, min_length=64, max_length=64)
    package_description_generation_id: UUID | None = None
    package_description_binding_event_id: UUID | None = None
    package_description_moderation_event_id: UUID | None = None
    package_description_generated_text_hash: str | None = Field(
        default=None,
        min_length=64,
        max_length=64,
    )
    package_description_input_hash: str | None = Field(
        default=None,
        min_length=64,
        max_length=64,
    )
    package_description_prompt_template_version: str | None = None
    package_description_prompt_hash: str | None = Field(
        default=None,
        min_length=64,
        max_length=64,
    )
    package_description_provider: str | None = None
    package_description_model: str | None = None
    package_description_provider_generation_id: str | None = None
    product_summary_generation_id: UUID | None = None
    product_summary_generated_text_hash: str | None = Field(
        default=None,
        min_length=64,
        max_length=64,
    )
    product_summary_generated_text_length: int | None = Field(default=None, ge=0)
    product_summary_max_length: int | None = Field(default=None, ge=1)
    product_summary_prompt_template_version: str | None = None
    product_summary_prompt_hash: str | None = Field(
        default=None,
        min_length=64,
        max_length=64,
    )
    product_summary_input_hash: str | None = Field(
        default=None,
        min_length=64,
        max_length=64,
    )
    product_summary_provider: str | None = None
    product_summary_model: str | None = None
    product_summary_provider_generation_id: str | None = None
    source_package_description_generation_id: UUID | None = None
    source_package_description_generated_text_hash: str | None = Field(
        default=None,
        min_length=64,
        max_length=64,
    )
    key_art_generation_id: UUID | None = None
    key_art_source_media_asset_id: UUID | None = None
    key_art_moderation_event_id: UUID | None = None
    key_art_source_media_content_hash: str | None = Field(
        default=None,
        min_length=64,
        max_length=64,
    )
    key_art_input_hash: str | None = Field(
        default=None,
        min_length=64,
        max_length=64,
    )
    key_art_prompt_template_version: str | None = None
    key_art_prompt_hash: str | None = Field(
        default=None,
        min_length=64,
        max_length=64,
    )
    key_art_provider: str | None = None
    key_art_model: str | None = None
    key_art_provider_generation_id: str | None = None
    key_art_binding_event_id: UUID | None = None
    key_art_composite_output_id: UUID | None = None
    key_art_composite_media_asset_id: UUID | None = None
    key_art_composite_source_count: int | None = Field(default=None, ge=0)
    key_art_composite_attempt_id: UUID | None = None
    old_product_description_hash: str | None = Field(
        default=None,
        min_length=64,
        max_length=64,
    )
    new_product_description_hash: str | None = Field(
        default=None,
        min_length=64,
        max_length=64,
    )
    old_state_hash: str | None = Field(default=None, min_length=64, max_length=64)
    new_state_hash: str | None = Field(default=None, min_length=64, max_length=64)
    idempotency_key_hash: str = Field(min_length=64, max_length=64)
    provider_idempotency_key_hash: str | None = Field(
        default=None,
        min_length=64,
        max_length=64,
    )
    result: Literal["created", "updated", "already_exists", "already_current"]


class CanonicalFamilyOfferPreparationPostVerification(BaseModel):
    model_config = ConfigDict(extra="forbid")

    inventory_reran: bool
    ratification_reran: bool
    preparation_plan_reran: bool
    all_executed_families_have_exactly_one_active_binding: bool
    all_bindings_point_to_expected_special_offer: bool
    all_bindings_rollout_state_dry_run: bool
    no_duplicate_active_bindings: bool
    all_executed_stripe_products_mapped_to_expected_offer: bool = True
    all_executed_stripe_products_have_provider_identity: bool = True
    all_executed_stripe_prices_mapped_to_expected_state: bool = True
    all_executed_stripe_prices_leave_offer_unprepared: bool = True
    all_prepared_special_offers_match_current_state: bool = True
    all_prepared_special_offers_use_mapped_price: bool = True
    all_prepared_special_offers_leave_runtime_unbound: bool = True
    all_cloned_offers_exist: bool = True
    all_cloned_offers_are_draft: bool = True
    all_cloned_offers_have_premium_only_same_family_package: bool = True
    all_cloned_offers_have_no_stripe_or_binding: bool = True
    all_source_archived_offers_remain_archived: bool = True
    all_approved_descriptions_match_product_field: bool = True
    all_generated_descriptions_have_generation_and_moderation: bool = True
    all_generated_descriptions_leave_runtime_state_unchanged: bool = True
    all_generated_product_summaries_have_evidence: bool = True
    all_generated_product_summaries_leave_runtime_state_unchanged: bool = True
    all_current_description_bindings_point_to_generation: bool = True
    all_generated_images_have_generation_media_and_moderation: bool = True
    all_generated_images_leave_runtime_state_unchanged: bool = True
    all_current_key_art_bindings_point_to_generation: bool = True
    all_generated_key_art_composites_current: bool = True
    all_generated_key_art_composites_leave_runtime_state_unchanged: bool = True
    unrelated_table_snapshots_unchanged: bool
    unrelated_table_deltas: dict[str, int]
    resulting_plan_state: str


class CanonicalFamilyOfferPreparationExecuteResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[
        "canonical_family_offer_preparation_execute_result_v1"
    ] = "canonical_family_offer_preparation_execute_result_v1"
    authority_note: Literal["digest_bound_commerce_operator_execute"] = (
        "digest_bound_commerce_operator_execute"
    )
    plan_digest: str = Field(min_length=64, max_length=64)
    operator_subject_id: UUID
    executed_action_count: int = Field(ge=0)
    mutation_scope: Literal[
        "app.premium_offer_family_bindings+app.premium_offer_family_binding_events",
        "stripe.products+app.special_offers.stripe_product_id+app.billing_logs",
        "stripe.prices+app.special_offer_stripe_price_mappings+app.billing_logs",
        "app.special_offers.prepared_state_hash+app.special_offers.prepared_at+"
        "app.special_offers.active_stripe_price_id+app.special_offers.sellable+app.billing_logs",
        "app.special_offers+app.special_offer_courses+app.billing_logs",
        "app.special_offers.product_description+app.billing_logs",
        "openai.text_generation+app.billing_logs",
        "app.special_offer_package_description_binding_events+app.billing_logs",
        "app.special_offer_package_description_generations+"
        "app.special_offer_package_description_moderation_events+app.billing_logs",
        "app.special_offer_key_art_generations+app.media_assets+"
        "app.special_offer_key_art_moderation_events+app.billing_logs",
        "app.special_offer_key_art_binding_events+app.billing_logs",
        "app.special_offer_composite_image_outputs+app.special_offer_composite_image_sources+"
        "app.special_offer_composite_image_attempts+app.media_assets+app.billing_logs",
    ]
    action_results: list[CanonicalFamilyOfferPreparationExecuteActionResult]
    post_verification: CanonicalFamilyOfferPreparationPostVerification


__all__ = [
    "CanonicalFamilyOfferPreparationAction",
    "CanonicalFamilyOfferPreparationActionType",
    "CanonicalFamilyOfferPreparationCanonicalOffer",
    "CanonicalFamilyOfferPreparationDependencyEdge",
    "CanonicalFamilyOfferPreparationDependencyGraph",
    "CanonicalFamilyOfferPreparationFamilyPlan",
    "CanonicalFamilyOfferPreparationFamilyStatus",
    "CanonicalFamilyOfferPreparationPlanProjection",
    "CanonicalFamilyOfferPreparationPlanState",
    "CanonicalFamilyOfferPreparationTarget",
    "CanonicalFamilyOfferPreparationExecuteActionResult",
    "CanonicalFamilyOfferPreparationExecuteRequest",
    "CanonicalFamilyOfferPreparationExecuteResponse",
    "CanonicalFamilyOfferPreparationPostVerification",
]
