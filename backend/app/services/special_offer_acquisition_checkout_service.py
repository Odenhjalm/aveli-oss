from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping, NoReturn
from uuid import UUID, uuid4

from .course_checkout_recovery import recover_before_package_sale
from .. import stripe_client_facade as stripe
from psycopg import Error as PsycopgError
from psycopg.errors import SerializationFailure
from starlette.concurrency import run_in_threadpool

from .. import stripe_account_guard
from .. import repositories
from ..repositories import checkout_attempts as checkout_attempts_repo
from ..repositories import membership_support as membership_support_repo
from ..repositories import orders as orders_repo
from ..schemas.billing import SubscriptionInterval
from ..schemas.checkout import CheckoutCreateResponse
from . import (
    acquisition_intent_service,
    intro_completion_special_offer_checkout_eligibility as intro_checkout_eligibility,
    special_offer_checkout_service,
    special_offer_purchase_quote_service as purchase_quotes,
    stripe_customers as stripe_customers_service,
)
from .checkout_order_idempotency import (
    checkout_order_idempotency_key_hash,
    derive_checkout_order_idempotency_key,
)

logger = logging.getLogger(__name__)

SPECIAL_OFFER_ACQUISITION_CHECKOUT_TYPE = "special_offer_acquisition"
SPECIAL_OFFER_ACQUISITION_MEMBERSHIP_FLOW = "special_offer_acquisition"
SPECIAL_OFFER_ACQUISITION_MEMBERSHIP_DAYS = 30
SPECIAL_OFFER_ACQUISITION_RUNTIME_CHANNEL = "special_offer_acquisition"
ACQUISITION_REUSE_CONFLICT = "special_offer_acquisition_reuse_conflict"
ACQUISITION_INTENT_REQUIRED = "acquisition_intent_required"
CHECKOUT_PAYMENT_PROCESSING = special_offer_checkout_service.CHECKOUT_PAYMENT_PROCESSING
CHECKOUT_PREVIOUS_SESSION_UNRESOLVED = (
    "special_offer_checkout_previous_session_unresolved"
)
# Stripe keeps a Checkout Session open at most 24 hours, and an idempotency key
# for 24 hours. An attempt that never recorded its session is past both once
# this much time has passed since it was last written.
PROVIDER_SESSION_MAX_LIFETIME = timedelta(hours=24)
# Clock skew between Stripe's `expires_at` and ours.
PROVIDER_EXPIRY_GRACE = timedelta(minutes=5)
_MAX_CLOSED_ATTEMPTS_PER_CHECKOUT = 2
# The states of an attempt that has not recorded a Stripe session: the only
# ones a failed session create may mark `creation_unknown`.
SESSION_NOT_YET_RECORDED_STATES = ("creating", "creation_unknown")


def _decision_time(value: Any) -> datetime | None:
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    if not isinstance(value, datetime) or value.tzinfo is None:
        return None
    return value.astimezone(timezone.utc)


def classify_legacy_special_offer_buyer(
    facts: Mapping[str, Any],
    *,
    user_id: str,
    now: datetime,
    provider_environment: str | None = None,
) -> tuple[str, dict[str, Any]]:
    unresolved: tuple[str, dict[str, Any]] = ("UNRESOLVED", {})
    identity = facts.get("identity") or {}
    member = facts.get("membership") or {}
    election = facts.get("election") or {}
    if (
        str(identity.get("user_id")) != user_id
        or str(identity.get("auth_user_id")) != user_id
        or identity.get("deletion_state") != "active"
        or identity.get("deletion_review_required") is True
        or any(
            identity.get(key)
            for key in ("tombstoned_at", "anonymized_at", "deletion_requested_at")
        )
        or str(member.get("user_id")) != user_id
        or not member.get("membership_id")
    ):
        return unresolved
    start = _decision_time(member.get("effective_at"))
    end = _decision_time(member.get("expires_at"))
    if (
        start is None
        or start > now
        or member.get("status") not in {"active", "canceled"}
        or (
            member.get("expires_at") is not None
            and (end is None or end <= now or end <= start)
        )
        or member.get("ended_at") is not None
    ):
        return unresolved
    for key in ("canceled_at",):
        canceled_at = _decision_time(member.get(key))
        if member.get(key) is not None and (
            canceled_at is None or canceled_at > now
        ):
            return unresolved
    provenance = {
        "subject_user_id": user_id,
        "membership_id": str(member["membership_id"]),
        "source": member.get("source"),
        "status": member.get("status"),
        "effective_at": start.isoformat(),
        "expires_at": end.isoformat() if end else None,
    }
    if member.get("source") == "free":
        elected_at = _decision_time(election.get("elected_at"))
        if (
            member.get("status") != "active"
            or end is not None
            or member.get("canceled_at") is not None
            or any(
                member.get(key) is not None
                for key in (
                    "provider",
                    "provider_customer_id",
                    "provider_subscription_id",
                )
            )
            or str(election.get("user_id")) != user_id
            or election.get("elected_tier") != "free"
            or elected_at is None
            or elected_at > now
        ):
            return unresolved
        if any(
            o.get("order_type") == "subscription" and o.get("status") == "pending"
            for o in facts.get("orders", [])
        ):
            return unresolved
        for order in facts.get("orders", []):
            if (
                order.get("order_type") != "subscription"
                or order.get("status") != "paid"
            ):
                continue
            for payment in order.get("payments", []):
                payload = payment.get("raw_payload") or {}
                if (
                    payment.get("status") == "paid"
                    and isinstance(payload, dict)
                    and type(payload.get("period_end")) is int
                    and payload["period_end"] > now.timestamp()
                ):
                    return unresolved
        provenance["elected_tier"] = "free"
        provenance["elected_at"] = elected_at.isoformat()
        return "FREE_NYFIKEN", provenance
    if (
        member.get("source") != "purchase"
        or member.get("provider") != "stripe"
        or end is None
        or not member.get("provider_customer_id")
        or not member.get("provider_subscription_id")
    ):
        return unresolved
    customer, subscription = (
        member["provider_customer_id"],
        member["provider_subscription_id"],
    )
    if any(
        str(row.get("user_id")) != user_id or row.get("customer_id") != customer
        for row in facts.get("customers", [])
    ):
        return unresolved
    matches = []
    for order in facts.get("orders", []):
        correlated = order.get("stripe_subscription_id") == subscription
        if (order.get("stripe_customer_id") == customer or correlated) and str(
            order.get("user_id")
        ) != user_id:
            return unresolved
        if not correlated:
            continue
        if (
            str(order.get("user_id")) != user_id
            or order.get("stripe_customer_id") != customer
            or order.get("order_type") != "subscription"
            or order.get("status") != "paid"
        ):
            return unresolved
        aliases = {
            "provider": "stripe",
            "provider_customer_id": customer,
            "provider_subscription_id": subscription,
            "provider_payment_reference": order.get("stripe_payment_intent"),
        }
        if any(
            order.get(key) is not None and order[key] != expected
            for key, expected in aliases.items()
        ):
            return unresolved
        for payment in order.get("payments", []):
            payload = payment.get("raw_payload") or {}
            if not isinstance(payload, dict):
                continue
            if payment.get("status") == "paid" and (
                str(payment.get("order_id")) != str(order["id"])
                or payment.get("provider") != "stripe"
                or payment.get("provider_environment") not in {"test", "live"}
                or (
                    provider_environment is not None
                    and payment["provider_environment"] != provider_environment
                )
                or (
                    order.get("provider_environment") is not None
                    and order["provider_environment"] != payment["provider_environment"]
                )
                or type(payment.get("amount_cents")) is not int
                or payment["amount_cents"] <= 0
            ):
                return unresolved
            if (
                payment.get("status") != "paid"
                or payment.get("provider") != "stripe"
                or payment.get("provider_reference")
                != order.get("stripe_payment_intent")
                or not payment.get("provider_reference")
                or payment.get("amount_cents") != order.get("amount_cents")
                or payment.get("currency") != order.get("currency")
                or payload.get("object") != "invoice"
                or payload.get("status") != "paid"
                or payload.get("paid") is not True
                or payload.get("customer") != customer
                or payload.get("subscription") != subscription
            ):
                continue
            # Stripe invoice period boundaries have second precision. Bind both
            # boundaries of this current right, never just an older payment.
            if (
                type(payload.get("period_start")) is not int
                or type(payload.get("period_end")) is not int
                or payload["period_start"] != int(start.timestamp())
                or payload["period_end"] != int(end.timestamp())
            ):
                continue
            matches.append((order, payment, payload))
    if len(matches) != 1:
        return unresolved
    order, payment, payload = matches[0]
    provenance.update(
        {
            "order_id": str(order["id"]),
            "payment_id": str(payment["id"]),
            "provider": "stripe",
            "provider_customer_id": customer,
            "provider_subscription_id": subscription,
            "provider_reference": payment["provider_reference"],
            "invoice_id": payload.get("id"),
            "provider_environment": payment["provider_environment"],
        }
    )
    buyer_class = (
        "CURRENT_PAID_CANCELLED_THROUGH_FUTURE_DATE"
        if member["status"] == "canceled" or member.get("canceled_at") is not None
        else "CURRENT_PAID"
    )
    return buyer_class, provenance


