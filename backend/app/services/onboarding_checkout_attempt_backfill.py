from __future__ import annotations

import hashlib
import os
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal, Protocol
from uuid import uuid4

from .. import stripe_client_facade as stripe
from starlette.concurrency import run_in_threadpool

from .. import stripe_account_guard, stripe_mode
from ..db import pool
from ..repositories import onboarding_checkout_backfill as backfill_repo
from ..repositories import onboarding_checkout_residue as residue_repo
from .onboarding_checkout_residue_classifier import (
    PENDING_ORDER_STATUSES,
    OnboardingCheckoutResidueClassification,
    classify_onboarding_checkout_residue,
)

BackfillMode = Literal["dry_run", "execute"]
ProviderVerificationStatus = Literal["not_run", "passed", "failed"]

ORDINARY_MEMBERSHIP_PRODUCT_KEY = "ordinary_membership"
ORDINARY_MEMBERSHIP_RUNTIME_CHANNEL = "ordinary_self_signup"
ELIGIBLE_BACKFILL_REASON = "single_pending_order_with_local_checkout_session"
TABLES_EXPLICITLY_NOT_MUTATED = (
    "auth.users",
    "app.auth_subjects",
    "app.profiles",
    "app.orders",
    "app.payments",
    "app.memberships",
    "app.billing_logs",
    "app.stripe_customers",
    "app.profile_media_placements",
    "app.media_upload_sessions",
    "app.course_enrollments",
    "storage.objects",
)
RETAINED_EVIDENCE_COUNT_KEYS = (
    "membership_count",
    "order_count",
    "pending_subscription_order_count",
    "pending_order_with_session_count",
    "payment_count",
    "billing_log_count",
    "stripe_customer_count",
    "profile_media_placement_count",
    "media_upload_session_count",
    "course_enrollment_count",
)

SnapshotReader = Callable[[str], Awaitable[Mapping[str, Any]]]
LockedExecutor = Callable[
    [
        str,
        str,
        "BackfillCandidate",
        "ProviderCheckoutVerification",
    ],
    Awaitable[dict[str, Any]],
]


class ProviderCheckoutVerifier(Protocol):
    async def verify(  # noqa: E704
        self,
        *,
        session_id: str,
        expected_customer_id: str,
        expected_user_id: str,
        expected_order_id: str,
    ) -> "ProviderCheckoutVerification": ...  # noqa: E704


@dataclass(frozen=True)
class ProviderCheckoutVerification:
    status: ProviderVerificationStatus
    reason: str
    session_id: str | None = None
    customer_id: str | None = None
    provider_status: str | None = None
    payment_status: str | None = None
    subscription_id: str | None = None
    expires_at: datetime | None = None
    provider_created_at: datetime | None = None

    @classmethod
    def not_run(
        cls, reason: str = "provider_verification_not_run"
    ) -> "ProviderCheckoutVerification":
        return cls(status="not_run", reason=reason)

    @classmethod
    def failed(cls, reason: str, **kwargs: Any) -> "ProviderCheckoutVerification":
        return cls(status="failed", reason=reason, **kwargs)

    @classmethod
    def passed(cls, **kwargs: Any) -> "ProviderCheckoutVerification":
        return cls(status="passed", reason="provider_session_open", **kwargs)

    def to_safe_payload(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "reason": self.reason,
            "session_id": self.session_id,
            "customer_id": self.customer_id,
            "provider_status": self.provider_status,
            "payment_status": self.payment_status,
            "subscription_id": self.subscription_id,
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
            "provider_created_at": (
                self.provider_created_at.isoformat()
                if self.provider_created_at
                else None
            ),
        }


@dataclass(frozen=True)
class BackfillCandidate:
    order_id: str
    stripe_checkout_id: str
    stripe_customer_id: str
    interval: str
    product_key: str
    runtime_channel: str
    amount_cents: int | None
    currency: str | None

    def planned_mutation(self) -> dict[str, Any]:
        return {
            "table": "app.checkout_attempts",
            "action": "insert",
            "order_id": self.order_id,
            "stripe_checkout_id": self.stripe_checkout_id,
            "state": "open",
        }


