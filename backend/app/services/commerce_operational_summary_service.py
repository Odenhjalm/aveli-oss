from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from ..schemas.commerce_operational_summary import (
    COMMERCE_MEMBERSHIP_AUTHORITY,
    COMMERCE_SUMMARY_OWNER,
    COURSE_ACCESS_AUTHORITY,
    COURSE_MONETIZATION_AUTHORITY,
    DIRECT_ACCESS_GRANT_AUTHORITY,
    ONBOARDING_CHECKOUT_ATTEMPT_RECOVERY_AUTHORITY,
    PROVIDER_NEUTRAL_PAYMENT_SETTLEMENT_AUTHORITY,
    PROVIDER_NEUTRAL_SETTLEMENT_AUTHORITY,
    REFERRAL_MEMBERSHIP_GRANT_AUTHORITY,
    CommerceDelegatedActionAvailability,
    CommerceOperationalSummaryDelegatedActionReference,
    CommerceOperationalSummaryEnvelope,
    CommerceOperationalSummaryFreshness,
    CommerceOperationalSummaryMeaning,
    CommerceOperationalSummaryProjectionReference,
    CommerceOperationalSummarySourceReference,
)
from ..schemas.direct_access_grants import DirectAccessGrantResponse
from ..schemas.referrals import ReferralCodeRecord
from ..schemas.storekit_product_matrix import AppleStoreKitProductMatrixProjection
from .apple_course_settlement import AppleCourseSettlementResult
from .apple_membership_settlement import AppleMembershipSettlementResult
from .onboarding_checkout_residue_classifier import (
    OnboardingCheckoutResidueClassification,
)
from .payment_settlement import CanonicalSettlementResult


AUTHORITY_PHASE = "COMMERCE-SPH.1"
AUTHORITY_OWNER = COMMERCE_SUMMARY_OWNER

_CONFLICT_TOKENS = {"conflict", "mismatch", "collision"}
_UNAVAILABLE_TOKENS = {"unavailable", "not_found", "missing_authority"}
_RECOVERING_TOKENS = {
    "open",
    "pending",
    "processing",
    "retrying",
    "recovering",
    "settlement_pending",
    "completed_provider_unsettled_local",
    "pending_open_checkout",
    "pending_expired_checkout",
    "pending_order_without_session",
    "duplicate_pending_orders",
}
_FAILED_TOKENS = {"failed", "errored", "error", "rejected", "blocked"}
_RECOVERY_CATEGORIES = {
    "pending_order_without_session",
    "pending_open_checkout",
    "pending_expired_checkout",
    "duplicate_pending_orders",
    "completed_provider_unsettled_local",
    "paid_or_refunded_retention_required",
    "customer_mapping_only",
    "operator_review_required",
}
_CONFLICT_CATEGORIES = {"owner_or_customer_mismatch"}
_UNAVAILABLE_CATEGORIES = {"provider_unavailable"}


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
            f"commerce envelope accepts only typed {name} projections, "
            "not raw payloads"
        )
    accepted = tuple(items)
    invalid = [item for item in accepted if not isinstance(item, accepted_types)]
    if invalid:
        raise ValueError(
            f"commerce envelope accepts only typed {name} projections, "
            "not raw payloads"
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
            f"commerce envelope accepts only accepted {name} mappings as a sequence"
        )
    accepted = tuple(items)
    invalid = [item for item in accepted if not isinstance(item, Mapping)]
    if invalid:
        raise ValueError(f"commerce envelope accepts only accepted {name} mappings")
    return accepted


def _settlement_results(
    items: Sequence[
        CanonicalSettlementResult
        | AppleMembershipSettlementResult
        | AppleCourseSettlementResult
    ]
    | None,
) -> tuple[
    CanonicalSettlementResult
    | AppleMembershipSettlementResult
    | AppleCourseSettlementResult,
    ...,
]:
    typed = _ensure_typed_sequence(
        "Commerce settlement",
        items,
        (
            CanonicalSettlementResult,
            AppleMembershipSettlementResult,
            AppleCourseSettlementResult,
        ),
    )
    return tuple(
        item
        for item in typed
        if isinstance(
            item,
            (
                CanonicalSettlementResult,
                AppleMembershipSettlementResult,
                AppleCourseSettlementResult,
            ),
        )
    )


def _checkout_recovery_projections(
    items: Sequence[OnboardingCheckoutResidueClassification] | None,
) -> tuple[OnboardingCheckoutResidueClassification, ...]:
    typed = _ensure_typed_sequence(
        "Onboarding Checkout recovery",
        items,
        (OnboardingCheckoutResidueClassification,),
    )
    return tuple(
        item
        for item in typed
        if isinstance(item, OnboardingCheckoutResidueClassification)
    )


def _storekit_product_matrices(
    items: Sequence[AppleStoreKitProductMatrixProjection] | None,
) -> tuple[AppleStoreKitProductMatrixProjection, ...]:
    typed = _ensure_typed_sequence(
        "StoreKit product matrix",
        items,
        (AppleStoreKitProductMatrixProjection,),
    )
    return tuple(
        item for item in typed if isinstance(item, AppleStoreKitProductMatrixProjection)
    )