def classify_special_offer_buyer(
    facts: Mapping[str, Any], *, user_id: str, now: datetime,
    provider_environment: str | None = None,
) -> tuple[str, dict[str, Any]]:
    """Sep 12: current membership grants content-only admission at every tier.

    Identity and the persisted entitlement remain authoritative. An invoice is
    evidence of payment, not a prerequisite for using a coupon/granted right.
    """
    identity = facts.get("identity") or {}
    if (
        str(identity.get("user_id")) != user_id
        or str(identity.get("auth_user_id")) != user_id
        or identity.get("deletion_state") != "active"
        or identity.get("deletion_review_required") is True
        or any(identity.get(k) for k in (
            "tombstoned_at", "anonymized_at", "deletion_requested_at",
        ))
    ):
        return "UNRESOLVED", {}
    member = facts.get("membership")
    if member is None:
        return "NEW_MEMBER", {
            "subject_user_id": user_id, "membership_id": None,
            "source": None, "status": "absent", "effective_at": None,
            "expires_at": None, "entitlement_state": "none",
        }
    if str(member.get("user_id")) != user_id or not member.get("membership_id"):
        return "UNRESOLVED", {}
    start = _decision_time(member.get("effective_at"))
    end = _decision_time(member.get("expires_at"))
    canceled_at = _decision_time(member.get("canceled_at"))
    if (
        start is None or start > now
        or (member.get("expires_at") is not None and (end is None or end <= start))
        or (member.get("canceled_at") is not None and (
            canceled_at is None or canceled_at > now
        ))
    ):
        return "UNRESOLVED", {}
    provenance = {
        "subject_user_id": user_id, "membership_id": str(member["membership_id"]),
        "source": member.get("source"), "status": member.get("status"),
        "effective_at": start.isoformat(), "expires_at": end.isoformat() if end else None,
    }
    if member.get("source") == "free":
        legacy, legacy_provenance = classify_legacy_special_offer_buyer(
            facts, user_id=user_id, now=now, provider_environment=provider_environment,
        )
        if legacy == "FREE_NYFIKEN":
            return legacy, legacy_provenance
        if any(
            order.get("order_type") == "subscription" and order.get("status") == "paid"
            and any(
                payment.get("status") == "paid"
                and isinstance(payment.get("raw_payload"), Mapping)
                and type(payment["raw_payload"].get("period_end")) is int
                and payment["raw_payload"]["period_end"] > now.timestamp()
                for payment in order.get("payments", [])
            )
            for order in facts.get("orders", [])
        ):
            return "UNRESOLVED", {}
        if not any(member.get(k) for k in (
            "provider", "provider_customer_id", "provider_subscription_id",
        )):
            return "NEW_MEMBER", {**provenance, "entitlement_state": "free"}
        return "UNRESOLVED", {}
    if (
        (member.get("provider_subscription_id") or (
            member.get("status") in {"active", "canceled"}
            and member.get("ended_at") is None and (end is None or end > now)
        ))
        and isinstance(member.get("source"), str) and member["source"].strip()
    ):
        if _contradictory_membership_payment(facts, member=member, user_id=user_id):
            return "UNRESOLVED", {}
        legacy, paid_provenance = classify_legacy_special_offer_buyer(
            facts, user_id=user_id, now=now, provider_environment=provider_environment,
        )
        if legacy != "UNRESOLVED":
            return legacy, paid_provenance
        return "CURRENT_MEMBER", {**provenance, "entitlement_state": (
            "billing" if member.get("provider_subscription_id") else "active"
        )}
    return "NEW_MEMBER", {**provenance, "entitlement_state": "inactive"}


def _contradictory_membership_payment(facts, *, member, user_id: str) -> bool:
    """Find explicit ownership/evidence conflicts, not different Stripe IDs.

    A recurring order legitimately has Checkout and many invoice payments.
    Neither its original price nor one PI field identifies every renewal.
    This diagnostic does not establish paid coverage; invoice verification
    and the paid-period journal retain that authority.
    """
    def reference(value):
        value = value.get('id') if isinstance(value,Mapping) else value
        return value if isinstance(value,str) else None
    customer = member.get("provider_customer_id")
    subscription = member.get("provider_subscription_id")
    if customer and any(
        str(row.get("user_id")) != user_id or row.get("customer_id") != customer
        for row in facts.get("customers", [])
    ):
        return True
    for order in facts.get("orders", []):
        correlated = subscription and order.get("stripe_subscription_id") == subscription
        if not correlated:
            continue
        if (
            str(order.get("user_id")) != user_id
            or order.get("stripe_customer_id") != customer
            or order.get("order_type") != "subscription"
        ):
            return True
        for payment in order.get("payments", []):
            if payment.get("status") != "paid":
                continue
            payload = payment.get("raw_payload") or {}
            payload = payload if isinstance(payload,Mapping) else {}
            kind = payload.get('object') if isinstance(payload.get('object'),str) else None
            payment_reference = payment.get('provider_reference')
            evidence_references = {
                reference(payload.get('id')), reference(payload.get('payment_intent')),
            } - {None}
            if order.get('stripe_payment_intent'):
                evidence_references.add(order['stripe_payment_intent'])
            amount_key = {'invoice':'amount_paid','checkout.session':'amount_total',
                'payment_intent':'amount_received'}.get(kind)
            observed_amount = payload.get(amount_key) if amount_key else None
            if (
                str(payment.get("order_id")) != str(order.get("id"))
                or payment.get("provider") != "stripe"
                or not isinstance(payment_reference,str) or not payment_reference
                or (kind in ('invoice','checkout.session','payment_intent')
                    and evidence_references and payment_reference not in evidence_references)
                or (observed_amount is not None and (
                    type(observed_amount) is not int or payment.get('amount_cents')!=observed_amount))
                or payment.get("currency") != (payload.get('currency') or order.get("currency"))
                or reference(payload.get("customer")) not in (None, customer)
                or reference(payload.get("subscription")) not in (None, subscription)
            ):
                return True
    return False


def classify_special_offer_buyer_for_fulfillment(facts, *, user_id, now, provider_environment=None):
    """Do not overwrite a separate membership payment that is still settling."""
    classification = classify_special_offer_buyer(
        facts, user_id=user_id, now=now, provider_environment=provider_environment,
    )
    if classification[0] in {"FREE_NYFIKEN", "NEW_MEMBER"}:
        for order in facts.get("orders", []):
            if order.get("order_type") != "subscription":
                continue
            if order.get("status") == "pending":
                return "UNRESOLVED", {}
            if order.get("status") == "paid":
                for payment in order.get("payments", []):
                    payload = payment.get("raw_payload") or {}
                    if (
                        payment.get("status") == "paid"
                        and isinstance(payload, Mapping)
                        and type(payload.get("period_end")) is int
                        and payload["period_end"] > now.timestamp()
                    ):
                        return "UNRESOLVED", {}
    return classification


class SpecialOfferAdmissionError(
    special_offer_checkout_service.SpecialOfferCheckoutError
):
    """Safe service-owned product explanation, separate from diagnostic evidence."""

    def __init__(self) -> None:
        super().__init__("special_offer_admission_unresolved", status_code=409)
        self.message = (
            "Köpet kan inte startas eftersom ditt medlemskap eller erbjudandets "
            "köpvillkor inte kan verifieras. Kontakta support om problemet kvarstår."
        )


class IntroWindowNotOpenError(SpecialOfferAdmissionError):
    """Handle absent context when the learner has no open introductory offer window."""

    def __init__(self) -> None:
        super().__init__()
        self.error_code = "intro_offer_window_not_open"
        self.args = ("intro_offer_window_not_open",)
        # Avoid guessing whether the window expired or the family switched offers.
        self.message = (
            "Det här erbjudandet är inte öppet för ditt konto just nu. "
            "Tiden kan ha gått ut, erbjudandet kan ha bytts ut, eller så är du "
            "inloggad med ett annat konto än det som fick mejlet."
        )


class IntroOfferFamilyCourseOwnedError(SpecialOfferAdmissionError):

    def __init__(self) -> None:
        super().__init__()
        self.error_code = (
            intro_checkout_eligibility.ERROR_ELIGIBILITY_FAMILY_COURSE_OWNED
        )
        self.args = (self.error_code,)
        self.message = (
            "Du äger redan en kurs i den här kursfamiljen, så erbjudandet "
            "gäller inte längre för ditt konto. Du hittar dina kurser under "
            "Mina kurser."
        )


class CheckoutPaymentProcessingError(SpecialOfferAdmissionError):
    """Prevent a new checkout while the previous completed Stripe session awaits local settlement."""

    def __init__(self) -> None:
        super().__init__()
        self.error_code = CHECKOUT_PAYMENT_PROCESSING
        self.args = (self.error_code,)
        self.message = (
            "Betalningen för ditt tidigare köp av det här erbjudandet behandlas "
            "fortfarande. Du behöver inte betala igen. Syns köpet inte under "
            "Mina kurser inom en stund, kontakta support."
        )


class PreviousCheckoutUnresolvedError(SpecialOfferAdmissionError):
    """Handle an earlier checkout that Stripe could neither close nor confirm."""

    def __init__(self) -> None:
        super().__init__()
        self.error_code = CHECKOUT_PREVIOUS_SESSION_UNRESOLVED
        self.args = (self.error_code,)
        self.message = (
            "Ditt förra köpförsök för det här erbjudandet kunde inte avslutas "
            "just nu, så inget nytt köp har startats. Försök igen om en stund."
        )


class _ReplaceableCheckoutAttempt(Exception):
    """The active attempt cannot serve this purchase: its Stripe session ran
    out (`past_expiry`) or no longer matches the price, order or intro
    authority (`terms_changed`). Caught once per attempt by
    `create_checkout_session`, which closes it and tries again."""

    def __init__(self, attempt: Mapping[str, Any], reason: str) -> None:
        super().__init__(reason)
        self.attempt = attempt
        self.reason = reason


async def _validate_intro_eligibility(
    **kwargs: Any,
) -> intro_checkout_eligibility.ValidatedIntroCompletionCheckoutEligibility | None:
    """Validate the introductory window and explain ownership exclusions to the learner."""
    try:
        return await intro_checkout_eligibility.validate_checkout_eligibility(
            **kwargs
        )
    except special_offer_checkout_service.SpecialOfferCheckoutError as exc:
        if (
            exc.error_code
            != intro_checkout_eligibility.ERROR_ELIGIBILITY_FAMILY_COURSE_OWNED
        ):
            raise
        logger.warning(
            "special_offer_composition_refused reason=%s",
            "intro_offer_family_course_owned",
        )
        raise IntroOfferFamilyCourseOwnedError() from exc


def _composition_refused(reason: str) -> NoReturn:
    logger.warning("special_offer_composition_refused reason=%s", reason)
    raise SpecialOfferAdmissionError()


