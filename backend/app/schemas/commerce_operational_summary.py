from __future__ import annotations

from datetime import datetime
import re
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


CommerceOperationalSummaryFreshness = Literal[
    "fresh",
    "stale",
    "unavailable",
    "absent",
    "degraded",
    "conflicting",
    "recovering",
    "unknown",
]
CommerceOperationalSummaryAvailability = Literal[
    "available",
    "unavailable",
    "absent",
    "degraded",
]
CommerceOperationalSummaryLifecycle = Literal[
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
CommerceOperationalSummaryRelevance = Literal[
    "none",
    "normal",
    "high",
    "blocked",
]
CommerceOperationalSummaryMeaningKind = Literal[
    "business_health",
    "membership_health",
    "payment_health",
    "settlement",
    "access_continuity",
    "checkout_recovery",
    "grant_effect",
    "referral_grant",
    "monetization_readiness",
    "safe_wait",
]
CommerceDelegatedActionAvailability = Literal[
    "available",
    "unavailable",
    "recovering",
    "blocked",
]

COMMERCE_OPERATIONAL_SUMMARY_ENVELOPE_ID = "commerce_operational_summary_envelope"
COMMERCE_OPERATIONAL_SUMMARY_ENVELOPE_VERSION = (
    "commerce_operational_summary_envelope_v1"
)
COMMERCE_OPERATIONAL_SPACE = "commerce"
COMMERCE_SUMMARY_OWNER = "commerce_authority"

COMMERCE_MEMBERSHIP_AUTHORITY = "commerce_membership_authority"
PROVIDER_NEUTRAL_PAYMENT_SETTLEMENT_AUTHORITY = (
    "provider_neutral_payment_settlement_authority"
)
PROVIDER_NEUTRAL_SETTLEMENT_AUTHORITY = "provider_neutral_settlement_authority"
COURSE_MONETIZATION_AUTHORITY = "course_monetization_authority"
COURSE_ACCESS_AUTHORITY = "course_access"
DIRECT_ACCESS_GRANT_AUTHORITY = "direct_access_grant_authority"
REFERRAL_MEMBERSHIP_GRANT_AUTHORITY = "referral_membership_grant_authority"
REFERRAL_REDEEM_EDGE_AUTHORITY = "referral_redeem_edge_authority"
ONBOARDING_CHECKOUT_ATTEMPT_RECOVERY_AUTHORITY = (
    "onboarding_checkout_attempt_recovery_authority"
)
AVELI_EMBEDDED_CHECKOUT_AUTHORITY = "aveli_embedded_checkout_specification"
EMBEDDED_CHECKOUT_ACTIVATION_AUTHORITY = "embedded_checkout_activation_decision"
ACCOUNT_DELETION_DEACTIVATION_AUTHORITY = (
    "account_deletion_and_deactivation_authority"
)
SESSION_RECOVERY_SEMANTICS_AUTHORITY = "session_recovery_semantics_authority"
SPECIAL_OFFER_DOMAIN_AUTHORITY = "special_offer_domain_authority"
SPECIAL_OFFER_EXECUTION_AUTHORITY = "special_offer_execution_authority"

COMMERCE_ENVELOPE_ACCEPTED_AUTHORITIES = {
    COMMERCE_MEMBERSHIP_AUTHORITY,
    PROVIDER_NEUTRAL_PAYMENT_SETTLEMENT_AUTHORITY,
    PROVIDER_NEUTRAL_SETTLEMENT_AUTHORITY,
    COURSE_MONETIZATION_AUTHORITY,
    COURSE_ACCESS_AUTHORITY,
    DIRECT_ACCESS_GRANT_AUTHORITY,
    REFERRAL_MEMBERSHIP_GRANT_AUTHORITY,
    REFERRAL_REDEEM_EDGE_AUTHORITY,
    ONBOARDING_CHECKOUT_ATTEMPT_RECOVERY_AUTHORITY,
    AVELI_EMBEDDED_CHECKOUT_AUTHORITY,
    EMBEDDED_CHECKOUT_ACTIVATION_AUTHORITY,
    ACCOUNT_DELETION_DEACTIVATION_AUTHORITY,
    SESSION_RECOVERY_SEMANTICS_AUTHORITY,
    SPECIAL_OFFER_DOMAIN_AUTHORITY,
    SPECIAL_OFFER_EXECUTION_AUTHORITY,
}

COMMERCE_DELEGATED_ACTION_TARGET_AUTHORITIES = {
    COMMERCE_MEMBERSHIP_AUTHORITY,
    PROVIDER_NEUTRAL_PAYMENT_SETTLEMENT_AUTHORITY,
    PROVIDER_NEUTRAL_SETTLEMENT_AUTHORITY,
    COURSE_MONETIZATION_AUTHORITY,
    COURSE_ACCESS_AUTHORITY,
    DIRECT_ACCESS_GRANT_AUTHORITY,
    REFERRAL_MEMBERSHIP_GRANT_AUTHORITY,
    REFERRAL_REDEEM_EDGE_AUTHORITY,
    ONBOARDING_CHECKOUT_ATTEMPT_RECOVERY_AUTHORITY,
    AVELI_EMBEDDED_CHECKOUT_AUTHORITY,
    EMBEDDED_CHECKOUT_ACTIVATION_AUTHORITY,
    SPECIAL_OFFER_EXECUTION_AUTHORITY,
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


class CommerceOperationalSummarySourceReference(BaseModel):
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
    ) -> "CommerceOperationalSummarySourceReference":
        if self.source_authority not in COMMERCE_ENVELOPE_ACCEPTED_AUTHORITIES:
            raise ValueError(
                "commerce envelope source reference must use an accepted "
                "Commerce authority"
            )
        return self


class CommerceOperationalSummaryProjectionReference(BaseModel):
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
    ) -> "CommerceOperationalSummaryProjectionReference":
        if self.source_authority not in COMMERCE_ENVELOPE_ACCEPTED_AUTHORITIES:
            raise ValueError(
                "commerce projection references must be owned by accepted "
                "Commerce Source Authorities"
            )
        return self