def _direct_access_grant_results(
    items: Sequence[DirectAccessGrantResponse] | None,
) -> tuple[DirectAccessGrantResponse, ...]:
    typed = _ensure_typed_sequence(
        "Direct Access grant",
        items,
        (DirectAccessGrantResponse,),
    )
    return tuple(item for item in typed if isinstance(item, DirectAccessGrantResponse))


def _referral_grant_references(
    items: Sequence[ReferralCodeRecord] | None,
) -> tuple[ReferralCodeRecord, ...]:
    typed = _ensure_typed_sequence(
        "Referral membership grant",
        items,
        (ReferralCodeRecord,),
    )
    return tuple(item for item in typed if isinstance(item, ReferralCodeRecord))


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
        "projection_id",
        "membership_id",
        "order_id",
        "payment_id",
        "course_id",
        "enrollment_id",
        "access_id",
        "grant_id",
        "referral_id",
        "settlement_id",
    ),
) -> str:
    return _mapping_text(mapping, *keys) or fallback


def _contains_token(value: str | None, tokens: set[str]) -> bool:
    if value is None:
        return False
    normalized = value.strip().lower()
    return any(token in normalized for token in tokens)


def _mapping_contains_token(mapping: Mapping[str, Any], tokens: set[str]) -> bool:
    values = (
        _mapping_text(mapping, "status"),
        _mapping_text(mapping, "state"),
        _mapping_text(mapping, "category"),
        _mapping_text(mapping, "reason"),
        _mapping_text(mapping, "blocked_reason"),
        _mapping_text(mapping, "degradation_reason"),
        _mapping_text(mapping, "conflict_reason"),
    )
    return any(_contains_token(value, tokens) for value in values)


def _has_any_input(
    settlement_results: tuple[
        CanonicalSettlementResult
        | AppleMembershipSettlementResult
        | AppleCourseSettlementResult,
        ...,
    ],
    checkout_recovery_projections: tuple[
        OnboardingCheckoutResidueClassification,
        ...,
    ],
    storekit_product_matrices: tuple[AppleStoreKitProductMatrixProjection, ...],
    direct_access_grant_results: tuple[DirectAccessGrantResponse, ...],
    referral_grant_references: tuple[ReferralCodeRecord, ...],
    membership_projections: tuple[Mapping[str, Any], ...],
    payment_projections: tuple[Mapping[str, Any], ...],
    access_effect_projections: tuple[Mapping[str, Any], ...],
) -> bool:
    return any(
        (
            settlement_results,
            checkout_recovery_projections,
            storekit_product_matrices,
            direct_access_grant_results,
            referral_grant_references,
            membership_projections,
            payment_projections,
            access_effect_projections,
        )
    )


def _settlement_status(
    result: CanonicalSettlementResult
    | AppleMembershipSettlementResult
    | AppleCourseSettlementResult,
) -> str | None:
    if isinstance(result, CanonicalSettlementResult):
        if result.payment is not None:
            return result.payment.status
        return "settled" if result.entitlement_mutated else "accepted"
    return result.status


def _settlement_is_degraded(
    result: CanonicalSettlementResult
    | AppleMembershipSettlementResult
    | AppleCourseSettlementResult,
) -> bool:
    status = _settlement_status(result)
    if _contains_token(status, _FAILED_TOKENS):
        return True
    if isinstance(result, CanonicalSettlementResult):
        return result.payment is not None and not result.payment.paid_payment_proven
    return False


def _matrix_is_degraded(matrix: AppleStoreKitProductMatrixProjection) -> bool:
    return (
        not matrix.matrix_complete
        or any(product_type.status != "available" for product_type in matrix.product_types)
    )


def _freshness_for(
    settlement_results: tuple[
        CanonicalSettlementResult
        | AppleMembershipSettlementResult
        | AppleCourseSettlementResult,
        ...,
    ],
    checkout_recovery_projections: tuple[
        OnboardingCheckoutResidueClassification,
        ...,
    ],
    storekit_product_matrices: tuple[AppleStoreKitProductMatrixProjection, ...],
    direct_access_grant_results: tuple[DirectAccessGrantResponse, ...],
    referral_grant_references: tuple[ReferralCodeRecord, ...],
    membership_projections: tuple[Mapping[str, Any], ...],
    payment_projections: tuple[Mapping[str, Any], ...],
    access_effect_projections: tuple[Mapping[str, Any], ...],
) -> CommerceOperationalSummaryFreshness:
    if not any(
        (
            settlement_results,
            checkout_recovery_projections,
            storekit_product_matrices,
            direct_access_grant_results,
            referral_grant_references,
            membership_projections,
            payment_projections,
            access_effect_projections,
        )
    ):
        return "absent"

    if (
        any(
            _contains_token(_settlement_status(result), _CONFLICT_TOKENS)
            for result in settlement_results
        )
        or any(
            classification.category in _CONFLICT_CATEGORIES
            or any(
                _contains_token(reason, _CONFLICT_TOKENS)
                for reason in classification.stop_reasons
            )
            for classification in checkout_recovery_projections
        )
        or any(
            _mapping_contains_token(item, _CONFLICT_TOKENS)
            for item in (
                *membership_projections,
                *payment_projections,
                *access_effect_projections,
            )
        )
    ):
        return "conflicting"

    if (
        any(
            classification.category in _UNAVAILABLE_CATEGORIES
            for classification in checkout_recovery_projections
        )
        or any(
            _mapping_contains_token(item, _UNAVAILABLE_TOKENS)
            for item in (
                *membership_projections,
                *payment_projections,
                *access_effect_projections,
            )
        )
    ):
        return "unavailable"

    if (
        any(
            _contains_token(_settlement_status(result), _RECOVERING_TOKENS)
            for result in settlement_results
        )
        or any(
            classification.category in _RECOVERY_CATEGORIES
            for classification in checkout_recovery_projections
        )
        or any(
            _mapping_contains_token(item, _RECOVERING_TOKENS)
            for item in (
                *membership_projections,
                *payment_projections,
                *access_effect_projections,
            )
        )
    ):
        return "recovering"

    if (
        any(_settlement_is_degraded(result) for result in settlement_results)
        or any(_matrix_is_degraded(matrix) for matrix in storekit_product_matrices)
        or any(
            _mapping_contains_token(item, _FAILED_TOKENS)
            for item in (
                *membership_projections,
                *payment_projections,
                *access_effect_projections,
            )
        )
    ):
        return "degraded"

    return "fresh"


