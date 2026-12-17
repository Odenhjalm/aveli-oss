from __future__ import annotations

from datetime import datetime
import re
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


OffersOperationalSummaryFreshness = Literal[
    "fresh",
    "stale",
    "unavailable",
    "absent",
    "degraded",
    "conflicting",
    "recovering",
    "unknown",
]
OffersOperationalSummaryAvailability = Literal[
    "available",
    "unavailable",
    "absent",
    "degraded",
]
OffersOperationalSummaryLifecycle = Literal[
    "produced",
    "accepted",
    "stale",
    "unavailable",
    "absent",
    "degraded",
    "conflicting",
    "recovering",
    "quiet",
    "resolved",
    "rejected",
]
OffersOperationalSummaryRelevance = Literal[
    "none",
    "normal",
    "high",
    "blocked",
]
OffersOperationalSummaryMeaningKind = Literal[
    "opportunity_readiness",
    "premium_readiness",
    "eligibility",
    "visibility",
    "acquisition_attention",
    "checkout_readiness",
    "media_readiness",
    "offer_communication",
    "recovery",
    "safe_wait",
]
OffersDelegatedActionAvailability = Literal[
    "available",
    "unavailable",
    "recovering",
    "blocked",
]

OFFERS_OPERATIONAL_SUMMARY_ENVELOPE_ID = "offers_operational_summary_envelope"
OFFERS_OPERATIONAL_SUMMARY_ENVELOPE_VERSION = (
    "offers_operational_summary_envelope_v1"
)
OFFERS_OPERATIONAL_SPACE = "offers"
OFFERS_SUMMARY_OWNER = "special_offer_authority"

SPECIAL_OFFER_DOMAIN_AUTHORITY = "special_offer_domain_authority"
SPECIAL_OFFER_EXECUTION_AUTHORITY = "special_offer_execution_authority"
SPECIAL_OFFER_COMPOSITE_IMAGE_AUTHORITY = "special_offer_composite_image_authority"
SPECIAL_OFFER_DISCOVERY_FEED_AUTHORITY = "special_offer_discovery_feed_authority"
PREMIUM_OFFER_FAMILY_BINDING_AUTHORITY = "premium_offer_family_binding"
INTRO_COMPLETION_SPECIAL_OFFER_ELIGIBILITY_AUTHORITY = (
    "intro_completion_special_offer_eligibility"
)
FAMILY_PREMIUM_PROGRESSION_AUTHORITY = "family_premium_progression"
INTRO_TRANSITION_MILESTONE_AUTHORITY = "intro_transition_milestone"
INTRO_COURSE_SELECTION_AND_PROGRESSION_AUTHORITY = (
    "intro_course_selection_and_progression"
)
COURSE_MONETIZATION_AUTHORITY = "course_monetization_authority"
COURSE_PUBLIC_SURFACE_AUTHORITY = "course_public_surface_authority"
COURSE_ACCESS_AUTHORITY = "course_access"
COMMERCE_MEMBERSHIP_AUTHORITY = "commerce_membership_authority"
PROVIDER_NEUTRAL_PAYMENT_SETTLEMENT_AUTHORITY = (
    "provider_neutral_payment_settlement_authority"
)
PROVIDER_NEUTRAL_SETTLEMENT_AUTHORITY = "provider_neutral_settlement_authority"
ONBOARDING_CHECKOUT_ATTEMPT_RECOVERY_AUTHORITY = (
    "onboarding_checkout_attempt_recovery_authority"
)
MEDIA_UNIFIED_AUTHORITY = "media_unified_authority"
MEDIA_PIPELINE_AUTHORITY = "media_pipeline_authority"
MEDIA_LIFECYCLE_AUTHORITY = "media_lifecycle_authority"
STORAGE_LIFECYCLE_AUTHORITY = "storage_lifecycle_authority"
TEACHER_IDENTITY_DOMAIN_AUTHORITY = "teacher_identity_domain_authority"
COMMUNICATION_OPERATIONAL_SPACE_AUTHORITY = "communication_operational_space_authority"
COMMUNICATION_INTENT_PLATFORM_AUTHORITY = "communication_intent_platform_authority"
TEACHER_COMMUNICATION_CENTRAL_AUTHORITY = "teacher_communication_central_authority"
SYSTEM_TEXT_AUTHORITY = "system_text_authority"
BACKEND_TEXT_CATALOG_AUTHORITY = "backend_text_catalog_authority"

