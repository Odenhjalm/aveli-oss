from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import hmac
import json
import logging
import time
from typing import Any, Final, Mapping, Sequence
from uuid import UUID

from psycopg.rows import dict_row
from .. import stripe_client_facade as stripe
from starlette.concurrency import run_in_threadpool

from ..db import pool
from ..schemas.operator_canonical_family_offer_inventory import (
    CanonicalFamilyOfferCommerceInventoryProjection,
    CanonicalFamilyOfferCourseProjection,
    CanonicalFamilyOfferInventoryFamilyRow,
    CanonicalFamilyOfferSpecialOfferProjection,
)
from ..schemas.operator_canonical_family_offer_preparation_plan import (
    CanonicalFamilyOfferPreparationAction,
    CanonicalFamilyOfferPreparationActionType,
    CanonicalFamilyOfferPreparationCanonicalOffer,
    CanonicalFamilyOfferPreparationDependencyEdge,
    CanonicalFamilyOfferPreparationDependencyGraph,
    CanonicalFamilyOfferPreparationFamilyPlan,
    CanonicalFamilyOfferPreparationExecuteActionResult,
    CanonicalFamilyOfferPreparationExecuteResponse,
    CanonicalFamilyOfferPreparationPostVerification,
    CanonicalFamilyOfferPreparationPlanProjection,
    CanonicalFamilyOfferPreparationTarget,
)
from ..schemas.operator_canonical_family_offer_ratification import (
    CanonicalFamilyOfferPolicyProjection,
    CanonicalFamilyOfferRatificationFamilyRow,
    CanonicalFamilyOfferRatificationProjection,
)
from ..repositories import (
    special_offer_key_art_repository as key_art_repo,
    special_offer_package_description_repository as package_description_repo,
    special_offers as special_offers_repo,
)
from . import operator_canonical_family_offer_inventory_service as inventory_service
from . import operator_canonical_family_offer_ratification_service as ratification_service
from . import special_offer_key_art_generation_service as key_art_generation_service
from . import special_offer_hybrid_composite_service
from . import special_offer_key_art_input_service as key_art_input_service
from . import special_offer_key_art_prompt_service as key_art_prompt_service
from . import special_offer_key_art_provider as key_art_provider_service
from . import special_offer_package_description_input_service as description_input_service
from . import special_offer_package_description_prompt_service as description_prompt_service
from . import special_offer_package_description_provider as description_provider_service
from . import special_offer_product_summary_prompt_service as product_summary_prompt_service
from . import special_offer_product_summary_provider as product_summary_provider_service
from .special_offer_key_art_moderation_service import (
    build_configured_special_offer_key_art_moderation_service,
)
from .special_offer_key_art_storage_service import (
    persist_special_offer_key_art_source_bytes,
)
from .special_offer_media_ready_service import (
    finalize_special_offer_key_art_source_media_ready,
)
from .special_offer_package_description_moderation_service import (
    FakeSpecialOfferPackageDescriptionModerationService,
)
from . import special_offer_package_description_service as description_service
from .special_offers_service import SpecialOfferDomainError
from .. import stripe_account_guard, stripe_mode


_LOG = logging.getLogger(__name__)

_ALLOWED_ACTIONS: list[CanonicalFamilyOfferPreparationActionType] = [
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

_COMMERCE_ACTIONS = frozenset(
    {
        "CREATE_SPECIAL_OFFER",
        "CLONE_SPECIAL_OFFER",
        "UPDATE_SPECIAL_OFFER",
        "PREPARE_SPECIAL_OFFER",
        "NO_ACTION_REQUIRED",
        "NONE",
    }
)
_STRIPE_ACTIONS = frozenset(
    {"CREATE_STRIPE_PRODUCT", "CREATE_STRIPE_PRICE", "UPDATE_STRIPE_PRICE"}
)
_CONTENT_ACTIONS = frozenset(
    {
        "GENERATE_OPENAI_IMAGE",
        "APPROVE_KEY_ART_GENERATION_CURRENT",
        "GENERATE_KEY_ART_COMPOSITE",
        "GENERATE_OPENAI_DESCRIPTION",
        "APPROVE_PACKAGE_DESCRIPTION_GENERATION_CURRENT",
        "GENERATE_OPENAI_PRODUCT_SUMMARY",
        "APPROVE_PRODUCT_SUMMARY_AS_PRODUCT_DESCRIPTION",
    }
)
_BINDING_ACTIONS = frozenset({"CREATE_BINDING", "UPDATE_BINDING"})
_CONFIRMATION_PREFIX = "EXECUTE CANONICAL FAMILY OFFER PREPARATION PLAN "
_UNRELATED_MUTATION_SNAPSHOT_TABLES: tuple[str, ...] = (
    "special_offers",
    "special_offer_courses",
    "special_offer_lifecycle_events",
    "special_offer_stripe_price_mappings",
    "media_assets",
    "special_offer_key_art_generations",
    "special_offer_key_art_moderation_events",
    "special_offer_key_art_binding_events",
    "special_offer_composite_image_outputs",
    "special_offer_composite_image_sources",
    "special_offer_composite_image_attempts",
    "special_offer_package_description_generations",
    "special_offer_package_description_moderation_events",
    "special_offer_package_description_binding_events",
    "billing_logs",
    "intro_transition_milestones",
    "intro_completion_special_offer_eligibilities",
)
_CLONE_AUDIT_STEP = "canonical_family_offer_clone_special_offer"
_CREATE_SPECIAL_OFFER_AUDIT_STEP = (
    "canonical_family_offer_preparation_execute_create_special_offer"
)

_ITO_PUBLIC_VISIBILITY = "public"
_ITO_MINIMUM_INTRO_COURSES = 1
_ITO_MINIMUM_PREMIUM_COURSES = 2

_ITO_INTRO_ENROLLMENT_SOURCES = frozenset({"intro", "intro_enrollment"})

_ITO_MINOR_UNITS_PER_MAJOR_UNIT = 100
_ITO_PRICE_FLOOR_MINOR_UNITS = 100 * _ITO_MINOR_UNITS_PER_MAJOR_UNIT
_STRIPE_PRODUCT_AUDIT_STEP = (
    "canonical_family_offer_preparation_execute_create_stripe_product"
)
_STRIPE_PRICE_AUDIT_STEP = "canonical_family_offer_create_stripe_price"
_PREPARE_SPECIAL_OFFER_AUDIT_STEP = "canonical_family_offer_prepare_special_offer"
_DESCRIPTION_CURRENT_BINDING_AUDIT_STEP = (
    "canonical_family_offer_approve_package_description_generation_current"
)
_DESCRIPTION_GENERATION_AUDIT_STEP = "canonical_family_offer_generate_openai_description"
_IMAGE_GENERATION_AUDIT_STEP = "canonical_family_offer_generate_openai_image"
_KEY_ART_CURRENT_BINDING_AUDIT_STEP = (
    "canonical_family_offer_approve_key_art_generation_current"
)
_KEY_ART_COMPOSITE_AUDIT_STEP = "canonical_family_offer_generate_key_art_composite"
_PRODUCT_SUMMARY_GENERATION_AUDIT_STEP = (
    "canonical_family_offer_generate_openai_product_summary"
)
_PRODUCT_SUMMARY_APPROVAL_AUDIT_STEP = (
    "canonical_family_offer_approve_product_summary_as_product_description"
)


class CanonicalFamilyOfferPreparationExecuteError(Exception):
    def __init__(
        self,
        code: str,
        *,
        status_code: int = 409,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(code)
        self.code = code
        self.status_code = status_code
        self.details = details or {}


@dataclass(frozen=True, slots=True)
class CanonicalFamilyOfferPreparationExecutionContext:
    inventory: CanonicalFamilyOfferCommerceInventoryProjection
    ratification: CanonicalFamilyOfferRatificationProjection
    plan: CanonicalFamilyOfferPreparationPlanProjection


@dataclass(frozen=True, slots=True)
class _PreparedBindingAction:
    action: CanonicalFamilyOfferPreparationAction
    family_plan: CanonicalFamilyOfferPreparationFamilyPlan
    inventory_family: CanonicalFamilyOfferInventoryFamilyRow
    inventory_offer: CanonicalFamilyOfferSpecialOfferProjection


@dataclass(frozen=True, slots=True)
class _PreparedStripeProductAction:
    action: CanonicalFamilyOfferPreparationAction
    family_plan: CanonicalFamilyOfferPreparationFamilyPlan
    inventory_family: CanonicalFamilyOfferInventoryFamilyRow
    inventory_offer: CanonicalFamilyOfferSpecialOfferProjection


@dataclass(frozen=True, slots=True)
class _PreparedStripePriceAction:
    action: CanonicalFamilyOfferPreparationAction
    family_plan: CanonicalFamilyOfferPreparationFamilyPlan
    inventory_family: CanonicalFamilyOfferInventoryFamilyRow
    inventory_offer: CanonicalFamilyOfferSpecialOfferProjection


@dataclass(frozen=True, slots=True)
class _PreparedSpecialOfferAction:
    action: CanonicalFamilyOfferPreparationAction
    family_plan: CanonicalFamilyOfferPreparationFamilyPlan
    inventory_family: CanonicalFamilyOfferInventoryFamilyRow
    inventory_offer: CanonicalFamilyOfferSpecialOfferProjection


@dataclass(frozen=True, slots=True)
class _PreparedDescriptionGenerationAction:
    action: CanonicalFamilyOfferPreparationAction
    family_plan: CanonicalFamilyOfferPreparationFamilyPlan
    inventory_family: CanonicalFamilyOfferInventoryFamilyRow
    inventory_offer: CanonicalFamilyOfferSpecialOfferProjection


@dataclass(frozen=True, slots=True)
class _PreparedProductSummaryGenerationAction:
    action: CanonicalFamilyOfferPreparationAction
    family_plan: CanonicalFamilyOfferPreparationFamilyPlan
    inventory_family: CanonicalFamilyOfferInventoryFamilyRow
    inventory_offer: CanonicalFamilyOfferSpecialOfferProjection


@dataclass(frozen=True, slots=True)
class _PreparedProductSummaryApprovalAction:
    action: CanonicalFamilyOfferPreparationAction
    family_plan: CanonicalFamilyOfferPreparationFamilyPlan
    inventory_family: CanonicalFamilyOfferInventoryFamilyRow
    inventory_offer: CanonicalFamilyOfferSpecialOfferProjection


@dataclass(frozen=True, slots=True)
class _ValidatedPreparationExecuteRequest:
    normalized_operator: str
    current_digest: str
    prepared_actions: list[Any]
    action_kind: str


@dataclass(frozen=True, slots=True)
class _DescriptionGenerationProviderRequest:
    execution_payload: dict[str, Any]
    package_input: Any
    prompt_bundle: Any
    provider: Any
    moderation_service: Any
    existing_generation: dict[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class _ProductSummaryGenerationProviderRequest:
    execution_payload: dict[str, Any]
    package_input: Any
    prompt_bundle: Any
    provider: Any
    current_package_description: dict[str, Any]
    existing_summary: dict[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class _PreparedImageGenerationAction:
    action: CanonicalFamilyOfferPreparationAction
    family_plan: CanonicalFamilyOfferPreparationFamilyPlan
    inventory_family: CanonicalFamilyOfferInventoryFamilyRow
    inventory_offer: CanonicalFamilyOfferSpecialOfferProjection


@dataclass(frozen=True, slots=True)
class _PreparedKeyArtCurrentBindingAction:
    action: CanonicalFamilyOfferPreparationAction
    family_plan: CanonicalFamilyOfferPreparationFamilyPlan
    inventory_family: CanonicalFamilyOfferInventoryFamilyRow
    inventory_offer: CanonicalFamilyOfferSpecialOfferProjection


@dataclass(frozen=True, slots=True)
class _PreparedKeyArtCompositeAction:
    action: CanonicalFamilyOfferPreparationAction
    family_plan: CanonicalFamilyOfferPreparationFamilyPlan
    inventory_family: CanonicalFamilyOfferInventoryFamilyRow
    inventory_offer: CanonicalFamilyOfferSpecialOfferProjection


@dataclass(frozen=True, slots=True)
class _PreparedDescriptionCurrentBindingAction:
    action: CanonicalFamilyOfferPreparationAction
    family_plan: CanonicalFamilyOfferPreparationFamilyPlan
    inventory_family: CanonicalFamilyOfferInventoryFamilyRow
    inventory_offer: CanonicalFamilyOfferSpecialOfferProjection


@dataclass(frozen=True, slots=True)
class _PreparedCloneAction:
    action: CanonicalFamilyOfferPreparationAction
    family_plan: CanonicalFamilyOfferPreparationFamilyPlan
    inventory_family: CanonicalFamilyOfferInventoryFamilyRow
    source_offer: CanonicalFamilyOfferSpecialOfferProjection


@dataclass(frozen=True, slots=True)
class _PreparedCreateSpecialOfferAction:
    action: CanonicalFamilyOfferPreparationAction
    family_plan: CanonicalFamilyOfferPreparationFamilyPlan
    inventory_family: CanonicalFamilyOfferInventoryFamilyRow
    intro_courses: tuple[CanonicalFamilyOfferCourseProjection, ...]
    premium_courses: tuple[CanonicalFamilyOfferCourseProjection, ...]
    package_course_ids: tuple[str, ...]
    teacher_id: str
    price_amount_cents: int
    price_currency: str
    premium_price_sum_minor: int


@dataclass(frozen=True, slots=True)
class _StripeProductProviderResult:
    stripe_product_id: str
    result: str


@dataclass(frozen=True, slots=True)
class _StripePriceProviderResult:
    stripe_price_id: str
    result: str


async def build_canonical_family_offer_preparation_plan(
    *,
    conn: Any | None = None,
    generated_at: datetime | None = None,
    environment: str | None = None,
) -> CanonicalFamilyOfferPreparationPlanProjection:
    inventory = await inventory_service.build_canonical_family_offer_commerce_inventory(
        conn=conn,
        generated_at=generated_at,
        environment=environment,
    )
    ratification = (
        ratification_service.build_canonical_family_offer_ratification_from_inventory(
            inventory
        )
    )
    return build_canonical_family_offer_preparation_plan_from_inventory_and_ratification(
        inventory=inventory,
        ratification=ratification,
    )


def build_canonical_family_offer_preparation_plan_from_inventory_and_ratification(
    *,
    inventory: CanonicalFamilyOfferCommerceInventoryProjection,
    ratification: CanonicalFamilyOfferRatificationProjection,
) -> CanonicalFamilyOfferPreparationPlanProjection:
    inventory_rows = {
        str(row.course_group_id): row
        for row in inventory.family_rows
        if row.eligible_for_family_offer
    }
    ratification_rows = {
        str(row.course_group_id): row for row in ratification.family_rows
    }
    family_plans = [
        _family_plan(
            inventory_row=inventory_row,
            ratification_row=ratification_rows[str(inventory_row.course_group_id)],
        )
        for inventory_row in inventory_rows.values()
        if str(inventory_row.course_group_id) in ratification_rows
    ]
    blocked_count = sum(1 for plan in family_plans if not plan.ratification_complete)
    return CanonicalFamilyOfferPreparationPlanProjection(
        generated_at=ratification.generated_at,
        environment=ratification.environment,
        plan_state=(
            "blocked_ratification_required"
            if blocked_count
            else "ready_for_execute_review"
        ),
        policy=CanonicalFamilyOfferPolicyProjection(),
        eligible_family_count=len(family_plans),
        planned_family_count=sum(1 for plan in family_plans if plan.ratification_complete),
        blocked_family_count=blocked_count,
        total_action_count=sum(len(plan.required_actions) for plan in family_plans),
        allowed_actions=_ALLOWED_ACTIONS,
        family_plans=family_plans,
    )


def _family_plan(
    *,
    inventory_row: CanonicalFamilyOfferInventoryFamilyRow,
    ratification_row: CanonicalFamilyOfferRatificationFamilyRow,
) -> CanonicalFamilyOfferPreparationFamilyPlan:
    if ratification_row.operator_decision_required:
        actions = [_blocked_action(inventory_row, ratification_row)]
        return _plan(
            inventory_row=inventory_row,
            ratification_row=ratification_row,
            actions=actions,
            status="blocked_ratification_required",
            ratification_complete=False,
            ready_for_runtime=False,
            stop_reason="operator ratification is required before preparation planning",
        )

    # The re-entrant half of create_new. Once the family's own Intro
    # Transition Offer exists (recognised by its deterministic, family-derived
    # id — never by lifecycle, so a teacher's draft can't be mistaken for it),
    # the plan speaks about that offer concretely: the canonical
    # recommendation keeps its `create_new` action but gains the offer's id
    # and title, which is what gives every downstream action a real
    # deterministic target and lets the executors' target-identity checks
    # bite instead of being blind.
    if ratification_row.recommended_classification == "create_new":
        created = _created_platform_offer(inventory_row)
        if created is not None:
            ratification_row = ratification_row.model_copy(
                update={
                    "canonical_recommendation": (
                        ratification_row.canonical_recommendation.model_copy(
                            update={
                                "special_offer_id": created.special_offer_id,
                                "title": created.title,
                            }
                        )
                    )
                }
            )

    actions = _actions_for_ratified_family(inventory_row, ratification_row)
    if len(actions) == 1 and actions[0].action_type == "NO_ACTION_REQUIRED":
        return _plan(
            inventory_row=inventory_row,
            ratification_row=ratification_row,
            actions=actions,
            status="no_action_required",
            ratification_complete=True,
            ready_for_runtime=True,
            stop_reason=None,
        )
    return _plan(
        inventory_row=inventory_row,
        ratification_row=ratification_row,
        actions=actions,
        status="ready_for_runtime_after_execute",
        ratification_complete=True,
        ready_for_runtime=False,
        stop_reason=None,
    )


def _actions_for_ratified_family(
    inventory_row: CanonicalFamilyOfferInventoryFamilyRow,
    ratification_row: CanonicalFamilyOfferRatificationFamilyRow,
) -> list[CanonicalFamilyOfferPreparationAction]:
    action = ratification_row.canonical_recommendation.action
    if action == "create_new":
        return _create_new_actions(inventory_row, ratification_row)
    if action == "clone_archived":
        return _clone_archived_actions(inventory_row, ratification_row)
    if action == "use_clone_descendant":
        return _use_clone_descendant_actions(inventory_row, ratification_row)
    if action == "use_existing":
        return _use_existing_actions(inventory_row, ratification_row)
    return [_blocked_action(inventory_row, ratification_row)]


_DECIDED_INTRO_TRANSITION_OFFER_TITLES: Final[dict[str, str]] = {
    "a8cbcb58-523b-574d-b288-1db069205b8a": (
        "Exempelkurs i tre delar"
    ),
    "e8efe6c7-babb-5590-b765-fb82323a1317": "Djurkommunikation",
}


def _decided_intro_transition_offer_title(course_group_id: str) -> str | None:
    return _DECIDED_INTRO_TRANSITION_OFFER_TITLES.get(str(course_group_id))


def _expected_platform_offer_id(course_group_id: str) -> str:
    return _deterministic_uuid_from_hash(
        _intro_transition_offer_identity(course_group_id)
    )


def _created_platform_offer(
    inventory_row: CanonicalFamilyOfferInventoryFamilyRow,
) -> CanonicalFamilyOfferSpecialOfferProjection | None:
    """The family's own non-archived Intro Transition Offer, if it exists.

    Recognised by the deterministic id, not by lifecycle: a teacher's draft
    can never carry this id, and the database guarantees at most one living
    intro_transition offer per family
    (`special_offers_one_living_intro_transition_per_family_idx`).
    """
    expected = _expected_platform_offer_id(str(inventory_row.course_group_id))
    for offer in inventory_row.existing_special_offers:
        if (
            str(offer.special_offer_id) == expected
            and str(offer.lifecycle_status or "").strip().lower() != "archived"
        ):
            return offer
    return None


def _reusable_key_art_source(
    inventory_row: CanonicalFamilyOfferInventoryFamilyRow,
) -> CanonicalFamilyOfferSpecialOfferProjection | None:
    expected = _expected_platform_offer_id(str(inventory_row.course_group_id))
    for offer in inventory_row.existing_special_offers:
        if str(offer.special_offer_id) == expected:
            continue
        if offer.key_art_current_generation_id is not None:
            return offer
    for offer in inventory_row.existing_special_offers:
        if str(offer.special_offer_id) == expected:
            continue
        if (
            offer.key_art_generation_id is not None
            and offer.key_art_generation_complete
            and str(offer.key_art_moderation_status or "").strip().lower()
            == "approved"
        ):
            return offer
    return None


def _reusable_description_source(
    inventory_row: CanonicalFamilyOfferInventoryFamilyRow,
) -> CanonicalFamilyOfferSpecialOfferProjection | None:
    """The family offer whose approved package description the platform reuses.

    The same offer also lends its product title, description and tagline
    columns, clone-style, so the created offer is born with a complete product
    surface and no third OpenAI call is needed for the summary when the
    source's own surface was current.
    """
    expected = _expected_platform_offer_id(str(inventory_row.course_group_id))
    for offer in inventory_row.existing_special_offers:
        if str(offer.special_offer_id) == expected:
            continue
        if (
            offer.package_description_generation_id is not None
            and bool(offer.title)
        ):
            return offer
    for offer in inventory_row.existing_special_offers:
        if str(offer.special_offer_id) == expected:
            continue
        if (
            offer.package_description_candidate_generation_id is not None
            and str(
                offer.package_description_candidate_moderation_status or ""
            ).strip().lower()
            == "approved"
            and bool(offer.package_description_candidate_generated_text_hash)
            and bool(offer.title)
        ):
            return offer
    return None


def _create_reuse_evidence(
    key_art_source: CanonicalFamilyOfferSpecialOfferProjection | None,
    description_source: CanonicalFamilyOfferSpecialOfferProjection | None,
) -> dict[str, Any]:
    """What the CREATE action will carry forward, stated in the plan.

    The plan is the evidence of what execute will do: every reused generation
    is named here by id before anything runs, so the operator approves the
    exact carry-over, not a policy.
    """
    evidence: dict[str, Any] = {}
    if key_art_source is not None:
        evidence["key_art"] = {
            "source_special_offer_id": str(key_art_source.special_offer_id),
            "source_generation_id": str(
                key_art_source.key_art_current_generation_id
                or key_art_source.key_art_generation_id
            ),
        }
    if description_source is not None:
        evidence["package_description"] = {
            "source_special_offer_id": str(description_source.special_offer_id),
            "source_generation_id": str(
                description_source.package_description_generation_id
                or description_source.package_description_candidate_generation_id
            ),
            "product_columns_copied": True,
        }
    return evidence


def _continue_platform_creation_actions(
    inventory_row: CanonicalFamilyOfferInventoryFamilyRow,
    ratification_row: CanonicalFamilyOfferRatificationFamilyRow,
    created: CanonicalFamilyOfferSpecialOfferProjection,
) -> list[CanonicalFamilyOfferPreparationAction]:
    actions: list[CanonicalFamilyOfferPreparationAction] = []
    dependencies: list[str] = []

    current_description_action: CanonicalFamilyOfferPreparationAction | None = None
    if not created.product_description_ready and not _description_generation_completed(
        inventory_row,
        selected_offer=created,
    ):
        description = _append_action(
            actions,
            inventory_row,
            ratification_row,
            "GENERATE_OPENAI_DESCRIPTION",
            reason="platform offer requires generated package-description evidence",
            authority_owner="commerce_operator_openai_content",
            dependencies=list(dependencies),
            expected_result=(
                "package-description generation and moderation evidence exists"
            ),
            mutation_scope=(
                "openai.text_generation+app.special_offer_package_description_generations+"
                "app.special_offer_package_description_moderation_events+app.billing_logs"
            ),
            source_evidence=_description_generation_source_evidence(created),
        )
        current_description_action = _append_description_current_binding_action(
            actions,
            inventory_row,
            ratification_row,
            dependencies=[description.action_id],
        )
        dependencies = [current_description_action.action_id]
    elif _description_current_binding_required(created):
        current_description_action = _append_description_current_binding_action(
            actions,
            inventory_row,
            ratification_row,
            dependencies=list(dependencies),
            selected_offer=created,
        )
        dependencies = [current_description_action.action_id]

    if current_description_action is not None:
        # A freshly bound description always needs the summary pass to author
        # the product column, exactly as the clone chain always chained it —
        # the plan is one forecast, not a serial of surprises.
        product_summary = _append_product_summary_generation_action(
            actions,
            inventory_row,
            ratification_row,
            dependencies=[current_description_action.action_id],
        )
        approve_summary = _append_product_summary_approval_action(
            actions,
            inventory_row,
            ratification_row,
            dependencies=[product_summary.action_id],
        )
        dependencies = [approve_summary.action_id]
    elif _product_summary_required(created):
        dependencies = _append_product_summary_flow(
            actions,
            inventory_row,
            ratification_row,
            dependencies=list(dependencies),
            selected_offer=created,
        )

    dependencies = _append_key_art_readiness_flow(
        actions,
        inventory_row,
        ratification_row,
        dependencies=list(dependencies),
        selected_offer=created,
    )

    if not created.stripe_product_mapped:
        product = _append_action(
            actions,
            inventory_row,
            ratification_row,
            "CREATE_STRIPE_PRODUCT",
            reason="platform offer requires Stripe product mapping",
            authority_owner="stripe_commerce_operator",
            dependencies=list(dependencies),
            expected_result="Stripe product exists for canonical family offer",
            mutation_scope="stripe.products",
        )
        dependencies = [product.action_id]

    if not created.provider_price_mapping_exists:
        price = _append_action(
            actions,
            inventory_row,
            ratification_row,
            "CREATE_STRIPE_PRICE",
            reason="canonical price rule requires provider price mapping",
            authority_owner="stripe_commerce_operator",
            dependencies=list(dependencies),
            expected_result="Stripe price exists and is mapped to prepared offer state",
            mutation_scope="stripe.prices+app.special_offer_stripe_price_mappings",
            source_evidence=_stripe_price_source_evidence(created),
        )
        dependencies = [price.action_id]

    if not created.prepared_current or (
        str(created.lifecycle_status or "").strip().lower() != "active"
    ):
        prepare = _append_action(
            actions,
            inventory_row,
            ratification_row,
            "PREPARE_SPECIAL_OFFER",
            reason=(
                "platform offer must be prepared/current and activated before "
                "runtime binding"
            ),
            authority_owner="special_offer_lifecycle",
            dependencies=list(dependencies),
            expected_result=(
                "special offer readiness surface is prepared/current and the "
                "intro transition offer is active"
            ),
            mutation_scope=(
                "app.special_offers.prepared_state_hash+"
                "app.special_offers.active_stripe_price_id+"
                "app.special_offers.lifecycle_status+"
                "app.special_offer_lifecycle_events"
            ),
        )
        dependencies = [prepare.action_id]

    _append_binding_action(
        actions,
        inventory_row,
        ratification_row,
        dependencies=list(dependencies),
    )
    return actions


def _create_new_actions(
    inventory_row: CanonicalFamilyOfferInventoryFamilyRow,
    ratification_row: CanonicalFamilyOfferRatificationFamilyRow,
) -> list[CanonicalFamilyOfferPreparationAction]:
    created = _created_platform_offer(inventory_row)
    if created is not None:
        return _continue_platform_creation_actions(
            inventory_row,
            ratification_row,
            created,
        )

    actions: list[CanonicalFamilyOfferPreparationAction] = []
    key_art_source = _reusable_key_art_source(inventory_row)
    description_source = _reusable_description_source(inventory_row)
    reuse_evidence = _create_reuse_evidence(key_art_source, description_source)
    decided_title = _decided_intro_transition_offer_title(
        str(inventory_row.course_group_id)
    )

    create_scope = "app.special_offers+app.special_offer_courses"
    if decided_title is not None:
        create_scope += "+app.special_offers.product_title"
    if key_art_source is not None:
        create_scope += (
            "+app.special_offer_key_art_generations"
            "+app.special_offer_key_art_moderation_events"
            "+app.special_offer_key_art_binding_events"
        )
    if description_source is not None:
        create_scope += (
            "+app.special_offer_package_description_generations"
            "+app.special_offer_package_description_moderation_events"
            "+app.special_offer_package_description_binding_events"
            "+app.special_offers.product_title"
            "+app.special_offers.product_description"
            "+app.special_offers.product_tagline"
        )
    create_offer = _append_action(
        actions,
        inventory_row,
        ratification_row,
        "CREATE_SPECIAL_OFFER",
        reason=(
            "no existing canonical family offer candidate exists"
            if not reuse_evidence
            else (
                "no existing canonical family offer candidate exists; approved "
                "family content is carried over instead of regenerated"
            )
        ),
        authority_owner="commerce_operator",
        dependencies=[],
        expected_result="canonical special offer and premium-only package exist",
        mutation_scope=create_scope,
        source_evidence={"reuse": reuse_evidence} if reuse_evidence else None,
        intended_new_canonical_offer_title=decided_title,
    )
    dependencies = [create_offer.action_id]

    if description_source is None:
        description = _append_action(
            actions,
            inventory_row,
            ratification_row,
            "GENERATE_OPENAI_DESCRIPTION",
            reason="canonical policy requires generated package-description evidence",
            authority_owner="commerce_operator_openai_content",
            dependencies=list(dependencies),
            expected_result=(
                "package-description generation and moderation evidence exists"
            ),
            mutation_scope=(
                "openai.text_generation+app.special_offer_package_description_generations+"
                "app.special_offer_package_description_moderation_events+app.billing_logs"
            ),
            source_evidence=_description_generation_source_evidence(None),
        )
        current_description = _append_description_current_binding_action(
            actions,
            inventory_row,
            ratification_row,
            dependencies=[description.action_id],
        )
        product_summary = _append_product_summary_generation_action(
            actions,
            inventory_row,
            ratification_row,
            dependencies=[current_description.action_id],
        )
        approve_summary = _append_product_summary_approval_action(
            actions,
            inventory_row,
            ratification_row,
            dependencies=[product_summary.action_id],
        )
        dependencies = [approve_summary.action_id]

    # Image work and the composite come after the description block: the
    # state hash covers title/description/tagline, and a composite built
    # before the summary approval is stale the moment the column moves.
    if key_art_source is None:
        image = _append_action(
            actions,
            inventory_row,
            ratification_row,
            "GENERATE_OPENAI_IMAGE",
            reason="canonical policy requires reviewed OpenAI hero image",
            authority_owner="commerce_operator_openai_content",
            dependencies=list(dependencies),
            expected_result="operator-approved hero image candidate exists",
            mutation_scope="openai.image_generation+media_storage",
            source_evidence=_image_generation_source_evidence(None),
        )
        current_image = _append_key_art_current_binding_action(
            actions,
            inventory_row,
            ratification_row,
            dependencies=[image.action_id],
        )
        dependencies = [current_image.action_id]

    composite = _append_key_art_composite_action(
        actions,
        inventory_row,
        ratification_row,
        dependencies=list(dependencies),
    )
    dependencies = [composite.action_id]

    product = _append_action(
        actions,
        inventory_row,
        ratification_row,
        "CREATE_STRIPE_PRODUCT",
        reason="new canonical offer requires Stripe product mapping",
        authority_owner="stripe_commerce_operator",
        dependencies=list(dependencies),
        expected_result="Stripe product exists for canonical family offer",
        mutation_scope="stripe.products",
    )
    price = _append_action(
        actions,
        inventory_row,
        ratification_row,
        "CREATE_STRIPE_PRICE",
        reason="canonical price rule requires provider price mapping",
        authority_owner="stripe_commerce_operator",
        dependencies=[product.action_id],
        expected_result="Stripe price exists and is mapped to prepared offer state",
        mutation_scope="stripe.prices+app.special_offer_stripe_price_mappings",
        source_evidence=_stripe_price_source_evidence(None),
    )
    prepare = _append_action(
        actions,
        inventory_row,
        ratification_row,
        "PREPARE_SPECIAL_OFFER",
        reason=(
            "offer must be prepared after canonical content and Stripe mapping "
            "are present"
        ),
        authority_owner="special_offer_lifecycle",
        dependencies=[price.action_id],
        expected_result=(
            "special offer readiness surface is prepared/current and the intro "
            "transition offer is active"
        ),
        mutation_scope=(
            "app.special_offers.prepared_state_hash+"
            "app.special_offers.active_stripe_price_id+"
            "app.special_offers.lifecycle_status+"
            "app.special_offer_lifecycle_events"
        ),
    )
    _append_binding_action(
        actions,
        inventory_row,
        ratification_row,
        dependencies=[prepare.action_id],
    )
    return actions


def _clone_archived_actions(
    inventory_row: CanonicalFamilyOfferInventoryFamilyRow,
    ratification_row: CanonicalFamilyOfferRatificationFamilyRow,
) -> list[CanonicalFamilyOfferPreparationAction]:
    actions: list[CanonicalFamilyOfferPreparationAction] = []
    candidate = _selected_candidate(ratification_row)
    selected_offer = _selected_inventory_offer(inventory_row, ratification_row)
    clone = _append_action(
        actions,
        inventory_row,
        ratification_row,
        "CLONE_SPECIAL_OFFER",
        reason="ratification selected archived offer as immutable source evidence",
        authority_owner="commerce_operator_clone",
        dependencies=[],
        expected_result="new canonical special offer is cloned from archived source evidence",
        mutation_scope="app.special_offers+app.special_offer_courses",
        source_archived_special_offer_id=(
            candidate.special_offer_id if candidate is not None else None
        ),
        teacher_id=inventory_row.teacher_id,
        package_course_ids=_clone_package_course_ids(inventory_row, candidate),
        package_course_titles=_clone_package_course_titles(inventory_row, candidate),
        intended_new_canonical_offer_title=_clone_title(inventory_row, candidate),
        source_evidence=_clone_source_evidence(candidate, selected_offer),
        expected_new_special_offer_placeholder=_clone_placeholder(inventory_row),
    )
    dependencies = [clone.action_id]
    blockers = set(candidate.blockers if candidate else [])
    if "openai_hero_image" in blockers:
        image = _append_action(
            actions,
            inventory_row,
            ratification_row,
            "GENERATE_OPENAI_IMAGE",
            reason="cloned canonical offer requires current reviewed hero image",
            authority_owner="commerce_operator_openai_content",
            dependencies=[clone.action_id],
            expected_result="operator-approved hero image candidate exists",
            mutation_scope="openai.image_generation+media_storage",
            source_evidence=_image_generation_source_evidence(None),
        )
        current_image = _append_key_art_current_binding_action(
            actions,
            inventory_row,
            ratification_row,
            dependencies=[image.action_id],
        )
        composite = _append_key_art_composite_action(
            actions,
            inventory_row,
            ratification_row,
            dependencies=[current_image.action_id],
        )
        dependencies = [composite.action_id]
    if "openai_product_description" in blockers:
        description = _append_action(
            actions,
            inventory_row,
            ratification_row,
            "GENERATE_OPENAI_DESCRIPTION",
            reason="cloned canonical offer requires generated package-description evidence",
            authority_owner="commerce_operator_openai_content",
            dependencies=list(dependencies),
            expected_result=(
                "package-description generation and moderation evidence exists"
            ),
            mutation_scope=(
                "openai.text_generation+app.special_offer_package_description_generations+"
                "app.special_offer_package_description_moderation_events+app.billing_logs"
            ),
            source_evidence=_description_generation_source_evidence(None),
        )
        current_description = _append_description_current_binding_action(
            actions,
            inventory_row,
            ratification_row,
            dependencies=[description.action_id],
        )
        product_summary = _append_product_summary_generation_action(
            actions,
            inventory_row,
            ratification_row,
            dependencies=[current_description.action_id],
        )
        approve_summary = _append_product_summary_approval_action(
            actions,
            inventory_row,
            ratification_row,
            dependencies=[product_summary.action_id],
        )
        dependencies = [approve_summary.action_id]

    product = _append_action(
        actions,
        inventory_row,
        ratification_row,
        "CREATE_STRIPE_PRODUCT",
        reason="cloned canonical offer requires its own Stripe product authority",
        authority_owner="stripe_commerce_operator",
        dependencies=list(dependencies),
        expected_result="Stripe product exists for cloned canonical family offer",
        mutation_scope="stripe.products",
    )
    price = _append_action(
        actions,
        inventory_row,
        ratification_row,
        "CREATE_STRIPE_PRICE",
        reason="cloned canonical offer requires its own provider price mapping",
        authority_owner="stripe_commerce_operator",
        dependencies=[product.action_id],
        expected_result="Stripe price exists and is mapped to cloned offer",
        mutation_scope="stripe.prices+app.special_offer_stripe_price_mappings",
        source_evidence=_stripe_price_source_evidence(None),
    )
    prepare = _append_action(
        actions,
        inventory_row,
        ratification_row,
        "PREPARE_SPECIAL_OFFER",
        reason="cloned offer must be prepared/current before runtime binding",
        authority_owner="special_offer_lifecycle",
        dependencies=[price.action_id],
        expected_result="special offer readiness surface is prepared/current",
        mutation_scope="app.special_offers.prepared_state_hash+app.special_offers.active_stripe_price_id",
    )
    _append_binding_action(
        actions,
        inventory_row,
        ratification_row,
        dependencies=[prepare.action_id],
    )
    clone.downstream_dependency_ids = [
        action.action_id for action in actions if clone.action_id in action.dependencies
    ]
    return actions


def _use_existing_actions(
    inventory_row: CanonicalFamilyOfferInventoryFamilyRow,
    ratification_row: CanonicalFamilyOfferRatificationFamilyRow,
) -> list[CanonicalFamilyOfferPreparationAction]:
    created = _created_platform_offer(inventory_row)
    selected = _selected_inventory_offer(inventory_row, ratification_row)
    if (
        created is not None
        and selected is not None
        and str(selected.special_offer_id) == str(created.special_offer_id)
        and not _platform_offer_complete(created)
    ):
        return _continue_platform_creation_actions(
            inventory_row,
            ratification_row,
            created,
        )

    actions: list[CanonicalFamilyOfferPreparationAction] = []
    binding_action = _binding_action_type(inventory_row, ratification_row)
    if binding_action is None:
        return [
            _new_action(
                inventory_row,
                ratification_row,
                "NO_ACTION_REQUIRED",
                sequence=1,
                dependencies=[],
                reason="canonical family offer substrate and binding are ready",
                authority_owner="commerce_operator",
                expected_result="family is already ready for runtime activation",
                mutation_scope="none",
            )
        ]
    _append_binding_action(actions, inventory_row, ratification_row, dependencies=[])
    return actions


def _conflicting_active_bindings(
    bindings: Sequence[Mapping[str, Any]],
    *,
    special_offer_id: Any,
) -> list[Mapping[str, Any]]:
    target = str(special_offer_id or "").strip()
    return [
        binding
        for binding in bindings
        if str(binding.get("special_offer_id") or "").strip() != target
    ]


def _inventory_active_binding_conflicts(
    inventory_family: CanonicalFamilyOfferInventoryFamilyRow,
    *,
    special_offer_id: Any,
) -> bool:
    """The plan-side twin of `_conflicting_active_bindings`, over the inventory."""
    target = str(special_offer_id or "").strip()
    return any(
        str(binding.binding_state or "").strip().lower() == "active"
        and str(binding.special_offer_id) != target
        for binding in inventory_family.binding_summary.bindings
    )


def _platform_offer_repair_admits_runtime_state(
    family_plan: CanonicalFamilyOfferPreparationFamilyPlan,
    inventory_offer: CanonicalFamilyOfferSpecialOfferProjection,
) -> bool:
    return (
        str(family_plan.ratification_classification or "").strip()
        == "platform_offer_repair"
        and str(getattr(inventory_offer, "offer_class", "") or "").strip().lower()
        == "intro_transition"
        and str(inventory_offer.lifecycle_status or "").strip().lower() == "active"
        and str(inventory_offer.special_offer_id)
        == _expected_platform_offer_id(str(family_plan.course_group_id))
    )


def family_plan_classification(prepared: Any) -> str | None:
    family_plan = getattr(prepared, "family_plan", None)
    value = getattr(family_plan, "ratification_classification", None)
    return str(value) if value is not None else None


def _payload_admits_runtime_state(
    payload: Mapping[str, Any],
    offer_row: Mapping[str, Any],
) -> bool:
    source_evidence = payload.get("source_evidence") or {}
    return (
        str(source_evidence.get("ratification_classification") or "").strip()
        == "platform_offer_repair"
        and str(offer_row.get("offer_class") or "").strip().lower()
        == "intro_transition"
    )


def _platform_offer_complete(
    offer: CanonicalFamilyOfferSpecialOfferProjection,
) -> bool:
    """Everything the platform chain's continuation would otherwise plan."""
    return (
        str(offer.lifecycle_status or "").strip().lower() == "active"
        and offer.checkout_ready
        and offer.image_current
        and offer.prepared_current
        and offer.stripe_product_mapped
        and offer.provider_price_mapping_exists
    )


def _use_clone_descendant_actions(
    inventory_row: CanonicalFamilyOfferInventoryFamilyRow,
    ratification_row: CanonicalFamilyOfferRatificationFamilyRow,
) -> list[CanonicalFamilyOfferPreparationAction]:
    actions: list[CanonicalFamilyOfferPreparationAction] = []
    candidate = _selected_candidate(ratification_row)
    selected_offer = _selected_inventory_offer(inventory_row, ratification_row)
    blockers = set(candidate.blockers if candidate is not None else [])
    dependencies: list[str] = []

    if "openai_hero_image" in blockers or (
        selected_offer is not None and not selected_offer.image_current
    ):
        dependencies = _append_key_art_readiness_flow(
            actions,
            inventory_row,
            ratification_row,
            dependencies=dependencies,
            selected_offer=selected_offer,
        )
    if "openai_product_description" in blockers:
        description_generated_now = False
        if not _description_generation_completed(
            inventory_row,
            selected_offer=selected_offer,
        ):
            description = _append_action(
                actions,
                inventory_row,
                ratification_row,
                "GENERATE_OPENAI_DESCRIPTION",
                reason="clone descendant requires generated package-description evidence",
                authority_owner="commerce_operator_openai_content",
                dependencies=list(dependencies),
                expected_result=(
                    "package-description generation and moderation evidence exists"
                ),
                mutation_scope=(
                    "openai.text_generation+app.special_offer_package_description_generations+"
                    "app.special_offer_package_description_moderation_events+app.billing_logs"
                ),
                source_evidence=_description_generation_source_evidence(selected_offer),
            )
            dependencies = [description.action_id]
            description_generated_now = True
        current_description_action: CanonicalFamilyOfferPreparationAction | None = None
        if description_generated_now:
            current_description = _append_description_current_binding_action(
                actions,
                inventory_row,
                ratification_row,
                dependencies=list(dependencies),
            )
            current_description_action = current_description
            dependencies = [current_description.action_id]
        elif _description_current_binding_required(selected_offer):
            current_description = _append_description_current_binding_action(
                actions,
                inventory_row,
                ratification_row,
                dependencies=list(dependencies),
                selected_offer=selected_offer,
            )
            current_description_action = current_description
            dependencies = [current_description.action_id]
        if current_description_action is not None:
            product_summary = _append_product_summary_generation_action(
                actions,
                inventory_row,
                ratification_row,
                dependencies=[current_description_action.action_id],
            )
            approve_summary = _append_product_summary_approval_action(
                actions,
                inventory_row,
                ratification_row,
                dependencies=[product_summary.action_id],
            )
            dependencies = [approve_summary.action_id]
        else:
            dependencies = _append_product_summary_flow(
                actions,
                inventory_row,
                ratification_row,
                dependencies=list(dependencies),
                selected_offer=selected_offer,
            )
    elif _description_current_binding_required(selected_offer):
        current_description = _append_description_current_binding_action(
            actions,
            inventory_row,
            ratification_row,
            dependencies=list(dependencies),
            selected_offer=selected_offer,
        )
        product_summary = _append_product_summary_generation_action(
            actions,
            inventory_row,
            ratification_row,
            dependencies=[current_description.action_id],
        )
        approve_summary = _append_product_summary_approval_action(
            actions,
            inventory_row,
            ratification_row,
            dependencies=[product_summary.action_id],
        )
        dependencies = [approve_summary.action_id]
    elif _product_summary_required(selected_offer):
        dependencies = _append_product_summary_flow(
            actions,
            inventory_row,
            ratification_row,
            dependencies=list(dependencies),
            selected_offer=selected_offer,
        )

    if selected_offer is None or not selected_offer.stripe_product_mapped:
        product = _append_action(
            actions,
            inventory_row,
            ratification_row,
            "CREATE_STRIPE_PRODUCT",
            reason="clone descendant requires its own Stripe product authority",
            authority_owner="stripe_commerce_operator",
            dependencies=list(dependencies),
            expected_result="Stripe product exists for clone descendant family offer",
            mutation_scope="stripe.products",
        )
        dependencies = [product.action_id]

    if (
        selected_offer is None
        or not selected_offer.provider_price_mapping_exists
    ):
        price = _append_action(
            actions,
            inventory_row,
            ratification_row,
            "CREATE_STRIPE_PRICE",
            reason="clone descendant requires provider price mapping",
            authority_owner="stripe_commerce_operator",
            dependencies=list(dependencies),
            expected_result="Stripe price exists and is mapped to clone descendant",
            mutation_scope="stripe.prices+app.special_offer_stripe_price_mappings",
            source_evidence=_stripe_price_source_evidence(selected_offer),
        )
        dependencies = [price.action_id]

    if selected_offer is None or not selected_offer.prepared_current:
        prepare = _append_action(
            actions,
            inventory_row,
            ratification_row,
            "PREPARE_SPECIAL_OFFER",
            reason="clone descendant must be prepared/current before runtime binding",
            authority_owner="special_offer_lifecycle",
            dependencies=list(dependencies),
            expected_result="special offer readiness surface is prepared/current",
            mutation_scope="app.special_offers.prepared_state_hash+app.special_offers.active_stripe_price_id",
        )
        dependencies = [prepare.action_id]

    _append_binding_action(
        actions,
        inventory_row,
        ratification_row,
        dependencies=list(dependencies),
    )
    return actions


def _append_binding_action(
    actions: list[CanonicalFamilyOfferPreparationAction],
    inventory_row: CanonicalFamilyOfferInventoryFamilyRow,
    ratification_row: CanonicalFamilyOfferRatificationFamilyRow,
    *,
    dependencies: list[str],
) -> CanonicalFamilyOfferPreparationAction | None:
    action_type = _binding_action_type(inventory_row, ratification_row)
    if action_type is None:
        return None
    return _append_action(
        actions,
        inventory_row,
        ratification_row,
        action_type,
        reason="family offer runtime requires one canonical active binding",
        authority_owner="premium_offer_family_binding_operator",
        dependencies=dependencies,
        expected_result="premium offer family binding targets canonical offer",
        mutation_scope="app.premium_offer_family_bindings",
    )


def _append_key_art_readiness_flow(
    actions: list[CanonicalFamilyOfferPreparationAction],
    inventory_row: CanonicalFamilyOfferInventoryFamilyRow,
    ratification_row: CanonicalFamilyOfferRatificationFamilyRow,
    *,
    dependencies: list[str],
    selected_offer: CanonicalFamilyOfferSpecialOfferProjection | None = None,
) -> list[str]:
    if selected_offer is not None and selected_offer.image_current:
        return dependencies

    current_dependencies = list(dependencies)
    binding_already_current = (
        selected_offer is not None
        and selected_offer.key_art_current_generation_id is not None
    )
    if not binding_already_current and not _key_art_generation_completed(
        inventory_row,
        selected_offer=selected_offer,
    ):
        image = _append_action(
            actions,
            inventory_row,
            ratification_row,
            "GENERATE_OPENAI_IMAGE",
            reason="clone descendant requires current reviewed hero image",
            authority_owner="commerce_operator_openai_content",
            dependencies=current_dependencies,
            expected_result="operator-approved hero image candidate exists",
            mutation_scope="openai.image_generation+media_storage",
            source_evidence=_image_generation_source_evidence(selected_offer),
        )
        current_dependencies = [image.action_id]

    if not _key_art_current_binding_completed(selected_offer):
        current_image = _append_key_art_current_binding_action(
            actions,
            inventory_row,
            ratification_row,
            dependencies=current_dependencies,
            selected_offer=selected_offer,
        )
        current_dependencies = [current_image.action_id]

    if not _key_art_composite_completed(selected_offer):
        composite = _append_key_art_composite_action(
            actions,
            inventory_row,
            ratification_row,
            dependencies=current_dependencies,
            selected_offer=selected_offer,
        )
        current_dependencies = [composite.action_id]

    return current_dependencies


def _append_key_art_current_binding_action(
    actions: list[CanonicalFamilyOfferPreparationAction],
    inventory_row: CanonicalFamilyOfferInventoryFamilyRow,
    ratification_row: CanonicalFamilyOfferRatificationFamilyRow,
    *,
    dependencies: list[str],
    selected_offer: CanonicalFamilyOfferSpecialOfferProjection | None = None,
) -> CanonicalFamilyOfferPreparationAction:
    return _append_action(
        actions,
        inventory_row,
        ratification_row,
        "APPROVE_KEY_ART_GENERATION_CURRENT",
        reason="approved key-art generation must be bound as current source art",
        authority_owner="commerce_operator_content",
        dependencies=dependencies,
        expected_result="current key-art binding points to approved generation",
        mutation_scope="app.special_offer_key_art_binding_events+app.billing_logs",
        source_evidence=_key_art_current_binding_source_evidence(selected_offer),
    )


def _append_key_art_composite_action(
    actions: list[CanonicalFamilyOfferPreparationAction],
    inventory_row: CanonicalFamilyOfferInventoryFamilyRow,
    ratification_row: CanonicalFamilyOfferRatificationFamilyRow,
    *,
    dependencies: list[str],
    selected_offer: CanonicalFamilyOfferSpecialOfferProjection | None = None,
) -> CanonicalFamilyOfferPreparationAction:
    return _append_action(
        actions,
        inventory_row,
        ratification_row,
        "GENERATE_KEY_ART_COMPOSITE",
        reason="current key-art source must produce canonical composite image output",
        authority_owner="commerce_operator_content",
        dependencies=dependencies,
        expected_result="current ready composite image output exists",
        mutation_scope=(
            "app.special_offer_composite_image_outputs+"
            "app.special_offer_composite_image_sources+"
            "app.special_offer_composite_image_attempts+app.media_assets+"
            "app.billing_logs"
        ),
        source_evidence=_key_art_composite_source_evidence(selected_offer),
    )


def _append_product_summary_generation_action(
    actions: list[CanonicalFamilyOfferPreparationAction],
    inventory_row: CanonicalFamilyOfferInventoryFamilyRow,
    ratification_row: CanonicalFamilyOfferRatificationFamilyRow,
    *,
    dependencies: list[str],
    selected_offer: CanonicalFamilyOfferSpecialOfferProjection | None = None,
) -> CanonicalFamilyOfferPreparationAction:
    return _append_action(
        actions,
        inventory_row,
        ratification_row,
        "GENERATE_OPENAI_PRODUCT_SUMMARY",
        reason=(
            "short commerce summary must be generated separately from "
            "long package-description narrative before product_description "
            "state is fixed"
        ),
        authority_owner="commerce_operator_openai_content",
        dependencies=dependencies,
        expected_result=(
            "product-summary candidate evidence exists in billing_logs"
        ),
        mutation_scope="openai.text_generation+app.billing_logs",
        source_evidence=_product_summary_generation_source_evidence(selected_offer),
    )


def _append_product_summary_approval_action(
    actions: list[CanonicalFamilyOfferPreparationAction],
    inventory_row: CanonicalFamilyOfferInventoryFamilyRow,
    ratification_row: CanonicalFamilyOfferRatificationFamilyRow,
    *,
    dependencies: list[str],
    selected_offer: CanonicalFamilyOfferSpecialOfferProjection | None = None,
) -> CanonicalFamilyOfferPreparationAction:
    return _append_action(
        actions,
        inventory_row,
        ratification_row,
        "APPROVE_PRODUCT_SUMMARY_AS_PRODUCT_DESCRIPTION",
        reason=(
            "approved short product summary must become canonical "
            "product_description before Stripe Price state is fixed"
        ),
        authority_owner="commerce_operator_content_approval",
        dependencies=dependencies,
        expected_result=(
            "special_offers.product_description contains approved short "
            "commerce summary"
        ),
        mutation_scope="app.special_offers.product_description+app.billing_logs",
        source_evidence=_product_summary_approval_source_evidence(selected_offer),
    )


def _append_product_summary_flow(
    actions: list[CanonicalFamilyOfferPreparationAction],
    inventory_row: CanonicalFamilyOfferInventoryFamilyRow,
    ratification_row: CanonicalFamilyOfferRatificationFamilyRow,
    *,
    dependencies: list[str],
    selected_offer: CanonicalFamilyOfferSpecialOfferProjection | None = None,
) -> list[str]:
    if not _product_summary_required(selected_offer):
        return list(dependencies)
    if _product_summary_generation_completed(
        inventory_row,
        selected_offer=selected_offer,
    ):
        approve_summary = _append_product_summary_approval_action(
            actions,
            inventory_row,
            ratification_row,
            dependencies=list(dependencies),
            selected_offer=selected_offer,
        )
        return [approve_summary.action_id]
    product_summary = _append_product_summary_generation_action(
        actions,
        inventory_row,
        ratification_row,
        dependencies=list(dependencies),
        selected_offer=selected_offer,
    )
    approve_summary = _append_product_summary_approval_action(
        actions,
        inventory_row,
        ratification_row,
        dependencies=[product_summary.action_id],
        selected_offer=selected_offer,
    )
    return [approve_summary.action_id]


def _append_description_current_binding_action(
    actions: list[CanonicalFamilyOfferPreparationAction],
    inventory_row: CanonicalFamilyOfferInventoryFamilyRow,
    ratification_row: CanonicalFamilyOfferRatificationFamilyRow,
    *,
    dependencies: list[str],
    selected_offer: CanonicalFamilyOfferSpecialOfferProjection | None = None,
) -> CanonicalFamilyOfferPreparationAction:
    return _append_action(
        actions,
        inventory_row,
        ratification_row,
        "APPROVE_PACKAGE_DESCRIPTION_GENERATION_CURRENT",
        reason=(
            "approved package-description generation must be bound current "
            "before short product summary generation can use it as reviewed "
            "narrative evidence"
        ),
        authority_owner="commerce_operator_content_approval",
        dependencies=dependencies,
        expected_result=(
            "current package-description binding points to approved generation"
        ),
        mutation_scope="app.special_offer_package_description_binding_events+app.billing_logs",
        source_evidence=_description_current_binding_source_evidence(selected_offer),
    )


def _key_art_generation_completed(
    inventory_row: CanonicalFamilyOfferInventoryFamilyRow,
    *,
    selected_offer: CanonicalFamilyOfferSpecialOfferProjection | None,
) -> bool:
    if selected_offer is None or not selected_offer.key_art_generation_complete:
        return False
    expected_action_id = _completed_key_art_generation_action_id(inventory_row)
    return (
        selected_offer.key_art_generation_id is not None
        and selected_offer.key_art_source_media_asset_id is not None
        and selected_offer.key_art_moderation_event_id is not None
        and selected_offer.key_art_moderation_status == "approved"
        and selected_offer.key_art_generation_audit_id is not None
        and selected_offer.key_art_generation_audit_action_id == expected_action_id
        and _is_sha256(selected_offer.key_art_generation_audit_plan_digest)
        and _is_sha256(
            selected_offer.key_art_generation_audit_idempotency_key_hash
        )
    )


def _completed_key_art_generation_action_id(
    inventory_row: CanonicalFamilyOfferInventoryFamilyRow,
) -> str:
    return f"{inventory_row.course_group_id}:01:generate_openai_image"


def _key_art_current_binding_completed(
    selected_offer: CanonicalFamilyOfferSpecialOfferProjection | None,
) -> bool:
    if selected_offer is None:
        return False
    return (
        selected_offer.key_art_current_generation_id is not None
        and selected_offer.key_art_generation_id is not None
        and selected_offer.key_art_current_generation_id
        == selected_offer.key_art_generation_id
        and selected_offer.key_art_current_source_media_asset_id is not None
        and selected_offer.key_art_current_source_media_asset_id
        == selected_offer.key_art_source_media_asset_id
        and selected_offer.key_art_current_binding_event_sequence is not None
        and selected_offer.key_art_current_moderation_status == "approved"
    )


def _key_art_composite_completed(
    selected_offer: CanonicalFamilyOfferSpecialOfferProjection | None,
) -> bool:
    if selected_offer is None:
        return False
    return (
        selected_offer.image_current
        and selected_offer.composite_output_id is not None
        and selected_offer.composite_media_asset_id is not None
        and selected_offer.composite_source_art_generation_id is not None
        and selected_offer.composite_source_art_generation_id
        == selected_offer.key_art_current_generation_id
        and selected_offer.composite_state_hash == selected_offer.state_hash
    )


def _description_generation_completed(
    inventory_row: CanonicalFamilyOfferInventoryFamilyRow,
    *,
    selected_offer: CanonicalFamilyOfferSpecialOfferProjection | None,
) -> bool:
    if selected_offer is None or not selected_offer.package_description_generation_complete:
        return False
    expected_action_id = _completed_description_generation_action_id(inventory_row)
    return (
        selected_offer.package_description_candidate_generation_id is not None
        and selected_offer.package_description_candidate_moderation_event_id is not None
        and selected_offer.package_description_candidate_moderation_status == "approved"
        and _is_sha256(selected_offer.package_description_candidate_generated_text_hash)
        and selected_offer.package_description_candidate_audit_id is not None
        and selected_offer.package_description_candidate_audit_action_id
        == expected_action_id
        and _is_sha256(selected_offer.package_description_candidate_audit_plan_digest)
        and _is_sha256(
            selected_offer.package_description_candidate_audit_idempotency_key_hash
        )
    )


def _completed_description_generation_action_id(
    inventory_row: CanonicalFamilyOfferInventoryFamilyRow,
) -> str:
    return f"{inventory_row.course_group_id}:01:generate_openai_description"


def _product_summary_generation_completed(
    inventory_row: CanonicalFamilyOfferInventoryFamilyRow,
    *,
    selected_offer: CanonicalFamilyOfferSpecialOfferProjection | None,
) -> bool:
    if selected_offer is None or not selected_offer.product_summary_generation_complete:
        return False
    expected_action_id = _completed_product_summary_generation_action_id(
        inventory_row
    )
    return (
        selected_offer.product_summary_generation_id is not None
        and _is_sha256(selected_offer.product_summary_generated_text_hash)
        and selected_offer.product_summary_generated_text_length is not None
        and 1 <= selected_offer.product_summary_generated_text_length <= 600
        and selected_offer.product_summary_audit_id is not None
        and selected_offer.product_summary_audit_action_id == expected_action_id
        and _is_sha256(selected_offer.product_summary_audit_plan_digest)
        and _is_sha256(selected_offer.product_summary_audit_idempotency_key_hash)
    )


def _completed_product_summary_generation_action_id(
    inventory_row: CanonicalFamilyOfferInventoryFamilyRow,
) -> str:
    return f"{inventory_row.course_group_id}:01:generate_openai_product_summary"


def _is_sha256(value: str | None) -> bool:
    if value is None or len(value) != 64:
        return False
    return all(char in "0123456789abcdef" for char in value.lower())


def _valid_currency(value: str | None) -> bool:
    normalized = str(value or "").strip().lower()
    return len(normalized) == 3 and normalized.isalpha()


def _description_current_binding_required(
    selected_offer: CanonicalFamilyOfferSpecialOfferProjection | None,
) -> bool:
    if selected_offer is None:
        return False
    return (
        selected_offer.package_description_generation_id is None
        and selected_offer.package_description_candidate_generation_id is not None
        and selected_offer.package_description_candidate_moderation_status
        == "approved"
        and bool(selected_offer.package_description_candidate_generated_text_hash)
    )


def _product_summary_required(
    selected_offer: CanonicalFamilyOfferSpecialOfferProjection | None,
) -> bool:
    if selected_offer is None:
        return False
    return (
        bool(selected_offer.package_description_generation_id)
        and bool(selected_offer.package_description_generated_text_hash)
        and not selected_offer.product_summary_product_field_current
    )


def _description_current_binding_source_evidence(
    selected_offer: CanonicalFamilyOfferSpecialOfferProjection | None,
) -> dict[str, Any]:
    if selected_offer is None:
        return {"source_authority": "future_package_description_generation"}
    return {
        "source_authority": "special_offer_package_description_generation",
        "package_description_candidate_generation_id": (
            str(selected_offer.package_description_candidate_generation_id)
            if selected_offer.package_description_candidate_generation_id is not None
            else None
        ),
        "package_description_candidate_moderation_event_id": (
            str(selected_offer.package_description_candidate_moderation_event_id)
            if selected_offer.package_description_candidate_moderation_event_id
            is not None
            else None
        ),
        "package_description_candidate_generated_text_hash": (
            selected_offer.package_description_candidate_generated_text_hash
        ),
        "package_description_candidate_moderation_status": (
            selected_offer.package_description_candidate_moderation_status
        ),
    }


def _product_summary_generation_source_evidence(
    selected_offer: CanonicalFamilyOfferSpecialOfferProjection | None,
) -> dict[str, Any]:
    if selected_offer is None:
        return {
            "source_authority": "future_current_package_description_binding",
            "product_summary_max_characters": 600,
            "long_package_narrative_is_source_evidence_only": True,
        }
    return {
        "source_authority": "special_offer_package_description_current_binding",
        "package_description_generation_id": (
            str(selected_offer.package_description_generation_id)
            if selected_offer.package_description_generation_id is not None
            else None
        ),
        "package_description_generated_text_hash": (
            selected_offer.package_description_generated_text_hash
        ),
        "product_description_hash": selected_offer.product_description_hash,
        "product_summary_generation_id": (
            str(selected_offer.product_summary_generation_id)
            if selected_offer.product_summary_generation_id is not None
            else None
        ),
        "product_summary_generated_text_hash": (
            selected_offer.product_summary_generated_text_hash
        ),
        "product_summary_generated_text_length": (
            selected_offer.product_summary_generated_text_length
        ),
        "product_summary_generation_complete": (
            selected_offer.product_summary_generation_complete
        ),
        "product_summary_max_characters": 600,
        "long_package_narrative_is_source_evidence_only": True,
    }


def _product_summary_approval_source_evidence(
    selected_offer: CanonicalFamilyOfferSpecialOfferProjection | None,
) -> dict[str, Any]:
    if selected_offer is None:
        return {
            "source_authority": "future_product_summary_generation",
            "product_summary_max_characters": 600,
            "updates_product_description": True,
        }
    return {
        "source_authority": "future_product_summary_generation",
        "special_offer_id": str(selected_offer.special_offer_id),
        "product_description_hash": selected_offer.product_description_hash,
        "package_description_generation_id": (
            str(selected_offer.package_description_generation_id)
            if selected_offer.package_description_generation_id is not None
            else None
        ),
        "package_description_generated_text_hash": (
            selected_offer.package_description_generated_text_hash
        ),
        "product_summary_generation_id": (
            str(selected_offer.product_summary_generation_id)
            if selected_offer.product_summary_generation_id is not None
            else None
        ),
        "product_summary_generated_text_hash": (
            selected_offer.product_summary_generated_text_hash
        ),
        "product_summary_generated_text_length": (
            selected_offer.product_summary_generated_text_length
        ),
        "product_summary_generation_complete": (
            selected_offer.product_summary_generation_complete
        ),
        "product_summary_max_characters": 600,
        "updates_product_description": True,
        "long_package_narrative_is_source_evidence_only": True,
    }


def _stripe_price_source_evidence(
    selected_offer: CanonicalFamilyOfferSpecialOfferProjection | None,
) -> dict[str, Any]:
    if selected_offer is None:
        return {"source_authority": "future_canonical_special_offer_state"}
    return {
        "source_authority": "special_offer_current_state",
        "special_offer_id": str(selected_offer.special_offer_id),
        "stripe_product_id": selected_offer.stripe_product_id,
        "price_amount_cents": selected_offer.price_amount_cents,
        "price_currency": selected_offer.price_currency,
        "state_hash": selected_offer.state_hash,
        "product_description_hash": selected_offer.product_description_hash,
        "product_summary_product_field_current": (
            selected_offer.product_summary_product_field_current
        ),
        "active_stripe_price_id": selected_offer.active_stripe_price_id,
        "provider_price_mapping_exists": (
            selected_offer.provider_price_mapping_exists
        ),
    }


def _description_generation_source_evidence(
    selected_offer: CanonicalFamilyOfferSpecialOfferProjection | None,
) -> dict[str, Any]:
    if selected_offer is None:
        return {"source_authority": "future_canonical_family_offer_candidate"}
    return {
        "source_authority": "canonical_family_offer_candidate",
        "special_offer_id": str(selected_offer.special_offer_id),
        "product_title": selected_offer.title,
        "product_tagline": selected_offer.product_tagline,
        "package_course_ids": [
            str(course_id) for course_id in selected_offer.package_course_ids
        ],
        "product_description_ready": selected_offer.product_description_ready,
        "package_description_generation_id": (
            str(selected_offer.package_description_generation_id)
            if selected_offer.package_description_generation_id is not None
            else None
        ),
        "package_description_product_field_current": (
            selected_offer.package_description_product_field_current
        ),
    }


def _image_generation_source_evidence(
    selected_offer: CanonicalFamilyOfferSpecialOfferProjection | None,
) -> dict[str, Any]:
    if selected_offer is None:
        return {"source_authority": "future_canonical_family_offer_candidate"}
    return {
        "source_authority": "canonical_family_offer_candidate",
        "special_offer_id": str(selected_offer.special_offer_id),
        "product_title": selected_offer.title,
        "product_tagline": selected_offer.product_tagline,
        "package_course_ids": [
            str(course_id) for course_id in selected_offer.package_course_ids
        ],
        "image_current": selected_offer.image_current,
        "readiness_status": selected_offer.readiness_status,
    }


def _key_art_current_binding_source_evidence(
    selected_offer: CanonicalFamilyOfferSpecialOfferProjection | None,
) -> dict[str, Any]:
    if selected_offer is None:
        return {"source_authority": "future_canonical_family_offer_candidate"}
    return {
        "source_authority": "canonical_family_offer_key_art_generation",
        "special_offer_id": str(selected_offer.special_offer_id),
        "key_art_generation_id": (
            str(selected_offer.key_art_generation_id)
            if selected_offer.key_art_generation_id is not None
            else None
        ),
        "key_art_source_media_asset_id": (
            str(selected_offer.key_art_source_media_asset_id)
            if selected_offer.key_art_source_media_asset_id is not None
            else None
        ),
        "key_art_moderation_event_id": (
            str(selected_offer.key_art_moderation_event_id)
            if selected_offer.key_art_moderation_event_id is not None
            else None
        ),
        "key_art_moderation_status": selected_offer.key_art_moderation_status,
        "key_art_generation_complete": selected_offer.key_art_generation_complete,
        "key_art_generation_audit_action_id": (
            selected_offer.key_art_generation_audit_action_id
        ),
        "image_current": selected_offer.image_current,
    }


def _key_art_composite_source_evidence(
    selected_offer: CanonicalFamilyOfferSpecialOfferProjection | None,
) -> dict[str, Any]:
    if selected_offer is None:
        return {"source_authority": "future_canonical_family_offer_candidate"}
    return {
        "source_authority": "canonical_family_offer_key_art_current_binding",
        "special_offer_id": str(selected_offer.special_offer_id),
        "state_hash": selected_offer.state_hash,
        "key_art_generation_id": (
            str(selected_offer.key_art_generation_id)
            if selected_offer.key_art_generation_id is not None
            else None
        ),
        "key_art_current_generation_id": (
            str(selected_offer.key_art_current_generation_id)
            if selected_offer.key_art_current_generation_id is not None
            else None
        ),
        "key_art_current_source_media_asset_id": (
            str(selected_offer.key_art_current_source_media_asset_id)
            if selected_offer.key_art_current_source_media_asset_id is not None
            else None
        ),
        "key_art_current_binding_event_sequence": (
            selected_offer.key_art_current_binding_event_sequence
        ),
        "composite_output_id": (
            str(selected_offer.composite_output_id)
            if selected_offer.composite_output_id is not None
            else None
        ),
        "composite_media_asset_id": (
            str(selected_offer.composite_media_asset_id)
            if selected_offer.composite_media_asset_id is not None
            else None
        ),
        "image_current": selected_offer.image_current,
    }


def _binding_action_type(
    inventory_row: CanonicalFamilyOfferInventoryFamilyRow,
    ratification_row: CanonicalFamilyOfferRatificationFamilyRow,
) -> CanonicalFamilyOfferPreparationActionType | None:
    selected_offer_id = (
        ""
        if ratification_row.canonical_recommendation.action == "clone_archived"
        else str(ratification_row.canonical_recommendation.special_offer_id or "")
    )
    bindings = inventory_row.binding_summary.bindings
    active_matching = [
        binding
        for binding in bindings
        if binding.binding_state == "active"
        and selected_offer_id
        and str(binding.special_offer_id) == selected_offer_id
    ]
    if active_matching:
        return None
    if bindings:
        return "UPDATE_BINDING"
    return "CREATE_BINDING"


def _append_action(
    actions: list[CanonicalFamilyOfferPreparationAction],
    inventory_row: CanonicalFamilyOfferInventoryFamilyRow,
    ratification_row: CanonicalFamilyOfferRatificationFamilyRow,
    action_type: CanonicalFamilyOfferPreparationActionType,
    *,
    reason: str,
    authority_owner: str,
    dependencies: list[str],
    expected_result: str,
    mutation_scope: str,
    source_archived_special_offer_id: UUID | None = None,
    teacher_id: UUID | None = None,
    package_course_ids: list[UUID] | None = None,
    package_course_titles: list[str] | None = None,
    intended_new_canonical_offer_title: str | None = None,
    source_evidence: dict[str, Any] | None = None,
    expected_new_special_offer_placeholder: str | None = None,
) -> CanonicalFamilyOfferPreparationAction:
    action = _new_action(
        inventory_row,
        ratification_row,
        action_type,
        sequence=len(actions) + 1,
        dependencies=dependencies,
        reason=reason,
        authority_owner=authority_owner,
        expected_result=expected_result,
        mutation_scope=mutation_scope,
        source_archived_special_offer_id=source_archived_special_offer_id,
        teacher_id=teacher_id,
        package_course_ids=package_course_ids,
        package_course_titles=package_course_titles,
        intended_new_canonical_offer_title=intended_new_canonical_offer_title,
        source_evidence=source_evidence,
        expected_new_special_offer_placeholder=expected_new_special_offer_placeholder,
    )
    actions.append(action)
    return action


def _new_action(
    inventory_row: CanonicalFamilyOfferInventoryFamilyRow,
    ratification_row: CanonicalFamilyOfferRatificationFamilyRow,
    action_type: CanonicalFamilyOfferPreparationActionType,
    *,
    sequence: int,
    dependencies: list[str],
    reason: str,
    authority_owner: str,
    expected_result: str,
    mutation_scope: str,
    source_archived_special_offer_id: UUID | None = None,
    teacher_id: UUID | None = None,
    package_course_ids: list[UUID] | None = None,
    package_course_titles: list[str] | None = None,
    intended_new_canonical_offer_title: str | None = None,
    source_evidence: dict[str, Any] | None = None,
    expected_new_special_offer_placeholder: str | None = None,
) -> CanonicalFamilyOfferPreparationAction:
    family_id = str(inventory_row.course_group_id)
    action_slug = action_type.lower()
    return CanonicalFamilyOfferPreparationAction(
        action_id=f"{family_id}:{sequence:02d}:{action_slug}",
        action_type=action_type,
        sequence=sequence,
        deterministic_target=_target(inventory_row, ratification_row, action_type),
        reason=reason,
        authority_owner=authority_owner,
        dependencies=dependencies,
        expected_result=expected_result,
        mutation_scope=mutation_scope,
        source_archived_special_offer_id=source_archived_special_offer_id,
        teacher_id=teacher_id,
        package_course_ids=package_course_ids or [],
        package_course_titles=package_course_titles or [],
        intended_new_canonical_offer_title=intended_new_canonical_offer_title,
        source_evidence=source_evidence or {},
        expected_new_special_offer_placeholder=expected_new_special_offer_placeholder,
    )


def _blocked_action(
    inventory_row: CanonicalFamilyOfferInventoryFamilyRow,
    ratification_row: CanonicalFamilyOfferRatificationFamilyRow,
) -> CanonicalFamilyOfferPreparationAction:
    return _new_action(
        inventory_row,
        ratification_row,
        "NONE",
        sequence=1,
        dependencies=[],
        reason="ratification is incomplete; operator decision is required",
        authority_owner="commerce_operator_ratification",
        expected_result="no commerce mutation can be planned until ratification completes",
        mutation_scope="none",
    )


def _target(
    inventory_row: CanonicalFamilyOfferInventoryFamilyRow,
    ratification_row: CanonicalFamilyOfferRatificationFamilyRow,
    action_type: CanonicalFamilyOfferPreparationActionType,
) -> CanonicalFamilyOfferPreparationTarget:
    is_clone_path = ratification_row.canonical_recommendation.action == "clone_archived"
    selected_id = (
        None
        if is_clone_path
        else ratification_row.canonical_recommendation.special_offer_id
    )
    title = ratification_row.canonical_recommendation.title
    if action_type == "CLONE_SPECIAL_OFFER":
        resource_type = "canonical_family_offer_clone"
    elif (
        action_type
        in {
            "CREATE_SPECIAL_OFFER",
            "GENERATE_OPENAI_IMAGE",
            "APPROVE_KEY_ART_GENERATION_CURRENT",
            "GENERATE_KEY_ART_COMPOSITE",
        }
        and selected_id is None
    ):
        resource_type = "canonical_family_offer"
    elif action_type in {
        "GENERATE_OPENAI_DESCRIPTION",
        "APPROVE_PACKAGE_DESCRIPTION_GENERATION_CURRENT",
        "GENERATE_OPENAI_PRODUCT_SUMMARY",
        "APPROVE_PRODUCT_SUMMARY_AS_PRODUCT_DESCRIPTION",
    } and selected_id is None:
        resource_type = "canonical_family_offer_description"
    elif action_type.startswith("CREATE_STRIPE") or action_type == "UPDATE_STRIPE_PRICE":
        resource_type = "stripe_commerce_asset"
    elif action_type in {"CREATE_BINDING", "UPDATE_BINDING"}:
        resource_type = "premium_offer_family_binding"
    elif action_type in {"NO_ACTION_REQUIRED", "NONE"}:
        resource_type = "operator_plan"
    else:
        resource_type = "special_offer"
    deterministic_id = (
        str(selected_id)
        if selected_id is not None
        else _clone_placeholder(inventory_row)
        if is_clone_path
        else f"course_group:{inventory_row.course_group_id}:canonical_family_offer"
    )
    return CanonicalFamilyOfferPreparationTarget(
        resource_type=resource_type,
        deterministic_id=deterministic_id,
        course_group_id=inventory_row.course_group_id,
        special_offer_id=selected_id,
        title=title,
    )


def _clone_placeholder(
    inventory_row: CanonicalFamilyOfferInventoryFamilyRow,
) -> str:
    return f"course_group:{inventory_row.course_group_id}:canonical_family_offer_clone"


def _clone_title(
    inventory_row: CanonicalFamilyOfferInventoryFamilyRow,
    candidate,
) -> str:
    title = candidate.title if candidate is not None else None
    return title or f"{inventory_row.family_name}: canonical family offer"


def _clone_package_course_ids(
    inventory_row: CanonicalFamilyOfferInventoryFamilyRow,
    candidate,
) -> list[UUID]:
    if candidate is not None and candidate.package_course_ids:
        return candidate.package_course_ids
    return [course.course_id for course in inventory_row.premium_purchase_courses]


def _clone_package_course_titles(
    inventory_row: CanonicalFamilyOfferInventoryFamilyRow,
    candidate,
) -> list[str]:
    if candidate is not None and candidate.package_course_titles:
        return candidate.package_course_titles
    return [course.title for course in inventory_row.premium_purchase_courses]


def _clone_source_evidence(
    candidate,
    selected_offer: CanonicalFamilyOfferSpecialOfferProjection | None,
) -> dict[str, Any]:
    return {
        "source_authority": "archived_special_offer",
        "source_lifecycle_status": candidate.lifecycle_status
        if candidate is not None
        else None,
        "source_strengths": candidate.strengths if candidate is not None else [],
        "source_blockers": candidate.blockers if candidate is not None else [],
        "source_readiness_status": selected_offer.readiness_status
        if selected_offer is not None
        else None,
        "copy_policy": {
            "copy_teacher": True,
            "copy_premium_package_composition": True,
            "copy_approved_product_title_if_present": True,
            "copy_approved_product_description_if_present": True,
            "copy_archived_lifecycle_state": False,
            "copy_sellable_state": False,
            "copy_prepared_state": False,
            "copy_stripe_product_id": False,
            "copy_active_stripe_price_id": False,
            "copy_bindings": False,
            "copy_checkout_readiness": False,
            "copy_runtime_activation": False,
        },
    }


def _plan(
    *,
    inventory_row: CanonicalFamilyOfferInventoryFamilyRow,
    ratification_row: CanonicalFamilyOfferRatificationFamilyRow,
    actions: list[CanonicalFamilyOfferPreparationAction],
    status: str,
    ratification_complete: bool,
    ready_for_runtime: bool,
    stop_reason: str | None,
) -> CanonicalFamilyOfferPreparationFamilyPlan:
    return CanonicalFamilyOfferPreparationFamilyPlan(
        course_group_id=inventory_row.course_group_id,
        family_name=inventory_row.family_name,
        teacher_id=inventory_row.teacher_id,
        intro_courses=inventory_row.intro_courses,
        premium_purchase_courses=inventory_row.premium_purchase_courses,
        inventory_status=inventory_row.inventory_status,
        ratification_classification=ratification_row.recommended_classification,
        ratification_complete=ratification_complete,
        canonical_offer=CanonicalFamilyOfferPreparationCanonicalOffer(
            action=ratification_row.canonical_recommendation.action,
            special_offer_id=ratification_row.canonical_recommendation.special_offer_id,
            title=ratification_row.canonical_recommendation.title,
            recommendation_basis=ratification_row.canonical_recommendation.recommendation_basis,
        ),
        plan_status=status,
        stop_reason=stop_reason,
        required_actions=actions,
        required_commerce_actions=_actions_by_type(actions, _COMMERCE_ACTIONS),
        required_stripe_actions=_actions_by_type(actions, _STRIPE_ACTIONS),
        required_content_actions=_actions_by_type(actions, _CONTENT_ACTIONS),
        required_binding_actions=_actions_by_type(actions, _BINDING_ACTIONS),
        dependency_graph=_dependency_graph(actions, status),
        ready_for_runtime=ready_for_runtime,
    )


def _actions_by_type(
    actions: list[CanonicalFamilyOfferPreparationAction],
    action_types: frozenset[str],
) -> list[CanonicalFamilyOfferPreparationAction]:
    return [action for action in actions if action.action_type in action_types]


def _dependency_graph(
    actions: list[CanonicalFamilyOfferPreparationAction],
    status: str,
) -> CanonicalFamilyOfferPreparationDependencyGraph:
    action_ids = [action.action_id for action in actions]
    edges = [
        CanonicalFamilyOfferPreparationDependencyEdge(
            from_action_id=dependency,
            to_action_id=action.action_id,
            reason="dependency must complete before this action",
        )
        for action in actions
        for dependency in action.dependencies
    ]
    terminal_dependencies = (
        []
        if status == "blocked_ratification_required"
        else [action.action_id for action in actions if _is_terminal(action, actions)]
    )
    return CanonicalFamilyOfferPreparationDependencyGraph(
        nodes=action_ids,
        edges=edges,
        ready_for_runtime_depends_on=terminal_dependencies,
        final_state=(
            "BLOCKED_RATIFICATION_REQUIRED"
            if status == "blocked_ratification_required"
            else "READY_FOR_RUNTIME"
        ),
    )


def _is_terminal(
    action: CanonicalFamilyOfferPreparationAction,
    actions: list[CanonicalFamilyOfferPreparationAction],
) -> bool:
    return not any(action.action_id in other.dependencies for other in actions)


def _selected_candidate(
    ratification_row: CanonicalFamilyOfferRatificationFamilyRow,
):
    selected_id = ratification_row.canonical_recommendation.special_offer_id
    if selected_id is None:
        return None
    return next(
        (
            candidate
            for candidate in ratification_row.existing_candidates
            if candidate.special_offer_id == selected_id
        ),
        None,
    )


def _selected_inventory_offer(
    inventory_row: CanonicalFamilyOfferInventoryFamilyRow,
    ratification_row: CanonicalFamilyOfferRatificationFamilyRow,
) -> CanonicalFamilyOfferSpecialOfferProjection | None:
    selected_id = ratification_row.canonical_recommendation.special_offer_id
    if selected_id is None:
        return None
    return next(
        (
            offer
            for offer in inventory_row.existing_special_offers
            if offer.special_offer_id == selected_id
        ),
        None,
    )


def compute_canonical_family_offer_preparation_plan_digest(
    plan: CanonicalFamilyOfferPreparationPlanProjection,
) -> str:
    payload = plan.model_dump(mode="json", exclude={"generated_at"})
    return _sha256_payload(payload)


async def execute_canonical_family_offer_preparation_plan(
    *,
    plan_digest: str,
    confirmation_phrase: str,
    action_ids: list[str],
    expected_action_count: int,
    expected_course_group_ids: list[str | UUID],
    operator_reason: str,
    operator_subject_id: str | UUID,
    context: CanonicalFamilyOfferPreparationExecutionContext | None = None,
    post_context: CanonicalFamilyOfferPreparationExecutionContext | None = None,
    repository: Any | None = None,
    stripe_product_provider: Any | None = None,
    stripe_price_provider: Any | None = None,
    key_art_provider: Any | None = None,
    key_art_moderation_service: Any | None = None,
    package_description_provider: Any | None = None,
    package_description_moderation_service: Any | None = None,
    product_summary_provider: Any | None = None,
    conn: Any | None = None,
) -> CanonicalFamilyOfferPreparationExecuteResponse:
    repo = repository or _SqlCanonicalFamilyOfferBindingExecutionRepository()
    product_provider = stripe_product_provider or _StripeProductProvider()
    price_provider = stripe_price_provider or _StripePriceProvider()
    if context is not None:
        return await _execute_preparation_plan_with_context(
            conn=conn,
            repository=repo,
            stripe_product_provider=product_provider,
            stripe_price_provider=price_provider,
            key_art_provider=key_art_provider,
            key_art_moderation_service=key_art_moderation_service,
            package_description_provider=package_description_provider,
            package_description_moderation_service=package_description_moderation_service,
            product_summary_provider=product_summary_provider,
            context=context,
            post_context=post_context,
            plan_digest=plan_digest,
            confirmation_phrase=confirmation_phrase,
            action_ids=action_ids,
            expected_action_count=expected_action_count,
            expected_course_group_ids=expected_course_group_ids,
            operator_reason=operator_reason,
            operator_subject_id=operator_subject_id,
        )

    if conn is not None:
        built_context = await _build_execution_context(conn=conn)
        return await _execute_preparation_plan_with_context(
            conn=conn,
            repository=repo,
            stripe_product_provider=product_provider,
            stripe_price_provider=price_provider,
            key_art_provider=key_art_provider,
            key_art_moderation_service=key_art_moderation_service,
            package_description_provider=package_description_provider,
            package_description_moderation_service=package_description_moderation_service,
            product_summary_provider=product_summary_provider,
            context=built_context,
            post_context=post_context,
            plan_digest=plan_digest,
            confirmation_phrase=confirmation_phrase,
            action_ids=action_ids,
            expected_action_count=expected_action_count,
            expected_course_group_ids=expected_course_group_ids,
            operator_reason=operator_reason,
            operator_subject_id=operator_subject_id,
        )

    if conn is None:
        key_art_composite_response = (
            await _try_execute_key_art_composite_transactionless(
                repository=repo,
                plan_digest=plan_digest,
                confirmation_phrase=confirmation_phrase,
                action_ids=action_ids,
                expected_action_count=expected_action_count,
                expected_course_group_ids=expected_course_group_ids,
                operator_reason=operator_reason,
                operator_subject_id=operator_subject_id,
            )
        )
        if key_art_composite_response is not None:
            return key_art_composite_response
        product_summary_response = (
            await _try_execute_product_summary_generation_transactionless(
                repository=repo,
                product_summary_provider=product_summary_provider,
                plan_digest=plan_digest,
                confirmation_phrase=confirmation_phrase,
                action_ids=action_ids,
                expected_action_count=expected_action_count,
                expected_course_group_ids=expected_course_group_ids,
                operator_reason=operator_reason,
                operator_subject_id=operator_subject_id,
            )
        )
        if product_summary_response is not None:
            return product_summary_response
        description_response = await _try_execute_description_generation_transactionless(
            repository=repo,
            package_description_provider=package_description_provider,
            package_description_moderation_service=package_description_moderation_service,
            plan_digest=plan_digest,
            confirmation_phrase=confirmation_phrase,
            action_ids=action_ids,
            expected_action_count=expected_action_count,
            expected_course_group_ids=expected_course_group_ids,
            operator_reason=operator_reason,
            operator_subject_id=operator_subject_id,
        )
        if description_response is not None:
            return description_response

    async with pool.connection() as active_conn:  # type: ignore[attr-defined]
        async with active_conn.transaction():
            built_context = await _build_execution_context(conn=active_conn)
            return await _execute_preparation_plan_with_context(
                conn=active_conn,
                repository=repo,
                stripe_product_provider=product_provider,
                stripe_price_provider=price_provider,
                key_art_provider=key_art_provider,
                key_art_moderation_service=key_art_moderation_service,
                package_description_provider=package_description_provider,
                package_description_moderation_service=package_description_moderation_service,
                product_summary_provider=product_summary_provider,
                context=built_context,
                post_context=post_context,
                plan_digest=plan_digest,
                confirmation_phrase=confirmation_phrase,
                action_ids=action_ids,
                expected_action_count=expected_action_count,
                expected_course_group_ids=expected_course_group_ids,
                operator_reason=operator_reason,
                operator_subject_id=operator_subject_id,
            )


async def _build_execution_context(
    *,
    conn: Any,
) -> CanonicalFamilyOfferPreparationExecutionContext:
    inventory = await inventory_service.build_canonical_family_offer_commerce_inventory(
        conn=conn,
    )
    ratification = (
        ratification_service.build_canonical_family_offer_ratification_from_inventory(
            inventory
        )
    )
    plan = build_canonical_family_offer_preparation_plan_from_inventory_and_ratification(
        inventory=inventory,
        ratification=ratification,
    )
    return CanonicalFamilyOfferPreparationExecutionContext(
        inventory=inventory,
        ratification=ratification,
        plan=plan,
    )


def _validate_preparation_execute_request(
    *,
    context: CanonicalFamilyOfferPreparationExecutionContext,
    plan_digest: str,
    confirmation_phrase: str,
    action_ids: list[str],
    expected_action_count: int,
    expected_course_group_ids: list[str | UUID],
    operator_subject_id: str | UUID,
) -> _ValidatedPreparationExecuteRequest:
    normalized_operator = _uuid_text(
        operator_subject_id,
        code="operator_subject_id_invalid",
    )
    normalized_digest = str(plan_digest or "").strip().lower()
    if len(normalized_digest) != 64:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "plan_digest_invalid",
            status_code=400,
        )

    current_digest = compute_canonical_family_offer_preparation_plan_digest(
        context.plan
    )
    if not hmac.compare_digest(normalized_digest, current_digest):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "plan_digest_mismatch",
            details={
                "submitted_digest": normalized_digest,
                "current_digest": current_digest,
            },
        )

    expected_phrase = f"{_CONFIRMATION_PREFIX}{current_digest}"
    if confirmation_phrase != expected_phrase:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "confirmation_phrase_mismatch",
            details={"expected_confirmation_phrase": expected_phrase},
        )
    if expected_action_count != len(action_ids):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "expected_action_count_mismatch",
            status_code=400,
        )

    prepared_actions = _prepare_requested_actions(
        context=context,
        action_ids=action_ids,
        expected_course_group_ids=expected_course_group_ids,
    )
    return _ValidatedPreparationExecuteRequest(
        normalized_operator=normalized_operator,
        current_digest=current_digest,
        prepared_actions=prepared_actions,
        action_kind=_execution_action_kind(prepared_actions),
    )


async def _try_execute_key_art_composite_transactionless(
    *,
    repository: Any,
    plan_digest: str,
    confirmation_phrase: str,
    action_ids: list[str],
    expected_action_count: int,
    expected_course_group_ids: list[str | UUID],
    operator_reason: str,
    operator_subject_id: str | UUID,
) -> CanonicalFamilyOfferPreparationExecuteResponse | None:
    if not hasattr(repository, "prepare_key_art_composite_generation_request"):
        return None
    if not hasattr(repository, "write_key_art_composite_audit"):
        return None

    async with pool.connection() as preflight_conn:  # type: ignore[attr-defined]
        async with preflight_conn.transaction():
            context = await _build_execution_context(conn=preflight_conn)
            validated = _validate_preparation_execute_request(
                context=context,
                plan_digest=plan_digest,
                confirmation_phrase=confirmation_phrase,
                action_ids=action_ids,
                expected_action_count=expected_action_count,
                expected_course_group_ids=expected_course_group_ids,
                operator_subject_id=operator_subject_id,
            )
            if validated.action_kind != "key_art_composite":
                return None
            before_snapshots = await repository.read_unrelated_table_snapshots(
                preflight_conn,
                table_names=_unrelated_snapshot_tables_for_actions(
                    validated.prepared_actions
                ),
            )
            composite_requests: list[dict[str, Any]] = []
            for prepared in validated.prepared_actions:
                if not isinstance(prepared, _PreparedKeyArtCompositeAction):
                    raise CanonicalFamilyOfferPreparationExecuteError(
                        "generate_key_art_composite_unexpected_action_type",
                        status_code=400,
                    )
                active_bindings = await repository.load_active_bindings_for_family(
                    preflight_conn,
                    course_group_id=str(prepared.inventory_family.course_group_id),
                )
                if _conflicting_active_bindings(
                    active_bindings,
                    special_offer_id=prepared.inventory_offer.special_offer_id,
                ):
                    raise CanonicalFamilyOfferPreparationExecuteError(
                        "generate_key_art_composite_active_binding_already_exists",
                        details={
                            "course_group_id": str(
                                prepared.inventory_family.course_group_id
                            ),
                            "active_binding_ids": [
                                str(row.get("binding_id") or row.get("id") or "")
                                for row in active_bindings
                            ],
                        },
                    )
                composite_payload = _key_art_composite_payload(
                    prepared,
                    plan_digest=validated.current_digest,
                    operator_subject_id=validated.normalized_operator,
                    operator_reason=operator_reason,
                )
                composite_requests.append(
                    await repository.prepare_key_art_composite_generation_request(
                        preflight_conn,
                        composite_payload=composite_payload,
                    )
                )

    composite_results: list[dict[str, Any]] = []
    for request in composite_requests:
        existing_composite = request.get("existing_composite")
        if existing_composite is not None:
            composite_results.append(dict(existing_composite))
            continue
        execution_payload = dict(request["execution_payload"])
        _LOG.info(
            "canonical_family_offer_generate_key_art_composite_start",
            extra={
                "action_id": execution_payload["source_evidence"]["action"][
                    "action_id"
                ],
                "special_offer_id": execution_payload["special_offer_id"],
                "plan_digest": execution_payload["source_evidence"]["plan_digest"],
                "source_art_generation_id": execution_payload["generation_id"],
                "state_hash": execution_payload["state_hash"],
                "idempotency_key_hash": execution_payload["idempotency_key_hash"],
            },
        )
        try:
            composite = await special_offer_hybrid_composite_service.create_special_offer_hybrid_composite(
                pool,
                special_offer_id=execution_payload["special_offer_id"],
                overwrite=True,
            )
        except SpecialOfferDomainError as exc:
            _LOG.warning(
                "canonical_family_offer_generate_key_art_composite_failed",
                extra={
                    "action_id": execution_payload["source_evidence"]["action"][
                        "action_id"
                    ],
                    "special_offer_id": execution_payload["special_offer_id"],
                    "plan_digest": execution_payload["source_evidence"][
                        "plan_digest"
                    ],
                    "source_art_generation_id": execution_payload["generation_id"],
                    "state_hash": execution_payload["state_hash"],
                    "idempotency_key_hash": execution_payload[
                        "idempotency_key_hash"
                    ],
                    "reason": exc.code,
                },
            )
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_key_art_composite_failed",
                status_code=exc.status_code,
                details={"reason": exc.code},
            ) from exc
        _LOG.info(
            "canonical_family_offer_generate_key_art_composite_success",
            extra={
                "action_id": execution_payload["source_evidence"]["action"][
                    "action_id"
                ],
                "special_offer_id": execution_payload["special_offer_id"],
                "plan_digest": execution_payload["source_evidence"]["plan_digest"],
                "source_art_generation_id": str(composite["source_art_generation_id"]),
                "output_id": str(composite["output_id"]),
                "media_asset_id": str(composite["media_asset_id"]),
                "state_hash": str(composite["state_hash"]),
                "idempotency_key_hash": execution_payload["idempotency_key_hash"],
            },
        )
        composite_results.append({**composite, "created": True})

    results: list[CanonicalFamilyOfferPreparationExecuteActionResult] = []
    async with pool.connection() as write_conn:  # type: ignore[attr-defined]
        async with write_conn.transaction():
            for request, composite_result in zip(
                composite_requests,
                composite_results,
                strict=True,
            ):
                composite_row = await repository.write_key_art_composite_audit(
                    write_conn,
                    composite_request=request,
                    composite_result=composite_result,
                )
                results.append(
                    _key_art_composite_action_result(
                        composite_payload=request["execution_payload"],
                        composite_row=composite_row,
                    )
                )

    async with pool.connection() as verify_conn:  # type: ignore[attr-defined]
        async with verify_conn.transaction():
            post_context = await _build_execution_context(conn=verify_conn)
            after_snapshots = await repository.read_unrelated_table_snapshots(
                verify_conn,
                table_names=_unrelated_snapshot_tables_for_actions(
                    validated.prepared_actions
                ),
            )

    post_verification = _post_verification(
        before_snapshots=before_snapshots,
        after_snapshots=after_snapshots,
        post_context=post_context,
        results=results,
    )
    if not _post_verification_passed(post_verification):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "post_verification_failed",
            details=post_verification.model_dump(mode="json"),
        )

    return CanonicalFamilyOfferPreparationExecuteResponse(
        plan_digest=validated.current_digest,
        operator_subject_id=UUID(validated.normalized_operator),
        executed_action_count=len(results),
        mutation_scope=(
            "app.special_offer_composite_image_outputs+"
            "app.special_offer_composite_image_sources+"
            "app.special_offer_composite_image_attempts+app.media_assets+"
            "app.billing_logs"
        ),
        action_results=results,
        post_verification=post_verification,
    )


async def _try_execute_description_generation_transactionless(
    *,
    repository: Any,
    package_description_provider: Any | None,
    package_description_moderation_service: Any | None,
    plan_digest: str,
    confirmation_phrase: str,
    action_ids: list[str],
    expected_action_count: int,
    expected_course_group_ids: list[str | UUID],
    operator_reason: str,
    operator_subject_id: str | UUID,
) -> CanonicalFamilyOfferPreparationExecuteResponse | None:
    if not hasattr(repository, "prepare_openai_description_generation_request"):
        return None
    if not hasattr(repository, "write_openai_description_generation"):
        return None

    async with pool.connection() as preflight_conn:  # type: ignore[attr-defined]
        async with preflight_conn.transaction():
            context = await _build_execution_context(conn=preflight_conn)
            validated = _validate_preparation_execute_request(
                context=context,
                plan_digest=plan_digest,
                confirmation_phrase=confirmation_phrase,
                action_ids=action_ids,
                expected_action_count=expected_action_count,
                expected_course_group_ids=expected_course_group_ids,
                operator_subject_id=operator_subject_id,
            )
            if validated.action_kind != "description_generation":
                return None
            before_snapshots = await repository.read_unrelated_table_snapshots(
                preflight_conn,
                table_names=_unrelated_snapshot_tables_for_actions(
                    validated.prepared_actions
                ),
            )
            provider_requests: list[_DescriptionGenerationProviderRequest] = []
            for prepared in validated.prepared_actions:
                if not isinstance(prepared, _PreparedDescriptionGenerationAction):
                    raise CanonicalFamilyOfferPreparationExecuteError(
                        "generate_description_unexpected_action_type",
                        status_code=400,
                    )
                active_bindings = await repository.load_active_bindings_for_family(
                    preflight_conn,
                    course_group_id=str(prepared.inventory_family.course_group_id),
                )
                if _conflicting_active_bindings(
                    active_bindings,
                    special_offer_id=prepared.inventory_offer.special_offer_id,
                ):
                    raise CanonicalFamilyOfferPreparationExecuteError(
                        "generate_description_active_binding_already_exists",
                        details={
                            "course_group_id": str(
                                prepared.inventory_family.course_group_id
                            ),
                            "active_binding_ids": [
                                str(row.get("binding_id") or row.get("id") or "")
                                for row in active_bindings
                            ],
                        },
                    )
                generation_payload = _description_generation_payload(
                    prepared,
                    plan_digest=validated.current_digest,
                    operator_subject_id=validated.normalized_operator,
                    operator_reason=operator_reason,
                )
                provider_requests.append(
                    await repository.prepare_openai_description_generation_request(
                        preflight_conn,
                        generation_payload=generation_payload,
                        package_description_provider=package_description_provider,
                        package_description_moderation_service=(
                            package_description_moderation_service
                        ),
                    )
                )

    provider_results: list[Any | None] = []
    for request in provider_requests:
        if request.existing_generation is not None:
            provider_results.append(None)
            continue
        provider_results.append(
            await _call_description_provider_outside_transaction(request)
        )

    results: list[CanonicalFamilyOfferPreparationExecuteActionResult] = []
    async with pool.connection() as write_conn:  # type: ignore[attr-defined]
        async with write_conn.transaction():
            for request, provider_result in zip(
                provider_requests, provider_results, strict=True
            ):
                _LOG.info(
                    "canonical_family_offer_generate_openai_description_db_write_start",
                    extra=_description_generation_log_extra(
                        request.execution_payload
                    ),
                )
                generation_row = await repository.write_openai_description_generation(
                    write_conn,
                    provider_request=request,
                    provider_result=provider_result,
                )
                _LOG.info(
                    "canonical_family_offer_generate_openai_description_db_write_complete",
                    extra={
                        **_description_generation_log_extra(
                            request.execution_payload
                        ),
                        "generation_id": str(generation_row["generation_id"]),
                        "result": (
                            "created"
                            if bool(generation_row.get("created"))
                            else "already_exists"
                        ),
                    },
                )
                results.append(
                    _description_generation_action_result(
                        generation_payload=request.execution_payload,
                        generation_row=generation_row,
                    )
                )

    async with pool.connection() as verify_conn:  # type: ignore[attr-defined]
        async with verify_conn.transaction():
            post_context = await _build_execution_context(conn=verify_conn)
            after_snapshots = await repository.read_unrelated_table_snapshots(
                verify_conn,
                table_names=_unrelated_snapshot_tables_for_actions(
                    validated.prepared_actions
                ),
            )

    post_verification = _post_verification(
        before_snapshots=before_snapshots,
        after_snapshots=after_snapshots,
        post_context=post_context,
        results=results,
    )
    if not _post_verification_passed(post_verification):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "post_verification_failed",
            details=post_verification.model_dump(mode="json"),
        )

    return CanonicalFamilyOfferPreparationExecuteResponse(
        plan_digest=validated.current_digest,
        operator_subject_id=UUID(validated.normalized_operator),
        executed_action_count=len(results),
        mutation_scope=(
            "app.special_offer_package_description_generations+"
            "app.special_offer_package_description_moderation_events+app.billing_logs"
        ),
        action_results=results,
        post_verification=post_verification,
    )


async def _try_execute_product_summary_generation_transactionless(
    *,
    repository: Any,
    product_summary_provider: Any | None,
    plan_digest: str,
    confirmation_phrase: str,
    action_ids: list[str],
    expected_action_count: int,
    expected_course_group_ids: list[str | UUID],
    operator_reason: str,
    operator_subject_id: str | UUID,
) -> CanonicalFamilyOfferPreparationExecuteResponse | None:
    if not hasattr(repository, "prepare_openai_product_summary_generation_request"):
        return None
    if not hasattr(repository, "write_openai_product_summary_generation"):
        return None

    async with pool.connection() as preflight_conn:  # type: ignore[attr-defined]
        async with preflight_conn.transaction():
            context = await _build_execution_context(conn=preflight_conn)
            validated = _validate_preparation_execute_request(
                context=context,
                plan_digest=plan_digest,
                confirmation_phrase=confirmation_phrase,
                action_ids=action_ids,
                expected_action_count=expected_action_count,
                expected_course_group_ids=expected_course_group_ids,
                operator_subject_id=operator_subject_id,
            )
            if validated.action_kind != "product_summary_generation":
                return None
            before_snapshots = await repository.read_unrelated_table_snapshots(
                preflight_conn,
                table_names=_unrelated_snapshot_tables_for_actions(
                    validated.prepared_actions
                ),
            )
            provider_requests: list[_ProductSummaryGenerationProviderRequest] = []
            for prepared in validated.prepared_actions:
                if not isinstance(
                    prepared,
                    _PreparedProductSummaryGenerationAction,
                ):
                    raise CanonicalFamilyOfferPreparationExecuteError(
                        "generate_product_summary_unexpected_action_type",
                        status_code=400,
                    )
                active_bindings = await repository.load_active_bindings_for_family(
                    preflight_conn,
                    course_group_id=str(prepared.inventory_family.course_group_id),
                )
                if _conflicting_active_bindings(
                    active_bindings,
                    special_offer_id=prepared.inventory_offer.special_offer_id,
                ):
                    raise CanonicalFamilyOfferPreparationExecuteError(
                        "generate_product_summary_active_binding_already_exists",
                        details={
                            "course_group_id": str(
                                prepared.inventory_family.course_group_id
                            ),
                            "active_binding_ids": [
                                str(row.get("binding_id") or row.get("id") or "")
                                for row in active_bindings
                            ],
                        },
                    )
                generation_payload = _product_summary_generation_payload(
                    prepared,
                    plan_digest=validated.current_digest,
                    operator_subject_id=validated.normalized_operator,
                    operator_reason=operator_reason,
                )
                provider_requests.append(
                    await repository.prepare_openai_product_summary_generation_request(
                        preflight_conn,
                        generation_payload=generation_payload,
                        product_summary_provider=product_summary_provider,
                    )
                )

    provider_results: list[Any | None] = []
    for request in provider_requests:
        if request.existing_summary is not None:
            provider_results.append(None)
            continue
        provider_results.append(
            await _call_product_summary_provider_outside_transaction(request)
        )

    results: list[CanonicalFamilyOfferPreparationExecuteActionResult] = []
    async with pool.connection() as write_conn:  # type: ignore[attr-defined]
        async with write_conn.transaction():
            for request, provider_result in zip(
                provider_requests,
                provider_results,
                strict=True,
            ):
                _LOG.info(
                    "canonical_family_offer_generate_openai_product_summary_db_write_start",
                    extra=_product_summary_generation_log_extra(
                        request.execution_payload
                    ),
                )
                generation_row = await repository.write_openai_product_summary_generation(
                    write_conn,
                    provider_request=request,
                    provider_result=provider_result,
                )
                _LOG.info(
                    "canonical_family_offer_generate_openai_product_summary_db_write_complete",
                    extra={
                        **_product_summary_generation_log_extra(
                            request.execution_payload
                        ),
                        "product_summary_generation_id": str(
                            generation_row["product_summary_generation_id"]
                        ),
                        "result": (
                            "created"
                            if bool(generation_row.get("created"))
                            else "already_exists"
                        ),
                    },
                )
                results.append(
                    _product_summary_generation_action_result(
                        generation_payload=request.execution_payload,
                        generation_row=generation_row,
                    )
                )

    async with pool.connection() as verify_conn:  # type: ignore[attr-defined]
        async with verify_conn.transaction():
            post_context = await _build_execution_context(conn=verify_conn)
            after_snapshots = await repository.read_unrelated_table_snapshots(
                verify_conn,
                table_names=_unrelated_snapshot_tables_for_actions(
                    validated.prepared_actions
                ),
            )

    post_verification = _post_verification(
        before_snapshots=before_snapshots,
        after_snapshots=after_snapshots,
        post_context=post_context,
        results=results,
    )
    if not _post_verification_passed(post_verification):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "post_verification_failed",
            details=post_verification.model_dump(mode="json"),
        )

    return CanonicalFamilyOfferPreparationExecuteResponse(
        plan_digest=validated.current_digest,
        operator_subject_id=UUID(validated.normalized_operator),
        executed_action_count=len(results),
        mutation_scope="openai.text_generation+app.billing_logs",
        action_results=results,
        post_verification=post_verification,
    )


async def _call_product_summary_provider_outside_transaction(
    request: _ProductSummaryGenerationProviderRequest,
) -> Any:
    extra = _product_summary_generation_log_extra(request.execution_payload)
    provider = request.provider
    timeout_seconds = _product_summary_provider_timeout_seconds(provider)
    started_at = time.perf_counter()
    _LOG.info(
        "canonical_family_offer_generate_openai_product_summary_provider_call_start",
        extra={**extra, "timeout_seconds": timeout_seconds},
    )
    try:
        result = await asyncio.wait_for(
            provider.generate(
                package_input=request.package_input,
                prompt_bundle=request.prompt_bundle,
            ),
            timeout=timeout_seconds,
        )
    except TimeoutError as exc:
        duration_ms = int((time.perf_counter() - started_at) * 1000)
        _LOG.warning(
            "canonical_family_offer_generate_openai_product_summary_provider_call_timeout",
            extra={**extra, "duration_ms": duration_ms},
        )
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_product_summary_provider_timeout",
            status_code=503,
            details={
                "action_id": extra["action_id"],
                "special_offer_id": extra["special_offer_id"],
                "provider": extra["provider"],
                "model": extra["model"],
                "idempotency_key_hash": extra["idempotency_key_hash"],
            },
        ) from exc
    except SpecialOfferDomainError as exc:
        duration_ms = int((time.perf_counter() - started_at) * 1000)
        _LOG.warning(
            "canonical_family_offer_generate_openai_product_summary_provider_call_failed",
            extra={
                **extra,
                "duration_ms": duration_ms,
                "provider_error": exc.args[0] if exc.args else str(exc),
            },
        )
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_product_summary_provider_failed",
            status_code=exc.status_code,
            details={
                "action_id": extra["action_id"],
                "special_offer_id": extra["special_offer_id"],
                "provider": extra["provider"],
                "model": extra["model"],
                "idempotency_key_hash": extra["idempotency_key_hash"],
                "provider_error": exc.args[0] if exc.args else str(exc),
            },
        ) from exc
    except Exception as exc:
        duration_ms = int((time.perf_counter() - started_at) * 1000)
        _LOG.exception(
            "canonical_family_offer_generate_openai_product_summary_provider_call_failed",
            extra={**extra, "duration_ms": duration_ms},
        )
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_product_summary_provider_failed",
            status_code=503,
            details={
                "action_id": extra["action_id"],
                "special_offer_id": extra["special_offer_id"],
                "provider": extra["provider"],
                "model": extra["model"],
                "idempotency_key_hash": extra["idempotency_key_hash"],
            },
        ) from exc

    duration_ms = int((time.perf_counter() - started_at) * 1000)
    _LOG.info(
        "canonical_family_offer_generate_openai_product_summary_provider_call_success",
        extra={**extra, "duration_ms": duration_ms},
    )
    return result


def _product_summary_provider_timeout_seconds(provider: Any) -> float:
    raw_timeout = getattr(provider, "_timeout_seconds", None)
    if raw_timeout is None:
        raw_timeout = getattr(
            product_summary_provider_service.settings,
            "special_offer_package_description_openai_timeout_seconds",
            60.0,
        )
    try:
        return max(float(raw_timeout), 1.0)
    except (TypeError, ValueError):
        return 60.0


def _product_summary_generation_log_extra(
    execution_payload: dict[str, Any],
) -> dict[str, Any]:
    source = dict(execution_payload.get("source_evidence") or {})
    action = dict(source.get("action") or {})
    material = dict(execution_payload.get("idempotency_material") or {})
    return {
        "action_id": str(action.get("action_id") or ""),
        "special_offer_id": str(execution_payload.get("special_offer_id") or ""),
        "plan_digest": str(source.get("plan_digest") or ""),
        "provider": str(material.get("provider") or ""),
        "model": str(material.get("model") or ""),
        "idempotency_key_hash": str(
            execution_payload.get("idempotency_key_hash") or ""
        ),
    }


async def _call_description_provider_outside_transaction(
    request: _DescriptionGenerationProviderRequest,
) -> Any:
    extra = _description_generation_log_extra(request.execution_payload)
    provider = request.provider
    timeout_seconds = _description_provider_timeout_seconds(provider)
    started_at = time.perf_counter()
    _LOG.info(
        "canonical_family_offer_generate_openai_description_provider_call_start",
        extra={**extra, "timeout_seconds": timeout_seconds},
    )
    try:
        result = await asyncio.wait_for(
            provider.generate(
                package_input=request.package_input,
                prompt_bundle=request.prompt_bundle,
            ),
            timeout=timeout_seconds,
        )
    except TimeoutError as exc:
        duration_ms = int((time.perf_counter() - started_at) * 1000)
        _LOG.warning(
            "canonical_family_offer_generate_openai_description_provider_call_timeout",
            extra={**extra, "duration_ms": duration_ms},
        )
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_description_provider_timeout",
            status_code=503,
            details={
                "action_id": extra["action_id"],
                "special_offer_id": extra["special_offer_id"],
                "provider": extra["provider"],
                "model": extra["model"],
                "idempotency_key_hash": extra["idempotency_key_hash"],
            },
        ) from exc
    except SpecialOfferDomainError as exc:
        duration_ms = int((time.perf_counter() - started_at) * 1000)
        _LOG.warning(
            "canonical_family_offer_generate_openai_description_provider_call_failed",
            extra={
                **extra,
                "duration_ms": duration_ms,
                "provider_error": exc.args[0] if exc.args else str(exc),
            },
        )
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_description_provider_failed",
            status_code=exc.status_code,
            details={
                "action_id": extra["action_id"],
                "special_offer_id": extra["special_offer_id"],
                "provider": extra["provider"],
                "model": extra["model"],
                "idempotency_key_hash": extra["idempotency_key_hash"],
                "provider_error": exc.args[0] if exc.args else str(exc),
            },
        ) from exc
    except Exception as exc:
        duration_ms = int((time.perf_counter() - started_at) * 1000)
        _LOG.exception(
            "canonical_family_offer_generate_openai_description_provider_call_failed",
            extra={**extra, "duration_ms": duration_ms},
        )
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_description_provider_failed",
            status_code=503,
            details={
                "action_id": extra["action_id"],
                "special_offer_id": extra["special_offer_id"],
                "provider": extra["provider"],
                "model": extra["model"],
                "idempotency_key_hash": extra["idempotency_key_hash"],
            },
        ) from exc

    duration_ms = int((time.perf_counter() - started_at) * 1000)
    _LOG.info(
        "canonical_family_offer_generate_openai_description_provider_call_success",
        extra={**extra, "duration_ms": duration_ms},
    )
    return result


def _description_provider_timeout_seconds(provider: Any) -> float:
    raw_timeout = getattr(provider, "_timeout_seconds", None)
    if raw_timeout is None:
        raw_timeout = getattr(
            description_provider_service.settings,
            "special_offer_package_description_openai_timeout_seconds",
            60.0,
        )
    try:
        return max(float(raw_timeout), 1.0)
    except (TypeError, ValueError):
        return 60.0


def _description_generation_log_extra(
    execution_payload: dict[str, Any],
) -> dict[str, Any]:
    source = dict(execution_payload.get("source_evidence") or {})
    action = dict(source.get("action") or {})
    material = dict(execution_payload.get("idempotency_material") or {})
    return {
        "action_id": str(action.get("action_id") or ""),
        "special_offer_id": str(execution_payload.get("special_offer_id") or ""),
        "plan_digest": str(source.get("plan_digest") or ""),
        "provider": str(material.get("provider") or ""),
        "model": str(material.get("model") or ""),
        "idempotency_key_hash": str(
            execution_payload.get("idempotency_key_hash") or ""
        ),
    }


def _description_generation_action_result(
    *,
    generation_payload: dict[str, Any],
    generation_row: dict[str, Any],
) -> CanonicalFamilyOfferPreparationExecuteActionResult:
    source = dict(generation_payload.get("source_evidence") or {})
    action = dict(source.get("action") or {})
    return CanonicalFamilyOfferPreparationExecuteActionResult(
        action_id=str(action.get("action_id") or ""),
        action_type="GENERATE_OPENAI_DESCRIPTION",
        course_group_id=UUID(str(generation_payload["course_group_id"])),
        special_offer_id=UUID(str(generation_payload["special_offer_id"])),
        package_id=UUID(str(generation_payload["special_offer_id"])),
        package_description_generation_id=UUID(str(generation_row["generation_id"])),
        package_description_moderation_event_id=UUID(
            str(generation_row["moderation_event_id"])
        ),
        package_description_generated_text_hash=str(
            generation_row["generated_text_hash"]
        ),
        package_description_input_hash=str(generation_row["input_hash"]),
        package_description_prompt_template_version=str(
            generation_row["prompt_template_version"]
        ),
        package_description_prompt_hash=str(generation_row["prompt_template_hash"]),
        package_description_provider=str(generation_row["provider_name"]),
        package_description_model=str(generation_row["provider_model"]),
        package_description_provider_generation_id=str(
            generation_row["provider_generation_id"]
        ),
        idempotency_key_hash=str(generation_row["idempotency_key_hash"]),
        result="created" if bool(generation_row.get("created")) else "already_exists",
    )


def _product_summary_generation_action_result(
    *,
    generation_payload: dict[str, Any],
    generation_row: dict[str, Any],
) -> CanonicalFamilyOfferPreparationExecuteActionResult:
    source = dict(generation_payload.get("source_evidence") or {})
    action = dict(source.get("action") or {})
    return CanonicalFamilyOfferPreparationExecuteActionResult(
        action_id=str(action.get("action_id") or ""),
        action_type="GENERATE_OPENAI_PRODUCT_SUMMARY",
        course_group_id=UUID(str(generation_payload["course_group_id"])),
        special_offer_id=UUID(str(generation_payload["special_offer_id"])),
        package_id=UUID(str(generation_payload["special_offer_id"])),
        product_summary_generation_id=UUID(
            str(generation_row["product_summary_generation_id"])
        ),
        product_summary_generated_text_hash=str(
            generation_row["generated_summary_hash"]
        ),
        product_summary_generated_text_length=int(
            generation_row["generated_summary_length"]
        ),
        product_summary_max_length=int(generation_row["max_length"]),
        product_summary_prompt_template_version=str(
            generation_row["prompt_template_version"]
        ),
        product_summary_prompt_hash=str(generation_row["prompt_hash"]),
        product_summary_input_hash=str(generation_row["input_hash"]),
        product_summary_provider=str(generation_row["provider"]),
        product_summary_model=str(generation_row["model"]),
        product_summary_provider_generation_id=str(
            generation_row["provider_generation_id"]
        ),
        source_package_description_generation_id=UUID(
            str(generation_row["source_package_description_generation_id"])
        ),
        source_package_description_generated_text_hash=str(
            generation_row["source_generated_text_hash"]
        ),
        idempotency_key_hash=str(generation_row["idempotency_key_hash"]),
        result="created" if bool(generation_row.get("created")) else "already_exists",
    )


def _product_summary_approval_action_result(
    *,
    approval_payload: dict[str, Any],
    approval_row: dict[str, Any],
) -> CanonicalFamilyOfferPreparationExecuteActionResult:
    source = dict(approval_payload.get("source_evidence") or {})
    action = dict(source.get("action") or {})
    return CanonicalFamilyOfferPreparationExecuteActionResult(
        action_id=str(action.get("action_id") or ""),
        action_type="APPROVE_PRODUCT_SUMMARY_AS_PRODUCT_DESCRIPTION",
        course_group_id=UUID(str(approval_payload["course_group_id"])),
        special_offer_id=UUID(str(approval_payload["special_offer_id"])),
        package_id=UUID(str(approval_payload["special_offer_id"])),
        product_summary_generation_id=UUID(
            str(approval_row["product_summary_generation_id"])
        ),
        product_summary_generated_text_hash=str(
            approval_row["product_summary_hash"]
        ),
        product_summary_generated_text_length=int(
            approval_row["product_summary_generated_text_length"]
        ),
        product_summary_max_length=int(approval_row["max_length"]),
        source_package_description_generation_id=UUID(
            str(approval_row["source_package_description_generation_id"])
        ),
        source_package_description_generated_text_hash=str(
            approval_row["source_generated_text_hash"]
        ),
        old_product_description_hash=approval_row.get(
            "previous_product_description_hash"
        ),
        new_product_description_hash=str(
            approval_row["new_product_description_hash"]
        ),
        old_state_hash=str(approval_row["previous_state_hash"]),
        new_state_hash=str(approval_row["new_state_hash"]),
        idempotency_key_hash=str(approval_row["idempotency_key_hash"]),
        result=(
            "updated"
            if bool(approval_row.get("updated"))
            else "already_current"
        ),
    )


async def _execute_preparation_plan_with_context(
    *,
    conn: Any | None,
    repository: Any,
    stripe_product_provider: Any,
    stripe_price_provider: Any,
    key_art_provider: Any | None,
    key_art_moderation_service: Any | None,
    package_description_provider: Any | None,
    package_description_moderation_service: Any | None,
    product_summary_provider: Any | None,
    context: CanonicalFamilyOfferPreparationExecutionContext,
    post_context: CanonicalFamilyOfferPreparationExecutionContext | None,
    plan_digest: str,
    confirmation_phrase: str,
    action_ids: list[str],
    expected_action_count: int,
    expected_course_group_ids: list[str | UUID],
    operator_reason: str,
    operator_subject_id: str | UUID,
) -> CanonicalFamilyOfferPreparationExecuteResponse:
    validated = _validate_preparation_execute_request(
        context=context,
        plan_digest=plan_digest,
        confirmation_phrase=confirmation_phrase,
        action_ids=action_ids,
        expected_action_count=expected_action_count,
        expected_course_group_ids=expected_course_group_ids,
        operator_subject_id=operator_subject_id,
    )
    normalized_operator = validated.normalized_operator
    current_digest = validated.current_digest
    prepared_actions = validated.prepared_actions
    action_kind = validated.action_kind
    before_snapshots = await repository.read_unrelated_table_snapshots(
        conn,
        table_names=_unrelated_snapshot_tables_for_actions(prepared_actions),
    )
    results: list[CanonicalFamilyOfferPreparationExecuteActionResult] = []
    for prepared in prepared_actions:
        if isinstance(prepared, _PreparedImageGenerationAction):
            active_bindings = await repository.load_active_bindings_for_family(
                conn,
                course_group_id=str(prepared.inventory_family.course_group_id),
            )
            if _conflicting_active_bindings(
                active_bindings,
                special_offer_id=prepared.inventory_offer.special_offer_id,
            ):
                raise CanonicalFamilyOfferPreparationExecuteError(
                    "generate_image_active_binding_already_exists",
                    details={
                        "course_group_id": str(
                            prepared.inventory_family.course_group_id
                        ),
                        "active_binding_ids": [
                            str(row.get("binding_id") or row.get("id") or "")
                            for row in active_bindings
                        ],
                    },
                )
            generation_payload = _image_generation_payload(
                prepared,
                plan_digest=current_digest,
                operator_subject_id=normalized_operator,
                operator_reason=operator_reason,
            )
            generation_row = await repository.generate_openai_image(
                conn,
                generation_payload=generation_payload,
                key_art_provider=key_art_provider,
                key_art_moderation_service=key_art_moderation_service,
            )
            results.append(
                CanonicalFamilyOfferPreparationExecuteActionResult(
                    action_id=prepared.action.action_id,
                    action_type=prepared.action.action_type,
                    course_group_id=prepared.inventory_family.course_group_id,
                    special_offer_id=prepared.inventory_offer.special_offer_id,
                    package_id=prepared.inventory_offer.special_offer_id,
                    key_art_generation_id=UUID(
                        str(generation_row["generation_id"])
                    ),
                    key_art_source_media_asset_id=UUID(
                        str(generation_row["source_media_asset_id"])
                    ),
                    key_art_moderation_event_id=UUID(
                        str(generation_row["moderation_event_id"])
                    ),
                    key_art_source_media_content_hash=str(
                        generation_row["source_media_content_hash"]
                    ),
                    key_art_input_hash=str(generation_row["source_art_input_hash"]),
                    key_art_prompt_template_version=str(
                        generation_row["prompt_template_version"]
                    ),
                    key_art_prompt_hash=str(
                        generation_row["prompt_template_hash"]
                    ),
                    key_art_provider=str(generation_row["provider_name"]),
                    key_art_model=str(generation_row["provider_model"]),
                    key_art_provider_generation_id=str(
                        generation_row["provider_generation_id"]
                    ),
                    idempotency_key_hash=str(
                        generation_row["idempotency_key_hash"]
                    ),
                    result=(
                        "created"
                        if bool(generation_row.get("created"))
                        else "already_exists"
                    ),
                )
            )
            continue
        if isinstance(prepared, _PreparedKeyArtCurrentBindingAction):
            active_bindings = await repository.load_active_bindings_for_family(
                conn,
                course_group_id=str(prepared.inventory_family.course_group_id),
            )
            if _conflicting_active_bindings(
                active_bindings,
                special_offer_id=prepared.inventory_offer.special_offer_id,
            ):
                raise CanonicalFamilyOfferPreparationExecuteError(
                    "approve_key_art_current_active_binding_already_exists",
                    details={
                        "course_group_id": str(
                            prepared.inventory_family.course_group_id
                        ),
                        "active_binding_ids": [
                            str(row.get("binding_id") or row.get("id") or "")
                            for row in active_bindings
                        ],
                    },
                )
            current_payload = _key_art_current_binding_payload(
                prepared,
                plan_digest=current_digest,
                operator_subject_id=normalized_operator,
                operator_reason=operator_reason,
            )
            current_row = await repository.approve_key_art_generation_current(
                conn,
                current_payload=current_payload,
            )
            results.append(
                CanonicalFamilyOfferPreparationExecuteActionResult(
                    action_id=prepared.action.action_id,
                    action_type=prepared.action.action_type,
                    course_group_id=prepared.inventory_family.course_group_id,
                    special_offer_id=prepared.inventory_offer.special_offer_id,
                    package_id=prepared.inventory_offer.special_offer_id,
                    key_art_generation_id=UUID(str(current_row["generation_id"])),
                    key_art_source_media_asset_id=UUID(
                        str(current_row["source_media_asset_id"])
                    ),
                    key_art_moderation_event_id=UUID(
                        str(current_row["moderation_event_id"])
                    ),
                    key_art_source_media_content_hash=str(
                        current_row["source_media_content_hash"]
                    ),
                    key_art_binding_event_id=UUID(
                        str(current_row["binding_event_id"])
                    ),
                    idempotency_key_hash=str(
                        current_row["idempotency_key_hash"]
                    ),
                    result=(
                        "created"
                        if bool(current_row.get("created"))
                        else "already_current"
                    ),
                )
            )
            continue
        if isinstance(prepared, _PreparedKeyArtCompositeAction):
            if isinstance(repository, _SqlCanonicalFamilyOfferBindingExecutionRepository):
                raise CanonicalFamilyOfferPreparationExecuteError(
                    "generate_key_art_composite_transactionless_execution_required",
                    status_code=500,
                )
            active_bindings = await repository.load_active_bindings_for_family(
                conn,
                course_group_id=str(prepared.inventory_family.course_group_id),
            )
            if _conflicting_active_bindings(
                active_bindings,
                special_offer_id=prepared.inventory_offer.special_offer_id,
            ):
                raise CanonicalFamilyOfferPreparationExecuteError(
                    "generate_key_art_composite_active_binding_already_exists",
                    details={
                        "course_group_id": str(
                            prepared.inventory_family.course_group_id
                        ),
                        "active_binding_ids": [
                            str(row.get("binding_id") or row.get("id") or "")
                            for row in active_bindings
                        ],
                    },
                )
            composite_payload = _key_art_composite_payload(
                prepared,
                plan_digest=current_digest,
                operator_subject_id=normalized_operator,
                operator_reason=operator_reason,
            )
            composite_row = await repository.generate_key_art_composite(
                conn,
                composite_payload=composite_payload,
            )
            results.append(
                _key_art_composite_action_result(
                    composite_payload=composite_payload,
                    composite_row=composite_row,
                )
            )
            continue
        if isinstance(prepared, _PreparedDescriptionGenerationAction):
            if isinstance(repository, _SqlCanonicalFamilyOfferBindingExecutionRepository):
                raise CanonicalFamilyOfferPreparationExecuteError(
                    "generate_description_transactionless_execution_required",
                    status_code=500,
                )
            active_bindings = await repository.load_active_bindings_for_family(
                conn,
                course_group_id=str(prepared.inventory_family.course_group_id),
            )
            if _conflicting_active_bindings(
                active_bindings,
                special_offer_id=prepared.inventory_offer.special_offer_id,
            ):
                raise CanonicalFamilyOfferPreparationExecuteError(
                    "generate_description_active_binding_already_exists",
                    details={
                        "course_group_id": str(
                            prepared.inventory_family.course_group_id
                        ),
                        "active_binding_ids": [
                            str(row.get("binding_id") or row.get("id") or "")
                            for row in active_bindings
                        ],
                    },
                )
            generation_payload = _description_generation_payload(
                prepared,
                plan_digest=current_digest,
                operator_subject_id=normalized_operator,
                operator_reason=operator_reason,
            )
            generation_row = await repository.generate_openai_description(
                conn,
                generation_payload=generation_payload,
                package_description_provider=package_description_provider,
                package_description_moderation_service=(
                    package_description_moderation_service
                ),
            )
            results.append(
                CanonicalFamilyOfferPreparationExecuteActionResult(
                    action_id=prepared.action.action_id,
                    action_type=prepared.action.action_type,
                    course_group_id=prepared.inventory_family.course_group_id,
                    special_offer_id=prepared.inventory_offer.special_offer_id,
                    package_id=prepared.inventory_offer.special_offer_id,
                    package_description_generation_id=UUID(
                        str(generation_row["generation_id"])
                    ),
                    package_description_moderation_event_id=UUID(
                        str(generation_row["moderation_event_id"])
                    ),
                    package_description_generated_text_hash=str(
                        generation_row["generated_text_hash"]
                    ),
                    package_description_input_hash=str(generation_row["input_hash"]),
                    package_description_prompt_template_version=str(
                        generation_row["prompt_template_version"]
                    ),
                    package_description_prompt_hash=str(
                        generation_row["prompt_template_hash"]
                    ),
                    package_description_provider=str(generation_row["provider_name"]),
                    package_description_model=str(generation_row["provider_model"]),
                    package_description_provider_generation_id=str(
                        generation_row["provider_generation_id"]
                    ),
                    idempotency_key_hash=str(
                        generation_row["idempotency_key_hash"]
                    ),
                    result=(
                        "created"
                        if bool(generation_row.get("created"))
                        else "already_exists"
                    ),
                )
            )
            continue
        if isinstance(prepared, _PreparedProductSummaryGenerationAction):
            if isinstance(repository, _SqlCanonicalFamilyOfferBindingExecutionRepository):
                raise CanonicalFamilyOfferPreparationExecuteError(
                    "generate_product_summary_transactionless_execution_required",
                    status_code=500,
                )
            active_bindings = await repository.load_active_bindings_for_family(
                conn,
                course_group_id=str(prepared.inventory_family.course_group_id),
            )
            if _conflicting_active_bindings(
                active_bindings,
                special_offer_id=prepared.inventory_offer.special_offer_id,
            ):
                raise CanonicalFamilyOfferPreparationExecuteError(
                    "generate_product_summary_active_binding_already_exists",
                    details={
                        "course_group_id": str(
                            prepared.inventory_family.course_group_id
                        ),
                        "active_binding_ids": [
                            str(row.get("binding_id") or row.get("id") or "")
                            for row in active_bindings
                        ],
                    },
                )
            generation_payload = _product_summary_generation_payload(
                prepared,
                plan_digest=current_digest,
                operator_subject_id=normalized_operator,
                operator_reason=operator_reason,
            )
            generation_row = await repository.generate_openai_product_summary(
                conn,
                generation_payload=generation_payload,
                product_summary_provider=product_summary_provider,
            )
            results.append(
                _product_summary_generation_action_result(
                    generation_payload=generation_payload,
                    generation_row=generation_row,
                )
            )
            continue
        if isinstance(prepared, _PreparedProductSummaryApprovalAction):
            active_bindings = await repository.load_active_bindings_for_family(
                conn,
                course_group_id=str(prepared.inventory_family.course_group_id),
            )
            if _conflicting_active_bindings(
                active_bindings,
                special_offer_id=prepared.inventory_offer.special_offer_id,
            ):
                raise CanonicalFamilyOfferPreparationExecuteError(
                    "approve_product_summary_active_binding_already_exists",
                    details={
                        "course_group_id": str(
                            prepared.inventory_family.course_group_id
                        ),
                        "active_binding_ids": [
                            str(row.get("binding_id") or row.get("id") or "")
                            for row in active_bindings
                        ],
                    },
                )
            approval_payload = _product_summary_approval_payload(
                prepared,
                plan_digest=current_digest,
                operator_subject_id=normalized_operator,
                operator_reason=operator_reason,
            )
            approval_row = await repository.approve_product_summary_as_product_description(
                conn,
                approval_payload=approval_payload,
            )
            results.append(
                _product_summary_approval_action_result(
                    approval_payload=approval_payload,
                    approval_row=approval_row,
                )
            )
            continue
        if isinstance(prepared, _PreparedCreateSpecialOfferAction):
            create_payload = _create_special_offer_payload(
                prepared,
                plan_digest=current_digest,
                operator_subject_id=normalized_operator,
                operator_reason=operator_reason,
            )
            create_row = await repository.create_intro_transition_offer(
                conn,
                create_payload=create_payload,
            )
            results.append(
                CanonicalFamilyOfferPreparationExecuteActionResult(
                    action_id=prepared.action.action_id,
                    action_type=prepared.action.action_type,
                    course_group_id=prepared.inventory_family.course_group_id,
                    special_offer_id=UUID(str(create_row["special_offer_id"])),
                    package_id=UUID(str(create_row["special_offer_id"])),
                    price_amount_cents=prepared.price_amount_cents,
                    price_currency=prepared.price_currency,
                    idempotency_key_hash=str(create_payload["idempotency_key_hash"]),
                    result=(
                        "created"
                        if bool(create_row.get("created"))
                        else "already_exists"
                    ),
                )
            )
            continue
        if isinstance(prepared, _PreparedCloneAction):
            clone_payload = _clone_payload(
                prepared,
                plan_digest=current_digest,
                operator_subject_id=normalized_operator,
                operator_reason=operator_reason,
            )
            clone_row = await repository.clone_special_offer(
                conn,
                clone_payload=clone_payload,
            )
            results.append(
                CanonicalFamilyOfferPreparationExecuteActionResult(
                    action_id=prepared.action.action_id,
                    action_type=prepared.action.action_type,
                    course_group_id=prepared.inventory_family.course_group_id,
                    special_offer_id=UUID(str(clone_row["cloned_special_offer_id"])),
                    source_archived_special_offer_id=prepared.source_offer.special_offer_id,
                    package_id=UUID(str(clone_row["cloned_special_offer_id"])),
                    idempotency_key_hash=str(clone_payload["idempotency_key_hash"]),
                    result=(
                        "created"
                        if bool(clone_row.get("created"))
                        else "already_exists"
                    ),
                )
            )
            continue
        if isinstance(prepared, _PreparedStripeProductAction):
            product_result = await stripe_product_provider.ensure_product(
                prepared,
                idempotency_key=_special_offer_product_idempotency_key(
                    str(prepared.inventory_offer.special_offer_id)
                ),
            )
            product_payload = _stripe_product_payload(
                prepared,
                stripe_product_id=product_result.stripe_product_id,
                plan_digest=current_digest,
                operator_subject_id=normalized_operator,
                operator_reason=operator_reason,
            )
            updated = await repository.set_special_offer_stripe_product_id(
                conn,
                product_payload=product_payload,
            )
            product_result_code = (
                "created"
                if product_result.result == "created"
                and bool(updated.get("updated"))
                else "already_current"
                if not bool(updated.get("updated"))
                else "already_exists"
            )
            await repository.insert_stripe_product_audit(
                conn,
                product_payload=product_payload,
                product_row=updated,
                result=product_result_code,
            )
            results.append(
                CanonicalFamilyOfferPreparationExecuteActionResult(
                    action_id=prepared.action.action_id,
                    action_type=prepared.action.action_type,
                    course_group_id=prepared.inventory_family.course_group_id,
                    special_offer_id=prepared.inventory_offer.special_offer_id,
                    package_id=prepared.inventory_offer.special_offer_id,
                    stripe_product_id=str(updated["stripe_product_id"]),
                    idempotency_key_hash=str(product_payload["idempotency_key_hash"]),
                    provider_idempotency_key_hash=str(
                        product_payload["provider_idempotency_key_hash"]
                    ),
                    result=product_result_code,
                )
            )
            continue
        if isinstance(prepared, _PreparedStripePriceAction):
            active_bindings = await repository.load_active_bindings_for_family(
                conn,
                course_group_id=str(prepared.inventory_family.course_group_id),
            )
            if active_bindings:
                raise CanonicalFamilyOfferPreparationExecuteError(
                    "create_stripe_price_active_binding_already_exists",
                    details={
                        "course_group_id": str(
                            prepared.inventory_family.course_group_id
                        ),
                        "active_binding_ids": [
                            str(row.get("binding_id") or row.get("id") or "")
                            for row in active_bindings
                        ],
                    },
                )
            price_payload = _stripe_price_payload(
                prepared,
                plan_digest=current_digest,
                operator_subject_id=normalized_operator,
                operator_reason=operator_reason,
            )
            price_row = await repository.create_stripe_price_mapping(
                conn,
                price_payload=price_payload,
                stripe_price_provider=stripe_price_provider,
            )
            results.append(
                CanonicalFamilyOfferPreparationExecuteActionResult(
                    action_id=prepared.action.action_id,
                    action_type=prepared.action.action_type,
                    course_group_id=prepared.inventory_family.course_group_id,
                    special_offer_id=prepared.inventory_offer.special_offer_id,
                    package_id=prepared.inventory_offer.special_offer_id,
                    stripe_product_id=str(price_row["stripe_product_id"]),
                    stripe_price_id=str(price_row["stripe_price_id"]),
                    price_amount_cents=int(price_row["price_amount_cents"]),
                    price_currency=str(price_row["price_currency"]),
                    state_hash=str(price_row["state_hash"]),
                    idempotency_key_hash=str(price_payload["idempotency_key_hash"]),
                    provider_idempotency_key_hash=str(
                        price_payload["provider_idempotency_key_hash"]
                    ),
                    result=(
                        "created"
                        if bool(price_row.get("created"))
                        else "already_exists"
                    ),
                )
            )
            continue
        if isinstance(prepared, _PreparedSpecialOfferAction):
            active_bindings = await repository.load_active_bindings_for_family(
                conn,
                course_group_id=str(prepared.inventory_family.course_group_id),
            )
            if _conflicting_active_bindings(
                active_bindings,
                special_offer_id=prepared.inventory_offer.special_offer_id,
            ):
                raise CanonicalFamilyOfferPreparationExecuteError(
                    "prepare_special_offer_active_binding_already_exists",
                    details={
                        "course_group_id": str(
                            prepared.inventory_family.course_group_id
                        ),
                        "active_binding_ids": [
                            str(row.get("binding_id") or row.get("id") or "")
                            for row in active_bindings
                        ],
                    },
                )
            prepare_payload = _prepare_special_offer_payload(
                prepared,
                plan_digest=current_digest,
                operator_subject_id=normalized_operator,
                operator_reason=operator_reason,
            )
            prepare_row = await repository.prepare_special_offer(
                conn,
                prepare_payload=prepare_payload,
            )
            results.append(
                _prepare_special_offer_action_result(
                    prepare_payload=prepare_payload,
                    prepare_row=prepare_row,
                )
            )
            continue
        if isinstance(prepared, _PreparedDescriptionCurrentBindingAction):
            active_bindings = await repository.load_active_bindings_for_family(
                conn,
                course_group_id=str(prepared.inventory_family.course_group_id),
            )
            if _conflicting_active_bindings(
                active_bindings,
                special_offer_id=prepared.inventory_offer.special_offer_id,
            ):
                raise CanonicalFamilyOfferPreparationExecuteError(
                    "approve_description_current_active_binding_already_exists",
                    details={
                        "course_group_id": str(
                            prepared.inventory_family.course_group_id
                        ),
                        "active_binding_ids": [
                            str(row.get("binding_id") or row.get("id") or "")
                            for row in active_bindings
                        ],
                    },
                )
            current_payload = _description_current_binding_payload(
                prepared,
                plan_digest=current_digest,
                operator_subject_id=normalized_operator,
                operator_reason=operator_reason,
            )
            current_row = await repository.approve_package_description_generation_current(
                conn,
                current_payload=current_payload,
            )
            results.append(
                CanonicalFamilyOfferPreparationExecuteActionResult(
                    action_id=prepared.action.action_id,
                    action_type=prepared.action.action_type,
                    course_group_id=prepared.inventory_family.course_group_id,
                    special_offer_id=prepared.inventory_offer.special_offer_id,
                    package_id=prepared.inventory_offer.special_offer_id,
                    package_description_generation_id=UUID(
                        str(current_row["generation_id"])
                    ),
                    package_description_binding_event_id=UUID(
                        str(current_row["binding_event_id"])
                    ),
                    package_description_moderation_event_id=UUID(
                        str(current_row["moderation_event_id"])
                    ),
                    package_description_generated_text_hash=str(
                        current_row["generated_text_hash"]
                    ),
                    idempotency_key_hash=str(
                        current_row["idempotency_key_hash"]
                    ),
                    result=(
                        "created"
                        if bool(current_row.get("created"))
                        else "already_current"
                    ),
                )
            )
            continue
        active_bindings = await repository.load_active_bindings_for_family(
            conn,
            course_group_id=str(prepared.inventory_family.course_group_id),
        )
        if active_bindings:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "active_binding_already_exists",
                details={
                    "course_group_id": str(prepared.inventory_family.course_group_id),
                    "active_binding_ids": [
                        str(row.get("binding_id") or row.get("id") or "")
                        for row in active_bindings
                    ],
                },
            )
        binding_payload = _binding_payload(
            prepared,
            plan_digest=current_digest,
            operator_subject_id=normalized_operator,
            operator_reason=operator_reason,
        )
        binding_row = await repository.insert_binding(
            conn,
            binding_payload=binding_payload,
        )
        await repository.insert_binding_event(
            conn,
            binding_row=binding_row,
            binding_payload=binding_payload,
        )
        results.append(
            CanonicalFamilyOfferPreparationExecuteActionResult(
                action_id=prepared.action.action_id,
                action_type=prepared.action.action_type,
                course_group_id=prepared.inventory_family.course_group_id,
                special_offer_id=prepared.inventory_offer.special_offer_id,
                package_id=prepared.inventory_offer.special_offer_id,
                binding_id=UUID(str(binding_row["binding_id"])),
                binding_state="active",
                rollout_state="dry_run",
                idempotency_key_hash=str(binding_payload["idempotency_key_hash"]),
                result=(
                    "created"
                    if bool(binding_row.get("created"))
                    else "already_exists"
                ),
            )
        )

    resolved_post_context = post_context
    if resolved_post_context is None:
        if conn is None:
            resolved_post_context = context
        else:
            resolved_post_context = await _build_execution_context(conn=conn)
    after_snapshots = await repository.read_unrelated_table_snapshots(
        conn,
        table_names=_unrelated_snapshot_tables_for_actions(prepared_actions),
    )
    post_verification = _post_verification(
        before_snapshots=before_snapshots,
        after_snapshots=after_snapshots,
        post_context=resolved_post_context,
        results=results,
    )
    if not _post_verification_passed(post_verification):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "post_verification_failed",
            details=post_verification.model_dump(mode="json"),
        )

    return CanonicalFamilyOfferPreparationExecuteResponse(
        plan_digest=current_digest,
        operator_subject_id=UUID(normalized_operator),
        executed_action_count=len(results),
        mutation_scope=(
            "stripe.products+app.special_offers.stripe_product_id+app.billing_logs"
            if action_kind == "stripe_product"
            else (
                "stripe.prices+app.special_offer_stripe_price_mappings+app.billing_logs"
                if action_kind == "stripe_price"
                else (
                    "app.special_offers.prepared_state_hash+"
                    "app.special_offers.prepared_at+"
                    "app.special_offers.active_stripe_price_id+"
                    "app.special_offers.sellable+app.billing_logs"
                    if action_kind == "prepare_special_offer"
                    else (
                        "app.special_offer_key_art_generations+app.media_assets+"
                        "app.special_offer_key_art_moderation_events+app.billing_logs"
                        if action_kind == "image_generation"
                        else (
                            "app.special_offer_key_art_binding_events+app.billing_logs"
                            if action_kind == "key_art_current_binding"
                            else (
                                "app.special_offer_composite_image_outputs+"
                                "app.special_offer_composite_image_sources+"
                                "app.special_offer_composite_image_attempts+app.media_assets+"
                                "app.billing_logs"
                                if action_kind == "key_art_composite"
                                else (
                                    "app.special_offer_package_description_generations+"
                                    "app.special_offer_package_description_moderation_events+"
                                    "app.billing_logs"
                                    if action_kind == "description_generation"
                                    else (
                                        "openai.text_generation+app.billing_logs"
                                        if action_kind == "product_summary_generation"
                                        else (
                                            "app.special_offers.product_description+app.billing_logs"
                                            if action_kind == "product_summary_approval"
                                            else (
                                                "app.special_offer_package_description_binding_events+app.billing_logs"
                                                if action_kind == "description_current_binding"
                                                else (
                                                    "app.special_offers+app.special_offer_courses+app.billing_logs"
                                                    if action_kind == "clone"
                                                    else (
                                                        "app.premium_offer_family_bindings+"
                                                        "app.premium_offer_family_binding_events"
                                                    )
                                                )
                                            )
                                        )
                                    )
                                )
                            )
                        )
                    )
                )
            )
        ),
        action_results=results,
        post_verification=post_verification,
    )


def _prepare_requested_actions(
    *,
    context: CanonicalFamilyOfferPreparationExecutionContext,
    action_ids: list[str],
    expected_course_group_ids: list[str | UUID],
) -> list[
    _PreparedBindingAction
    | _PreparedStripeProductAction
    | _PreparedStripePriceAction
    | _PreparedSpecialOfferAction
    | _PreparedCloneAction
    | _PreparedDescriptionGenerationAction
    | _PreparedProductSummaryGenerationAction
    | _PreparedProductSummaryApprovalAction
    | _PreparedDescriptionCurrentBindingAction
    | _PreparedKeyArtCurrentBindingAction
    | _PreparedKeyArtCompositeAction
    | _PreparedImageGenerationAction
]:
    normalized_action_ids = [str(action_id or "").strip() for action_id in action_ids]
    if any(not action_id for action_id in normalized_action_ids):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "action_id_invalid",
            status_code=400,
        )
    if len(set(normalized_action_ids)) != len(normalized_action_ids):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "duplicate_action_ids",
            status_code=400,
        )
    prepared = [
        _prepare_plan_action(context=context, action_id=action_id)
        for action_id in normalized_action_ids
    ]
    actual_groups = {str(item.inventory_family.course_group_id) for item in prepared}
    expected_groups = {
        _uuid_text(group_id, code="expected_course_group_id_invalid")
        for group_id in expected_course_group_ids
    }
    if actual_groups != expected_groups:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "expected_course_group_ids_mismatch",
            details={
                "expected_course_group_ids": sorted(expected_groups),
                "actual_course_group_ids": sorted(actual_groups),
            },
        )
    return prepared


def _execution_action_kind(
    prepared_actions: list[
        _PreparedBindingAction
        | _PreparedStripeProductAction
        | _PreparedStripePriceAction
        | _PreparedSpecialOfferAction
        | _PreparedCloneAction
        | _PreparedDescriptionGenerationAction
        | _PreparedProductSummaryGenerationAction
        | _PreparedProductSummaryApprovalAction
        | _PreparedDescriptionCurrentBindingAction
        | _PreparedKeyArtCurrentBindingAction
        | _PreparedKeyArtCompositeAction
        | _PreparedImageGenerationAction
    ],
) -> str:
    kinds = {
        "stripe_product"
        if isinstance(action, _PreparedStripeProductAction)
        else "stripe_price"
        if isinstance(action, _PreparedStripePriceAction)
        else "prepare_special_offer"
        if isinstance(action, _PreparedSpecialOfferAction)
        else "description_current_binding"
        if isinstance(action, _PreparedDescriptionCurrentBindingAction)
        else "description_generation"
        if isinstance(action, _PreparedDescriptionGenerationAction)
        else "product_summary_generation"
        if isinstance(action, _PreparedProductSummaryGenerationAction)
        else "product_summary_approval"
        if isinstance(action, _PreparedProductSummaryApprovalAction)
        else "image_generation"
        if isinstance(action, _PreparedImageGenerationAction)
        else "key_art_current_binding"
        if isinstance(action, _PreparedKeyArtCurrentBindingAction)
        else "key_art_composite"
        if isinstance(action, _PreparedKeyArtCompositeAction)
        else "clone"
        if isinstance(action, _PreparedCloneAction)
        else "binding"
        for action in prepared_actions
    }
    if len(kinds) != 1:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "mixed_action_types_not_supported",
            status_code=400,
        )
    return next(iter(kinds))


def _prepare_plan_action(
    *,
    context: CanonicalFamilyOfferPreparationExecutionContext,
    action_id: str,
) -> (
    _PreparedBindingAction
    | _PreparedStripeProductAction
    | _PreparedStripePriceAction
    | _PreparedSpecialOfferAction
    | _PreparedCloneAction
    | _PreparedDescriptionGenerationAction
    | _PreparedProductSummaryGenerationAction
    | _PreparedProductSummaryApprovalAction
    | _PreparedDescriptionCurrentBindingAction
    | _PreparedKeyArtCurrentBindingAction
    | _PreparedKeyArtCompositeAction
    | _PreparedImageGenerationAction
    | _PreparedCreateSpecialOfferAction
):
    family_plan, action = _find_plan_action(context.plan, action_id)
    if action.action_type == "CREATE_SPECIAL_OFFER":
        return _prepare_create_special_offer_action_from_plan(
            context=context,
            family_plan=family_plan,
            action=action,
            action_id=action_id,
        )
    if action.action_type == "CLONE_SPECIAL_OFFER":
        return _prepare_clone_action_from_plan(
            context=context,
            family_plan=family_plan,
            action=action,
            action_id=action_id,
        )
    if action.action_type == "CREATE_BINDING":
        return _prepare_binding_action_from_plan(
            context=context,
            family_plan=family_plan,
            action=action,
            action_id=action_id,
        )
    if action.action_type == "CREATE_STRIPE_PRODUCT":
        return _prepare_stripe_product_action_from_plan(
            context=context,
            family_plan=family_plan,
            action=action,
            action_id=action_id,
        )
    if action.action_type == "CREATE_STRIPE_PRICE":
        return _prepare_stripe_price_action_from_plan(
            context=context,
            family_plan=family_plan,
            action=action,
            action_id=action_id,
        )
    if action.action_type == "PREPARE_SPECIAL_OFFER":
        return _prepare_special_offer_action_from_plan(
            context=context,
            family_plan=family_plan,
            action=action,
            action_id=action_id,
        )
    if action.action_type == "APPROVE_PACKAGE_DESCRIPTION_GENERATION_CURRENT":
        return _prepare_description_current_binding_action_from_plan(
            context=context,
            family_plan=family_plan,
            action=action,
            action_id=action_id,
        )
    if action.action_type == "GENERATE_OPENAI_DESCRIPTION":
        return _prepare_description_generation_action_from_plan(
            context=context,
            family_plan=family_plan,
            action=action,
            action_id=action_id,
        )
    if action.action_type == "GENERATE_OPENAI_PRODUCT_SUMMARY":
        return _prepare_product_summary_generation_action_from_plan(
            context=context,
            family_plan=family_plan,
            action=action,
            action_id=action_id,
        )
    if action.action_type == "APPROVE_PRODUCT_SUMMARY_AS_PRODUCT_DESCRIPTION":
        return _prepare_product_summary_approval_action_from_plan(
            context=context,
            family_plan=family_plan,
            action=action,
            action_id=action_id,
        )
    if action.action_type == "GENERATE_OPENAI_IMAGE":
        return _prepare_image_generation_action_from_plan(
            context=context,
            family_plan=family_plan,
            action=action,
            action_id=action_id,
        )
    if action.action_type == "APPROVE_KEY_ART_GENERATION_CURRENT":
        return _prepare_key_art_current_binding_action_from_plan(
            context=context,
            family_plan=family_plan,
            action=action,
            action_id=action_id,
        )
    if action.action_type == "GENERATE_KEY_ART_COMPOSITE":
        return _prepare_key_art_composite_action_from_plan(
            context=context,
            family_plan=family_plan,
            action=action,
            action_id=action_id,
        )
    raise CanonicalFamilyOfferPreparationExecuteError(
        "unsupported_preparation_action",
        details={"action_id": action_id, "action_type": action.action_type},
    )


def _prepare_binding_action(
    *,
    context: CanonicalFamilyOfferPreparationExecutionContext,
    action_id: str,
) -> _PreparedBindingAction:
    family_plan, action = _find_plan_action(context.plan, action_id)
    return _prepare_binding_action_from_plan(
        context=context,
        family_plan=family_plan,
        action=action,
        action_id=action_id,
    )


def _prepare_binding_action_from_plan(
    *,
    context: CanonicalFamilyOfferPreparationExecutionContext,
    family_plan: CanonicalFamilyOfferPreparationFamilyPlan,
    action: CanonicalFamilyOfferPreparationAction,
    action_id: str,
) -> _PreparedBindingAction:
    if action.action_type != "CREATE_BINDING":
        raise CanonicalFamilyOfferPreparationExecuteError(
            "unsupported_preparation_action",
            details={"action_id": action_id, "action_type": action.action_type},
        )
    if action.dependencies:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "create_binding_dependencies_not_satisfied",
            details={"action_id": action_id, "dependencies": action.dependencies},
        )
    if action.deterministic_target.special_offer_id is None:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "create_binding_special_offer_id_missing",
            details={"action_id": action_id},
        )
    if family_plan.canonical_offer.action != "use_existing" and not (
        family_plan.canonical_offer.action == "create_new"
        and family_plan.canonical_offer.special_offer_id is not None
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "create_binding_requires_ready_existing_offer",
            details={
                "action_id": action_id,
                "canonical_action": family_plan.canonical_offer.action,
            },
        )

    inventory_family = _inventory_family(
        context.inventory,
        course_group_id=str(family_plan.course_group_id),
    )
    if inventory_family.binding_summary.active_binding_count != 0:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "active_binding_already_exists",
            details={"course_group_id": str(inventory_family.course_group_id)},
        )
    inventory_offer = _inventory_offer(
        inventory_family,
        special_offer_id=str(action.deterministic_target.special_offer_id),
    )
    _require_ready_family_offer(
        inventory_family=inventory_family,
        inventory_offer=inventory_offer,
        action_id=action_id,
    )
    return _PreparedBindingAction(
        action=action,
        family_plan=family_plan,
        inventory_family=inventory_family,
        inventory_offer=inventory_offer,
    )


def _prepare_image_generation_action_from_plan(
    *,
    context: CanonicalFamilyOfferPreparationExecutionContext,
    family_plan: CanonicalFamilyOfferPreparationFamilyPlan,
    action: CanonicalFamilyOfferPreparationAction,
    action_id: str,
) -> _PreparedImageGenerationAction:
    if action.action_type != "GENERATE_OPENAI_IMAGE":
        raise CanonicalFamilyOfferPreparationExecuteError(
            "unsupported_preparation_action",
            details={"action_id": action_id, "action_type": action.action_type},
        )
    if action.dependencies:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_image_dependencies_not_satisfied",
            details={"action_id": action_id, "dependencies": action.dependencies},
        )
    if action.deterministic_target.special_offer_id is None:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_image_special_offer_id_missing",
            details={"action_id": action_id},
        )
    # `create_new` is admitted once the created offer is concrete: the plan
    # only fills `canonical_offer.special_offer_id` for create_new when the
    # family's deterministic Intro Transition Offer exists in inventory, and
    # the target-identity check right below refuses everything else. Before
    # the offer exists the id is None, the check fails, and the action stays
    # exactly as unexecutable as it always was.
    if family_plan.canonical_offer.action not in {
        "use_existing",
        "use_clone_descendant",
        "create_new",
    } or (
        family_plan.canonical_offer.action == "create_new"
        and family_plan.canonical_offer.special_offer_id is None
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_image_requires_existing_offer",
            details={
                "action_id": action_id,
                "canonical_action": family_plan.canonical_offer.action,
            },
        )
    if family_plan.canonical_offer.special_offer_id != (
        action.deterministic_target.special_offer_id
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_image_target_mismatch",
            details={
                "action_id": action_id,
                "canonical_special_offer_id": str(
                    family_plan.canonical_offer.special_offer_id or ""
                ),
                "target_special_offer_id": str(
                    action.deterministic_target.special_offer_id
                ),
            },
        )

    inventory_family = _inventory_family(
        context.inventory,
        course_group_id=str(family_plan.course_group_id),
    )
    if _inventory_active_binding_conflicts(
        inventory_family,
        special_offer_id=action.deterministic_target.special_offer_id,
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_image_active_binding_already_exists",
            details={"course_group_id": str(inventory_family.course_group_id)},
        )
    inventory_offer = _inventory_offer(
        inventory_family,
        special_offer_id=str(action.deterministic_target.special_offer_id),
    )
    if family_plan.canonical_offer.action == "use_clone_descendant":
        _require_clone_descendant_image_target(
            inventory_family=inventory_family,
            inventory_offer=inventory_offer,
            family_plan=family_plan,
            action_id=action_id,
        )
    _require_image_generation_candidate(
        inventory_family=inventory_family,
        inventory_offer=inventory_offer,
        action_id=action_id,
    )
    return _PreparedImageGenerationAction(
        action=action,
        family_plan=family_plan,
        inventory_family=inventory_family,
        inventory_offer=inventory_offer,
    )


def _prepare_key_art_current_binding_action_from_plan(
    *,
    context: CanonicalFamilyOfferPreparationExecutionContext,
    family_plan: CanonicalFamilyOfferPreparationFamilyPlan,
    action: CanonicalFamilyOfferPreparationAction,
    action_id: str,
) -> _PreparedKeyArtCurrentBindingAction:
    if action.action_type != "APPROVE_KEY_ART_GENERATION_CURRENT":
        raise CanonicalFamilyOfferPreparationExecuteError(
            "unsupported_preparation_action",
            details={"action_id": action_id, "action_type": action.action_type},
        )
    if action.dependencies:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "approve_key_art_current_dependencies_not_satisfied",
            details={"action_id": action_id, "dependencies": action.dependencies},
        )
    inventory_family, inventory_offer = _key_art_readiness_target_from_action(
        context=context,
        family_plan=family_plan,
        action=action,
        action_id=action_id,
        error_prefix="approve_key_art_current",
    )
    _require_key_art_current_binding_candidate(
        inventory_family=inventory_family,
        inventory_offer=inventory_offer,
        action_id=action_id,
    )
    return _PreparedKeyArtCurrentBindingAction(
        action=action,
        family_plan=family_plan,
        inventory_family=inventory_family,
        inventory_offer=inventory_offer,
    )


def _prepare_key_art_composite_action_from_plan(
    *,
    context: CanonicalFamilyOfferPreparationExecutionContext,
    family_plan: CanonicalFamilyOfferPreparationFamilyPlan,
    action: CanonicalFamilyOfferPreparationAction,
    action_id: str,
) -> _PreparedKeyArtCompositeAction:
    if action.action_type != "GENERATE_KEY_ART_COMPOSITE":
        raise CanonicalFamilyOfferPreparationExecuteError(
            "unsupported_preparation_action",
            details={"action_id": action_id, "action_type": action.action_type},
        )
    if action.dependencies:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_key_art_composite_dependencies_not_satisfied",
            details={"action_id": action_id, "dependencies": action.dependencies},
        )
    inventory_family, inventory_offer = _key_art_readiness_target_from_action(
        context=context,
        family_plan=family_plan,
        action=action,
        action_id=action_id,
        error_prefix="generate_key_art_composite",
    )
    _require_key_art_composite_candidate(
        inventory_family=inventory_family,
        inventory_offer=inventory_offer,
        action_id=action_id,
    )
    return _PreparedKeyArtCompositeAction(
        action=action,
        family_plan=family_plan,
        inventory_family=inventory_family,
        inventory_offer=inventory_offer,
    )


def _key_art_readiness_target_from_action(
    *,
    context: CanonicalFamilyOfferPreparationExecutionContext,
    family_plan: CanonicalFamilyOfferPreparationFamilyPlan,
    action: CanonicalFamilyOfferPreparationAction,
    action_id: str,
    error_prefix: str,
) -> tuple[
    CanonicalFamilyOfferInventoryFamilyRow,
    CanonicalFamilyOfferSpecialOfferProjection,
]:
    if action.deterministic_target.special_offer_id is None:
        raise CanonicalFamilyOfferPreparationExecuteError(
            f"{error_prefix}_special_offer_id_missing",
            details={"action_id": action_id},
        )
    # `create_new` is admitted once the created offer is concrete: the plan
    # only fills `canonical_offer.special_offer_id` for create_new when the
    # family's deterministic Intro Transition Offer exists in inventory, and
    # the target-identity check right below refuses everything else. Before
    # the offer exists the id is None, the check fails, and the action stays
    # exactly as unexecutable as it always was.
    if family_plan.canonical_offer.action not in {
        "use_existing",
        "use_clone_descendant",
        "create_new",
    } or (
        family_plan.canonical_offer.action == "create_new"
        and family_plan.canonical_offer.special_offer_id is None
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            f"{error_prefix}_requires_existing_offer",
            details={
                "action_id": action_id,
                "canonical_action": family_plan.canonical_offer.action,
            },
        )
    if family_plan.canonical_offer.special_offer_id != (
        action.deterministic_target.special_offer_id
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            f"{error_prefix}_target_mismatch",
            details={
                "action_id": action_id,
                "canonical_special_offer_id": str(
                    family_plan.canonical_offer.special_offer_id or ""
                ),
                "target_special_offer_id": str(
                    action.deterministic_target.special_offer_id
                ),
            },
        )
    inventory_family = _inventory_family(
        context.inventory,
        course_group_id=str(family_plan.course_group_id),
    )
    if _inventory_active_binding_conflicts(
        inventory_family,
        special_offer_id=action.deterministic_target.special_offer_id,
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            f"{error_prefix}_active_binding_already_exists",
            details={"course_group_id": str(inventory_family.course_group_id)},
        )
    inventory_offer = _inventory_offer(
        inventory_family,
        special_offer_id=str(action.deterministic_target.special_offer_id),
    )
    if family_plan.canonical_offer.action == "use_clone_descendant":
        try:
            _require_clone_descendant_image_target(
                inventory_family=inventory_family,
                inventory_offer=inventory_offer,
                family_plan=family_plan,
                action_id=action_id,
            )
        except CanonicalFamilyOfferPreparationExecuteError as exc:
            mapped_code = str(exc.code).replace("generate_image_", f"{error_prefix}_", 1)
            raise CanonicalFamilyOfferPreparationExecuteError(
                mapped_code,
                status_code=exc.status_code,
                details=exc.details,
            ) from exc
    return inventory_family, inventory_offer


def _prepare_description_generation_action_from_plan(
    *,
    context: CanonicalFamilyOfferPreparationExecutionContext,
    family_plan: CanonicalFamilyOfferPreparationFamilyPlan,
    action: CanonicalFamilyOfferPreparationAction,
    action_id: str,
) -> _PreparedDescriptionGenerationAction:
    if action.action_type != "GENERATE_OPENAI_DESCRIPTION":
        raise CanonicalFamilyOfferPreparationExecuteError(
            "unsupported_preparation_action",
            details={"action_id": action_id, "action_type": action.action_type},
        )
    if action.dependencies:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_description_dependencies_not_satisfied",
            details={"action_id": action_id, "dependencies": action.dependencies},
        )
    if action.deterministic_target.special_offer_id is None:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_description_special_offer_id_missing",
            details={"action_id": action_id},
        )
    # `create_new` is admitted once the created offer is concrete: the plan
    # only fills `canonical_offer.special_offer_id` for create_new when the
    # family's deterministic Intro Transition Offer exists in inventory, and
    # the target-identity check right below refuses everything else. Before
    # the offer exists the id is None, the check fails, and the action stays
    # exactly as unexecutable as it always was.
    if family_plan.canonical_offer.action not in {
        "use_existing",
        "use_clone_descendant",
        "create_new",
    } or (
        family_plan.canonical_offer.action == "create_new"
        and family_plan.canonical_offer.special_offer_id is None
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_description_requires_existing_offer",
            details={
                "action_id": action_id,
                "canonical_action": family_plan.canonical_offer.action,
            },
        )
    if family_plan.canonical_offer.special_offer_id != (
        action.deterministic_target.special_offer_id
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_description_target_mismatch",
            details={
                "action_id": action_id,
                "canonical_special_offer_id": str(
                    family_plan.canonical_offer.special_offer_id or ""
                ),
                "target_special_offer_id": str(
                    action.deterministic_target.special_offer_id
                ),
            },
        )

    inventory_family = _inventory_family(
        context.inventory,
        course_group_id=str(family_plan.course_group_id),
    )
    if _inventory_active_binding_conflicts(
        inventory_family,
        special_offer_id=action.deterministic_target.special_offer_id,
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_description_active_binding_already_exists",
            details={"course_group_id": str(inventory_family.course_group_id)},
        )
    inventory_offer = _inventory_offer(
        inventory_family,
        special_offer_id=str(action.deterministic_target.special_offer_id),
    )
    if family_plan.canonical_offer.action == "use_clone_descendant":
        _require_clone_descendant_description_target(
            inventory_family=inventory_family,
            inventory_offer=inventory_offer,
            family_plan=family_plan,
            action_id=action_id,
        )
    _require_description_generation_candidate(
        inventory_family=inventory_family,
        inventory_offer=inventory_offer,
        action_id=action_id,
    )
    return _PreparedDescriptionGenerationAction(
        action=action,
        family_plan=family_plan,
        inventory_family=inventory_family,
        inventory_offer=inventory_offer,
    )


def _prepare_product_summary_generation_action_from_plan(
    *,
    context: CanonicalFamilyOfferPreparationExecutionContext,
    family_plan: CanonicalFamilyOfferPreparationFamilyPlan,
    action: CanonicalFamilyOfferPreparationAction,
    action_id: str,
) -> _PreparedProductSummaryGenerationAction:
    if action.action_type != "GENERATE_OPENAI_PRODUCT_SUMMARY":
        raise CanonicalFamilyOfferPreparationExecuteError(
            "unsupported_preparation_action",
            details={"action_id": action_id, "action_type": action.action_type},
        )
    if action.dependencies:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_product_summary_dependencies_not_satisfied",
            details={"action_id": action_id, "dependencies": action.dependencies},
        )
    if action.deterministic_target.special_offer_id is None:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_product_summary_special_offer_id_missing",
            details={"action_id": action_id},
        )
    # `create_new` is admitted once the created offer is concrete: the plan
    # only fills `canonical_offer.special_offer_id` for create_new when the
    # family's deterministic Intro Transition Offer exists in inventory, and
    # the target-identity check right below refuses everything else. Before
    # the offer exists the id is None, the check fails, and the action stays
    # exactly as unexecutable as it always was.
    if family_plan.canonical_offer.action not in {
        "use_existing",
        "use_clone_descendant",
        "create_new",
    } or (
        family_plan.canonical_offer.action == "create_new"
        and family_plan.canonical_offer.special_offer_id is None
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_product_summary_requires_existing_offer",
            details={
                "action_id": action_id,
                "canonical_action": family_plan.canonical_offer.action,
            },
        )
    if family_plan.canonical_offer.special_offer_id != (
        action.deterministic_target.special_offer_id
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_product_summary_target_mismatch",
            details={
                "action_id": action_id,
                "canonical_special_offer_id": str(
                    family_plan.canonical_offer.special_offer_id or ""
                ),
                "target_special_offer_id": str(
                    action.deterministic_target.special_offer_id
                ),
            },
        )
    inventory_family = _inventory_family(
        context.inventory,
        course_group_id=str(family_plan.course_group_id),
    )
    if _inventory_active_binding_conflicts(
        inventory_family,
        special_offer_id=action.deterministic_target.special_offer_id,
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_product_summary_active_binding_already_exists",
            details={"course_group_id": str(inventory_family.course_group_id)},
        )
    inventory_offer = _inventory_offer(
        inventory_family,
        special_offer_id=str(action.deterministic_target.special_offer_id),
    )
    if family_plan.canonical_offer.action == "use_clone_descendant":
        _require_clone_descendant_description_target(
            inventory_family=inventory_family,
            inventory_offer=inventory_offer,
            family_plan=family_plan,
            action_id=action_id,
        )
    _require_product_summary_generation_candidate(
        inventory_family=inventory_family,
        inventory_offer=inventory_offer,
        action_id=action_id,
        admit_runtime_state=_platform_offer_repair_admits_runtime_state(
            family_plan, inventory_offer
        ),
    )
    return _PreparedProductSummaryGenerationAction(
        action=action,
        family_plan=family_plan,
        inventory_family=inventory_family,
        inventory_offer=inventory_offer,
    )


def _prepare_product_summary_approval_action_from_plan(
    *,
    context: CanonicalFamilyOfferPreparationExecutionContext,
    family_plan: CanonicalFamilyOfferPreparationFamilyPlan,
    action: CanonicalFamilyOfferPreparationAction,
    action_id: str,
) -> _PreparedProductSummaryApprovalAction:
    if action.action_type != "APPROVE_PRODUCT_SUMMARY_AS_PRODUCT_DESCRIPTION":
        raise CanonicalFamilyOfferPreparationExecuteError(
            "unsupported_preparation_action",
            details={"action_id": action_id, "action_type": action.action_type},
        )
    if action.dependencies:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "approve_product_summary_dependencies_not_satisfied",
            details={"action_id": action_id, "dependencies": action.dependencies},
        )
    if action.deterministic_target.special_offer_id is None:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "approve_product_summary_special_offer_id_missing",
            details={"action_id": action_id},
        )
    # `create_new` is admitted once the created offer is concrete: the plan
    # only fills `canonical_offer.special_offer_id` for create_new when the
    # family's deterministic Intro Transition Offer exists in inventory, and
    # the target-identity check right below refuses everything else. Before
    # the offer exists the id is None, the check fails, and the action stays
    # exactly as unexecutable as it always was.
    if family_plan.canonical_offer.action not in {
        "use_existing",
        "use_clone_descendant",
        "create_new",
    } or (
        family_plan.canonical_offer.action == "create_new"
        and family_plan.canonical_offer.special_offer_id is None
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "approve_product_summary_requires_existing_offer",
            details={
                "action_id": action_id,
                "canonical_action": family_plan.canonical_offer.action,
            },
        )
    if family_plan.canonical_offer.special_offer_id != (
        action.deterministic_target.special_offer_id
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "approve_product_summary_target_mismatch",
            details={
                "action_id": action_id,
                "canonical_special_offer_id": str(
                    family_plan.canonical_offer.special_offer_id or ""
                ),
                "target_special_offer_id": str(
                    action.deterministic_target.special_offer_id
                ),
            },
        )
    inventory_family = _inventory_family(
        context.inventory,
        course_group_id=str(family_plan.course_group_id),
    )
    if _inventory_active_binding_conflicts(
        inventory_family,
        special_offer_id=action.deterministic_target.special_offer_id,
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "approve_product_summary_active_binding_already_exists",
            details={"course_group_id": str(inventory_family.course_group_id)},
        )
    inventory_offer = _inventory_offer(
        inventory_family,
        special_offer_id=str(action.deterministic_target.special_offer_id),
    )
    if family_plan.canonical_offer.action == "use_clone_descendant":
        _require_clone_descendant_description_target(
            inventory_family=inventory_family,
            inventory_offer=inventory_offer,
            family_plan=family_plan,
            action_id=action_id,
        )
    _require_product_summary_approval_candidate(
        inventory_family=inventory_family,
        inventory_offer=inventory_offer,
        action_id=action_id,
        admit_runtime_state=_platform_offer_repair_admits_runtime_state(
            family_plan, inventory_offer
        ),
    )
    return _PreparedProductSummaryApprovalAction(
        action=action,
        family_plan=family_plan,
        inventory_family=inventory_family,
        inventory_offer=inventory_offer,
    )


def _prepare_description_current_binding_action_from_plan(
    *,
    context: CanonicalFamilyOfferPreparationExecutionContext,
    family_plan: CanonicalFamilyOfferPreparationFamilyPlan,
    action: CanonicalFamilyOfferPreparationAction,
    action_id: str,
) -> _PreparedDescriptionCurrentBindingAction:
    if action.action_type != "APPROVE_PACKAGE_DESCRIPTION_GENERATION_CURRENT":
        raise CanonicalFamilyOfferPreparationExecuteError(
            "unsupported_preparation_action",
            details={"action_id": action_id, "action_type": action.action_type},
        )
    if action.dependencies:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "approve_description_current_dependencies_not_satisfied",
            details={"action_id": action_id, "dependencies": action.dependencies},
        )
    if action.deterministic_target.special_offer_id is None:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "approve_description_current_special_offer_id_missing",
            details={"action_id": action_id},
        )
    # `create_new` is admitted once the created offer is concrete: the plan
    # only fills `canonical_offer.special_offer_id` for create_new when the
    # family's deterministic Intro Transition Offer exists in inventory, and
    # the target-identity check right below refuses everything else. Before
    # the offer exists the id is None, the check fails, and the action stays
    # exactly as unexecutable as it always was.
    if family_plan.canonical_offer.action not in {
        "use_existing",
        "use_clone_descendant",
        "create_new",
    } or (
        family_plan.canonical_offer.action == "create_new"
        and family_plan.canonical_offer.special_offer_id is None
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "approve_description_current_requires_existing_offer",
            details={
                "action_id": action_id,
                "canonical_action": family_plan.canonical_offer.action,
            },
        )
    if family_plan.canonical_offer.special_offer_id != (
        action.deterministic_target.special_offer_id
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "approve_description_current_target_mismatch",
            details={
                "action_id": action_id,
                "canonical_special_offer_id": str(
                    family_plan.canonical_offer.special_offer_id or ""
                ),
                "target_special_offer_id": str(
                    action.deterministic_target.special_offer_id
                ),
            },
        )

    inventory_family = _inventory_family(
        context.inventory,
        course_group_id=str(family_plan.course_group_id),
    )
    if _inventory_active_binding_conflicts(
        inventory_family,
        special_offer_id=action.deterministic_target.special_offer_id,
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "approve_description_current_active_binding_already_exists",
            details={"course_group_id": str(inventory_family.course_group_id)},
        )
    inventory_offer = _inventory_offer(
        inventory_family,
        special_offer_id=str(action.deterministic_target.special_offer_id),
    )
    if family_plan.canonical_offer.action == "use_clone_descendant":
        _require_clone_descendant_description_target(
            inventory_family=inventory_family,
            inventory_offer=inventory_offer,
            family_plan=family_plan,
            action_id=action_id,
        )
    _require_description_current_binding_candidate(
        inventory_family=inventory_family,
        inventory_offer=inventory_offer,
        action_id=action_id,
    )
    return _PreparedDescriptionCurrentBindingAction(
        action=action,
        family_plan=family_plan,
        inventory_family=inventory_family,
        inventory_offer=inventory_offer,
    )


def _prepare_stripe_product_action_from_plan(
    *,
    context: CanonicalFamilyOfferPreparationExecutionContext,
    family_plan: CanonicalFamilyOfferPreparationFamilyPlan,
    action: CanonicalFamilyOfferPreparationAction,
    action_id: str,
) -> _PreparedStripeProductAction:
    if action.deterministic_target.special_offer_id is None:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "create_stripe_product_special_offer_id_missing",
            details={"action_id": action_id},
        )
    inventory_family = _inventory_family(
        context.inventory,
        course_group_id=str(family_plan.course_group_id),
    )
    inventory_offer = _inventory_offer(
        inventory_family,
        special_offer_id=str(action.deterministic_target.special_offer_id),
    )
    if family_plan.canonical_offer.action == "use_clone_descendant":
        _require_clone_descendant_product_target(
            inventory_family=inventory_family,
            inventory_offer=inventory_offer,
            family_plan=family_plan,
            action_id=action_id,
        )
    elif family_plan.canonical_offer.action == "create_new":
        if family_plan.canonical_offer.special_offer_id is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "create_new_offer_not_yet_created",
                details={"action_id": action_id},
            )
    elif family_plan.canonical_offer.action != "use_existing":
        raise CanonicalFamilyOfferPreparationExecuteError(
            "create_stripe_product_requires_existing_offer",
            details={
                "action_id": action_id,
                "canonical_action": family_plan.canonical_offer.action,
            },
        )
    _require_product_mapping_candidate(
        inventory_family=inventory_family,
        inventory_offer=inventory_offer,
        action_id=action_id,
    )
    return _PreparedStripeProductAction(
        action=action,
        family_plan=family_plan,
        inventory_family=inventory_family,
        inventory_offer=inventory_offer,
    )


def _prepare_stripe_price_action_from_plan(
    *,
    context: CanonicalFamilyOfferPreparationExecutionContext,
    family_plan: CanonicalFamilyOfferPreparationFamilyPlan,
    action: CanonicalFamilyOfferPreparationAction,
    action_id: str,
) -> _PreparedStripePriceAction:
    if action.dependencies:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "create_stripe_price_dependencies_not_satisfied",
            details={"action_id": action_id, "dependencies": action.dependencies},
        )
    if action.deterministic_target.special_offer_id is None:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "create_stripe_price_special_offer_id_missing",
            details={"action_id": action_id},
        )
    inventory_family = _inventory_family(
        context.inventory,
        course_group_id=str(family_plan.course_group_id),
    )
    inventory_offer = _inventory_offer(
        inventory_family,
        special_offer_id=str(action.deterministic_target.special_offer_id),
    )
    expected_offer_id = family_plan.canonical_offer.special_offer_id
    if expected_offer_id is None or inventory_offer.special_offer_id != expected_offer_id:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "create_stripe_price_target_mismatch",
            details={
                "action_id": action_id,
                "expected_special_offer_id": str(expected_offer_id or ""),
                "target_special_offer_id": str(inventory_offer.special_offer_id),
            },
        )
    if family_plan.canonical_offer.action == "use_clone_descendant":
        _require_clone_descendant_price_target(
            inventory_family=inventory_family,
            inventory_offer=inventory_offer,
            family_plan=family_plan,
            action_id=action_id,
        )
    elif family_plan.canonical_offer.action == "create_new":
        if family_plan.canonical_offer.special_offer_id is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "create_new_offer_not_yet_created",
                details={"action_id": action_id},
            )
    elif family_plan.canonical_offer.action != "use_existing":
        raise CanonicalFamilyOfferPreparationExecuteError(
            "create_stripe_price_requires_existing_offer",
            details={
                "action_id": action_id,
                "canonical_action": family_plan.canonical_offer.action,
            },
        )
    _require_price_mapping_candidate(
        inventory_family=inventory_family,
        inventory_offer=inventory_offer,
        action=action,
        action_id=action_id,
    )
    return _PreparedStripePriceAction(
        action=action,
        family_plan=family_plan,
        inventory_family=inventory_family,
        inventory_offer=inventory_offer,
    )


def _prepare_special_offer_action_from_plan(
    *,
    context: CanonicalFamilyOfferPreparationExecutionContext,
    family_plan: CanonicalFamilyOfferPreparationFamilyPlan,
    action: CanonicalFamilyOfferPreparationAction,
    action_id: str,
) -> _PreparedSpecialOfferAction:
    if action.action_type != "PREPARE_SPECIAL_OFFER":
        raise CanonicalFamilyOfferPreparationExecuteError(
            "unsupported_preparation_action",
            details={"action_id": action_id, "action_type": action.action_type},
        )
    if action.dependencies:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "prepare_special_offer_dependencies_not_satisfied",
            details={"action_id": action_id, "dependencies": action.dependencies},
        )
    if action.deterministic_target.special_offer_id is None:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "prepare_special_offer_special_offer_id_missing",
            details={"action_id": action_id},
        )
    inventory_family = _inventory_family(
        context.inventory,
        course_group_id=str(family_plan.course_group_id),
    )
    inventory_offer = _inventory_offer(
        inventory_family,
        special_offer_id=str(action.deterministic_target.special_offer_id),
    )
    expected_offer_id = family_plan.canonical_offer.special_offer_id
    if expected_offer_id is None or inventory_offer.special_offer_id != expected_offer_id:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "prepare_special_offer_target_mismatch",
            details={
                "action_id": action_id,
                "expected_special_offer_id": str(expected_offer_id or ""),
                "target_special_offer_id": str(inventory_offer.special_offer_id),
            },
        )
    if family_plan.canonical_offer.action == "use_clone_descendant":
        _require_clone_descendant_prepare_target(
            inventory_family=inventory_family,
            inventory_offer=inventory_offer,
            family_plan=family_plan,
            action_id=action_id,
        )
    elif family_plan.canonical_offer.action == "create_new":
        if family_plan.canonical_offer.special_offer_id is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "create_new_offer_not_yet_created",
                details={"action_id": action_id},
            )
    elif family_plan.canonical_offer.action != "use_existing":
        raise CanonicalFamilyOfferPreparationExecuteError(
            "prepare_special_offer_requires_existing_offer",
            details={
                "action_id": action_id,
                "canonical_action": family_plan.canonical_offer.action,
            },
        )
    _require_prepare_special_offer_candidate(
        inventory_family=inventory_family,
        inventory_offer=inventory_offer,
        action=action,
        action_id=action_id,
    )
    return _PreparedSpecialOfferAction(
        action=action,
        family_plan=family_plan,
        inventory_family=inventory_family,
        inventory_offer=inventory_offer,
    )


def _require_clone_descendant_prepare_target(
    *,
    inventory_family: CanonicalFamilyOfferInventoryFamilyRow,
    inventory_offer: CanonicalFamilyOfferSpecialOfferProjection,
    family_plan: CanonicalFamilyOfferPreparationFamilyPlan,
    action_id: str,
) -> None:
    try:
        _require_clone_descendant_price_target(
            inventory_family=inventory_family,
            inventory_offer=inventory_offer,
            family_plan=family_plan,
            action_id=action_id,
        )
    except CanonicalFamilyOfferPreparationExecuteError as exc:
        mapped_code = str(exc.code).replace(
            "create_stripe_price_", "prepare_special_offer_", 1
        )
        raise CanonicalFamilyOfferPreparationExecuteError(
            mapped_code,
            status_code=exc.status_code,
            details=exc.details,
        ) from exc


def _require_prepare_special_offer_candidate(
    *,
    inventory_family: CanonicalFamilyOfferInventoryFamilyRow,
    inventory_offer: CanonicalFamilyOfferSpecialOfferProjection,
    action: CanonicalFamilyOfferPreparationAction,
    action_id: str,
) -> None:
    if _inventory_active_binding_conflicts(
        inventory_family,
        special_offer_id=inventory_offer.special_offer_id,
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "prepare_special_offer_active_binding_already_exists",
            details={"action_id": action_id},
        )
    if str(inventory_offer.lifecycle_status or "").strip().lower() == "archived":
        raise CanonicalFamilyOfferPreparationExecuteError(
            "prepare_special_offer_target_archived",
            details={"action_id": action_id},
        )
    if inventory_offer.contains_intro_course or inventory_offer.contains_wrong_family_course:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "prepare_special_offer_package_invalid",
            details={
                "action_id": action_id,
                "contains_intro_course": inventory_offer.contains_intro_course,
                "contains_wrong_family_course": (
                    inventory_offer.contains_wrong_family_course
                ),
            },
        )
    if inventory_offer.teacher_id != inventory_family.teacher_id:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "prepare_special_offer_teacher_mismatch",
            details={
                "action_id": action_id,
                "offer_teacher_id": str(inventory_offer.teacher_id or ""),
                "family_teacher_id": str(inventory_family.teacher_id or ""),
            },
        )
    if not inventory_offer.product_title_ready:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "prepare_special_offer_product_title_missing",
            details={"action_id": action_id},
        )
    if not inventory_offer.product_summary_product_field_current:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "prepare_special_offer_product_summary_not_current",
            details={"action_id": action_id},
        )
    if not inventory_offer.product_description_ready:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "prepare_special_offer_product_description_missing",
            details={"action_id": action_id},
        )
    if not inventory_offer.image_current:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "prepare_special_offer_image_not_current",
            details={"action_id": action_id},
        )
    if not inventory_offer.stripe_product_id:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "prepare_special_offer_missing_stripe_product",
            details={"action_id": action_id},
        )
    if not inventory_offer.provider_price_mapping_exists:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "prepare_special_offer_missing_price_mapping",
            details={"action_id": action_id},
        )
    if inventory_offer.prepared_current:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "prepare_special_offer_already_current",
            details={"action_id": action_id},
        )
    if inventory_offer.active_stripe_price_id or inventory_offer.active_price_mapped:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "prepare_special_offer_active_price_exists",
            details={
                "action_id": action_id,
                "active_stripe_price_id": inventory_offer.active_stripe_price_id,
            },
        )
    if inventory_offer.sellable or inventory_offer.checkout_ready:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "prepare_special_offer_stale_runtime_state_exists",
            details={
                "action_id": action_id,
                "sellable": inventory_offer.sellable,
                "checkout_ready": inventory_offer.checkout_ready,
            },
        )
    if (
        inventory_offer.price_amount_cents is None
        or inventory_offer.price_amount_cents <= 0
        or not _valid_currency(inventory_offer.price_currency)
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "prepare_special_offer_invalid_price",
            details={
                "action_id": action_id,
                "price_amount_cents": inventory_offer.price_amount_cents,
                "price_currency": inventory_offer.price_currency,
            },
        )
    if not _is_sha256(inventory_offer.state_hash):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "prepare_special_offer_state_hash_missing",
            details={"action_id": action_id},
        )
    source_state_hash = str(action.source_evidence.get("state_hash") or "")
    if source_state_hash and source_state_hash != inventory_offer.state_hash:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "prepare_special_offer_state_hash_mismatch",
            details={
                "action_id": action_id,
                "expected_state_hash": source_state_hash,
                "actual_state_hash": inventory_offer.state_hash,
            },
        )


def _require_clone_descendant_price_target(
    *,
    inventory_family: CanonicalFamilyOfferInventoryFamilyRow,
    inventory_offer: CanonicalFamilyOfferSpecialOfferProjection,
    family_plan: CanonicalFamilyOfferPreparationFamilyPlan,
    action_id: str,
) -> None:
    expected_offer_id = family_plan.canonical_offer.special_offer_id
    if expected_offer_id is None or inventory_offer.special_offer_id != expected_offer_id:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "create_stripe_price_clone_target_mismatch",
            details={
                "action_id": action_id,
                "expected_special_offer_id": str(expected_offer_id or ""),
                "target_special_offer_id": str(inventory_offer.special_offer_id),
            },
        )

    source_id = inventory_offer.source_archived_special_offer_id
    lineage_missing = (
        not inventory_offer.is_clone_descendant
        or inventory_offer.lineage_role != "clone_descendant"
        or source_id is None
        or not inventory_offer.clone_lineage_plan_digest
        or not inventory_offer.clone_lineage_action_id
        or not inventory_offer.clone_lineage_idempotency_key_hash
    )
    if lineage_missing:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "create_stripe_price_clone_lineage_missing",
            details={
                "action_id": action_id,
                "target_special_offer_id": str(inventory_offer.special_offer_id),
            },
        )

    source_offer = _inventory_offer(
        inventory_family,
        special_offer_id=str(source_id),
    )
    if (
        source_offer.lineage_role != "source_archived"
        or source_offer.source_archived_special_offer_id != source_id
        or str(source_offer.lifecycle_status or "").strip().lower() != "archived"
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "create_stripe_price_clone_source_not_archived",
            details={
                "action_id": action_id,
                "source_archived_special_offer_id": str(source_id),
                "lifecycle_status": source_offer.lifecycle_status,
            },
        )


def _require_price_mapping_candidate(
    *,
    inventory_family: CanonicalFamilyOfferInventoryFamilyRow,
    inventory_offer: CanonicalFamilyOfferSpecialOfferProjection,
    action: CanonicalFamilyOfferPreparationAction,
    action_id: str,
) -> None:
    if inventory_family.binding_summary.active_binding_count != 0:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "create_stripe_price_active_binding_already_exists",
            details={"action_id": action_id},
        )
    if str(inventory_offer.lifecycle_status or "").strip().lower() == "archived":
        raise CanonicalFamilyOfferPreparationExecuteError(
            "create_stripe_price_target_archived",
            details={"action_id": action_id},
        )
    if inventory_offer.contains_intro_course or inventory_offer.contains_wrong_family_course:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "create_stripe_price_package_invalid",
            details={
                "action_id": action_id,
                "contains_intro_course": inventory_offer.contains_intro_course,
                "contains_wrong_family_course": (
                    inventory_offer.contains_wrong_family_course
                ),
            },
        )
    if not inventory_offer.stripe_product_id:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "create_stripe_price_missing_stripe_product",
            details={"action_id": action_id},
        )
    if inventory_offer.active_stripe_price_id or inventory_offer.active_price_mapped:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "create_stripe_price_active_price_exists",
            details={
                "action_id": action_id,
                "active_stripe_price_id": inventory_offer.active_stripe_price_id,
            },
        )
    if inventory_offer.provider_price_mapping_exists:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "create_stripe_price_mapping_already_exists",
            details={"action_id": action_id},
        )
    if (
        inventory_offer.price_amount_cents is None
        or inventory_offer.price_amount_cents <= 0
        or not _valid_currency(inventory_offer.price_currency)
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "create_stripe_price_invalid_price",
            details={
                "action_id": action_id,
                "price_amount_cents": inventory_offer.price_amount_cents,
                "price_currency": inventory_offer.price_currency,
            },
        )
    if not _is_sha256(inventory_offer.state_hash):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "create_stripe_price_state_hash_missing",
            details={"action_id": action_id},
        )
    source_state_hash = str(action.source_evidence.get("state_hash") or "")
    if source_state_hash and source_state_hash != inventory_offer.state_hash:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "create_stripe_price_state_hash_mismatch",
            details={
                "action_id": action_id,
                "expected_state_hash": source_state_hash,
                "actual_state_hash": inventory_offer.state_hash,
            },
        )


def _require_clone_descendant_product_target(
    *,
    inventory_family: CanonicalFamilyOfferInventoryFamilyRow,
    inventory_offer: CanonicalFamilyOfferSpecialOfferProjection,
    family_plan: CanonicalFamilyOfferPreparationFamilyPlan,
    action_id: str,
) -> None:
    expected_offer_id = family_plan.canonical_offer.special_offer_id
    if expected_offer_id is None or inventory_offer.special_offer_id != expected_offer_id:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "create_stripe_product_clone_target_mismatch",
            details={
                "action_id": action_id,
                "expected_special_offer_id": str(expected_offer_id or ""),
                "target_special_offer_id": str(inventory_offer.special_offer_id),
            },
        )

    source_id = inventory_offer.source_archived_special_offer_id
    lineage_missing = (
        not inventory_offer.is_clone_descendant
        or inventory_offer.lineage_role != "clone_descendant"
        or source_id is None
        or not inventory_offer.clone_lineage_plan_digest
        or not inventory_offer.clone_lineage_action_id
        or not inventory_offer.clone_lineage_idempotency_key_hash
    )
    if lineage_missing:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "create_stripe_product_clone_lineage_missing",
            details={
                "action_id": action_id,
                "target_special_offer_id": str(inventory_offer.special_offer_id),
            },
        )

    source_offer = _inventory_offer(
        inventory_family,
        special_offer_id=str(source_id),
    )
    if (
        source_offer.lineage_role != "source_archived"
        or source_offer.source_archived_special_offer_id != source_id
        or str(source_offer.lifecycle_status or "").strip().lower() != "archived"
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "create_stripe_product_clone_source_not_archived",
            details={
                "action_id": action_id,
                "source_archived_special_offer_id": str(source_id),
                "lifecycle_status": source_offer.lifecycle_status,
            },
        )

    clone_descendants = [
        offer
        for offer in inventory_family.existing_special_offers
        if offer.is_clone_descendant
        and offer.lineage_role == "clone_descendant"
        and offer.source_archived_special_offer_id == source_id
    ]
    if len(clone_descendants) != 1 or clone_descendants[0].special_offer_id != (
        inventory_offer.special_offer_id
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "create_stripe_product_clone_lineage_conflict",
            details={
                "action_id": action_id,
                "source_archived_special_offer_id": str(source_id),
                "clone_descendant_count": len(clone_descendants),
            },
        )

    if inventory_offer.stripe_product_id or inventory_offer.stripe_product_mapped:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "create_stripe_product_already_exists",
            details={
                "action_id": action_id,
                "target_special_offer_id": str(inventory_offer.special_offer_id),
                "stripe_product_id": inventory_offer.stripe_product_id,
            },
        )


def _require_clone_descendant_description_target(
    *,
    inventory_family: CanonicalFamilyOfferInventoryFamilyRow,
    inventory_offer: CanonicalFamilyOfferSpecialOfferProjection,
    family_plan: CanonicalFamilyOfferPreparationFamilyPlan,
    action_id: str,
) -> None:
    expected_offer_id = family_plan.canonical_offer.special_offer_id
    if expected_offer_id is None or inventory_offer.special_offer_id != expected_offer_id:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_description_clone_target_mismatch",
            details={
                "action_id": action_id,
                "expected_special_offer_id": str(expected_offer_id or ""),
                "target_special_offer_id": str(inventory_offer.special_offer_id),
            },
        )

    source_id = inventory_offer.source_archived_special_offer_id
    lineage_missing = (
        not inventory_offer.is_clone_descendant
        or inventory_offer.lineage_role != "clone_descendant"
        or source_id is None
        or not inventory_offer.clone_lineage_plan_digest
        or not inventory_offer.clone_lineage_action_id
        or not inventory_offer.clone_lineage_idempotency_key_hash
    )
    if lineage_missing:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_description_clone_lineage_missing",
            details={
                "action_id": action_id,
                "target_special_offer_id": str(inventory_offer.special_offer_id),
            },
        )

    source_offer = _inventory_offer(
        inventory_family,
        special_offer_id=str(source_id),
    )
    if (
        source_offer.lineage_role != "source_archived"
        or source_offer.source_archived_special_offer_id != source_id
        or str(source_offer.lifecycle_status or "").strip().lower() != "archived"
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_description_clone_source_not_archived",
            details={
                "action_id": action_id,
                "source_archived_special_offer_id": str(source_id),
                "lifecycle_status": source_offer.lifecycle_status,
            },
        )

    clone_descendants = [
        offer
        for offer in inventory_family.existing_special_offers
        if offer.is_clone_descendant
        and offer.lineage_role == "clone_descendant"
        and offer.source_archived_special_offer_id == source_id
    ]
    if len(clone_descendants) != 1 or clone_descendants[0].special_offer_id != (
        inventory_offer.special_offer_id
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_description_clone_lineage_conflict",
            details={
                "action_id": action_id,
                "source_archived_special_offer_id": str(source_id),
                "clone_descendant_count": len(clone_descendants),
            },
        )


def _require_clone_descendant_image_target(
    *,
    inventory_family: CanonicalFamilyOfferInventoryFamilyRow,
    inventory_offer: CanonicalFamilyOfferSpecialOfferProjection,
    family_plan: CanonicalFamilyOfferPreparationFamilyPlan,
    action_id: str,
) -> None:
    expected_offer_id = family_plan.canonical_offer.special_offer_id
    if expected_offer_id is None or inventory_offer.special_offer_id != expected_offer_id:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_image_clone_target_mismatch",
            details={
                "action_id": action_id,
                "expected_special_offer_id": str(expected_offer_id or ""),
                "target_special_offer_id": str(inventory_offer.special_offer_id),
            },
        )

    source_id = inventory_offer.source_archived_special_offer_id
    lineage_missing = (
        not inventory_offer.is_clone_descendant
        or inventory_offer.lineage_role != "clone_descendant"
        or source_id is None
        or not inventory_offer.clone_lineage_plan_digest
        or not inventory_offer.clone_lineage_action_id
        or not inventory_offer.clone_lineage_idempotency_key_hash
    )
    if lineage_missing:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_image_clone_lineage_missing",
            details={
                "action_id": action_id,
                "target_special_offer_id": str(inventory_offer.special_offer_id),
            },
        )

    source_offer = _inventory_offer(
        inventory_family,
        special_offer_id=str(source_id),
    )
    if (
        source_offer.lineage_role != "source_archived"
        or source_offer.source_archived_special_offer_id != source_id
        or str(source_offer.lifecycle_status or "").strip().lower() != "archived"
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_image_clone_source_not_archived",
            details={
                "action_id": action_id,
                "source_archived_special_offer_id": str(source_id),
                "lifecycle_status": source_offer.lifecycle_status,
            },
        )

    clone_descendants = [
        offer
        for offer in inventory_family.existing_special_offers
        if offer.is_clone_descendant
        and offer.lineage_role == "clone_descendant"
        and offer.source_archived_special_offer_id == source_id
    ]
    if len(clone_descendants) != 1 or clone_descendants[0].special_offer_id != (
        inventory_offer.special_offer_id
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_image_clone_lineage_conflict",
            details={
                "action_id": action_id,
                "source_archived_special_offer_id": str(source_id),
                "clone_descendant_count": len(clone_descendants),
            },
        )


def _intro_transition_offer_identity(course_group_id: str) -> dict[str, Any]:

    return {
        "authority": "canonical_family_offer_preparation_execute_create_special_offer",
        "course_group_id": course_group_id,
    }


def _prepare_create_special_offer_action_from_plan(
    *,
    context: CanonicalFamilyOfferPreparationExecutionContext,
    family_plan: CanonicalFamilyOfferPreparationFamilyPlan,
    action: CanonicalFamilyOfferPreparationAction,
    action_id: str,
) -> _PreparedCreateSpecialOfferAction:
    if action.action_type != "CREATE_SPECIAL_OFFER":
        raise CanonicalFamilyOfferPreparationExecuteError(
            "unsupported_preparation_action",
            details={"action_id": action_id, "action_type": action.action_type},
        )
    if action.dependencies:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "create_special_offer_dependencies_not_satisfied",
            details={"action_id": action_id, "dependencies": action.dependencies},
        )
    if family_plan.canonical_offer.action != "create_new":
        raise CanonicalFamilyOfferPreparationExecuteError(
            "create_special_offer_requires_create_new_ratification",
            details={
                "action_id": action_id,
                "canonical_action": family_plan.canonical_offer.action,
            },
        )

    course_group_id = str(family_plan.course_group_id)
    inventory_family = _inventory_family(
        context.inventory,
        course_group_id=course_group_id,
    )

    teacher_id = _text_or_none(inventory_family.teacher_id)
    if teacher_id is None:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "create_special_offer_family_teacher_missing",
            details={"action_id": action_id, "course_group_id": course_group_id},
        )

    intro_courses = _ito_qualifying_courses(inventory_family.intro_courses)
    premium_courses = _ito_qualifying_courses(
        inventory_family.premium_purchase_courses
    )
    if (
        len(intro_courses) < _ITO_MINIMUM_INTRO_COURSES
        or len(premium_courses) < _ITO_MINIMUM_PREMIUM_COURSES
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "create_special_offer_family_not_qualified",
            details={
                "action_id": action_id,
                "course_group_id": course_group_id,
                "qualifying_intro_course_count": len(intro_courses),
                "qualifying_premium_course_count": len(premium_courses),
                "minimum_intro_course_count": _ITO_MINIMUM_INTRO_COURSES,
                "minimum_premium_course_count": _ITO_MINIMUM_PREMIUM_COURSES,
            },
        )

    intro_course_ids = {str(course.course_id) for course in inventory_family.intro_courses}
    package_course_ids: list[str] = []
    for course in premium_courses:
        course_id = str(course.course_id)
        if course_id in intro_course_ids or _text_or_none(
            course.required_enrollment_source
        ) in _ITO_INTRO_ENROLLMENT_SOURCES:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "create_special_offer_intro_course_in_package",
                details={"action_id": action_id, "course_id": course_id},
            )
        package_course_ids.append(course_id)
    if len(set(package_course_ids)) != len(package_course_ids):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "create_special_offer_duplicate_package_course",
            details={"action_id": action_id, "course_group_id": course_group_id},
        )

    existing_id = _deterministic_uuid_from_hash(
        _intro_transition_offer_identity(course_group_id)
    )
    for existing_offer in inventory_family.existing_special_offers:
        if str(existing_offer.special_offer_id) == existing_id:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "create_special_offer_intro_transition_offer_exists",
                details={
                    "action_id": action_id,
                    "course_group_id": course_group_id,
                    "special_offer_id": existing_id,
                },
            )

    missing_price_course_ids = [
        str(course.course_id)
        for course in premium_courses
        if course.price_amount_cents is None
    ]
    if missing_price_course_ids:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "create_special_offer_premium_course_price_missing",
            details={
                "action_id": action_id,
                "course_group_id": course_group_id,
                "course_ids": missing_price_course_ids,
            },
        )
    currencies = sorted(
        {
            currency
            for currency in (
                _text_or_none(course.price_currency) for course in premium_courses
            )
            if currency is not None
        }
    )
    if len(currencies) != 1:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "create_special_offer_premium_course_currency_ambiguous",
            details={
                "action_id": action_id,
                "course_group_id": course_group_id,
                "currencies": currencies,
            },
        )
    price_currency = currencies[0]
    premium_price_sum_minor = sum(
        int(course.price_amount_cents or 0) for course in premium_courses
    )

    price_amount_cents = intro_transition_offer_price_minor_units(
        premium_price_sum_minor
    )
    if price_amount_cents <= 0:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "create_special_offer_price_floors_to_zero",
            details={
                "action_id": action_id,
                "course_group_id": course_group_id,
                "premium_price_sum_minor_units": premium_price_sum_minor,
                "price_currency": price_currency,
                "floor_minor_units": _ITO_PRICE_FLOOR_MINOR_UNITS,
            },
        )

    return _PreparedCreateSpecialOfferAction(
        action=action,
        family_plan=family_plan,
        inventory_family=inventory_family,
        intro_courses=tuple(intro_courses),
        premium_courses=tuple(premium_courses),
        package_course_ids=tuple(package_course_ids),
        teacher_id=teacher_id,
        price_amount_cents=price_amount_cents,
        price_currency=price_currency,
        premium_price_sum_minor=premium_price_sum_minor,
    )


def _prepare_clone_action_from_plan(
    *,
    context: CanonicalFamilyOfferPreparationExecutionContext,
    family_plan: CanonicalFamilyOfferPreparationFamilyPlan,
    action: CanonicalFamilyOfferPreparationAction,
    action_id: str,
) -> _PreparedCloneAction:
    if action.action_type != "CLONE_SPECIAL_OFFER":
        raise CanonicalFamilyOfferPreparationExecuteError(
            "unsupported_preparation_action",
            details={"action_id": action_id, "action_type": action.action_type},
        )
    if action.dependencies:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "clone_special_offer_dependencies_not_satisfied",
            details={"action_id": action_id, "dependencies": action.dependencies},
        )
    if family_plan.canonical_offer.action != "clone_archived":
        raise CanonicalFamilyOfferPreparationExecuteError(
            "clone_special_offer_requires_archived_ratification",
            details={
                "action_id": action_id,
                "canonical_action": family_plan.canonical_offer.action,
            },
        )
    source_offer_id = action.source_archived_special_offer_id
    if source_offer_id is None:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "clone_special_offer_source_missing",
            details={"action_id": action_id},
        )
    inventory_family = _inventory_family(
        context.inventory,
        course_group_id=str(family_plan.course_group_id),
    )
    source_offer = _inventory_offer(
        inventory_family,
        special_offer_id=str(source_offer_id),
    )
    _require_clone_source_candidate(
        inventory_family=inventory_family,
        source_offer=source_offer,
        action=action,
        action_id=action_id,
    )
    return _PreparedCloneAction(
        action=action,
        family_plan=family_plan,
        inventory_family=inventory_family,
        source_offer=source_offer,
    )


def _find_plan_action(
    plan: CanonicalFamilyOfferPreparationPlanProjection,
    action_id: str,
) -> tuple[CanonicalFamilyOfferPreparationFamilyPlan, CanonicalFamilyOfferPreparationAction]:
    for family_plan in plan.family_plans:
        for action in family_plan.required_actions:
            if action.action_id == action_id:
                return family_plan, action
    raise CanonicalFamilyOfferPreparationExecuteError(
        "preparation_action_not_found",
        details={"action_id": action_id},
    )


def _inventory_family(
    inventory: CanonicalFamilyOfferCommerceInventoryProjection,
    *,
    course_group_id: str,
) -> CanonicalFamilyOfferInventoryFamilyRow:
    for family in inventory.family_rows:
        if str(family.course_group_id) == course_group_id:
            return family
    raise CanonicalFamilyOfferPreparationExecuteError(
        "inventory_family_not_found",
        details={"course_group_id": course_group_id},
    )


def _inventory_offer(
    family: CanonicalFamilyOfferInventoryFamilyRow,
    *,
    special_offer_id: str,
) -> CanonicalFamilyOfferSpecialOfferProjection:
    for offer in family.existing_special_offers:
        if str(offer.special_offer_id) == special_offer_id:
            return offer
    raise CanonicalFamilyOfferPreparationExecuteError(
        "inventory_offer_not_found",
        details={
            "course_group_id": str(family.course_group_id),
            "special_offer_id": special_offer_id,
        },
    )


def _require_ready_family_offer(
    *,
    inventory_family: CanonicalFamilyOfferInventoryFamilyRow,
    inventory_offer: CanonicalFamilyOfferSpecialOfferProjection,
    action_id: str,
) -> None:
    ready = (
        inventory_offer.readiness_status == "ready"
        and str(inventory_offer.lifecycle_status or "").strip().lower() == "active"
        and inventory_offer.sellable
        and inventory_offer.checkout_ready
        and inventory_offer.product_title_ready
        and inventory_offer.product_description_ready
        and inventory_offer.image_current
        and inventory_offer.prepared_current
        and inventory_offer.stripe_product_mapped
        and inventory_offer.active_price_mapped
        and inventory_offer.provider_price_mapping_exists
        and bool(inventory_offer.package_course_ids)
        and not inventory_offer.contains_intro_course
        and not inventory_offer.contains_wrong_family_course
        and [str(item) for item in inventory_offer.package_course_group_ids]
        == [str(inventory_family.course_group_id)]
        and inventory_family.teacher_id is not None
        and inventory_offer.teacher_id == inventory_family.teacher_id
    )
    if not ready:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "target_special_offer_not_ready_for_binding",
            details={
                "action_id": action_id,
                "course_group_id": str(inventory_family.course_group_id),
                "special_offer_id": str(inventory_offer.special_offer_id),
                "readiness_status": inventory_offer.readiness_status,
            },
        )


def _require_product_mapping_candidate(
    *,
    inventory_family: CanonicalFamilyOfferInventoryFamilyRow,
    inventory_offer: CanonicalFamilyOfferSpecialOfferProjection,
    action_id: str,
) -> None:
    ready = (
        bool(inventory_offer.package_course_ids)
        and not inventory_offer.contains_intro_course
        and not inventory_offer.contains_wrong_family_course
        and [str(item) for item in inventory_offer.package_course_group_ids]
        == [str(inventory_family.course_group_id)]
        and inventory_family.teacher_id is not None
        and inventory_offer.teacher_id == inventory_family.teacher_id
        and inventory_offer.product_title_ready
    )
    if not ready:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "target_special_offer_not_ready_for_stripe_product",
            details={
                "action_id": action_id,
                "course_group_id": str(inventory_family.course_group_id),
                "special_offer_id": str(inventory_offer.special_offer_id),
                "readiness_status": inventory_offer.readiness_status,
            },
        )


def _require_image_generation_candidate(
    *,
    inventory_family: CanonicalFamilyOfferInventoryFamilyRow,
    inventory_offer: CanonicalFamilyOfferSpecialOfferProjection,
    action_id: str,
) -> None:
    lifecycle_status = str(inventory_offer.lifecycle_status or "").strip().lower()
    if lifecycle_status == "archived":
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_image_target_archived",
            details={
                "action_id": action_id,
                "special_offer_id": str(inventory_offer.special_offer_id),
            },
        )
    ready = (
        bool(inventory_offer.package_course_ids)
        and not inventory_offer.contains_intro_course
        and not inventory_offer.contains_wrong_family_course
        and [str(item) for item in inventory_offer.package_course_group_ids]
        == [str(inventory_family.course_group_id)]
        and inventory_family.teacher_id is not None
        and inventory_offer.teacher_id == inventory_family.teacher_id
        and inventory_offer.product_title_ready
    )
    if not ready:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "target_special_offer_not_ready_for_image_generation",
            details={
                "action_id": action_id,
                "course_group_id": str(inventory_family.course_group_id),
                "special_offer_id": str(inventory_offer.special_offer_id),
                "readiness_status": inventory_offer.readiness_status,
            },
        )
    if inventory_offer.image_current:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_image_current_binding_already_exists",
            details={
                "action_id": action_id,
                "special_offer_id": str(inventory_offer.special_offer_id),
            },
        )
    if (
        inventory_offer.sellable
        or inventory_offer.checkout_ready
        or inventory_offer.prepared_current
        or inventory_offer.active_price_mapped
        or inventory_offer.provider_price_mapping_exists
        or inventory_offer.active_stripe_price_id is not None
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_image_stale_runtime_state_exists",
            details={
                "action_id": action_id,
                "special_offer_id": str(inventory_offer.special_offer_id),
                "sellable": inventory_offer.sellable,
                "checkout_ready": inventory_offer.checkout_ready,
                "prepared_current": inventory_offer.prepared_current,
                "active_price_mapped": inventory_offer.active_price_mapped,
            },
        )


def _require_key_art_readiness_base_candidate(
    *,
    inventory_family: CanonicalFamilyOfferInventoryFamilyRow,
    inventory_offer: CanonicalFamilyOfferSpecialOfferProjection,
    action_id: str,
    code_suffix: str,
) -> None:
    lifecycle_status = str(inventory_offer.lifecycle_status or "").strip().lower()
    if lifecycle_status == "archived":
        raise CanonicalFamilyOfferPreparationExecuteError(
            f"{code_suffix}_target_archived",
            details={
                "action_id": action_id,
                "special_offer_id": str(inventory_offer.special_offer_id),
            },
        )
    ready = (
        bool(inventory_offer.package_course_ids)
        and not inventory_offer.contains_intro_course
        and not inventory_offer.contains_wrong_family_course
        and [str(item) for item in inventory_offer.package_course_group_ids]
        == [str(inventory_family.course_group_id)]
        and inventory_family.teacher_id is not None
        and inventory_offer.teacher_id == inventory_family.teacher_id
        and inventory_offer.product_title_ready
    )
    if not ready:
        raise CanonicalFamilyOfferPreparationExecuteError(
            f"target_special_offer_not_ready_for_{code_suffix}",
            details={
                "action_id": action_id,
                "course_group_id": str(inventory_family.course_group_id),
                "special_offer_id": str(inventory_offer.special_offer_id),
                "readiness_status": inventory_offer.readiness_status,
            },
        )
    if (
        inventory_offer.sellable
        or inventory_offer.checkout_ready
        or inventory_offer.prepared_current
        or inventory_offer.active_price_mapped
        or inventory_offer.active_stripe_price_id is not None
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            f"{code_suffix}_stale_runtime_state_exists",
            details={
                "action_id": action_id,
                "special_offer_id": str(inventory_offer.special_offer_id),
                "sellable": inventory_offer.sellable,
                "checkout_ready": inventory_offer.checkout_ready,
                "prepared_current": inventory_offer.prepared_current,
                "active_price_mapped": inventory_offer.active_price_mapped,
            },
        )


def _require_key_art_current_binding_candidate(
    *,
    inventory_family: CanonicalFamilyOfferInventoryFamilyRow,
    inventory_offer: CanonicalFamilyOfferSpecialOfferProjection,
    action_id: str,
) -> None:
    _require_key_art_readiness_base_candidate(
        inventory_family=inventory_family,
        inventory_offer=inventory_offer,
        action_id=action_id,
        code_suffix="key_art_current_binding",
    )
    if _key_art_current_binding_completed(inventory_offer):
        return
    if (
        inventory_offer.key_art_current_generation_id is not None
        and inventory_offer.key_art_current_generation_id
        != inventory_offer.key_art_generation_id
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "approve_key_art_current_conflicting_binding_exists",
            details={
                "action_id": action_id,
                "special_offer_id": str(inventory_offer.special_offer_id),
                "current_generation_id": str(
                    inventory_offer.key_art_current_generation_id
                ),
                "candidate_generation_id": str(
                    inventory_offer.key_art_generation_id or ""
                ),
            },
        )
    if (
        not inventory_offer.key_art_generation_complete
        or inventory_offer.key_art_generation_id is None
        or inventory_offer.key_art_source_media_asset_id is None
        or inventory_offer.key_art_moderation_event_id is None
        or inventory_offer.key_art_moderation_status != "approved"
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "approve_key_art_current_generation_not_ready",
            details={
                "action_id": action_id,
                "special_offer_id": str(inventory_offer.special_offer_id),
                "generation_id": str(inventory_offer.key_art_generation_id or ""),
                "moderation_event_id": str(
                    inventory_offer.key_art_moderation_event_id or ""
                ),
                "moderation_status": inventory_offer.key_art_moderation_status,
            },
        )
    expected_action_id = _completed_key_art_generation_action_id(inventory_family)
    if (
        inventory_offer.key_art_generation_audit_id is None
        or inventory_offer.key_art_generation_audit_action_id != expected_action_id
        or not _is_sha256(inventory_offer.key_art_generation_audit_plan_digest)
        or not _is_sha256(
            inventory_offer.key_art_generation_audit_idempotency_key_hash
        )
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "approve_key_art_current_generation_audit_missing",
            details={
                "action_id": action_id,
                "special_offer_id": str(inventory_offer.special_offer_id),
                "expected_generation_action_id": expected_action_id,
            },
        )


def _require_key_art_composite_candidate(
    *,
    inventory_family: CanonicalFamilyOfferInventoryFamilyRow,
    inventory_offer: CanonicalFamilyOfferSpecialOfferProjection,
    action_id: str,
) -> None:
    _require_key_art_readiness_base_candidate(
        inventory_family=inventory_family,
        inventory_offer=inventory_offer,
        action_id=action_id,
        code_suffix="key_art_composite",
    )
    if _key_art_composite_completed(inventory_offer):
        return
    if not _key_art_current_binding_completed(inventory_offer):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_key_art_composite_current_binding_missing",
            details={
                "action_id": action_id,
                "special_offer_id": str(inventory_offer.special_offer_id),
                "current_generation_id": str(
                    inventory_offer.key_art_current_generation_id or ""
                ),
                "candidate_generation_id": str(
                    inventory_offer.key_art_generation_id or ""
                ),
            },
        )
    if (
        inventory_offer.composite_output_id is not None
        and inventory_offer.composite_state_hash == inventory_offer.state_hash
        and inventory_offer.composite_source_art_generation_id
        != inventory_offer.key_art_current_generation_id
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_key_art_composite_conflicting_output_exists",
            details={
                "action_id": action_id,
                "special_offer_id": str(inventory_offer.special_offer_id),
                "composite_output_id": str(inventory_offer.composite_output_id),
                "composite_source_art_generation_id": str(
                    inventory_offer.composite_source_art_generation_id or ""
                ),
                "current_generation_id": str(
                    inventory_offer.key_art_current_generation_id or ""
                ),
            },
        )


def _require_description_generation_candidate(
    *,
    inventory_family: CanonicalFamilyOfferInventoryFamilyRow,
    inventory_offer: CanonicalFamilyOfferSpecialOfferProjection,
    action_id: str,
) -> None:
    lifecycle_status = str(inventory_offer.lifecycle_status or "").strip().lower()
    if lifecycle_status == "archived":
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_description_target_archived",
            details={
                "action_id": action_id,
                "special_offer_id": str(inventory_offer.special_offer_id),
            },
        )
    ready = (
        bool(inventory_offer.package_course_ids)
        and not inventory_offer.contains_intro_course
        and not inventory_offer.contains_wrong_family_course
        and [str(item) for item in inventory_offer.package_course_group_ids]
        == [str(inventory_family.course_group_id)]
        and inventory_family.teacher_id is not None
        and inventory_offer.teacher_id == inventory_family.teacher_id
        and inventory_offer.product_title_ready
    )
    if not ready:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "target_special_offer_not_ready_for_description_generation",
            details={
                "action_id": action_id,
                "course_group_id": str(inventory_family.course_group_id),
                "special_offer_id": str(inventory_offer.special_offer_id),
                "readiness_status": inventory_offer.readiness_status,
            },
        )
    if (
        inventory_offer.product_description_ready
        or inventory_offer.package_description_generation_id is not None
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_description_current_binding_already_exists",
            details={
                "action_id": action_id,
                "special_offer_id": str(inventory_offer.special_offer_id),
                "package_description_generation_id": str(
                    inventory_offer.package_description_generation_id or ""
                ),
            },
        )
    if (
        inventory_offer.sellable
        or inventory_offer.checkout_ready
        or inventory_offer.prepared_current
        or inventory_offer.active_price_mapped
        or inventory_offer.provider_price_mapping_exists
        or inventory_offer.active_stripe_price_id is not None
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_description_stale_runtime_state_exists",
            details={
                "action_id": action_id,
                "special_offer_id": str(inventory_offer.special_offer_id),
                "sellable": inventory_offer.sellable,
                "checkout_ready": inventory_offer.checkout_ready,
                "prepared_current": inventory_offer.prepared_current,
                "active_price_mapped": inventory_offer.active_price_mapped,
            },
        )


def _require_product_summary_generation_candidate(
    *,
    inventory_family: CanonicalFamilyOfferInventoryFamilyRow,
    inventory_offer: CanonicalFamilyOfferSpecialOfferProjection,
    action_id: str,
    admit_runtime_state: bool = False,
) -> None:
    lifecycle_status = str(inventory_offer.lifecycle_status or "").strip().lower()
    if lifecycle_status == "archived":
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_product_summary_target_archived",
            details={
                "action_id": action_id,
                "special_offer_id": str(inventory_offer.special_offer_id),
            },
        )
    ready = (
        bool(inventory_offer.package_course_ids)
        and not inventory_offer.contains_intro_course
        and not inventory_offer.contains_wrong_family_course
        and [str(item) for item in inventory_offer.package_course_group_ids]
        == [str(inventory_family.course_group_id)]
        and inventory_family.teacher_id is not None
        and inventory_offer.teacher_id == inventory_family.teacher_id
        and inventory_offer.product_title_ready
    )
    if not ready:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "target_special_offer_not_ready_for_product_summary_generation",
            details={
                "action_id": action_id,
                "course_group_id": str(inventory_family.course_group_id),
                "special_offer_id": str(inventory_offer.special_offer_id),
                "readiness_status": inventory_offer.readiness_status,
            },
        )
    if not (
        inventory_offer.package_description_generation_id
        and _is_sha256(inventory_offer.package_description_generated_text_hash)
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_product_summary_package_description_current_missing",
            details={
                "action_id": action_id,
                "special_offer_id": str(inventory_offer.special_offer_id),
            },
        )
    if inventory_offer.product_summary_generation_complete:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_product_summary_already_exists",
            details={
                "action_id": action_id,
                "special_offer_id": str(inventory_offer.special_offer_id),
                "product_summary_generation_id": str(
                    inventory_offer.product_summary_generation_id or ""
                ),
            },
        )
    if not admit_runtime_state and (
        inventory_offer.sellable
        or inventory_offer.checkout_ready
        or inventory_offer.prepared_current
        or inventory_offer.active_price_mapped
        or inventory_offer.provider_price_mapping_exists
        or inventory_offer.active_stripe_price_id is not None
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_product_summary_stale_runtime_state_exists",
            details={
                "action_id": action_id,
                "special_offer_id": str(inventory_offer.special_offer_id),
                "sellable": inventory_offer.sellable,
                "checkout_ready": inventory_offer.checkout_ready,
                "prepared_current": inventory_offer.prepared_current,
                "active_price_mapped": inventory_offer.active_price_mapped,
            },
        )


def _require_product_summary_approval_candidate(
    *,
    inventory_family: CanonicalFamilyOfferInventoryFamilyRow,
    inventory_offer: CanonicalFamilyOfferSpecialOfferProjection,
    action_id: str,
    admit_runtime_state: bool = False,
) -> None:
    lifecycle_status = str(inventory_offer.lifecycle_status or "").strip().lower()
    if lifecycle_status == "archived":
        raise CanonicalFamilyOfferPreparationExecuteError(
            "approve_product_summary_target_archived",
            details={
                "action_id": action_id,
                "special_offer_id": str(inventory_offer.special_offer_id),
            },
        )
    ready = (
        bool(inventory_offer.package_course_ids)
        and not inventory_offer.contains_intro_course
        and not inventory_offer.contains_wrong_family_course
        and [str(item) for item in inventory_offer.package_course_group_ids]
        == [str(inventory_family.course_group_id)]
        and inventory_family.teacher_id is not None
        and inventory_offer.teacher_id == inventory_family.teacher_id
        and inventory_offer.product_title_ready
    )
    if not ready:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "target_special_offer_not_ready_for_product_summary_approval",
            details={
                "action_id": action_id,
                "course_group_id": str(inventory_family.course_group_id),
                "special_offer_id": str(inventory_offer.special_offer_id),
                "readiness_status": inventory_offer.readiness_status,
            },
        )
    if not _product_summary_generation_completed(
        inventory_family,
        selected_offer=inventory_offer,
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "approve_product_summary_generation_missing",
            details={
                "action_id": action_id,
                "special_offer_id": str(inventory_offer.special_offer_id),
                "product_summary_generation_id": str(
                    inventory_offer.product_summary_generation_id or ""
                ),
            },
        )
    if not _is_sha256(inventory_offer.product_summary_generated_text_hash):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "approve_product_summary_hash_missing",
            details={
                "action_id": action_id,
                "special_offer_id": str(inventory_offer.special_offer_id),
            },
        )
    if not (
        inventory_offer.product_summary_generated_text_length is not None
        and 1 <= inventory_offer.product_summary_generated_text_length <= 600
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "approve_product_summary_length_invalid",
            details={
                "action_id": action_id,
                "special_offer_id": str(inventory_offer.special_offer_id),
                "product_summary_generated_text_length": (
                    inventory_offer.product_summary_generated_text_length
                ),
            },
        )
    if not admit_runtime_state and (
        inventory_offer.active_price_mapped
        or inventory_offer.provider_price_mapping_exists
        or inventory_offer.active_stripe_price_id is not None
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "approve_product_summary_active_price_exists",
            details={
                "action_id": action_id,
                "special_offer_id": str(inventory_offer.special_offer_id),
                "active_price_mapped": inventory_offer.active_price_mapped,
                "provider_price_mapping_exists": (
                    inventory_offer.provider_price_mapping_exists
                ),
                "active_stripe_price_id": inventory_offer.active_stripe_price_id,
            },
        )


def _require_description_current_binding_candidate(
    *,
    inventory_family: CanonicalFamilyOfferInventoryFamilyRow,
    inventory_offer: CanonicalFamilyOfferSpecialOfferProjection,
    action_id: str,
) -> None:
    lifecycle_status = str(inventory_offer.lifecycle_status or "").strip().lower()
    if lifecycle_status == "archived":
        raise CanonicalFamilyOfferPreparationExecuteError(
            "approve_description_current_target_archived",
            details={
                "action_id": action_id,
                "special_offer_id": str(inventory_offer.special_offer_id),
            },
        )
    ready = (
        bool(inventory_offer.package_course_ids)
        and not inventory_offer.contains_intro_course
        and not inventory_offer.contains_wrong_family_course
        and [str(item) for item in inventory_offer.package_course_group_ids]
        == [str(inventory_family.course_group_id)]
        and inventory_family.teacher_id is not None
        and inventory_offer.teacher_id == inventory_family.teacher_id
    )
    if not ready:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "target_special_offer_not_ready_for_description_current_binding",
            details={
                "action_id": action_id,
                "course_group_id": str(inventory_family.course_group_id),
                "special_offer_id": str(inventory_offer.special_offer_id),
                "readiness_status": inventory_offer.readiness_status,
            },
        )
    if inventory_offer.package_description_generation_id is not None:
        if (
            inventory_offer.package_description_candidate_generation_id
            == inventory_offer.package_description_generation_id
        ):
            return
        raise CanonicalFamilyOfferPreparationExecuteError(
            "approve_description_current_conflicting_binding_exists",
            details={
                "action_id": action_id,
                "special_offer_id": str(inventory_offer.special_offer_id),
                "current_generation_id": str(
                    inventory_offer.package_description_generation_id
                ),
                "candidate_generation_id": str(
                    inventory_offer.package_description_candidate_generation_id or ""
                ),
            },
        )
    if not inventory_offer.package_description_candidate_generation_id:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "approve_description_current_generation_missing",
            details={
                "action_id": action_id,
                "special_offer_id": str(inventory_offer.special_offer_id),
            },
        )
    if not inventory_offer.package_description_candidate_moderation_event_id:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "approve_description_current_moderation_missing",
            details={
                "action_id": action_id,
                "generation_id": str(
                    inventory_offer.package_description_candidate_generation_id
                ),
            },
        )
    if inventory_offer.package_description_candidate_moderation_status != "approved":
        raise CanonicalFamilyOfferPreparationExecuteError(
            "approve_description_current_generation_not_approved",
            details={
                "action_id": action_id,
                "generation_id": str(
                    inventory_offer.package_description_candidate_generation_id
                ),
                "moderation_status": (
                    inventory_offer.package_description_candidate_moderation_status
                ),
            },
        )
    if not inventory_offer.package_description_candidate_generated_text_hash:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "approve_description_current_generated_text_hash_missing",
            details={
                "action_id": action_id,
                "generation_id": str(
                    inventory_offer.package_description_candidate_generation_id
                ),
            },
        )
    if (
        inventory_offer.sellable
        or inventory_offer.checkout_ready
        or inventory_offer.prepared_current
        or inventory_offer.active_price_mapped
        or inventory_offer.provider_price_mapping_exists
        or inventory_offer.active_stripe_price_id is not None
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "approve_description_current_stale_runtime_state_exists",
            details={
                "action_id": action_id,
                "special_offer_id": str(inventory_offer.special_offer_id),
                "sellable": inventory_offer.sellable,
                "checkout_ready": inventory_offer.checkout_ready,
                "prepared_current": inventory_offer.prepared_current,
                "active_price_mapped": inventory_offer.active_price_mapped,
            },
        )


def _require_clone_source_candidate(
    *,
    inventory_family: CanonicalFamilyOfferInventoryFamilyRow,
    source_offer: CanonicalFamilyOfferSpecialOfferProjection,
    action: CanonicalFamilyOfferPreparationAction,
    action_id: str,
) -> None:
    if str(source_offer.lifecycle_status or "").strip().lower() != "archived":
        raise CanonicalFamilyOfferPreparationExecuteError(
            "clone_source_not_archived",
            details={
                "action_id": action_id,
                "source_special_offer_id": str(source_offer.special_offer_id),
                "lifecycle_status": source_offer.lifecycle_status,
            },
        )
    if inventory_family.teacher_id is None or source_offer.teacher_id is None:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "clone_source_teacher_missing",
            details={"action_id": action_id},
        )
    if source_offer.teacher_id != inventory_family.teacher_id:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "clone_source_teacher_mismatch",
            details={
                "action_id": action_id,
                "family_teacher_id": str(inventory_family.teacher_id),
                "source_offer_teacher_id": str(source_offer.teacher_id),
            },
        )
    if action.teacher_id is not None and action.teacher_id != inventory_family.teacher_id:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "clone_action_teacher_mismatch",
            details={
                "action_id": action_id,
                "action_teacher_id": str(action.teacher_id),
                "family_teacher_id": str(inventory_family.teacher_id),
            },
        )
    if not source_offer.package_course_ids:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "clone_source_package_missing",
            details={"action_id": action_id},
        )
    if source_offer.contains_intro_course:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "clone_source_package_contains_intro_course",
            details={"action_id": action_id},
        )
    if (
        source_offer.contains_wrong_family_course
        or [str(item) for item in source_offer.package_course_group_ids]
        != [str(inventory_family.course_group_id)]
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "clone_source_package_not_same_family",
            details={
                "action_id": action_id,
                "course_group_id": str(inventory_family.course_group_id),
                "package_course_group_ids": [
                    str(item) for item in source_offer.package_course_group_ids
                ],
            },
        )
    premium_ids = {
        str(course.course_id) for course in inventory_family.premium_purchase_courses
    }
    package_ids = [str(course_id) for course_id in source_offer.package_course_ids]
    if any(course_id not in premium_ids for course_id in package_ids):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "clone_source_package_not_premium_purchase",
            details={"action_id": action_id, "package_course_ids": package_ids},
        )
    if [str(course_id) for course_id in action.package_course_ids] != package_ids:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "clone_action_package_mismatch",
            details={
                "action_id": action_id,
                "action_package_course_ids": [
                    str(course_id) for course_id in action.package_course_ids
                ],
                "source_package_course_ids": package_ids,
            },
        )


def _binding_payload(
    prepared: _PreparedBindingAction,
    *,
    plan_digest: str,
    operator_subject_id: str,
    operator_reason: str,
) -> dict[str, Any]:
    course_group_id = str(prepared.inventory_family.course_group_id)
    special_offer_id = str(prepared.inventory_offer.special_offer_id)
    package_id = special_offer_id
    family_snapshot = {
        "course_group_id": course_group_id,
        "family_name": prepared.inventory_family.family_name,
        "teacher_id": str(prepared.inventory_family.teacher_id),
        "intro_course_ids": [
            str(course.course_id) for course in prepared.inventory_family.intro_courses
        ],
        "premium_purchase_course_ids": [
            str(course.course_id)
            for course in prepared.inventory_family.premium_purchase_courses
        ],
    }
    offer_snapshot = {
        "special_offer_id": special_offer_id,
        "package_id": package_id,
        "teacher_id": str(prepared.inventory_offer.teacher_id),
        "package_course_ids": [
            str(course_id) for course_id in prepared.inventory_offer.package_course_ids
        ],
        "price_amount_cents": prepared.inventory_offer.price_amount_cents,
        "price_currency": prepared.inventory_offer.price_currency,
        "readiness_status": prepared.inventory_offer.readiness_status,
    }
    source_evidence = {
        "runtime": "canonical_family_offer_preparation_execute",
        "plan_digest": plan_digest,
        "action": prepared.action.model_dump(mode="json"),
        "family_snapshot": family_snapshot,
        "operator_subject_id": operator_subject_id,
        "operator_reason": operator_reason,
    }
    readiness_snapshot = {
        "offer_snapshot": offer_snapshot,
        "readiness": {
            "lifecycle_status": prepared.inventory_offer.lifecycle_status,
            "sellable": prepared.inventory_offer.sellable,
            "checkout_ready": prepared.inventory_offer.checkout_ready,
            "product_title_ready": prepared.inventory_offer.product_title_ready,
            "product_description_ready": (
                prepared.inventory_offer.product_description_ready
            ),
            "image_current": prepared.inventory_offer.image_current,
            "prepared_current": prepared.inventory_offer.prepared_current,
            "stripe_product_mapped": prepared.inventory_offer.stripe_product_mapped,
            "active_price_mapped": prepared.inventory_offer.active_price_mapped,
            "provider_price_mapping_exists": (
                prepared.inventory_offer.provider_price_mapping_exists
            ),
        },
    }
    idempotency_key_hash = _sha256_payload(
        {
            "authority": "canonical_family_offer_preparation_execute_create_binding",
            "plan_digest": plan_digest,
            "action_id": prepared.action.action_id,
            "course_group_id": course_group_id,
            "special_offer_id": special_offer_id,
        }
    )
    return {
        "course_group_id": course_group_id,
        "special_offer_id": special_offer_id,
        "package_id": package_id,
        "binding_state": "active",
        "rollout_state": "dry_run",
        "source_evidence": source_evidence,
        "readiness_snapshot": readiness_snapshot,
        "family_snapshot_hash": _sha256_payload(family_snapshot),
        "offer_snapshot_hash": _sha256_payload(offer_snapshot),
        "idempotency_key_hash": idempotency_key_hash,
        "operator_subject_id": operator_subject_id,
    }


def _clone_payload(
    prepared: _PreparedCloneAction,
    *,
    plan_digest: str,
    operator_subject_id: str,
    operator_reason: str,
) -> dict[str, Any]:
    course_group_id = str(prepared.inventory_family.course_group_id)
    source_offer_id = str(prepared.source_offer.special_offer_id)
    package_course_ids = [str(course_id) for course_id in prepared.action.package_course_ids]
    idempotency_material = {
        "authority": "canonical_family_offer_preparation_execute_clone_special_offer",
        "plan_digest": plan_digest,
        "action_id": prepared.action.action_id,
        "course_group_id": course_group_id,
        "source_archived_special_offer_id": source_offer_id,
    }
    idempotency_key_hash = _sha256_payload(idempotency_material)
    cloned_special_offer_id = _deterministic_uuid_from_hash(
        {
            "kind": "canonical_family_offer_clone",
            "idempotency_key_hash": idempotency_key_hash,
        }
    )
    family_snapshot = {
        "course_group_id": course_group_id,
        "family_name": prepared.inventory_family.family_name,
        "teacher_id": str(prepared.inventory_family.teacher_id),
        "intro_course_ids": [
            str(course.course_id) for course in prepared.inventory_family.intro_courses
        ],
        "premium_purchase_course_ids": [
            str(course.course_id)
            for course in prepared.inventory_family.premium_purchase_courses
        ],
    }
    source_snapshot = {
        "special_offer_id": source_offer_id,
        "teacher_id": str(prepared.source_offer.teacher_id),
        "lifecycle_status": prepared.source_offer.lifecycle_status,
        "package_course_ids": package_course_ids,
        "package_course_titles": prepared.source_offer.package_course_titles,
        "price_amount_cents": prepared.source_offer.price_amount_cents,
        "price_currency": prepared.source_offer.price_currency,
        "stripe_product_id": prepared.source_offer.stripe_product_id,
        "active_stripe_price_id": prepared.source_offer.active_stripe_price_id,
        "readiness_status": prepared.source_offer.readiness_status,
    }
    source_evidence = {
        "runtime": "canonical_family_offer_preparation_execute",
        "action_type": "CLONE_SPECIAL_OFFER",
        "plan_digest": plan_digest,
        "action": prepared.action.model_dump(mode="json"),
        "family_snapshot": family_snapshot,
        "source_offer_snapshot": source_snapshot,
        "operator_subject_id": operator_subject_id,
        "operator_reason": operator_reason,
    }
    return {
        "cloned_special_offer_id": cloned_special_offer_id,
        "source_archived_special_offer_id": source_offer_id,
        "course_group_id": course_group_id,
        "teacher_id": str(prepared.inventory_family.teacher_id),
        "package_course_ids": package_course_ids,
        "package_course_titles": list(prepared.source_offer.package_course_titles),
        "intended_new_canonical_offer_title": (
            prepared.action.intended_new_canonical_offer_title
        ),
        "price_amount_cents": prepared.source_offer.price_amount_cents,
        "price_currency": prepared.source_offer.price_currency or "sek",
        "source_evidence": source_evidence,
        "source_snapshot_hash": _sha256_payload(source_snapshot),
        "family_snapshot_hash": _sha256_payload(family_snapshot),
        "idempotency_key_hash": idempotency_key_hash,
        "advisory_lock_key": _signed_advisory_lock_key(idempotency_key_hash),
        "operator_subject_id": operator_subject_id,
        "operator_reason": operator_reason,
    }


def _create_special_offer_payload(
    prepared: _PreparedCreateSpecialOfferAction,
    *,
    plan_digest: str,
    operator_subject_id: str,
    operator_reason: str,
) -> dict[str, Any]:
    course_group_id = str(prepared.inventory_family.course_group_id)
    identity = _intro_transition_offer_identity(course_group_id)
    idempotency_key_hash = _sha256_payload(identity)
    special_offer_id = _deterministic_uuid_from_hash(identity)

    family_snapshot = {
        "course_group_id": course_group_id,
        "family_name": prepared.inventory_family.family_name,
        "teacher_id": prepared.teacher_id,
        "intro_course_ids": [
            str(course.course_id) for course in prepared.intro_courses
        ],
        "premium_purchase_course_ids": list(prepared.package_course_ids),
    }
    price_evidence = {
        "authority": "ITO-11 via ITO-PRICE-FLOOR-AMENDMENT-2026-08-08-v1 §2.2",
        "premium_price_sum_minor_units": prepared.premium_price_sum_minor,
        "step_one_minor_units": prepared.premium_price_sum_minor * 4 // 5,
        "floor_minor_units": _ITO_PRICE_FLOOR_MINOR_UNITS,
        "price_amount_cents": prepared.price_amount_cents,
        "price_currency": prepared.price_currency,
        "per_course_price_amount_cents": {
            str(course.course_id): course.price_amount_cents
            for course in prepared.premium_courses
        },
    }
    source_evidence = {
        "runtime": "canonical_family_offer_preparation_execute",
        "action_type": "CREATE_SPECIAL_OFFER",
        # Recorded as evidence, deliberately not part of the identity above.
        "plan_digest": plan_digest,
        "action": prepared.action.model_dump(mode="json"),
        "family_snapshot": family_snapshot,
        "price_evidence": price_evidence,
        "operator_subject_id": operator_subject_id,
        "operator_reason": operator_reason,
    }
    return {
        "special_offer_id": special_offer_id,
        "course_group_id": course_group_id,
        "teacher_id": prepared.teacher_id,
        "package_course_ids": list(prepared.package_course_ids),
        "price_amount_cents": prepared.price_amount_cents,
        "price_currency": prepared.price_currency,
        "source_evidence": source_evidence,
        "family_snapshot_hash": _sha256_payload(family_snapshot),
        "price_evidence_hash": _sha256_payload(price_evidence),
        "idempotency_key_hash": idempotency_key_hash,
        "advisory_lock_key": _signed_advisory_lock_key(idempotency_key_hash),
        "operator_subject_id": operator_subject_id,
        "operator_reason": operator_reason,
        # The reuse the plan declared, verbatim: generation ids the executor
        # will copy instead of calling a provider. Empty when the family has
        # nothing approved to carry over, and then the generate steps stand.
        "reuse": dict(prepared.action.source_evidence.get("reuse") or {}),
        "decided_product_title": (
            prepared.action.intended_new_canonical_offer_title
        ),
    }


def _description_current_binding_payload(
    prepared: _PreparedDescriptionCurrentBindingAction,
    *,
    plan_digest: str,
    operator_subject_id: str,
    operator_reason: str,
) -> dict[str, Any]:
    special_offer_id = str(prepared.inventory_offer.special_offer_id)
    course_group_id = str(prepared.inventory_family.course_group_id)
    generation_id = str(
        prepared.inventory_offer.package_description_candidate_generation_id
        or prepared.inventory_offer.package_description_generation_id
        or ""
    )
    moderation_event_id = str(
        prepared.inventory_offer.package_description_candidate_moderation_event_id
        or ""
    )
    generated_text_hash = str(
        prepared.inventory_offer.package_description_candidate_generated_text_hash
        or prepared.inventory_offer.package_description_generated_text_hash
        or ""
    )
    idempotency_key_hash = _sha256_payload(
        {
            "authority": (
                "canonical_family_offer_approve_package_description_generation_current"
            ),
            "plan_digest": plan_digest,
            "action_id": prepared.action.action_id,
            "course_group_id": course_group_id,
            "special_offer_id": special_offer_id,
            "generation_id": generation_id,
            "generated_text_hash": generated_text_hash,
        }
    )
    before_snapshot = {
        "special_offer": {
            "special_offer_id": special_offer_id,
            "teacher_id": str(prepared.inventory_offer.teacher_id),
            "course_group_id": course_group_id,
            "lifecycle_status": prepared.inventory_offer.lifecycle_status,
            "product_description_hash": (
                prepared.inventory_offer.product_description_hash
            ),
            "current_package_description_generation_id": (
                str(prepared.inventory_offer.package_description_generation_id)
                if prepared.inventory_offer.package_description_generation_id
                is not None
                else None
            ),
            "candidate_package_description_generation_id": generation_id,
            "candidate_package_description_moderation_event_id": moderation_event_id,
            "candidate_package_description_generated_text_hash": generated_text_hash,
            "stripe_product_id": prepared.inventory_offer.stripe_product_id,
            "active_stripe_price_id": prepared.inventory_offer.active_stripe_price_id,
            "sellable": prepared.inventory_offer.sellable,
            "prepared_current": prepared.inventory_offer.prepared_current,
        }
    }
    source_evidence = {
        "runtime": "canonical_family_offer_preparation_execute",
        "action_type": "APPROVE_PACKAGE_DESCRIPTION_GENERATION_CURRENT",
        "plan_digest": plan_digest,
        "action": prepared.action.model_dump(mode="json"),
        "course_group_id": course_group_id,
        "special_offer_id": special_offer_id,
        "generation_id": generation_id,
        "moderation_event_id": moderation_event_id,
        "generated_text_hash": generated_text_hash,
        "operator_subject_id": operator_subject_id,
        "operator_reason": operator_reason,
    }
    return {
        "course_group_id": course_group_id,
        "special_offer_id": special_offer_id,
        "teacher_id": str(prepared.inventory_offer.teacher_id),
        "generation_id": generation_id,
        "moderation_event_id": moderation_event_id,
        "generated_text_hash": generated_text_hash,
        "request_id": f"operator-bind-package-description:{idempotency_key_hash}",
        "before_snapshot": before_snapshot,
        "source_evidence": source_evidence,
        "idempotency_key_hash": idempotency_key_hash,
        "advisory_lock_key": _signed_advisory_lock_key(idempotency_key_hash),
        "operator_subject_id": operator_subject_id,
        "operator_reason": operator_reason,
    }


def _image_generation_payload(
    prepared: _PreparedImageGenerationAction,
    *,
    plan_digest: str,
    operator_subject_id: str,
    operator_reason: str,
) -> dict[str, Any]:
    special_offer_id = str(prepared.inventory_offer.special_offer_id)
    course_group_id = str(prepared.inventory_family.course_group_id)
    package_course_ids = [
        str(course_id) for course_id in prepared.inventory_offer.package_course_ids
    ]
    before_snapshot = {
        "special_offer": {
            "special_offer_id": special_offer_id,
            "teacher_id": str(prepared.inventory_offer.teacher_id),
            "course_group_id": course_group_id,
            "lifecycle_status": prepared.inventory_offer.lifecycle_status,
            "product_title": prepared.inventory_offer.title,
            "product_tagline": prepared.inventory_offer.product_tagline,
            "image_current": prepared.inventory_offer.image_current,
            "prepared_current": prepared.inventory_offer.prepared_current,
            "stripe_product_id": prepared.inventory_offer.stripe_product_id,
            "active_stripe_price_id": prepared.inventory_offer.active_stripe_price_id,
            "sellable": prepared.inventory_offer.sellable,
            "checkout_ready": prepared.inventory_offer.checkout_ready,
        },
        "package": {
            "course_ids": package_course_ids,
            "course_titles": list(prepared.inventory_offer.package_course_titles),
            "course_group_ids": [
                str(course_group_id)
                for course_group_id in prepared.inventory_offer.package_course_group_ids
            ],
            "contains_intro_course": prepared.inventory_offer.contains_intro_course,
            "contains_wrong_family_course": (
                prepared.inventory_offer.contains_wrong_family_course
            ),
        },
    }
    source_evidence = {
        "runtime": "canonical_family_offer_preparation_execute",
        "action_type": "GENERATE_OPENAI_IMAGE",
        "plan_digest": plan_digest,
        "action": prepared.action.model_dump(mode="json"),
        "course_group_id": course_group_id,
        "special_offer_id": special_offer_id,
        "operator_subject_id": operator_subject_id,
        "operator_reason": operator_reason,
        "candidate_evidence": prepared.action.source_evidence,
    }
    return {
        "course_group_id": course_group_id,
        "special_offer_id": special_offer_id,
        "teacher_id": str(prepared.inventory_offer.teacher_id),
        "package_course_ids": package_course_ids,
        "before_snapshot": before_snapshot,
        "source_evidence": source_evidence,
        "operator_subject_id": operator_subject_id,
        "operator_reason": operator_reason,
    }


def _key_art_current_binding_payload(
    prepared: _PreparedKeyArtCurrentBindingAction,
    *,
    plan_digest: str,
    operator_subject_id: str,
    operator_reason: str,
) -> dict[str, Any]:
    special_offer_id = str(prepared.inventory_offer.special_offer_id)
    course_group_id = str(prepared.inventory_family.course_group_id)
    generation_id = str(prepared.inventory_offer.key_art_generation_id or "")
    source_media_asset_id = str(
        prepared.inventory_offer.key_art_source_media_asset_id or ""
    )
    moderation_event_id = str(
        prepared.inventory_offer.key_art_moderation_event_id or ""
    )
    idempotency_key_hash = _sha256_payload(
        {
            "authority": _KEY_ART_CURRENT_BINDING_AUDIT_STEP,
            "plan_digest": plan_digest,
            "action_id": prepared.action.action_id,
            "course_group_id": course_group_id,
            "special_offer_id": special_offer_id,
            "generation_id": generation_id,
            "source_media_asset_id": source_media_asset_id,
            "moderation_event_id": moderation_event_id,
        }
    )
    before_snapshot = {
        "special_offer": {
            "special_offer_id": special_offer_id,
            "teacher_id": str(prepared.inventory_offer.teacher_id),
            "course_group_id": course_group_id,
            "lifecycle_status": prepared.inventory_offer.lifecycle_status,
            "image_current": prepared.inventory_offer.image_current,
            "current_key_art_generation_id": (
                str(prepared.inventory_offer.key_art_current_generation_id)
                if prepared.inventory_offer.key_art_current_generation_id is not None
                else None
            ),
            "current_key_art_source_media_asset_id": (
                str(prepared.inventory_offer.key_art_current_source_media_asset_id)
                if prepared.inventory_offer.key_art_current_source_media_asset_id
                is not None
                else None
            ),
            "composite_output_id": (
                str(prepared.inventory_offer.composite_output_id)
                if prepared.inventory_offer.composite_output_id is not None
                else None
            ),
            "prepared_current": prepared.inventory_offer.prepared_current,
            "active_stripe_price_id": prepared.inventory_offer.active_stripe_price_id,
            "sellable": prepared.inventory_offer.sellable,
            "checkout_ready": prepared.inventory_offer.checkout_ready,
        },
        "key_art_generation": {
            "generation_id": generation_id,
            "source_media_asset_id": source_media_asset_id,
            "moderation_event_id": moderation_event_id,
            "moderation_status": prepared.inventory_offer.key_art_moderation_status,
            "generation_complete": (
                prepared.inventory_offer.key_art_generation_complete
            ),
        },
    }
    source_evidence = {
        "runtime": "canonical_family_offer_preparation_execute",
        "action_type": "APPROVE_KEY_ART_GENERATION_CURRENT",
        "plan_digest": plan_digest,
        "action": prepared.action.model_dump(mode="json"),
        "course_group_id": course_group_id,
        "special_offer_id": special_offer_id,
        "generation_id": generation_id,
        "source_media_asset_id": source_media_asset_id,
        "moderation_event_id": moderation_event_id,
        "operator_subject_id": operator_subject_id,
        "operator_reason": operator_reason,
        "candidate_evidence": prepared.action.source_evidence,
    }
    return {
        "course_group_id": course_group_id,
        "special_offer_id": special_offer_id,
        "teacher_id": str(prepared.inventory_offer.teacher_id),
        "generation_id": generation_id,
        "source_media_asset_id": source_media_asset_id,
        "moderation_event_id": moderation_event_id,
        "request_id": f"operator-bind-key-art-current:{idempotency_key_hash}",
        "before_snapshot": before_snapshot,
        "source_evidence": source_evidence,
        "idempotency_key_hash": idempotency_key_hash,
        "advisory_lock_key": _signed_advisory_lock_key(idempotency_key_hash),
        "operator_subject_id": operator_subject_id,
        "operator_reason": operator_reason,
    }


def _key_art_composite_payload(
    prepared: _PreparedKeyArtCompositeAction,
    *,
    plan_digest: str,
    operator_subject_id: str,
    operator_reason: str,
) -> dict[str, Any]:
    special_offer_id = str(prepared.inventory_offer.special_offer_id)
    course_group_id = str(prepared.inventory_family.course_group_id)
    generation_id = str(prepared.inventory_offer.key_art_current_generation_id or "")
    source_media_asset_id = str(
        prepared.inventory_offer.key_art_current_source_media_asset_id or ""
    )
    state_hash = str(prepared.inventory_offer.state_hash or "")
    idempotency_key_hash = _sha256_payload(
        {
            "authority": _KEY_ART_COMPOSITE_AUDIT_STEP,
            "plan_digest": plan_digest,
            "action_id": prepared.action.action_id,
            "course_group_id": course_group_id,
            "special_offer_id": special_offer_id,
            "current_generation_id": generation_id,
            "current_source_media_asset_id": source_media_asset_id,
            "state_hash": state_hash,
        }
    )
    before_snapshot = {
        "special_offer": {
            "special_offer_id": special_offer_id,
            "teacher_id": str(prepared.inventory_offer.teacher_id),
            "course_group_id": course_group_id,
            "lifecycle_status": prepared.inventory_offer.lifecycle_status,
            "state_hash": prepared.inventory_offer.state_hash,
            "image_current": prepared.inventory_offer.image_current,
            "prepared_current": prepared.inventory_offer.prepared_current,
            "active_stripe_price_id": prepared.inventory_offer.active_stripe_price_id,
            "sellable": prepared.inventory_offer.sellable,
            "checkout_ready": prepared.inventory_offer.checkout_ready,
        },
        "key_art_current_binding": {
            "generation_id": generation_id,
            "source_media_asset_id": source_media_asset_id,
            "binding_event_sequence": (
                prepared.inventory_offer.key_art_current_binding_event_sequence
            ),
            "moderation_status": (
                prepared.inventory_offer.key_art_current_moderation_status
            ),
        },
        "composite": {
            "output_id": (
                str(prepared.inventory_offer.composite_output_id)
                if prepared.inventory_offer.composite_output_id is not None
                else None
            ),
            "media_asset_id": (
                str(prepared.inventory_offer.composite_media_asset_id)
                if prepared.inventory_offer.composite_media_asset_id is not None
                else None
            ),
            "source_art_generation_id": (
                str(prepared.inventory_offer.composite_source_art_generation_id)
                if prepared.inventory_offer.composite_source_art_generation_id
                is not None
                else None
            ),
            "state_hash": prepared.inventory_offer.composite_state_hash,
        },
    }
    source_evidence = {
        "runtime": "canonical_family_offer_preparation_execute",
        "action_type": "GENERATE_KEY_ART_COMPOSITE",
        "plan_digest": plan_digest,
        "action": prepared.action.model_dump(mode="json"),
        "course_group_id": course_group_id,
        "special_offer_id": special_offer_id,
        "current_generation_id": generation_id,
        "current_source_media_asset_id": source_media_asset_id,
        "state_hash": state_hash,
        "operator_subject_id": operator_subject_id,
        "operator_reason": operator_reason,
        "candidate_evidence": prepared.action.source_evidence,
    }
    return {
        "course_group_id": course_group_id,
        "special_offer_id": special_offer_id,
        "teacher_id": str(prepared.inventory_offer.teacher_id),
        "generation_id": generation_id,
        "source_media_asset_id": source_media_asset_id,
        "state_hash": state_hash,
        "before_snapshot": before_snapshot,
        "source_evidence": source_evidence,
        "idempotency_key_hash": idempotency_key_hash,
        "operator_subject_id": operator_subject_id,
        "operator_reason": operator_reason,
    }


def _description_generation_payload(
    prepared: _PreparedDescriptionGenerationAction,
    *,
    plan_digest: str,
    operator_subject_id: str,
    operator_reason: str,
) -> dict[str, Any]:
    special_offer_id = str(prepared.inventory_offer.special_offer_id)
    course_group_id = str(prepared.inventory_family.course_group_id)
    package_course_ids = [
        str(course_id) for course_id in prepared.inventory_offer.package_course_ids
    ]
    before_snapshot = {
        "special_offer": {
            "special_offer_id": special_offer_id,
            "teacher_id": str(prepared.inventory_offer.teacher_id),
            "course_group_id": course_group_id,
            "lifecycle_status": prepared.inventory_offer.lifecycle_status,
            "product_title": prepared.inventory_offer.title,
            "product_tagline": prepared.inventory_offer.product_tagline,
            "product_description_hash": (
                prepared.inventory_offer.product_description_hash
            ),
            "prepared_current": prepared.inventory_offer.prepared_current,
            "stripe_product_id": prepared.inventory_offer.stripe_product_id,
            "active_stripe_price_id": prepared.inventory_offer.active_stripe_price_id,
            "sellable": prepared.inventory_offer.sellable,
            "checkout_ready": prepared.inventory_offer.checkout_ready,
        },
        "package": {
            "course_ids": package_course_ids,
            "course_titles": list(prepared.inventory_offer.package_course_titles),
            "course_group_ids": [
                str(course_group_id)
                for course_group_id in prepared.inventory_offer.package_course_group_ids
            ],
            "contains_intro_course": prepared.inventory_offer.contains_intro_course,
            "contains_wrong_family_course": (
                prepared.inventory_offer.contains_wrong_family_course
            ),
        },
    }
    source_evidence = {
        "runtime": "canonical_family_offer_preparation_execute",
        "action_type": "GENERATE_OPENAI_DESCRIPTION",
        "plan_digest": plan_digest,
        "action": prepared.action.model_dump(mode="json"),
        "course_group_id": course_group_id,
        "special_offer_id": special_offer_id,
        "operator_subject_id": operator_subject_id,
        "operator_reason": operator_reason,
        "candidate_evidence": prepared.action.source_evidence,
    }
    return {
        "course_group_id": course_group_id,
        "special_offer_id": special_offer_id,
        "teacher_id": str(prepared.inventory_offer.teacher_id),
        "package_course_ids": package_course_ids,
        "before_snapshot": before_snapshot,
        "source_evidence": source_evidence,
        "operator_subject_id": operator_subject_id,
        "operator_reason": operator_reason,
    }


def _product_summary_generation_payload(
    prepared: _PreparedProductSummaryGenerationAction,
    *,
    plan_digest: str,
    operator_subject_id: str,
    operator_reason: str,
) -> dict[str, Any]:
    special_offer_id = str(prepared.inventory_offer.special_offer_id)
    course_group_id = str(prepared.inventory_family.course_group_id)
    package_course_ids = [
        str(course_id) for course_id in prepared.inventory_offer.package_course_ids
    ]
    source_generation_id = str(
        prepared.inventory_offer.package_description_generation_id or ""
    )
    source_generated_text_hash = str(
        prepared.inventory_offer.package_description_generated_text_hash or ""
    )
    before_snapshot = {
        "special_offer": {
            "special_offer_id": special_offer_id,
            "teacher_id": str(prepared.inventory_offer.teacher_id),
            "course_group_id": course_group_id,
            "lifecycle_status": prepared.inventory_offer.lifecycle_status,
            "product_title": prepared.inventory_offer.title,
            "product_tagline": prepared.inventory_offer.product_tagline,
            "product_description_hash": (
                prepared.inventory_offer.product_description_hash
            ),
            "state_hash": None,
            "prepared_current": prepared.inventory_offer.prepared_current,
            "stripe_product_id": prepared.inventory_offer.stripe_product_id,
            "active_stripe_price_id": prepared.inventory_offer.active_stripe_price_id,
            "sellable": prepared.inventory_offer.sellable,
            "checkout_ready": prepared.inventory_offer.checkout_ready,
        },
        "source_package_description": {
            "generation_id": source_generation_id,
            "generated_text_hash": source_generated_text_hash,
            "product_field_current": (
                prepared.inventory_offer.package_description_product_field_current
            ),
        },
        "package": {
            "course_ids": package_course_ids,
            "course_titles": list(prepared.inventory_offer.package_course_titles),
            "course_group_ids": [
                str(course_group_id)
                for course_group_id in prepared.inventory_offer.package_course_group_ids
            ],
            "contains_intro_course": prepared.inventory_offer.contains_intro_course,
            "contains_wrong_family_course": (
                prepared.inventory_offer.contains_wrong_family_course
            ),
        },
    }
    source_evidence = {
        "runtime": "canonical_family_offer_preparation_execute",
        "action_type": "GENERATE_OPENAI_PRODUCT_SUMMARY",
        "ratification_classification": family_plan_classification(prepared),
        "plan_digest": plan_digest,
        "action": prepared.action.model_dump(mode="json"),
        "course_group_id": course_group_id,
        "special_offer_id": special_offer_id,
        "source_package_description_generation_id": source_generation_id,
        "source_generated_text_hash": source_generated_text_hash,
        "max_length": (
            product_summary_prompt_service.MAX_PRODUCT_SUMMARY_CHARACTERS
        ),
        "language": "sv-SE",
        "operator_subject_id": operator_subject_id,
        "operator_reason": operator_reason,
        "candidate_evidence": prepared.action.source_evidence,
    }
    return {
        "course_group_id": course_group_id,
        "special_offer_id": special_offer_id,
        "teacher_id": str(prepared.inventory_offer.teacher_id),
        "package_course_ids": package_course_ids,
        "source_package_description_generation_id": source_generation_id,
        "source_generated_text_hash": source_generated_text_hash,
        "max_length": product_summary_prompt_service.MAX_PRODUCT_SUMMARY_CHARACTERS,
        "before_snapshot": before_snapshot,
        "source_evidence": source_evidence,
        "operator_subject_id": operator_subject_id,
        "operator_reason": operator_reason,
    }


def _product_summary_approval_payload(
    prepared: _PreparedProductSummaryApprovalAction,
    *,
    plan_digest: str,
    operator_subject_id: str,
    operator_reason: str,
) -> dict[str, Any]:
    special_offer_id = str(prepared.inventory_offer.special_offer_id)
    course_group_id = str(prepared.inventory_family.course_group_id)
    generation_id = str(prepared.inventory_offer.product_summary_generation_id or "")
    generated_summary_hash = str(
        prepared.inventory_offer.product_summary_generated_text_hash or ""
    )
    source_generation_id = str(
        prepared.inventory_offer.package_description_generation_id or ""
    )
    source_generated_text_hash = str(
        prepared.inventory_offer.package_description_generated_text_hash or ""
    )
    previous_product_description_hash = (
        prepared.inventory_offer.product_description_hash
    )
    idempotency_key_hash = _sha256_payload(
        {
            "authority": (
                "canonical_family_offer_approve_product_summary_as_product_description"
            ),
            "plan_digest": plan_digest,
            "action_id": prepared.action.action_id,
            "course_group_id": course_group_id,
            "special_offer_id": special_offer_id,
            "product_summary_generation_id": generation_id,
            "product_summary_hash": generated_summary_hash,
            "previous_product_description_hash": previous_product_description_hash,
        }
    )
    before_snapshot = {
        "special_offer": {
            "special_offer_id": special_offer_id,
            "teacher_id": str(prepared.inventory_offer.teacher_id),
            "course_group_id": course_group_id,
            "lifecycle_status": prepared.inventory_offer.lifecycle_status,
            "product_title": prepared.inventory_offer.title,
            "product_tagline": prepared.inventory_offer.product_tagline,
            "product_description_hash": previous_product_description_hash,
            "prepared_current": prepared.inventory_offer.prepared_current,
            "stripe_product_id": prepared.inventory_offer.stripe_product_id,
            "active_stripe_price_id": prepared.inventory_offer.active_stripe_price_id,
            "active_price_mapped": prepared.inventory_offer.active_price_mapped,
            "provider_price_mapping_exists": (
                prepared.inventory_offer.provider_price_mapping_exists
            ),
            "sellable": prepared.inventory_offer.sellable,
            "checkout_ready": prepared.inventory_offer.checkout_ready,
        },
        "product_summary": {
            "product_summary_generation_id": generation_id,
            "generated_summary_hash": generated_summary_hash,
            "generated_summary_length": (
                prepared.inventory_offer.product_summary_generated_text_length
            ),
            "generation_complete": (
                prepared.inventory_offer.product_summary_generation_complete
            ),
            "audit_id": (
                str(prepared.inventory_offer.product_summary_audit_id)
                if prepared.inventory_offer.product_summary_audit_id is not None
                else None
            ),
            "audit_action_id": (
                prepared.inventory_offer.product_summary_audit_action_id
            ),
            "audit_plan_digest": (
                prepared.inventory_offer.product_summary_audit_plan_digest
            ),
            "audit_idempotency_key_hash": (
                prepared.inventory_offer.product_summary_audit_idempotency_key_hash
            ),
        },
        "source_package_description": {
            "generation_id": source_generation_id or None,
            "generated_text_hash": source_generated_text_hash or None,
            "product_field_current": (
                prepared.inventory_offer.package_description_product_field_current
            ),
        },
    }
    source_evidence = {
        "runtime": "canonical_family_offer_preparation_execute",
        "action_type": "APPROVE_PRODUCT_SUMMARY_AS_PRODUCT_DESCRIPTION",
        "ratification_classification": family_plan_classification(prepared),
        "plan_digest": plan_digest,
        "action": prepared.action.model_dump(mode="json"),
        "course_group_id": course_group_id,
        "special_offer_id": special_offer_id,
        "product_summary_generation_id": generation_id,
        "product_summary_hash": generated_summary_hash,
        "source_package_description_generation_id": source_generation_id or None,
        "source_generated_text_hash": source_generated_text_hash or None,
        "operator_subject_id": operator_subject_id,
        "operator_reason": operator_reason,
        "candidate_evidence": prepared.action.source_evidence,
    }
    return {
        "course_group_id": course_group_id,
        "special_offer_id": special_offer_id,
        "teacher_id": str(prepared.inventory_offer.teacher_id),
        "product_summary_generation_id": generation_id,
        "product_summary_hash": generated_summary_hash,
        "product_summary_generated_text_length": (
            prepared.inventory_offer.product_summary_generated_text_length
        ),
        "source_package_description_generation_id": source_generation_id,
        "source_generated_text_hash": source_generated_text_hash,
        "previous_product_description_hash": previous_product_description_hash,
        "before_snapshot": before_snapshot,
        "source_evidence": source_evidence,
        "idempotency_key_hash": idempotency_key_hash,
        "advisory_lock_key": _signed_advisory_lock_key(idempotency_key_hash),
        "operator_subject_id": operator_subject_id,
        "operator_reason": operator_reason,
    }


def _stripe_product_payload(
    prepared: _PreparedStripeProductAction,
    *,
    stripe_product_id: str,
    plan_digest: str,
    operator_subject_id: str,
    operator_reason: str,
) -> dict[str, Any]:
    special_offer_id = str(prepared.inventory_offer.special_offer_id)
    course_group_id = str(prepared.inventory_family.course_group_id)
    provider_idempotency_key = _special_offer_product_idempotency_key(special_offer_id)
    evidence = {
        "runtime": "canonical_family_offer_preparation_execute",
        "plan_digest": plan_digest,
        "action": prepared.action.model_dump(mode="json"),
        "course_group_id": course_group_id,
        "special_offer_id": special_offer_id,
        "stripe_product_id": stripe_product_id,
        "provider_idempotency_key_hash": _sha256_payload(provider_idempotency_key),
        "operator_subject_id": operator_subject_id,
        "operator_reason": operator_reason,
    }
    before_snapshot = {
        "special_offer": {
            "special_offer_id": special_offer_id,
            "teacher_id": str(prepared.inventory_offer.teacher_id),
            "course_group_id": course_group_id,
            "lifecycle_status": prepared.inventory_offer.lifecycle_status,
            "sellable": prepared.inventory_offer.sellable,
            "prepared_current": prepared.inventory_offer.prepared_current,
            "checkout_ready": prepared.inventory_offer.checkout_ready,
            "stripe_product_id": prepared.inventory_offer.stripe_product_id,
            "active_stripe_price_id": prepared.inventory_offer.active_stripe_price_id,
            "stripe_product_mapped": prepared.inventory_offer.stripe_product_mapped,
            "active_price_mapped": prepared.inventory_offer.active_price_mapped,
        }
    }
    return {
        "course_group_id": course_group_id,
        "special_offer_id": special_offer_id,
        "teacher_id": str(prepared.inventory_offer.teacher_id),
        "stripe_product_id": stripe_product_id,
        "before_snapshot": before_snapshot,
        "source_evidence": evidence,
        "idempotency_key_hash": _sha256_payload(
            {
                "authority": (
                    "canonical_family_offer_preparation_execute_create_stripe_product"
                ),
                "plan_digest": plan_digest,
                "action_id": prepared.action.action_id,
                "course_group_id": course_group_id,
                "special_offer_id": special_offer_id,
                "stripe_product_id": stripe_product_id,
            }
        ),
        "provider_idempotency_key_hash": _sha256_payload(provider_idempotency_key),
        "operator_subject_id": operator_subject_id,
    }


def _stripe_price_payload(
    prepared: _PreparedStripePriceAction,
    *,
    plan_digest: str,
    operator_subject_id: str,
    operator_reason: str,
) -> dict[str, Any]:
    special_offer_id = str(prepared.inventory_offer.special_offer_id)
    course_group_id = str(prepared.inventory_family.course_group_id)
    stripe_product_id = str(prepared.inventory_offer.stripe_product_id or "").strip()
    price_amount_cents = int(prepared.inventory_offer.price_amount_cents or 0)
    price_currency = str(prepared.inventory_offer.price_currency or "").strip().lower()
    state_hash = str(prepared.inventory_offer.state_hash or "").strip()
    provider_idempotency_key = _special_offer_price_idempotency_key(
        special_offer_id=special_offer_id,
        product_id=stripe_product_id,
        amount_cents=price_amount_cents,
        price_currency=price_currency,
        state_hash=state_hash,
    )
    idempotency_material = {
        "authority": "canonical_family_offer_create_stripe_price",
        "plan_digest": plan_digest,
        "action_id": prepared.action.action_id,
        "course_group_id": course_group_id,
        "special_offer_id": special_offer_id,
        "stripe_product_id": stripe_product_id,
        "price_amount_cents": price_amount_cents,
        "price_currency": price_currency,
        "state_hash": state_hash,
    }
    idempotency_key_hash = _sha256_payload(idempotency_material)
    before_snapshot = {
        "special_offer": {
            "special_offer_id": special_offer_id,
            "teacher_id": str(prepared.inventory_offer.teacher_id),
            "course_group_id": course_group_id,
            "lifecycle_status": prepared.inventory_offer.lifecycle_status,
            "sellable": prepared.inventory_offer.sellable,
            "prepared_current": prepared.inventory_offer.prepared_current,
            "checkout_ready": prepared.inventory_offer.checkout_ready,
            "stripe_product_id": prepared.inventory_offer.stripe_product_id,
            "active_stripe_price_id": prepared.inventory_offer.active_stripe_price_id,
            "price_amount_cents": prepared.inventory_offer.price_amount_cents,
            "price_currency": prepared.inventory_offer.price_currency,
            "state_hash": prepared.inventory_offer.state_hash,
            "product_description_hash": prepared.inventory_offer.product_description_hash,
            "active_price_mapped": prepared.inventory_offer.active_price_mapped,
            "provider_price_mapping_exists": (
                prepared.inventory_offer.provider_price_mapping_exists
            ),
        }
    }
    source_evidence = {
        "runtime": "canonical_family_offer_preparation_execute",
        "action_type": "CREATE_STRIPE_PRICE",
        "plan_digest": plan_digest,
        "action": prepared.action.model_dump(mode="json"),
        "course_group_id": course_group_id,
        "special_offer_id": special_offer_id,
        "stripe_product_id": stripe_product_id,
        "price_amount_cents": price_amount_cents,
        "price_currency": price_currency,
        "state_hash": state_hash,
        "provider_idempotency_key_hash": _sha256_payload(provider_idempotency_key),
        "idempotency_key_hash": idempotency_key_hash,
        "operator_subject_id": operator_subject_id,
        "operator_reason": operator_reason,
        "plan_price_evidence": prepared.action.source_evidence,
    }
    return {
        "course_group_id": course_group_id,
        "special_offer_id": special_offer_id,
        "teacher_id": str(prepared.inventory_offer.teacher_id),
        "stripe_product_id": stripe_product_id,
        "price_amount_cents": price_amount_cents,
        "price_currency": price_currency,
        "state_hash": state_hash,
        "provider_idempotency_key": provider_idempotency_key,
        "provider_idempotency_key_hash": _sha256_payload(provider_idempotency_key),
        "before_snapshot": before_snapshot,
        "source_evidence": source_evidence,
        "idempotency_key_hash": idempotency_key_hash,
        "advisory_lock_key": _signed_advisory_lock_key(idempotency_key_hash),
        "operator_subject_id": operator_subject_id,
        "operator_reason": operator_reason,
    }


def _prepare_special_offer_payload(
    prepared: _PreparedSpecialOfferAction,
    *,
    plan_digest: str,
    operator_subject_id: str,
    operator_reason: str,
) -> dict[str, Any]:
    special_offer_id = str(prepared.inventory_offer.special_offer_id)
    course_group_id = str(prepared.inventory_family.course_group_id)
    stripe_product_id = str(prepared.inventory_offer.stripe_product_id or "").strip()
    price_amount_cents = int(prepared.inventory_offer.price_amount_cents or 0)
    price_currency = str(prepared.inventory_offer.price_currency or "").strip().lower()
    state_hash = str(prepared.inventory_offer.state_hash or "").strip()
    idempotency_material = {
        "authority": "canonical_family_offer_prepare_special_offer",
        "plan_digest": plan_digest,
        "action_id": prepared.action.action_id,
        "course_group_id": course_group_id,
        "special_offer_id": special_offer_id,
        "stripe_product_id": stripe_product_id,
        "price_amount_cents": price_amount_cents,
        "price_currency": price_currency,
        "state_hash": state_hash,
    }
    idempotency_key_hash = _sha256_payload(idempotency_material)
    before_snapshot = {
        "special_offer": {
            "special_offer_id": special_offer_id,
            "teacher_id": str(prepared.inventory_offer.teacher_id),
            "course_group_id": course_group_id,
            "lifecycle_status": prepared.inventory_offer.lifecycle_status,
            "sellable": prepared.inventory_offer.sellable,
            "prepared_current": prepared.inventory_offer.prepared_current,
            "checkout_ready": prepared.inventory_offer.checkout_ready,
            "stripe_product_id": prepared.inventory_offer.stripe_product_id,
            "active_stripe_price_id": prepared.inventory_offer.active_stripe_price_id,
            "price_amount_cents": prepared.inventory_offer.price_amount_cents,
            "price_currency": prepared.inventory_offer.price_currency,
            "state_hash": prepared.inventory_offer.state_hash,
            "product_description_hash": prepared.inventory_offer.product_description_hash,
            "product_summary_product_field_current": (
                prepared.inventory_offer.product_summary_product_field_current
            ),
            "image_current": prepared.inventory_offer.image_current,
            "provider_price_mapping_exists": (
                prepared.inventory_offer.provider_price_mapping_exists
            ),
            "active_price_mapped": prepared.inventory_offer.active_price_mapped,
        }
    }
    source_evidence = {
        "runtime": "canonical_family_offer_preparation_execute",
        "action_type": "PREPARE_SPECIAL_OFFER",
        "plan_digest": plan_digest,
        "action": prepared.action.model_dump(mode="json"),
        "course_group_id": course_group_id,
        "special_offer_id": special_offer_id,
        "stripe_product_id": stripe_product_id,
        "price_amount_cents": price_amount_cents,
        "price_currency": price_currency,
        "state_hash": state_hash,
        "idempotency_key_hash": idempotency_key_hash,
        "operator_subject_id": operator_subject_id,
        "operator_reason": operator_reason,
        "plan_prepare_evidence": prepared.action.source_evidence,
    }
    return {
        "course_group_id": course_group_id,
        "special_offer_id": special_offer_id,
        "teacher_id": str(prepared.inventory_offer.teacher_id),
        "stripe_product_id": stripe_product_id,
        "price_amount_cents": price_amount_cents,
        "price_currency": price_currency,
        "state_hash": state_hash,
        "before_snapshot": before_snapshot,
        "source_evidence": source_evidence,
        "idempotency_key_hash": idempotency_key_hash,
        "advisory_lock_key": _signed_advisory_lock_key(idempotency_key_hash),
        "operator_subject_id": operator_subject_id,
        "operator_reason": operator_reason,
    }


def _prepare_special_offer_action_result(
    *,
    prepare_payload: dict[str, Any],
    prepare_row: dict[str, Any],
) -> CanonicalFamilyOfferPreparationExecuteActionResult:
    source = dict(prepare_payload.get("source_evidence") or {})
    action = dict(source.get("action") or {})
    return CanonicalFamilyOfferPreparationExecuteActionResult(
        action_id=str(action.get("action_id") or ""),
        action_type="PREPARE_SPECIAL_OFFER",
        course_group_id=UUID(str(prepare_payload["course_group_id"])),
        special_offer_id=UUID(str(prepare_payload["special_offer_id"])),
        package_id=UUID(str(prepare_payload["special_offer_id"])),
        stripe_product_id=str(prepare_row["stripe_product_id"]),
        stripe_price_id=str(prepare_row["stripe_price_id"]),
        price_amount_cents=int(prepare_row["price_amount_cents"]),
        price_currency=str(prepare_row["price_currency"]),
        state_hash=str(prepare_row["state_hash"]),
        idempotency_key_hash=str(prepare_row["idempotency_key_hash"]),
        result="updated" if bool(prepare_row.get("updated")) else "already_current",
    )


def _key_art_composite_action_result(
    *,
    composite_payload: dict[str, Any],
    composite_row: dict[str, Any],
) -> CanonicalFamilyOfferPreparationExecuteActionResult:
    source = dict(composite_payload.get("source_evidence") or {})
    action = dict(source.get("action") or {})
    return CanonicalFamilyOfferPreparationExecuteActionResult(
        action_id=str(action.get("action_id") or ""),
        action_type="GENERATE_KEY_ART_COMPOSITE",
        course_group_id=UUID(str(composite_payload["course_group_id"])),
        special_offer_id=UUID(str(composite_payload["special_offer_id"])),
        package_id=UUID(str(composite_payload["special_offer_id"])),
        key_art_generation_id=UUID(str(composite_row["source_art_generation_id"])),
        key_art_composite_output_id=UUID(str(composite_row["output_id"])),
        key_art_composite_media_asset_id=UUID(str(composite_row["media_asset_id"])),
        key_art_composite_source_count=int(composite_row.get("source_count") or 0),
        key_art_composite_attempt_id=(
            UUID(str(composite_row["attempt_id"]))
            if composite_row.get("attempt_id") is not None
            else None
        ),
        state_hash=str(composite_row["state_hash"]),
        idempotency_key_hash=str(composite_row["idempotency_key_hash"]),
        result="created" if bool(composite_row.get("created")) else "already_exists",
    )


def _post_verification(
    *,
    before_snapshots: dict[str, dict[str, Any]],
    after_snapshots: dict[str, dict[str, Any]],
    post_context: CanonicalFamilyOfferPreparationExecutionContext,
    results: list[CanonicalFamilyOfferPreparationExecuteActionResult],
) -> CanonicalFamilyOfferPreparationPostVerification:
    deltas = {
        table: int(after_snapshots.get(table, {}).get("row_count") or 0)
        - int(before_snapshots.get(table, {}).get("row_count") or 0)
        for table in sorted(set(before_snapshots) | set(after_snapshots))
    }
    unchanged = before_snapshots == after_snapshots
    exactly_one = True
    points_to_expected = True
    dry_run = True
    no_duplicates = True
    products_mapped = True
    products_have_identity = True
    prices_mapped = True
    prices_leave_offer_unprepared = True
    prepared_offers_match_current_state = True
    prepared_offers_use_mapped_price = True
    prepared_offers_leave_runtime_unbound = True
    clones_exist = True
    clones_are_draft = True
    clones_have_premium_package = True
    clones_have_no_stripe_or_binding = True
    sources_remain_archived = True
    descriptions_match_product_field = True
    generated_descriptions_have_evidence = True
    generated_descriptions_leave_runtime_state_unchanged = True
    generated_product_summaries_have_evidence = True
    generated_product_summaries_leave_runtime_state_unchanged = True
    current_description_bindings_point_to_generation = True
    generated_images_have_evidence = True
    generated_images_leave_runtime_state_unchanged = True
    current_key_art_bindings_point_to_generation = True
    generated_key_art_composites_current = True
    generated_key_art_composites_leave_runtime_state_unchanged = True
    has_binding_result = False
    for result in results:
        if result.action_type == "GENERATE_OPENAI_IMAGE":
            generated_images_have_evidence = (
                generated_images_have_evidence
                and result.key_art_generation_id is not None
                and result.key_art_source_media_asset_id is not None
                and result.key_art_moderation_event_id is not None
                and bool(result.key_art_source_media_content_hash)
                and bool(result.key_art_input_hash)
                and bool(result.key_art_prompt_hash)
                and bool(result.key_art_provider)
                and bool(result.key_art_model)
                and bool(result.key_art_provider_generation_id)
            )
            generated_images_leave_runtime_state_unchanged = (
                generated_images_leave_runtime_state_unchanged and unchanged
            )
            continue
        if result.action_type == "APPROVE_KEY_ART_GENERATION_CURRENT":
            family = _inventory_family(
                post_context.inventory,
                course_group_id=str(result.course_group_id),
            )
            offer = _inventory_offer(
                family,
                special_offer_id=str(result.special_offer_id),
            )
            current_key_art_bindings_point_to_generation = (
                current_key_art_bindings_point_to_generation
                and offer.key_art_current_generation_id == result.key_art_generation_id
                and offer.key_art_current_source_media_asset_id
                == result.key_art_source_media_asset_id
                and offer.key_art_current_moderation_status == "approved"
                and result.key_art_binding_event_id is not None
            )
            generated_key_art_composites_leave_runtime_state_unchanged = (
                generated_key_art_composites_leave_runtime_state_unchanged
                and not [
                    binding
                    for binding in family.binding_summary.bindings
                    if binding.binding_state == "active"
                ]
            )
            continue
        if result.action_type == "GENERATE_KEY_ART_COMPOSITE":
            family = _inventory_family(
                post_context.inventory,
                course_group_id=str(result.course_group_id),
            )
            offer = _inventory_offer(
                family,
                special_offer_id=str(result.special_offer_id),
            )
            generated_key_art_composites_current = (
                generated_key_art_composites_current
                and offer.image_current
                and offer.composite_output_id == result.key_art_composite_output_id
                and offer.composite_media_asset_id
                == result.key_art_composite_media_asset_id
                and offer.composite_source_art_generation_id
                == result.key_art_generation_id
                and offer.composite_state_hash == result.state_hash
                and result.key_art_composite_source_count is not None
                and result.key_art_composite_source_count > 0
            )
            generated_key_art_composites_leave_runtime_state_unchanged = (
                generated_key_art_composites_leave_runtime_state_unchanged
                and not [
                    binding
                    for binding in family.binding_summary.bindings
                    if binding.binding_state == "active"
                ]
                and not offer.sellable
                and not offer.prepared_current
            )
            continue
        if result.action_type == "GENERATE_OPENAI_DESCRIPTION":
            generated_descriptions_have_evidence = (
                generated_descriptions_have_evidence
                and result.package_description_generation_id is not None
                and result.package_description_moderation_event_id is not None
                and bool(result.package_description_generated_text_hash)
                and bool(result.package_description_input_hash)
                and bool(result.package_description_prompt_hash)
                and bool(result.package_description_provider)
                and bool(result.package_description_model)
                and bool(result.package_description_provider_generation_id)
            )
            generated_descriptions_leave_runtime_state_unchanged = (
                generated_descriptions_leave_runtime_state_unchanged and unchanged
            )
            continue
        if result.action_type == "GENERATE_OPENAI_PRODUCT_SUMMARY":
            generated_product_summaries_have_evidence = (
                generated_product_summaries_have_evidence
                and result.product_summary_generation_id is not None
                and bool(result.product_summary_generated_text_hash)
                and result.product_summary_generated_text_length is not None
                and 1 <= result.product_summary_generated_text_length <= 600
                and result.product_summary_max_length == 600
                and bool(result.product_summary_input_hash)
                and bool(result.product_summary_prompt_hash)
                and bool(result.product_summary_provider)
                and bool(result.product_summary_model)
                and bool(result.product_summary_provider_generation_id)
                and result.source_package_description_generation_id is not None
                and bool(result.source_package_description_generated_text_hash)
            )
            generated_product_summaries_leave_runtime_state_unchanged = (
                generated_product_summaries_leave_runtime_state_unchanged
                and unchanged
            )
            continue
        if result.action_type == "APPROVE_PRODUCT_SUMMARY_AS_PRODUCT_DESCRIPTION":
            family = _inventory_family(
                post_context.inventory,
                course_group_id=str(result.course_group_id),
            )
            offer = _inventory_offer(
                family,
                special_offer_id=str(result.special_offer_id),
            )
            hash_matches = (
                bool(result.new_product_description_hash)
                and offer.product_description_hash == result.new_product_description_hash
                and result.new_product_description_hash
                == result.product_summary_generated_text_hash
                and offer.product_summary_product_field_current
            )
            state_changed_when_updated = (
                result.result != "updated"
                or (
                    bool(result.old_state_hash)
                    and bool(result.new_state_hash)
                    and result.old_state_hash != result.new_state_hash
                )
            )
            descriptions_match_product_field = (
                descriptions_match_product_field
                and hash_matches
                and state_changed_when_updated
            )
            continue
        if result.action_type == "APPROVE_PACKAGE_DESCRIPTION_GENERATION_CURRENT":
            family = _inventory_family(
                post_context.inventory,
                course_group_id=str(result.course_group_id),
            )
            offer = _inventory_offer(
                family,
                special_offer_id=str(result.special_offer_id),
            )
            current_description_bindings_point_to_generation = (
                current_description_bindings_point_to_generation
                and offer.package_description_generation_id
                == result.package_description_generation_id
                and offer.package_description_generated_text_hash
                == result.package_description_generated_text_hash
                and result.package_description_binding_event_id is not None
            )
            continue
        if result.action_type == "CREATE_STRIPE_PRODUCT":
            family = _inventory_family(
                post_context.inventory,
                course_group_id=str(result.course_group_id),
            )
            offer = _inventory_offer(
                family,
                special_offer_id=str(result.special_offer_id),
            )
            products_mapped = (
                products_mapped
                and offer.stripe_product_id == result.stripe_product_id
                and offer.stripe_product_mapped
            )
            products_have_identity = products_have_identity and bool(
                result.stripe_product_id
            )
            continue
        if result.action_type == "CREATE_STRIPE_PRICE":
            family = _inventory_family(
                post_context.inventory,
                course_group_id=str(result.course_group_id),
            )
            offer = _inventory_offer(
                family,
                special_offer_id=str(result.special_offer_id),
            )
            prices_mapped = (
                prices_mapped
                and offer.stripe_product_id == result.stripe_product_id
                and offer.provider_price_mapping_exists
                and result.stripe_price_id is not None
                and offer.state_hash == result.state_hash
                and offer.price_amount_cents == result.price_amount_cents
                and offer.price_currency == result.price_currency
            )
            prices_leave_offer_unprepared = (
                prices_leave_offer_unprepared
                and offer.active_stripe_price_id is None
                and not offer.active_price_mapped
                and not offer.prepared_current
                and not offer.sellable
                and not offer.checkout_ready
            )
            continue
        if result.action_type == "PREPARE_SPECIAL_OFFER":
            family = _inventory_family(
                post_context.inventory,
                course_group_id=str(result.course_group_id),
            )
            offer = _inventory_offer(
                family,
                special_offer_id=str(result.special_offer_id),
            )
            prepared_offers_match_current_state = (
                prepared_offers_match_current_state
                and offer.prepared_current
                and offer.state_hash == result.state_hash
                and offer.sellable
            )
            prepared_offers_use_mapped_price = (
                prepared_offers_use_mapped_price
                and offer.stripe_product_id == result.stripe_product_id
                and offer.active_stripe_price_id == result.stripe_price_id
                and offer.provider_price_mapping_exists
                and offer.active_price_mapped
                and offer.price_amount_cents == result.price_amount_cents
                and offer.price_currency == result.price_currency
            )
            active_bindings = [
                binding
                for binding in family.binding_summary.bindings
                if binding.binding_state == "active"
            ]
            prepared_offers_leave_runtime_unbound = (
                prepared_offers_leave_runtime_unbound
                and not active_bindings
            )
            continue
        if result.action_type == "CREATE_SPECIAL_OFFER":
            family = _inventory_family(
                post_context.inventory,
                course_group_id=str(result.course_group_id),
            )
            try:
                created_offer = _inventory_offer(
                    family,
                    special_offer_id=str(result.special_offer_id),
                )
            except CanonicalFamilyOfferPreparationExecuteError:
                clones_exist = False
                clones_are_draft = False
                clones_have_premium_package = False
                clones_have_no_stripe_or_binding = False
            else:
                clones_are_draft = (
                    clones_are_draft
                    and str(created_offer.lifecycle_status or "").strip().lower()
                    == "draft"
                    and not created_offer.sellable
                    and not created_offer.checkout_ready
                    and not created_offer.prepared_current
                )
                package_group_ids = [
                    str(item) for item in created_offer.package_course_group_ids
                ]
                premium_ids = {
                    str(course.course_id)
                    for course in family.premium_purchase_courses
                }
                package_ids = [
                    str(course_id) for course_id in created_offer.package_course_ids
                ]
                clones_have_premium_package = (
                    clones_have_premium_package
                    and bool(package_ids)
                    and not created_offer.contains_intro_course
                    and not created_offer.contains_wrong_family_course
                    and package_group_ids == [str(family.course_group_id)]
                    and all(course_id in premium_ids for course_id in package_ids)
                )
                created_bindings = [
                    binding
                    for binding in family.binding_summary.bindings
                    if binding.special_offer_id == result.special_offer_id
                ]
                clones_have_no_stripe_or_binding = (
                    clones_have_no_stripe_or_binding
                    and not created_offer.stripe_product_id
                    and not created_offer.active_stripe_price_id
                    and not created_offer.stripe_product_mapped
                    and not created_offer.active_price_mapped
                    and not created_bindings
                )
            continue
        if result.action_type == "CLONE_SPECIAL_OFFER":
            family = _inventory_family(
                post_context.inventory,
                course_group_id=str(result.course_group_id),
            )
            try:
                clone_offer = _inventory_offer(
                    family,
                    special_offer_id=str(result.special_offer_id),
                )
            except CanonicalFamilyOfferPreparationExecuteError:
                clones_exist = False
                clones_are_draft = False
                clones_have_premium_package = False
                clones_have_no_stripe_or_binding = False
            else:
                clones_are_draft = (
                    clones_are_draft
                    and str(clone_offer.lifecycle_status or "").strip().lower()
                    == "draft"
                    and not clone_offer.sellable
                    and not clone_offer.checkout_ready
                    and not clone_offer.prepared_current
                )
                package_group_ids = [str(item) for item in clone_offer.package_course_group_ids]
                premium_ids = {
                    str(course.course_id) for course in family.premium_purchase_courses
                }
                package_ids = [str(course_id) for course_id in clone_offer.package_course_ids]
                clones_have_premium_package = (
                    clones_have_premium_package
                    and bool(package_ids)
                    and not clone_offer.contains_intro_course
                    and not clone_offer.contains_wrong_family_course
                    and package_group_ids == [str(family.course_group_id)]
                    and all(course_id in premium_ids for course_id in package_ids)
                )
                clone_bindings = [
                    binding
                    for binding in family.binding_summary.bindings
                    if binding.special_offer_id == result.special_offer_id
                ]
                clones_have_no_stripe_or_binding = (
                    clones_have_no_stripe_or_binding
                    and not clone_offer.stripe_product_id
                    and not clone_offer.active_stripe_price_id
                    and not clone_offer.stripe_product_mapped
                    and not clone_offer.active_price_mapped
                    and not clone_bindings
                )
            source_id = result.source_archived_special_offer_id
            if source_id is None:
                sources_remain_archived = False
            else:
                try:
                    source_offer = _inventory_offer(
                        family,
                        special_offer_id=str(source_id),
                    )
                except CanonicalFamilyOfferPreparationExecuteError:
                    sources_remain_archived = False
                else:
                    sources_remain_archived = (
                        sources_remain_archived
                        and str(source_offer.lifecycle_status or "").strip().lower()
                        == "archived"
                    )
            continue
        has_binding_result = True
        family = _inventory_family(
            post_context.inventory,
            course_group_id=str(result.course_group_id),
        )
        active_bindings = [
            binding
            for binding in family.binding_summary.bindings
            if binding.binding_state == "active"
        ]
        exactly_one = exactly_one and len(active_bindings) == 1
        no_duplicates = no_duplicates and len(active_bindings) <= 1
        if active_bindings:
            binding = active_bindings[0]
            points_to_expected = (
                points_to_expected
                and binding.special_offer_id == result.special_offer_id
            )
            # This check exists to prove that *execute* did not silently promote
            # a binding past dry_run — not to forbid promotion, which now has
            # its own surface (POST /operator/commerce/family-offers/
            # bindings/{id}/rollout). Today CREATE_BINDING cannot replay over an
            # existing active binding (`active_binding_already_exists`), so this
            # branch only ever sees rows this run created and the narrowing is a
            # no-op. It matters the moment UPDATE_BINDING — already named in
            # _BINDING_ACTIONS but unimplemented — starts replaying over a
            # deliberately promoted binding.
            if result.result == "created":
                dry_run = dry_run and binding.rollout_state == "dry_run"
        else:
            points_to_expected = False
            dry_run = False
    return CanonicalFamilyOfferPreparationPostVerification(
        inventory_reran=True,
        ratification_reran=True,
        preparation_plan_reran=True,
        all_executed_families_have_exactly_one_active_binding=(
            exactly_one if has_binding_result else True
        ),
        all_bindings_point_to_expected_special_offer=(
            points_to_expected if has_binding_result else True
        ),
        all_bindings_rollout_state_dry_run=dry_run if has_binding_result else True,
        no_duplicate_active_bindings=no_duplicates if has_binding_result else True,
        all_executed_stripe_products_mapped_to_expected_offer=products_mapped,
        all_executed_stripe_products_have_provider_identity=products_have_identity,
        all_executed_stripe_prices_mapped_to_expected_state=prices_mapped,
        all_executed_stripe_prices_leave_offer_unprepared=(
            prices_leave_offer_unprepared
        ),
        all_prepared_special_offers_match_current_state=(
            prepared_offers_match_current_state
        ),
        all_prepared_special_offers_use_mapped_price=(
            prepared_offers_use_mapped_price
        ),
        all_prepared_special_offers_leave_runtime_unbound=(
            prepared_offers_leave_runtime_unbound
        ),
        all_cloned_offers_exist=clones_exist,
        all_cloned_offers_are_draft=clones_are_draft,
        all_cloned_offers_have_premium_only_same_family_package=clones_have_premium_package,
        all_cloned_offers_have_no_stripe_or_binding=clones_have_no_stripe_or_binding,
        all_source_archived_offers_remain_archived=sources_remain_archived,
        all_approved_descriptions_match_product_field=descriptions_match_product_field,
        all_generated_descriptions_have_generation_and_moderation=(
            generated_descriptions_have_evidence
        ),
        all_generated_descriptions_leave_runtime_state_unchanged=(
            generated_descriptions_leave_runtime_state_unchanged
        ),
        all_generated_product_summaries_have_evidence=(
            generated_product_summaries_have_evidence
        ),
        all_generated_product_summaries_leave_runtime_state_unchanged=(
            generated_product_summaries_leave_runtime_state_unchanged
        ),
        all_current_description_bindings_point_to_generation=(
            current_description_bindings_point_to_generation
        ),
        all_generated_images_have_generation_media_and_moderation=(
            generated_images_have_evidence
        ),
        all_generated_images_leave_runtime_state_unchanged=(
            generated_images_leave_runtime_state_unchanged
        ),
        all_current_key_art_bindings_point_to_generation=(
            current_key_art_bindings_point_to_generation
        ),
        all_generated_key_art_composites_current=(
            generated_key_art_composites_current
        ),
        all_generated_key_art_composites_leave_runtime_state_unchanged=(
            generated_key_art_composites_leave_runtime_state_unchanged
        ),
        unrelated_table_snapshots_unchanged=unchanged,
        unrelated_table_deltas=deltas,
        resulting_plan_state=post_context.plan.plan_state,
    )


def _post_verification_passed(
    verification: CanonicalFamilyOfferPreparationPostVerification,
) -> bool:
    return (
        verification.inventory_reran
        and verification.ratification_reran
        and verification.preparation_plan_reran
        and verification.all_executed_families_have_exactly_one_active_binding
        and verification.all_bindings_point_to_expected_special_offer
        and verification.all_bindings_rollout_state_dry_run
        and verification.no_duplicate_active_bindings
        and verification.all_executed_stripe_products_mapped_to_expected_offer
        and verification.all_executed_stripe_products_have_provider_identity
        and verification.all_executed_stripe_prices_mapped_to_expected_state
        and verification.all_executed_stripe_prices_leave_offer_unprepared
        and verification.all_prepared_special_offers_match_current_state
        and verification.all_prepared_special_offers_use_mapped_price
        and verification.all_prepared_special_offers_leave_runtime_unbound
        and verification.all_cloned_offers_exist
        and verification.all_cloned_offers_are_draft
        and verification.all_cloned_offers_have_premium_only_same_family_package
        and verification.all_cloned_offers_have_no_stripe_or_binding
        and verification.all_source_archived_offers_remain_archived
        and verification.all_approved_descriptions_match_product_field
        and verification.all_generated_descriptions_have_generation_and_moderation
        and verification.all_generated_descriptions_leave_runtime_state_unchanged
        and verification.all_generated_product_summaries_have_evidence
        and verification.all_generated_product_summaries_leave_runtime_state_unchanged
        and verification.all_current_description_bindings_point_to_generation
        and verification.all_generated_images_have_generation_media_and_moderation
        and verification.all_generated_images_leave_runtime_state_unchanged
        and verification.all_current_key_art_bindings_point_to_generation
        and verification.all_generated_key_art_composites_current
        and verification.all_generated_key_art_composites_leave_runtime_state_unchanged
        and verification.unrelated_table_snapshots_unchanged
    )


def _unrelated_snapshot_tables_for_actions(
    prepared_actions: list[
        _PreparedBindingAction
        | _PreparedStripeProductAction
        | _PreparedStripePriceAction
        | _PreparedSpecialOfferAction
        | _PreparedCloneAction
        | _PreparedDescriptionGenerationAction
        | _PreparedProductSummaryGenerationAction
        | _PreparedProductSummaryApprovalAction
        | _PreparedDescriptionCurrentBindingAction
        | _PreparedKeyArtCurrentBindingAction
        | _PreparedKeyArtCompositeAction
        | _PreparedImageGenerationAction
    ],
) -> tuple[str, ...]:
    allowed_mutations: set[str] = set()
    if any(isinstance(action, _PreparedStripeProductAction) for action in prepared_actions):
        allowed_mutations.update({"special_offers", "billing_logs"})
    if any(isinstance(action, _PreparedStripePriceAction) for action in prepared_actions):
        allowed_mutations.update({"special_offer_stripe_price_mappings", "billing_logs"})
    if any(
        isinstance(action, _PreparedSpecialOfferAction)
        for action in prepared_actions
    ):
        allowed_mutations.update({"special_offers", "billing_logs"})
        allowed_mutations.update({"special_offer_stripe_price_mappings"})
        # PREPARE on the platform's own offer also activates it
        # (draft -> prepared -> active), writing two lifecycle events. Allowed
        # only when the plan is the create_new chain — a teacher offer's
        # prepare writes none, and an unexpected lifecycle event there must
        # keep failing the run.
        if any(
            isinstance(action, _PreparedSpecialOfferAction)
            and action.family_plan.canonical_offer.action == "create_new"
            for action in prepared_actions
        ):
            allowed_mutations.update({"special_offer_lifecycle_events"})
    if any(
        isinstance(action, _PreparedImageGenerationAction)
        for action in prepared_actions
    ):
        allowed_mutations.update(
            {
                "special_offer_key_art_generations",
                "special_offer_key_art_moderation_events",
                "media_assets",
                "billing_logs",
            }
        )
    if any(
        isinstance(action, _PreparedDescriptionGenerationAction)
        for action in prepared_actions
    ):
        allowed_mutations.update(
            {
                "special_offer_package_description_generations",
                "special_offer_package_description_moderation_events",
                "billing_logs",
            }
        )
    if any(
        isinstance(action, _PreparedProductSummaryGenerationAction)
        for action in prepared_actions
    ):
        allowed_mutations.update({"billing_logs"})
    if any(
        isinstance(action, _PreparedProductSummaryApprovalAction)
        for action in prepared_actions
    ):
        allowed_mutations.update({"special_offers", "billing_logs"})
    if any(
        isinstance(action, _PreparedDescriptionCurrentBindingAction)
        for action in prepared_actions
    ):
        allowed_mutations.update(
            {
                "special_offer_package_description_binding_events",
                "billing_logs",
            }
        )
    if any(
        isinstance(action, _PreparedKeyArtCurrentBindingAction)
        for action in prepared_actions
    ):
        allowed_mutations.update(
            {
                "special_offer_key_art_binding_events",
                "billing_logs",
            }
        )
    if any(
        isinstance(action, _PreparedKeyArtCompositeAction)
        for action in prepared_actions
    ):
        allowed_mutations.update(
            {
                "special_offer_composite_image_outputs",
                "special_offer_composite_image_sources",
                "special_offer_composite_image_attempts",
                "media_assets",
                "billing_logs",
            }
        )
    if any(isinstance(action, _PreparedCloneAction) for action in prepared_actions):
        allowed_mutations.update(
            {
                "special_offers",
                "special_offer_courses",
                "billing_logs",
            }
        )
    for action in prepared_actions:
        if not isinstance(action, _PreparedCreateSpecialOfferAction):
            continue
        allowed_mutations.update(
            {
                "special_offers",
                "special_offer_courses",
                "billing_logs",
            }
        )
        if action.action.source_evidence.get("reuse"):
            allowed_mutations.update(
                {
                    "special_offer_key_art_generations",
                    "special_offer_key_art_moderation_events",
                    "special_offer_key_art_binding_events",
                    "special_offer_package_description_generations",
                    "special_offer_package_description_moderation_events",
                    "special_offer_package_description_binding_events",
                }
            )
    return tuple(
        table
        for table in _UNRELATED_MUTATION_SNAPSHOT_TABLES
        if table not in allowed_mutations
    )


def _product_summary_generation_execution_payload(
    *,
    generation_payload: dict[str, Any],
    package_input: Any,
    prompt_bundle: Any,
    provider: Any,
    offer: dict[str, Any],
    current_package_description: dict[str, Any],
) -> dict[str, Any]:
    provider_name = str(getattr(provider, "provider_name", "") or "").strip()
    provider_model = str(getattr(provider, "provider_model", "") or "").strip()
    provider_model_version = getattr(provider, "provider_model_version", None)
    source_generation_id = str(
        current_package_description.get("generation_id") or ""
    )
    source_generated_text_hash = str(
        current_package_description.get("generated_text_hash") or ""
    )
    prompt_text_hash = _sha256_text(prompt_bundle.prompt_text)
    idempotency_material = {
        "authority": "canonical_family_offer_generate_openai_product_summary",
        "plan_digest": generation_payload["source_evidence"]["plan_digest"],
        "action_id": generation_payload["source_evidence"]["action"]["action_id"],
        "course_group_id": generation_payload["course_group_id"],
        "special_offer_id": generation_payload["special_offer_id"],
        "package_course_ids": generation_payload["package_course_ids"],
        "product_title": str(offer.get("product_title") or "").strip(),
        "product_tagline": str(offer.get("product_tagline") or "").strip(),
        "source_package_description_generation_id": source_generation_id,
        "source_generated_text_hash": source_generated_text_hash,
        "language": package_input.payload.get("runtime_language"),
        "max_length": product_summary_prompt_service.MAX_PRODUCT_SUMMARY_CHARACTERS,
        "input_hash": package_input.input_hash,
        "prompt_template_version": prompt_bundle.template_version,
        "prompt_template_hash": prompt_bundle.template_hash,
        "prompt_text_hash": prompt_text_hash,
        "provider": provider_name,
        "model": provider_model,
        "provider_model_version": provider_model_version,
    }
    idempotency_key_hash = _sha256_payload(idempotency_material)
    generation_id = _deterministic_uuid_from_hash(
        {
            "kind": "canonical_family_offer_product_summary_generation",
            "idempotency_key_hash": idempotency_key_hash,
        }
    )
    return {
        **generation_payload,
        "product_summary_generation_id": generation_id,
        "request_id": f"operator-generate-product-summary:{idempotency_key_hash}",
        "prompt_text_hash": prompt_text_hash,
        "prompt_template_version": prompt_bundle.template_version,
        "prompt_template_hash": prompt_bundle.template_hash,
        "input_hash": package_input.input_hash,
        "provider_name": provider_name,
        "provider_model": provider_model,
        "provider_model_version": provider_model_version,
        "idempotency_material": idempotency_material,
        "idempotency_key_hash": idempotency_key_hash,
        "advisory_lock_key": _signed_advisory_lock_key(idempotency_key_hash),
    }


def _image_generation_execution_payload(
    *,
    generation_payload: dict[str, Any],
    key_art_input: Any,
    prompt_bundle: Any,
    provider: Any,
    offer: dict[str, Any],
) -> dict[str, Any]:
    provider_name = str(getattr(provider, "provider_name", "") or "").strip()
    provider_model = str(getattr(provider, "provider_model", "") or "").strip()
    provider_model_version = getattr(provider, "provider_model_version", None)
    provider_capability = _key_art_provider_capability_metadata(provider)
    reference_manifest = key_art_input.payload.get("course_cover_reference_manifest")
    reference_manifest_hash = _sha256_payload(reference_manifest or {})
    idempotency_material = {
        "authority": "canonical_family_offer_generate_openai_image",
        "plan_digest": generation_payload["source_evidence"]["plan_digest"],
        "action_id": generation_payload["source_evidence"]["action"]["action_id"],
        "course_group_id": generation_payload["course_group_id"],
        "special_offer_id": generation_payload["special_offer_id"],
        "package_course_ids": generation_payload["package_course_ids"],
        "product_title": str(offer.get("product_title") or "").strip(),
        "product_tagline": str(offer.get("product_tagline") or "").strip(),
        "source_art_profile": key_art_input.payload.get("source_art_profile"),
        "source_art_persistence_profile": key_art_input.payload.get(
            "source_art_persistence_profile"
        ),
        "source_art_input_hash": key_art_input.source_art_input_hash,
        "reference_manifest_hash": reference_manifest_hash,
        "prompt_template_version": prompt_bundle.template_version,
        "prompt_template_hash": prompt_bundle.template_hash,
        "prompt_text_hash": _sha256_text(prompt_bundle.prompt_text),
        "negative_prompt_hash": _sha256_text(prompt_bundle.negative_prompt),
        "provider": provider_name,
        "model": provider_model,
        "provider_model_version": provider_model_version,
        "provider_capability": provider_capability,
        # DK-1: the rendered size and quality tier belong to the generation's
        # identity — a house tier change must generate anew, never replay.
        "output_size": getattr(provider, "output_size", None),
        "output_quality": getattr(provider, "output_quality", None),
    }
    idempotency_key_hash = _sha256_payload(idempotency_material)
    generation_id = _deterministic_uuid_from_hash(
        {
            "kind": "canonical_family_offer_key_art_generation",
            "idempotency_key_hash": idempotency_key_hash,
        }
    )
    media_asset_id = _deterministic_uuid_from_hash(
        {
            "kind": "canonical_family_offer_key_art_source_media",
            "idempotency_key_hash": idempotency_key_hash,
        }
    )
    return {
        **generation_payload,
        "generation_id": generation_id,
        "source_media_asset_id": media_asset_id,
        "idempotency_key_hash": idempotency_key_hash,
        "idempotency_material": idempotency_material,
        "provider_capability": provider_capability,
        "reference_manifest_hash": reference_manifest_hash,
        "advisory_lock_key": _signed_advisory_lock_key(idempotency_key_hash),
    }


def _image_generation_execution_row(
    *,
    generation_row: dict[str, Any],
    moderation_row: dict[str, Any],
) -> dict[str, Any]:
    return {
        "generation_id": str(generation_row["id"]),
        "special_offer_id": str(generation_row["special_offer_id"]),
        "source_art_profile": generation_row["source_art_profile"],
        "source_art_input_hash": generation_row["source_art_input_hash"],
        "prompt_template_version": generation_row["prompt_template_version"],
        "prompt_template_hash": generation_row["prompt_template_hash"],
        "provider_name": generation_row["provider_name"],
        "provider_model": generation_row["provider_model"],
        "provider_model_version": generation_row.get("provider_model_version"),
        "provider_generation_id": generation_row["provider_generation_id"],
        "source_media_asset_id": str(generation_row["source_media_asset_id"]),
        "source_media_content_hash": generation_row["source_media_content_hash"],
        "generation_status": generation_row["generation_status"],
        "metadata": generation_row.get("metadata"),
        "moderation_event_id": str(moderation_row["id"]),
        "moderation_status": moderation_row["moderation_status"],
        "moderation_reason_code": moderation_row.get("moderation_reason_code"),
        "moderation_provider": moderation_row.get("moderation_provider"),
        "moderation_provider_version": moderation_row.get(
            "moderation_provider_version"
        ),
        "moderation_payload_hash": moderation_row.get("moderation_payload_hash"),
        "moderation_metadata": moderation_row.get("metadata"),
    }


def _key_art_provider_capability_metadata(provider: Any) -> dict[str, Any]:
    capability_factory = getattr(provider, "campaign_capability", None)
    if not callable(capability_factory):
        return {}
    capability = capability_factory()
    metadata = getattr(capability, "metadata", None)
    if callable(metadata):
        return dict(metadata())
    return {}


def _description_generation_execution_payload(
    *,
    generation_payload: dict[str, Any],
    package_input: Any,
    prompt_bundle: Any,
    provider: Any,
    offer: dict[str, Any],
) -> dict[str, Any]:
    provider_name = str(getattr(provider, "provider_name", "") or "").strip()
    provider_model = str(getattr(provider, "provider_model", "") or "").strip()
    provider_model_version = getattr(provider, "provider_model_version", None)
    idempotency_material = {
        "authority": "canonical_family_offer_generate_openai_description",
        "plan_digest": generation_payload["source_evidence"]["plan_digest"],
        "action_id": generation_payload["source_evidence"]["action"]["action_id"],
        "course_group_id": generation_payload["course_group_id"],
        "special_offer_id": generation_payload["special_offer_id"],
        "package_course_ids": generation_payload["package_course_ids"],
        "product_title": str(offer.get("product_title") or "").strip(),
        "product_tagline": str(offer.get("product_tagline") or "").strip(),
        "runtime_language": package_input.payload.get("runtime_language"),
        "input_hash": package_input.input_hash,
        "prompt_template_version": prompt_bundle.template_version,
        "prompt_template_hash": prompt_bundle.template_hash,
        "prompt_text_hash": _sha256_text(prompt_bundle.prompt_text),
        "provider": provider_name,
        "model": provider_model,
        "provider_model_version": provider_model_version,
        "parent_generation_id": None,
    }
    idempotency_key_hash = _sha256_payload(idempotency_material)
    return {
        **generation_payload,
        "generation_id": _deterministic_uuid_from_hash(
            {
                "kind": "canonical_family_offer_description_generation",
                "idempotency_key_hash": idempotency_key_hash,
            }
        ),
        "request_id": f"operator-generate-description:{idempotency_key_hash}",
        "idempotency_key_hash": idempotency_key_hash,
        "idempotency_material": idempotency_material,
        "advisory_lock_key": _signed_advisory_lock_key(idempotency_key_hash),
    }


def _description_generation_execution_row(
    *,
    generation_row: dict[str, Any],
    moderation_row: dict[str, Any],
) -> dict[str, Any]:
    return {
        "generation_id": str(generation_row["id"]),
        "special_offer_id": str(generation_row["special_offer_id"]),
        "description_profile": generation_row["description_profile"],
        "runtime_language": generation_row["runtime_language"],
        "input_hash": generation_row["input_hash"],
        "prompt_template_version": generation_row["prompt_template_version"],
        "prompt_template_hash": generation_row["prompt_template_hash"],
        "provider_name": generation_row["provider_name"],
        "provider_model": generation_row["provider_model"],
        "provider_model_version": generation_row.get("provider_model_version"),
        "provider_generation_id": generation_row["provider_generation_id"],
        "generated_text": generation_row["generated_text"],
        "generated_text_hash": generation_row["generated_text_hash"],
        "request_id": generation_row.get("request_id"),
        "metadata": generation_row.get("metadata"),
        "moderation_event_id": str(moderation_row["id"]),
        "moderation_status": moderation_row["moderation_status"],
        "moderation_reason_code": moderation_row.get("moderation_reason_code"),
        "moderation_provider": moderation_row.get("moderation_provider"),
        "moderation_provider_version": moderation_row.get(
            "moderation_provider_version"
        ),
        "moderation_payload_hash": moderation_row.get("moderation_payload_hash"),
        "moderation_metadata": moderation_row.get("metadata"),
    }


def _resolve_operator_package_description_provider(provider: Any | None) -> Any:
    if provider is not None:
        return provider
    try:
        resolved = (
            description_provider_service.build_configured_special_offer_package_description_provider()
        )
    except SpecialOfferDomainError as exc:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_description_provider_config_invalid",
            status_code=exc.status_code,
            details={"provider_error": exc.args[0] if exc.args else str(exc)},
        ) from exc
    provider_name = str(getattr(resolved, "provider_name", "") or "").strip().lower()
    if (
        provider_name
        != description_provider_service.OPENAI_PACKAGE_DESCRIPTION_PROVIDER_NAME
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_description_provider_not_openai",
            status_code=503,
            details={"provider": provider_name or None},
        )
    return resolved


def _resolve_operator_product_summary_provider(provider: Any | None) -> Any:
    if provider is not None:
        return provider
    try:
        resolved = (
            product_summary_provider_service.build_configured_special_offer_product_summary_provider()
        )
    except SpecialOfferDomainError as exc:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_product_summary_provider_config_invalid",
            status_code=exc.status_code,
            details={"provider_error": exc.args[0] if exc.args else str(exc)},
        ) from exc
    provider_name = str(getattr(resolved, "provider_name", "") or "").strip().lower()
    if provider_name != product_summary_provider_service.OPENAI_PRODUCT_SUMMARY_PROVIDER_NAME:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_product_summary_provider_not_openai",
            status_code=503,
            details={"provider": provider_name or None},
        )
    return resolved


def _resolve_operator_key_art_provider(provider: Any | None) -> Any:
    if provider is not None:
        return provider
    try:
        resolved = key_art_provider_service.build_configured_special_offer_key_art_provider()
    except SpecialOfferDomainError as exc:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_image_provider_config_invalid",
            status_code=exc.status_code,
            details={"provider_error": exc.args[0] if exc.args else str(exc)},
        ) from exc
    provider_name = str(getattr(resolved, "provider_name", "") or "").strip().lower()
    if provider_name != key_art_provider_service.OPENAI_PROVIDER_NAME:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_image_provider_not_openai",
            status_code=503,
            details={"provider": provider_name or None},
        )
    return resolved


def _special_offer_product_idempotency_key(special_offer_id: str) -> str:
    return f"special_offer:{special_offer_id}:product"


def _special_offer_price_idempotency_key(
    *,
    special_offer_id: str,
    product_id: str,
    amount_cents: int,
    price_currency: str,
    state_hash: str,
) -> str:
    return (
        f"special_offer:{special_offer_id}:price:"
        f"{product_id}:{amount_cents}:{price_currency}:{state_hash}"
    )


def intro_transition_offer_price_minor_units(premium_price_sum_minor: int) -> int:

    if premium_price_sum_minor < 0:
        raise ValueError("premium price sum must not be negative")
    step_one_minor = premium_price_sum_minor * 4 // 5
    return (
        step_one_minor // _ITO_PRICE_FLOOR_MINOR_UNITS
    ) * _ITO_PRICE_FLOOR_MINOR_UNITS


def _ito_qualifying_courses(
    courses: Sequence[CanonicalFamilyOfferCourseProjection],
) -> list[CanonicalFamilyOfferCourseProjection]:

    return [
        course
        for course in courses
        if _text_or_none(course.visibility) == _ITO_PUBLIC_VISIBILITY
        and course.content_ready
    ]


def _deterministic_uuid_from_hash(payload: Any) -> str:
    digest = bytearray(hashlib.sha256(_json_dumps(payload).encode("utf-8")).digest()[:16])
    digest[6] = (digest[6] & 0x0F) | 0x50
    digest[8] = (digest[8] & 0x3F) | 0x80
    return str(UUID(bytes=bytes(digest)))


def _signed_advisory_lock_key(value: str) -> int:
    digest = hashlib.sha256(str(value).encode("utf-8")).digest()
    return int.from_bytes(digest[:8], byteorder="big", signed=True)


def _require_stripe_for_operator_product() -> stripe_mode.StripeContext:
    try:
        context = stripe_mode.resolve_stripe_context()
    except stripe_mode.StripeConfigurationError as exc:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "stripe_product_sync_failed",
            status_code=502,
        ) from exc
    return context


def _require_stripe_for_operator_price() -> stripe_mode.StripeContext:
    try:
        context = stripe_mode.resolve_stripe_context()
    except stripe_mode.StripeConfigurationError as exc:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "stripe_price_sync_failed",
            status_code=502,
        ) from exc
    return context


def _validate_operator_stripe_product(
    product: Any,
    *,
    expected_product_id: str,
    special_offer_id: str,
    teacher_id: str,
) -> None:
    if not isinstance(product, dict) and not hasattr(product, "get"):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "stripe_product_sync_failed",
            status_code=502,
        )
    if str(product.get("id") or "").strip() != expected_product_id:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "stripe_product_sync_failed",
            status_code=502,
        )
    if bool(product.get("deleted")) or product.get("active") is False:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "stripe_product_sync_failed",
            status_code=502,
        )
    metadata = product.get("metadata")
    if not isinstance(metadata, dict):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "stripe_product_sync_failed",
            status_code=502,
        )
    if (
        str(metadata.get("type") or "").strip() != "special_offer"
        or str(metadata.get("special_offer_id") or "").strip() != special_offer_id
        or str(metadata.get("teacher_id") or "").strip() != teacher_id
    ):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "stripe_product_sync_failed",
            status_code=502,
        )


def _validate_operator_stripe_price(
    price: Any,
    *,
    expected_product_id: str,
    expected_amount_cents: int,
    expected_currency: str,
) -> str:
    if not isinstance(price, dict) and not hasattr(price, "get"):
        raise CanonicalFamilyOfferPreparationExecuteError(
            "stripe_price_sync_failed",
            status_code=502,
        )
    price_id = str(price.get("id") or "").strip()
    if not price_id:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "stripe_price_sync_failed",
            status_code=502,
        )
    if bool(price.get("deleted")) or price.get("active") is False:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "stripe_price_sync_failed",
            status_code=502,
        )
    if str(price.get("product") or "").strip() != expected_product_id:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "stripe_price_sync_failed",
            status_code=502,
        )
    if price.get("unit_amount") != expected_amount_cents:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "stripe_price_sync_failed",
            status_code=502,
        )
    if str(price.get("currency") or "").strip().lower() != expected_currency:
        raise CanonicalFamilyOfferPreparationExecuteError(
            "stripe_price_sync_failed",
            status_code=502,
        )
    return price_id


class _StripeProductProvider:
    async def ensure_product(
        self,
        prepared: _PreparedStripeProductAction,
        *,
        idempotency_key: str,
    ) -> _StripeProductProviderResult:
        context = _require_stripe_for_operator_product()
        special_offer_id = str(prepared.inventory_offer.special_offer_id)
        teacher_id = str(prepared.inventory_offer.teacher_id)
        existing_product_id = str(prepared.inventory_offer.stripe_product_id or "").strip()
        if existing_product_id:
            try:
                product = await run_in_threadpool(
                    lambda: stripe_account_guard.call(context, stripe.Product.retrieve, existing_product_id)
                )
            except stripe.error.StripeError as exc:  # type: ignore[attr-defined]
                raise CanonicalFamilyOfferPreparationExecuteError(
                    "stripe_product_sync_failed",
                    status_code=502,
                ) from exc
            _validate_operator_stripe_product(
                product,
                expected_product_id=existing_product_id,
                special_offer_id=special_offer_id,
                teacher_id=teacher_id,
            )
            return _StripeProductProviderResult(
                stripe_product_id=existing_product_id,
                result="already_exists",
            )
        try:
            product = await run_in_threadpool(
                lambda: stripe_account_guard.call(
                    context,
                    stripe.Product.create,
                    name="Aveli Special Offer",
                    metadata={
                        "type": "special_offer",
                        "special_offer_id": special_offer_id,
                        "teacher_id": teacher_id,
                    },
                    idempotency_key=idempotency_key,
                )
            )
        except stripe.error.StripeError as exc:  # type: ignore[attr-defined]
            raise CanonicalFamilyOfferPreparationExecuteError(
                "stripe_product_sync_failed",
                status_code=502,
            ) from exc
        product_id = str(product.get("id") or "").strip()
        if not product_id:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "stripe_product_sync_failed",
                status_code=502,
            )
        return _StripeProductProviderResult(
            stripe_product_id=product_id,
            result="created",
        )


class _StripePriceProvider:
    async def ensure_price(
        self,
        price_payload: dict[str, Any],
    ) -> _StripePriceProviderResult:
        context = _require_stripe_for_operator_price()
        try:
            price = await run_in_threadpool(
                lambda: stripe_account_guard.call(
                    context,
                    stripe.Price.create,
                    product=price_payload["stripe_product_id"],
                    unit_amount=price_payload["price_amount_cents"],
                    currency=price_payload["price_currency"],
                    metadata={
                        "type": "special_offer",
                        "special_offer_id": price_payload["special_offer_id"],
                        "teacher_id": price_payload["teacher_id"],
                        "state_hash": price_payload["state_hash"],
                    },
                    idempotency_key=price_payload["provider_idempotency_key"],
                )
            )
        except stripe.error.StripeError as exc:  # type: ignore[attr-defined]
            raise CanonicalFamilyOfferPreparationExecuteError(
                "stripe_price_sync_failed",
                status_code=502,
            ) from exc
        price_id = _validate_operator_stripe_price(
            price,
            expected_product_id=price_payload["stripe_product_id"],
            expected_amount_cents=price_payload["price_amount_cents"],
            expected_currency=price_payload["price_currency"],
        )
        return _StripePriceProviderResult(
            stripe_price_id=price_id,
            result="created",
        )


def _commerce_terms_stamp_current(
    *,
    offer: Mapping[str, Any],
    mapping: Mapping[str, Any],
) -> bool:
    """V2_0159's commerce truth, read the way the readiness surface reads it."""
    terms = str(offer.get("commerce_terms_hash") or "").strip()
    return (
        len(terms) == 64
        and str(offer.get("prepared_commerce_terms_hash") or "").strip() == terms
        and offer.get("commerce_prepared_at") is not None
        and str(mapping.get("commerce_terms_hash") or "").strip() == terms
    )


class _SqlCanonicalFamilyOfferBindingExecutionRepository:
    async def read_unrelated_table_snapshots(
        self,
        conn: Any | None,
        *,
        table_names: tuple[str, ...] | None = None,
    ) -> dict[str, dict[str, Any]]:
        if conn is None:
            return {}
        snapshots: dict[str, dict[str, Any]] = {}
        for table_name in table_names or _UNRELATED_MUTATION_SNAPSHOT_TABLES:
            query = f"""
                select
                    count(*)::bigint as row_count,
                    coalesce(
                        md5(
                            string_agg(
                                to_jsonb(t)::text,
                                '|'
                                order by to_jsonb(t)::text
                            )
                        ),
                        md5('')
                    ) as row_hash
                from app.{table_name} as t
            """
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(query)
                row = await cur.fetchone()
            snapshots[table_name] = dict(row or {})
        return snapshots

    async def generate_openai_image(
        self,
        conn: Any | None,
        *,
        generation_payload: dict[str, Any],
        key_art_provider: Any | None = None,
        key_art_moderation_service: Any | None = None,
    ) -> dict[str, Any]:
        if conn is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_image_execution_connection_required",
                status_code=500,
            )
        provider = _resolve_operator_key_art_provider(key_art_provider)
        moderation_service = (
            key_art_moderation_service
            or build_configured_special_offer_key_art_moderation_service()
        )
        offer = await self._load_offer_for_image_generation(
            conn,
            generation_payload=generation_payload,
        )
        current_binding = await self._load_current_key_art_binding_for_generation(
            conn,
            generation_payload=generation_payload,
        )
        if current_binding is not None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_image_current_binding_already_exists",
                details={
                    "special_offer_id": generation_payload["special_offer_id"],
                    "generation_id": str(current_binding.get("generation_id") or ""),
                },
            )

        key_art_input = await key_art_input_service.build_special_offer_key_art_input(
            conn,
            special_offer_id=generation_payload["special_offer_id"],
        )
        self._validate_image_generation_input(
            key_art_input=key_art_input,
            generation_payload=generation_payload,
        )
        prompt_bundle = key_art_prompt_service.build_special_offer_key_art_prompt(
            key_art_input
        )
        execution_payload = _image_generation_execution_payload(
            generation_payload=generation_payload,
            key_art_input=key_art_input,
            prompt_bundle=prompt_bundle,
            provider=provider,
            offer=offer,
        )
        await self._lock_image_generation_idempotency_key(
            conn,
            execution_payload=execution_payload,
        )
        existing = await self._load_existing_image_generation_execution(
            conn,
            execution_payload=execution_payload,
        )
        if existing is not None:
            if not str(existing.get("moderation_event_id") or "").strip():
                existing = await self._ensure_image_generation_moderation(
                    conn,
                    execution_payload=execution_payload,
                    key_art_input=key_art_input,
                    prompt_bundle=prompt_bundle,
                    moderation_service=moderation_service,
                    generation_row=existing,
                )
            await self.insert_image_generation_audit(
                conn,
                execution_payload=execution_payload,
                generation_row=existing,
                result="already_exists",
            )
            return {
                **existing,
                "idempotency_key_hash": execution_payload["idempotency_key_hash"],
                "created": False,
            }

        prompt_moderation = moderation_service.check_prompt(
            key_art_input=key_art_input,
            prompt_bundle=prompt_bundle,
        )
        if prompt_moderation is not None and not prompt_moderation.approved:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_image_prompt_blocked",
                details={
                    "special_offer_id": generation_payload["special_offer_id"],
                    "reason_code": prompt_moderation.reason_code,
                },
            )

        reference_images = (
            await key_art_generation_service._load_course_cover_reference_images(
                conn,
                key_art_input=key_art_input,
            )
        )
        requested_row = await key_art_repo.insert_key_art_generation_requested(
            conn,
            generation_id=execution_payload["generation_id"],
            special_offer_id=generation_payload["special_offer_id"],
            source_art_profile=key_art_input.payload["source_art_persistence_profile"],
            source_art_input_hash=key_art_input.source_art_input_hash,
            prompt_template_version=prompt_bundle.template_version,
            prompt_template_hash=prompt_bundle.template_hash,
            provider_name=provider.provider_name,
            provider_model=provider.provider_model,
            provider_model_version=provider.provider_model_version,
            metadata={
                "runtime": "canonical_family_offer_preparation_execute",
                "plan_digest": generation_payload["source_evidence"]["plan_digest"],
                "action_id": generation_payload["source_evidence"]["action"][
                    "action_id"
                ],
                "course_group_id": generation_payload["course_group_id"],
                "prompt_text_hash": _sha256_text(prompt_bundle.prompt_text),
                "negative_prompt_hash": _sha256_text(prompt_bundle.negative_prompt),
                "provider_capability": execution_payload["provider_capability"],
                "reference_manifest_hash": execution_payload[
                    "reference_manifest_hash"
                ],
                "idempotency_key_hash": execution_payload["idempotency_key_hash"],
            },
        )
        provider_result = await provider.generate(
            key_art_input=key_art_input,
            prompt_bundle=prompt_bundle,
            reference_images=reference_images,
        )
        storage_write = await persist_special_offer_key_art_source_bytes(
            special_offer_id=generation_payload["special_offer_id"],
            generation_id=execution_payload["generation_id"],
            source_art_input_hash=key_art_input.source_art_input_hash,
            media_asset_id=execution_payload["source_media_asset_id"],
            image_bytes=provider_result.image_bytes,
        )
        await key_art_repo.insert_key_art_source_media_asset(
            conn,
            storage_write=storage_write,
        )
        await finalize_special_offer_key_art_source_media_ready(
            conn,
            media_asset_id=storage_write.media_asset_id,
            original_object_path=storage_write.original_object_path,
            playback_object_path=storage_write.playback_object_path,
        )
        generation_row = await key_art_repo.mark_key_art_generation_generated(
            conn,
            generation_id=requested_row["id"],
            provider_generation_id=provider_result.provider_generation_id,
            source_media_asset_id=storage_write.media_asset_id,
            source_media_content_hash=storage_write.content_hash,
        )
        moderation_result = moderation_service.moderate_image(
            key_art_input=key_art_input,
            prompt_bundle=prompt_bundle,
            provider_result=provider_result,
        )
        moderation_row = await key_art_repo.insert_key_art_moderation_event(
            conn,
            generation_id=execution_payload["generation_id"],
            moderation_status=moderation_result.moderation_status,
            moderation_reason_code=moderation_result.reason_code,
            moderation_provider=moderation_result.moderation_provider,
            moderation_provider_version=moderation_result.moderation_provider_version,
            moderation_payload_hash=moderation_result.moderation_payload_hash,
            actor_subject_id=generation_payload["operator_subject_id"],
            metadata={
                "runtime": "canonical_family_offer_preparation_execute",
                "plan_digest": generation_payload["source_evidence"]["plan_digest"],
                "action_id": generation_payload["source_evidence"]["action"][
                    "action_id"
                ],
                "moderation": moderation_result.metadata,
                "idempotency_key_hash": execution_payload["idempotency_key_hash"],
            },
        )
        row = _image_generation_execution_row(
            generation_row=generation_row,
            moderation_row=moderation_row,
        )
        await self.insert_image_generation_audit(
            conn,
            execution_payload=execution_payload,
            generation_row=row,
            result="created",
        )
        return {
            **row,
            "idempotency_key_hash": execution_payload["idempotency_key_hash"],
            "created": True,
        }

    async def _load_offer_for_image_generation(
        self,
        conn: Any,
        *,
        generation_payload: dict[str, Any],
    ) -> dict[str, Any]:
        query = """
            select
                id::text as special_offer_id,
                teacher_id::text as teacher_id,
                product_title,
                product_tagline,
                state_hash,
                prepared_state_hash,
                prepared_at,
                stripe_product_id,
                active_stripe_price_id,
                sellable,
                lifecycle_status
            from app.special_offers
            where id = %s::uuid
              and teacher_id = %s::uuid
            for update
            limit 1
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (
                    generation_payload["special_offer_id"],
                    generation_payload["teacher_id"],
                ),
            )
            row = await cur.fetchone()
        if row is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_image_special_offer_not_found",
                status_code=404,
            )
        offer = dict(row)
        if str(offer.get("lifecycle_status") or "").strip().lower() == "archived":
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_image_target_archived",
                details={"special_offer_id": generation_payload["special_offer_id"]},
            )
        if not str(offer.get("product_title") or "").strip():
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_image_product_title_missing",
                details={"special_offer_id": generation_payload["special_offer_id"]},
            )
        if (
            bool(offer.get("sellable"))
            or offer.get("prepared_state_hash") is not None
            or offer.get("prepared_at") is not None
            or offer.get("active_stripe_price_id") is not None
        ):
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_image_stale_runtime_state_exists",
                details={
                    "special_offer_id": generation_payload["special_offer_id"],
                    "sellable": bool(offer.get("sellable")),
                    "prepared_state_hash_present": (
                        offer.get("prepared_state_hash") is not None
                    ),
                    "prepared_at_present": offer.get("prepared_at") is not None,
                    "active_stripe_price_id": offer.get("active_stripe_price_id"),
                },
            )
        return offer

    async def _load_current_key_art_binding_for_generation(
        self,
        conn: Any,
        *,
        generation_payload: dict[str, Any],
    ) -> dict[str, Any] | None:
        query = """
            select
                generation_id::text as generation_id,
                source_media_asset_id::text as source_media_asset_id,
                moderation_status
            from app.special_offer_key_art_current_binding
            where special_offer_id = %s::uuid
            limit 1
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (generation_payload["special_offer_id"],))
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    def _validate_image_generation_input(
        self,
        *,
        key_art_input: Any,
        generation_payload: dict[str, Any],
    ) -> None:
        payload_courses = [
            str(course.get("course_id") or "")
            for course in key_art_input.payload.get("selected_courses", [])
        ]
        if payload_courses != [str(item) for item in generation_payload["package_course_ids"]]:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_image_package_drift",
                details={
                    "special_offer_id": generation_payload["special_offer_id"],
                    "expected_course_ids": generation_payload["package_course_ids"],
                    "actual_course_ids": payload_courses,
                },
            )

    async def _lock_image_generation_idempotency_key(
        self,
        conn: Any,
        *,
        execution_payload: dict[str, Any],
    ) -> None:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                "select pg_advisory_xact_lock(%s)",
                (execution_payload["advisory_lock_key"],),
            )

    async def _load_existing_image_generation_execution(
        self,
        conn: Any,
        *,
        execution_payload: dict[str, Any],
    ) -> dict[str, Any] | None:
        query = """
            with latest_moderation as (
              select distinct on (me.generation_id)
                me.generation_id,
                me.id::text as moderation_event_id,
                me.moderation_status,
                me.moderation_reason_code,
                me.moderation_provider,
                me.moderation_provider_version,
                me.moderation_payload_hash,
                me.metadata as moderation_metadata
              from app.special_offer_key_art_moderation_events as me
              order by me.generation_id, me.event_sequence desc
            )
            select
              g.id::text as generation_id,
              g.special_offer_id::text as special_offer_id,
              g.source_art_profile,
              g.source_art_input_hash,
              g.prompt_template_version,
              g.prompt_template_hash,
              g.provider_name,
              g.provider_model,
              g.provider_model_version,
              g.provider_generation_id,
              g.source_media_asset_id::text as source_media_asset_id,
              g.source_media_content_hash,
              g.generation_status,
              g.metadata,
              lm.moderation_event_id,
              lm.moderation_status,
              lm.moderation_reason_code,
              lm.moderation_provider,
              lm.moderation_provider_version,
              lm.moderation_payload_hash,
              lm.moderation_metadata
            from app.special_offer_key_art_generations as g
            left join latest_moderation as lm
              on lm.generation_id = g.id
            where g.id = %s::uuid
            limit 1
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (execution_payload["generation_id"],))
            row = await cur.fetchone()
        if row is None:
            return None
        result = dict(row)
        expected = execution_payload["idempotency_material"]
        metadata = result.get("metadata") or {}
        observed_matches = (
            result.get("special_offer_id") == execution_payload["special_offer_id"]
            and result.get("source_art_input_hash")
            == expected["source_art_input_hash"]
            and result.get("prompt_template_version")
            == expected["prompt_template_version"]
            and result.get("prompt_template_hash") == expected["prompt_template_hash"]
            and result.get("provider_name") == expected["provider"]
            and result.get("provider_model") == expected["model"]
            and (result.get("provider_model_version") or None)
            == (expected.get("provider_model_version") or None)
            and str(metadata.get("idempotency_key_hash") or "")
            == execution_payload["idempotency_key_hash"]
            and result.get("generation_status") == "generated"
            and bool(result.get("source_media_asset_id"))
            and bool(result.get("source_media_content_hash"))
        )
        if not observed_matches:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_image_idempotency_conflict",
                details={
                    "special_offer_id": execution_payload["special_offer_id"],
                    "generation_id": result.get("generation_id"),
                },
            )
        return result

    async def _ensure_image_generation_moderation(
        self,
        conn: Any,
        *,
        execution_payload: dict[str, Any],
        key_art_input: Any,
        prompt_bundle: Any,
        moderation_service: Any,
        generation_row: dict[str, Any],
    ) -> dict[str, Any]:
        provider_result = key_art_provider_service.SpecialOfferKeyArtProviderResult(
            image_bytes=b"existing-key-art-generation",
            provider_name=str(generation_row.get("provider_name") or ""),
            provider_model=str(generation_row.get("provider_model") or ""),
            provider_model_version=generation_row.get("provider_model_version"),
            provider_generation_id=str(
                generation_row.get("provider_generation_id") or ""
            ),
            metadata=dict(generation_row.get("metadata") or {}),
        )
        moderation_result = moderation_service.moderate_image(
            key_art_input=key_art_input,
            prompt_bundle=prompt_bundle,
            provider_result=provider_result,
        )
        moderation_row = await key_art_repo.insert_key_art_moderation_event(
            conn,
            generation_id=execution_payload["generation_id"],
            moderation_status=moderation_result.moderation_status,
            moderation_reason_code=moderation_result.reason_code,
            moderation_provider=moderation_result.moderation_provider,
            moderation_provider_version=moderation_result.moderation_provider_version,
            moderation_payload_hash=moderation_result.moderation_payload_hash,
            actor_subject_id=execution_payload["operator_subject_id"],
            metadata={
                "runtime": "canonical_family_offer_preparation_execute",
                "plan_digest": execution_payload["source_evidence"]["plan_digest"],
                "action_id": execution_payload["source_evidence"]["action"][
                    "action_id"
                ],
                "moderation": moderation_result.metadata,
                "idempotency_key_hash": execution_payload["idempotency_key_hash"],
                "recovered_existing_generation": True,
            },
        )
        return {
            **generation_row,
            "moderation_event_id": str(moderation_row["id"]),
            "moderation_status": moderation_row["moderation_status"],
            "moderation_reason_code": moderation_row.get("moderation_reason_code"),
            "moderation_provider": moderation_row.get("moderation_provider"),
            "moderation_provider_version": moderation_row.get(
                "moderation_provider_version"
            ),
            "moderation_payload_hash": moderation_row.get("moderation_payload_hash"),
            "moderation_metadata": moderation_row.get("metadata"),
        }

    async def insert_image_generation_audit(
        self,
        conn: Any | None,
        *,
        execution_payload: dict[str, Any],
        generation_row: dict[str, Any],
        result: str,
    ) -> dict[str, Any]:
        if conn is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_image_audit_connection_required",
                status_code=500,
            )
        info = {
            "runtime": "canonical_family_offer_preparation_execute",
            "action_type": "GENERATE_OPENAI_IMAGE",
            "result": result,
            "plan_digest": execution_payload["source_evidence"]["plan_digest"],
            "action_id": execution_payload["source_evidence"]["action"]["action_id"],
            "course_group_id": execution_payload["course_group_id"],
            "special_offer_id": execution_payload["special_offer_id"],
            "generation_id": generation_row["generation_id"],
            "source_media_asset_id": generation_row["source_media_asset_id"],
            "moderation_event_id": generation_row["moderation_event_id"],
            "prompt_template_version": generation_row["prompt_template_version"],
            "prompt_hash": generation_row["prompt_template_hash"],
            "input_hash": generation_row["source_art_input_hash"],
            "source_media_content_hash": generation_row[
                "source_media_content_hash"
            ],
            "provider": generation_row["provider_name"],
            "model": generation_row["provider_model"],
            "provider_model_version": generation_row.get("provider_model_version"),
            "provider_generation_id": generation_row["provider_generation_id"],
            "provider_capability": execution_payload["provider_capability"],
            "idempotency_key_hash": execution_payload["idempotency_key_hash"],
            "operator_subject_id": execution_payload["operator_subject_id"],
            "operator_reason": execution_payload["operator_reason"],
            "before_snapshot": execution_payload["before_snapshot"],
            "after_snapshot": {
                "key_art_generation": {
                    "generation_id": generation_row["generation_id"],
                    "special_offer_id": generation_row["special_offer_id"],
                    "source_art_input_hash": generation_row[
                        "source_art_input_hash"
                    ],
                    "source_media_asset_id": generation_row[
                        "source_media_asset_id"
                    ],
                    "source_media_content_hash": generation_row[
                        "source_media_content_hash"
                    ],
                    "generation_status": generation_row["generation_status"],
                },
                "key_art_moderation": {
                    "moderation_event_id": generation_row["moderation_event_id"],
                    "moderation_status": generation_row.get("moderation_status"),
                    "moderation_reason_code": generation_row.get(
                        "moderation_reason_code"
                    ),
                    "moderation_payload_hash": generation_row.get(
                        "moderation_payload_hash"
                    ),
                },
                "current_binding_changed": False,
                "composite_changed": False,
                "product_description_changed": False,
                "state_hash_changed": False,
            },
            "source_evidence": execution_payload["source_evidence"],
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        insert_query = """
            insert into app.billing_logs (
                user_id,
                related_order_id,
                step,
                info
            )
            select
                %s::uuid,
                null,
                %s,
                %s::jsonb
            where not exists (
                select 1
                from app.billing_logs
                where step = %s
                  and info ->> 'idempotency_key_hash' = %s
            )
            returning info
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                insert_query,
                (
                    execution_payload["operator_subject_id"],
                    _IMAGE_GENERATION_AUDIT_STEP,
                    _json_dumps(info),
                    _IMAGE_GENERATION_AUDIT_STEP,
                    execution_payload["idempotency_key_hash"],
                ),
            )
            inserted = await cur.fetchone()
        if inserted is not None:
            return dict(inserted.get("info") or {})
        select_query = """
            select info
            from app.billing_logs
            where step = %s
              and info ->> 'idempotency_key_hash' = %s
            limit 1
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                select_query,
                (
                    _IMAGE_GENERATION_AUDIT_STEP,
                    execution_payload["idempotency_key_hash"],
                ),
            )
            existing = await cur.fetchone()
        if existing is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_image_audit_insert_failed",
                status_code=500,
            )
        return dict(existing.get("info") or {})

    async def approve_key_art_generation_current(
        self,
        conn: Any | None,
        *,
        current_payload: dict[str, Any],
    ) -> dict[str, Any]:
        if conn is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_key_art_current_connection_required",
                status_code=500,
            )
        await self._lock_key_art_current_idempotency_key(
            conn,
            current_payload=current_payload,
        )
        await self._load_offer_for_key_art_current_binding(
            conn,
            current_payload=current_payload,
        )
        generation = await self._load_key_art_generation_for_current_binding(
            conn,
            current_payload=current_payload,
        )
        previous_current = await self._load_current_key_art_binding_for_current_approval(
            conn,
            current_payload=current_payload,
        )
        if previous_current is not None and str(
            previous_current.get("generation_id") or ""
        ) != current_payload["generation_id"]:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_key_art_current_conflicting_binding_exists",
                details={
                    "special_offer_id": current_payload["special_offer_id"],
                    "previous_current_generation_id": str(
                        previous_current.get("generation_id") or ""
                    ),
                    "candidate_generation_id": current_payload["generation_id"],
                },
            )
        existing_event = await self._load_key_art_binding_event_by_request_id(
            conn,
            current_payload=current_payload,
        )
        if existing_event is not None:
            row = self._key_art_current_binding_row(
                current_payload=current_payload,
                generation=generation,
                binding_event=existing_event,
                previous_current=previous_current,
                created=False,
            )
            await self.insert_key_art_current_binding_audit(
                conn,
                current_payload=current_payload,
                current_row=row,
                result="already_current",
            )
            return row
        if previous_current is not None:
            row = self._key_art_current_binding_row(
                current_payload=current_payload,
                generation=generation,
                binding_event=previous_current,
                previous_current=previous_current,
                created=False,
            )
            await self.insert_key_art_current_binding_audit(
                conn,
                current_payload=current_payload,
                current_row=row,
                result="already_current",
            )
            return row

        binding_event = await key_art_repo.insert_key_art_binding_event(
            conn,
            special_offer_id=current_payload["special_offer_id"],
            generation_id=current_payload["generation_id"],
            binding_status="bound",
            actor_subject_id=current_payload["operator_subject_id"],
            reason_code="canonical_family_offer_operator_current_key_art",
            request_id=current_payload["request_id"],
            metadata={
                "runtime": "canonical_family_offer_preparation_execute",
                "plan_digest": current_payload["source_evidence"]["plan_digest"],
                "action_id": current_payload["source_evidence"]["action"][
                    "action_id"
                ],
                "course_group_id": current_payload["course_group_id"],
                "source_media_asset_id": current_payload["source_media_asset_id"],
                "idempotency_key_hash": current_payload["idempotency_key_hash"],
            },
        )
        row = self._key_art_current_binding_row(
            current_payload=current_payload,
            generation=generation,
            binding_event=binding_event,
            previous_current=previous_current,
            created=True,
        )
        await self.insert_key_art_current_binding_audit(
            conn,
            current_payload=current_payload,
            current_row=row,
            result="created",
        )
        return row

    async def _lock_key_art_current_idempotency_key(
        self,
        conn: Any,
        *,
        current_payload: dict[str, Any],
    ) -> None:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                "select pg_advisory_xact_lock(%s)",
                (current_payload["advisory_lock_key"],),
            )

    async def _load_offer_for_key_art_current_binding(
        self,
        conn: Any,
        *,
        current_payload: dict[str, Any],
    ) -> dict[str, Any]:
        query = """
            select
                id::text as special_offer_id,
                teacher_id::text as teacher_id,
                prepared_state_hash,
                prepared_at,
                active_stripe_price_id,
                sellable,
                lifecycle_status
            from app.special_offers
            where id = %s::uuid
              and teacher_id = %s::uuid
            for update
            limit 1
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (
                    current_payload["special_offer_id"],
                    current_payload["teacher_id"],
                ),
            )
            row = await cur.fetchone()
        if row is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_key_art_current_special_offer_not_found",
                status_code=404,
            )
        offer = dict(row)
        if str(offer.get("lifecycle_status") or "").strip().lower() == "archived":
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_key_art_current_target_archived",
                details={"special_offer_id": current_payload["special_offer_id"]},
            )
        if (
            bool(offer.get("sellable"))
            or offer.get("prepared_state_hash") is not None
            or offer.get("prepared_at") is not None
            or offer.get("active_stripe_price_id") is not None
        ):
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_key_art_current_stale_runtime_state_exists",
                details={
                    "special_offer_id": current_payload["special_offer_id"],
                    "sellable": bool(offer.get("sellable")),
                    "prepared_state_hash_present": (
                        offer.get("prepared_state_hash") is not None
                    ),
                    "prepared_at_present": offer.get("prepared_at") is not None,
                    "active_stripe_price_id": offer.get("active_stripe_price_id"),
                },
            )
        return offer

    async def _load_key_art_generation_for_current_binding(
        self,
        conn: Any,
        *,
        current_payload: dict[str, Any],
    ) -> dict[str, Any]:
        query = """
            with latest_moderation as (
              select distinct on (me.generation_id)
                me.generation_id,
                me.id::text as moderation_event_id,
                me.moderation_status,
                me.moderation_reason_code,
                me.event_sequence
              from app.special_offer_key_art_moderation_events as me
              order by me.generation_id, me.event_sequence desc
            )
            select
              g.id::text as generation_id,
              g.special_offer_id::text as special_offer_id,
              g.source_media_asset_id::text as source_media_asset_id,
              g.source_media_content_hash,
              g.source_art_input_hash,
              g.prompt_template_version,
              g.prompt_template_hash,
              g.provider_name,
              g.provider_model,
              g.provider_model_version,
              g.provider_generation_id,
              g.generation_status,
              lm.moderation_event_id,
              lm.moderation_status,
              lm.moderation_reason_code,
              ma.state::text as source_media_state,
              ma.content_hash as source_media_asset_content_hash
            from app.special_offer_key_art_generations as g
            left join latest_moderation as lm
              on lm.generation_id = g.id
            left join app.media_assets as ma
              on ma.id = g.source_media_asset_id
            where g.id = %s::uuid
            limit 1
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (current_payload["generation_id"],))
            row = await cur.fetchone()
        if row is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_key_art_current_generation_missing",
                status_code=404,
                details={"generation_id": current_payload["generation_id"]},
            )
        generation = dict(row)
        if generation.get("special_offer_id") != current_payload["special_offer_id"]:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_key_art_current_generation_offer_mismatch",
                details={
                    "generation_id": current_payload["generation_id"],
                    "generation_special_offer_id": generation.get("special_offer_id"),
                    "expected_special_offer_id": current_payload["special_offer_id"],
                },
            )
        if generation.get("generation_status") != "generated":
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_key_art_current_generation_not_generated",
                details={
                    "generation_id": current_payload["generation_id"],
                    "generation_status": generation.get("generation_status"),
                },
            )
        if generation.get("source_media_asset_id") != current_payload[
            "source_media_asset_id"
        ]:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_key_art_current_source_media_mismatch",
                details={
                    "generation_id": current_payload["generation_id"],
                    "expected_source_media_asset_id": current_payload[
                        "source_media_asset_id"
                    ],
                    "actual_source_media_asset_id": generation.get(
                        "source_media_asset_id"
                    ),
                },
            )
        if (
            not generation.get("source_media_content_hash")
            or generation.get("source_media_content_hash")
            != generation.get("source_media_asset_content_hash")
            or generation.get("source_media_state") != "ready"
        ):
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_key_art_current_source_media_not_ready",
                details={"generation_id": current_payload["generation_id"]},
            )
        if not str(generation.get("moderation_event_id") or "").strip():
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_key_art_current_moderation_missing",
                details={"generation_id": current_payload["generation_id"]},
            )
        if (
            current_payload["moderation_event_id"]
            and generation.get("moderation_event_id")
            != current_payload["moderation_event_id"]
        ):
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_key_art_current_moderation_mismatch",
                details={
                    "generation_id": current_payload["generation_id"],
                    "expected_moderation_event_id": current_payload[
                        "moderation_event_id"
                    ],
                    "actual_moderation_event_id": generation.get(
                        "moderation_event_id"
                    ),
                },
            )
        if generation.get("moderation_status") != "approved":
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_key_art_current_generation_not_approved",
                details={
                    "generation_id": current_payload["generation_id"],
                    "moderation_status": generation.get("moderation_status"),
                    "moderation_reason_code": generation.get(
                        "moderation_reason_code"
                    ),
                },
            )
        return generation

    async def _load_current_key_art_binding_for_current_approval(
        self,
        conn: Any,
        *,
        current_payload: dict[str, Any],
    ) -> dict[str, Any] | None:
        query = """
            with latest_binding as (
              select distinct on (be.special_offer_id)
                be.id::text as binding_event_id,
                be.special_offer_id,
                be.generation_id,
                be.binding_status,
                be.event_sequence as binding_event_sequence
              from app.special_offer_key_art_binding_events as be
              where be.special_offer_id = %s::uuid
              order by be.special_offer_id, be.event_sequence desc
            ),
            latest_moderation as (
              select distinct on (me.generation_id)
                me.generation_id,
                me.event_sequence as moderation_event_sequence,
                me.moderation_status
              from app.special_offer_key_art_moderation_events as me
              order by me.generation_id, me.event_sequence desc
            )
            select
                lb.binding_event_id,
                lb.generation_id::text as generation_id,
                lb.binding_event_sequence,
                g.source_media_asset_id::text as source_media_asset_id,
                g.source_media_content_hash,
                lm.moderation_event_sequence,
                lm.moderation_status
            from latest_binding as lb
            join app.special_offer_key_art_generations as g
              on g.id = lb.generation_id
            join latest_moderation as lm
              on lm.generation_id = g.id
            where lb.binding_status = 'bound'
              and lm.moderation_status = 'approved'
            limit 1
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (current_payload["special_offer_id"],))
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    async def _load_key_art_binding_event_by_request_id(
        self,
        conn: Any,
        *,
        current_payload: dict[str, Any],
    ) -> dict[str, Any] | None:
        query = """
            select
                id::text as binding_event_id,
                special_offer_id::text as special_offer_id,
                generation_id::text as generation_id,
                binding_status,
                request_id,
                event_sequence as binding_event_sequence
            from app.special_offer_key_art_binding_events
            where special_offer_id = %s::uuid
              and request_id = %s
            limit 1
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (
                    current_payload["special_offer_id"],
                    current_payload["request_id"],
                ),
            )
            row = await cur.fetchone()
        if row is None:
            return None
        event = dict(row)
        if (
            event.get("generation_id") != current_payload["generation_id"]
            or event.get("binding_status") != "bound"
        ):
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_key_art_current_idempotency_conflict",
                details={
                    "special_offer_id": current_payload["special_offer_id"],
                    "request_id": current_payload["request_id"],
                },
            )
        return event

    def _key_art_current_binding_row(
        self,
        *,
        current_payload: dict[str, Any],
        generation: dict[str, Any],
        binding_event: dict[str, Any],
        previous_current: dict[str, Any] | None,
        created: bool,
    ) -> dict[str, Any]:
        return {
            "special_offer_id": current_payload["special_offer_id"],
            "generation_id": current_payload["generation_id"],
            "source_media_asset_id": current_payload["source_media_asset_id"],
            "source_media_content_hash": generation["source_media_content_hash"],
            "binding_event_id": str(
                binding_event.get("binding_event_id")
                or binding_event.get("id")
                or ""
            ),
            "binding_event_sequence": binding_event.get("binding_event_sequence"),
            "moderation_event_id": generation["moderation_event_id"],
            "moderation_status": generation["moderation_status"],
            "previous_current_generation_id": (
                str(previous_current.get("generation_id") or "")
                if previous_current is not None
                else None
            ),
            "new_current_generation_id": current_payload["generation_id"],
            "idempotency_key_hash": current_payload["idempotency_key_hash"],
            "created": created,
        }

    async def insert_key_art_current_binding_audit(
        self,
        conn: Any | None,
        *,
        current_payload: dict[str, Any],
        current_row: dict[str, Any],
        result: str,
    ) -> dict[str, Any]:
        if conn is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_key_art_current_audit_connection_required",
                status_code=500,
            )
        info = {
            "runtime": "canonical_family_offer_preparation_execute",
            "action_type": "APPROVE_KEY_ART_GENERATION_CURRENT",
            "result": result,
            "plan_digest": current_payload["source_evidence"]["plan_digest"],
            "action_id": current_payload["source_evidence"]["action"]["action_id"],
            "course_group_id": current_payload["course_group_id"],
            "special_offer_id": current_payload["special_offer_id"],
            "generation_id": current_row["generation_id"],
            "source_media_asset_id": current_row["source_media_asset_id"],
            "source_media_content_hash": current_row["source_media_content_hash"],
            "moderation_event_id": current_row["moderation_event_id"],
            "previous_current_generation_id": current_row[
                "previous_current_generation_id"
            ],
            "new_current_generation_id": current_row["new_current_generation_id"],
            "binding_event_id": current_row["binding_event_id"],
            "idempotency_key_hash": current_payload["idempotency_key_hash"],
            "operator_subject_id": current_payload["operator_subject_id"],
            "operator_reason": current_payload["operator_reason"],
            "before_snapshot": current_payload["before_snapshot"],
            "after_snapshot": {
                "key_art_binding": {
                    "binding_event_id": current_row["binding_event_id"],
                    "special_offer_id": current_payload["special_offer_id"],
                    "generation_id": current_row["generation_id"],
                    "source_media_asset_id": current_row[
                        "source_media_asset_id"
                    ],
                    "binding_status": "bound",
                },
                "composite_changed": False,
                "stripe_changed": False,
                "family_binding_changed": False,
                "runtime_changed": False,
            },
            "source_evidence": current_payload["source_evidence"],
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        return await self._insert_billing_log_once(
            conn,
            step=_KEY_ART_CURRENT_BINDING_AUDIT_STEP,
            info=info,
            idempotency_key_hash=current_payload["idempotency_key_hash"],
            error_code="approve_key_art_current_audit_insert_failed",
        )

    async def prepare_key_art_composite_generation_request(
        self,
        conn: Any | None,
        *,
        composite_payload: dict[str, Any],
    ) -> dict[str, Any]:
        if conn is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_key_art_composite_connection_required",
                status_code=500,
            )
        offer = await self._load_offer_for_key_art_composite(
            conn,
            composite_payload=composite_payload,
            lock=False,
        )
        current_binding = await self._load_current_key_art_binding_for_composite(
            conn,
            composite_payload=composite_payload,
        )
        execution_payload = {
            **composite_payload,
            "state_hash": str(offer["state_hash"]),
            "source_media_content_hash": current_binding[
                "source_media_content_hash"
            ],
        }
        if execution_payload["state_hash"] != composite_payload["state_hash"]:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_key_art_composite_state_hash_mismatch",
                details={
                    "special_offer_id": composite_payload["special_offer_id"],
                    "expected_state_hash": composite_payload["state_hash"],
                    "actual_state_hash": execution_payload["state_hash"],
                },
            )
        existing_composite = await self._load_current_key_art_composite(
            conn,
            execution_payload=execution_payload,
        )
        existing_audit = await self._load_existing_key_art_composite_audit(
            conn,
            execution_payload=execution_payload,
        )
        if existing_audit is not None and existing_composite is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_key_art_composite_existing_audit_without_current_output",
                details={
                    "special_offer_id": composite_payload["special_offer_id"],
                    "idempotency_key_hash": composite_payload[
                        "idempotency_key_hash"
                    ],
                },
            )
        return {
            "execution_payload": execution_payload,
            "existing_composite": existing_composite,
        }

    async def write_key_art_composite_audit(
        self,
        conn: Any | None,
        *,
        composite_request: dict[str, Any],
        composite_result: dict[str, Any],
    ) -> dict[str, Any]:
        if conn is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_key_art_composite_audit_connection_required",
                status_code=500,
            )
        execution_payload = dict(composite_request["execution_payload"])
        await self._load_offer_for_key_art_composite(
            conn,
            composite_payload=execution_payload,
            lock=False,
        )
        current_binding = await self._load_current_key_art_binding_for_composite(
            conn,
            composite_payload=execution_payload,
        )
        if str(current_binding["generation_id"]) != str(
            composite_result["source_art_generation_id"]
        ):
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_key_art_composite_source_binding_drift",
                details={
                    "special_offer_id": execution_payload["special_offer_id"],
                    "expected_generation_id": execution_payload["generation_id"],
                    "actual_generation_id": str(current_binding["generation_id"]),
                },
            )
        output = await self._load_current_key_art_composite(
            conn,
            execution_payload=execution_payload,
        )
        if output is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_key_art_composite_output_missing",
                status_code=500,
                details={"special_offer_id": execution_payload["special_offer_id"]},
            )
        if str(output["output_id"]) != str(composite_result["output_id"]):
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_key_art_composite_output_mismatch",
                details={
                    "special_offer_id": execution_payload["special_offer_id"],
                    "expected_output_id": str(composite_result["output_id"]),
                    "actual_output_id": str(output["output_id"]),
                },
            )
        row = {
            **output,
            "attempt_id": (
                str(composite_result["attempt_id"])
                if composite_result.get("attempt_id") is not None
                else output.get("attempt_id")
            ),
            "idempotency_key_hash": execution_payload["idempotency_key_hash"],
            "created": bool(composite_result.get("created")),
        }
        await self.insert_key_art_composite_audit(
            conn,
            execution_payload=execution_payload,
            composite_row=row,
            result="created" if row["created"] else "already_exists",
        )
        return row

    async def _load_offer_for_key_art_composite(
        self,
        conn: Any,
        *,
        composite_payload: dict[str, Any],
        lock: bool,
    ) -> dict[str, Any]:
        lock_clause = "for update" if lock else ""
        query = f"""
            select
                id::text as special_offer_id,
                teacher_id::text as teacher_id,
                state_hash,
                prepared_state_hash,
                prepared_at,
                active_stripe_price_id,
                sellable,
                lifecycle_status
            from app.special_offers
            where id = %s::uuid
              and teacher_id = %s::uuid
            {lock_clause}
            limit 1
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (
                    composite_payload["special_offer_id"],
                    composite_payload["teacher_id"],
                ),
            )
            row = await cur.fetchone()
        if row is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_key_art_composite_special_offer_not_found",
                status_code=404,
            )
        offer = dict(row)
        if str(offer.get("lifecycle_status") or "").strip().lower() == "archived":
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_key_art_composite_target_archived",
                details={"special_offer_id": composite_payload["special_offer_id"]},
            )
        if (
            bool(offer.get("sellable"))
            or offer.get("prepared_state_hash") is not None
            or offer.get("prepared_at") is not None
            or offer.get("active_stripe_price_id") is not None
        ):
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_key_art_composite_stale_runtime_state_exists",
                details={
                    "special_offer_id": composite_payload["special_offer_id"],
                    "sellable": bool(offer.get("sellable")),
                    "prepared_state_hash_present": (
                        offer.get("prepared_state_hash") is not None
                    ),
                    "prepared_at_present": offer.get("prepared_at") is not None,
                    "active_stripe_price_id": offer.get("active_stripe_price_id"),
                },
            )
        return offer

    async def _load_current_key_art_binding_for_composite(
        self,
        conn: Any,
        *,
        composite_payload: dict[str, Any],
    ) -> dict[str, Any]:
        query = """
            select
                cb.generation_id::text as generation_id,
                cb.source_media_asset_id::text as source_media_asset_id,
                cb.source_media_content_hash,
                cb.binding_event_sequence,
                cb.moderation_status
            from app.special_offer_key_art_current_binding as cb
            where cb.special_offer_id = %s::uuid
            limit 1
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (composite_payload["special_offer_id"],))
            row = await cur.fetchone()
        if row is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_key_art_composite_current_binding_missing",
                details={"special_offer_id": composite_payload["special_offer_id"]},
            )
        binding = dict(row)
        expected = {
            "generation_id": composite_payload["generation_id"],
            "source_media_asset_id": composite_payload["source_media_asset_id"],
            "moderation_status": "approved",
        }
        observed = {key: str(binding.get(key) or "") for key in expected}
        if observed != expected:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_key_art_composite_current_binding_mismatch",
                details={"expected": expected, "observed": observed},
            )
        return binding

    async def _load_current_key_art_composite(
        self,
        conn: Any,
        *,
        execution_payload: dict[str, Any],
    ) -> dict[str, Any] | None:
        query = """
            select
                o.id::text as output_id,
                o.special_offer_id::text as special_offer_id,
                o.media_asset_id::text as media_asset_id,
                o.state_hash,
                o.source_art_generation_id::text as source_art_generation_id,
                o.compositor_version,
                o.output_width,
                o.output_height,
                ma.state::text as media_state,
                ma.content_hash as media_content_hash,
                (
                  select count(*)::int
                  from app.special_offer_composite_image_sources as src
                  where src.output_id = o.id
                ) as source_count
            from app.special_offer_composite_image_outputs as o
            join app.media_assets as ma
              on ma.id = o.media_asset_id
            where o.special_offer_id = %s::uuid
            limit 1
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (execution_payload["special_offer_id"],))
            row = await cur.fetchone()
        if row is None:
            return None
        output = dict(row)
        if (
            output.get("state_hash") != execution_payload["state_hash"]
            or output.get("source_art_generation_id")
            != execution_payload["generation_id"]
            or output.get("media_state") != "ready"
        ):
            return None
        return {
            "special_offer_id": output["special_offer_id"],
            "output_id": output["output_id"],
            "media_asset_id": output["media_asset_id"],
            "state_hash": output["state_hash"],
            "source_art_generation_id": output["source_art_generation_id"],
            "source_count": int(output.get("source_count") or 0),
            "attempt_id": None,
            "idempotency_key_hash": execution_payload["idempotency_key_hash"],
            "created": False,
        }

    async def _load_existing_key_art_composite_audit(
        self,
        conn: Any,
        *,
        execution_payload: dict[str, Any],
    ) -> dict[str, Any] | None:
        query = """
            select info
            from app.billing_logs
            where step = %s
              and info ->> 'idempotency_key_hash' = %s
            limit 1
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (
                    _KEY_ART_COMPOSITE_AUDIT_STEP,
                    execution_payload["idempotency_key_hash"],
                ),
            )
            row = await cur.fetchone()
        return dict(row.get("info") or {}) if row is not None else None

    async def insert_key_art_composite_audit(
        self,
        conn: Any | None,
        *,
        execution_payload: dict[str, Any],
        composite_row: dict[str, Any],
        result: str,
    ) -> dict[str, Any]:
        if conn is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_key_art_composite_audit_connection_required",
                status_code=500,
            )
        info = {
            "runtime": "canonical_family_offer_preparation_execute",
            "action_type": "GENERATE_KEY_ART_COMPOSITE",
            "result": result,
            "plan_digest": execution_payload["source_evidence"]["plan_digest"],
            "action_id": execution_payload["source_evidence"]["action"]["action_id"],
            "course_group_id": execution_payload["course_group_id"],
            "special_offer_id": execution_payload["special_offer_id"],
            "generation_id": execution_payload["generation_id"],
            "source_media_asset_id": execution_payload["source_media_asset_id"],
            "source_media_content_hash": execution_payload[
                "source_media_content_hash"
            ],
            "output_id": composite_row["output_id"],
            "media_asset_id": composite_row["media_asset_id"],
            "state_hash": composite_row["state_hash"],
            "source_art_generation_id": composite_row["source_art_generation_id"],
            "source_count": composite_row["source_count"],
            "attempt_id": composite_row.get("attempt_id"),
            "idempotency_key_hash": execution_payload["idempotency_key_hash"],
            "operator_subject_id": execution_payload["operator_subject_id"],
            "operator_reason": execution_payload["operator_reason"],
            "before_snapshot": execution_payload["before_snapshot"],
            "after_snapshot": {
                "composite": {
                    "output_id": composite_row["output_id"],
                    "special_offer_id": execution_payload["special_offer_id"],
                    "media_asset_id": composite_row["media_asset_id"],
                    "state_hash": composite_row["state_hash"],
                    "source_art_generation_id": composite_row[
                        "source_art_generation_id"
                    ],
                    "source_count": composite_row["source_count"],
                },
                "image_current": True,
                "stripe_changed": False,
                "family_binding_changed": False,
                "runtime_changed": False,
            },
            "source_evidence": execution_payload["source_evidence"],
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        return await self._insert_billing_log_once(
            conn,
            step=_KEY_ART_COMPOSITE_AUDIT_STEP,
            info=info,
            idempotency_key_hash=execution_payload["idempotency_key_hash"],
            error_code="generate_key_art_composite_audit_insert_failed",
        )

    async def _insert_billing_log_once(
        self,
        conn: Any,
        *,
        step: str,
        info: dict[str, Any],
        idempotency_key_hash: str,
        error_code: str,
    ) -> dict[str, Any]:
        insert_query = """
            insert into app.billing_logs (
                user_id,
                related_order_id,
                step,
                info
            )
            select
                %s::uuid,
                null,
                %s,
                %s::jsonb
            where not exists (
                select 1
                from app.billing_logs
                where step = %s
                  and info ->> 'idempotency_key_hash' = %s
            )
            returning info
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                insert_query,
                (
                    info["operator_subject_id"],
                    step,
                    _json_dumps(info),
                    step,
                    idempotency_key_hash,
                ),
            )
            inserted = await cur.fetchone()
        if inserted is not None:
            return dict(inserted.get("info") or {})
        select_query = """
            select info
            from app.billing_logs
            where step = %s
              and info ->> 'idempotency_key_hash' = %s
            limit 1
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(select_query, (step, idempotency_key_hash))
            existing = await cur.fetchone()
        if existing is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                error_code,
                status_code=500,
            )
        return dict(existing.get("info") or {})

    async def generate_openai_description(
        self,
        conn: Any | None,
        *,
        generation_payload: dict[str, Any],
        package_description_provider: Any | None = None,
        package_description_moderation_service: Any | None = None,
    ) -> dict[str, Any]:
        del conn, generation_payload, package_description_provider
        del package_description_moderation_service
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_description_transactionless_execution_required",
            status_code=500,
        )

    async def generate_openai_product_summary(
        self,
        conn: Any | None,
        *,
        generation_payload: dict[str, Any],
        product_summary_provider: Any | None = None,
    ) -> dict[str, Any]:
        del conn, generation_payload, product_summary_provider
        raise CanonicalFamilyOfferPreparationExecuteError(
            "generate_product_summary_transactionless_execution_required",
            status_code=500,
        )

    async def prepare_openai_product_summary_generation_request(
        self,
        conn: Any | None,
        *,
        generation_payload: dict[str, Any],
        product_summary_provider: Any | None = None,
    ) -> _ProductSummaryGenerationProviderRequest:
        if conn is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_product_summary_execution_connection_required",
                status_code=500,
            )
        provider = _resolve_operator_product_summary_provider(
            product_summary_provider
        )
        offer = await self._load_offer_for_product_summary_generation(
            conn,
            generation_payload=generation_payload,
        )
        current_package_description = (
            await self._load_current_package_description_binding_for_product_summary(
                conn,
                generation_payload=generation_payload,
            )
        )
        package_input = (
            await description_input_service.build_special_offer_package_description_input(
                conn,
                special_offer_id=generation_payload["special_offer_id"],
            )
        )
        self._validate_product_summary_generation_input(
            package_input=package_input,
            generation_payload=generation_payload,
        )
        prompt_bundle = product_summary_prompt_service.build_special_offer_product_summary_prompt(
            package_input,
            source_package_description_generation_id=str(
                current_package_description["generation_id"]
            ),
            source_package_description_text=str(
                current_package_description["generated_text"]
            ),
            source_generated_text_hash=str(
                current_package_description["generated_text_hash"]
            ),
        )
        execution_payload = _product_summary_generation_execution_payload(
            generation_payload=generation_payload,
            package_input=package_input,
            prompt_bundle=prompt_bundle,
            provider=provider,
            offer=offer,
            current_package_description=current_package_description,
        )
        existing = await self._load_existing_product_summary_generation_execution(
            conn,
            execution_payload=execution_payload,
        )
        return _ProductSummaryGenerationProviderRequest(
            execution_payload=execution_payload,
            package_input=package_input,
            prompt_bundle=prompt_bundle,
            provider=provider,
            current_package_description=current_package_description,
            existing_summary=existing,
        )

    async def write_openai_product_summary_generation(
        self,
        conn: Any | None,
        *,
        provider_request: _ProductSummaryGenerationProviderRequest,
        provider_result: Any | None,
    ) -> dict[str, Any]:
        if conn is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_product_summary_execution_connection_required",
                status_code=500,
            )
        execution_payload = provider_request.execution_payload
        await self._lock_product_summary_generation_idempotency_key(
            conn,
            execution_payload=execution_payload,
        )
        offer = await self._load_offer_for_product_summary_generation(
            conn,
            generation_payload=execution_payload,
        )
        current_package_description = (
            await self._load_current_package_description_binding_for_product_summary(
                conn,
                generation_payload=execution_payload,
            )
        )
        package_input = (
            await description_input_service.build_special_offer_package_description_input(
                conn,
                special_offer_id=execution_payload["special_offer_id"],
            )
        )
        self._validate_product_summary_generation_input(
            package_input=package_input,
            generation_payload=execution_payload,
        )
        prompt_bundle = product_summary_prompt_service.build_special_offer_product_summary_prompt(
            package_input,
            source_package_description_generation_id=str(
                current_package_description["generation_id"]
            ),
            source_package_description_text=str(
                current_package_description["generated_text"]
            ),
            source_generated_text_hash=str(
                current_package_description["generated_text_hash"]
            ),
        )
        self._validate_product_summary_preflight_unchanged(
            execution_payload=execution_payload,
            package_input=package_input,
            prompt_bundle=prompt_bundle,
            offer=offer,
            current_package_description=current_package_description,
        )
        existing = await self._load_existing_product_summary_generation_execution(
            conn,
            execution_payload=execution_payload,
        )
        if existing is not None:
            return {**existing, "created": False}
        if provider_result is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_product_summary_provider_result_required",
                status_code=500,
            )
        generated_summary = product_summary_provider_service.normalize_product_summary_text(
            provider_result.generated_text
        )
        product_summary_provider_service.validate_product_summary_text(
            generated_summary
        )
        generated_summary_hash = (
            product_summary_provider_service.hash_product_summary_text(
                generated_summary
            )
        )
        row = {
            "product_summary_generation_id": execution_payload[
                "product_summary_generation_id"
            ],
            "course_group_id": execution_payload["course_group_id"],
            "special_offer_id": execution_payload["special_offer_id"],
            "source_package_description_generation_id": execution_payload[
                "source_package_description_generation_id"
            ],
            "source_generated_text_hash": execution_payload[
                "source_generated_text_hash"
            ],
            "generated_summary": generated_summary,
            "generated_summary_hash": generated_summary_hash,
            "generated_summary_length": len(generated_summary),
            "max_length": execution_payload["max_length"],
            "prompt_template_version": prompt_bundle.template_version,
            "prompt_hash": prompt_bundle.template_hash,
            "prompt_text_hash": execution_payload["prompt_text_hash"],
            "input_hash": package_input.input_hash,
            "provider": provider_result.provider_name,
            "model": provider_result.provider_model,
            "provider_model_version": provider_result.provider_model_version,
            "provider_generation_id": provider_result.provider_generation_id,
            "provider_metadata": dict(provider_result.metadata or {}),
            "idempotency_key_hash": execution_payload["idempotency_key_hash"],
        }
        audit_info = await self.insert_product_summary_generation_audit(
            conn,
            execution_payload=execution_payload,
            generation_row=row,
            result="created",
        )
        return {
            **self._product_summary_row_from_audit_info(audit_info),
            "created": True,
        }

    async def _load_offer_for_product_summary_generation(
        self,
        conn: Any,
        *,
        generation_payload: dict[str, Any],
    ) -> dict[str, Any]:
        query = """
            select
                id::text as special_offer_id,
                teacher_id::text as teacher_id,
                product_title,
                product_tagline,
                product_description,
                state_hash,
                prepared_state_hash,
                prepared_at,
                stripe_product_id,
                active_stripe_price_id,
                sellable,
                lifecycle_status,
                offer_class::text as offer_class
            from app.special_offers
            where id = %s::uuid
              and teacher_id = %s::uuid
            for update
            limit 1
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (
                    generation_payload["special_offer_id"],
                    generation_payload["teacher_id"],
                ),
            )
            row = await cur.fetchone()
        if row is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_product_summary_special_offer_not_found",
                status_code=404,
            )
        offer = dict(row)
        if str(offer.get("lifecycle_status") or "").strip().lower() == "archived":
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_product_summary_target_archived",
                details={"special_offer_id": generation_payload["special_offer_id"]},
            )
        if not str(offer.get("product_title") or "").strip():
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_product_summary_product_title_missing",
                details={"special_offer_id": generation_payload["special_offer_id"]},
            )
        if not _payload_admits_runtime_state(generation_payload, offer) and (
            bool(offer.get("sellable"))
            or offer.get("prepared_state_hash") is not None
            or offer.get("prepared_at") is not None
            or offer.get("active_stripe_price_id") is not None
        ):
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_product_summary_stale_runtime_state_exists",
                details={
                    "special_offer_id": generation_payload["special_offer_id"],
                    "sellable": bool(offer.get("sellable")),
                    "prepared_state_hash_present": (
                        offer.get("prepared_state_hash") is not None
                    ),
                    "prepared_at_present": offer.get("prepared_at") is not None,
                    "active_stripe_price_id": offer.get("active_stripe_price_id"),
                },
            )
        return offer

    async def _load_current_package_description_binding_for_product_summary(
        self,
        conn: Any,
        *,
        generation_payload: dict[str, Any],
    ) -> dict[str, Any]:
        query = """
            select
                cb.generation_id::text as generation_id,
                cb.generated_text_hash,
                cb.moderation_status,
                g.generated_text
            from app.special_offer_package_description_current_binding as cb
            join app.special_offer_package_description_generations as g
              on g.id = cb.generation_id
            where cb.special_offer_id = %s::uuid
            limit 1
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (generation_payload["special_offer_id"],))
            row = await cur.fetchone()
        if row is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_product_summary_package_description_current_missing",
                details={
                    "special_offer_id": generation_payload["special_offer_id"]
                },
            )
        binding = dict(row)
        if binding.get("moderation_status") != "approved":
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_product_summary_package_description_not_approved",
                details={
                    "special_offer_id": generation_payload["special_offer_id"],
                    "generation_id": str(binding.get("generation_id") or ""),
                    "moderation_status": binding.get("moderation_status"),
                },
            )
        generated_text = description_service._normalize_generated_text(
            binding.get("generated_text")
        )
        generated_text_hash = description_service._hash_generated_text(
            generated_text
        )
        if generated_text_hash != binding.get("generated_text_hash"):
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_product_summary_package_description_hash_mismatch",
                details={
                    "generation_id": str(binding.get("generation_id") or ""),
                },
            )
        if generated_text_hash != generation_payload["source_generated_text_hash"]:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_product_summary_plan_source_hash_mismatch",
                details={
                    "generation_id": str(binding.get("generation_id") or ""),
                    "expected_generated_text_hash": generation_payload[
                        "source_generated_text_hash"
                    ],
                    "actual_generated_text_hash": generated_text_hash,
                },
            )
        if (
            str(binding.get("generation_id") or "")
            != generation_payload["source_package_description_generation_id"]
        ):
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_product_summary_plan_source_generation_mismatch",
                details={
                    "expected_generation_id": generation_payload[
                        "source_package_description_generation_id"
                    ],
                    "actual_generation_id": str(binding.get("generation_id") or ""),
                },
            )
        return {**binding, "generated_text": generated_text}

    def _validate_product_summary_generation_input(
        self,
        *,
        package_input: Any,
        generation_payload: dict[str, Any],
    ) -> None:
        payload_courses = [
            str(course.get("course_id") or "")
            for course in package_input.payload.get("selected_courses", [])
        ]
        if payload_courses != [
            str(item) for item in generation_payload["package_course_ids"]
        ]:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_product_summary_package_drift",
                details={
                    "special_offer_id": generation_payload["special_offer_id"],
                    "expected_course_ids": generation_payload["package_course_ids"],
                    "actual_course_ids": payload_courses,
                },
            )

    def _validate_product_summary_preflight_unchanged(
        self,
        *,
        execution_payload: dict[str, Any],
        package_input: Any,
        prompt_bundle: Any,
        offer: dict[str, Any],
        current_package_description: dict[str, Any],
    ) -> None:
        material = dict(execution_payload.get("idempotency_material") or {})
        current = {
            "product_title": str(offer.get("product_title") or "").strip(),
            "product_tagline": str(offer.get("product_tagline") or "").strip(),
            "source_package_description_generation_id": str(
                current_package_description.get("generation_id") or ""
            ),
            "source_generated_text_hash": str(
                current_package_description.get("generated_text_hash") or ""
            ),
            "language": package_input.payload.get("runtime_language"),
            "max_length": (
                product_summary_prompt_service.MAX_PRODUCT_SUMMARY_CHARACTERS
            ),
            "input_hash": package_input.input_hash,
            "prompt_template_version": prompt_bundle.template_version,
            "prompt_template_hash": prompt_bundle.template_hash,
            "prompt_text_hash": _sha256_text(prompt_bundle.prompt_text),
        }
        expected = {
            key: material.get(key)
            for key in (
                "product_title",
                "product_tagline",
                "source_package_description_generation_id",
                "source_generated_text_hash",
                "language",
                "max_length",
                "input_hash",
                "prompt_template_version",
                "prompt_template_hash",
                "prompt_text_hash",
            )
        }
        if current != expected:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_product_summary_preflight_drift",
                details={
                    "special_offer_id": execution_payload["special_offer_id"],
                    "expected": expected,
                    "current": current,
                },
            )

    async def _lock_product_summary_generation_idempotency_key(
        self,
        conn: Any,
        *,
        execution_payload: dict[str, Any],
    ) -> None:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                "select pg_advisory_xact_lock(%s)",
                (execution_payload["advisory_lock_key"],),
            )

    async def _load_existing_product_summary_generation_execution(
        self,
        conn: Any,
        *,
        execution_payload: dict[str, Any],
    ) -> dict[str, Any] | None:
        query = """
            select info
            from app.billing_logs
            where step = %s
              and info ->> 'idempotency_key_hash' = %s
            limit 1
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (
                    _PRODUCT_SUMMARY_GENERATION_AUDIT_STEP,
                    execution_payload["idempotency_key_hash"],
                ),
            )
            row = await cur.fetchone()
        if row is None:
            return None
        info = dict(row.get("info") or {})
        observed = self._product_summary_row_from_audit_info(info)
        expected = {
            "special_offer_id": execution_payload["special_offer_id"],
            "course_group_id": execution_payload["course_group_id"],
            "product_summary_generation_id": execution_payload[
                "product_summary_generation_id"
            ],
            "source_package_description_generation_id": execution_payload[
                "source_package_description_generation_id"
            ],
            "source_generated_text_hash": execution_payload[
                "source_generated_text_hash"
            ],
            "prompt_template_version": execution_payload[
                "prompt_template_version"
            ],
            "prompt_hash": execution_payload["prompt_template_hash"],
            "input_hash": execution_payload["input_hash"],
            "provider": execution_payload["provider_name"],
            "model": execution_payload["provider_model"],
        }
        current = {key: observed.get(key) for key in expected}
        if current != expected:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_product_summary_idempotency_conflict",
                details={
                    "special_offer_id": execution_payload["special_offer_id"],
                    "idempotency_key_hash": execution_payload[
                        "idempotency_key_hash"
                    ],
                },
            )
        return observed

    async def insert_product_summary_generation_audit(
        self,
        conn: Any | None,
        *,
        execution_payload: dict[str, Any],
        generation_row: dict[str, Any],
        result: str,
    ) -> dict[str, Any]:
        if conn is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_product_summary_audit_connection_required",
                status_code=500,
            )
        info = {
            "runtime": "canonical_family_offer_preparation_execute",
            "action_type": "GENERATE_OPENAI_PRODUCT_SUMMARY",
            "result": result,
            "plan_digest": execution_payload["source_evidence"]["plan_digest"],
            "action_id": execution_payload["source_evidence"]["action"]["action_id"],
            "course_group_id": generation_row["course_group_id"],
            "special_offer_id": generation_row["special_offer_id"],
            "source_package_description_generation_id": generation_row[
                "source_package_description_generation_id"
            ],
            "source_generated_text_hash": generation_row[
                "source_generated_text_hash"
            ],
            "product_summary_generation_id": generation_row[
                "product_summary_generation_id"
            ],
            "generated_summary": generation_row["generated_summary"],
            "generated_summary_hash": generation_row["generated_summary_hash"],
            "generated_summary_length": generation_row["generated_summary_length"],
            "max_length": generation_row["max_length"],
            "prompt_template_version": generation_row[
                "prompt_template_version"
            ],
            "prompt_hash": generation_row["prompt_hash"],
            "prompt_text_hash": generation_row["prompt_text_hash"],
            "input_hash": generation_row["input_hash"],
            "provider": generation_row["provider"],
            "model": generation_row["model"],
            "provider_model_version": generation_row.get(
                "provider_model_version"
            ),
            "provider_generation_id": generation_row["provider_generation_id"],
            "provider_metadata": generation_row.get("provider_metadata") or {},
            "idempotency_key_hash": execution_payload["idempotency_key_hash"],
            "operator_subject_id": execution_payload["operator_subject_id"],
            "operator_reason": execution_payload["operator_reason"],
            "before_snapshot": execution_payload["before_snapshot"],
            "after_snapshot": {
                "product_summary_generation": {
                    "product_summary_generation_id": generation_row[
                        "product_summary_generation_id"
                    ],
                    "special_offer_id": generation_row["special_offer_id"],
                    "generated_summary_hash": generation_row[
                        "generated_summary_hash"
                    ],
                    "generated_summary_length": generation_row[
                        "generated_summary_length"
                    ],
                    "validation_status": "passed",
                },
                "current_binding_changed": False,
                "product_description_changed": False,
                "state_hash_changed": False,
                "stripe_changed": False,
                "family_binding_changed": False,
                "runtime_changed": False,
            },
            "source_evidence": execution_payload["source_evidence"],
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        insert_query = """
            insert into app.billing_logs (
                user_id,
                related_order_id,
                step,
                info
            )
            select
                %s::uuid,
                null,
                %s,
                %s::jsonb
            where not exists (
                select 1
                from app.billing_logs
                where step = %s
                  and info ->> 'idempotency_key_hash' = %s
            )
            returning info
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                insert_query,
                (
                    execution_payload["operator_subject_id"],
                    _PRODUCT_SUMMARY_GENERATION_AUDIT_STEP,
                    _json_dumps(info),
                    _PRODUCT_SUMMARY_GENERATION_AUDIT_STEP,
                    execution_payload["idempotency_key_hash"],
                ),
            )
            inserted = await cur.fetchone()
        if inserted is not None:
            return dict(inserted.get("info") or {})
        select_query = """
            select info
            from app.billing_logs
            where step = %s
              and info ->> 'idempotency_key_hash' = %s
            limit 1
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                select_query,
                (
                    _PRODUCT_SUMMARY_GENERATION_AUDIT_STEP,
                    execution_payload["idempotency_key_hash"],
                ),
            )
            existing = await cur.fetchone()
        if existing is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_product_summary_audit_insert_failed",
                status_code=500,
            )
        return dict(existing.get("info") or {})

    def _product_summary_row_from_audit_info(
        self,
        info: dict[str, Any],
    ) -> dict[str, Any]:
        generated_summary = (
            product_summary_provider_service.normalize_product_summary_text(
                info.get("generated_summary")
            )
        )
        product_summary_provider_service.validate_product_summary_text(
            generated_summary
        )
        generated_summary_hash = (
            product_summary_provider_service.hash_product_summary_text(
                generated_summary
            )
        )
        if generated_summary_hash != info.get("generated_summary_hash"):
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_product_summary_existing_hash_mismatch",
                details={
                    "product_summary_generation_id": info.get(
                        "product_summary_generation_id"
                    )
                },
            )
        return {
            "product_summary_generation_id": str(
                info.get("product_summary_generation_id") or ""
            ),
            "course_group_id": str(info.get("course_group_id") or ""),
            "special_offer_id": str(info.get("special_offer_id") or ""),
            "source_package_description_generation_id": str(
                info.get("source_package_description_generation_id") or ""
            ),
            "source_generated_text_hash": str(
                info.get("source_generated_text_hash") or ""
            ),
            "generated_summary": generated_summary,
            "generated_summary_hash": generated_summary_hash,
            "generated_summary_length": int(info.get("generated_summary_length") or 0),
            "max_length": int(info.get("max_length") or 0),
            "prompt_template_version": str(
                info.get("prompt_template_version") or ""
            ),
            "prompt_hash": str(info.get("prompt_hash") or ""),
            "prompt_text_hash": str(info.get("prompt_text_hash") or ""),
            "input_hash": str(info.get("input_hash") or ""),
            "provider": str(info.get("provider") or ""),
            "model": str(info.get("model") or ""),
            "provider_model_version": info.get("provider_model_version"),
            "provider_generation_id": str(info.get("provider_generation_id") or ""),
            "idempotency_key_hash": str(info.get("idempotency_key_hash") or ""),
        }

    async def approve_product_summary_as_product_description(
        self,
        conn: Any | None,
        *,
        approval_payload: dict[str, Any],
    ) -> dict[str, Any]:
        if conn is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_product_summary_connection_required",
                status_code=500,
            )
        await self._lock_product_summary_approval_idempotency_key(
            conn,
            approval_payload=approval_payload,
        )
        candidate = await self._load_product_summary_approval_candidate(
            conn,
            approval_payload=approval_payload,
        )
        offer = await self._load_offer_for_product_summary_approval(
            conn,
            approval_payload=approval_payload,
        )
        await self._ensure_no_product_summary_approval_price_mapping(
            conn,
            approval_payload=approval_payload,
        )
        existing_audit = await self._load_existing_product_summary_approval_audit(
            conn,
            approval_payload=approval_payload,
        )
        current_description_hash = _sha256_text(offer.get("product_description"))
        summary_hash = candidate["generated_summary_hash"]
        if current_description_hash == summary_hash:
            row = {
                "course_group_id": approval_payload["course_group_id"],
                "special_offer_id": approval_payload["special_offer_id"],
                "product_summary_generation_id": candidate[
                    "product_summary_generation_id"
                ],
                "product_summary_hash": summary_hash,
                "product_summary_generated_text_length": candidate[
                    "generated_summary_length"
                ],
                "max_length": candidate["max_length"],
                "source_package_description_generation_id": candidate[
                    "source_package_description_generation_id"
                ],
                "source_generated_text_hash": candidate[
                    "source_generated_text_hash"
                ],
                "previous_product_description_hash": current_description_hash,
                "new_product_description_hash": current_description_hash,
                "previous_state_hash": str(offer.get("state_hash") or ""),
                "new_state_hash": str(offer.get("state_hash") or ""),
                "idempotency_key_hash": approval_payload["idempotency_key_hash"],
                "updated": False,
            }
            if existing_audit is None:
                await self.insert_product_summary_approval_audit(
                    conn,
                    approval_payload=approval_payload,
                    approval_row=row,
                    result="already_current",
                )
            return row
        if existing_audit is not None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_product_summary_existing_audit_without_current_state",
                details={
                    "special_offer_id": approval_payload["special_offer_id"],
                    "product_summary_generation_id": approval_payload[
                        "product_summary_generation_id"
                    ],
                },
            )
        if (
            current_description_hash
            != approval_payload.get("previous_product_description_hash")
        ):
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_product_summary_state_drift",
                details={
                    "special_offer_id": approval_payload["special_offer_id"],
                    "expected_product_description_hash": approval_payload.get(
                        "previous_product_description_hash"
                    ),
                    "actual_product_description_hash": current_description_hash,
                },
            )
        update_query = """
            update app.special_offers
               set product_description = %s
             where id = %s::uuid
               and teacher_id = %s::uuid
            returning
                id::text as special_offer_id,
                product_description,
                state_hash,
                prepared_state_hash,
                prepared_at,
                active_stripe_price_id,
                sellable
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                update_query,
                (
                    candidate["generated_summary"],
                    approval_payload["special_offer_id"],
                    approval_payload["teacher_id"],
                ),
            )
            updated = await cur.fetchone()
        if updated is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_product_summary_update_failed",
                status_code=500,
                details={"special_offer_id": approval_payload["special_offer_id"]},
            )
        updated_row = dict(updated)
        new_description_hash = _sha256_text(updated_row.get("product_description"))
        if new_description_hash != summary_hash:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_product_summary_product_description_hash_mismatch",
                details={
                    "special_offer_id": approval_payload["special_offer_id"],
                    "expected_product_summary_hash": summary_hash,
                    "actual_product_description_hash": new_description_hash,
                },
            )
        previous_state_hash = str(offer.get("state_hash") or "")
        new_state_hash = str(updated_row.get("state_hash") or "")
        if previous_state_hash == new_state_hash:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_product_summary_state_hash_unchanged",
                details={"special_offer_id": approval_payload["special_offer_id"]},
            )
        if not _payload_admits_runtime_state(approval_payload, offer) and (
            updated_row.get("prepared_state_hash") is not None
            or updated_row.get("prepared_at") is not None
            or updated_row.get("active_stripe_price_id") is not None
            or bool(updated_row.get("sellable"))
        ):
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_product_summary_trigger_clear_failed",
                details={
                    "special_offer_id": approval_payload["special_offer_id"],
                    "prepared_state_hash_present": (
                        updated_row.get("prepared_state_hash") is not None
                    ),
                    "prepared_at_present": updated_row.get("prepared_at") is not None,
                    "active_stripe_price_id": updated_row.get(
                        "active_stripe_price_id"
                    ),
                    "sellable": bool(updated_row.get("sellable")),
                },
            )
        row = {
            "course_group_id": approval_payload["course_group_id"],
            "special_offer_id": approval_payload["special_offer_id"],
            "product_summary_generation_id": candidate[
                "product_summary_generation_id"
            ],
            "product_summary_hash": summary_hash,
            "product_summary_generated_text_length": candidate[
                "generated_summary_length"
            ],
            "max_length": candidate["max_length"],
            "source_package_description_generation_id": candidate[
                "source_package_description_generation_id"
            ],
            "source_generated_text_hash": candidate["source_generated_text_hash"],
            "previous_product_description_hash": current_description_hash,
            "new_product_description_hash": new_description_hash,
            "previous_state_hash": previous_state_hash,
            "new_state_hash": new_state_hash,
            "idempotency_key_hash": approval_payload["idempotency_key_hash"],
            "updated": True,
        }
        await self.insert_product_summary_approval_audit(
            conn,
            approval_payload=approval_payload,
            approval_row=row,
            result="updated",
        )
        return row

    async def _lock_product_summary_approval_idempotency_key(
        self,
        conn: Any,
        *,
        approval_payload: dict[str, Any],
    ) -> None:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                "select pg_advisory_xact_lock(%s)",
                (approval_payload["advisory_lock_key"],),
            )

    async def _load_product_summary_approval_candidate(
        self,
        conn: Any,
        *,
        approval_payload: dict[str, Any],
    ) -> dict[str, Any]:
        query = """
            select
                id::text as audit_id,
                info
            from app.billing_logs
            where step = %s
              and info ->> 'product_summary_generation_id' = %s
              and info ->> 'special_offer_id' = %s
            order by created_at desc
            limit 1
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (
                    _PRODUCT_SUMMARY_GENERATION_AUDIT_STEP,
                    approval_payload["product_summary_generation_id"],
                    approval_payload["special_offer_id"],
                ),
            )
            row = await cur.fetchone()
        if row is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_product_summary_generation_missing",
                status_code=404,
                details={
                    "product_summary_generation_id": approval_payload[
                        "product_summary_generation_id"
                    ],
                    "special_offer_id": approval_payload["special_offer_id"],
                },
            )
        info = dict(row.get("info") or {})
        if info.get("action_type") != "GENERATE_OPENAI_PRODUCT_SUMMARY":
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_product_summary_generation_audit_invalid",
                details={"audit_id": row.get("audit_id")},
            )
        generated_summary = (
            product_summary_provider_service.normalize_product_summary_text(
                info.get("generated_summary")
            )
        )
        try:
            product_summary_provider_service.validate_product_summary_text(
                generated_summary
            )
        except SpecialOfferDomainError as exc:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_product_summary_validation_failed",
                status_code=exc.status_code,
                details={"reason": exc.code},
            ) from exc
        generated_summary_hash = (
            product_summary_provider_service.hash_product_summary_text(
                generated_summary
            )
        )
        expected = {
            "course_group_id": approval_payload["course_group_id"],
            "special_offer_id": approval_payload["special_offer_id"],
            "product_summary_generation_id": approval_payload[
                "product_summary_generation_id"
            ],
            "generated_summary_hash": approval_payload["product_summary_hash"],
            "source_package_description_generation_id": approval_payload[
                "source_package_description_generation_id"
            ],
            "source_generated_text_hash": approval_payload[
                "source_generated_text_hash"
            ],
        }
        observed = {key: str(info.get(key) or "") for key in expected}
        if observed != expected or generated_summary_hash != expected[
            "generated_summary_hash"
        ]:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_product_summary_generation_audit_mismatch",
                details={
                    "expected": expected,
                    "observed": observed,
                    "actual_generated_summary_hash": generated_summary_hash,
                },
            )
        after = dict(info.get("after_snapshot") or {})
        generation_after = dict(after.get("product_summary_generation") or {})
        if generation_after.get("validation_status") != "passed":
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_product_summary_validation_not_passed",
                details={
                    "product_summary_generation_id": approval_payload[
                        "product_summary_generation_id"
                    ],
                    "validation_status": generation_after.get("validation_status"),
                },
            )
        generated_summary_length = int(info.get("generated_summary_length") or 0)
        max_length = int(info.get("max_length") or 0)
        if not (1 <= generated_summary_length <= 600 and max_length == 600):
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_product_summary_length_invalid",
                details={
                    "product_summary_generation_id": approval_payload[
                        "product_summary_generation_id"
                    ],
                    "generated_summary_length": generated_summary_length,
                    "max_length": max_length,
                },
            )
        return {
            "product_summary_generation_id": expected[
                "product_summary_generation_id"
            ],
            "course_group_id": expected["course_group_id"],
            "special_offer_id": expected["special_offer_id"],
            "source_package_description_generation_id": expected[
                "source_package_description_generation_id"
            ],
            "source_generated_text_hash": expected["source_generated_text_hash"],
            "generated_summary": generated_summary,
            "generated_summary_hash": generated_summary_hash,
            "generated_summary_length": generated_summary_length,
            "max_length": max_length,
            "audit_id": str(row.get("audit_id") or ""),
            "idempotency_key_hash": str(info.get("idempotency_key_hash") or ""),
        }

    async def _load_offer_for_product_summary_approval(
        self,
        conn: Any,
        *,
        approval_payload: dict[str, Any],
    ) -> dict[str, Any]:
        query = """
            select
                id::text as special_offer_id,
                teacher_id::text as teacher_id,
                product_description,
                state_hash,
                prepared_state_hash,
                prepared_at,
                active_stripe_price_id,
                sellable,
                lifecycle_status,
                offer_class::text as offer_class
            from app.special_offers
            where id = %s::uuid
              and teacher_id = %s::uuid
            for update
            limit 1
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (
                    approval_payload["special_offer_id"],
                    approval_payload["teacher_id"],
                ),
            )
            row = await cur.fetchone()
        if row is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_product_summary_special_offer_not_found",
                status_code=404,
            )
        offer = dict(row)
        if str(offer.get("lifecycle_status") or "").strip().lower() == "archived":
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_product_summary_target_archived",
                details={"special_offer_id": approval_payload["special_offer_id"]},
            )
        # OK-1: a mapped price on the platform's own live offer under repair is
        # what the repair re-proves after the description moves, not a refusal.
        if (
            not _payload_admits_runtime_state(approval_payload, offer)
            and offer.get("active_stripe_price_id") is not None
        ):
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_product_summary_active_price_exists",
                details={
                    "special_offer_id": approval_payload["special_offer_id"],
                    "active_stripe_price_id": offer.get("active_stripe_price_id"),
                },
            )
        return offer

    async def _ensure_no_product_summary_approval_price_mapping(
        self,
        conn: Any,
        *,
        approval_payload: dict[str, Any],
    ) -> None:
        query = """
            select so.offer_class::text as offer_class
            from app.special_offer_stripe_price_mappings as m
            join app.special_offers as so
              on so.id = m.special_offer_id
            where m.special_offer_id = %s::uuid
            limit 1
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (approval_payload["special_offer_id"],))
            row = await cur.fetchone()
        # OK-1: the platform's own live offer under repair already carries a
        # mapping — the repair's prepare re-proves it or maps a new price.
        if row is not None and not _payload_admits_runtime_state(
            approval_payload, dict(row)
        ):
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_product_summary_price_mapping_exists",
                details={"special_offer_id": approval_payload["special_offer_id"]},
            )

    async def _load_existing_product_summary_approval_audit(
        self,
        conn: Any,
        *,
        approval_payload: dict[str, Any],
    ) -> dict[str, Any] | None:
        query = """
            select info
            from app.billing_logs
            where step = %s
              and info ->> 'idempotency_key_hash' = %s
            limit 1
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (
                    _PRODUCT_SUMMARY_APPROVAL_AUDIT_STEP,
                    approval_payload["idempotency_key_hash"],
                ),
            )
            row = await cur.fetchone()
        return dict(row.get("info") or {}) if row is not None else None

    async def insert_product_summary_approval_audit(
        self,
        conn: Any | None,
        *,
        approval_payload: dict[str, Any],
        approval_row: dict[str, Any],
        result: str,
    ) -> dict[str, Any]:
        if conn is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_product_summary_audit_connection_required",
                status_code=500,
            )
        info = {
            "runtime": "canonical_family_offer_preparation_execute",
            "action_type": "APPROVE_PRODUCT_SUMMARY_AS_PRODUCT_DESCRIPTION",
            "result": result,
            "plan_digest": approval_payload["source_evidence"]["plan_digest"],
            "action_id": approval_payload["source_evidence"]["action"]["action_id"],
            "course_group_id": approval_payload["course_group_id"],
            "special_offer_id": approval_payload["special_offer_id"],
            "product_summary_generation_id": approval_row[
                "product_summary_generation_id"
            ],
            "product_summary_hash": approval_row["product_summary_hash"],
            "previous_product_description_hash": approval_row[
                "previous_product_description_hash"
            ],
            "new_product_description_hash": approval_row[
                "new_product_description_hash"
            ],
            "previous_state_hash": approval_row["previous_state_hash"],
            "new_state_hash": approval_row["new_state_hash"],
            "idempotency_key_hash": approval_payload["idempotency_key_hash"],
            "operator_subject_id": approval_payload["operator_subject_id"],
            "operator_reason": approval_payload["operator_reason"],
            "before_snapshot": approval_payload["before_snapshot"],
            "after_snapshot": {
                "special_offer": {
                    "special_offer_id": approval_payload["special_offer_id"],
                    "product_description_hash": approval_row[
                        "new_product_description_hash"
                    ],
                    "state_hash": approval_row["new_state_hash"],
                    "prepared_state_cleared": result == "updated",
                    "sellable_cleared": result == "updated",
                    "active_price_cleared": result == "updated",
                },
                "product_summary": {
                    "product_summary_generation_id": approval_row[
                        "product_summary_generation_id"
                    ],
                    "product_summary_hash": approval_row["product_summary_hash"],
                    "product_summary_generated_text_length": approval_row[
                        "product_summary_generated_text_length"
                    ],
                    "max_length": approval_row["max_length"],
                },
                "product_description_changed": result == "updated",
                "state_hash_changed": result == "updated",
                "stripe_changed": False,
                "family_binding_changed": False,
                "runtime_changed": False,
            },
            "source_evidence": approval_payload["source_evidence"],
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        insert_query = """
            insert into app.billing_logs (
                user_id,
                related_order_id,
                step,
                info
            )
            select
                %s::uuid,
                null,
                %s,
                %s::jsonb
            where not exists (
                select 1
                from app.billing_logs
                where step = %s
                  and info ->> 'idempotency_key_hash' = %s
            )
            returning info
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                insert_query,
                (
                    approval_payload["operator_subject_id"],
                    _PRODUCT_SUMMARY_APPROVAL_AUDIT_STEP,
                    _json_dumps(info),
                    _PRODUCT_SUMMARY_APPROVAL_AUDIT_STEP,
                    approval_payload["idempotency_key_hash"],
                ),
            )
            inserted = await cur.fetchone()
        if inserted is not None:
            return dict(inserted.get("info") or {})
        select_query = """
            select info
            from app.billing_logs
            where step = %s
              and info ->> 'idempotency_key_hash' = %s
            limit 1
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                select_query,
                (
                    _PRODUCT_SUMMARY_APPROVAL_AUDIT_STEP,
                    approval_payload["idempotency_key_hash"],
                ),
            )
            existing = await cur.fetchone()
        if existing is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_product_summary_audit_insert_failed",
                status_code=500,
            )
        return dict(existing.get("info") or {})

    async def prepare_openai_description_generation_request(
        self,
        conn: Any | None,
        *,
        generation_payload: dict[str, Any],
        package_description_provider: Any | None = None,
        package_description_moderation_service: Any | None = None,
    ) -> _DescriptionGenerationProviderRequest:
        if conn is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_description_execution_connection_required",
                status_code=500,
            )
        provider = _resolve_operator_package_description_provider(
            package_description_provider
        )
        moderation_service = (
            package_description_moderation_service
            or FakeSpecialOfferPackageDescriptionModerationService()
        )
        offer = await self._load_offer_for_description_generation(
            conn,
            generation_payload=generation_payload,
        )
        current_binding = await self._load_current_package_description_binding_for_generation(
            conn,
            generation_payload=generation_payload,
        )
        if current_binding is not None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_description_current_binding_already_exists",
                details={
                    "special_offer_id": generation_payload["special_offer_id"],
                    "generation_id": str(current_binding.get("generation_id") or ""),
                },
            )

        package_input = (
            await description_input_service.build_special_offer_package_description_input(
                conn,
                special_offer_id=generation_payload["special_offer_id"],
            )
        )
        self._validate_description_generation_input(
            package_input=package_input,
            generation_payload=generation_payload,
        )
        prompt_bundle = (
            description_prompt_service.build_special_offer_package_description_prompt(
                package_input
            )
        )
        execution_payload = _description_generation_execution_payload(
            generation_payload=generation_payload,
            package_input=package_input,
            prompt_bundle=prompt_bundle,
            provider=provider,
            offer=offer,
        )
        existing = await self._load_existing_description_generation_execution(
            conn,
            execution_payload=execution_payload,
        )
        return _DescriptionGenerationProviderRequest(
            execution_payload=execution_payload,
            package_input=package_input,
            prompt_bundle=prompt_bundle,
            provider=provider,
            moderation_service=moderation_service,
            existing_generation=existing,
        )

    async def write_openai_description_generation(
        self,
        conn: Any | None,
        *,
        provider_request: _DescriptionGenerationProviderRequest,
        provider_result: Any | None,
    ) -> dict[str, Any]:
        if conn is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_description_execution_connection_required",
                status_code=500,
            )
        execution_payload = provider_request.execution_payload
        await self._lock_description_generation_idempotency_key(
            conn,
            execution_payload=execution_payload,
        )
        offer = await self._load_offer_for_description_generation(
            conn,
            generation_payload=execution_payload,
        )
        current_binding = await self._load_current_package_description_binding_for_generation(
            conn,
            generation_payload=execution_payload,
        )
        if current_binding is not None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_description_current_binding_already_exists",
                details={
                    "special_offer_id": execution_payload["special_offer_id"],
                    "generation_id": str(current_binding.get("generation_id") or ""),
                },
            )
        package_input = (
            await description_input_service.build_special_offer_package_description_input(
                conn,
                special_offer_id=execution_payload["special_offer_id"],
            )
        )
        self._validate_description_generation_input(
            package_input=package_input,
            generation_payload=execution_payload,
        )
        prompt_bundle = (
            description_prompt_service.build_special_offer_package_description_prompt(
                package_input
            )
        )
        self._validate_description_generation_preflight_unchanged(
            execution_payload=execution_payload,
            package_input=package_input,
            prompt_bundle=prompt_bundle,
            offer=offer,
        )
        existing = await self._load_existing_description_generation_execution(
            conn,
            execution_payload=execution_payload,
        )
        if existing is not None:
            if not str(existing.get("moderation_event_id") or "").strip():
                existing = await self._ensure_description_generation_moderation(
                    conn,
                    execution_payload=execution_payload,
                    package_input=package_input,
                    prompt_bundle=prompt_bundle,
                    moderation_service=provider_request.moderation_service,
                    generation_row=existing,
                )
            await self.insert_description_generation_audit(
                conn,
                execution_payload=execution_payload,
                generation_row=existing,
                result="already_exists",
            )
            return {
                **existing,
                "idempotency_key_hash": execution_payload["idempotency_key_hash"],
                "created": False,
            }
        if provider_result is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_description_provider_result_required",
                status_code=500,
            )
        return await self._insert_openai_description_generation_result(
            conn,
            execution_payload=execution_payload,
            package_input=package_input,
            prompt_bundle=prompt_bundle,
            moderation_service=provider_request.moderation_service,
            provider_result=provider_result,
        )

    async def _insert_openai_description_generation_result(
        self,
        conn: Any,
        *,
        execution_payload: dict[str, Any],
        package_input: Any,
        prompt_bundle: Any,
        moderation_service: Any,
        provider_result: Any,
    ) -> dict[str, Any]:
        generated_text = description_service._normalize_generated_text(
            provider_result.generated_text
        )
        generated_text_hash = description_service._hash_generated_text(generated_text)
        normalized_provider_result = (
            description_provider_service.SpecialOfferPackageDescriptionProviderResult(
                generated_text=generated_text,
                provider_name=provider_result.provider_name,
                provider_model=provider_result.provider_model,
                provider_model_version=provider_result.provider_model_version,
                provider_generation_id=provider_result.provider_generation_id,
                metadata=dict(provider_result.metadata or {}),
            )
        )
        moderation_result = moderation_service.moderate_text(
            package_input=package_input,
            prompt_bundle=prompt_bundle,
            provider_result=normalized_provider_result,
            generated_text_hash=generated_text_hash,
        )
        generation_row = await package_description_repo.insert_package_description_generation(
            conn,
            generation_id=execution_payload["generation_id"],
            special_offer_id=execution_payload["special_offer_id"],
            description_profile=package_input.payload["description_profile"],
            runtime_language=package_input.payload["runtime_language"],
            input_hash=package_input.input_hash,
            input_payload=package_input.payload,
            prompt_template_version=prompt_bundle.template_version,
            prompt_template_hash=prompt_bundle.template_hash,
            provider_name=normalized_provider_result.provider_name,
            provider_model=normalized_provider_result.provider_model,
            provider_model_version=normalized_provider_result.provider_model_version,
            provider_generation_id=normalized_provider_result.provider_generation_id,
            generated_text=generated_text,
            generated_text_hash=generated_text_hash,
            parent_generation_id=None,
            created_by_subject_id=execution_payload["operator_subject_id"],
            request_id=execution_payload["request_id"],
            metadata={
                "runtime": "canonical_family_offer_preparation_execute",
                "plan_digest": execution_payload["source_evidence"]["plan_digest"],
                "action_id": execution_payload["source_evidence"]["action"][
                    "action_id"
                ],
                "course_group_id": execution_payload["course_group_id"],
                "input_payload_hash": package_input.input_hash,
                "prompt_text_hash": _sha256_text(prompt_bundle.prompt_text),
                "provider_metadata": normalized_provider_result.metadata,
                "idempotency_key_hash": execution_payload["idempotency_key_hash"],
            },
        )
        moderation_row = await package_description_repo.insert_package_description_moderation_event(
            conn,
            generation_id=execution_payload["generation_id"],
            moderation_status=moderation_result.moderation_status,
            moderation_reason_code=moderation_result.reason_code,
            moderation_provider=moderation_result.moderation_provider,
            moderation_provider_version=moderation_result.moderation_provider_version,
            moderation_payload_hash=moderation_result.moderation_payload_hash,
            actor_subject_id=execution_payload["operator_subject_id"],
            metadata={
                "runtime": "canonical_family_offer_preparation_execute",
                "plan_digest": execution_payload["source_evidence"]["plan_digest"],
                "action_id": execution_payload["source_evidence"]["action"][
                    "action_id"
                ],
                "moderation": moderation_result.metadata,
                "idempotency_key_hash": execution_payload["idempotency_key_hash"],
            },
        )
        row = _description_generation_execution_row(
            generation_row=generation_row,
            moderation_row=moderation_row,
        )
        await self.insert_description_generation_audit(
            conn,
            execution_payload=execution_payload,
            generation_row=row,
            result="created",
        )
        return {
            **row,
            "idempotency_key_hash": execution_payload["idempotency_key_hash"],
            "created": True,
        }

    async def _load_offer_for_description_generation(
        self,
        conn: Any,
        *,
        generation_payload: dict[str, Any],
    ) -> dict[str, Any]:
        query = """
            select
                id::text as special_offer_id,
                teacher_id::text as teacher_id,
                product_title,
                product_tagline,
                product_description,
                state_hash,
                prepared_state_hash,
                prepared_at,
                stripe_product_id,
                active_stripe_price_id,
                sellable,
                lifecycle_status
            from app.special_offers
            where id = %s::uuid
              and teacher_id = %s::uuid
            for update
            limit 1
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (
                    generation_payload["special_offer_id"],
                    generation_payload["teacher_id"],
                ),
            )
            row = await cur.fetchone()
        if row is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_description_special_offer_not_found",
                status_code=404,
            )
        offer = dict(row)
        if str(offer.get("lifecycle_status") or "").strip().lower() == "archived":
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_description_target_archived",
                details={"special_offer_id": generation_payload["special_offer_id"]},
            )
        if not str(offer.get("product_title") or "").strip():
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_description_product_title_missing",
                details={"special_offer_id": generation_payload["special_offer_id"]},
            )
        if (
            bool(offer.get("sellable"))
            or offer.get("prepared_state_hash") is not None
            or offer.get("prepared_at") is not None
            or offer.get("active_stripe_price_id") is not None
        ):
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_description_stale_runtime_state_exists",
                details={
                    "special_offer_id": generation_payload["special_offer_id"],
                    "sellable": bool(offer.get("sellable")),
                    "prepared_state_hash_present": (
                        offer.get("prepared_state_hash") is not None
                    ),
                    "prepared_at_present": offer.get("prepared_at") is not None,
                    "active_stripe_price_id": offer.get("active_stripe_price_id"),
                },
            )
        return offer

    async def _load_current_package_description_binding_for_generation(
        self,
        conn: Any,
        *,
        generation_payload: dict[str, Any],
    ) -> dict[str, Any] | None:
        query = """
            select
                generation_id::text as generation_id,
                generated_text_hash,
                moderation_status
            from app.special_offer_package_description_current_binding
            where special_offer_id = %s::uuid
            limit 1
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (generation_payload["special_offer_id"],))
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    def _validate_description_generation_input(
        self,
        *,
        package_input: Any,
        generation_payload: dict[str, Any],
    ) -> None:
        payload_courses = [
            str(course.get("course_id") or "")
            for course in package_input.payload.get("selected_courses", [])
        ]
        if payload_courses != [str(item) for item in generation_payload["package_course_ids"]]:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_description_package_drift",
                details={
                    "special_offer_id": generation_payload["special_offer_id"],
                    "expected_course_ids": generation_payload["package_course_ids"],
                    "actual_course_ids": payload_courses,
                },
            )

    def _validate_description_generation_preflight_unchanged(
        self,
        *,
        execution_payload: dict[str, Any],
        package_input: Any,
        prompt_bundle: Any,
        offer: dict[str, Any],
    ) -> None:
        material = dict(execution_payload.get("idempotency_material") or {})
        current = {
            "product_title": str(offer.get("product_title") or "").strip(),
            "product_tagline": str(offer.get("product_tagline") or "").strip(),
            "runtime_language": package_input.payload.get("runtime_language"),
            "input_hash": package_input.input_hash,
            "prompt_template_version": prompt_bundle.template_version,
            "prompt_template_hash": prompt_bundle.template_hash,
            "prompt_text_hash": _sha256_text(prompt_bundle.prompt_text),
        }
        expected = {
            key: material.get(key)
            for key in (
                "product_title",
                "product_tagline",
                "runtime_language",
                "input_hash",
                "prompt_template_version",
                "prompt_template_hash",
                "prompt_text_hash",
            )
        }
        if current != expected:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_description_preflight_drift",
                details={
                    "special_offer_id": execution_payload["special_offer_id"],
                    "expected": expected,
                    "current": current,
                },
            )

    async def _lock_description_generation_idempotency_key(
        self,
        conn: Any,
        *,
        execution_payload: dict[str, Any],
    ) -> None:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                "select pg_advisory_xact_lock(%s)",
                (execution_payload["advisory_lock_key"],),
            )

    async def _load_existing_description_generation_execution(
        self,
        conn: Any,
        *,
        execution_payload: dict[str, Any],
    ) -> dict[str, Any] | None:
        query = """
            with latest_moderation as (
              select distinct on (me.generation_id)
                me.generation_id,
                me.id::text as moderation_event_id,
                me.moderation_status,
                me.moderation_reason_code,
                me.moderation_provider,
                me.moderation_provider_version,
                me.moderation_payload_hash,
                me.metadata as moderation_metadata
              from app.special_offer_package_description_moderation_events as me
              order by me.generation_id, me.event_sequence desc
            )
            select
              g.id::text as generation_id,
              g.special_offer_id::text as special_offer_id,
              g.description_profile,
              g.runtime_language,
              g.input_hash,
              g.prompt_template_version,
              g.prompt_template_hash,
              g.provider_name,
              g.provider_model,
              g.provider_model_version,
              g.provider_generation_id,
              g.generated_text,
              g.generated_text_hash,
              g.request_id,
              g.metadata,
              lm.moderation_event_id,
              lm.moderation_status,
              lm.moderation_reason_code,
              lm.moderation_provider,
              lm.moderation_provider_version,
              lm.moderation_payload_hash,
              lm.moderation_metadata
            from app.special_offer_package_description_generations as g
            left join latest_moderation as lm
              on lm.generation_id = g.id
            where g.special_offer_id = %s::uuid
              and g.request_id = %s
            limit 1
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (
                    execution_payload["special_offer_id"],
                    execution_payload["request_id"],
                ),
            )
            row = await cur.fetchone()
        if row is None:
            return None
        result = dict(row)
        if result.get("generation_id") != execution_payload["generation_id"]:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_description_idempotency_conflict",
                details={
                    "special_offer_id": execution_payload["special_offer_id"],
                    "request_id": execution_payload["request_id"],
                },
            )
        expected = execution_payload["idempotency_material"]
        observed_matches = (
            result.get("input_hash") == expected["input_hash"]
            and result.get("prompt_template_version")
            == expected["prompt_template_version"]
            and result.get("prompt_template_hash") == expected["prompt_template_hash"]
            and result.get("provider_name") == expected["provider"]
            and result.get("provider_model") == expected["model"]
            and (result.get("provider_model_version") or None)
            == (expected.get("provider_model_version") or None)
        )
        if not observed_matches:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_description_idempotency_conflict",
                details={
                    "special_offer_id": execution_payload["special_offer_id"],
                    "generation_id": result.get("generation_id"),
                    "request_id": execution_payload["request_id"],
                },
            )
        return result

    async def _ensure_description_generation_moderation(
        self,
        conn: Any,
        *,
        execution_payload: dict[str, Any],
        package_input: Any,
        prompt_bundle: Any,
        moderation_service: Any,
        generation_row: dict[str, Any],
    ) -> dict[str, Any]:
        generated_text = description_service._normalize_generated_text(
            generation_row.get("generated_text")
        )
        generated_text_hash = description_service._hash_generated_text(generated_text)
        if generated_text_hash != generation_row.get("generated_text_hash"):
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_description_existing_text_hash_mismatch",
                details={"generation_id": generation_row.get("generation_id")},
            )
        provider_result = (
            description_provider_service.SpecialOfferPackageDescriptionProviderResult(
                generated_text=generated_text,
                provider_name=str(generation_row.get("provider_name") or ""),
                provider_model=str(generation_row.get("provider_model") or ""),
                provider_model_version=generation_row.get("provider_model_version"),
                provider_generation_id=str(
                    generation_row.get("provider_generation_id") or ""
                ),
                metadata=dict(generation_row.get("metadata") or {}),
            )
        )
        moderation_result = moderation_service.moderate_text(
            package_input=package_input,
            prompt_bundle=prompt_bundle,
            provider_result=provider_result,
            generated_text_hash=generated_text_hash,
        )
        moderation_row = await package_description_repo.insert_package_description_moderation_event(
            conn,
            generation_id=execution_payload["generation_id"],
            moderation_status=moderation_result.moderation_status,
            moderation_reason_code=moderation_result.reason_code,
            moderation_provider=moderation_result.moderation_provider,
            moderation_provider_version=moderation_result.moderation_provider_version,
            moderation_payload_hash=moderation_result.moderation_payload_hash,
            actor_subject_id=execution_payload["operator_subject_id"],
            metadata={
                "runtime": "canonical_family_offer_preparation_execute",
                "plan_digest": execution_payload["source_evidence"]["plan_digest"],
                "action_id": execution_payload["source_evidence"]["action"][
                    "action_id"
                ],
                "moderation": moderation_result.metadata,
                "idempotency_key_hash": execution_payload["idempotency_key_hash"],
                "recovered_existing_generation": True,
            },
        )
        return {
            **generation_row,
            "moderation_event_id": str(moderation_row["id"]),
            "moderation_status": moderation_row["moderation_status"],
            "moderation_reason_code": moderation_row.get("moderation_reason_code"),
            "moderation_provider": moderation_row.get("moderation_provider"),
            "moderation_provider_version": moderation_row.get(
                "moderation_provider_version"
            ),
            "moderation_payload_hash": moderation_row.get("moderation_payload_hash"),
            "moderation_metadata": moderation_row.get("metadata"),
        }

    async def insert_description_generation_audit(
        self,
        conn: Any | None,
        *,
        execution_payload: dict[str, Any],
        generation_row: dict[str, Any],
        result: str,
    ) -> dict[str, Any]:
        if conn is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_description_audit_connection_required",
                status_code=500,
            )
        info = {
            "runtime": "canonical_family_offer_preparation_execute",
            "action_type": "GENERATE_OPENAI_DESCRIPTION",
            "result": result,
            "plan_digest": execution_payload["source_evidence"]["plan_digest"],
            "action_id": execution_payload["source_evidence"]["action"]["action_id"],
            "course_group_id": execution_payload["course_group_id"],
            "special_offer_id": execution_payload["special_offer_id"],
            "generation_id": generation_row["generation_id"],
            "moderation_event_id": generation_row["moderation_event_id"],
            "prompt_template_version": generation_row["prompt_template_version"],
            "prompt_hash": generation_row["prompt_template_hash"],
            "input_hash": generation_row["input_hash"],
            "generated_text_hash": generation_row["generated_text_hash"],
            "provider": generation_row["provider_name"],
            "model": generation_row["provider_model"],
            "provider_model_version": generation_row.get("provider_model_version"),
            "provider_generation_id": generation_row["provider_generation_id"],
            "idempotency_key_hash": execution_payload["idempotency_key_hash"],
            "operator_subject_id": execution_payload["operator_subject_id"],
            "operator_reason": execution_payload["operator_reason"],
            "before_snapshot": execution_payload["before_snapshot"],
            "after_snapshot": {
                "package_description_generation": {
                    "generation_id": generation_row["generation_id"],
                    "special_offer_id": generation_row["special_offer_id"],
                    "input_hash": generation_row["input_hash"],
                    "generated_text_hash": generation_row["generated_text_hash"],
                    "request_id": generation_row.get("request_id"),
                },
                "package_description_moderation": {
                    "moderation_event_id": generation_row["moderation_event_id"],
                    "moderation_status": generation_row.get("moderation_status"),
                    "moderation_reason_code": generation_row.get(
                        "moderation_reason_code"
                    ),
                    "moderation_payload_hash": generation_row.get(
                        "moderation_payload_hash"
                    ),
                },
                "current_binding_changed": False,
                "product_description_changed": False,
                "state_hash_changed": False,
            },
            "source_evidence": execution_payload["source_evidence"],
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        insert_query = """
            insert into app.billing_logs (
                user_id,
                related_order_id,
                step,
                info
            )
            select
                %s::uuid,
                null,
                %s,
                %s::jsonb
            where not exists (
                select 1
                from app.billing_logs
                where step = %s
                  and info ->> 'idempotency_key_hash' = %s
            )
            returning info
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                insert_query,
                (
                    execution_payload["operator_subject_id"],
                    _DESCRIPTION_GENERATION_AUDIT_STEP,
                    _json_dumps(info),
                    _DESCRIPTION_GENERATION_AUDIT_STEP,
                    execution_payload["idempotency_key_hash"],
                ),
            )
            inserted = await cur.fetchone()
        if inserted is not None:
            return dict(inserted.get("info") or {})
        select_query = """
            select info
            from app.billing_logs
            where step = %s
              and info ->> 'idempotency_key_hash' = %s
            limit 1
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                select_query,
                (
                    _DESCRIPTION_GENERATION_AUDIT_STEP,
                    execution_payload["idempotency_key_hash"],
                ),
            )
            existing = await cur.fetchone()
        if existing is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "generate_description_audit_insert_failed",
                status_code=500,
            )
        return dict(existing.get("info") or {})

    async def approve_package_description_generation_current(
        self,
        conn: Any | None,
        *,
        current_payload: dict[str, Any],
    ) -> dict[str, Any]:
        if conn is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_description_current_connection_required",
                status_code=500,
            )
        await self._lock_description_current_idempotency_key(
            conn,
            current_payload=current_payload,
        )
        await self._load_offer_for_description_current_binding(
            conn,
            current_payload=current_payload,
        )
        generation = await self._load_package_description_generation_for_current_binding(
            conn,
            current_payload=current_payload,
        )
        previous_current = await self._load_current_package_description_binding_for_current_approval(
            conn,
            current_payload=current_payload,
        )
        if previous_current is not None and str(
            previous_current.get("generation_id") or ""
        ) != current_payload["generation_id"]:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_description_current_conflicting_binding_exists",
                details={
                    "special_offer_id": current_payload["special_offer_id"],
                    "previous_current_generation_id": str(
                        previous_current.get("generation_id") or ""
                    ),
                    "candidate_generation_id": current_payload["generation_id"],
                },
            )
        existing_event = await self._load_package_description_binding_event_by_request_id(
            conn,
            current_payload=current_payload,
        )
        if existing_event is not None:
            row = self._description_current_binding_row(
                current_payload=current_payload,
                generation=generation,
                binding_event=existing_event,
                previous_current=previous_current,
                created=False,
            )
            await self.insert_description_current_binding_audit(
                conn,
                current_payload=current_payload,
                current_row=row,
                result="already_current",
            )
            return row
        if previous_current is not None:
            row = self._description_current_binding_row(
                current_payload=current_payload,
                generation=generation,
                binding_event=previous_current,
                previous_current=previous_current,
                created=False,
            )
            await self.insert_description_current_binding_audit(
                conn,
                current_payload=current_payload,
                current_row=row,
                result="already_current",
            )
            return row

        binding_event = await package_description_repo.insert_package_description_binding_event(
            conn,
            special_offer_id=current_payload["special_offer_id"],
            generation_id=current_payload["generation_id"],
            binding_status="bound",
            actor_subject_id=current_payload["operator_subject_id"],
            reason_code="canonical_family_offer_operator_current_description",
            request_id=current_payload["request_id"],
            metadata={
                "runtime": "canonical_family_offer_preparation_execute",
                "plan_digest": current_payload["source_evidence"]["plan_digest"],
                "action_id": current_payload["source_evidence"]["action"][
                    "action_id"
                ],
                "course_group_id": current_payload["course_group_id"],
                "idempotency_key_hash": current_payload["idempotency_key_hash"],
            },
        )
        row = self._description_current_binding_row(
            current_payload=current_payload,
            generation=generation,
            binding_event=binding_event,
            previous_current=previous_current,
            created=True,
        )
        await self.insert_description_current_binding_audit(
            conn,
            current_payload=current_payload,
            current_row=row,
            result="created",
        )
        return row

    async def _lock_description_current_idempotency_key(
        self,
        conn: Any,
        *,
        current_payload: dict[str, Any],
    ) -> None:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                "select pg_advisory_xact_lock(%s)",
                (current_payload["advisory_lock_key"],),
            )

    async def _load_offer_for_description_current_binding(
        self,
        conn: Any,
        *,
        current_payload: dict[str, Any],
    ) -> dict[str, Any]:
        query = """
            select
                id::text as special_offer_id,
                teacher_id::text as teacher_id,
                product_description,
                state_hash,
                prepared_state_hash,
                prepared_at,
                active_stripe_price_id,
                sellable,
                lifecycle_status
            from app.special_offers
            where id = %s::uuid
              and teacher_id = %s::uuid
            for update
            limit 1
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (
                    current_payload["special_offer_id"],
                    current_payload["teacher_id"],
                ),
            )
            row = await cur.fetchone()
        if row is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_description_current_special_offer_not_found",
                status_code=404,
            )
        offer = dict(row)
        if str(offer.get("lifecycle_status") or "").strip().lower() == "archived":
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_description_current_target_archived",
                details={"special_offer_id": current_payload["special_offer_id"]},
            )
        if (
            bool(offer.get("sellable"))
            or offer.get("prepared_state_hash") is not None
            or offer.get("prepared_at") is not None
            or offer.get("active_stripe_price_id") is not None
        ):
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_description_current_stale_runtime_state_exists",
                details={
                    "special_offer_id": current_payload["special_offer_id"],
                    "sellable": bool(offer.get("sellable")),
                    "prepared_state_hash_present": (
                        offer.get("prepared_state_hash") is not None
                    ),
                    "prepared_at_present": offer.get("prepared_at") is not None,
                    "active_stripe_price_id": offer.get("active_stripe_price_id"),
                },
            )
        return offer

    async def _load_package_description_generation_for_current_binding(
        self,
        conn: Any,
        *,
        current_payload: dict[str, Any],
    ) -> dict[str, Any]:
        query = """
            with latest_moderation as (
              select distinct on (me.generation_id)
                me.generation_id,
                me.id::text as moderation_event_id,
                me.moderation_status,
                me.moderation_reason_code,
                me.event_sequence
              from app.special_offer_package_description_moderation_events as me
              order by me.generation_id, me.event_sequence desc
            )
            select
              g.id::text as generation_id,
              g.special_offer_id::text as special_offer_id,
              g.generated_text,
              g.generated_text_hash,
              lm.moderation_event_id,
              lm.moderation_status,
              lm.moderation_reason_code
            from app.special_offer_package_description_generations as g
            left join latest_moderation as lm
              on lm.generation_id = g.id
            where g.id = %s::uuid
            limit 1
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (current_payload["generation_id"],))
            row = await cur.fetchone()
        if row is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_description_current_generation_missing",
                status_code=404,
                details={"generation_id": current_payload["generation_id"]},
            )
        generation = dict(row)
        if generation.get("special_offer_id") != current_payload["special_offer_id"]:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_description_current_generation_offer_mismatch",
                details={
                    "generation_id": current_payload["generation_id"],
                    "generation_special_offer_id": generation.get("special_offer_id"),
                    "expected_special_offer_id": current_payload["special_offer_id"],
                },
            )
        generated_text = description_service._normalize_generated_text(
            generation.get("generated_text")
        )
        generated_text_hash = description_service._hash_generated_text(
            generated_text
        )
        if generated_text_hash != generation.get("generated_text_hash"):
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_description_current_generated_text_hash_mismatch",
                details={"generation_id": current_payload["generation_id"]},
            )
        if generated_text_hash != current_payload["generated_text_hash"]:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_description_current_plan_hash_mismatch",
                details={
                    "generation_id": current_payload["generation_id"],
                    "expected_generated_text_hash": current_payload[
                        "generated_text_hash"
                    ],
                    "actual_generated_text_hash": generated_text_hash,
                },
            )
        if not str(generation.get("moderation_event_id") or "").strip():
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_description_current_moderation_missing",
                details={"generation_id": current_payload["generation_id"]},
            )
        if (
            current_payload["moderation_event_id"]
            and generation.get("moderation_event_id")
            != current_payload["moderation_event_id"]
        ):
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_description_current_moderation_mismatch",
                details={
                    "generation_id": current_payload["generation_id"],
                    "expected_moderation_event_id": current_payload[
                        "moderation_event_id"
                    ],
                    "actual_moderation_event_id": generation.get(
                        "moderation_event_id"
                    ),
                },
            )
        if generation.get("moderation_status") != "approved":
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_description_current_generation_not_approved",
                details={
                    "generation_id": current_payload["generation_id"],
                    "moderation_status": generation.get("moderation_status"),
                    "moderation_reason_code": generation.get(
                        "moderation_reason_code"
                    ),
                },
            )
        return generation

    async def _load_current_package_description_binding_for_current_approval(
        self,
        conn: Any,
        *,
        current_payload: dict[str, Any],
    ) -> dict[str, Any] | None:
        query = """
            with latest_binding as (
              select distinct on (be.special_offer_id)
                be.id::text as binding_event_id,
                be.special_offer_id,
                be.generation_id,
                be.binding_status,
                be.event_sequence as binding_event_sequence
              from app.special_offer_package_description_binding_events as be
              where be.special_offer_id = %s::uuid
              order by be.special_offer_id, be.event_sequence desc
            ),
            latest_moderation as (
              select distinct on (me.generation_id)
                me.generation_id,
                me.event_sequence as moderation_event_sequence,
                me.moderation_status
              from app.special_offer_package_description_moderation_events as me
              order by me.generation_id, me.event_sequence desc
            )
            select
                lb.binding_event_id,
                lb.generation_id::text as generation_id,
                lb.binding_event_sequence,
                g.generated_text_hash,
                lm.moderation_event_sequence,
                lm.moderation_status
            from latest_binding as lb
            join app.special_offer_package_description_generations as g
              on g.id = lb.generation_id
            join latest_moderation as lm
              on lm.generation_id = g.id
            where lb.binding_status = 'bound'
              and lm.moderation_status = 'approved'
            limit 1
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (current_payload["special_offer_id"],))
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    async def _load_package_description_binding_event_by_request_id(
        self,
        conn: Any,
        *,
        current_payload: dict[str, Any],
    ) -> dict[str, Any] | None:
        query = """
            select
                id::text as binding_event_id,
                special_offer_id::text as special_offer_id,
                generation_id::text as generation_id,
                binding_status,
                request_id
            from app.special_offer_package_description_binding_events
            where special_offer_id = %s::uuid
              and request_id = %s
            limit 1
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (
                    current_payload["special_offer_id"],
                    current_payload["request_id"],
                ),
            )
            row = await cur.fetchone()
        if row is None:
            return None
        event = dict(row)
        if (
            event.get("generation_id") != current_payload["generation_id"]
            or event.get("binding_status") != "bound"
        ):
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_description_current_idempotency_conflict",
                details={
                    "special_offer_id": current_payload["special_offer_id"],
                    "request_id": current_payload["request_id"],
                },
            )
        return event

    def _description_current_binding_row(
        self,
        *,
        current_payload: dict[str, Any],
        generation: dict[str, Any],
        binding_event: dict[str, Any],
        previous_current: dict[str, Any] | None,
        created: bool,
    ) -> dict[str, Any]:
        return {
            "special_offer_id": current_payload["special_offer_id"],
            "generation_id": current_payload["generation_id"],
            "binding_event_id": str(
                binding_event.get("binding_event_id")
                or binding_event.get("id")
                or ""
            ),
            "moderation_event_id": generation["moderation_event_id"],
            "generated_text_hash": generation["generated_text_hash"],
            "previous_current_generation_id": (
                str(previous_current.get("generation_id") or "")
                if previous_current is not None
                else None
            ),
            "new_current_generation_id": current_payload["generation_id"],
            "idempotency_key_hash": current_payload["idempotency_key_hash"],
            "created": created,
        }

    async def insert_description_current_binding_audit(
        self,
        conn: Any | None,
        *,
        current_payload: dict[str, Any],
        current_row: dict[str, Any],
        result: str,
    ) -> dict[str, Any]:
        if conn is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_description_current_audit_connection_required",
                status_code=500,
            )
        info = {
            "runtime": "canonical_family_offer_preparation_execute",
            "action_type": "APPROVE_PACKAGE_DESCRIPTION_GENERATION_CURRENT",
            "result": result,
            "plan_digest": current_payload["source_evidence"]["plan_digest"],
            "action_id": current_payload["source_evidence"]["action"]["action_id"],
            "course_group_id": current_payload["course_group_id"],
            "special_offer_id": current_payload["special_offer_id"],
            "generation_id": current_row["generation_id"],
            "moderation_event_id": current_row["moderation_event_id"],
            "generated_text_hash": current_row["generated_text_hash"],
            "previous_current_generation_id": current_row[
                "previous_current_generation_id"
            ],
            "new_current_generation_id": current_row["new_current_generation_id"],
            "idempotency_key_hash": current_payload["idempotency_key_hash"],
            "operator_subject_id": current_payload["operator_subject_id"],
            "operator_reason": current_payload["operator_reason"],
            "before_snapshot": current_payload["before_snapshot"],
            "after_snapshot": {
                "package_description_binding": {
                    "binding_event_id": current_row["binding_event_id"],
                    "special_offer_id": current_payload["special_offer_id"],
                    "generation_id": current_row["generation_id"],
                    "binding_status": "bound",
                },
                "product_description_changed": False,
                "state_hash_changed": False,
            },
            "source_evidence": current_payload["source_evidence"],
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        insert_query = """
            insert into app.billing_logs (
                user_id,
                related_order_id,
                step,
                info
            )
            select
                %s::uuid,
                null,
                %s,
                %s::jsonb
            where not exists (
                select 1
                from app.billing_logs
                where step = %s
                  and info ->> 'idempotency_key_hash' = %s
            )
            returning info
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                insert_query,
                (
                    current_payload["operator_subject_id"],
                    _DESCRIPTION_CURRENT_BINDING_AUDIT_STEP,
                    _json_dumps(info),
                    _DESCRIPTION_CURRENT_BINDING_AUDIT_STEP,
                    current_payload["idempotency_key_hash"],
                ),
            )
            inserted = await cur.fetchone()
        if inserted is not None:
            return dict(inserted.get("info") or {})
        select_query = """
            select info
            from app.billing_logs
            where step = %s
              and info ->> 'idempotency_key_hash' = %s
            limit 1
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                select_query,
                (
                    _DESCRIPTION_CURRENT_BINDING_AUDIT_STEP,
                    current_payload["idempotency_key_hash"],
                ),
            )
            existing = await cur.fetchone()
        if existing is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "approve_description_current_audit_insert_failed",
                status_code=500,
            )
        return dict(existing.get("info") or {})

    async def set_special_offer_stripe_product_id(
        self,
        conn: Any | None,
        *,
        product_payload: dict[str, Any],
    ) -> dict[str, Any]:
        if conn is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "stripe_product_execution_connection_required",
                status_code=500,
            )
        update_query = """
            update app.special_offers
               set stripe_product_id = %s
             where id = %s::uuid
               and teacher_id = %s::uuid
               and (
                    stripe_product_id is null
                    or stripe_product_id = %s
               )
            returning
                id::text as special_offer_id,
                stripe_product_id
        """
        params = (
            product_payload["stripe_product_id"],
            product_payload["special_offer_id"],
            product_payload["teacher_id"],
            product_payload["stripe_product_id"],
        )
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(update_query, params)
            row = await cur.fetchone()
        if row is not None:
            result = dict(row)
            result["updated"] = True
            return result
        select_query = """
            select
                id::text as special_offer_id,
                stripe_product_id
            from app.special_offers
            where id = %s::uuid
              and teacher_id = %s::uuid
            limit 1
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                select_query,
                (
                    product_payload["special_offer_id"],
                    product_payload["teacher_id"],
                ),
            )
            existing = await cur.fetchone()
        if existing is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "stripe_product_special_offer_not_found",
                status_code=404,
            )
        existing_product = str(existing.get("stripe_product_id") or "").strip()
        if existing_product != product_payload["stripe_product_id"]:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "stripe_product_mapping_conflict",
                details={
                    "special_offer_id": product_payload["special_offer_id"],
                    "existing_stripe_product_id": existing_product,
                },
            )
        result = dict(existing)
        result["updated"] = False
        return result

    async def create_stripe_price_mapping(
        self,
        conn: Any | None,
        *,
        price_payload: dict[str, Any],
        stripe_price_provider: Any,
    ) -> dict[str, Any]:
        if conn is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "stripe_price_execution_connection_required",
                status_code=500,
            )
        await self._lock_stripe_price_idempotency_key(
            conn,
            price_payload=price_payload,
        )
        offer = await self._load_offer_for_stripe_price(
            conn,
            price_payload=price_payload,
        )
        existing = await self._load_matching_stripe_price_mapping(
            conn,
            price_payload=price_payload,
        )
        if existing is not None:
            await self.insert_stripe_price_audit(
                conn,
                price_payload=price_payload,
                mapping_row=existing,
                result="already_exists",
            )
            return {**existing, "created": False}
        await self._ensure_no_conflicting_stripe_price_mapping(
            conn,
            price_payload=price_payload,
        )
        price_result = await stripe_price_provider.ensure_price(price_payload)
        mapping_row = await self._insert_stripe_price_mapping(
            conn,
            price_payload=price_payload,
            stripe_price_id=price_result.stripe_price_id,
        )
        if mapping_row is None:
            existing_after_race = await self._load_matching_stripe_price_mapping(
                conn,
                price_payload=price_payload,
            )
            if existing_after_race is None:
                raise CanonicalFamilyOfferPreparationExecuteError(
                    "stripe_price_mapping_insert_failed",
                    status_code=500,
                    details={"special_offer_id": price_payload["special_offer_id"]},
                )
            await self.insert_stripe_price_audit(
                conn,
                price_payload=price_payload,
                mapping_row=existing_after_race,
                result="already_exists",
            )
            return {**existing_after_race, "created": False}
        await self.insert_stripe_price_audit(
            conn,
            price_payload=price_payload,
            mapping_row=mapping_row,
            result=price_result.result,
        )
        return {**mapping_row, "created": True, "offer_snapshot": offer}

    async def _lock_stripe_price_idempotency_key(
        self,
        conn: Any,
        *,
        price_payload: dict[str, Any],
    ) -> None:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                "select pg_advisory_xact_lock(%s)",
                (price_payload["advisory_lock_key"],),
            )

    async def _load_offer_for_stripe_price(
        self,
        conn: Any,
        *,
        price_payload: dict[str, Any],
    ) -> dict[str, Any]:
        query = """
            select
                id::text as special_offer_id,
                teacher_id::text as teacher_id,
                price_amount_cents,
                price_currency,
                state_hash,
                stripe_product_id,
                active_stripe_price_id,
                prepared_state_hash,
                prepared_at,
                sellable,
                lifecycle_status
            from app.special_offers
            where id = %s::uuid
              and teacher_id = %s::uuid
            for update
            limit 1
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (
                    price_payload["special_offer_id"],
                    price_payload["teacher_id"],
                ),
            )
            row = await cur.fetchone()
        if row is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "stripe_price_special_offer_not_found",
                status_code=404,
            )
        offer = dict(row)
        if str(offer.get("lifecycle_status") or "").strip().lower() == "archived":
            raise CanonicalFamilyOfferPreparationExecuteError(
                "create_stripe_price_target_archived",
                details={"special_offer_id": price_payload["special_offer_id"]},
            )
        if str(offer.get("stripe_product_id") or "").strip() != price_payload[
            "stripe_product_id"
        ]:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "create_stripe_price_stripe_product_mismatch",
                details={
                    "special_offer_id": price_payload["special_offer_id"],
                    "expected_stripe_product_id": price_payload["stripe_product_id"],
                    "actual_stripe_product_id": offer.get("stripe_product_id"),
                },
            )
        if str(offer.get("state_hash") or "").strip() != price_payload["state_hash"]:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "create_stripe_price_state_hash_mismatch",
                details={
                    "special_offer_id": price_payload["special_offer_id"],
                    "expected_state_hash": price_payload["state_hash"],
                    "actual_state_hash": offer.get("state_hash"),
                },
            )
        if int(offer.get("price_amount_cents") or 0) != price_payload[
            "price_amount_cents"
        ] or str(offer.get("price_currency") or "").strip().lower() != price_payload[
            "price_currency"
        ]:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "create_stripe_price_price_mismatch",
                details={
                    "special_offer_id": price_payload["special_offer_id"],
                    "expected_amount": price_payload["price_amount_cents"],
                    "actual_amount": offer.get("price_amount_cents"),
                    "expected_currency": price_payload["price_currency"],
                    "actual_currency": offer.get("price_currency"),
                },
            )
        if offer.get("active_stripe_price_id") is not None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "create_stripe_price_active_price_exists",
                details={
                    "special_offer_id": price_payload["special_offer_id"],
                    "active_stripe_price_id": offer.get("active_stripe_price_id"),
                },
            )
        return offer

    async def _load_matching_stripe_price_mapping(
        self,
        conn: Any,
        *,
        price_payload: dict[str, Any],
    ) -> dict[str, Any] | None:
        query = """
            select
                id::text as mapping_id,
                special_offer_id::text as special_offer_id,
                stripe_product_id,
                stripe_price_id,
                price_amount_cents,
                price_currency,
                state_hash,
                mapped_at,
                created_at
            from app.special_offer_stripe_price_mappings
            where special_offer_id = %s::uuid
              and stripe_product_id = %s
              and price_amount_cents = %s
              and price_currency = %s
              and state_hash = %s
            order by created_at asc
            limit 1
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (
                    price_payload["special_offer_id"],
                    price_payload["stripe_product_id"],
                    price_payload["price_amount_cents"],
                    price_payload["price_currency"],
                    price_payload["state_hash"],
                ),
            )
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    async def _ensure_no_conflicting_stripe_price_mapping(
        self,
        conn: Any,
        *,
        price_payload: dict[str, Any],
    ) -> None:
        query = """
            select
                id::text as mapping_id,
                stripe_product_id,
                stripe_price_id,
                price_amount_cents,
                price_currency,
                state_hash
            from app.special_offer_stripe_price_mappings
            where special_offer_id = %s::uuid
              and state_hash = %s
            limit 1
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (price_payload["special_offer_id"], price_payload["state_hash"]),
            )
            row = await cur.fetchone()
        if row is not None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "create_stripe_price_mapping_conflict",
                details={
                    "special_offer_id": price_payload["special_offer_id"],
                    "state_hash": price_payload["state_hash"],
                    "existing_mapping": dict(row),
                },
            )

    async def _insert_stripe_price_mapping(
        self,
        conn: Any,
        *,
        price_payload: dict[str, Any],
        stripe_price_id: str,
    ) -> dict[str, Any] | None:
        query = """
            insert into app.special_offer_stripe_price_mappings (
                special_offer_id,
                stripe_product_id,
                stripe_price_id,
                price_amount_cents,
                price_currency,
                state_hash,
                commerce_terms_hash
            )
            select
                so.id,
                %s,
                %s,
                %s,
                %s,
                %s,
                app.compute_special_offer_commerce_terms_hash(
                    so.id,
                    so.teacher_id,
                    %s,
                    %s
                )
            from app.special_offers as so
            where so.id = %s::uuid
            on conflict do nothing
            returning
                id::text as mapping_id,
                special_offer_id::text as special_offer_id,
                stripe_product_id,
                stripe_price_id,
                price_amount_cents,
                price_currency,
                state_hash,
                commerce_terms_hash,
                mapped_at,
                created_at
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (
                    price_payload["stripe_product_id"],
                    stripe_price_id,
                    price_payload["price_amount_cents"],
                    price_payload["price_currency"],
                    price_payload["state_hash"],
                    price_payload["price_amount_cents"],
                    price_payload["price_currency"],
                    price_payload["special_offer_id"],
                ),
            )
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    async def insert_stripe_price_audit(
        self,
        conn: Any | None,
        *,
        price_payload: dict[str, Any],
        mapping_row: dict[str, Any],
        result: str,
    ) -> dict[str, Any]:
        if conn is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "stripe_price_audit_connection_required",
                status_code=500,
            )
        info = {
            "runtime": "canonical_family_offer_preparation_execute",
            "action_type": "CREATE_STRIPE_PRICE",
            "result": result,
            "plan_digest": price_payload["source_evidence"]["plan_digest"],
            "action_id": price_payload["source_evidence"]["action"]["action_id"],
            "course_group_id": price_payload["course_group_id"],
            "special_offer_id": price_payload["special_offer_id"],
            "stripe_product_id": mapping_row["stripe_product_id"],
            "stripe_price_id": mapping_row["stripe_price_id"],
            "price_amount_cents": mapping_row["price_amount_cents"],
            "price_currency": mapping_row["price_currency"],
            "state_hash": mapping_row["state_hash"],
            "provider_idempotency_key_hash": price_payload[
                "provider_idempotency_key_hash"
            ],
            "idempotency_key_hash": price_payload["idempotency_key_hash"],
            "operator_subject_id": price_payload["operator_subject_id"],
            "operator_reason": price_payload["operator_reason"],
            "before_snapshot": price_payload["before_snapshot"],
            "after_snapshot": {
                "stripe_price_mapping": {
                    "mapping_id": mapping_row.get("mapping_id"),
                    "special_offer_id": mapping_row["special_offer_id"],
                    "stripe_product_id": mapping_row["stripe_product_id"],
                    "stripe_price_id": mapping_row["stripe_price_id"],
                    "price_amount_cents": mapping_row["price_amount_cents"],
                    "price_currency": mapping_row["price_currency"],
                    "state_hash": mapping_row["state_hash"],
                },
                "active_stripe_price_id_changed": False,
                "prepared_state_changed": False,
                "sellable_changed": False,
                "product_description_changed": False,
                "state_hash_changed": False,
                "family_binding_changed": False,
                "runtime_changed": False,
            },
            "source_evidence": price_payload["source_evidence"],
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        insert_query = """
            insert into app.billing_logs (
                user_id,
                related_order_id,
                step,
                info
            )
            select
                %s::uuid,
                null,
                %s,
                %s::jsonb
            where not exists (
                select 1
                from app.billing_logs
                where step = %s
                  and info ->> 'idempotency_key_hash' = %s
            )
            returning info
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                insert_query,
                (
                    price_payload["operator_subject_id"],
                    _STRIPE_PRICE_AUDIT_STEP,
                    _json_dumps(info),
                    _STRIPE_PRICE_AUDIT_STEP,
                    price_payload["idempotency_key_hash"],
                ),
            )
            inserted = await cur.fetchone()
        if inserted is not None:
            return dict(inserted.get("info") or {})
        select_query = """
            select info
            from app.billing_logs
            where step = %s
              and info ->> 'idempotency_key_hash' = %s
            limit 1
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                select_query,
                (
                    _STRIPE_PRICE_AUDIT_STEP,
                    price_payload["idempotency_key_hash"],
                ),
            )
            existing = await cur.fetchone()
        if existing is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "stripe_price_audit_insert_failed",
                status_code=500,
            )
        return dict(existing.get("info") or {})

    async def prepare_special_offer(
        self,
        conn: Any | None,
        *,
        prepare_payload: dict[str, Any],
    ) -> dict[str, Any]:
        if conn is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "prepare_special_offer_connection_required",
                status_code=500,
            )
        await self._lock_prepare_special_offer_idempotency_key(
            conn,
            prepare_payload=prepare_payload,
        )
        offer = await self._load_offer_for_prepare_special_offer(
            conn,
            prepare_payload=prepare_payload,
        )
        mapping = await self._load_prepare_special_offer_mapping(
            conn,
            prepare_payload=prepare_payload,
        )
        state_current = (
            str(offer.get("prepared_state_hash") or "").strip()
            == prepare_payload["state_hash"]
            and str(offer.get("active_stripe_price_id") or "").strip()
            == mapping["stripe_price_id"]
            and bool(offer.get("sellable"))
        )
        stamp_current = _commerce_terms_stamp_current(offer=offer, mapping=mapping)
        if state_current and stamp_current:
            row = self._prepare_special_offer_result_row(
                offer=offer,
                mapping=mapping,
                prepare_payload=prepare_payload,
                updated=False,
            )
            await self.insert_prepare_special_offer_audit(
                conn,
                prepare_payload=prepare_payload,
                prepare_row=row,
                result="already_current",
            )
            return row
        if state_current:
            # Prepared under the pre-V2_0159 model: the state hash, the mapped
            # price and sellable are all right, only the stamp is missing. The
            # repair is the same act the teacher chain performs for its legacy
            # rows — complete the mapping's terms hash under exact retained
            # proof, then stamp the offer — and nothing else on the row moves.
            stamped = await self._stamp_prepare_special_offer_commerce_terms(
                conn,
                prepare_payload=prepare_payload,
                offer=offer,
                mapping=mapping,
            )
            row = self._prepare_special_offer_result_row(
                offer=stamped["offer"],
                mapping=stamped["mapping"],
                prepare_payload=prepare_payload,
                updated=True,
                previous_offer=offer,
            )
            await self.insert_prepare_special_offer_audit(
                conn,
                prepare_payload=prepare_payload,
                prepare_row=row,
                result="commerce_terms_reconciled",
            )
            return row
        if str(offer.get("prepared_state_hash") or "").strip():
            raise CanonicalFamilyOfferPreparationExecuteError(
                "prepare_special_offer_prepared_state_conflict",
                details={
                    "special_offer_id": prepare_payload["special_offer_id"],
                    "prepared_state_hash": offer.get("prepared_state_hash"),
                    "expected_state_hash": prepare_payload["state_hash"],
                },
            )
        if offer.get("prepared_at") is not None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "prepare_special_offer_prepared_state_conflict",
                details={
                    "special_offer_id": prepare_payload["special_offer_id"],
                    "prepared_at_present": True,
                },
            )
        if str(offer.get("active_stripe_price_id") or "").strip():
            raise CanonicalFamilyOfferPreparationExecuteError(
                "prepare_special_offer_active_price_exists",
                details={
                    "special_offer_id": prepare_payload["special_offer_id"],
                    "active_stripe_price_id": offer.get("active_stripe_price_id"),
                },
            )
        if bool(offer.get("sellable")):
            raise CanonicalFamilyOfferPreparationExecuteError(
                "prepare_special_offer_stale_runtime_state_exists",
                details={
                    "special_offer_id": prepare_payload["special_offer_id"],
                    "sellable": True,
                },
            )
        existing_audit = await self._load_existing_prepare_special_offer_audit(
            conn,
            prepare_payload=prepare_payload,
        )
        if existing_audit is not None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "prepare_special_offer_existing_audit_without_current_state",
                details={"special_offer_id": prepare_payload["special_offer_id"]},
            )
        await self._activate_intro_transition_offer(
            conn,
            prepare_payload=prepare_payload,
        )
        updated = await self._update_special_offer_prepared_state(
            conn,
            prepare_payload=prepare_payload,
            mapping=mapping,
        )
        # The first-time prepare stamps too, so a platform offer born after
        # V2_0159 is checkout-ready the moment it is prepared — the
        # readiness surface reads the stamp, not the state hash.
        stamped = await self._stamp_prepare_special_offer_commerce_terms(
            conn,
            prepare_payload=prepare_payload,
            offer={**updated, "commerce_terms_hash": offer.get("commerce_terms_hash")},
            mapping=mapping,
        )
        row = self._prepare_special_offer_result_row(
            offer=stamped["offer"],
            mapping=stamped["mapping"],
            prepare_payload=prepare_payload,
            updated=True,
            previous_offer=offer,
        )
        await self.insert_prepare_special_offer_audit(
            conn,
            prepare_payload=prepare_payload,
            prepare_row=row,
            result="updated",
        )
        return row

    async def _stamp_prepare_special_offer_commerce_terms(
        self,
        conn: Any,
        *,
        prepare_payload: dict[str, Any],
        offer: dict[str, Any],
        mapping: dict[str, Any],
    ) -> dict[str, dict[str, Any]]:
        commerce_terms_hash = str(offer.get("commerce_terms_hash") or "").strip()
        if len(commerce_terms_hash) != 64:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "prepare_special_offer_commerce_terms_hash_unavailable",
                details={"special_offer_id": prepare_payload["special_offer_id"]},
            )
        reconciled_mapping = (
            await special_offers_repo.reconcile_legacy_special_offer_stripe_price_mapping(
                conn,
                special_offer_id=prepare_payload["special_offer_id"],
                teacher_id=prepare_payload["teacher_id"],
                stripe_product_id=str(mapping["stripe_product_id"]),
                stripe_price_id=str(mapping["stripe_price_id"]),
                price_amount_cents=int(mapping["price_amount_cents"]),
                price_currency=str(mapping["price_currency"]),
                state_hash=prepare_payload["state_hash"],
                commerce_terms_hash=commerce_terms_hash,
            )
        )
        if reconciled_mapping is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "prepare_special_offer_commerce_terms_mapping_conflict",
                details={
                    "special_offer_id": prepare_payload["special_offer_id"],
                    "mapping_id": mapping.get("mapping_id"),
                },
            )
        try:
            stamped_offer = await special_offers_repo.stamp_special_offer_commerce_terms(
                conn,
                special_offer_id=prepare_payload["special_offer_id"],
                teacher_id=prepare_payload["teacher_id"],
                commerce_terms_hash=commerce_terms_hash,
            )
        except LookupError as exc:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "prepare_special_offer_commerce_terms_stamp_conflict",
                details={"special_offer_id": prepare_payload["special_offer_id"]},
            ) from exc
        merged_offer = {
            **offer,
            "prepared_commerce_terms_hash": stamped_offer.get(
                "prepared_commerce_terms_hash"
            ),
            "commerce_prepared_at": stamped_offer.get("commerce_prepared_at"),
            "commerce_terms_hash": commerce_terms_hash,
        }
        merged_mapping = {
            **mapping,
            "mapping_id": str(reconciled_mapping.get("id") or mapping["mapping_id"]),
            "commerce_terms_hash": reconciled_mapping.get("commerce_terms_hash"),
        }
        return {"offer": merged_offer, "mapping": merged_mapping}

    async def _activate_intro_transition_offer(
        self,
        conn: Any,
        *,
        prepare_payload: dict[str, Any],
    ) -> None:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                select offer_class, lifecycle_status
                  from app.special_offers
                 where id = %s::uuid
                 for update
                """,
                (prepare_payload["special_offer_id"],),
            )
            row = await cur.fetchone()
        if row is None or row["offer_class"] != "intro_transition":
            return
        status = str(row["lifecycle_status"] or "").strip().lower()
        transitions = {
            "draft": ["prepared", "active"],
            "prepared": ["active"],
            "active": [],
        }.get(status)
        if transitions is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "prepare_special_offer_activation_invalid_lifecycle",
                details={
                    "special_offer_id": prepare_payload["special_offer_id"],
                    "lifecycle_status": status,
                },
            )
        previous = status
        for next_status in transitions:
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    update app.special_offers
                       set lifecycle_status = %s
                     where id = %s::uuid
                       and lifecycle_status = %s
                    returning id
                    """,
                    (
                        next_status,
                        prepare_payload["special_offer_id"],
                        previous,
                    ),
                )
                moved = await cur.fetchone()
                if moved is None:
                    raise CanonicalFamilyOfferPreparationExecuteError(
                        "prepare_special_offer_activation_transition_failed",
                        details={
                            "special_offer_id": prepare_payload[
                                "special_offer_id"
                            ],
                            "from": previous,
                            "to": next_status,
                        },
                    )
                await cur.execute(
                    """
                    insert into app.special_offer_lifecycle_events (
                        special_offer_id, previous_lifecycle_status,
                        next_lifecycle_status, actor_subject_id, reason_code,
                        metadata
                    )
                    values (%s::uuid, %s, %s, %s::uuid, %s, %s::jsonb)
                    """,
                    (
                        prepare_payload["special_offer_id"],
                        previous,
                        next_status,
                        prepare_payload["operator_subject_id"],
                        "intro_transition_operator_activation",
                        _json_dumps(
                            {
                                "runtime": (
                                    "canonical_family_offer_preparation_execute"
                                ),
                            }
                        ),
                    ),
                )
            previous = next_status

    async def _lock_prepare_special_offer_idempotency_key(
        self,
        conn: Any,
        *,
        prepare_payload: dict[str, Any],
    ) -> None:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                "select pg_advisory_xact_lock(%s)",
                (prepare_payload["advisory_lock_key"],),
            )

    async def _load_offer_for_prepare_special_offer(
        self,
        conn: Any,
        *,
        prepare_payload: dict[str, Any],
    ) -> dict[str, Any]:
        query = """
            select
                id::text as special_offer_id,
                teacher_id::text as teacher_id,
                product_description,
                price_amount_cents,
                price_currency,
                state_hash,
                stripe_product_id,
                active_stripe_price_id,
                prepared_state_hash,
                prepared_at,
                sellable,
                lifecycle_status,
                prepared_commerce_terms_hash,
                commerce_prepared_at,
                app.compute_special_offer_commerce_terms_hash(
                    id, teacher_id, price_amount_cents, price_currency
                ) as commerce_terms_hash
            from app.special_offers
            where id = %s::uuid
              and teacher_id = %s::uuid
            for update
            limit 1
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (
                    prepare_payload["special_offer_id"],
                    prepare_payload["teacher_id"],
                ),
            )
            row = await cur.fetchone()
        if row is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "prepare_special_offer_not_found",
                status_code=404,
            )
        offer = dict(row)
        if str(offer.get("lifecycle_status") or "").strip().lower() == "archived":
            raise CanonicalFamilyOfferPreparationExecuteError(
                "prepare_special_offer_target_archived",
                details={"special_offer_id": prepare_payload["special_offer_id"]},
            )
        if str(offer.get("stripe_product_id") or "").strip() != prepare_payload[
            "stripe_product_id"
        ]:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "prepare_special_offer_stripe_product_mismatch",
                details={
                    "special_offer_id": prepare_payload["special_offer_id"],
                    "expected_stripe_product_id": prepare_payload[
                        "stripe_product_id"
                    ],
                    "actual_stripe_product_id": offer.get("stripe_product_id"),
                },
            )
        if str(offer.get("state_hash") or "").strip() != prepare_payload["state_hash"]:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "prepare_special_offer_state_hash_mismatch",
                details={
                    "special_offer_id": prepare_payload["special_offer_id"],
                    "expected_state_hash": prepare_payload["state_hash"],
                    "actual_state_hash": offer.get("state_hash"),
                },
            )
        if int(offer.get("price_amount_cents") or 0) != prepare_payload[
            "price_amount_cents"
        ] or str(offer.get("price_currency") or "").strip().lower() != prepare_payload[
            "price_currency"
        ]:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "prepare_special_offer_price_mismatch",
                details={
                    "special_offer_id": prepare_payload["special_offer_id"],
                    "expected_amount": prepare_payload["price_amount_cents"],
                    "actual_amount": offer.get("price_amount_cents"),
                    "expected_currency": prepare_payload["price_currency"],
                    "actual_currency": offer.get("price_currency"),
                },
            )
        return offer

    async def _load_prepare_special_offer_mapping(
        self,
        conn: Any,
        *,
        prepare_payload: dict[str, Any],
    ) -> dict[str, Any]:
        query = """
            select
                id::text as mapping_id,
                special_offer_id::text as special_offer_id,
                stripe_product_id,
                stripe_price_id,
                price_amount_cents,
                price_currency,
                state_hash,
                commerce_terms_hash,
                mapped_at,
                created_at
            from app.special_offer_stripe_price_mappings
            where special_offer_id = %s::uuid
              and state_hash = %s
              and price_amount_cents = %s
              and price_currency = %s
            order by created_at asc
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (
                    prepare_payload["special_offer_id"],
                    prepare_payload["state_hash"],
                    prepare_payload["price_amount_cents"],
                    prepare_payload["price_currency"],
                ),
            )
            rows = await cur.fetchall()
        if not rows:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "prepare_special_offer_missing_price_mapping",
                details={
                    "special_offer_id": prepare_payload["special_offer_id"],
                    "state_hash": prepare_payload["state_hash"],
                },
            )
        if len(rows) != 1:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "prepare_special_offer_price_mapping_conflict",
                details={
                    "special_offer_id": prepare_payload["special_offer_id"],
                    "state_hash": prepare_payload["state_hash"],
                    "mapping_count": len(rows),
                },
            )
        mapping = dict(rows[0])
        if str(mapping.get("stripe_product_id") or "").strip() != prepare_payload[
            "stripe_product_id"
        ]:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "prepare_special_offer_stripe_product_mismatch",
                details={
                    "special_offer_id": prepare_payload["special_offer_id"],
                    "expected_stripe_product_id": prepare_payload[
                        "stripe_product_id"
                    ],
                    "actual_stripe_product_id": mapping.get("stripe_product_id"),
                },
            )
        return mapping

    async def _load_existing_prepare_special_offer_audit(
        self,
        conn: Any,
        *,
        prepare_payload: dict[str, Any],
    ) -> dict[str, Any] | None:
        query = """
            select info
            from app.billing_logs
            where step = %s
              and info ->> 'idempotency_key_hash' = %s
            limit 1
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (
                    _PREPARE_SPECIAL_OFFER_AUDIT_STEP,
                    prepare_payload["idempotency_key_hash"],
                ),
            )
            row = await cur.fetchone()
        return dict(row.get("info") or {}) if row is not None else None

    async def _update_special_offer_prepared_state(
        self,
        conn: Any,
        *,
        prepare_payload: dict[str, Any],
        mapping: dict[str, Any],
    ) -> dict[str, Any]:
        query = """
            update app.special_offers
               set prepared_state_hash = %s,
                   prepared_at = clock_timestamp(),
                   active_stripe_price_id = %s,
                   sellable = true
             where id = %s::uuid
               and teacher_id = %s::uuid
               and state_hash = %s
               and stripe_product_id = %s
            returning
                id::text as special_offer_id,
                teacher_id::text as teacher_id,
                product_description,
                price_amount_cents,
                price_currency,
                state_hash,
                stripe_product_id,
                active_stripe_price_id,
                prepared_state_hash,
                prepared_at,
                sellable,
                lifecycle_status
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (
                    prepare_payload["state_hash"],
                    mapping["stripe_price_id"],
                    prepare_payload["special_offer_id"],
                    prepare_payload["teacher_id"],
                    prepare_payload["state_hash"],
                    prepare_payload["stripe_product_id"],
                ),
            )
            row = await cur.fetchone()
        if row is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "prepare_special_offer_update_failed",
                status_code=500,
                details={"special_offer_id": prepare_payload["special_offer_id"]},
            )
        updated = dict(row)
        if str(updated.get("state_hash") or "").strip() != prepare_payload["state_hash"]:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "prepare_special_offer_state_hash_changed",
                details={
                    "special_offer_id": prepare_payload["special_offer_id"],
                    "expected_state_hash": prepare_payload["state_hash"],
                    "actual_state_hash": updated.get("state_hash"),
                },
            )
        if str(updated.get("prepared_state_hash") or "").strip() != prepare_payload[
            "state_hash"
        ]:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "prepare_special_offer_prepared_state_not_current",
                details={"special_offer_id": prepare_payload["special_offer_id"]},
            )
        if str(updated.get("active_stripe_price_id") or "").strip() != mapping[
            "stripe_price_id"
        ]:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "prepare_special_offer_active_price_not_current",
                details={"special_offer_id": prepare_payload["special_offer_id"]},
            )
        if not bool(updated.get("sellable")):
            raise CanonicalFamilyOfferPreparationExecuteError(
                "prepare_special_offer_sellable_not_set",
                details={"special_offer_id": prepare_payload["special_offer_id"]},
            )
        return updated

    def _prepare_special_offer_result_row(
        self,
        *,
        offer: dict[str, Any],
        mapping: dict[str, Any],
        prepare_payload: dict[str, Any],
        updated: bool,
        previous_offer: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        previous = previous_offer or offer
        return {
            "course_group_id": prepare_payload["course_group_id"],
            "special_offer_id": prepare_payload["special_offer_id"],
            "stripe_product_id": mapping["stripe_product_id"],
            "stripe_price_id": mapping["stripe_price_id"],
            "mapping_id": mapping["mapping_id"],
            "price_amount_cents": mapping["price_amount_cents"],
            "price_currency": mapping["price_currency"],
            "state_hash": mapping["state_hash"],
            "previous_prepared_state_hash": previous.get("prepared_state_hash"),
            "new_prepared_state_hash": offer.get("prepared_state_hash"),
            "previous_active_stripe_price_id": previous.get("active_stripe_price_id"),
            "new_active_stripe_price_id": offer.get("active_stripe_price_id"),
            "previous_sellable": bool(previous.get("sellable")),
            "new_sellable": bool(offer.get("sellable")),
            "commerce_terms_hash": offer.get("commerce_terms_hash"),
            "previous_prepared_commerce_terms_hash": previous.get(
                "prepared_commerce_terms_hash"
            ),
            "new_prepared_commerce_terms_hash": offer.get(
                "prepared_commerce_terms_hash"
            ),
            "mapping_commerce_terms_hash": mapping.get("commerce_terms_hash"),
            "idempotency_key_hash": prepare_payload["idempotency_key_hash"],
            "updated": updated,
        }

    async def insert_prepare_special_offer_audit(
        self,
        conn: Any | None,
        *,
        prepare_payload: dict[str, Any],
        prepare_row: dict[str, Any],
        result: str,
    ) -> dict[str, Any]:
        if conn is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "prepare_special_offer_audit_connection_required",
                status_code=500,
            )
        info = {
            "runtime": "canonical_family_offer_preparation_execute",
            "action_type": "PREPARE_SPECIAL_OFFER",
            "result": result,
            "plan_digest": prepare_payload["source_evidence"]["plan_digest"],
            "action_id": prepare_payload["source_evidence"]["action"]["action_id"],
            "course_group_id": prepare_payload["course_group_id"],
            "special_offer_id": prepare_payload["special_offer_id"],
            "state_hash": prepare_row["state_hash"],
            "stripe_product_id": prepare_row["stripe_product_id"],
            "stripe_price_id": prepare_row["stripe_price_id"],
            "mapping_id": prepare_row["mapping_id"],
            "price_amount_cents": prepare_row["price_amount_cents"],
            "price_currency": prepare_row["price_currency"],
            "previous_prepared_state_hash": prepare_row[
                "previous_prepared_state_hash"
            ],
            "new_prepared_state_hash": prepare_row["new_prepared_state_hash"],
            "previous_active_stripe_price_id": prepare_row[
                "previous_active_stripe_price_id"
            ],
            "new_active_stripe_price_id": prepare_row["new_active_stripe_price_id"],
            "previous_sellable": prepare_row["previous_sellable"],
            "new_sellable": prepare_row["new_sellable"],
            "commerce_terms_hash": prepare_row.get("commerce_terms_hash"),
            "previous_prepared_commerce_terms_hash": prepare_row.get(
                "previous_prepared_commerce_terms_hash"
            ),
            "new_prepared_commerce_terms_hash": prepare_row.get(
                "new_prepared_commerce_terms_hash"
            ),
            "mapping_commerce_terms_hash": prepare_row.get(
                "mapping_commerce_terms_hash"
            ),
            "idempotency_key_hash": prepare_payload["idempotency_key_hash"],
            "operator_subject_id": prepare_payload["operator_subject_id"],
            "operator_reason": prepare_payload["operator_reason"],
            "before_snapshot": prepare_payload["before_snapshot"],
            "after_snapshot": {
                "special_offer": {
                    "special_offer_id": prepare_payload["special_offer_id"],
                    "prepared_state_hash": prepare_row["new_prepared_state_hash"],
                    "active_stripe_price_id": prepare_row[
                        "new_active_stripe_price_id"
                    ],
                    "sellable": prepare_row["new_sellable"],
                    "state_hash": prepare_row["state_hash"],
                },
                "stripe_price_mapping": {
                    "mapping_id": prepare_row["mapping_id"],
                    "stripe_product_id": prepare_row["stripe_product_id"],
                    "stripe_price_id": prepare_row["stripe_price_id"],
                    "price_amount_cents": prepare_row["price_amount_cents"],
                    "price_currency": prepare_row["price_currency"],
                    "state_hash": prepare_row["state_hash"],
                },
                "prepared_state_changed": result == "updated",
                "active_stripe_price_id_changed": result == "updated",
                "sellable_changed": result == "updated",
                "product_description_changed": False,
                "state_hash_changed": False,
                "stripe_mapping_changed": False,
                "family_binding_changed": False,
                "runtime_changed": False,
            },
            "source_evidence": prepare_payload["source_evidence"],
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        insert_query = """
            insert into app.billing_logs (
                user_id,
                related_order_id,
                step,
                info
            )
            select
                %s::uuid,
                null,
                %s,
                %s::jsonb
            where not exists (
                select 1
                from app.billing_logs
                where step = %s
                  and info ->> 'idempotency_key_hash' = %s
            )
            returning info
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                insert_query,
                (
                    prepare_payload["operator_subject_id"],
                    _PREPARE_SPECIAL_OFFER_AUDIT_STEP,
                    _json_dumps(info),
                    _PREPARE_SPECIAL_OFFER_AUDIT_STEP,
                    prepare_payload["idempotency_key_hash"],
                ),
            )
            inserted = await cur.fetchone()
        if inserted is not None:
            return dict(inserted.get("info") or {})
        select_query = """
            select info
            from app.billing_logs
            where step = %s
              and info ->> 'idempotency_key_hash' = %s
            limit 1
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                select_query,
                (
                    _PREPARE_SPECIAL_OFFER_AUDIT_STEP,
                    prepare_payload["idempotency_key_hash"],
                ),
            )
            existing = await cur.fetchone()
        if existing is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "prepare_special_offer_audit_insert_failed",
                status_code=500,
            )
        return dict(existing.get("info") or {})

    async def insert_stripe_product_audit(
        self,
        conn: Any | None,
        *,
        product_payload: dict[str, Any],
        product_row: dict[str, Any],
        result: str,
    ) -> dict[str, Any]:
        if conn is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "stripe_product_audit_connection_required",
                status_code=500,
            )
        info = {
            "runtime": "canonical_family_offer_preparation_execute",
            "action_type": "CREATE_STRIPE_PRODUCT",
            "result": result,
            "plan_digest": product_payload["source_evidence"]["plan_digest"],
            "action_id": product_payload["source_evidence"]["action"]["action_id"],
            "course_group_id": product_payload["course_group_id"],
            "special_offer_id": product_payload["special_offer_id"],
            "stripe_product_id": product_payload["stripe_product_id"],
            "provider_idempotency_key_hash": product_payload[
                "provider_idempotency_key_hash"
            ],
            "idempotency_key_hash": product_payload["idempotency_key_hash"],
            "operator_subject_id": product_payload["operator_subject_id"],
            "operator_reason": product_payload["source_evidence"]["operator_reason"],
            "before_snapshot": product_payload["before_snapshot"],
            "after_snapshot": {
                "special_offer": {
                    "special_offer_id": product_row["special_offer_id"],
                    "stripe_product_id": product_row["stripe_product_id"],
                    "updated": bool(product_row.get("updated")),
                }
            },
            "source_evidence": product_payload["source_evidence"],
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        insert_query = """
            insert into app.billing_logs (
                user_id,
                related_order_id,
                step,
                info
            )
            select
                %s::uuid,
                null,
                %s,
                %s::jsonb
            where not exists (
                select 1
                from app.billing_logs
                where step = %s
                  and info ->> 'idempotency_key_hash' = %s
            )
            returning info
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                insert_query,
                (
                    product_payload["operator_subject_id"],
                    _STRIPE_PRODUCT_AUDIT_STEP,
                    _json_dumps(info),
                    _STRIPE_PRODUCT_AUDIT_STEP,
                    product_payload["idempotency_key_hash"],
                ),
            )
            inserted = await cur.fetchone()
        if inserted is not None:
            return dict(inserted.get("info") or {})
        select_query = """
            select info
            from app.billing_logs
            where step = %s
              and info ->> 'idempotency_key_hash' = %s
            limit 1
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                select_query,
                (
                    _STRIPE_PRODUCT_AUDIT_STEP,
                    product_payload["idempotency_key_hash"],
                ),
            )
            existing = await cur.fetchone()
        if existing is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "stripe_product_audit_insert_failed",
                status_code=500,
            )
        return dict(existing.get("info") or {})

    async def create_intro_transition_offer(
        self,
        conn: Any | None,
        *,
        create_payload: dict[str, Any],
    ) -> dict[str, Any]:

        if conn is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "create_special_offer_execution_connection_required",
                status_code=500,
            )
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                "select pg_advisory_xact_lock(%s)",
                (create_payload["advisory_lock_key"],),
            )

        existing = await self._load_intro_transition_offer(
            conn,
            create_payload=create_payload,
        )
        if existing is not None:
            decided_title = str(create_payload.get("decided_product_title") or "").strip()
            title_written = False
            if (
                decided_title
                and not str(existing.get("product_title") or "").strip()
                and str(existing.get("offer_class") or "") == "intro_transition"
                and str(existing.get("lifecycle_status") or "").strip().lower() == "draft"
            ):
                async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                    await cur.execute(
                        """
                        update app.special_offers
                           set product_title = %s
                         where id = %s::uuid
                           and offer_class = 'intro_transition'
                           and lifecycle_status = 'draft'
                           and (product_title is null or btrim(product_title) = '')
                        returning id::text as special_offer_id
                        """,
                        (decided_title, create_payload["special_offer_id"]),
                    )
                    title_written = (await cur.fetchone()) is not None
            return {
                "special_offer_id": create_payload["special_offer_id"],
                "idempotency_key_hash": create_payload["idempotency_key_hash"],
                "created": False,
                "decided_title_written": title_written,
            }

        insert_query = """
            insert into app.special_offers (
                id,
                teacher_id,
                price_amount_cents,
                price_currency,
                product_title,
                product_description,
                product_tagline,
                lifecycle_status,
                sellable,
                prepared_state_hash,
                prepared_at,
                stripe_product_id,
                active_stripe_price_id,
                offer_class,
                course_group_id,
                generation_ordinal
            )
            values (
                %s::uuid,
                %s::uuid,
                %s,
                %s,
                %s,
                null,
                null,
                'draft',
                false,
                null,
                null,
                null,
                null,
                'intro_transition',
                %s::uuid,
                (
                    select coalesce(max(existing.generation_ordinal), 0) + 1
                      from app.special_offers as existing
                     where existing.offer_class = 'intro_transition'
                       and existing.course_group_id = %s::uuid
                )
            )
            on conflict (id) do nothing
            returning id::text as special_offer_id
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                insert_query,
                (
                    create_payload["special_offer_id"],
                    create_payload["teacher_id"],
                    create_payload["price_amount_cents"],
                    create_payload["price_currency"],
                    create_payload.get("decided_product_title"),
                    create_payload["course_group_id"],
                    create_payload["course_group_id"],
                ),
            )
            inserted = await cur.fetchone()

        course_rows = [
            (
                create_payload["special_offer_id"],
                course_id,
                position,
            )
            for position, course_id in enumerate(
                create_payload["package_course_ids"],
                start=1,
            )
        ]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.executemany(
                """
                insert into app.special_offer_courses (
                    special_offer_id,
                    course_id,
                    position
                )
                values (%s::uuid, %s::uuid, %s)
                on conflict (special_offer_id, course_id) do nothing
                """,
                course_rows,
            )

        # The state hash is derived from teacher, price and the ordered course
        # set, and the trigger recomputes it on write. The courses land after
        # the offer row, so touch the row once more to make the stored hash
        # reflect the package. Same reason `_refresh_cloned_offer_state_hash`
        # exists.
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                update app.special_offers
                   set price_amount_cents = price_amount_cents
                 where id = %s::uuid
                   and teacher_id = %s::uuid
                returning id::text as special_offer_id
                """,
                (
                    create_payload["special_offer_id"],
                    create_payload["teacher_id"],
                ),
            )
            refreshed = await cur.fetchone()
        if refreshed is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "create_special_offer_insert_failed",
                status_code=500,
            )

        if create_payload.get("reuse"):
            await self._copy_reused_family_content(
                conn,
                create_payload=create_payload,
            )

        await self._insert_create_special_offer_audit(
            conn,
            create_payload=create_payload,
            result="created" if inserted is not None else "already_exists",
        )
        return {
            "special_offer_id": create_payload["special_offer_id"],
            "idempotency_key_hash": create_payload["idempotency_key_hash"],
            "created": inserted is not None,
        }

    async def _copy_reused_family_content(
        self,
        conn: Any,
        *,
        create_payload: dict[str, Any],
    ) -> None:
        reuse = dict(create_payload.get("reuse") or {})
        target_offer_id = str(create_payload["special_offer_id"])
        teacher_id = str(create_payload["teacher_id"])
        operator_subject_id = str(create_payload["operator_subject_id"])

        key_art = dict(reuse.get("key_art") or {})
        if key_art.get("source_generation_id"):
            source_generation_id = str(key_art["source_generation_id"])
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    select g.id::text as generation_id,
                           g.special_offer_id::text as source_special_offer_id,
                           g.source_art_profile,
                           g.source_art_input_hash,
                           g.prompt_template_version,
                           g.prompt_template_hash,
                           g.provider_name,
                           g.provider_model,
                           g.provider_model_version,
                           g.provider_generation_id,
                           g.source_media_asset_id::text as source_media_asset_id,
                           g.source_media_content_hash,
                           g.generation_status,
                           g.completed_at,
                           so.teacher_id::text as source_teacher_id,
                           ma.state::text as media_state,
                           ma.playback_format,
                           (
                               select me.moderation_status
                                 from app.special_offer_key_art_moderation_events as me
                                where me.generation_id = g.id
                                order by me.event_sequence desc
                                limit 1
                           ) as latest_moderation_status
                      from app.special_offer_key_art_generations as g
                      join app.special_offers as so on so.id = g.special_offer_id
                      left join app.media_assets as ma
                        on ma.id = g.source_media_asset_id
                     where g.id = %s::uuid
                    """,
                    (source_generation_id,),
                )
                source = await cur.fetchone()
            if (
                source is None
                or source["generation_status"] != "generated"
                or source["latest_moderation_status"] != "approved"
                or source["source_teacher_id"] != teacher_id
                or source["media_state"] != "ready"
                or source["playback_format"] != "jpg"
            ):
                raise CanonicalFamilyOfferPreparationExecuteError(
                    "create_special_offer_reused_key_art_unfit",
                    details={
                        "source_generation_id": source_generation_id,
                        "generation_status": (
                            source["generation_status"] if source else None
                        ),
                        "latest_moderation_status": (
                            source["latest_moderation_status"] if source else None
                        ),
                        "media_state": source["media_state"] if source else None,
                        "playback_format": (
                            source["playback_format"] if source else None
                        ),
                    },
                )
            copied_generation_id = _deterministic_uuid_from_hash(
                {
                    "authority": "intro_transition_offer_key_art_reuse",
                    "target_special_offer_id": target_offer_id,
                    "source_generation_id": source_generation_id,
                }
            )
            provenance = _json_dumps(
                {
                    "reused_from_generation_id": source_generation_id,
                    "reused_from_special_offer_id": source[
                        "source_special_offer_id"
                    ],
                    "runtime": "canonical_family_offer_preparation_execute",
                    "operator_subject_id": operator_subject_id,
                }
            )
            async with conn.cursor() as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    insert into app.special_offer_key_art_generations (
                        id, special_offer_id, source_art_profile,
                        source_art_input_hash, prompt_template_version,
                        prompt_template_hash, provider_name, provider_model,
                        provider_model_version, provider_generation_id,
                        source_media_asset_id, source_media_content_hash,
                        generation_status, completed_at, metadata
                    )
                    values (
                        %s::uuid, %s::uuid, %s, %s, %s, %s, %s, %s, %s, %s,
                        %s::uuid, %s, 'generated', clock_timestamp(), %s::jsonb
                    )
                    on conflict (id) do nothing
                    """,
                    (
                        copied_generation_id,
                        target_offer_id,
                        source["source_art_profile"],
                        source["source_art_input_hash"],
                        source["prompt_template_version"],
                        source["prompt_template_hash"],
                        source["provider_name"],
                        source["provider_model"],
                        source["provider_model_version"],
                        source["provider_generation_id"],
                        source["source_media_asset_id"],
                        source["source_media_content_hash"],
                        provenance,
                    ),
                )
                await cur.execute(
                    """
                    insert into app.special_offer_key_art_moderation_events (
                        generation_id, moderation_status,
                        moderation_reason_code, actor_subject_id, metadata
                    )
                    select %s::uuid, 'approved', 'reused_approved_source',
                           %s::uuid, %s::jsonb
                    where not exists (
                        select 1
                          from app.special_offer_key_art_moderation_events
                         where generation_id = %s::uuid
                    )
                    """,
                    (
                        copied_generation_id,
                        operator_subject_id,
                        provenance,
                        copied_generation_id,
                    ),
                )
                await cur.execute(
                    """
                    insert into app.special_offer_key_art_binding_events (
                        special_offer_id, generation_id, binding_status,
                        actor_subject_id, reason_code, metadata
                    )
                    select %s::uuid, %s::uuid, 'bound', %s::uuid,
                           'reused_family_content', %s::jsonb
                    where not exists (
                        select 1
                          from app.special_offer_key_art_binding_events
                         where special_offer_id = %s::uuid
                    )
                    """,
                    (
                        target_offer_id,
                        copied_generation_id,
                        operator_subject_id,
                        provenance,
                        target_offer_id,
                    ),
                )

        description = dict(reuse.get("package_description") or {})
        if description.get("source_generation_id"):
            source_generation_id = str(description["source_generation_id"])
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    select g.id::text as generation_id,
                           g.special_offer_id::text as source_special_offer_id,
                           g.description_profile,
                           g.runtime_language,
                           g.input_hash,
                           g.input_payload,
                           g.prompt_template_version,
                           g.prompt_template_hash,
                           g.provider_name,
                           g.provider_model,
                           g.provider_model_version,
                           g.provider_generation_id,
                           g.generated_text,
                           g.generated_text_hash,
                           so.teacher_id::text as source_teacher_id,
                           so.product_title as source_product_title,
                           so.product_description as source_product_description,
                           so.product_tagline as source_product_tagline,
                           (
                               select me.moderation_status
                                 from app.special_offer_package_description_moderation_events as me
                                where me.generation_id = g.id
                                order by me.event_sequence desc
                                limit 1
                           ) as latest_moderation_status
                      from app.special_offer_package_description_generations as g
                      join app.special_offers as so on so.id = g.special_offer_id
                     where g.id = %s::uuid
                    """,
                    (source_generation_id,),
                )
                source = await cur.fetchone()
            if (
                source is None
                or source["latest_moderation_status"] != "approved"
                or source["source_teacher_id"] != teacher_id
                or source["runtime_language"] != "sv-SE"
                or not str(source["source_product_title"] or "").strip()
            ):
                raise CanonicalFamilyOfferPreparationExecuteError(
                    "create_special_offer_reused_description_unfit",
                    details={
                        "source_generation_id": source_generation_id,
                        "latest_moderation_status": (
                            source["latest_moderation_status"] if source else None
                        ),
                        "runtime_language": (
                            source["runtime_language"] if source else None
                        ),
                    },
                )
            copied_generation_id = _deterministic_uuid_from_hash(
                {
                    "authority": "intro_transition_offer_description_reuse",
                    "target_special_offer_id": target_offer_id,
                    "source_generation_id": source_generation_id,
                }
            )
            provenance = _json_dumps(
                {
                    "reused_from_generation_id": source_generation_id,
                    "reused_from_special_offer_id": source[
                        "source_special_offer_id"
                    ],
                    "source_input_hash": source["input_hash"],
                    "input_rebuilt_for_target": True,
                    "runtime": "canonical_family_offer_preparation_execute",
                    "operator_subject_id": operator_subject_id,
                }
            )
            # The product surface travels with the description, clone-style:
            # title, long description and tagline are the source offer's own
            # columns, so the created offer is born with a complete surface
            # and no third provider call is needed to author one. It must land
            # BEFORE the input rebuild below: a created offer may be born
            # without a product_title (the decided title is optional), and the
            # description input requires one.
            async with conn.cursor() as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    update app.special_offers
                       set product_title = coalesce(product_title, %s),
                           product_description = coalesce(product_description, %s),
                           product_tagline = coalesce(product_tagline, %s)
                     where id = %s::uuid
                       and teacher_id = %s::uuid
                    """,
                    (
                        source["source_product_title"],
                        source["source_product_description"],
                        source["source_product_tagline"],
                        target_offer_id,
                        teacher_id,
                    ),
                )
            try:
                target_input = (
                    await description_input_service.build_special_offer_package_description_input(
                        conn,
                        special_offer_id=target_offer_id,
                    )
                )
            except SpecialOfferDomainError as exc:
                raise CanonicalFamilyOfferPreparationExecuteError(
                    "create_special_offer_reused_description_input_rebuild_failed",
                    details={
                        "target_special_offer_id": target_offer_id,
                        "source_generation_id": source_generation_id,
                        "error_code": str(exc),
                    },
                ) from exc
            async with conn.cursor() as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    """
                    insert into app.special_offer_package_description_generations (
                        id, special_offer_id, description_profile,
                        runtime_language, input_hash, input_payload,
                        prompt_template_version, prompt_template_hash,
                        provider_name, provider_model, provider_model_version,
                        provider_generation_id, generated_text,
                        generated_text_hash, parent_generation_id,
                        created_by_subject_id, metadata
                    )
                    values (
                        %s::uuid, %s::uuid, %s, %s, %s, %s::jsonb, %s, %s,
                        %s, %s, %s, %s, %s, %s, %s::uuid, %s::uuid, %s::jsonb
                    )
                    on conflict (id) do nothing
                    """,
                    (
                        copied_generation_id,
                        target_offer_id,
                        source["description_profile"],
                        source["runtime_language"],
                        target_input.input_hash,
                        _json_dumps(target_input.payload),
                        source["prompt_template_version"],
                        source["prompt_template_hash"],
                        source["provider_name"],
                        source["provider_model"],
                        source["provider_model_version"],
                        source["provider_generation_id"],
                        source["generated_text"],
                        source["generated_text_hash"],
                        source_generation_id,
                        operator_subject_id,
                        provenance,
                    ),
                )
                await cur.execute(
                    """
                    insert into app.special_offer_package_description_moderation_events (
                        generation_id, moderation_status,
                        moderation_reason_code, actor_subject_id, metadata
                    )
                    select %s::uuid, 'approved', 'reused_approved_source',
                           %s::uuid, %s::jsonb
                    where not exists (
                        select 1
                          from app.special_offer_package_description_moderation_events
                         where generation_id = %s::uuid
                    )
                    """,
                    (
                        copied_generation_id,
                        operator_subject_id,
                        provenance,
                        copied_generation_id,
                    ),
                )
                await cur.execute(
                    """
                    insert into app.special_offer_package_description_binding_events (
                        special_offer_id, generation_id, binding_status,
                        actor_subject_id, reason_code, metadata
                    )
                    select %s::uuid, %s::uuid, 'bound', %s::uuid,
                           'reused_family_content', %s::jsonb
                    where not exists (
                        select 1
                          from app.special_offer_package_description_binding_events
                         where special_offer_id = %s::uuid
                    )
                    """,
                    (
                        target_offer_id,
                        copied_generation_id,
                        operator_subject_id,
                        provenance,
                        target_offer_id,
                    ),
                )

    async def _load_intro_transition_offer(
        self,
        conn: Any,
        *,
        create_payload: dict[str, Any],
    ) -> dict[str, Any] | None:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                select id::text as special_offer_id,
                       product_title,
                       offer_class::text as offer_class,
                       lifecycle_status::text as lifecycle_status
                  from app.special_offers
                 where id = %s::uuid
                 limit 1
                """,
                (create_payload["special_offer_id"],),
            )
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    async def _insert_create_special_offer_audit(
        self,
        conn: Any,
        *,
        create_payload: dict[str, Any],
        result: str,
    ) -> None:
        info = {
            "runtime": "canonical_family_offer_preparation_execute",
            "action_type": "CREATE_SPECIAL_OFFER",
            "result": result,
            "special_offer_id": create_payload["special_offer_id"],
            "course_group_id": create_payload["course_group_id"],
            "teacher_id": create_payload["teacher_id"],
            "package_course_ids": create_payload["package_course_ids"],
            "price_amount_cents": create_payload["price_amount_cents"],
            "price_currency": create_payload["price_currency"],
            "family_snapshot_hash": create_payload["family_snapshot_hash"],
            "price_evidence_hash": create_payload["price_evidence_hash"],
            "idempotency_key_hash": create_payload["idempotency_key_hash"],
            "operator_reason": create_payload["operator_reason"],
        }
        query = """
            insert into app.billing_logs (user_id, step, info)
            select
                %s::uuid,
                %s,
                %s::jsonb
            where not exists (
                select 1
                from app.billing_logs
                where step = %s
                  and info ->> 'idempotency_key_hash' = %s
            )
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (
                    create_payload["operator_subject_id"],
                    _CREATE_SPECIAL_OFFER_AUDIT_STEP,
                    _json_dumps(info),
                    _CREATE_SPECIAL_OFFER_AUDIT_STEP,
                    create_payload["idempotency_key_hash"],
                ),
            )

    async def clone_special_offer(
        self,
        conn: Any | None,
        *,
        clone_payload: dict[str, Any],
    ) -> dict[str, Any]:
        if conn is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "clone_execution_connection_required",
                status_code=500,
            )
        await self._lock_clone_idempotency_key(conn, clone_payload=clone_payload)
        existing = await self._load_existing_clone(conn, clone_payload=clone_payload)
        if existing is not None:
            return existing

        source = await self._load_source_archived_offer(
            conn,
            clone_payload=clone_payload,
        )
        source_courses = await self._load_source_offer_courses(
            conn,
            clone_payload=clone_payload,
        )
        self._validate_source_offer_for_clone(
            source=source,
            source_courses=source_courses,
            clone_payload=clone_payload,
        )
        inserted = await self._insert_cloned_offer(
            conn,
            source=source,
            clone_payload=clone_payload,
        )
        await self._insert_cloned_offer_courses(
            conn,
            clone_payload=clone_payload,
        )
        await self._refresh_cloned_offer_state_hash(
            conn,
            clone_payload=clone_payload,
        )
        cloned = await self._load_clone_by_id(conn, clone_payload=clone_payload)
        if cloned is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "clone_insert_failed",
                status_code=500,
            )
        clone_courses = await self._load_clone_offer_courses(
            conn,
            clone_payload=clone_payload,
        )
        self._validate_existing_clone(
            cloned=cloned,
            clone_courses=clone_courses,
            clone_payload=clone_payload,
        )
        await self._insert_clone_audit(
            conn,
            clone_payload=clone_payload,
            source=source,
            cloned=cloned,
            result="created" if bool(inserted.get("created")) else "already_exists",
        )
        return {
            "cloned_special_offer_id": clone_payload["cloned_special_offer_id"],
            "source_archived_special_offer_id": clone_payload[
                "source_archived_special_offer_id"
            ],
            "idempotency_key_hash": clone_payload["idempotency_key_hash"],
            "created": bool(inserted.get("created")),
        }

    async def _lock_clone_idempotency_key(
        self,
        conn: Any,
        *,
        clone_payload: dict[str, Any],
    ) -> None:
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                "select pg_advisory_xact_lock(%s)",
                (clone_payload["advisory_lock_key"],),
            )

    async def _load_existing_clone(
        self,
        conn: Any,
        *,
        clone_payload: dict[str, Any],
    ) -> dict[str, Any] | None:
        cloned = await self._load_clone_by_id(conn, clone_payload=clone_payload)
        if cloned is None:
            return None
        clone_courses = await self._load_clone_offer_courses(
            conn,
            clone_payload=clone_payload,
        )
        self._validate_existing_clone(
            cloned=cloned,
            clone_courses=clone_courses,
            clone_payload=clone_payload,
        )
        return {
            "cloned_special_offer_id": clone_payload["cloned_special_offer_id"],
            "source_archived_special_offer_id": clone_payload[
                "source_archived_special_offer_id"
            ],
            "idempotency_key_hash": clone_payload["idempotency_key_hash"],
            "created": False,
        }

    async def _load_source_archived_offer(
        self,
        conn: Any,
        *,
        clone_payload: dict[str, Any],
    ) -> dict[str, Any]:
        query = """
            select
                id::text as special_offer_id,
                teacher_id::text as teacher_id,
                price_amount_cents,
                price_currency,
                product_title,
                product_description,
                product_tagline,
                state_hash,
                prepared_state_hash,
                prepared_at,
                stripe_product_id,
                active_stripe_price_id,
                sellable,
                lifecycle_status,
                created_at,
                updated_at
            from app.special_offers
            where id = %s::uuid
            for update
            limit 1
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (clone_payload["source_archived_special_offer_id"],))
            row = await cur.fetchone()
        if row is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "clone_source_offer_not_found",
                status_code=404,
            )
        source = dict(row)
        if str(source.get("lifecycle_status") or "").strip().lower() != "archived":
            raise CanonicalFamilyOfferPreparationExecuteError(
                "clone_source_not_archived",
                details={
                    "source_special_offer_id": clone_payload[
                        "source_archived_special_offer_id"
                    ],
                    "lifecycle_status": source.get("lifecycle_status"),
                },
            )
        return source

    async def _load_source_offer_courses(
        self,
        conn: Any,
        *,
        clone_payload: dict[str, Any],
    ) -> list[dict[str, Any]]:
        return await self._load_offer_courses(
            conn,
            special_offer_id=clone_payload["source_archived_special_offer_id"],
        )

    async def _load_clone_offer_courses(
        self,
        conn: Any,
        *,
        clone_payload: dict[str, Any],
    ) -> list[dict[str, Any]]:
        return await self._load_offer_courses(
            conn,
            special_offer_id=clone_payload["cloned_special_offer_id"],
        )

    async def _load_offer_courses(
        self,
        conn: Any,
        *,
        special_offer_id: str,
    ) -> list[dict[str, Any]]:
        query = """
            select
                soc.course_id::text as course_id,
                soc.position,
                c.course_group_id::text as course_group_id,
                c.required_enrollment_source::text as required_enrollment_source,
                c.teacher_id::text as teacher_id
            from app.special_offer_courses as soc
            join app.courses as c
              on c.id = soc.course_id
            where soc.special_offer_id = %s::uuid
            order by soc.position asc, soc.course_id asc
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (special_offer_id,))
            rows = await cur.fetchall()
        return [dict(row) for row in rows or []]

    async def _insert_cloned_offer(
        self,
        conn: Any,
        *,
        source: dict[str, Any],
        clone_payload: dict[str, Any],
    ) -> dict[str, Any]:
        query = """
            insert into app.special_offers (
                id,
                teacher_id,
                price_amount_cents,
                price_currency,
                product_title,
                product_description,
                product_tagline,
                lifecycle_status,
                sellable,
                prepared_state_hash,
                prepared_at,
                stripe_product_id,
                active_stripe_price_id
            )
            values (
                %s::uuid,
                %s::uuid,
                %s,
                %s,
                %s,
                %s,
                %s,
                'draft',
                false,
                null,
                null,
                null,
                null
            )
            on conflict (id) do nothing
            returning id::text as special_offer_id
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (
                    clone_payload["cloned_special_offer_id"],
                    clone_payload["teacher_id"],
                    source["price_amount_cents"],
                    source["price_currency"],
                    source.get("product_title"),
                    source.get("product_description"),
                    source.get("product_tagline"),
                ),
            )
            row = await cur.fetchone()
        if row is None:
            return {"created": False}
        return {**dict(row), "created": True}

    async def _insert_cloned_offer_courses(
        self,
        conn: Any,
        *,
        clone_payload: dict[str, Any],
    ) -> None:
        rows = [
            (
                clone_payload["cloned_special_offer_id"],
                course_id,
                position,
            )
            for position, course_id in enumerate(
                clone_payload["package_course_ids"],
                start=1,
            )
        ]
        query = """
            insert into app.special_offer_courses (
                special_offer_id,
                course_id,
                position
            )
            values (%s::uuid, %s::uuid, %s)
            on conflict (special_offer_id, course_id) do nothing
        """
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.executemany(query, rows)

    async def _refresh_cloned_offer_state_hash(
        self,
        conn: Any,
        *,
        clone_payload: dict[str, Any],
    ) -> None:
        query = """
            update app.special_offers
               set price_amount_cents = price_amount_cents
             where id = %s::uuid
               and teacher_id = %s::uuid
            returning id::text as special_offer_id
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (
                    clone_payload["cloned_special_offer_id"],
                    clone_payload["teacher_id"],
                ),
            )
            row = await cur.fetchone()
        if row is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "clone_insert_failed",
                status_code=500,
            )

    async def _load_clone_by_id(
        self,
        conn: Any,
        *,
        clone_payload: dict[str, Any],
    ) -> dict[str, Any] | None:
        query = """
            select
                id::text as special_offer_id,
                teacher_id::text as teacher_id,
                price_amount_cents,
                price_currency,
                product_title,
                product_description,
                product_tagline,
                state_hash,
                prepared_state_hash,
                prepared_at,
                stripe_product_id,
                active_stripe_price_id,
                sellable,
                lifecycle_status,
                created_at,
                updated_at
            from app.special_offers
            where id = %s::uuid
            limit 1
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (clone_payload["cloned_special_offer_id"],))
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    def _validate_source_offer_for_clone(
        self,
        *,
        source: dict[str, Any],
        source_courses: list[dict[str, Any]],
        clone_payload: dict[str, Any],
    ) -> None:
        if str(source.get("teacher_id") or "") != clone_payload["teacher_id"]:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "clone_source_teacher_mismatch",
                details={
                    "source_special_offer_id": clone_payload[
                        "source_archived_special_offer_id"
                    ],
                    "source_teacher_id": source.get("teacher_id"),
                    "expected_teacher_id": clone_payload["teacher_id"],
                },
            )
        self._validate_clone_course_rows(
            course_rows=source_courses,
            clone_payload=clone_payload,
        )

    def _validate_existing_clone(
        self,
        *,
        cloned: dict[str, Any],
        clone_courses: list[dict[str, Any]],
        clone_payload: dict[str, Any],
    ) -> None:
        valid = (
            str(cloned.get("teacher_id") or "") == clone_payload["teacher_id"]
            and str(cloned.get("lifecycle_status") or "").strip().lower() == "draft"
            and not bool(cloned.get("sellable"))
            and not str(cloned.get("stripe_product_id") or "").strip()
            and not str(cloned.get("active_stripe_price_id") or "").strip()
            and cloned.get("prepared_state_hash") is None
            and cloned.get("prepared_at") is None
        )
        if not valid:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "clone_idempotency_conflict",
                details={
                    "cloned_special_offer_id": clone_payload["cloned_special_offer_id"]
                },
            )
        self._validate_clone_course_rows(
            course_rows=clone_courses,
            clone_payload=clone_payload,
        )

    def _validate_clone_course_rows(
        self,
        *,
        course_rows: list[dict[str, Any]],
        clone_payload: dict[str, Any],
    ) -> None:
        observed_course_ids = [str(row.get("course_id") or "") for row in course_rows]
        if observed_course_ids != [str(item) for item in clone_payload["package_course_ids"]]:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "clone_package_composition_mismatch",
                details={
                    "expected_course_ids": clone_payload["package_course_ids"],
                    "observed_course_ids": observed_course_ids,
                },
            )
        for row in course_rows:
            if str(row.get("teacher_id") or "") != clone_payload["teacher_id"]:
                raise CanonicalFamilyOfferPreparationExecuteError(
                    "clone_source_teacher_mismatch",
                    details={"course_id": row.get("course_id")},
                )
            if str(row.get("course_group_id") or "") != clone_payload["course_group_id"]:
                raise CanonicalFamilyOfferPreparationExecuteError(
                    "clone_source_package_not_same_family",
                    details={"course_id": row.get("course_id")},
                )
            if str(row.get("required_enrollment_source") or "") != "purchase":
                raise CanonicalFamilyOfferPreparationExecuteError(
                    "clone_source_package_contains_intro_course",
                    details={"course_id": row.get("course_id")},
                )

    async def _insert_clone_audit(
        self,
        conn: Any,
        *,
        clone_payload: dict[str, Any],
        source: dict[str, Any],
        cloned: dict[str, Any],
        result: str,
    ) -> None:
        info = {
            "runtime": "canonical_family_offer_preparation_execute",
            "action_type": "CLONE_SPECIAL_OFFER",
            "result": result,
            "plan_digest": clone_payload["source_evidence"]["plan_digest"],
            "action_id": clone_payload["source_evidence"]["action"]["action_id"],
            "source_archived_special_offer_id": clone_payload[
                "source_archived_special_offer_id"
            ],
            "cloned_special_offer_id": clone_payload["cloned_special_offer_id"],
            "course_group_id": clone_payload["course_group_id"],
            "operator_subject_id": clone_payload["operator_subject_id"],
            "operator_reason": clone_payload["operator_reason"],
            "before_snapshot": {
                "source_archived_special_offer": source,
            },
            "after_snapshot": {
                "cloned_special_offer": cloned,
            },
            "source_evidence": clone_payload["source_evidence"],
            "idempotency_key_hash": clone_payload["idempotency_key_hash"],
            "source_snapshot_hash": clone_payload["source_snapshot_hash"],
            "family_snapshot_hash": clone_payload["family_snapshot_hash"],
        }
        query = """
            insert into app.billing_logs (
                user_id,
                related_order_id,
                step,
                info
            )
            select
                %s::uuid,
                null,
                %s,
                %s::jsonb
            where not exists (
                select 1
                from app.billing_logs
                where step = %s
                  and info ->> 'idempotency_key_hash' = %s
            )
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (
                    clone_payload["operator_subject_id"],
                    _CLONE_AUDIT_STEP,
                    _json_dumps(info),
                    _CLONE_AUDIT_STEP,
                    clone_payload["idempotency_key_hash"],
                ),
            )

    async def load_active_bindings_for_family(
        self,
        conn: Any | None,
        *,
        course_group_id: str,
    ) -> list[dict[str, Any]]:
        if conn is None:
            return []
        query = """
            select
                id::text as binding_id,
                course_group_id::text as course_group_id,
                special_offer_id::text as special_offer_id,
                package_id::text as package_id,
                binding_state::text as binding_state,
                rollout_state::text as rollout_state
            from app.premium_offer_family_bindings
            where course_group_id = %s::uuid
              and binding_state = 'active'::app.premium_offer_family_binding_state
            order by updated_at desc, id asc
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (course_group_id,))
            rows = await cur.fetchall()
        return [dict(row) for row in rows or []]

    async def insert_binding(
        self,
        conn: Any | None,
        *,
        binding_payload: dict[str, Any],
    ) -> dict[str, Any]:
        if conn is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "binding_execution_connection_required",
                status_code=500,
            )
        insert_query = """
            insert into app.premium_offer_family_bindings (
                course_group_id,
                special_offer_id,
                package_id,
                binding_state,
                rollout_state,
                source_evidence,
                readiness_snapshot,
                family_snapshot_hash,
                offer_snapshot_hash,
                idempotency_key_hash,
                created_by_subject_id,
                updated_by_subject_id
            )
            values (
                %s::uuid,
                %s::uuid,
                %s::uuid,
                %s::app.premium_offer_family_binding_state,
                %s::app.premium_offer_family_binding_rollout_state,
                %s::jsonb,
                %s::jsonb,
                %s,
                %s,
                %s,
                %s::uuid,
                %s::uuid
            )
            on conflict (idempotency_key_hash) do nothing
            returning
                id::text as binding_id,
                course_group_id::text as course_group_id,
                special_offer_id::text as special_offer_id,
                package_id::text as package_id,
                binding_state::text as binding_state,
                rollout_state::text as rollout_state,
                idempotency_key_hash
        """
        params = (
            binding_payload["course_group_id"],
            binding_payload["special_offer_id"],
            binding_payload["package_id"],
            binding_payload["binding_state"],
            binding_payload["rollout_state"],
            _json_dumps(binding_payload["source_evidence"]),
            _json_dumps(binding_payload["readiness_snapshot"]),
            binding_payload["family_snapshot_hash"],
            binding_payload["offer_snapshot_hash"],
            binding_payload["idempotency_key_hash"],
            binding_payload["operator_subject_id"],
            binding_payload["operator_subject_id"],
        )
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(insert_query, params)
            row = await cur.fetchone()
        if row is not None:
            result = dict(row)
            result["created"] = True
            return result
        select_query = """
            select
                id::text as binding_id,
                course_group_id::text as course_group_id,
                special_offer_id::text as special_offer_id,
                package_id::text as package_id,
                binding_state::text as binding_state,
                rollout_state::text as rollout_state,
                idempotency_key_hash
            from app.premium_offer_family_bindings
            where idempotency_key_hash = %s
            limit 1
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(select_query, (binding_payload["idempotency_key_hash"],))
            existing = await cur.fetchone()
        if existing is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "binding_insert_failed",
                status_code=500,
            )
        result = dict(existing)
        result["created"] = False
        return result

    async def insert_binding_event(
        self,
        conn: Any | None,
        *,
        binding_row: dict[str, Any],
        binding_payload: dict[str, Any],
    ) -> None:
        if conn is None:
            raise CanonicalFamilyOfferPreparationExecuteError(
                "binding_event_connection_required",
                status_code=500,
            )
        metadata = {
            "runtime": "canonical_family_offer_preparation_execute",
            "result": "created" if bool(binding_row.get("created")) else "replayed",
            "plan_digest": binding_payload["source_evidence"]["plan_digest"],
            "action_id": binding_payload["source_evidence"]["action"]["action_id"],
            "course_group_id": binding_payload["course_group_id"],
            "special_offer_id": binding_payload["special_offer_id"],
            "package_id": binding_payload["package_id"],
            "source_evidence": binding_payload["source_evidence"],
            "readiness_snapshot": binding_payload["readiness_snapshot"],
        }
        query = """
            insert into app.premium_offer_family_binding_events (
                binding_id,
                event_type,
                previous_binding_state,
                next_binding_state,
                previous_rollout_state,
                next_rollout_state,
                actor_subject_id,
                idempotency_key_hash,
                event_metadata
            )
            select
                %s::uuid,
                'created'::app.premium_offer_family_binding_event_type,
                null,
                'active'::app.premium_offer_family_binding_state,
                null,
                'dry_run'::app.premium_offer_family_binding_rollout_state,
                %s::uuid,
                %s,
                %s::jsonb
            where not exists (
                select 1
                from app.premium_offer_family_binding_events
                where idempotency_key_hash = %s
            )
        """
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (
                    binding_row["binding_id"],
                    binding_payload["operator_subject_id"],
                    binding_payload["idempotency_key_hash"],
                    _json_dumps(metadata),
                    binding_payload["idempotency_key_hash"],
                ),
            )


def _uuid_text(value: str | UUID, *, code: str) -> str:
    try:
        return str(UUID(str(value)))
    except (TypeError, ValueError) as exc:
        raise CanonicalFamilyOfferPreparationExecuteError(
            code,
            status_code=400,
        ) from exc


def _sha256_payload(payload: Any) -> str:
    return hashlib.sha256(_json_dumps(payload).encode("utf-8")).hexdigest()


def _sha256_text(value: Any) -> str | None:
    normalized = _text_or_none(value)
    if normalized is None:
        return None
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _text_or_none(value: Any) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized or None


def _json_dumps(payload: Any) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)


__all__ = [
    "build_canonical_family_offer_preparation_plan",
    "build_canonical_family_offer_preparation_plan_from_inventory_and_ratification",
    "CanonicalFamilyOfferPreparationExecuteError",
    "CanonicalFamilyOfferPreparationExecutionContext",
    "compute_canonical_family_offer_preparation_plan_digest",
    "execute_canonical_family_offer_preparation_plan",
]