def _availability_for(freshness: CommerceOperationalSummaryFreshness) -> str:
    if freshness == "absent":
        return "absent"
    if freshness in {"unavailable", "conflicting"}:
        return "unavailable"
    if freshness in {"stale", "degraded", "recovering", "unknown"}:
        return "degraded"
    return "available"


def _lifecycle_for(freshness: CommerceOperationalSummaryFreshness) -> str:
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


def _relevance_for(
    freshness: CommerceOperationalSummaryFreshness,
    settlement_results: tuple[
        CanonicalSettlementResult
        | AppleMembershipSettlementResult
        | AppleCourseSettlementResult,
        ...,
    ],
    checkout_recovery_projections: tuple[
        OnboardingCheckoutResidueClassification,
        ...,
    ],
    direct_access_grant_results: tuple[DirectAccessGrantResponse, ...],
    referral_grant_references: tuple[ReferralCodeRecord, ...],
) -> str:
    if freshness == "absent":
        return "none"
    if freshness in {"unavailable", "conflicting", "degraded", "recovering"}:
        return "blocked"
    if settlement_results or checkout_recovery_projections:
        return "high"
    if direct_access_grant_results or referral_grant_references:
        return "normal"
    return "normal"


def _summary_meaning(
    freshness: CommerceOperationalSummaryFreshness,
    settlement_results: tuple[
        CanonicalSettlementResult
        | AppleMembershipSettlementResult
        | AppleCourseSettlementResult,
        ...,
    ],
    checkout_recovery_projections: tuple[
        OnboardingCheckoutResidueClassification,
        ...,
    ],
    storekit_product_matrices: tuple[AppleStoreKitProductMatrixProjection, ...],
) -> str:
    if freshness == "absent":
        return (
            "Commerce has no accepted Operational Summary Envelope available "
            "for TOS consumption."
        )
    if freshness == "conflicting":
        return (
            "Commerce meaning is conflicting and must remain with Commerce "
            "Source Authorities for resolution."
        )
    if freshness == "unavailable":
        return (
            "Commerce has accepted source meaning, but trusted business "
            "sustainability meaning is not currently available."
        )
    if freshness == "recovering":
        return (
            "Commerce has accepted recovery meaning for checkout, settlement, "
            "membership, payment, or access continuity."
        )
    if freshness == "degraded":
        return (
            "Commerce has accepted business-sustainability meaning with "
            "degraded payment, membership, access, or monetization readiness."
        )
    if settlement_results:
        return "Commerce has accepted settlement and access-continuity meaning."
    if checkout_recovery_projections:
        return "Commerce has accepted checkout-recovery meaning."
    if storekit_product_matrices:
        return "Commerce has accepted monetization-readiness meaning."
    return "Commerce has accepted business-sustainability meaning for TOS composition."


def _orientation(
    freshness: CommerceOperationalSummaryFreshness,
    has_input: bool,
) -> tuple[str, ...]:
    if not has_input:
        return (
            "No accepted Commerce envelope is currently available.",
            "Absence is not proof that Commerce has no meaningful business work.",
        )
    orientation = [
        "Commerce meaning is available through accepted Commerce source projections.",
        "Source truth remains with Commerce Source Authorities.",
    ]
    if freshness in {"stale", "degraded", "recovering", "conflicting", "unavailable"}:
        orientation.append(
            "Freshness, degradation, recovery, or conflict must remain visible to TOS."
        )
    return tuple(orientation)


def _settlement_identifier(
    result: CanonicalSettlementResult
    | AppleMembershipSettlementResult
    | AppleCourseSettlementResult,
    fallback: str,
) -> str:
    if isinstance(result, CanonicalSettlementResult):
        return result.idempotency_key or result.request.provider_event_id or fallback
    if isinstance(result, AppleMembershipSettlementResult):
        return result.order_id or result.payment_id or result.membership_id or fallback
    return result.order_id or result.payment_id or result.enrollment_id or fallback


