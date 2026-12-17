from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal


ResidueCategory = Literal[
    "no_residue",
    "pending_order_without_session",
    "pending_open_checkout",
    "pending_expired_checkout",
    "duplicate_pending_orders",
    "completed_provider_unsettled_local",
    "paid_or_refunded_retention_required",
    "customer_mapping_only",
    "owner_or_customer_mismatch",
    "provider_unavailable",
    "operator_review_required",
]

CLASSIFICATION_CATEGORIES: tuple[str, ...] = (
    "no_residue",
    "pending_order_without_session",
    "pending_open_checkout",
    "pending_expired_checkout",
    "duplicate_pending_orders",
    "completed_provider_unsettled_local",
    "paid_or_refunded_retention_required",
    "customer_mapping_only",
    "owner_or_customer_mismatch",
    "provider_unavailable",
    "operator_review_required",
)

PAID_OR_RETENTION_ORDER_STATUSES = frozenset(
    {"paid", "refunded", "disputed", "chargeback", "chargeback_open"}
)
PAID_OR_RETENTION_PAYMENT_STATUSES = frozenset(
    {"paid", "refunded", "disputed", "chargeback", "chargeback_open"}
)
ACTIVE_OR_BILLING_RISK_MEMBERSHIP_STATUSES = frozenset(
    {"active", "past_due", "canceled"}
)
PENDING_ORDER_STATUSES = frozenset({"pending", "requires_action", "processing"})
OPEN_ATTEMPT_STATES = frozenset({"open"})
EXPIRED_ATTEMPT_STATES = frozenset({"expired", "canceled", "superseded"})
OPERATOR_REVIEW_ATTEMPT_STATES = frozenset(
    {"operator_review", "creation_unknown", "creating"}
)
SETTLEMENT_PENDING_ATTEMPT_STATES = frozenset({"settlement_pending"})


@dataclass(frozen=True)
class OnboardingCheckoutResidueClassification:
    category: ResidueCategory
    stop_reasons: tuple[str, ...]
    can_backfill_checkout_attempt: bool
    backfill_reason: str
    evidence_counts: Mapping[str, int]
    evidence: Mapping[str, Any]
    future_mutation_plan: tuple[str, ...]
    read_only: bool = True

    def to_safe_payload(self) -> dict[str, Any]:
        return {
            "category": self.category,
            "stop_reasons": list(self.stop_reasons),
            "can_backfill_checkout_attempt": self.can_backfill_checkout_attempt,
            "backfill_reason": self.backfill_reason,
            "evidence_counts": dict(self.evidence_counts),
            "evidence": dict(self.evidence),
            "future_mutation_plan": list(self.future_mutation_plan),
            "read_only": self.read_only,
        }