OFFERS_ENVELOPE_ACCEPTED_AUTHORITIES = {
    SPECIAL_OFFER_DOMAIN_AUTHORITY,
    SPECIAL_OFFER_EXECUTION_AUTHORITY,
    SPECIAL_OFFER_COMPOSITE_IMAGE_AUTHORITY,
    SPECIAL_OFFER_DISCOVERY_FEED_AUTHORITY,
    PREMIUM_OFFER_FAMILY_BINDING_AUTHORITY,
    INTRO_COMPLETION_SPECIAL_OFFER_ELIGIBILITY_AUTHORITY,
    FAMILY_PREMIUM_PROGRESSION_AUTHORITY,
    INTRO_TRANSITION_MILESTONE_AUTHORITY,
    INTRO_COURSE_SELECTION_AND_PROGRESSION_AUTHORITY,
    COURSE_MONETIZATION_AUTHORITY,
    COURSE_PUBLIC_SURFACE_AUTHORITY,
    COURSE_ACCESS_AUTHORITY,
    COMMERCE_MEMBERSHIP_AUTHORITY,
    PROVIDER_NEUTRAL_PAYMENT_SETTLEMENT_AUTHORITY,
    PROVIDER_NEUTRAL_SETTLEMENT_AUTHORITY,
    ONBOARDING_CHECKOUT_ATTEMPT_RECOVERY_AUTHORITY,
    MEDIA_UNIFIED_AUTHORITY,
    MEDIA_PIPELINE_AUTHORITY,
    MEDIA_LIFECYCLE_AUTHORITY,
    STORAGE_LIFECYCLE_AUTHORITY,
    TEACHER_IDENTITY_DOMAIN_AUTHORITY,
    COMMUNICATION_OPERATIONAL_SPACE_AUTHORITY,
    COMMUNICATION_INTENT_PLATFORM_AUTHORITY,
    TEACHER_COMMUNICATION_CENTRAL_AUTHORITY,
    SYSTEM_TEXT_AUTHORITY,
    BACKEND_TEXT_CATALOG_AUTHORITY,
}

OFFERS_DELEGATED_ACTION_TARGET_AUTHORITIES = {
    SPECIAL_OFFER_DOMAIN_AUTHORITY,
    SPECIAL_OFFER_EXECUTION_AUTHORITY,
    SPECIAL_OFFER_COMPOSITE_IMAGE_AUTHORITY,
    INTRO_COMPLETION_SPECIAL_OFFER_ELIGIBILITY_AUTHORITY,
    FAMILY_PREMIUM_PROGRESSION_AUTHORITY,
    COMMUNICATION_INTENT_PLATFORM_AUTHORITY,
    ONBOARDING_CHECKOUT_ATTEMPT_RECOVERY_AUTHORITY,
    BACKEND_TEXT_CATALOG_AUTHORITY,
}

_TOKEN_RE = re.compile(r"^[a-z0-9_.:-]+$")


def _compact_token(value: str, *, field_name: str) -> str:
    normalized = value.strip()
    if not normalized:
        raise ValueError(f"{field_name} must not be blank")
    if any(character.isspace() for character in normalized):
        raise ValueError(f"{field_name} must not contain whitespace")
    if len(normalized) > 180:
        raise ValueError(f"{field_name} must be 180 characters or fewer")
    if not _TOKEN_RE.match(normalized):
        raise ValueError(f"{field_name} must be a normalized token")
    return normalized