def _projection_references(
    settlement_results: tuple[
        CanonicalSettlementResult
        | AppleMembershipSettlementResult
        | AppleCourseSettlementResult,
        ...,
    ],
    checkout_recovery_projections: tuple[
        OnboardingCheckoutResidueClassification,
        ...,
    ],
    storekit_product_matrices: tuple[AppleStoreKitProductMatrixProjection, ...],
    direct_access_grant_results: tuple[DirectAccessGrantResponse, ...],
    referral_grant_references: tuple[ReferralCodeRecord, ...],
    membership_projections: tuple[Mapping[str, Any], ...],
    payment_projections: tuple[Mapping[str, Any], ...],
    access_effect_projections: tuple[Mapping[str, Any], ...],
    accepted_at: datetime,
) -> tuple[CommerceOperationalSummaryProjectionReference, ...]:
    refs: dict[str, CommerceOperationalSummaryProjectionReference] = {}

    def add(
        *,
        projection_ref: str,
        source_authority: str,
        projection_type: str,
        projection_version: str,
    ) -> None:
        refs[projection_ref] = CommerceOperationalSummaryProjectionReference(
            projection_ref=projection_ref,
            source_authority=source_authority,
            projection_type=projection_type,
            projection_version=projection_version,
            accepted_at=accepted_at,
        )

    for index, result in enumerate(settlement_results):
        identifier = _settlement_identifier(result, fallback=f"index:{index}")
        authority = (
            PROVIDER_NEUTRAL_PAYMENT_SETTLEMENT_AUTHORITY
            if isinstance(result, CanonicalSettlementResult)
            else PROVIDER_NEUTRAL_SETTLEMENT_AUTHORITY
        )
        add(
            projection_ref=f"{authority}:settlement:{identifier}",
            source_authority=authority,
            projection_type="commerce_settlement_result",
            projection_version="commerce_settlement_result_v1",
        )
    for index, classification in enumerate(checkout_recovery_projections):
        add(
            projection_ref=(
                f"{ONBOARDING_CHECKOUT_ATTEMPT_RECOVERY_AUTHORITY}:"
                f"classification:{classification.category}:{index}"
            ),
            source_authority=ONBOARDING_CHECKOUT_ATTEMPT_RECOVERY_AUTHORITY,
            projection_type="checkout_recovery_classification",
            projection_version="checkout_recovery_classification_v1",
        )
    for matrix in storekit_product_matrices:
        add(
            projection_ref=(
                f"{COURSE_MONETIZATION_AUTHORITY}:storekit_matrix:"
                f"{matrix.provider_environment}"
            ),
            source_authority=COURSE_MONETIZATION_AUTHORITY,
            projection_type="storekit_product_matrix",
            projection_version="storekit_product_matrix_v1",
        )
    for result in direct_access_grant_results:
        add(
            projection_ref=f"{DIRECT_ACCESS_GRANT_AUTHORITY}:grant:{result.request_id}",
            source_authority=DIRECT_ACCESS_GRANT_AUTHORITY,
            projection_type="direct_access_grant_result",
            projection_version="direct_access_grant_result_v1",
        )
    for referral in referral_grant_references:
        add(
            projection_ref=f"{REFERRAL_MEMBERSHIP_GRANT_AUTHORITY}:referral:{referral.id}",
            source_authority=REFERRAL_MEMBERSHIP_GRANT_AUTHORITY,
            projection_type="referral_membership_grant",
            projection_version="referral_membership_grant_v1",
        )
    for index, mapping in enumerate(membership_projections):
        identifier = _mapping_identifier(mapping, fallback=f"index:{index}")
        add(
            projection_ref=f"{COMMERCE_MEMBERSHIP_AUTHORITY}:membership:{identifier}",
            source_authority=COMMERCE_MEMBERSHIP_AUTHORITY,
            projection_type="membership_projection",
            projection_version="membership_projection_v1",
        )
    for index, mapping in enumerate(payment_projections):
        identifier = _mapping_identifier(mapping, fallback=f"index:{index}")
        add(
            projection_ref=(
                f"{PROVIDER_NEUTRAL_PAYMENT_SETTLEMENT_AUTHORITY}:payment:"
                f"{identifier}"
            ),
            source_authority=PROVIDER_NEUTRAL_PAYMENT_SETTLEMENT_AUTHORITY,
            projection_type="payment_projection",
            projection_version="payment_projection_v1",
        )
    for index, mapping in enumerate(access_effect_projections):
        identifier = _mapping_identifier(mapping, fallback=f"index:{index}")
        add(
            projection_ref=f"{COURSE_ACCESS_AUTHORITY}:access_effect:{identifier}",
            source_authority=COURSE_ACCESS_AUTHORITY,
            projection_type="access_effect_projection",
            projection_version="access_effect_projection_v1",
        )
    return tuple(refs[key] for key in sorted(refs))