def classify_onboarding_checkout_residue(
    snapshot: Mapping[str, Any],
    *,
    expected_uid: str,
    expected_email: str,
) -> OnboardingCheckoutResidueClassification:
    uid = _normalized_id(expected_uid)
    email = _normalize_email(expected_email)
    auth_user = _mapping_or_none(snapshot.get("auth_user"))
    auth_subject = _mapping_or_none(snapshot.get("auth_subject"))
    profile = _mapping_or_none(snapshot.get("profile"))
    memberships = _list(snapshot.get("memberships"))
    orders = _list(snapshot.get("orders"))
    payments = _list(snapshot.get("payments"))
    billing_logs = _list(snapshot.get("billing_logs"))
    stripe_customers = _list(snapshot.get("stripe_customers"))
    attempts = _list(snapshot.get("checkout_attempts"))
    media = _mapping_or_empty(snapshot.get("media"))
    provider_available = snapshot.get("provider_available") is not False

    evidence_counts = _evidence_counts(
        memberships=memberships,
        orders=orders,
        payments=payments,
        billing_logs=billing_logs,
        stripe_customers=stripe_customers,
        attempts=attempts,
        media=media,
    )
    evidence = _evidence_summary(
        auth_user=auth_user,
        auth_subject=auth_subject,
        profile=profile,
        memberships=memberships,
        orders=orders,
        payments=payments,
        stripe_customers=stripe_customers,
        attempts=attempts,
        media=media,
    )

    identity_stops = _identity_stop_reasons(
        uid=uid,
        email=email,
        auth_user=auth_user,
        auth_subject=auth_subject,
    )
    if identity_stops:
        return _result(
            "owner_or_customer_mismatch"
            if any(reason.startswith("uid_email_mismatch") for reason in identity_stops)
            else "operator_review_required",
            stop_reasons=identity_stops,
            evidence_counts=evidence_counts,
            evidence=evidence,
            backfill_reason="identity_not_confirmed",
        )

    ownership_stops = _ownership_stop_reasons(
        uid=uid,
        orders=orders,
        payments=payments,
        stripe_customers=stripe_customers,
        attempts=attempts,
    )
    if ownership_stops:
        return _result(
            "owner_or_customer_mismatch",
            stop_reasons=ownership_stops,
            evidence_counts=evidence_counts,
            evidence=evidence,
            backfill_reason="owner_or_customer_mismatch",
        )

    retention_stops = _retention_stop_reasons(
        memberships=memberships,
        orders=orders,
        payments=payments,
    )
    if retention_stops:
        return _result(
            "paid_or_refunded_retention_required",
            stop_reasons=retention_stops,
            evidence_counts=evidence_counts,
            evidence=evidence,
            backfill_reason="retention_required",
        )

    operator_review_stops = _operator_review_stop_reasons(attempts)
    if operator_review_stops:
        return _result(
            "operator_review_required",
            stop_reasons=operator_review_stops,
            evidence_counts=evidence_counts,
            evidence=evidence,
            backfill_reason="operator_review_required",
        )

    if not provider_available and _provider_refs_present(orders, attempts):
        return _result(
            "provider_unavailable",
            stop_reasons=("provider_unavailable",),
            evidence_counts=evidence_counts,
            evidence=evidence,
            backfill_reason="provider_unavailable",
        )

    pending_subscription_orders = [
        order
        for order in orders
        if _normalized_text(order.get("order_type")) == "subscription"
        and _normalized_text(order.get("status")) in PENDING_ORDER_STATUSES
    ]
    pending_orders_with_session = [
        order
        for order in pending_subscription_orders
        if _non_empty(order.get("stripe_checkout_id"))
    ]

    if attempts and any(
        _normalized_text(attempt.get("state")) in SETTLEMENT_PENDING_ATTEMPT_STATES
        for attempt in attempts
    ):
        return _result(
            "completed_provider_unsettled_local",
            stop_reasons=("settlement_pending_checkout_attempt",),
            evidence_counts=evidence_counts,
            evidence=evidence,
            backfill_reason="settlement_pending",
        )

    if any(_non_empty(order.get("stripe_subscription_id")) for order in orders):
        return _result(
            "completed_provider_unsettled_local",
            stop_reasons=("provider_subscription_reference_without_local_settlement",),
            evidence_counts=evidence_counts,
            evidence=evidence,
            backfill_reason="provider_subscription_reference_present",
        )

    if len(pending_subscription_orders) > 1:
        return _result(
            "duplicate_pending_orders",
            stop_reasons=("duplicate_pending_subscription_orders",),
            evidence_counts=evidence_counts,
            evidence=evidence,
            backfill_reason="duplicate_pending_orders_require_operator_classification",
        )

    if attempts and any(
        _normalized_text(attempt.get("state")) in EXPIRED_ATTEMPT_STATES
        for attempt in attempts
    ):
        return _result(
            "pending_expired_checkout",
            stop_reasons=(),
            evidence_counts=evidence_counts,
            evidence=evidence,
            backfill_reason="expired_or_canceled_attempt_already_classified",
        )

    if attempts and any(
        _normalized_text(attempt.get("state")) in OPEN_ATTEMPT_STATES
        for attempt in attempts
    ):
        return _result(
            "pending_open_checkout",
            stop_reasons=(),
            evidence_counts=evidence_counts,
            evidence=evidence,
            backfill_reason="checkout_attempt_already_exists",
        )

    if len(pending_orders_with_session) == 1:
        order_id = _normalized_id(pending_orders_with_session[0].get("id"))
        return _result(
            "pending_open_checkout",
            stop_reasons=(),
            evidence_counts=evidence_counts,
            evidence=evidence,
            can_backfill=True,
            backfill_reason="single_pending_order_with_local_checkout_session",
            future_mutation_plan=(
                "phase5b_verify_provider_session_is_open_or_expired",
                f"phase5b_create_checkout_attempt_for_order:{order_id}",
                "phase5b_verify_no_payment_or_membership_side_effects",
            ),
        )

    if len(pending_subscription_orders) == 1:
        return _result(
            "pending_order_without_session",
            stop_reasons=(),
            evidence_counts=evidence_counts,
            evidence=evidence,
            backfill_reason="pending_order_has_no_local_checkout_session",
        )

    if evidence_counts["stripe_customer_count"] > 0 and not _commerce_residue_present(
        evidence_counts
    ):
        return _result(
            "customer_mapping_only",
            stop_reasons=(),
            evidence_counts=evidence_counts,
            evidence=evidence,
            backfill_reason="no_pending_order_to_backfill",
        )

    if not _any_residue_present(evidence_counts):
        return _result(
            "no_residue",
            stop_reasons=(),
            evidence_counts=evidence_counts,
            evidence=evidence,
            backfill_reason="no_residue",
        )

    return _result(
        "operator_review_required",
        stop_reasons=("unclassified_residue_shape",),
        evidence_counts=evidence_counts,
        evidence=evidence,
        backfill_reason="unclassified_residue_shape",
    )