class StripeReadOnlyCheckoutSessionVerifier:
    async def verify(
        self,
        *,
        session_id: str,
        expected_customer_id: str,
        expected_user_id: str,
        expected_order_id: str,
    ) -> ProviderCheckoutVerification:
        try:
            context = stripe_mode.resolve_stripe_context()
        except stripe_mode.StripeConfigurationError:
            return ProviderCheckoutVerification.failed(
                "stripe_configuration_unavailable",
                session_id=session_id,
            )

        def _retrieve() -> Mapping[str, Any]:
            return stripe_account_guard.call(context, stripe.checkout.Session.retrieve, session_id)

        try:
            session = _mapping_or_object(await run_in_threadpool(_retrieve))
        except stripe_account_guard.StripeAccountVerificationError:
            return ProviderCheckoutVerification.failed(
                "stripe_configuration_unavailable",
                session_id=session_id,
            )
        except stripe.error.StripeError:
            return ProviderCheckoutVerification.failed(
                "provider_unavailable",
                session_id=session_id,
            )

        return _verify_provider_session_mapping(
            session=session,
            expected_session_id=session_id,
            expected_customer_id=expected_customer_id,
            expected_user_id=expected_user_id,
            expected_order_id=expected_order_id,
        )


async def dry_run_checkout_attempt_backfill(
    *,
    uid: str,
    email: str,
    verify_provider: bool = False,
    provider_verifier: ProviderCheckoutVerifier | None = None,
    snapshot_reader: SnapshotReader | None = None,
) -> dict[str, Any]:
    snapshot = await (
        snapshot_reader or residue_repo.read_onboarding_checkout_residue_snapshot
    )(uid)
    classification = classify_onboarding_checkout_residue(
        snapshot,
        expected_uid=uid,
        expected_email=email,
    )
    eligibility = _evaluate_backfill_eligibility(snapshot, classification)
    provider_verification = ProviderCheckoutVerification.not_run()
    if verify_provider and eligibility.candidate is not None:
        verifier = provider_verifier or StripeReadOnlyCheckoutSessionVerifier()
        provider_verification = await verifier.verify(
            session_id=eligibility.candidate.stripe_checkout_id,
            expected_customer_id=eligibility.candidate.stripe_customer_id,
            expected_user_id=uid,
            expected_order_id=eligibility.candidate.order_id,
        )
        provider_stop_reason = _provider_verification_stop_reason(
            provider_verification,
            eligibility.candidate,
        )
        if provider_stop_reason is not None:
            eligibility = _EligibilityResult(
                eligible=False,
                candidate=eligibility.candidate,
                reasons=(*eligibility.reasons, provider_stop_reason),
            )
    return _base_report(
        mode="dry_run",
        uid=uid,
        email=email,
        classification=classification,
        eligibility=eligibility,
        provider_verification=provider_verification,
    )


async def execute_checkout_attempt_backfill(
    *,
    uid: str,
    email: str,
    provider_verifier: ProviderCheckoutVerifier | None = None,
    snapshot_reader: SnapshotReader | None = None,
    locked_executor: LockedExecutor | None = None,
) -> dict[str, Any]:
    snapshot = await (
        snapshot_reader or residue_repo.read_onboarding_checkout_residue_snapshot
    )(uid)
    classification = classify_onboarding_checkout_residue(
        snapshot,
        expected_uid=uid,
        expected_email=email,
    )
    eligibility = _evaluate_backfill_eligibility(snapshot, classification)
    provider_verification = ProviderCheckoutVerification.not_run()
    if eligibility.candidate is None:
        return _base_report(
            mode="execute",
            uid=uid,
            email=email,
            classification=classification,
            eligibility=eligibility,
            provider_verification=provider_verification,
        )

    verifier = provider_verifier or StripeReadOnlyCheckoutSessionVerifier()
    provider_verification = await verifier.verify(
        session_id=eligibility.candidate.stripe_checkout_id,
        expected_customer_id=eligibility.candidate.stripe_customer_id,
        expected_user_id=uid,
        expected_order_id=eligibility.candidate.order_id,
    )
    provider_stop_reason = _provider_verification_stop_reason(
        provider_verification,
        eligibility.candidate,
    )
    if provider_stop_reason is not None:
        return _base_report(
            mode="execute",
            uid=uid,
            email=email,
            classification=classification,
            eligibility=_EligibilityResult(
                eligible=False,
                candidate=eligibility.candidate,
                reasons=(provider_stop_reason,),
            ),
            provider_verification=provider_verification,
        )

    executor = locked_executor or _execute_locked_backfill
    return await executor(uid, email, eligibility.candidate, provider_verification)