def _source_references(
    settlement_results: tuple[
        CanonicalSettlementResult
        | AppleMembershipSettlementResult
        | AppleCourseSettlementResult,
        ...,
    ],
    checkout_recovery_projections: tuple[
        OnboardingCheckoutResidueClassification,
        ...,
    ],
    storekit_product_matrices: tuple[AppleStoreKitProductMatrixProjection, ...],
    direct_access_grant_results: tuple[DirectAccessGrantResponse, ...],
    referral_grant_references: tuple[ReferralCodeRecord, ...],
    membership_projections: tuple[Mapping[str, Any], ...],
    payment_projections: tuple[Mapping[str, Any], ...],
    access_effect_projections: tuple[Mapping[str, Any], ...],
) -> tuple[CommerceOperationalSummarySourceReference, ...]:
    refs: dict[tuple[str, str, str], CommerceOperationalSummarySourceReference] = {}

    def add(authority: str, reference_type: str, reference_id: object | None) -> None:
        if reference_id is None:
            return
        reference_id_value = str(reference_id).strip()
        if not reference_id_value:
            return
        key = (authority, reference_type, reference_id_value)
        refs[key] = CommerceOperationalSummarySourceReference(
            source_authority=authority,
            source_reference_type=reference_type,
            source_reference_id=reference_id_value,
        )

    for result in settlement_results:
        if isinstance(result, CanonicalSettlementResult):
            add(
                PROVIDER_NEUTRAL_PAYMENT_SETTLEMENT_AUTHORITY,
                "settlement_event",
                result.idempotency_key,
            )
            add(
                PROVIDER_NEUTRAL_PAYMENT_SETTLEMENT_AUTHORITY,
                "order",
                result.payment.order_id if result.payment else result.request.order_id,
            )
            if result.course_entitlement is not None:
                add(
                    COURSE_ACCESS_AUTHORITY,
                    "course_access",
                    result.course_entitlement.enrollment_id
                    or result.course_entitlement.course_id,
                )
            if result.membership_entitlement is not None:
                add(
                    COMMERCE_MEMBERSHIP_AUTHORITY,
                    "membership",
                    result.membership_entitlement.membership_id,
                )
        elif isinstance(result, AppleMembershipSettlementResult):
            add(PROVIDER_NEUTRAL_SETTLEMENT_AUTHORITY, "order", result.order_id)
            add(PROVIDER_NEUTRAL_SETTLEMENT_AUTHORITY, "payment", result.payment_id)
            add(COMMERCE_MEMBERSHIP_AUTHORITY, "membership", result.membership_id)
        else:
            add(PROVIDER_NEUTRAL_SETTLEMENT_AUTHORITY, "order", result.order_id)
            add(PROVIDER_NEUTRAL_SETTLEMENT_AUTHORITY, "payment", result.payment_id)
            add(COURSE_ACCESS_AUTHORITY, "course", result.course_id)
            add(COURSE_ACCESS_AUTHORITY, "course_access", result.enrollment_id)

    for index, classification in enumerate(checkout_recovery_projections):
        add(
            ONBOARDING_CHECKOUT_ATTEMPT_RECOVERY_AUTHORITY,
            "checkout_recovery_classification",
            f"{classification.category}:{index}",
        )

    for matrix in storekit_product_matrices:
        add(
            COURSE_MONETIZATION_AUTHORITY,
            "storekit_product_matrix",
            matrix.provider_environment,
        )

    for result in direct_access_grant_results:
        add(DIRECT_ACCESS_GRANT_AUTHORITY, "direct_access_grant", result.request_id)
        add(DIRECT_ACCESS_GRANT_AUTHORITY, "audit_event", result.audit_event_id)
        add(DIRECT_ACCESS_GRANT_AUTHORITY, "target_user", result.target_user_id)
        if result.membership_result.membership_id is not None:
            add(
                COMMERCE_MEMBERSHIP_AUTHORITY,
                "membership",
                result.membership_result.membership_id,
            )
        for enrollment in result.created_enrollments:
            add(COURSE_ACCESS_AUTHORITY, "course_access", enrollment.enrollment_id)
        for enrollment in result.existing_enrollments:
            add(COURSE_ACCESS_AUTHORITY, "course_access", enrollment.enrollment_id)

    for referral in referral_grant_references:
        add(REFERRAL_MEMBERSHIP_GRANT_AUTHORITY, "referral_grant", referral.id)
        add(REFERRAL_MEMBERSHIP_GRANT_AUTHORITY, "teacher", referral.teacher_id)
        add(
            REFERRAL_MEMBERSHIP_GRANT_AUTHORITY,
            "redeemed_by_user",
            referral.redeemed_by_user_id,
        )

    for membership in membership_projections:
        add(
            COMMERCE_MEMBERSHIP_AUTHORITY,
            "membership",
            _mapping_text(membership, "membership_id", "projection_id"),
        )
    for payment in payment_projections:
        add(
            PROVIDER_NEUTRAL_PAYMENT_SETTLEMENT_AUTHORITY,
            "payment",
            _mapping_text(payment, "payment_id", "order_id", "projection_id"),
        )
    for access in access_effect_projections:
        add(
            COURSE_ACCESS_AUTHORITY,
            "course_access",
            _mapping_text(access, "enrollment_id", "course_id", "projection_id"),
        )

    return tuple(refs[key] for key in sorted(refs))


def _business_reference_ids(
    source_references: tuple[CommerceOperationalSummarySourceReference, ...],
) -> tuple[str, ...]:
    return _dedupe_strings(reference.source_reference_id for reference in source_references)