def _result(
    category: ResidueCategory,
    *,
    stop_reasons: Sequence[str],
    evidence_counts: Mapping[str, int],
    evidence: Mapping[str, Any],
    backfill_reason: str,
    can_backfill: bool = False,
    future_mutation_plan: Sequence[str] = (),
) -> OnboardingCheckoutResidueClassification:
    plan = tuple(future_mutation_plan)
    if not plan:
        plan = (
            "phase5a_read_only_classification_only",
            "phase5b_required_before_any_backfill_mutation",
        )
    return OnboardingCheckoutResidueClassification(
        category=category,
        stop_reasons=tuple(stop_reasons),
        can_backfill_checkout_attempt=can_backfill,
        backfill_reason=backfill_reason,
        evidence_counts=evidence_counts,
        evidence=evidence,
        future_mutation_plan=plan,
    )


def _identity_stop_reasons(
    *,
    uid: str,
    email: str,
    auth_user: Mapping[str, Any] | None,
    auth_subject: Mapping[str, Any] | None,
) -> tuple[str, ...]:
    reasons: list[str] = []
    if auth_user is None:
        reasons.append("identity_missing:auth_user")
    else:
        if _normalized_id(auth_user.get("id")) != uid:
            reasons.append("uid_mismatch:auth_user")
        if _normalize_email(auth_user.get("email")) != email:
            reasons.append("uid_email_mismatch:auth_user")

    if auth_subject is None:
        reasons.append("identity_missing:auth_subject")
    else:
        if _normalized_id(auth_subject.get("user_id")) != uid:
            reasons.append("uid_mismatch:auth_subject")
        if _normalize_email(auth_subject.get("email")) != email:
            reasons.append("uid_email_mismatch:auth_subject")
        deletion_state = _normalized_text(auth_subject.get("deletion_state"))
        if deletion_state and deletion_state != "active":
            reasons.append(f"auth_subject_deletion_state:{deletion_state}")
    return tuple(reasons)