def execute_is_allowed_in_current_environment(*, allow_production: bool) -> bool:
    if allow_production:
        return True
    return not _is_production_env()


async def _execute_locked_backfill(
    uid: str,
    email: str,
    candidate: BackfillCandidate,
    provider_verification: ProviderCheckoutVerification,
) -> dict[str, Any]:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.transaction():
            locked_snapshot = (
                await residue_repo.read_locked_onboarding_checkout_residue_snapshot(
                    uid,
                    conn=conn,
                )
            )
            locked_classification = classify_onboarding_checkout_residue(
                locked_snapshot,
                expected_uid=uid,
                expected_email=email,
            )
            locked_eligibility = _evaluate_backfill_eligibility(
                locked_snapshot,
                locked_classification,
            )
            if locked_eligibility.candidate != candidate:
                return _base_report(
                    mode="execute",
                    uid=uid,
                    email=email,
                    classification=locked_classification,
                    eligibility=_EligibilityResult(
                        eligible=False,
                        candidate=locked_eligibility.candidate,
                        reasons=("locked_candidate_changed",),
                    ),
                    provider_verification=provider_verification,
                )
            if not locked_eligibility.eligible or locked_eligibility.candidate is None:
                return _base_report(
                    mode="execute",
                    uid=uid,
                    email=email,
                    classification=locked_classification,
                    eligibility=locked_eligibility,
                    provider_verification=provider_verification,
                )

            attempt_id = str(uuid4())
            inserted = await backfill_repo.insert_backfilled_checkout_attempt(
                conn=conn,
                attempt_id=attempt_id,
                user_id=uid,
                email=email.strip().lower(),
                order_id=candidate.order_id,
                product_key=candidate.product_key,
                interval=candidate.interval,
                runtime_channel=candidate.runtime_channel,
                stripe_customer_id=candidate.stripe_customer_id,
                stripe_checkout_id=candidate.stripe_checkout_id,
                provider_idempotency_key_hash=_backfill_idempotency_key_hash(
                    uid=uid,
                    email=email,
                    candidate=candidate,
                ),
                expires_at=provider_verification.expires_at,
                provider_created_at=provider_verification.provider_created_at,
                metadata={
                    "backfill_phase": "phase5b",
                    "source": "operator_backfill",
                    "order_id": candidate.order_id,
                    "stripe_checkout_id": candidate.stripe_checkout_id,
                    "provider_verification": provider_verification.to_safe_payload(),
                },
            )
            if inserted is None:
                conflict_snapshot = (
                    await residue_repo.read_locked_onboarding_checkout_residue_snapshot(
                        uid,
                        conn=conn,
                    )
                )
                conflict_classification = classify_onboarding_checkout_residue(
                    conflict_snapshot,
                    expected_uid=uid,
                    expected_email=email,
                )
                conflict_eligibility = _evaluate_backfill_eligibility(
                    conflict_snapshot,
                    conflict_classification,
                )
                already_backfilled = (
                    conflict_classification.category == "pending_open_checkout"
                    and conflict_classification.backfill_reason
                    == "checkout_attempt_already_exists"
                    and not conflict_classification.can_backfill_checkout_attempt
                    and not conflict_classification.stop_reasons
                )
                return _execute_report(
                    uid=uid,
                    email=email,
                    classification=conflict_classification,
                    eligibility=_EligibilityResult(
                        eligible=False,
                        candidate=conflict_eligibility.candidate,
                        reasons=(
                            ("already_backfilled",)
                            if already_backfilled
                            else ("uniqueness_conflict_ambiguous",)
                        ),
                    ),
                    provider_verification=provider_verification,
                    inserted=None,
                    post_verification={
                        "passed": already_backfilled,
                        "checks": ["uniqueness_conflict_reclassified"],
                    },
                    retained_evidence_unchanged=True,
                )

            post_snapshot = (
                await residue_repo.read_locked_onboarding_checkout_residue_snapshot(
                    uid,
                    conn=conn,
                )
            )
            post_verification = _verify_post_backfill(
                before=locked_snapshot,
                after=post_snapshot,
                inserted=inserted,
                candidate=candidate,
            )
            if not post_verification["passed"]:
                await backfill_repo.mark_backfilled_attempt_operator_review(
                    conn=conn,
                    attempt_id=inserted["id"],
                    reason="phase5b_post_verification_failed",
                    metadata={"post_verification": post_verification},
                )
                post_verification["compensation"] = "operator_review"

            return _execute_report(
                uid=uid,
                email=email,
                classification=locked_classification,
                eligibility=locked_eligibility,
                provider_verification=provider_verification,
                inserted=inserted,
                post_verification=post_verification,
                retained_evidence_unchanged=_retained_counts(locked_snapshot)
                == _retained_counts(post_snapshot),
            )