def _meaning(
    freshness: CommerceOperationalSummaryFreshness,
    source_references: tuple[CommerceOperationalSummarySourceReference, ...],
    settlement_results: tuple[
        CanonicalSettlementResult
        | AppleMembershipSettlementResult
        | AppleCourseSettlementResult,
        ...,
    ],
    checkout_recovery_projections: tuple[
        OnboardingCheckoutResidueClassification,
        ...,
    ],
    storekit_product_matrices: tuple[AppleStoreKitProductMatrixProjection, ...],
    direct_access_grant_results: tuple[DirectAccessGrantResponse, ...],
    referral_grant_references: tuple[ReferralCodeRecord, ...],
    membership_projections: tuple[Mapping[str, Any], ...],
    payment_projections: tuple[Mapping[str, Any], ...],
    access_effect_projections: tuple[Mapping[str, Any], ...],
) -> tuple[CommerceOperationalSummaryMeaning, ...]:
    source_ids = _business_reference_ids(source_references)
    if not source_ids:
        return ()

    items: list[CommerceOperationalSummaryMeaning] = [
        CommerceOperationalSummaryMeaning(
            meaning_id="business_health",
            kind="business_health",
            source_authority=COMMERCE_MEMBERSHIP_AUTHORITY,
            teacher_meaning=(
                "Commerce has accepted business-sustainability orientation."
            ),
            reason="Accepted Commerce source projections are available.",
            source_reference_ids=source_ids,
        ),
    ]

    if membership_projections or any(
        isinstance(result, AppleMembershipSettlementResult)
        or (
            isinstance(result, CanonicalSettlementResult)
            and result.membership_entitlement is not None
        )
        for result in settlement_results
    ):
        items.append(
            CommerceOperationalSummaryMeaning(
                meaning_id="membership_health",
                kind="membership_health",
                source_authority=COMMERCE_MEMBERSHIP_AUTHORITY,
                teacher_meaning="Commerce has accepted membership-health meaning.",
                reason="Membership authority contributed accepted Commerce meaning.",
                source_reference_ids=source_ids,
            )
        )

    if payment_projections or settlement_results:
        items.append(
            CommerceOperationalSummaryMeaning(
                meaning_id="payment_health",
                kind="payment_health",
                source_authority=PROVIDER_NEUTRAL_PAYMENT_SETTLEMENT_AUTHORITY,
                teacher_meaning="Commerce has accepted payment-health meaning.",
                reason="Provider-neutral payment settlement meaning is accepted.",
                source_reference_ids=source_ids,
            )
        )

    if settlement_results:
        items.append(
            CommerceOperationalSummaryMeaning(
                meaning_id="settlement",
                kind="settlement",
                source_authority=PROVIDER_NEUTRAL_SETTLEMENT_AUTHORITY,
                teacher_meaning="Commerce has accepted settlement meaning.",
                reason="Settlement results are accepted without provider truth moving.",
                source_reference_ids=source_ids,
            )
        )

    if access_effect_projections or direct_access_grant_results or any(
        isinstance(result, AppleCourseSettlementResult)
        or (
            isinstance(result, CanonicalSettlementResult)
            and result.course_entitlement is not None
        )
        for result in settlement_results
    ):
        items.append(
            CommerceOperationalSummaryMeaning(
                meaning_id="access_continuity",
                kind="access_continuity",
                source_authority=COURSE_ACCESS_AUTHORITY,
                teacher_meaning="Commerce has accepted access-continuity meaning.",
                reason="Commerce accepted course-access or grant effect context.",
                source_reference_ids=source_ids,
            )
        )

    if checkout_recovery_projections:
        items.append(
            CommerceOperationalSummaryMeaning(
                meaning_id="checkout_recovery",
                kind="checkout_recovery",
                source_authority=ONBOARDING_CHECKOUT_ATTEMPT_RECOVERY_AUTHORITY,
                teacher_meaning="Commerce has accepted checkout-recovery meaning.",
                reason="Checkout recovery classification is accepted as Commerce input.",
                source_reference_ids=source_ids,
            )
        )

    if direct_access_grant_results:
        items.append(
            CommerceOperationalSummaryMeaning(
                meaning_id="grant_effect",
                kind="grant_effect",
                source_authority=DIRECT_ACCESS_GRANT_AUTHORITY,
                teacher_meaning="Commerce has accepted direct-grant effect meaning.",
                reason="Direct access grant results are accepted as Commerce input.",
                source_reference_ids=source_ids,
            )
        )

    if referral_grant_references:
        items.append(
            CommerceOperationalSummaryMeaning(
                meaning_id="referral_grant",
                kind="referral_grant",
                source_authority=REFERRAL_MEMBERSHIP_GRANT_AUTHORITY,
                teacher_meaning="Commerce has accepted referral-grant meaning.",
                reason="Referral membership grant references are accepted.",
                source_reference_ids=source_ids,
            )
        )

    if storekit_product_matrices:
        items.append(
            CommerceOperationalSummaryMeaning(
                meaning_id="monetization_readiness",
                kind="monetization_readiness",
                source_authority=COURSE_MONETIZATION_AUTHORITY,
                teacher_meaning="Commerce has accepted monetization-readiness meaning.",
                reason="StoreKit product matrix readiness is accepted without provider data.",
                source_reference_ids=source_ids,
            )
        )

    if freshness in {"degraded", "recovering", "conflicting", "unavailable"}:
        items.append(
            CommerceOperationalSummaryMeaning(
                meaning_id="safe_wait",
                kind="safe_wait",
                source_authority=COMMERCE_MEMBERSHIP_AUTHORITY,
                teacher_meaning=(
                    "Some Commerce meaning must stay quiet until source "
                    "freshness, recovery, or conflict is trustworthy."
                ),
                reason="Commerce envelope freshness is not fully fresh.",
                source_reference_ids=source_ids,
            )
        )

    return tuple(items)