def _ownership_stop_reasons(
    *,
    uid: str,
    orders: Sequence[Mapping[str, Any]],
    payments: Sequence[Mapping[str, Any]],
    stripe_customers: Sequence[Mapping[str, Any]],
    attempts: Sequence[Mapping[str, Any]],
) -> tuple[str, ...]:
    reasons: list[str] = []
    for row_name, rows, user_key in (
        ("orders", orders, "user_id"),
        ("payments", payments, "order_user_id"),
        ("stripe_customers", stripe_customers, "user_id"),
        ("checkout_attempts", attempts, "user_id"),
    ):
        for row in rows:
            row_user_id = _normalized_id(row.get(user_key))
            if row_user_id and row_user_id != uid:
                reasons.append(f"owner_mismatch:{row_name}")
                break

    mapping_customers = {
        _normalized_text(row.get("customer_id"))
        for row in stripe_customers
        if _non_empty(row.get("customer_id"))
    }
    order_customers = {
        _normalized_text(row.get("stripe_customer_id"))
        for row in orders
        if _non_empty(row.get("stripe_customer_id"))
    }
    attempt_customers = {
        _normalized_text(row.get("stripe_customer_id"))
        for row in attempts
        if _non_empty(row.get("stripe_customer_id"))
    }
    known_customers = mapping_customers | order_customers | attempt_customers
    if len(known_customers) > 1:
        reasons.append("customer_mismatch:multiple_customer_ids")
    if mapping_customers and (order_customers - mapping_customers):
        reasons.append("customer_mismatch:order_vs_mapping")
    if mapping_customers and (attempt_customers - mapping_customers):
        reasons.append("customer_mismatch:attempt_vs_mapping")
    return tuple(dict.fromkeys(reasons))


def _retention_stop_reasons(
    *,
    memberships: Sequence[Mapping[str, Any]],
    orders: Sequence[Mapping[str, Any]],
    payments: Sequence[Mapping[str, Any]],
) -> tuple[str, ...]:
    reasons: list[str] = []
    if any(
        _normalized_text(row.get("status"))
        in ACTIVE_OR_BILLING_RISK_MEMBERSHIP_STATUSES
        for row in memberships
    ):
        reasons.append("membership_retention_required")
    if any(
        _non_empty(row.get("provider_subscription_id"))
        or _non_empty(row.get("stripe_subscription_id"))
        for row in memberships
    ):
        reasons.append("membership_provider_subscription_reference_present")
    if any(
        _normalized_text(row.get("status")) in PAID_OR_RETENTION_ORDER_STATUSES
        for row in orders
    ):
        reasons.append("paid_refunded_or_disputed_order_present")
    if any(
        _normalized_text(row.get("status")) in PAID_OR_RETENTION_PAYMENT_STATUSES
        for row in payments
    ):
        reasons.append("paid_refunded_or_disputed_payment_present")
    return tuple(dict.fromkeys(reasons))


def _operator_review_stop_reasons(
    attempts: Sequence[Mapping[str, Any]],
) -> tuple[str, ...]:
    reasons = [
        f"checkout_attempt_state:{_normalized_text(attempt.get('state'))}"
        for attempt in attempts
        if _normalized_text(attempt.get("state")) in OPERATOR_REVIEW_ATTEMPT_STATES
    ]
    return tuple(dict.fromkeys(reasons))


def _provider_refs_present(
    orders: Sequence[Mapping[str, Any]],
    attempts: Sequence[Mapping[str, Any]],
) -> bool:
    return any(
        _non_empty(row.get("stripe_checkout_id"))
        or _non_empty(row.get("stripe_payment_intent"))
        or _non_empty(row.get("stripe_subscription_id"))
        for row in orders
    ) or any(
        _non_empty(row.get("stripe_checkout_id"))
        or _non_empty(row.get("stripe_customer_id"))
        for row in attempts
    )


def _commerce_residue_present(evidence_counts: Mapping[str, int]) -> bool:
    return any(
        evidence_counts[key] > 0
        for key in (
            "order_count",
            "payment_count",
            "billing_log_count",
            "checkout_attempt_count",
        )
    )