@dataclass(frozen=True)
class _EligibilityResult:
    eligible: bool
    candidate: BackfillCandidate | None
    reasons: tuple[str, ...]


def _evaluate_backfill_eligibility(
    snapshot: Mapping[str, Any],
    classification: OnboardingCheckoutResidueClassification,
) -> _EligibilityResult:
    reasons: list[str] = []
    if classification.stop_reasons:
        reasons.extend(classification.stop_reasons)
    if classification.category != "pending_open_checkout":
        reasons.append(f"classifier_category:{classification.category}")
    if not classification.can_backfill_checkout_attempt:
        reasons.append("classifier_can_backfill_false")
    if classification.backfill_reason != ELIGIBLE_BACKFILL_REASON:
        reasons.append(f"classifier_backfill_reason:{classification.backfill_reason}")

    orders = _rows(snapshot.get("orders"))
    attempts = _rows(snapshot.get("checkout_attempts"))
    pending_orders = [
        row
        for row in orders
        if _text(row.get("order_type")) == "subscription"
        and _text(row.get("status")) in PENDING_ORDER_STATUSES
    ]
    pending_orders_with_session = [
        row for row in pending_orders if _non_empty(row.get("stripe_checkout_id"))
    ]
    if len(pending_orders) != 1:
        reasons.append("pending_subscription_order_count_not_one")
    if len(pending_orders_with_session) != 1:
        reasons.append("pending_order_with_session_count_not_one")
    if attempts:
        reasons.append("checkout_attempt_already_exists")

    candidate: BackfillCandidate | None = None
    if len(pending_orders_with_session) == 1:
        order = pending_orders_with_session[0]
        interval = _resolve_interval(order, _rows(snapshot.get("billing_logs")))
        if interval not in {"month", "year"}:
            reasons.append("local_interval_evidence_missing")
        stripe_checkout_id = _required_text(order.get("stripe_checkout_id"))
        stripe_customer_id = _resolve_stripe_customer_id(
            order,
            _rows(snapshot.get("stripe_customers")),
        )
        if not stripe_customer_id:
            reasons.append("stripe_customer_id_missing")
        if interval in {"month", "year"} and stripe_checkout_id and stripe_customer_id:
            metadata = _metadata(order)
            candidate = BackfillCandidate(
                order_id=_required_text(order.get("id")),
                stripe_checkout_id=stripe_checkout_id,
                stripe_customer_id=stripe_customer_id,
                interval=interval,
                product_key=_text(metadata.get("product_key"))
                or ORDINARY_MEMBERSHIP_PRODUCT_KEY,
                runtime_channel=_text(metadata.get("runtime_channel"))
                or ORDINARY_MEMBERSHIP_RUNTIME_CHANNEL,
                amount_cents=_int_or_none(order.get("amount_cents")),
                currency=_text(order.get("currency")) or None,
            )

    unique_reasons = tuple(dict.fromkeys(reasons))
    return _EligibilityResult(
        eligible=not unique_reasons and candidate is not None,
        candidate=candidate,
        reasons=unique_reasons,
    )