def _uuid_or_token(value: str, *, field_name: str) -> str:
    normalized = value.strip()
    if not normalized:
        raise ValueError(f"{field_name} must not be blank")
    try:
        return str(UUID(normalized))
    except ValueError:
        return _compact_token(normalized, field_name=field_name)


class OffersOperationalSummarySourceReference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_authority: str
    source_reference_type: str
    source_reference_id: str

    @field_validator("source_authority", "source_reference_type")
    @classmethod
    def _tokens_are_normalized(cls, value: str, info) -> str:  # noqa: ANN001
        return _compact_token(value, field_name=str(info.field_name))

    @field_validator("source_reference_id")
    @classmethod
    def _reference_id_is_safe(cls, value: str, info) -> str:  # noqa: ANN001
        return _uuid_or_token(value, field_name=str(info.field_name))

    @model_validator(mode="after")
    def _source_authority_is_accepted(
        self,
    ) -> "OffersOperationalSummarySourceReference":
        if self.source_authority not in OFFERS_ENVELOPE_ACCEPTED_AUTHORITIES:
            raise ValueError(
                "offers envelope source reference must use an accepted "
                "Offers authority"
            )
        return self


class OffersOperationalSummaryProjectionReference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    projection_ref: str
    source_authority: str
    projection_type: str
    projection_version: str
    accepted_at: datetime

    @field_validator("projection_ref")
    @classmethod
    def _projection_ref_is_safe(cls, value: str) -> str:
        return _uuid_or_token(value, field_name="projection_ref")

    @field_validator("source_authority", "projection_type", "projection_version")
    @classmethod
    def _tokens_are_normalized(cls, value: str, info) -> str:  # noqa: ANN001
        return _compact_token(value, field_name=str(info.field_name))

    @model_validator(mode="after")
    def _projection_authority_is_accepted(
        self,
    ) -> "OffersOperationalSummaryProjectionReference":
        if self.source_authority not in OFFERS_ENVELOPE_ACCEPTED_AUTHORITIES:
            raise ValueError(
                "offers projection references must be owned by accepted "
                "Offers Source Authorities"
            )
        return self