def _any_residue_present(evidence_counts: Mapping[str, int]) -> bool:
    return any(value > 0 for value in evidence_counts.values())


def _evidence_counts(
    *,
    memberships: Sequence[Mapping[str, Any]],
    orders: Sequence[Mapping[str, Any]],
    payments: Sequence[Mapping[str, Any]],
    billing_logs: Sequence[Mapping[str, Any]],
    stripe_customers: Sequence[Mapping[str, Any]],
    attempts: Sequence[Mapping[str, Any]],
    media: Mapping[str, Any],
) -> dict[str, int]:
    pending_subscription_orders = [
        order
        for order in orders
        if _normalized_text(order.get("order_type")) == "subscription"
        and _normalized_text(order.get("status")) in PENDING_ORDER_STATUSES
    ]
    return {
        "membership_count": len(memberships),
        "order_count": len(orders),
        "pending_subscription_order_count": len(pending_subscription_orders),
        "pending_order_with_session_count": sum(
            1
            for order in pending_subscription_orders
            if order.get("stripe_checkout_id")
        ),
        "payment_count": len(payments),
        "billing_log_count": len(billing_logs),
        "stripe_customer_count": len(stripe_customers),
        "checkout_attempt_count": len(attempts),
        "profile_media_placement_count": _int(
            media.get("profile_media_placement_count")
        ),
        "media_upload_session_count": _int(media.get("media_upload_session_count")),
        "course_enrollment_count": _int(media.get("course_enrollment_count")),
    }


def _evidence_summary(
    *,
    auth_user: Mapping[str, Any] | None,
    auth_subject: Mapping[str, Any] | None,
    profile: Mapping[str, Any] | None,
    memberships: Sequence[Mapping[str, Any]],
    orders: Sequence[Mapping[str, Any]],
    payments: Sequence[Mapping[str, Any]],
    stripe_customers: Sequence[Mapping[str, Any]],
    attempts: Sequence[Mapping[str, Any]],
    media: Mapping[str, Any],
) -> dict[str, Any]:
    return {
        "auth_user_exists": auth_user is not None,
        "auth_subject_exists": auth_subject is not None,
        "profile_exists": profile is not None,
        "onboarding_state": (auth_subject or {}).get("onboarding_state"),
        "deletion_state": (auth_subject or {}).get("deletion_state"),
        "membership_statuses": sorted(
            {_normalized_text(row.get("status")) for row in memberships}
        ),
        "order_statuses": sorted(
            {_normalized_text(row.get("status")) for row in orders}
        ),
        "payment_statuses": sorted(
            {_normalized_text(row.get("status")) for row in payments}
        ),
        "stripe_customer_ids": sorted(
            {
                _normalized_text(row.get("customer_id"))
                for row in stripe_customers
                if _non_empty(row.get("customer_id"))
            }
        ),
        "checkout_attempt_states": sorted(
            {_normalized_text(row.get("state")) for row in attempts}
        ),
        "order_ids": [_normalized_id(row.get("id")) for row in orders],
        "checkout_session_ids": sorted(
            {
                _normalized_text(row.get("stripe_checkout_id"))
                for row in (*orders, *attempts)
                if _non_empty(row.get("stripe_checkout_id"))
            }
        ),
        "media": dict(media),
    }


def _list(value: Any) -> list[Mapping[str, Any]]:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes, bytearray)):
        return []
    return [row for row in value if isinstance(row, Mapping)]


def _mapping_or_none(value: Any) -> Mapping[str, Any] | None:
    return value if isinstance(value, Mapping) else None


def _mapping_or_empty(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _normalized_text(value: Any) -> str:
    return str(value or "").strip().lower()


def _normalized_id(value: Any) -> str:
    return str(value or "").strip()


def _normalize_email(value: Any) -> str:
    return str(value or "").strip().lower()


def _non_empty(value: Any) -> bool:
    return bool(str(value or "").strip())


def _int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0