def _verify_provider_session_mapping(
    *,
    session: Mapping[str, Any],
    expected_session_id: str,
    expected_customer_id: str,
    expected_user_id: str,
    expected_order_id: str,
) -> ProviderCheckoutVerification:
    session_id = _required_text(session.get("id"))
    customer_id = _provider_id(session.get("customer"))
    status = _text(session.get("status"))
    payment_status = _text(session.get("payment_status"))
    subscription_id = _provider_id(session.get("subscription"))
    metadata = _metadata(session)
    expires_at = _to_datetime(session.get("expires_at"))
    created_at = _to_datetime(session.get("created"))

    base = {
        "session_id": session_id or expected_session_id,
        "customer_id": customer_id,
        "provider_status": status,
        "payment_status": payment_status,
        "subscription_id": subscription_id,
        "expires_at": expires_at,
        "provider_created_at": created_at,
    }
    if session_id and session_id != expected_session_id:
        return ProviderCheckoutVerification.failed(
            "provider_session_id_mismatch", **base
        )
    if customer_id != expected_customer_id:
        return ProviderCheckoutVerification.failed("provider_customer_mismatch", **base)
    if _text(session.get("mode")) != "subscription":
        return ProviderCheckoutVerification.failed(
            "provider_mode_not_subscription", **base
        )
    if metadata:
        if (
            _text(metadata.get("user_id"))
            and _text(metadata.get("user_id")) != expected_user_id
        ):
            return ProviderCheckoutVerification.failed("provider_user_mismatch", **base)
        if (
            _text(metadata.get("order_id"))
            and _text(metadata.get("order_id")) != expected_order_id
        ):
            return ProviderCheckoutVerification.failed(
                "provider_order_mismatch", **base
            )
    if (
        status in {"complete", "completed"}
        or payment_status
        in {
            "paid",
            "no_payment_required",
        }
        or subscription_id
    ):
        return ProviderCheckoutVerification.failed("provider_completed", **base)
    if status in {"expired", "canceled", "cancelled"}:
        return ProviderCheckoutVerification.failed(f"provider_session_{status}", **base)
    if expires_at is None:
        return ProviderCheckoutVerification.failed(
            "provider_expires_at_missing", **base
        )
    if expires_at <= datetime.now(UTC):
        return ProviderCheckoutVerification.failed("provider_session_expired", **base)
    if status != "open":
        return ProviderCheckoutVerification.failed("provider_status_ambiguous", **base)
    return ProviderCheckoutVerification.passed(**base)


def _provider_verification_stop_reason(
    verification: ProviderCheckoutVerification,
    candidate: BackfillCandidate,
) -> str | None:
    if verification.status != "passed":
        return verification.reason
    if verification.session_id != candidate.stripe_checkout_id:
        return "provider_session_id_mismatch"
    if verification.customer_id != candidate.stripe_customer_id:
        return "provider_customer_mismatch"
    if verification.expires_at is None:
        return "provider_expires_at_missing"
    if verification.expires_at <= datetime.now(UTC):
        return "provider_session_expired"
    if verification.provider_status != "open":
        return "provider_status_ambiguous"
    if verification.payment_status in {"paid", "no_payment_required"}:
        return "provider_completed"
    if verification.subscription_id:
        return "provider_completed"
    return None