class CommerceOperationalSummaryMeaning(BaseModel):
    model_config = ConfigDict(extra="forbid")

    meaning_id: str
    kind: CommerceOperationalSummaryMeaningKind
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
    def _meaning_authority_is_accepted(self) -> "CommerceOperationalSummaryMeaning":
        if self.source_authority not in COMMERCE_ENVELOPE_ACCEPTED_AUTHORITIES:
            raise ValueError("commerce meaning must use an accepted Commerce authority")
        return self


class CommerceOperationalSummaryDelegatedActionReference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action_ref: str
    target_source_authority: str
    teacher_intent: str = Field(min_length=1, max_length=160)
    availability: CommerceDelegatedActionAvailability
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
    ) -> "CommerceOperationalSummaryDelegatedActionReference":
        if (
            self.target_source_authority
            not in COMMERCE_DELEGATED_ACTION_TARGET_AUTHORITIES
        ):
            raise ValueError(
                "commerce delegated-action references must target accepted "
                "Commerce Source Authorities"
            )
        return self


class CommerceOperationalSummaryEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    envelope_id: str = COMMERCE_OPERATIONAL_SUMMARY_ENVELOPE_ID
    envelope_version: str = COMMERCE_OPERATIONAL_SUMMARY_ENVELOPE_VERSION
    operational_space: str = COMMERCE_OPERATIONAL_SPACE
    envelope_owner: str = COMMERCE_SUMMARY_OWNER
    summary_owner: str = COMMERCE_SUMMARY_OWNER
    produced_by_authority: str = COMMERCE_SUMMARY_OWNER
    freshness_owner: str = COMMERCE_SUMMARY_OWNER
    degradation_owner: str = COMMERCE_SUMMARY_OWNER
    conflict_owner: str = COMMERCE_SUMMARY_OWNER
    freshness: CommerceOperationalSummaryFreshness
    availability: CommerceOperationalSummaryAvailability
    lifecycle: CommerceOperationalSummaryLifecycle
    accepted_teacher_relevance: CommerceOperationalSummaryRelevance
    summary_meaning: str = Field(min_length=1, max_length=280)
    accepted_teacher_orientation: tuple[str, ...] = ()
    source_authorities: tuple[str, ...] = ()
    source_references: tuple[CommerceOperationalSummarySourceReference, ...] = ()
    source_projection_references: tuple[
        CommerceOperationalSummaryProjectionReference,
        ...,
    ] = ()
    meaning: tuple[CommerceOperationalSummaryMeaning, ...] = ()
    delegated_action_references: tuple[
        CommerceOperationalSummaryDelegatedActionReference,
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
        rejected = sorted(set(authorities) - COMMERCE_ENVELOPE_ACCEPTED_AUTHORITIES)
        if rejected:
            raise ValueError(
                "commerce envelope contains unaccepted source authorities: "
                + ", ".join(rejected)
            )
        return authorities

    @model_validator(mode="after")
    def _commerce_boundary_is_fixed(self) -> "CommerceOperationalSummaryEnvelope":
        fixed_values = {
            "envelope_id": COMMERCE_OPERATIONAL_SUMMARY_ENVELOPE_ID,
            "envelope_version": COMMERCE_OPERATIONAL_SUMMARY_ENVELOPE_VERSION,
            "operational_space": COMMERCE_OPERATIONAL_SPACE,
            "envelope_owner": COMMERCE_SUMMARY_OWNER,
            "summary_owner": COMMERCE_SUMMARY_OWNER,
            "produced_by_authority": COMMERCE_SUMMARY_OWNER,
            "freshness_owner": COMMERCE_SUMMARY_OWNER,
            "degradation_owner": COMMERCE_SUMMARY_OWNER,
            "conflict_owner": COMMERCE_SUMMARY_OWNER,
        }
        for field_name, expected in fixed_values.items():
            if getattr(self, field_name) != expected:
                raise ValueError(
                    f"commerce envelope {field_name} must remain {expected}"
                )
        return self