class OffersOperationalSummaryMeaning(BaseModel):
    model_config = ConfigDict(extra="forbid")

    meaning_id: str
    kind: OffersOperationalSummaryMeaningKind
    source_authority: str
    teacher_meaning: str = Field(min_length=1, max_length=240)
    reason: str = Field(min_length=1, max_length=240)
    source_reference_ids: tuple[str, ...] = ()

    @field_validator("meaning_id", "source_authority")
    @classmethod
    def _tokens_are_normalized(cls, value: str, info) -> str:  # noqa: ANN001
        return _compact_token(value, field_name=str(info.field_name))

    @field_validator("source_reference_ids")
    @classmethod
    def _reference_ids_are_safe(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(
            _uuid_or_token(item, field_name="source_reference_ids") for item in value
        )

    @model_validator(mode="after")
    def _meaning_authority_is_accepted(self) -> "OffersOperationalSummaryMeaning":
        if self.source_authority not in OFFERS_ENVELOPE_ACCEPTED_AUTHORITIES:
            raise ValueError("offers meaning must use an accepted Offers authority")
        return self


class OffersOperationalSummaryDelegatedActionReference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action_ref: str
    target_source_authority: str
    teacher_intent: str = Field(min_length=1, max_length=160)
    availability: OffersDelegatedActionAvailability
    reason: str = Field(min_length=1, max_length=240)
    source_reference_ids: tuple[str, ...] = ()

    @field_validator("action_ref", "target_source_authority")
    @classmethod
    def _tokens_are_normalized(cls, value: str, info) -> str:  # noqa: ANN001
        return _compact_token(value, field_name=str(info.field_name))

    @field_validator("source_reference_ids")
    @classmethod
    def _reference_ids_are_safe(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(
            _uuid_or_token(item, field_name="source_reference_ids") for item in value
        )

    @model_validator(mode="after")
    def _delegation_target_is_accepted(
        self,
    ) -> "OffersOperationalSummaryDelegatedActionReference":
        if (
            self.target_source_authority
            not in OFFERS_DELEGATED_ACTION_TARGET_AUTHORITIES
        ):
            raise ValueError(
                "offers delegated-action references must target accepted "
                "Offers Source Authorities"
            )
        return self


class OffersOperationalSummaryEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    envelope_id: str = OFFERS_OPERATIONAL_SUMMARY_ENVELOPE_ID
    envelope_version: str = OFFERS_OPERATIONAL_SUMMARY_ENVELOPE_VERSION
    operational_space: str = OFFERS_OPERATIONAL_SPACE
    envelope_owner: str = OFFERS_SUMMARY_OWNER
    summary_owner: str = OFFERS_SUMMARY_OWNER
    produced_by_authority: str = OFFERS_SUMMARY_OWNER
    freshness_owner: str = OFFERS_SUMMARY_OWNER
    degradation_owner: str = OFFERS_SUMMARY_OWNER
    conflict_owner: str = OFFERS_SUMMARY_OWNER
    freshness: OffersOperationalSummaryFreshness
    availability: OffersOperationalSummaryAvailability
    lifecycle: OffersOperationalSummaryLifecycle
    accepted_teacher_relevance: OffersOperationalSummaryRelevance
    summary_meaning: str = Field(min_length=1, max_length=280)
    accepted_teacher_orientation: tuple[str, ...] = ()
    source_authorities: tuple[str, ...] = ()
    source_references: tuple[OffersOperationalSummarySourceReference, ...] = ()
    source_projection_references: tuple[
        OffersOperationalSummaryProjectionReference,
        ...,
    ] = ()
    meaning: tuple[OffersOperationalSummaryMeaning, ...] = ()
    delegated_action_references: tuple[
        OffersOperationalSummaryDelegatedActionReference,
        ...,
    ] = ()
    trust_limits: tuple[str, ...] = ()
    produced_at: datetime

    @field_validator(
        "envelope_id",
        "envelope_version",
        "operational_space",
        "envelope_owner",
        "summary_owner",
        "produced_by_authority",
        "freshness_owner",
        "degradation_owner",
        "conflict_owner",
    )
    @classmethod
    def _tokens_are_normalized(cls, value: str, info) -> str:  # noqa: ANN001
        return _compact_token(value, field_name=str(info.field_name))

    @field_validator("source_authorities")
    @classmethod
    def _source_authorities_are_accepted(
        cls,
        value: tuple[str, ...],
    ) -> tuple[str, ...]:
        authorities = tuple(
            _compact_token(item, field_name="source_authorities") for item in value
        )
        rejected = sorted(set(authorities) - OFFERS_ENVELOPE_ACCEPTED_AUTHORITIES)
        if rejected:
            raise ValueError(
                "offers envelope contains unaccepted source authorities: "
                + ", ".join(rejected)
            )
        return authorities

    @model_validator(mode="after")
    def _offers_boundary_is_fixed(self) -> "OffersOperationalSummaryEnvelope":
        fixed_values = {
            "envelope_id": OFFERS_OPERATIONAL_SUMMARY_ENVELOPE_ID,
            "envelope_version": OFFERS_OPERATIONAL_SUMMARY_ENVELOPE_VERSION,
            "operational_space": OFFERS_OPERATIONAL_SPACE,
            "envelope_owner": OFFERS_SUMMARY_OWNER,
            "summary_owner": OFFERS_SUMMARY_OWNER,
            "produced_by_authority": OFFERS_SUMMARY_OWNER,
            "freshness_owner": OFFERS_SUMMARY_OWNER,
            "degradation_owner": OFFERS_SUMMARY_OWNER,
            "conflict_owner": OFFERS_SUMMARY_OWNER,
        }
        for field_name, expected in fixed_values.items():
            if getattr(self, field_name) != expected:
                raise ValueError(f"offers envelope {field_name} must remain {expected}")
        return self