def _delegated_action_references(
    freshness: CommerceOperationalSummaryFreshness,
    settlement_results: tuple[
        CanonicalSettlementResult
        | AppleMembershipSettlementResult
        | AppleCourseSettlementResult,
        ...,
    ],
    checkout_recovery_projections: tuple[
        OnboardingCheckoutResidueClassification,
        ...,
    ],
    storekit_product_matrices: tuple[AppleStoreKitProductMatrixProjection, ...],
    direct_access_grant_results: tuple[DirectAccessGrantResponse, ...],
    referral_grant_references: tuple[ReferralCodeRecord, ...],
) -> tuple[CommerceOperationalSummaryDelegatedActionReference, ...]:
    refs: dict[str, CommerceOperationalSummaryDelegatedActionReference] = {}

    def add(
        *,
        action_ref: str,
        target: str,
        teacher_intent: str,
        availability: CommerceDelegatedActionAvailability,
        reason: str,
        source_reference_id: str | None,
    ) -> None:
        if source_reference_id is None:
            return
        refs[action_ref] = CommerceOperationalSummaryDelegatedActionReference(
            action_ref=action_ref,
            target_source_authority=target,
            teacher_intent=teacher_intent,
            availability=availability,
            reason=reason,
            source_reference_ids=(source_reference_id,),
        )

    for index, result in enumerate(settlement_results):
        identifier = _settlement_identifier(result, fallback=f"index:{index}")
        status = _settlement_status(result)
        if _contains_token(status, _RECOVERING_TOKENS):
            add(
                action_ref=f"commerce:recover_settlement:{identifier}",
                target=PROVIDER_NEUTRAL_SETTLEMENT_AUTHORITY,
                teacher_intent="preserve_settlement_recovery_intent",
                availability="recovering",
                reason="Settlement recovery remains source-owned.",
                source_reference_id=identifier,
            )
        if _settlement_is_degraded(result) or _contains_token(status, _FAILED_TOKENS):
            add(
                action_ref=f"commerce:review_settlement:{identifier}",
                target=PROVIDER_NEUTRAL_SETTLEMENT_AUTHORITY,
                teacher_intent="preserve_settlement_review_intent",
                availability="blocked",
                reason="Settlement review remains delegated to settlement authority.",
                source_reference_id=identifier,
            )

    for index, classification in enumerate(checkout_recovery_projections):
        identifier = f"{classification.category}:{index}"
        if classification.category != "no_residue" or freshness == "recovering":
            add(
                action_ref=f"commerce:recover_checkout:{identifier}",
                target=ONBOARDING_CHECKOUT_ATTEMPT_RECOVERY_AUTHORITY,
                teacher_intent="preserve_checkout_recovery_intent",
                availability=(
                    "recovering"
                    if classification.category in _RECOVERY_CATEGORIES
                    else "blocked"
                ),
                reason="Checkout recovery remains source-owned by recovery authority.",
                source_reference_id=identifier,
            )

    for matrix in storekit_product_matrices:
        if _matrix_is_degraded(matrix):
            add(
                action_ref=(
                    "commerce:recover_monetization:"
                    f"{matrix.provider_environment}"
                ),
                target=COURSE_MONETIZATION_AUTHORITY,
                teacher_intent="preserve_monetization_mapping_recovery_intent",
                availability="blocked",
                reason="Product mapping recovery remains with monetization authority.",
                source_reference_id=matrix.provider_environment,
            )

    for result in direct_access_grant_results:
        add(
            action_ref=f"commerce:direct_grant:{result.request_id}",
            target=DIRECT_ACCESS_GRANT_AUTHORITY,
            teacher_intent="preserve_direct_access_grant_context",
            availability="available",
            reason="Direct access grant follow-through remains source-owned.",
            source_reference_id=str(result.request_id),
        )

    for referral in referral_grant_references:
        add(
            action_ref=f"commerce:referral_grant:{referral.id}",
            target=REFERRAL_MEMBERSHIP_GRANT_AUTHORITY,
            teacher_intent="preserve_referral_membership_context",
            availability="available" if referral.active else "blocked",
            reason="Referral membership grant context remains source-owned.",
            source_reference_id=str(referral.id),
        )

    return tuple(refs[key] for key in sorted(refs))


def _trust_limits(
    freshness: CommerceOperationalSummaryFreshness,
    has_input: bool,
) -> tuple[str, ...]:
    if not has_input:
        return (
            "Commerce Summary absence is not proof that Commerce source work is absent.",
            "TOS must not replace the absent envelope by reading raw Commerce projections.",
        )
    limits = [
        "Envelope meaning is limited to accepted Commerce source meaning.",
        "The envelope does not expose raw orders, payments, memberships, or enrollments.",
        "The envelope does not expose provider payloads, checkout sessions, or frontend state.",
        "TOS must not use this envelope to infer Primary Teacher Outcome or Teacher Capability.",
    ]
    if freshness in {"stale", "degraded", "unavailable", "conflicting", "recovering"}:
        limits.append(
            "TOS must preserve the envelope freshness and degradation state during composition."
        )
    return tuple(limits)