def _build_special_offer_composition(
    subject: Any,
    *,
    user_id: str,
    buyer_class: str,
    provenance: dict[str, Any],
    metadata: Mapping[str, Any],
    now: datetime,
    price_quote: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if buyer_class == "UNRESOLVED":
        _composition_refused("buyer_unresolved")
    grant = buyer_class in {"FREE_NYFIKEN", "NEW_MEMBER"}
    price_quote = price_quote or purchase_quotes.build_special_offer_purchase_quote(
        user_id=user_id, special_offer_id=subject.special_offer_id,
        package_amount_cents=subject.amount_cents, currency=subject.currency,
        courses=subject.snapshot_courses, included_membership_days=30 if grant else 0,
    )
    total = price_quote["payable_amount_cents"]
    if (
        type(total) is not int
        or total < 0
        or price_quote["all_courses_owned"]
        or (grant and subject.currency != "sek")
    ):
        _composition_refused("economics_unresolved")
    membership = min(13000, total) if grant else 0
    owned = {str(row["course_id"]) for row in price_quote["owned_courses"]}
    remaining = [row for row in subject.snapshot_courses if str(row["course_id"]) not in owned]
    if not remaining:
        _composition_refused("all_courses_owned")
    share, remainder = divmod(total - membership, len(remaining))
    allocations = [
        {"course_id": str(row["course_id"]), "currency": subject.currency,
         "paid_amount_cents": share + (1 if i < remainder else 0)}
        for i, row in enumerate(remaining)
    ]
    composition = {
        "format_version": 2,
        "authority_generation": orders_repo.SPECIAL_OFFER_PURCHASE_GENERATION,
        "purchase_authority": orders_repo.SPECIAL_OFFER_PURCHASE_AUTHORITY,
        "price_quote": price_quote,
        "course_payment_allocations": allocations,
        "fixed_model_authority": "TEACHER-SPECIAL-OFFER-FIXED-MODEL-AMENDMENT-2026-09-10-v1",
        "provenance_authority": "TEACHER-SPECIAL-OFFER-PROVENANCE-RECONCILIATION-AMENDMENT-2026-09-11-v1",
        "offer_class": "teacher_authored",
        "special_offer_id": subject.special_offer_id,
        "teacher_id": subject.teacher_id,
        "buyer_user_id": user_id,
        "acquisition_intent_id": metadata["acquisition_intent_id"],
        "authorized_acquisition_context": dict(metadata),
        "state_hash": subject.state_hash,
        "prepared_state_hash": subject.prepared_state_hash,
        "provider_price_id": subject.stripe_price_id,
        "total_amount_minor": total,
        "currency": subject.currency,
        "buyer_class": buyer_class,
        "membership_component_minor": membership,
        "content_component_minor": total - membership,
        "membership_grant": grant,
        "membership_period_days": 30 if grant else None,
        "membership_start_rule": "POST_SETTLEMENT_AUTHORIZED_FULFILLMENT"
        if grant
        else None,
        "classification_provenance": provenance,
        "snapshot_signature": subject.snapshot_signature,
        "course_count": len(subject.snapshot_courses),
        "frozen_at": now.isoformat(),
        "amount_cents": total,
        "membership_component_amount_cents": membership,
        "content_component_amount_cents": total - membership,
        "duration_days": 30 if grant else None,
        "start_rule": "post_settlement_fulfillment" if grant else None,
    }
    composition["composition_digest"] = orders_repo.special_offer_composition_digest(
        composition
    )
    orders_repo.validate_special_offer_composition(composition)
    return composition


# Use the same serializable transaction pattern as tier election.
_FREEZE_SERIALIZATION_ATTEMPTS = 3


async def _freeze_teacher_acquisition(
    *,
    special_offer_id: Any,
    user_id: str,
    email: str,
    subject: Any,
    metadata: dict[str, Any],
    stripe_mode: str,
    expected_quote_id: str | None = None,
) -> dict[str, Any]:
    async with membership_support_repo.membership_subject_session(user_id) as conn:
        for attempt in range(_FREEZE_SERIALIZATION_ATTEMPTS):
            try:
                return await _freeze_teacher_acquisition_once(
                    conn,
                    special_offer_id=special_offer_id,
                    user_id=user_id,
                    email=email,
                    subject=subject,
                    metadata=metadata,
                    stripe_mode=stripe_mode,
                    expected_quote_id=expected_quote_id,
                )
            except SerializationFailure:
                await conn.rollback()
                if attempt + 1 < _FREEZE_SERIALIZATION_ATTEMPTS:
                    logger.info(
                        "special_offer_composition_serialization_retry attempt=%s",
                        attempt + 1,
                    )
                    continue
                logger.warning(
                    "special_offer_composition_reservation_failed type=%s attempts=%s",
                    "SerializationFailure",
                    _FREEZE_SERIALIZATION_ATTEMPTS,
                )
                _composition_refused("reservation_conflict")
    raise AssertionError("unreachable: every freeze attempt returns or raises")


async def _freeze_teacher_acquisition_once(
    conn: Any,
    *,
    special_offer_id: Any,
    user_id: str,
    email: str,
    subject: Any,
    metadata: dict[str, Any],
    stripe_mode: str,
    expected_quote_id: str | None = None,
) -> dict[str, Any]:
    """Attempt to freeze the state in a separate transaction on the subject's connection."""
    try:
        await conn.execute("SET TRANSACTION ISOLATION LEVEL SERIALIZABLE")
        await membership_support_repo.lock_membership_subject(user_id, conn=conn)
        (
            offer,
            readiness,
            courses,
        ) = await special_offer_checkout_service._load_checkout_authority(
            conn,
            special_offer_id=special_offer_id,
        )
        current = special_offer_checkout_service._validate_checkout_subject(
            offer=offer,
            readiness=readiness,
            course_rows=courses,
        )
        if offer.offer_class != "teacher_authored" or current != subject:
            _composition_refused("offer_changed_before_freeze")
        if type(offer.price_amount_cents) is not int:
            _composition_refused("amount_malformed")
        facts = await membership_support_repo.read_special_offer_buyer_facts(
            user_id, conn=conn
        )
        now = await membership_support_repo.read_decision_clock(conn=conn)
        buyer_class, provenance = classify_special_offer_buyer(
            facts,
            user_id=user_id,
            now=now,
            provider_environment=stripe_mode,
        )
        quote = await purchase_quotes.read_special_offer_purchase_quote(
            user_id=user_id, special_offer_id=subject.special_offer_id,
            package_amount_cents=subject.amount_cents, currency=subject.currency,
            courses=subject.snapshot_courses,
            included_membership_days=30 if buyer_class in {"FREE_NYFIKEN", "NEW_MEMBER"} else 0,
            provider_environment=stripe_mode, conn=conn,
        )
        if quote["all_courses_owned"]:
            raise special_offer_checkout_service.SpecialOfferCheckoutError(
                "special_offer_already_owned", status_code=409,
            )
        if _paid_order_awaiting_delivery(
            facts, user_id=user_id, special_offer_id=subject.special_offer_id
        ):
            raise CheckoutPaymentProcessingError()
        if expected_quote_id and not purchase_quotes.matches_seen_quote(
            quote, expected_quote_id
        ):
            raise special_offer_checkout_service.SpecialOfferCheckoutError(
                "special_offer_quote_changed", status_code=409,
            )
        metadata = {
            **metadata, "purchase_quote_id": quote["quote_id"],
            "membership_period_days": str(quote["included_membership_days"]),
        }
        intent = await membership_support_repo.get_checkout_acquisition_context(
            metadata["acquisition_intent_id"],
            conn=conn,
        )
        if intent is None:
            _composition_refused("intent_unresolved")
        intent_expires_at = _decision_time(intent.get("expires_at"))
        if (
            str(intent.get("user_id")) != user_id
            or str(intent.get("offer_id")) != subject.special_offer_id
            or str(intent.get("package_id")) != subject.special_offer_id
            or intent.get("status") not in {"bound_to_user", "checkout_started"}
            or intent_expires_at is None
            or intent_expires_at <= now
        ):
            _composition_refused("intent_unresolved")
        # Under the subject lock: an attempt whose session ran out since
        # the check before the freeze is closed before its order is read.
        await _raise_if_active_attempt_is_stale(
            user_id=user_id,
            special_offer_id=subject.special_offer_id,
            conn=conn,
        )
        composition = _build_special_offer_composition(
            subject,
            user_id=user_id,
            buyer_class=buyer_class,
            provenance=provenance,
            metadata=metadata,
            now=now,
            price_quote=quote,
        )
        # A new press of the buy button carries a new intent. The order
        # frozen under the earlier press is reused when its terms are
        # these terms; when they are not, its live attempt is closed first.
        metadata, composition = await _adopt_pending_order_terms(
            conn=conn,
            subject=subject,
            user_id=user_id,
            buyer_class=buyer_class,
            provenance=provenance,
            metadata=metadata,
            composition=composition,
            now=now,
            quote=quote,
        )
        order = (
            await repositories.get_or_create_pending_special_offer_checkout_order(
                user_id=user_id,
                special_offer_id=subject.special_offer_id,
                teacher_id=subject.teacher_id,
                amount_cents=composition["total_amount_minor"],
                currency=subject.currency,
                price_id=subject.stripe_price_id,
                special_offer_state_hash=subject.state_hash,
                snapshot_signature=subject.snapshot_signature,
                snapshot_courses=subject.snapshot_courses,
                metadata=metadata,
                stripe_customer_id=provenance.get("provider_customer_id"),
                checkout_type=SPECIAL_OFFER_ACQUISITION_CHECKOUT_TYPE,
                composition=composition,
                conn=conn,
                skip_closed_checkout_attempts=True,
            )
        )
        key = derive_checkout_order_idempotency_key(
            stripe_mode=stripe_mode,
            checkout_type=SPECIAL_OFFER_ACQUISITION_CHECKOUT_TYPE,
            order_id=order["id"],
            logical_parts=[
                user_id,
                subject.special_offer_id,
                subject.stripe_price_id,
                str(composition["total_amount_minor"]),
                subject.currency,
                subject.state_hash,
                subject.snapshot_signature,
                metadata.get("acquisition_intent_id") or "no_acquisition_intent",
                metadata.get("eligibility_id") or "no_intro_eligibility",
            ],
        )
        key_hash = checkout_order_idempotency_key_hash(key)
        await _create_or_reuse_checkout_attempt(
            user_id=user_id,
            email=email,
            customer_id=provenance.get("provider_customer_id"),
            special_offer_id=subject.special_offer_id,
            order_id=str(order["id"]),
            provider_idempotency_key_hash=key_hash,
            metadata={
                **metadata,
                "order_id": str(order["id"]),
                "idempotency_key_hash": key_hash,
            },
            conn=conn,
        )
        await conn.commit()
        return order
    except _ReplaceableCheckoutAttempt:
        # Nothing of this press is kept; the attempt is closed outside the
        # subject lock, and the freeze runs again.
        await conn.rollback()
        raise
    except SerializationFailure:
        raise
    except (PsycopgError, ValueError, KeyError, TypeError) as exc:
        await conn.rollback()
        logger.warning(
            "special_offer_composition_reservation_failed type=%s",
            type(exc).__name__,
        )
        _composition_refused("reservation_conflict")


async def _fail_session_create(*, attempt_id: Any, exc: Exception) -> None:
    our_own_request = isinstance(exc, stripe.error.InvalidRequestError)  # type: ignore[attr-defined]
    if our_own_request:
        logger.error(
            "special offer acquisition checkout request was malformed: "
            "param=%s message=%s",
            getattr(exc, "param", None),
            getattr(exc, "user_message", None) or str(exc),
        )
    else:
        logger.error(
            "special offer acquisition checkout failed upstream: %s",
            exc.__class__.__name__,
        )
    await checkout_attempts_repo.mark_attempt_creation_unknown(
        attempt_id=attempt_id,
        error_code=(
            "stripe_special_offer_acquisition_session_create_invalid_request"
            if our_own_request
            else "stripe_special_offer_acquisition_session_create_failed"
        ),
        metadata={
            "stripe_error_type": exc.__class__.__name__,
            "stripe_error_param": getattr(exc, "param", None),
            "fault": "aveli_request" if our_own_request else "provider",
        },
        # Only an attempt still without a session is marked. Never one a press
        # beside this one closed meanwhile, and never one that press opened
        # with a live session (two presses on the same terms before any
        # session existed can reach Stripe with different customer ids; the
        # loser's idempotency error must not overwrite the winner's `open`).
        expected_states=SESSION_NOT_YET_RECORDED_STATES,
    )
    raise special_offer_checkout_service.SpecialOfferCheckoutError(
        special_offer_checkout_service.CHECKOUT_SESSION_CREATE_FAILED,
        status_code=500 if our_own_request else 502,
    ) from exc


TEACHER_OFFER_WINDOW_CONTEXT_IGNORED = "teacher_offer_window_context_ignored"
EDUCATION_PACKAGE_WINDOW_NOT_REQUIRED = "education_package_window_not_required"


@dataclass(frozen=True)
class _IntroCheckoutAuthority:
    """Record the offer class and any validated introductory purchase window."""

    validated: (
        intro_checkout_eligibility.ValidatedIntroCompletionCheckoutEligibility | None
    )
    presented_window_is_own_open_window: bool | None = None


def _presented_uuid(value: Any) -> str | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        return str(UUID(raw))
    except ValueError:
        return None


async def _presented_window_is_own_open_window(
    *,
    user_id: str,
    special_offer_id: str,
    source_authority: str | None,
    eligibility_id: str | None,
    course_group_id: str | None,
    premium_offer_family_binding_id: str | None,
    authority_special_offer_id: str | None,
    lookup_scope: Mapping[str, Any],
) -> bool | None:
    """Check whether the prompt refers to the learner's own open window for this offer, for measurement only."""
    presented = {
        "eligibility_id": _presented_uuid(eligibility_id),
        "course_group_id": _presented_uuid(course_group_id),
        "premium_offer_family_binding_id": _presented_uuid(
            premium_offer_family_binding_id
        ),
        "special_offer_id": _presented_uuid(authority_special_offer_id),
    }
    if (
        str(source_authority or "").strip() != intro_checkout_eligibility.SOURCE_AUTHORITY
        or any(value is None for value in presented.values())
        or presented["special_offer_id"] != special_offer_id
    ):
        return False
    try:
        own_window = await intro_checkout_eligibility.resolve_own_open_window_authority(
            user_id=user_id,
            special_offer_id=special_offer_id,
            **lookup_scope,
        )
    except Exception as exc:
        logger.warning(
            "intro_checkout_teacher_offer_window_lookup_failed type=%s special_offer_id=%s",
            type(exc).__name__,
            special_offer_id,
        )
        return None
    return own_window is not None and all(
        own_window.get(key) == value for key, value in presented.items()
    )


async def _intro_authority_for_checkout(
    *,
    offer_class: str,
    user_id: str,
    special_offer_id: str,
    source_authority: str | None,
    eligibility_id: str | None,
    course_group_id: str | None,
    premium_offer_family_binding_id: str | None,
    authority_special_offer_id: str | None,
    conn: Any | None = None,
    education_package_v3: bool = False,
) -> _IntroCheckoutAuthority:
    """Share offer classification between checkout and parity tests."""
    lookup_scope = {"conn": conn} if conn is not None else {}
    context_presented = any(
        str(value or "").strip()
        for value in (
            source_authority,
            eligibility_id,
            course_group_id,
            premium_offer_family_binding_id,
            authority_special_offer_id,
        )
    )
    if offer_class == "teacher_authored":
        if not context_presented:
            return _IntroCheckoutAuthority(validated=None)
        own_window = await _presented_window_is_own_open_window(
            user_id=user_id,
            special_offer_id=special_offer_id,
            source_authority=source_authority,
            eligibility_id=eligibility_id,
            course_group_id=course_group_id,
            premium_offer_family_binding_id=premium_offer_family_binding_id,
            authority_special_offer_id=authority_special_offer_id,
            lookup_scope=lookup_scope,
        )
        logger.info(
            "intro_checkout_context_origin=%s special_offer_id=%s "
            "eligibility_id=%s own_open_window=%s",
            TEACHER_OFFER_WINDOW_CONTEXT_IGNORED,
            special_offer_id,
            _presented_uuid(eligibility_id) or "none",
            "unknown" if own_window is None else str(own_window).lower(),
        )
        return _IntroCheckoutAuthority(
            validated=None,
            presented_window_is_own_open_window=own_window,
        )

    if education_package_v3:
        logger.info(
            "intro_checkout_context_origin=%s special_offer_id=%s",
            EDUCATION_PACKAGE_WINDOW_NOT_REQUIRED,
            special_offer_id,
        )
        return _IntroCheckoutAuthority(validated=None)

    context_origin = "presented"
    if offer_class == "intro_transition" and not context_presented:
        own_window = await intro_checkout_eligibility.resolve_own_open_window_authority(
            user_id=user_id,
            special_offer_id=special_offer_id,
            apply_ownership_suppression=False,
            **lookup_scope,
        )
        if own_window is None:
            logger.warning(
                "special_offer_composition_refused reason=%s",
                "intro_offer_window_not_open",
            )
            raise IntroWindowNotOpenError()
        source_authority = own_window["source_authority"]
        eligibility_id = own_window["eligibility_id"]
        course_group_id = own_window["course_group_id"]
        premium_offer_family_binding_id = own_window["premium_offer_family_binding_id"]
        authority_special_offer_id = own_window["special_offer_id"]
        context_origin = "server_resolved_own_window"
    validated_intro_eligibility = (
        await _validate_intro_eligibility(
            source_authority=source_authority,
            eligibility_id=eligibility_id,
            course_group_id=course_group_id,
            premium_offer_family_binding_id=premium_offer_family_binding_id,
            authority_special_offer_id=authority_special_offer_id,
            user_id=user_id,
            special_offer_id=special_offer_id,
            package_id=special_offer_id,
            **lookup_scope,
        )
    )

    if offer_class != "intro_transition":
        _composition_refused("offer_class_unknown")
    if validated_intro_eligibility is None:
        _composition_refused("intro_authority_missing")
    # Keep this field in logs only because order metadata participates in reuse checks.
    logger.info(
        "intro_checkout_context_origin=%s special_offer_id=%s",
        context_origin,
        special_offer_id,
    )
    return _IntroCheckoutAuthority(validated=validated_intro_eligibility)


@recover_before_package_sale(lambda: special_offer_checkout_service.SpecialOfferCheckoutError("course_checkout_payment_processing", status_code=409))
async def create_checkout_session(
    db: Any,
    *,
    special_offer_id: UUID | str,
    user: Mapping[str, Any],
    acquisition_intent_id: str | None = None,
    acquisition_intent_token: str | None = None,
    source_authority: str | None = None,
    eligibility_id: str | None = None,
    course_group_id: str | None = None,
    premium_offer_family_binding_id: str | None = None,
    authority_special_offer_id: str | None = None,
    expected_quote_id: str | None = None,
    terms_version: str | None = None,
    channel_context: dict | None = None,
) -> CheckoutCreateResponse:
    normalized_intent_id = str(acquisition_intent_id or "").strip()
    normalized_intent_token = str(acquisition_intent_token or "").strip()
    if not normalized_intent_id or not normalized_intent_token:
        raise acquisition_intent_service.AcquisitionIntentError(
            ACQUISITION_INTENT_REQUIRED,
            status_code=400,
        )

    user_id = special_offer_checkout_service._required_text(
        user.get("id") if isinstance(user, Mapping) else None,
        special_offer_checkout_service.CHECKOUT_CUSTOMER_FAILED,
        status_code=400,
    )
    email = _normalized_email(user)

    (
        offer,
        readiness,
        course_rows,
    ) = await special_offer_checkout_service._load_checkout_authority(
        db,
        special_offer_id=special_offer_id,
    )
    subject = special_offer_checkout_service._validate_checkout_subject(
        offer=offer,
        readiness=readiness,
        course_rows=course_rows,
    )
    if getattr(offer,'terms_version',None)=='education_package_v3':
        from .education_package_checkout_service import create_checkout
        prepared=await acquisition_intent_service.prepare_special_offer_acquisition_checkout(user=user,
            intent_id=normalized_intent_id,intent_token=normalized_intent_token,special_offer_id=subject.special_offer_id)
        return await create_checkout(db,offer=offer,subject=subject,user=user,prepared_intent=prepared,
            context=special_offer_checkout_service._require_stripe_context(),expected_quote_id=expected_quote_id,
            channel_context=channel_context,source_authority=source_authority,eligibility_id=eligibility_id,
            course_group_id=course_group_id,premium_offer_family_binding_id=premium_offer_family_binding_id,
            authority_special_offer_id=authority_special_offer_id)
    if terms_version is not None or channel_context is not None:
        from .education_package_purchase_service import EducationPurchaseError
        raise EducationPurchaseError('offer_terms_changed')
    intro_authority = await _intro_authority_for_checkout(
        offer_class=offer.offer_class,
        user_id=user_id,
        special_offer_id=subject.special_offer_id,
        source_authority=source_authority,
        eligibility_id=eligibility_id,
        course_group_id=course_group_id,
        premium_offer_family_binding_id=premium_offer_family_binding_id,
        authority_special_offer_id=authority_special_offer_id,
    )
    validated_intro_eligibility = intro_authority.validated

    prepared_acquisition_intent = (
        await acquisition_intent_service.prepare_special_offer_acquisition_checkout(
            user=user,
            intent_id=normalized_intent_id,
            intent_token=normalized_intent_token,
            special_offer_id=subject.special_offer_id,
        )
    )

    stripe_context = special_offer_checkout_service._require_stripe_context()

    order_metadata = _checkout_metadata(
        subject,
        user_id=user_id,
        stripe_mode=stripe_context.mode.value,
        acquisition_metadata=(
            prepared_acquisition_intent.metadata
            if prepared_acquisition_intent is not None
            else None
        ),
        intro_eligibility_metadata=(
            validated_intro_eligibility.metadata
            if validated_intro_eligibility is not None
            else None
        ),
    )
    if (
        prepared_acquisition_intent is not None
        and prepared_acquisition_intent.bound_to_user
    ):
        await membership_support_repo.insert_billing_log(
            user_id=user_id,
            step="acquisition_intent_bound_to_user",
            info={
                "checkout_type": SPECIAL_OFFER_ACQUISITION_CHECKOUT_TYPE,
                "special_offer_id": subject.special_offer_id,
                "acquisition_intent_id": order_metadata.get("acquisition_intent_id"),
            },
        )

    # Retire stale attempts that cannot be paid or no longer match the order.
    closed_attempt_ids: list[str] = []
    while True:
        try:
            return await _open_checkout(
                offer=offer,
                subject=subject,
                user=user,
                user_id=user_id,
                email=email,
                special_offer_id=special_offer_id,
                order_metadata=dict(order_metadata),
                stripe_context=stripe_context,
                expected_quote_id=expected_quote_id,
                validated_intro_eligibility=validated_intro_eligibility,
                prepared_acquisition_intent=prepared_acquisition_intent,
            )
        except _ReplaceableCheckoutAttempt as stale:
            attempt_id = str(stale.attempt.get("id") or "")
            if (
                not attempt_id
                or attempt_id in closed_attempt_ids
                or len(closed_attempt_ids) >= _MAX_CLOSED_ATTEMPTS_PER_CHECKOUT
            ):
                logger.warning(
                    "special_offer_checkout_attempt_not_replaced reason=%s closed=%s",
                    stale.reason,
                    len(closed_attempt_ids),
                )
                raise special_offer_checkout_service.SpecialOfferCheckoutError(
                    ACQUISITION_REUSE_CONFLICT,
                    status_code=409,
                ) from None
            await _close_replaceable_attempt(stale, user_id=user_id)
            closed_attempt_ids.append(attempt_id)


async def _open_checkout(
    *,
    offer: Any,
    subject: Any,
    user: Mapping[str, Any],
    user_id: str,
    email: str,
    special_offer_id: UUID | str,
    order_metadata: dict[str, Any],
    stripe_context: Any,
    expected_quote_id: str | None,
    validated_intro_eligibility: (
        intro_checkout_eligibility.ValidatedIntroCompletionCheckoutEligibility | None
    ),
    prepared_acquisition_intent: Any,
) -> CheckoutCreateResponse:
    await run_in_threadpool(stripe_account_guard.ensure_expected_account, stripe_context)
    customer_id = None
    await _raise_if_active_attempt_is_stale(
        user_id=user_id,
        special_offer_id=subject.special_offer_id,
    )

    # This press's own metadata, kept apart from the frozen order's: the order
    # may be one adopted from an earlier press (its own intent id), and every
    # freeze validates the intent of the press it serves, never the adopted one.
    request_metadata = dict(order_metadata)
    if offer.offer_class == "teacher_authored":
        order = await _freeze_teacher_acquisition(
            special_offer_id=special_offer_id,
            user_id=user_id,
            email=email,
            subject=subject,
            metadata=request_metadata,
            stripe_mode=stripe_context.mode.value,
            expected_quote_id=expected_quote_id,
        )
        frozen_context = order["metadata"]["special_offer_composition"]["authorized_acquisition_context"]
        order_metadata = dict(frozen_context)
    else:
        try:
            order = (
                await repositories.get_or_create_pending_special_offer_checkout_order(
                    user_id=user_id,
                    special_offer_id=subject.special_offer_id,
                    teacher_id=subject.teacher_id,
                    amount_cents=subject.amount_cents,
                    currency=subject.currency,
                    price_id=subject.stripe_price_id,
                    special_offer_state_hash=subject.state_hash,
                    snapshot_signature=subject.snapshot_signature,
                    snapshot_courses=subject.snapshot_courses,
                    metadata=order_metadata,
                    stripe_customer_id=customer_id,
                    checkout_type=SPECIAL_OFFER_ACQUISITION_CHECKOUT_TYPE,
                    skip_closed_checkout_attempts=True,
                )
            )
        except (PsycopgError, ValueError, RuntimeError) as exc:
            raise special_offer_checkout_service.SpecialOfferCheckoutError(
                special_offer_checkout_service.CHECKOUT_ORDER_FAILED,
                status_code=500,
            ) from exc

    try:
        _assert_reusable_order_matches(order, expected=order_metadata)
    except special_offer_checkout_service.SpecialOfferCheckoutError:
        # The order still carries a live attempt made under other terms (an
        # earlier intro window, say): that attempt is closed first, never
        # reused and never left payable next to a new one.
        bound = await checkout_attempts_repo.get_attempt_by_order_id(order["id"])
        if bound is not None and (
            str(bound.get("state") or "")
            in checkout_attempts_repo.ACTIVE_COMPATIBLE_STATES
        ):
            raise _ReplaceableCheckoutAttempt(bound, "terms_changed") from None
        raise
    resumed_response, replaced_session_id = await _resume_saved_session(order)
    if resumed_response is not None:
        if validated_intro_eligibility is not None:
            await _validate_intro_eligibility(
                source_authority=intro_checkout_eligibility.SOURCE_AUTHORITY,
                eligibility_id=validated_intro_eligibility.eligibility_id,
                course_group_id=validated_intro_eligibility.course_group_id,
                premium_offer_family_binding_id=(
                    validated_intro_eligibility.premium_offer_family_binding_id
                ),
                authority_special_offer_id=validated_intro_eligibility.special_offer_id,
                user_id=user_id,
                special_offer_id=subject.special_offer_id,
                package_id=subject.special_offer_id,
            )
        await _bind_intent_to_resumed_checkout(
            order=order,
            user=user,
            user_id=user_id,
            special_offer_id=subject.special_offer_id,
            session_id=resumed_response.session_id,
            prepared_acquisition_intent=prepared_acquisition_intent,
        )
        return _response_with_quote(resumed_response, order)

    frozen = (order.get("metadata") or {}).get(
        orders_repo.SPECIAL_OFFER_COMPOSITION_KEY
    )
    paid_customer = (
        (frozen or {}).get("classification_provenance", {}).get("provider_customer_id")
    )
    try:
        customer_id = (
            paid_customer or await stripe_customers_service.ensure_customer_id(user)
        )
    except RuntimeError as exc:
        raise special_offer_checkout_service.SpecialOfferCheckoutError(
            special_offer_checkout_service.CHECKOUT_CUSTOMER_FAILED,
            status_code=502,
        ) from exc
    if frozen is not None:
        # A customer operation may have allowed material local state to change.
        # Under this press's own metadata: the freeze adopts the frozen order's
        # terms again when they still match, and validates this press's intent.
        await _freeze_teacher_acquisition(
            special_offer_id=special_offer_id,
            user_id=user_id,
            email=email,
            subject=subject,
            metadata=request_metadata,
            stripe_mode=stripe_context.mode.value,
            expected_quote_id=(frozen.get("price_quote") or {}).get("quote_id"),
        )

    customer_id = (
        special_offer_checkout_service._optional_text(order.get("stripe_customer_id"))
        or customer_id
    )
    provider_idempotency_key = derive_checkout_order_idempotency_key(
        stripe_mode=stripe_context.mode.value,
        checkout_type=SPECIAL_OFFER_ACQUISITION_CHECKOUT_TYPE,
        order_id=order["id"],
        logical_parts=[
            user_id,
            subject.special_offer_id,
            subject.stripe_price_id,
            str(order["amount_cents"]),
            subject.currency,
            subject.state_hash,
            subject.snapshot_signature,
            order_metadata.get("acquisition_intent_id") or "no_acquisition_intent",
            order_metadata.get("eligibility_id") or "no_intro_eligibility",
            *special_offer_checkout_service._replacement_idempotency_parts(
                replaced_session_id
            ),
        ],
    )
    provider_idempotency_key_hash = checkout_order_idempotency_key_hash(
        provider_idempotency_key
    )
    attempt = await _create_or_reuse_checkout_attempt(
        user_id=user_id,
        email=email,
        customer_id=customer_id,
        special_offer_id=subject.special_offer_id,
        order_id=str(order["id"]),
        provider_idempotency_key_hash=provider_idempotency_key_hash,
        metadata={
            **order_metadata,
            "order_id": str(order["id"]),
            "idempotency_key_hash": provider_idempotency_key_hash,
        },
    )

    session_metadata = dict(order_metadata)
    session_metadata["order_id"] = str(order["id"])
    session_metadata["checkout_attempt_id"] = str(attempt["id"])
    session_metadata["idempotency_key_hash"] = provider_idempotency_key_hash
    success_url, cancel_url = special_offer_checkout_service._default_checkout_urls()
    if "special_offer_composition" in (order.get("metadata") or {}):
        # Non-secret exact-order locator; the result API independently verifies ownership.
        suffix = "special_offer_order_id=" + str(order["id"])
        success_url += ("&" if "?" in success_url else "?") + suffix
        cancel_url += ("&" if "?" in cancel_url else "?") + suffix
    # The exact frozen payable amount is also the amount displayed by Checkout.
    line_items = [{"price": subject.stripe_price_id, "quantity": 1}]
    if frozen is not None and frozen.get("format_version") == 2:
        line_items = [{"price_data": {
            "currency": subject.currency, "unit_amount": order["amount_cents"],
            "product_data": {"name": offer.product_title or "Kurspaket",
                             "description": _checkout_price_description(frozen)},
        }, "quantity": 1}]
    provider_options = {"api_key": stripe_context.secret_key}
    if frozen is not None and frozen.get("format_version") == 2:
        # No-cost Checkout requires this API generation or later. Keep this
        # request explicit rather than depending on the account's default.
        provider_options["stripe_version"] = "2023-08-16"
    try:
        session = await run_in_threadpool(
            lambda: stripe_account_guard.call(
                stripe_context,
                stripe.checkout.Session.create,
                mode="payment",
                customer=customer_id,
                line_items=line_items,
                success_url=success_url,
                cancel_url=cancel_url,
                metadata=session_metadata,
                client_reference_id=str(order["id"]),
                locale="sv",
                idempotency_key=provider_idempotency_key,
                **provider_options,
            )
        )
    except stripe.error.StripeError as exc:  # type: ignore[attr-defined]
        await _fail_session_create(attempt_id=attempt["id"], exc=exc)

    url = special_offer_checkout_service._optional_text(session.get("url"))
    session_id = special_offer_checkout_service._optional_text(session.get("id"))
    if url is None or session_id is None:
        await checkout_attempts_repo.mark_attempt_creation_unknown(
            attempt_id=attempt["id"],
            error_code="stripe_special_offer_acquisition_session_invalid",
            expected_states=SESSION_NOT_YET_RECORDED_STATES,
        )
        raise special_offer_checkout_service.SpecialOfferCheckoutError(
            special_offer_checkout_service.CHECKOUT_SESSION_INVALID,
            status_code=502,
        )

    await repositories.set_order_checkout_reference(
        order_id=order["id"],
        checkout_id=session_id,
        payment_intent=special_offer_checkout_service._optional_text(
            session.get("payment_intent")
        ),
        customer_id=customer_id,
        metadata_patch={
            "order_id": str(order["id"]),
            "checkout_attempt_id": str(attempt["id"]),
            "stripe_checkout_id": session_id,
            "stripe_checkout_url": url,
            "idempotency_key_hash": provider_idempotency_key_hash,
            **special_offer_checkout_service._replacement_metadata(
                replaced_session_id
            ),
        },
    )

    opened_attempt = await checkout_attempts_repo.mark_attempt_open(
        attempt_id=attempt["id"],
        stripe_checkout_id=session_id,
        stripe_customer_id=customer_id,
        expires_at=_to_datetime(session.get("expires_at")),
        provider_created_at=_to_datetime(session.get("created")),
        metadata={
            "stripe_checkout_id": session_id,
            "stripe_checkout_url": url,
            "stripe_customer_id": customer_id,
        },
        # A press running beside this one may have closed the attempt (and
        # ended its session at Stripe) meanwhile: a closed attempt is never
        # opened again, and its session is never handed out.
        expected_states=checkout_attempts_repo.ACTIVE_COMPATIBLE_STATES,
    )
    if opened_attempt is None:
        logger.warning("special_offer_checkout_attempt_closed_before_open")
        raise special_offer_checkout_service.SpecialOfferCheckoutError(
            ACQUISITION_REUSE_CONFLICT,
            status_code=409,
        )

    await acquisition_intent_service.mark_checkout_started(
        prepared=prepared_acquisition_intent,
        user=user,
        checkout_attempt_id=attempt["id"],
        order_id=order["id"],
    )
    if prepared_acquisition_intent is not None:
        await membership_support_repo.insert_billing_log(
            user_id=user_id,
            step="acquisition_intent_checkout_started",
            info={
                "checkout_type": SPECIAL_OFFER_ACQUISITION_CHECKOUT_TYPE,
                "order_id": str(order["id"]),
                "checkout_attempt_id": str(attempt["id"]),
                "session_id": session_id,
                "special_offer_id": subject.special_offer_id,
                "acquisition_intent_id": order_metadata.get("acquisition_intent_id"),
            },
        )

    return CheckoutCreateResponse.model_validate({
        "url": url,
        "session_id": session_id,
        "order_id": str(order["id"]),
        "price_quote": purchase_quotes.public_price_quote(frozen["price_quote"])
        if frozen and frozen.get("price_quote") else None,
    })


def _response_with_quote(response: CheckoutCreateResponse, order: Mapping[str, Any]) -> CheckoutCreateResponse:
    quote = (order.get("metadata") or {}).get("special_offer_composition", {}).get("price_quote")
    return CheckoutCreateResponse.model_validate({
        **response.model_dump(),
        "price_quote": purchase_quotes.public_price_quote(quote) if quote else None,
    })


def _checkout_price_description(composition: Mapping[str, Any]) -> str:
    quote = composition["price_quote"]
    description = (
        "30 dagars medlemskap ingår i priset."
        if composition["membership_grant"] else
        "Endast kurspaketet. Ditt medlemskap och din fakturering ändras inte."
    )
    if quote["deduction_amount_cents"]:
        description += f" Avdrag för tidigare kursköp: {quote['formatted_deduction']}."
    if quote.get("small_balance_credit_amount_cents"):
        description += f" Litet restbelopp efterskänks: {quote['formatted_small_balance_credit']}."
    return description


def _checkout_metadata(
    subject: special_offer_checkout_service._CheckoutSubject,
    *,
    user_id: str,
    stripe_mode: str,
    acquisition_metadata: Mapping[str, str] | None,
    intro_eligibility_metadata: Mapping[str, str] | None = None,
) -> dict[str, str]:
    metadata = special_offer_checkout_service._checkout_metadata(
        subject,
        user_id=user_id,
        stripe_mode=stripe_mode,
    )
    metadata.update(
        {
            "checkout_type": SPECIAL_OFFER_ACQUISITION_CHECKOUT_TYPE,
            "membership_flow": SPECIAL_OFFER_ACQUISITION_MEMBERSHIP_FLOW,
            "membership_period_days": str(SPECIAL_OFFER_ACQUISITION_MEMBERSHIP_DAYS),
            "product_key": f"special_offer:{subject.special_offer_id}:purchase",
        }
    )
    if acquisition_metadata is not None:
        metadata.update(acquisition_metadata)
    if intro_eligibility_metadata is not None:
        metadata.update(intro_eligibility_metadata)
    return metadata


async def _create_or_reuse_checkout_attempt(
    *,
    user_id: str,
    email: str,
    customer_id: str | None,
    special_offer_id: str,
    order_id: str,
    provider_idempotency_key_hash: str,
    metadata: dict[str, Any],
    conn: Any | None = None,
) -> Mapping[str, Any]:
    product_key = _product_key(special_offer_id)
    existing = await checkout_attempts_repo.get_active_compatible_attempt(
        **({"conn": conn} if conn is not None else {}),
        user_id=user_id,
        product_key=product_key,
        interval=SubscriptionInterval.month.value,
        runtime_channel=SPECIAL_OFFER_ACQUISITION_RUNTIME_CHANNEL,
    )
    if existing is not None:
        _raise_if_replaceable(existing, expected=metadata, order_id=order_id)
        if not str(existing.get("order_id") or "").strip():
            attached = await checkout_attempts_repo.attach_order(
                **({"conn": conn} if conn is not None else {}),
                attempt_id=existing["id"],
                order_id=order_id,
                metadata={"order_id": order_id},
            )
            if attached is None:
                raise special_offer_checkout_service.SpecialOfferCheckoutError(
                    ACQUISITION_REUSE_CONFLICT,
                    status_code=409,
                )
            return attached
        return existing

    attempt_id = str(uuid4())
    try:
        created = await checkout_attempts_repo.create_attempt(
            **({"conn": conn} if conn is not None else {}),
            attempt_id=attempt_id,
            user_id=user_id,
            email=email,
            product_key=product_key,
            interval=SubscriptionInterval.month.value,
            runtime_channel=SPECIAL_OFFER_ACQUISITION_RUNTIME_CHANNEL,
            stripe_customer_id=customer_id,
            provider_idempotency_key_hash=provider_idempotency_key_hash,
            metadata=metadata,
        )
    except checkout_attempts_repo.CheckoutAttemptConflict as exc:
        existing = await checkout_attempts_repo.get_active_compatible_attempt(
            **({"conn": conn} if conn is not None else {}),
            user_id=user_id,
            product_key=product_key,
            interval=SubscriptionInterval.month.value,
            runtime_channel=SPECIAL_OFFER_ACQUISITION_RUNTIME_CHANNEL,
        )
        if existing is not None:
            _raise_if_replaceable(existing, expected=metadata, order_id=order_id)
            if not str(existing.get("order_id") or "").strip():
                attached = await checkout_attempts_repo.attach_order(
                    **({"conn": conn} if conn is not None else {}),
                    attempt_id=existing["id"],
                    order_id=order_id,
                    metadata={"order_id": order_id},
                )
                if attached is None:
                    raise special_offer_checkout_service.SpecialOfferCheckoutError(
                        ACQUISITION_REUSE_CONFLICT,
                        status_code=409,
                    )
                return attached
            return existing
        raise special_offer_checkout_service.SpecialOfferCheckoutError(
            ACQUISITION_REUSE_CONFLICT,
            status_code=409,
        ) from exc

    attached = await checkout_attempts_repo.attach_order(
        **({"conn": conn} if conn is not None else {}),
        attempt_id=created["id"],
        order_id=order_id,
        metadata={"order_id": order_id},
    )
    if attached is None:
        await checkout_attempts_repo.mark_attempt_creation_unknown(
            **({"conn": conn} if conn is not None else {}),
            attempt_id=created["id"],
            error_code="special_offer_acquisition_attempt_order_attach_failed",
            metadata={"order_id": order_id},
        )
        raise special_offer_checkout_service.SpecialOfferCheckoutError(
            special_offer_checkout_service.CHECKOUT_ORDER_FAILED,
            status_code=502,
        )
    return attached


def _paid_order_awaiting_delivery(
    facts: Mapping[str, Any], *, user_id: str, special_offer_id: str
) -> bool:
    for order in facts.get("orders", []):
        metadata = order.get("metadata")
        receipt = (
            metadata.get("special_offer_fulfillment")
            if isinstance(metadata, Mapping)
            else None
        )
        if (
            str(order.get("user_id") or "") == user_id
            and str(order.get("special_offer_id") or "") == special_offer_id
            and str(order.get("status") or "") == "paid"
            and isinstance(receipt, Mapping)
            and receipt.get("status") in {"pending", "blocked"}
        ):
            return True
    return False


def _attempt_is_past_expiry(attempt: Mapping[str, Any], *, now: datetime) -> bool:
    """True only when time alone proves no session of the attempt is payable."""
    state = str(attempt.get("state") or "").strip()
    if state == "open":
        expires_at = _decision_time(attempt.get("expires_at"))
        return expires_at is not None and expires_at + PROVIDER_EXPIRY_GRACE <= now
    if state in {"creating", "creation_unknown"}:
        written = [
            moment
            for moment in (
                _decision_time(attempt.get("created_at")),
                _decision_time(attempt.get("updated_at")),
            )
            if moment is not None
        ]
        return bool(written) and (
            max(written) + PROVIDER_SESSION_MAX_LIFETIME + PROVIDER_EXPIRY_GRACE <= now
        )
    return False


def _raise_if_replaceable(
    attempt: Mapping[str, Any],
    *,
    expected: Mapping[str, Any],
    order_id: str,
) -> None:
    """Reuse only a live attempt made under exactly these terms."""
    if _attempt_is_past_expiry(attempt, now=datetime.now(timezone.utc)):
        raise _ReplaceableCheckoutAttempt(attempt, "past_expiry")
    try:
        _assert_reusable_attempt_matches(attempt, expected=expected, order_id=order_id)
    except special_offer_checkout_service.SpecialOfferCheckoutError:
        raise _ReplaceableCheckoutAttempt(attempt, "terms_changed") from None


async def _raise_if_active_attempt_is_stale(
    *,
    user_id: str,
    special_offer_id: str,
    conn: Any | None = None,
) -> None:
    """Before an order is read: its attempt's session must still be payable,
    or the order would be reused (or refused) on the strength of a dead one."""
    attempt = await checkout_attempts_repo.get_active_compatible_attempt(
        **({"conn": conn} if conn is not None else {}),
        user_id=user_id,
        product_key=_product_key(special_offer_id),
        interval=SubscriptionInterval.month.value,
        runtime_channel=SPECIAL_OFFER_ACQUISITION_RUNTIME_CHANNEL,
    )
    if attempt is not None and _attempt_is_past_expiry(
        attempt, now=datetime.now(timezone.utc)
    ):
        raise _ReplaceableCheckoutAttempt(attempt, "past_expiry")


async def _adopt_pending_order_terms(
    *,
    conn: Any,
    subject: Any,
    user_id: str,
    buyer_class: str,
    provenance: dict[str, Any],
    metadata: dict[str, Any],
    composition: dict[str, Any],
    now: datetime,
    quote: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    existing = await orders_repo.find_pending_special_offer_checkout_order(
        conn,
        user_id=user_id,
        special_offer_id=subject.special_offer_id,
        amount_cents=composition["total_amount_minor"],
        currency=subject.currency,
        price_id=subject.stripe_price_id,
        state_hash=subject.state_hash,
        snapshot_signature=subject.snapshot_signature,
        checkout_type=SPECIAL_OFFER_ACQUISITION_CHECKOUT_TYPE,
        skip_closed_checkout_attempts=True,
    )
    if existing is None:
        return metadata, composition
    try:
        frozen = orders_repo.validate_special_offer_composition(
            (existing.get("metadata") or {}).get(
                orders_repo.SPECIAL_OFFER_COMPOSITION_KEY
            )
        )
    except ValueError:
        return metadata, composition
    if frozen["composition_digest"] == composition["composition_digest"]:
        return metadata, composition
    frozen_context = frozen.get("authorized_acquisition_context")
    if not isinstance(frozen_context, Mapping):
        frozen_context = None
    frozen_intent_id = str((frozen_context or {}).get("acquisition_intent_id") or "")
    if frozen_context is not None and frozen_intent_id != str(
        metadata.get("acquisition_intent_id") or ""
    ):
        adopted_metadata = dict(frozen_context)
        adopted = _build_special_offer_composition(
            subject,
            user_id=user_id,
            buyer_class=buyer_class,
            provenance=provenance,
            metadata=adopted_metadata,
            now=now,
            price_quote=quote,
        )
        if adopted["composition_digest"] == frozen.get("composition_digest"):
            logger.info("special_offer_checkout_pending_order_reused_under_new_intent")
            return adopted_metadata, adopted
    elif (
        frozen_context is not None
        and frozen_intent_id
        and (frozen.get("price_quote") or {}).get("quote_id") == quote["quote_id"]
    ):
        logger.warning(
            "special_offer_checkout_pending_order_reused_under_same_intent "
            "frozen_class=%s current_class=%s",
            frozen.get("buyer_class"),
            buyer_class,
        )
        return dict(frozen_context), frozen
    bound = await checkout_attempts_repo.get_attempt_by_order_id(
        existing["id"], conn=conn
    )
    if bound is not None and (
        str(bound.get("state") or "") in checkout_attempts_repo.ACTIVE_COMPATIBLE_STATES
    ):
        raise _ReplaceableCheckoutAttempt(bound, "terms_changed")
    # No live attempt to close: the repository refuses the mismatch as before.
    return metadata, composition


async def _resume_saved_session(
    order: Mapping[str, Any],
) -> tuple[CheckoutCreateResponse | None, str | None]:
    try:
        saved = await special_offer_checkout_service.read_saved_checkout_session(order)
    except special_offer_checkout_service.SpecialOfferCheckoutError as exc:
        if exc.error_code == special_offer_checkout_service.CHECKOUT_SESSION_UNVERIFIED:
            raise PreviousCheckoutUnresolvedError() from exc
        raise
    if saved is None:
        return None, None
    if saved.payable:
        return (
            await special_offer_checkout_service.hand_out_open_session(order, saved),
            None,
        )
    if saved.status == "expired":
        bound = await checkout_attempts_repo.get_attempt_by_order_id(order["id"])
        bound_state = str((bound or {}).get("state") or "")
        if bound_state in checkout_attempts_repo.ACTIVE_COMPATIBLE_STATES and not (
            bound_state in {"creating", "creation_unknown"}
            and special_offer_checkout_service._optional_text(
                bound.get("stripe_checkout_id")
            )
            is None
        ):
            raise _ReplaceableCheckoutAttempt(bound, "past_expiry")
        # An order from before attempts were recorded (one in production): no
        # attempt names the dead session. The active attempt, if any, is the
        # session-less one this press just attached; it is kept, and the order
        # itself gets a new session.
        logger.warning("special_offer_checkout_saved_session_expired_without_attempt")
        return None, saved.session_id
    if saved.status == "complete":
        if saved.payment_status == "unpaid":
            # An asynchronous payment still under way, or failed since; the
            # webhook's `async_payment_failed` closes the attempt when it fails.
            logger.warning("special_offer_checkout_previous_session_complete_unpaid")
        raise CheckoutPaymentProcessingError()
    logger.warning(
        "special_offer_checkout_saved_session_status_unknown status=%s", saved.status
    )
    raise PreviousCheckoutUnresolvedError()


async def _bind_intent_to_resumed_checkout(
    *,
    order: Mapping[str, Any],
    user: Mapping[str, Any],
    user_id: str,
    special_offer_id: str,
    session_id: str,
    prepared_acquisition_intent: Any,
) -> None:
    """The intent of this press is bound to the checkout it resumed. The
    frozen order and its session are not changed; a failure to bind is logged
    and does not stop the buyer, since the intent is not the order's authority."""
    if prepared_acquisition_intent is None:
        return
    metadata = order.get("metadata")
    metadata = metadata if isinstance(metadata, Mapping) else {}
    attempt_id = special_offer_checkout_service._optional_text(
        metadata.get("checkout_attempt_id")
    )
    try:
        await acquisition_intent_service.mark_checkout_started(
            prepared=prepared_acquisition_intent,
            user=user,
            checkout_attempt_id=attempt_id,
            order_id=order["id"],
        )
    except acquisition_intent_service.AcquisitionIntentError as exc:
        logger.warning(
            "special_offer_checkout_resumed_intent_unbound error_code=%s",
            exc.error_code,
        )
        return
    await membership_support_repo.insert_billing_log(
        user_id=user_id,
        step="acquisition_intent_checkout_resumed",
        info={
            "checkout_type": SPECIAL_OFFER_ACQUISITION_CHECKOUT_TYPE,
            "order_id": str(order["id"]),
            "checkout_attempt_id": attempt_id,
            "session_id": session_id,
            "special_offer_id": special_offer_id,
            "acquisition_intent_id": str(prepared_acquisition_intent.row["id"]),
        },
    )


async def _provider_session(session_id: str) -> Mapping[str, Any]:
    context = special_offer_checkout_service._require_stripe_context()
    try:
        return await run_in_threadpool(
            lambda: stripe_account_guard.call(context, stripe.checkout.Session.retrieve, session_id)
        )
    except stripe.error.StripeError as exc:  # type: ignore[attr-defined]
        logger.warning(
            "special_offer_checkout_previous_session_unreadable type=%s",
            exc.__class__.__name__,
        )
        raise PreviousCheckoutUnresolvedError() from exc


async def _end_provider_session(session_id: str, *, order_id: str | None) -> str:
    session = await _provider_session(session_id)
    reference = special_offer_checkout_service._optional_text(
        session.get("client_reference_id")
    )
    if order_id is not None and reference is not None and reference != order_id:
        # Never end a session that is not this attempt's.
        logger.warning("special_offer_checkout_previous_session_foreign")
        raise PreviousCheckoutUnresolvedError()
    status = special_offer_checkout_service._optional_text(session.get("status"))
    outcome = "expired"
    if status == "open":
        context = special_offer_checkout_service._require_stripe_context()
        try:
            session = await run_in_threadpool(
                lambda: stripe_account_guard.call(context, stripe.checkout.Session.expire, session_id)
            )
            outcome = "expired_by_aveli"
        except stripe.error.StripeError as exc:  # type: ignore[attr-defined]
            # Completed or expired in between: ask Stripe again.
            logger.warning(
                "special_offer_checkout_previous_session_expire_failed type=%s",
                exc.__class__.__name__,
            )
            session = await _provider_session(session_id)
        status = special_offer_checkout_service._optional_text(session.get("status"))
    if status == "expired":
        return outcome
    if status == "complete":
        if (
            special_offer_checkout_service._optional_text(session.get("payment_status"))
            == "unpaid"
        ):
            # An asynchronous payment still under way, or failed since. When
            # it fails, Stripe's `checkout.session.async_payment_failed`
            # closes the attempt (`handle_checkout_session_async_payment_failed`)
            # and the next press opens a new one; until then this line.
            logger.warning("special_offer_checkout_previous_session_complete_unpaid")
        raise CheckoutPaymentProcessingError()
    raise PreviousCheckoutUnresolvedError()


async def _close_replaceable_attempt(
    stale: _ReplaceableCheckoutAttempt,
    *,
    user_id: str,
) -> None:
    """Close the attempt that stands in the way, or refuse with a reason.

    The protections the reuse check exists for stay: a session that can still
    be paid is ended at Stripe before anything new is opened; a completed or
    unconfirmable one stops the purchase; the old order keeps its frozen terms,
    so a late payment still settles against it and nowhere else.
    """
    attempt = stale.attempt
    attempt_id = str(attempt["id"])
    state = str(attempt.get("state") or "").strip()
    if state == "settlement_pending":
        raise CheckoutPaymentProcessingError()
    if state not in {"creating", "open", "creation_unknown"}:
        # operator_review: a person resolves it; nothing is closed from here.
        raise special_offer_checkout_service.SpecialOfferCheckoutError(
            ACQUISITION_REUSE_CONFLICT,
            status_code=409,
        )
    order_id = special_offer_checkout_service._optional_text(attempt.get("order_id"))
    order = await orders_repo.get_order(order_id) if order_id else None
    recorded_session_id = special_offer_checkout_service._optional_text(
        attempt.get("stripe_checkout_id")
    )
    # The attempt and its order name the same session. Should they ever differ
    # (two presses at once), both are ended: neither may stay payable next to
    # a new one.
    session_ids = [
        candidate
        for candidate in dict.fromkeys(
            (
                recorded_session_id,
                special_offer_checkout_service._optional_text(
                    (order or {}).get("stripe_checkout_id")
                ),
            )
        )
        if candidate is not None
    ]
    session_id = session_ids[0] if session_ids else None
    now = datetime.now(timezone.utc)
    if order is not None and str(order.get("status") or "") in {"paid", "refunded"}:
        # The attempt of a paid order is paid, never closed as expired.
        await checkout_attempts_repo.mark_special_offer_attempt_paid_applied(
            order_id=order_id,
            stripe_checkout_id=session_id or "",
            metadata={
                "checkout_outcome": {
                    "version": 1,
                    "source": "special_offer_checkout",
                    "observed": "order_paid",
                    "observed_at": now.isoformat(),
                }
            },
        )
        logger.info(
            "special_offer_checkout_attempt_closed reason=%s outcome=order_paid",
            stale.reason,
        )
        return
    if session_id is None:
        if not _attempt_is_past_expiry(attempt, now=now):
            raise PreviousCheckoutUnresolvedError()
        provider_outcome = "no_session_within_lifetime"
    else:
        outcomes = [
            await _end_provider_session(candidate, order_id=order_id)
            for candidate in session_ids
        ]
        provider_outcome = ",".join(dict.fromkeys(outcomes))

    async with membership_support_repo.membership_grant_transaction(user_id) as conn:
        closed = await checkout_attempts_repo.close_special_offer_attempt(
            attempt_id=attempt_id,
            expected_state=state,
            expected_stripe_checkout_id=recorded_session_id,
            metadata={
                "checkout_closed": {
                    "version": 1,
                    "reason": stale.reason,
                    "provider_outcome": provider_outcome,
                    "closed_at": now.isoformat(),
                    "closed_by": "special_offer_checkout",
                }
            },
            conn=conn,
        )
        current = (
            closed
            if closed is not None
            else await checkout_attempts_repo.get_attempt_by_id(attempt_id, conn=conn)
        )
    if current is None or (
        str(current.get("state") or "") in checkout_attempts_repo.ACTIVE_COMPATIBLE_STATES
    ):
        # Changed under us and still active: refuse rather than guess.
        raise special_offer_checkout_service.SpecialOfferCheckoutError(
            ACQUISITION_REUSE_CONFLICT,
            status_code=409,
        )
    logger.info(
        "special_offer_checkout_attempt_closed reason=%s outcome=%s",
        stale.reason,
        provider_outcome,
    )


def _assert_reusable_order_matches(
    order: Mapping[str, Any],
    *,
    expected: Mapping[str, str],
) -> None:
    raw_metadata = order.get("metadata")
    metadata = raw_metadata if isinstance(raw_metadata, Mapping) else {}
    checks = {
        "checkout_type": SPECIAL_OFFER_ACQUISITION_CHECKOUT_TYPE,
        "special_offer_id": expected["special_offer_id"],
        "user_id": expected["user_id"],
        "price_id": expected["price_id"],
        "state_hash": expected["state_hash"],
        "snapshot_signature": expected["snapshot_signature"],
        "membership_flow": SPECIAL_OFFER_ACQUISITION_MEMBERSHIP_FLOW,
    }
    for key, expected_value in checks.items():
        if str(metadata.get(key) or "").strip() != expected_value:
            raise special_offer_checkout_service.SpecialOfferCheckoutError(
                ACQUISITION_REUSE_CONFLICT,
                status_code=409,
            )

    _assert_intro_eligibility_reuse_matches(metadata, expected=expected)


def _assert_reusable_attempt_matches(
    attempt: Mapping[str, Any],
    *,
    expected: Mapping[str, Any],
    order_id: str,
) -> None:
    raw_metadata = attempt.get("metadata")
    metadata = raw_metadata if isinstance(raw_metadata, Mapping) else {}
    for key in (
        "checkout_type",
        "special_offer_id",
        "user_id",
        "price_id",
    ):
        if str(metadata.get(key) or "").strip() != str(expected.get(key) or "").strip():
            raise special_offer_checkout_service.SpecialOfferCheckoutError(
                ACQUISITION_REUSE_CONFLICT,
                status_code=409,
            )
    _assert_intro_eligibility_reuse_matches(metadata, expected=expected)
    attempt_order_id = str(
        attempt.get("order_id") or metadata.get("order_id") or ""
    ).strip()
    if attempt_order_id and attempt_order_id != order_id:
        raise special_offer_checkout_service.SpecialOfferCheckoutError(
            ACQUISITION_REUSE_CONFLICT,
            status_code=409,
        )


def _product_key(special_offer_id: str) -> str:
    return f"special_offer:{special_offer_id}:purchase"


def _assert_intro_eligibility_reuse_matches(
    metadata: Mapping[str, Any],
    *,
    expected: Mapping[str, Any],
) -> None:
    expected_source = str(expected.get("source_authority") or "").strip()
    actual_source = str(metadata.get("source_authority") or "").strip()
    if expected_source or actual_source:
        if expected_source != actual_source:
            raise special_offer_checkout_service.SpecialOfferCheckoutError(
                ACQUISITION_REUSE_CONFLICT,
                status_code=409,
            )
    if expected_source != intro_checkout_eligibility.SOURCE_AUTHORITY:
        return
    for key in (
        "eligibility_id",
        "eligibility_ends_at",
        "eligibility_user_id",
        "eligibility_special_offer_id",
        "offer_config_id",
    ):
        if str(metadata.get(key) or "").strip() != str(expected.get(key) or "").strip():
            raise special_offer_checkout_service.SpecialOfferCheckoutError(
                ACQUISITION_REUSE_CONFLICT,
                status_code=409,
            )


def _normalized_email(user: Mapping[str, Any]) -> str:
    email = str(user.get("email") or "").strip().lower()
    if not email:
        raise special_offer_checkout_service.SpecialOfferCheckoutError(
            special_offer_checkout_service.CHECKOUT_CUSTOMER_FAILED,
            status_code=400,
        )
    return email


def _to_datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if value is None:
        return datetime.now(timezone.utc)
    try:
        return datetime.fromtimestamp(int(value), tz=timezone.utc)
    except (TypeError, ValueError, OSError):
        return datetime.now(timezone.utc)


__all__ = [
    "ACQUISITION_REUSE_CONFLICT",
    "IntroOfferFamilyCourseOwnedError",
    "IntroWindowNotOpenError",
    "SPECIAL_OFFER_ACQUISITION_CHECKOUT_TYPE",
    "SPECIAL_OFFER_ACQUISITION_MEMBERSHIP_DAYS",
    "SPECIAL_OFFER_ACQUISITION_MEMBERSHIP_FLOW",
    "TEACHER_OFFER_WINDOW_CONTEXT_IGNORED",
    "create_checkout_session",
]
