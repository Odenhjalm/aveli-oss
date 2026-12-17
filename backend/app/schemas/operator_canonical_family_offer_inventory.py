from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


CanonicalFamilyOfferInventoryStatus = Literal[
    "ready",
    "missing_offer",
    "missing_package",
    "missing_binding",
    "multiple_offer_candidates",
    "archived_offer_only",
    "offer_not_ready",
    "stripe_missing",
    "not_eligible",
    "needs_operator_decision",
]

CanonicalFamilyOfferLineageRole = Literal[
    "source_archived",
    "clone_descendant",
    "standalone_candidate",
]


class CanonicalFamilyOfferCourseProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_id: UUID
    title: str | None = None
    slug: str | None = None
    group_position: int | None = None
    required_enrollment_source: str | None = None
    visibility: str | None = None
    content_ready: bool = False
    sellable: bool = False
    price_amount_cents: int | None = Field(default=None, ge=0)
    price_currency: str | None = None


class CanonicalFamilyOfferSpecialOfferProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    special_offer_id: UUID
    title: str | None = None
    teacher_id: UUID | None = None
    offer_class: str | None = None
    lifecycle_status: str | None = None
    sellable: bool = False
    checkout_ready: bool = False
    price_amount_cents: int | None = Field(default=None, ge=0)
    price_currency: str | None = None
    state_hash: str | None = Field(default=None, min_length=64, max_length=64)
    product_description: str | None = None
    product_tagline: str | None = None
    product_description_hash: str | None = None
    package_description_generation_id: UUID | None = None
    package_description_generated_text_hash: str | None = None
    package_description_product_field_current: bool = False
    package_description_candidate_generation_id: UUID | None = None
    package_description_candidate_moderation_event_id: UUID | None = None
    package_description_candidate_generated_text_hash: str | None = None
    package_description_candidate_moderation_status: str | None = None
    package_description_candidate_audit_id: UUID | None = None
    package_description_candidate_audit_action_id: str | None = None
    package_description_candidate_audit_plan_digest: str | None = None
    package_description_candidate_audit_idempotency_key_hash: str | None = None
    package_description_generation_complete: bool = False
    product_summary_generation_id: UUID | None = None
    product_summary_generated_text_hash: str | None = None
    product_summary_generated_text_length: int | None = Field(default=None, ge=0)
    product_summary_audit_id: UUID | None = None
    product_summary_audit_action_id: str | None = None
    product_summary_audit_plan_digest: str | None = None
    product_summary_audit_idempotency_key_hash: str | None = None
    product_summary_generation_complete: bool = False
    product_summary_product_field_current: bool = False
    package_course_ids: list[UUID]
    package_course_titles: list[str]
    package_course_group_ids: list[UUID]
    contains_intro_course: bool = False
    contains_wrong_family_course: bool = False
    stripe_product_id: str | None = None
    active_stripe_price_id: str | None = None
    stripe_product_mapped: bool = False
    active_price_mapped: bool = False
    provider_price_mapping_exists: bool = False
    product_title_ready: bool = False
    product_description_ready: bool = False
    image_current: bool = False
    key_art_generation_id: UUID | None = None
    key_art_source_media_asset_id: UUID | None = None
    key_art_moderation_event_id: UUID | None = None
    key_art_moderation_status: str | None = None
    key_art_generation_audit_id: UUID | None = None
    key_art_generation_audit_action_id: str | None = None
    key_art_generation_audit_plan_digest: str | None = None
    key_art_generation_audit_idempotency_key_hash: str | None = None
    key_art_generation_complete: bool = False
    key_art_current_generation_id: UUID | None = None
    key_art_current_source_media_asset_id: UUID | None = None
    key_art_current_binding_event_sequence: int | None = Field(default=None, ge=0)
    key_art_current_moderation_status: str | None = None
    composite_output_id: UUID | None = None
    composite_media_asset_id: UUID | None = None
    composite_source_art_generation_id: UUID | None = None
    composite_state_hash: str | None = Field(default=None, min_length=64, max_length=64)
    prepared_current: bool = False
    readiness_status: str
    is_clone_descendant: bool = False
    source_archived_special_offer_id: UUID | None = None
    clone_lineage_plan_digest: str | None = None
    clone_lineage_action_id: str | None = None
    clone_lineage_idempotency_key_hash: str | None = None
    lineage_role: CanonicalFamilyOfferLineageRole = "standalone_candidate"


class CanonicalFamilyOfferBindingProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    binding_id: UUID
    course_group_id: UUID
    special_offer_id: UUID
    package_id: UUID | None = None
    campaign_id: str | None = None
    binding_state: str
    rollout_state: str


class CanonicalFamilyOfferReadinessSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    existing_offer_count: int = Field(ge=0)
    active_offer_count: int = Field(ge=0)
    archived_offer_count: int = Field(ge=0)
    checkout_ready_offer_count: int = Field(ge=0)
    ready_offer_count: int = Field(ge=0)
    offer_not_ready_count: int = Field(ge=0)


class CanonicalFamilyOfferStripeSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mapped_offer_count: int = Field(ge=0)
    missing_stripe_offer_count: int = Field(ge=0)


class CanonicalFamilyOfferBindingSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    binding_count: int = Field(ge=0)
    active_binding_count: int = Field(ge=0)
    dry_run_binding_count: int = Field(ge=0)
    write_binding_count: int = Field(ge=0)
    disabled_binding_count: int = Field(ge=0)
    bindings: list[CanonicalFamilyOfferBindingProjection]


class CanonicalFamilyOfferInventoryFamilyRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_group_id: UUID
    family_name: str
    teacher_id: UUID | None = None
    intro_courses: list[CanonicalFamilyOfferCourseProjection]
    premium_purchase_courses: list[CanonicalFamilyOfferCourseProjection]
    eligible_for_family_offer: bool
    existing_special_offers: list[CanonicalFamilyOfferSpecialOfferProjection]
    package_course_ids: list[UUID]
    readiness_summary: CanonicalFamilyOfferReadinessSummary
    stripe_summary: CanonicalFamilyOfferStripeSummary
    binding_summary: CanonicalFamilyOfferBindingSummary
    inventory_status: CanonicalFamilyOfferInventoryStatus


class CanonicalFamilyOfferCommerceInventoryProjection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[
        "canonical_family_offer_commerce_inventory_projection_v1"
    ] = "canonical_family_offer_commerce_inventory_projection_v1"
    authority_note: Literal["read_only_operator_observability_no_execution"] = (
        "read_only_operator_observability_no_execution"
    )
    generated_at: datetime
    environment: str
    total_family_count: int = Field(ge=0)
    eligible_family_count: int = Field(ge=0)
    ready_family_count: int = Field(ge=0)
    family_rows: list[CanonicalFamilyOfferInventoryFamilyRow]


__all__ = [
    "CanonicalFamilyOfferBindingProjection",
    "CanonicalFamilyOfferBindingSummary",
    "CanonicalFamilyOfferCommerceInventoryProjection",
    "CanonicalFamilyOfferCourseProjection",
    "CanonicalFamilyOfferInventoryFamilyRow",
    "CanonicalFamilyOfferInventoryStatus",
    "CanonicalFamilyOfferLineageRole",
    "CanonicalFamilyOfferReadinessSummary",
    "CanonicalFamilyOfferSpecialOfferProjection",
    "CanonicalFamilyOfferStripeSummary",
]