def produce_commerce_operational_summary_envelope(
    *,
    settlement_results: Sequence[
        CanonicalSettlementResult
        | AppleMembershipSettlementResult
        | AppleCourseSettlementResult
    ]
    | None = None,
    checkout_recovery_projections: Sequence[
        OnboardingCheckoutResidueClassification
    ]
    | None = None,
    storekit_product_matrices: Sequence[AppleStoreKitProductMatrixProjection]
    | None = None,
    direct_access_grant_results: Sequence[DirectAccessGrantResponse] | None = None,
    referral_grant_references: Sequence[ReferralCodeRecord] | None = None,
    membership_projections: Sequence[Mapping[str, Any]] | None = None,
    payment_projections: Sequence[Mapping[str, Any]] | None = None,
    access_effect_projections: Sequence[Mapping[str, Any]] | None = None,
    produced_at: datetime | None = None,
) -> CommerceOperationalSummaryEnvelope:
    accepted_settlements = _settlement_results(settlement_results)
    accepted_checkout_recovery = _checkout_recovery_projections(
        checkout_recovery_projections
    )
    accepted_storekit_matrices = _storekit_product_matrices(storekit_product_matrices)
    accepted_direct_grants = _direct_access_grant_results(direct_access_grant_results)
    accepted_referral_grants = _referral_grant_references(referral_grant_references)
    accepted_memberships = _ensure_mapping_sequence(
        "membership projection",
        membership_projections,
    )
    accepted_payments = _ensure_mapping_sequence(
        "payment projection",
        payment_projections,
    )
    accepted_access_effects = _ensure_mapping_sequence(
        "access effect projection",
        access_effect_projections,
    )
    accepted_at = _produced_at(produced_at)
    freshness = _freshness_for(
        accepted_settlements,
        accepted_checkout_recovery,
        accepted_storekit_matrices,
        accepted_direct_grants,
        accepted_referral_grants,
        accepted_memberships,
        accepted_payments,
        accepted_access_effects,
    )
    has_input = _has_any_input(
        accepted_settlements,
        accepted_checkout_recovery,
        accepted_storekit_matrices,
        accepted_direct_grants,
        accepted_referral_grants,
        accepted_memberships,
        accepted_payments,
        accepted_access_effects,
    )
    source_references = _source_references(
        accepted_settlements,
        accepted_checkout_recovery,
        accepted_storekit_matrices,
        accepted_direct_grants,
        accepted_referral_grants,
        accepted_memberships,
        accepted_payments,
        accepted_access_effects,
    )
    projection_references = _projection_references(
        accepted_settlements,
        accepted_checkout_recovery,
        accepted_storekit_matrices,
        accepted_direct_grants,
        accepted_referral_grants,
        accepted_memberships,
        accepted_payments,
        accepted_access_effects,
        accepted_at,
    )
    delegated_actions = _delegated_action_references(
        freshness,
        accepted_settlements,
        accepted_checkout_recovery,
        accepted_storekit_matrices,
        accepted_direct_grants,
        accepted_referral_grants,
    )
    source_authorities = _dedupe_strings(
        (
            *(reference.source_authority for reference in source_references),
            *(reference.source_authority for reference in projection_references),
            *(action.target_source_authority for action in delegated_actions),
        )
    )
    return CommerceOperationalSummaryEnvelope(
        freshness=freshness,
        availability=_availability_for(freshness),
        lifecycle=_lifecycle_for(freshness),
        accepted_teacher_relevance=_relevance_for(
            freshness,
            accepted_settlements,
            accepted_checkout_recovery,
            accepted_direct_grants,
            accepted_referral_grants,
        ),
        summary_meaning=_summary_meaning(
            freshness,
            accepted_settlements,
            accepted_checkout_recovery,
            accepted_storekit_matrices,
        ),
        accepted_teacher_orientation=_orientation(freshness, has_input),
        source_authorities=source_authorities,
        source_references=source_references,
        source_projection_references=projection_references,
        meaning=_meaning(
            freshness,
            source_references,
            accepted_settlements,
            accepted_checkout_recovery,
            accepted_storekit_matrices,
            accepted_direct_grants,
            accepted_referral_grants,
            accepted_memberships,
            accepted_payments,
            accepted_access_effects,
        ),
        delegated_action_references=delegated_actions,
        trust_limits=_trust_limits(freshness, has_input),
        produced_at=accepted_at,
    )


def read_commerce_operational_summary_capabilities() -> dict[str, object]:
    return {
        "authority_phase": AUTHORITY_PHASE,
        "authority_owner": AUTHORITY_OWNER,
        "operational_space": "commerce",
        "canonical_operational_summary_envelope": True,
        "source_authorities_own_truth": True,
        "commerce_authority_owns_envelope": True,
        "tos_owns_summary_composition_only": True,
        "consumes_accepted_commerce_projections": True,
        "raw_projection_exposure": False,
        "raw_database_rows": False,
        "route_payload_exposure": False,
        "provider_payload_exposure": False,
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
    "produce_commerce_operational_summary_envelope",
    "read_commerce_operational_summary_capabilities",
]