def _base_report(
    *,
    mode: BackfillMode,
    uid: str,
    email: str,
    classification: OnboardingCheckoutResidueClassification,
    eligibility: _EligibilityResult,
    provider_verification: ProviderCheckoutVerification,
) -> dict[str, Any]:
    return {
        "mode": mode,
        "subject": {"uid": uid, "email": email.strip().lower()},
        "classifier": {
            "category": classification.category,
            "can_backfill_checkout_attempt": (
                classification.can_backfill_checkout_attempt
            ),
            "backfill_reason": classification.backfill_reason,
            "stop_reasons": list(classification.stop_reasons),
        },
        "classifier_category": classification.category,
        "can_backfill_checkout_attempt": classification.can_backfill_checkout_attempt,
        "stop_reasons": list(classification.stop_reasons),
        "eligible": eligibility.eligible,
        "eligibility_reasons": list(eligibility.reasons),
        "planned_mutations": (
            [eligibility.candidate.planned_mutation()]
            if eligibility.candidate and eligibility.eligible
            else []
        ),
        "provider_verification": {
            "required": eligibility.candidate is not None,
            **provider_verification.to_safe_payload(),
        },
        "tables_explicitly_not_mutated": list(TABLES_EXPLICITLY_NOT_MUTATED),
        "mutation_performed": False,
        "inserted_checkout_attempt_id": None,
        "bound_order_id": None,
        "stripe_checkout_id": (
            eligibility.candidate.stripe_checkout_id if eligibility.candidate else None
        ),
        "post_verification": None,
        "retained_evidence_unchanged": None,
    }


def _execute_report(
    *,
    uid: str,
    email: str,
    classification: OnboardingCheckoutResidueClassification,
    eligibility: _EligibilityResult,
    provider_verification: ProviderCheckoutVerification,
    inserted: Mapping[str, Any] | None,
    post_verification: Mapping[str, Any],
    retained_evidence_unchanged: bool,
) -> dict[str, Any]:
    report = _base_report(
        mode="execute",
        uid=uid,
        email=email,
        classification=classification,
        eligibility=eligibility,
        provider_verification=provider_verification,
    )
    mutation_performed = inserted is not None
    report.update(
        {
            "eligible": False if inserted is None else eligibility.eligible,
            "mutation_performed": mutation_performed,
            "inserted_checkout_attempt_id": _text((inserted or {}).get("id")) or None,
            "bound_order_id": _text((inserted or {}).get("order_id"))
            or (eligibility.candidate.order_id if eligibility.candidate else None),
            "stripe_checkout_id": _text((inserted or {}).get("stripe_checkout_id"))
            or (
                eligibility.candidate.stripe_checkout_id
                if eligibility.candidate
                else None
            ),
            "post_verification": dict(post_verification),
            "retained_evidence_unchanged": retained_evidence_unchanged,
        }
    )
    return report


def _verify_post_backfill(
    *,
    before: Mapping[str, Any],
    after: Mapping[str, Any],
    inserted: Mapping[str, Any],
    candidate: BackfillCandidate,
) -> dict[str, Any]:
    checks: list[str] = []
    failures: list[str] = []

    def check(name: str, passed: bool) -> None:
        checks.append(name)
        if not passed:
            failures.append(name)

    check(
        "retained_evidence_unchanged",
        _retained_counts(before) == _retained_counts(after),
    )
    check(
        "attempt_bound_to_order", _text(inserted.get("order_id")) == candidate.order_id
    )
    check(
        "attempt_bound_to_checkout_session",
        _text(inserted.get("stripe_checkout_id")) == candidate.stripe_checkout_id,
    )
    check("attempt_state_open", _text(inserted.get("state")) == "open")
    before_attempts = int((before.get("checkout_attempts") or []).__len__())
    after_attempts = int((after.get("checkout_attempts") or []).__len__())
    check("one_checkout_attempt_inserted", after_attempts == before_attempts + 1)
    return {
        "passed": not failures,
        "checks": checks,
        "failures": failures,
    }


def _retained_counts(snapshot: Mapping[str, Any]) -> dict[str, int]:
    classification = classify_onboarding_checkout_residue(
        snapshot,
        expected_uid=_snapshot_uid(snapshot),
        expected_email=_snapshot_email(snapshot),
    )
    return {
        key: int(classification.evidence_counts.get(key, 0))
        for key in RETAINED_EVIDENCE_COUNT_KEYS
    }


def _backfill_idempotency_key_hash(
    *,
    uid: str,
    email: str,
    candidate: BackfillCandidate,
) -> str:
    raw_authority = "|".join(
        [
            "aveli:checkout_attempt_backfill:v1",
            uid,
            email.strip().lower(),
            candidate.order_id,
            candidate.stripe_checkout_id,
            candidate.stripe_customer_id,
            candidate.product_key,
            candidate.interval,
            candidate.runtime_channel,
        ]
    )
    return hashlib.sha256(raw_authority.encode("utf-8")).hexdigest()


def _resolve_interval(
    order: Mapping[str, Any],
    billing_logs: Sequence[Mapping[str, Any]],
) -> str:
    metadata = _metadata(order)
    interval = _text(metadata.get("interval"))
    if interval:
        return interval
    order_id = _text(order.get("id"))
    checkout_id = _text(order.get("stripe_checkout_id"))
    intervals = {
        _text(_metadata(log.get("info")).get("interval"))
        for log in billing_logs
        if _log_matches_order(log, order_id, checkout_id)
        and _text(_metadata(log.get("info")).get("interval")) in {"month", "year"}
    }
    return next(iter(intervals)) if len(intervals) == 1 else ""


def _log_matches_order(
    log: Mapping[str, Any],
    order_id: str,
    checkout_id: str,
) -> bool:
    info = _metadata(log.get("info"))
    return (
        _text(log.get("related_order_id")) == order_id
        or _text(info.get("order_id")) == order_id
        or _text(info.get("session_id")) == checkout_id
    )


def _resolve_stripe_customer_id(
    order: Mapping[str, Any],
    stripe_customers: Sequence[Mapping[str, Any]],
) -> str:
    order_customer_id = _text(order.get("stripe_customer_id"))
    if order_customer_id:
        return order_customer_id
    mapped = {
        _text(row.get("customer_id"))
        for row in stripe_customers
        if _non_empty(row.get("customer_id"))
    }
    return next(iter(mapped)) if len(mapped) == 1 else ""


def _snapshot_uid(snapshot: Mapping[str, Any]) -> str:
    auth_subject = _mapping(snapshot.get("auth_subject"))
    auth_user = _mapping(snapshot.get("auth_user"))
    return _text(auth_subject.get("user_id")) or _text(auth_user.get("id"))


def _snapshot_email(snapshot: Mapping[str, Any]) -> str:
    auth_subject = _mapping(snapshot.get("auth_subject"))
    auth_user = _mapping(snapshot.get("auth_user"))
    return _text(auth_subject.get("email")) or _text(auth_user.get("email"))


def _rows(value: Any) -> list[Mapping[str, Any]]:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes, bytearray)):
        return []
    return [row for row in value if isinstance(row, Mapping)]


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _metadata(value: Any) -> Mapping[str, Any]:
    if isinstance(value, Mapping):
        metadata = value.get("metadata") if "metadata" in value else value
        return metadata if isinstance(metadata, Mapping) else {}
    return {}


def _mapping_or_object(value: Any) -> Mapping[str, Any]:
    if isinstance(value, Mapping):
        return value
    if hasattr(value, "to_dict_recursive"):
        return value.to_dict_recursive()
    if hasattr(value, "to_dict"):
        return value.to_dict()
    return {}


def _provider_id(value: Any) -> str:
    if isinstance(value, Mapping):
        return _text(value.get("id"))
    return _text(value)


def _text(value: Any) -> str:
    return str(value or "").strip().lower()


def _required_text(value: Any) -> str:
    return str(value or "").strip()


def _non_empty(value: Any) -> bool:
    return bool(str(value or "").strip())


def _int_or_none(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _to_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    try:
        return datetime.fromtimestamp(int(value), tz=UTC)
    except (TypeError, ValueError, OSError):
        return None


def _is_production_env() -> bool:
    raw = (
        os.environ.get("APP_ENV")
        or os.environ.get("ENVIRONMENT")
        or os.environ.get("ENV")
        or ""
    )
    return raw.strip().lower() in {"prod", "production", "live"}
